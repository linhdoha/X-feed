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
    _write_json(path, {"version": 1, "mode": mode})


def load_folder(path):
    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        return None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Tệp thư mục tải không hợp lệ.") from None
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "folder"}
        or data["version"] != 1
        or not isinstance(data["folder"], str)
        or "\0" in data["folder"]
        or not Path(data["folder"]).is_absolute()
    ):
        raise ValueError("Thư mục tải đã lưu không hợp lệ.")
    return data["folder"]


def save_folder(path, folder):
    if not isinstance(folder, str) or "\0" in folder or not Path(folder).is_absolute():
        raise ValueError("Thư mục tải không hợp lệ.")
    _write_json(path, {"version": 1, "folder": folder})


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temp = Path(file.name)
            json.dump(data, file, ensure_ascii=False)
            file.write("\n")
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()
