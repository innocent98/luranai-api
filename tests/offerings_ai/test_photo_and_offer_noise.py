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
    assert "only if the photo clearly shows it" in g.block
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
    assert "never say it is not listed" in g.block  # the partial list: no "not listed" from a photo
    assert "cannot confirm it is the same one" in g.block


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


def test_a_names_only_item_is_never_a_mention_by_bare_name():
    """On a photo turn an item listed only for the model is presented by `#ref` alone ("Hat" in
    "What", "Tea" in "team", "rice" in "Is it rice?" are ordinary words). Ordinary items keep the
    base matching (plurals and inflections still make cards)."""
    from dataclasses import replace

    from app.offerings.writer import _mentions
    from tests.offerings_ai.test_keywords_visible import _facts

    hat = replace(_facts(""), seq=1, name="Hat")
    reply = "What else can I help with? Prices vary; I can connect you with the team."
    assert _mentions(hat, reply, names_only=True) is None
    assert _mentions(hat, "The Hat is in stock.", names_only=True) is None
    assert _mentions(hat, "See #1 for it", names_only=True) is None  # a bare ref is prose
    assert _mentions(hat, "Hat #1 is in stock", names_only=True) is not None
    assert _mentions(hat, "The Hat is in stock.") is not None  # an ordinary item: base behaviour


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
    assert shown_items(g, "That looks like our Leather belt.", sales_signals=signals) == []
    assert shown_items(g, "That looks like #10 Leather belt.", sales_signals=signals) == [belt]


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


# -- second Opus pass on caa21c1 ----------------------------------------------------------------------


def test_the_photo_note_replaces_rule_1s_not_listed_sentence_only_on_a_photo_turn(db):
    """Rule 1 says "If something is not listed here, say 'I don't have that listed'" and claims to
    override anything else; on a photo turn the note must say it replaces that sentence. The rules
    text itself is unchanged, so a non-photo turn is byte-identical."""
    from app.offerings.rules import OFFERINGS_RULES

    tid = _catalog(db, 20)
    photo = _ground(db, tid, "Do you have this?", image_turn=True).block
    assert OFFERINGS_RULES in photo  # the rules are not edited
    assert "replaces rule 1's sentence" in photo and "I don't have that listed" in photo
    text = _ground(db, tid, "do you have helicopters").block
    assert OFFERINGS_RULES in text and "replaces rule 1" not in text and "sent a photo" not in text
    small = _ground(db, _catalog(db, 5), "do you have helicopters").block
    assert "replaces rule 1" not in small


@pytest.mark.parametrize(
    "reply",
    [
        "Is it rice, beans or something else?",
        "Is it a bag or a belt?",
        "Is it water or juice? What kind of fish is it?",
        "What a nice photo! Prices vary; I can't confirm it from a photo.",
    ],
)
def test_a_photo_reply_that_asks_what_it_is_gets_no_cards_even_if_a_word_matches_a_name(
    client, db, reply
):
    """The photo note tells the model to ask what kind it is; the words of that question must not
    turn names-only items into cards (and WhatsApp photos)."""
    tid = make_tenant(db)
    for seq, name in enumerate(
        ["Rice", "Beans", "Bag", "Belt", "Water", "Juice", "Fish", "Yam", "Oil", "Salt", "Tea",
         "Hat", "Jam", "Milk", "Eggs", "Bread", "Corn", "Pepper", "Onion", "Soap"],
        start=1,
    ):  # fmt: skip
        add_offering(db, tid, seq, name, price=500 + seq)
    meta = _photo_turn(client, db, tid, Plain(reply)).json()["message"]["meta"]["offerings"]
    assert meta["mode"] == "none" and meta["items"] == []


def test_a_names_only_item_gets_a_card_by_its_token_or_its_ref_only():
    from dataclasses import replace

    from app.offerings.grounding import GroundingResult
    from app.offerings.writer import shown_items
    from tests.offerings_ai.test_keywords_visible import _facts

    rice = replace(_facts(""), seq=2, name="Rice")
    g = GroundingResult(mode="none", block="", items=[rice], names_only_seqs=frozenset({2}))
    assert shown_items(g, "Is it rice or beans?", sales_signals=None) == []
    assert shown_items(g, "Our Rice is [[price:#2]].", sales_signals=None, token_seqs=[2]) == [rice]
    assert shown_items(g, "That looks like #2 to me.", sales_signals=None) == []
    assert shown_items(g, "That looks like Rice #2 to me.", sales_signals=None) == [rice]
    assert shown_items(g, "Is it rice?", sales_signals={"catalog_refs": ["#2"]}) == []


# -- non-photo cards are exactly the base's --------------------------------------------------------------


def test_plural_and_inflected_mentions_still_make_cards_on_ordinary_turns(db):
    from dataclasses import replace

    from app.offerings.grounding import GroundingResult
    from app.offerings.writer import shown_items
    from tests.offerings_ai.test_keywords_visible import _facts

    pie = replace(_facts(""), seq=1, name="meat pie")
    g = GroundingResult(mode="detail", block="", items=[pie], matched_seqs=[1])
    assert shown_items(g, "Yes, we have meat pies in stock today.", sales_signals=None) == [pie]
    names = ["meat pie", "sausage roll", "doughnut", "t-shirt", "hat"]
    items = [replace(_facts(""), seq=n, name=nm) for n, nm in enumerate(names, 1)]
    browse = GroundingResult(mode="browse", block="", items=items)
    reply = "We sell meat pies, sausage rolls, doughnuts, t-shirts and hats."
    assert len(shown_items(browse, reply, sales_signals=None)) == 5


