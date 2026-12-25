import queue
import unittest
from unittest.mock import patch

from like_monitor import LikedPost, LikeMonitor, MonitorError, XClient


class OnePoll:
    def __init__(self):
        self.waits = 0

    def wait(self, interval):
        self.waits += 1
        return self.waits > 1

    def is_set(self):
        return False


class FakeClient:
    def __init__(self, pages):
        self.pages = iter(pages)

    def user_id(self):
        return "12"

    def page(self, user_id, page_token=None):
        return next(self.pages)


class MonitorTests(unittest.TestCase):
    def test_paginates_baseline_and_posts_only_new_videos(self):
        old = LikedPost("1", "old", True)
        old_on_second_page = LikedPost("2", "older", True)
        new = LikedPost("3", "new\ntext", True)
        no_video = LikedPost("4", "no video", False)
        pages = [([old], "next"), ([old_on_second_page], None),
                 ([new, no_video, old], "next"), ([old_on_second_page, new], None)]
        events = queue.Queue()
        monitor = LikeMonitor("unused", events, client=FakeClient(pages))
        monitor.stop_event = OnePoll()
        monitor._run()
        self.assertEqual(events.get_nowait(), ("monitor_ready", monitor))
        self.assertEqual(events.get_nowait(), ("monitor_post", (monitor, new)))
        self.assertEqual(events.get_nowait(), ("monitor_stopped", monitor))
        self.assertTrue(events.empty())

    def test_incomplete_snapshot_stops_without_posting(self):
        events = queue.Queue()
        monitor = LikeMonitor("unused", events, client=FakeClient([([], "next")] * 10))
        monitor._run()
        kind, (_, message) = events.get_nowait()
        self.assertEqual(kind, "monitor_error")
        self.assertIn("10 trang", message)
        self.assertEqual(events.get_nowait(), ("monitor_stopped", monitor))

    def test_api_parses_long_text_and_rejects_missing_media(self):
        client = XClient("token")
        response = {
            "data": [{"id": "123", "text": "truncated", "note_tweet": {"text": "full\ntext"},
                      "attachments": {"media_keys": ["m1"]}}],
            "includes": {"media": [{"media_key": "m1", "type": "video"}]},
            "meta": {"next_token": "next", "result_count": 1},
        }
        with patch.object(client, "_get", return_value=response):
            posts, next_page = client.page("12")
        self.assertEqual(posts, [LikedPost("123", "full\ntext", True)])
        self.assertEqual(next_page, "next")
        response["includes"] = {}
        with patch.object(client, "_get", return_value=response), self.assertRaises(MonitorError):
            client.page("12")

    def test_api_does_not_treat_incomplete_response_as_empty(self):
        client = XClient("token")
        with patch.object(client, "_get", return_value={}), self.assertRaises(MonitorError):
            client.page("12")

    def test_post_lookup_uses_full_text_and_checks_response(self):
        client = XClient("token")
        with patch.object(client, "_get", return_value={"data": {"text": "short", "note_tweet": {"text": "long\ntext"}}}):
            self.assertEqual(client.post_text("123"), "long\ntext")
        with patch.object(client, "_get", return_value={"data": {}}), self.assertRaises(MonitorError):
            client.post_text("123")
        with patch.object(client, "_get", return_value={"data": {"text": "short", "note_tweet": "invalid"}}), self.assertRaises(MonitorError):
            client.post_text("123")


if __name__ == "__main__":
    unittest.main()
