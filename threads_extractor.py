from html.parser import HTMLParser
from urllib.parse import urlsplit

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import ExtractorError


class EmbedParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.video_depth = 0
        self.text_depth = 0
        self.text = []
        self.videos = []
        self.current_source = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "video":
            self.video_depth += 1
            self.current_source = None
            self._source(attrs.get("src"))
        elif tag == "source" and self.video_depth:
            self._source(attrs.get("src"))
        if self.text_depth and tag == "br":
            self.text.append("\n")
        elif self.text_depth and tag not in ("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"):
            self.text_depth += 1
        elif not self.text_depth and "BodyTextContainer" in attrs.get("class", "").split():
            self.text_depth = 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in ("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"):
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "video" and self.video_depth:
            self.video_depth -= 1
            if self.current_source:
                self.videos.append(self.current_source)
            self.current_source = None
        if self.text_depth and tag not in ("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"):
            self.text_depth -= 1

    def handle_data(self, data):
        if self.text_depth:
            self.text.append(data)

    def _source(self, url):
        if not url or self.current_source:
            return
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme == "https" and (host.endswith(".fbcdn.net") or host.endswith(".cdninstagram.com")):
            self.current_source = url


class ThreadsEmbedIE(InfoExtractor):
    _VALID_URL = r"https?://(?:www\.)?threads\.(?:net|com)/(?:@[\w.]+/post|t)/(?P<id>[\w-]+)"

    def _real_extract(self, url):
        post_id = self._match_id(url)
        embed_url = f"https://www.threads.net/t/{post_id}/embed"
        webpage = self._download_webpage(embed_url, post_id)
        parser = EmbedParser()
        parser.feed(webpage)
        if not parser.videos:
            raise ExtractorError("Threads không cung cấp video công khai trong trang nhúng.", expected=True)
        description = "".join(parser.text).strip()
        entries = [
            {
                "id": f"{post_id}_{index}" if len(parser.videos) > 1 else post_id,
                "title": f"Threads {post_id}",
                "description": description,
                "url": video,
                "ext": "mp4",
                "http_headers": {"Referer": "https://www.threads.net/"},
            }
            for index, video in enumerate(parser.videos, 1)
        ]
        return self.playlist_result(entries, post_id, description=description)
