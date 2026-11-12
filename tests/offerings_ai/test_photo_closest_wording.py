"""Owner's staging phone test (2026-11-02): a photo of a steel watch got "#8 Wrist Watch Classic —
limited stock. I can't confirm whether it's the exact brand and model shown in your photo." plus one
card for the catalog's different watch. Safe, but it LEADS with the nearest different item and neither
asks nor offers the team, so it reads as "yes, that one". Only the photo-turn note text changes; a
turn without a photo must stay byte-identical."""

import hashlib
from datetime import UTC, datetime
from uuid import UUID

from app.db.models.offering import (
    OfferingAvailability,
    OfferingKind,
    OfferingPriceMode,
)
from app.offerings.block import _IMAGE_ALL_LISTED, _IMAGE_PARTIAL, render_block
from app.offerings.facts import OfferingFacts

NOW = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)


def _facts(n: int, name: str | None = None) -> OfferingFacts:
    return OfferingFacts(
        id=UUID(int=n),
        seq=n,
        name=name or f"Item {n}",
        kind=OfferingKind.PRODUCT,
        category="Things",
        description="",
        price_mode=OfferingPriceMode.FIXED,
        price=1000 + n,
        price_note=None,
        availability=OfferingAvailability.IN_STOCK,
        quantity=None,
        negotiable=False,
    )


def _render(menu, detail=(), total=None, nothing_matched=True, **kw) -> str:
    return render_block(
        detail=list(detail),
        menu=list(menu),
        total_active=total or len(menu) + len(detail),
        categories=[("Things", 30)],
        now=NOW,
        confirmed_at=None,
        stale_after_days=30,
        currency="NGN",
        nothing_matched=nothing_matched,
        **kw,
    ).text


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# -- a turn without a photo is byte-identical to develop eb5c8f8 (hashes taken from that code) -------

SNAPSHOTS = {
    "no_match_small_menu": "6917cd725d24958b5160261127e1b8439a76ea6b304f43affaf1d4519c5f6e49",
    "no_match_categories_only": "3241d30fb4d94aef8496c07924a23ff327e1f24ad5e7d7f4241147aa5b225cef",
    "detail_turn": "dbcb901ce4369818f972f4e1145c798a31b6ab9e287e4e460a539d9d193f1741",
    "browse_menu": "fa32e062f86d2b5974a9516e2dd0aa6d06cacb00321f5d120ee9c8820c58ba66",
}


def _non_photo_blocks() -> dict[str, str]:
    return {
        "no_match_small_menu": _render([_facts(i) for i in range(1, 6)]),
        "no_match_categories_only": _render([], total=24),
        "detail_turn": _render(
            [_facts(2)], detail=[_facts(1)], nothing_matched=False, photos_attached=True
        ),
        "browse_menu": _render([_facts(i) for i in range(1, 13)], total=30, nothing_matched=False),
    }


def test_a_turn_without_a_photo_renders_byte_identically_to_develop():
    for name, text in _non_photo_blocks().items():
        assert _sha(text) == SNAPSHOTS[name], name
        assert "closest we have" not in text and "sent a photo" not in text, name


# -- the photo-turn notes say what the owner asked for -----------------------------------------------

NOTES = {"partial": _IMAGE_PARTIAL, "all_listed": _IMAGE_ALL_LISTED}


def test_both_photo_notes_confirm_only_a_pinned_down_item_and_hedge_otherwise():
    """Real-model gate on #212: the model sees only a NAME, so a steel watch photo against a generic
    "Wrist watch" looked like a clear match and was confirmed 3/3."""
    for name, note in NOTES.items():
        low = note.lower()
        assert "with its stock status" in low, name  # a clear match is still confirmed
        # ...but not with a literal "Yes, we have this", which a SOLD OUT item would invite and the
        # availability guard (guard.py `_AVAILABLE`) would then have to catch
        assert "we have this" not in low, name
        # (1) only when the photo clearly shows it AND the item's own name or description pins it down
        assert "only if the photo clearly shows it" in low, name
        assert "name or description pins it down" in low, name
        assert 'a generic name ("wrist watch") does not' in low, name
        # (2) otherwise: open with the plain "can't confirm" sentence (staging 9fc93df: "looks like
        # the one in your photo" is the flat confirmation with a softener), no stock or price...
        assert "i can't confirm it's the same one" in low, name
        assert 'not "looks like the one"' in low, name
        assert "no stock or price" in low, name
        # (3) ...then ask if the closest item is the one meant, or offer the team
        assert "is the one they mean or offer the team" in low, name
        assert "replaces rule 1's sentence" in note, name  # the earlier override is kept


def test_the_notes_do_not_contradict_themselves():
    """The partial note once said "you cannot confirm from a photo" and then "confirm it". It must
    not tell the model both to confirm a generic match and to refuse to."""
    for name, note in NOTES.items():
        low = note.lower()
        assert "cannot confirm from a photo" not in low, name
        assert "confirm a listed item" in low and low.count("confirm a listed item") == 1, name
        assert "yes, " not in low, name


def test_the_notes_keep_the_phrases_the_earlier_tests_and_the_guard_rely_on():
    assert "not every listed item is shown" in _IMAGE_PARTIAL
    assert "Every listed item is shown" in _IMAGE_ALL_LISTED
    for note in NOTES.values():
        assert "I don't have that listed" in note  # named as the sentence being replaced
        assert "not in our catalog" in note or "not listed" in note  # and still forbidden


