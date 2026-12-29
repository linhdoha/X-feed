import io
import json
import queue
import subprocess
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from channel_store import load_channels, save_channels
import electron_backend
from electron_backend import PostRetry, Service
from edge_jobs import JobEvents
from mode_store import save_folder, save_mode
from translator import ORIGINAL, TRANSLATE, TranslationError


class MemoryTokenStore:
    def __init__(self, value=None):
        self.value = value

    def load(self):
        return self.value

    def save(self, value):
        self.value = value
        return value

    def delete(self):
        self.value = None


class ElectronServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.channels = self.path / "channels.json"
        save_channels(self.channels, [{"name": "News", "id": "@news"}])
        save_folder(self.path / "download-folder.json", str(self.path))
        save_mode(self.path / "settings.json", ORIGINAL)
        self.telegram = MemoryTokenStore("123:abc")
        self.x = MemoryTokenStore()
        self.notifications = []
        self.service = Service(self.channels, self.telegram, self.x,
                               lambda kind, data: self.notifications.append((kind, data)))

    def test_existing_settings_are_loaded_without_exposing_tokens(self):
        snapshot = self.service.state()
        self.assertEqual(snapshot["folder"], str(self.path))
        self.assertEqual(snapshot["mode"], ORIGINAL)
        self.assertEqual(snapshot["channels"], [{"name": "News", "id": "@news"}])
        self.assertTrue(snapshot["hasTelegramToken"])
        self.assertFalse(snapshot["hasXToken"])
        self.assertNotIn("123:abc", str(snapshot))

    def test_manual_post_does_not_require_x_and_clears_only_completed_input(self):
        url = "https://x.com/user/status/123"
        with patch.object(self.service, "_launch") as launch:
            self.service.start(url, "@news")
        self.assertTrue(self.service.busy)
        self.assertEqual(launch.call_args.args[3], ("123:abc", "@news"))
        self.assertIsNone(launch.call_args.args[-1])
        completed = self.path / "video.mp4"
        self.service.handle_event("done", ([completed], True, None))
        self.assertFalse(self.service.busy)
        self.assertEqual(self.notifications, [("clear_url", url)])
        self.assertEqual(self.service.last_file, completed)

    def test_download_only_does_not_require_telegram(self):
        self.telegram.value = None
        self.service.telegram_token = None
        with patch.object(self.service, "_launch") as launch:
            self.service.start("https://x.com/user/status/123", download_only=True)
        self.assertIsNone(launch.call_args.args[3])

    def test_optional_x_token_is_still_available_for_manual_posts(self):
        self.service.save_token("x", "oauth-token")
        self.assertTrue(self.service.state()["hasXToken"])
        with patch.object(self.service, "_launch") as launch:
            self.service.start("https://x.com/user/status/123", "@news")
        self.assertEqual(launch.call_args.args[-1], "oauth-token")
        self.service.busy = False
        self.service.delete_token("x")
        self.assertFalse(self.service.state()["hasXToken"])

    def test_download_telemetry_is_bounded_and_reset_for_new_task(self):
        with patch.object(self.service, "_launch"):
            self.service.start("https://x.com/user/status/123", download_only=True)
        self.assertFalse(self.service.state()["progressKnown"])
        self.service.handle_event("progress", 32)
        self.service.handle_event("progress", None)
        self.assertFalse(self.service.state()["progressKnown"])
        for value in range(65):
            self.service.handle_event("download_speed", value)
        samples = self.service.state()["downloadSpeedSamples"]
        self.assertEqual(len(samples), 60)
        self.assertEqual(samples[0]["bytesPerSecond"], 5)
        self.assertEqual(samples[-1]["bytesPerSecond"], 64)
        self.service.busy = False
        with patch.object(self.service, "_launch"):
            self.service.start("https://x.com/user/status/456", download_only=True)
        self.assertEqual(self.service.state()["downloadSpeedSamples"], [])
        self.assertFalse(self.service.state()["progressKnown"])

    def test_edge_download_progress_is_structured_without_speed_events(self):
        job_id = str(uuid.uuid4())
        self.service.edge.add(job_id, "https://x.com/user/status/123", "X", 0)
        job = self.service.edge.find(job_id)
        job["status"] = "downloading"
        self.service.edge.event(job_id, "progress", 46.5)
        self.assertEqual(job["downloadProgress"], 46.5)
        self.service.edge.event(job_id, "progress", None)
        self.assertIsNone(job["downloadProgress"])
        events = queue.Queue()
        JobEvents(events, job_id, self.path).put(("download_speed", 512))
        self.assertTrue(events.empty())

    def test_retry_preserves_confirmed_posts_and_rejects_missing_files(self):
        video = self.path / "video.mp4"
        video.write_bytes(b"video")
        retry = PostRetry((video,), 0, "https://x.com/user/status/123", "@news", "hello", mode=ORIGINAL)
        self.service.handle_event("telegram_error", (retry, "upload failed"))
        self.assertTrue(self.service.state()["canRetry"])
        self.service.mode = TRANSLATE
        with patch.object(self.service, "_launch") as launch:
            self.service.retry("@news")
        self.assertEqual(launch.call_args.args[1].mode, TRANSLATE)
        self.service.busy = False
        video.unlink()
        with self.assertRaisesRegex(ValueError, "Không tìm thấy"):
            self.service.retry("@news")

    def test_translation_timeout_keeps_retry_and_never_sends(self):
        video = self.path / "video.mp4"
        video.write_bytes(b"video")
        retry = PostRetry((video,), 0, "https://x.com/user/status/123", "@news", "Bonjour", mode=TRANSLATE)
        from translator import TranslationError
        with patch.object(self.service, "_process_post_text", side_effect=TranslationError("Dịch quá lâu")), \
             patch("app.send_video") as send:
            self.service._upload(retry, "123:abc")
        send.assert_not_called()
        for kind, value in list(self.service.events.queue):
            self.service.handle_event(kind, value)
        self.assertEqual(self.service.post_retry, retry)
        self.assertFalse(self.service.busy)
        self.assertIn("Dịch quá lâu", self.service.detail)

    def test_preparing_and_sending_are_distinct_stages(self):
        video = self.path / "video.mp4"
        self.service.handle_event("uploading", (video,))
        self.assertIn("chuẩn bị", self.service.status)
        self.service.handle_event("sending", None)
        self.assertIn("Telegram", self.service.status)
        self.assertIn("xác nhận", self.service.detail)

    def test_channel_changes_detect_external_updates(self):
        save_channels(self.channels, [{"name": "External", "id": "@external"}])
        with self.assertRaisesRegex(ValueError, "đã thay đổi"):
            self.service.set_channels([{"name": "New", "id": "@new"}])
        self.assertEqual(load_channels(self.channels)[0]["id"], "@external")

    def test_edge_posts_run_in_parallel_without_blocking_manual_work(self):
        ids = [str(uuid.uuid4()) for _ in range(4)]
        for index, job_id in enumerate(ids):
            self.service.edge.add(job_id, f"https://x.com/user/status/{index + 1}", "X", index)
        reached = threading.Event()
        release = threading.Event()
        started = []
        lock = threading.Lock()

        def fake_download(worker, *args):
            with lock:
                started.append(worker.events.job_id)
                if len(started) == 3:
                    reached.set()
            release.wait(5)

        try:
            with patch("edge_jobs.EdgeWorker._download", fake_download), patch.object(self.service, "_launch"):
                self.service.edge.toggle(True, "@news")
                self.assertTrue(reached.wait(5))
                self.assertEqual(len(self.service.edge.running), 3)
                self.assertEqual(self.service.edge.find(ids[3])["status"], "waiting")
                self.service.start("https://x.com/other/status/999", download_only=True)
                self.assertTrue(self.service.busy)
                self.service.edge.event(ids[0], "done", ([self.path / "video.mp4"], True, None))
                self.assertEqual(self.service.edge.find(ids[0])["status"], "posted")
                self.assertEqual(len(self.service.edge.running), 3)
                self.assertEqual(self.service.edge.find(ids[3])["status"], "downloading")
        finally:
            release.set()

    def test_edge_history_survives_restart_without_reposting_interrupted_jobs(self):
        job_id = str(uuid.uuid4())
        self.service.edge.add(job_id, "https://x.com/user/status/123", "X", 123)
        job = self.service.edge.find(job_id)
        job.update(status="sending", channel="@news")
        self.service.edge.save()
        restored = Service(self.channels, self.telegram, self.x)
        self.assertFalse(restored.edge.enabled)
        self.assertEqual(restored.edge.find(job_id)["status"], "interrupted")
        restored.edge.add(job_id, "https://x.com/user/status/123", "X", 123)
        self.assertEqual(len(restored.edge.jobs), 1)
        with patch("edge_jobs.EdgeWorker._download") as worker:
            restored.edge.toggle(True, "@news")
            worker.assert_not_called()
        self.assertIn("Kiểm tra kênh", restored.edge.find(job_id)["detail"])

    def test_manual_edge_post_is_recorded_and_preview_preserves_history(self):
        job_id = str(uuid.uuid4())
        url = "https://x.com/user/status/123"
        self.service.edge.add(job_id, url, "X", 123)
        video = self.path / "video.mp4"
        video.write_bytes(b"video")
        with patch.object(self.service, "_launch"):
            self.service.start(url, "@news", edge_id=job_id)
        self.assertEqual(self.service.edge.find(job_id)["status"], "manual")
        self.service.handle_event("done", ([video], True, None))
        job = self.service.edge.find(job_id)
        self.assertEqual((job["status"], job["channel"], job["video"]), ("posted", "@news", str(video)))
        posted_at = job["postedAt"]
        with patch("edge_jobs.EdgeWorker._download"):
            self.service.edge.preview(job_id)
        self.service.edge.event(job_id, "done", ([video], False, None))
        self.assertEqual((job["status"], job["channel"], job["postedAt"]), ("posted", "@news", posted_at))

    def test_direct_edge_post_reports_real_stages_without_clearing_draft(self):
        job_id = str(uuid.uuid4())
        url = "https://x.com/user/status/123"
        self.service.edge.add(job_id, url, "X", 123)
        with patch.object(self.service, "_launch"):
            self.service.start(url, "@news", edge_id=job_id)
        job = self.service.edge.find(job_id)
        self.assertEqual(job["manualStage"], "downloading")
        self.assertIsNone(job["downloadProgress"])
        self.service.handle_event("progress", 46.5)
        self.assertEqual(job["downloadProgress"], 46.5)
        self.service.handle_event("progress", None)
        self.assertIsNone(job["downloadProgress"])
        self.service.handle_event("uploading", [self.path / "video.mp4"])
        self.assertEqual(job["manualStage"], "preparing")
        self.service.handle_event("sending", None)
        self.assertEqual(job["manualStage"], "sending")
        self.service.handle_event("done", ([self.path / "video.mp4"], True, None))
        self.assertEqual(job["status"], "posted")
        self.assertNotIn("manualStage", job)
        self.assertFalse(any(event == "clear_url" for event, _ in self.notifications))

    def test_direct_edge_post_respects_auto_post_and_three_slots(self):
        job_id = str(uuid.uuid4())
        url = "https://x.com/user/status/123"
        self.service.edge.add(job_id, url, "X", 123)
        self.service.edge.enabled = True
        with self.assertRaisesRegex(ValueError, "Auto-post"):
            self.service.start(url, "@news", edge_id=job_id)
        self.service.edge.enabled = False
        self.service.edge.running.update({"one", "two", "three"})
        with self.assertRaisesRegex(ValueError, "3 bài"):
            self.service.start(url, "@news", edge_id=job_id)
        self.assertEqual(self.service.edge.find(job_id)["status"], "waiting")

    def test_manual_edge_retry_records_the_actual_channel(self):
        self.service.channels.append({"name": "Other", "id": "@other"})
        job_id = str(uuid.uuid4())
        url = "https://x.com/user/status/123"
        self.service.edge.add(job_id, url, "X", 123)
        video = self.path / "video.mp4"
        video.write_bytes(b"video")
        with patch.object(self.service, "_launch"):
            self.service.start(url, "@news", edge_id=job_id)
            retry = PostRetry((video,), 0, url, "@news", "text", mode=ORIGINAL)
            self.service.handle_event("telegram_error", (retry, "failed"))
            self.service.retry("@other")
            self.service.handle_event("done", ([video], True, None))
        self.assertEqual(self.service.edge.find(job_id)["channel"], "@other")

    def test_downloading_a_posted_item_keeps_its_post_history(self):
        job_id = str(uuid.uuid4())
        url = "https://x.com/user/status/123"
        self.service.edge.add(job_id, url, "X", 123)
        job = self.service.edge.find(job_id)
        job.update(status="posted", channel="@news", postedAt=42)
        self.service.edge.save()
        with patch.object(self.service, "_launch"):
            self.service.start(url, download_only=True, edge_id=job_id)
            self.service.handle_event("done", ([self.path / "video.mp4"], False, None))
        self.assertEqual((job["status"], job["channel"], job["postedAt"]), ("posted", "@news", 42))

    def test_corrupt_edge_history_is_reported_without_breaking_app_state(self):
        (self.path / "edge-history.json").write_text('[null]', encoding="utf-8")
        service = Service(self.channels, self.telegram, self.x)
        self.assertEqual(service.state()["edgeJobs"], [])
        self.assertIn("Không đọc được lịch sử Edge", service.state()["edgeError"])

    def test_unsupported_edge_link_is_kept_as_failed_history(self):
        job_id = str(uuid.uuid4())
        self.service.edge.add(job_id, "https://www.youtube.com/watch?v=short", "YouTube", 123)
        self.assertEqual(self.service.edge.find(job_id)["status"], "failed")
        self.assertEqual(len(self.service.edge.jobs), 1)

    def test_preview_extracts_a_real_thumbnail_from_video(self):
        import imageio_ffmpeg
        video = self.path / "preview.mp4"
        subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-f", "lavfi", "-i",
             "color=c=red:s=64x64:d=1", "-c:v", "mpeg4", str(video)],
            capture_output=True, check=True, timeout=30,
        )
        events = queue.Queue()
        JobEvents(events, "job", self.path).put(("done", ([video], False, None)))
        self.assertTrue((self.path / "preview.jpg").is_file())
        self.assertEqual(events.get_nowait()[1][1], "thumbnail")
        self.assertEqual(events.get_nowait()[1][1], "done")

    def test_auto_post_waits_for_durable_sending_state(self):
        job_id = str(uuid.uuid4())
        self.service.edge.add(job_id, "https://x.com/user/status/123", "X", 123)
        events = JobEvents(self.service.events, job_id, self.path)
        result = []

        def publish():
            try:
                events.put(("sending", None))
                result.append("sent")
            except TranslationError:
                result.append("stopped")

        thread = threading.Thread(target=publish)
        thread.start()
        kind, payload = self.service.events.get(timeout=5)
        self.assertEqual(kind, "edge_event")
        self.assertEqual(result, [])
        self.service.handle_event(kind, payload)
        thread.join(5)
        self.assertEqual(result, ["sent"])
        stored = json.loads(self.service.edge.path.read_text(encoding="utf-8"))
        self.assertEqual(stored[0]["status"], "sending")

        thread = threading.Thread(target=publish)
        thread.start()
        kind, payload = self.service.events.get(timeout=5)
        with patch.object(self.service.edge, "save", side_effect=OSError("disk full")):
            self.service.handle_event(kind, payload)
        thread.join(5)
        self.assertEqual(result[-1], "stopped")
        self.assertIn("Không lưu được lịch sử", self.service.edge.error)

    def test_json_transport_reports_validation_errors_and_keeps_running(self):
        class TextStream(io.StringIO):
            def reconfigure(self, **kwargs):
                pass

        requests = [
            {"id": 1, "method": "start", "params": {"url": "invalid", "download_only": True}},
            {"id": 2, "method": "state", "params": {}},
            {"id": 3, "method": "toggle_monitor", "params": {"enabled": True, "channel": "@news"}},
        ]
        input_stream = TextStream("".join(json.dumps(item) + "\n" for item in requests))
        output_stream = TextStream()
        with patch("electron_backend.sys.stdin", input_stream), \
             patch("electron_backend.sys.stdout", output_stream), \
             patch("electron_backend.default_path", return_value=self.channels), \
             patch("electron_backend.TokenStore", side_effect=[self.telegram, self.x]):
            electron_backend.main()
        messages = [json.loads(line) for line in output_stream.getvalue().splitlines()]
        replies = {message["id"]: message for message in messages if "id" in message}
        self.assertIn("error", replies[1])
        self.assertEqual(replies[2]["result"]["mode"], ORIGINAL)
        self.assertNotIn("monitorRunning", replies[2]["result"])
        self.assertIn("error", replies[3])
        self.assertNotIn("123:abc", output_stream.getvalue())

    def test_json_transport_saves_edge_link_before_replying(self):
        class TextStream(io.StringIO):
            def reconfigure(self, **kwargs):
                pass

        job_id = str(uuid.uuid4())
        request = {"id": 1, "method": "edge_add", "params": {
            "id": job_id, "url": "https://x.com/user/status/123", "source": "X", "received_at": 123,
        }}
        input_stream = TextStream(json.dumps(request) + "\n")
        output_stream = TextStream()
        with patch("electron_backend.sys.stdin", input_stream), \
             patch("electron_backend.sys.stdout", output_stream), \
             patch("electron_backend.default_path", return_value=self.channels), \
             patch("electron_backend.TokenStore", side_effect=[self.telegram, self.x]):
            electron_backend.main()
        replies = [json.loads(line) for line in output_stream.getvalue().splitlines()]
        reply = next(message for message in replies if message.get("id") == 1)
        self.assertEqual(reply["result"]["edgeJobs"][0]["id"], job_id)
        history = json.loads((self.path / "edge-history.json").read_text(encoding="utf-8"))
        self.assertEqual(history[0]["id"], job_id)


if __name__ == "__main__":
    unittest.main()
