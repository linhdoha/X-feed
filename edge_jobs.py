"""Persistent, isolated jobs for links received from the Edge extension."""

import json
import os
import queue
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import imageio_ffmpeg

from app import App, normalize_url
from translator import TranslationError
from translation_worker import process_with_timeout

MAX_PARALLEL = 3
ACTIVE = {"downloading", "preparing", "sending", "previewing", "manual"}


class JobEvents:
    def __init__(self, events, job_id, folder):
        self.events = events
        self.job_id = job_id
        self.folder = folder

    def put(self, event):
        kind, value = event
        if kind == "download_speed":
            return
        if kind == "sending":
            acknowledged = queue.Queue(maxsize=1)
            self.events.put(("edge_event", (self.job_id, kind, value, acknowledged)))
            try:
                saved = acknowledged.get(timeout=30)
            except queue.Empty:
                raise TranslationError("Không lưu được trạng thái trước khi gửi Telegram.") from None
            if not saved:
                raise TranslationError("Không lưu được trạng thái trước khi gửi Telegram.")
            return
        if kind in ("uploading", "done"):
            paths = value if kind == "uploading" else value[0]
            if paths and not (self.folder / "preview.jpg").exists():
                thumbnail = self.folder / "preview.jpg"
                try:
                    subprocess.run(
                        [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", str(paths[0]),
                         "-frames:v", "1", "-vf", "scale=640:-2", str(thumbnail)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=30, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    self.events.put(("edge_event", (self.job_id, "thumbnail", str(thumbnail))))
                except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                    print(f"Veyra preview failed: {exc}", file=sys.stderr, flush=True)
        self.events.put(("edge_event", (self.job_id, kind, value)))


class EdgeWorker:
    _download = App._download
    _upload = App._upload
    _process_post_text = staticmethod(process_with_timeout)

    def __init__(self, events, job_id, folder):
        self.events = JobEvents(events, job_id, folder)


class EdgeJobs:
    def __init__(self, service):
        self.service = service
        self.path = service.channel_path.with_name("edge-history.json")
        self.jobs = []
        self.error = None
        self.status_error = None
        self.enabled = False
        self.channel = None
        self.mode = None
        self.running = set()
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(data, list):
                    raise ValueError("Định dạng lịch sử Edge không hợp lệ.")
                self.jobs = data
                changed = False
                for job in self.jobs:
                    if not isinstance(job, dict) or not all(key in job for key in ("id", "url", "source", "status")):
                        raise ValueError("Một mục trong lịch sử Edge không hợp lệ.")
                    if job.get("status") in ACTIVE:
                        if job["status"] == "previewing" and job.get("priorStatus") == "posted":
                            job["status"] = "posted"
                            job["detail"] = "Xem trước bị gián đoạn; bài đã đăng vẫn được giữ trong lịch sử."
                        else:
                            job["status"] = "interrupted"
                            job["detail"] = "Tác vụ bị gián đoạn. Kiểm tra kênh trước khi đăng lại."
                        job.pop("priorStatus", None)
                        job.pop("priorChannel", None)
                        job.pop("manualStage", None)
                        changed = True
                if changed:
                    self.save()
        except (OSError, ValueError, TypeError) as exc:
            self.jobs = []
            self.error = f"Không đọc được lịch sử Edge: {exc}"

    def save(self):
        if self.error:
            raise ValueError(self.error)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(self.jobs, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self.path)

    def add(self, id, url, source, received_at):
        if self.error:
            raise ValueError(self.error)
        try:
            parsed = uuid.UUID(id)
            if parsed.version != 4 or str(parsed) != id.lower():
                raise ValueError()
        except (ValueError, TypeError, AttributeError):
            raise ValueError("Mã bài Edge không hợp lệ.") from None
        if any(job["id"] == id for job in self.jobs):
            return
        if not isinstance(source, str) or not isinstance(received_at, (int, float)):
            raise ValueError("Thông tin bài Edge không hợp lệ.")
        try:
            normalized = normalize_url(url)
            status, detail = "waiting", ""
        except (ValueError, AttributeError):
            if not isinstance(url, str) or len(url) > 4096:
                raise ValueError("Link Edge không hợp lệ.") from None
            normalized = url
            status, detail = "failed", "Link chưa được trình tải hỗ trợ. Hãy kiểm tra và xử lý thủ công."
        job = {"id": id, "url": normalized, "source": source, "receivedAt": received_at,
               "status": status, "detail": detail, "thumbnail": None, "channel": None,
               "postedAt": None}
        self.jobs.append(job)
        try:
            self.save()
        except (OSError, ValueError):
            self.jobs.pop()
            raise
        self.schedule()

    def toggle(self, enabled, channel=""):
        if not isinstance(enabled, bool):
            raise ValueError("Trạng thái tự đăng không hợp lệ.")
        if enabled:
            if self.error:
                raise ValueError(self.error)
            self.service._folder()
            self.service._mode()
            from telegram_upload import validate_telegram_settings
            validate_telegram_settings(self.service.telegram_token or "", self.service._channel(channel))
            self.channel = channel
            self.mode = self.service.mode
            self.status_error = None
        self.enabled = enabled
        if enabled:
            self.schedule()

    def find(self, id):
        job = next((item for item in self.jobs if item["id"] == id), None)
        if job is None:
            raise ValueError("Không tìm thấy bài Edge.")
        return job

    def remove(self, id):
        job = self.find(id)
        if id in self.running or (self.service.active_edge_id == id and self.service.post_retry is not None):
            raise ValueError("Không thể xóa bài đang xử lý.")
        self.jobs.remove(job)
        try:
            self.save()
        except (OSError, ValueError):
            self.jobs.append(job)
            raise

    def preview(self, id):
        job = self.find(id)
        normalize_url(job["url"])
        if id in self.running:
            raise ValueError("Bài đang được xử lý.")
        if len(self.running) >= MAX_PARALLEL:
            raise ValueError("Đang xử lý 3 bài. Hãy thử xem trước sau.")
        self.launch(job, preview=True)

    def schedule(self):
        if not self.enabled or self.error:
            return
        for job in self.jobs:
            if len(self.running) >= MAX_PARALLEL:
                break
            if job["status"] == "waiting" and job["id"] not in self.running:
                try:
                    self.launch(job)
                except (ValueError, OSError) as exc:
                    self.enabled = False
                    self.status_error = f"Không thể bắt đầu tự đăng: {exc}"
                    self.service.notify("background_error", self.status_error)
                    break

    def launch(self, job, preview=False):
        from telegram_upload import validate_telegram_settings
        normalize_url(job["url"])
        folder = self.service._folder() / "Veyra Edge" / job["id"]
        folder.mkdir(parents=True, exist_ok=True)
        telegram = None if preview else validate_telegram_settings(
            self.service.telegram_token or "", self.service._channel(self.channel))
        old = job.copy()
        if preview:
            job["priorStatus"] = job["status"]
        job.update(status="previewing" if preview else "downloading",
                   detail="Đang tải video xem trước." if preview else "Đang tải video.",
                   downloadProgress=None,
                   channel=job.get("channel") if preview else self.channel)
        try:
            self.save()
        except (OSError, ValueError):
            job.clear()
            job.update(old)
            raise
        self.running.add(job["id"])
        worker = EdgeWorker(self.service.events, job["id"], folder)

        def run():
            try:
                worker._download(job["url"], folder, telegram, self.mode, None, self.service.x_token)
            except Exception as exc:
                print(f"Veyra Edge worker failed: {exc}", file=sys.stderr, flush=True)
                worker.events.put(("error", "Tác vụ gặp lỗi nội bộ. Hãy kiểm tra và thử lại thủ công."))
        threading.Thread(target=run, daemon=True).start()

    def event(self, id, kind, value, acknowledged=None):
        import time
        job = self.find(id)
        if kind == "progress":
            job["downloadProgress"] = value
            job["detail"] = f"Đang tải {value:.0f}%." if value is not None else "Đang tải video."
            return
        if kind == "processing":
            job["detail"] = "Đang hoàn tất video."
            return
        if kind == "thumbnail":
            job["thumbnail"] = value
        elif kind == "uploading":
            job.update(status="preparing", detail="Đang chuẩn bị nội dung.",
                       video=str(value[0]) if value else None)
        elif kind == "sending":
            job.update(status="sending", detail="Đang chờ Telegram xác nhận.")
        elif kind == "done":
            paths, posted, warning = value
            self.running.discard(id)
            previous = job.pop("priorStatus", "waiting")
            job.update(status="posted" if posted else previous,
                       detail=warning or ("Đã đăng lên Telegram." if posted else "Đã tạo xem trước."),
                       postedAt=int(time.time() * 1000) if posted else job.get("postedAt"),
                       video=str(paths[0]) if paths else job.get("video"))
        elif kind == "telegram_error":
            retry, message = value
            self.running.discard(id)
            job.update(status="failed", detail=f"Đã xác nhận {retry.sent}/{len(retry.paths)} video. {message} Kiểm tra kênh trước khi đăng lại.")
        elif kind == "error":
            self.running.discard(id)
            previous = job.pop("priorStatus", None)
            job.update(status=previous or "failed", detail=str(value))
        else:
            return
        try:
            self.save()
        except (OSError, ValueError) as exc:
            self.enabled = False
            self.error = f"Không lưu được lịch sử Edge: {exc}"
            self.service.notify("background_error", self.error)
            if acknowledged is not None:
                acknowledged.put(False)
            return
        if acknowledged is not None:
            acknowledged.put(True)
        self.schedule()

    def manual_begin(self, id, channel, stage="downloading"):
        job = self.find(id)
        if id in self.running:
            raise ValueError("Bài Edge đang được xử lý.")
        if len(self.running) >= MAX_PARALLEL:
            raise ValueError("Đang xử lý 3 bài. Hãy thử lại sau.")
        old = job.copy()
        job.update(status="manual", detail="Đang xử lý thủ công.", priorStatus=job["status"],
                   priorChannel=job.get("channel"), channel=channel, manualStage=stage,
                   downloadProgress=None)
        try:
            self.save()
        except (OSError, ValueError):
            job.clear()
            job.update(old)
            raise
        self.running.add(id)

    def manual_end(self, id, channel, posted=False, error=None, video=None):
        import time
        job = self.find(id)
        self.running.discard(id)
        previous = job.pop("priorStatus", "waiting")
        previous_channel = job.pop("priorChannel", None)
        job.pop("manualStage", None)
        if posted:
            job.update(status="posted", channel=channel, postedAt=int(time.time() * 1000),
                       detail="Đã đăng thủ công lên Telegram.")
        elif error:
            job.update(status="posted" if previous == "posted" else "failed",
                       channel=previous_channel if previous == "posted" else channel, detail=error)
        else:
            job.update(status="posted" if previous == "posted" else "waiting",
                       channel=previous_channel if previous == "posted" else channel, detail="Đã tải thủ công.")
        if video:
            job["video"] = str(video)
        try:
            self.save()
        except (OSError, ValueError) as exc:
            self.enabled = False
            self.error = f"Không lưu được lịch sử Edge: {exc}"
            self.service.notify("background_error", self.error)
            return
        self.schedule()
