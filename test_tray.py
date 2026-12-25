import queue
import unittest
from unittest.mock import PropertyMock, patch

from tray import ICON_PATH, SystemTray, WindowsTrayIcon


class SystemTrayTests(unittest.TestCase):
    def test_setup_and_menu_actions_are_queued(self):
        events = queue.Queue()
        with patch("tray.WindowsTrayIcon") as icon_factory:
            tray = SystemTray(events)
            icon = icon_factory.return_value
            tray.start()
            icon.run_detached.assert_called_once()
            tray._setup(icon)
            self.assertTrue(icon.visible)
            self.assertEqual(events.get_nowait(), ("tray_ready", None))
            tray._show(icon, None)
            tray._exit(icon, None)
            self.assertEqual(events.get_nowait(), ("tray_show", None))
            self.assertEqual(events.get_nowait(), ("tray_exit", None))
            tray.stop()
            icon.stop.assert_called_once()

    def test_setup_failure_is_reported(self):
        events = queue.Queue()
        with patch("tray.WindowsTrayIcon") as icon_factory:
            tray = SystemTray(events)
            icon = icon_factory.return_value
            with patch.object(type(icon), "visible", new_callable=PropertyMock, create=True) as visible:
                visible.side_effect = OSError("tray unavailable")
                tray._setup(icon)
            self.assertEqual(events.get_nowait(), ("tray_error", "tray unavailable"))

    def test_tray_displays_current_name(self):
        with patch("tray.WindowsTrayIcon") as icon_factory:
            tray = SystemTray(queue.Queue())
            self.assertEqual(icon_factory.call_args.args[2], "ClipRelay")
            tray.notify("Lỗi")
            icon_factory.return_value.notify.assert_called_once_with("Lỗi", "ClipRelay")

    def test_icon_loads_from_bundled_file_without_temporary_file(self):
        icon = object.__new__(WindowsTrayIcon)
        icon._running = False
        icon._icon_handle = None
        with patch("tray.win32.LoadImage", return_value=123) as load:
            icon._assert_icon_handle()
            icon._assert_icon_handle()
        self.assertEqual(icon._icon_handle, 123)
        self.assertEqual(load.call_count, 1)
        self.assertEqual(load.call_args.args[1], str(ICON_PATH))
        icon._icon_handle = None


if __name__ == "__main__":
    unittest.main()
