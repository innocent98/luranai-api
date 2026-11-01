"""Owner's real-phone test on WhatsApp (staging, develop 7cfe999): a photo of a belt with "Do you have
this?" was told "not listed" for an item the catalog has (Leather Belt #10)."""

import pytest

from app.offerings.grounding import ground
from tests.offerings_ai.helpers import (
    add_offering,
    automation_patch,
    make_tenant,
    retrieval_patch,
    send,
)
from tests.offerings_ai.test_chat_grounding import Plain

ITEMS = [
    "Canvas sneaker black",
    "Canvas sneaker white",
    "Leather tote bag",
    "Phone repair",
    "Beach sandals",
    "Hair bonnet",
    "Silk scarf",
    "Face cream",
    "Zip bag",
    "Leather belt",
    "Gold watch",
    "Denim jacket",
    "Wool socks",
    "Straw hat",
    "Rain coat",
    "Yoga mat",
    "Water bottle",
    "Desk lamp",
    "Phone case",
    "Key holder",
]


def _catalog(db, n=20):
    tid = make_tenant(db)
    for seq, name in enumerate(ITEMS[:n], start=1):
        add_offering(db, tid, seq, name, price=1000 + seq)
    return tid


def _ground(db, tid, message, **kw):
    return ground(db, tid, message, previous_message=None, shown_seqs=[], channel=None, **kw)


# -- 1. a photo with no usable text must not be told "not in our catalog" ---------------------------


def test_a_photo_turn_on_a_20_item_catalog_shows_every_listed_item(db):
    tid = _catalog(db, 20)
    g = _ground(db, tid, "Do you have this?", image_turn=True)
    assert g.mode == "none"
    for name in ("Leather belt", "Hair bonnet", "Key holder"):
        assert name in g.block, name  # the model can map the photo onto a listed item


def test_with_every_item_visible_a_photo_turn_may_be_matched_or_declined_honestly(db):
    g = _ground(db, _catalog(db, 20), "Do you have this?", image_turn=True)
    assert "the customer sent a photo" in g.block.lower()
    assert "clearly what the photo shows" in g.block
    assert (
        "not in our catalog" not in g.block.split("Listed items:")[0].split("sent a photo")[1][:50]
    )
    # the unconditional "say plainly that it is not in our catalog" instruction is gone
    assert "say plainly that it is not in our catalog" not in g.block


def test_when_not_every_item_fits_a_photo_turn_never_asserts_not_listed(db):
    tid = _catalog(db, 20)
    for seq in range(21, 61):  # 60 items: past what a photo turn can list
        add_offering(db, tid, seq, f"Extra item {seq}", price=2000 + seq)
    g = _ground(db, tid, "Do you have this?", image_turn=True)
    assert "not every listed item is shown" in g.block
    assert "say plainly that it is not in our catalog" not in g.block
    assert "cannot confirm from a photo" in g.block.replace("can't", "cannot")


def test_a_text_turn_with_no_match_is_exactly_as_before_on_a_big_catalog(db):
    """Review of 8ba6378: listing ~23 names on every no-match TEXT turn made unrelated cards and
    photos appear and moved the guard's inputs. Only photo turns list the catalog."""
    g = _ground(db, _catalog(db, 20), "do you have beltz")
    assert g.mode == "none" and g.items == [] and "<offering ref=" not in g.block
    assert "say plainly that it is not in our catalog" in g.block


def test_a_text_turn_on_a_small_catalog_is_unchanged(db):
    tid = _catalog(db, 5)
    plain = _ground(db, tid, "do you have helicopters")
    assert "say plainly that it is not in our catalog" in plain.block
    assert "sent a photo" not in plain.block


def test_a_photo_turn_that_matches_by_text_keeps_its_detail(db):
    g = _ground(db, _catalog(db, 20), "how much is this leather belt", image_turn=True)
    assert g.mode == "detail" and 10 in g.matched_seqs


