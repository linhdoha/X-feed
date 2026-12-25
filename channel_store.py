import json
import os
import tempfile
from pathlib import Path

from telegram_upload import validate_telegram_channel


def default_path():
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        raise OSError("Không tìm thấy thư mục LOCALAPPDATA của Windows.")
    return Path(local_appdata) / "X Video Downloader" / "channels.json"


def validate_channels(channels):
    if not isinstance(channels, list):
        raise ValueError("Danh sách kênh không hợp lệ.")
    names, ids = set(), set()
    result = []
    for channel in channels:
        if not isinstance(channel, dict) or set(channel) != {"name", "id"}:
            raise ValueError("Thông tin kênh không hợp lệ.")
        name, channel_id = channel["name"], channel["id"]
        if not isinstance(name, str) or not isinstance(channel_id, str):
            raise ValueError("Tên hoặc ID kênh không hợp lệ.")
        name = name.strip()
        if not name or len(name) > 80 or any(ord(char) < 32 for char in name):
            raise ValueError("Tên kênh phải có từ 1 đến 80 ký tự và không chứa ký tự điều khiển.")
        channel_id = validate_telegram_channel(channel_id)
        if name.casefold() in names or channel_id.casefold() in ids:
            raise ValueError("Tên hoặc ID kênh đã tồn tại.")
        names.add(name.casefold())
        ids.add(channel_id.casefold())
        result.append({"name": name, "id": channel_id})
    return result


def load_channels(path):
    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        return []
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Tệp danh sách kênh không phải JSON hợp lệ.") from None
    if not isinstance(data, dict) or set(data) != {"version", "channels"} or data["version"] != 1:
        raise ValueError("Định dạng danh sách kênh không được hỗ trợ.")
    return validate_channels(data["channels"])


def save_channels(path, channels):
    channels = validate_channels(channels)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temp_path = Path(file.name)
            json.dump({"version": 1, "channels": channels}, file, ensure_ascii=False, indent=2)
            file.write("\n")
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()
    return channels
