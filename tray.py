from pathlib import Path

import pystray
from PIL import Image
from pystray._util import win32


ICON_PATH = Path(__file__).resolve().parent / "assets" / "app.ico"


class WindowsTrayIcon(pystray.Icon):
    def _assert_icon_handle(self):
        if not self._icon_handle:
            # pystray normally writes a temporary ICO; use the bundled file directly.
            self._icon_handle = win32.LoadImage(
                None, str(ICON_PATH), win32.IMAGE_ICON, 0, 0,
                win32.LR_DEFAULTSIZE | win32.LR_LOADFROMFILE,
            )


class SystemTray:
    def __init__(self, events):
        self.events = events
        with Image.open(ICON_PATH) as image:
            icon = image.convert("RGBA")
        self.icon = WindowsTrayIcon(
            "x-video-downloader",
            icon,
            "X Video Downloader",
            menu=pystray.Menu(
                pystray.MenuItem("Mở ứng dụng", self._show, default=True),
                pystray.MenuItem("Thoát", self._exit),
            ),
        )

    def _show(self, icon, item):
        self.events.put(("tray_show", None))

    def _exit(self, icon, item):
        self.events.put(("tray_exit", None))

    def start(self):
        self.icon.run_detached(setup=self._setup)

    def _setup(self, icon):
        try:
            icon.visible = True
        except (OSError, RuntimeError) as exc:
            self.events.put(("tray_error", str(exc)))
            return
        self.events.put(("tray_ready", None))

    def stop(self):
        self.icon.stop()

    def notify(self, message):
        self.icon.notify(message, "X Video Downloader")
