"""Brand impersonation checks: a site must not pose as a bank, a payment app or a government body.

Free hosting is the classic phishing venue ("paypa1-login", "mygtbank-ng", "firs-tax-refund"). The slug
rule keeps whole-word brand tokens out of addresses; this module is the stronger gate used where a
site's IDENTITY is set: the business name in a generation brief, and at publish the site's name, its
address and the identity parts of its content (name, tagline, description, page titles, nav, the
opening heading). Body copy that merely MENTIONS a brand ("we accept Paystack") is fine.

How a text is matched (`fold`): lower-case, accents and look-alike letters from other alphabets mapped
to Latin (Cyrillic "а" for "a"), leetspeak undone (`0 1 3 4 5 7 $ @ ! |`), every separator dropped
("pay-pal", "p a y p a l"), repeated letters collapsed ("gttbank"). Then:

* STRICT brands (distinctive names of six or more letters: paypal, paystack, gtbank, ...): found as a
  substring of the folded text ("mypaypal", "gtbankng", "paypa1"), or within one edit of it ("paystak").
* TOKEN brands (short or ordinary words: uba, mtn, visa, apple, access): matched only as a whole word
  of the text. The ordinary-word ones (apple, visa, access, sterling) are blocked only next to a trust
  word (official, bank, login, secure, ...), so "Apple Tree Bakery" is fine and "Apple Support" is not.

Honest limits: this is a blocklist of well-known Nigerian and global brands, not proof of intent. It
cannot know a business really is "Kuda Hair Salon" owned by someone called Kuda; staff can exempt a
tenant (`SITE_BRAND_EXEMPT_TENANTS`). Anything that is not on the list passes; the report link and the
takedown remain the backstop.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.config import settings

MAX_TEXT = 2000

# Distinctive names (six or more letters): substring and one-edit matching.
STRICT = frozenset(
    """
    luranai paystack flutterwave moniepoint palmpay gtbank gtco zenithbank firstbank accessbank
    fidelitybank stanbic unionbank unitybank sterlingbank wemabank ecobank providus paypal
    mastercard binance coinbase whatsapp facebook instagram tiktok twitter google gmail youtube
    microsoft icloud amazon netflix fedex airtel jumia dstv gotv interswitch cowrywise piggyvest
    quickteller payoneer revolut skrill moneygram remita
    """.split()
)  # fmt: skip
# Short names or ordinary words: whole-word match only.
TOKEN = frozenset(
    """
    luran opay kuda uba mtn glo cbn efcc nimc firs irs inec nnpc dhl gtb ibtc fcmb wema nibss
    konga stripe visa apple sterling polaris keystone
    """.split()
)  # fmt: skip
# Ordinary words that are also brands: blocked only beside a trust word.
NEEDS_TRUST = frozenset("stripe visa apple sterling polaris keystone konga glo mtn".split())
TRUST_WORDS = frozenset(
    """
    official bank banking login signin secure security support customer
    verify verification wallet transfer loan loans card account portal helpdesk refund claim
    reward promo giveaway nigeria ng ngr
    """.split()
)  # fmt: skip

# Narrower: words that make running copy read as a brand speaking ("Official X Support", "X login").
# "bank", "transfer" and "card" are deliberately absent: "pay by bank transfer or Paystack" is honest.
SOFT_TRUST_WORDS = frozenset(
    """
    official login signin verify verification support helpdesk customer secure security refund
    claim reward promo giveaway authorised authorized
    """.split()
)  # fmt: skip

_HOMOGLYPHS = str.maketrans(
    {
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j",
        "ѕ": "s", "һ": "h", "ԁ": "d", "ɡ": "g", "ԛ": "q", "ԝ": "w", "ο": "o", "ν": "v", "α": "a",
        "ε": "e", "ι": "i", "κ": "k", "ρ": "p", "τ": "t", "υ": "u", "χ": "x", "в": "b", "к": "k",
        "м": "m", "н": "h", "т": "t", "ℓ": "l", "ı": "i", "ɑ": "a", "ǝ": "e",
    }
)  # fmt: skip
_LEET = str.maketrans(
    {"0": "o", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b", "@": "a", "$": "s", "!": "i", "|": "l", "+": "t"}
)  # fmt: skip
_NON_LETTER = re.compile(r"[^a-z]+")
_RUNS = re.compile(r"(.)\1+")


def _base(text: str) -> str:
    """Lower-case, accents removed, look-alike letters mapped to Latin."""
    text = unicodedata.normalize("NFKC", text[:MAX_TEXT]).lower().translate(_HOMOGLYPHS)
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _variants(text: str) -> list[str]:
    """The text read as letters. `1` is both `i` and `l` in leetspeak, so both readings are tried."""
    text = _base(text).translate(_LEET)
    return [text.replace("1", "i"), text.replace("1", "l")] if "1" in text else [text]


def _collapse(letters: str) -> str:
    return _RUNS.sub(r"\1", letters)


def _words(reading: str) -> list[str]:
    return [_collapse(w) for w in re.split(r"[^a-z]+", reading) if w]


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


_STRICT_FOLDED = {b: _collapse(b) for b in STRICT}
_TOKEN_FOLDED = {b: _collapse(b) for b in TOKEN}
_NEEDS_TRUST_FOLDED = {_collapse(b) for b in NEEDS_TRUST}
_TRUST_FOLDED = {_collapse(w) for w in TRUST_WORDS}
_SOFT_TRUST_FOLDED = {_collapse(w) for w in SOFT_TRUST_WORDS}


def find(text: str | None, *, soft: bool = False) -> list[str]:
    """The well-known brands `text` looks like (empty = fine). Returns each brand once.

    `soft` is for running copy (a tagline, a heading) where a brand is often just mentioned
    ("Pay with Paystack"): a hit only counts beside a trust word ("Official Paystack Support")."""
    if not text or not isinstance(text, str):
        return []
    hits: dict[str, None] = {}
    for reading in _variants(text):
        words = _words(reading)
        if soft and not any(w in _SOFT_TRUST_FOLDED for w in words):
            continue
        joined = _collapse(_NON_LETTER.sub("", reading))
        for brand, folded in _STRICT_FOLDED.items():
            if folded in joined or (len(folded) >= 7 and _near_substring(joined, folded)):
                hits[brand] = None
        trusted = any(w in _TRUST_FOLDED for w in words)
        for brand, folded in _TOKEN_FOLDED.items():
            if folded in words and (folded not in _NEEDS_TRUST_FOLDED or trusted):
                hits[brand] = None
    return list(hits)


def _near_substring(joined: str, brand: str) -> bool:
    """`brand` appears in `joined` with one letter wrong, missing or extra ("mypaystak")."""
    n = len(brand)
    for size in (n - 1, n, n + 1):
        for start in range(0, max(0, len(joined) - size) + 1):
            if _within_one(joined[start : start + size], brand):
                return True
    return False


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


def identity_texts_of_spec(spec: dict[str, Any]) -> tuple[dict[str, str | None], set[str]]:
    """The parts of a SiteSpec that say WHO the site is, and which of them are running copy.

    The name, the address and the navigation labels are strict. The tagline, page titles and the
    opening heading are `soft` (a brand beside a trust word only). The description and all other
    body copy are not checked: "we accept Paystack" is honest."""
    meta = spec.get("meta") or {}
    out: dict[str, str | None] = {"site name": meta.get("name"), "address": spec.get("slug")}
    soft = {"tagline"}
    out["tagline"] = meta.get("tagline")
    for i, nav in enumerate(spec.get("nav") or []):
        out[f"navigation item {i + 1}"] = nav.get("label") if isinstance(nav, dict) else None
    for p, page in enumerate(spec.get("pages") or []):
        if not isinstance(page, dict):
            continue
        out[f"page {p + 1} title"] = page.get("title")
        soft.add(f"page {p + 1} title")
        for section in (page.get("sections") or [])[:1]:  # the opening section: the first heading
            if isinstance(section, dict):
                out[f"page {p + 1} heading"] = section.get("heading")
                soft.add(f"page {p + 1} heading")
    return out, soft


def identity_texts_of_brief(brief: dict[str, Any]) -> dict[str, str | None]:
    business = brief.get("business") or {}
    return {
        "business name": business.get("name"),
        "business description": business.get("description"),
    }


def message_for(hits: list[BrandHit]) -> str:
    brands = sorted({h.brand for h in hits})
    names = ", ".join(brands[:3])
    return (
        f"This looks like it could be confused with a well-known name ({names}). "
        "Websites cannot pose as banks, payment services or government bodies. "
        "Use your own business name, or contact support if you are an authorised agent."
    )
