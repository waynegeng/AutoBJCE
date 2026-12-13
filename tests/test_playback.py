"""Offline regression tests for BJCE's auto-stop notice and xgplayer controls."""
import asyncio
import base64
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from playwright.async_api import async_playwright

import playback
from Shuake import Shuake


class PlaybackTests(unittest.IsolatedAsyncioTestCase):
    async def test_clicks_are_bounded_and_cannot_extend_stall_timeout(self):
        logs, clicks = [], []
        runner = Shuake(log_cb=logs.append)
        runner.page = Mock()
        now = 0

        async def advance(seconds):
            nonlocal now
            now += seconds

        async def evaluate(script, action):
            if action == "resume":
                clicks.append(now)
                return "左下角"
            self.assertIn(action, ("read", "confirm"))
            return dict(ended=False, error=False, paused=True, position=1000, started=True,
                        auto=True, blocked=False)

        runner.page.evaluate = AsyncMock(side_effect=evaluate)
        with patch.object(playback, "time", SimpleNamespace(monotonic=lambda: now)), \
                patch.object(playback, "asyncio", SimpleNamespace(sleep=advance)):
            self.assertFalse(await runner._monitor_course_progress("测试"))
        self.assertEqual(len(clicks), 3)
        self.assertGreaterEqual(clicks[1] - clicks[0], playback.RETRY_SECONDS)
        self.assertEqual(now, 180)
        self.assertIn("3 分钟", logs[-1])
        self.assertNotIn("已恢复播放", "".join(logs))

    async def test_play_state_without_progress_is_not_resume(self):
        logs = []
        runner = Shuake(log_cb=logs.append)
        runner.page = Mock()
        calls = []

        async def evaluate(script, action):
            calls.append(action)
            if len(calls) == 5:
                runner.stop()
            if action == "resume":
                return "左下角"
            return dict(ended=False, error=False, paused=len(calls) == 1, position=1000,
                        auto=True, started=True, blocked=False)

        runner.page.evaluate = AsyncMock(side_effect=evaluate)
        with patch("playback.asyncio.sleep", new_callable=AsyncMock):
            self.assertFalse(await runner._monitor_course_progress("测试"))
        self.assertEqual(calls, ["read", "resume", "confirm", "confirm", "confirm"])
        self.assertNotIn("已恢复播放", "".join(logs))

    async def test_early_idle_pause_has_its_own_retries(self):
        logs, calls = [], []
        runner = Shuake(log_cb=logs.append)
        runner.page = Mock()

        async def evaluate(script, action):
            calls.append(action)
            if len(calls) == 1:
                return dict(paused=True, position=0, started=False, auto=False, blocked=False,
                            ended=False, error=False)
            if action == "start":
                return "中央"
            if action == "resume":
                return "左下角"
            if len(calls) == 3:
                return dict(paused=True, position=.25, started=True, auto=True, blocked=False,
                            ended=False, error=False)
            return {"ended": True}

        runner.page.evaluate = AsyncMock(side_effect=evaluate)
        with patch("playback.asyncio.sleep", new_callable=AsyncMock):
            self.assertTrue(await runner._monitor_course_progress("测试"))
        self.assertEqual(calls, ["read", "start", "confirm", "resume", "confirm"])
        self.assertEqual(sum("第 1 次" in message for message in logs), 2)

    async def test_stop_while_sampling_does_not_click(self):
        runner = Shuake(log_cb=Mock())
        runner.page = Mock()

        async def evaluate(script, action):
            runner.stop()
            return {"paused": True, "auto": True}

        runner.page.evaluate = AsyncMock(side_effect=evaluate)
        self.assertFalse(await runner._monitor_course_progress("测试"))
        runner.page.evaluate.assert_awaited_once()

    async def test_navigation_while_sampling_does_not_touch_another_player(self):
        runner = Shuake(log_cb=Mock())
        runner.page = Mock(url="first")

        async def evaluate(script, action):
            runner.page.url = "second"
            return {"paused": True, "auto": True}

        runner.page.evaluate = AsyncMock(side_effect=evaluate)
        self.assertFalse(await runner._monitor_course_progress("测试"))
        runner.page.evaluate.assert_awaited_once()


