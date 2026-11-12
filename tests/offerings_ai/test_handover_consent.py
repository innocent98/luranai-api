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
            "That isn't listed here. Do you want me to connect you with someone from the team?",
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
    _capture("yes", {"first": first, "second": out})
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
    ctx = (_session(db, tid).meta or {}).get("escalation_context") or {}
    assert ctx.get("strict_consent") is True  # not just pending: the loose matcher must not apply
    with plain.patch(), retrieval_patch(), automation_patch():
        second = send(client, tid, "yes", session_id=first["session_id"])
    assert second.json()["should_escalate"] is True


# -- second Opus pass (e804e99) ----------------------------------------------------------------

YES_FORMS = [
    "ok", "okay", "Okay.", "ok please", "ok sure", "yes please do", "Yes, please do.", "yes pls",
    "yes pls do", "yeah (sure)", "yes o", "yes oo", "yes ma", "yes sir", "alright", "oya", "yea",
    "ya", "yh", "plz", "yes plz", "connect me pls", "connect me to the team", "kindly connect me",
    "Yes I would like that.", "yes\u200b please", "YES!!", "yes \U0001F44D", "Yes please connect me",
]  # fmt: skip


@pytest.mark.parametrize("text", YES_FORMS)
def test_the_common_whole_message_yes_forms_count(text):
    assert strict_consent(text) == "consent", text


@pytest.mark.parametrize(
    "text",
    ["ok thanks", "ok how much is it", "yes but how much is it", "ok. what about delivery?",
     "sure fire", "yes and no", "okay what time do you open"],
)  # fmt: skip
def test_a_yes_word_inside_a_longer_message_does_not_count(text):
    assert strict_consent(text) is None, text


def test_a_missed_yes_then_a_model_re_offer_re_arms_so_the_next_yes_works(client, db):
    """Item 1: "yes I would really like some help" is not a recognised yes; the model answers and
    offers the team again; that offer arms the flag even though "ok" later has no ask in it."""
    plain = Plain(MISS)
    tid, first = _first_miss(client, db, plain)
    with plain.patch(), retrieval_patch(), automation_patch():
        second = send(
            client, tid, "yes I would really love some help", session_id=first["session_id"]
        )
    assert second.json()["should_escalate"] is False and _tickets(db, tid) == 0
    ctx = (_session(db, tid).meta or {}).get("escalation_context") or {}
    assert ctx.get("strict_consent") is True and ctx.get("original_query") == "do you do plumbing"
    with plain.patch(), retrieval_patch(), automation_patch():
        third = send(client, tid, "ok", session_id=first["session_id"])
    assert third.json()["should_escalate"] is True and _tickets(db, tid) == 1


def test_a_stale_flag_is_not_honoured_after_the_session_moved_on(client, db):
    """Item 2: armed, then escalated another way (the talk-to-human token), then resolved and the
    customer says yes: no second ticket, and the flag is gone."""
    from app.api.v1.endpoints.chat import TALK_TO_HUMAN_TOKEN
    from app.db.models.conversation import SessionStatus

    plain = Plain(MISS)
    tid, first = _first_miss(client, db, plain)
    sid = first["session_id"]
    armed_ctx = dict((_session(db, tid).meta or {})["escalation_context"])
    with plain.patch(), retrieval_patch(), automation_patch():
        esc = send(client, tid, TALK_TO_HUMAN_TOKEN, session_id=sid)
    assert esc.json()["should_escalate"] is True and _tickets(db, tid) == 1
    sess = _session(db, tid)
    assert not (sess.meta or {}).get("pending_escalation")  # escalate_session cleared it
    # and even if a stale copy of the flag is written back, the binding refuses it
    sess.meta = {**(sess.meta or {}), "pending_escalation": True, "escalation_context": armed_ctx}
    sess.status = SessionStatus.RESOLVED
    db.commit()
    with plain.patch(), retrieval_patch(), automation_patch():
        late = send(client, tid, "yes", session_id=sid)
    assert late.status_code == 200, late.text
    assert _tickets(db, tid) == 1
    assert "Not in the catalog" not in (late.json().get("escalation_reason") or "")


