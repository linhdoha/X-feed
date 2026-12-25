import os
import queue
import re
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from urllib.parse import urlsplit, urlunsplit

import yt_dlp
from yt_dlp.postprocessor.common import PostProcessor


BG = "#f4f6f9"
WHITE = "#ffffff"
INK = "#172338"
MUTED = "#54657b"
BLUE = "#1557c0"


def normalize_url(text):
    try:
        url = urlsplit(text.strip())
        host = (url.hostname or "").lower()
        if (
            url.scheme.lower() not in ("http", "https")
            or host not in ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com")
            or url.username
            or url.password
            or url.port is not None
            or not re.fullmatch(r"/(?:[A-Za-z0-9_]+|i/web)/status/\d+(?:/video/\d+)?/?", url.path)
        ):
            raise ValueError
    except ValueError:
        raise ValueError("Hãy dán link bài viết X hợp lệ, ví dụ https://x.com/ten/status/123.") from None
    return urlunsplit(("https", host, url.path.rstrip("/"), "", ""))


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
    def __init__(self):
        super().__init__()
        self.title("X Video Downloader")
        self.configure(bg=BG)
        self.geometry("680x610")
        self.minsize(610, 570)
        self.events = queue.Queue()
        self.busy = False
        self.last_file = None
        self.url = tk.StringVar()
        self.folder = tk.StringVar(value=str(Path.home() / "Downloads"))
        self.status = tk.StringVar(value="Sẵn sàng tải video công khai.")
        self.detail = tk.StringVar(value="Video sẽ được lưu vào thư mục bên dưới.")
        self.progress_value = tk.DoubleVar(value=0)
        self._build()
        self.after(100, self._drain)

    def _build(self):
        self.option_add("*Font", ("Segoe UI", 10))
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Download.Horizontal.TProgressbar", troughcolor="#e2e8f0", background=BLUE, bordercolor="#e2e8f0", lightcolor=BLUE, darkcolor=BLUE, thickness=7)

        shell = tk.Frame(self, bg=BG, padx=36, pady=26)
        shell.pack(fill="both", expand=True)
        header = tk.Frame(shell, bg=BG)
        header.pack(fill="x")
        tk.Label(header, text="X", font=("Segoe UI", 17, "bold"), fg=WHITE, bg=INK, width=3, height=1).pack(side="left")
        tk.Label(header, text="VIDEO DOWNLOADER", font=("Segoe UI", 10, "bold"), fg=INK, bg=BG).pack(side="left", padx=12)

        tk.Label(shell, text="Lưu video từ X.", font=("Segoe UI", 25, "bold"), fg=INK, bg=BG, anchor="w").pack(fill="x", pady=(25, 2))
        tk.Label(shell, text="Dán link bài viết và tải về máy chỉ với một lần nhấn.", fg=MUTED, bg=BG, anchor="w").pack(fill="x", pady=(0, 20))

        tk.Label(shell, text="Link bài viết", font=("Segoe UI", 10, "bold"), fg=INK, bg=BG, anchor="w").pack(fill="x", pady=(0, 6))
        row = tk.Frame(shell, bg=BG)
        row.pack(fill="x")
        self.entry = tk.Entry(row, textvariable=self.url, relief="solid", bd=1, font=("Segoe UI", 11), fg=INK, insertbackground=INK)
        self.entry.pack(side="left", fill="x", expand=True, ipady=9)
        tk.Button(row, text="Dán link", command=self.paste, bg=WHITE, fg=INK, activebackground="#e7edf5", relief="solid", bd=1, padx=14, pady=7, cursor="hand2").pack(side="left", padx=(8, 0))
        self.entry.bind("<Return>", lambda event: self.start())

        folder_row = tk.Frame(shell, bg=BG)
        folder_row.pack(fill="x", pady=(19, 0))
        tk.Label(folder_row, text="Lưu vào", font=("Segoe UI", 10, "bold"), fg=INK, bg=BG).pack(side="left")
        self.folder_button = tk.Button(folder_row, text="Đổi thư mục", command=self.choose_folder, bg=BG, fg=BLUE, activebackground=BG, relief="flat", cursor="hand2")
        self.folder_button.pack(side="right")
        tk.Label(shell, textvariable=self.folder, fg=MUTED, bg=BG, anchor="w").pack(fill="x", pady=(0, 13))

        self.download_button = tk.Button(shell, text="Tải video xuống  ↓", command=self.start, bg=BLUE, fg=WHITE, activebackground="#10489f", activeforeground=WHITE, disabledforeground="#c5d5ea", relief="flat", font=("Segoe UI", 11, "bold"), pady=10, cursor="hand2")
        self.download_button.pack(fill="x")

        section = tk.Frame(shell, bg=WHITE, padx=16, pady=12)
        section.pack(fill="x", pady=(20, 0))
        self.status_label = tk.Label(section, textvariable=self.status, font=("Segoe UI", 10, "bold"), fg=INK, bg=WHITE, anchor="w")
        self.status_label.pack(fill="x")
        tk.Label(section, textvariable=self.detail, fg=MUTED, bg=WHITE, anchor="w", justify="left", wraplength=560).pack(fill="x", pady=(3, 8))
        ttk.Progressbar(section, variable=self.progress_value, maximum=100, style="Download.Horizontal.TProgressbar").pack(fill="x")

        footer = tk.Frame(shell, bg=BG)
        footer.pack(fill="x", pady=(12, 0))
        tk.Label(footer, text="Chỉ tải nội dung bạn có quyền lưu.", fg=MUTED, bg=BG, anchor="w").pack(side="left")
        tk.Button(footer, text="Mở thư mục ↗", command=self.open_folder, bg=BG, fg=BLUE, relief="flat", cursor="hand2").pack(side="right")
        self.reveal_button = tk.Button(footer, text="Hiện tệp ↗", command=self.reveal_file, state="disabled", bg=BG, fg=BLUE, relief="flat", cursor="hand2")
        self.reveal_button.pack(side="right")
        self.entry.focus_set()

    def paste(self):
        try:
            self.url.set(self.clipboard_get().strip())
            self.entry.focus_set()
        except tk.TclError:
            self.status.set("Không tìm thấy link trong clipboard.")
            self.detail.set("Hãy sao chép link bài viết X rồi thử lại.")

    def choose_folder(self):
        path = filedialog.askdirectory(initialdir=self.folder.get(), title="Chọn thư mục lưu video")
        if path:
            self.folder.set(path)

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

    def start(self):
        if self.busy:
            return
        try:
            url = normalize_url(self.url.get())
            folder = Path(self.folder.get())
            if not folder.is_dir():
                raise ValueError("Thư mục lưu không tồn tại. Hãy chọn lại thư mục.")
        except ValueError as exc:
            self.status.set("Chưa thể tải video.")
            self.detail.set(str(exc))
            return

        self.busy = True
        self.last_file = None
        self.reveal_button.config(state="disabled")
        self.download_button.config(state="disabled", text="Đang tải…")
        self.folder_button.config(state="disabled")
        self.status.set("Đang lấy video từ X…")
        self.detail.set("Vui lòng đợi. Tốc độ phụ thuộc vào kết nối và X.")
        self.progress_value.set(0)
        threading.Thread(target=self._download, args=(url, folder), daemon=True).start()

    def _download(self, url, folder):
        completed = []

        def hook(data):
            if data["status"] == "downloading":
                total = data.get("total_bytes") or data.get("total_bytes_estimate")
                percent = min(100, data.get("downloaded_bytes", 0) * 100 / total) if total else None
                self.events.put(("progress", percent))
            elif data["status"] == "finished":
                self.events.put(("processing", None))

        options = {
            "outtmpl": str(folder / "%(uploader,channel|X)s_%(id)s.%(ext)s"),
            "format": "best[ext=mp4]/best",
            "windowsfilenames": True,
            "restrictfilenames": False,
            "progress_hooks": [hook],
            "logger": QuietLogger(),
            "noplaylist": False,
            "socket_timeout": 20,
            "retries": 3,
        }
        try:
            with yt_dlp.YoutubeDL(options) as downloader:
                downloader.add_post_processor(RecordFile(downloader, completed), when="after_move")
                result = downloader.download([url])
            if result:
                raise RuntimeError(f"Trình tải trả về mã lỗi {result}.")
            if not completed:
                raise RuntimeError("Không tìm thấy video trong bài viết.")
            missing = [path for path in completed if not path.is_file()]
            if missing:
                raise RuntimeError(f"Không tìm thấy tệp sau khi tải: {missing[0]}")
            self.events.put(("done", completed))
        except Exception as exc:
            self.events.put(("error", str(exc)))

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
                elif kind == "done":
                    self.progress_value.set(100)
                    self.status.set("Tải xong!")
                    self.last_file = value[-1]
                    self.detail.set(f"Đã lưu {len(value)} video. Tệp cuối: {self.last_file}")
                    self.reveal_button.config(state="normal")
                    self._finish()
                elif kind == "error":
                    self.status.set("Không tải được video.")
                    self.detail.set("Kiểm tra link và quyền truy cập. X có thể yêu cầu đăng nhập hoặc hạn chế truy cập. Chi tiết: " + value)
                    self._finish()
        except queue.Empty:
            pass
        self.after(100, self._drain)

    def _finish(self):
        self.busy = False
        self.download_button.config(state="normal", text="Tải video xuống  ↓")
        self.folder_button.config(state="normal")


if __name__ == "__main__":
    App().mainloop()
