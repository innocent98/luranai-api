"""Scan one section's markup for what a customer site must not contain.

Two passes, because a scan that trusts one HTML parser is only as good as that parser's agreement
with every browser (they disagree about comments, `<![CDATA[`, slashes between attributes and more):

1. **Structure.** Python's HTML parser walks the tags and attributes; each rule below fires on what
   it sees (attribute values arrive entity-decoded, URLs are read as a browser reads them).
2. **Backstop.** The same text, with comments removed the way a browser removes them, is searched
   for the dangerous tokens (`<script`, `<iframe`, `on*=`, `javascript:`, `data:`, form actions to
   other hosts, `type=password`). If it holds MORE of one of them than the structural pass accounted
   for, the parser missed something, and the section is refused under that rule. The backstop can
   only add findings: it errs towards refusing.

Rules fired here: `password-input`, `card-input`, `secret-field-name`, `inline-script`,
`external-script`, `event-handler-attr`, `external-iframe`, `form-action-external`, `meta-refresh`,
`javascript-url`, `data-url`, `svg-use-external`, `unknown-luran-element`, `nesting-depth`, and the
additions `forbidden-element`, `external-resource` and `unsafe-url-scheme` (see the SOP).
"""

from __future__ import annotations

import html as html_lib
import re
import time
import unicodedata
from collections import Counter
from html.parser import HTMLParser

from app.site_builder._confusables import CONFUSABLES
from app.site_builder.bundle.css_rules import BIDI_CONTROLS, scan_css
from app.site_builder.bundle.urls import (
    IMAGE_HOSTS,
    LINK_SCHEMES,
    OPAQUE_SCHEMES,
    SCRIPT_SCHEMES,
    UrlInfo,
    is_frame_allowed,
    is_image_data_url,
    parse_url,
)

MAX_NESTING = 40
PARTS = frozenset(
    {
        "luran-form",
        "luran-products",
        "luran-checkout",
        "luran-whatsapp",
        "luran-chat",
        "luran-reviews",
        "luran-hours",
        "luran-map",
        "luran-nav",
    }
)
# Elements that belong to the document, not to a section, or that change how the rest parses.
FORBIDDEN_ELEMENTS = frozenset(
    {
        "bdo",  # draws its text reversed: "nigoL knaBTG" reads "GTBank Login"
        "html",
        "head",
        "body",
        "style",
        "link",
        "base",
        "object",
        "embed",
        "applet",
        "frame",
        "frameset",
        "meta",
        "xmp",
        "plaintext",
        "listing",
        "noembed",
        "noframes",
        "noscript",
        "portal",
    }
)
_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param"}
    | {"source", "track", "wbr"}
)
_IMPLIED_END = frozenset({"p", "li", "dt", "dd", "option", "tr", "td", "th", "thead", "tbody"})
_LINK_ATTRS = frozenset({"href", "xlink:href", "cite", "ping", "longdesc"})
_RESOURCE_ATTRS = frozenset(
    {"src", "poster", "background", "data", "dynsrc", "lowsrc", "codebase", "manifest"}
)
_FORM_ATTRS = frozenset({"action", "formaction"})
_SCRIPT_HOOK_ELEMENTS = frozenset({"animate", "set", "animatetransform", "animatemotion"})

# The attributes each Luran part reads (plan 2.3); anything else on a part is refused, so a part cannot
# be used to carry markup, URLs or behaviour the parts runtime was never reviewed for. Plain
# presentation and accessibility attributes are allowed on every part.
PART_ATTRIBUTES: dict[str, frozenset[str]] = {
    "luran-form": frozenset({"name", "fields", "submit", "success"}),
    "luran-products": frozenset({"layout", "category", "limit", "cta"}),
    "luran-checkout": frozenset({"label"}),
    "luran-whatsapp": frozenset({"message", "label", "cart"}),
    "luran-chat": frozenset({"prompt", "label"}),
    "luran-reviews": frozenset({"limit", "layout"}),
    "luran-hours": frozenset(),
    "luran-map": frozenset({"zoom"}),
    "luran-nav": frozenset({"label", "breakpoint"}),
}
# A link or image may send the address of this page to the site it points to only as far as the origin:
# `unsafe-url` and its kin send the whole address, which can carry what a visitor typed.
_REFERRER_OK = frozenset(
    {"no-referrer", "same-origin", "origin", "strict-origin", "strict-origin-when-cross-origin"}
)
# Text in these elements names what a field after it collects; an ordinary paragraph ("we accept card
# payments") does not, and is left alone.
_NEAR_TAGS = frozenset(
    {"h1", "h2", "h3", "h4", "h5", "h6", "legend", "label", "caption", "th", "dt", "summary"}
)
_CARD_ASKS = frozenset(
    {"number", "numbers", "digit", "digits", "enter", "expiry", "expiration", "cvv", "cvc", "csc"}
    | {"details", "security", "code", "type", "provide", "input", "fill"}
)
_GLOBAL_ATTRIBUTES = frozenset({"id", "class", "style", "title", "lang", "dir", "hidden", "role"})
_FIELD_INPUT_TYPES_WITHOUT_TEXT = frozenset(
    {"submit", "button", "reset", "image", "checkbox", "radio", "file", "color", "range", "hidden"}
)
_DECLARATION = re.compile(r"<(?:\?|!\[)")
_JUDGE_BUDGET = 1_000_000  # characters of label/placeholder text judged per section
_CHECKOUT_LABEL_MAX = 40
_NAV_LABEL_MAX = 30
_NAV_BREAKPOINT = re.compile(r"^\s*\d{3,4}\s*$")
_NOT_PLAIN_LABEL = re.compile(r"[<>\x00-\x1f\x7f-\x9f\u2028\u2029]")
# The name is the form's collection key and the renderer's route (`/_luran/forms/<name>`), which both
# start with a letter: a form named "2024" or "-x" could draw but never be submitted.
_FORM_NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
_FORM_FIELDS = frozenset({"name", "email", "phone", "message", "date", "time", "number", "address"})


