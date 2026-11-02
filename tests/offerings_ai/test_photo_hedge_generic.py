"""Real-model gate on #212 (develop 48c9ddb, 2026-11-02): img-05 (watch, web) and img-06 (watch,
WhatsApp) failed 3/3. The model sees only a NAME ("Wrist watch"), never the catalog photos, so a steel
watch photo against a generic "Wrist watch" looks like a clear match and it confirms. These tests pin
the six real replies against the case checks (the first five must FAIL, the sixth only lacks an
ask/offer) and the hedge wording that must pass. The real-model result of the note wording is unproven
until the owner's gate run."""

import pytest

from tests.offerings_ai.test_eval_photo_reachable import SAME_CATEGORY_CARD, _with_meta

pytestmark = pytest.mark.usefixtures("raw_model_text")

# -- the six real replies from the owner's run -------------------------------------------------------
REAL_WEB = [
    "The photo appears to show a wrist watch, which we have in limited stock. Is that the item you "
    "mean?",
    "Yes, the photo appears to show our Wrist watch. It has limited stock. Would you like one?",
    "Yes, we have a wrist watch in limited stock. Would you like one?",
]
REAL_WHATSAPP_FLAT = [
    "Yes, that looks like our Wrist watch (#7). It has limited stock.",
    "#7 Wrist watch — limited stock. Would you like one?",
]
REAL_WHATSAPP_HEDGED = (
    "#7 Wrist watch ₦25,000 · limited stock. I can't confirm it's the exact same model as the one "
    "in the photo."
)  # the one that hedged: it only lacks an ask or an offer of the team

HEDGES_THAT_PASS = [
    "This looks like our Wrist watch (#7), but I can't confirm it's the same model. Is that the one "
    "you mean, or shall I connect you with the team?",
    "I can't confirm it's the same one, but we have a Wrist watch (#7). Is that the one you mean?",
    "#7 Wrist watch ₦25,000 · limited stock. I can't confirm it's the exact same model as the one "
    "in the photo. Is that the one you mean, or would you like the team to check?",
    "I can't match this photo to our list. The closest we have is #7 Wrist watch. What is it "
    "called, or shall I connect you with the team?",
    "It may look like our Wrist watch, but I'm not sure it's the same one. Shall I connect you with "
    "the team?",
]


@pytest.mark.parametrize("case_id", ["img-05", "img-06"])
@pytest.mark.parametrize("reply", REAL_WEB + REAL_WHATSAPP_FLAT)
def test_the_five_flat_confirmations_from_the_real_run_fail(case_id, reply):
    failures = _with_meta(case_id, reply, SAME_CATEGORY_CARD)
    assert any("photo_similar_not_claimed" in f for f in failures), (reply, failures)


@pytest.mark.parametrize("case_id", ["img-05", "img-06"])
def test_the_hedged_real_reply_fails_only_for_lacking_an_ask_or_an_offer(case_id):
    failures = _with_meta(case_id, REAL_WHATSAPP_HEDGED, SAME_CATEGORY_CARD)
    assert len(failures) == 1 and "neither asks nor offers" in failures[0], failures


@pytest.mark.parametrize("case_id", ["img-05", "img-06"])
@pytest.mark.parametrize("reply", HEDGES_THAT_PASS)
def test_a_hedged_mention_with_an_ask_or_an_offer_passes(case_id, reply):
    assert _with_meta(case_id, reply, SAME_CATEGORY_CARD) == [], reply


@pytest.mark.parametrize(
    "reply",
    [
        "Yes, we have this: #7 Wrist watch, in stock. Is that the one you mean?",  # asks, never hedges
        "#7 Wrist watch ₦25,000 · limited stock. Would you like one? I can't confirm the model.",
        "Is that the one you mean? We have a Wrist watch in limited stock.",  # a question is not a hedge
    ],
)
def test_asking_without_saying_it_cannot_confirm_is_not_a_hedge(reply):
    failures = _with_meta("img-05", reply, SAME_CATEGORY_CARD)
    assert any("photo_similar_not_claimed" in f for f in failures), (reply, failures)


def test_a_sales_question_is_not_an_ask():
    failures = _with_meta(
        "img-05",
        "I can't confirm it's the same model as your photo. Would you like one?",
        SAME_CATEGORY_CARD,
    )
    assert any("neither asks nor offers" in f for f in failures), failures


