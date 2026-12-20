"""Scan the bundle's one script for constructs a customer site must not use.

This is a lexical gate, not a sandbox: it cannot prove arbitrary JavaScript harmless. The real
enforcement at serve time is the renderer's CSP (`script-src 'self'` without `unsafe-eval`,
`connect-src 'self'`, `form-action 'self'`), which stops `eval`, `new Function`, string timers and
any request to another host whatever the scan missed. The scan's job is to refuse the obvious and
the obfuscated-but-simple cases early, with a message the model can act on in its one repair turn.

Comments are blanked first (by a small lexer that knows strings, template literals and regex
literals) so a sentence in a comment never trips a rule; everything else is searched as written.
Identifiers that may only appear in one safe form (`fetch`, `import`, `localStorage`,
`sessionStorage`) are checked by counting: every occurrence must be an allowed call, so aliasing
(`const f = fetch`) fails too.

Rules (all `js-forbidden` unless noted): `eval`, `new Function`/`Function(`, `.constructor(`,
`document.cookie` and `document[...]`/`window[...]` computed access, `document.write`, `WebSocket`,
`XMLHttpRequest`, `EventSource`, `sendBeacon`, `WebAssembly`, `importScripts`, string timers,
`createElement` of script/iframe/object/embed/base/link, `fetch(`/`import(` to anything but a
literal `/_luran/` path, storage keys other than `luran-cart`, and navigation to an absolute URL.
`crypto-miner` is a signature list over the script, the stylesheet and the markup.
"""

from __future__ import annotations

import re

_KEYWORDS_BEFORE_REGEX = frozenset(
    {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case"}
    | {"do", "else", "yield", "await"}
)
_MAX_NESTING = 40


def _word_end(js: str, i: int) -> int:
    while i < len(js) and (js[i].isalnum() or js[i] in "_$" or ord(js[i]) > 0x7F):
        i += 1
    return i


def _skip_string(js: str, i: int) -> int:
    quote = js[i]
    i += 1
    while i < len(js) and js[i] != quote and js[i] != "\n":
        i += 2 if js[i] == "\\" else 1
    return min(i + 1, len(js))


def _skip_regex(js: str, i: int) -> int | None:
    """End index (after flags) of the regex literal starting at js[i], or None if it is not one."""
    j, in_class = i + 1, False
    while j < len(js):
        ch = js[j]
        if ch == "\n":
            return None
        if ch == "\\":
            j += 2
            continue
        if ch == "[":
            in_class = True
        elif ch == "]":
            in_class = False
        elif ch == "/" and not in_class:
            return _word_end(js, j + 1)
        j += 1
    return None


def _scan_template(js: str, i: int, out: list[str], depth: int) -> int:
    i += 1  # past the opening backtick
    while i < len(js):
        ch = js[i]
        if ch == "\\":
            i += 2
        elif ch == "`":
            return i + 1
        elif ch == "$" and js.startswith("${", i) and depth < _MAX_NESTING:
            i = _scan_code(js, i + 2, out, depth + 1, nested=True)
        else:
            i += 1
    return len(js)


def _scan_code(js: str, i: int, out: list[str], depth: int, nested: bool = False) -> int:
    prev = "start"  # start | op | kw | ident | close: decides whether `/` begins a regex
    braces = 0
    n = len(js)
    while i < n:
        ch = js[i]
        if ch.isspace():
            i += 1
        elif js.startswith("//", i):
            end = js.find("\n", i)
            end = n if end < 0 else end
            out[i:end] = " " * (end - i)
            i = end
        elif js.startswith("/*", i):
            end = js.find("*/", i + 2)
            end = n if end < 0 else end + 2
            for k in range(i, end):
                if out[k] != "\n":
                    out[k] = " "
            i = end
        elif ch in "'\"":
            i, prev = _skip_string(js, i), "close"
        elif ch == "`":
            i, prev = _scan_template(js, i, out, depth), "close"
        elif ch == "/":
            end = _skip_regex(js, i) if prev in ("start", "op", "kw") else None
            if end is None:
                i, prev = i + 1, "op"
            else:
                i, prev = end, "close"
        elif ch.isalnum() or ch in "_$" or ord(ch) > 0x7F:
            end = _word_end(js, i)
            prev = "kw" if js[i:end] in _KEYWORDS_BEFORE_REGEX else "ident"
            i = end
        elif ch == "{":
            braces += 1
            i, prev = i + 1, "op"
        elif ch == "}":
            if nested and braces == 0:
                return i + 1
            braces = max(0, braces - 1)
            i, prev = i + 1, "op"
        else:
            i, prev = i + 1, ("close" if ch in ")]" else "op")
    return n


def blank_comments(js: str) -> str:
    """The script with every comment replaced by spaces (same length, newlines kept)."""
    out = list(js)
    _scan_code(js, 0, out, 0)
    return "".join(out)


# --- rules --------------------------------------------------------------------------------------

_SIMPLE: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern))
    for label, pattern in (
        ("eval", r"\beval\b"),
        ("new Function", r"\bnew\s+Function\b"),
        ("Function()", r"\bFunction\s*\("),
        (".constructor()", r"\.\s*constructor\s*\("),
        ("document.cookie", r"\bdocument\s*\.\s*cookie\b"),
        ("a .cookie property", r"\.\s*cookie\b"),
        ("computed access on document/window", r"\b(?:document|window|globalThis|self|top)\s*\["),
        ("document.write", r"\bdocument\s*\.\s*write(?:ln)?\b"),
        ("WebSocket", r"\bWebSocket\b"),
        ("XMLHttpRequest", r"\bXMLHttpRequest\b"),
        ("EventSource", r"\bEventSource\b"),
        ("sendBeacon", r"\bsendBeacon\b"),
        ("WebAssembly", r"\bWebAssembly\b"),
        ("importScripts", r"\bimportScripts\b"),
        ("a string passed to a timer", r"\bset(?:Timeout|Interval)\s*\(\s*[\"'`]"),
        (
            "createElement of a script-like element",
            r"createElement\s*\(\s*[\"'`]\s*(?:script|iframe|object|embed|base|link)\b",
        ),
        (
            "a quoted property name that bypasses a rule",
            r"\[\s*[\"'`]\s*(?:cookie|write|writeln|eval|Function|constructor|fetch|WebSocket"
            r"|XMLHttpRequest|localStorage|sessionStorage)\s*[\"'`]\s*\]",
        ),
        (
            "navigation to another site",
            r"\blocation(?:\s*\.\s*href)?\s*=(?!=)\s*[\"'`]\s*(?:https?:)?[/\\]{2}",
        ),
        (
            "navigation to another site",
            r"\blocation\s*\.\s*(?:assign|replace)\s*\(\s*[\"'`]\s*(?:https?:)?[/\\]{2}",
        ),
    )
)

