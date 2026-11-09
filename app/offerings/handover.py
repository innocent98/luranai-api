"""Handover after a "not in our catalog" reply: "yes" to "Would you like me to connect you with the
team?" has to start the handover, without opening the loose consent matcher to every message.

The general consent flow (`RAGService.detect_escalation_consent`) matches substrings in any message
of up to 15 words ("ok" in "book", "yes" in "yesterday"). That is acceptable after the AI has just
asked for a price-offer handover, but not after a catalog miss, which fires on any unmatched
question. So a catalog miss arms the flow only when the turn really asked for something unlisted
and the reply says so and offers the team, and it stores `strict_consent` in the escalation
context: for that reason only a short whole-message yes counts, anything else clears the flag and
is answered normally.
"""

import re
import unicodedata

from app.offerings.misses import normalise_term

STRICT_KEY = "strict_consent"
REASON = "Not in the catalog: the customer was offered the team"

_STRIP = re.compile(r"[^a-z0-9' ]+")
# Whole-message yes forms, matched by structure (not substring): an optional agreeing word, then
# only fillers and a few set phrases. "ok thanks", "yes but how much is it" and "yesterday ..."
# contain a word outside the vocabulary and do not match.
_FILL = r"(?:please|pls|plz|kindly|abeg|o|oo|ma|sir|sure|now|then|na)"
_YES = (
    r"(?:yes|yeah|yea|ya|yh|yep|yup|ok|okay|alright|oya|sure|of course|certainly|absolutely|"
    r"yes sure|yes sir)"
)
_TEAM_OBJ = r"(?:to |with )?(?:the |a |an |your |our )?(?:team|someone|human|agent|person|support|staff|representative)"
_CONSENT = re.compile(
    rf"^(?:{_YES}(?: {_FILL})*"
    r"(?: (?:do it|do|go ahead|i would|i would like that|i would like to|i d like that|that would be great|"
    rf"connect me(?: {_TEAM_OBJ})?))?(?: {_FILL})*"
    rf"|(?:{_FILL} )*connect me(?: {_TEAM_OBJ})?(?: {_FILL})*"
    rf"|(?:{_FILL} )*(?:do it|go ahead|do)(?: {_FILL})*"
    r"|(?:please|pls|plz|kindly)(?: do| go ahead| do it)?"
    r")$"
)
_REJECT = {
    "no",
    "nope",
    "nah",
    "no thanks",
    "no thank you",
    "no thanks i'm good",
    "not now",
    "never mind",
    "nevermind",
    "no need",
}


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")  # zero-width, bidi marks
    return " ".join(_STRIP.sub(" ", text.lower().replace("\u2019", "'")).split())


def strict_consent(message: str) -> str | None:
    """ "consent" / "reject" only when the WHOLE message is a short yes (ok, okay, yes please do,
    yes o, alright, oya, connect me pls, ...) or no; no substring matching, so "ok thanks",
    "yesterday you said 2 days" and "Do you sell notebooks?" are None."""
    text = _plain(message)
    if text in _REJECT:
        return "reject"
    if len(text) <= 60 and _CONSENT.match(text):
        return "consent"
    return None


_NOT_LISTED = re.compile(
    r"\b(?:isn't|aren't|is not|are not|wasn't|not)\b[^.?!]{0,40}"
    r"\b(?:listed|in (?:our|the)(?: \w+)? (?:catalog|catalogue|list|range)|part of (?:our|the|what)"
    r"|something we|available|offered|sold|stocked|carried)\b|"
    r"\b(?:don't|do not|doesn't|does not)\s+(?:have|sell|stock|carry|offer|do|provide)\b|"
    r"\b(?:we|i)\s+no\s+get\b|\bnot listed\b|\b(?:can't|cannot|couldn't) find\b",
    re.IGNORECASE,
)
_TEAM_WORD = r"(?:team|staff|someone|human|agent|support|colleague|representative|person)"
# an offer made to the customer: a yes/no question that starts like one and names a hand-over verb
# near a team word ("Would you like me to connect you with the team?"). "ask" and bare "put" are
# not offers ("Can I ask your name so our team can reach you?", "put you on our mailing list")
_OFFER = re.compile(
    r"\b(?:would you like|do you want|want me to|shall i|should i|can i|may i|would you prefer|"
    r"if you(?:'d| would) like)\b[^.?!]{0,40}"
    r"\b(?:connect (?:you|me|this)|put you (?:through|in touch)|pass (?:you|this|that|it|your \w+)"
    r"(?: on)? to|hand (?:you|this|that|it)(?: over)? to|transfer (?:you|this|that|it)|"
    r"check with)\b"
    rf"[^.?!]{{0,40}}\b{_TEAM_WORD}\b",
    re.IGNORECASE,
)
# a clear support intent is not a product ask ("I want a refund", "I need help with my order"): the
# catalog-miss reason would be wrong on the ticket
_SUPPORT = re.compile(
    r"\b(?:refund|complain\w*|help|support|cancel\w*|invoice|receipt|my order|order status|track\w*|"
    r"delivery status|payment (?:issue|problem|failed)|speak|talk|manager|agent|human|person)\b",
    re.IGNORECASE,
)


def says_not_listed(reply: str) -> bool:
    return bool(_NOT_LISTED.search((reply or "").replace("’", "'")))


def offers_the_team(reply: str) -> bool:
    """The FINAL question of the reply offers to connect the customer with a person (a trailing
    "Or would you like to see our phones?" makes it an alternative, not an offer)."""
    questions = [
        x
        for x in re.split(r"(?<=[.!?])\s+|\n+", (reply or "").replace("\u2019", "'"))
        if x.strip().endswith("?")
    ]
    return bool(questions) and bool(_OFFER.search(questions[-1]))


def should_arm(message: str, reply: str) -> bool:
    """The turn asked for something (not a greeting, an hours or delivery question), the reply says
    it is not listed, and it offers the team: a plain "yes" next is a consent to that offer."""
    return (
        normalise_term(message) is not None
        and not _SUPPORT.search(message or "")
        and says_not_listed(reply)
        and offers_the_team(reply)
    )


def is_latest_non_customer_message(db, session_id, message_id) -> bool:
    """The message the flag was armed on is still the last thing said to the customer. Anything
    after it (an escalation confirmation, a human reply, a resolution notice) means the question
    "connect you with the team?" is no longer the open one, so a later "yes" is not an answer."""
    from sqlalchemy import select

    from app.db.models.conversation import Message, MessageRole

    if not message_id:
        return False
    latest = db.execute(
        select(Message.id)
        .where(Message.session_id == session_id, Message.role != MessageRole.USER)
        .order_by(Message.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    return latest is not None and str(latest) == str(message_id)


__all__ = [
    "STRICT_KEY",
    "REASON",
    "is_latest_non_customer_message",
    "should_arm",
    "strict_consent",
    "offers_the_team",
    "says_not_listed",
]