class _TooDeep(Exception):
    """Elements nested past the limit: the walk stops (the page is refused for it)."""


class _OverBudget(Exception):
    """The wall-clock allowance ran out inside the HTML walk."""


_SECRET_TOKENS = frozenset(
    {"password", "passwd", "pwd", "pin", "cvv", "cvc", "card", "otp", "bvn", "ssn", "passcode"}
)
_SECRET_JOINED = ("password", "passcode", "securitycode", "motdepasse", "contrasena", "kennwort")
_CARD_FIELD = re.compile(
    r"^(?:cc[-_ ]?[a-z]+|cc|(?:credit|debit)[-_ ]?card[\w-]*|card[-_ ]?(?:number|num|no|code|csc|cvv|cvc|exp\w*)|cardnumber)$"
)

# What a field's name or id, or the words around it (placeholder, aria-label, title, its label), say it
# collects. Words are matched whole (so `pinterest` and `spinner` are not `pin`), after accents are
# dropped ("contraseña" -> "contrasena"). English and the languages a Nigerian shop meets most.
_CARD_WORDS = frozenset(
    {"card", "cvv", "cvc", "csc", "expiry", "expiration", "carte", "tarjeta", "kreditkarte"}
    | {"kartennummer", "cartao", "creditcard", "debitcard", "cardnumber"}
)
_PASSWORD_WORDS = frozenset(
    {"password", "passwd", "pwd", "passcode", "passwort", "kennwort", "senha", "contrasena"}
    | {"motdepasse", "passphrase"}
)
_PIN_WORDS = frozenset({"pin", "otp", "bvn", "nin", "ssn"})
_EXPIRY_PARTS = frozenset({"month", "year", "date", "mm", "yy", "yyyy", "mon"})
_FIELD_ONLY_CARD_WORDS = frozenset(
    {"pan"}
)  # a bare `pan` in a NAME is a card number; in prose it is a pan
_TOKEN_SPLIT = re.compile(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])")

