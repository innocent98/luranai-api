"""T2: the block reaches the model on every channel, and a catalog hit counts as grounded."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.offerings import grounding
from app.services.conversation_service import message_channel
from tests.offerings_ai.helpers import (
    add_offering,
    automation_patch,
    make_tenant,
    retrieval_patch,
    send,
)

_SALES_REPLY = json.dumps(
    {
        "reply": "The black sneaker is [[price:#1]].",
        "intent": "PRICING_INQUIRY",
        "signals": {
            "asked_features": False,
            "requested_demo": False,
            "mentioned_competitor": False,
            "ready_to_buy": False,
            "offer_meeting": False,
            "offer_quote": False,
            "catalog_refs": ["#1"],
            "cart": [],
            "offered_price": None,
        },
        "captured": {
            "name": None,
            "email": None,
            "company": None,
            "team_size": None,
            "industry": None,
            "plan_interest": None,
        },
    }
)


def _shop(db, **kw):
    tid = make_tenant(db, **kw)
    add_offering(db, tid, 1, "Canvas sneaker black", price=12000, category="Sneakers")
    add_offering(db, tid, 2, "Canvas sneaker white", price=13500, category="Sneakers")
    return tid


class Plain:
    """Records what the plain model call receives and answers with a fixed reply."""

    def __init__(self, reply="The black sneaker is [[price:#1]]."):
        self.prompts: list[str] = []
        self.reply = reply

    def patch(self):
        async def fake(
            _self, prompt, max_tokens=800, model_name=None, system_message=None, image_urls=None
        ):
            self.prompts.append(prompt.full_prompt)
            return self.reply, 120, False

        return patch("app.services.rag_service.RAGService.generate_ai_response", new=fake)


class Sales:
    def __init__(self):
        self.calls: list[dict] = []

    def patch(self):
        async def fake(_self, prompt, config, **kwargs):
            self.calls.append({"prompt": prompt.full_prompt, **kwargs})
            return (
                "The black sneaker is [[price:#1]].",
                {
                    "intent": "PRICING_INQUIRY",
                    "captured": {},
                    "signals": json.loads(_SALES_REPLY)["signals"],
                },
                150,
                False,
            )

        return patch("app.services.rag_service.RAGService.generate_sales_response", new=fake)


def test_block_is_appended_to_the_plain_prompt(client, db):
    tid = _shop(db)
    plain = Plain()
    with plain.patch(), retrieval_patch(), automation_patch():
        r = send(client, tid, "how much is the black sneaker?")
    assert r.status_code == 200, r.text
    prompt = plain.prompts[0]
    assert '<offering ref="#1">' in prompt and "[[price:#1]]" in prompt
    assert "₦12,000" not in prompt  # the model is never shown an amount to copy
    assert prompt.index("Runtime policy decision") < prompt.index("## Offerings catalog")


def test_catalog_hit_counts_as_retrieval(client, db):
    tid = _shop(db)
    plain = Plain()
    with plain.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "how much is the black sneaker?")
    assert "Required action: answer" in plain.prompts[0]
    assert "Reason: normal_generation" in plain.prompts[0]


def test_browse_counts_as_retrieval(client, db):
    tid = _shop(db)
    plain = Plain()
    with plain.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "what do you have?")
    assert "Required action: answer" in plain.prompts[0]


def test_no_match_keeps_the_clarify_policy_and_says_not_listed(client, db):
    tid = _shop(db)
    plain = Plain()
    with plain.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "do you sell helicopters")
    assert "Required action: clarify" in plain.prompts[0]
    assert "No listed item matches" in plain.prompts[0]


def test_the_no_match_stub_says_not_in_the_catalog_offers_the_team_and_overrides_clarify(
    client, db
):
    """Real model (staging): it asked "are you asking whether we offer plumbing?" and never offered
    the team, because the policy line above the catalog block said "Required action: clarify".
    The stub now says it overrides that for this case, and that a KB answer wins."""
    tid = _shop(db)
    plain = Plain()
    with plain.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "do you do plumbing")
    prompt = plain.prompts[0]
    assert "Required action: clarify" in prompt  # the policy line is still there...
    stub = prompt[prompt.index("No listed item matches") :]
    assert "knowledge base above does not answer it" in stub  # a KB answer wins
    assert (
        "say plainly that it is not in our catalog and offer to connect them with the team" in stub
    )
    assert "do not ask a clarifying question, whatever the required action above says" in stub
    assert "do not ask whether we offer it" in stub
    assert "a service" in stub


def test_a_yes_after_a_not_listed_reply_reaches_the_consent_flow(client, db):
    """Under the clarify policy nothing armed the consent flow, so the "yes" to "Would you like me
    to connect you with the team?" was a dead end. A not-listed reply that offers the team now arms
    it (OFFER_ESCALATION) and the next "yes" is handled as consent."""
    from sqlalchemy import select

    from app.db.models.conversation import ConversationSession

    tid = _shop(db)
    reply = "Plumbing isn't in our catalog. Would you like me to connect you with the team?"
    plain = Plain(reply)
    with plain.patch(), retrieval_patch(), automation_patch():
        first = send(client, tid, "do you do plumbing")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["message"]["content"] == reply
    assert body["message"]["meta"]["escalation_action"] == "offer_escalation"
    sess = db.execute(
        select(ConversationSession).where(ConversationSession.tenant_id == tid)
    ).scalar_one()
    db.refresh(sess)
    assert (sess.meta or {}).get("pending_escalation") is True
    with plain.patch(), retrieval_patch(), automation_patch():
        second = send(client, tid, "yes please", session_id=body["session_id"])
    assert second.status_code == 200, second.text
    out = second.json()
    assert out["should_escalate"] is True and out["ticket_id"]  # the handover started
    assert len(plain.prompts) == 1  # the "yes" never reached the model: it was consent


def test_a_catalog_miss_that_asks_a_clarifying_question_does_not_arm_the_consent_flow(client, db):
    """Only a reply that actually offers the team arms it."""
    from sqlalchemy import select

    from app.db.models.conversation import ConversationSession

    tid = _shop(db)
    plain = Plain("Are you asking whether we offer plumbing?")
    with plain.patch(), retrieval_patch(), automation_patch():
        first = send(client, tid, "do you do plumbing")
    assert first.json()["message"]["meta"]["escalation_action"] == "no_escalation"
    sess = db.execute(
        select(ConversationSession).where(ConversationSession.tenant_id == tid)
    ).scalar_one()
    db.refresh(sess)
    assert not (sess.meta or {}).get("pending_escalation")


def test_offers_the_team_needs_a_question_with_an_offer_verb():
    from app.offerings.turn import offers_the_team

    assert offers_the_team(
        "X isn't in our catalog. Would you like me to connect you with the team?"
    )
    assert offers_the_team("Shall I pass your question to our staff?")
    assert offers_the_team("Do you want me to check with the team?")
    assert not offers_the_team("The team is closed today.")
    assert not offers_the_team("Is there something else you need?")
    assert not offers_the_team("I'll connect you with the team.")  # a statement, not a question


def test_a_tenant_with_a_catalog_and_a_match_does_not_get_the_stub(client, db):
    tid = _shop(db)
    plain = Plain()
    with plain.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "how much is the black sneaker")
    assert "not in our catalog" not in plain.prompts[0]


def test_sales_mode_gets_the_catalog_addendum(client, db):
    tid = _shop(db, sales_enabled=True)
    sales = Sales()
    with sales.patch(), retrieval_patch(), automation_patch():
        r = send(client, tid, "how much is the black sneaker?")
    assert r.status_code == 200, r.text
    call = sales.calls[0]
    assert '<offering ref="#1">' in call["prompt"]
    assert "signals.cart" in call["catalog_addendum"]


def test_sales_tenant_without_items_gets_no_extra_kwarg(client, db):
    tid = make_tenant(db, sales_enabled=True)
    sales = Sales()
    with sales.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "how much is the black sneaker?")
    assert "catalog_addendum" not in sales.calls[0]


def test_whatsapp_channel_adds_plain_text_formatting(client, db):
    tid = _shop(db)
    plain = Plain()
    marker = message_channel.set("whatsapp")
    try:
        with plain.patch(), retrieval_patch(), automation_patch():
            send(client, tid, "how much is the black sneaker?")
    finally:
        message_channel.reset(marker)
    assert "WhatsApp" in plain.prompts[0] and "no markdown" in plain.prompts[0].lower()

    web = Plain()
    with web.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "how much is the black sneaker?", user="v2")
    assert "WhatsApp" not in web.prompts[0]


def test_followup_uses_the_previous_customer_message(client, db):
    tid = _shop(db)
    for i in range(3, 20):
        add_offering(db, tid, i, f"Filler thing {i}", price=900 + i)
    plain = Plain()
    with plain.patch(), retrieval_patch(), automation_patch():
        r1 = send(client, tid, "I am looking for the black sneaker")
        sid = r1.json()["session_id"]
        send(client, tid, "how much?", session_id=sid)
    assert '<offering ref="#1">' in plain.prompts[1]


def test_block_tokens_are_counted_in_the_prompt_breakdown(client, db):
    tid = _shop(db)
    plain = Plain()
    with plain.patch(), retrieval_patch(), automation_patch():
        r = send(client, tid, "how much is the black sneaker?")
    meta = r.json()["message"]["meta"]
    from app.utils.token_counter import count_tokens

    block = plain.prompts[0].split("## Offerings catalog", 1)[1]
    assert meta["token_breakdown"]["prompt_tokens"] >= count_tokens(block) - 20


def test_lookup_failure_still_answers_with_the_fail_closed_block(client, db):
    tid = _shop(db, sales_enabled=True)
    sales = Sales()
    with (
        patch.object(grounding, "_search", side_effect=RuntimeError("boom")),
        sales.patch(),
        retrieval_patch(),
        automation_patch(),
    ):
        r = send(client, tid, "how much is the black sneaker?")
    assert r.status_code == 200, r.text
    assert "unavailable" in sales.calls[0]["prompt"]
    assert "<offering ref=" not in sales.calls[0]["prompt"]
    assert "catalog_addendum" not in sales.calls[0]


@pytest.mark.parametrize("sales", [False, True])
def test_tenant_isolation_in_the_prompt(client, db, sales):
    mine = make_tenant(db, sales_enabled=sales)
    add_offering(db, mine, 1, "Red hat", price=2000)
    other = _shop(db, sales_enabled=sales)  # noqa: F841
    rec = Sales() if sales else Plain()
    with rec.patch(), retrieval_patch(), automation_patch():
        send(client, mine, "how much is the black sneaker?")
    text = rec.calls[0]["prompt"] if sales else rec.prompts[0]
    assert "Canvas" not in text and "12,000" not in text


def test_ns(db):
    assert SimpleNamespace  # keep import used
