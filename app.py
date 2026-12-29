import os
import ctypes
import math
import queue
import re
import subprocess
import threading
import tkinter as tk
from dataclasses import dataclass, replace
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import yt_dlp
import imageio_ffmpeg
from yt_dlp.postprocessor.common import PostProcessor

from channel_store import default_path, load_channels, save_channels
from like_monitor import LikeMonitor, MonitorError, XClient, validate_x_token
from mode_store import load_folder, load_mode, save_folder, save_mode
from telegram_upload import TelegramError, send_text, send_video, split_post_text, validate_telegram_settings, validate_telegram_token
from token_store import TokenStore, TokenStoreError
from threads_extractor import ThreadsEmbedIE
from tray import ICON_PATH, SystemTray
from translator import ENGLISH_ONLY, ORIGINAL, TRANSLATE, TRANSLATE_VIETNAMESE, TranslationError, process_post_text


BG = "#14212c"
PANEL = "#1e303d"
INPUT = "#263b49"
INK = "#edf5f5"
MUTED = "#b1c2c8"
BLUE = "#74e2bd"
BLUE_INK = "#102d28"
BORDER = "#49616c"
MODE_LABELS = {
    TRANSLATE: "Dịch sang tiếng Anh",
    ORIGINAL: "Giữ nguyên nội dung",
    ENGLISH_ONLY: "Chỉ giữ text tiếng Anh",
    TRANSLATE_VIETNAMESE: "Dịch sang tiếng Việt",
}


@dataclass(frozen=True)
class PostRetry:
    paths: tuple
    sent: int
    url: str
    channel: str
    text: str = ""
    text_sent: int = 0
    prepared: bool = False
    mode: str = TRANSLATE
    original_text: str | None = None
    text_warning: str | None = None


def normalize_url(text):
    try:
        url = urlsplit(text.strip())
        host = (url.hostname or "").lower()
        if (
            url.scheme.lower() not in ("http", "https")
            or url.username is not None
            or url.password is not None
            or url.port is not None
        ):
            raise ValueError
        path = url.path.rstrip("/")
        query = ""
        if host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"):
            valid = re.fullmatch(r"/(?:[A-Za-z0-9_]+|i/web)/status/\d+(?:/video/\d+)?", path)
        elif host in ("instagram.com", "www.instagram.com"):
            valid = re.fullmatch(r"/(?:[A-Za-z0-9._]+/)?(?:p|reels?|tv)/[A-Za-z0-9_-]+", path)
            valid = valid or re.fullmatch(r"/share/(?:p|reel)/[A-Za-z0-9_-]+", path)
        elif host in ("threads.net", "www.threads.net", "threads.com", "www.threads.com"):
            valid = re.fullmatch(r"/(?:@[A-Za-z0-9._]+/post|t)/[A-Za-z0-9_-]+(?:/media)?", path)
            if valid and path.endswith("/media"):
                path = path[:-len("/media")]
        elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
            if path == "/watch":
                ids = parse_qs(url.query).get("v", [])
                valid = len(ids) == 1 and re.fullmatch(r"[A-Za-z0-9_-]{11}", ids[0])
                if valid:
                    query = urlencode({"v": ids[0]})
            else:
                valid = re.fullmatch(r"/(?:shorts|live|embed)/[A-Za-z0-9_-]{11}", path)
        elif host in ("youtu.be", "www.youtu.be"):
            valid = re.fullmatch(r"/[A-Za-z0-9_-]{11}", path)
        elif host in ("tiktok.com", "www.tiktok.com", "m.tiktok.com"):
            valid = re.fullmatch(r"/@[A-Za-z0-9._-]+/video/\d+", path)
            valid = valid or re.fullmatch(r"/(?:t/[A-Za-z0-9]+|(?:share|embed)/video/\d+)", path)
            host = "www.tiktok.com"
        elif host in ("vm.tiktok.com", "vt.tiktok.com"):
            valid = re.fullmatch(r"/[A-Za-z0-9]+", path)
        elif host in ("facebook.com", "www.facebook.com", "m.facebook.com", "mobile.facebook.com", "web.facebook.com"):
            valid = re.fullmatch(r"/(?:reel/\d+|[^/]+/videos/(?:[^/]+/)?\d+|[^/]+/posts/(?:\d+|pfbid[A-Za-z0-9]+)|groups/[^/]+/(?:posts|permalink)/(?:\d+|pfbid[A-Za-z0-9]+)|share/(?:[vpr]/)?[A-Za-z0-9]+)", path)
            if path in ("/watch", "/video.php", "/video/video.php", "/story.php", "/permalink.php"):
                params = parse_qs(url.query)
                key = "story_fbid" if path in ("/story.php", "/permalink.php") else "v"
                ids = params.get(key, [])
                valid = len(ids) == 1 and re.fullmatch(r"(?:\d+|pfbid[A-Za-z0-9]+)", ids[0])
                if valid:
                    kept = [(key, ids[0])]
                    if key == "story_fbid" and len(params.get("id", [])) == 1 and re.fullmatch(r"\d+", params["id"][0]):
                        kept.append(("id", params["id"][0]))
                    query = urlencode(kept)
        elif host == "fb.watch":
            valid = re.fullmatch(r"/[A-Za-z0-9_-]+", path)
        else:
            valid = False
        if not valid:
            raise ValueError
    except ValueError:
        raise ValueError("Hãy dán link bài viết hoặc video hợp lệ từ X, Instagram, Threads, YouTube, TikTok hoặc Facebook.") from None
    return urlunsplit(("https", host, path, query, ""))


def is_x_url(url):
    return urlsplit(url).hostname in ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com")


class QuietLogger:
    def debug(self, message):
        pass

    def warning(self, message):
        pass

    def error(self, message):
        pass


class RecordFile(PostProcessor):
    def __init__(self, downloader, paths):
        super().__init__(downloader)
        self.paths = paths

    def run(self, info):
        path = info.get("filepath")
        if path:
            self.paths.append(Path(path))
        return [], info


