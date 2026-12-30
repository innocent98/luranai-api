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

from app.site_builder.bundle.model import Bundle
from app.site_builder.bundle.urls import parse_url
from app.site_builder.bundle.video import MARKER, known_video, video_key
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
_WEB_START = re.compile(r"^(https?):[/\\]*", re.IGNORECASE)
_EDGES = "".join(chr(c) for c in range(0x21))
_HOSTS_FREE = (
    "www.google.com",
    "google.com",
    "www.youtube-nocookie.com",
    "res.cloudinary.com",
)


_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source"}
    | {"track", "wbr"}
)
_QUOTE_TAGS = frozenset({"blockquote", "q"})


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
        self.videos: list[str] = []  # the link of each video marker and player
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
        if tag == "a" and names.get("href"):
            self.links.append(names["href"])
        if names.get(MARKER, "").strip():
            self.videos.append(names[MARKER])
        if tag == "iframe" and known_video(names.get("src", "")):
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


def facts_corpus(brief: Brief) -> str:
    """Everything the customer supplied, folded and lower-cased: the structured brief and their own
    messages (the request included). The project brief is NOT evidence: a model wrote it, from an
    exchange that includes the assistant's own reply, so a claim the model invented must not be able to
    vouch for itself on the next job (it is prompt context only)."""
    parts = _strings(brief.business) + _strings(brief.offerings) + _strings(brief.faqs)
    parts += _strings(brief.hours) + _strings(brief.reviews)
    parts += list(brief.user_messages) + [brief.prompt]
    if brief.whatsapp_number:
        parts.append(brief.whatsapp_number)
    return fold("\n".join(p for p in parts if p)).lower()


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


def _link_claims(
    links: list[str], where: tuple[str, str | None], corpus: str, out: list[Claim]
) -> None:
    page, section_id = where
    known = _hosts_in(corpus)
    phones = {re.sub(r"\D", "", m.group(0))[-9:] for m in PHONE_RUN_RE.finditer(corpus)}
    for raw in links:
        href = fold(raw).strip()
        low = href.lower()
        kind = shown = None
        if low.startswith("tel:") or low.startswith("sms:") or low.startswith("whatsapp:"):
            digits = re.sub(r"\D", "", href.split(":", 1)[1])
            if digits and digits[-9:] not in phones:
                kind, shown = "phone", href
        elif low.startswith("mailto:"):
            address = href.split(":", 1)[1].split("?", 1)[0].lower()
            if address and address not in corpus:
                kind, shown = "email", address
        else:
            # Read the address as a browser does, and as written: folding look-alike letters would
            # turn another site's name into the owner's.
            written = _URL_DROPPED.sub("", raw).strip(_EDGES)
            info = parse_url(_WEB_START.sub(r"\1://", written))
            host = info.host or ""
            if host in _WHATSAPP_HOSTS:
                digits = re.sub(r"\D", "", info.path)
                if digits and digits[-9:] not in phones:
                    kind, shown = "phone", href
            elif host and host not in known and host not in _HOSTS_FREE:
                kind, shown = "link", href
        if kind and shown:
            claim = Claim(kind, shown[:80], page, section_id)
            if claim not in out:
                out.append(claim)


def _video_claims(
    videos: list[str], where: tuple[str, str | None], corpus: str, out: list[Claim]
) -> None:
    """A video is the owner's only when they wrote its link: a made-up id would put a stranger's
    video on their page."""
    page, section_id = where
    for link in videos:
        key = video_key(fold(link))
        if key and key.lower() not in corpus:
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
    out: list[Claim] = []
    shared = {"corpus": corpus, "figures": figures, "money": money, "phones": phones, "year": year}

    def section(page: str, section_id: str, html: str) -> None:
        reader = _Text()
        try:
            reader.feed(html)
            reader.close()
            reader.flush()
        except Exception:  # noqa: BLE001 - a page the reader cannot parse is the scan's business
            return
        where = (page, section_id)
        _claims_in_text(reader.text(), where, out=out, **shared)
        _link_claims(reader.links, where, corpus, out)
        _video_claims(reader.videos, where, corpus, out)
        unsupported = reader.review_marked or any(
            not quote or fold(quote).lower() not in plain_corpus for quote in reader.quotes
        )
        if unsupported and not has_reviews and "luran-reviews" not in html:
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
