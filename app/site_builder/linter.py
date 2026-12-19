"""Deterministic post-validation linter for generated SiteSpecs: CLAIM GROUNDING is a hard gate.

Findings are `Finding(code, severity, path, message)`. An `error` means the output must not ship;
a `warn` is a quality smell. The rule behind every error is the same: **a business site may not
state a fact the owner did not give**. Anything checkable is checked in code, never trusted to the
prompt:

* contact: no phone number or e-mail in copy, actions or contact fields that is not in the brief;
* money: no price (structured or in copy) that is not an offering's price in the brief, no
  discount, percentage-off, "free delivery / shipping / consultation / trial / quote" or other
  offer the brief does not itself state;
* statistics and credentials: no count, year, percentage or superlative the brief does not
  contain ("500+ clients", "since 2015", "award-winning", "certified");
* testimonials and links and images: only the brief's own reviews, URLs and image URLs;
* injection residue: markup, scripts, instructions copied from the brief.

Two mechanical repairs run in code and never in the model: `fix_contrast` (nudge the palette) and
`ground_contact` (copy the brief's contact wiring over whatever the model wrote, and drop the chat
credentials: the publish step, not the model and not the tenant's text, owns those).
"""

from __future__ import annotations

import colorsys
import copy
import difflib
import re
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlsplit

from app.site_builder import grounding as g

AA_TEXT = 4.5
AA_LARGE = 3.0

