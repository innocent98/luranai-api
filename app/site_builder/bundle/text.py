"""The text a visitor (or a screen reader, or a search engine) reads in a section's markup.

Used by the identity gate (`brands.identity_texts_of_bundle`). Pure: no database, no settings.

Inline tags (`<b>`, `<span>`, `<a>` ...) do not break a text, so "Pay<b>pal</b>" reads "Paypal", which is
what a visitor sees; every other tag ends the text before it. Comments, scripts and styles are not read
(a browser does not show them). Attributes a visitor or a screen reader meets are read: `alt`, `title`,
`aria-label`, `placeholder`, `value`, `label`, and the label-like attributes of Luran's own elements.

A second, tag-stripping read is added only when it holds words the parser's read does not (a parser/
browser difference such as a malformed comment): it can only add text to check, never hide any.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

from app.site_builder.bundle.html_rules import strip_comments

_INLINE = frozenset(
    "a abbr b bdi bdo big cite code data dfn em font i kbd mark nobr q s samp small span strike "
    "strong sub sup time tt u var wbr".split()
)
_SKIP_TEXT = frozenset({"script", "style", "template"})
_ATTRS = ("alt", "title", "aria-label", "aria-description", "placeholder", "value", "label")
# What each Luran part shows or posts (plan 2.3), by kind. `PART_ATTRIBUTES` (html_rules) lists every
# attribute a part may carry; a test fails when one is in neither set, so a new text attribute cannot
# be added to the parts without the identity gate reading it.
PART_TEXT_ATTRS = frozenset(
    {"name", "fields", "submit", "success", "category", "message", "label", "prompt"}
)
PART_STRUCTURAL_ATTRS = frozenset({"layout", "limit", "cta", "zoom"})
_WORD = re.compile(r"\w+", re.UNICODE)
_TAG = re.compile(r"<[^>]*>")
_NO_TEXT = re.compile(r"<(script|style|template)\b.*?(?:</\1\s*>|$)", re.IGNORECASE | re.DOTALL)
_SPACE = re.compile(r"\s+")


_RUN = re.compile(r"[\W_]{4,}")


def _clean(text: str) -> str:
    """Whitespace collapsed, and any run of four or more non-letter characters (punctuation, underscores,
    spaces, in any mix) made one space: padding ("Official .,.,.,. GTBank") cannot push two words of
    a name far enough apart to land in different pieces. Single separators stay, so "F.I.R.S" and
    leet symbols ("p@ypa1") read as before."""
    return _SPACE.sub(" ", _RUN.sub(" ", text)).strip()


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._buf: list[str] = []
        self._skip = 0

    def _flush(self) -> None:
        text = _clean("".join(self._buf))
        self._buf = []
        if text:
            self.blocks.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in _INLINE:
            self._flush()
        if tag in _SKIP_TEXT:
            self._skip += 1
        names = _ATTRS + (tuple(PART_TEXT_ATTRS) if tag.startswith("luran-") else ())
        for name, value in attrs:
            if name in names and value and value.strip():
                text = re.sub(r"[|,:]", " ", value) if name == "fields" else value
                cleaned = _clean(text)
                if cleaned:
                    self.blocks.append(cleaned)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TEXT and self._skip:
            self._skip -= 1
        if tag not in _INLINE:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._buf.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def visible_texts(markup: str) -> list[str]:
    """The distinct text blocks of a section, in order (attribute texts included)."""
    reader = _Reader()
    reader.feed(markup)
    reader.close()
    seen: set[str] = set()
    out: list[str] = []
    for block in reader.blocks:
        if block not in seen:
            seen.add(block)
            out.append(block)
    # A browser may read what the parser did not (e.g. a malformed comment ends early): read the
    # markup again with tags stripped and add that text only if it holds words the parser's read lacks.
    stripped = _clean(html.unescape(_TAG.sub(" ", _NO_TEXT.sub(" ", strip_comments(markup)))))
    if stripped:
        known = {w.lower() for block in out for w in _WORD.findall(block)}
        if {w.lower() for w in _WORD.findall(stripped)} - known:
            out.append(stripped)
    return out
