"""Owner's real-phone test on WhatsApp (staging, develop 7cfe999): a photo with "Do you have this?"
was told "not listed" for an item the catalog has; the text said it could not show a photo the system
then sent; a description-only word match pulled in an unrelated item; "connect you with the team?"
tails on ordinary answers."""

import pytest

from app.offerings.grounding import ground
from app.offerings.rules import OFFERINGS_RULES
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


def test_a_text_turn_with_no_match_also_shows_the_menu_when_it_fits(db):
    """The stub claims "if a listed item below is clearly what they meant"; it must be below."""
    g = _ground(db, _catalog(db, 20), "do you have beltz")
    assert g.mode == "none" and "Leather belt" in g.block
    assert "say plainly that it is not in our catalog" in g.block  # everything is visible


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


# -- 3. a description-only word is not a match when a name or keyword matched ----------------------


def test_a_description_only_hit_is_dropped_when_names_matched(db):
    tid = make_tenant(db)
    add_offering(db, tid, 1, "Canvas sneaker black", price=12000)
    add_offering(db, tid, 2, "Canvas sneaker white", price=13500)
    add_offering(
        db, tid, 3, "Leather tote bag", price=45000, description="Roomy tote in black leather"
    )
    g = _ground(db, tid, "Let me see both white and black")
    assert sorted(g.matched_seqs) == [1, 2]


def test_a_description_only_query_still_matches(db):
    tid = make_tenant(db)
    add_offering(db, tid, 1, "Rain jacket", price=9000, description="Fully waterproof shell")
    add_offering(db, tid, 2, "Leather belt", price=9000)
    g = _ground(db, tid, "do you have anything waterproof")
    assert g.matched_seqs == [1]


# -- 5. the rules say not to tail ordinary answers with a team offer --------------------------------


def test_the_rules_tell_the_model_not_to_tail_an_ordinary_answer_with_a_team_offer():
    assert "Do not end an ordinary answer" in OFFERINGS_RULES
    assert "offer the team only" in OFFERINGS_RULES
    assert "If something is not listed here" in OFFERINGS_RULES  # the not-listed rule is kept


@pytest.mark.parametrize("n", [5])
def test_the_rules_are_in_every_catalog_block(db, n):
    assert "Do not end an ordinary answer" in _ground(db, _catalog(db, n), "hello there").block
