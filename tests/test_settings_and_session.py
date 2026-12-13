import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app_config import default_config, load_config, save_config
from gui import App
from login import LoginSession, SessionWorker, _person_state_path, write_profile_meta


class SettingsTests(unittest.TestCase):
    def test_only_canonical_topic_link_is_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = default_config()
            path, env = Path(folder, "config.json"), Path(folder, ".env")
            canonical = "https://bjce.bjdj.gov.cn/#/course/courseResources?id=t"
            cfg["custom_topic_url"] = canonical + "&ticket=not-for-export"
            save_config(cfg, str(path), str(env))
            self.assertEqual(load_config(str(path))["custom_topic_url"], canonical)
            for file in (path, env):
                self.assertNotIn("not-for-export", file.read_text(encoding="utf-8"))

    def test_failed_save_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "config.json")
            original = b'{"mandatory_target":17}'
            path.write_bytes(original)
            with patch("app_config.os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
                save_config(default_config(), str(path), str(Path(folder, ".env")))
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(folder).iterdir()), [path])

    def test_reject_nonfinite_targets(self):
        for value in ("nan", "inf", "1e500", "-1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                App._parse_target(None, value, "test")

    def test_snapshots_with_similar_names_are_distinct(self):
        with tempfile.TemporaryDirectory() as folder:
            one = {"name": "同名", "userName": "甲乙"}
            two = {"name": "同名", "userName": "乙甲"}
            session = LoginSession("account-1", user_data_dir=folder)
            write_profile_meta(session.account_id, one, folder)
            meta = write_profile_meta(session.account_id, two, folder)
            self.assertEqual(len(meta["accounts"]), 2)
            first = Path(_person_state_path(session.account_id, one, folder))
            second = Path(_person_state_path(session.account_id, two, folder))
            self.assertNotEqual(first, second)
            first.touch()
            self.assertEqual(session._state_candidates(), [])
            second.touch()
            self.assertEqual(session._state_candidates(), [str(second)])
            session.user = one
            self.assertEqual(session._state_candidates(), [str(first)])

    def test_cancel_login_restores_controls(self):
        ui = Mock()
        App._handle_event(ui, {"type": "login_cancelled"})
        ui._set_busy.assert_called_once_with(None, False)
        ui._refresh_profiles.assert_called_once()


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_switch_waits_for_new_login_even_if_display_names_match(self):
        with tempfile.TemporaryDirectory() as folder:
            previous = {"name": "同名", "userName": "first"}
            current = {"name": "同名", "userName": "second"}
            session = LoginSession("account-1", user_data_dir=folder, log=lambda msg: None)
            session.launch = AsyncMock()
            session.logout = AsyncMock()
            session.read_user = AsyncMock(side_effect=[previous, previous, current, previous, current])
            session.open_login_modal = AsyncMock()
            session.capture_auth_state = AsyncMock()
            worker = SessionWorker(lambda event: None)
            worker._user_data_dir = folder
            worker._get_session = AsyncMock(return_value=session)
            with patch("login.asyncio.sleep", new_callable=AsyncMock):
                user = await worker._do_switch(session.account_id, "auto")
            self.assertEqual(user, current)
            self.assertEqual(session.read_user.await_count, 5)
            session.capture_auth_state.assert_awaited_once_with(current)

    async def test_reopen_after_closing_the_managed_tab_preserves_other_tabs(self):
        with tempfile.TemporaryDirectory() as folder:
            session = LoginSession("account-1", user_data_dir=folder)
            context = session.context = Mock()
            new_page = Mock()
            context.new_page = AsyncMock(return_value=new_page)
            new_page.goto = AsyncMock()
            session._launched = Mock()
            session._launched.close = AsyncMock()
            session._playwright = Mock()
            session._playwright.stop = AsyncMock()
            with patch("login._read_page_user", new_callable=AsyncMock, return_value={"ok": False}), \
                    patch("playwright.async_api.async_playwright", side_effect=AssertionError("relaunch")):
                self.assertIs(await session.launch(), new_page)
            session._launched.close.assert_not_awaited()
            context.new_page.assert_awaited_once()
            new_page.goto.assert_awaited_once()

    async def test_cancel_before_start_does_not_cancel_next_task(self):
        events = []
        worker = SessionWorker(events.append)
        worker._cmd_login = AsyncMock()
        worker._cmd_run_task = AsyncMock()
        worker.submit("login")
        worker.cancel_current()
        worker.submit("run_task")
        worker._commands.put(None)
        worker._loop = asyncio.get_running_loop()
        await asyncio.wait_for(worker._pump(), 2)
        worker._cmd_login.assert_not_awaited()
        worker._cmd_run_task.assert_awaited_once()
        self.assertEqual([e["type"] for e in events if e["type"] != "log"],
                         ["login_cancelled", "task_finished"])

    async def test_cancel_running_login_releases_ui(self):
        started = asyncio.Event()

        async def wait_login():
            started.set()
            await asyncio.sleep(60)

        events = []
        worker = SessionWorker(events.append)
        worker._loop = asyncio.get_running_loop()
        worker._cmd_login = wait_login
        worker.submit("login")
        task = asyncio.create_task(worker._pump())
        await asyncio.wait_for(started.wait(), 2)
        worker.cancel_current()
        worker._commands.put(None)
        await asyncio.wait_for(task, 2)
        self.assertEqual(events[-1]["type"], "login_cancelled")

    async def test_errors_do_not_also_report_finished(self):
        events = []
        worker = SessionWorker(events.append)
        worker._loop = asyncio.get_running_loop()
        worker._cmd_run_task = AsyncMock(side_effect=RuntimeError("fixture"))
        worker.submit("run_task")
        worker._commands.put(None)
        await asyncio.wait_for(worker._pump(), 2)
        self.assertEqual([e["type"] for e in events], ["error"])
