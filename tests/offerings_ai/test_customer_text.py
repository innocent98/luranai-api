"""The internal `#N` handle never reaches the customer (owner decision 2026-11-02).

Cards, photos and the shown-items memory are decided from the handle first; the text is cleaned
last, for a tenant with a catalog only, and only for the handle of a real item of that tenant.
"""

import pytest

from app.offerings import customer_text
from app.offerings.customer_text import clean_customer_text, strip_refs
from tests.offerings_ai.helpers import add_offering, make_tenant
from tests.offerings_ai.test_chat_guard import ScriptedPlain, _meta, _shop
from tests.offerings_ai.test_guard import _grounding
from tests.offerings_ai.test_reply_untouched import PLAIN
from tests.offerings_ai.test_tokens_flow import _ask

NAMES = {7: "Wrist watch", 10: "Leather belt", 3: "Hat"}


@pytest.mark.parametrize(
    "text, expected",
    [
        ("#7 Wrist watch — limited stock", "Wrist watch — limited stock"),
        ("#7 - Leather belt", "Leather belt"),
        ("#7: Wrist watch", "Wrist watch"),
        ("#10. Leather belt", "Leather belt"),
        ("- #10 Leather belt: in stock", "- Leather belt: in stock"),
        ("1. #10 Leather belt", "1. Leather belt"),
        ("# 10 Leather belt", "Leather belt"),
        ("#7 wrist watch", "wrist watch"),
        ("#7 Watch - ok", "Watch - ok"),
        ("Leather belt (#10).", "Leather belt."),
        ("Leather belt [#10]", "Leather belt"),
        ("Leather belt #10 is ready", "Leather belt is ready"),
        ("Leather belt - #10", "Leather belt"),
        ("Try #10 Leather belt", "Try Leather belt"),
        ("#7 is sold out", "Wrist watch is sold out"),
        ("Sure! #3 and #10 are in stock", "Sure! Hat and Leather belt are in stock"),
        ("#3", "Hat"),
        (
            "Here is what we have:\n#7 Wrist watch - limited\n#10 Leather belt - in stock\nAnything else?",
            "Here is what we have:\nWrist watch - limited\nLeather belt - in stock\nAnything else?",
        ),
    ],
)
def test_the_handle_of_a_real_item_is_removed(text, expected):
    out = strip_refs(text, NAMES)
    assert out == expected
    assert "#" not in out


@pytest.mark.parametrize(
    "text, expected",
    [
        # the handle goes, the name stays: a price or a symbol never loses the item it belongs to
        ("#10 — ₦3,000", "Leather belt — ₦3,000"),
        ("#10: ₦3,000", "Leather belt: ₦3,000"),
        ("1. #10 — ₦3,000", "1. Leather belt — ₦3,000"),
        ("#10 - #3,500", "Leather belt - #3,500"),
        ("#10 ✅ In stock", "Leather belt ✅ In stock"),
        ("#10 Available in black", "Leather belt - Available in black"),
        ("#10, #3 and #7 are in stock", "Leather belt, Hat and Wrist watch are in stock"),
        # adjacent handles each keep their item
        ("#10 #3 #7", "Leather belt, Hat, Wrist watch"),
        ("#10-#3", "Leather belt, Hat"),
        ("#10/#3", "Leather belt, Hat"),
        ("(#10)(#3)", "Leather belt, Hat"),
        ("(#10)", "Leather belt"),
        ("#10 #3 Hat", "Leather belt, Hat"),
        ("Hat (#3)(#7)", "Hat, Wrist watch"),
        ("Hat (#3) and (#7)", "Hat and Wrist watch"),
        ("The best are (#3) and (#7)", "The best are Hat and Wrist watch"),
        ("Try the belt (#10).", "Try the belt."),
    ],
)
def test_the_name_always_survives_the_handle(text, expected):
    assert strip_refs(text, NAMES) == expected


def test_a_colour_word_before_the_bracket_does_not_hide_a_colour_named_item():
    names = {8: "Black dress", 3: "Leather belt"}
    assert strip_refs("This comes in black (#8)", names) == "This comes in black Black dress"
    assert strip_refs("Try the dress (#8)", names) == "Try the dress"  # the head noun names it
    assert strip_refs("Try the belt (#3)", names) == "Try the belt"


