"""The `#N` handle is cleaned from what is STORED, so a later turn must not need it.

The reply that listed the items is saved without their handles (customer_text.py). "The second
one" / "add it" on the next turn still has to land on the right item and the cart must record it:
the memory of what was shown is `session.meta["offerings_shown"]` (handles written by code from the
cards), never a handle read back out of stored assistant text.
"""

import re
from uuid import UUID

import pytest
from sqlalchemy import select

from app.db.models.conversation import ConversationSession, Message, MessageRole
from app.db.models.offering import LeadOfferingInterest
from tests.offerings_ai.test_cart_flow import Model, _cart, _lead, _meta, _run, _shop

LISTING = (
    "Here is what we have:\n"
    "#1 Canvas sneaker black - [[price:#1]]\n"
    "#2 Canvas sneaker white - [[price:#2]]"
)
LISTING_CLEAN = (
    "Here is what we have:\n" "Canvas sneaker black - ₦12,000\n" "Canvas sneaker white - ₦13,500"
)
_HANDLE = re.compile(r"#\d")


class SpyModel(Model):
    """The scripted sales model that also keeps every prompt it was shown."""

    def __init__(self, *steps):
        super().__init__(*steps)
        self.prompts: list[str] = []

    def patch(self):
        from unittest.mock import patch

        fake = super().patch().new

        async def spy(_self, prompt, config, **kwargs):
            text = getattr(prompt, "full_prompt", prompt)
            self.prompts.append(text)
            step = list(self.steps[0])
            if callable(step[1]):  # a model that works the cart out from what it is shown
                step[1] = step[1](text)
                self.steps[0] = tuple(step)
            return await fake(_self, prompt, config, **kwargs)

        return patch("app.services.rag_service.RAGService.generate_sales_response", new=spy)


def nth_named_in_history(n: int, qty: int = 1):
    """The cart of a model that reads the PROMPT: the n-th item named in the last assistant line of
    the history (names only, the handles are gone), looked up in the block for its handle."""

    def work_out(prompt: str):
        text = _history(prompt).split("ASSISTANT:")[-1]
        block = {
            name: ref
            for ref, name in re.findall(r'<offering ref="(#\d+)">([^|·<]+?)\s*(?:\||·)', prompt)
        }
        named = sorted((text.find(n), n) for n in block if n in text)
        assert len(named) > n, f"the history names {len(named)} items, wanted #{n + 1}: {text!r}"
        return [{"ref": block[named[n][1]], "qty": qty}]

    return work_out


def _history(prompt: str) -> str:
    m = re.search(r"Conversation history:\n(.*?)\n\nUser message:", prompt, re.S)
    assert m, "the prompt carries no history section"
    return m.group(1)


def _interests(db, tid) -> dict[str, int]:
    lead = _lead(db, tid)
    rows = (
        db.execute(select(LeadOfferingInterest).where(LeadOfferingInterest.lead_id == lead.id))
        .scalars()
        .all()
    )
    return {r.ref: r.qty for r in rows}


def _stored_assistant_texts(db, sid) -> list[str]:
    rows = db.execute(
        select(Message.content).where(
            Message.session_id == sid, Message.role == MessageRole.ASSISTANT
        )
    ).all()
    return [r[0] for r in rows]


def test_the_second_one_resolves_when_the_stored_listing_has_no_handles(client, db):
    tid = _shop(db)
    spy = SpyModel(
        (LISTING, []),
        ("Noted: Canvas sneaker white. What name should I put down?", nth_named_in_history(1)),
    )
    r1 = _run(client, db, tid, spy, text="what sneakers do you have?")
    sid = UUID(r1.json()["session_id"])
    assert r1.json()["message"]["content"] == LISTING_CLEAN  # stored (and sent) without handles
    assert [i["ref"] for i in _meta(r1)["offerings"]["items"]] == ["#1", "#2"]  # cards keep them
    shown = db.execute(
        select(ConversationSession.meta).where(ConversationSession.id == sid)
    ).scalar_one()
    assert shown["offerings_shown"] == [1, 2]  # the memory is written from the cards, not the text

    r2 = _run(client, db, tid, spy, text="I'll take the second one", session_id=sid)
    assert r2.status_code == 200, r2.text
    prompt = spy.prompts[-1]
    assert not _HANDLE.search(_history(prompt)), "the history the model reads still has a handle"
    assert "Canvas sneaker white" in _history(prompt)
    assert '<offering ref="#2">' in prompt  # the block still hands the model the item to refer to
    assert _interests(db, tid) == {"#2": 1}  # the right item, recorded from the cart
    assert not any(_HANDLE.search(t) for t in _stored_assistant_texts(db, sid))


def test_a_third_turn_still_adds_to_the_same_cart(client, db):
    tid = _shop(db)
    spy = SpyModel(
        (LISTING, []),
        ("Noted: Canvas sneaker white. Anything else?", nth_named_in_history(1)),
        ("Noted: both sneakers. What name should I put down?", _cart((2, 1), (1, 1))),
    )
    r1 = _run(client, db, tid, spy, text="what sneakers do you have?")
    sid = UUID(r1.json()["session_id"])
    _run(client, db, tid, spy, text="I'll take the second one", session_id=sid)
    r3 = _run(client, db, tid, spy, text="and the first one too", session_id=sid)
    assert r3.status_code == 200, r3.text
    assert not _HANDLE.search(_history(spy.prompts[-1]))
    assert _interests(db, tid) == {"#1": 1, "#2": 1}
    assert not any(_HANDLE.search(t) for t in _stored_assistant_texts(db, sid))


def test_add_it_resolves_the_one_item_that_was_just_shown(client, db):
    tid = _shop(db)
    spy = SpyModel(
        ("#1 Canvas sneaker black - [[price:#1]] - in stock", []),
        ("Noted: Canvas sneaker black. What name should I put down?", nth_named_in_history(0)),
    )
    r1 = _run(client, db, tid, spy, text="how much is the black sneaker?")
    sid = UUID(r1.json()["session_id"])
    assert r1.json()["message"]["content"] == "Canvas sneaker black - ₦12,000 - in stock"
    r2 = _run(client, db, tid, spy, text="add it", session_id=sid)
    assert r2.status_code == 200, r2.text
    assert not _HANDLE.search(_history(spy.prompts[-1]))
    assert '<offering ref="#1">' in spy.prompts[-1]
    assert _interests(db, tid) == {"#1": 1}


@pytest.mark.parametrize("text", ["I'll take the second one", "add it"])
def test_a_reply_that_names_a_handle_the_customer_never_saw_is_cleaned_not_resolved(
    client, db, text
):
    """The model repeating a handle in prose is cleaned to the name; nothing reads it back."""
    tid = _shop(db)
    spy = SpyModel(
        ("The Leather bag (#3) is [[price:#3]].", []),
        ("Okay.", []),
    )
    r1 = _run(client, db, tid, spy, text="how much is the leather bag?")
    assert r1.json()["message"]["content"] == "The Leather bag is ₦45,000."
    sid = UUID(r1.json()["session_id"])
    _run(client, db, tid, spy, text=text, session_id=sid)
    assert not _HANDLE.search(_history(spy.prompts[-1]))
