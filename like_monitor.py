import http.client
import json
import re
import threading
from dataclasses import dataclass
from urllib.parse import urlencode


POLL_SECONDS = 60
MAX_PAGES = 10


class MonitorError(Exception):
    pass


def validate_x_token(token):
    token = token.strip()
    if not re.fullmatch(r"[A-Za-z0-9._~+/\-=]{1,2048}", token):
        raise ValueError("Token OAuth người dùng X không hợp lệ.")
    return token


@dataclass(frozen=True)
class LikedPost:
    id: str
    text: str
    has_video: bool

    @property
    def url(self):
        return f"https://x.com/i/web/status/{self.id}"


class XClient:
    def __init__(self, token):
        self.token = validate_x_token(token)

    def _get(self, path, parameters):
        connection = None
        try:
            connection = http.client.HTTPSConnection("api.x.com", timeout=30)
            connection.request("GET", path + "?" + urlencode(parameters), headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/json",
            })
            response = connection.getresponse()
            payload = response.read(5 * 1024 * 1024)
            if response.status != 200:
                raise MonitorError(f"API X báo HTTP {response.status}. Kiểm tra OAuth, quyền API và hạn mức.")
            try:
                result = json.loads(payload)
            except (ValueError, UnicodeDecodeError):
                raise MonitorError("Phản hồi API X không hợp lệ.") from None
            if not isinstance(result, dict) or result.get("errors"):
                raise MonitorError("API X trả về lỗi hoặc dữ liệu không đầy đủ; đã dừng theo dõi.")
            return result
        except (OSError, http.client.HTTPException):
            raise MonitorError("Không kết nối được API X; hãy thử theo dõi lại.") from None
        finally:
            if connection is not None:
                connection.close()

    def user_id(self):
        result = self._get("/2/users/me", {})
        data = result.get("data")
        user_id = data.get("id") if isinstance(data, dict) else None
        if not isinstance(user_id, str) or not re.fullmatch(r"\d+", user_id):
            raise MonitorError("Không xác định được tài khoản X từ token.")
        return user_id

    def post_text(self, post_id):
        if not re.fullmatch(r"\d+", post_id):
            raise ValueError("ID bài viết X không hợp lệ.")
        result = self._get(f"/2/tweets/{post_id}", {"tweet.fields": "note_tweet"})
        item = result.get("data")
        if not isinstance(item, dict):
            raise MonitorError("API X không trả về nội dung bài viết.")
        note = item.get("note_tweet")
        if note is not None and not isinstance(note, dict):
            raise MonitorError("API X không trả về nội dung bài viết đầy đủ.")
        text = note.get("text") if isinstance(note, dict) else item.get("text")
        if not isinstance(text, str):
            raise MonitorError("API X không trả về nội dung bài viết đầy đủ.")
        return text

    def page(self, user_id, page_token=None):
        params = {
            "max_results": 100,
            "tweet.fields": "attachments,note_tweet",
            "expansions": "attachments.media_keys",
            "media.fields": "type",
        }
        if page_token:
            params["pagination_token"] = page_token
        result = self._get(f"/2/users/{user_id}/liked_tweets", params)
        data = result.get("data", [])
        includes = result.get("includes", {})
        meta = result.get("meta", {})
        if not isinstance(data, list) or not isinstance(includes, dict) or not isinstance(meta, dict):
            raise MonitorError("Dữ liệu lượt thích từ API X không hợp lệ.")
        if type(meta.get("result_count")) is not int or meta["result_count"] != len(data):
            raise MonitorError("API X không xác nhận đầy đủ số lượt thích; đã dừng theo dõi.")
        media = includes.get("media", [])
        if not isinstance(media, list):
            raise MonitorError("Dữ liệu video từ API X không hợp lệ.")
        try:
            types = {item["media_key"]: item["type"] for item in media}
            posts = []
            for item in data:
                post_id = item["id"]
                text = item["text"]
                note = item.get("note_tweet")
                if note is not None:
                    text = note["text"]
                if not isinstance(post_id, str) or not re.fullmatch(r"\d+", post_id) or not isinstance(text, str):
                    raise ValueError
                attachments = item.get("attachments", {})
                keys = attachments.get("media_keys", [])
                if not isinstance(keys, list):
                    raise ValueError
                if any(key not in types for key in keys):
                    raise ValueError
                has_video = any(types[key] in ("video", "animated_gif") for key in keys)
                posts.append(LikedPost(post_id, text, has_video))
            next_token = meta.get("next_token")
            if next_token is not None and not isinstance(next_token, str):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise MonitorError("API X thiếu nội dung hoặc dữ liệu video; đã dừng theo dõi.") from None
        return posts, next_token


class LikeMonitor:
    def __init__(self, token, events, client=None, interval=POLL_SECONDS):
        self.client = client if client is not None else XClient(token)
        self.events = events
        self.interval = interval
        self.stop_event = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.stop_event.set()

    def _snapshot(self, user_id):
        posts = []
        cursor = None
        for _ in range(MAX_PAGES):
            if self.stop_event.is_set():
                return []
            page, cursor = self.client.page(user_id, cursor)
            posts.extend(page)
            if not cursor:
                return posts
        raise MonitorError("Danh sách lượt thích vượt 10 trang; không thể xác nhận đã kiểm tra đủ. Đã dừng theo dõi.")

    def _run(self):
        try:
            user_id = self.client.user_id()
            baseline = self._snapshot(user_id)
            if self.stop_event.is_set():
                return
            seen = {post.id for post in baseline}
            self.events.put(("monitor_ready", self))
            while not self.stop_event.wait(self.interval):
                posts = self._snapshot(user_id)
                new = []
                for post in posts:
                    if post.id not in seen:
                        new.append(post)
                        seen.add(post.id)
                for post in reversed(new):
                    if post.has_video and not self.stop_event.is_set():
                        self.events.put(("monitor_post", (self, post)))
        except (MonitorError, ValueError) as exc:
            self.events.put(("monitor_error", (self, str(exc))))
        finally:
            self.events.put(("monitor_stopped", self))
