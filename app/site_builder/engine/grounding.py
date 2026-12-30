"""T6: claim grounding for bundles (a port of the spec path's gate, `linter.py` / `grounding.py`).

Find the statements of fact in a site's copy that nothing the customer supplied supports: phone
numbers, e-mails, links, prices, street addresses, statistics ("10 years", "98%", "5,000 customers"),
badges ("Most chosen", "Award winning", "Free delivery") and testimonials. What counts as supplied is the
brief (business, offerings, FAQs, hours) and the customer's own messages. The comparison is on folded
text (`grounding.fold`: look-alike letters, full-width digits, invisible characters) so a number split by
no-break spaces is still the same number.

It is a net, not a proof: it catches the invention the models were measured to produce (invented badges
and statistics). A claim the net finds goes back to the model once; a second miss fails the job (T4).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote

from app.site_builder.bundle.html_rules import strip_comments
from app.site_builder.bundle.model import Bundle
from app.site_builder.bundle.urls import UrlInfo, climbs, is_frame_allowed, parse_url
from app.site_builder.bundle.video import MARKER, video_key
from app.site_builder.engine.types import Brief, Claim
from app.site_builder.grounding import (
    EMAIL_RE,
    MONEY_RE,
    OBFUSCATED_EMAIL_RE,
    PHONE_RUN_RE,
    WORD_MONEY_RE,
    fold,
    money_amounts,
    numerals,
    offering_prices,
    phrase_regex,
    stated,
)

# Attributes whose text a visitor, a screen reader or a search engine reads.
_TEXT_ATTRS = {"alt", "title", "aria-label", "placeholder", "label", "value"}
_PART_TEXT_ATTRS = {"message", "label", "prompt", "submit", "success", "heading", "text"}
_SKIP_TAGS = {"script", "style", "template"}

BADGES = (
    "most chosen",
    "most popular",
    "most loved",
    "most picked",
    "best seller",
    "bestseller",
    "best selling",
    "top seller",
    "top rated",
    "highest rated",
    "award winning",
    "award-winning",
    "number one",
    "no. 1",
    "#1",
    "trusted by",
    "as seen on",
    "as featured in",
    "money back guarantee",
    "money-back guarantee",
    "satisfaction guaranteed",
    "guaranteed",
    "free delivery",
    "free shipping",
    "free consultation",
    "free quote",
    "free trial",
    "free estimate",
    "free installation",
    "certified",
    "licensed",
    "accredited",
    "voted best",
    "best in",
    "leading",
)
_BADGE_RES = [(b, phrase_regex(b)) for b in BADGES]
_RATING = re.compile(r"\b[1-5](?:\.\d)?\s?(?:/\s?5|[- ]stars?)\b|\brated\s+\d(?:\.\d)?\b", re.I)
_STATS = re.compile(
    r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s?(?:\+|%|percent\b)"
    r"|(?<![\w.])(\d[\d,]*)\+?\s+(?:years?|yrs?|customers?|clients?|students?|patients?|orders?"
    r"|projects?|products?|stores?|branches|locations?|members?|reviews?|ratings?|cases|users?"
    r"|downloads?|awards?|deliveries|weddings?|events?|families|businesses|companies|graduates?"
    r"|brands?|countries|cities|staff|employees|experts?|lawyers?|engineers?|chefs?)\b",
    re.I,
)
_SINCE = re.compile(
    r"\b(?:since|est\.?|established(?: in)?|founded(?: in)?|serving since)\s+((?:19|20)\d\d)\b",
    re.I,
)
_STREET_WORDS = (
    r"Street|St\.?|Road|Rd\.?|Avenue|Ave\.?|Close|Crescent|Drive|Lane|Way|Boulevard|Blvd\.?|Estate"
    r"|Layout|Market|Plaza|Mall|Junction|Expressway|Highway|Court|Square|Terrace"
)
_ADDRESS = re.compile(
    rf"\b(?:(?:plot|block|no\.?|suite|shop|house|number)\s+)?\d{{1,5}}[A-Za-z]?,?\s+"
    rf"(?:[A-Z][\w'’.-]*\s+){{0,3}}(?:{_STREET_WORDS})\b",
    re.I,
)
_LINK_SCHEMES = ("tel:", "mailto:", "sms:", "whatsapp:")
_WHATSAPP_HOSTS = ("wa.me", "api.whatsapp.com")
# what a browser drops from anywhere in an address, and every way it accepts the start of a web one
_URL_DROPPED = re.compile(r"[\t\n\r\x00]")
# "https:", "http:\\" and also "///host": each takes a browser to the host that follows
_WEB_START = re.compile(r"^(?:https?:[/\\]*|[/\\]{2,})", re.IGNORECASE)
_EDGES = "".join(chr(c) for c in range(0x21))
# A link in the owner's own words: a run with no spaces, quotes or invisible characters in it.
_WORD = re.compile(r"[^\s<>\"'`\u200b-\u200f\u2060\ufeff]+")
_FROM_SCHEME = re.compile(r"https?://.*", re.IGNORECASE)
# the only ways a chat link names one person, or nobody (a "share this" link)
# a number, in the link's own spellings; also as a catalogue (`/c/`) or product (`/p/<id>/`) link
_ONE_NUMBER_PATH = re.compile(r"(?:/c|/p/\d{1,20})?/((?:\d|%20|%2[Bb]|[\s().+-])+)/?")
_SHARE_PATHS = ("/", "/send", "/send/")
_GOOGLE_HOSTS = ("google.com",)  # compared without "www.", as every host is
_HOSTS_FREE = (
    "www.youtube-nocookie.com",
    "res.cloudinary.com",
)


_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source"}
    | {"track", "wbr"}
)
_QUOTE_TAGS = frozenset({"blockquote", "q"})


def _is_map(address: str) -> bool:
    info = parse_url(address)
    return info.host == "www.google.com" and is_frame_allowed(info)


class _Text(HTMLParser):
    """Visible text and the attribute texts of one section, plus its links and its quotes.

    A quote inside an element marked `data-luran-sample` is a SAMPLE the owner is shown and the publish
    gate refuses to publish (`bundle/samples.py`); it is not a claim about real customers, so it is
    kept apart from the quotes that are."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        self.tags: set[str] = set()
        self.quotes: list[str] = []  # the text of each real (not sample) quote, in order
        self.videos: list[str] = []  # the link of each video marker, and of each frame but a map
        self.review_marked = False  # microdata that says "this is a review", outside a sample
        self._skip = 0
        self._stack: list[tuple[str, bool]] = []  # (tag, is a sample element)
        self._open_quotes: list[tuple[str, list[str]]] = []  # (tag, text so far) of real quotes

    @property
    def _in_sample(self) -> bool:
        return any(is_sample for _tag, is_sample in self._stack)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        if tag in _SKIP_TAGS:
            self._skip += 1
        names: dict[str, str] = {}
        for k, v in attrs:
            names.setdefault(k, v or "")  # a browser takes the first of a doubled attribute
        is_sample = "data-luran-sample" in names
        if tag not in _VOID_TAGS:
            self._stack.append((tag, is_sample))
        in_sample = self._in_sample
        for key, value in names.items():
            if key in _TEXT_ATTRS or (tag.startswith("luran-") and key in _PART_TEXT_ATTRS):
                if value.strip():
                    self.parts.append(value)
        if tag in ("a", "area"):  # `xlink:href` is how an `<a>` inside `<svg>` may name it
            self.links += [names[k] for k in ("href", "xlink:href") if names.get(k)]
        if names.get(MARKER, "").strip():
            self.videos.append(names[MARKER])
        if tag == "iframe" and names.get("src", "").strip() and not _is_map(names["src"]):
            self.videos.append(names["src"])
        if names.get("itemprop", "").lower() == "review" and not in_sample:
            self.review_marked = True
        if tag in _QUOTE_TAGS and not in_sample:
            self._open_quotes.append((tag, []))

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        if self._open_quotes and self._open_quotes[-1][0] == tag:
            self.quotes.append(" ".join("".join(self._open_quotes.pop()[1]).split()))
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break

    def handle_data(self, data: str) -> None:
        if not self._skip and data.strip():
            self.parts.append(data)
        for _tag, text in self._open_quotes:
            text.append(data)

    def text(self) -> str:
        return "\n".join(self.parts)

    def flush(self) -> None:
        """Quotes the markup never closed still count, as what was read of them."""
        while self._open_quotes:
            self.quotes.append(" ".join("".join(self._open_quotes.pop()[1]).split()))


