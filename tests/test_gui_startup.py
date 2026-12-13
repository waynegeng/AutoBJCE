"""Exercise the actual GUI constructor, not just a fake Start button."""
import os
import sys
import unittest
from unittest.mock import patch

from app_config import default_config
from gui import App


@unittest.skipUnless(sys.platform == "win32" or os.environ.get("DISPLAY"), "Tk display required")
class GuiStartupTests(unittest.TestCase):
    def test_real_window_loads_default_and_saved_topic_duration(self):
        for value in (None, "1.5"):
            with self.subTest(value=value):
                config = default_config()
                config["custom_topic_hours"] = value
                with patch("gui.load_config", return_value=config), \
                     patch("gui.detect_browsers", return_value=[]), \
                     patch("gui.SessionWorker"):
                    app = App()
                    try:
                        app.update_idletasks()
                        self.assertEqual(app.title(), "AutoBJCE-京网院学习助手")
                        self.assertEqual(app._topic_hours_var.get(), value or "")
                    finally:
                        app.destroy()