def _photo_turn(client, db, tid, plain, message="Do you have this?"):
    """A WhatsApp/web turn: an image attachment plus `message`; returns the chat response."""
    from uuid import uuid4

    from app.db.models.conversation import (
        AttachmentDirection,
        AttachmentModeration,
        AttachmentStatus,
        ConversationSession,
        MessageAttachment,
        SessionStatus,
    )

    ident = f"v-{uuid4().hex[:8]}"
    sess = ConversationSession(tenant_id=tid, user_identifier=ident, status=SessionStatus.ACTIVE)
    db.add(sess)
    db.commit()
    att = MessageAttachment(
        session_id=sess.id,
        tenant_id=tid,
        direction=AttachmentDirection.INBOUND,
        cloudinary_public_id="chat/x",
        url="https://c/x.jpg",
        content_type="image/png",
        width=4,
        height=3,
        bytes=10,
        moderation_status=AttachmentModeration.PASSED,
        status=AttachmentStatus.UPLOADED,
    )
    db.add(att)
    db.commit()
    with plain.patch(), retrieval_patch(), automation_patch():
        return client.post(
            "/api/v1/chat/message",
            json={
                "session_id": str(sess.id),
                "user_identifier": ident,
                "message": message,
                "attachment_ids": [str(att.id)],
            },
        )


def test_the_chat_endpoint_marks_a_turn_with_an_image(client, db):
    """End to end: image + "Do you have this?" reaches the model with the photo instructions."""
    tid = _catalog(db, 20)
    plain = Plain("It looks like our Leather belt. Would you like the price?")
    r = _photo_turn(client, db, tid, plain)
    assert r.status_code == 200, r.text
    prompt = plain.prompts[0]
    assert "the customer sent a photo" in prompt.lower() and "Leather belt" in prompt
    # and a plain text turn does not get the photo wording
    with plain.patch(), retrieval_patch(), automation_patch():
        send(client, tid, "do you have helicopters")
    assert "sent a photo" not in plain.prompts[-1].lower()


def test_a_photo_reply_naming_a_menu_item_gets_its_live_price_and_card(client, db):
    """The compact photo menu has no price tokens, but the ref is enough: the model writes the token,
    the guard accepts it, code fills in the live price and the card carries the item."""
    tid = _catalog(db, 20)
    plain = Plain("That looks like our Leather belt, [[price:#10]]. Want one?")
    body = _photo_turn(client, db, tid, plain).json()
    assert "1,010" in body["message"]["content"] or "1010" in body["message"]["content"]
    assert "[[" not in body["message"]["content"]
    assert [c["ref"] for c in body["message"]["meta"]["offerings"]["items"]] == ["#10"]
    assert body["message"]["meta"]["offerings"]["guard"]["fell_back"] is False
    assert (
        body["message"]["meta"]["offerings"]["mode"] == "detail"
    )  # cards only under detail / browse


def test_a_photo_turn_does_not_record_a_not_found_term(client, db):
    from sqlalchemy import select

    from app.db.models.offering import OfferingMiss

    tid = _catalog(db, 20)
    _photo_turn(client, db, tid, Plain("I can't confirm from a photo. What is it called?"))
    assert db.execute(select(OfferingMiss).where(OfferingMiss.tenant_id == tid)).first() is None
    with Plain("Not listed.").patch(), retrieval_patch(), automation_patch():
        send(client, tid, "do you sell helicopters")
    assert db.execute(select(OfferingMiss).where(OfferingMiss.tenant_id == tid)).first() is not None


# -- 2. the model must not say it cannot show a photo the system attaches ----------------------------


def test_an_item_with_a_photo_tells_the_model_the_system_attaches_it(db):
    from tests.offerings.helpers import add_photos
    from types import SimpleNamespace

    tid = _catalog(db, 5)
    from sqlalchemy import select

    from app.db.models.offering import Offering

    row = db.execute(
        select(Offering).where(Offering.tenant_id == tid, Offering.seq == 3)
    ).scalar_one()
    add_photos(db, SimpleNamespace(id=tid), row, 1)
    g = _ground(db, tid, "can i see the leather tote bag")
    assert "photos: 1" in g.block
    assert "attaches" in g.block and "Never say you cannot show" in g.block


def test_no_photo_note_when_no_listed_item_has_a_photo(db):
    g = _ground(db, _catalog(db, 5), "can i see the leather tote bag")
    assert "attaches" not in g.block


