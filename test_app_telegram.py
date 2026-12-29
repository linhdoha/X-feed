import queue
import tempfile
import unittest
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import patch

import app
from channel_store import load_channels, save_channels
from like_monitor import LikedPost
from telegram_upload import TelegramError
from token_store import TokenStoreError
from translator import ENGLISH_ONLY, ORIGINAL, TRANSLATE, TRANSLATE_VIETNAMESE, TranslationError, process_post_text


class FakeDownloader:
    paths = []
    options = None

    def __init__(self, options):
        FakeDownloader.options = options

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def add_post_processor(self, processor, when):
        self.processor = processor

    def add_info_extractor(self, extractor):
        self.extractor = extractor

    def extract_info(self, url, download=True, ie_key=None):
        if ie_key:
            return self.process_ie_result(self.extractor.extract(url), download=download)
        self.processor.paths.extend(self.paths)
        return {"description": "Nội dung bài viết"}

    def process_ie_result(self, info, download=True):
        self.processor.paths.extend(self.paths)
        return info


class FakeTokenStore:
    def __init__(self):
        self.token = None

    def load(self):
        return self.token

    def save(self, token):
        self.token = token
        return token

    def delete(self):
        self.token = None


class FakeTray:
    def __init__(self, events):
        self.events = events
        self.stopped = False
        self.notifications = []

    def start(self):
        self.events.put(("tray_ready", None))

    def stop(self):
        self.stopped = True

    def notify(self, message):
        self.notifications.append(message)


