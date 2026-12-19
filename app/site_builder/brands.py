"""Brand impersonation checks: a site must not pose as a bank, a payment app or a government body.

Free hosting is the classic phishing venue ("paypa1-login", "kudabank-login", "firs-tax-refund"). This
is the gate used where a site's IDENTITY is set: the business name in a generation brief; at publish
the site's name, address, navigation, header button, page addresses and titles, tagline, description,
greeting, footer note and headings; the address check; and (at serve time) offering names. Body copy
that merely MENTIONS a brand ("we accept Paystack") is fine.

How a text is read (`_tokens`): NFKC, lower-case, zero-width and combining marks removed, look-alike
letters from other alphabets mapped to Latin, leetspeak undone (`0 1 3 4 5 7 $ @ ! |`), then split into
words at anything that is not a letter. `i` and `l` are one letter (capital I and lower-case l look
alike) (an extra letter is one edit: "gttbank"). A run of single letters is joined back into one word
("F.I.R.S", "E-F-C-C", "p a y p a l"). Names are then matched in three ways:

* STRICT brands (distinctive names of six or more letters: paypal, paystack, gtbank, ...): found inside
  any word ("mypaypal", "gtbankng"), across the join of a few neighbouring words ("pay pal"), or one
  letter off inside a word for names of seven letters or more ("paystak"); six-letter names
  (paypal, google, amazon) match exactly, with look-alike letters undone ("paypa1", "PaypaI").
* SHORT brands (opay, kuda, uba, efcc, firs, gmail, ...): the whole word, or a word that is the brand
  plus a trust or country word ("kudabank", "opayverify", "ubaonline", "efccng"). Never a bare
  prefix: "Ubani Hair" and "Kudalicious" pass.
* ORDINARY-WORD brands (apple, visa, mtn, sterling, ...): the whole word beside a trust word
  (official, login, support, ...): "Apple Tree Bakery" passes, "Apple Support" does not.

In `soft` fields (running copy: tagline, headings, greeting) a brand only counts beside a short list of
impersonation words (official, login, support, verify, ...): "Pay with Paystack" passes, "Official
Paystack Support" does not.

Honest limits: this is a blocklist of well-known Nigerian and global brands, not proof of intent, and
a hand-made table of look-alike letters (not the full Unicode confusables list). It cannot know that a
business really is "Kuda Hair Salon" owned by someone called Kuda; staff can exempt a tenant
(`SITE_BRAND_EXEMPT_TENANTS`). One-letter-off matching also catches the odd honest name ("Paypoint").
Anything not on the list passes; the report link and the takedown remain the backstop.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from uuid import UUID

from app.core.config import settings

MAX_TEXT = 300  # one scanned chunk; longer texts are scanned chunk by chunk, overlapping
OVERLAP = 100  # a name spread over several words never straddles a chunk edge unseen
MAX_SCANNED = 20_000  # characters scanned per text; every schema field is far shorter

# Distinctive names of six or more letters: inside a word, across a few words, one letter off.
STRICT = frozenset(
    """
    luranai paystack flutterwave moniepoint palmpay gtbank zenithbank firstbank accessbank
    fidelitybank stanbic unionbank unitybank sterlingbank wemabank ecobank providus paypal
    mastercard binance coinbase whatsapp facebook instagram tiktok twitter google youtube
    microsoft icloud amazon netflix airtel interswitch cowrywise piggyvest quickteller payoneer
    revolut skrill moneygram remita
    """.split()
)  # fmt: skip
# Short distinctive names: the whole word, or the brand plus a trust/country word.
SHORT = frozenset(
    """
    luran opay kuda uba cbn efcc nimc firs irs inec nnpc dhl gtb gtco ibtc fcmb wema nibss gmail
    jumia fedex dstv gotv
    """.split()
)  # fmt: skip
# Ordinary words that are also brands: the whole word, and only beside a trust word.
NEEDS_TRUST = frozenset("stripe visa apple sterling polaris keystone konga glo mtn".split())
TRUST_WORDS = frozenset(
    """
    official bank banking login signin secure security support customer verify verification wallet
    transfer loan loans card account portal helpdesk refund claim reward promo giveaway online
    nigeria ng ngr app pay money
    """.split()
)  # fmt: skip
# What may follow or precede a SHORT brand inside one word ("kudabank", "efccng", "ubaonline").
AFFIX_WORDS = TRUST_WORDS | frozenset("ltd plc limited group ngn".split())
# Words that make running copy read as a brand speaking ("Official X Support", "X login").
# "bank", "transfer" and "card" are deliberately absent: "pay by bank transfer or Paystack" is honest.
SOFT_TRUST_WORDS = frozenset(
    """
    official login signin verify verification support helpdesk customer secure security refund
    claim reward promo giveaway authorised authorized
    """.split()
)  # fmt: skip

# Look-alike letters: other alphabets and typographic variants mapped to Latin. (NFKC already folds
# full-width and styled letters; combining marks are removed separately.)
_CONFUSABLE_PAIRS = {
    "a": "аαɑᴀ", "b": "вьʙ", "c": "сϲᴄ", "d": "ԁᴅ", "e": "еεᴇɛ", "g": "ɡɢ", "h": "һнʜ",
    "i": "іιıɪӏӀ1", "j": "јᴊ", "k": "кκᴋ", "l": "ℓʟ", "m": "мᴍ", "n": "пոɴ", "o": "оοօᴏø0",
    "p": "рρᴘ", "q": "ԛ", "s": "ѕꜱ", "t": "тτᴛ", "u": "υսᴜ", "v": "νᴠ", "w": "ԝᴡ", "x": "хχ",
    "y": "уʏ", "z": "ᴢ",
}  # fmt: skip
_CONFUSABLES = str.maketrans(
    {ch: latin for latin, chars in _CONFUSABLE_PAIRS.items() for ch in chars}
)
_LEET = str.maketrans(
    {"3": "e", "4": "a", "5": "s", "7": "t", "8": "b", "@": "a", "$": "s", "!": "i", "|": "i", "+": "t"}
)  # fmt: skip
_WORD = re.compile(r"[a-z]+")
_RUNS = re.compile(r"(.)\1+")
_APOSTROPHES = str.maketrans("", "", "'`´ʻʼʹ’‘")  # inside a word they join it: "o'pay" is "opay"
_DROP = {"Cf", "Mn", "Me", "Cc"}  # format (zero-width), combining marks, control characters


def _canon(letters: str) -> str:
    """`i` and `l` are one letter (capital I and lower-case l look alike)."""
    return letters.replace("l", "i")


def _tokens(text: str) -> list[str]:
    """The words of `text` as brand matching sees them (see the module docstring)."""
    text = unicodedata.normalize("NFKC", text).lower().translate(_CONFUSABLES)
    text = text.translate(_APOSTROPHES)
    text = "".join(
        c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) not in _DROP
    )
    raw = _WORD.findall(text.translate(_LEET))
    words: list[str] = []
    run: list[str] = []
    for w in [*raw, ""]:  # the sentinel flushes the last run
        if len(w) == 1:
            run.append(w)
            continue
        if len(run) >= 2:
            words.append("".join(run))  # "f.i.r.s" is the word "firs"
        words.extend(run)
        run = []
        if w:
            words.append(w)
    return [_canon(w) for w in words]  # in order, repeats kept: joined windows need them


def _within_one(a: str, b: str) -> bool:
    """Edit distance of at most one (substitution, insertion or deletion)."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = edits = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        edits += 1
        if edits > 1:
            return False
        if len(a) == len(b):
            i += 1
        j += 1
    return edits + (len(b) - j) + (len(a) - i) <= 1


