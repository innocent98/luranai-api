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


def test_both_photo_notes_confirm_a_clear_match_and_say_how_to_decline():
    for name, note in NOTES.items():
        low = note.lower()
        assert "yes, we have this" in low, name  # a clear match is still confirmed
        assert "cannot match the photo to our list" in low, name  # (1) plainly cannot match
        assert "ask what it is" in low and "offer the team" in low, name  # (2) ask, or the team
        assert "the closest we have" in low, name  # (3) a nearest item only as the closest...
        assert "different one" in low and "not the same" in low, name  # ...and a different one
        assert "never first" in low, name  # ...never first
        assert "never implying" in low and "available" in low, name  # ...never "yours is available"
        assert "replaces rule 1's sentence" in note, name  # the earlier override is kept
        assert "clearly" in low, name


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