def test_no_photo_note_on_voice_which_cannot_send_photos(db):
    from types import SimpleNamespace

    from sqlalchemy import select

    from app.db.models.offering import Offering
    from tests.offerings.helpers import add_photos

    tid = _catalog(db, 5)
    row = db.execute(
        select(Offering).where(Offering.tenant_id == tid, Offering.seq == 3)
    ).scalar_one()
    add_photos(db, SimpleNamespace(id=tid), row, 1)
    g = ground(
        db,
        tid,
        "can i see the leather tote bag",
        previous_message=None,
        shown_seqs=[],
        channel="voice",
    )
    assert "attaches" not in g.block


# -- review of 8ba6378 -------------------------------------------------------------------------------

FOOD = ["Hat", "Rice", "Tea", "Bread", "Eggs", "Milk", "Jam", "Salt", "Sugar", "Honey", "Butter",
        "Cheese", "Yam", "Beans", "Garri", "Oil", "Flour", "Maize", "Pepper", "Onion"]  # fmt: skip


def _food(db):
    tid = make_tenant(db)
    for seq, name in enumerate(FOOD, start=1):
        add_offering(db, tid, seq, name, price=500 + seq)
    return tid


def test_a_name_inside_another_word_is_not_a_mention():
    from app.offerings.facts import OfferingFacts  # noqa: F401
    from app.offerings.writer import _mentions
    from tests.offerings_ai.test_keywords_visible import _facts

    from dataclasses import replace

    hat = replace(_facts(""), seq=1, name="Hat")
    tea = replace(_facts(""), seq=3, name="Tea")
    reply = "What else can I help with? Prices vary; I can connect you with the team."
    assert _mentions(hat, reply) is None and _mentions(tea, reply) is None
    assert _mentions(hat, "The Hat is in stock.") is not None
    assert _mentions(tea, "Tea, black tea and Tea-bags.") == 0
    assert _mentions(tea, "See #3 for it") is not None


def test_an_ordinary_no_match_reply_gets_no_cards_and_mode_none(client, db):
    tid = _food(db)
    reply = "What else can I help with? Prices vary; shall I connect you with the team?"
    with Plain(reply).patch(), retrieval_patch(), automation_patch():
        r = send(client, tid, "what are your opening hours on sunday")
    meta = r.json()["message"]["meta"]["offerings"]
    assert meta["mode"] == "none" and meta["items"] == []


def test_a_photo_reply_that_names_no_item_gets_no_cards(client, db):
    tid = _food(db)
    reply = "What a nice photo! Prices vary; I can't confirm it from a photo. The team can help."
    meta = _photo_turn(client, db, tid, Plain(reply)).json()["message"]["meta"]["offerings"]
    assert meta["mode"] == "none" and meta["items"] == []


def test_a_photo_reply_that_names_a_listed_item_as_a_whole_word_gets_its_card(client, db):
    tid = _food(db)
    meta = _photo_turn(client, db, tid, Plain("That looks like our Rice [[price:#2]].")).json()
    offerings = meta["message"]["meta"]["offerings"]
    assert [c["ref"] for c in offerings["items"]] == ["#2"] and offerings["mode"] == "detail"


def test_a_signal_naming_an_item_the_reply_does_not_present_makes_no_card():
    from tests.offerings_ai.test_keywords_visible import _facts
    from dataclasses import replace

    from app.offerings.grounding import GroundingResult
    from app.offerings.writer import shown_items

    belt = replace(_facts(""), seq=10, name="Leather belt")
    g = GroundingResult(mode="none", block="", items=[belt], names_only_seqs=frozenset({10}))
    signals = {"catalog_refs": ["#10"]}
    assert shown_items(g, "I can't confirm from a photo.", sales_signals=signals) == []
    assert shown_items(g, "That looks like our Leather belt.", sales_signals=signals) == [belt]


# photo turns: the honest fallback, never "I don't have that listed" ---------------------------------


