import http.client
import json
import re
import uuid


MAX_UPLOAD_BYTES = 50_000_000


class TelegramError(Exception):
    pass


def validate_telegram_channel(channel):
    channel = channel.strip()
    if not re.fullmatch(r"(?:@[A-Za-z0-9_]+|-\d+)", channel):
        raise ValueError("Nhập @tên_kênh công khai hoặc ID kênh dạng -100…")
    return channel


def validate_telegram_token(token):
    token = token.strip()
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
        raise ValueError("Token bot Telegram không hợp lệ.")
    return token


def validate_telegram_settings(token, channel):
    token = validate_telegram_token(token)
    channel = validate_telegram_channel(channel)
    return token, channel


def split_post_text(text, source_url):
    content = f"{text}\n\n{source_url}" if text else source_url
    parts = []
    current = []
    units = 0
    limit = 1024
    for char in content:
        width = 2 if ord(char) > 0xFFFF else 1
        if units + width > limit:
            parts.append("".join(current))
            current = []
            units = 0
            limit = 4096
        current.append(char)
        units += width
    parts.append("".join(current))
    return parts[0], parts[1:]


def _read_response(response, token):
    try:
        result = json.loads(response.read(1024 * 1024))
    except (ValueError, UnicodeDecodeError):
        raise TelegramError("Telegram trả về phản hồi không hợp lệ; hãy kiểm tra kênh trước khi gửi lại.") from None
    if not isinstance(result, dict):
        raise TelegramError("Telegram trả về phản hồi không hợp lệ; hãy kiểm tra kênh trước khi gửi lại.")
    if response.status != 200 or result.get("ok") is not True:
        description = str(result.get("description", "Yêu cầu bị từ chối.")).replace(token, "[đã ẩn]")[:300]
        raise TelegramError(f"Telegram báo lỗi: {description}")


def send_text(token, channel, text):
    token, channel = validate_telegram_settings(token, channel)
    connection = None
    try:
        connection = http.client.HTTPSConnection("api.telegram.org", timeout=60)
        body = json.dumps({"chat_id": channel, "text": text}, ensure_ascii=False).encode("utf-8")
        connection.request("POST", f"/bot{token}/sendMessage", body, {"Content-Type": "application/json"})
        _read_response(connection.getresponse(), token)
    except (OSError, http.client.HTTPException):
        raise TelegramError("Không thể kết nối Telegram. Kiểm tra kênh trước khi gửi lại vì nội dung có thể đã được đăng.") from None
    finally:
        if connection is not None:
            connection.close()


def send_video(token, channel, path, caption):
    token, channel = validate_telegram_settings(token, channel)
    boundary = "xvideo" + uuid.uuid4().hex
    is_mp4 = path.suffix.lower() == ".mp4"
    extension = path.suffix.lower() if re.fullmatch(r"\.[a-z0-9]{1,10}", path.suffix.lower()) else ".bin"
    method, field, filename = ("sendVideo", "video", "video.mp4") if is_mp4 else ("sendDocument", "document", "video" + extension)
    fields = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{channel}\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption}\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    end = f"\r\n--{boundary}--\r\n".encode("ascii")
    connection = None
    try:
        with path.open("rb") as video:
            size = video.seek(0, 2)
            video.seek(0)
            if size > MAX_UPLOAD_BYTES:
                raise TelegramError("Video vượt giới hạn tải lên 50 MB của Telegram Bot API.")
            if size == 0:
                raise TelegramError("Tệp video rỗng.")
            connection = http.client.HTTPSConnection("api.telegram.org", timeout=60)
            connection.putrequest("POST", f"/bot{token}/{method}")
            connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            connection.putheader("Content-Length", str(len(fields) + size + len(end)))
            connection.endheaders()
            connection.send(fields)
            remaining = size
            while remaining:
                chunk = video.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise TelegramError("Tệp video đã thay đổi trong khi gửi.")
                connection.send(chunk)
                remaining -= len(chunk)
            connection.send(end)
            _read_response(connection.getresponse(), token)
    except (OSError, http.client.HTTPException):
        raise TelegramError("Không thể kết nối Telegram. Kiểm tra kênh trước khi gửi lại vì video có thể đã được đăng.") from None
    finally:
        if connection is not None:
            connection.close()
