"""Input timing, pause recovery and actual Chromium wheel events, all offline."""
import asyncio
import base64
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

from playwright.async_api import Error as BrowserError, async_playwright

import playback
from Shuake import Shuake


POINT = {"x": 120, "y": 96, "delta": 5}


def player():
    page = Mock(url="course")
    page.is_closed.return_value = False
    page.evaluate = AsyncMock(return_value=POINT)
    page.mouse.move = AsyncMock()
    page.mouse.wheel = AsyncMock()
    return page


class ActivityTests(unittest.IsolatedAsyncioTestCase):
    async def test_schedule_survives_chapters_without_bursting(self):
        now = 0
        runner = Shuake(log_cb=Mock())
        page = runner.page = player()
        samples = iter([
            (0, 0), (800, 800), (900, None),
            (901, 0), (1199, 298), (1200, 299), (1201, 300), (1202, None),
        ])

        async def evaluate(script, action):
            nonlocal now
            if action == "activity":
                self.assertEqual(now, 1200)
                return POINT
            now, pos = next(samples)
            return dict(ended=pos is None, paused=False, position=pos,
                        started=True, error=False, auto=False, blocked=False)

        page.evaluate = AsyncMock(side_effect=evaluate)
        with patch.object(playback, "time", SimpleNamespace(monotonic=lambda: now)), \
                patch("playback.asyncio.sleep", new_callable=AsyncMock):
            self.assertTrue(await runner._monitor_course_progress("第一集"))
            page.mouse.move.assert_not_awaited()
            self.assertTrue(await runner._monitor_course_progress("第二集"))
        self.assertEqual(page.mouse.move.await_count, 2)
        self.assertEqual(page.mouse.wheel.await_args_list, [call(0, 5), call(0, -5)])
        page.mouse.click.assert_not_called()

    async def test_new_player_has_its_own_deadline(self):
        runner = Shuake(log_cb=Mock())
        first = runner.page = player()
        first.evaluate.return_value = {"ended": True}
        with patch("playback.asyncio.sleep", new_callable=AsyncMock):
            await runner._monitor_course_progress("课程一")
            previous = runner._activity
            second = runner.page = player()
            second.evaluate.return_value = {"ended": True}
            await runner._monitor_course_progress("课程二")
        self.assertIsNot(previous, runner._activity)
        self.assertIs(runner._activity.page, second)

    async def test_only_advancing_playback_can_trigger_activity(self):
        now = 0
        runner = Shuake(log_cb=Mock())
        page = runner.page = player()
        samples = iter([(0, 0, False), (1199, 90, False), (1200, 90, False),
                        (1205, 91, True), (1220, 100, True), (1225, 100, False)])

        async def evaluate(script, action):
            nonlocal now
            self.assertEqual(action, "read")
            now, pos, paused = next(samples)
            if now == 1225:
                runner.stop()
            return dict(ended=False, paused=paused, position=pos, started=True,
                        error=False, auto=False, blocked=False)

        page.evaluate = AsyncMock(side_effect=evaluate)
        with patch.object(playback, "time", SimpleNamespace(monotonic=lambda: now)), \
                patch("playback.asyncio.sleep", new_callable=AsyncMock):
            self.assertFalse(await runner._monitor_course_progress("暂停"))
        page.mouse.move.assert_not_awaited()
        page.mouse.wheel.assert_not_awaited()

    async def test_stopped_closed_or_navigated_page_is_left_alone(self):
        page = player()
        activity = playback.PlaybackActivity(page)
        now = activity.next_at
        await activity.tick(now, Mock(), lambda: True)
        page.is_closed.return_value = True
        await activity.tick(now, Mock(), lambda: False)
        page.is_closed.return_value = False
        page.url = "other"
        await activity.tick(now, Mock(), lambda: False)
        page.evaluate.assert_not_awaited()
        page.mouse.move.assert_not_awaited()

    async def test_stop_mid_move_and_changed_target_skip_the_wheel(self):
        for stop in (True, False):
            page = player()
            page.evaluate.side_effect = [POINT, None]
            activity = playback.PlaybackActivity(page)
            await activity.tick(activity.next_at, Mock(), lambda: stop and page.mouse.move.await_count > 0)
            self.assertEqual(page.mouse.move.await_count, 1 if stop else 2)
            page.mouse.wheel.assert_not_awaited()

    async def test_missed_ticks_do_not_replay_on_return(self):
        page = player()
        activity = playback.PlaybackActivity(page)
        now = activity.next_at + 8000
        for i in range(5):
            await activity.tick(now + i, Mock(), lambda: False)
        self.assertEqual(page.mouse.wheel.await_count, 2)
        self.assertEqual(activity.next_at, now + playback.ACTIVITY_SECONDS)

    async def test_failed_move_waits_for_the_next_interval(self):
        page = player()
        page.mouse.move.side_effect = NotImplementedError()
        activity = playback.PlaybackActivity(page)
        now = activity.next_at
        await activity.tick(now, Mock(), lambda: False)
        await activity.tick(now + playback.ACTIVITY_RETRY_SECONDS, Mock(), lambda: False)
        page.mouse.move.assert_awaited_once()
        page.mouse.wheel.assert_not_awaited()
        self.assertEqual(activity.next_at, now + playback.ACTIVITY_SECONDS)

    async def test_failed_wheel_does_not_block_auto_resume(self):
        logs = []
        runner = Shuake(log_cb=logs.append)
        page = runner.page = player()
        page.mouse.wheel.side_effect = BrowserError("temporary private-fixture")
        now = 0
        actions = []
        samples = iter([(0, 0, False), (1200, 1200, False), (1201, 1201, True),
                        (1202, 1202, False), (1203, None, False)])

        async def evaluate(script, action):
            nonlocal now
            actions.append(action)
            if action == "activity":
                return POINT
            if action == "resume":
                return "左下角"
            if action == "dismiss":
                return None
            now, pos, paused = next(samples)
            return dict(ended=pos is None, paused=paused, position=pos,
                        error=False, auto=paused, blocked=False, started=True)

        page.evaluate = AsyncMock(side_effect=evaluate)
        with patch.object(playback, "time", SimpleNamespace(monotonic=lambda: now)), \
                patch("playback.asyncio.sleep", new_callable=AsyncMock):
            self.assertTrue(await runner._monitor_course_progress("课程"))
        page.mouse.wheel.assert_awaited_once()
        self.assertEqual(actions.count("resume"), 1)
        self.assertIn("已恢复播放", "".join(logs))
        self.assertNotIn("private-fixture", "".join(logs))


