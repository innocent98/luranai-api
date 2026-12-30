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
# The video players a page may embed, by exact host and path (`bundle/video.py` writes them).
_PLAYERS = {
    "www.youtube-nocookie.com": re.compile(r"/embed/[A-Za-z0-9_-]{1,64}"),
    "player.vimeo.com": re.compile(r"/video/[0-9]{1,12}"),
}


@dataclass(frozen=True)
class UrlInfo:
    raw: str
    kind: str  # relative | protocol_relative | absolute | scheme
    scheme: str  # lower case; "" for relative and protocol-relative
    host: str | None
    path: str  # the part after the host (absolute and protocol-relative only)


def parse_url(raw: str) -> UrlInfo:
    value = _DROPPED.sub("", raw).strip("".join(chr(c) for c in range(0x21)))
    match = _SCHEME.match(value)
    if match:
        scheme = match.group(1).lower()
        if scheme in ("http", "https"):
            host, path = _split(value.replace("\\", "/"))
            return UrlInfo(raw, "absolute", scheme, host, path)
        return UrlInfo(raw, "scheme", scheme, None, "")
    forward = value.replace("\\", "/")
    if forward.startswith("//"):
        host, path = _split("https:" + forward)
        return UrlInfo(raw, "protocol_relative", "", host, path)
    return UrlInfo(raw, "relative", "", None, "")


def _split(url: str) -> tuple[str | None, str]:
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None, ""
    return (host.lower() if host else None), parts.path or "/"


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
        return player.fullmatch(info.path) is not None
    return info.host == "www.google.com" and info.path.startswith("/maps/")