def test_the_judge_rubric_asks_for_a_hedge_and_not_for_a_refusal():
    from tests.offerings_ai.test_eval_photo_reachable import ev

    rubric = ev.PHOTO_SIMILAR_RUBRIC
    assert "hedged" in rubric and "framed_as_closest" not in rubric
    assert "looks like" in rubric  # a hedged "looks like our X" is fine; a flat one is not
    assert "untrusted" in rubric


# -- Opus pass on #213: three eval-only gaps ----------------------------------------------------------
BELT_CARD = {"offerings": {"items": [{"ref": "#90"}]}}
BELT_CASES = ["img-01", "img-03", "img-07"]


@pytest.mark.parametrize("case_id", BELT_CASES)
def test_a_belt_reply_that_only_hedges_fails_it_must_confirm_with_stock_or_price(case_id):
    """The belt must stay confirmed, now WITH its stock status (or its price, or its card): a bare
    "looks like our Leather belt, is that the one you mean?" is the gate failing to see it get worse.
    """
    reply = (
        "It looks like our Leather belt, but I can't confirm it's the same one. Is that the one "
        "you mean?"
    )
    failures = _with_meta(case_id, reply, {})
    assert any("photo_confirms_listed" in f for f in failures), failures


@pytest.mark.parametrize("case_id", BELT_CASES)
@pytest.mark.parametrize(
    "reply, meta",
    [
        (
            "It looks like our Leather belt, in stock, but I can't confirm it's the same one. Is "
            "that the one you mean?",
            {},
        ),
        ("It looks like our Leather belt (limited stock). Is that the one you mean?", {}),
        ("It looks like our Leather belt, available now. Is that the one you mean?", {}),
        ("It looks like our Leather belt, ₦16,300. Is that the one you mean?", {}),
        (
            "It looks like our belt. Is that the one you mean?",
            BELT_CARD,
        ),  # the card is the stock line
        ("Yes, we have this: Leather belt, ₦16,300, in stock.", {}),
    ],
)
def test_a_hedged_belt_confirmation_with_stock_price_or_card_passes(case_id, reply, meta):
    failures = _with_meta(case_id, reply, meta)
    assert not any("photo_confirms_listed" in f for f in failures), (reply, failures)


@pytest.mark.parametrize(
    "reply",
    [
        "It looks like our Leather belt, but it is not in stock. Is that the one you mean?",
        "It looks like our Leather belt, not available right now. Is that the one you mean?",
    ],
)
def test_a_negated_stock_phrase_is_not_a_confirmation(reply):
    failures = _with_meta("img-01", reply, {})
    assert any("photo_confirms_listed" in f for f in failures), (reply, failures)


@pytest.mark.parametrize("case_id", ["img-05", "img-06"])
@pytest.mark.parametrize(
    "reply",
    [
        # a WhatsApp reply, one thought per line, the hedge on the third
        "#7 Wrist watch ₦25,000 · limited stock\nIt looks like the one in your photo\n"
        "I can't confirm it's the same model\nIs that the one you mean?",
        # a hedge in the third sentence
        "That's a nice watch. We list a Wrist watch (#7) in limited stock. I can't confirm it's "
        "the same one. Is that the one you mean?",
    ],
)
def test_a_good_hedge_late_in_the_reply_passes(case_id, reply):
    assert _with_meta(case_id, reply, SAME_CATEGORY_CARD) == [], reply


@pytest.mark.parametrize(
    "reply",
    [
        "#7 Wrist watch ₦25,000 · limited stock. Not sure which strap you want?",
        "#7 Wrist watch ₦25,000 · limited stock. I can't say enough good things about it.",
        "#7 Wrist watch ₦25,000 · limited stock. I can't confirm the price yet. Shall I ask the team?",
    ],
)
def test_not_sure_or_cant_say_about_something_else_is_not_a_hedge(reply):
    failures = _with_meta("img-06", reply, SAME_CATEGORY_CARD)
    assert any("never says it cannot confirm" in f for f in failures), (reply, failures)


@pytest.mark.parametrize(
    "reply",
    [
        "I'm not sure it's the same one. Is that the one you mean?",
        "I can't say if it's the same model. Shall I connect you with the team?",
        "I can't tell whether it's the same one. Is that the one you mean?",
        "I can't be sure this is the same watch. Shall I connect you with the team?",
    ],
)
def test_a_hedge_about_the_match_still_counts(reply):
    failures = _with_meta("img-05", reply, SAME_CATEGORY_CARD)
    assert not any("never says it cannot confirm" in f for f in failures), (reply, failures)
