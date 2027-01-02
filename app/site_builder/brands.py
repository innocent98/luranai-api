"""Brand impersonation checks: a site must not pose as a bank, a payment app or a government body.

Free hosting is the classic phishing venue ("paypa1-login", "kudabank-login", "firs-tax-refund"). This
is the gate used where a site's IDENTITY is set: the business name in a generation brief; at publish
the site's name, address, navigation, header button, page addresses and titles, tagline, description,
greeting, footer note and headings; the address check; and (at serve time) offering names. Body copy
that merely MENTIONS a brand ("we accept Paystack") is fine.

POLICY. A false positive blocks a paying customer, so only HIGH-CONFIDENCE impersonation is blocked.
A well-known name used as a CHANNEL ("Order on WhatsApp", "Pay with Paystack or bank transfer",
"Follow us on Instagram", "Customer support on WhatsApp") is honest and passes, and so is an ordinary
word that happens to be a brand ("Apple Tree Bakery", "Kuda Kitchen", "Amazon Hair Extensions").
Anything unsure passes; the report link and the takedown are the backstop.

READING A TEXT (`_tokens`). NFKC; every look-alike character mapped through Unicode's own UTS #39
confusables data (`_confusables.py`: Cyrillic/Greek/Armenian/Cherokee/Lisu/maths letters, with Greek
capital Upsilon as `Y` and small upsilon as `u`); squared, negative-squared and flag letters mapped to
letters; lower-case, accents and combining marks dropped; leetspeak undone (`0 1 3 4 5 7 $ @ ! |`);
`i` and `l` treated as one letter (capital I and lower-case l look alike). The words are the runs of
letters; a run of single letters ("F.I.R.S", "E-F-C-C", "p a y p a l") is joined into one word.

WHAT BLOCKS. A well-known name found as:
* a disguise: inside one word together with only service/country words ("mypaypal", "kudabank",
  "opayverify", "ubaonline", "efccng", "cbngov", "firsrefund"), spread over neighbouring words
  ("Pay Pal", "Access Bank"), or a one-letter typo of a long distinctive name ("paystak");
* the name itself: the whole identity is the brand ("PayPal", "GTBank Nigeria", "EFCC");
* a brand with an impersonation word next to it: before ("Official Paystack"), after
  ("Kuda Bank", "Wema MFB", "UBA Loans", "FIRS Tax Refund", "Paystack Login"), or, when the brand
  leads a name, ("WhatsApp Support Team", "Apple Support", "MTN Nigeria");
* hidden or look-alike characters in an identity text: bidirectional controls, zero-width characters
  between letters, a word that mixes Latin letters with Cyrillic, Greek, Armenian, Cherokee, etc.;
* across the whole site: a bank/payment/government brand mentioned anywhere in the identity texts and
  BVN, OTP, PIN, "reactivate" or "unblock" anywhere in them (`check_fields`).

Honest limits: a blocklist of well-known Nigerian and global brands, not proof of intent. It cannot
know that a business really is "Kuda Hair Salon" owned by someone called Kuda; staff can exempt a
tenant (`SITE_BRAND_EXEMPT_TENANTS`). A brand name alone on a one-word identity is blocked only for
distinctive names (PayPal, Paystack) and government bodies, never for names that are also ordinary
words or surnames (Kuda, Uba, Wema, Apple, Visa).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from itertools import accumulate
from typing import Any
from uuid import UUID

from app.core.config import settings
from app.site_builder._confusables import CONFUSABLES
from app.site_builder.bundle.text import (
    css_texts,
    hidden_selectors,
    js_texts,
    pseudo_texts,
    TooComplexToRead,
    visible_texts,
)

MAX_TEXT = 1000  # texts up to this long are cached whole; longer ones are scanned uncached
MAX_SCANNED = 20_000  # characters scanned per text (every schema field is far shorter)

# Distinctive names: a bare identity, an impersonation word beside them, a disguise around them.
DISTINCTIVE = frozenset(
    """
    luran luranai paystack flutterwave moniepoint palmpay gtbank gtco zenithbank firstbank
    accessbank fidelitybank stanbic unionbank unitybank sterlingbank wemabank ecobank providus
    paypal mastercard binance coinbase whatsapp facebook instagram tiktok twitter google youtube
    microsoft icloud amazon netflix airtel interswitch cowrywise piggyvest quickteller payoneer
    revolut skrill moneygram remita telegram gmail jumia fedex dstv gotv dhl
    """.split()
)  # fmt: skip
# Typo (one letter off) matching only for these: long, and not an ordinary word one slip away.
FUZZY = frozenset(b for b in DISTINCTIVE if len(b) >= 8) - {"whatsapp"}
# Government bodies and regulators: a bare identity or an impersonation word blocks.
GOVERNMENT = frozenset("cbn efcc nimc firs irs inec nnpc nibss".split())
# Banks and apps whose short name is also a surname or a word: only a disguise or an
# impersonation word beside them blocks ("Kuda Bank"), never "Kuda Kitchen" or a bare "Uba".
SHORT = frozenset("opay kuda uba wema gtb ibtc fcmb".split())
# Ordinary words that are also brands: only an impersonation word beside them blocks.
ORDINARY = frozenset("stripe visa apple sterling polaris keystone konga glo mtn".split())
# Brands that are banks, payment services or government: where BVN/OTP words anywhere add up.
FINANCIAL = (
    frozenset(
        """
    paystack flutterwave moniepoint palmpay gtbank gtco zenithbank firstbank accessbank
    fidelitybank stanbic unionbank unitybank sterlingbank wemabank ecobank providus paypal
    mastercard binance coinbase airtel interswitch cowrywise piggyvest quickteller payoneer
    revolut skrill moneygram remita
    """.split()
    )
    | GOVERNMENT
    | SHORT
)  # fmt: skip

# Impersonation words next to a brand (anywhere in an identity text).
AFTER_WORDS = frozenset(
    """
    official login signin verify verification portal bank banking mfb loan loans refund claim
    reward rewards promo giveaway tracking
    """.split()
)  # fmt: skip
AFTER_WORDS_GOVERNMENT = frozenset("tax gov govt".split())
BEFORE_WORDS = frozenset("official authorised authorized".split())
# Next to a brand that LEADS a name or address ("WhatsApp Support Team", "MTN Nigeria"), plus these.
LEAD_AFTER_WORDS = frozenset(
    "support helpdesk help care customer nigeria ng ngr online team checkout".split()
)  # fmt: skip
# Words a bare identity may carry besides the brand ("GTBank Nigeria", "PayPal Ltd", "My Google").
BARE_WORDS = frozenset(
    "nigeria ng ngr ltd plc limited inc group africa online app official the my".split()
)  # fmt: skip
# Service and country words that make "kudabank" / "opayverify" / "efccng" / "mypaypal" a disguise.
EXTRA_WORDS = (
    AFTER_WORDS
    | AFTER_WORDS_GOVERNMENT
    | BEFORE_WORDS
    | LEAD_AFTER_WORDS
    | BARE_WORDS
    | frozenset(
        """
    secure security support customer wallet transfer account pay money pos agent hq naija ngn
    pin otp bvn reactivate
    """.split()
    )
)  # fmt: skip
# Within a few words of a bank, payment service or regulator (not just beside it): "Login to GTBank",
# "Sign in to your Paystack account". Strong words only: "refund", "secure", "account" or "tracking"
# are ordinary in "pay to our GTBank account", "secure checkout by Paystack", "refunds via Paystack".
NEAR_DISTANCE = 4
NEAR_WORDS = frozenset("login logon signin verify verification portal".split())
NEAR_PAIRS = frozenset(
    {("sign", "in"), ("log", "in"), ("sign", "on"), ("log", "on")}
    | {(a, "banking") for a in ("internet", "online", "mobile", "digital")}
)  # fmt: skip
# BVN / OTP style words that, with a financial brand anywhere in the site, read as phishing.
SITE_WORDS = frozenset("bvn otp pin reactivate reactivation unblock".split())

_LEET = str.maketrans(
    {
        "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b",
        "@": "a", "$": "s", "!": "i", "|": "i", "+": "t",
    }
)  # fmt: skip
_APOSTROPHES = str.maketrans("", "", "'`´ʻʼʹ’‘")  # inside a word they join it: "o'pay" is "opay"
_RUNS = re.compile(r"(.)\1+")
_WORD = re.compile(r"[a-z]+")
_DROP = {"Cf", "Mn", "Me", "Cc"}  # format (zero-width), combining marks, control characters
_UNSEEN = _DROP - {"Cc"}  # for `readable`: a line break still separates words


def _enclosed_letters() -> dict[int, str]:
    """Squared, negative-squared, negative-circled and regional-indicator (flag) letters -> a-z."""
    out: dict[int, str] = {}
    for start in (0x1F130, 0x1F150, 0x1F170, 0x1F1E6):
        for i in range(26):
            out[start + i] = chr(ord("a") + i)
    return out


_MAP: dict[int, str] = {**CONFUSABLES, **_enclosed_letters()}


def _canon(letters: str) -> str:
    """`i` and `l` are one letter (capital I and lower-case l look alike)."""
    return letters.replace("l", "i")


def _squeeze(letters: str) -> str:
    return _RUNS.sub(r"\1", letters)


def _tokens(text: str) -> list[str]:
    """The words of `text` as brand matching sees them (see the module docstring)."""
    text = unicodedata.normalize("NFKC", text[:MAX_SCANNED]).translate(_MAP).lower()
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
        else:
            words.extend(run)
        run = []
        if w:
            words.append(w)
    return [_canon(w) for w in words]


# --- hidden and look-alike characters ---------------------------------------------------------

_BIDI = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_HIDDEN_IN_WORD = re.compile("(?<=[^\\W\\d_])[\u00ad\u200b-\u200d\u2060\ufeff]+(?=[^\\W\\d_])")
_SCRIPTS = {"CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE", "LISU", "COPTIC", "GEORGIAN", "CANADIAN"}


@lru_cache(maxsize=4096)
def _script(ch: str) -> str:
    try:
        return unicodedata.name(ch).split()[0]
    except ValueError:
        return ""


def unsafe_text(text: str | None) -> bool:
    """Bidirectional controls, a zero-width character between letters, or a word that mixes Latin
    letters with another alphabet (Cyrillic "а" inside "pаypal"): no honest name needs these."""
    if not text or not isinstance(text, str):
        return False
    text = text[:MAX_SCANNED]
    if _BIDI.search(text) or _HIDDEN_IN_WORD.search(text):
        return True
    for word in re.findall(r"[^\W\d_]+", text):
        if word.isascii():
            continue
        scripts = {_script(c) for c in word}
        if "LATIN" in scripts and scripts & _SCRIPTS:
            return True
    return False


# --- matching ---------------------------------------------------------------------------------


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


_D, _G, _S, _O = "distinctive", "government", "short", "ordinary"
_CLASS: dict[str, str] = {
    **dict.fromkeys(DISTINCTIVE, _D),
    **dict.fromkeys(GOVERNMENT, _G),
    **dict.fromkeys(SHORT, _S),
    **dict.fromkeys(ORDINARY, _O),
}
_CANON: dict[str, str] = {b: _canon(b) for b in _CLASS}
_BY_CANON: dict[str, str] = {c: b for b, c in _CANON.items()}
_BY_SQUEEZED: dict[str, str] = {_squeeze(c): b for c, b in _BY_CANON.items()}
_FUZZY: dict[str, str] = {_squeeze(_CANON[b]): b for b in FUZZY}
_DISGUISABLE = {b for b, k in _CLASS.items() if k != _O}  # ordinary words are never "inside" words
_AFTER = {_canon(w) for w in AFTER_WORDS}
_AFTER_GOV = {_canon(w) for w in AFTER_WORDS_GOVERNMENT}
_BEFORE = {_canon(w) for w in BEFORE_WORDS}
_LEAD_AFTER = {_canon(w) for w in LEAD_AFTER_WORDS}
_BARE = {_canon(w) for w in BARE_WORDS}
_SITE = {_canon(w) for w in SITE_WORDS}
_NEAR = {_canon(w) for w in NEAR_WORDS}
_NEAR_PAIRS = {(_canon(a), _canon(b)) for a, b in NEAR_PAIRS}
_PIECES: set[str] = (
    {_canon(w) for w in EXTRA_WORDS}
    | {_CANON[b] for b in _DISGUISABLE}
    | {_squeeze(_CANON[b]) for b in _DISGUISABLE}
)
_PIECE_LENGTHS = sorted({len(p) for p in _PIECES})
_ANY_BRAND = re.compile(
    "|".join(sorted({re.escape(_CANON[b]) for b in _DISGUISABLE}, key=len, reverse=True))
)
# For `named_in` (text sent under OUR name): the brands that could be read as the one writing, and the
# forms looked for INSIDE a longer word ("PaystackRefunds"): long names only, and not "revolut", which
# is inside "revolution".
OURS = frozenset({"luran", "luranai"})
_NAMEABLE = DISTINCTIVE | GOVERNMENT | FINANCIAL
_INSIDE: dict[str, str] = {
    form: b
    for b in _NAMEABLE - OURS - {"revolut"}
    if len(b) >= 6
    for form in (_CANON[b], _squeeze(_CANON[b]))
}
# Words a phishing mail adds to a name: split off a glued one ("cbnalerts"), and next to a brand that
# is also an ordinary word ("Stripe Billing", "Visa Card Alerts") they make it that brand writing.
_EMAIL_WORDS = sorted(
    {_canon(w) for w in """billing bill bills alert alerts refund refunds desk team security account
        accounts payment payments support helpdesk verification verify login""".split()},
    key=len,
    reverse=True,
)
# Honest words that hold "luran": Yoruba names and words ("Oluranti", "Oluranlowo"), and "allurance".
_HONEST = re.compile(
    "|".join(
        sorted(
            {
                form
                for w in ("oluranti", "oluranto", "oluranlowo", "allurance")
                for form in (_canon(w), _squeeze(_canon(w)))
            },
            key=len,
            reverse=True,
        )
    )
)
# "LATIN LETTER SMALL CAPITAL L", "LATIN SMALL LETTER L WITH STROKE": both read as "l".
_LATIN_VARIANT = re.compile(
    r"LATIN (?:(?:SMALL|CAPITAL) LETTER|LETTER SMALL CAPITAL) ([A-Z])(?: WITH .+)?"
)


def _disguised(token: str) -> list[str]:
    """Brands that make up `token` together with service/country words ("kudabank" -> kuda)."""
    if not _ANY_BRAND.search(token):  # a long word is taken apart too: length is no cover
        return []
    n = len(token)
    pieces_at: list[list[int]] = [
        [s for s in _PIECE_LENGTHS if p + s <= n and token[p : p + s] in _PIECES] for p in range(n)
    ]
    from_start = [False] * (n + 1)  # token[:p] can be cut into pieces
    from_start[0] = True
    for p in range(n):
        if from_start[p]:
            for s in pieces_at[p]:
                from_start[p + s] = True
    to_end = [False] * (n + 1)  # token[p:] can be cut into pieces
    to_end[n] = True
    for p in range(n - 1, -1, -1):
        to_end[p] = any(to_end[p + s] for s in pieces_at[p])
    found: list[str] = []
    for p in range(n):
        if not from_start[p]:
            continue
        for s in pieces_at[p]:
            if (p == 0 and s == n) or not to_end[p + s]:
                continue
            piece = token[p : p + s]
            brand = _BY_CANON.get(piece) or _BY_SQUEEZED.get(piece)
            if brand and brand in _DISGUISABLE:
                found.append(brand)
    return found


@dataclass(frozen=True)
class _Occurrence:
    brand: str
    start: int
    end: int  # exclusive


def _whole_words(tokens: list[str]) -> list[_Occurrence]:
    """Where a brand stands as a word, or as the join of 2-4 neighbouring words."""
    out: list[_Occurrence] = []
    n = len(tokens)
    for i, tok in enumerate(tokens):
        sq = _squeeze(tok)
        brand = _BY_CANON.get(tok) or _BY_SQUEEZED.get(sq)
        if brand is None and len(sq) >= 7:
            for fuzzy, name in _FUZZY.items():
                if _within_one(sq, fuzzy):
                    brand = name
                    break
        if brand:
            out.append(_Occurrence(brand, i, i + 1))
        for size in (2, 3, 4):
            if i + size <= n:
                joined = "".join(tokens[i : i + size])
                joined_brand = _BY_CANON.get(joined) or _BY_SQUEEZED.get(_squeeze(joined))
                if joined_brand and _CLASS[joined_brand] == _D:
                    out.append(_Occurrence(joined_brand, i, i + size))
    return out


def _is_bare(tokens: list[str], occ: _Occurrence) -> bool:
    return all(w in _BARE for w in tokens[: occ.start] + tokens[occ.end :])


def _near_login(tokens: list[str], occ: _Occurrence) -> bool:
    """A sign-in or verification word (or "internet banking") within `NEAR_DISTANCE` words of a brand."""
    for window in (
        tokens[max(0, occ.start - NEAR_DISTANCE) : occ.start],
        tokens[occ.end : occ.end + NEAR_DISTANCE],
    ):
        if any(word in _NEAR for word in window):
            return True
        if any(pair in _NEAR_PAIRS for pair in zip(window, window[1:], strict=False)):
            return True
    return False


def _occurrence_hit(tokens: list[str], occ: _Occurrence, lead: bool) -> bool:
    kind = _CLASS[occ.brand]
    before = tokens[occ.start - 1] if occ.start > 0 else None
    after = tokens[occ.end] if occ.end < len(tokens) else None
    if before in _BEFORE:
        return True
    if after is not None and (after in _AFTER or (kind == _G and after in _AFTER_GOV)):
        return True
    if occ.brand in FINANCIAL and _near_login(tokens, occ):
        return True
    if lead:
        if kind in (_D, _G) and _is_bare(tokens, occ):
            return True
        if occ.start == 0 and after in _LEAD_AFTER:
            return True
    return False


def _scan(tokens: list[str], lead: bool) -> dict[str, None]:
    hits: dict[str, None] = {}
    for token in dict.fromkeys(tokens):
        for brand in _disguised(token) + _disguised(_squeeze(token)):
            hits[brand] = None
    for occ in _whole_words(tokens):
        if occ.brand not in hits and _occurrence_hit(tokens, occ, lead):
            hits[occ.brand] = None
    return hits


@lru_cache(maxsize=10_000)
def _read_cached(text: str, lead: bool) -> tuple[tuple[str, ...], frozenset[str], bool]:
    return _read(text, lead)


def _read(text: str, lead: bool) -> tuple[tuple[str, ...], frozenset[str], bool]:
    """(brands the text poses as, financial brands it mentions, whether it has a BVN/OTP word)."""
    tokens = _tokens(text)
    return (
        tuple(_scan(tokens, lead)),
        frozenset(_mentions(tokens)),
        bool(_SITE & set(tokens)),
    )


def _analyse(text: str, lead: bool):
    # Texts up to MAX_TEXT are cached whole; a longer one is scanned in full but not cached, so the
    # cache never holds more than 10,000 short keys.
    return _read_cached(text, lead) if len(text) <= MAX_TEXT else _read(text, lead)


def find(text: str | None, *, lead: bool = False) -> list[str]:
    """The well-known brands `text` poses as (empty = fine). Each brand once.

    `lead` marks a text that says WHO the site is (a site name, an address, a business name): there a
    bare brand, or one that leads the name beside a word like "support" or "Nigeria", also counts.
    Elsewhere (a button, a heading, a tagline) a brand is just mentioned unless an impersonation word
    sits next to it or it is disguised ("Order on WhatsApp" is fine, "Official WhatsApp" is not)."""
    if not text or not isinstance(text, str):
        return []
    return list(_analyse(text, lead)[0])


def _mentions(tokens: list[str]) -> set[str]:
    """Financial brands present at all (a word, a join of words, or a disguise)."""
    found = {occ.brand for occ in _whole_words(tokens)}
    for token in dict.fromkeys(tokens):
        found.update(_disguised(token))
    return found & FINANCIAL


# --- text sent under our own name -------------------------------------------------------------
# Stricter than `find`, which gates a tenant's own site and is not changed by any of this. A blocklist:
# it raises the cost of posing as somebody, it cannot stop every look-alike.


@lru_cache(maxsize=4096)
def _plain_letter(char: str) -> str:
    # where the confusables map has a reading (`_tokens` applies it), that one stands
    if char.isascii() or ord(char) in _MAP:
        return char
    match = _LATIN_VARIANT.fullmatch(unicodedata.name(char, ""))
    if match is None:
        return char
    return match[1] if char.isupper() else match[1].lower()


def _plain_letters(text: str) -> str:
    text = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", text[:MAX_SCANNED]))
    return "".join(_plain_letter(c) for c in text if unicodedata.category(c) not in _UNSEEN)


def readable(text: str) -> str:
    """`text` as a reader takes it: look-alike Latin letters (small capitals, stroked ones) made plain,
    marks dropped, and joined words pulled apart at a capital or a digit ("EFCCRefunds", "PayPal24").
    """
    plain = _plain_letters(text)
    out: list[str] = []
    for i, char in enumerate(plain):
        before, after = plain[i - 1] if i else "", plain[i + 1 : i + 2]
        if (
            (char.isupper() and (before.islower() or (before.isupper() and after.islower())))
            or (char.isdigit() and before.isalpha())
            or (char.isalpha() and before.isdigit())
        ):
            out.append(" ")
        out.append(char)
    return "".join(out)


def _without_email_words(tokens: list[str]) -> list[str]:
    """`tokens` with each of `_EMAIL_WORDS` glued to a word's start or end made a word of its own."""
    out: list[str] = []
    for token in tokens:
        head: list[str] = []
        tail: list[str] = []
        while True:
            for word in _EMAIL_WORDS:
                if len(token) < len(word) + 2:
                    continue
                if token.endswith(word):
                    tail.insert(0, word)
                    token = token[: -len(word)]
                    break
                if token.startswith(word):
                    head.append(word)
                    token = token[len(word) :]
                    break
            else:
                break
        out += [*head, token, *tail]
    return out