def _strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in _strings(v)]
    if isinstance(node, list):
        return [s for v in node for s in _strings(v)]
    if isinstance(node, int | float) and not isinstance(node, bool):
        return [str(node)]
    return []


def _supplied(brief: Brief) -> list[str]:
    """Each thing the customer supplied, as they wrote it."""
    parts = _strings(brief.business) + _strings(brief.offerings) + _strings(brief.faqs)
    parts += _strings(brief.hours) + _strings(brief.reviews)
    parts += list(brief.user_messages) + [brief.prompt]
    if brief.whatsapp_number:
        parts.append(brief.whatsapp_number)
    return [p for p in parts if p]


def _owner_links(brief: Brief) -> set[str]:
    """`video_key` of every link the customer wrote. Whole links only: an id or address that merely
    appears inside their phone number or a longer link is not theirs."""
    keys: set[str] = set()
    for text in _supplied(brief):
        for word in _WORD.findall(text):
            found = _FROM_SCHEME.search(word)
            link = found.group(0) if found else word.lstrip("([{*")
            link = link.rstrip(".,;:!?)]}*")
            if "." in link:
                keys.add(video_key(link))
    return keys


def facts_corpus(brief: Brief) -> str:
    """Everything the customer supplied, folded and lower-cased: the structured brief and their own
    messages (the request included). The project brief is NOT evidence: a model wrote it, from an
    exchange that includes the assistant's own reply, so a claim the model invented must not be able to
    vouch for itself on the next job (it is prompt context only)."""
    return fold("\n".join(_supplied(brief))).lower()