class VideoUrlTests(unittest.TestCase):
    def test_supported_video_urls(self):
        examples = {
            "http://X.com/user/status/123/video/1?ref=x#part": "https://x.com/user/status/123/video/1",
            "https://www.instagram.com/reel/Cabc_123/?igsh=abc": "https://www.instagram.com/reel/Cabc_123",
            "https://instagram.com/p/Cabc_123/": "https://instagram.com/p/Cabc_123",
            "https://www.threads.net/@user/post/Cabc123?x=1": "https://www.threads.net/@user/post/Cabc123",
            "https://threads.com/t/Cabc123": "https://threads.com/t/Cabc123",
            "https://www.threads.com/@user/post/DhVRB_AjbKJ/media": "https://www.threads.com/@user/post/DhVRB_AjbKJ",
            "https://threads.net/t/Cabc123/media/?x=1": "https://threads.net/t/Cabc123",
            "https://www.youtube.com/watch?v=abcdefghijk&list=PL123&t=10": "https://www.youtube.com/watch?v=abcdefghijk",
            "https://youtu.be/abcdefghijk?si=tracking": "https://youtu.be/abcdefghijk",
            "https://m.youtube.com/shorts/abcdefghijk?feature=share": "https://m.youtube.com/shorts/abcdefghijk",
            "https://tiktok.com/@user/video/123?foo=bar": "https://www.tiktok.com/@user/video/123",
            "https://vm.tiktok.com/Zabcd/": "https://vm.tiktok.com/Zabcd",
            "https://www.facebook.com/watch/?v=123&ref=share": "https://www.facebook.com/watch?v=123",
            "https://m.facebook.com/story.php?story_fbid=123&id=456&ref=share": "https://m.facebook.com/story.php?story_fbid=123&id=456",
            "https://facebook.com/user/videos/123/": "https://facebook.com/user/videos/123",
            "https://facebook.com/share/r/abc123/": "https://facebook.com/share/r/abc123",
            "https://fb.watch/AbC_123/": "https://fb.watch/AbC_123",
        }
        for raw, expected in examples.items():
            with self.subTest(raw=raw):
                self.assertEqual(app.normalize_url(raw), expected)

    def test_rejects_untrusted_or_non_video_urls(self):
        for url in (
            "https://youtube.com.evil.test/watch?v=abcdefghijk",
            "https://youtube.com/playlist?list=PL123",
            "https://youtube.com/watch?v=abcdefghijk&v=12345678901",
            "https://youtu.be/invalid",
            "https://www.instagram.com/user/",
            "https://www.tiktok.com/@user",
            "https://threads.com/@user/post/Cabc123/media/other",
            "https://facebook.com/watch?v=abc",
            "https://user@x.com/u/status/1",
            "https://@x.com/u/status/1",
            "https://x.com:443/u/status/1",
            "file:///x.com/u/status/1",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                app.normalize_url(url)


class DownloadTelegramTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.paths = [Path(self.temp.name) / f"{number}.mp4" for number in range(2)]
        for path in self.paths:
            path.write_bytes(b"video")
        FakeDownloader.paths = self.paths
        self.state = SimpleNamespace(events=queue.Queue())
        self.state._upload = MethodType(app.App._upload, self.state)
        self.downloader = patch("app.yt_dlp.YoutubeDL", FakeDownloader)
        self.downloader.start()
        self.addCleanup(self.downloader.stop)
        self.translator = patch("app.process_post_text", side_effect=lambda text, mode: text)
        self.translator.start()
        self.addCleanup(self.translator.stop)

    def test_disabled_does_not_post(self):
        with patch("app.send_video") as send:
            app.App._download(self.state, "https://x.com/u/status/1", Path(self.temp.name), None)
        send.assert_not_called()
        self.assertFalse(FakeDownloader.options["noplaylist"])
        self.assertTrue(Path(FakeDownloader.options["ffmpeg_location"]).is_file())
        self.assertEqual(self.state.events.get_nowait(), ("done", (self.paths, False, None)))

    def test_download_hook_reports_only_measured_finite_speeds(self):
        app.App._download(self.state, "https://x.com/u/status/1", Path(self.temp.name), None)
        self.state.events.get_nowait()
        hook = FakeDownloader.options["progress_hooks"][0]
        hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "speed": 2048})
        self.assertEqual(self.state.events.get_nowait(), ("progress", 50))
        self.assertEqual(self.state.events.get_nowait(), ("download_speed", 2048))
        hook({"status": "downloading", "speed": float("nan")})
        self.assertEqual(self.state.events.get_nowait(), ("progress", None))
        self.assertTrue(self.state.events.empty())

    def test_video_only_source_warns_when_downloading_or_posting(self):
        def video_only(downloader, url, download=True, ie_key=None):
            downloader.processor.paths.extend(self.paths)
            return {"description": "Original", "acodec": "none"}
        with patch.object(FakeDownloader, "extract_info", autospec=True, side_effect=video_only):
            app.App._download(self.state, "https://instagram.com/p/ABC", Path(self.temp.name), None)
            kind, (_, posted, warning) = self.state.events.get_nowait()
            self.assertEqual((kind, posted), ("done", False))
            self.assertIn("âm thanh", warning)
            with patch("app.send_video"):
                app.App._download(self.state, "https://instagram.com/p/ABC", Path(self.temp.name),
                                  ("123:abc", "@channel"), ORIGINAL)
            self.state.events.get_nowait()
            self.assertEqual(self.state.events.get_nowait(), ("sending", None))
            kind, (_, posted, warning) = self.state.events.get_nowait()
            self.assertEqual((kind, posted), ("done", True))
            self.assertIn("âm thanh", warning)

    def test_partial_post_failure_retains_downloads_and_reports_count(self):
        with patch("app.send_video", side_effect=[None, TelegramError("Lỗi Telegram")]) as send:
            app.App._download(self.state, "https://x.com/u/status/1", Path(self.temp.name), ("123:abc", "@channel"), TRANSLATE, "Nội dung bài viết")
        self.assertEqual(send.call_count, 2)
        retry = app.PostRetry(tuple(self.paths), 1, "https://x.com/u/status/1", "@channel", "Nội dung bài viết", prepared=True, original_text="Nội dung bài viết")
        self.assertEqual(self.state.events.get_nowait(), ("uploading", tuple(self.paths)))
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        self.assertEqual(self.state.events.get_nowait(), ("telegram_error", (retry, "Lỗi Telegram")))
        self.assertTrue(all(path.is_file() for path in self.paths))

    def test_success_posts_each_video(self):
        with patch("app.send_video") as send:
            app.App._download(self.state, "https://x.com/u/status/1", Path(self.temp.name), ("123:abc", "@channel"), TRANSLATE, "Nội dung bài viết")
        self.assertEqual(send.call_count, 2)
        self.assertEqual(self.state.events.get_nowait(), ("uploading", tuple(self.paths)))
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        self.assertEqual(self.state.events.get_nowait(), ("done", (tuple(self.paths), True, None)))

    def test_retry_skips_confirmed_posts_and_retains_progress_on_failure(self):
        retry = app.PostRetry(tuple(self.paths), 1, "https://x.com/u/status/1", "@original")
        with patch("app.send_video", side_effect=TelegramError("Lỗi")) as send:
            app.App._upload(self.state, retry, "456:new")
        send.assert_called_once_with("456:new", "@original", self.paths[1], "")
        self.assertEqual(self.state.events.get_nowait(), ("uploading", tuple(self.paths)))
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        self.assertEqual(self.state.events.get_nowait(), ("telegram_error", (retry, "Lỗi")))
        with patch("app.send_video") as send:
            app.App._upload(self.state, retry, "456:new")
        send.assert_called_once_with("456:new", "@original", self.paths[1], "")
        self.assertEqual(self.state.events.get_nowait(), ("uploading", tuple(self.paths)))
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        self.assertEqual(self.state.events.get_nowait(), ("done", (tuple(self.paths), True, None)))

    def test_long_text_retry_does_not_repeat_video_or_confirmed_text(self):
        retry = app.PostRetry(tuple(self.paths), 0, "https://x.com/u/status/1", "@channel", "😀" * 3000, prepared=True)
        with patch("app.send_video") as video, patch("app.send_text", side_effect=[None, TelegramError("Lỗi")]) as text:
            app.App._upload(self.state, retry, "123:abc")
        self.assertEqual(video.call_count, 1)
        self.assertEqual(text.call_count, 2)
        self.state.events.get_nowait()
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        kind, (pending, message) = self.state.events.get_nowait()
        self.assertEqual(kind, "telegram_error")
        self.assertEqual((pending.sent, pending.text_sent), (1, 1))
        with patch("app.send_video") as video, patch("app.send_text") as text:
            app.App._upload(self.state, pending, "123:abc")
        self.assertEqual(video.call_count, 1)
        self.assertEqual(video.call_args.args[2], self.paths[1])
        self.assertEqual(text.call_count, 1)

    def test_translation_failure_saves_retry_without_posting(self):
        retry = app.PostRetry(tuple(self.paths), 0, "https://x.com/u/status/1", "@channel", "Xin chào")
        with patch("app.process_post_text", side_effect=TranslationError("Dịch lỗi")), patch("app.send_video") as video:
            app.App._upload(self.state, retry, "123:abc")
        video.assert_not_called()
        self.assertEqual(self.state.events.get_nowait(), ("uploading", tuple(self.paths)))
        self.assertEqual(self.state.events.get_nowait(), ("telegram_error", (retry, "Dịch lỗi")))

    def test_vietnamese_mode_posts_translated_text_without_source_link(self):
        retry = app.PostRetry((self.paths[0],), 0, "https://x.com/u/status/1", "@channel",
                              "Hello everyone", mode=TRANSLATE_VIETNAMESE)
        with patch("app.process_post_text", return_value="Xin chào mọi người") as translate, \
             patch("app.send_video") as video:
            app.App._upload(self.state, retry, "123:abc")
        translate.assert_called_once_with("Hello everyone", TRANSLATE_VIETNAMESE)
        self.assertEqual(video.call_args.args[3], "Xin chào mọi người")

    def test_manual_post_gets_full_text_from_x_api(self):
        with patch("app.XClient") as client, patch("app.send_video") as video:
            client.return_value.post_text.return_value = "Full\ntext"
            app.App._download(self.state, "https://x.com/u/status/1", Path(self.temp.name),
                              ("123:abc", "@channel"), TRANSLATE, None, "oauth-token")
        client.return_value.post_text.assert_called_once_with("1")
        self.assertIn("Full\ntext", video.call_args_list[0].args[3])

    def test_non_x_sources_do_not_use_x_token_and_keep_source_text(self):
        urls = (
            "https://www.instagram.com/reel/Cabc123",
            "https://www.youtube.com/watch?v=abcdefghijk",
            "https://www.tiktok.com/@user/video/123",
            "https://www.facebook.com/reel/123",
        )
        for url in urls:
            with self.subTest(url=url), patch("app.XClient") as client, patch("app.send_video") as video:
                app.App._download(self.state, url, Path(self.temp.name), ("123:abc", "@channel"), ORIGINAL, None, "oauth-token")
                client.assert_not_called()
                self.assertIn("Nội dung bài viết", video.call_args_list[0].args[3])
                self.assertNotIn(url, video.call_args_list[0].args[3])
                self.assertEqual(FakeDownloader.options["noplaylist"], "youtube.com" in url)

    def test_threads_posts_extracted_text_without_original_link(self):
        url = "https://www.threads.com/@user/post/Cabc123"
        with patch("app.ThreadsEmbedIE") as extractor, patch("app.XClient") as client, patch("app.send_video") as video:
            extractor.return_value.extract.return_value = {"description": "Threads text"}
            app.App._download(self.state, url, Path(self.temp.name), ("123:abc", "@channel"), ORIGINAL, None, "oauth-token")
        extractor.return_value.extract.assert_called_once_with(url)
        client.assert_not_called()
        self.assertIn("Threads text", video.call_args_list[0].args[3])
        self.assertNotIn(url, video.call_args_list[0].args[3])

    def test_playlist_entries_can_supply_description(self):
        with patch.object(FakeDownloader, "extract_info", autospec=True) as extract, patch("app.send_video") as video:
            def playlist(downloader, url, download=True):
                downloader.processor.paths.extend(self.paths)
                return {"entries": [{"description": "Original text"}]}
            extract.side_effect = playlist
            app.App._download(self.state, "https://instagram.com/p/Cabc123", Path(self.temp.name),
                              ("123:abc", "@channel"), ORIGINAL)
        self.assertIn("Original text", video.call_args_list[0].args[3])

    def test_threads_failure_explains_extractor_limit(self):
        with patch("app.ThreadsEmbedIE") as extractor:
            extractor.return_value.extract.side_effect = RuntimeError("Threads không cung cấp video công khai")
            app.App._download(self.state, "https://threads.com/t/Cabc123", Path(self.temp.name), None)
        kind, message = self.state.events.get_nowait()
        self.assertEqual(kind, "error")
        self.assertIn("Threads không cung cấp video công khai", message)

    def test_manual_post_without_oauth_uses_video_metadata(self):
        with patch("app.XClient") as client, patch("app.send_video") as video:
            app.App._download(self.state, "https://x.com/u/status/1", Path(self.temp.name),
                              ("123:abc", "@channel"), ORIGINAL)
        client.assert_not_called()
        self.assertIn("Nội dung bài viết", video.call_args_list[0].args[3])
        self.state.events.get_nowait()
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        _, (_, posted, warning) = self.state.events.get_nowait()
        self.assertTrue(posted)
        self.assertIn("rút gọn", warning)

    def test_x_api_failure_does_not_block_manual_post(self):
        with patch("app.XClient") as client, patch("app.send_video") as video:
            client.return_value.post_text.side_effect = app.MonitorError("Token hết hạn")
            app.App._download(self.state, "https://x.com/u/status/1", Path(self.temp.name),
                              ("123:abc", "@channel"), ORIGINAL, None, "expired")
        self.assertIn("Nội dung bài viết", video.call_args_list[0].args[3])
        self.state.events.get_nowait()
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        _, (_, _, warning) = self.state.events.get_nowait()
        self.assertIn("Token hết hạn", warning)

    def test_invalid_x_token_does_not_block_manual_post(self):
        with patch("app.send_video") as video:
            app.App._download(self.state, "https://x.com/u/status/1", Path(self.temp.name),
                              ("123:abc", "@channel"), ORIGINAL, None, "invalid token!")
        self.assertIn("Nội dung bài viết", video.call_args_list[0].args[3])
        self.state.events.get_nowait()
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        _, (_, _, warning) = self.state.events.get_nowait()
        self.assertIn("không hợp lệ", warning)

    def test_missing_metadata_posts_video_without_caption_and_warns(self):
        with patch.object(FakeDownloader, "extract_info", autospec=True) as extract, patch("app.send_video") as video:
            def no_description(downloader, url, download=True):
                downloader.processor.paths.extend(self.paths)
                return {}
            extract.side_effect = no_description
            app.App._download(self.state, "https://x.com/u/status/1", Path(self.temp.name),
                              ("123:abc", "@channel"), ORIGINAL)
        self.assertEqual(video.call_args_list[0].args[3], "")
        self.state.events.get_nowait()
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        _, (_, _, warning) = self.state.events.get_nowait()
        self.assertIn("Không lấy được text", warning)

    def test_empty_metadata_still_warns(self):
        with patch.object(FakeDownloader, "extract_info", autospec=True) as extract, patch("app.send_video"):
            def no_description(downloader, url, download=True):
                downloader.processor.paths.extend(self.paths)
                return {"description": ""}
            extract.side_effect = no_description
            app.App._download(self.state, "https://youtube.com/watch?v=abcdefghijk", Path(self.temp.name),
                              ("123:abc", "@channel"), ORIGINAL)
        self.state.events.get_nowait()
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        _, (_, _, warning) = self.state.events.get_nowait()
        self.assertIn("Không lấy được text", warning)

    def test_english_only_posts_video_without_non_english_text(self):
        retry = app.PostRetry((self.paths[0],), 0, "https://x.com/u/status/1", "@channel",
                              "Xin chào", mode=ENGLISH_ONLY)
        with patch("app.process_post_text", return_value=""), patch("app.send_video") as video:
            app.App._upload(self.state, retry, "123:abc")
        self.assertEqual(video.call_args.args[3], "")

    def test_english_only_posts_when_language_cannot_be_identified(self):
        from langdetect import LangDetectException
        from langdetect.lang_detect_exception import ErrorCode

        retry = app.PostRetry((self.paths[0],), 0, "https://x.com/u/status/1", "@channel",
                              "Some text", mode=ENGLISH_ONLY)
        with patch("app.process_post_text", side_effect=process_post_text), \
             patch("translator.detect_langs", side_effect=LangDetectException(ErrorCode.CantDetectError, "No features")), \
             patch("app.send_video") as video:
            app.App._upload(self.state, retry, "123:abc")
        self.assertEqual(video.call_args.args[3], "")
        self.assertEqual(self.state.events.get_nowait(), ("uploading", tuple(self.paths[:1])))
        self.assertEqual(self.state.events.get_nowait(), ("sending", None))
        self.assertEqual(self.state.events.get_nowait(), ("done", (tuple(self.paths[:1]), True, None)))

class TelegramUiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.channel_path = Path(self.temp.name) / "channels.json"
        self.token_store = FakeTokenStore()
        self.x_store = FakeTokenStore()
        self.x_store.token = "oauth-token"
        self.window = self.make_window()
        self.addCleanup(self.cleanup_window)
        self.window.update()

    def make_window(self):
        return app.App(channel_path=self.channel_path, token_store=self.token_store, x_token_store=self.x_store,
                       tray_factory=FakeTray)

    def cleanup_window(self):
        for callback in self.window.tk.call("after", "info"):
            self.window.after_cancel(callback)
        self.window.destroy()

    def test_rebranded_windows_keep_primary_controls_visible_at_minimum_size(self):
        self.window.geometry("660x690")
        self.window.open_settings()
        self.window.settings.geometry("600x620")
        self.window.update()
        self.assertEqual(self.window.title(), "Veyra")
        self.assertIn("Veyra", self.window.settings.title())
        for parent, widget in (
            (self.window, self.window.download_button),
            (self.window, self.window.download_only_button),
            (self.window, self.window.monitor_button),
            (self.window, self.window.reveal_button),
            (self.window.settings, self.window.close_settings_button),
        ):
            self.assertTrue(widget.winfo_ismapped())
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                 parent.winfo_rootx() + parent.winfo_width())
            self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                 parent.winfo_rooty() + parent.winfo_height())

    def test_enabling_shows_settings_and_invalid_token_blocks_download(self):
        self.window.open_settings()
        self.window.update()
        self.assertTrue(self.window.telegram_fields.winfo_ismapped())
        self.assertTrue(self.window.close_settings_button.winfo_ismapped())
        self.assertTrue(self.window.reveal_button.winfo_ismapped())
        self.assertLessEqual(
            self.window.close_settings_button.winfo_rooty() + self.window.close_settings_button.winfo_height(),
            self.window.settings.winfo_rooty() + self.window.settings.winfo_height(),
        )
        self.assertLessEqual(
            self.window.reveal_button.winfo_rooty() + self.window.reveal_button.winfo_height(),
            self.window.winfo_rooty() + self.window.winfo_height(),
        )
        self.window.url.set("https://x.com/u/status/1")
        self.window.folder.set(str(Path.home()))
        self.window.telegram_token.set("bad")
        self.window.channels = save_channels(self.channel_path, [{"name": "Channel", "id": "@channel"}])
        self.window._refresh_channels("@channel")
        with patch("app.threading.Thread") as thread:
            self.window.start()
        thread.assert_not_called()
        self.assertIn("Token bot Telegram", self.window.detail.get())

    def test_selected_content_mode_is_persisted(self):
        self.window.mode_entry.current(1)
        self.window.save_content_mode()
        self.cleanup_window()
        self.window = self.make_window()
        self.window.update()
        self.assertEqual(self.window._content_mode(), ORIGINAL)

    def test_vietnamese_content_mode_is_persisted(self):
        self.window.content_mode.set(app.MODE_LABELS[TRANSLATE_VIETNAMESE])
        self.window.save_content_mode()
        self.cleanup_window()
        self.window = self.make_window()
        self.window.update()
        self.assertEqual(self.window._content_mode(), TRANSLATE_VIETNAMESE)

    def test_selected_folder_survives_restart_and_mode_changes(self):
        self.window.mode_entry.current(1)
        self.window.save_content_mode()
        with patch("app.filedialog.askdirectory", return_value=self.temp.name):
            self.window.choose_folder()
        self.cleanup_window()
        self.window = self.make_window()
        self.assertEqual(self.window.folder.get(), self.temp.name)
        self.assertEqual(self.window._content_mode(), ORIGINAL)
        self.window.mode_entry.current(2)
        self.window.save_content_mode()
        self.cleanup_window()
        self.window = self.make_window()
        self.assertEqual(self.window.folder.get(), self.temp.name)
        self.assertEqual(self.window._content_mode(), ENGLISH_ONLY)

    def test_cancel_or_save_failure_does_not_change_folder(self):
        previous = self.window.folder.get()
        with patch("app.filedialog.askdirectory", return_value=""):
            self.window.choose_folder()
        self.assertEqual(self.window.folder.get(), previous)
        with patch("app.filedialog.askdirectory", return_value=self.temp.name), \
             patch("app.save_folder", side_effect=OSError("disk error")):
            self.window.choose_folder()
        self.assertEqual(self.window.folder.get(), previous)
        self.assertIn("disk error", self.window.detail.get())

    def test_missing_saved_folder_is_reported(self):
        missing = str(Path(self.temp.name) / "missing")
        with patch("app.filedialog.askdirectory", return_value=missing):
            self.window.choose_folder()
        self.cleanup_window()
        self.window = self.make_window()
        self.assertEqual(self.window.folder.get(), missing)
        self.assertIn("không tồn tại", self.window.detail.get())

    def test_invalid_saved_folder_can_be_replaced(self):
        self.cleanup_window()
        (self.channel_path.parent / "download-folder.json").write_text("{", encoding="utf-8")
        self.window = self.make_window()
        self.assertIn("không hợp lệ", self.window.detail.get())
        with patch("app.filedialog.askdirectory", return_value=self.temp.name):
            self.window.choose_folder()
        self.cleanup_window()
        self.window = self.make_window()
        self.assertEqual(self.window.folder.get(), self.temp.name)

    def test_invalid_saved_mode_requires_user_to_select_again(self):
        self.cleanup_window()
        (self.channel_path.parent / "settings.json").write_text('{"version":1,"mode":"invalid"}', encoding="utf-8")
        self.window = self.make_window()
        self.assertIn("Không đọc", self.window.status.get())
        with self.assertRaises(ValueError):
            self.window._content_mode()
        self.window.mode_entry.current(2)
        self.window.save_content_mode()
        self.assertEqual(self.window._content_mode(), ENGLISH_ONLY)

    def test_retry_can_change_mode_before_any_confirmed_post(self):
        path = Path(self.temp.name) / "video.mp4"
        path.write_bytes(b"video")
        retry = app.PostRetry((path,), 0, "https://x.com/u/status/1", "@channel",
                              "Translated", prepared=True, original_text="Original")
        self.window.post_retry = retry
        self.window.telegram_token.set("123:abc")
        self.window.mode_entry.current(1)
        with patch("app.messagebox.askyesno", return_value=True), patch("app.threading.Thread") as thread:
            self.window.retry_post()
        resumed = thread.call_args.kwargs["args"][0]
        self.assertEqual((resumed.text, resumed.mode, resumed.prepared), ("Original", ORIGINAL, False))

    def test_retry_keeps_prepared_text_after_video_was_sent(self):
        paths = (Path(self.temp.name) / "one.mp4", Path(self.temp.name) / "two.mp4")
        for path in paths:
            path.write_bytes(b"video")
        retry = app.PostRetry(paths, 1, "https://x.com/u/status/1", "@channel",
                              "Translated", prepared=True, original_text="Original")
        self.window.post_retry = retry
        self.window.telegram_token.set("123:abc")
        self.window.mode_entry.current(1)
        with patch("app.messagebox.askyesno", return_value=True), patch("app.threading.Thread") as thread:
            self.window.retry_post()
        resumed = thread.call_args.kwargs["args"][0]
        self.assertEqual((resumed.text, resumed.mode, resumed.prepared), ("Translated", TRANSLATE, True))

    def test_post_failure_shows_saved_file_and_restores_controls(self):
        self.window.busy = True
        path = Path.home() / "example.mp4"
        retry = app.PostRetry((path,), 0, "https://x.com/u/status/1", "@channel")
        self.window.events.put(("telegram_error", (retry, "Lỗi Telegram")))
        self.window._drain()
        self.assertEqual(self.window.last_file, path)
        self.assertIn("0/1", self.window.detail.get())
        self.assertEqual(str(self.window.reveal_button["state"]), "normal")
        self.assertFalse(self.window.busy)
        self.assertTrue(self.window.retry_button.winfo_manager())

    def test_retry_uses_original_channel_and_current_token_only_after_confirmation(self):
        path = Path(self.temp.name) / "video.mp4"
        path.write_bytes(b"video")
        retry = app.PostRetry((path,), 0, "https://x.com/u/status/1", "@original")
        self.window.events.put(("telegram_error", (retry, "Lỗi")))
        self.window._drain()
        self.window.telegram_token.set("456:new")
        self.window.telegram_channel.set("@different")
        with patch("app.messagebox.askyesno", return_value=False), patch("app.threading.Thread") as thread:
            self.window.retry_post()
        thread.assert_not_called()
        with patch("app.messagebox.askyesno", return_value=True), patch("app.threading.Thread") as thread:
            self.window.retry_post()
        self.assertEqual(thread.call_args.kwargs["args"], (retry, "456:new"))
        self.assertTrue(self.window.busy)
        self.window.events.put(("done", ((path,), True, None)))
        self.window._drain()
        self.assertIsNone(self.window.post_retry)
        self.assertFalse(self.window.retry_button.winfo_manager())

    def test_missing_retry_file_and_failed_download_can_be_retried(self):
        path = Path(self.temp.name) / "missing.mp4"
        retry = app.PostRetry((path,), 0, "https://x.com/u/status/1", "@channel")
        self.window.events.put(("telegram_error", (retry, "Lỗi")))
        self.window._drain()
        self.window.telegram_token.set("123:abc")
        with patch("app.threading.Thread") as thread:
            self.window.retry_post()
        thread.assert_not_called()
        self.assertIn("Không tìm thấy tệp", self.window.detail.get())
        self.assertEqual(self.window.post_retry, retry)
        self.window.post_retry = None
        self.window.events.put(("error", "Tải lỗi"))
        self.window._drain()
        self.assertIn("Thử đăng lại", self.window.download_button["text"])

    def test_retry_channel_can_change_only_before_any_confirmed_post(self):
        paths = (Path(self.temp.name) / "one.mp4", Path(self.temp.name) / "two.mp4")
        for path in paths:
            path.write_bytes(b"video")
        self.window.channels = save_channels(self.channel_path, [{"name": "Other", "id": "@other"}])
        self.window._refresh_channels("@other")
        self.window.telegram_token.set("123:abc")
        for sent, expected_channel in ((0, "@other"), (1, "@original")):
            retry = app.PostRetry(paths, sent, "https://x.com/u/status/1", "@original")
            self.window.post_retry = retry
            with patch("app.messagebox.askyesno", return_value=True), patch("app.threading.Thread") as thread:
                self.window.retry_post()
            self.assertEqual(thread.call_args.kwargs["args"][0].channel, expected_channel)
            self.window._finish()

    def test_save_reload_replace_and_delete_token(self):
        self.window.telegram_token.set("123:first")
        self.window.save_bot_token()
        self.assertEqual(self.token_store.token, "123:first")
        self.cleanup_window()
        self.window = self.make_window()
        self.window.update()
        self.assertEqual(self.window.telegram_token.get(), "123:first")
        self.assertEqual(self.window.token_entry["show"], "*")
        self.window.telegram_token.set("456:second")
        self.window.save_bot_token()
        self.assertEqual(self.token_store.token, "456:second")
        with patch("app.messagebox.askyesno", return_value=True):
            self.window.delete_bot_token()
        self.assertIsNone(self.token_store.token)
        self.assertEqual(self.window.telegram_token.get(), "")

    def test_token_is_saved_when_posting_and_storage_failure_blocks_post(self):
        self.window.channels = save_channels(self.channel_path, [{"name": "Channel", "id": "@channel"}])
        self.window._refresh_channels("@channel")
        self.window.telegram_token.set("123:fake")
        self.window.url.set("https://x.com/u/status/1")
        self.window.folder.set(self.temp.name)
        with patch.object(self.token_store, "save", side_effect=TokenStoreError("Windows error")), patch("app.threading.Thread") as thread:
            self.window.start()
        thread.assert_not_called()
        self.assertIn("Không lưu được token", self.window.status.get())
        self.assertIsNone(self.token_store.token)
        with patch("app.threading.Thread") as thread:
            self.window.start()
        thread.assert_called_once()
        self.assertEqual(self.token_store.token, "123:fake")
        self.assertEqual(str(self.window.save_token_button["state"]), "disabled")
        self.window._finish()
        self.assertEqual(str(self.window.delete_token_button["state"]), "normal")

    def test_manual_post_does_not_require_x_oauth_but_monitoring_does(self):
        self.window.channels = save_channels(self.channel_path, [{"name": "Channel", "id": "@channel"}])
        self.window._refresh_channels("@channel")
        self.window.telegram_token.set("123:fake")
        self.window.x_token.set("")
        self.window.url.set("https://x.com/u/status/1")
        self.window.folder.set(self.temp.name)
        with patch("app.LikeMonitor") as monitor:
            self.window.toggle_monitor()
        monitor.assert_not_called()
        self.assertFalse(self.window.monitor_enabled.get())
        self.assertIn("đăng thủ công", self.window.detail.get())
        with patch("app.threading.Thread") as thread, patch.object(self.x_store, "save") as save_x:
            self.window.start()
        thread.assert_called_once()
        save_x.assert_not_called()
        self.assertEqual(thread.call_args.kwargs["args"][-1], "")

    def test_completed_manual_download_clears_only_the_submitted_link(self):
        first = "https://x.com/u/status/1"
        second = "https://x.com/u/status/2"
        self.window.folder.set(self.temp.name)
        self.window.url.set(first)
        with patch("app.threading.Thread"):
            self.window.start(download_only=True)
        self.window.events.put(("done", ((Path(self.temp.name) / "video.mp4",), False, None)))
        self.window._drain()
        self.assertEqual(self.window.url.get(), "")
        self.window.url.set(first)
        with patch("app.threading.Thread"):
            self.window.start(download_only=True)
        self.window.url.set(second)
        self.window.events.put(("done", ((Path(self.temp.name) / "video.mp4",), False, None)))
        self.window._drain()
        self.assertEqual(self.window.url.get(), second)

    def test_failed_or_automatic_download_does_not_clear_manual_link(self):
        url = "https://x.com/u/status/1"
        self.window.folder.set(self.temp.name)
        self.window.url.set(url)
        with patch("app.threading.Thread"):
            self.window.start(download_only=True)
        self.window.events.put(("error", "Download failed"))
        self.window._drain()
        self.assertEqual(self.window.url.get(), url)
        self.window.active_input = None
        self.window.active_like = (LikedPost("2", "text", True), ("@channel", ORIGINAL))
        self.window.events.put(("done", ((Path(self.temp.name) / "video.mp4",), True, None)))
        self.window._drain()
        self.assertEqual(self.window.url.get(), url)

    def test_successful_retry_clears_original_manual_link(self):
        url = "https://x.com/u/status/1"
        path = Path(self.temp.name) / "video.mp4"
        path.write_bytes(b"video")
        self.window.folder.set(self.temp.name)
        self.window.channels = save_channels(self.channel_path, [{"name": "Channel", "id": "@channel"}])
        self.window._refresh_channels("@channel")
        self.window.telegram_token.set("123:fake")
        self.window.url.set(url)
        with patch("app.threading.Thread"):
            self.window.start()
        retry = app.PostRetry((path,), 0, url, "@channel")
        self.window.events.put(("telegram_error", (retry, "upload failed")))
        self.window._drain()
        self.assertEqual(self.window.url.get(), url)
        with patch("app.messagebox.askyesno", return_value=True), patch("app.threading.Thread"):
            self.window.retry_post()
        self.window.events.put(("done", ((path,), True, None)))
        self.window._drain()
        self.assertEqual(self.window.url.get(), "")

    def test_closing_hides_to_tray_without_stopping_monitor(self):
        self.window._drain()
        monitor = self.window.monitor = unittest.mock.Mock()
        self.window.monitor_running = True
        self.window.close()
        self.window.update()
        self.assertEqual(self.window.state(), "withdrawn")
        monitor.stop.assert_not_called()
        self.window.events.put(("tray_show", None))
        self.window._drain()
        self.window.update()
        self.assertNotEqual(self.window.state(), "withdrawn")
        self.window.monitor_running = False
        self.window.monitor = None

    def test_monitor_toggle_starts_and_stops_explicitly(self):
        self.window.channels = save_channels(self.channel_path, [{"name": "Channel", "id": "@channel"}])
        self.window._refresh_channels("@channel")
        self.window.telegram_token.set("123:fake")
        self.window.folder.set(self.temp.name)
        with patch("app.LikeMonitor") as factory:
            self.window.toggle_monitor()
            self.assertTrue(self.window.monitor_enabled.get())
            self.assertEqual(self.window.monitor_status.get(), "Đang kết nối")
            self.window.toggle_monitor()
        factory.return_value.stop.assert_called_once()
        self.assertFalse(self.window.monitor_enabled.get())
        self.assertEqual(self.window.monitor_status.get(), "Đang tắt")

    def test_closing_when_tray_is_unavailable_does_not_hide_app(self):
        self.window.tray_ready = False
        with patch.object(self.window, "destroy") as destroy:
            self.window.close()
        destroy.assert_called_once()
        self.assertTrue(self.window.tray.stopped)

    def test_tray_restore_preserves_open_settings_and_channel_dialog(self):
        self.window._drain()
        self.window.open_settings()
        self.window.manage_channels()
        self.window.update()
        self.window.close()
        self.window.update()
        self.assertEqual(self.window.settings.state(), "withdrawn")
        self.assertEqual(self.window.channel_manager.state(), "withdrawn")
        self.window.show_window()
        self.window.update()
        self.assertNotEqual(self.window.settings.state(), "withdrawn")
        self.assertNotEqual(self.window.channel_manager.state(), "withdrawn")

    def test_tray_exit_cancellation_keeps_event_loop_running(self):
        self.window._drain()
        self.window.monitor_running = True
        self.window.events.put(("tray_exit", None))
        with patch("app.messagebox.askyesno", return_value=False):
            self.window._drain()
        self.assertTrue(self.window.winfo_exists())
        self.assertFalse(self.window.tray.stopped)
        self.assertTrue(self.window.tk.call("after", "info"))
        self.window.monitor_running = False

    def test_monitor_error_while_hidden_notifies_user(self):
        self.window._drain()
        monitor = self.window.monitor = unittest.mock.Mock()
        self.window.monitor_running = True
        self.window.close()
        self.window.update()
        self.window.events.put(("monitor_error", (monitor, "OAuth expired")))
        self.window._drain()
        self.assertFalse(self.window.monitor_enabled.get())
        self.assertEqual(self.window.monitor_status.get(), "Đã dừng do lỗi")
        self.assertTrue(self.window.tray.notifications)
        self.window.monitor = None

    def test_read_and_delete_failures_are_reported(self):
        self.cleanup_window()
        with patch.object(self.token_store, "load", side_effect=TokenStoreError("Windows read error")):
            self.window = self.make_window()
        self.assertIn("Không đọc", self.window.status.get())
        self.window.telegram_token.set("123:fake")
        with patch("app.messagebox.askyesno", return_value=True), patch.object(self.token_store, "delete", side_effect=TokenStoreError("Windows delete error")):
            self.window.delete_bot_token()
        self.assertIn("Không xóa", self.window.status.get())
        self.assertEqual(self.window.telegram_token.get(), "123:fake")

    def test_manage_save_reload_and_select_channel_for_download(self):
        self.window.manage_channels()
        dialog = self.window.channel_manager
        form = next(child for child in dialog.winfo_children() if isinstance(child, app.tk.Frame))
        entries = [child for child in form.winfo_children() if isinstance(child, app.tk.Entry)]
        buttons = next(child for child in dialog.winfo_children() if isinstance(child, app.tk.Frame) and child is not form)
        save = next(child for child in buttons.winfo_children() if child.cget("text") == "Lưu")
        new = next(child for child in buttons.winfo_children() if child.cget("text") == "Thêm mới")
        entries[0].insert(0, "News")
        entries[1].insert(0, "@news")
        save.invoke()
        new.invoke()
        entries[0].insert(0, "Private")
        entries[1].insert(0, "-100123")
        save.invoke()
        self.assertEqual(len(load_channels(self.channel_path)), 2)
        dialog.destroy()
        self.cleanup_window()
        self.window = self.make_window()
        self.window.update()
        self.assertEqual(len(self.window.channel_entry["values"]), 2)
        self.window.channel_entry.current(1)
        self.window.telegram_token.set("123:abc")
        self.window.url.set("https://x.com/u/status/1")
        self.window.folder.set(self.temp.name)
        with patch("app.threading.Thread") as thread:
            self.window.start()
        self.assertEqual(thread.call_args.kwargs["args"][2], ("123:abc", "-100123"))
        self.assertNotIn("123:abc", self.channel_path.read_text(encoding="utf-8"))

    def test_corrupt_storage_is_reported_without_replacing_it(self):
        self.cleanup_window()
        self.channel_path.write_text("invalid json", encoding="utf-8")
        self.window = self.make_window()
        self.assertIn("Không đọc", self.window.status.get())
        self.window.manage_channels()
        self.assertIsNone(self.window.channel_manager)
        self.assertEqual(self.channel_path.read_text(encoding="utf-8"), "invalid json")

    def test_monitor_queues_and_retries_failed_download(self):
        self.window.channels = save_channels(self.channel_path, [{"name": "Channel", "id": "@channel"}])
        self.window._refresh_channels("@channel")
        self.window.telegram_token.set("123:abc")
        self.window.folder.set(self.temp.name)
        post = LikedPost("123", "Original\ntext", True)
        with patch("app.LikeMonitor") as factory, patch("app.threading.Thread") as thread:
            self.window.toggle_monitor()
            monitor = factory.return_value
            self.assertTrue(self.window.monitor_enabled.get())
            self.window.events.put(("monitor_ready", monitor))
            self.window.events.put(("monitor_post", (monitor, post)))
            self.window._drain()
            self.assertEqual(self.window.monitor_status.get(), "Đang theo dõi")
            args = thread.call_args.kwargs["args"]
            self.assertEqual(args[0], post.url)
            self.assertEqual(args[2], ("123:abc", "@channel"))
            self.assertEqual(args[3], TRANSLATE)
            self.assertEqual(args[4], "Original\ntext")
            self.window.events.put(("error", "Download failed"))
            self.window._drain()
            self.assertFalse(self.window.monitor_running)
            self.assertEqual(self.window.like_queue, [(post, ("@channel", TRANSLATE))])
            self.assertIn("bài đang chờ", self.window.detail.get())

    def test_edit_delete_and_detect_external_changes(self):
        channels = [{"name": "News", "id": "@news"}, {"name": "Other", "id": "@other"}]
        save_channels(self.channel_path, channels)
        self.window.channels = load_channels(self.channel_path)
        self.window._refresh_channels()
        self.window.manage_channels()
        dialog = self.window.channel_manager
        dialog.update()
        items = next(child for child in dialog.winfo_children() if isinstance(child, app.tk.Listbox))
        frames = [child for child in dialog.winfo_children() if isinstance(child, app.tk.Frame)]
        entries = [child for child in frames[0].winfo_children() if isinstance(child, app.tk.Entry)]
        buttons = {child.cget("text"): child for child in frames[1].winfo_children()}
        self.assertLessEqual(
            buttons["Đóng"].winfo_rooty() + buttons["Đóng"].winfo_height(),
            dialog.winfo_rooty() + dialog.winfo_height(),
        )
        items.selection_set(0)
        items.event_generate("<<ListboxSelect>>")
        dialog.update()
        entries[0].delete(0, app.tk.END)
        entries[0].insert(0, "Renamed")
        buttons["Lưu"].invoke()
        self.assertEqual(load_channels(self.channel_path)[0]["name"], "Renamed")
        with patch("app.messagebox.askyesno", return_value=True):
            buttons["Xóa"].invoke()
        self.assertEqual(load_channels(self.channel_path), [channels[1]])
        save_channels(self.channel_path, [{"name": "External", "id": "@external"}])
        entries[0].insert(0, "New")
        entries[1].insert(0, "@new")
        buttons["Lưu"].invoke()
        self.assertEqual(load_channels(self.channel_path), [{"name": "External", "id": "@external"}])
        self.assertEqual(self.window.channels, [channels[1]])


if __name__ == "__main__":
    unittest.main()
