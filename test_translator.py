import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from langdetect import LangDetectException
from langdetect.lang_detect_exception import ErrorCode

from translator import ENGLISH_ONLY, ORIGINAL, TRANSLATE, TRANSLATE_VIETNAMESE, TranslationError, _translation_for, detect_language, process_post_text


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
            model.assert_called_once_with("vi", "en")
        with patch("translator.detect_language", return_value="vi"), patch("translator._translation_for") as model:
            self.assertEqual(process_post_text("Xin chào", ENGLISH_ONLY), "")
            model.assert_not_called()

    def test_neutral_text_and_uncertain_language(self):
        self.assertIsNone(detect_language("😀 https://x.com/u/status/1 @user"))
        with patch("translator.detect_langs", return_value=[SimpleNamespace(lang="en", prob=0.5)]):
            self.assertEqual(process_post_text("Mixed words", ENGLISH_ONLY), "Mixed words")
            self.assertEqual(process_post_text("Mixed words", TRANSLATE), "Mixed words")

    def test_short_english_caption_does_not_block_translation_mode(self):
        with patch("translator._translation_for") as model:
            self.assertEqual(process_post_text("Thank you!", TRANSLATE), "Thank you!")
        model.assert_not_called()

    def test_uncertain_non_english_caption_uses_best_language(self):
        with patch("translator.detect_langs", return_value=[SimpleNamespace(lang="vi", prob=0.6)]), \
             patch("translator._translation_for") as model:
            model.return_value.translate.return_value = "Hello"
            self.assertEqual(process_post_text("Xin chào", TRANSLATE), "Hello")
        model.assert_called_once_with("vi", "en")

    def test_vietnamese_mode_preserves_vietnamese_and_translates_other_languages(self):
        with patch("translator.detect_language", return_value="vi"), patch("translator._translation_for") as model:
            self.assertEqual(process_post_text("Xin chào các bạn", TRANSLATE_VIETNAMESE), "Xin chào các bạn")
            model.assert_not_called()
        for language, text in (("en", "Hello world"), ("fr", "Bonjour le monde")):
            with self.subTest(language=language), patch("translator.detect_language", return_value=language), \
                 patch("translator._translation_for") as model:
                model.return_value.translate.return_value = "Xin chào"
                self.assertEqual(process_post_text(text, TRANSLATE_VIETNAMESE), "Xin chào")
                model.assert_called_once_with(language, "vi")
        self.assertEqual(process_post_text("😀 https://example.com", TRANSLATE_VIETNAMESE), "😀 https://example.com")

    def test_english_only_keeps_short_english_and_drops_other_languages(self):
        for text in ("Hello world", "Great video!", "Thank you!"):
            self.assertEqual(process_post_text(text, ENGLISH_ONLY), text)
        self.assertEqual(process_post_text("Xin chào các bạn", ENGLISH_ONLY), "")
        self.assertEqual(process_post_text("😀 https://example.com", ENGLISH_ONLY), "😀 https://example.com")

    def test_english_only_skips_unrecognizable_text_but_reports_broken_profiles(self):
        for result in ([], LangDetectException(ErrorCode.CantDetectError, "No features")):
            with patch("translator.detect_langs", side_effect=result if isinstance(result, Exception) else None,
                       return_value=result if isinstance(result, list) else None):
                self.assertEqual(process_post_text("text", ENGLISH_ONLY), "")
        with patch("translator.detect_langs", side_effect=LangDetectException(ErrorCode.NeedLoadProfileError, "Missing profiles")):
            with self.assertRaises(TranslationError):
                process_post_text("text", ENGLISH_ONLY)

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
             patch.object(argostranslate.package, "get_installed_packages", return_value=[]), \
             patch.object(argostranslate.package, "install_from_path") as install:
            self.assertIs(_translation_for("vi", "en"), route)
        update.assert_called_once()
        install.assert_called_once_with(Path("model.argosmodel"))

    def test_vietnamese_translation_prefers_direct_model(self):
        import argostranslate.package
        import argostranslate.settings
        import argostranslate.translate

        route = object()
        source = SimpleNamespace(get_translation=lambda target: route)
        direct = SimpleNamespace(from_code="fr", to_code="vi", download=lambda: Path("fr-vi.argosmodel"))
        with patch.object(argostranslate.settings, "chunk_type"), \
             patch.object(argostranslate.settings, "local_package_index", Path(__file__)), \
             patch.object(argostranslate.translate, "get_language_from_code", side_effect=[None, None, source, object()]), \
             patch.object(argostranslate.package, "update_package_index"), \
             patch.object(argostranslate.package, "get_available_packages", return_value=[direct]), \
             patch.object(argostranslate.package, "get_installed_packages", return_value=[]), \
             patch.object(argostranslate.package, "install_from_path") as install:
            self.assertIs(_translation_for("fr", "vi"), route)
        install.assert_called_once_with(Path("fr-vi.argosmodel"))

    def test_vietnamese_translation_installs_missing_pivot_models(self):
        import argostranslate.package
        import argostranslate.settings
        import argostranslate.translate

        route = object()
        source = SimpleNamespace(get_translation=lambda target: route)
        french = SimpleNamespace(from_code="fr", to_code="en", download=lambda: Path("fr-en.argosmodel"))
        vietnamese = SimpleNamespace(from_code="en", to_code="vi", download=lambda: Path("en-vi.argosmodel"))
        for installed, expected in (([], [Path("fr-en.argosmodel"), Path("en-vi.argosmodel")]),
                                    ([french], [Path("en-vi.argosmodel")])):
            with self.subTest(installed=installed), \
                 patch.object(argostranslate.settings, "chunk_type"), \
                 patch.object(argostranslate.settings, "local_package_index", Path(__file__)), \
                 patch.object(argostranslate.translate, "get_language_from_code", side_effect=[None, None, source, object()]), \
                 patch.object(argostranslate.package, "update_package_index"), \
                 patch.object(argostranslate.package, "get_available_packages", return_value=[french, vietnamese]), \
                 patch.object(argostranslate.package, "get_installed_packages", return_value=installed), \
                 patch.object(argostranslate.package, "install_from_path") as install:
                self.assertIs(_translation_for("fr", "vi"), route)
                self.assertEqual([call.args[0] for call in install.call_args_list], expected)

    def test_missing_pivot_pair_fails_before_installing(self):
        import argostranslate.package
        import argostranslate.settings
        import argostranslate.translate

        model = SimpleNamespace(from_code="fr", to_code="en", download=lambda: Path("fr-en.argosmodel"))
        with patch.object(argostranslate.settings, "chunk_type"), \
             patch.object(argostranslate.settings, "local_package_index", Path(__file__)), \
             patch.object(argostranslate.translate, "get_language_from_code", return_value=None), \
             patch.object(argostranslate.package, "update_package_index"), \
             patch.object(argostranslate.package, "get_available_packages", return_value=[model]), \
             patch.object(argostranslate.package, "get_installed_packages", return_value=[]), \
             patch.object(argostranslate.package, "install_from_path") as install:
            with self.assertRaisesRegex(TranslationError, "fr → vi"):
                _translation_for("fr", "vi")
            install.assert_not_called()


if __name__ == "__main__":
    unittest.main()