def _near_inside(word: str, brand: str) -> bool:
    """`brand` appears inside `word` one letter wrong, missing or extra ("mypaystak"). Only used for
    names of seven letters or more: a one-letter slip on a six-letter name lands on common words
    ("Amazing" is one letter from "amazon", "Cloud" from "icloud", "delicious" holds "iciou")."""
    n = len(brand)
    if len(word) < n - 1:
        return False
    for size in (n - 1, n, n + 1):
        for start in range(0, max(0, len(word) - size) + 1):
            if _within_one(word[start : start + size], brand):
                return True
    return False


_STRICT = {b: _canon(b) for b in STRICT}
_SHORT = {b: _canon(b) for b in SHORT}
_NEEDS_TRUST = {b: _canon(b) for b in NEEDS_TRUST}
_TRUST = {_canon(w) for w in TRUST_WORDS}
_AFFIX = {_canon(w) for w in AFFIX_WORDS}
_SOFT_TRUST = {_canon(w) for w in SOFT_TRUST_WORDS}
# Ordinary words that fold onto a brand (l and i are one letter, repeats collapse): never a hit.
_ORDINARY = {_RUNS.sub(r"\1", _canon(w)) for w in ("goggles", "goggle")}
_WINDOW = 4  # words joined when looking for a name spread across neighbours ("pay pal")


