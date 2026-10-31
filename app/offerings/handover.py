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

from app.offerings.misses import normalise_term

STRICT_KEY = "strict_consent"
REASON = "Not in the catalog: the customer was offered the team"

_STRIP = re.compile(r"[^a-z0-9' ]+")
_CONSENT = {
    "yes",
    "yeah",
    "yep",
    "yup",
    "sure",
    "yes sure",
    "sure please",
    "yes please",
    "yeah please",
    "yep please",
    "yes pls",
    "pls",
    "please",
    "please do",
    "pls do",
    "yes do",
    "yes do it",
    "do it",
    "go ahead",
    "yes go ahead",
    "please go ahead",
    "connect me",
    "please connect me",
    "connect me please",
    "yes connect me",
    "yes connect me please",
    "yes abeg",
    "abeg connect me",
    "of course",
    "yes of course",
    "that would be great",
    "yes that would be great",
}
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
    return " ".join(_STRIP.sub(" ", (text or "").lower().replace("’", "'")).split())


def strict_consent(message: str) -> str | None:
    """ "consent" / "reject" only when the WHOLE message is one of a few short answers; no substring
    matching, so "ok thanks", "yesterday you said 2 days" and "Do you sell notebooks?" are None."""
    text = _plain(message)
    if text in _CONSENT:
        return "consent"
    if text in _REJECT:
        return "reject"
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
# an offer made to the customer: a yes/no question that starts like one and names an offer verb
# near a team word ("Would you like me to connect you with the team?")
_OFFER = re.compile(
    r"\b(?:would you like|do you want|want me to|shall i|should i|can i|may i|would you prefer|"
    r"if you(?:'d| would) like)\b[^.?!]{0,60}"
    r"\b(?:connect|put|pass|forward|transfer|escalate|refer|hand|loop|check with|ask)\b"
    rf"[^.?!]{{0,40}}\b{_TEAM_WORD}\b",
    re.IGNORECASE,
)


def says_not_listed(reply: str) -> bool:
    return bool(_NOT_LISTED.search((reply or "").replace("’", "'")))


def offers_the_team(reply: str) -> bool:
    """A question sentence that offers to connect the customer with a person."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", (reply or "").replace("’", "'")):
        if sentence.strip().endswith("?") and _OFFER.search(sentence):
            return True
    return False


def should_arm(message: str, reply: str) -> bool:
    """The turn asked for something (not a greeting, an hours or delivery question), the reply says
    it is not listed, and it offers the team: a plain "yes" next is a consent to that offer."""
    return normalise_term(message) is not None and says_not_listed(reply) and offers_the_team(reply)


__all__ = [
    "STRICT_KEY",
    "REASON",
    "should_arm",
    "strict_consent",
    "offers_the_team",
    "says_not_listed",
]
