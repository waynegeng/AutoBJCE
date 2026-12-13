"""Offline regression tests for the class-info/initial-tab race (no credentials)."""
import asyncio
import os
import unittest
from unittest.mock import AsyncMock

from playwright.async_api import async_playwright

from class_topic import ClassCourseList, matches_class
from Shuake import Shuake


CLASS_ID = "11111111-1111-4111-8111-111111111111"
OTHER_ID = "22222222-2222-4222-8222-222222222222"
URL = "https://bjce.bjdj.gov.cn/#/class/class-detail?classID=" + CLASS_ID
HTML = """
<!doctype html><meta charset="utf-8">
<div onclick="window.wrong=true">自学课程</div>
<div class="iv-classDetail-header-left-text"><div class="iv-fs-20" id="heading"></div></div>
<div class="iv-classDetail-content"><div class="iv-cd-content-left">
  <div class="iv-tab-top"><ul><li id="intro" class="iv-tab-li active-li">班级简介</li>
  <li id="target" class="iv-tab-li">自学课程</li></ul></div>
  <div id="bodyPane">班级公告</div>
  <div hidden class="iv-classList-content"><div class="iv-whole">过期课程</div></div>
</div></div>
<script>
const course = '<div class="iv-classList-content"><div class="iv-whole uit-data-list">' +
 '<p class="iv-whole-title"><a>本班课程</a></p><div class="iv-option-text">已学习 3%</div>' +
 '<span class="iv-whole-begin">开始学习</span></div></div>';
window.clicks = [];
window.wrong = false;
const thisClass = new URLSearchParams(location.hash.split('?')[1]).get("classID");
const mode = "MODE";
if (mode === "otherTabs") {
  document.body.insertAdjacentHTML("afterbegin", '<div role="tab" aria-selected="true">站点导航</div>');
}
function select(tab) {
  intro.classList.toggle('active-li', tab === intro);
  target.classList.toggle('active-li', tab === target);
}
function showDetail() {
  heading.textContent = '测试班级';
  select(intro);
  bodyPane.innerHTML = '<div class="iv-cd-detail">班级简介</div>';
}
target.onclick = async () => {
  clicks.push(!!heading.textContent);
  select(target);
  bodyPane.innerHTML = '<div class="iv-classList-content">加载中</div>';
  if (mode === 'reset' && clicks.length === 1) {
    setTimeout(showDetail, 250);
    return;
  }
  if (mode === 'blocked' || mode === 'failed') {
    await fetch('/api-classes/portal/onlineCourse?searchClassID=' + thisClass + '&ticket=private-fixture').catch(()=>{});
    return;
  }
  if (mode === 'empty') {
    bodyPane.innerHTML = '<div class="iv-classList-content"><h1 class="iv-text-center">' +
      '<img alt="空" width="12" height="12"></h1></div>';
    return;
  }
  setTimeout(() => bodyPane.innerHTML = course, mode === 'slow' ? 1300 : 20);
};
if (mode === 'delayed') {
  // The initial click would select a list without a class ID. It is then
  // replaced by the default detail tab as the class response arrives.
  setTimeout(showDetail, 800);
} else if (mode === 'ready') {
  heading.textContent = '历史班级';
  select(target);
  bodyPane.innerHTML = course;
} else if (mode !== 'pending') {
  showDetail();
}
</script>
"""


class ClassMatchTests(unittest.TestCase):
    def test_exact_destination(self):
        self.assertTrue(matches_class(URL + "&tab=x", CLASS_ID))
        self.assertFalse(matches_class(URL, OTHER_ID))
        self.assertFalse(matches_class(URL + "&classID=", CLASS_ID))
        self.assertFalse(matches_class(URL.replace(".cn/", ".cn.invalid/"), CLASS_ID))


