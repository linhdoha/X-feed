import unittest
from unittest.mock import patch

from yt_dlp.utils import ExtractorError

from threads_extractor import ThreadsEmbedIE


class ThreadsExtractorTests(unittest.TestCase):
    def test_extracts_each_video_and_original_text(self):
        html = """
        <div class="BodyTextContainer"><span>First &amp; second<br>next line</span></div>
        <video><source src="https://video.fbcdn.net/one?x=1&amp;y=2"></video>
        <video><source src="https://cdn.cdninstagram.com/two"></video>
        """
        extractor = ThreadsEmbedIE()
        with patch.object(extractor, "_download_webpage", return_value=html) as fetch:
            result = extractor._real_extract("https://www.threads.com/@user/post/ABC_123")
        fetch.assert_called_once_with("https://www.threads.net/t/ABC_123/embed", "ABC_123")
        self.assertEqual(result["description"], "First & second\nnext line")
        entries = list(result["entries"])
        self.assertEqual([entry["id"] for entry in entries], ["ABC_123_1", "ABC_123_2"])
        self.assertEqual(entries[0]["url"], "https://video.fbcdn.net/one?x=1&y=2")
        self.assertEqual(entries[1]["description"], result["description"])

    def test_rejects_missing_or_untrusted_video(self):
        extractor = ThreadsEmbedIE()
        html = '<video><source src="https://fbcdn.net.evil.example/video"></video>'
        with patch.object(extractor, "_download_webpage", return_value=html), self.assertRaises(ExtractorError):
            extractor._real_extract("https://threads.net/t/ABC123")


if __name__ == "__main__":
    unittest.main()