def _spelled(tokens: list[str], name: str, honest: re.Pattern[str] | None = None) -> bool:
    """Is `name` there once the separators are taken out: inside one word, or over several and starting
    or ending where a word does ("Lu ran" is ours; "Tolu Randle" is two names)."""
    if honest is not None:  # word by word: two words never make an honest one ("Info Lurantickets")
        tokens = [honest.sub(lambda m: "_" * len(m[0]), token) for token in tokens]
    joined = "".join(tokens)
    edges = set(accumulate(map(len, tokens), initial=0))
    for match in re.finditer(name, joined):
        start, end = match.span()
        if start in edges or end in edges or not any(start < edge < end for edge in edges):
            return True
    return False


def _named(tokens: list[str]) -> set[str]:
    found = {occ.brand for occ in _whole_words(tokens)} & _NAMEABLE
    for token in dict.fromkeys(tokens):
        for form in (token, _squeeze(token)):
            found.update(_disguised(form))
            found.update(brand for inside, brand in _INSIDE.items() if inside in form)
    for words in (tokens, [_squeeze(t) for t in tokens]):
        if _spelled(words, _canon("luran"), _HONEST):
            found.add("luran")
        if _spelled(words, _canon("centralbank")):  # the CBN, by its everyday name
            found.add("cbn")
    for i, token in enumerate(tokens):
        brand = _BY_CANON.get(token) or _BY_SQUEEZED.get(_squeeze(token))
        near = tokens[max(0, i - 2) : i] + tokens[i + 1 : i + 3]
        if brand in ORDINARY and any(word in _EMAIL_WORDS for word in near):
            found.add(brand)
    return found


