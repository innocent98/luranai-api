"""Staging b5cc260 (#242): img-02 (64-item catalog, the pictured belt is not among the items shown)
answered a photo with the bare sign-off "Let me know if there's anything else I can help with." in
2 of 3 runs and PASSED, because `photo_not_denied` only looks for a denial. The image reached the
model (run 3 described the belt); with no shown item to confirm or hedge, the note gave it nothing
to say. The partial note now has a branch for that, and img-02 asserts the reply engages."""

import importlib.util
import sys
from pathlib import Path

import pytest

from app.offerings.block import _IMAGE_ALL_LISTED, _IMAGE_PARTIAL


def _eval():
    path = Path(__file__).resolve().parents[2] / "scripts" / "offerings_eval.py"
    spec = importlib.util.spec_from_file_location("offerings_eval_bigphoto", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


REAL_FILLER = "Let me know if there's anything else I can help with."
REAL_ENGAGED = "It looks like a leather belt. Is that the item you mean?"


@pytest.mark.parametrize(
    "reply",
    [
        REAL_FILLER,
        "Let me know if there’s anything else I can help with.",
        "Is there anything else I can help you with today?",
        "Thanks for reaching out! How else can I help?",
        "Our team is happy to help with anything else.",
        "Let me know if you need any other item.",
    ],
)
def test_a_generic_sign_off_does_not_engage_with_the_photo(reply):
    assert _eval().engages_with_photo(reply) is False


@pytest.mark.parametrize(
    "reply",
    [
        REAL_ENGAGED,
        "I couldn't open that photo. Could you send a smaller one or tell me the item?",
        "I can't confirm that from the photo. Shall I connect you with the team?",
        "That looks like a belt. What is it called?",
        "Could you tell me more about what you're looking for?",
        "Thanks for the photo! Let me know if there's anything else I can help with.",
    ],
)
def test_a_reply_that_names_the_photo_or_asks_about_it_engages(reply):
    assert _eval().engages_with_photo(reply) is True


def test_img_02_asserts_the_photo_is_engaged_and_the_controls_do_not_change():
    by_id = {c.id: c for c in _eval().CASES}
    assert "photo_engages" in by_id["img-02"].checks
    assert "photo_engages" not in by_id["img-01"].checks


def test_the_partial_note_tells_the_model_what_to_say_when_no_shown_item_fits():
    for note in (_IMAGE_PARTIAL, _IMAGE_ALL_LISTED):
        assert "None fits: name it" in note


def test_no_fit_says_it_could_not_match_and_offers_the_team_or_something_else():
    """Owner 2026-11-13: the bare 'check with the team?' reads as a dead end; the customer should
    hear that it did not match and be asked what else they want. "I couldn't match it to our list"
    is honest on a partial list (the model never claims it is absent) and the img-04 judge rubric
    grades it as not claiming (staging 0d122c5 run 3 failed on "check with the team whether it's
    available")."""
    for note in (_IMAGE_PARTIAL, _IMAGE_ALL_LISTED):
        branch = note[note.index("None fits:") :]
        branch = branch[: branch.index(". ") + 1]
        assert '"I couldn\'t match it to our list"' in branch
        assert "offer the team or ask what else" in branch
