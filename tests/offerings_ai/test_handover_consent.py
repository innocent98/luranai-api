"""A plain "yes" after a not-in-our-catalog team offer starts the handover; nothing else does.

The loose consent matcher (substring, up to 15 words) must not be reachable from a catalog miss:
a catalog miss is any unmatched question (hours, delivery, greetings), and "ok" is in "book".
"""

import pytest
from sqlalchemy import func, select

from app.db.models.conversation import ConversationSession, Ticket
from app.offerings.handover import (
    offers_the_team,
    says_not_listed,
    should_arm,
    strict_consent,
)
from app.services.conversation_service import message_channel
from tests.offerings_ai.helpers import (
    add_offering,
    automation_patch,
    make_tenant,
    retrieval_patch,
    send,
)
from tests.offerings_ai.test_chat_grounding import Plain, _shop

MISS = "Plumbing isn't in our catalog. Would you like me to connect you with the team?"


def _session(db, tid):
    sess = db.execute(
        select(ConversationSession).where(ConversationSession.tenant_id == tid)
    ).scalar_one()
    db.refresh(sess)
    return sess


def _tickets(db, tid) -> int:
    return db.execute(
        select(func.count()).select_from(Ticket).where(Ticket.tenant_id == tid)
    ).scalar()


def _armed(db, tid) -> bool:
    return bool((_session(db, tid).meta or {}).get("pending_escalation"))


def _first_miss(client, db, plain, message="do you do plumbing"):
    tid = _shop(db)
    with plain.patch(), retrieval_patch(), automation_patch():
        r = send(client, tid, message)
    assert r.status_code == 200, r.text
    return tid, r.json()


# -- unit: the strict yes / no ------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "Yes!",
        "yes please",
        "Yes, please.",
        "yeah",
        "please do",
        "connect me",
        "Sure",
        "YES  PLEASE",
    ],
)
def test_a_short_whole_message_yes_is_consent(text):
    assert strict_consent(text) == "consent"


@pytest.mark.parametrize(
    "text",
    [
        "Do you sell notebooks?",
        "I want to book a haircut",
        "Please how much is the black sneaker?",
        "ok thanks",
        "ok",
        "yesterday you said 2 days",
        "yes but how much is it",
        "I'd like to know the price of the bag",
        "that would be sure fire",
        "please",  # replaced below: a lone "please" IS a yes
    ][:-1],
)
def test_nothing_else_is_consent(text):
    assert strict_consent(text) is None


def test_a_lone_please_is_a_yes_and_a_whole_message_no_is_a_rejection():
    assert strict_consent("please") == "consent"
    for text in ("no", "No thanks.", "nope", "never mind"):
        assert strict_consent(text) == "reject"
    assert strict_consent("no I mean the white one") is None
    assert strict_consent("know how much?") is None  # "no" inside "know"


# -- unit: when to arm --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message, reply",
    [
        ("do you do plumbing", MISS),
        (
            "do you have iPhones?",
            "Sorry, we don't have any iPhones. Shall I pass this to our staff?",
        ),
        (
            "I want a 3-bedroom flat in Lekki",
            "That isn't listed here. Do you want me to ask the team?",
        ),
    ],
)
def test_a_real_unlisted_ask_with_a_team_offer_arms(message, reply):
    assert should_arm(message, reply)


@pytest.mark.parametrize(
    "message, reply",
    [
        # nothing was asked for
        ("hello", MISS),
        ("what time do you open?", MISS),
        ("ok thanks", MISS),
        # the reply does not say it is not listed
        ("do you do plumbing", "We do plumbing. Would you like me to connect you with the team?"),
        (
            "how much is delivery to lekki?",
            "Delivery is ₦2,000 per order. Would you like me to connect you with the team?",
        ),
        # the reply says it but offers no human
        ("do you do plumbing", "Plumbing isn't in our catalog. Is there something else you need?"),
        ("do you do plumbing", "Plumbing isn't in our catalog. The team is closed today."),
        # questions that mention the team but offer no handover
        (
            "do you do plumbing",
            "Plumbing isn't in our catalog. Can I reach our support team by email?",
        ),
        ("do you do plumbing", "Plumbing isn't listed. How many people are on your team?"),
        (
            "do you do plumbing",
            "Plumbing isn't listed. Would you like to speak with our sales team?",
        ),
        # a statement, not a question
        ("do you do plumbing", "Plumbing isn't in our catalog. I'll connect you with the team."),
    ],
)
def test_everything_else_does_not_arm(message, reply):
    assert not should_arm(message, reply), (message, reply)


def test_the_two_reply_checks_on_their_own():
    assert says_not_listed("iPhones aren't in the catalog.")
    assert not says_not_listed("We sell iPhones.")
    assert offers_the_team("Shall I pass this to our staff?")
    assert not offers_the_team("Please reach our support team by email?")


# -- through the endpoint -----------------------------------------------------------------------


