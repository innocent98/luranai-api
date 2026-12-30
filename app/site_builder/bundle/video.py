"""Video on a page.

The model never writes a player. It writes `<div data-luran-video="the pasted link">`, and
`expand_videos` puts a YouTube or Vimeo player inside it, or a "Watch video" button that opens any
other link (nothing is embedded then). The player's address is rebuilt from a validated video id, so
nothing else in the pasted link reaches the page. This is a convenience, not the gate: the safety
scan judges the result like any other markup.
"""

from __future__ import annotations

import html as html_lib
import re
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

from app.site_builder.bundle.model import MAX_SECTION_HTML_BYTES
from app.site_builder.bundle.urls import NOT_VIDEO_IDS

MARKER = "data-luran-video"
_OURS = "data-luran-player"  # on what was generated, so a later pass replaces it and nothing else

_YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)
_YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_YOUTUBE_PATH = re.compile(r"/(?:shorts|embed|live|v)/([A-Za-z0-9_-]{11})/?")
_VIMEO_PATH = re.compile(
    r"/(?:channels/[A-Za-z0-9_-]+/|groups/[A-Za-z0-9_-]+/videos/|manage/videos/)?"
    r"([0-9]{3,12})(?:/([0-9a-fA-F]{6,20}))?/?"
)
_VIMEO_PLAYER_PATH = re.compile(r"/video/([0-9]{1,12})/?")
_VIMEO_HASH = re.compile(r"[0-9a-fA-F]{6,20}")
_BARE_HOST = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/")  # "youtu.be/..." without https://
_NOT_IN_A_LINK = re.compile(r"[\x00-\x20\x7f-\x9f]")
_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}
    | {"param", "track", "wbr"}
)

_SHAPE = "display:block;width:100%;height:auto;border:0;"
_WIDE = _SHAPE + "aspect-ratio:16/9"
_UPRIGHT = _SHAPE + "max-width:360px;margin:0 auto;aspect-ratio:9/16"
_BUTTON = (
    "display:inline-block;padding:.75em 1.5em;border:1px solid;border-radius:999px;"
    "font-weight:600;text-decoration:none;color:inherit"
)


@dataclass(frozen=True)
class Video:
    id: str
    player: str  # the address the iframe loads
    upright: bool  # a YouTube short


def web_link(raw: str) -> str | None:
    """`raw` as an http(s) address, or None when it is not one."""
    value = (raw or "").strip()
    if not value or _NOT_IN_A_LINK.search(value):
        return None
    if value.startswith("//"):
        value = "https:" + value
    elif "://" not in value and _BARE_HOST.match(value):
        value = "https://" + value
    try:
        parts = urlsplit(value)
        host = parts.hostname
    except ValueError:
        return None
    return value if parts.scheme.lower() in ("http", "https") and host else None


def known_video(raw: str) -> Video | None:
    """The YouTube or Vimeo video a link points at, or None for any other link."""
    link = web_link(raw)
    if link is None:
        return None
    parts = urlsplit(link)
    host, path, query = parts.hostname, parts.path, parse_qs(parts.query)
    youtube: str | None = None
    if host == "youtu.be":
        youtube = path.strip("/")
    elif host in _YOUTUBE_HOSTS:
        if path.rstrip("/") == "/watch":
            youtube = query.get("v", [""])[0]
        elif found := _YOUTUBE_PATH.fullmatch(path):
            youtube = found.group(1)
    if youtube is not None:
        if not _YOUTUBE_ID.fullmatch(youtube) or youtube in NOT_VIDEO_IDS:
            return None
        return Video(
            youtube,
            f"https://www.youtube-nocookie.com/embed/{youtube}",
            path.startswith("/shorts/"),
        )
    secret = query.get("h", [""])[0]
    if host in ("vimeo.com", "www.vimeo.com") and (found := _VIMEO_PATH.fullmatch(path)):
        number, secret = found.group(1), found.group(2) or secret
    elif host == "player.vimeo.com" and (found := _VIMEO_PLAYER_PATH.fullmatch(path)):
        number = found.group(1)
    else:
        return None
    unlisted = f"?h={secret}" if _VIMEO_HASH.fullmatch(secret) else ""
    return Video(number, f"https://player.vimeo.com/video/{number}{unlisted}", False)


def video_key(raw: str) -> str:
    """One name for each video, to compare the owner's links with the page's: the site and id on
    YouTube and Vimeo, however the link is spelled, else the address without its scheme, "www." and
    trailing slash."""
    if found := known_video(raw):
        return f"{'vimeo' if 'vimeo.com' in found.player else 'youtube'}:{found.id}"
    address = re.sub(r"^(?:https?:)?(?://)?(?:www\.)?", "", raw.strip(), flags=re.I).rstrip("/")
    host, slash, rest = address.partition("/")
    return host.lower() + slash + rest


# -- writing the player ------------------------------------------------------------------------


def _tag(name: str, attrs: dict[str, str | None], inner: str = "") -> str:
    """One element; attribute values are escaped here, `inner` is already markup."""
    written = "".join(
        f" {key}" if value is None else f' {key}="{html_lib.escape(value)}"'
        for key, value in attrs.items()
    )
    return f"<{name}{written}>{inner}</{name}>"


