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

Added after the Opus review: the lexer runs on a step budget (a script that costs more than the
budget is refused, rule `scan-budget`, so no input can make the scan slow); it reads the script in
four ways (a `/` after `)` or `}` is a division or a regex start: both readings are tried) and every
rule runs on every reading, so an ambiguity cannot hide code in a "comment"; navigation (`location`,
`open(`, `.href =`, `setAttribute('href'..)`, `.submit()`, `document.forms`) is allowed only to a
literal path or `#hash` on this site, and `/_luran/` paths must be complete literals.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import unquote

_KEYWORDS_BEFORE_REGEX = frozenset(
    {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case"}
    | {"do", "else", "yield", "await", "default", "export", "extends", "with"}
)
_MAX_NESTING = 40


class ScanBudgetExceeded(Exception):
    """The script costs more to read than the budget allows."""


class _Budget:
    __slots__ = ("left",)

    def __init__(self, steps: int) -> None:
        self.left = steps

    def spend(self, n: int = 1) -> None:
        self.left -= n
        if self.left < 0:
            raise ScanBudgetExceeded


def _budget_for(js: str) -> _Budget:
    return _Budget(12 * len(js) + 100_000)


def _word_end(js: str, i: int) -> int:
    while i < len(js) and (js[i].isalnum() or js[i] in "_$" or ord(js[i]) > 0x7F):
        i += 1
    return i


def _skip_string(js: str, i: int, budget: _Budget) -> int:
    quote = js[i]
    start = i
    i += 1
    while i < len(js) and js[i] != quote and js[i] != "\n":
        i += 2 if js[i] == "\\" else 1
    budget.spend(i - start + 1)
    return min(i + 1, len(js))


def _skip_regex(js: str, i: int, budget: _Budget) -> int | None:
    """End index (after flags) of the regex literal starting at js[i], or None if it is not one.
    Every character read is paid for from the budget: `/[/[/[...` costs a line per slash otherwise.
    """
    j, in_class = i + 1, False
    while j < len(js):
        budget.spend()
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


def _scan_template(js: str, i: int, out: list[str], depth: int, mode: _Mode) -> int:
    i += 1  # past the opening backtick
    seg = i
    while i < len(js):
        mode.budget.spend()
        ch = js[i]
        if ch == "\\":
            i += 2
        elif ch == "`":
            mode.spans.append((seg, i))
            return i + 1
        elif ch == "$" and js.startswith("${", i) and depth < _MAX_NESTING:
            mode.spans.append((seg, i))
            i = _scan_code(js, i + 2, out, depth + 1, mode, nested=True)
            seg = i
        else:
            i += 1
    mode.spans.append((seg, len(js)))
    return len(js)


class _Mode:
    """How the lexer reads the two ambiguous places. `/` after `)` is a division in `if (a) / b` and
    the start of a regex in `if (a) /re/.test(x)`; after `}` it is the same question. A browser decides
    by grammar the lexer does not have, so the script is read every way and each reading is scanned.
    """

    __slots__ = ("budget", "regex_after_brace", "regex_after_paren", "spans")

    def __init__(self, budget: _Budget, regex_after_paren: bool, regex_after_brace: bool) -> None:
        self.budget = budget
        self.regex_after_paren = regex_after_paren
        self.regex_after_brace = regex_after_brace
        self.spans: list[tuple[int, int]] = []  # strings, template text and regexes: not code


def _scan_code(
    js: str, i: int, out: list[str], depth: int, mode: _Mode, nested: bool = False
) -> int:
    prev = "start"  # start | op | kw | ident | close: decides whether `/` begins a regex
    braces = 0
    n = len(js)
    while i < n:
        mode.budget.spend()
        ch = js[i]
        if ch.isspace():
            i += 1
        elif js.startswith("//", i):
            end = js.find("\n", i)
            end = n if end < 0 else end
            mode.budget.spend(end - i)
            out[i:end] = " " * (end - i)
            i = end
        elif js.startswith("/*", i):
            end = js.find("*/", i + 2)
            end = n if end < 0 else end + 2
            mode.budget.spend(end - i)
            for k in range(i, end):
                if out[k] != "\n":
                    out[k] = " "
            i = end
        elif ch in "'\"":
            end = _skip_string(js, i, mode.budget)
            mode.spans.append((i, end))
            i, prev = end, "close"
        elif ch == "`":
            i, prev = _scan_template(js, i, out, depth, mode), "close"
        elif ch == "/":
            end = _skip_regex(js, i, mode.budget) if prev in ("start", "op", "kw") else None
            if end is None:
                i, prev = i + 1, "op"
            else:
                mode.spans.append((i, end))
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
            i, prev = i + 1, ("op" if mode.regex_after_brace else "close")
        elif ch == ")":
            i, prev = i + 1, ("op" if mode.regex_after_paren else "close")
        elif js.startswith(("++", "--"), i):
            i, prev = i + 2, "close"  # `i++ / 2` divides
        else:
            i, prev = i + 1, ("close" if ch == "]" else "op")
    return n


def _blank(
    js: str, budget: _Budget, regex_after_paren: bool, regex_after_brace: bool
) -> tuple[str, str]:
    """(the script with comments blanked, the same with strings, template text and regexes blanked too)."""
    out = list(js)
    mode = _Mode(budget, regex_after_paren, regex_after_brace)
    _scan_code(js, 0, out, 0, mode)
    code = "".join(out)
    masked = list(code)
    for start, end in mode.spans:
        for k in range(start, min(end, len(masked))):
            if masked[k] != "\n":
                masked[k] = " "
    return code, "".join(masked)


def blank_comments(js: str) -> str:
    """The script with every comment replaced by spaces (same length, newlines kept): the default
    reading. Raises `ScanBudgetExceeded` for a script that costs too much to read."""
    return _blank(js, _budget_for(js), False, True)[0]


def blanked_readings(js: str) -> list[tuple[str, str]]:
    """Every reading of the script's ambiguous slashes as (code, code without string text), without
    repeats."""
    budget = _budget_for(js)
    seen: list[tuple[str, str]] = []
    for paren in (False, True):
        for brace in (True, False):
            reading = _blank(js, budget, paren, brace)
            if reading not in seen:
                seen.append(reading)
    return seen


# --- rules --------------------------------------------------------------------------------------

# `=` and the compound forms (`+=`, `||=`, `??=`...) but not `==`/`===`/`=>`
_ASSIGN = r"(?:\*\*|<<|>>>?|&&|\|\||\?\?|[-+*/%&|^])?=(?![=>])"

_QUOTED_PROPS = (
    "cookie|write|writeln|eval|Function|constructor|fetch|WebSocket|XMLHttpRequest|localStorage"
    "|sessionStorage|open|location|href|assign|replace|submit|requestSubmit|forms|action|formAction"
    "|host|hostname|protocol|port|origin|pathname|search|hash|setAttribute|setAttributeNS|attributes"
)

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
            "createElement of a script-like or form element",
            r"createElement\s*\(\s*[\"'`]\s*(?:script|iframe|object|embed|base|link|form|input|textarea|select)\b",
        ),
        (
            "a quoted property name that bypasses a rule",
            r"\[\s*[\"'`]\s*(?:" + _QUOTED_PROPS + r")\s*[\"'`]\s*\]",
        ),
        ("submitting a form from script", r"\.\s*(?:submit|requestSubmit)\s*\("),
        ("document.forms", r"\bdocument\s*\.\s*forms\b"),
        (
            "attribute nodes and Reflect (they set attributes without setAttribute)",
            r"\b(?:setAttributeNode(?:NS)?|createAttribute(?:NS)?|getAttributeNode(?:NS)?|"
            r"defineProperty|defineProperties|Reflect)\b|\.\s*attributes\b",
        ),
        ("changing where a form posts", r"\.\s*(?:action|formAction)\s*" + _ASSIGN),
    )
)

