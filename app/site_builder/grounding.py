"""Text normalisation and the grounding corpus used by the claim-grounding gate and the intake scrub.

Everything that decides "does the brief say this?" lives here so the linter, the intake scrub and the
editor's guard agree. Two rules came out of the security review of the first version:

* **Compare what a reader sees, not what the bytes are.** `fold` applies NFKC (full-width and circled
  digits, ligatures, the full-width `@`), removes invisible format characters (zero-width spaces and
  joiners, soft hyphens, bidi marks), turns every kind of space into a plain one and maps the common
  Cyrillic and Greek look-alikes of Latin letters to Latin. A phone number split by no-break spaces or
  `/`, or a marker written with a Cyrillic `і`, is the same text after folding.
* **Ground a claim only in what the owner structurally stated, and only if they stated it
  positively.** The corpus is the business description, the offerings, the FAQs and the opening hours:
  NOT the owner's free-form prompt (it may be an instruction to the model), NOT customer reviews
  (someone else's words, and a way to smuggle claims in), NOT the address or phone. "We do not offer
  free delivery" and "No refunds" must not ground "free delivery" or "refund", and "wholesale" must
  not ground "sale".
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any
from urllib.parse import urlsplit

# --- folding ------------------------------------------------------------------------------------

_CONFUSABLES = str.maketrans(
    {
        # Cyrillic
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ї": "i",
        "ј": "j", "ѕ": "s", "ԁ": "d", "һ": "h", "ԛ": "q", "ԝ": "w", "к": "k", "м": "m", "т": "t",
        "н": "h", "в": "b",
        "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
        "Т": "T", "Х": "X", "У": "Y", "І": "I", "Ј": "J", "Ѕ": "S",
        # Greek
        "ο": "o", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t", "υ": "u",
        "χ": "x", "ϲ": "c", "Ο": "O", "Α": "A", "Β": "B", "Ε": "E", "Ι": "I", "Κ": "K", "Μ": "M",
        "Ν": "N", "Ρ": "P", "Τ": "T", "Χ": "X", "Υ": "Y", "Ζ": "Z",
    }
)  # fmt: skip


def fold(text: str) -> str:
    """The text a reader sees, in a form the checks can compare."""
    out: list[str] = []
    for ch in unicodedata.normalize("NFKC", text or ""):
        cat = unicodedata.category(ch)
        if cat == "Cf":
            continue  # zero-width space/joiner, soft hyphen, bidi marks, BOM
        if cat in ("Zs", "Zl", "Zp") or ch in "\t\r":
            out.append(" ")
        elif cat == "Cc" and ch != "\n":
            continue
        else:
            out.append(ch)
    return "".join(out).translate(_CONFUSABLES)


# --- the grounding corpus ----------------------------------------------------------------------


def _strings(node: Any):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


def facts_text(brief: dict[str, Any]) -> str:
    """What the owner structurally stated about the business: description, offerings, FAQs, hours.

    Not the free-form prompt, not reviews, not the address or contact numbers."""
    biz = brief.get("business") or {}
    parts = [str(biz.get(k) or "") for k in ("name", "industry", "description", "tagline", "city")]
    for o in brief.get("offerings") or []:
        if isinstance(o, dict):
            parts += [str(o.get(k) or "") for k in ("name", "description", "category")]
    for f in brief.get("faqs") or []:
        if isinstance(f, dict):
            answer = str(f.get("a") or "")
            # "Is delivery free? No, it costs N2,000": the question is not a statement of fact.
            refused = bool(_NEGATORS.match(fold(answer).strip().lower().lstrip("(\"' ")))
            parts += ([] if refused else [str(f.get("q") or "")]) + [answer]
    for h in (brief.get("contact") or {}).get("hours") or []:
        if isinstance(h, dict):
            parts += [str(h.get("days") or ""), str(h.get("hours") or "")]
    return fold("\n".join(parts)).lower()


_NEGATORS = re.compile(
    r"\b(?:no|not|never|without|cannot|nor|neither|none|zero|nothing)\b|n['’]?t\b", re.IGNORECASE
)
_SENTENCE_END = re.compile(r"[.!?;\n]")


def _negated(text: str, start: int) -> bool:
    """A negation within the few words before `start`, in the same sentence."""
    before = text[:start]
    ends = list(_SENTENCE_END.finditer(before))
    sentence = before[ends[-1].end() :] if ends else before
    return bool(_NEGATORS.search(" ".join(sentence.split()[-6:])))


def phrase_regex(phrase: str) -> re.Pattern[str]:
    """The phrase as whole words (so `sale` is not inside `wholesale`), allowing a plural or past
    form (`refund` -> `refunds`, `guarantee` -> `guaranteed`)."""
    left = r"\b" if phrase[0].isalnum() else ""
    right = r"(?:s|es|d|ed)?\b" if phrase[-1].isalnum() else ""
    return re.compile(left + re.escape(phrase) + right, re.IGNORECASE)


def stated(phrase_re: re.Pattern[str], facts: str, phrase: str = "") -> bool:
    """The owner states it positively: at least one occurrence that is not negated.

    A "free X" offer is also stated when one non-negated sentence has both words ("Is the first
    consultation free? Yes."), since owners rarely write the exact phrase."""
    if any(not _negated(facts, m.start()) for m in phrase_re.finditer(facts)):
        return True
    words = phrase.lower().split()
    if len(words) == 2 and words[0] == "free":
        noun = re.compile(rf"\b{re.escape(words[1])}(?:s|es)?\b")
        for sentence in re.split(r"[.!?;\n]+", facts):
            if re.search(r"\bfree\b", sentence) and noun.search(sentence):
                if not _NEGATORS.search(sentence):
                    return True
    return False


# --- numbers -----------------------------------------------------------------------------------

_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numerals(text: str) -> set[str]:
    return {m.group(0).replace(",", "").rstrip(".") for m in _NUM_RE.finditer(fold(text))}


def _price_str(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def offering_prices(brief: dict[str, Any]) -> set[str]:
    return {
        _price_str(o["price"])
        for o in brief.get("offerings") or []
        if isinstance(o, dict) and isinstance(o.get("price"), int | float)
    }


MONEY_RE = re.compile(
    r"(?:(?:₦|\bNGN\b|\bUSD\b|\bGHS\b|\bKES\b|\bZAR\b|[$€£])\s?\d[\d,]*(?:\.\d+)?"
    r"|\bN\s?\d[\d,]{2,}(?:\.\d+)?"
    r"|\b\d[\d,]*(?:\.\d+)?\s?(?:naira|dollars?|cedis?|shillings?|rand|k\b))",
    re.IGNORECASE,
)
_NUMBER_WORDS = (
    "a|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    "sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
    "hundred|thousand|million|and"
)
_CURRENCY_WORDS = r"naira|dollars?|cedis?|shillings?|rand|pounds?|euros?|kobo"
WORD_MONEY_RE = re.compile(
    rf"\b(?:(?:{_NUMBER_WORDS})[\s-]+)+(?:{_CURRENCY_WORDS})\b", re.IGNORECASE
)


def money_amounts(brief: dict[str, Any], facts: str) -> set[str]:
    """Amounts a price in copy may show: an offering's price, or a money figure the owner wrote in
    the description, an offering or an FAQ (so "from ₦15,000" for a trial grounds that trial)."""
    out = offering_prices(brief)
    for m in MONEY_RE.finditer(facts):
        out |= numerals(m.group(0)) or {re.sub(r"\D", "", m.group(0))}
    return out


def fact_numbers(brief: dict[str, Any], facts: str) -> set[str]:
    """Figures that may appear as counts, years and percentages: numbers in the description,
    offerings and FAQs, and offering prices. NOT the address, phone, reviews or prompt."""
    return numerals(facts) | offering_prices(brief)


def loose_numbers(brief: dict[str, Any], facts: str) -> set[str]:
    """Figures that may appear anywhere in copy without being a claim: the above plus the address
    and the owner's own phone digits (a street number in "find us at 12 Allen Avenue")."""
    contact = brief.get("contact") or {}
    return fact_numbers(brief, facts) | numerals(str(contact.get("address") or ""))


# --- contact details in disguise ---------------------------------------------------------------

# 7 or more digits with any of the common separators between them (space, dot, dash, slash,
# brackets, bullets). Run on folded text: no-break/zero-width spaces and full-width or circled
# digits are already plain by then.
PHONE_RUN_RE = re.compile(r"(?<![\w.])\+?\d(?:[ ().\-/\\|·•_]{0,3}\d){6,}(?![\w])")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_TLDS = r"(?:com|ng|net|org|io|co|app|info|biz|shop|store|me|xyz|ly|tv|ai|dev|site|online)"
# "bookings at evil dot com", "bookings (at) evil (dot) com", "bookings[at]evil[dot]ng"
OBFUSCATED_EMAIL_RE = re.compile(
    r"\b[a-z0-9][a-z0-9._%+\-]*\s*(?:[\(\[\{<]\s*at\s*[\)\]\}>]|\s+at\s+)\s*"
    r"[a-z0-9][a-z0-9\-]*(?:\s*(?:\.|[\(\[\{<]\s*dot\s*[\)\]\}>]|\s+dot\s+)\s*[a-z0-9][a-z0-9\-]*)*"
    rf"\s*(?:\.|[\(\[\{{<]\s*dot\s*[\)\]\}}>]|\s+dot\s+)\s*{_TLDS}\b",
    re.IGNORECASE,
)
BARE_DOMAIN_RE = re.compile(
    rf"(?<![@\w.-])(?:[a-z0-9][a-z0-9-]*\.)+{_TLDS}\b(?![\w@-])(?:/\S*)?", re.IGNORECASE
)


def allowed_domains(brief: dict[str, Any], urls: set[str]) -> set[str]:
    """Hosts the owner supplied: their image/logo/Instagram URLs and their e-mail's domain."""
    hosts: set[str] = set()
    for url in urls:
        try:
            host = urlsplit(url).hostname
        except ValueError:
            host = None
        if host:
            hosts.add(host.lower())
    email = str((brief.get("contact") or {}).get("email") or "")
    if "@" in email:
        hosts.add(email.rsplit("@", 1)[1].lower())
    return hosts


def has_contact_detail(text: str) -> bool:
    """Does `text` carry something that reaches a person or a site: a phone number, an e-mail
    (plain or spelled out) or a domain? Used to refuse pasted third-party text that smuggles one."""
    folded = fold(text)
    return bool(
        PHONE_RUN_RE.search(folded)
        or EMAIL_RE.search(folded)
        or OBFUSCATED_EMAIL_RE.search(folded)
        or BARE_DOMAIN_RE.search(folded)
        or re.search(r"https?://", folded, re.IGNORECASE)
    )
