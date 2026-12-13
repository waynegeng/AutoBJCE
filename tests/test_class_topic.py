import os
import unittest
from unittest.mock import AsyncMock

from playwright.async_api import Error as BrowserError, async_playwright

from custom_topic import is_class_player, is_class_url, parse_topic_url
from Shuake import Shuake


CLASS_ID = "11111111-1111-4111-8111-111111111111"
ORIGIN = "https://bjce.bjdj.gov.cn"
CLASS_URL = f"{ORIGIN}/#/class/class-detail?classID={CLASS_ID}"


class ClassLinkTests(unittest.TestCase):
    def test_accept_class_link_and_drop_extra_parameters(self):
        self.assertEqual(parse_topic_url(CLASS_URL + "&ticket=example"), (CLASS_URL, CLASS_ID))
        self.assertTrue(is_class_url(CLASS_URL))

    def test_reject_player_link_wrong_host_invalid_or_duplicate_class(self):
        for url in (f"{ORIGIN}/#/course/coursePlay?classID={CLASS_ID}",
                    CLASS_URL.replace("bjce.bjdj.gov.cn", "other.example"),
                    CLASS_URL.replace(CLASS_ID, "bad"),
                    CLASS_URL + f"&classID={CLASS_ID}"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                parse_topic_url(url)

    def test_player_must_be_related(self):
        p = f"{ORIGIN}/#/course/coursePlay?classID={CLASS_ID}&courseID=local-test"
        self.assertTrue(is_class_player(p, CLASS_ID))
        self.assertFalse(is_class_player(p, "other"))
        self.assertFalse(is_class_player(p.replace("bjce.bjdj.gov.cn", "other.example"), CLASS_ID))
        self.assertFalse(is_class_player(p + "&courseID=extra", CLASS_ID))


PAGE_HTML = """
<!doctype html><meta charset="utf-8">
<nav><button>班级简介</button><button id="tab"><span>自学课程</span></button></nav>
<div class="iv-classDetail-content">
  <div id="mount"><div class="iv-classList-content" hidden>
    <div class="iv-whole uit-data-list">隐藏的旧课程</div>
  </div></div>
</div>
<script>
const testClass = new URLSearchParams(location.hash.split('?')[1]).get('classID');
if (location.hash.startsWith('#/course/coursePlay?')) {
  document.body.innerHTML = '<video controls></video>';
} else {
  const card = (name, progress, flags) => '<div class="iv-whole uit-data-list">' +
    '<p class="iv-whole-title">' + name + '</p><div class="iv-option-text">' +
    '已学习' + progress + '%</div><button class="uit-click-list ' + flags +
    '" onclick="openCourse(this)">' + '开始学习</button></div>';
  const render = (n) => {
    document.querySelector('#mount').innerHTML = '<div class="iv-classList-content">' +
      (n === 1 ? card('已学课程',100,'iv-whole-begin') +
        card('不可学课程',20,'iv-whole-begin iv-whole-disabled') +
        card('第一门课程',0,'iv-whole-begin') + card('同页下一门',20,'iv-whole-continue') : card('第二页课程',20,'iv-whole-continue')) +
      '</div><div class="iv-classList-footer"><button id="next" class="ivu-page-next' +
      (n === 2 ? ' ivu-page-disabled' : '') + '">下一页</button></div>';
    document.querySelector('#next').onclick = async () => {
      await (await fetch('/api-classes/portal/onlineCourse?currentPage=2')).text();
      render(2);
    };
  };
  window.openCourse = (btn) => {
    const title = btn.closest('.iv-whole').querySelector('.iv-whole-title').textContent;
    window.open('/#/course/coursePlay?classID=' + testClass + '&courseID=' +
                encodeURIComponent(title) + '&ticket=synthetic-only');
  };
  document.querySelector('#tab').onclick = () => render(1);
}
</script>
"""


@unittest.skipUnless(os.environ.get("BJCE_TEST_CHROMIUM"), "set BJCE_TEST_CHROMIUM for offline browser tests")
class ClassBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_class_tab_popup_progress_and_pager(self):
        await self._exercise_fixture("complete")

    async def test_class_player_closes_while_class_remains(self):
        await self._exercise_fixture("player")

    async def test_browser_disconnect_stops_without_wrong_completion(self):
        await self._exercise_fixture("browser")

    async def test_player_error_preserves_window_for_manual_check(self):
        await self._exercise_fixture("error")

    async def _exercise_fixture(self, mode):
        logs = []
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=os.environ["BJCE_TEST_CHROMIUM"], headless=True,
                args=["--no-sandbox"],
            )
            try:
                context = await browser.new_context()
                async def fulfill(route):
                    if "/api-classes/portal/onlineCourse?" in route.request.url:
                        await route.fulfill(status=200, body="{}")
                    else:
                        await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=PAGE_HTML)
                await context.route("**/*", fulfill)
                page = await context.new_page()
                runner = Shuake(custom_topic=(CLASS_URL, CLASS_ID), log_cb=logs.append)
                runner.page = page
                runner.context = context
                async def complete_and_rerender(*args, **kwargs):
                    if mode == "player":
                        await runner.page.close()
                        raise BrowserError("closed synthetic-only")
                    if mode == "browser":
                        await context.close()
                        raise BrowserError("closed synthetic-only")
                    if mode == "error":
                        raise BrowserError("temporary diagnostic synthetic-only")
                    await page.evaluate("""() => {
                      const list = document.querySelector('.iv-classList-content');
                      list.replaceWith(list.cloneNode(true));
                    }""")
                    return True

                runner._monitor_course_progress = AsyncMock(side_effect=complete_and_rerender)
                runner.check_user_core = AsyncMock()
                await runner._main_loop()
                self.assertIn("已点击「自学课程」", "\n".join(logs))
                if mode == "complete":
                    expected = [("第一门课程",), ("同页下一门",), ("第二页课程",)]
                    self.assertEqual(context.pages, [page])
                else:
                    expected = [("第一门课程",)]
                    messages = {"player": "播放器标签页在播完前关闭",
                                "browser": "班级页面或浏览器已关闭",
                                "error": "阶段：播放或切换小节"}
                    self.assertIn(messages[mode], "\n".join(logs))
                    if mode == "error":
                        self.assertEqual(len(context.pages), 2)
                    elif mode == "player":
                        self.assertEqual(context.pages, [page])
                self.assertEqual([c.args for c in runner._monitor_course_progress.await_args_list],
                                 expected, logs)
                runner.check_user_core.assert_not_awaited()
                self.assertFalse(any("synthetic-only" in line for line in logs))
            finally:
                await browser.close()
