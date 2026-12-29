"""Run translation separately so a stuck model cannot start a late Telegram post."""

import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from translator import ENGLISH_ONLY, ORIGINAL, TranslationError, process_post_text


TRANSLATION_TIMEOUT = 300
_translation_lock = threading.Lock()


def process_with_timeout(text, mode):
    if mode in (ORIGINAL, ENGLISH_ONLY) or not text.strip():
        return process_post_text(text, mode)
    with _translation_lock:
        return _process_translation(text, mode)


def _process_translation(text, mode):
    try:
        import argostranslate.settings

        package_parent = argostranslate.settings.package_data_dir.parent
        with tempfile.TemporaryDirectory(prefix="cliprelay-translation-", dir=package_parent) as scratch:
            environment = os.environ.copy()
            environment["CLIPRELAY_TRANSLATION_WORKDIR"] = scratch
            if getattr(sys, "frozen", False):
                command = [sys.executable, "--translation-worker"]
            else:
                command = [sys.executable, "-u", str(Path(__file__).resolve())]
            result = subprocess.run(
                command,
                input=json.dumps({"text": text, "mode": mode}, ensure_ascii=False),
                text=True, encoding="utf-8", capture_output=True,
                timeout=TRANSLATION_TIMEOUT, env=environment,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
    except subprocess.TimeoutExpired:
        raise TranslationError("Dịch quá 5 phút nên đã dừng trước khi gửi Telegram. Hãy thử lại hoặc chọn giữ nguyên nội dung.") from None
    except OSError as exc:
        raise TranslationError(f"Không khởi động được bộ dịch ({type(exc).__name__}).") from None
    if result.returncode:
        raise TranslationError("Bộ dịch đã dừng bất thường trước khi gửi Telegram. Hãy thử lại.") from None
    try:
        response = json.loads(result.stdout)
        if not isinstance(response, dict):
            raise ValueError
        if isinstance(response.get("error"), str):
            raise TranslationError(response["error"])
        if not isinstance(response.get("text"), str):
            raise ValueError
        return response["text"]
    except ValueError:
        raise TranslationError("Bộ dịch trả về dữ liệu không hợp lệ. Hãy thử lại.") from None


def worker_main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        request = json.load(sys.stdin)
        text = process_post_text(request["text"], request["mode"])
        response = {"text": text}
    except TranslationError as exc:
        response = {"error": str(exc)}
    print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    worker_main()