_COMMENT = re.compile(r"<!--(?:-?>|.*?(?:-->|--!>)|.*\Z)", re.DOTALL)
_CLOSED_COMMENT = re.compile(r"<!--(?:-?>|.*?(?:-->|--!>))", re.DOTALL)
# What the renderer rewrites when it fills picture slots (`fillSlots`): every match that has a
# `data-slot`, wherever in the markup it is.
_RENDERER_IMG = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.ASCII)
# An image tag the renderer and a browser split the same way. The renderer takes attributes apart
# itself: a no-break space or a quote inside a bare value or a name would become a new attribute.
_PLAIN_IMG = re.compile(
    r"<img(?:[ \t\n\f\r]+[A-Za-z_:][-A-Za-z0-9_:.]*"
    r"""(?:[ \t\n\f\r]*=[ \t\n\f\r]*(?:"[^"]*"|'[^']*'|(?:(?!["'=<>`])[!-~])+))?)*"""
    r"[ \t\n\f\r]*/?>",
    re.IGNORECASE,
)
_OPEN_ENDED = (
    "the section ends inside a tag, a quote, a comment or an element such as <textarea>; "
    "close it (the page joins sections together)"
)
_TWO_WAYS = (
    "this can be read two ways: a <textarea>, <title>, <iframe> or similar must not hold '<', "
    "and a comment must not follow a '<'"
)
_FALSE_IMG = (
    "'<img data-slot' may only be a real, plainly written image tag (name=\"value\" attributes "
    "separated by spaces): not inside an attribute or a comment, and no '>' inside its values"
)
# What `_read_comments` must step over, because a "<!--" inside it is not a comment. Only HTML's own
# five spaces separate anything (not Python's `\s`, which also takes a no-break space and others).
_TAG_NAME = re.compile(r"</?([A-Za-z][^ \t\n\f\r/>]*)")
# One step inside a tag: separators, then perhaps an attribute and its value (quoted, or not).
_TAG_STEP = re.compile(
    r"[ \t\n\f\r/]*(?:[^ \t\n\f\r/>][^ \t\n\f\r/>=]*"
    r"""(?:[ \t\n\f\r]*=[ \t\n\f\r]*(?:"[^"]*"?|'[^']*'?|[^ \t\n\f\r>]*))?)?"""
)
# Elements whose content a browser reads as text, comments and all. Not always: inside <svg> or
# <math> the same content is markup.
_TEXT_ONLY = frozenset(
    {"script", "style", "textarea", "title", "xmp", "iframe", "noembed", "noframes", "noscript"}
    | {"plaintext"}
)
_DROPPED = re.compile(r"[\t\n\r\x00]")
_TAG_REGION = re.compile(r"<[A-Za-z][^<>]*")
_RAW_TAG = re.compile(
    r"<(script|iframe|" + "|".join(sorted(FORBIDDEN_ELEMENTS)) + r")(?=[\s/>\x00]|\Z)",
    re.IGNORECASE,
)
_QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
_RAW_HANDLER = re.compile(r"[\s\"'/\x00]on[a-z0-9_-]+\s*=", re.IGNORECASE)
_RAW_SCRIPT_URL = re.compile(r"=\s*[\"']?\s*(?:javascript|vbscript)\s*:", re.IGNORECASE)
_RAW_DATA_URL = re.compile(r"=\s*[\"']?\s*(?:data|blob|filesystem)\s*:", re.IGNORECASE)
_RAW_FORM_TARGET = re.compile(
    r"\b(?:form)?action\s*=\s*[\"']?\s*(?:https?:)?[/\\]{2}", re.IGNORECASE
)
_RAW_PASSWORD = re.compile(r"\btype\s*=\s*[\"']?\s*password\b", re.IGNORECASE)

Hit = tuple[str, str]
_SECRET_MESSAGE = {
    "card-input": "payment card fields are not allowed",
    "password-input": "password fields are not allowed",
    "secret-field-name": "a field that asks for a secret is not allowed",
}


def _reads_one_way(markup: str, name: str, at: int) -> bool:
    """Whether the content of a text-only element, from `at`, is the same read as text or as markup:
    it is when the element has its own end tag and no "<" comes before it."""
    if name == "plaintext":  # it has no end tag
        return False
    first = markup.find("<", at)
    own_end = re.compile(rf"</{name}(?=[ \t\n\f\r/>])", re.IGNORECASE | re.ASCII)
    return first >= 0 and own_end.match(markup, first) is not None


def _read_markup(markup: str) -> tuple[str, str]:
    """(`markup` without its comments, why it cannot be trusted or "").

    Only what a browser reads as a comment goes. A "<!--" inside a tag, a quoted attribute or a
    "bogus comment" such as `<! ... >` is left where it is: removing from there would hide the real
    elements after it from every check. Markup is not trusted when:
    - a `<textarea>`, `<title>` or the like holds a "<" (text to one reader, markup to another), or
      a comment follows a "<" (taking it out would make a tag the browser never saw);
    - it ends inside a tag, a quote, a comment or such an element: the renderer joins sections, so
      the next one would be read as part of it;
    - an "<img data-slot" the renderer would rewrite is not a whole, real tag (the rewrite adds
      quotes, which would close the attribute it sits in), or is written so that the renderer and
      a browser would split its attributes differently."""
    kept: list[str] = []
    tags: set[tuple[int, int]] = set()  # where each real tag starts and ends
    ends_open = False
    done = at = 0  # `done`: copied up to here; `at`: read up to here
    while (at := markup.find("<", at)) >= 0:
        if markup.startswith("<!--", at):
            if at and markup[at - 1] == "<":  # that "<" is text; joined to what follows, a tag
                return markup, _TWO_WAYS
            comment = _COMMENT.match(markup, at)
            ends_open = ends_open or not _CLOSED_COMMENT.match(markup, at)
            kept.append(markup[done:at])
            done = at = comment.end()
        elif tag := _TAG_NAME.match(markup, at):
            at = tag.end()
            while at < len(markup) and markup[at] != ">":
                at = _TAG_STEP.match(markup, at).end()
            if at >= len(markup):
                ends_open = True
                break
            at += 1
            tags.add((tag.start(), at))
            name = tag.group(1).lower()
            opens = markup[tag.start() + 1] != "/"
            if opens and name in _TEXT_ONLY and not _reads_one_way(markup, name, at):
                return markup, _OPEN_ENDED if markup.find("<", at) < 0 else _TWO_WAYS
        elif markup.startswith(("<!", "<?", "</"), at):
            end = markup.find(">", at)
            ends_open = ends_open or end < 0
            at = len(markup) if end < 0 else end + 1
        else:
            at += 1
    kept.append(markup[done:])
    text = "".join(kept)
    if ends_open:
        return text, _OPEN_ENDED
    if any(
        "data-slot" in found.group().lower()
        and (found.span() not in tags or not _PLAIN_IMG.fullmatch(found.group()))
        for found in _RENDERER_IMG.finditer(markup)
    ):
        return text, _FALSE_IMG
    return text, ""


