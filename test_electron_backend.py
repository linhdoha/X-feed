import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from channel_store import load_channels, save_channels
import electron_backend
from electron_backend import PostRetry, Service
from like_monitor import LikedPost
from mode_store import save_folder, save_mode
from translator import ORIGINAL, TRANSLATE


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

    def test_download_only_and_monitor_are_independent(self):
        self.telegram.value = None
        self.service.telegram_token = None
        with patch.object(self.service, "_launch") as launch:
            self.service.start("https://x.com/user/status/123", download_only=True)
        self.assertIsNone(launch.call_args.args[3])
        self.service.busy = False
        self.service.telegram_token = "123:abc"
        with self.assertRaisesRegex(ValueError, "OAuth"):
            self.service.toggle_monitor(True, "@news")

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

    def test_monitor_queues_posts_and_keeps_failed_post(self):
        self.service.x_token = "oauth-token"
        post = LikedPost("123", "hello", True)
        with patch("electron_backend.LikeMonitor") as factory, patch.object(self.service, "_launch") as launch:
            self.service.toggle_monitor(True, "@news")
            monitor = factory.return_value
            self.service.handle_event("monitor_ready", monitor)
            self.service.handle_event("monitor_post", (monitor, post))
            self.assertTrue(self.service.busy)
            self.assertEqual(launch.call_args.args[1], post.url)
            self.service.handle_event("error", "network")
        self.assertFalse(self.service.monitor_running)
        self.assertEqual(self.service.like_queue[0][0], post)
        self.assertEqual(self.notifications[0][0], "background_error")

    def test_channel_changes_detect_external_updates(self):
        save_channels(self.channels, [{"name": "External", "id": "@external"}])
        with self.assertRaisesRegex(ValueError, "đã thay đổi"):
            self.service.set_channels([{"name": "New", "id": "@new"}])
        self.assertEqual(load_channels(self.channels)[0]["id"], "@external")

    def test_json_transport_reports_validation_errors_and_keeps_running(self):
        class TextStream(io.StringIO):
            def reconfigure(self, **kwargs):
                pass

        requests = [
            {"id": 1, "method": "start", "params": {"url": "invalid", "download_only": True}},
            {"id": 2, "method": "state", "params": {}},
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
        self.assertNotIn("123:abc", output_stream.getvalue())


if __name__ == "__main__":
    unittest.main()