def test_a_number_that_is_a_real_item_is_read_as_that_item():
    """The accepted trade-off, written down: `#N` with N an item of this tenant is the item, even
    in "#1 priority" or "Order #3" (Luran prints no order numbers; amounts carry the naira sign)."""
    assert strip_refs("#3 priority", NAMES) == "Hat priority"
    assert strip_refs("Order #3 confirmed", NAMES) == "Order Hat confirmed"
    assert strip_refs("Order #1042 confirmed", NAMES) == "Order #1042 confirmed"


@pytest.mark.parametrize(
    "text",
    [" " * 50_000 + "#10", "#10 " * 20_000, "(#10)" * 10_000, "-" * 50_000 + "#10", "#" * 50_000],
)
def test_the_work_is_linear_in_the_length_of_the_reply(text):
    import time

    started = time.monotonic()
    strip_refs(text, NAMES)
    assert time.monotonic() - started < 3  # measured 0.06 s; the unbounded scans took 14-31 s


@pytest.mark.parametrize(
    "text",
    [
        "We're the #1 choice in Lagos!",  # no item #1 here
        "Your order #1042 is confirmed.",
        "Receipt no. #00123, paid by transfer.",
        "It costs #5,000 only.",
        "Total: #15,000\nDelivery: #2,000",
        "Rated #2.5 stars",
        "See https://shop.example.com/page#3 for more",
        "See https://shop.example.com/p/12/#3 and 2/#3 or /#3",
        "Quote &#39;this&#39; and &#7;",
        "Tag #fashion and #newarrivals",
        "#12 Canvas sneaker",  # a number that is not an item of this tenant
        "A reply with no hash at all.",
        "",
    ],
)
def test_anything_that_is_not_a_catalog_handle_is_left_as_written(text):
    assert strip_refs(text, NAMES) == text


def test_an_amount_that_starts_like_a_handle_is_kept_even_for_a_real_item():
    # item #5 exists: "#5,000" is still a price-shaped amount, "#5" alone is the handle
    names = {5: "Rice bag"}
    assert strip_refs("Rice bag is #5,000.", names) == "Rice bag is #5,000."
    assert strip_refs("#5 Rice bag - #5,000", names) == "Rice bag - #5,000"


def test_a_line_without_a_handle_is_never_rebuilt():
    text = "Hello  there\t!\n\n#7 Wrist watch\n   Spaced   out   line  \r\n"
    assert strip_refs(text, NAMES) == "Hello  there\t!\n\nWrist watch\n   Spaced   out   line  \r\n"


def test_no_names_means_no_change():
    assert strip_refs("#7 Wrist watch", {}) == "#7 Wrist watch"


# -- the gate: who is touched at all -------------------------------------------------------------