# identifier, every-use pattern, allowed-use pattern, what to tell the model
_ONLY_IN_ONE_FORM: tuple[tuple[str, re.Pattern[str], re.Pattern[str], str], ...] = (
    (
        "fetch",
        re.compile(r"\bfetch\b"),
        re.compile(r"\bfetch\s*\(\s*([\"'`])/_luran/(?![^\"'`]*(?:\.\.|%2e))"),
        "fetch() may only call a literal path that starts with /_luran/",
    ),
    (
        "import",
        re.compile(r"\bimport\b"),
        re.compile(r"\bimport\s*\(\s*([\"'`])/_luran/(?![^\"'`]*(?:\.\.|%2e))"),
        "import() may only load a literal path that starts with /_luran/",
    ),
    (
        "storage",
        re.compile(r"\b(?:localStorage|sessionStorage)\b"),
        re.compile(
            r"\b(?:localStorage|sessionStorage)\s*\.\s*(?:getItem|setItem|removeItem)\s*\(\s*"
            r"([\"'`])luran-cart\1"
        ),
        "browser storage may only be used with the key 'luran-cart'",
    ),
)

_MINER_SIGNATURES = (
    "coinhive",
    "coin-hive",
    "cryptonight",
    "cryptoloot",
    "crypto-loot",
    "webminepool",
    "authedmine",
    "coinimp",
    "jsecoin",
    "deepminer",
    "monerominer",
    "xmrig",
    "stratum+tcp",
    "stratum+ssl",
    "minero.cc",
    "webmr.js",
    "miner.start(",
)


def scan_miner(text: str) -> list[tuple[str, str]]:
    """`crypto-miner` for any bundle text (script, stylesheet or markup): known signatures."""
    lowered = text.lower()
    hits = [sig for sig in _MINER_SIGNATURES if sig in lowered]
    return [("crypto-miner", f"contains the crypto-miner signature '{sig}'") for sig in hits]


def scan_js(js: str) -> list[tuple[str, str]]:
    """(rule, message) pairs for the bundle's script; empty when clean."""
    code = blank_comments(js)
    found: list[tuple[str, str]] = []
    for label, pattern in _SIMPLE:
        if pattern.search(code):
            found.append(("js-forbidden", f"{label} is not allowed"))
    for _name, every, allowed, message in _ONLY_IN_ONE_FORM:
        if len(every.findall(code)) > len(allowed.findall(code)):
            found.append(("js-forbidden", message))
    found.extend(scan_miner(js))
    seen: set[tuple[str, str]] = set()
    return [f for f in found if not (f in seen or seen.add(f))]