def _is_affix(rest: str) -> bool:
    """`rest` is a trust/country word (plural too), or two of them run together ("bankng")."""
    if rest in _AFFIX or rest.removesuffix("s") in _AFFIX:
        return True
    return any(rest[:i] in _AFFIX and rest[i:] in _AFFIX for i in range(2, len(rest) - 1))


def _soft_trusted(words: list[str]) -> bool:
    return any(w in _SOFT_TRUST or any(t in w for t in _SOFT_TRUST if len(t) >= 5) for w in words)


@lru_cache(maxsize=50_000)
def _find(text: str, soft: bool) -> tuple[str, ...]:
    sequence = _tokens(text)
    if not sequence or (soft and not _soft_trusted(sequence)):
        return ()
    words = list(dict.fromkeys(sequence))  # per-word checks need each word once
    hits: dict[str, None] = {}
    # (a) distinctive names: inside a word, across a few neighbouring words, or one letter off
    windows = [
        "".join(sequence[i : i + n])
        for n in range(2, _WINDOW + 1)
        for i in range(0, len(sequence) - n + 1)
    ]
    squeezed = [
        _RUNS.sub(r"\1", w) for w in words if _RUNS.sub(r"\1", w) not in _ORDINARY
    ]  # "gttbank" -> "gtbank", "fl00tterwave"
    for brand, b in _STRICT.items():
        s = _RUNS.sub(r"\1", b)
        if (
            any(b in w for w in words)
            or any(b in j for j in windows)
            or any(s in w for w in squeezed)
            or (len(b) >= 7 and any(_near_inside(w, s) for w in squeezed))
        ):
            hits[brand] = None
    # (b) short names: the whole word, or the name plus a trust/country word in one word
    for brand, b in _SHORT.items():
        for w in words:
            if w == b or (
                (w.startswith(b) and _is_affix(w[len(b) :]))
                or (w.endswith(b) and _is_affix(w[: -len(b)]))
            ):
                hits[brand] = None
    # (c) ordinary words that are also brands: only beside a trust word
    if any(w in _TRUST for w in words):
        for brand, b in _NEEDS_TRUST.items():
            if b in words:
                hits[brand] = None
    return tuple(hits)


def find(text: str | None, *, soft: bool = False) -> list[str]:
    """The well-known brands `text` looks like (empty = fine). Returns each brand once.

    `soft` is for running copy (a tagline, a heading) where a brand is often just mentioned
    ("Pay with Paystack"): a hit only counts beside an impersonation word ("Official Paystack
    Support")."""
    if not text or not isinstance(text, str):
        return []
    # The cache is keyed on a chunk of at most MAX_TEXT characters, never on the whole text, and the
    # whole text (up to MAX_SCANNED) is scanned: a name placed late in a long field is still found.
    text = text[:MAX_SCANNED]
    step = MAX_TEXT - OVERLAP
    hits: dict[str, None] = {}
    for start in range(0, max(1, len(text) - OVERLAP), step):
        for brand in _find(text[start : start + MAX_TEXT], soft):
            hits[brand] = None
    return list(hits)