class App(tk.Tk):
    def __init__(self, channel_path=None, token_store=None, x_token_store=None, tray_factory=SystemTray):
        if os.name == "nt":
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("XVideoDownloader.Desktop")
        super().__init__()
        self.title("Veyra")
        self.iconbitmap(default=str(ICON_PATH))
        self.configure(bg=BG)
        self.geometry("760x720")
        self.minsize(660, 690)
        self.events = queue.Queue()
        self.busy = False
        self.download_only = False
        self.last_file = None
        self.post_retry = None
        self.monitor = None
        self.monitor_running = False
        self.monitor_ready = False
        self.monitor_failure = None
        self.monitor_settings = None
        self.like_queue = []
        self.active_like = None
        self.active_input = None
        self.tray = None
        self.tray_ready = False
        self.hidden_settings = False
        self.hidden_channel_manager = False
        self.url = tk.StringVar()
        self.folder = tk.StringVar(value=str(Path.home() / "Downloads"))
        self.status = tk.StringVar(value="Sẵn sàng đăng video.")
        self.detail = tk.StringVar(value="Dán link bài viết hoặc video để bắt đầu.")
        self.progress_value = tk.DoubleVar(value=0)
        self.telegram_token = tk.StringVar()
        self.telegram_channel = tk.StringVar()
        self.x_token = tk.StringVar()
        self.x_token_store = x_token_store if x_token_store is not None else TokenStore(
            "X Video Downloader/X OAuth", validate_x_token,
        )
        self.saved_x_token = None
        self.x_token_load_error = None
        try:
            self.saved_x_token = self.x_token_store.load()
            if self.saved_x_token:
                self.x_token.set(self.saved_x_token)
        except TokenStoreError as exc:
            self.x_token_load_error = str(exc)
        self.token_store = token_store if token_store is not None else TokenStore()
        self.saved_token = None
        self.token_load_error = None
        try:
            self.saved_token = self.token_store.load()
            if self.saved_token is not None:
                self.telegram_token.set(self.saved_token)
        except TokenStoreError as exc:
            self.token_load_error = str(exc)
        self.channel_manager = None
        self.channel_path = channel_path
        self.channels = []
        self.channel_load_error = None
        try:
            if self.channel_path is None:
                self.channel_path = default_path()
            self.channels = load_channels(self.channel_path)
        except (OSError, ValueError) as exc:
            self.channel_load_error = str(exc)
        self.mode_path = self.channel_path.with_name("settings.json") if self.channel_path else None
        self.folder_path = self.channel_path.with_name("download-folder.json") if self.channel_path else None
        self.folder_load_error = None
        try:
            if self.folder_path is None:
                raise OSError("Không tìm thấy thư mục cài đặt.")
            saved_folder = load_folder(self.folder_path)
            if saved_folder is not None:
                self.folder.set(saved_folder)
                if not Path(saved_folder).is_dir():
                    self.folder_load_error = "Thư mục tải đã lưu không tồn tại. Hãy chọn lại thư mục."
        except (OSError, ValueError) as exc:
            self.folder_load_error = str(exc)
        self.mode_error = None
        try:
            if self.mode_path is None:
                raise OSError("Không tìm thấy thư mục cài đặt.")
            mode = load_mode(self.mode_path)
        except (OSError, ValueError) as exc:
            self.mode_error = str(exc)
            mode = TRANSLATE
        self.content_mode = tk.StringVar(value=MODE_LABELS[mode])
        self.monitor_enabled = tk.BooleanVar(value=False)
        self.monitor_status = tk.StringVar(value="Đang tắt")
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._refresh_channels()
        if self.channel_load_error:
            self.status.set("Không đọc được danh sách kênh Telegram.")
            self.detail.set(f"Kiểm tra tệp {self.channel_path}: {self.channel_load_error}")
        if self.token_load_error:
            if self.channel_load_error:
                self.detail.set(self.detail.get() + " " + self.token_load_error)
            else:
                self.status.set("Không đọc được token Telegram.")
                self.detail.set(self.token_load_error)
        if self.mode_error:
            self.status.set("Không đọc được chế độ nội dung.")
            self.detail.set(self.mode_error + " Hãy chọn lại chế độ.")
        if self.x_token_load_error:
            self.status.set("Không đọc được token theo dõi X.")
            self.detail.set(self.x_token_load_error + " Vẫn có thể đăng thủ công.")
        if self.folder_load_error:
            if self.channel_load_error or self.token_load_error or self.mode_error or self.x_token_load_error:
                self.detail.set(self.detail.get() + " " + self.folder_load_error)
            else:
                self.status.set("Không dùng được thư mục tải đã lưu.")
                self.detail.set(self.folder_load_error)
        try:
            self.tray = tray_factory(self.events)
            self.tray.start()
        except (OSError, RuntimeError) as exc:
            self.tray = None
            self.status.set("Không khởi động được khay hệ thống.")
            self.detail.set(f"{exc} Đóng cửa sổ sẽ thoát ứng dụng.")
        self.after(100, self._drain)

    def _button(self, parent, text, command, primary=False, **kwargs):
        colors = {
            "bg": BLUE if primary else INPUT,
            "fg": BLUE_INK if primary else INK,
            "activebackground": "#9aedcf" if primary else BORDER,
            "activeforeground": BLUE_INK if primary else INK,
            "disabledforeground": "#68817f",
        }
        colors.update(kwargs)
        return tk.Button(parent, text=text, command=command, relief="flat",
                         cursor="hand2", highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=BLUE, **colors)

    def _build(self):
        self.option_add("*Font", ("Segoe UI", 10))
        self.option_add("*Entry.background", INPUT)
        self.option_add("*Entry.foreground", INK)
        self.option_add("*Entry.insertBackground", INK)
        self.option_add("*Entry.selectBackground", BLUE)
        self.option_add("*Entry.selectForeground", BLUE_INK)
        self.option_add("*TCombobox*Listbox.background", INPUT)
        self.option_add("*TCombobox*Listbox.foreground", INK)
        self.option_add("*TCombobox*Listbox.selectBackground", BLUE)
        self.option_add("*TCombobox*Listbox.selectForeground", BLUE_INK)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=INPUT, background=INPUT, foreground=INK,
                        arrowcolor=INK, bordercolor=BORDER, lightcolor=INPUT, darkcolor=INPUT,
                        padding=6)
        style.map("TCombobox", fieldbackground=[("readonly", INPUT), ("disabled", PANEL)],
                  foreground=[("readonly", INK), ("disabled", MUTED)],
                  selectbackground=[("readonly", INPUT)], selectforeground=[("readonly", INK)])
        style.configure("Download.Horizontal.TProgressbar", troughcolor=INPUT, background=BLUE,
                        bordercolor=INPUT, lightcolor=BLUE, darkcolor=BLUE, thickness=6)

        shell = tk.Frame(self, bg=BG, padx=34, pady=22)
        shell.pack(fill="both", expand=True)
        header = tk.Frame(shell, bg=BG)
        header.pack(fill="x")
        mark = tk.Canvas(header, width=42, height=42, bg=PANEL, highlightthickness=0)
        mark.create_polygon(13, 9, 13, 33, 32, 21, fill=BLUE, outline="")
        mark.create_line(5, 14, 10, 14, fill=INK, width=2)
        mark.create_line(5, 28, 10, 28, fill=INK, width=2)
        mark.pack(side="left")
        brand = tk.Frame(header, bg=BG)
        brand.pack(side="left", padx=12)
        tk.Label(brand, text="Veyra", font=("Segoe UI", 17, "bold"), fg=INK, bg=BG, anchor="w").pack(fill="x")
        tk.Label(brand, text="VIDEO  →  TELEGRAM", font=("Segoe UI", 8, "bold"), fg=MUTED, bg=BG, anchor="w").pack(fill="x")
        self.settings_button = self._button(header, "Cài đặt", self.open_settings, padx=16, pady=6)
        self.settings_button.pack(side="right")

        tk.Label(shell, text="Từ link đến kênh.", font=("Segoe UI", 24, "bold"), fg=INK, bg=BG, anchor="w").pack(fill="x", pady=(22, 2))
        tk.Label(shell, text="X · Instagram · YouTube · TikTok · Facebook · Threads thử nghiệm",
                 fg=MUTED, bg=BG, anchor="w").pack(fill="x", pady=(0, 18))

        tk.Label(shell, text="Link bài viết hoặc video", font=("Segoe UI", 10, "bold"), fg=INK, bg=BG, anchor="w").pack(fill="x", pady=(0, 6))
        row = tk.Frame(shell, bg=BG)
        row.pack(fill="x")
        self.entry = tk.Entry(row, textvariable=self.url, relief="flat", bd=0, font=("Segoe UI", 11),
                              highlightthickness=1, highlightbackground=BORDER, highlightcolor=BLUE)
        self.entry.pack(side="left", fill="x", expand=True, ipady=10)
        self._button(row, "Dán link", self.paste, padx=16, pady=8).pack(side="left", padx=(8, 0))
        self.entry.bind("<Return>", lambda event: self.start())

        choices = tk.Frame(shell, bg=BG)
        choices.pack(fill="x", pady=(16, 18))
        choices.columnconfigure(0, weight=1, uniform="choices")
        choices.columnconfigure(1, weight=1, uniform="choices")
        tk.Label(choices, text="Kênh Telegram", font=("Segoe UI", 10, "bold"), fg=INK, bg=BG, anchor="w").grid(row=0, column=0, sticky="w", pady=(0, 6))
        tk.Label(choices, text="Nội dung bài đăng", font=("Segoe UI", 10, "bold"), fg=INK, bg=BG, anchor="w").grid(row=0, column=1, sticky="w", padx=(12, 0), pady=(0, 6))
        self.channel_entry = ttk.Combobox(choices, textvariable=self.telegram_channel, state="readonly")
        self.channel_entry.grid(row=1, column=0, sticky="ew")
        self.mode_entry = ttk.Combobox(choices, textvariable=self.content_mode, values=tuple(MODE_LABELS.values()), state="readonly")
        self.mode_entry.grid(row=1, column=1, sticky="ew", padx=(12, 0))
        self.mode_entry.bind("<<ComboboxSelected>>", self.save_content_mode)

        actions = tk.Frame(shell, bg=BG)
        actions.pack(fill="x")
        self.download_button = self._button(actions, "Đăng lên Telegram", self.start, primary=True,
                                            font=("Segoe UI", 11, "bold"), pady=10)
        self.download_button.pack(side="left", fill="x", expand=True)
        self.download_only_button = self._button(actions, "Chỉ tải video", lambda: self.start(download_only=True),
                                                 padx=18, pady=10)
        self.download_only_button.pack(side="left", padx=(10, 0))

        monitor_row = tk.Frame(shell, bg=BG)
        monitor_row.pack(fill="x", pady=(20, 0))
        tk.Label(monitor_row, text="Tự động đăng lượt thích X", font=("Segoe UI", 10, "bold"), fg=INK, bg=BG).pack(side="left")
        self.monitor_button = tk.Checkbutton(monitor_row, text="Tắt", variable=self.monitor_enabled, command=self.toggle_monitor,
                                             indicatoron=False, width=8, bg=INPUT, fg=INK, selectcolor=BLUE,
                                             activebackground=BORDER, activeforeground=INK, relief="flat",
                                             highlightthickness=1, highlightbackground=BORDER, highlightcolor=BLUE,
                                             cursor="hand2")
        self.monitor_button.pack(side="right")
        tk.Label(monitor_row, textvariable=self.monitor_status, fg=MUTED, bg=BG).pack(side="right", padx=(0, 10))

        section = tk.Frame(shell, bg=PANEL, padx=16, pady=12)
        section.pack(fill="x", pady=(18, 0))
        status_row = tk.Frame(section, bg=PANEL)
        status_row.pack(fill="x")
        self.retry_button = self._button(status_row, "Thử đăng lại", self.retry_post, padx=8)
        self.status_label = tk.Label(status_row, textvariable=self.status, font=("Segoe UI", 10, "bold"), fg=INK, bg=PANEL, anchor="w")
        self.status_label.pack(side="left", fill="x", expand=True)
        detail_label = tk.Label(section, textvariable=self.detail, fg=MUTED, bg=PANEL, anchor="w", justify="left")
        detail_label.pack(fill="x", pady=(3, 10))
        detail_label.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))
        ttk.Progressbar(section, variable=self.progress_value, maximum=100, style="Download.Horizontal.TProgressbar").pack(fill="x")

        footer = tk.Frame(shell, bg=BG)
        footer.pack(fill="x", pady=(12, 0))
        tk.Label(footer, text="Chỉ tải nội dung bạn có quyền lưu.", fg=MUTED, bg=BG, anchor="w").pack(side="left")
        self._button(footer, "Mở thư mục ↗", self.open_folder, padx=8).pack(side="right")
        self.reveal_button = self._button(footer, "Hiện tệp ↗", self.reveal_file, state="disabled", padx=8)
        self.reveal_button.pack(side="right", padx=(0, 6))

        self.settings = tk.Toplevel(self)
        self.settings.title("Cài đặt · Veyra")
        self.settings.geometry("660x650")
        self.settings.minsize(600, 620)
        self.settings.configure(bg=BG, padx=28, pady=22)
        self.settings.protocol("WM_DELETE_WINDOW", self.settings.withdraw)
        self.settings.withdraw()
        tk.Label(self.settings, text="Cài đặt", font=("Segoe UI", 18, "bold"), bg=BG, fg=INK, anchor="w").pack(fill="x")
        tk.Label(self.settings, text="Kết nối, nội dung và nơi lưu video.", bg=BG, fg=MUTED, anchor="w").pack(fill="x", pady=(0, 16))
        tk.Label(self.settings, text="Telegram", font=("Segoe UI", 11, "bold"), bg=BG, fg=INK, anchor="w").pack(fill="x")
        self.telegram_fields = tk.Frame(self.settings, bg=BG)
        self.telegram_fields.pack(fill="x", pady=(6, 0))
        tk.Label(self.telegram_fields, text="Token bot", bg=BG, fg=INK, anchor="w").grid(row=0, column=0, sticky="w", pady=4)
        self.token_entry = tk.Entry(self.telegram_fields, textvariable=self.telegram_token, show="*", relief="flat", bd=0,
                                    highlightthickness=1, highlightbackground=BORDER, highlightcolor=BLUE)
        self.token_entry.grid(row=0, column=1, sticky="ew", padx=(12, 0), pady=4, ipady=5)
        token_actions = tk.Frame(self.telegram_fields, bg=BG)
        token_actions.grid(row=0, column=2, padx=(8, 0))
        self.save_token_button = self._button(token_actions, "Lưu", self.save_bot_token, padx=8, pady=3)
        self.save_token_button.pack(side="left")
        self.delete_token_button = self._button(token_actions, "Xóa", self.delete_bot_token, padx=8, pady=3)
        self.delete_token_button.pack(side="left", padx=(4, 0))
        tk.Label(self.telegram_fields, text="Kênh Telegram", bg=BG, fg=INK, anchor="w").grid(row=1, column=0, sticky="w", pady=4)
        self.manage_button = self._button(self.telegram_fields, "Quản lý kênh", self.manage_channels, padx=10, pady=3)
        self.manage_button.grid(row=1, column=1, sticky="w", padx=(12, 0), pady=4)
        self.telegram_fields.columnconfigure(1, weight=1)
        tk.Label(self.telegram_fields, text="Token được lưu trong Windows Credential Manager.", bg=BG, fg=MUTED, anchor="w").grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))

        x_settings = tk.Frame(self.settings, bg=BG)
        x_settings.pack(fill="x", pady=(18, 0))
        tk.Label(x_settings, text="Theo dõi lượt thích X", font=("Segoe UI", 11, "bold"), bg=BG, fg=INK).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 5))
        tk.Label(x_settings, text="OAuth user token", bg=BG, fg=INK).grid(row=1, column=0, sticky="w", pady=4)
        self.x_token_entry = tk.Entry(x_settings, textvariable=self.x_token, show="*", relief="flat", bd=0,
                                      highlightthickness=1, highlightbackground=BORDER, highlightcolor=BLUE)
        self.x_token_entry.grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=4, ipady=5)
        self.save_x_token_button = self._button(x_settings, "Lưu", self.save_x_token, padx=8, pady=3)
        self.save_x_token_button.grid(row=1, column=2, padx=(8, 0))
        self.delete_x_token_button = self._button(x_settings, "Xóa", self.delete_x_token, padx=8, pady=3)
        self.delete_x_token_button.grid(row=1, column=3, padx=(4, 0))
        x_settings.columnconfigure(1, weight=1)
        tk.Label(x_settings, text="OAuth chỉ bắt buộc để theo dõi. Đăng thủ công vẫn hoạt động khi không có token.", bg=BG, fg=MUTED, anchor="w", wraplength=560, justify="left").grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))

        folder_row = tk.Frame(self.settings, bg=BG)
        folder_row.pack(fill="x", pady=(18, 0))
        tk.Label(folder_row, text="Thư mục lưu video", font=("Segoe UI", 11, "bold"), fg=INK, bg=BG).pack(side="left")
        self.folder_button = self._button(folder_row, "Đổi thư mục", self.choose_folder, padx=10, pady=3)
        self.folder_button.pack(side="right")
        tk.Label(self.settings, textvariable=self.folder, fg=MUTED, bg=BG, anchor="w", wraplength=560, justify="left").pack(fill="x", pady=(3, 0))
        tk.Label(self.settings, text="Dịch ngoại tuyến: gói ngôn ngữ được tải một lần khi cần; không cần tài khoản dịch.", bg=BG, fg=MUTED, anchor="w", wraplength=560, justify="left").pack(fill="x", pady=(14, 0))
        tk.Label(self.settings, textvariable=self.status, fg=MUTED, bg=BG, anchor="w", wraplength=560, justify="left").pack(fill="x", pady=(12, 0))
        self.close_settings_button = self._button(self.settings, "Đóng", self.settings.withdraw, padx=16, pady=5)
        self.close_settings_button.pack(anchor="e", pady=(12, 0))
        self.entry.focus_set()

    def open_settings(self):
        self.settings.deiconify()
        self.settings.lift()

    def close(self):
        if self.tray_ready:
            self.hidden_settings = self.settings.state() != "withdrawn"
            self.hidden_channel_manager = (
                self.channel_manager is not None
                and self.channel_manager.winfo_exists()
                and self.channel_manager.state() != "withdrawn"
            )
            if self.hidden_channel_manager:
                self.channel_manager.withdraw()
            self.settings.withdraw()
            self.withdraw()
            return
        self.exit_app()

    def show_window(self):
        self.deiconify()
        self.lift()
        if self.hidden_settings:
            self.settings.deiconify()
            self.hidden_settings = False
        if self.hidden_channel_manager and self.channel_manager is not None and self.channel_manager.winfo_exists():
            self.channel_manager.deiconify()
            self.hidden_channel_manager = False

    def exit_app(self):
        if (self.monitor_running or self.busy or self.post_retry is not None or self.like_queue) and not messagebox.askyesno(
            "Thoát ứng dụng?",
            "Theo dõi sẽ dừng; tiến trình và các bài chưa đăng chỉ được giữ khi ứng dụng còn chạy. Vẫn thoát?",
            parent=self,
        ):
            return False
        self._stop_monitor()
        if self.tray is not None:
            self.tray.stop()
        self.destroy()
        return True

    def _notify_background_error(self):
        if self.tray_ready and not self.winfo_viewable():
            try:
                self.tray.notify("Đã dừng xử lý tự động. Mở ứng dụng để kiểm tra.")
            except (OSError, RuntimeError) as exc:
                self.detail.set(self.detail.get() + f" Không hiển thị được thông báo: {exc}")

    def _save_token_if_changed(self, token):
        if token != self.saved_token:
            self.saved_token = self.token_store.save(token)

    def _content_mode(self):
        if self.mode_error:
            raise ValueError("Chưa lưu được chế độ nội dung. Hãy chọn lại chế độ.")
        for mode, label in MODE_LABELS.items():
            if self.content_mode.get() == label:
                return mode
        raise ValueError("Hãy chọn chế độ nội dung hợp lệ.")

    def save_content_mode(self, event=None):
        label = self.content_mode.get()
        try:
            mode = next(mode for mode, value in MODE_LABELS.items() if value == label)
            if self.mode_path is None:
                raise OSError("Không tìm thấy thư mục cài đặt.")
            save_mode(self.mode_path, mode)
        except (OSError, ValueError, StopIteration) as exc:
            self.mode_error = str(exc) or "Chế độ không hợp lệ."
            self.status.set("Không lưu được chế độ nội dung.")
            self.detail.set(self.mode_error)
            return
        self.mode_error = None
        self.status.set("Đã lưu chế độ nội dung.")
        self.detail.set(label + ".")

    def save_x_token(self):
        try:
            self.saved_x_token = self.x_token_store.save(validate_x_token(self.x_token.get()))
        except (ValueError, TokenStoreError) as exc:
            self.status.set("Không lưu được token X.")
            self.detail.set(str(exc))
            return
        self.status.set("Đã lưu token X.")
        self.detail.set("Token được lưu trong Windows Credential Manager.")

    def delete_x_token(self):
        if self.monitor is not None:
            self.status.set("Hãy dừng theo dõi trước khi xóa token X.")
            return
        if not messagebox.askyesno("Xóa token X?", "Xóa token X đã lưu trên máy?", parent=self.settings):
            return
        try:
            self.x_token_store.delete()
        except TokenStoreError as exc:
            self.status.set("Không xóa được token X.")
            self.detail.set(str(exc))
            return
        self.saved_x_token = None
        self.x_token.set("")
        self.status.set("Đã xóa token X.")

    def toggle_monitor(self):
        if self.monitor_running:
            self._stop_monitor()
            self.status.set("Đã dừng theo dõi lượt thích.")
            self.detail.set("Các bài đang chờ chỉ được giữ khi ứng dụng còn mở.")
            return
        if self.monitor is not None:
            self._update_monitor_switch()
            self.status.set("Đang dừng theo dõi; vui lòng đợi.")
            return
        if self.busy or self.post_retry is not None:
            self._update_monitor_switch()
            self.status.set("Hãy hoàn tất hoặc xử lý lần đăng hiện tại trước.")
            return
        try:
            index = self.channel_entry.current()
            if not 0 <= index < len(self.channels):
                raise ValueError("Hãy chọn kênh Telegram trước khi theo dõi.")
            telegram = validate_telegram_settings(self.telegram_token.get(), self.channels[index]["id"])
            mode = self._content_mode()
            if not self.x_token.get().strip():
                raise ValueError("Cần OAuth X để theo dõi lượt thích. Bạn vẫn có thể đăng thủ công.")
            x_token = validate_x_token(self.x_token.get())
            folder = Path(self.folder.get())
            if not folder.is_dir():
                raise ValueError("Thư mục lưu không tồn tại. Hãy chọn lại thư mục.")
            self._save_token_if_changed(telegram[0])
            if x_token != self.saved_x_token:
                self.saved_x_token = self.x_token_store.save(x_token)
        except (ValueError, TokenStoreError) as exc:
            self._update_monitor_switch()
            self.status.set("Chưa thể theo dõi lượt thích.")
            self.detail.set(str(exc))
            return
        self.monitor_settings = (telegram[1], mode)
        self.monitor = LikeMonitor(x_token, self.events)
        self.monitor_running = True
        self.monitor_ready = False
        self.monitor_failure = None
        self._update_monitor_switch()
        self.monitor_status.set("Đang kết nối")
        self.status.set("Đang kết nối API X…")
        self.detail.set(f"Bài mới có video sẽ được đăng tới {telegram[1]}.")
        self.monitor.start()

    def _stop_monitor(self):
        self.monitor_running = False
        self.monitor_ready = False
        if self.monitor is not None:
            self.monitor.stop()
        self._update_monitor_switch()
        self.monitor_status.set("Đang tắt")

    def _update_monitor_switch(self):
        self.monitor_enabled.set(self.monitor_running)
        self.monitor_button.config(text="Bật" if self.monitor_running else "Tắt",
                                   fg=BLUE_INK if self.monitor_running else INK)

    def _start_queued_like(self):
        if not self.monitor_running or not self.monitor_ready or self.busy or self.post_retry is not None or not self.like_queue:
            return
        post, (channel, mode) = self.like_queue[0]
        try:
            folder = Path(self.folder.get())
            telegram = validate_telegram_settings(self.telegram_token.get(), channel)
            if not folder.is_dir():
                raise ValueError("Thư mục lưu không tồn tại. Hãy chọn lại thư mục.")
        except ValueError as exc:
            self._stop_monitor()
            self.status.set("Đã dừng theo dõi; chưa thể xử lý bài đang chờ.")
            self.detail.set(str(exc))
            self._notify_background_error()
            return
        self.active_like = self.like_queue.pop(0)
        self.active_input = None
        self.download_only = False
        self.last_file = None
        self.reveal_button.config(state="disabled")
        self._begin()
        self.status.set("Đang xử lý bài X đã thích…")
        self.detail.set(f"Đang tải {post.url} và đăng tới {telegram[1]}.")
        self.progress_value.set(0)
        threading.Thread(target=self._download, args=(post.url, folder, telegram, mode, post.text), daemon=True).start()

    def save_bot_token(self):
        try:
            token = validate_telegram_token(self.telegram_token.get())
            self._save_token_if_changed(token)
        except (ValueError, TokenStoreError) as exc:
            self.status.set("Không lưu được token.")
            self.detail.set(str(exc))
            return
        self.status.set("Đã lưu token bot.")
        self.detail.set("Token được lưu trong Windows Credential Manager cho tài khoản Windows này.")

    def delete_bot_token(self):
        if not messagebox.askyesno("Xóa token", "Xóa token bot đã lưu trên máy?", parent=self):
            return
        try:
            self.token_store.delete()
        except TokenStoreError as exc:
            self.status.set("Không xóa được token.")
            self.detail.set(str(exc))
            return
        self.saved_token = None
        self.telegram_token.set("")
        self.status.set("Đã xóa token bot.")
        self.detail.set("Nhập token mới nếu muốn đăng lên Telegram.")

    def _refresh_channels(self, selected_id=None):
        if selected_id is None:
            index = self.channel_entry.current()
            if 0 <= index < len(self.channels):
                selected_id = self.channels[index]["id"]
        self.channel_entry["values"] = [f'{channel["name"]} ({channel["id"]})' for channel in self.channels]
        self.telegram_channel.set("")
        for index, channel in enumerate(self.channels):
            if channel["id"] == selected_id:
                self.channel_entry.current(index)
                break
        else:
            if self.channels:
                self.channel_entry.current(0)

    def manage_channels(self):
        if self.channel_load_error:
            self.status.set("Không thể quản lý kênh.")
            self.detail.set(f"Kiểm tra tệp {self.channel_path}: {self.channel_load_error}")
            return
        if self.channel_manager is not None and self.channel_manager.winfo_exists():
            self.channel_manager.lift()
            return
        dialog = tk.Toplevel(self)
        self.channel_manager = dialog
        dialog.title("Quản lý kênh Telegram")
        dialog.configure(bg=BG, padx=20, pady=18)
        dialog.geometry("550x420")
        dialog.minsize(480, 390)
        tk.Label(dialog, text="Kênh đã lưu", bg=BG, fg=INK, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        items = tk.Listbox(dialog, height=5, exportselection=False, font=("Segoe UI", 10),
                           bg=INPUT, fg=INK, selectbackground=BLUE, selectforeground=BLUE_INK,
                           relief="flat", highlightthickness=1, highlightbackground=BORDER,
                           highlightcolor=BLUE)
        items.pack(fill="both", expand=True, pady=(6, 12))
        form = tk.Frame(dialog, bg=BG)
        form.pack(fill="x")
        name = tk.StringVar()
        channel_id = tk.StringVar()
        feedback = tk.StringVar(value="Chọn kênh để sửa hoặc thêm kênh mới.")
        tk.Label(form, text="Tên gợi nhớ", bg=BG, fg=INK).grid(row=0, column=0, sticky="w", pady=4)
        name_entry = tk.Entry(form, textvariable=name)
        name_entry.grid(row=0, column=1, sticky="ew", padx=(12, 0), pady=4)
        tk.Label(form, text="Username / ID", bg=BG, fg=INK).grid(row=1, column=0, sticky="w", pady=4)
        tk.Entry(form, textvariable=channel_id).grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=4)
        form.columnconfigure(1, weight=1)
        tk.Label(dialog, textvariable=feedback, bg=BG, fg=MUTED, anchor="w", wraplength=500, justify="left").pack(fill="x", pady=(5, 6))
        buttons = tk.Frame(dialog, bg=BG)
        buttons.pack(fill="x")

        def populate(selected=None):
            items.delete(0, tk.END)
            for channel in self.channels:
                items.insert(tk.END, f'{channel["name"]} ({channel["id"]})')
            if selected is not None and selected < len(self.channels):
                items.selection_set(selected)
                items.see(selected)

        def selected(event=None):
            selection = items.curselection()
            if selection:
                channel = self.channels[selection[0]]
                name.set(channel["name"])
                channel_id.set(channel["id"])
                feedback.set("Sửa thông tin rồi nhấn Lưu, hoặc chọn Thêm mới.")

        def clear():
            items.selection_clear(0, tk.END)
            name.set("")
            channel_id.set("")
            feedback.set("Nhập tên gợi nhớ và @tên_kênh hoặc ID kênh.")
            name_entry.focus_set()

        def persist(updated, selected_id):
            try:
                if load_channels(self.channel_path) != self.channels:
                    raise ValueError("Danh sách đã thay đổi ở cửa sổ khác. Hãy mở lại ứng dụng.")
                saved = save_channels(self.channel_path, updated)
            except (OSError, ValueError) as exc:
                feedback.set(f"Không lưu được: {exc}")
                return False
            self.channels = saved
            self._refresh_channels(selected_id)
            return True

        def save():
            selection = items.curselection()
            updated = list(self.channels)
            entry = {"name": name.get(), "id": channel_id.get()}
            if selection:
                updated[selection[0]] = entry
            else:
                updated.append(entry)
            if persist(updated, channel_id.get().strip()):
                index = selection[0] if selection else len(self.channels) - 1
                populate(index)
                selected()
                feedback.set("Đã lưu kênh trên máy.")

        def remove():
            selection = items.curselection()
            if not selection:
                feedback.set("Hãy chọn kênh cần xóa.")
                return
            index = selection[0]
            channel = self.channels[index]
            if not messagebox.askyesno("Xóa kênh", f'Xóa "{channel["name"]}" khỏi danh sách?', parent=dialog):
                return
            updated = self.channels[:index] + self.channels[index + 1:]
            current_index = self.channel_entry.current()
            current_id = self.channels[current_index]["id"] if current_index >= 0 else None
            if persist(updated, current_id if current_id != channel["id"] else ""):
                populate()
                clear()
                feedback.set("Đã xóa kênh khỏi danh sách.")

        self._button(buttons, "Thêm mới", clear, padx=10, pady=3).pack(side="left")
        self._button(buttons, "Lưu", save, primary=True, padx=14, pady=3).pack(side="left", padx=8)
        self._button(buttons, "Xóa", remove, padx=10, pady=3).pack(side="left")
        self._button(buttons, "Đóng", dialog.destroy, padx=10, pady=3).pack(side="right")
        items.bind("<<ListboxSelect>>", selected)
        populate()
        name_entry.focus_set()

    def paste(self):
        try:
            self.url.set(self.clipboard_get().strip())
            self.entry.focus_set()
        except tk.TclError:
            self.status.set("Không tìm thấy link trong clipboard.")
            self.detail.set("Hãy sao chép link bài viết hoặc video rồi thử lại.")

    def choose_folder(self):
        path = filedialog.askdirectory(initialdir=self.folder.get(), title="Chọn thư mục lưu video")
        if path:
            try:
                if self.folder_path is None:
                    raise OSError("Không tìm thấy thư mục cài đặt.")
                save_folder(self.folder_path, path)
            except (OSError, ValueError) as exc:
                self.status.set("Không lưu được thư mục tải.")
                self.detail.set(str(exc))
                return
            self.folder.set(path)
            self.folder_load_error = None
            self.status.set("Đã lưu thư mục tải.")
            self.detail.set(path)

    def open_folder(self):
        try:
            os.startfile(self.folder.get())
        except OSError as exc:
            self.status.set("Không mở được thư mục.")
            self.detail.set(str(exc))

    def reveal_file(self):
        if not self.last_file or not self.last_file.is_file():
            self.status.set("Không tìm thấy tệp đã tải.")
            self.detail.set("Tệp có thể đã bị di chuyển hoặc xóa. Hãy tải lại video.")
            return
        try:
            subprocess.Popen(["explorer.exe", "/select,", str(self.last_file)])
        except OSError as exc:
            self.status.set("Không mở được tệp trong Explorer.")
            self.detail.set(str(exc))

    def start(self, download_only=False):
        if self.busy:
            return
        try:
            input_url = self.url.get()
            url = normalize_url(input_url)
            folder = Path(self.folder.get())
            if not folder.is_dir():
                raise ValueError("Thư mục lưu không tồn tại. Hãy chọn lại thư mục.")
            telegram = None
            mode = None
            x_token = None
            if not download_only:
                if self.channel_manager is not None and self.channel_manager.winfo_exists():
                    raise ValueError("Hãy đóng cửa sổ quản lý kênh trước khi tải.")
                index = self.channel_entry.current()
                if not 0 <= index < len(self.channels):
                    raise ValueError("Hãy chọn kênh Telegram đã lưu hoặc nhấn Quản lý để thêm kênh.")
                telegram = validate_telegram_settings(self.telegram_token.get(), self.channels[index]["id"])
                mode = self._content_mode()
                x_token = self.x_token.get().strip()
        except ValueError as exc:
            self.status.set("Chưa thể tải video.")
            self.detail.set(str(exc))
            return

        if self.post_retry and not messagebox.askyesno(
            "Bỏ lần đăng chưa hoàn tất?",
            "Tải bài mới sẽ bỏ khả năng thử đăng lại các video trước. Bạn có muốn tiếp tục?",
            parent=self,
        ):
            return
        if telegram:
            try:
                self._save_token_if_changed(telegram[0])
            except TokenStoreError as exc:
                self.status.set("Không lưu được token.")
                self.detail.set(str(exc))
                return
        self.post_retry = None
        self.active_like = None
        self.active_input = input_url
        self.download_only = download_only
        self.retry_button.pack_forget()
        self.last_file = None
        self.reveal_button.config(state="disabled")
        self._begin()
        self.download_button.config(state="disabled", text="Đang xử lý…")
        self.status.set("Đang lấy video…")
        self.detail.set("Vui lòng đợi. Tốc độ phụ thuộc vào kết nối và nguồn video.")
        self.progress_value.set(0)
        threading.Thread(target=self._download, args=(url, folder, telegram, mode, None, x_token), daemon=True).start()

    def _begin(self):
        self.busy = True
        self.download_button.config(state="disabled")
        self.folder_button.config(state="disabled")
        self.settings_button.config(state="disabled")
        self.download_only_button.config(state="disabled")
        self.token_entry.config(state="disabled")
        self.channel_entry.config(state="disabled")
        self.mode_entry.config(state="disabled")
        self.manage_button.config(state="disabled")
        self.save_token_button.config(state="disabled")
        self.delete_token_button.config(state="disabled")
        self.x_token_entry.config(state="disabled")
        self.save_x_token_button.config(state="disabled")
        self.delete_x_token_button.config(state="disabled")
        self.retry_button.config(state="disabled")

    def retry_post(self):
        if self.busy or self.post_retry is None:
            return
        retry = self.post_retry
        try:
            if self.channel_manager is not None and self.channel_manager.winfo_exists():
                raise ValueError("Hãy đóng cửa sổ quản lý kênh trước khi thử lại.")
            index = self.channel_entry.current()
            if retry.sent == 0 and 0 <= index < len(self.channels):
                retry = replace(retry, channel=self.channels[index]["id"])
            token, _ = validate_telegram_settings(self.telegram_token.get(), retry.channel)
            if retry.sent == 0:
                mode = self._content_mode()
                if mode != retry.mode:
                    if retry.prepared and retry.original_text is None:
                        raise ValueError("Không còn nội dung gốc để đổi chế độ. Hãy tải lại bài viết.")
                    retry = replace(retry, mode=mode, text=retry.original_text if retry.prepared else retry.text,
                                    prepared=False, original_text=None)
            for path in retry.paths[retry.sent:]:
                if not path.is_file():
                    raise ValueError(f"Không tìm thấy tệp: {path}. Hãy tải lại video.")
        except ValueError as exc:
            self.status.set("Chưa thể thử đăng lại.")
            self.detail.set(str(exc))
            return
        if not messagebox.askyesno(
            "Thử đăng lại?",
            f"Sẽ gửi những video và phần văn bản chưa xác nhận tới {retry.channel}. "
            "Nếu kết nối bị gián đoạn, nội dung đang gửi có thể đã được đăng. "
            "Hãy kiểm tra kênh để tránh đăng trùng. Tiếp tục?",
            parent=self,
        ):
            return
        try:
            self._save_token_if_changed(token)
        except TokenStoreError as exc:
            self.status.set("Không lưu được token.")
            self.detail.set(str(exc))
            return
        self.post_retry = retry
        self._begin()
        self.status.set("Đang thử đăng lại lên Telegram…")
        self.detail.set(f"Đã xác nhận {retry.sent}/{len(retry.paths)} video.")
        threading.Thread(target=self._upload, args=(retry, token), daemon=True).start()

    def _download(self, url, folder, telegram, mode=TRANSLATE, text_override=None, x_token=None):
        completed = []

        def hook(data):
            if data["status"] == "downloading":
                total = data.get("total_bytes") or data.get("total_bytes_estimate")
                percent = min(100, data.get("downloaded_bytes", 0) * 100 / total) if total else None
                self.events.put(("progress", percent))
                speed = data.get("speed")
                if isinstance(speed, (int, float)) and math.isfinite(speed) and speed >= 0:
                    self.events.put(("download_speed", speed))
            elif data["status"] == "finished":
                self.events.put(("processing", None))

        options = {
            "outtmpl": str(folder / "%(uploader,channel|X)s_%(id)s.%(ext)s"),
            "format": "best[ext=mp4]/best/bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio",
            "windowsfilenames": True,
            "restrictfilenames": False,
            "progress_hooks": [hook],
            "logger": QuietLogger(),
            "noplaylist": urlsplit(url).hostname in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"),
            "socket_timeout": 20,
            "retries": 3,
        }
        try:
            options["ffmpeg_location"] = imageio_ffmpeg.get_ffmpeg_exe()
            with yt_dlp.YoutubeDL(options) as downloader:
                downloader.add_post_processor(RecordFile(downloader, completed), when="after_move")
                if urlsplit(url).hostname in ("threads.net", "www.threads.net", "threads.com", "www.threads.com"):
                    downloader.add_info_extractor(ThreadsEmbedIE(downloader))
                    info = downloader.extract_info(url, download=True, ie_key=ThreadsEmbedIE.ie_key())
                else:
                    info = downloader.extract_info(url, download=True)
            if not isinstance(info, dict):
                raise RuntimeError("Không lấy được thông tin bài viết.")
            if not completed:
                raise RuntimeError("Không tìm thấy video trong bài viết.")
            missing = [path for path in completed if not path.is_file()]
            if missing:
                raise RuntimeError(f"Không tìm thấy tệp sau khi tải: {missing[0]}")
        except Exception as exc:
            self.events.put(("error", str(exc)))
            return

        entries = info.get("entries")
        videos = [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else [info]
        audio_warning = ("Nguồn không cung cấp âm thanh cho một hoặc nhiều video."
                         if any(entry.get("acodec") == "none" for entry in videos) else None)
        if telegram:
            text = text_override
            warning = audio_warning
            if text is None:
                description = info.get("description")
                if not description and isinstance(info.get("entries"), list):
                    description = next((entry.get("description") for entry in info["entries"]
                                        if isinstance(entry, dict) and entry.get("description")), None)
                text = description if isinstance(description, str) else ""
                text_warning = ("Text từ nguồn có thể bị rút gọn hoặc mất xuống dòng."
                                if text.strip()
                                else "Không lấy được text; video sẽ được đăng không có nội dung.")
                if x_token and is_x_url(url):
                    try:
                        post_id = re.search(r"/status/(\d+)", url).group(1)
                        text = XClient(x_token).post_text(post_id)
                        text_warning = None
                    except (MonitorError, ValueError) as exc:
                        text_warning = f"Không lấy được text qua X API: {exc} {text_warning}"
                warning = " ".join(part for part in (audio_warning, text_warning) if part) or None
            self._upload(PostRetry(tuple(completed), 0, url, telegram[1], text, mode=mode,
                                   text_warning=warning), telegram[0])
        else:
            self.events.put(("done", (completed, False, audio_warning)))

    def _upload(self, retry, token):
        self.events.put(("uploading", retry.paths))
        sent = retry.sent
        text_sent = retry.text_sent
        try:
            if retry.text and not retry.prepared:
                prepare_text = getattr(self, "_process_post_text", process_post_text)
                retry = replace(retry, text=prepare_text(retry.text, retry.mode),
                                original_text=retry.text, prepared=True)
            caption, remaining_text = split_post_text(retry.text)
            self.events.put(("sending", None))
            if sent == 0:
                send_video(token, retry.channel, retry.paths[0], caption)
                sent = 1
            for chunk in remaining_text[text_sent:]:
                send_text(token, retry.channel, chunk)
                text_sent += 1
            for path in retry.paths[sent:]:
                send_video(token, retry.channel, path, "")
                sent += 1
        except (TelegramError, TranslationError) as exc:
            self.events.put(("telegram_error", (replace(retry, sent=sent, text_sent=text_sent), str(exc))))
            return
        self.events.put(("done", (retry.paths, True, retry.text_warning)))

    def _drain(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "progress":
                    self.status.set("Đang tải video…")
                    if value is not None:
                        self.progress_value.set(value)
                        self.detail.set(f"Đã tải {value:.0f}%.")
                    else:
                        self.detail.set("Đang tải, chưa xác định được tổng dung lượng.")
                elif kind == "processing":
                    self.status.set("Đang hoàn tất…")
                    self.detail.set("Đang lưu tệp vào thư mục đã chọn.")
                elif kind == "uploading":
                    self.status.set("Đang chuẩn bị nội dung…")
                    self.detail.set(f"Đã tải {len(value)} video. Lần dịch đầu có thể cần tải mô hình.")
                    self.last_file = value[-1]
                    self.reveal_button.config(state="normal")
                elif kind == "sending":
                    self.status.set("Đang gửi lên Telegram…")
                    self.detail.set("Đang chờ Telegram xác nhận. Không thử lại khi tác vụ còn chạy.")
                elif kind == "done":
                    completed, posted, warning = value
                    if self.active_input is not None and self.url.get() == self.active_input:
                        self.url.set("")
                    self.active_input = None
                    self.post_retry = None
                    self.active_like = None
                    self.retry_button.pack_forget()
                    self.progress_value.set(100)
                    self.status.set("Đã tải và đăng Telegram!" if posted else "Tải xong!")
                    self.last_file = completed[-1]
                    self.detail.set(f"Đã lưu {len(completed)} video. Tệp cuối: {self.last_file}")
                    if self.monitor_failure:
                        self.status.set("Đã đăng; theo dõi X đã dừng.")
                        self.detail.set(self.monitor_failure)
                    if warning:
                        if not self.monitor_failure:
                            self.status.set("Đã đăng; có lưu ý." if posted else "Đã tải; có lưu ý.")
                        self.detail.set(warning + " " + self.detail.get())
                    self.reveal_button.config(state="normal")
                    self._finish()
                elif kind == "telegram_error":
                    retry, message = value
                    self.post_retry = retry
                    if self.active_like is not None:
                        self._stop_monitor()
                    self.progress_value.set(100)
                    self.last_file = retry.paths[-1]
                    self.reveal_button.config(state="normal")
                    self.status.set("Đã tải, nhưng chưa đăng hết lên Telegram.")
                    self.detail.set(f"Đã đăng {retry.sent}/{len(retry.paths)} video tới {retry.channel}. Tệp cuối: {self.last_file}. {message}")
                    if retry.text_warning:
                        self.detail.set(self.detail.get() + " " + retry.text_warning)
                    if self.active_like is not None:
                        self._notify_background_error()
                    self._finish()
                    self.retry_button.pack(side="right", padx=(8, 0))
                elif kind == "error":
                    was_like = self.active_like is not None
                    if was_like:
                        self.like_queue.insert(0, self.active_like)
                        self.active_like = None
                        self._stop_monitor()
                    self.status.set("Không tải được video.")
                    self.detail.set(("Đã dừng theo dõi; khởi động lại để thử bài đang chờ. " if was_like else "") + "Kiểm tra link và quyền truy cập. Nguồn video có thể yêu cầu đăng nhập hoặc hạn chế truy cập. Chi tiết: " + value)
                    if was_like:
                        self._notify_background_error()
                    self._finish()
                    self.download_button.config(text="Thử tải lại" if self.download_only else "Thử đăng lại")
                elif kind == "monitor_ready" and value is self.monitor and self.monitor_running:
                    self.monitor_ready = True
                    self.monitor_status.set("Đang theo dõi")
                    if not self.busy:
                        self.status.set("Đang theo dõi lượt thích X.")
                        self.detail.set("Kiểm tra mỗi 60 giây; chỉ xử lý lượt thích mới sau khi bắt đầu.")
                elif kind == "monitor_post":
                    monitor, post = value
                    if (monitor is self.monitor
                            and (self.active_like is None or self.active_like[0].id != post.id)
                            and all(queued.id != post.id for queued, _ in self.like_queue)):
                        self.like_queue.append((post, self.monitor_settings))
                elif kind == "monitor_error":
                    monitor, message = value
                    if monitor is self.monitor and self.monitor_running:
                        self._stop_monitor()
                        self.monitor_failure = message
                        self.monitor_status.set("Đã dừng do lỗi")
                        self.status.set("Không thể theo dõi lượt thích X.")
                        self.detail.set(message)
                        self._notify_background_error()
                elif kind == "monitor_stopped" and value is self.monitor:
                    self.monitor = None
                elif kind == "tray_ready":
                    self.tray_ready = True
                elif kind == "tray_error":
                    self.tray_ready = False
                    self.status.set("Không khởi động được khay hệ thống.")
                    self.detail.set(value + " Đóng cửa sổ sẽ thoát ứng dụng.")
                elif kind == "tray_show":
                    self.show_window()
                elif kind == "tray_exit":
                    self.show_window()
                    if self.exit_app():
                        return
        except queue.Empty:
            pass
        self._start_queued_like()
        self.after(100, self._drain)

    def _finish(self):
        self.busy = False
        self.download_button.config(state="normal", text="Đăng lên Telegram")
        self.folder_button.config(state="normal")
        self.settings_button.config(state="normal")
        self.download_only_button.config(state="normal")
        self.token_entry.config(state="normal")
        self.channel_entry.config(state="readonly")
        self.mode_entry.config(state="readonly")
        self.manage_button.config(state="normal")
        self.save_token_button.config(state="normal")
        self.delete_token_button.config(state="normal")
        self.x_token_entry.config(state="normal")
        self.save_x_token_button.config(state="normal")
        self.delete_x_token_button.config(state="normal")
        self.retry_button.config(state="normal")


if __name__ == "__main__":
    App().mainloop()