# Locally generated silent 160x90 WebM, 15 s, 2 fps (ffmpeg lavfi color).
CLIP = base64.b64encode((Path(__file__).parent / "fixtures" / "activity.webm").read_bytes()).decode("ascii")
HTML = """
<!doctype html><meta charset=utf-8>
<style>body{height:2100px} video{position:fixed; top:100px; left:100px; width:320px}</style>
<div id="iv-course-play-video"><video muted src="data:video/webm;base64,CLIP"></video></div>
<div id="alert" hidden>自动停止播放</div>
<div class="iv-index-window1" hidden>请确认</div>
<button style="position:fixed;left:100px;top:100px;width:320px;height:180px" hidden>cover</button>
<script>
const v = document.querySelector('video');
window.record = [];
for(const name of ['mousemove','wheel','click']) {
    document.addEventListener(name, e => record.push([e.type, e.target.tagName, e.deltaY]));
}
</script>
""".replace("CLIP", CLIP)


@unittest.skipUnless(os.environ.get("BJCE_TEST_CHROMIUM"), "local Chromium required")
class ActivityBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        pw = await async_playwright().start()
        self.addAsyncCleanup(pw.stop)
        browser = await pw.chromium.launch(executable_path=os.environ["BJCE_TEST_CHROMIUM"], headless=True)
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page()
        await self.page.set_content(HTML)
        await self.page.evaluate("v.play()")
        await self.page.wait_for_function("v.currentTime > 0 && v.readyState >= 3", timeout=5000)
        self.activity = playback.PlaybackActivity(self.page)

    async def test_real_mouse_and_wheel_events_keep_scroll_position(self):
        for y in (0, 160, 10000):
            await self.page.evaluate("y => {scrollTo(0,y); record.length=0}", y)
            origin = await self.page.evaluate("scrollY")
            await self.activity.tick(self.activity.next_at, Mock(), lambda: False)
            await self.page.wait_for_function(
                "record.filter(e=>e[0]==='wheel').length>=2", timeout=3000)
            await self.page.wait_for_timeout(180)
            events = await self.page.evaluate("record")
            self.assertTrue(any(e[0] == "mousemove" for e in events), events)
            self.assertTrue(all(e[1] == "VIDEO" and e[0] != "click" for e in events), events)
            deltas = [e[2] for e in events if e[0] == "wheel"]
            self.assertEqual(len(deltas), 2)
            self.assertNotEqual(deltas[0], 0)
            self.assertEqual(sum(deltas), 0)
            self.assertEqual(await self.page.evaluate("scrollY"), origin)
            self.assertFalse(await self.page.evaluate("v.paused"))

    async def test_no_input_on_popup_notice_obstruction_or_pause(self):
        for change in (
            "document.querySelector('.iv-index-window1').hidden=false",
            "document.querySelector('.iv-index-window1').hidden=true;document.querySelector('#alert').hidden=false",
            "document.querySelector('#alert').hidden=true;document.querySelector('button').hidden=false",
            "document.querySelector('button').hidden=true;v.pause()",
        ):
            await self.page.evaluate(change)
            await self.activity.tick(self.activity.next_at, Mock(), lambda: False)
            self.assertEqual(await self.page.evaluate("record"), [], change)
