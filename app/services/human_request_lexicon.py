"""Does the customer ask for a human? One phrase table for Nigerian Pidgin, Yoruba, Hausa and Igbo.

`RAGService.should_escalate` (every chat channel) and `RAGService.is_explicit_human_request` (voice)
both decide through `RAGService._matches_human_request`, which asks this module for the non-English
part; the English phrases stay in `RAGService._HUMAN_REQUEST_PATTERNS`. Like `app/offerings/lexicon.py`
this is a data table with its own test table (`tests/unit/test_human_request_lexicon.py`): extend it from
real misses.

A phrase needs a TALK/CONNECT verb and a PERSON noun in that order and close together, so "person wey
buy am before talk say e good", "ọmọ mi ní ènìyàn" or "mmadụ ole" do not fire. Pidgin, Yoruba, Hausa and
Igbo entries come from published usage and have NOT had a native-speaker review. Matching runs on
folded text: lower-cased, accents and dots under letters removed, apostrophes removed.
"""

import re
import unicodedata

_MAX_CHARS = 400
_EXTRA = {"ƙ": "k", "ɗ": "d", "ɓ": "b", "ʼ": "", "’": "", "'": "", "`": ""}


def fold(text: str | None) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "")[:_MAX_CHARS].lower())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return "".join(_EXTRA.get(c, c) for c in stripped)


# the two broad Pidgin phrases ("talk to person") are also plain English: they count as Pidgin only
# next to a Pidgin word, so an English customer keeps the English reply and confirmation line
_PIDGIN_WORD = r"^(?=.*\b(?:abeg|wan|dey|wetin|oga|una|na|sef|wahala|make\s+i)\b).*?"

_GAP = r"(?:\W+\w+){0,4}?\W+"  # up to four filler words between the verb and the noun

# (language, regex on folded text)
HUMAN_REQUEST: list[tuple[str, str]] = [
    # Nigerian Pidgin, including code-mixed forms ("I wan talk to person", "abeg give me human")
    (
        "pidgin",
        rf"{_PIDGIN_WORD}\b(?:talk|speak|chat|reason)\b{_GAP}(?:to|with|wit)\b{_GAP}(?:a\s+|one\s+)?"
        r"(?:real\s+)?(?:person|persin|human|somebody|somebodi|oga|madam|staff|agent|owner)\b",
    ),
    (
        "pidgin",
        rf"{_PIDGIN_WORD}\b(?:give|connect|put|carry|link)\s+me\b{_GAP}(?:to\s+|with\s+|through\s+to\s+)?"
        r"(?:a\s+|one\s+|any\s+)?(?:real\s+)?(?:human|person|persin|somebody|agent|staff)\b",
    ),
    (
        "pidgin",
        r"\bno\s+be\s+(?:a\s+)?(?:robot|bot|machine)\b|\bi\s+no\s+want\s+(?:robot|bot|ai)\b",
    ),
    (
        "pidgin",
        r"\b(?:i|we)\s+(?:wan|want)\s+(?:a\s+|one\s+)?(?:real\s+)?(?:human|person|persin)\b",
    ),
    # Yoruba ("mo fẹ́ bá ènìyàn gidi sọ̀rọ̀", "ẹ so mi pọ̀ mọ́ òṣìṣẹ́")
    ("yoruba", r"\bba\s+(?:eniyan|osise|oluranlowo|eda)\b"),
    ("yoruba", r"\b(?:eniyan|osise)\s+(?:gidi|tooto|kan)\b"),
    ("yoruba", r"\boluranlowo\b"),
    (
        "yoruba",
        r"\bso\s+mi\s+po\b(?:\W+\w+){0,3}?\W+(?:eniyan|osise|oluranlowo)\b",
    ),
    # Hausa ("ina so in yi magana da mutum na gaske", "ka hada ni da ma'aikaci")
    (
        "hausa",
        rf"\bmagana\s+da\b{_GAP}(?:wani\s+)?(?:mutum|dan\s+adam|maaikaci|wakili|jami|ma\s+aikaci)\w*",
    ),
    ("hausa", r"\bmutum\s+na\s+gaske\b"),
    (
        "hausa",
        rf"\bhada\s*ni\b{_GAP}(?:da\s+)?(?:wani\s+)?(?:mutum|maaikaci|wakili|dan\s+adam)\w*",
    ),
    # Igbo ("achọrọ m ikwu okwu na mmadụ n'ezie", "jikọọ m na onye ọrụ")
    ("igbo", r"\bikwu\s+okwu\b(?:\W+\w+){0,3}?\W+(?:mmadu|onye\s+oru|onye)\b"),
    ("igbo", r"\bmmadu\s+nezie\b|\bmmadu\s+di\s+ndu\b"),
    (
        "igbo",
        r"\bjiko+\s+m\b(?:\W+\w+){0,3}?\W+(?:mmadu|onye\s+oru|onye)\b",
    ),
    ("igbo", r"\bonye\s+oru\b(?:\W+\w+){0,3}?\W+(?:kwuo|kwuru)\b"),
]

_COMPILED = [(lang, re.compile(rx, re.IGNORECASE)) for lang, rx in HUMAN_REQUEST]


def human_request_language(text: str | None) -> str | None:
    """The language of the first phrase that asks for a human ("pidgin", "yoruba", "hausa",
    "igbo"), or None. English phrases are not here: see `RAGService._HUMAN_REQUEST_PATTERNS`."""
    folded = fold(text)
    for lang, rx in _COMPILED:
        if rx.search(folded):
            return lang
    return None


# What the customer is told when the request opens an escalation (the English line stays in chat.py).
# Short, plain wording; NOT native-reviewed.
HANDOFF_CONFIRMATION = {
    "pidgin": "Oya! I dey connect you with person from our team now.",
    "yoruba": "Ó dára! Mo ń so yín pọ̀ mọ́ ẹnìkan nínú ẹgbẹ́ wa báyìí.",
    "hausa": "To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.",
    "igbo": "Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.",
}