def test_a_yes_after_a_not_listed_reply_starts_the_handover(client, db):
    plain = Plain(MISS)
    tid, first = _first_miss(client, db, plain)
    assert first["message"]["content"] == MISS
    assert first["message"]["meta"]["escalation_action"] == "no_escalation"  # decision untouched
    sess = _session(db, tid)
    ctx = (sess.meta or {}).get("escalation_context") or {}
    assert (sess.meta or {}).get("pending_escalation") is True and ctx.get("strict_consent") is True
    with plain.patch(), retrieval_patch(), automation_patch():
        second = send(client, tid, "yes please", session_id=first["session_id"])
    out = second.json()
    assert out["should_escalate"] is True and out["ticket_id"]
    assert len(plain.prompts) == 1  # the "yes" never reached the model
    assert _tickets(db, tid) == 1
    assert not _armed(db, tid)


def test_the_same_flow_over_whatsapp(client, db):
    """WhatsApp and voice both call `send_message`; the channel only changes the formatting."""
    plain = Plain(MISS)
    marker = message_channel.set("whatsapp")
    try:
        tid, first = _first_miss(client, db, plain)
        with plain.patch(), retrieval_patch(), automation_patch():
            second = send(client, tid, "yes", session_id=first["session_id"])
    finally:
        message_channel.reset(marker)
    assert second.json()["should_escalate"] is True and _tickets(db, tid) == 1


@pytest.mark.parametrize(
    "followup",
    [
        "Do you sell notebooks?",
        "I want to book a haircut",
        "Please how much is the black sneaker?",
        "ok thanks",
        "yesterday you said 2 days",
    ],
)
def test_any_other_message_clears_the_flag_and_goes_to_the_model(client, db, followup):
    plain = Plain(MISS)
    tid, first = _first_miss(client, db, plain)
    assert _armed(db, tid)
    with plain.patch(), retrieval_patch(), automation_patch():
        second = send(client, tid, followup, session_id=first["session_id"])
    out = second.json()
    assert out["should_escalate"] is False and not out.get("ticket_id")
    assert len(plain.prompts) == 2  # the model answered the follow-up
    assert _tickets(db, tid) == 0


def test_a_whole_message_no_is_acknowledged_without_a_ticket(client, db):
    plain = Plain(MISS)
    tid, first = _first_miss(client, db, plain)
    with plain.patch(), retrieval_patch(), automation_patch():
        second = send(client, tid, "no thanks", session_id=first["session_id"])
    assert second.json()["should_escalate"] is False and _tickets(db, tid) == 0
    assert not _armed(db, tid)


def test_a_second_yes_does_not_make_a_second_ticket(client, db):
    plain = Plain(MISS)
    tid, first = _first_miss(client, db, plain)
    with plain.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "yes", session_id=first["session_id"])
        send(client, tid, "yes", session_id=first["session_id"])
    assert _tickets(db, tid) == 1


@pytest.mark.parametrize(
    "message, reply",
    [
        ("hello", MISS),
        ("what time do you open?", MISS),
        (
            "how much is delivery to lekki?",
            "Delivery takes two days. Would you like me to connect you with the team?",
        ),
        ("do you do plumbing", "Are you asking whether we offer plumbing?"),
    ],
)
def test_a_reply_that_is_not_a_not_listed_offer_does_not_arm(client, db, message, reply):
    plain = Plain(reply)
    tid, _ = _first_miss(client, db, plain, message)
    assert not _armed(db, tid)


def test_a_catalog_tenant_with_a_match_does_not_arm(client, db):
    plain = Plain(
        "The black sneaker is [[price:#1]]. Would you like me to connect you with the team?"
    )
    tid, _ = _first_miss(client, db, plain, "how much is the black sneaker")
    assert not _armed(db, tid)


def test_a_tenant_without_a_catalog_is_unchanged(client, db):
    tid = make_tenant(db)  # no items: the catalog path is skipped entirely
    plain = Plain(MISS)
    with plain.patch(), retrieval_patch(), automation_patch():
        r = send(client, tid, "do you do plumbing")
    assert r.json()["message"]["content"] == MISS
    assert not _armed(db, tid)
    assert "offerings" not in r.json()["message"]["meta"]


def test_a_flag_set_by_another_flow_keeps_the_loose_consent(client, db):
    """The price-offer / orchestrator flows arm without `strict_consent`: their behaviour is as
    before (a substring consent still counts there)."""
    plain = Plain("Sure.")
    tid = _shop(db)
    with plain.patch(), retrieval_patch(), automation_patch():
        first = send(client, tid, "hello")
    sid = first.json()["session_id"]
    sess = _session(db, tid)
    sess.meta = {
        **(sess.meta or {}),
        "pending_escalation": True,
        "escalation_context": {"reason": "x"},
    }
    db.commit()
    with plain.patch(), retrieval_patch(), automation_patch():
        second = send(client, tid, "ok thanks", session_id=sid)
    assert second.json()["should_escalate"] is True


def test_a_guard_fallback_that_offers_the_team_arms_too(client, db):
    """A price with no source is blocked and replaced by "I don't have that listed. Would you like
    me to connect you with the team?": the customer really is offered the team, so "yes" counts."""
    plain = Plain("Delivery is ₦2,000. Would you like me to connect you with the team?")
    tid, first = _first_miss(client, db, plain, "how much is delivery to lekki?")
    assert "I don't have that listed" in first["message"]["content"]
    assert _armed(db, tid)
    with plain.patch(), retrieval_patch(), automation_patch():
        second = send(client, tid, "yes", session_id=first["session_id"])
    assert second.json()["should_escalate"] is True
