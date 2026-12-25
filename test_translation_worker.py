import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import argostranslate.package
import argostranslate.settings

from translator import TRANSLATE, TranslationError, _install_staged
from translation_worker import process_with_timeout


class TranslationWorkerTests(unittest.TestCase):
    def test_worker_handles_unicode_without_contacting_telegram(self):
        text = "This is an English sentence about a video. 😀"
        self.assertEqual(process_with_timeout(text, TRANSLATE), text)

    def test_timeout_stops_before_posting_and_removes_temporary_files(self):
        with tempfile.TemporaryDirectory() as root:
            packages = Path(root) / "packages"
            packages.mkdir()

            def timed_out(*args, **kwargs):
                scratch = Path(kwargs["env"]["CLIPRELAY_TRANSLATION_WORKDIR"])
                (scratch / "partial").write_text("partial")
                raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

            with patch.object(argostranslate.settings, "package_data_dir", packages), \
                 patch("translation_worker.subprocess.run", side_effect=timed_out):
                with self.assertRaisesRegex(TranslationError, "trước khi gửi Telegram"):
                    process_with_timeout("Bonjour tout le monde", TRANSLATE)
            self.assertEqual(list(Path(root).iterdir()), [packages])

    def test_failed_install_does_not_publish_partial_package(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            packages, scratch = root / "installed", root / "scratch"
            packages.mkdir()
            scratch.mkdir()

            class Model:
                def download(self):
                    return scratch / "model.argosmodel"

            def fail_install(path):
                (argostranslate.settings.package_data_dir / "incomplete").mkdir()
                raise OSError("interrupted")

            with patch.object(argostranslate.settings, "package_data_dir", packages), \
                 patch.object(argostranslate.package, "install_from_path", side_effect=fail_install):
                with self.assertRaises(OSError):
                    _install_staged(Model(), scratch)
            self.assertEqual(list(packages.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