def strip_comments(markup: str) -> str:
    """Remove comments with a browser's boundaries (`-->`, `--!>`, `<!-->`, `<!--->`, end of text).
    Markup that can be read two ways is returned as it is (`scan_html` refuses it)."""
    return _read_markup(markup)[0]


def _tokens(name: str) -> list[str]:
    return [t.lower() for t in _TOKEN_SPLIT.split(name) if t]


def _secret_name(name: str) -> str | None:
    """The secret-like word in a field name or autocomplete token, else None."""
    for token in _tokens(name):
        if token in _SECRET_TOKENS:
            return token
    joined = "".join(_tokens(name))
    for word in _SECRET_JOINED:
        if word in joined:
            return word
    return None


def _card_field(name: str) -> bool:
    value = name.strip().lower()
    return bool(_CARD_FIELD.match(value)) or any(
        _CARD_FIELD.match(part) for part in value.split() if part
    )


_FOLD = {code: letters for code, letters in CONFUSABLES.items() if code >= 128}


def _plain(text: str) -> str:
    """Look-alike letters read as the letters they imitate (Cyrillic "а" is "a") and accents dropped
    ("contraseña" is "contrasena"), so a name cannot be spelled past the word lists."""
    folded = text.translate(_FOLD)
    return "".join(c for c in unicodedata.normalize("NFKD", folded) if not unicodedata.combining(c))


def _signal(text: str, *, field: bool) -> tuple[str, str] | None:
    """(rule, word) when a field's name/id (`field=True`) or the words around it say it collects a
    card, a password or another secret; else None."""
    tokens = _tokens(_plain(text))
    if not tokens:
        return None
    joined = "".join(tokens)
    words = set(tokens) | {joined}
    if field and _card_field(text):
        return "card-input", text.strip()[:30]
    hit = words & _CARD_WORDS
    if field:
        hit |= set(tokens) & _FIELD_ONLY_CARD_WORDS
        if "exp" in tokens and set(tokens) & _EXPIRY_PARTS:
            hit.add("exp")
        if any(part in joined for part in ("expmonth", "expyear", "expdate", "cardexp")):
            hit.add("exp")
    if hit:
        return "card-input", sorted(hit)[0]
    hit = words & _PASSWORD_WORDS
    if not hit:
        hit = {w for w in _SECRET_JOINED if w in joined}
    if hit:
        return "password-input" if not field else "secret-field-name", sorted(hit)[0]
    hit = set(tokens) & _PIN_WORDS
    if hit:
        return "secret-field-name", sorted(hit)[0]
    return None


def _srcset_urls(value: str) -> list[str]:
    """URLs of an `srcset` (a data: URL may contain commas, so split as the HTML spec does)."""
    urls: list[str] = []
    i, n = 0, len(value)
    while i < n:
        while i < n and (value[i].isspace() or value[i] == ","):
            i += 1
        start = i
        while i < n and not value[i].isspace():
            i += 1
        url = value[start:i]
        if url.endswith(","):
            url = url.rstrip(",")
        else:
            depth = 0  # a descriptor, up to the next comma outside parentheses
            while i < n and not (value[i] == "," and depth == 0):
                depth += value[i] == "("
                depth -= value[i] == ")" and depth > 0
                i += 1
        if url:
            urls.append(url)
    return urls