def test_the_guard_fallback_arms_strictly(client, db):
    """Item 3: the loose matcher used to be reachable from the code-written fallback."""
    plain = Plain("Delivery is ₦2,000. Would you like me to connect you with the team?")
    tid, first = _first_miss(client, db, plain, "how much is delivery to lekki?")
    assert "I don't have that listed" in first["message"]["content"]
    ctx = (_session(db, tid).meta or {}).get("escalation_context") or {}
    assert ctx.get("strict_consent") is True and ctx.get("assistant_message_id")
    with plain.patch(), retrieval_patch(), automation_patch():
        second = send(client, tid, "ok thanks", session_id=first["session_id"])
    assert second.json()["should_escalate"] is False and _tickets(db, tid) == 0


@pytest.mark.parametrize(
    "reply",
    [
        "Plumbing isn't listed. Can I ask what you need it for, so our team can suggest something?",
        "Plumbing isn't listed. May I ask your name so our team can reach you?",
        "Plumbing isn't listed. Would you like me to put you on our team's mailing list?",
        "Plumbing isn't listed. Would you like me to connect you with the team? Or would you like "
        "to see our Samsung phones?",
    ],
)
def test_questions_that_are_not_a_handover_offer_do_not_arm(reply):
    assert not should_arm("do you do plumbing", reply), reply


@pytest.mark.parametrize(
    "reply",
    [
        "Plumbing isn't listed. Would you like me to put you through to the team?",
        "Plumbing isn't listed. Shall I pass you to our staff?",
        "Plumbing isn't listed. Do you want me to hand you over to a colleague?",
        "Plumbing isn't listed. Should I transfer you to someone from the team?",
    ],
)
def test_the_narrow_handover_verbs_still_arm(reply):
    assert should_arm("do you do plumbing", reply), reply


@pytest.mark.parametrize(
    "message",
    [
        "I want a refund",
        "I need help with my order",
        "I want to cancel my order",
        "I want to talk to a manager",
    ],
)
def test_a_support_ask_is_not_a_catalog_miss(message):
    assert not should_arm(message, MISS)


def test_the_arming_keeps_contact_details_saved_earlier_in_the_turn(client, db):
    """Item 5: the Step 9 write used the snapshot read at the start of the request."""
    plain = Plain(MISS)
    tid = _shop(db)
    with plain.patch(), retrieval_patch(), automation_patch():
        r = send(client, tid, "do you do plumbing")
    sid = r.json()["session_id"]
    sess = _session(db, tid)
    assert (sess.meta or {}).get("escalation_context", {}).get("strict_consent")
    sess.meta = {**(sess.meta or {}), "contact_name": "Ada Placeholder"}
    db.commit()
    with plain.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "yes I would really love some help", session_id=sid)
    meta = _session(db, tid).meta or {}
    assert meta.get("contact_name") == "Ada Placeholder" and meta.get("pending_escalation")


def test_a_tenant_that_requires_a_name_gets_the_contact_capture_prompt_on_yes(client, db):
    """The shape the FE sees when the tenant requires name/email before a handover."""
    from app.db.models.tenant import TenantAIConfig

    plain = Plain(MISS)
    tid = _shop(db)
    cfg = db.execute(select(TenantAIConfig).where(TenantAIConfig.tenant_id == tid)).scalar_one()
    cfg.require_name_before_escalation = True
    db.commit()
    with plain.patch(), retrieval_patch(), automation_patch():
        first = send(client, tid, "do you do plumbing").json()
        second = send(client, tid, "yes please", session_id=first["session_id"])
    body = second.json()
    assert body["should_escalate"] is False and not body.get("ticket_id")
    assert body["message"]["meta"]["contact_capture_required"] is True
    assert "name" in body["message"]["meta"]["contact_capture_fields"]
    assert _tickets(db, tid) == 0
    _capture("contact-capture", {"first": first, "second": body})


def _capture(name: str, payload: dict) -> None:
    """Writes the live response when CAPTURE_DIR is set (how the FE guide's bodies were taken)."""
    import json
    import os

    out = os.environ.get("CAPTURE_DIR")
    if out:
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, f"offerings-handover-{name}.json"), "w") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2, default=str)
