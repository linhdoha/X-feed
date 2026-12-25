import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from channel_store import load_channels, save_channels


class ChannelStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "settings" / "channels.json"

    def test_multiple_channels_survive_reload(self):
        channels = [{"name": " Tin tức ", "id": " @news "}, {"name": "Riêng tư", "id": "-100123"}]
        self.assertEqual(load_channels(self.path), [])
        saved = save_channels(self.path, channels)
        self.assertEqual(load_channels(self.path), saved)
        self.assertEqual(saved, [{"name": "Tin tức", "id": "@news"}, {"name": "Riêng tư", "id": "-100123"}])
        self.assertNotIn("token", self.path.read_text(encoding="utf-8").lower())

    def test_duplicate_and_invalid_values_do_not_replace_existing_file(self):
        original = [{"name": "News", "id": "@news"}]
        save_channels(self.path, original)
        for item in ({"name": "news", "id": "@other"}, {"name": "Other", "id": "@NEWS"}, {"name": "", "id": "@new"}):
            with self.subTest(item=item), self.assertRaises(ValueError):
                save_channels(self.path, original + [item])
            self.assertEqual(load_channels(self.path), original)

    def test_invalid_or_future_file_is_not_overwritten(self):
        self.path.parent.mkdir()
        for content in ("invalid json", json.dumps({"version": 2, "channels": []})):
            self.path.write_text(content, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_channels(self.path)
            self.assertEqual(self.path.read_text(encoding="utf-8"), content)

    def test_failed_replace_preserves_existing_file(self):
        original = [{"name": "News", "id": "@news"}]
        save_channels(self.path, original)
        with patch("channel_store.os.replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                save_channels(self.path, [{"name": "New", "id": "@new"}])
        self.assertEqual(load_channels(self.path), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


if __name__ == "__main__":
    unittest.main()