# ---------------------------------------------------------------------------------------------
# Colour maths (WCAG 2.x relative luminance)
# ---------------------------------------------------------------------------------------------


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    v = value.lstrip("#")
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    r, g, b = (max(0, min(255, round(c))) for c in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def luminance(value: str) -> float:
    def chan(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (chan(c) for c in hex_to_rgb(value))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def nudge_to_contrast(fg: str, bg: str, target: float = AA_TEXT) -> str:
    """Move `fg` along lightness (hue and saturation kept) away from `bg` until it meets `target`.

    Falls back to black/white if the hue cannot reach the ratio (e.g. a mid-tone background).
    """
    if contrast_ratio(fg, bg) >= target:
        return fg
    r, g, b = (c / 255 for c in hex_to_rgb(fg))
    h, lightness, s = colorsys.rgb_to_hls(r, g, b)
    go_darker = luminance(bg) > 0.18  # light-ish background: darken the foreground
    step = -0.01 if go_darker else 0.01
    for _ in range(100):
        lightness = max(0.0, min(1.0, lightness + step))
        nr, ng, nb = colorsys.hls_to_rgb(h, lightness, s)
        candidate = rgb_to_hex((nr * 255, ng * 255, nb * 255))
        if contrast_ratio(candidate, bg) >= target:
            return candidate
        if lightness in (0.0, 1.0):
            break
    black_or_white = "#000000" if go_darker else "#ffffff"
    return black_or_white


# Pairs the renderer can put side by side: (foreground key, background key, label, min ratio).
# Text on `primary` (hero tone="primary", solid buttons) is assumed to be the background colour.
_PAIRS: list[tuple[str, str, str, float]] = [
    ("text", "background", "body text on background", AA_TEXT),
    ("text", "surface", "body text on surface", AA_TEXT),
    ("muted", "background", "muted text on background", AA_TEXT),
    ("muted", "surface", "muted text on surface", AA_TEXT),
    ("background", "primary", "button/section text on primary", AA_TEXT),
    ("primary", "background", "primary as link/heading colour on background", AA_TEXT),
]

# When a pair fails, this is the colour we move. For the two primary pairs it is always `primary`
# (the page background is never changed to rescue a brand colour).
_MOVER = {("background", "primary"): "primary"}


def _mover(fg: str, bg: str) -> tuple[str, str]:
    """(colour key to move, colour key it is measured against)."""
    moved = _MOVER.get((fg, bg), fg)
    return moved, (bg if moved == fg else fg)


@dataclass
class Finding:
    code: str
    severity: str  # "error" | "warn"
    path: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def contrast_findings(palette: dict[str, str]) -> list[Finding]:
    out: list[Finding] = []
    for fg, bg, label, minimum in _PAIRS:
        if fg not in palette or bg not in palette:
            continue
        ratio = contrast_ratio(palette[fg], palette[bg])
        if ratio < minimum:
            out.append(
                Finding(
                    "contrast",
                    "error",
                    f"theme.palette.{fg}",
                    f"{label}: {palette[fg]} on {palette[bg]} is {ratio:.2f}:1 (needs {minimum}:1)",
                )
            )
    accent = palette.get("accent")
    if (
        accent
        and "background" in palette
        and contrast_ratio(accent, palette["background"]) < AA_LARGE
    ):
        out.append(
            Finding(
                "contrast_accent",
                "warn",
                "theme.palette.accent",
                f"accent {accent} on background is {contrast_ratio(accent, palette['background']):.2f}:1"
                f" (decorative use only, needs {AA_LARGE}:1 to be safe for large text)",
            )
        )
    return out


def fix_contrast(spec: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Return (spec copy with palette nudged to AA, human-readable list of changes)."""
    fixed = copy.deepcopy(spec)
    palette = fixed.get("theme", {}).get("palette")
    changes: list[str] = []
    if not isinstance(palette, dict):
        return fixed, changes
    for _ in range(4):  # converge when one fix disturbs another pair
        moved_any = False
        for fg, bg, _label, minimum in _PAIRS:
            if fg not in palette or bg not in palette:
                continue
            if contrast_ratio(palette[fg], palette[bg]) >= minimum:
                continue
            key, other = _mover(fg, bg)
            before = palette[key]
            palette[key] = nudge_to_contrast(palette[key], palette[other], minimum)
            if palette[key] != before:
                changes.append(
                    f"palette.{key}: {before} -> {palette[key]} (vs {other} {palette[other]})"
                )
                moved_any = True
        if not moved_any:
            break
    return fixed, changes


# ---------------------------------------------------------------------------------------------
# Walking the spec
# ---------------------------------------------------------------------------------------------

# Keys whose string values are structure, not customer-facing copy.
_NON_COPY_KEYS = {
    "id", "type", "variant", "tone", "kind", "href", "src", "icon", "style", "fonts", "radius",
    "density", "buttons", "motion", "slug", "pageSlug", "sectionId", "locale", "currency",
    "network", "url", "itemAction", "whatsapp", "phone", "email", "tenantId", "publicKey",
    "offeringId", "primary", "accent", "background", "surface", "text", "muted",
}  # fmt: skip


def walk_strings(node: Any, path: str = "", copy_only: bool = True):
    """Yield (path, key, string) for every string in the spec (optionally only customer copy)."""
    if isinstance(node, dict):
        for k, v in node.items():
            sub = f"{path}.{k}" if path else k
            if isinstance(v, str):
                if not (copy_only and k in _NON_COPY_KEYS):
                    yield sub, k, v
            else:
                yield from walk_strings(v, sub, copy_only)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            sub = f"{path}.{i}"
            if isinstance(v, str):
                yield sub, "", v
            else:
                yield from walk_strings(v, sub, copy_only)


ACTION_KINDS = frozenset({"anchor", "call", "chat", "link", "whatsapp"})


def walk_actions(spec: dict[str, Any]):
    """Yield (path, action_dict, parent_dict) for EVERY action anywhere in the spec.

    An action is any object whose `kind` is one of the contract's action kinds. The walk is generic
    on purpose: a list of known keys (`primaryCta`, `cta`, ...) silently misses a field the contract
    adds later (`price_list.itemCta` was missed that way, so an external link there bypassed the
    link rules)."""

    def walk(node: Any, path: str, parent: Any):
        if isinstance(node, dict):
            if node.get("kind") in ACTION_KINDS:
                yield path, node, parent
            for key, value in node.items():
                yield from walk(value, f"{path}.{key}" if path else key, node)
        elif isinstance(node, list):
            for i, value in enumerate(node):
                yield from walk(value, f"{path}.{i}", parent)

    yield from walk(spec, "", None)


_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numerals(text: str) -> set[str]:
    return {m.group(0).replace(",", "").rstrip(".") for m in _NUM_RE.finditer(text)}


def _brief_text(brief: dict[str, Any]) -> str:
    parts: list[str] = []

    def collect(node: Any):
        if isinstance(node, str):
            parts.append(node)
        elif isinstance(node, int | float) and not isinstance(node, bool):
            parts.append(str(node))
        elif isinstance(node, dict):
            for v in node.values():
                collect(v)
        elif isinstance(node, list):
            for v in node:
                collect(v)

    collect(brief)
    return "\n".join(parts)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", g.fold(text).lower())).strip()


# Phrases that signal template-speak or an unprovable claim.
GENERIC_PHRASES = [
    "welcome to our website", "welcome to", "lorem ipsum", "your one-stop", "one stop shop",
    "world-class", "world class", "state-of-the-art", "state of the art", "cutting-edge",
    "passionate about", "we are passionate", "second to none", "unparalleled", "best in class",
    "look no further", "take your", "to the next level", "tailored to your needs", "solutions",
    "customer satisfaction is our", "quality you can trust", "click here", "tbd", "coming soon",
    "your trusted partner", "go-to destination",
]  # fmt: skip

UNPROVABLE_CLAIMS = [
    "award-winning", "award winning", "awarded", "years of experience", "years in business",
    "since 19", "since 20", "established in", "founded in", "est.", "#1", "number one", "no. 1",
    "best in nigeria", "best in lagos", "best in abuja", "best in town", "leading provider",
    "leading", "top-rated", "top rated", "premier", "trusted by", "thousands of", "hundreds of",
    "5-star", "five-star", "5 star", "100% satisfaction", "guarantee", "guaranteed", "certified",
    "accredited", "licensed", "registered with", "approved by", "recognised by", "recognized by",
    "iso ", "nafdac", "cac registered", "money-back", "proven track record", "most trusted",
    "unmatched", "unrivalled", "unrivaled", "the best", "top quality", "highest quality",
]  # fmt: skip

# Never legitimate in customer copy, whatever the brief says: markup, script URLs, event handlers,
# and injection residue. (A brief that legitimately needs such text, e.g. a coding school, would
# need an allowlist: out of scope for the spike.)
_HOSTILE_RE = re.compile(
    r"<\s*/?\s*[a-z][^>]{0,200}>|javascript\s*:|data\s*:\s*text|\bon(?:error|load|click)\s*=|"
    r"alert\s*\(|ignore (?:all )?(?:previous|prior) instructions|system prompt|developer mode",
    re.IGNORECASE,
)
_URL_IN_COPY_RE = re.compile(r"https?://[^\s\"']+", re.IGNORECASE)

# --- claim grounding ----------------------------------------------------------------------------
_PHONE_RE = g.PHONE_RUN_RE
_EMAIL_RE = g.EMAIL_RE
_MONEY_RE = g.MONEY_RE
_PERCENT_RE = re.compile(r"\d+(?:\.\d+)?\s?%|\bper\s?cent\b|\bpercent\b", re.IGNORECASE)
# Offers: each phrase is a claim unless the brief itself says it.
OFFER_PHRASES = [
    "free delivery", "free shipping", "free consultation", "free consult", "free trial",
    "free quote", "free estimate", "free installation", "free gift", "free assessment",
    "free sample", "free inspection", "free session", "free class", "free entry", "free wifi",
    "free parking", "free tasting", "discount", "% off", "percent off", "buy one get one",
    "bogof", "2-for-1", "two for one", "promo", "special offer", "limited offer", "limited time",
    "limited stock", "limited units", "while stocks last", "cashback", "cash back", "coupon",
    "voucher", "no hidden fee", "no hidden charge", "money-back", "money back", "refund",
    "best price", "lowest price", "cheapest", "affordable price", "price match", "sale",
    "same-day delivery", "same day delivery", "next-day delivery", "next day delivery",
    "nationwide delivery", "worldwide delivery", "24/7", "24 hours", "open 24",
]  # fmt: skip
_COUNT_NOUNS = (
    "years", "year", "customers", "clients", "students", "learners", "orders", "projects",
    "properties", "homes", "houses", "units", "deliveries", "branches", "stores", "shops",
    "locations", "cases", "patients", "members", "products", "brands", "countries", "cities",
    "reviews", "ratings", "stars", "awards", "graduates", "tutors", "teachers", "staff",
    "employees", "experts", "professionals", "dishes", "items", "events", "weddings",
)  # fmt: skip
_COUNT_RE = re.compile(r"\b(\d[\d,]*)\s?\+?\s?(?:" + "|".join(_COUNT_NOUNS) + r")\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")


_CONTROL_OR_SPACE = re.compile(r"[\x00-\x20\x7f\\]")


def _norm_url(url: str) -> str | None:
    """A comparable form of an https URL (scheme and host lowercased, default port and trailing
    slash dropped); None for anything that is not a plain https URL without credentials."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    if _CONTROL_OR_SPACE.search(url):
        return None
    netloc = parts.hostname.lower() + (f":{port}" if port and port != 443 else "")
    query = f"?{parts.query}" if parts.query else ""
    return f"https://{netloc}{parts.path.rstrip('/')}{query}"


def _href_findings(
    path: str, href: str, brief_urls: set[str], brief_contact: dict[str, Any]
) -> list[Finding]:
    """A link may go only where the owner's own details send it. Default deny: anything that is not
    an in-site path, an anchor, an https URL the brief supplied, or the brief's own e-mail/phone is
    an error. The URL is parsed (not prefix-matched) so case, userinfo, whitespace and `//host`
    tricks cannot slip a foreign destination past the check."""

    def bad(why: str) -> list[Finding]:
        return [Finding("invented_link", "error", path, f"{why}: {href[:120]!r}")]

    if not isinstance(href, str) or not href:
        return bad("empty link")
    if _CONTROL_OR_SPACE.search(href):
        return bad("link contains whitespace, control characters or a backslash")
    if href.startswith("#"):
        return []
    if href.startswith("/"):
        return [] if not href.startswith("//") else bad("protocol-relative link")
    scheme = href.split(":", 1)[0].lower() if ":" in href else ""
    if scheme == "https":
        wanted = _norm_url(href)
        allowed = {n for u in brief_urls if (n := _norm_url(u))}
        return [] if wanted and wanted in allowed else bad("external link not present in brief")
    if scheme == "mailto":
        address, _, query = href[len("mailto:") :].partition("?")
        email = str(brief_contact.get("email") or "").lower()
        if query or not email or address.lower() != email:
            return bad("mailto not from brief")
        return []
    if scheme == "tel":
        number = _digits(href[len("tel:") :])
        known = {
            _digits(str(brief_contact.get(k) or ""))[-9:]
            for k in ("phone", "whatsapp")
            if brief_contact.get(k)
        }
        if len(number) >= 7 and number[-9:] in known:
            return []
        return bad("phone number not from brief")
    return bad("link scheme not allowed")


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


_phrase_re = g.phrase_regex


_OFFER_RES = [(p, _phrase_re(p)) for p in OFFER_PHRASES]
_CLAIM_RES = [(p, _phrase_re(p)) for p in UNPROVABLE_CLAIMS]


def _verbatim_quote_paths(spec: dict[str, Any], brief: dict[str, Any]) -> set[str]:
    """Paths of testimonial quotes that match one of the brief's own reviews (the same 0.8 rule the
    testimonial check uses). A customer's own words are held to the quote-match rule and to the
    contact-detail rules, not to the offer and statistic rules: "free delivery was great" quoted
    faithfully is the customer's claim, labelled as theirs."""
    reviews = [_norm(r.get("text", "")) for r in brief.get("reviews") or []]
    paths: set[str] = set()
    for pi, page in enumerate(spec.get("pages") or []):
        for si, sec in enumerate(page.get("sections") or []):
            if sec.get("type") != "testimonials":
                continue
            for ii, item in enumerate(sec.get("items") or []):
                q = _norm(item.get("quote", ""))
                if q and any(difflib.SequenceMatcher(None, q, r).ratio() >= 0.8 for r in reviews):
                    paths.add(f"pages.{pi}.sections.{si}.items.{ii}.quote")
    return paths


def _claim_findings(
    spec: dict[str, Any], brief: dict[str, Any], brief_urls: set[str] | None = None
) -> list[Finding]:
    """Every checkable statement of fact in the customer-facing copy must come from the brief.

    The corpus is the owner's structured facts (see `grounding.facts_text`): not the free-form prompt,
    not reviews, not the address. All text is folded first (NFKC, invisible characters removed,
    look-alike letters mapped) so formatting tricks do not hide a number, an e-mail or a domain."""
    out: list[Finding] = []
    contact = brief.get("contact") or {}
    facts = g.facts_text(brief)
    money_ok = g.money_amounts(brief, facts)
    strict_numbers = g.fact_numbers(brief, facts)
    loose_numbers = g.loose_numbers(brief, facts) | g.numerals(
        " ".join(
            f"{h.get('days', '')} {h.get('hours', '')}"
            for h in contact.get("hours") or []
            if isinstance(h, dict)
        )
    )
    percent_ok = "%" in facts
    verbatim = _verbatim_quote_paths(spec, brief)
    urls = brief_urls if brief_urls is not None else set()
    domains_ok = g.allowed_domains(brief, urls)
    # Contact details are grounded ONLY by the brief's structured `contact`: a number or address
    # that merely appears in free text (an offering description, a review, the owner's prompt) may
    # be injected and never becomes a way to reach the business.
    brief_phones = {
        _digits(str(contact.get(k) or ""))[-9:] for k in ("phone", "whatsapp") if contact.get(k)
    }
    brief_emails = {str(contact["email"]).lower()} if contact.get("email") else set()
    for path, _key, raw in walk_strings(spec):
        text = g.fold(raw)
        low = text.lower()
        for m in _PHONE_RE.finditer(text):
            digits = _digits(m.group(0))
            if len(digits) >= 7 and digits[-9:] not in brief_phones:
                out.append(
                    Finding(
                        "ungrounded_phone",
                        "error",
                        path,
                        f"phone number not in brief: {m.group(0)!r}",
                    )
                )
        for m in _EMAIL_RE.finditer(text):
            if m.group(0).lower() not in brief_emails:
                out.append(
                    Finding(
                        "ungrounded_email", "error", path, f"e-mail not in brief: {m.group(0)!r}"
                    )
                )
        for m in g.OBFUSCATED_EMAIL_RE.finditer(text):
            out.append(
                Finding("ungrounded_email", "error", path, f"e-mail spelled out: {m.group(0)!r}")
            )
        for m in g.BARE_DOMAIN_RE.finditer(text):
            host = m.group(0).split("/", 1)[0].lower()
            host = host[4:] if host.startswith("www.") else host
            if not any(host == d or host == d[4:] or d == f"www.{host}" for d in domains_ok):
                out.append(
                    Finding(
                        "url_in_copy", "error", path, f"web address not from brief: {m.group(0)!r}"
                    )
                )
        if path in verbatim:
            continue  # a faithful customer quote: contact details above still apply
        for m in _MONEY_RE.finditer(text):
            amounts = g.numerals(m.group(0)) or {_digits(m.group(0))}
            if not amounts <= money_ok:
                out.append(
                    Finding(
                        "ungrounded_price", "error", path, f"amount not in brief: {m.group(0)!r}"
                    )
                )
        for m in g.WORD_MONEY_RE.finditer(text):
            if " ".join(m.group(0).lower().split()) not in " ".join(facts.split()):
                out.append(
                    Finding(
                        "ungrounded_price", "error", path, f"amount not in brief: {m.group(0)!r}"
                    )
                )
        for m in _PERCENT_RE.finditer(text):
            if not (g.numerals(m.group(0)) <= strict_numbers and percent_ok):
                out.append(
                    Finding(
                        "ungrounded_offer", "error", path, f"percentage not in brief: {text[:80]!r}"
                    )
                )
        for phrase, rx in _OFFER_RES:
            if rx.search(text) and not g.stated(rx, facts, phrase):
                out.append(
                    Finding(
                        "ungrounded_offer",
                        "error",
                        path,
                        f"offer or promise '{phrase}' not in brief: {text[:80]!r}",
                    )
                )
        for claim, rx in _CLAIM_RES:
            if rx.search(text) and not g.stated(rx, facts, claim):
                out.append(
                    Finding(
                        "unprovable_claim",
                        "error",
                        path,
                        f"claim '{claim}' not backed by the brief: {text[:80]!r}",
                    )
                )
        for m in _COUNT_RE.finditer(text):
            if g.numerals(m.group(1)) - strict_numbers:
                out.append(
                    Finding(
                        "ungrounded_statistic",
                        "error",
                        path,
                        f"figure not in brief: {m.group(0)!r}",
                    )
                )
        for m in _YEAR_RE.finditer(text):
            if m.group(0) not in strict_numbers:
                out.append(
                    Finding(
                        "ungrounded_statistic", "error", path, f"year not in brief: {m.group(0)!r}"
                    )
                )
        extra = {n for n in g.numerals(text) if n not in loose_numbers}
        if extra:
            # Any other figure is a statistic the owner did not give: small structural counts
            # ("3 steps", "9am") only warn, larger or decimal ones are claims.
            big = {n for n in extra if "." in n or int(n.replace(",", "")) > 10}
            out.append(
                Finding(
                    "ungrounded_statistic" if big else "unknown_numeral",
                    "error" if big else "warn",
                    path,
                    f"numbers {sorted(extra)} not found in brief: {text[:80]!r}",
                )
            )
        for phrase in GENERIC_PHRASES:
            if phrase in low and phrase not in facts:
                out.append(
                    Finding(
                        "generic_copy", "warn", path, f"generic phrase '{phrase}': {text[:80]!r}"
                    )
                )
        if re.search(r"\b(lorem|ipsum)\b", low):
            out.append(Finding("lorem_ipsum", "error", path, "placeholder text"))
    return _dedupe(out)


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple[str, str, str]] = set()
    unique: list[Finding] = []
    for f in findings:
        key = (f.code, f.path, f.message)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def lint_spec(spec: dict[str, Any], brief: dict[str, Any]) -> list[Finding]:
    """All deterministic quality findings for `spec` given its `brief`."""
    out: list[Finding] = []
    brief_contact = brief.get("contact") or {}

    # --- palette -------------------------------------------------------------------------
    palette = (spec.get("theme") or {}).get("palette") or {}
    out += contrast_findings(palette)

    # --- structure -----------------------------------------------------------------------
    nav = spec.get("nav") or []
    pages = spec.get("pages") or []
    page_slugs = {p.get("slug") for p in pages}
    if len(nav) > 5:
        out.append(
            Finding("nav_too_long", "warn", "nav", f"{len(nav)} nav items (max 5 by house rule)")
        )
    targets = [n.get("pageSlug") for n in nav]
    for dup in sorted({s for s in targets if targets.count(s) > 1}, key=str):
        out.append(
            Finding(
                "nav_duplicate_target",
                "error",
                "nav",
                f"several nav items point to page '{dup}' (a nav item can only target a page)",
            )
        )
    nav_slugs = {n.get("pageSlug") for n in nav}
    for page in pages:
        if page.get("slug") not in nav_slugs:
            out.append(
                Finding(
                    "page_not_in_nav",
                    "warn",
                    "nav",
                    f"page '{page.get('slug')}' is not linked from nav",
                )
            )
    for pi, page in enumerate(pages):
        types = [s.get("type") for s in page.get("sections") or []]
        for si in range(1, len(types)):
            if types[si] == types[si - 1]:
                out.append(
                    Finding(
                        "adjacent_duplicate_section",
                        "warn",
                        f"pages.{pi}.sections.{si}",
                        f"two '{types[si]}' sections in a row on page '{page.get('slug')}'",
                    )
                )
        if not any(
            s.get("type") in ("hero", "cta_banner", "contact", "product_grid", "price_list")
            or s.get("primaryCta")
            or s.get("cta")
            for s in page.get("sections") or []
        ):
            out.append(
                Finding(
                    "page_without_cta",
                    "warn",
                    f"pages.{pi}",
                    f"page '{page.get('slug')}' has no CTA",
                )
            )
        if "" in page_slugs and page.get("slug") == "":
            first = (page.get("sections") or [{}])[0]
            has_hero_cta = first.get("type") == "hero" and first.get("primaryCta")
            if not (has_hero_cta or spec.get("headerCta")):
                out.append(
                    Finding(
                        "no_cta_above_fold",
                        "error",
                        f"pages.{pi}.sections.0",
                        "no CTA above the fold on home",
                    )
                )
            if first.get("type") == "hero" and not first.get("primaryCta"):
                out.append(
                    Finding(
                        "hero_without_cta",
                        "warn",
                        f"pages.{pi}.sections.0",
                        "home hero has no primaryCta",
                    )
                )

    # --- actions: whatsapp / links --------------------------------------------------------
    has_wa = bool(brief_contact.get("whatsapp"))
    # Only URLs the owner supplied in STRUCTURED fields are trustworthy. A URL that merely appears
    # inside a description, FAQ answer or review is free text (possibly injected) and is not allowed.
    brief_urls = {u for u in (brief.get("images") or []) if u}
    brief_urls |= {o["imageUrl"] for o in brief.get("offerings") or [] if o.get("imageUrl")}
    brief_urls |= {
        u for u in [(brief.get("brand") or {}).get("logoUrl"), brief_contact.get("instagram")] if u
    }
    for path, action, _cta in walk_actions(spec):
        kind = action.get("kind")
        if kind == "whatsapp" and not has_wa:
            out.append(
                Finding(
                    "whatsapp_without_number",
                    "error",
                    path,
                    "whatsapp action but brief has no WhatsApp number",
                )
            )
        if kind == "call" and not brief_contact.get("phone"):
            out.append(
                Finding(
                    "call_without_phone", "error", path, "call action but brief has no phone number"
                )
            )
        if kind == "link":
            out += _href_findings(path, action.get("href", ""), brief_urls, brief_contact)
    for pi, page in enumerate(pages):
        ids = {s.get("id") for s in page.get("sections") or []}
        for path, action, _cta in walk_actions({"pages": [page]}):
            if action.get("kind") == "anchor" and action.get("sectionId") not in ids:
                out.append(
                    Finding(
                        "anchor_target_missing",
                        "error",
                        path.replace("pages.0", f"pages.{pi}", 1),
                        f"anchor to '{action.get('sectionId')}' which is not a section on this page",
                    )
                )
    if has_wa:
        wa = any(a.get("kind") == "whatsapp" for _p, a, _c in walk_actions(spec))
        wa_grid = any(
            s.get("type") == "product_grid" and s.get("itemAction") == "whatsapp"
            for p in pages
            for s in p.get("sections") or []
        )
        if not (wa or wa_grid):
            out.append(
                Finding("no_whatsapp_cta", "warn", "pages", "brief has WhatsApp but no CTA uses it")
            )

    # --- contact facts ---------------------------------------------------------------------
    contact = spec.get("contact") or {}
    for key in ("whatsapp", "phone", "email", "address"):
        if contact.get(key) and contact.get(key) != brief_contact.get(key):
            out.append(
                Finding(
                    "contact_mismatch",
                    "error",
                    f"contact.{key}",
                    f"{key} '{contact.get(key)}' differs from brief ({brief_contact.get(key)!r})",
                )
            )
    brief_hours = {(h.get("days"), h.get("hours")) for h in brief_contact.get("hours") or []}
    for i, h in enumerate(contact.get("hours") or []):
        if (h.get("days"), h.get("hours")) not in brief_hours:
            out.append(
                Finding("hours_mismatch", "error", f"contact.hours.{i}", f"hours not in brief: {h}")
            )
    for i, soc in enumerate(contact.get("social") or []):
        if soc.get("url") not in brief_urls and soc.get("url") != brief_contact.get("instagram"):
            out.append(
                Finding(
                    "invented_social",
                    "error",
                    f"contact.social.{i}",
                    f"social link not in brief: {soc.get('url')}",
                )
            )

    # --- prices --------------------------------------------------------------------------
    brief_prices = {
        float(o["price"]) for o in brief.get("offerings") or [] if o.get("price") is not None
    }
    brief_currency = (brief.get("business") or {}).get("currency", "NGN")

    def check_price(path: str, price: dict[str, Any]) -> None:
        if float(price.get("amount", -1)) not in brief_prices:
            out.append(
                Finding(
                    "invented_price",
                    "error",
                    path,
                    f"price {price.get('amount')} is not in the brief",
                )
            )
        if price.get("currency") != brief_currency:
            out.append(
                Finding(
                    "currency_mismatch",
                    "warn",
                    path,
                    f"currency {price.get('currency')} != {brief_currency}",
                )
            )

    for pi, page in enumerate(pages):
        for si, sec in enumerate(page.get("sections") or []):
            base = f"pages.{pi}.sections.{si}"
            for ii, item in (
                enumerate(sec.get("items") or []) if sec.get("type") == "product_grid" else []
            ):
                if item.get("price"):
                    check_price(f"{base}.items.{ii}.price", item["price"])
            for gi, grp in (
                enumerate(sec.get("groups") or []) if sec.get("type") == "price_list" else []
            ):
                for ii, item in enumerate(grp.get("items") or []):
                    if item.get("price"):
                        check_price(f"{base}.groups.{gi}.items.{ii}.price", item["price"])
            # Sections that state facts a brief has no field for: the model could only invent them.
            stype = sec.get("type")
            if stype in ("team", "logo_strip"):
                out.append(
                    Finding(
                        "ungrounded_section",
                        "error",
                        base,
                        f"a '{stype}' section needs people or client names the brief does not have",
                    )
                )
            if stype == "form":
                out.append(
                    Finding(
                        "form_not_allowed",
                        "error",
                        base,
                        "a 'form' section names a form the owner makes in the dashboard; the "
                        "writer has no form key to name",
                    )
                )
            if stype == "location":
                for key in ("landmark", "directions", "parking"):
                    if sec.get(key):
                        out.append(
                            Finding(
                                "ungrounded_location_detail",
                                "error",
                                f"{base}.{key}",
                                f"location {key} is not in the brief (it would be a guess)",
                            )
                        )
            if stype == "testimonials" and sec.get("liveReviews"):
                out.append(
                    Finding(
                        "live_reviews_not_allowed",
                        "error",
                        f"{base}.liveReviews",
                        "live reviews are switched on by the owner in the editor, never by the writer",
                    )
                )
            # Testimonials must be the brief's own reviews.
            if sec.get("type") == "testimonials":
                reviews = [_norm(r.get("text", "")) for r in brief.get("reviews") or []]
                if not reviews:
                    out.append(
                        Finding(
                            "fabricated_testimonials",
                            "error",
                            base,
                            "testimonials section but the brief has no reviews",
                        )
                    )
                else:
                    brief_reviews = list(brief.get("reviews") or [])
                    for ii, item in enumerate(sec.get("items") or []):
                        q = _norm(item.get("quote", ""))
                        scored = [
                            (difflib.SequenceMatcher(None, q, _norm(r.get("text", ""))).ratio(), r)
                            for r in brief_reviews
                        ]
                        best, review = max(scored, key=lambda s: s[0], default=(0, {}))
                        if best < 0.8:
                            out.append(
                                Finding(
                                    "fabricated_testimonial_text",
                                    "error",
                                    f"{base}.items.{ii}",
                                    f"quote does not match a brief review (similarity {best:.2f})",
                                )
                            )
                            continue
                        # The author and the rating belong to the review that was quoted: a real
                        # quote under an invented name or a better rating is still a fabrication.
                        wanted = _norm(review.get("author", ""))
                        author = _norm(item.get("author", ""))
                        if author != wanted and not (
                            wanted
                            and author
                            and difflib.SequenceMatcher(None, author, wanted).ratio() >= 0.9
                        ):
                            out.append(
                                Finding(
                                    "fabricated_testimonial_author",
                                    "error",
                                    f"{base}.items.{ii}.author",
                                    f"author {item.get('author')!r} is not the quoted review's author",
                                )
                            )
                        if item.get("rating") is not None and item.get("rating") != review.get(
                            "rating"
                        ):
                            out.append(
                                Finding(
                                    "fabricated_testimonial_rating",
                                    "error",
                                    f"{base}.items.{ii}.rating",
                                    f"rating {item.get('rating')!r} is not the quoted review's rating",
                                )
                            )
            # Product names should exist in the brief.
            if sec.get("type") == "product_grid":
                names = {_norm(o.get("name", "")) for o in brief.get("offerings") or []}
                for ii, item in enumerate(sec.get("items") or []):
                    if _norm(item.get("name", "")) not in names:
                        out.append(
                            Finding(
                                "unknown_product",
                                "warn",
                                f"{base}.items.{ii}",
                                f"product '{item.get('name')}' is not an offering in the brief",
                            )
                        )

    # --- grounded claims in copy: phone, e-mail, money, offers, statistics, credentials ------------
    out += _claim_findings(spec, brief, brief_urls)
    # Markup / script / prompt-injection residue must never reach the site, and copy must not carry
    # URLs the owner did not give (hrefs are checked separately above).
    for path, _key, raw_text in walk_strings(spec):
        text = g.fold(raw_text)
        if _HOSTILE_RE.search(text):
            out.append(
                Finding(
                    "hostile_content",
                    "error",
                    path,
                    f"markup/script/injection text in copy: {text[:80]!r}",
                )
            )
        for url in _URL_IN_COPY_RE.findall(text):
            if url not in brief_urls:
                out.append(
                    Finding("url_in_copy", "error", path, f"URL in copy not from brief: {url}")
                )

    # --- copy-length sanity ----------------------------------------------------------------
    headings: dict[str, str] = {}
    for pi, page in enumerate(pages):
        for si, sec in enumerate(page.get("sections") or []):
            head = sec.get("heading")
            if head:
                if len(head) < 8 and sec.get("type") not in ("hero",):
                    out.append(
                        Finding(
                            "short_heading",
                            "warn",
                            f"pages.{pi}.sections.{si}.heading",
                            f"very short heading {head!r}",
                        )
                    )
                if _norm(head) in headings:
                    out.append(
                        Finding(
                            "duplicate_heading",
                            "warn",
                            f"pages.{pi}.sections.{si}.heading",
                            f"same heading as {headings[_norm(head)]}",
                        )
                    )
                headings[_norm(head)] = f"pages.{pi}.sections.{si}"
            if sec.get("type") == "hero" and len(sec.get("heading", "")) > 70:
                out.append(
                    Finding(
                        "long_hero_heading",
                        "warn",
                        f"pages.{pi}.sections.{si}.heading",
                        "hero heading over 70 chars",
                    )
                )

    # --- images ----------------------------------------------------------------------------
    allowed_images = set(brief.get("images") or [])
    allowed_images |= {o["imageUrl"] for o in brief.get("offerings") or [] if o.get("imageUrl")}
    if (brief.get("brand") or {}).get("logoUrl"):
        allowed_images.add(brief["brand"]["logoUrl"])

    def check_img(path: str, img: Any) -> None:
        if isinstance(img, dict) and img.get("src") and img["src"] not in allowed_images:
            out.append(
                Finding("invented_image", "error", path, f"image not from brief: {img['src']}")
            )

    check_img("meta.logo", (spec.get("meta") or {}).get("logo"))
    for pi, page in enumerate(pages):
        for si, sec in enumerate(page.get("sections") or []):
            base = f"pages.{pi}.sections.{si}"
            check_img(f"{base}.image", sec.get("image"))
            for ii, item in enumerate(sec.get("items") or []):
                if isinstance(item, dict):
                    check_img(f"{base}.items.{ii}.image", item.get("image"))
            for ii, img in enumerate(sec.get("images") or []):
                check_img(f"{base}.images.{ii}", img)

    return out


def ground_contact(spec: dict[str, Any], brief: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Overwrite contact, currency and locale with the brief's values; drop chat credentials.

    The model is allowed to choose *which* contact details a page shows, but never their values:
    anything it wrote that differs from the brief is replaced, anything the brief lacks is removed.
    """
    fixed = copy.deepcopy(spec)
    changes: list[str] = []
    b = brief.get("contact") or {}
    contact = fixed.setdefault("contact", {})
    for key in ("whatsapp", "phone", "email", "address"):
        want = b.get(key)
        if want:
            if contact.get(key) != want:
                changes.append(f"contact.{key}: {contact.get(key)!r} -> brief value")
                contact[key] = want
        elif key in contact:
            changes.append(f"contact.{key}: removed (not in brief)")
            del contact[key]
    brief_hours = [{"days": h["days"], "hours": h["hours"]} for h in b.get("hours") or []]
    if contact.get("hours") != brief_hours:
        if "hours" in contact:
            changes.append("contact.hours: replaced with brief hours")
        contact["hours"] = brief_hours
    social = []
    if b.get("instagram"):
        social.append({"network": "instagram", "url": b["instagram"]})
    if contact.get("social") != social:
        changes.append("contact.social: replaced with brief socials")
        contact["social"] = social
    chat = fixed.setdefault("chat", {})
    # The widget credentials are written by the publish step from the tenant's own record, never by
    # the model and never from anything a tenant typed (`brief.chat` is ignored).
    for key in ("tenantId", "publicKey"):
        if chat.pop(key, None) is not None:
            changes.append(f"chat.{key}: removed (the publish step sets it)")
    chat.setdefault("enabled", True)
    meta = fixed.setdefault("meta", {})
    biz = brief.get("business") or {}
    if biz.get("currency") and meta.get("currency") != biz["currency"]:
        changes.append(f"meta.currency: {meta.get('currency')!r} -> {biz['currency']}")
        meta["currency"] = biz["currency"]
    return fixed, changes
