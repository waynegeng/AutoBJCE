import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

from playwright.async_api import async_playwright

from custom_topic import SITE_ORIGIN, is_course_player
from getcourseid import CourseListError, parse_courses
from Shuake import MANDATORY_CHANNEL, MANDATORY_URL, NoRemainingCourseError, Shuake


def course(cid, title, progress=0, **fields):
    return dict(courseID=cid, courseName=title, learningProgress=progress, setType=1, **fields)


class CourseDataTests(unittest.TestCase):
    def test_incomplete_and_passed_courses(self):
        rows = [course("a", "passed", .2, passState=1), course("b", "done", "1"),
                course("c", "unpassed", ".90", passState=0),
                course("d", "partial", None, userCourse={"learningProgress": .45})]
        actual = parse_courses({"code": 2000, "data": rows})
        self.assertEqual([(c["id"], c["index"], c["progress"]) for c in actual],
                         [("c", 2, .9), ("d", 3, .45)])
        self.assertEqual(parse_courses({"data": []}), [])

    def test_bad_responses_are_not_empty_lists(self):
        for payload in (None, {}, {"code": 401, "data": []}, {"success": False, "data": []},
                        {"data": [{}]}, {"data": [course("1", "bad", "nan")]},
                        {"data": [course("2", "bad", "n/a")]}):
            with self.subTest(payload=payload), self.assertRaises(CourseListError):
                parse_courses(payload)

    def test_player_url_requires_the_selected_course(self):
        url = SITE_ORIGIN + "/#/course/coursePlay?courseID=abc"
        self.assertTrue(is_course_player(url, course_id="abc"))
        for other in (url + "&courseID=", url.replace("abc", "other"),
                      url.replace(".cn/", ".cn.invalid/"), url.replace("https", "http")):
            self.assertFalse(is_course_player(other, course_id="abc"))


class RunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_both_empty_channels_stop(self):
        logs = []
        runner = Shuake(mandatory_target=1, optional_target=1, log_cb=logs.append)
        runner.check_user_core = AsyncMock(return_value=(0, 0))
        runner._run_one_course = AsyncMock(side_effect=NoRemainingCourseError)
        await asyncio.wait_for(runner._main_loop(), 1)
        self.assertEqual(runner._run_one_course.await_count, 2)
        self.assertIn("尚未达成", logs[-1])

    async def test_failed_playback_does_not_advance_or_count(self):
        for custom in (None, (MANDATORY_URL, MANDATORY_CHANNEL)):
            logs = []
            runner = Shuake(mandatory_target=1, custom_topic=custom, log_cb=logs.append)
            runner.check_user_core = AsyncMock(return_value=(0, 0))
            runner._get_course_link = AsyncMock(return_value=[{"id": "1", "name": "A", "setType": 1}])
            runner._play_topic_course = AsyncMock(return_value=False)
            await runner._main_loop()
            runner._play_topic_course.assert_awaited_once()
            self.assertEqual(runner._attempted[MANDATORY_CHANNEL], set())
            self.assertNotIn("成功完成", "".join(logs))

    async def test_ended_video_is_not_restarted(self):
        runner = Shuake(log_cb=Mock())
        runner.page = Mock()
        runner.page.evaluate = AsyncMock(return_value={"ended": True, "paused": True})
        with patch("Shuake.asyncio.sleep", new_callable=AsyncMock):
            self.assertTrue(await runner._monitor_course_progress("A"))
        runner.page.locator.assert_not_called()

    async def test_video_error_is_not_completion(self):
        runner = Shuake(log_cb=Mock())
        runner.page = Mock()
        runner.page.evaluate = AsyncMock(return_value={"ended": False, "error": True})
        self.assertFalse(await runner._monitor_course_progress("A"))

    async def test_recovery_never_closes_a_different_tab(self):
        logs = []
        runner = Shuake(log_cb=logs.append)
        runner.page = Mock()
        runner.page.is_closed.return_value = False
        runner.page.reload = AsyncMock()
        other = Mock()
        other.close = AsyncMock()
        runner.context = Mock(pages=[runner.page, other])
        with patch("Shuake.RECOVERY_WAIT_SEC", 0):
            await runner._recover_after_error(Exception("ticket=private-fixture"))
        other.close.assert_not_called()
        runner.page.reload.assert_awaited_once()
        self.assertNotIn("private-fixture", "".join(logs))


TOPIC_HTML = """
<!doctype html><meta charset="utf-8">
<div class="iv-other-title-sel">
 <button class="ivu-select-selection" onclick="optionsList.hidden=false">全部课程</button>
 <ul class="ivu-select-dropdown-list" id="optionsList" hidden>
   <li onclick="optionsList.hidden=true;load(1)">全部课程</li>
 </ul>
</div>
<div class="iv-template-every"><ul id="list"></ul></div>
<div class="iv-classList-footer"><button class="iv-page-next" onclick="load(2)">下一页</button></div>
<script>
const id = new URLSearchParams(location.hash.split('?')[1]).get('id');
async function load(n) {
  const resp = await fetch('/api-course/portal/open/usercourse/listCourse?searchCategoryID='+id+'&currentPage='+n);
  const data = await resp.json();
  setTimeout(()=>{
    list.textContent = '';
    for (const row of data.data) {
      const li = document.createElement('li');
      li.innerHTML = '<div class="iv-zhezhao-courseName"></div><span>开始学习</span>';
      li.firstChild.textContent = row.courseName;
      li.lastChild.onclick = () => window.open('/#/course/coursePlay?courseID=' + row.courseID + '&ticket=private-fixture');
      list.appendChild(li);
    }
    document.querySelector('.iv-page-next').classList.toggle('iv-not-select', n === 2);
  }, 125);
}
</script>
"""


@unittest.skipUnless(os.environ.get("BJCE_TEST_CHROMIUM"), "local Chromium required")
class TopicBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_second_page_duplicate_titles_timer_and_popup_ownership(self):
        logs = []
        requests = []
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=os.environ["BJCE_TEST_CHROMIUM"], headless=True)
            try:
                context = await browser.new_context()
                page = await context.new_page()
                unrelated = await context.new_page()
                title = "含 '引号' 和 [括号] 的课程"
                async def serve(route):
                    url = route.request.url
                    if "listCourse?" in url:
                        requests.append(url)
                        data = ([course("a", "已完成", 1)] if "currentPage=1" in url else
                                [course("b", title, 1), course("c", title, .95)])
                        await route.fulfill(content_type="application/json", body=json.dumps({"data": data}))
                    else:
                        html = TOPIC_HTML if route.request.frame.page == page else '<video controls></video>'
                        await route.fulfill(content_type="text/html; charset=utf-8", body=html)
                await context.route("**/*", serve)
                runner = Shuake(custom_topic=(MANDATORY_URL, MANDATORY_CHANNEL), log_cb=logs.append, custom_hours=1)
                runner.context, runner.page = context, page
                seen = []
                async def finish(name):
                    seen.append((name, is_course_player(runner.page.url, course_id="c")))
                    return True
                runner._monitor_course_progress = finish
                await asyncio.wait_for(runner._main_loop(), timeout=12)
                self.assertEqual(seen, [(title, True)], logs)
                self.assertEqual(len(requests), 2)
                self.assertEqual(context.pages, [page, unrelated])
                self.assertNotIn("private-fixture", "".join(logs))
                self.assertFalse(any("异常" in msg for msg in logs))
            finally:
                await browser.close()