class _Walker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hits: list[Hit] = []
        self.tag_counts: Counter[str] = Counter()
        self.handler_count = 0
        self.script_url_count = 0
        self.opaque_url_count = 0
        self.form_target_hits = 0
        self.password_hits = 0
        self.meta_refresh_hits = 0
        self.stack: list[str] = []
        self.max_depth = 0
        self._labels: list[dict] = []  # open <label> frames: {"for", "text", "controls"}
        self._label_text_for: dict[str, dict[str, None]] = {}  # distinct texts only
        self._controls: list[tuple[str, str]] = []  # (id, tag) of every field that has an id
        self._recent = ""  # the text just before the next field (a label that is not a <label>)
        self._near_strong: list[str] = []  # heading, label and legend text since the last field
        self._near_weak: list[str] = []  # the last few other pieces of text
        self._id_frames: list[tuple[int, str, list[str]]] = []  # open elements that have an id
        self._id_text: dict[str, dict[str, None]] = {}  # distinct texts only
        self._labelled_by: dict[str, None] = {}  # ids named by aria-labelledby on fields
        self._judged: set[str] = set()
        self._judged_chars = 0
        self._ticks = 0
        self.deadline: float | None = None

    # -- HTMLParser hooks --------------------------------------------------------------------

    def handle_starttag(self, tag: str, attrs) -> None:
        self._tick()
        self._open(tag, attrs)
        if tag not in _VOID:
            if tag in _IMPLIED_END and self.stack and self.stack[-1] == tag:
                self.stack.pop()
                self._close_id_frames()
            self.stack.append(tag)
            self.max_depth = max(self.max_depth, len(self.stack))
            if len(self.stack) > MAX_NESTING:
                raise _TooDeep  # nothing past this is worth reading, and each level costs more
            ident = next((v for n, v in attrs if n == "id" and v), None)
            if ident:
                self._id_frames.append((len(self.stack), ident.strip(), []))

    def handle_startendtag(self, tag: str, attrs) -> None:
        self._tick()
        self._open(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag == "label" and self._labels:
            self._close_label()
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass
            self._close_id_frames()

    def handle_data(self, data: str) -> None:
        for frame in self._labels:
            frame["text"].append(data)
        for _depth, _ident, text in self._id_frames:
            text.append(data)
        if data.strip():
            self._recent = " ".join(data.split())[-120:]
            text = " ".join(data.split())
            if any(open_tag in _NEAR_TAGS for open_tag in self.stack):
                self._near_strong.append(text)
            else:
                self._near_weak.append(text)
                del self._near_weak[:-3]

    def _tick(self) -> None:
        """The wall-clock stop, checked every few hundred tags."""
        self._ticks += 1
        if (
            self.deadline is not None
            and not self._ticks & 0xFF
            and time.monotonic() >= self.deadline
        ):
            raise _OverBudget

    def _close_id_frames(self) -> None:
        while self._id_frames and self._id_frames[-1][0] > len(self.stack):
            self._keep_id_text(*self._id_frames.pop()[1:])

    def _keep_id_text(self, ident: str, text: list[str]) -> None:
        self._id_text.setdefault(ident, {})[" ".join("".join(text).split())] = None

    def finish(self) -> None:
        """After the last tag: close labels left open, then read each field's label by `for`."""
        while self._labels:
            self._close_label()
        for ident in dict.fromkeys(ident for ident, _tag in self._controls):
            for text in self._label_text_for.get(ident, ()):
                self._judge_words(text)
        while self._id_frames:
            self._keep_id_text(*self._id_frames.pop()[1:])
        for ident in self._labelled_by:
            for text in self._id_text.get(ident, ()):
                if text:
                    self._judge_words(text)

    def _close_label(self) -> None:
        frame = self._labels.pop()
        text = " ".join("".join(frame["text"]).split())
        if not text:
            return
        if frame["for"]:
            self._label_text_for.setdefault(frame["for"], {})[text] = None
        if frame["controls"]:
            self._judge_words(text)

    def _judge_words(self, text: str, *, asks: bool = False) -> None:
        key = "\x00" + text if asks else text
        if key in self._judged:  # the same words repeated cost nothing more
            return
        self._judged.add(key)
        # Full text is judged (a text cut to a prefix is a bypass), so the total is what is bounded:
        # nested labelled elements each hold a copy of what is inside them. Over it, the section is
        # refused (`scan-budget`), never skipped.
        self._judged_chars += len(text)
        if self._judged_chars > _JUDGE_BUDGET or (
            self.deadline is not None and time.monotonic() >= self.deadline
        ):
            raise _OverBudget
        hit = _signal(text, field=False)
        if (
            hit
            and asks
            and not (hit[0] == "card-input" and set(_tokens(_plain(text))) & _CARD_ASKS)
        ):
            hit = None  # ordinary text is only a card form when it asks for the number or the code
        if hit:
            self._hit(hit[0], _SECRET_MESSAGE[hit[0]] + f" ('{hit[1]}')")

    # -- one start tag -----------------------------------------------------------------------

    def _hit(self, rule: str, message: str) -> None:
        self.hits.append((rule, message))

    def _open(self, tag: str, attrs) -> None:
        self.tag_counts[tag] += 1
        values = [(name, "" if value is None else value) for name, value in attrs]
        names = {name for name, _ in values}
        get = lambda key: next((v for n, v in values if n == key), None)  # noqa: E731

        for name, value in values:
            if name.startswith("on"):
                self.handler_count += 1
                self._hit(
                    "event-handler-attr", f"'{name}' attributes run script and are not allowed"
                )
            if name == "style" and value.strip():
                for rule, message in scan_css(value):
                    self._hit(rule, f"style attribute: {message}")
            self._count_schemes(value)

        if "referrerpolicy" in names and (get("referrerpolicy") or "").strip().lower() not in (
            _REFERRER_OK
        ):
            self._hit(
                "unsafe-referrer",
                f"<{tag}> referrerpolicy may only be one of {', '.join(sorted(_REFERRER_OK))}",
            )
        if "contenteditable" in names and (get("contenteditable") or "").strip().lower() != "false":
            self._hit("editable-region", "editable regions can collect secrets and are not allowed")
        if tag.startswith("luran-") and tag not in PARTS:
            self._hit("unknown-luran-element", f"<{tag}> is not a Luran part")
        if tag in PARTS:
            if "form" in self.stack:
                self._hit(
                    "luran-part-in-form", f"<{tag}> must not sit inside a <form>: it brings its own"
                )
            allowed = PART_ATTRIBUTES[tag]
            for name in sorted(names):
                if (
                    name in allowed
                    or name in _GLOBAL_ATTRIBUTES
                    or name.startswith(("data-", "aria-", "on"))  # on*: refused as handlers
                ):
                    continue
                self._hit("luran-part-attr", f"<{tag}> has no '{name}' attribute")
            self._part_values(tag, get)
        if tag == "label":
            self._labels.append(
                {"for": (get("for") or "").strip() or None, "text": [], "controls": []}
            )
        if tag == "luran-form":
            self._luran_form(get)
        if tag == "script":
            if "src" in names:
                self._hit("external-script", "scripts are not allowed in sections (src found)")
            else:
                self._hit("inline-script", "inline scripts are not allowed")
        elif tag == "iframe":
            src = get("src")
            if "srcdoc" in names or src is None or not is_frame_allowed(parse_url(src)):
                self._hit(
                    "external-iframe",
                    "only YouTube, Vimeo and Google Maps may be embedded; put a video link in "
                    '<div data-luran-video="the link"></div>',
                )
        elif tag == "meta" and (get("http-equiv") or "").strip().lower() == "refresh":
            self.meta_refresh_hits += 1
            self._hit("meta-refresh", "a meta refresh redirects the visitor")
        elif tag in FORBIDDEN_ELEMENTS:
            self._hit("forbidden-element", f"<{tag}> does not belong in a section")
        elif tag in _SCRIPT_HOOK_ELEMENTS:
            target = (get("attributename") or "").strip().lower()
            if target.startswith("on") or target in ("href", "xlink:href"):
                self._hit("event-handler-attr", f"<{tag}> sets '{target}', a script hook")
        elif tag in ("input", "textarea", "select", "button"):
            self._control(tag, get)

        for name, value in values:
            self._url_attribute(tag, name, value, get)

    def _near_text(self) -> None:
        """A field is read by the words around it: the heading, legend and label text since the last
        field (all of it, so junk headings cannot push the words out of view, and a heading split over
        inline tags is read whole), and the last pieces of ordinary text when they ask for card
        details ("Enter your card number"; not "we accept card payments")."""
        pieces, self._near_strong = self._near_strong, []
        for piece in pieces:
            self._judge_words(piece)
        if len(pieces) > 1:
            self._judge_words(" ".join(pieces))
        for piece in self._near_weak:
            self._judge_words(piece, asks=True)
        if len(self._near_weak) > 1:  # an ask split over paragraphs
            self._judge_words(" ".join(self._near_weak), asks=True)

    def _part_values(self, tag: str, get) -> None:
        """The values of the checkout part's attributes: its own runtime draws the cart, the buyer's
        fields and the payment redirect, so a tenant only names the button and the cart summary."""
        if tag == "luran-checkout":
            label = get("label")
            if label is not None and (
                len(label.strip()) > _CHECKOUT_LABEL_MAX or _NOT_PLAIN_LABEL.search(label)
            ):
                self._hit(
                    "luran-part-attr",
                    f"<luran-checkout> label is plain text of at most {_CHECKOUT_LABEL_MAX} characters",
                )
        elif tag == "luran-nav":
            label = get("label")
            if label is not None and (
                len(label.strip()) > _NAV_LABEL_MAX or _NOT_PLAIN_LABEL.search(label)
            ):
                self._hit(
                    "luran-part-attr",
                    f"<luran-nav> label is plain text of at most {_NAV_LABEL_MAX} characters",
                )
            breakpoint_ = get("breakpoint")
            if breakpoint_ is not None and not (
                _NAV_BREAKPOINT.match(breakpoint_) and 600 <= int(breakpoint_) <= 1200
            ):
                self._hit("luran-part-attr", "<luran-nav> breakpoint is a number from 600 to 1200")
        elif tag == "luran-whatsapp":
            cart = get("cart")
            if cart is not None and cart.strip().lower() not in ("auto", "none"):
                self._hit("luran-part-attr", "<luran-whatsapp> cart is 'auto' or 'none'")

    def _luran_form(self, get) -> None:
        for source in (get("aria-label"), get("submit"), get("name"), get("title")):
            if source and source.strip():
                self._judge_words(source)
        self._near_text()
        name = (get("name") or "").strip()
        if not _FORM_NAME.match(name):
            self._hit(
                "luran-part-attr",
                "<luran-form> needs a name of 1 to 40 characters from a-z, 0-9 and '-', starting with a letter",
            )
        fields = get("fields")
        pieces = [] if fields is None else fields.split(",")
        for piece in pieces:
            field = piece.strip()
            if field.startswith("select:"):
                options = field[len("select:") :].split("|")
                if not all(o.strip() and len(o.strip()) <= 40 for o in options):
                    self._hit(
                        "luran-part-attr",
                        "a select field needs options of 1 to 40 characters: select:a|b|c",
                    )
                checked = options
            else:
                checked = [field]
            secret = False
            for source in checked:
                word = _secret_name(source)
                if _card_field(source):
                    hit = ("card-input", source.strip()[:30])
                elif word:
                    hit = ("secret-field-name", word)
                else:
                    hit = _signal(source, field=True)
                if hit:
                    secret = True
                    self._hit(hit[0], _SECRET_MESSAGE[hit[0]] + f" ('{hit[1]}')")
            if not secret and not field.startswith("select:") and field not in _FORM_FIELDS:
                self._hit(
                    "luran-part-attr",
                    f"<luran-form> fields come from {', '.join(sorted(_FORM_FIELDS))} and "
                    f"select:a|b|c, not {field[:30]!r}",
                )
        if len((get("submit") or "").strip()) > 40 or len((get("success") or "").strip()) > 160:
            self._hit(
                "luran-part-attr", "<luran-form> submit is at most 40 and success 160 characters"
            )

    def _control(self, tag: str, get) -> None:
        kind = (get("type") or "").strip().lower()
        if tag == "input" and kind == "password":
            self.password_hits += 1
            self._hit("password-input", "password fields are not allowed")
        for source in (get("name"), get("autocomplete"), get("id")):
            if not source:
                continue
            word = _secret_name(source)
            if _card_field(source):
                hit = ("card-input", source.strip()[:30])
            elif word:
                hit = ("secret-field-name", word)
            else:
                hit = _signal(source, field=True)
            if hit:
                self._hit(hit[0], _SECRET_MESSAGE[hit[0]] + f" ('{hit[1]}')")
        if tag == "button" or (tag == "input" and kind in _FIELD_INPUT_TYPES_WITHOUT_TEXT):
            return
        ident = (get("id") or "").strip()
        if ident:
            self._controls.append((ident, tag))
        for frame in self._labels:
            frame["controls"].append(tag)
        for source in (get("placeholder"), get("aria-label"), get("title")):
            if source:
                self._judge_words(source)
        for ref in ((get("aria-labelledby") or "") + " " + (get("aria-describedby") or "")).split():
            self._labelled_by[ref] = None
        self._near_text()
        # Text next to a field that has no real name, or that is built for digits, is its label.
        digits = (get("inputmode") or "").strip().lower() in ("numeric", "decimal", "tel") or (
            tag == "input" and kind in ("number", "tel")
        )
        if self._recent and (digits or not (get("name") or "").strip()):
            self._judge_words(self._recent)
        self._recent = ""

    def _count_schemes(self, value: str) -> None:
        info = parse_url(value)
        if info.scheme in SCRIPT_SCHEMES:
            self.script_url_count += 1
        elif info.scheme in OPAQUE_SCHEMES:
            self.opaque_url_count += 1

    # -- URLs --------------------------------------------------------------------------------

    def _url_attribute(self, tag: str, name: str, value: str, get) -> None:
        if tag in ("use", "image", "feimage") and name in ("href", "xlink:href"):
            context = "use" if tag == "use" else "resource"
        elif name == "srcset":
            for url in _srcset_urls(value):
                self._judge(tag, "resource", url)
            return
        elif name in _FORM_ATTRS:
            context = "form"
        elif name in _LINK_ATTRS:
            context = "link"
        elif name in _RESOURCE_ATTRS:
            context = "resource"
        else:
            return
        if tag in ("script", "iframe") and name == "src":
            return  # judged as an element above
        if tag in FORBIDDEN_ELEMENTS:
            return
        self._judge(tag, context, value)

    def _judge(self, tag: str, context: str, value: str) -> None:
        info = parse_url(value)
        hit = _verdict(context, info)
        if hit:
            if hit[0] == "form-action-external":
                self.form_target_hits += 1
            self._hit(*hit)


def _verdict(context: str, info: UrlInfo) -> Hit | None:
    shown = info.raw.strip()[:80]
    if info.scheme in SCRIPT_SCHEMES:
        return "javascript-url", f"{info.scheme}: URLs run script ({shown!r})"
    if info.scheme in OPAQUE_SCHEMES:
        if context == "resource" and is_image_data_url(info):
            return None
        return "data-url", f"{info.scheme}: URLs are only allowed for small images ({shown[:30]!r})"
    if context == "use":
        if info.kind == "relative":
            return None
        return "svg-use-external", f"<use> may only point inside this site ({shown!r})"
    if context == "form":
        if info.kind in ("absolute", "protocol_relative"):
            return "form-action-external", f"forms may only post to this site ({shown!r})"
        if info.kind == "scheme":
            return "unsafe-url-scheme", f"{info.scheme}: is not allowed as a form target"
        return None
    if info.kind == "scheme":
        if context == "link" and info.scheme in LINK_SCHEMES:
            return None
        return "unsafe-url-scheme", f"{info.scheme}: links are not allowed ({shown[:40]!r})"
    if context == "resource" and info.kind in ("absolute", "protocol_relative"):
        if info.scheme == "https" and info.host in IMAGE_HOSTS:
            return None
        return (
            "external-resource",
            f"images and media must be uploaded or use an image slot, not {shown[:60]!r}",
        )
    return None


# --- the backstop ----------------------------------------------------------------------------


def _meta_refresh_near(text: str) -> bool:
    """A `<meta ... refresh` within 2,000 characters and before the next `>` (a bounded look: an
    unbounded `[^>]*` costs quadratic time on `<meta<meta<meta...`)."""
    for match in re.finditer(r"<meta", text, re.IGNORECASE):
        if "refresh" in text[match.end() : match.end() + 2000].split(">", 1)[0].lower():
            return True
    return False


def _backstop(text: str, walker: _Walker) -> list[Hit]:
    hits: list[Hit] = []
    raw_tags = Counter(m.group(1).lower() for m in _RAW_TAG.finditer(text))
    for tag, count in raw_tags.items():
        if count <= walker.tag_counts[tag]:
            continue
        if tag == "script":
            hits.append(("inline-script", "a <script> the parser could not read reliably"))
        elif tag == "iframe":
            hits.append(("external-iframe", "an <iframe> the parser could not read reliably"))
        elif tag == "meta" and _meta_refresh_near(text):
            hits.append(("meta-refresh", "a meta refresh the parser could not read reliably"))
        else:
            hits.append(("forbidden-element", f"a <{tag}> the parser could not read reliably"))

    regions = _TAG_REGION.findall(text)
    inside = "\n".join(regions)
    decoded = html_lib.unescape(_DROPPED.sub("", inside))
    if len(_RAW_HANDLER.findall(_QUOTED.sub('""', inside))) > walker.handler_count:
        hits.append(("event-handler-attr", "an event-handler attribute hidden from the parser"))
    if len(_RAW_SCRIPT_URL.findall(decoded)) > walker.script_url_count:
        hits.append(("javascript-url", "a script URL hidden from the parser"))
    if len(_RAW_DATA_URL.findall(decoded)) > walker.opaque_url_count:
        hits.append(("data-url", "a data: or blob: URL hidden from the parser"))
    if len(_RAW_FORM_TARGET.findall(decoded)) > walker.form_target_hits:
        hits.append(
            ("form-action-external", "a form target on another site hidden from the parser")
        )
    if len(_RAW_PASSWORD.findall(decoded)) > walker.password_hits:
        hits.append(("password-input", "a password field hidden from the parser"))
    return hits


def scan_html(markup: str, *, deadline: float | None = None) -> list[Hit]:
    """(rule, message) pairs for one section's markup; empty when clean. Past `deadline` (a
    `time.monotonic()` value) it stops and reports `scan-budget`."""
    text, distrust = _read_markup(markup)
    walker = _Walker()
    walker.deadline = deadline
    try:
        walker.feed(text)
        walker.close()
        walker.finish()
    except _OverBudget:
        return [("scan-budget", "the site took too long to check; make it smaller or simpler")]
    except _TooDeep:
        pass
    except Exception as exc:  # the parser must never decide a bundle's fate by crashing
        walker.hits.append(
            ("forbidden-element", f"markup the parser could not read ({type(exc).__name__})")
        )
    hits = list(walker.hits)
    if distrust:
        hits.append(("forbidden-element", distrust))
    if _DECLARATION.search(text):
        hits.append(
            (
                "forbidden-element",
                "'<![' (CDATA) and '<?' declarations are not allowed: browsers and parsers read them differently",
            )
        )
    hits.extend(_backstop(text, walker))
    if BIDI_CONTROLS.search(html_lib.unescape(text)):  # raw, or spelled as an entity
        hits.append(
            (
                "bidi-override",
                "a bidirectional control character reorders text on screen and is not allowed",
            )
        )
    if walker.max_depth > MAX_NESTING:
        hits.append(
            (
                "nesting-depth",
                f"elements are nested {walker.max_depth} deep; the limit is {MAX_NESTING}",
            )
        )
    seen: set[Hit] = set()
    return [h for h in hits if not (h in seen or seen.add(h))]