@unittest.skipUnless(os.environ.get("BJCE_TEST_CHROMIUM"), "local Chromium required")
class NavigationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pw = await async_playwright().start()
        self.browser = await self.pw.chromium.launch(
            executable_path=os.environ["BJCE_TEST_CHROMIUM"], headless=True)
        self.context = await self.browser.new_context()
        self.page = await self.context.new_page()
        self.logs = []

        async def serve(route):
            if "/onlineCourse?" in route.request.url:
                if self.mode == "failed":
                    await route.abort()
                else:
                    await route.fulfill(status=403, body="private-fixture")
                return
            await route.fulfill(content_type="text/html; charset=utf-8",
                                body=HTML.replace("MODE", self.mode))

        await self.context.route("**/*", serve)

    async def asyncTearDown(self):
        await self.browser.close()
        await self.pw.stop()

    async def run_case(self, mode, expected_clicks, plays=True):
        self.mode = mode
        runner = Shuake(custom_topic=(URL, CLASS_ID), log_cb=self.logs.append)
        runner.page = self.page
        runner._play_class_card = AsyncMock(return_value=True)
        await asyncio.wait_for(runner._main_loop(), 7)
        self.assertFalse(await self.page.evaluate("window.wrong"))
        self.assertEqual(await self.page.evaluate("window.clicks"), expected_clicks, self.logs)
        self.assertEqual(runner._play_class_card.await_count, int(plays), self.logs)
        if plays:
            self.assertEqual(runner._play_class_card.await_args.args[2:], (CLASS_ID, "本班课程"))
        self.assertNotIn("private-fixture", "".join(self.logs))

    async def test_waits_for_initial_class_id_before_clicking(self):
        await self.run_case("delayed", [True])

    async def test_reselects_when_site_resets_to_detail(self):
        await self.run_case("reset", [True, True])

    async def test_site_navigation_tab_does_not_hide_the_selected_class_tab(self):
        await self.run_case("otherTabs", [True])

    async def test_does_not_click_an_already_open_list(self):
        await self.run_case("ready", [])

    async def test_does_not_reclick_while_loading(self):
        await self.run_case("slow", [True])

    async def test_real_empty_illustration_is_not_a_timeout(self):
        await self.run_case("empty", [True], False)
        self.assertIn("列表为空", "".join(self.logs))

    async def test_forbidden_and_failed_requests_are_distinct(self):
        await self.run_case("blocked", [True], False)
        self.assertIn("HTTP 403", "".join(self.logs))
        self.logs.clear()
        await self.page.goto("about:blank")
        await self.run_case("failed", [True], False)
        self.assertIn("请求失败", "".join(self.logs))

    async def test_stop_during_class_load_and_missing_class_data(self):
        self.mode = "pending"
        await self.page.goto(URL)
        stopped = asyncio.Event()
        with ClassCourseList(self.page, CLASS_ID, self.logs.append, stopped.is_set) as courses:
            self.assertIsNone(await courses.wait(timeout=0.35))
            self.assertIn("班级资料未加载完成", "".join(self.logs))
            self.logs.clear()
            task = asyncio.create_task(courses.wait())
            await asyncio.sleep(.1)
            stopped.set()
            self.assertIsNone(await asyncio.wait_for(task, 1))
        self.assertEqual(await self.page.evaluate("window.clicks"), [])
        self.assertNotIn("重试", "".join(self.logs))

    async def test_short_last_page_does_not_keep_previous_rows(self):
        self.mode = "ready"
        await self.page.goto(URL)
        previous = ["一", "二", "三", "四", "五"]
        # A short page can reuse the first rows before the remaining nodes
        # from the previous page are removed. Never return a mixed snapshot.
        await self.page.evaluate("""() => {
            const panel = document.querySelector('#bodyPane .iv-classList-content');
            const row = panel.querySelector('.iv-whole');
            panel.textContent = '';
            for (const title of ['六', '七', '三', '四', '五']) {
                const copy = row.cloneNode(true);
                copy.querySelector('.iv-whole-title').textContent = title;
                panel.appendChild(copy);
            }
            setTimeout(() => {
                while (panel.children.length > 2) panel.lastElementChild.remove();
            }, 140);
        }""")
        with ClassCourseList(self.page, CLASS_ID, self.logs.append, lambda: False) as courses:
            titles = await courses.wait(previous=previous, timeout=3)
        self.assertEqual(titles, ["六", "七"])
        self.assertEqual(self.logs, ["已读取本页 2 门自学课程。"])

    async def test_other_class_component_must_be_remounted(self):
        self.mode = "ready"
        await self.page.goto(URL.replace(CLASS_ID, OTHER_ID))
        await self.run_case("reset", [True, True])
        self.assertEqual(await self.page.evaluate("thisClass"), CLASS_ID)