# 2.4 s of silent blue video, generated with ffmpeg using lavfi color,
# 160x90 at 10 fps, libvpx. No user content or site assets are required.
CLIP = base64.b64encode((Path(__file__).parent / "fixtures" / "clip.webm").read_bytes()).decode("ascii")
HTML = """
<!doctype html><meta charset="utf-8">
<style>
  video, xg-icon, xg-start {display:block}
  [hidden] {display:none!important}
  .autohide:not(:hover) xg-icon {visibility:hidden}
</style>
<xg-icon class="xgplayer-play" onclick="events.push('unrelated')">other player</xg-icon>
<div id="iv-course-play-video" class="xgplayer">
  <video muted preload="auto" src="data:video/webm;base64,CLIP"></video>
  <xg-start class="xgplayer-start" hidden onclick="playFrom('center')">start</xg-start>
  <xg-icon class="xgplayer-play" data-state="pause" onclick="playFrom('bottom')">play</xg-icon>
</div>
<div id="alert" hidden>
  <h3>自动停止播放<i class="uit-alert-close" onclick="notice.hidden=true;events.push('close')">X</i></h3>
  <p>由于你长时间未有操作，系统自动停止了视频播放</p>
</div>
<div class="iv-index-window1" hidden>请本人确认</div>
<script>
  window.events = [];
  const v = document.querySelector('video');
  const notice = document.querySelector('#alert');
  const center = document.querySelector('xg-start');
  const bottom = document.querySelector('.xgplayer xg-icon');
  function playFrom(source) {
    events.push(source);
    if (v.paused) v.play(); else v.pause();
  }
  v.addEventListener('ended', () => events.push('ended'));
  v.addEventListener('playing', () => events.push('playing'));
  async function startAndPause(auto) {
    await v.play();
    await new Promise(resolve => setTimeout(resolve, 180));
    v.pause();
    notice.hidden = !auto;
  }
</script>
""".replace("CLIP", CLIP)


@unittest.skipUnless(os.environ.get("BJCE_TEST_CHROMIUM"), "local Chromium required")
class PlayerBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pw = await async_playwright().start()
        self.addAsyncCleanup(self.pw.stop)
        self.browser = await self.pw.chromium.launch(
            executable_path=os.environ["BJCE_TEST_CHROMIUM"], headless=True)
        self.addAsyncCleanup(self.browser.close)
        self.page = await self.browser.new_page()
        await self.page.set_content(HTML)
        self.logs = []
        self.runner = Shuake(log_cb=self.logs.append)
        self.runner.page = self.page

    async def monitor(self):
        return await asyncio.wait_for(self.runner._monitor_course_progress("短片"), timeout=15)

    async def test_idle_pause_with_hidden_center_resumes_once(self):
        await self.page.evaluate("startAndPause(true)")
        self.assertTrue(await self.monitor(), self.logs)
        self.assertEqual(await self.page.evaluate("events"),
                         ["playing", "bottom", "playing", "close", "ended"])
        self.assertIn("已恢复播放", "".join(self.logs))

    async def test_idle_pause_during_play_and_hidden_controls(self):
        await self.page.evaluate("""async () => {
            await v.play();
            document.querySelector('.xgplayer').classList.add('autohide');
            setTimeout(() => {v.pause();notice.hidden=false}, 250);
        }""")
        self.assertTrue(await self.monitor(), self.logs)
        self.assertEqual(await self.page.evaluate("events"),
                         ["playing", "bottom", "playing", "close", "ended"])
        self.assertNotIn("视频已暂停，请", "".join(self.logs))

    async def test_first_play_still_uses_center(self):
        await self.page.evaluate("center.hidden = false")
        self.assertTrue(await self.monitor(), self.logs)
        self.assertEqual(await self.page.evaluate("events"), ["center", "playing", "ended"])

    async def test_manual_pause_and_modal_do_not_resume(self):
        await self.page.evaluate("startAndPause(false)")
        with patch.object(playback, "STALL_SECONDS", 0.3):
            self.assertFalse(await self.monitor())
            await self.page.evaluate("""() => {
                notice.hidden=false;
                document.querySelector('.iv-index-window1').hidden=false;
            }""")
            self.assertFalse(await self.monitor())
        self.assertEqual(await self.page.evaluate("events"), ["playing"])
        self.assertIn("本人处理", "".join(self.logs))

    async def test_races_and_unrelated_controls_are_ignored(self):
        await self.page.evaluate("startAndPause(true)")
        for setup in (
            "notice.hidden=true", "notice.hidden=false;bottom.dataset.state='play'",
            "bottom.dataset.state='pause';bottom.setAttribute('aria-disabled','true')",
            "bottom.removeAttribute('aria-disabled');bottom.hidden=true",
            "bottom.hidden=false;document.querySelector('.iv-index-window1').hidden=false",
            "document.querySelector('.iv-index-window1').hidden=true;v.play()",
        ):
            with self.subTest(setup=setup):
                await self.page.evaluate(setup)
                self.assertIsNone(await self.page.evaluate(playback._PLAYER, "resume"))
        self.assertEqual(await self.page.evaluate("events.filter(e=>e!=='playing')"), [])