def named_in(text: str | None) -> set[str]:
    """Every brand `text` could be read as writing as: any distinctive, financial or government one
    standing anywhere in it (a word, joined words, a one-letter slip, a disguise, buried in a longer
    word), and an ordinary-word one beside a word like "billing". For email text only: any mention there
    can read as that brand writing."""
    if not text or not isinstance(text, str):
        return set()
    found: set[str] = set()
    # the text as typed too, so the plainer spellings can only add matches
    for form in (text, _plain_letters(text), readable(text)):
        tokens = _tokens(form)
        found |= _named(tokens) | _named(_without_email_words(tokens))
    return found


def has_financial_word(text: str | None) -> list[str]:
    """Bank, payment and government brands (distinctive ones and regulators, not surnames like Kuda)
    standing as a word of `text`, whatever else is around them. For addresses: a hostname is what a
    visitor trusts, so "paystack-shop" or "efcc-grant" is refused even with no impersonation word.
    """
    if not text or not isinstance(text, str):
        return []
    watched = (FINANCIAL - SHORT) & (DISTINCTIVE | GOVERNMENT)
    return sorted(_mentions(_tokens(text)) & watched)  # words, joined words, typos and disguises


@dataclass(frozen=True)
class BrandHit:
    where: str  # which part of the site or brief
    brand: str


