import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app_config import load_config, save_config
from custom_topic import parse_topic_hours, parse_topic_url
from gui import App
from Shuake import MANDATORY_CHANNEL, MANDATORY_URL, NoRemainingCourseError, Shuake


TOPIC_URL = "https://bjce.bjdj.gov.cn/#/course/courseResources?activedIndex=6&id=topic_2026"
TOPIC = TOPIC_URL, "topic_2026"


class TopicConfigTests(unittest.TestCase):
    def test_parse_links(self):
        self.assertEqual(parse_topic_url(f"  {TOPIC_URL}\n"), TOPIC)
        self.assertEqual(parse_topic_url(MANDATORY_URL), (MANDATORY_URL, MANDATORY_CHANNEL))
        link = TOPIC_URL.replace("activedIndex=6&", "")
        self.assertEqual(parse_topic_url(link), (link, "topic_2026"))

    def test_optional_elapsed_limit(self):
        self.assertIsNone(parse_topic_hours(None))
        self.assertIsNone(parse_topic_hours("  "))
        self.assertEqual(parse_topic_hours("1.5"), 1.5)
        for value in ("garbage", "nan", "inf", "-1", "0", "169"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_topic_hours(value)

    def test_reject_wrong_destination_or_ambiguous_id(self):
        for link in ("", "topic_2026", TOPIC_URL.replace("https:", "http:"),
                     TOPIC_URL.replace("bjce.bjdj.gov.cn", "bjce.bjdj.gov.cn.other.example"),
                     TOPIC_URL.replace("bjce.bjdj.gov.cn", "bjce.bjdj.gov.cn@other.example"),
                     TOPIC_URL.replace("/courseResources", "/courseDetail"),
                     TOPIC_URL.replace("topic_2026", ""),
                     TOPIC_URL + "&id=duplicate"):
            with self.subTest(link=link):
                with self.assertRaises(ValueError):
                    parse_topic_url(link)

    def test_legacy_config_and_round_trip(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "config.json"
            env = Path(temp) / ".env"
            config.write_text(json.dumps({"mandatory_target": 18, "optional_target": 9}))
            data = load_config(str(config))
            self.assertEqual(data["custom_topic_url"], "")
            self.assertIsNone(data["custom_topic_hours"])
            self.assertEqual((data["mandatory_target"], data["optional_target"]), (18, 9))
            data["custom_topic_url"] = TOPIC_URL
            data["custom_topic_hours"] = "1.5"
            save_config(data, str(config), str(env))
            self.assertEqual(load_config(str(config))["custom_topic_url"], TOPIC_URL)
            self.assertEqual(load_config(str(config))["custom_topic_hours"], "1.5")
            self.assertNotIn(TOPIC_URL, env.read_text(encoding="utf-8"))

    def test_gui_start_routes_only_explicit_custom_click(self):
        for custom in (False, True):
            with self.subTest(custom=custom):
                ui = Mock()
                ui._busy_account = None
                ui._task_running = False
                ui._browser_value = "auto"
                ui._selected_account_id.return_value = "account-1"
                ui._collect_fields.return_value = {
                    "mandatory_target": 0 if custom else 10,
                    "optional_target": 0, "custom_topic_url": TOPIC_URL, "custom_topic_hours": "1.5",
                }
                with patch("gui.account_view", return_value={"name": "test"}), \
                     patch("gui.save_config"), patch("Shuake.Shuake") as runner:
                    App._start(ui, custom=custom)
                    command, account, factory, *_ = ui._worker.submit.call_args.args
                    self.assertEqual((command, account), ("run_task", "account-1"))
                    session = object()
                    factory(session)
                    self.assertEqual(runner.call_args.kwargs["custom_topic"], TOPIC if custom else None)
                    self.assertEqual(runner.call_args.kwargs["custom_hours"], 1.5 if custom else None)
                    self.assertIs(runner.call_args.kwargs["session"], session)

    def test_invalid_custom_url_does_not_start_worker(self):
        ui = Mock()
        ui._busy_account = None
        ui._task_running = False
        ui._selected_account_id.return_value = "account-1"
        ui._collect_fields.return_value = {
            "mandatory_target": 10, "optional_target": 10, "custom_topic_url": "https://example.com",
        }
        with patch("gui.messagebox.showwarning") as warning, patch("gui.save_config") as save:
            App._start(ui, custom=True)
        warning.assert_called_once()
        save.assert_not_called()
        ui._worker.submit.assert_not_called()


class TopicRunTests(unittest.IsolatedAsyncioTestCase):
    async def test_custom_uses_existing_runner_and_stops_when_none_left(self):
        runner = Shuake(custom_topic=TOPIC, log_cb=Mock())
        runner._get_course_link = AsyncMock(side_effect=[
            [{"id": "a", "name": "A", "setType": 1}],
            [{"id": "b", "name": "B", "setType": 3}],
            [],
        ])
        runner._play_topic_course = AsyncMock(return_value=True)
        runner.check_user_core = AsyncMock()
        await runner._main_loop()
        self.assertEqual(runner._get_course_link.await_count, 3)
        self.assertTrue(all(c.args == TOPIC for c in runner._get_course_link.await_args_list))
        self.assertEqual([(c.args[0]["name"], c.args[0]["setType"]) for c in runner._play_topic_course.await_args_list],
                         [("A", 1), ("B", 3)])
        runner.check_user_core.assert_not_awaited()

    async def test_repeated_course_not_played_twice(self):
        runner = Shuake(custom_topic=TOPIC, log_cb=Mock())
        runner._get_course_link = AsyncMock(return_value=[{"id": "a", "name": "A", "setType": 1}])
        runner._play_topic_course = AsyncMock(return_value=True)
        await runner._main_loop()
        runner._play_topic_course.assert_awaited_once_with({"id": "a", "name": "A", "setType": 1})

    async def test_stale_first_entry_does_not_hide_next_course(self):
        runner = Shuake(custom_topic=TOPIC, log_cb=Mock())
        runner._get_course_link = AsyncMock(return_value=[
            {"id": "a", "name": "A", "setType": 1},
            {"id": "b", "name": "B", "setType": 3},
        ])
        runner._play_topic_course = AsyncMock(return_value=True)
        await runner._main_loop()
        self.assertEqual([(c.args[0]["name"], c.args[0]["setType"]) for c in runner._play_topic_course.await_args_list],
                         [("A", 1), ("B", 3)])

    async def test_timer_stops_a_course_and_leaves_unrelated_popup_open(self):
        class_page, player, other = Mock(), Mock(), Mock()
        class_page.url = TOPIC_URL
        class_page.is_closed.return_value = False
        player.is_closed.return_value = False
        player.url = "https://bjce.bjdj.gov.cn/#/course/coursePlay?courseID=fixture"
        player.close = AsyncMock()
        other.is_closed.return_value = False
        other.url = "https://example.com"
        other.close = AsyncMock()
        runner = Shuake(custom_topic=TOPIC, custom_hours=1 / 3600, log_cb=Mock())
        runner.page = class_page
        cancelled = asyncio.Event()

        async def wait_playback(*args):
            track = class_page.on.call_args.args[1]
            track(player)
            track(other)
            runner.page = player
            try:
                await asyncio.sleep(60)
            finally:
                cancelled.set()

        runner._run_custom_topic = wait_playback
        await asyncio.wait_for(runner._main_loop(), timeout=3)
        self.assertTrue(cancelled.is_set())
        self.assertTrue(runner._stop)
        player.close.assert_awaited_once()
        other.close.assert_not_awaited()
        self.assertIs(runner.page, class_page)
        class_page.remove_listener.assert_called_once()
        self.assertTrue(any("专题任务已停止" in c.args[0] for c in runner._log.call_args_list))

    async def test_timer_leaves_early_completion_alone(self):
        runner = Shuake(custom_topic=TOPIC, custom_hours=1, log_cb=Mock())
        runner.page = Mock()
        runner._run_custom_topic = AsyncMock()
        await asyncio.wait_for(runner._main_loop(), timeout=1)
        runner._run_custom_topic.assert_awaited_once_with(*TOPIC)
        runner.page.remove_listener.assert_called_once()
        self.assertFalse(runner._stop)

    async def test_default_path_still_checks_hours(self):
        runner = Shuake(mandatory_target=10, log_cb=Mock())
        runner.check_user_core = AsyncMock(side_effect=[(0, 0), (10, 0)])
        runner._run_one_course = AsyncMock()
        await runner._main_loop()
        runner._run_one_course.assert_awaited_once_with(MANDATORY_URL, MANDATORY_CHANNEL)

    async def test_custom_stops_promptly_if_already_cancelled(self):
        runner = Shuake(custom_topic=TOPIC, log_cb=Mock())
        runner._run_one_course = AsyncMock(side_effect=NoRemainingCourseError)
        runner.stop()
        await runner._main_loop()
        runner._run_one_course.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