# A path on THIS site as one complete literal: `/x` (not `//x` or `/\x`) or `#x`, no `$` or `\`.
_REL = r"(?:/(?![/\\])[^'\"`\\$\x00-\x20]*|#[^'\"`\\$\x00-\x20]*)"
# Fixed links that need no trust: a literal phone, mail, SMS or WhatsApp link, or a complete literal
# https URL (as harmless as an <a href> to it, and unlike `location` it needs a click or other code).
_SCHEME = r"(?:tel|mailto|sms|whatsapp):[^'\"`\\$\x00-\x1f]*"
_ABS = r"https?://[^'\"`\\$\x00-\x20]+"
_END = r"[ \t]*(?:[;)}]|\Z)"  # a statement must end: `'/a'\n+'/evil'` is not complete

_LURAN_CALL = r"\s*\(\s*([\"'`])(/_luran/[^'\"`\\$]*)\1\s*[,)]"


def _safe_luran_path(match: re.Match[str]) -> bool:
    path = match.group(2)
    decoded = path
    for _ in range(3):  # %252e and friends
        decoded = unquote(decoded)
    return ".." not in decoded and "\\" not in decoded and ".." not in path.lower()


# name, every-use pattern, allowed-use pattern (starts with the same word), extra check, message.
# Every occurrence must start an allowed use: aliasing (`const f = fetch`) fails too.
_ONLY_IN_ONE_FORM: tuple[
    tuple[str, re.Pattern[str], re.Pattern[str], Callable[[re.Match[str]], bool] | None, str], ...
] = (
    (
        "fetch",
        re.compile(r"\bfetch\b"),
        re.compile(r"\bfetch" + _LURAN_CALL),
        _safe_luran_path,
        "fetch() may only call a complete literal path that starts with /_luran/ (no + or ${})",
    ),
    (
        "import",
        re.compile(r"\bimport\b"),
        re.compile(r"\bimport" + _LURAN_CALL),
        _safe_luran_path,
        "import() may only load a complete literal path that starts with /_luran/ (no + or ${})",
    ),
    (
        "storage",
        re.compile(r"\b(?:localStorage|sessionStorage)\b"),
        re.compile(
            r"\b(?:localStorage|sessionStorage)\s*\.\s*(?:getItem|setItem|removeItem)\s*\(\s*"
            r"([\"'`])luran-cart\1"
        ),
        None,
        "browser storage may only be used with the key 'luran-cart'",
    ),
    (
        "location",
        re.compile(r"\blocation\b"),
        re.compile(
            r"\blocation\s*(?:\.\s*href\s*)?=(?!=)\s*([\"'`])(?:"
            + _REL
            + "|"
            + _SCHEME
            + r")\1"
            + _END
            + r"|\blocation\s*\.\s*(?:assign|replace)\s*\(\s*([\"'`])"
            + _REL
            + r"\2\s*\)"
            + r"|\blocation\s*\.\s*(?:pathname|search|hash)\b"
            + r"|\blocation\s*\.\s*(?:origin|host|hostname|protocol|port|href|reload|toString)\b"
            + r"(?!\s*=(?!=))"
        ),
        None,
        "navigation may only go to a literal path or #hash on this site (or a tel:/mailto: link), "
        "for example location.href = '/thanks'",
    ),
    (
        "open",
        re.compile(r"\bopen\s*\("),
        re.compile(
            r"\bopen\s*\(\s*([\"'`])(?:" + _REL + "|" + _SCHEME + "|" + _ABS + r")\1\s*[,)]"
        ),
        None,
        "open() may only open one complete literal link",
    ),
    (
        "href",
        re.compile(r"\.\s*href\s*" + _ASSIGN),
        re.compile(
            r"\.\s*href\s*=(?!=)\s*([\"'`])(?:" + _REL + "|" + _SCHEME + "|" + _ABS + r")\1" + _END
        ),
        None,
        "an href may only be set to one complete literal link",
    ),
    (
        "setAttribute",
        re.compile(r"\bsetAttribute(?:NS)?\b"),
        re.compile(
            # a literal name that is not a link, form target, srcdoc or event handler: harmless
            r"\bsetAttribute\s*\(\s*([\"'])"
            r"(?!(?:xlink:)?(?:href|action|formaction|srcdoc|ping|on[a-z]*)\1)"
            r"[a-z][a-z0-9-]*\1\s*,"
            r"|\bsetAttribute\s*\(\s*([\"'`])(?:xlink:)?href\2\s*,\s*([\"'`])(?:"
            + _REL
            + "|"
            + _SCHEME
            + "|"
            + _ABS
            + r")\3\s*\)"
            r"|\bsetAttribute\s*\(\s*([\"'`])(?:action|formaction|ping)\4\s*,\s*([\"'`])"
            + _REL
            + r"\5\s*\)",
            re.IGNORECASE,
        ),
        None,
        "setAttribute needs a literal attribute name; href takes one complete literal link, "
        "action/formaction/ping a literal path on this site, and srcdoc, on* and setAttributeNS "
        "are not allowed",
    ),
    (
        "url part",
        re.compile(
            r"\.\s*(?:host|hostname|protocol|port|origin|pathname|search|hash)\s*" + _ASSIGN
        ),
        re.compile(
            r"\.\s*(?:pathname|search|hash)\s*=(?![=>])\s*" r"([\"'`])[^'\"`\\$\x00-\x1f]*\1" + _END
        ),
        None,
        "a link's path, search or hash may only be set to one complete literal; host, protocol and port may not be set",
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


_ESCAPED_IDENTIFIER = re.compile(r"\\u")


def _rules(code: str, masked: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if _ESCAPED_IDENTIFIER.search(masked):
        found.append(
            ("js-forbidden", "a \\u escape outside a string can spell a name the scan looks for")
        )
    for label, pattern in _SIMPLE:
        if pattern.search(code):
            found.append(("js-forbidden", f"{label} is not allowed"))
    for _name, every, allowed, check, message in _ONLY_IN_ONE_FORM:
        ok = {m.start() for m in allowed.finditer(code) if check is None or check(m)}
        if any(m.start() not in ok for m in every.finditer(code)):
            found.append(("js-forbidden", message))
    return found


def scan_js(js: str) -> list[tuple[str, str]]:
    """(rule, message) pairs for the bundle's script; empty when clean. Never slow: a script that
    costs more than the lexer's budget to read is refused (`scan-budget`)."""
    found: list[tuple[str, str]] = []
    try:
        for code, masked in blanked_readings(js):
            found.extend(_rules(code, masked))
    except ScanBudgetExceeded:
        return [
            (
                "scan-budget",
                "this script is too complex to check safely; simplify it or split it into smaller parts",
            ),
            *scan_miner(js),
        ]
    found.extend(scan_miner(js))
    seen: set[tuple[str, str]] = set()
    return [f for f in found if not (f in seen or seen.add(f))]