def test_non_photo_meta_mode_stays_none_even_when_a_card_exists(client, db):
    """<= 12 items: the menu is listed and may be mentioned; the meta mode flip to detail is for
    photo turns only."""
    tid = _catalog(db, 8)
    with (
        Plain("We only have Hat... no, but our Phone repair is [[price:#4]].").patch(),
        retrieval_patch(),
        automation_patch(),
    ):
        r = send(client, tid, "do you have helicopters")
    meta = r.json()["message"]["meta"]["offerings"]
    assert meta["mode"] == "none"


def _base_mentions(name, seq, reply):
    """The mention rule of base 7cfe999, copied: `#ref` or the name as a plain substring."""
    import re

    lowered = reply.lower()
    spots = [m.start() for m in [re.search(rf"#\s?{seq}\b", reply)] if m]
    if name and (at := lowered.find(name.lower())) >= 0:
        spots.append(at)
    return min(spots) if spots else None


@pytest.mark.parametrize(
    "reply",
    [
        "Yes, we have meat pies in stock today.",
        "We sell meat pies, sausage rolls, doughnuts, t-shirts and hats.",
        "What a hat! The Hat is #5.",
        "Nothing like that.",
        "#2 sausage roll and #1 meat pie",
    ],
)
def test_cards_on_ordinary_turns_are_exactly_the_bases(reply):
    from dataclasses import replace

    from app.offerings.grounding import GroundingResult
    from app.offerings.writer import _mentions
    from tests.offerings_ai.test_keywords_visible import _facts

    names = ["meat pie", "sausage roll", "doughnut", "t-shirt", "hat"]
    items = [replace(_facts(""), seq=n, name=nm) for n, nm in enumerate(names, 1)]
    g = GroundingResult(mode="browse", block="", items=items)
    for item in items:
        assert _mentions(item, reply) == _base_mentions(item.name, item.seq, reply)
    from app.offerings.signals import MAX_REFS
    from app.offerings.writer import shown_items

    found = []
    for item in items:
        pos = _base_mentions(item.name, item.seq, reply)
        if pos is not None:
            found.append((pos, item))
    expected = [item for _, item in sorted(found, key=lambda x: x[0])][:MAX_REFS]
    assert shown_items(g, reply, sales_signals=None) == expected


# -- third Opus pass on 90bf1de: a bare "#N" in prose is not a card ---------------------------------------


@pytest.mark.parametrize(
    "reply",
    [
        "We're the #1 choice in Lagos!",
        "Our #3 bestseller?",
        "Item #3 of your order?",
        "It is #2 on my list, or #5; what is it called?",
    ],
)
def test_a_bare_hash_number_in_prose_makes_no_card_for_a_names_only_item(reply):
    from dataclasses import replace

    from app.offerings.grounding import GroundingResult
    from app.offerings.writer import shown_items
    from tests.offerings_ai.test_keywords_visible import _facts

    items = [
        replace(_facts(""), seq=n, name=nm)
        for n, nm in ((1, "Canvas"), (2, "Bag"), (3, "Belt"), (5, "Hat"))
    ]
    g = GroundingResult(mode="none", block="", items=items, names_only_seqs=frozenset({1, 2, 3, 5}))
    assert shown_items(g, reply, sales_signals=None) == []


@pytest.mark.parametrize(
    "reply",
    [
        "Leather Belt #10",
        "#10 Leather Belt",
        "#10 - Leather belt, in stock",
        "Our Leather belt (#10) is in stock.",
        "Here you go:\n#10 Leather belt\n#4 Phone repair",
    ],
)
def test_a_ref_written_next_to_the_items_own_name_makes_the_card(reply):
    from dataclasses import replace

    from app.offerings.grounding import GroundingResult
    from app.offerings.writer import shown_items
    from tests.offerings_ai.test_keywords_visible import _facts

    belt = replace(_facts(""), seq=10, name="Leather belt")
    phone = replace(_facts(""), seq=4, name="Phone repair")
    g = GroundingResult(
        mode="none", block="", items=[belt, phone], names_only_seqs=frozenset({10, 4})
    )
    got = shown_items(g, reply, sales_signals=None)
    assert belt in got, reply


def test_a_ref_next_to_another_items_name_does_not_card_that_item():
    from dataclasses import replace

    from app.offerings.grounding import GroundingResult
    from app.offerings.writer import shown_items
    from tests.offerings_ai.test_keywords_visible import _facts

    belt = replace(_facts(""), seq=10, name="Leather belt")
    hat = replace(_facts(""), seq=3, name="Hat")
    g = GroundingResult(
        mode="none", block="", items=[belt, hat], names_only_seqs=frozenset({10, 3})
    )
    assert shown_items(g, "Hat #10 maybe?", sales_signals=None) == []
    assert shown_items(g, "Leather belt [[price:#10]]", sales_signals=None, token_seqs=[10]) == [
        belt
    ]


def test_a_photo_turn_reply_with_a_stray_ref_makes_no_card_end_to_end(client, db):
    tid = _catalog(db, 20)
    reply = "Is it our #10 bestseller? I can't confirm from a photo; what is it called?"
    meta = _photo_turn(client, db, tid, Plain(reply)).json()["message"]["meta"]["offerings"]
    assert meta["items"] == [] and meta["mode"] == "none"
