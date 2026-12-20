"""The text a visitor (or a screen reader, or a search engine) reads in a section's markup.

Used by the identity gate (`brands.identity_texts_of_bundle`). Pure: no database, no settings.

Inline tags (`<b>`, `<span>`, `<a>` ...) do not break a text, so "Pay<b>pal</b>" reads "Paypal", which is
what a visitor sees; every other tag ends the text before it. Comments, scripts and styles are not read
(a browser does not show them); a `<template>` is, because a script can clone it onto the page.
Attributes a visitor or a screen reader meets are read: `alt`, `title`, `aria-label`, `placeholder`,
`value`, `label`, every `data-*` (CSS `content: attr(data-x)` shows them) and the label-like attributes
of Luran's own elements. Text a stylesheet draws (`content: "..."`, escapes decoded) is read too
(`css_texts`).

Two further reads of the same markup: one with hidden elements (`hidden`, `display:none`,
`visibility:hidden`) left out, so text hidden between the halves of a name cannot keep them apart
("GT<span hidden>x</span>Bank"); and one that joins neighbouring blocks that are short single words
("GT" / "Bank" in two divs a stylesheet shows side by side). They only add texts to check.

A second, tag-stripping read is added only when it holds words the parser's read does not (a parser/
browser difference such as a malformed comment): it can only add text to check, never hide any.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

from app.site_builder.bundle.css_rules import _Token, _tokens
from app.site_builder.bundle.html_rules import _VOID, strip_comments

_INLINE = frozenset(
    "a abbr acronym b bdi bdo big cite code data del dfn em font i ins kbd label mark nobr output q "
    "rp rt ruby s samp slot small span strike strong sub sup time tt u var wbr".split()
)
_SKIP_TEXT = frozenset({"script", "style"})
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
_NO_TEXT = re.compile(r"<(script|style)\b.*?(?:</\1\s*>|$)", re.IGNORECASE | re.DOTALL)
_HIDING = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?![\d.]*[1-9])"
    r"|font-size\s*:\s*0(?![\d.]*[1-9])|color\s*:\s*transparent|(?:left|top|text-indent)\s*:\s*-\d{3,}",
    re.IGNORECASE,
)
_FRAGMENT = 12
_SPACE = re.compile(r"\s+")


_RUN = re.compile(r"[\W_]{4,}")


def _clean(text: str) -> str:
    """Whitespace collapsed, and any run of four or more non-letter characters (punctuation, underscores,
    spaces, in any mix) made one space: padding ("Official .,.,.,. GTBank") cannot push two words of
    a name far enough apart to land in different pieces. Single separators stay, so "F.I.R.S" and
    leet symbols ("p@ypa1") read as before."""
    return _SPACE.sub(" ", _RUN.sub(" ", text)).strip()


def css_texts(css: str) -> list[str]:
    """Every string in a stylesheet (`content`, `quotes`, `list-style-type`, counter symbols ...: any
    of them can draw text), as the stylesheet tokenizer of the scan reads them (comments gone, escapes
    decoded, unterminated strings, unquoted and bad `url()`s). Strings of one declaration also come
    joined, as a browser draws `content: "Official" " GTBank"`. `url("...")` strings are not text.
    """
    out: dict[str, None] = {}
    group: list[str] = []

    def close() -> None:
        if len(group) > 1:
            joined = _clean("".join(group))
            if joined:
                out[joined] = None
        group.clear()

    previous: _Token | None = None
    for token in _tokens(css):
        if token.kind == "string" and not (
            previous is not None and previous.kind == "func" and previous.value == "url"
        ):
            text = _clean(token.value)
            if text:
                out[text] = None
            group.append(token.value)
        elif token.kind == "punct" and token.value in ";{}":
            close()
        previous = token
    close()
    return list(out)


def _token_text(token: _Token) -> str:
    return {
        "string": f'"{token.value}"',
        "func": f"{token.value}(",
        "url": f"url({token.value})",
        "at": f"@{token.value}",
    }.get(token.kind, token.value)


def hidden_selectors(css: str) -> tuple[frozenset[str], frozenset[str]]:
    """(classes, ids) that a rule of the stylesheet hides or makes unreadable (`display:none`,
    `font-size:0`, `opacity:0`, transparent colour, pushed off screen). Every class and id in the
    selector counts, a wider net than the browser's: it is only used for an extra read. One pass over
    the same tokens the scan reads."""
    classes: set[str] = set()  # lower case: the tokenizer lowers names, and a wider net is fine
    ids: set[str] = set()
    selector_classes: list[str] = []
    selector_ids: list[str] = []
    blocks: list[tuple[list[str], list[str], list[str]]] = []  # (classes, ids, body text)
    previous: _Token | None = None
    for token in _tokens(css):
        if token.kind == "punct" and token.value == "{":
            blocks.append((selector_classes, selector_ids, []))
            selector_classes, selector_ids = [], []
        elif token.kind == "punct" and token.value == "}":
            if blocks:
                found_classes, found_ids, body = blocks.pop()
                if _HIDING.search("".join(body)):
                    classes.update(found_classes)
                    ids.update(found_ids)
            selector_classes, selector_ids = [], []
        else:
            if token.kind == "punct" and token.value == ";":
                selector_classes, selector_ids = [], []
            elif token.kind == "ident" and previous is not None and previous.kind == "punct":
                if previous.value == ".":
                    selector_classes.append(token.value)
                elif previous.value == "#":
                    selector_ids.append(token.value)
            if blocks:
                blocks[-1][2].append(_token_text(token))
        previous = token
    return frozenset(classes), frozenset(ids)


class _Reader(HTMLParser):
    def __init__(
        self,
        *,
        drop_hidden: bool = False,
        hidden: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset()),
    ) -> None:
        super().__init__(convert_charrefs=True)
        self._hidden_classes, self._hidden_ids = hidden
        self.blocks: list[str] = []
        self._buf: list[str] = []
        self._skip = 0
        self._drop_hidden = drop_hidden
        self._hidden = 0
        self._open: list[tuple[str, bool]] = []

    def _flush(self) -> None:
        text = _clean("".join(self._buf))
        self._buf = []
        if text:
            self.blocks.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._begin(tag, attrs, push=True)

    def _begin(self, tag: str, attrs: list[tuple[str, str | None]], *, push: bool) -> None:
        if tag not in _INLINE:
            self._flush()
        if tag in _SKIP_TEXT:
            self._skip += 1
        hidden = self._drop_hidden and self._is_hidden(attrs)
        if self._hidden == 0 and not hidden:
            self._attribute_texts(tag, attrs)
        if push and tag not in _VOID:
            self._open.append((tag, hidden))
            self._hidden += hidden

    def _is_hidden(self, attrs: list[tuple[str, str | None]]) -> bool:
        for name, value in attrs:
            if name == "hidden" or (name == "style" and value and _HIDING.search(value)):
                return True
            if (
                name == "class"
                and value
                and self._hidden_classes.intersection(value.lower().split())
            ):
                return True
            if name == "id" and value and value.strip().lower() in self._hidden_ids:
                return True
        return False

    def _attribute_texts(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        names = _ATTRS + (tuple(PART_TEXT_ATTRS) if tag.startswith("luran-") else ())
        for name, value in attrs:
            if not value or not value.strip():
                continue
            if name == "style":
                self.blocks.extend(css_texts(value))
            elif name in names or name.startswith("data-"):
                text = re.sub(r"[|,:]", " ", value) if name == "fields" else value
                cleaned = _clean(text)
                if cleaned:
                    self.blocks.append(cleaned)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._begin(tag, attrs, push=False)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TEXT and self._skip:
            self._skip -= 1
        if any(name == tag for name, _ in self._open):
            while self._open:
                name, hidden = self._open.pop()
                self._hidden -= hidden
                if name == tag:
                    break
        if tag not in _INLINE:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._skip and not self._hidden:
            self._buf.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def _joined(blocks: list[str]) -> list[str]:
    """Short single-word blocks run together with what follows ("GT", "Bank", "Login"): once without
    spaces and once with, for every run of up to four blocks that starts on a fragment."""
    out: list[str] = []
    for i, block in enumerate(blocks):
        if " " in block or len(block) > _FRAGMENT:
            continue
        for size in (2, 3, 4):
            run = blocks[i : i + size]
            if len(run) < size:
                break
            out.append("".join(run))
            out.append(" ".join(run))
    return out


def _blocks_of(markup: str, *, drop_hidden: bool, hidden) -> list[str]:
    reader = _Reader(drop_hidden=drop_hidden, hidden=hidden)
    reader.feed(markup)
    reader.close()
    return reader.blocks


def visible_texts(
    markup: str, hidden: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset())
) -> list[str]:
    """The distinct text blocks of a section, in order (attribute texts included). `hidden` is
    `hidden_selectors(stylesheet)`: classes and ids the stylesheet hides."""
    everything = _blocks_of(markup, drop_hidden=False, hidden=hidden)
    visible = _blocks_of(markup, drop_hidden=True, hidden=hidden)
    seen: set[str] = set()
    out: list[str] = []
    for block in [*everything, *visible, *_joined(everything), *_joined(visible)]:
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