@dataclass(frozen=True)
class BrandHit:
    where: str  # which part of the site or brief
    brand: str


def exempt(tenant_id: UUID | str | None) -> bool:
    """Staff-vetted tenants (a real bank's agent, a genuine reseller) may use brand names."""
    allowed = {
        t.strip() for t in (settings.SITE_BRAND_EXEMPT_TENANTS or "").split(",") if t.strip()
    }
    return bool(tenant_id) and str(tenant_id) in allowed


def check_fields(
    fields: dict[str, str | None],
    tenant_id: UUID | str | None = None,
    soft: frozenset[str] | set[str] = frozenset(),
) -> list[BrandHit]:
    """Hits across several named texts (`where` -> text). Texts named in `soft` are running copy."""
    if exempt(tenant_id):
        return []
    return [
        BrandHit(where, brand)
        for where, text in fields.items()
        for brand in find(text, soft=where in soft)
    ]


def _label(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def identity_texts_of_spec(spec: dict[str, Any]) -> tuple[dict[str, str | None], set[str]]:
    """The parts of a SiteSpec that say WHO the site is, and which of them are running copy.

    Strict (a brand anywhere counts): the name, address, navigation labels, header button label and
    page addresses. Soft (a brand beside an impersonation word): the tagline, description, logo text,
    page titles and descriptions, chat greeting, footer note, and every section's heading, eyebrow,
    sub-heading and badges. The rest of the body copy is not checked: "we accept Paystack" is honest.
    """
    meta = spec.get("meta") or {}
    out: dict[str, str | None] = {
        "site name": _label(meta.get("name")),
        "address": _label(spec.get("slug")),
    }
    soft: set[str] = set()

    def add_soft(where: str, value: Any) -> None:
        out[where] = _label(value)
        soft.add(where)

    add_soft("tagline", meta.get("tagline"))
    add_soft("description", meta.get("description"))
    logo = meta.get("logo")
    add_soft("logo text", logo.get("alt") if isinstance(logo, dict) else None)
    for i, nav in enumerate(spec.get("nav") or []):
        out[f"navigation item {i + 1}"] = (
            _label(nav.get("label")) if isinstance(nav, dict) else None
        )
    cta = spec.get("headerCta")
    out["header button"] = _label(cta.get("label")) if isinstance(cta, dict) else None
    chat = spec.get("chat")
    add_soft("chat greeting", chat.get("greeting") if isinstance(chat, dict) else None)
    footer = spec.get("footer")
    add_soft("footer note", footer.get("note") if isinstance(footer, dict) else None)
    for p, page in enumerate(spec.get("pages") or []):
        if not isinstance(page, dict):
            continue
        out[f"page {p + 1} address"] = _label(page.get("slug"))
        add_soft(f"page {p + 1} title", page.get("title"))
        add_soft(f"page {p + 1} description", page.get("description"))
        for s, section in enumerate((page.get("sections") or [])[:12]):
            if not isinstance(section, dict):
                continue
            for field in ("heading", "eyebrow", "subheading"):
                add_soft(f"page {p + 1} section {s + 1} {field}", section.get(field))
            badges = section.get("badges")
            if isinstance(badges, list):
                for b, badge in enumerate(badges[:6]):
                    add_soft(f"page {p + 1} section {s + 1} badge {b + 1}", badge)
    return out, soft


def identity_texts_of_brief(brief: dict[str, Any]) -> dict[str, str | None]:
    """The business name only: the description is running copy ("we accept Paystack")."""
    return {"business name": _label((brief.get("business") or {}).get("name"))}


def message_for(hits: list[BrandHit]) -> str:
    brands = sorted({h.brand for h in hits})
    names = ", ".join(brands[:3])
    return (
        f"This looks like it could be confused with a well-known name ({names}). "
        "Websites cannot pose as banks, payment services or government bodies. "
        "Use your own business name, or contact support if you are an authorised agent."
    )
