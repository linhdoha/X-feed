import json
import os
import tempfile
from pathlib import Path

from translator import MODES, TRANSLATE


def load_mode(path):
    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        return TRANSLATE
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Tệp cài đặt nội dung không hợp lệ.") from None
    if not isinstance(data, dict) or set(data) != {"version", "mode"} or data["version"] != 1 or data["mode"] not in MODES:
        raise ValueError("Chế độ nội dung đã lưu không hợp lệ.")
    return data["mode"]


def save_mode(path, mode):
    if mode not in MODES:
        raise ValueError("Chế độ nội dung không hợp lệ.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temp = Path(file.name)
            json.dump({"version": 1, "mode": mode}, file)
            file.write("\n")
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()
