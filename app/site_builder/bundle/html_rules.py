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
from collections import Counter
from html.parser import HTMLParser

from app.site_builder.bundle.css_rules import scan_css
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
    }
)
# Elements that belong to the document, not to a section, or that change how the rest parses.
FORBIDDEN_ELEMENTS = frozenset(
    {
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

_SECRET_TOKENS = frozenset(
    {"password", "passwd", "pwd", "pin", "cvv", "cvc", "card", "otp", "bvn", "ssn", "passcode"}
)
_SECRET_JOINED = ("password", "passcode", "securitycode")
_CARD_FIELD = re.compile(
    r"^(?:cc[-_ ]?[a-z]+|cc|(?:credit|debit)[-_ ]?card[\w-]*|card[-_ ]?(?:number|num|no|code|csc|cvv|cvc|exp\w*)|cardnumber)$"
)
_TOKEN_SPLIT = re.compile(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])")

_COMMENT = re.compile(r"<!--(?:-?>|.*?(?:-->|--!>)|.*\Z)", re.DOTALL)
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


def strip_comments(markup: str) -> str:
    """Remove comments with a browser's boundaries (`-->`, `--!>`, `<!-->`, `<!--->`, end of text)."""
    return _COMMENT.sub("", markup)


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

    # -- HTMLParser hooks --------------------------------------------------------------------

    def handle_starttag(self, tag: str, attrs) -> None:
        self._open(tag, attrs)
        if tag not in _VOID:
            if tag in _IMPLIED_END and self.stack and self.stack[-1] == tag:
                self.stack.pop()
            self.stack.append(tag)
            self.max_depth = max(self.max_depth, len(self.stack))

    def handle_startendtag(self, tag: str, attrs) -> None:
        self._open(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass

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

        if tag.startswith("luran-") and tag not in PARTS:
            self._hit("unknown-luran-element", f"<{tag}> is not a Luran part")
        if tag == "luran-form":
            for source in (get("name") or "", *(get("fields") or "").replace("|", ",").split(",")):
                word = _secret_name(source.split(":")[0])
                if word:
                    self._hit("secret-field-name", f"a form field named like a secret ('{word}')")
        if tag == "script":
            if "src" in names:
                self._hit("external-script", "scripts are not allowed in sections (src found)")
            else:
                self._hit("inline-script", "inline scripts are not allowed")
        elif tag == "iframe":
            src = get("src")
            if "srcdoc" in names or src is None or not is_frame_allowed(parse_url(src)):
                self._hit(
                    "external-iframe", "only YouTube (nocookie) and Google Maps may be embedded"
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

    def _control(self, tag: str, get) -> None:
        if tag == "input" and (get("type") or "").strip().lower() == "password":
            self.password_hits += 1
            self._hit("password-input", "password fields are not allowed")
        for source in (get("name"), get("autocomplete")):
            if not source:
                continue
            if _card_field(source):
                self._hit("card-input", "payment card fields are not allowed")
            else:
                word = _secret_name(source)
                if word:
                    self._hit("secret-field-name", f"a field named like a secret ('{word}')")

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
        elif tag == "meta" and re.search(r"<meta[^>]*refresh", text, re.IGNORECASE):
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


def scan_html(markup: str) -> list[Hit]:
    """(rule, message) pairs for one section's markup; empty when clean."""
    text = strip_comments(markup)
    walker = _Walker()
    try:
        walker.feed(text)
        walker.close()
    except Exception as exc:  # the parser must never decide a bundle's fate by crashing
        walker.hits.append(
            ("forbidden-element", f"markup the parser could not read ({type(exc).__name__})")
        )
    hits = list(walker.hits)
    hits.extend(_backstop(text, walker))
    if walker.max_depth > MAX_NESTING:
        hits.append(
            (
                "nesting-depth",
                f"elements are nested {walker.max_depth} deep; the limit is {MAX_NESTING}",
            )
        )
    seen: set[Hit] = set()
    return [h for h in hits if not (h in seen or seen.add(h))]
