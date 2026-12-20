"""Scan a stylesheet (or a `style=""` attribute) for what a visitor's browser would fetch or run.

A small tokenizer in the spirit of CSS Syntax Level 3: it understands comments, strings (with
escapes and escaped quotes), `url(...)` tokens, functions and at-rules, and decodes escapes before
any name is compared, so `@\\69mport` and `u\\72l(` are read as what the browser reads. Rules:

* `css-import`: any `@import`.
* `css-url-external`: a `url()` (or a string inside `image-set()`/`src()`/`image()`) that is not
  same-origin, `https://res.cloudinary.com` or a Google Fonts host.
* `data-url`: `data:` other than `data:image/*` under 20KB, plus `blob:` and `filesystem:`.
* `javascript-url`, `unsafe-url-scheme`: script schemes, and any scheme not on the link list.
* `css-legacy-script`: `expression()`, `-moz-binding`, `behavior` (old script hooks).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.site_builder.bundle.urls import (
    FONT_HOSTS,
    IMAGE_HOSTS,
    OPAQUE_SCHEMES,
    SCRIPT_SCHEMES,
    is_image_data_url,
    parse_url,
)

_URL_STRING_FUNCTIONS = frozenset(
    {"url", "src", "image", "image-set", "-webkit-image-set", "cross-fade", "-webkit-cross-fade"}
)
_LEGACY = frozenset({"expression", "-moz-binding", "behavior"})
_HEX = set("0123456789abcdefABCDEF")
_WS = " \t\n\r\f"


@dataclass
class _Token:
    kind: str  # string | url | func | ident | at | punct
    value: str


def _ident_start(ch: str) -> bool:
    return ch.isalpha() or ch in "_-\\" or ord(ch) > 0x7F


def _ident_part(ch: str) -> bool:
    return ch.isalnum() or ch in "_-\\" or ord(ch) > 0x7F


def _escape(css: str, i: int) -> tuple[str, int]:
    """Decode the escape whose backslash is at css[i]; returns (text, next index)."""
    j = i + 1
    if j >= len(css):
        return "\ufffd", j
    if css[j] in "\n\r\f":
        return "", j + 1  # a line continuation
    if css[j] in _HEX:
        k = j
        while k < len(css) and k - j < 6 and css[k] in _HEX:
            k += 1
        code = int(css[j:k], 16)
        if k < len(css) and css[k] in _WS:
            k += 2 if css[k : k + 2] == "\r\n" else 1
        if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            return "\ufffd", k
        return chr(code), k
    return css[j], j + 1


def _read_ident(css: str, i: int) -> tuple[str, int]:
    out: list[str] = []
    while i < len(css) and _ident_part(css[i]):
        if css[i] == "\\":
            text, i = _escape(css, i)
            out.append(text)
        else:
            out.append(css[i])
            i += 1
    return "".join(out), i


def _read_string(css: str, i: int) -> tuple[str, int]:
    quote = css[i]
    i += 1
    out: list[str] = []
    while i < len(css):
        ch = css[i]
        if ch == quote:
            return "".join(out), i + 1
        if ch in "\n\r\f":  # a bad string ends at the newline
            return "".join(out), i
        if ch == "\\":
            text, i = _escape(css, i)
            out.append(text)
        else:
            out.append(ch)
            i += 1
    return "".join(out), i


def _read_unquoted_url(css: str, i: int) -> tuple[str, int]:
    out: list[str] = []
    while i < len(css):
        ch = css[i]
        if ch == ")":
            return "".join(out), i + 1
        if ch == "\\":
            text, i = _escape(css, i)
            out.append(text)
        else:
            out.append(ch)
            i += 1
    return "".join(out), i


def _tokens(css: str):
    i, n = 0, len(css)
    while i < n:
        ch = css[i]
        if css.startswith("/*", i):
            end = css.find("*/", i + 2)
            i = n if end < 0 else end + 2
        elif ch in _WS:
            i += 1
        elif ch in "\"'":
            value, i = _read_string(css, i)
            yield _Token("string", value)
        elif ch == "@" and i + 1 < n and _ident_start(css[i + 1]):
            name, i = _read_ident(css, i + 1)
            yield _Token("at", name.lower())
        elif _ident_start(ch):
            name, i = _read_ident(css, i)
            if i < n and css[i] == "(":
                i += 1
                if name.lower() == "url":
                    k = i
                    while k < n and css[k] in _WS:
                        k += 1
                    if k < n and css[k] in "\"'":
                        yield _Token("func", "url")
                        continue
                    value, i = _read_unquoted_url(css, k)
                    yield _Token("url", value.strip(_WS))
                    continue
                yield _Token("func", name.lower())
            else:
                yield _Token("ident", name.lower())
        else:
            yield _Token("punct", ch)
            i += 1


def _judge_url(raw: str) -> tuple[str, str] | None:
    info = parse_url(raw)
    shown = raw.strip()[:80]
    if info.kind == "relative":
        return None
    if info.kind == "absolute":
        if info.scheme == "https" and info.host in (IMAGE_HOSTS | FONT_HOSTS):
            return None
        return "css-url-external", f"stylesheet loads {shown!r} from outside the allowed hosts"
    if info.kind == "protocol_relative":
        return "css-url-external", f"stylesheet loads {shown!r} from outside the allowed hosts"
    if info.scheme in SCRIPT_SCHEMES:
        return "javascript-url", f"stylesheet uses a {info.scheme}: URL"
    if info.scheme in OPAQUE_SCHEMES:
        if is_image_data_url(info):
            return None
        return "data-url", f"stylesheet uses a {info.scheme}: URL that is not a small image"
    return "unsafe-url-scheme", f"stylesheet uses a {info.scheme}: URL"


BIDI_CONTROLS = re.compile("[\u202a-\u202e\u2066-\u2069]")
_MASKING = frozenset({"-webkit-text-security", "text-security"})


def scan_css(css: str) -> list[tuple[str, str]]:
    """(rule, message) pairs for one stylesheet or declaration list; empty when clean."""
    found: list[tuple[str, str]] = []
    stack: list[str] = []
    for token in _tokens(css):
        if token.kind in ("string", "ident") and BIDI_CONTROLS.search(token.value):
            found.append(
                (
                    "bidi-override",
                    "a bidirectional control character reorders text on screen and is not allowed",
                )
            )
        if token.kind == "at" and token.value == "import":
            found.append(
                ("css-import", "@import is not allowed; write the rules into the stylesheet")
            )
        elif token.kind == "url":
            hit = _judge_url(token.value)
            if hit:
                found.append(hit)
        elif token.kind == "string":
            top = stack[-1] if stack else ""
            if top in _URL_STRING_FUNCTIONS:
                hit = _judge_url(token.value)
                if hit:
                    found.append(hit)
        elif token.kind == "ident" and token.value.lower() in _MASKING:
            found.append(
                (
                    "password-input",
                    "'-webkit-text-security' draws password dots on an ordinary field and is not allowed",
                )
            )
        elif token.kind == "ident" and token.value.lower() in ("bidi-override", "isolate-override"):
            found.append(
                (
                    "bidi-override",
                    "'unicode-bidi: bidi-override' draws text reversed, so it cannot be read as written",
                )
            )
        elif token.kind in ("ident", "func") and token.value in _LEGACY:
            found.append(("css-legacy-script", f"'{token.value}' is not allowed in a stylesheet"))
        if token.kind == "func":
            stack.append(token.value)
            continue
        if token.kind == "punct":
            if token.value == "(":
                stack.append("")
            elif token.value == ")" and stack:
                stack.pop()
    return _dedupe(found)


def _dedupe(found: list[tuple[str, str]]) -> list[tuple[str, str]]:
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for item in found:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out
