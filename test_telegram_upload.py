import http.client
import json
import queue
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import patch

from app import App, PostRetry
from telegram_upload import MAX_UPLOAD_BYTES, TelegramError, send_video, split_post_text, validate_telegram_settings
from translator import ORIGINAL


class FakeResponse:
    status = 200
    body = b'{"ok":true,"result":{}}'

    def read(self, size):
        return self.body


class FakeConnection:
    def __init__(self, host, timeout):
        self.host = host
        self.headers = {}
        self.data = b""
        self.response = FakeResponse()
        self.closed = False

    def putrequest(self, method, path):
        self.method, self.path = method, path

    def putheader(self, name, value):
        self.headers[name] = value

    def endheaders(self):
        pass

    def send(self, data):
        self.data += data

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


class TelegramUploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "clip.mp4"
        self.path.write_bytes(b"video data")
        self.connection = FakeConnection("api.telegram.org", 60)
        patcher = patch("telegram_upload.http.client.HTTPSConnection", return_value=self.connection)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_validate_settings(self):
        self.assertEqual(validate_telegram_settings(" 123:abc_DEF-123 ", " @channel "), ("123:abc_DEF-123", "@channel"))
        for token, channel in [("bad", "@channel"), ("123:abc", "https://t.me/channel"), ("123:abc", "@channel\nx")]:
            with self.subTest(token=token, channel=channel), self.assertRaises(ValueError):
                validate_telegram_settings(token, channel)

    def test_text_splitting_preserves_emoji_and_respects_limits(self):
        text = "😀" * 3000 + "\nend"
        caption, rest = split_post_text(text)
        self.assertEqual(caption + "".join(rest), text)
        self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
        self.assertTrue(all(len(part.encode("utf-16-le")) // 2 <= 4096 for part in rest))

    def test_empty_text_and_links_in_original_content(self):
        self.assertEqual(split_post_text(""), ("", []))
        text = "Visit https://example.com for details"
        self.assertEqual(split_post_text(text), (text, []))

    def test_uploads_video_as_multipart_with_source_caption(self):
        send_video("123:abc", "-100123", self.path, "https://x.com/u/status/1")
        self.assertEqual(self.connection.host, "api.telegram.org")
        self.assertEqual(self.connection.path, "/bot123:abc/sendVideo")
        self.assertEqual(int(self.connection.headers["Content-Length"]), len(self.connection.data))
        self.assertIn(b'name="chat_id"\r\n\r\n-100123', self.connection.data)
        self.assertIn(b'https://x.com/u/status/1', self.connection.data)
        self.assertIn(b'name="video"; filename="video.mp4"', self.connection.data)
        self.assertIn(b"video data", self.connection.data)
        self.assertTrue(self.connection.closed)

    def test_non_mp4_is_sent_as_document(self):
        path = self.path.with_suffix(".webm")
        path.write_bytes(b"video data")
        send_video("123:abc", "@channel", path, "https://x.com/u/status/1")
        self.assertEqual(self.connection.path, "/bot123:abc/sendDocument")
        self.assertIn(b'name="document"; filename="video.webm"', self.connection.data)

    def test_rejects_oversize_before_connecting(self):
        with self.path.open("wb") as file:
            file.truncate(MAX_UPLOAD_BYTES + 1)
        with patch("telegram_upload.http.client.HTTPSConnection") as factory:
            with self.assertRaisesRegex(TelegramError, "50 MB"):
                send_video("123:abc", "@channel", self.path, "https://x.com/u/status/1")
            factory.assert_not_called()

    def test_api_errors_redact_token(self):
        self.connection.response.status = 401
        self.connection.response.body = json.dumps({"ok": False, "description": "bad 123:abc"}).encode()
        with self.assertRaises(TelegramError) as error:
            send_video("123:abc", "@channel", self.path, "https://x.com/u/status/1")
        self.assertNotIn("123:abc", str(error.exception))
        self.assertTrue(self.connection.closed)

    def test_network_failure_does_not_expose_token_or_claim_failure(self):
        self.connection.send = lambda data: (_ for _ in ()).throw(OSError("secret 123:abc"))
        with self.assertRaises(TelegramError) as error:
            send_video("123:abc", "@channel", self.path, "https://x.com/u/status/1")
        self.assertNotIn("123:abc", str(error.exception))
        self.assertIn("có thể đã được đăng", str(error.exception))


class TelegramPostingIntegrationTests(unittest.TestCase):
    def test_video_and_text_retry_over_http(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                requests.append((self.path, body))
                fail = self.path.endswith("/sendMessage") and sum(
                    path.endswith("/sendMessage") for path, _ in requests
                ) == 1
                response = json.dumps({"ok": not fail, "description": "temporary error"}).encode()
                self.send_response(500 if fail else 200)
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)

            def log_message(self, format, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

        def local_connection(host, timeout):
            return http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=timeout)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "video.mp4"
            path.write_bytes(b"test video")
            state = SimpleNamespace(events=queue.Queue())
            state._upload = MethodType(App._upload, state)
            retry = PostRetry((path,), 0, "https://x.com/u/status/1", "@channel", "é" * 1500, mode=ORIGINAL)
            with patch("telegram_upload.http.client.HTTPSConnection", side_effect=local_connection):
                App._upload(state, retry, "123:abc")
                self.assertEqual(state.events.get_nowait()[0], "uploading")
                self.assertEqual(state.events.get_nowait()[0], "sending")
                kind, (pending, _) = state.events.get_nowait()
                self.assertEqual((kind, pending.sent, pending.text_sent), ("telegram_error", 1, 0))
                App._upload(state, pending, "123:abc")
                self.assertEqual(state.events.get_nowait()[0], "uploading")
                self.assertEqual(state.events.get_nowait()[0], "sending")
                self.assertEqual(state.events.get_nowait()[0], "done")

        self.assertEqual([path.rsplit("/", 1)[-1] for path, _ in requests],
                         ["sendVideo", "sendMessage", "sendMessage"])
        self.assertIn(b"test video", requests[0][1])
        self.assertIn("é".encode(), requests[0][1])
        self.assertEqual(requests[1][1], requests[2][1])
        self.assertNotIn(b"https://x.com/u/status/1", requests[0][1])
        self.assertEqual(json.loads(requests[2][1])["text"], "é" * (1500 - 1024))


if __name__ == "__main__":
    unittest.main()
