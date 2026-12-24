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

Three more reads close the gaps between what the matcher reads and what a visitor sees: text a
stylesheet makes invisible without a rule the first read knows (opacity near 0, a 1px font, a zero
clip, a zero-width box that clips) or an annotation (`<rt>`, `<rp>`) is left out of the visible read;
a read with inline fragments of three characters or fewer dropped ("GT<span>zq</span>Bank", where a
rule nobody listed hides the span); and the text a stylesheet draws before and after an element
(`::before`/`::after` `content`, `var()` resolved) is joined with the element's own. The strings a
script writes (each, and all of them in order) are read too (`js_texts`).

A second, tag-stripping read is added only when it holds words the parser's read does not (a parser/
browser difference such as a malformed comment): it can only add text to check, never hide any.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

from app.site_builder.bundle.css_rules import _Token, _tokens
from app.site_builder.bundle.html_rules import _VOID, strip_comments
from app.site_builder.bundle.js_rules import _parse, _text, _unescape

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
PART_STRUCTURAL_ATTRS = frozenset({"layout", "limit", "cta", "zoom", "cart", "breakpoint"})
_WORD = re.compile(r"\w+", re.UNICODE)
_TAG = re.compile(r"<[^>]*>")
_NO_TEXT = re.compile(r"<(script|style)\b.*?(?:</\1\s*>|$)", re.IGNORECASE | re.DOTALL)
_HIDING = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden"
    r"|opacity\s*:\s*(?:0(?:\.[01]\d*)?|\.[01]\d*)(?![\d.])"
    r"|font-size\s*:\s*(?:0(?:\.\d+)?|\.\d+|1)\s*(?:px|pt|em|rem|%|vw|vh|ex|ch)?(?![\d.a-z%])"
    r"|clip\s*:\s*rect\(\s*0(?:px)?[\s,]*0(?:px)?[\s,]*0(?:px)?[\s,]*0(?:px)?\s*\)"
    r"|clip-path\s*:|transform\s*:[^;}]*scale[xy]?\(\s*(?:0(?:\.0\d*)?|\.0\d*)\s*"
    r"(?:,\s*(?:0(?:\.0\d*)?|\.0\d*)\s*)?\)"
    r"|color\s*:\s*transparent|(?:left|top|text-indent)\s*:\s*-\d{3,}",
    re.IGNORECASE,
)
_ZERO_BOX = re.compile(r"(?:max-)?(?:width|height)\s*:\s*0(?:px|em|rem|%)?(?![\d.])", re.IGNORECASE)
_CLIPPING = re.compile(r"overflow(?:-[xy])?\s*:\s*(?:hidden|clip)", re.IGNORECASE)
_ANNOTATIONS = frozenset(
    {"rt", "rp"}
)  # ruby annotations: small text beside the word, not part of it