def test_the_code_fallback_on_a_photo_turn_never_says_not_listed(db):
    from app.offerings.fallback import fallback_reply

    g = _ground(db, _catalog(db, 20), "Do you have this?", image_turn=True)
    assert g.image_turn is True
    text = fallback_reply(g)
    assert "I don't have that listed" not in text
    assert "can't confirm from a photo" in text and "connect you with the team" in text
    assert "I don't have that listed" in fallback_reply(
        _ground(db, _catalog(db, 20), "helicopters")
    )


def test_a_photo_reply_the_guard_rejects_twice_gets_the_honest_fallback(client, db):
    """ "Yes, we have it: [[price:#10]]" names no item, so the guard rejects it twice; the customer
    must not be told "I don't have that listed" for an item the catalog has (the owner's bug)."""
    tid = _catalog(db, 20)
    body = _photo_turn(client, db, tid, Plain("Yes, we have it: [[price:#10]]")).json()
    text = body["message"]["content"]
    assert body["message"]["meta"]["offerings"]["guard"]["fell_back"] is True
    assert "I don't have that listed" not in text and "can't confirm from a photo" in text


# guard inputs on a photo turn are the base ones -----------------------------------------------------


@pytest.mark.parametrize(
    "customer, reply",
    [
        ("is it 5000?", "Okay, 5,000 it is."),
        ("I will pay 800", "Deal, 800 works."),
        ("how much is it", "It is 1,010."),
        ("do you have this?", "Yes, we have it in stock."),
    ],
)
def test_the_names_listed_on_a_photo_turn_do_not_move_the_guards_price_inputs(db, customer, reply):
    from app.offerings.guard import check_reply

    g = _ground(db, _catalog(db, 20), "Do you have this?", image_turn=True)
    assert g.names_only_seqs and g.items
    bare = ground(
        db,
        _catalog(db, 20),
        "Do you have this?",
        previous_message=None,
        shown_seqs=[],
        channel=None,
    )
    assert bare.items == []  # the same turn without the photo flag: what the guard used to see
    with_names = check_reply(reply, g, customer_texts=[customer])
    without = check_reply(reply, bare, customer_texts=[customer])
    assert [v.reason for v in with_names.violations] == [v.reason for v in without.violations]


def test_a_cart_cannot_be_built_from_names_only_items(db):
    from app.offerings.cart import resolve_cart

    tid = _catalog(db, 20)
    g = _ground(db, tid, "Do you have this?", image_turn=True)
    signals = {"catalog_refs": ["#10"], "cart": [{"ref": "#10", "qty": 1}], "offered_price": None}
    res = resolve_cart(db, tid, signals, g)
    assert not res.has_content and res.lines == []  # the model's say-so cannot cart a listed name
    # the same signals on a turn where the item was matched by text do build the cart
    matched = _ground(db, tid, "how much is the leather belt")
    assert resolve_cart(db, tid, signals, matched).lines


# an anaphoric caption does not pull earlier items into the photo turn ------------------------------


def test_a_photo_with_an_anaphoric_caption_does_not_pull_in_earlier_items(db):
    tid = _catalog(db, 20)
    g = ground(
        db,
        tid,
        "Do you have this?",
        previous_message=None,
        shown_seqs=[6],
        channel=None,
        image_turn=True,
    )
    assert g.matched_seqs == [] and "Items in full" not in g.block
    plain = ground(db, tid, "how much is it", previous_message=None, shown_seqs=[6], channel=None)
    assert plain.matched_seqs == [6]  # a text follow-up still resolves "it" to the shown item


# a tenant with no catalog: a photo turn is exactly what it was ---------------------------------------


def test_a_tenant_without_a_catalog_is_untouched_by_a_photo_turn(client, db):
    from sqlalchemy import select

    from app.db.models.offering import OfferingMiss

    tid = make_tenant(db)  # nothing listed
    plain = Plain("Nice picture! Anything else?")
    body = _photo_turn(client, db, tid, plain).json()
    assert body["message"]["content"] == "Nice picture! Anything else?"
    assert "offerings" not in body["message"]["meta"]
    prompt = plain.prompts[0]
    assert "Offerings catalog" not in prompt and "sent a photo" not in prompt.lower()
    assert db.execute(select(OfferingMiss).where(OfferingMiss.tenant_id == tid)).first() is None