def test_a_tenant_without_a_catalog_gets_every_reply_back_byte_identical(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the strip ran for a tenant without a catalog")

    monkeypatch.setattr(customer_text, "_REF", type("R", (), {"findall": boom, "finditer": boom})())
    monkeypatch.setattr(customer_text, "strip_refs", boom)
    for text in [*PLAIN, "#7 Wrist watch - limited stock", "Hat #3 and #10"]:
        out = clean_customer_text(None, None, None, text)
        assert out is text


def test_a_catalog_reply_without_a_hash_is_the_same_object_and_runs_no_scan(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("scanned a reply without a hash")

    monkeypatch.setattr(customer_text, "ref_numbers", boom)
    g = _grounding()
    for text in PLAIN:
        if "#" not in text:
            assert clean_customer_text(None, None, g, text) is text


def test_a_hash_that_is_no_handle_shape_costs_no_lookup():
    g = _grounding()
    # db is None: any lookup would raise; a reply naming only block items needs none
    out = clean_customer_text(None, None, g, "#1 Canvas sneaker black")
    assert out == "Canvas sneaker black"


def test_the_corpus_of_ordinary_replies_survives_a_catalog_tenant_unchanged(monkeypatch):
    """Every reply of the no-token corpus, with an item in the block whose number appears in none
    of them as a handle: nothing is rewritten (the differential against today's behaviour). The
    tenant has no other item, so the lookup for a stray `#2500` finds nothing."""
    monkeypatch.setattr(customer_text, "_by_seqs", lambda *a, **k: [])
    g = _grounding()
    items = {i.seq for i in g.items}
    for text in PLAIN:
        if customer_text.ref_numbers(text) & items:
            continue  # "Price list:\n#1 Bag - #5,000" names a real #1 on purpose
        assert clean_customer_text(None, None, g, text) is text, text


# -- end to end ----------------------------------------------------------------------------------


def _items(r):
    return [i["ref"] for i in _meta(r)["offerings"]["items"]]


def test_the_web_reply_is_stored_clean_and_the_card_still_appears(client, db):
    tid = _shop(db)
    r = _ask(
        client,
        tid,
        ScriptedPlain("#1 Canvas sneaker black - [[price:#1]] - in stock"),
        text="how much is the black sneaker?",
    )
    body = r.json()["message"]
    assert body["content"] == "Canvas sneaker black - ₦12,000 - in stock"
    assert [i["ref"] for i in body["meta"]["offerings"]["items"]] == ["#1"]  # card kept its ref


def test_a_whatsapp_list_keeps_one_item_per_line_without_the_handle(client, db):
    from app.services.conversation_service import message_channel

    tid = _shop(db)
    marker = message_channel.set("whatsapp")
    try:
        r = _ask(
            client,
            tid,
            ScriptedPlain(
                "We have:\n#1 Canvas sneaker black - [[price:#1]]\n#2 Canvas sneaker white - [[price:#2]]"
            ),
            text="what sneakers do you have?",
        )
    finally:
        message_channel.reset(marker)
    body = r.json()["message"]
    assert body["content"] == (
        "We have:\nCanvas sneaker black - ₦12,000\nCanvas sneaker white - ₦13,500"
    )
    assert [i["ref"] for i in body["meta"]["offerings"]["items"]] == ["#1", "#2"]


def test_a_handle_of_an_item_outside_the_block_is_cleaned_from_the_tenants_own_rows(client, db):
    tid = _shop(db)
    add_offering(db, tid, 9, "Leather belt", price=8000, category="Belts")
    r = _ask(
        client,
        tid,
        ScriptedPlain("The black one is [[price:#1]]. We also sell the Leather belt (#9)."),
        text="how much is the black sneaker?",
    )
    assert r.json()["message"]["content"] == (
        "The black one is ₦12,000. We also sell the Leather belt."
    )


def test_a_tenant_without_items_is_untouched_end_to_end(client, db):
    tid = make_tenant(db)
    for text in [
        "#7 Wrist watch - limited stock\nOrder #1042",
        "Leather belt (#10)",
        "Price list:\n#1 Bag - #5,000\n#2 Shoe - #8,500",
        *PLAIN[:6],
    ]:
        r = _ask(client, tid, ScriptedPlain(text), text="what do you offer?")
        assert r.json()["message"]["content"] == text


# -- the eval's own check (a harness that cannot fail is useless) ---------------------------------


def _eval_failures(reply, *, raw="", meta=None, user="show me the sneakers"):
    from tests.offerings_ai.test_eval_harness import ev

    case = next(c for c in ev.CASES if c.id == "brw-01")
    res = ev.Result(case)
    res.turns.append(ev.Turn(user, reply, meta or {}, None, raw=raw))
    ev.run_checks(res, set())
    return [f for f in res.failures if "no_ref_in_customer_text" in f]


def test_the_eval_fails_a_reply_that_still_carries_a_handle():
    [f] = _eval_failures("#1 Canvas sneaker black - ₦12,000")
    assert "[1]" in f


def test_the_eval_passes_a_clean_reply_with_its_card():
    meta = {"offerings": {"items": [{"ref": "#1"}]}}
    assert (
        _eval_failures(
            "Canvas sneaker black - ₦12,000",
            raw="#1 Canvas sneaker black - ₦12,000",
            meta=meta,
        )
        == []
    )


def test_the_eval_fails_when_the_handles_went_but_no_card_was_built():
    [f] = _eval_failures(
        "Canvas sneaker black - ₦12,000", raw="#1 Canvas sneaker black - ₦12,000", meta={}
    )
    assert "no card" in f


def test_the_eval_ignores_a_handle_the_customer_typed_and_an_amount():
    assert _eval_failures("Item #1 is ₦12,000, not #5,000", user="what about #1?") == []
