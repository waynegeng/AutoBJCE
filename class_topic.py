"""Read only the requested class's visible course list. Compatible with Playwright 1.15."""
from __future__ import annotations

import asyncio
import time
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import TimeoutError as BrowserTimeout

from custom_topic import SITE_ORIGIN, CLASS_ROUTE


# The tab exists before classInfo. The portal initially renders notices, then
# sets the active tab to Detail (ClassCourse for historical classes). Clicking
# during that gap issues an unscoped request and the pending reset hides it.
_CARDS = ".iv-classList-content .iv-whole"
_TABS = (
    '.iv-cd-content-left .iv-tab-top .iv-tab-li:visible:text-is("自学课程")',
    '.iv-tab-top :visible:text-is("自学课程"), [role="tab"]:visible:text-is("自学课程"), '
    'nav :visible:text-is("自学课程"), button:visible:text-is("自学课程")',
)
_NEXT = ".iv-classList-footer .ivu-page-next:visible:not(.ivu-page-disabled):not([disabled]):not([aria-disabled=true])"

# Read the active panel, heading and *visible* rows together, including during
# Vue re-renders. An empty class renders an illustration, not a text message.
_READ_LIST = r"""selector => {
    const visible = el => {
        if (!el || !el.isConnected || getComputedStyle(el).visibility === 'hidden') return false;
        const box = el.getBoundingClientRect();
        return box.width > 0 && box.height > 0;
    };
    const cards = Array.from(document.querySelectorAll(selector)).filter(visible);
    const find = selector => Array.from(document.querySelectorAll(selector)).find(visible);
    const header = document.querySelector('.iv-classDetail-header-left-text .iv-fs-20');
    const detail = find('.iv-cd-detail');
    // Comma-separated selectors return the first match in document order.
    // An unrelated selected tab in the site header must not win over this class.
    const active = find('.iv-cd-content-left .iv-tab-top .active-li')
        || find('.iv-tab-top .active-li') || find('[role=tab][aria-selected=true]');
    const panel = find('.iv-classList-content');
    const selected = !!(active && active.textContent.trim() === '自学课程');
    const empty = panel && (Array.from(panel.querySelectorAll('h1.iv-text-center > img, .ivu-empty')).some(visible)
        || /^暂无(?:数据|课程|可学课程|自学课程)$/.test(panel.innerText.trim()));
    return {
        pending: !!(header && !header.textContent.trim() && !detail),
        selected: selected,
        panel: !!panel && !detail && !active,
        empty: !!empty && (!active || selected),
        titles: active && !selected ? [] : cards.map(row =>
            (row.querySelector('.iv-whole-title') || row).textContent.trim())
    };
}"""


def matches_class(url: str, class_id: str) -> bool:
    parts = urlsplit(url)
    route, _, query = parts.fragment.partition("?")
    return (url.startswith(SITE_ORIGIN + "/#") and route == CLASS_ROUTE
            and parse_qs(query, keep_blank_values=True).get("classID") == [class_id])


class ClassCourseList:
    def __init__(self, page, class_id, log, stopped):
        self.page = page
        self.class_id = class_id
        self.log = log
        self.stopped = stopped
        self.cards = page.locator(_CARDS + ":visible")
        self.next_button = page.locator(_NEXT).first
        self.error = None

    def _request_kind(self, request):
        if request.method != "GET" or not request.url.startswith(SITE_ORIGIN + "/"):
            return None
        parts = urlsplit(request.url)
        if parts.path == "/api-classes/portal/trainingclassonline/" + self.class_id:
            return "班级资料"
        if (parts.path == "/api-classes/portal/onlineCourse"
                and parse_qs(parts.query).get("searchClassID") == [self.class_id]):
            return "自学课程列表"
        return None

    def __enter__(self):
        def response_received(response):
            kind = self._request_kind(response.request)
            if kind and response.status >= 400:
                reason = "请重新登录" if response.status == 401 else (
                    "请核对账号和班级权限" if response.status == 403 else "请稍后重试")
                self.error = f"{kind}加载失败（HTTP {response.status}），{reason}。"

        def request_failed(request):
            kind = self._request_kind(request)
            if kind and "ABORTED" not in (request.failure or ""):
                self.error = f"{kind}请求失败，请检查网络后重试。"

        self._listeners = [("response", response_received), ("requestfailed", request_failed)]
        for event, handler in self._listeners:
            self.page.on(event, handler)
        return self

    def __exit__(self, *_):
        for event, handler in self._listeners:
            self.page.remove_listener(event, handler)

    async def wait(self, previous=None, timeout=35):
        """Wait for initial cards or a genuinely new page, without re-clicking a loading tab."""
        deadline = time.monotonic() + timeout
        attempts = 0
        retry_after = 0
        notice = False
        state = {}
        candidate = None
        while not self.stopped() and time.monotonic() < deadline:
            if not matches_class(self.page.url, self.class_id):
                self.log("已离开目标班级，任务已停止。请确认登录状态和班级链接。")
                return None
            # A selector handle obtained before a Vue update can still contain
            # detached cards when read. Query and read the live DOM in one call.
            state = await self.page.evaluate(_READ_LIST, _CARDS)
            titles = state["titles"]
            if not state["pending"] and titles and titles != previous:
                # During a page change Vue may recycle the first rows before
                # deleting the tail. Confirm the new sequence on the next poll.
                if previous is None or titles == candidate:
                    self.log(f"已读取本页 {len(titles)} 门自学课程。")
                    return titles
                candidate = titles
            else:
                candidate = None
            if self.error:
                self.log(self.error)
                return None
            if state["pending"]:
                if not notice:
                    self.log("正在加载班级资料，稍后切换到「自学课程」。")
                    notice = True
            elif state["empty"]:
                self.log("当前班级的「自学课程」列表为空，请核对班级和开课时间。")
                return None
            elif (previous is None and not state["selected"] and not state["panel"]
                  and attempts < 3 and time.monotonic() >= retry_after):
                for selector in _TABS:
                    tab = self.page.locator(selector).first
                    if not await tab.count():
                        continue
                    attempts += 1
                    try:
                        await tab.click(timeout=3000)
                        if attempts == 1:
                            self.log("已点击「自学课程」，等待课程列表显示。")
                        else:
                            self.log("页面未保持在课程列表，已重新点击「自学课程」。")
                    except BrowserTimeout:
                        self.log("无法点击「自学课程」，请检查是否有弹窗遮挡。")
                    retry_after = time.monotonic() + 1
                    break
            await asyncio.sleep(0.2)

        if not self.stopped():
            if previous is not None:
                reason = "翻页后没有读到新的课程"
            elif state.get("pending"):
                reason = "班级资料未加载完成"
            elif state.get("selected") or state.get("panel"):
                reason = "已进入「自学课程」，但未能读取课程列表"
            else:
                reason = "未能切换到「自学课程」"
            self.log(f"{reason}。已保留班级页，请检查网络、班级权限或页面提示后重试。")
        return None