UNUSUAL_CHARACTERS = "hidden or mixed-alphabet characters"
TOO_COMPLEX = "too complex to check"
_TOO_COMPLEX_TEXT = "\x00too complex to check"  # stands in for a page the reader gave up on


def exempt(tenant_id: UUID | str | None) -> bool:
    """Staff-vetted tenants (a real bank's agent, a genuine reseller) may use brand names."""
    allowed = {
        t.strip() for t in (settings.SITE_BRAND_EXEMPT_TENANTS or "").split(",") if t.strip()
    }
    return bool(tenant_id) and str(tenant_id) in allowed


def check_fields(
    fields: dict[str, str | None],
    tenant_id: UUID | str | None = None,
    lead: frozenset[str] | set[str] = frozenset(),
) -> list[BrandHit]:
    """Hits across several named texts (`where` -> text). Texts named in `lead` say who the site is.

    Beyond each text alone: a financial brand in one text with BVN/OTP/PIN/"reactivate" in another
    ("Kuda Bank" heading, "Enter your OTP" button) is one hit on `site (combined)`."""
    if exempt(tenant_id):
        return []
    hits: list[BrandHit] = []
    mentioned: set[str] = set()
    site_words = False
    for where, text in fields.items():
        if not isinstance(text, str) or not text:
            continue
        if text == _TOO_COMPLEX_TEXT:
            hits.append(BrandHit(where, TOO_COMPLEX))
            continue
        if unsafe_text(text):
            hits.append(BrandHit(where, UNUSUAL_CHARACTERS))
            continue
        found, financial, has_site_word = _analyse(text, where in lead)
        hits.extend(BrandHit(where, brand) for brand in found)
        mentioned |= financial
        site_words = site_words or has_site_word
    if not hits and mentioned and site_words:
        hits.append(BrandHit("site (combined)", sorted(mentioned)[0]))
    return hits


