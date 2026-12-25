import json
import os
import re
import urllib.request
from pathlib import Path

from langdetect import DetectorFactory, LangDetectException, detect_langs
from langdetect.lang_detect_exception import ErrorCode


TRANSLATE = "translate"
ORIGINAL = "original"
ENGLISH_ONLY = "english_only"
TRANSLATE_VIETNAMESE = "translate_vi"
MODES = (TRANSLATE, ORIGINAL, ENGLISH_ONLY, TRANSLATE_VIETNAMESE)
ARGOS_LANGUAGE_CODES = {"zh-cn": "zh", "zh-tw": "zt", "no": "nb"}
DetectorFactory.seed = 0


class TranslationError(Exception):
    pass


def detect_language(text, *, best_effort=False):
    sample = re.sub(r"https?://\S+|@[A-Za-z0-9_]+", " ", text)
    if not any(char.isalpha() for char in sample):
        return None
    try:
        languages = detect_langs(sample)
    except LangDetectException as exc:
        if best_effort and exc.code in (ErrorCode.NoTextError, ErrorCode.CantDetectError):
            return "und"
        raise TranslationError("Không nhận diện được ngôn ngữ. Hãy chọn giữ nguyên nội dung và thử lại.") from None
    if not languages:
        if best_effort:
            return "und"
        raise TranslationError("Không chắc chắn về ngôn ngữ. Hãy chọn giữ nguyên nội dung và thử lại.")
    return languages[0].lang


def _translation_for(language, target):
    try:
        import argostranslate.package
        import argostranslate.settings
        import argostranslate.translate

        argostranslate.settings.chunk_type = argostranslate.settings.ChunkType.MINISBD

        def find_route():
            source = argostranslate.translate.get_language_from_code(language)
            destination = argostranslate.translate.get_language_from_code(target)
            return source.get_translation(destination) if source is not None and destination is not None else None

        route = find_route()
        if route is None:
            scratch = os.environ.get("CLIPRELAY_TRANSLATION_WORKDIR")
            if scratch:
                with urllib.request.urlopen(argostranslate.settings.remote_package_index, timeout=30) as response:
                    packages = [argostranslate.package.AvailablePackage(item) for item in json.load(response)]
            else:
                argostranslate.package.update_package_index()
                if not argostranslate.settings.local_package_index.is_file():
                    raise TranslationError("Không tải được danh sách gói dịch. Hãy kiểm tra kết nối và thử lại.")
                packages = argostranslate.package.get_available_packages()
            available = {(p.from_code, p.to_code): p for p in packages}
            installed = {(p.from_code, p.to_code) for p in argostranslate.package.get_installed_packages()}
            if (language, target) in available:
                pairs = [(language, target)]
            elif language != "en" and target != "en":
                pairs = [(language, "en"), ("en", target)]
            else:
                pairs = [(language, target)]
            missing = [pair for pair in pairs if pair not in installed]
            if any(pair not in available for pair in missing):
                raise TranslationError(f"Chưa có gói dịch {language} → {target}. Hãy chọn giữ nguyên nội dung.")
            for pair in missing:
                if scratch:
                    _install_staged(available[pair], Path(scratch))
                else:
                    argostranslate.package.install_from_path(available[pair].download())
            route = find_route()
            if route is None:
                raise TranslationError("Không cài được gói dịch. Hãy kiểm tra kết nối và thử lại.")
        return route
    except TranslationError:
        raise
    except Exception as exc:
        raise TranslationError(f"Không tải hoặc mở được gói dịch ({type(exc).__name__}). Hãy kiểm tra kết nối và thử lại.") from None


def _install_staged(package, scratch):
    import argostranslate.package
    import argostranslate.settings
    import argostranslate.translate

    downloads = scratch / "downloads"
    staging = scratch / "packages"
    downloads.mkdir(exist_ok=True)
    staging.mkdir(exist_ok=True)
    settings = argostranslate.settings
    original_downloads, original_packages = settings.downloads_dir, settings.package_data_dir
    try:
        settings.downloads_dir = downloads
        path = package.download()
        settings.package_data_dir = staging
        argostranslate.package.install_from_path(path)
        for directory in staging.iterdir():
            directory.rename(original_packages / directory.name)
    finally:
        settings.downloads_dir, settings.package_data_dir = original_downloads, original_packages
        argostranslate.translate.get_installed_languages.cache_clear()


def process_post_text(text, mode):
    if mode not in MODES:
        raise TranslationError("Chế độ nội dung không hợp lệ.")
    if mode == ORIGINAL or not text.strip():
        return text
    language = detect_language(text, best_effort=mode == ENGLISH_ONLY)
    if language is None:
        return text
    if mode == ENGLISH_ONLY:
        return text if language == "en" else ""
    target = "vi" if mode == TRANSLATE_VIETNAMESE else "en"
    if language == target:
        return text
    try:
        translated = _translation_for(ARGOS_LANGUAGE_CODES.get(language, language), target).translate(text)
    except TranslationError:
        raise
    except Exception as exc:
        raise TranslationError(f"Dịch ngoại tuyến thất bại ({type(exc).__name__}). Hãy thử lại.") from None
    if not isinstance(translated, str) or not translated.strip():
        raise TranslationError("Dịch ngoại tuyến không trả về nội dung. Hãy thử lại.")
    return translated