def _hides(declarations: str) -> bool:
    """Do these declarations make an element's text unreadable? (A zero-size box only counts when it
    also clips what overflows it.)"""
    return bool(
        _HIDING.search(declarations)
        or (_ZERO_BOX.search(declarations) and _CLIPPING.search(declarations))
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


_DRAWN_CAP = 300  # characters kept beside the element: only text next to it can join with it
_VAR_DEPTH = 6
_VAR_STEPS = 20_000  # tokens read, in all, to work out every `content` of one stylesheet
_VAR_CHARS = 400_000  # characters produced, in all
_EXTRA_BLOCKS = 3000  # candidate readings added for one section


class TooComplexToRead(Exception):
    """The stylesheet or the section needs more reading than the budget allows. The gate does not
    skip what it could not read: the caller refuses the page (`brands.TOO_COMPLEX`)."""


class _Budget:
    """One allowance shared by every `content` and `var()` of a stylesheet, so a chain of custom
    properties that expands into itself cannot run for long, however it is built (empty values cost
    steps too). When it is spent, `TooComplexToRead` is raised: the page is refused, never skipped.
    """

    def __init__(self) -> None:
        self.steps = _VAR_STEPS
        self.chars = _VAR_CHARS

    def spend(self, steps: int = 1, chars: int = 0) -> None:
        self.steps -= steps
        self.chars -= chars
        if self.steps <= 0 or self.chars <= 0:
            raise TooComplexToRead


def _content_text(
    tokens: list[_Token], custom: dict[str, list[_Token]], budget: _Budget, depth: int = 0
) -> str:
    """The text of a `content:` value (or of a custom property's value): its strings in order, each
    `var(--x)` resolved through the custom properties (or its fallback), to a bounded depth and within
    the shared budget."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        budget.spend()
        if token.kind == "string":
            out.append(token.value)
            budget.spend(0, len(token.value))
        elif token.kind == "func" and token.value == "var":
            name = tokens[i + 1].value if i + 1 < len(tokens) else ""
            depth_in, j = 1, i + 1
            fallback: list[_Token] = []
            while j < len(tokens) and depth_in:
                inner = tokens[j]
                if inner.kind == "punct" and inner.value == ")":
                    depth_in -= 1
                elif inner.kind == "func":
                    depth_in += 1
                elif depth_in == 1 and inner.kind == "string":
                    fallback.append(inner)
                j += 1
            if depth >= _VAR_DEPTH:
                raise TooComplexToRead
            budget.spend(5)
            out.append(_content_text(custom.get(name, fallback), custom, budget, depth + 1))
            i = j
            continue
        i += 1
    return "".join(out)


def pseudo_texts(css: str) -> dict[str, list[tuple[str, str]]]:
    """{`.class` | `#id` | `tag` | `*`: (text drawn before, text drawn after)} for `::before` and
    `::after` rules with a `content` of strings (and `var()`s). The last simple selector before the
    pseudo-element names the element, skipping pseudo-classes (`.a:hover::before`); a selector that
    cannot be read that way (`*`, `[x]`, none) is `*`, which joins every element. Rules inside
    at-rules count. Only the text next to the element is kept (`_DRAWN_CAP`). A wider match than a
    browser's is fine: it only adds a text to check."""
    tokens = list(_tokens(css))
    custom: dict[str, list[_Token]] = {}
    for i, token in enumerate(tokens):
        if token.kind == "ident" and token.value.startswith("--"):
            if i + 1 < len(tokens) and tokens[i + 1].value == ":":
                j = i + 2
                value: list[_Token] = []
                while j < len(tokens) and tokens[j].value not in (";", "}"):
                    value.append(tokens[j])
                    j += 1
                custom[token.value] = value
    out: dict[str, list[tuple[str, str]]] = {}
    budget = _Budget()
    selector: list[_Token] = []
    stack: list[tuple[list[_Token], list[_Token]]] = []  # (selector, body) of each open block
    for token in tokens:
        if token.kind == "punct" and token.value == "{":
            stack.append((selector, []))
            selector = []
            continue
        if token.kind == "punct" and token.value == "}":
            if stack:
                head, body = stack.pop()
                _record_pseudo(head, body, custom, out, budget)
            selector = []
            continue
        if stack:
            stack[-1][1].append(token)
        if token.kind == "punct" and token.value == ";":
            selector = []
        else:
            selector.append(token)
    for head, body in stack:  # blocks left open at the end of the stylesheet
        _record_pseudo(head, body, custom, out, budget)
    return out


def _record_pseudo(
    selector: list[_Token],
    body: list[_Token],
    custom: dict[str, list[_Token]],
    out: dict[str, list[tuple[str, str]]],
    budget: _Budget,
) -> None:
    content: list[_Token] | None = None
    for i, token in enumerate(body):
        if token.kind == "ident" and token.value == "content":
            if i + 1 < len(body) and body[i + 1].value == ":":
                j = i + 2
                content = []
                while j < len(body) and body[j].value != ";":
                    content.append(body[j])
                    j += 1
    if content is None:
        return
    text = _content_text(content, custom, budget)
    if not text:
        return
    group: list[_Token] = []
    for token in [*selector, _Token("punct", ",")]:
        if token.kind == "punct" and token.value == ",":
            _pseudo_target(group, text, out)
            group = []
        else:
            group.append(token)


def _pseudo_target(group: list[_Token], text: str, out: dict[str, list[tuple[str, str]]]) -> None:
    for i, token in enumerate(group):
        if (
            token.kind == "ident"
            and token.value in ("before", "after")
            and i
            and group[i - 1].value == ":"
        ):
            head = group[: i - 1]
            if head and head[-1].value == ":":
                head = head[:-1]
            head = _without_pseudo_classes(head)
            key = "*"
            if head and head[-1].kind == "ident":
                name = head[-1].value.lower()
                prefix = head[-2].value if len(head) > 1 and head[-2].value in (".", "#") else ""
                key = f"{prefix}{name}"
            # one pair per rule, each capped on its own: the end of a `::before` text and the start of an
            # `::after` text are the parts that sit next to the element
            if token.value == "before":
                pair = (text[-_DRAWN_CAP:], "")
            else:
                pair = ("", text[:_DRAWN_CAP])
            candidates = out.setdefault(key, [])
            if pair not in candidates:
                candidates.append(pair)
            return


def _without_pseudo_classes(head: list[_Token]) -> list[_Token]:
    """`.a:hover` -> `.a`, `.a:not(.z)` -> `.a`: the element a pseudo-element hangs on is named
    before the pseudo-classes."""
    while True:
        if head and head[-1].value == ")":
            depth, k = 0, len(head) - 1
            while k >= 0:
                if head[k].value == ")":
                    depth += 1
                elif head[k].kind == "func":
                    depth -= 1
                if depth == 0:
                    break
                k -= 1
            if k >= 1 and head[k].kind == "func" and head[k - 1].value == ":":
                head = head[: k - 1]
                continue
            return head
        if len(head) >= 2 and head[-1].kind == "ident" and head[-2].value == ":":
            head = head[:-2]
            continue
        return head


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
                if _hides("".join(body)):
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


_MAX_WATCHES = (
    64  # elements with drawn text open at once; deeper ones are not tried one rule at a time
)
_WATCH_CHARS = 2000


class _Watch:
    """The first characters of an element's own text, for the one-rule-at-a-time reading."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.size = 0

    def add(self, data: str) -> None:
        if self.size < _WATCH_CHARS:
            self.parts.append(data[: _WATCH_CHARS - self.size])
            self.size += len(self.parts[-1])

    def text(self) -> str:
        return "".join(self.parts)


class _Reader(HTMLParser):
    def __init__(
        self,
        *,
        drop_hidden: bool = False,
        hidden: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset()),
        drop_short: int = 0,
        pseudo: dict[str, list[tuple[str, str]]] | None = None,
    ) -> None:
        super().__init__(convert_charrefs=True)
        self._watching: list[_Watch] = []
        self._extras = _EXTRA_BLOCKS
        self._drop_short = drop_short
        self._pseudo = pseudo or {}
        self._marks: list[tuple[str, int]] = []
        self._hidden_classes, self._hidden_ids = hidden
        self.blocks: list[str] = []
        self._buf: list[str] = []
        self._skip = 0
        self._drop_hidden = drop_hidden
        self._hidden = 0
        # (tag, hidden, text drawn after it, the stylesheet's rules for it, its own text so far)
        self._open: list[tuple[str, bool, str, list[tuple[str, str]], list[str] | None]] = []

    def _flush(self) -> None:
        text = _clean("".join(self._buf))
        self._buf = []
        self._marks = []
        if text:
            self.blocks.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._begin(tag, attrs, push=True)

    def _begin(self, tag: str, attrs: list[tuple[str, str | None]], *, push: bool) -> None:
        if tag not in _INLINE:
            self._flush()
        if tag in _SKIP_TEXT:
            self._skip += 1
        hidden = self._drop_hidden and self._is_hidden(tag, attrs)
        shown = self._hidden == 0 and not hidden
        if shown:
            self._attribute_texts(tag, attrs)
        before, after, rules = self._drawn(tag, attrs) if shown else ("", "", [])
        if before:
            self._buf.append(before)
        if self._drop_short and push and tag in _INLINE and tag not in _VOID:
            self._marks.append((tag, len(self._buf)))
        if push and tag not in _VOID:
            watch = _Watch() if rules else None
            if watch is not None:
                if len(self._watching) >= _MAX_WATCHES:
                    raise TooComplexToRead
                self._watching.append(watch)
            self._open.append((tag, hidden, after, rules, watch))
            self._hidden += hidden
        elif after:
            self._buf.append(after)

    def _drawn(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> tuple[str, str, list[tuple[str, str]]]:
        """The text the stylesheet draws before and after this element (`::before`, `::after`), all
        rules together, and the rules one by one (each is also tried alone: see `_alone`)."""
        if not self._pseudo:
            return "", "", []
        keys = ["*", tag]
        for name, value in attrs:
            if name == "class" and value:
                keys += [f".{c}" for c in value.lower().split()]
            elif name == "id" and value:
                keys.append(f"#{value.strip().lower()}")
        pairs = [pair for k in keys for pair in self._pseudo.get(k, [])]
        return "".join(p[0] for p in pairs), "".join(p[1] for p in pairs), pairs

    def _alone(self, own: str, rules: list[tuple[str, str]]) -> None:
        """Each rule's drawn text with the element's own text, one at a time: rules for the same
        element that pile up cannot push the one that matters away from it."""
        text = _clean(own)
        for before, after in rules:
            for candidate in (before + text, text + after, before + text + after):
                self._extras -= 1
                if self._extras < 0:
                    raise TooComplexToRead
                cleaned = _clean(candidate)
                if cleaned:
                    self.blocks.append(cleaned)

    def _is_hidden(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        if tag in _ANNOTATIONS:
            return True
        for name, value in attrs:
            if name == "hidden" or (name == "style" and value and _hides(value)):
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
        if any(entry[0] == tag for entry in self._open):
            while self._open:
                name, hidden, after, rules, watch = self._open.pop()
                self._hidden -= hidden
                if watch is not None:
                    self._watching.pop()  # closed innermost first, like the elements
                    if not self._hidden:
                        self._alone(watch.text(), rules)
                if after and not self._hidden:
                    self._buf.append(after)
                if name == tag:
                    break
        if self._drop_short and tag in _INLINE:
            self._drop_short_fragment(tag)
        if tag not in _INLINE:
            self._flush()

    def _drop_short_fragment(self, tag: str) -> None:
        """An inline element that held three characters or fewer is taken out of this read."""
        for index in range(len(self._marks) - 1, -1, -1):
            if self._marks[index][0] == tag:
                start = self._marks[index][1]
                del self._marks[index:]
                text = "".join(self._buf[start:]).strip()
                if 0 < len(text) <= self._drop_short:
                    del self._buf[start:]
                return

    def handle_data(self, data: str) -> None:
        if not self._skip and not self._hidden:
            self._buf.append(data)
            for watch in self._watching:
                watch.add(data)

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


def _blocks_of(
    markup: str, *, drop_hidden: bool, hidden, drop_short: int = 0, pseudo=None
) -> list[str]:
    reader = _Reader(drop_hidden=drop_hidden, hidden=hidden, drop_short=drop_short, pseudo=pseudo)
    reader.feed(markup)
    reader.close()
    return reader.blocks


def visible_texts(
    markup: str,
    hidden: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset()),
    pseudo: dict[str, list[tuple[str, str]]] | None = None,
) -> list[str]:
    """The distinct text blocks of a section, in order (attribute texts included). `hidden` is
    `hidden_selectors(stylesheet)`: classes and ids the stylesheet hides; `pseudo` is
    `pseudo_texts(stylesheet)`: the text it draws before and after elements."""
    everything = _blocks_of(markup, drop_hidden=False, hidden=hidden, pseudo=pseudo)
    visible = _blocks_of(markup, drop_hidden=True, hidden=hidden, pseudo=pseudo)
    short = _blocks_of(markup, drop_hidden=True, hidden=hidden, drop_short=3, pseudo=pseudo)
    bare = _blocks_of(markup, drop_hidden=True, hidden=hidden, drop_short=10**9, pseudo=pseudo)
    seen: set[str] = set()
    out: list[str] = []
    for block in [
        *everything,
        *visible,
        *short,
        *bare,
        *_joined(everything),
        *_joined(visible),
        *_joined(short),
    ]:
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


def js_texts(js: str) -> list[str]:
    """Every string a script holds, as the words it can write onto the page: each string on its own
    (a template without its `${}` slots, and again with the strings inside the slots put in place),
    then all of them joined in source order, as `'Official GT' + 'Bank'` is read. Escapes decoded. A
    script the parser cannot read is not read here: the scan has refused it."""
    if not isinstance(js, str) or not js.strip():
        return []
    try:
        tree = _parse(js, None)
    except Exception:  # noqa: BLE001 - a parse over its budget; the scan refuses that script anyway
        return []
    singles: list[str] = []
    ordered: list[str] = []
    frames: list[tuple[list[str], list[str]]] = []  # (own text, text with nested strings in place)
    stack: list[tuple[object, bool]] = [(tree.root_node, False)]
    while stack:
        node, closing = stack.pop()
        if closing:
            own, inplace = frames.pop()
            singles.append("".join(own))
            if len(inplace) != len(own):
                singles.append("".join(inplace))
            if frames:
                frames[-1][1].extend(inplace)
            else:
                ordered.extend(inplace)
            continue
        kind = node.type  # type: ignore[attr-defined]
        if kind in ("string", "template_string"):
            frames.append(([], []))
            stack.append((node, True))
        elif kind in ("string_fragment", "escape_sequence") and frames:
            piece = _text(node)  # type: ignore[arg-type]
            if kind == "escape_sequence":
                try:
                    piece = _unescape(piece)
                except (ValueError, OverflowError):
                    pass
            frames[-1][0].append(piece)
            frames[-1][1].append(piece)
            continue
        stack.extend((child, False) for child in reversed(node.children))  # type: ignore[attr-defined]
    out: dict[str, None] = {}
    for piece in singles:
        cleaned = _clean(piece)
        if cleaned:
            out[cleaned] = None
    joined = _clean("".join(ordered))
    if joined:
        out[joined] = None
    return list(out)
