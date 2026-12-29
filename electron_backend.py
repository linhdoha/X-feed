"""Local, line-delimited JSON service for the Electron desktop interface."""

import json
import queue
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

from app import App, PostRetry, normalize_url
from channel_store import default_path, load_channels, save_channels
from like_monitor import LikeMonitor, validate_x_token
from mode_store import load_folder, load_mode, save_folder, save_mode
from telegram_upload import validate_telegram_settings, validate_telegram_token
from token_store import TokenStore, TokenStoreError
from translator import TRANSLATE
from translation_worker import process_with_timeout, worker_main
from edge_jobs import EdgeJobs


class Service:
    # Keep download, translation, and retry behavior shared with the existing app.
    _download = App._download
    _upload = App._upload
    _process_post_text = staticmethod(process_with_timeout)

    def __init__(self, channel_path=None, token_store=None, x_token_store=None, notify=None):
        self.events = queue.Queue()
        self.notify = notify or (lambda event, data: None)
        self.channel_path = channel_path or default_path()
        self.mode_path = self.channel_path.with_name("settings.json")
        self.folder_path = self.channel_path.with_name("download-folder.json")
        self.token_store = token_store or TokenStore()
        self.x_token_store = x_token_store or TokenStore("X Video Downloader/X OAuth", validate_x_token)
        self.channels = []
        self.channel_error = None
        self.mode = TRANSLATE
        self.mode_error = None
        self.folder = str(Path.home() / "Downloads")
        self.folder_error = None
        self.telegram_token = None
        self.token_error = None
        self.x_token = None
        self.x_token_error = None
        for attr, error_attr, load in (
            ("channels", "channel_error", lambda: load_channels(self.channel_path)),
            ("mode", "mode_error", lambda: load_mode(self.mode_path)),
            ("folder", "folder_error", lambda: load_folder(self.folder_path) or self.folder),
            ("telegram_token", "token_error", self.token_store.load),
            ("x_token", "x_token_error", self.x_token_store.load),
        ):
            try:
                setattr(self, attr, load())
            except (OSError, ValueError, TokenStoreError) as exc:
                setattr(self, error_attr, str(exc))
        if not Path(self.folder).is_dir():
            self.folder_error = "Thư mục tải không tồn tại. Hãy chọn lại thư mục."
        self.status = "Sẵn sàng đăng video."
        self.detail = "Dán link bài viết hoặc video để bắt đầu."
        self.progress = 0
        self.progress_known = False
        self.download_speed_samples = []
        self.busy = False
        self.download_only = False
        self.last_file = None
        self.post_retry = None
        self.active_input = None
        self.active_like = None
        self.monitor = None
        self.monitor_running = False
        self.monitor_ready = False
        self.monitor_status = "Đang tắt"
        self.monitor_settings = None
        self.monitor_failure = None
        self.like_queue = []
        self.active_edge_id = None
        self.active_edge_channel = None
        self.edge = EdgeJobs(self)

    def state(self):
        return {
            "channels": self.channels,
            "channelError": self.channel_error,
            "mode": self.mode,
            "modeError": self.mode_error,
            "folder": self.folder,
            "folderError": self.folder_error,
            "hasTelegramToken": bool(self.telegram_token),
            "tokenError": self.token_error,
            "hasXToken": bool(self.x_token),
            "xTokenError": self.x_token_error,
            "status": self.status,
            "detail": self.detail,
            "progress": self.progress,
            "progressKnown": self.progress_known,
            "downloadSpeedSamples": self.download_speed_samples,
            "busy": self.busy,
            "lastFile": str(self.last_file) if self.last_file else None,
            "canRetry": self.post_retry is not None,
            "monitorRunning": self.monitor_running,
            "monitorStatus": self.monitor_status,
            "queued": len(self.like_queue),
            "edgeJobs": self.edge.jobs,
            "edgeEnabled": self.edge.enabled,
            "edgeChannel": self.edge.channel,
            "edgeError": self.edge.error or self.edge.status_error,
            "edgeRunning": len(self.edge.running),
        }

    def _idle(self):
        if self.busy:
            raise ValueError("Đang xử lý video; hãy đợi tác vụ hoàn tất.")

    def set_mode(self, mode):
        self._idle()
        save_mode(self.mode_path, mode)
        self.mode = mode
        self.mode_error = None
        self.status = "Đã lưu chế độ nội dung."

    def set_folder(self, folder):
        self._idle()
        if not isinstance(folder, str) or not Path(folder).is_dir():
            raise ValueError("Thư mục lưu không tồn tại.")
        save_folder(self.folder_path, folder)
        self.folder = folder
        self.folder_error = None
        self.status = "Đã lưu thư mục tải."
        self.detail = folder

    def set_channels(self, channels):
        self._idle()
        if self.channel_error:
            raise ValueError(self.channel_error)
        if load_channels(self.channel_path) != self.channels:
            raise ValueError("Danh sách kênh đã thay đổi ở ứng dụng khác. Hãy mở lại ứng dụng.")
        self.channels = save_channels(self.channel_path, channels)
        self.status = "Đã lưu danh sách kênh."

    def save_token(self, kind, value):
        self._idle()
        if kind == "telegram":
            self.telegram_token = self.token_store.save(validate_telegram_token(value))
            self.token_error = None
        elif kind == "x":
            if self.monitor is not None:
                raise ValueError("Hãy dừng theo dõi trước khi thay đổi token X.")
            self.x_token = self.x_token_store.save(validate_x_token(value))
            self.x_token_error = None
        else:
            raise ValueError("Loại token không hợp lệ.")
        self.status = "Đã lưu token."
        self.detail = "Token được lưu trong Windows Credential Manager."

    def delete_token(self, kind):
        self._idle()
        if kind == "telegram":
            self.token_store.delete()
            self.telegram_token = None
            self.token_error = None
        elif kind == "x":
            if self.monitor is not None:
                raise ValueError("Hãy dừng theo dõi trước khi xóa token X.")
            self.x_token_store.delete()
            self.x_token = None
            self.x_token_error = None
        else:
            raise ValueError("Loại token không hợp lệ.")
        self.status = "Đã xóa token."

    def _channel(self, channel):
        if self.channel_error:
            raise ValueError(self.channel_error)
        if not any(item["id"] == channel for item in self.channels):
            raise ValueError("Hãy chọn kênh Telegram đã lưu hoặc thêm kênh trong Cài đặt.")
        return channel

    def _folder(self):
        folder = Path(self.folder)
        if not folder.is_dir():
            raise ValueError("Thư mục lưu không tồn tại. Hãy chọn lại thư mục.")
        return folder

    def _mode(self):
        if self.mode_error:
            raise ValueError("Chưa đọc được chế độ nội dung. Hãy chọn lại chế độ.")
        return self.mode

    def _launch(self, function, *args):
        def run():
            try:
                function(*args)
            except Exception as exc:
                print(f"Veyra worker failed: {type(exc).__name__}", file=sys.stderr, flush=True)
                self.events.put(("error", "Tác vụ gặp lỗi nội bộ. Hãy thử lại."))
        threading.Thread(target=run, daemon=True).start()

    def start(self, url, channel="", download_only=False, discard_retry=False, edge_id=None):
        self._idle()
        normalized = normalize_url(url)
        if edge_id:
            job = self.edge.find(edge_id)
            if job["url"] != normalized or edge_id in self.edge.running:
                raise ValueError("Bài Edge đã thay đổi hoặc đang được xử lý.")
        folder = self._folder()
        telegram = None
        mode = None
        if not download_only:
            telegram = validate_telegram_settings(self.telegram_token or "", self._channel(channel))
            mode = self._mode()
        if self.post_retry and not discard_retry:
            raise ValueError("Hãy xác nhận bỏ lần đăng chưa hoàn tất trước khi tải bài mới.")
        if edge_id:
            self.edge.manual_begin(edge_id, channel if not download_only else None)
        self.post_retry = None
        self.active_input = url
        self.active_edge_id = edge_id
        self.active_edge_channel = channel if not download_only else None
        self.active_like = None
        self.download_only = bool(download_only)
        self.last_file = None
        self.busy = True
        self.progress = 0
        self.progress_known = False
        self.download_speed_samples = []
        self.status = "Đang lấy video…"
        self.detail = "Vui lòng đợi. Tốc độ phụ thuộc vào kết nối và nguồn video."
        self._launch(self._download, normalized, folder, telegram, mode, None, self.x_token)

    def retry(self, channel):
        self._idle()
        if self.post_retry is None:
            raise ValueError("Không có bài đăng cần thử lại.")
        retry = self.post_retry
        if retry.sent == 0:
            retry = replace(retry, channel=self._channel(channel))
        token, _ = validate_telegram_settings(self.telegram_token or "", retry.channel)
        if retry.sent == 0 and self._mode() != retry.mode:
            if retry.prepared and retry.original_text is None:
                raise ValueError("Không còn nội dung gốc để đổi chế độ. Hãy tải lại bài viết.")
            retry = replace(retry, mode=self.mode, text=retry.original_text if retry.prepared else retry.text,
                            prepared=False, original_text=None)
        for path in retry.paths[retry.sent:]:
            if not path.is_file():
                raise ValueError(f"Không tìm thấy tệp: {path}. Hãy tải lại video.")
        if self.active_edge_id:
            self.edge.manual_begin(self.active_edge_id, retry.channel)
            self.active_edge_channel = retry.channel
        self.post_retry = retry
        self.busy = True
        self.status = "Đang thử đăng lại lên Telegram…"
        self.detail = f"Đã xác nhận {retry.sent}/{len(retry.paths)} video."
        self._launch(self._upload, retry, token)

    def toggle_monitor(self, enabled, channel=""):
        if not enabled:
            self._stop_monitor()
            self.status = "Đã dừng theo dõi lượt thích."
            self.detail = "Các bài đang chờ chỉ được giữ khi ứng dụng còn mở."
            return
        if self.monitor_running:
            return
        if self.monitor is not None:
            raise ValueError("Đang dừng theo dõi; vui lòng đợi.")
        if self.busy or self.post_retry is not None:
            raise ValueError("Hãy hoàn tất hoặc xử lý lần đăng hiện tại trước.")
        telegram = validate_telegram_settings(self.telegram_token or "", self._channel(channel))
        mode = self._mode()
        if not self.x_token:
            raise ValueError("Cần OAuth X để theo dõi lượt thích. Bạn vẫn có thể đăng thủ công.")
        token = validate_x_token(self.x_token)
        self._folder()
        self.monitor_settings = (telegram[1], mode)
        self.monitor = LikeMonitor(token, self.events)
        self.monitor_running = True
        self.monitor_ready = False
        self.monitor_failure = None
        self.monitor_status = "Đang kết nối"
        self.status = "Đang kết nối API X…"
        self.detail = f"Bài mới có video sẽ được đăng tới {telegram[1]}."
        self.monitor.start()

    def _stop_monitor(self):
        self.monitor_running = False
        self.monitor_ready = False
        if self.monitor is not None:
            self.monitor.stop()
        self.monitor_status = "Đang tắt"

    def _start_queued_like(self):
        if not self.monitor_running or not self.monitor_ready or self.busy or self.post_retry or not self.like_queue:
            return
        post, (channel, mode) = self.like_queue[0]
        try:
            folder = self._folder()
            telegram = validate_telegram_settings(self.telegram_token or "", channel)
        except ValueError as exc:
            self._stop_monitor()
            self.status = "Đã dừng theo dõi; chưa thể xử lý bài đang chờ."
            self.detail = str(exc)
            self.notify("background_error", self.detail)
            return
        self.active_like = self.like_queue.pop(0)
        self.active_input = None
        self.download_only = False
        self.last_file = None
        self.busy = True
        self.progress = 0
        self.progress_known = False
        self.download_speed_samples = []
        self.status = "Đang xử lý bài X đã thích…"
        self.detail = f"Đang tải {post.url} và đăng tới {telegram[1]}."
        self._launch(self._download, post.url, folder, telegram, mode, post.text)

    def handle_event(self, kind, value):
        if kind == "edge_event":
            self.edge.event(*value)
        elif kind == "progress":
            self.status = "Đang tải video…"
            self.progress_known = value is not None
            if value is not None:
                self.progress = value
                self.detail = f"Đã tải {value:.0f}%."
            else:
                self.detail = "Đang tải, chưa xác định được tổng dung lượng."
        elif kind == "download_speed":
            self.download_speed_samples.append({"time": int(time.time() * 1000), "bytesPerSecond": value})
            self.download_speed_samples = self.download_speed_samples[-60:]
        elif kind == "processing":
            self.status = "Đang hoàn tất…"
            self.detail = "Đang lưu tệp vào thư mục đã chọn."
        elif kind == "uploading":
            self.status = "Đang chuẩn bị nội dung…"
            self.detail = f"Đã tải {len(value)} video. Lần dịch đầu có thể cần tải mô hình."
            self.last_file = value[-1]
        elif kind == "sending":
            self.status = "Đang gửi lên Telegram…"
            self.detail = "Đang chờ Telegram xác nhận. Không thử lại khi tác vụ còn chạy."
        elif kind == "done":
            completed, posted, warning = value
            if self.active_edge_id:
                self.edge.manual_end(self.active_edge_id, self.active_edge_channel, posted=posted,
                                     video=completed[0] if completed else None)
            self.active_edge_id = None
            self.active_edge_channel = None
            if self.active_input is not None:
                self.notify("clear_url", self.active_input)
            self.active_input = None
            self.post_retry = None
            self.active_like = None
            self.busy = False
            self.progress = 100
            self.progress_known = True
            self.last_file = completed[-1]
            self.status = "Đã tải và đăng Telegram!" if posted else "Tải xong!"
            self.detail = f"Đã lưu {len(completed)} video. Tệp cuối: {self.last_file}"
            if self.monitor_failure:
                self.status = "Đã đăng; theo dõi X đã dừng."
                self.detail = self.monitor_failure
            if warning:
                if not self.monitor_failure:
                    self.status = "Đã đăng; có lưu ý." if posted else "Đã tải; có lưu ý."
                self.detail = warning + " " + self.detail
        elif kind == "telegram_error":
            retry, message = value
            if self.active_edge_id:
                self.edge.manual_end(self.active_edge_id, self.active_edge_channel,
                                     error=f"{message} Kiểm tra kênh trước khi đăng lại.")
            self.post_retry = retry
            if self.active_like is not None:
                self._stop_monitor()
            self.busy = False
            self.progress = 100
            self.progress_known = True
            self.last_file = retry.paths[-1]
            self.status = "Đã tải, nhưng chưa đăng hết lên Telegram."
            self.detail = f"Đã đăng {retry.sent}/{len(retry.paths)} video tới {retry.channel}. Tệp cuối: {self.last_file}. {message}"
            if retry.text_warning:
                self.detail += " " + retry.text_warning
            if self.active_like is not None:
                self.notify("background_error", self.detail)
        elif kind == "error":
            if self.active_edge_id:
                self.edge.manual_end(self.active_edge_id, self.active_edge_channel, error=str(value))
                self.active_edge_id = None
                self.active_edge_channel = None
            was_like = self.active_like is not None
            if was_like:
                self.like_queue.insert(0, self.active_like)
                self.active_like = None
                self._stop_monitor()
            self.busy = False
            self.status = "Không tải được video."
            self.detail = ("Đã dừng theo dõi; khởi động lại để thử bài đang chờ. " if was_like else "") + \
                "Kiểm tra link và quyền truy cập. Chi tiết: " + value
            if was_like:
                self.notify("background_error", self.detail)
        elif kind == "monitor_ready" and value is self.monitor and self.monitor_running:
            self.monitor_ready = True
            self.monitor_status = "Đang theo dõi"
            if not self.busy:
                self.status = "Đang theo dõi lượt thích X."
                self.detail = "Kiểm tra mỗi 60 giây; chỉ xử lý lượt thích mới sau khi bắt đầu."
        elif kind == "monitor_post":
            monitor, post = value
            if (monitor is self.monitor and self.monitor_settings
                    and (self.active_like is None or self.active_like[0].id != post.id)
                    and all(queued.id != post.id for queued, _ in self.like_queue)):
                self.like_queue.append((post, self.monitor_settings))
        elif kind == "monitor_error":
            monitor, message = value
            if monitor is self.monitor and self.monitor_running:
                self._stop_monitor()
                self.monitor_failure = message
                self.monitor_status = "Đã dừng do lỗi"
                self.status = "Không thể theo dõi lượt thích X."
                self.detail = message
                self.notify("background_error", message)
        elif kind == "monitor_stopped" and value is self.monitor:
            self.monitor = None
        self._start_queued_like()


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")

    def send(message):
        print(json.dumps(message, ensure_ascii=False), flush=True)

    service = Service(notify=lambda event, data: send({"event": event, "data": data}))

    def read_requests():
        for line in sys.stdin:
            try:
                request = json.loads(line)
            except json.JSONDecodeError:
                service.events.put(("invalid_request", None))
                continue
            service.events.put(("request", request))
        service.events.put(("shutdown", None))

    threading.Thread(target=read_requests, daemon=True).start()
    methods = {
        "set_mode": service.set_mode,
        "set_folder": service.set_folder,
        "set_channels": service.set_channels,
        "save_token": service.save_token,
        "delete_token": service.delete_token,
        "start": service.start,
        "retry": service.retry,
        "toggle_monitor": service.toggle_monitor,
        "edge_add": service.edge.add,
        "edge_toggle": service.edge.toggle,
        "edge_remove": service.edge.remove,
        "edge_preview": service.edge.preview,
    }
    send({"event": "state", "data": service.state()})
    while True:
        kind, value = service.events.get()
        if kind == "shutdown":
            service._stop_monitor()
            return
        if kind == "request":
            request_id = value.get("id") if isinstance(value, dict) else None
            try:
                method = value.get("method")
                params = value.get("params", {})
                if method == "state" and params == {}:
                    pass
                elif method not in methods or not isinstance(params, dict):
                    raise ValueError("Yêu cầu không hợp lệ.")
                else:
                    methods[method](**params)
            except (ValueError, OSError, TokenStoreError, TypeError, AttributeError) as exc:
                send({"id": request_id, "error": str(exc)})
            else:
                send({"id": request_id, "result": service.state()})
        elif kind == "invalid_request":
            send({"event": "protocol_error", "data": "Dữ liệu điều khiển không hợp lệ."})
        else:
            service.handle_event(kind, value)
            send({"event": "state", "data": service.state()})


if __name__ == "__main__":
    if sys.argv[1:] == ["--translation-worker"]:
        worker_main()
    else:
        main()
