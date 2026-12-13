from __future__ import annotations

from playwright.async_api import Error as BrowserError, TimeoutError as BrowserTimeout, async_playwright
from browser_launcher import launch_chromium
from class_topic import ClassCourseList, matches_class
from getcourseid import ROWS, CourseListError, TopicCatalog
from custom_topic import SITE_ORIGIN, PLAYER_ROUTE, is_course_player, is_class_url, parse_topic_hours
import re
import asyncio
import random
import time


# ── 固定的专题入口（需求：必修 / 选修 两条链接写死） ────────────────────────
MANDATORY_URL = "https://bjce.bjdj.gov.cn/#/course/courseResources?activedIndex=1&id=zhengzhililun"
MANDATORY_CHANNEL = "zhengzhililun"
OPTIONAL_URL = "https://bjce.bjdj.gov.cn/#/course/courseResources?activedIndex=4&id=zonghesuzhi"
OPTIONAL_CHANNEL = "zonghesuzhi"

# 网络波动自愈等待时长（秒）
RECOVERY_WAIT_SEC = 180
# 登录阶段等待时长（毫秒）
LOGIN_TIMEOUT_MS = 180000


class NoRemainingCourseError(Exception):
    """当前专题页面已无未完成课程。"""


class Shuake:
    def __init__(
        self,
        user: dict | None = None,
        mandatory_target: float = 0,
        optional_target: float = 0,
        log_cb=None,
        progress_cb=None,
        browser_pref: str | None = None,
        session=None,
        login_timeout_sec: float = 180.0,
        custom_topic: tuple[str, str] | None = None,
        custom_hours: float | None = None,
    ):
        """
        user: {"name": str, ...} 仅用于日志展示；登录态由 session / 浏览器决定
        mandatory_target: 目标必修学时（<=0 表示不刷必修）
        optional_target: 目标选修学时（<=0 表示不刷选修）
        log_cb: 日志回调函数 log_cb(str)，不传则 fallback 到 print
        progress_cb: 学时进度回调 progress_cb(mandatory: float, optional: float)
        browser_pref: 浏览器选择，None / "auto" 为自动探测，
                      也可以是 Playwright channel 名（chrome、msedge）或浏览器 exe 路径
        session: 已登录的 :class:`login.LoginSession`（由登录模块提供）。
                 传入时直接复用该浏览器窗口，不再自己启动浏览器、也不再尝试自动登录。
        login_timeout_sec: 未登录时等待用户手动登录的时长
        """
        self.user = user or {}
        self.mandatory_target = float(mandatory_target or 0)
        self.optional_target = float(optional_target or 0)
        self.browser_pref = browser_pref
        self.session = session
        self.custom_topic = custom_topic
        self.custom_hours = parse_topic_hours(custom_hours) if custom_topic else None
        self.login_timeout_sec = float(login_timeout_sec or 0)
        self._log = log_cb if log_cb else print
        self._progress_cb = progress_cb
        self._stop = False
        self._catalog = None
        self._attempted = {}

    def log(self, msg: str):
        self._log(msg)

    def stop(self):
        self._stop = True

    # ── 主流程 ────────────────────────────────────────────────────────────────
    async def start(self):
        if self.session is not None:
            # 复用登录模块打开的窗口：登录态保存在持久化用户目录里
            self._launched = None
            self.context = self.session.context
            self.page = self.session.page
            await self._wait_home_ready()
            await self._wait_login_ready(timeout_ms=int(self.login_timeout_sec * 1000))
            await self._main_loop()
            return

        # 未提供 session：自行启动一个临时浏览器（兼容旧用法 / 命令行调用）
        async with async_playwright() as playwright:
            self._launched = await launch_chromium(
                playwright,
                preferred=self.browser_pref,
                headless=False,
                args=['--mute-audio'],
                log=self.log,
            )
            self.browser = self._launched.browser
            self.context, self.page = await self._launched.open_page()

            try:
                await self._goto_with_retry("https://bjce.bjdj.gov.cn/#/")
                await self._wait_login_ready(timeout_ms=LOGIN_TIMEOUT_MS)
                await self._main_loop()
            finally:
                try:
                    await self._launched.close()
                except Exception:
                    pass

    async def _wait_home_ready(self):
        """确保当前页面在首页（登录模块可能停在登录弹窗或其它路由）。"""
        try:
            if not self.page.url.startswith(SITE_ORIGIN + "/"):
                await self._goto_with_retry("https://bjce.bjdj.gov.cn/#/")
        except Exception as exc:
            self.log(f"打开首页失败，稍后重试：{exc}")
        # 等标签页选择器生效，避免刷课开始时正好还在切换窗口
        await asyncio.sleep(1.5)

    async def _main_loop(self):
        """按目标学时在必修/选修之间自动切换，直到两类均达标或用户停止。"""
        if self._stop:
            return
        if self.custom_topic is not None:
            runner = self._run_class_topic if is_class_url(self.custom_topic[0]) else self._run_custom_topic
            if self.custom_hours is None:
                await runner(*self.custom_topic)
            else:
                await self._run_timed_topic(runner)
            return

        exhausted = set()
        while not self._stop:
            try:
                m, o = await self.check_user_core()
                targets = (
                    ("必修", m, self.mandatory_target, MANDATORY_URL, MANDATORY_CHANNEL),
                    ("选修", o, self.optional_target, OPTIONAL_URL, OPTIONAL_CHANNEL),
                )
                pending = [item for item in targets if item[1] < item[2]]
                if not pending:
                    self.log("必修 / 选修均已达标，任务完成。")
                    return
                task = next((item for item in pending if item[0] not in exhausted), None)
                if task is None:
                    self.log("剩余目标尚未达成，但没有可继续的新课程，请核对网页进度。")
                    return
                kind, progress, target, url, channel = task
                self.log(f"当前目标：{kind} {progress} / {target} 学时")
                if await self._run_one_course(url, channel) is None:
                    return
            except NoRemainingCourseError:
                exhausted.add(kind)
                self.log(f"专题「{kind}」下已无可继续的新课程。")
            except CourseListError as exc:
                self.log(str(exc))
                return
            except Exception as exc:
                await self._recover_after_error(exc)
        self.log("已手动停止刷课。")

    async def _run_timed_topic(self, runner):
        """Cap elapsed topic time after login, including playback and page changes."""
        home = self.page
        popups = []

        # Playwright 1.15 stores its wrapper on the callback. list.append
        # has no attribute storage and fails before a timed task can start.
        def track(popup):
            popups.append(popup)

        home.on("popup", track)
        task = asyncio.create_task(runner(*self.custom_topic))
        reached_limit = False
        try:
            done, _ = await asyncio.wait({task}, timeout=self.custom_hours * 3600)
            if done:
                await task
                return
            reached_limit = True
            active_player = self.page
            self._stop = True
        finally:
            try:
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                if reached_limit:
                    player_prefix = f"{SITE_ORIGIN}/#{PLAYER_ROUTE}?"
                    for popup in popups:
                        if popup is active_player and not popup.is_closed() and popup.url.startswith(player_prefix):
                            try:
                                await popup.close()
                            except Exception:
                                pass
                    if not home.is_closed() and home.url.startswith(player_prefix):
                        try:
                            await home.evaluate("document.querySelector('video')?.pause()")
                        except Exception:
                            pass
                    self.page = home
                    self.log(f"已运行 {self.custom_hours:g} 小时，专题任务已停止。")
            finally:
                home.remove_listener("popup", track)

    async def _run_custom_topic(self, url: str, channel_id: str):
        self.log(f"开始自定义专题：{channel_id}")
        while not self._stop:
            try:
                course_id = await self._run_one_course(url, channel_id)
            except CourseListError as exc:
                self.log(str(exc))
                return
            except NoRemainingCourseError:
                self.log("没有找到可继续的课程；可在专题页面核对进度。")
                return
            except Exception as exc:
                await self._recover_after_error(exc)
                continue
            if course_id is None:
                self.log("本专题未能继续，请检查专题页面后重试。")
                return
        self.log("已手动停止刷课。")

    async def _run_class_topic(self, url: str, class_id: str):
        """Navigate through the class UI. Never construct a player URL or replay a ticket."""
        page = self.page
        self.log("打开班级的「自学课程」列表…")
        stage = "打开班级详情"
        try:
            with ClassCourseList(page, class_id, self.log, lambda: self._stop) as courses:
                if self._stop:
                    return
                if not matches_class(page.url, class_id):
                    # The portal reuses the Vue component on a query-only change.
                    # Remount it so we cannot pick up another class's old cards.
                    changing_class = is_class_url(page.url)
                    await self._goto_with_retry(url)
                    if changing_class:
                        await page.reload(wait_until="domcontentloaded", timeout=30000)
                stage = "切换到「自学课程」"
                titles = await courses.wait()
                visited = set()
                unavailable = 0
                while titles and not self._stop:
                    if tuple(titles) in visited:
                        self.log("班级列表回到了已检查的页面，已停止以避免重复打开课程。")
                        return
                    visited.add(tuple(titles))
                    stage = "读取课程列表"
                    for index, title in enumerate(titles):
                        if self._stop or not matches_class(page.url, class_id):
                            return
                        # Re-resolve from the current DOM after each player closes.
                        card = courses.cards.nth(index)
                        info = await card.evaluate("""card => {
                            const title = card.querySelector('.iv-whole-title');
                            const progress = card.querySelector('.iv-option-text');
                            return [title && title.textContent.trim(), progress && progress.textContent];
                        }""", timeout=5000)
                        if not info[0]:
                            unavailable += 1
                            continue
                        if info[0] != title:
                            self.log("课程顺序已发生变化，已停止以免打开其他课程。请重新开始。")
                            return
                        progress = re.search(r"(\d+(?:\.\d+)?)\s*[%％]", info[1] or "")
                        if progress and float(progress.group(1)) >= 100:
                            continue
                        button = card.locator(
                            ".iv-whole-begin:visible:not(.iv-whole-disabled),"
                            ".iv-whole-continue:visible:not(.iv-whole-disabled)"
                        ).first
                        if not progress or not await button.count() or not await button.is_enabled():
                            unavailable += 1
                            continue
                        if not await self._play_class_card(page, button, class_id, title):
                            return
                    if not await courses.next_button.count():
                        if unavailable:
                            self.log(f"有 {unavailable} 门课程未开放或无法识别进度，已跳过。请核对班级权限和开课时间。")
                        self.log("已检查班级课程列表，学习进度以京网院页面为准。")
                        return
                    stage = "翻到下一页"
                    await courses.next_button.click(timeout=10000)
                    titles = await courses.wait(previous=titles, timeout=20)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Do not include Playwright error text: player URLs can contain temporary tickets.
            if page.is_closed():
                self.log(f"班级页面或浏览器已关闭，任务已停止（阶段：{stage}）。")
            else:
                self.log(f"{stage}失败（{type(exc).__name__}），班级页已保留。")
        finally:
            self.page = page

    async def _play_class_card(self, class_page, button, class_id: str, title: str) -> bool:
        return await self._play_from_button(class_page, button, title, class_id=class_id)

    async def _play_from_button(self, home, button, title, *, class_id=None, course_id=None, series=False):
        """Only manage a matching player opened by this click, never an arbitrary last tab."""
        player = None
        completed = False
        crashed = False
        stage = "打开播放器"
        source = "班级" if class_id else "专题"

        def on_crash(*_):
            nonlocal crashed
            crashed = True

        def matches(page):
            return not page.is_closed() and is_course_player(
                page.url, class_id=class_id, course_id=course_id
            )

        try:
            popups = []

            def track(popup):
                popups.append(popup)

            home.on("popup", track)
            try:
                await button.click(timeout=10000)
                deadline = time.monotonic() + 12
                while not self._stop and time.monotonic() < deadline:
                    if home.is_closed():
                        raise BrowserError("closed")
                    player = next((p for p in [*popups, home] if matches(p)), None)
                    if player is not None:
                        break
                    await asyncio.sleep(.1)
            finally:
                home.remove_listener("popup", track)
            if player is None:
                if not self._stop:
                    self.log(f"未检测到匹配的{source}课程播放器，请检查网页提示和浏览器弹窗。")
                return False

            self.page = player
            player.on("crash", on_crash)
            stage = "等待视频或小节列表"
            sections = "ul.iv-course-play-detail-menu-item > li"
            await player.wait_for_selector(sections if series else "video, " + sections, timeout=20000)
            self.log(f"打开{source}课程：《{title}》")
            stage = "播放或切换小节"
            if series or await player.locator(sections).count() > 1:
                completed = await self._play_series_sections()
            else:
                completed = await self._monitor_course_progress(title)
            if not completed and not self._stop:
                self.log(f"《{title}》未确认播放结束，播放器保留，方便检查。")
            return completed and not self._stop
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if home.is_closed():
                self.log(f"{source}页面或浏览器已关闭，无法继续下一课。请重新打开后按网页进度接着学。")
            elif crashed:
                self.log("浏览器报告播放器标签页崩溃，未把该课标为完成。")
            elif player and player.is_closed():
                self.log("播放器标签页在播完前关闭，未把该课标为完成。")
            else:
                kind = "超时" if isinstance(exc, BrowserTimeout) else type(exc).__name__
                self.log(f"课程中断（阶段：{stage}，{kind}）。保留仍打开的页面，方便检查。")
            return False
        finally:
            self.page = home
            if player and not player.is_closed():
                player.remove_listener("crash", on_crash)
                if (completed or self._stop) and matches(player):
                    try:
                        if player is not home:
                            await player.close()
                        elif self._stop:
                            await player.evaluate("document.querySelector('video')?.pause()")
                        else:
                            await home.go_back(wait_until="domcontentloaded", timeout=15000)
                            self._catalog = None
                    except BrowserError:
                        self.log("无法自动返回课程列表，请检查浏览器窗口。")

    # ── 登录 / 页面就绪 ───────────────────────────────────────────────────────
    async def _wait_login_ready(self, timeout_ms: int = 180000):
        """等待页面进入已登录状态。

        判定顺序：
        1. 学时区域 ``div.iv-row-left-bottom-div2`` 出现（已登录首页特征）；
        2. 站内"当前用户"接口返回有效用户（兼容页面结构变化）。
        未登录时给出提示，等待用户在浏览器窗口中手动完成登录（扫码 / 账号密码）。
        """
        start = time.monotonic()
        notice_at = 0.0
        captcha_noticed = False
        while not self._stop and (time.monotonic() - start) * 1000 < timeout_ms:
            score_block = await self.page.query_selector("div.iv-row-left-bottom-div2")
            if score_block:
                return

            if await self._page_logged_in():
                return

            captcha_input = await self.page.query_selector('input[placeholder*="验证码"]')
            captcha_img = await self.page.query_selector("img[src*='captcha'], img[alt*='验证码']")
            if (captcha_input or captcha_img) and not captcha_noticed:
                self.log("检测到验证码，请在浏览器中手动完成验证码后继续。")
                captcha_noticed = True

            if time.monotonic() - start > 15 and time.monotonic() - notice_at > 60:
                self.log("尚未登录：请在已打开的浏览器窗口中扫码或输入账号密码完成登录，程序会自动继续。")
                notice_at = time.monotonic()

            await asyncio.sleep(2)

        if self._stop:
            return
        raise TimeoutError("等待登录超时，请重新登录后再开始刷课。")

    async def _page_logged_in(self) -> bool:
        """用站内接口判断当前页面是否已登录（不依赖具体 DOM 结构）。"""
        try:
            result = await self.page.evaluate(
                """async () => {
                    try {
                        const r = await fetch('/api-ouser/portal/user/getCurrentUser?lang=zh_CN', {
                            headers: {accept: 'application/json, text/plain, */*', terminal: 'pc'},
                            credentials: 'include',
                            cache: 'no-store',
                        });
                        if (!r.ok) return false;
                        const j = await r.json();
                        const d = (j && j.data) || {};
                        return !!(d.name || d.userName);
                    } catch (e) { return false; }
                }"""
            )
            return bool(result)
        except Exception:
            return False

    async def _goto_with_retry(self, url: str):
        try:
            await self.page.goto(url, timeout=90000, wait_until="domcontentloaded")
            return
        except Exception:
            pass
        await self.page.goto(url, timeout=90000, wait_until="domcontentloaded")

    async def login(self):
        """兼容旧流程：按账号密码自动登录。

        注意：新的登录模块走"用户手动登录 + 持久化用户目录"，
        正常不会再调用这里；仅在直接使用 :class:`Shuake` 且传入了
        ``user['username']`` / ``user['password']`` 时才会尝试。
        """
        selected_user = self.user or {}
        username = (selected_user.get("username") or "").strip()
        password = (selected_user.get("password") or "").strip()
        if not username or not password:
            raise ValueError("未提供账号密码；请先在界面上完成登录，或补全账号信息。")

        self.log(f"正在登录用户：{selected_user.get('name') or username}")

        try:
            await self.page.wait_for_load_state('domcontentloaded')

            login_button = await self.page.wait_for_selector('//span[text()="请登录"]', timeout=LOGIN_TIMEOUT_MS)
            await login_button.click()

            await self.page.wait_for_load_state('domcontentloaded')

            login_option = await self.page.wait_for_selector('//div[text()="登录"]', timeout=LOGIN_TIMEOUT_MS)
            await login_option.click()

            username_input = await self.page.wait_for_selector('[placeholder="请输入账号"]', timeout=LOGIN_TIMEOUT_MS)
            if username_input:
                await username_input.fill(username)
            else:
                self.log("用户名输入框未找到，请检查选择器。")
                return

            password_input = await self.page.wait_for_selector('[placeholder="请输入密码"]', timeout=LOGIN_TIMEOUT_MS)
            if password_input:
                await password_input.fill(password)
            else:
                self.log("密码输入框未找到，请检查选择器。")
                return

            wxlogin_button = await self.page.wait_for_selector('//span[text()="微信认证登录"]', timeout=LOGIN_TIMEOUT_MS)
            await wxlogin_button.click()
            self.log(f"用户 {selected_user.get('name') or username} 登录成功！")

        except Exception as e:
            self.log(f"登录过程中发生错误：{e}")
            raise

    # ── 学时查询 ──────────────────────────────────────────────────────────────
    async def check_user_core(self) -> tuple[float, float]:
        """读取首页必修/选修已学学时，返回 (mandatory, optional)。"""
        # 为了每次都能读到最新值，强制回到首页
        await self._goto_with_retry("https://bjce.bjdj.gov.cn/#/")
        await self.page.wait_for_load_state('load')

        # Do not treat an absent value (or a CSS change) as zero hours.
        handle = await self.page.wait_for_function(r"""() => {
            const values = ['.iv-row-left-bottom-div2', '.iv-row-left-bottom-div3'].map(selector => {
                const el = document.querySelector(selector + ' p:first-child span:first-child');
                return el && el.textContent.trim();
            });
            return values.every(v => v && /^\d+(?:\.\d+)?$/.test(v)) && values.map(Number);
        }""", timeout=30000)
        try:
            mandatory, optional = await handle.json_value()
        finally:
            await handle.dispose()

        self.log(f"已学学时：必修 {mandatory} / 选修 {optional}")
        if self._progress_cb:
            self._progress_cb(mandatory, optional)
        return mandatory, optional

    # ── 刷课（每次只刷一门后返回，由外层决定切换） ────────────────────────────
    async def _get_course_link(self, url: str, channel_id: str):
        if self.page.url != url or self._catalog is None or self._catalog.channel_id != channel_id:
            self._catalog = None
            if self.page.url != url:
                switching = self.page.url.startswith(SITE_ORIGIN + "/#/course/courseResources?")
                await self._goto_with_retry(url)
                if switching:
                    await self.page.reload(wait_until="domcontentloaded", timeout=30000)
            self._catalog = TopicCatalog(self.page, channel_id)
        return await self._catalog.available(self._attempted.setdefault(channel_id, set()))

    async def _run_one_course(self, url: str, channel_id: str):
        """Attempt at most one new course. A missing player or interruption stops this run."""
        attempted = self._attempted.setdefault(channel_id, set())
        remaining = await self._get_course_link(url, channel_id)
        course = next((c for c in remaining if c.get("id") and c["id"] not in attempted), None)
        if course is None:
            raise NoRemainingCourseError()
        title = course["name"]
        self.log(f"尝试进入课程：《{title}》，进度：{(course.get('progress') or 0):.1%}")
        if self._stop or not await self._play_topic_course(course):
            self.log(f"《{title}》未确认播放结束，已停止。")
            return None
        attempted.add(course["id"])
        return course["id"]

    async def _play_topic_course(self, course):
        # Do not interpolate untrusted titles into CSS. Use the exact position
        # in the verified response, including when two courses share a name.
        course_name = course["name"]
        item = self.page.locator(ROWS).nth(course["index"])
        name = await item.locator(".iv-zhezhao-courseName").first.text_content(timeout=5000)
        if not name or name.strip() != course_name:
            self.log("课程列表发生变化，请刷新后重试。")
            return False
        await item.hover(timeout=5000)
        button = item.locator(
            'span:visible:text-is("开始学习"), span:visible:text-is("继续学习")'
        ).first
        return await self._play_from_button(
            self.page, button, course_name, course_id=course["id"], series=str(course.get("setType")) == "3"
        )

    async def _play_series_sections(self):
        # The site can replace every row and advance automatically at the end
        # of an episode. Resolve each row afresh and don't replay the active one.
        rows = self.page.locator("ul.iv-course-play-detail-menu-item > li")
        sections = await rows.evaluate_all(r"""rows => rows.map(row => {
            const label = row.querySelector('.iv-course-play-detail-menu-title');
            const percent = row.querySelector('.ivu-chart-circle-inner span');
            const match = percent && percent.textContent.match(/(\d+(?:\.\d+)?)\s*[%％]/);
            return {title: label && (label.title || label.textContent.trim()),
                    done: !!match && Number(match[1]) >= 100};
        })""")
        if not sections:
            self.log("未能读取系列课程的小节列表。")
            return False
        for index, section in enumerate(sections):
            if self._stop:
                return False
            if section["done"]:
                continue
            title = section["title"] or f"第 {index + 1} 节"
            row = rows.nth(index)
            if not await row.evaluate("row => row.classList.contains('iv-c-p-active')", timeout=5000):
                await row.click(timeout=10000)
            ready = await self.page.wait_for_function(
                """i => {
                    const rows = document.querySelectorAll('ul.iv-course-play-detail-menu-item > li');
                    const video = document.querySelector('video');
                    return rows[i] && rows[i].classList.contains('iv-c-p-active') && video && !video.ended;
                }""", arg=index, timeout=20000
            )
            await ready.dispose()
            self.log(f"开始学习小节课：{title}")
            if not await self._monitor_course_progress(title):
                return False
        if self._stop:
            return False
        self.log("系列课程播放结束。")
        return True

    async def _monitor_course_progress(self, course_name):
        """Observe native playback. Pause, timeout and 99% are not proof of completion."""
        self.log("监控播放状态中...")
        last_activity = last_progress = time.monotonic()
        position = None
        while not self._stop:
            # Capture ended even if the site immediately replaces the video
            # while advancing to the next section. Detach on every timeout.
            state = await self.page.evaluate("""() => {
                const video = document.querySelector('video');
                if (!video) return null;
                const read = () => ({ended: video.ended, paused: video.paused,
                                      position: video.currentTime, error: !!video.error});
                if (video.ended || video.error || video.paused) return read();
                return new Promise(resolve => {
                    const finish = event => {
                        clearTimeout(timer);
                        video.removeEventListener('ended', finish, true);
                        resolve(event ? {ended: true} : read());
                    };
                    const timer = setTimeout(finish, 3000);
                    video.addEventListener('ended', finish, true);
                });
            }""")
            now = time.monotonic()
            if state and state["ended"]:
                self.log(f"《{course_name}》播放结束。学习进度以网站记录为准。")
                # Leave the page alive for the player's own final update.
                await asyncio.sleep(1)
                return not self._stop
            if state and state["error"]:
                self.log("播放器报告视频加载失败，未确认课程播放完成。")
                return False
            if state and state["position"] != position:
                position = state["position"]
                last_progress = now
            if now - last_progress >= 180:
                self.log("视频连续 3 分钟没有进展，请检查网络或网页提示。")
                return False
            if state and state["paused"]:
                play = self.page.locator("xg-start.xgplayer-start:visible").first
                if await play.count():
                    await play.click(timeout=5000)
                    self.log("视频已暂停，已点击播放按钮。")
            if now - last_activity >= 1500:
                await self._simulate_user_activity()
                last_activity = now
            if not state or state["paused"]:
                await asyncio.sleep(3)
        return False

    async def _simulate_user_activity(self):
        activity_type = random.choice(["mouse_move", "scroll"])

        if activity_type == "mouse_move":
            x, y = random.randint(10, 50), random.randint(10, 50)
            await self.page.mouse.move(x, y)
            self.log(f"模拟鼠标移动到 ({x}, {y})")
        elif activity_type == "scroll":
            scroll_distance = random.randint(-10, 10)
            await self.page.evaluate(f"window.scrollBy(0, {scroll_distance})")
            self.log(f"模拟页面滚动：滚动距离 {scroll_distance}")

    # ── 网络自愈 ──────────────────────────────────────────────────────────────
    async def _recover_after_error(self, e: Exception):
        if self._stop or self.page.is_closed():
            self._stop = True
            self.log("任务已停止或浏览器已关闭。")
            return
        self.log(f"遇到异常（{type(e).__name__}）。")
        self.log(f"将于 {RECOVERY_WAIT_SEC} 秒后刷新页面重试。")

        # 每 30 秒打印一次倒计时，期间响应 _stop
        waited = 0
        while waited < RECOVERY_WAIT_SEC:
            if self._stop:
                return
            await asyncio.sleep(1)
            waited += 1
            if waited % 30 == 0 and waited < RECOVERY_WAIT_SEC:
                self.log(f"恢复倒计时：还剩 {RECOVERY_WAIT_SEC - waited} 秒...")

        # Only the click handler owns a player. Recovery never closes other tabs.
        self._catalog = None
        if self._stop or self.page.is_closed():
            self._stop = True
            return

        try:
            await self.page.reload(timeout=90000, wait_until="domcontentloaded")
            self.log("页面已刷新，继续学习。")
        except Exception:
            try:
                await self._goto_with_retry("https://bjce.bjdj.gov.cn/#/")
                self.log("已重新打开首页，继续学习。")
            except Exception as e2:
                self.log(f"恢复时仍失败（{type(e2).__name__}），将在下轮继续尝试。")