def _brief_numbers(brief: Brief, corpus: str) -> tuple[set[str], set[str], set[str]]:
    """(figures that may appear as counts, money amounts, phone digit tails) the customer supplied."""
    shape = {"offerings": [{"price": o.get("price")} for o in brief.offerings]}
    figures = numerals(corpus) | offering_prices(shape)
    money = money_amounts(shape, corpus)
    phones = {re.sub(r"\D", "", m.group(0))[-9:] for m in PHONE_RUN_RE.finditer(corpus)}
    return figures, money, phones


def _hosts_in(corpus: str) -> set[str]:
    hosts = {m.group(1).lower() for m in re.finditer(r"https?://([^\s/\"'<>]+)", corpus)}
    hosts |= {m.group(0).lower() for m in re.finditer(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b", corpus)}
    return hosts


def _claims_in_text(
    text: str,
    where: tuple[str, str | None],
    *,
    corpus: str,
    figures: set[str],
    money: set[str],
    phones: set[str],
    year: str,
    out: list[Claim],
) -> None:
    page, section_id = where
    folded = fold(text)

    def add(kind: str, shown: str) -> None:
        claim = Claim(kind, " ".join(shown.split())[:80], page, section_id)
        if claim not in out:
            out.append(claim)

    for m in PHONE_RUN_RE.finditer(folded):
        if re.sub(r"\D", "", m.group(0))[-9:] not in phones:
            add("phone", m.group(0))
    for rx in (EMAIL_RE, OBFUSCATED_EMAIL_RE):
        for m in rx.finditer(folded):
            if m.group(0).lower() not in corpus:
                add("email", m.group(0))
    for rx in (MONEY_RE, WORD_MONEY_RE):
        for m in rx.finditer(folded):
            amounts = numerals(m.group(0)) or {re.sub(r"\D", "", m.group(0))}
            if not amounts <= money:
                add("price", m.group(0))
    for m in _ADDRESS.finditer(folded):
        if " ".join(m.group(0).lower().split()) not in corpus:
            add("address", m.group(0))
    for m in _STATS.finditer(folded):
        figure = (m.group(1) or m.group(2) or "").replace(",", "").rstrip(".")
        if m.group(2) and len(figure) > 1 and figure.startswith("0"):
            continue  # "01 Weddings", "02 Portraits": a zero-padded list label, never a count
        if figure and figure not in figures:
            add("statistic", m.group(0))
    for m in _SINCE.finditer(folded):
        if m.group(1) not in figures and m.group(1) != year:
            add("statistic", m.group(0))
    for m in _RATING.finditer(folded):
        if not numerals(m.group(0)) <= figures:
            add("statistic", m.group(0))
    lowered = folded.lower()
    for badge, rx in _BADGE_RES:
        found = rx.search(lowered)
        if found and not stated(rx, corpus, badge):
            add("badge", folded[found.start() : found.end()])


def _bare_host(host: str) -> str:
    """A site's name with or without "www." and a sentence's punctuation after it."""
    host = host.rstrip(".,;:!?)]}")
    return host[4:] if host.startswith("www.") and "." in host[4:] else host


def _google_page(info: UrlInfo) -> bool:
    """A map or a search. Other Google addresses (`/url?q=`, `/amp/`) send the visitor elsewhere,
    and so does a search that asks for the first result (`btnI`)."""
    if climbs(info.path):
        return False
    if info.path == "/maps" or info.path.startswith("/maps/"):
        return True
    return info.path == "/search" and "btni" not in unquote(info.query).lower()


def _is_owners_number(written: str, phones: set[str]) -> bool:
    """One phone number, spelled any of the usual ways, that the owner gave. Never digits picked out
    of a longer string: two numbers run together would be judged by the second."""
    number = re.sub(r"[\s().+-]", "", unquote(written))
    return bool(re.fullmatch(r"\d{1,15}", number)) and number[-9:] in phones


def _chat_claim(written: str, path: str, query: str, owners: set[str], phones: set[str]) -> str:
    """The kind of claim a WhatsApp link makes, or "" when it reaches nobody but the owner."""
    numbers = parse_qs(query).get("phone", [])
    if found := _ONE_NUMBER_PATH.fullmatch(path):
        numbers.append(found.group(1))
    elif path not in _SHARE_PATHS and video_key(written) not in owners:
        return "link"  # a catalogue or message link names its person some other way
    if all(_is_owners_number(number, phones) for number in numbers):
        return ""
    return "phone"


def _link_claims(
    links: list[str],
    where: tuple[str, str | None],
    corpus: str,
    owners: set[str],
    out: list[Claim],
) -> None:
    page, section_id = where
    known = {_bare_host(h) for h in _hosts_in(corpus)}
    free = {_bare_host(h) for h in _HOSTS_FREE}
    phones = {re.sub(r"\D", "", m.group(0))[-9:] for m in PHONE_RUN_RE.finditer(corpus)}
    mails = {m.group(0) for m in EMAIL_RE.finditer(corpus)}  # whole addresses, not substrings
    for raw in links:
        # the address as a browser reads it, whichever kind it is
        written = _URL_DROPPED.sub("", raw).strip(_EDGES)
        href = fold(written)
        low = href.lower()
        kind, shown = "", href
        if low.startswith(("tel:", "sms:")):
            number, *extras = re.split(r"[?&;]", href.split(":", 1)[1])
            number = number.removeprefix("//")
            # only the message text may follow: other fields can name more people
            if any(e and e.partition("=")[0].lower() != "body" for e in extras) or (
                number and not _is_owners_number(number, phones)
            ):
                kind = "phone"
        elif low.startswith("whatsapp:"):
            target, _, query = href.split(":", 1)[1].lstrip("/").partition("?")
            target = target.rstrip("/")
            if target.lower() != "send" and not _is_owners_number(target, phones):
                kind = "link"  # a group, a chat code or a stranger
            else:  # a `phone=` in the query names someone whatever comes before it
                kind = _chat_claim(written, "/send", query, owners, phones)
        elif low.startswith("mailto:"):
            # as written, for the same reason as a web address below
            address, _, query = written.partition(":")[2].partition("?")
            params = parse_qs(query.lower().replace(";", "&"))  # some mail apps split on ";"
            fields = [
                unquote(address),
                *(v for k in ("to", "cc", "bcc") for v in params.get(k, [])),
            ]
            to = [a.strip().lower() for field in fields for a in re.split("[,;]", field)]
            if strangers := [a for a in to if a and a not in mails]:
                kind, shown = "email", strangers[0]
        else:
            # not folded: folding look-alike letters would turn another site's name into the owner's
            web = _WEB_START.match(written)
            info = parse_url("https://" + written[web.end() :] if web else written)
            host = _bare_host(info.host or "")  # once, so no spelling of a site skips its rule
            if host in _WHATSAPP_HOSTS:
                kind = _chat_claim(written, info.path, info.query, owners, phones)
            elif host in _GOOGLE_HOSTS:
                if not _google_page(info) and video_key(written) not in owners:
                    kind = "link"
            elif info.kind in ("absolute", "protocol_relative") and (
                not host or (host not in known and host not in free)
            ):
                kind = "link"
        if kind:
            claim = Claim(kind, shown[:80], page, section_id)
            if claim not in out:
                out.append(claim)


def _video_claims(
    videos: list[str], where: tuple[str, str | None], owners: set[str], out: list[Claim]
) -> None:
    """A video is the owner's only when they wrote its link: a made-up id would put a stranger's
    video on their page."""
    page, section_id = where
    for link in videos:
        key = video_key(link)
        if key and key not in owners:
            claim = Claim("video", key[:80], page, section_id)
            if claim not in out:
                out.append(claim)


def find_ungrounded_claims(bundle: Bundle, brief: Brief) -> list[Claim]:
    """Claims in `bundle`'s copy that nothing in `brief` or the customer's messages supports."""
    corpus = facts_corpus(brief)
    plain_corpus = " ".join(corpus.split())  # a quote the owner typed is found whatever its spacing
    figures, money, phones = _brief_numbers(brief, corpus)
    year = str(datetime.now(UTC).year)
    has_reviews = bool(brief.reviews)
    owners = _owner_links(brief)
    out: list[Claim] = []
    shared = {"corpus": corpus, "figures": figures, "money": money, "phones": phones, "year": year}

    def section(page: str, section_id: str, html: str) -> None:
        reader = _Text()
        markup = strip_comments(html)  # as the scan reads it, and as a browser does
        try:
            reader.feed(markup)
            reader.close()
            reader.flush()
        except Exception:  # noqa: BLE001 - a page the reader cannot parse is the scan's business
            return
        where = (page, section_id)
        _claims_in_text(reader.text(), where, out=out, **shared)
        _link_claims(reader.links, where, corpus, owners, out)
        _video_claims(reader.videos, where, owners, out)
        unsupported = reader.review_marked or any(
            not quote or fold(quote).lower() not in plain_corpus for quote in reader.quotes
        )
        if unsupported and not has_reviews and "luran-reviews" not in markup:
            claim = Claim("testimonial", "a quoted testimonial", page, section_id)
            if claim not in out:
                out.append(claim)

    meta = bundle.meta
    _claims_in_text(f"{meta.title}\n{meta.description}", ("meta", None), out=out, **shared)
    if bundle.layout.header is not None:
        section("layout", bundle.layout.header.id, bundle.layout.header.html)
    if bundle.layout.footer is not None:
        section("layout", bundle.layout.footer.id, bundle.layout.footer.html)
    for (
        slot
    ) in (
        bundle.assets
    ):  # a picture's alt text is copy too (the model writes it, possibly from a screenshot)
        _claims_in_text(slot.alt, ("assets", slot.slot), out=out, **shared)
    for page in bundle.pages:
        _claims_in_text(f"{page.title}\n{page.description}", (page.path, None), out=out, **shared)
        for sec in page.sections:
            section(page.path, sec.id, sec.html)
    return out