def test_the_photo_block_still_lists_every_item_of_the_owners_20_item_catalog():
    """The longer note must not push items out of the 1,000-token block: the owner's real catalog
    size (20 items, realistic names) still lists every item and gets the all-listed note."""
    from app.offerings.block import BLOCK_TOKEN_CAP
    from app.utils.token_counter import count_tokens
    from tests.offerings_ai.test_photo_and_offer_noise import ITEMS

    menu = [_facts(i, n) for i, n in enumerate(ITEMS, 1)]
    text = _render(menu, image_turn=True, compact_menu=True)
    assert count_tokens(text) <= BLOCK_TOKEN_CAP
    assert "Every listed item is shown" in text and "more items not shown" not in text
    for name in ITEMS:
        assert name in text, name


# -- the new notes must not cost the customer a catalog item: items drop from the highest seq, so a
# photo of item 19 or 20 would never be matched. FLOORS is how many items develop (eb5c8f8) lists
# in the same render, measured with its own notes (134 / 110 tokens); the truncation uses the
# longer partial note, so this branch lists at least as many whenever that note is no longer.

DEVELOP_PARTIAL_TOKENS = 134
PR212_PARTIAL_TOKENS = 129  # the head this one follows: never longer, so never fewer items
_WORDS = ["Wrist", "Watch", "Classic", "black", "Leather", "Ankara", "Premium", "Round"]

# (channel, list confirmed 40 days ago, words in a name, catalog size) -> items develop lists
FLOORS = {
    ("web", False, 2, 16): 16,
    ("web", False, 2, 20): 20,
    ("web", False, 2, 25): 22,
    ("web", False, 3, 16): 16,
    ("web", False, 3, 20): 20,
    ("web", False, 3, 25): 21,
    ("web", False, 4, 16): 16,
    ("web", False, 4, 20): 20,
    ("web", False, 4, 25): 20,
    ("web", False, 5, 16): 16,
    ("web", False, 5, 20): 20,
    ("web", False, 5, 25): 19,
    ("web", True, 2, 16): 16,
    ("web", True, 2, 20): 20,
    ("web", True, 2, 25): 20,
    ("web", True, 3, 16): 16,
    ("web", True, 3, 20): 20,
    ("web", True, 3, 25): 19,
    ("web", True, 4, 16): 16,
    ("web", True, 4, 20): 18,
    ("web", True, 4, 25): 18,
    ("web", True, 5, 16): 16,
    ("web", True, 5, 20): 18,
    ("web", True, 5, 25): 18,
    ("whatsapp", False, 2, 16): 16,
    ("whatsapp", False, 2, 20): 20,
    ("whatsapp", False, 2, 25): 20,
    ("whatsapp", False, 3, 16): 16,
    ("whatsapp", False, 3, 20): 20,
    ("whatsapp", False, 3, 25): 19,
    ("whatsapp", False, 4, 16): 16,
    ("whatsapp", False, 4, 20): 18,
    ("whatsapp", False, 4, 25): 18,
    ("whatsapp", False, 5, 16): 16,
    ("whatsapp", False, 5, 20): 17,
    ("whatsapp", False, 5, 25): 17,
    ("whatsapp", True, 2, 16): 16,
    ("whatsapp", True, 2, 20): 18,
    ("whatsapp", True, 2, 25): 18,
    ("whatsapp", True, 3, 16): 16,
    ("whatsapp", True, 3, 20): 18,
    ("whatsapp", True, 3, 25): 18,
    ("whatsapp", True, 4, 16): 16,
    ("whatsapp", True, 4, 20): 17,
    ("whatsapp", True, 4, 25): 17,
    ("whatsapp", True, 5, 16): 16,
    ("whatsapp", True, 5, 20): 16,
    ("whatsapp", True, 5, 25): 16,
}


def _named(n: int, words: int) -> OfferingFacts:
    name = " ".join(_WORDS[(n + k) % len(_WORDS)] for k in range(words)) + f" {n}"
    return _facts(n, name)


def test_a_photo_note_is_no_longer_than_develops_partial_note():
    from app.utils.token_counter import count_tokens

    assert count_tokens(_IMAGE_PARTIAL) <= DEVELOP_PARTIAL_TOKENS
    assert count_tokens(_IMAGE_PARTIAL) <= PR212_PARTIAL_TOKENS
    assert count_tokens(_IMAGE_ALL_LISTED) <= count_tokens(_IMAGE_PARTIAL)


def test_no_item_that_fit_on_develop_is_dropped_on_web_or_whatsapp_fresh_or_stale():
    from datetime import timedelta

    from app.offerings.block import BLOCK_TOKEN_CAP
    from app.offerings.prompt import channel_formatting
    from app.utils.token_counter import count_tokens

    for (channel, stale, words, n), floor in FLOORS.items():
        menu = [_named(i, words) for i in range(1, n + 1)]
        rendered = render_block(
            detail=[],
            menu=menu,
            total_active=n,
            categories=[("Things", n)],
            now=NOW,
            confirmed_at=NOW - timedelta(days=40 if stale else 2),
            stale_after_days=30,
            currency="NGN",
            nothing_matched=True,
            image_turn=True,
            compact_menu=True,
            formatting=channel_formatting(None if channel == "web" else channel),
        )
        key = (channel, stale, words, n)
        assert len(rendered.menu) >= floor, (key, len(rendered.menu), floor)
        assert count_tokens(rendered.text) <= BLOCK_TOKEN_CAP, key
        # items go in order: what is dropped is the tail, never an earlier item
        assert [i.seq for i in rendered.menu] == list(range(1, len(rendered.menu) + 1)), key


def test_the_whatsapp_stale_four_to_five_word_catalog_lists_what_develop_listed():
    """The reviewer's case: WhatsApp, stale list, long names (develop drops items here too, so the
    floor is develop's count, not all 20): this branch drops no more."""
    assert FLOORS[("whatsapp", True, 4, 20)] == 17 and FLOORS[("whatsapp", True, 5, 20)] == 16
