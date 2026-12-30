"""Reading a URL the way a browser does, for the scan.

Browsers drop tabs, newlines and NULs anywhere in a URL, strip leading and trailing control
characters and spaces, and treat a backslash like a slash in http(s) URLs. A scan that skips any of
that can be walked around (`java\\tscript:`, `\\\\evil.test`), so every rule goes through `parse_url`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

_DROPPED = re.compile(r"[\t\n\r\x00]")
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):")

MAX_DATA_URL_BYTES = 20 * 1024
IMAGE_HOSTS = frozenset({"res.cloudinary.com"})
FONT_HOSTS = frozenset({"fonts.googleapis.com", "fonts.gstatic.com"})
LINK_SCHEMES = frozenset({"http", "https", "mailto", "tel", "sms", "whatsapp"})
SCRIPT_SCHEMES = frozenset({"javascript", "vbscript"})
OPAQUE_SCHEMES = frozenset({"data", "blob", "filesystem"})
# Words as long as a YouTube video id that the player reads as "a playlist" or "a live channel".
NOT_VIDEO_IDS = frozenset({"videoseries", "live_stream"})
# The video players a page may embed (`bundle/video.py` writes them): exact host, the path of one
# video, and the only query allowed. Anything else in a query can turn a player to other videos.
_PLAYERS: dict[str, tuple[re.Pattern[str], re.Pattern[str] | None]] = {
    "www.youtube-nocookie.com": (re.compile(r"/embed/([A-Za-z0-9_-]{11})"), None),
    "player.vimeo.com": (
        re.compile(r"/video/([0-9]{1,12})"),
        re.compile(r"h=[0-9a-fA-F]{6,20}"),  # the key of an unlisted video
    ),
}


@dataclass(frozen=True)
class UrlInfo:
    raw: str
    kind: str  # relative | protocol_relative | absolute | scheme
    scheme: str  # lower case; "" for relative and protocol-relative
    host: str | None
    path: str  # the part after the host (absolute and protocol-relative only)
    query: str = ""  # after "?", without the fragment (absolute and protocol-relative only)


def parse_url(raw: str) -> UrlInfo:
    value = _DROPPED.sub("", raw).strip("".join(chr(c) for c in range(0x21)))
    match = _SCHEME.match(value)
    if match:
        scheme = match.group(1).lower()
        if scheme in ("http", "https"):
            host, path, query = _split(value.replace("\\", "/"))
            return UrlInfo(raw, "absolute", scheme, host, path, query)
        return UrlInfo(raw, "scheme", scheme, None, "")
    forward = value.replace("\\", "/")
    if forward.startswith("//"):
        host, path, query = _split("https:" + forward)
        return UrlInfo(raw, "protocol_relative", "", host, path, query)
    return UrlInfo(raw, "relative", "", None, "")


def _split(url: str) -> tuple[str | None, str, str]:
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None, "", ""
    return (host.lower() if host else None), parts.path or "/", parts.query


def is_image_data_url(info: UrlInfo) -> bool:
    return (
        info.scheme == "data"
        and info.raw.strip().lower().startswith("data:image/")
        and len(info.raw.encode("utf-8")) <= MAX_DATA_URL_BYTES
    )


def _climbs(path: str) -> bool:
    """A `.` or `..` segment, however it is spelled (`%2e%2e`, `..%2f`, a backslash)."""
    for _ in range(3):
        path = unquote(path)
    return any(segment in (".", "..") for segment in path.replace("\\", "/").split("/"))


def is_frame_allowed(info: UrlInfo) -> bool:
    if info.kind != "absolute" or info.scheme != "https" or _climbs(info.path):
        return False
    if player := _PLAYERS.get(info.host or ""):
        path, query = player
        found = path.fullmatch(info.path)
        if not found or found.group(1) in NOT_VIDEO_IDS:
            return False
        return not info.query or bool(query and query.fullmatch(info.query))
    return info.host == "www.google.com" and info.path.startswith("/maps/")
