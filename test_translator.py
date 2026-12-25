import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from translator import ENGLISH_ONLY, ORIGINAL, TRANSLATE, TranslationError, _translation_for, detect_language, process_post_text


class TranslatorTests(unittest.TestCase):
    def test_keep_original_never_detects_or_translates(self):
        with patch("translator.detect_language") as detect, patch("translator._translation_for") as model:
            self.assertEqual(process_post_text("Xin chào", ORIGINAL), "Xin chào")
        detect.assert_not_called()
        model.assert_not_called()

    def test_english_is_preserved_in_both_language_modes(self):
        with patch("translator.detect_language", return_value="en"), patch("translator._translation_for") as model:
            for mode in (TRANSLATE, ENGLISH_ONLY):
                self.assertEqual(process_post_text("Original\ntext", mode), "Original\ntext")
        model.assert_not_called()

    def test_other_languages_are_translated_or_omitted(self):
        with patch("translator.detect_language", return_value="vi"), patch("translator._translation_for") as model:
            model.return_value.translate.return_value = "Hello"
            self.assertEqual(process_post_text("Xin chào", TRANSLATE), "Hello")
            model.assert_called_once_with("vi")
        with patch("translator.detect_language", return_value="vi"), patch("translator._translation_for") as model:
            self.assertEqual(process_post_text("Xin chào", ENGLISH_ONLY), "")
            model.assert_not_called()

    def test_neutral_text_and_uncertain_language(self):
        self.assertIsNone(detect_language("😀 https://x.com/u/status/1 @user"))
        with patch("translator.detect_langs", return_value=[SimpleNamespace(lang="en", prob=0.5)]):
            with self.assertRaises(TranslationError):
                process_post_text("Mixed words", ENGLISH_ONLY)

    def test_translation_failure_is_explicit(self):
        with patch("translator.detect_language", return_value="vi"), patch("translator._translation_for", side_effect=TranslationError("No model")):
            with self.assertRaisesRegex(TranslationError, "No model"):
                process_post_text("Xin chào", TRANSLATE)

    def test_missing_model_is_installed_before_use(self):
        import argostranslate.package
        import argostranslate.settings
        import argostranslate.translate

        route = object()
        source = SimpleNamespace(get_translation=lambda target: route)
        model = SimpleNamespace(from_code="vi", to_code="en", download=lambda: Path("model.argosmodel"))
        with patch.object(argostranslate.settings, "chunk_type"), \
             patch.object(argostranslate.settings, "local_package_index", Path(__file__)), \
             patch.object(argostranslate.translate, "get_language_from_code", side_effect=[None, None, source, object()]), \
             patch.object(argostranslate.package, "update_package_index") as update, \
             patch.object(argostranslate.package, "get_available_packages", return_value=[model]), \
             patch.object(argostranslate.package, "install_from_path") as install:
            self.assertIs(_translation_for("vi"), route)
        update.assert_called_once()
        install.assert_called_once_with(Path("model.argosmodel"))


if __name__ == "__main__":
    unittest.main()