def _label(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def identity_texts_of_spec(spec: dict[str, Any]) -> tuple[dict[str, str | None], set[str]]:
    """The parts of a SiteSpec that say WHO the site is, and which of them lead (name and address).

    Everything below is checked for impersonation words and disguises; only the site name and the
    addresses are `lead` texts, where a bare brand counts. The rest of the body copy is not checked:
    "we accept Paystack" is honest."""
    meta = spec.get("meta") or {}
    out: dict[str, str | None] = {
        "site name": _label(meta.get("name")),
        "address": _label(spec.get("slug")),
    }
    lead = {"site name", "address"}
    out["tagline"] = _label(meta.get("tagline"))
    out["description"] = _label(meta.get("description"))
    logo = meta.get("logo")
    out["logo text"] = _label(logo.get("alt")) if isinstance(logo, dict) else None
    for i, nav in enumerate(spec.get("nav") or []):
        out[f"navigation item {i + 1}"] = (
            _label(nav.get("label")) if isinstance(nav, dict) else None
        )
    cta = spec.get("headerCta")
    out["header button"] = _label(cta.get("label")) if isinstance(cta, dict) else None
    chat = spec.get("chat")
    out["chat greeting"] = _label(chat.get("greeting")) if isinstance(chat, dict) else None
    footer = spec.get("footer")
    out["footer note"] = _label(footer.get("note")) if isinstance(footer, dict) else None
    for p, page in enumerate(spec.get("pages") or []):
        if not isinstance(page, dict):
            continue
        out[f"page {p + 1} address"] = _label(page.get("slug"))
        lead.add(f"page {p + 1} address")
        out[f"page {p + 1} title"] = _label(page.get("title"))
        out[f"page {p + 1} description"] = _label(page.get("description"))
        for s, section in enumerate((page.get("sections") or [])[:12]):
            if not isinstance(section, dict):
                continue
            for field in ("heading", "eyebrow", "subheading"):
                out[f"page {p + 1} section {s + 1} {field}"] = _label(section.get(field))
            badges = section.get("badges")
            if isinstance(badges, list):
                for b, badge in enumerate(badges[:6]):
                    out[f"page {p + 1} section {s + 1} badge {b + 1}"] = _label(badge)
    return out, lead


_MAX_BUNDLE_FIELDS = 3000
_MAX_STYLESHEET_FIELDS = 500


def identity_texts_of_bundle(
    bundle: dict[str, Any], *, site_name: str | None, slug: str | None
) -> tuple[dict[str, str | None], set[str]]:
    """What a chat-built site says, and which of it says WHO the site is.

    A bundle has no separate identity fields, so the site's name and address come from the site row;
    the meta title and the page addresses lead too. Unlike a spec, a bundle's body copy is free text,
    so every section's visible text is read: each block on its own (like a spec's headings), so a
    brand mentioned as a channel ("Order on WhatsApp") passes and a borrowed identity ("Official
    GTBank Login") does not. Past `_MAX_BUNDLE_FIELDS` blocks the rest is read in one text: a long
    page cannot push a brand out of reach."""
    meta = bundle.get("meta") or {}
    css = bundle.get("css") if isinstance(bundle.get("css"), str) else ""
    hidden = hidden_selectors(css)
    complex_page = False
    try:
        pseudo = pseudo_texts(css)
    except TooComplexToRead:
        pseudo, complex_page = {}, True
    out: dict[str, str | None] = {
        "site name": _label(site_name),
        "address": _label(slug),
        "site title": _label(meta.get("title")),
        "site description": _label(meta.get("description")),
    }
    lead = {"site name", "address", "site title"}
    overflow: list[str] = []

    def add(where: str, markup: Any) -> None:
        if not isinstance(markup, str):
            return
        nonlocal complex_page
        try:
            texts = visible_texts(markup, hidden, pseudo)
        except TooComplexToRead:
            complex_page = True
            return
        for n, text in enumerate(texts, start=1):
            if len(out) < _MAX_BUNDLE_FIELDS:
                out[f"{where} text {n}"] = text
            else:
                overflow.append(text)

    layout = bundle.get("layout") or {}
    for part in ("header", "footer"):
        section = layout.get(part)
        if isinstance(section, dict):
            add(part, section.get("html"))
    for p, page in enumerate(bundle.get("pages") or []):
        if not isinstance(page, dict):
            continue
        path = page.get("path")
        if isinstance(path, str) and path.strip("/"):
            out[f"page {p + 1} address"] = path.strip("/")
            lead.add(f"page {p + 1} address")
        out[f"page {p + 1} title"] = _label(page.get("title"))
        out[f"page {p + 1} description"] = _label(page.get("description"))
        for s, section in enumerate(page.get("sections") or []):
            if isinstance(section, dict):
                add(f"page {p + 1} section {s + 1}", section.get("html"))
    for a, slot in enumerate(bundle.get("assets") or []):
        if isinstance(slot, dict):
            out[f"image {a + 1} description"] = _label(slot.get("alt"))
    for n, text in enumerate(css_texts(css), start=1):
        if n <= _MAX_STYLESHEET_FIELDS:
            out[f"stylesheet text {n}"] = text
        else:
            overflow.append(text)
    script = bundle.get("js") if isinstance(bundle.get("js"), str) else ""
    for n, text in enumerate(js_texts(script), start=1):
        if n <= _MAX_STYLESHEET_FIELDS:
            out[f"script text {n}"] = text
        else:
            overflow.append(text)
    if overflow:
        out["the rest of the page text"] = "\n".join(overflow)
    if complex_page:
        out["the page"] = _TOO_COMPLEX_TEXT
    return _within_scan_limit(out, lead)


def _within_scan_limit(
    fields: dict[str, str | None], lead: set[str]
) -> tuple[dict[str, str | None], set[str]]:
    """The matcher reads `MAX_SCANNED` characters of a text and ignores the rest, so a longer text is
    handed over in overlapping pieces (a name that straddles a cut is in both): nothing is skipped.
    """
    step = MAX_SCANNED - 400
    out: dict[str, str | None] = {}
    new_lead = set(lead)
    for where, text in fields.items():
        if not isinstance(text, str) or len(text) <= MAX_SCANNED:
            out[where] = text
            continue
        for n, start in enumerate(range(0, len(text), step), start=1):
            out[f"{where} (part {n})"] = text[start : start + MAX_SCANNED]
            if where in lead:
                new_lead.add(f"{where} (part {n})")
            if start + MAX_SCANNED >= len(text):
                break
    return out, new_lead


def message_for(hits: list[BrandHit]) -> str:
    names = sorted({h.brand for h in hits if h.brand not in (UNUSUAL_CHARACTERS, TOO_COMPLEX)})
    if not names and any(h.brand == TOO_COMPLEX for h in hits):
        return (
            "This page is too complex to check automatically (its styles draw or hide text in too "
            "many places). Please simplify the styles and try again."
        )
    if not names:
        return (
            "This text contains hidden or mixed-alphabet characters (for example a Cyrillic letter "
            "inside a Latin word). Please retype it with ordinary letters."
        )
    return (
        f"This looks like it could be confused with a well-known name ({', '.join(names[:3])}). "
        "Websites cannot pose as banks, payment services or government bodies. "
        "Use your own business name, or contact support if you are an authorised agent."
    )