def _frame(video: Video, attrs: dict[str, str]) -> str:
    title = (attrs.get("title") or attrs.get("aria-label") or "").strip()[:150] or "Video"
    kept = {key: attrs[key] for key in ("id", "class") if key in attrs}
    return _tag(
        "iframe",
        {
            _OURS: None,
            **kept,
            "src": video.player,
            "title": title,
            "style": _UPRIGHT if video.upright else _WIDE,
            "loading": "lazy",
            # YouTube refuses to play without a referrer, and the preview page sends none by default
            "referrerpolicy": "strict-origin-when-cross-origin",
            "allow": "autoplay; encrypted-media; picture-in-picture; fullscreen",
            "allowfullscreen": None,
        },
    )


def _player(link: str, attrs: dict[str, str]) -> str:
    if video := known_video(link):
        return _frame(video, {k: v for k, v in attrs.items() if k not in ("id", "class")})
    label = (attrs.get("data-label") or "").strip()[:40] or "Watch video"
    return _tag(
        "a",
        {
            _OURS: None,
            "href": link,
            "target": "_blank",
            "rel": "noopener noreferrer",
            "style": _BUTTON,
        },
        html_lib.escape(label),
    )


# -- finding what to replace -------------------------------------------------------------------


@dataclass
class _Element:
    tag: str
    attrs: dict[str, str]
    start: int
    open_end: int  # just past the start tag
    end: int  # just past the end tag
    link: str | None  # the web link it names, when it is a marker
    owner: _Element | None  # the nearest marker around it that names a web link


class _Spans(HTMLParser):
    """Where each element starts and ends in the source text."""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self.source = source
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.stack: list[_Element] = []
        self.open_tags: Counter[str] = Counter()  # so a stray end tag costs no walk of the stack
        self.elements: list[_Element] = []

    def _at(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def _element(self, tag: str, attrs: list[tuple[str, str | None]]) -> _Element:
        start = self._at()
        open_end = start + len(self.get_starttag_text() or "")
        parent = self.stack[-1] if self.stack else None
        # handed down from the parent, never searched for: a section can nest thousands deep
        owner = parent if parent is None or parent.link else parent.owner
        # An unclosed element holds the rest of the text, as a browser reads it; an unclosed iframe
        # is replaced by its start tag only, so that what follows becomes ordinary markup again.
        end = open_end if tag in _VOID or tag == "iframe" else len(self.source)
        values: dict[str, str] = {}
        for name, value in attrs:
            values.setdefault(name, value or "")  # a browser takes the first of a doubled attribute
        link = web_link(values[MARKER]) if MARKER in values else None
        element = _Element(tag, values, start, open_end, end, link, owner)
        self.elements.append(element)
        return element

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = self._element(tag, attrs)
        if tag not in _VOID:
            self.stack.append(element)
            self.open_tags[tag] += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # `<div />` is an open div to a browser
        self._element(tag, attrs).end = self._at() + len(self.get_starttag_text() or "")

    def handle_endtag(self, tag: str) -> None:
        if not self.open_tags[tag]:
            return
        close = self._at()
        while True:
            element = self.stack.pop()
            self.open_tags[element.tag] -= 1
            if element.tag == tag:
                element.end = self.source.find(">", close) + 1
                return
            if element.tag != "iframe":
                element.end = close


def _is_old_player(element: _Element, link: str | None) -> bool:
    if _OURS in element.attrs:
        return True
    if element.tag == "iframe":
        return known_video(element.attrs.get("src", "")) is not None
    return element.tag == "a" and web_link(element.attrs.get("href", "")) == link


def expand_videos(markup: str) -> str:
    """`markup` with every video marker holding its player or button, and every iframe that names a
    YouTube or Vimeo link rewritten to the player. Everything else is returned as it was; running it
    again changes nothing."""
    if len(markup) > 2 * MAX_SECTION_HTML_BYTES:  # the scan refuses it on size; do no work on it
        return markup
    if MARKER not in markup.lower() and "<iframe" not in markup.lower():
        return markup
    spans = _Spans(markup)
    try:
        spans.feed(markup)
        spans.close()
    except Exception:  # noqa: BLE001 - markup the parser cannot read is the safety scan's business
        return markup
    edits: list[tuple[int, int, str]] = []
    gone = (
        0  # where the last removed or replaced element ends; elements come in the order they start
    )
    for element in spans.elements:
        if element.start < gone:
            continue
        owner = element.owner
        if owner is not None and _is_old_player(element, owner.link):
            edits.append((element.start, element.end, ""))
            gone = element.end
            continue
        link = element.link
        if element.tag == "iframe":
            replacement = None
            if link:
                marker = {MARKER: element.attrs[MARKER].strip()}
                replacement = _tag("div", marker, _player(link, element.attrs))
            elif owner is None and (video := known_video(element.attrs.get("src", ""))):
                replacement = _frame(video, element.attrs)
            if replacement is not None:
                edits.append((element.start, element.end, replacement))
                gone = element.end
        elif link and element.tag not in _VOID:
            opening = markup[element.start : element.open_end]
            if opening.endswith("/>"):
                closed = opening[:-2].rstrip() + ">" + _player(link, element.attrs)
                edits.append((element.start, element.open_end, f"{closed}</{element.tag}>"))
            else:
                edits.append((element.open_end, element.open_end, _player(link, element.attrs)))
    pieces: list[str] = []
    at = 0
    for start, end, text in sorted(edits, key=lambda e: (e[0], e[1])):
        pieces += (markup[at:start], text)
        at = end
    return "".join(pieces) + markup[at:]
