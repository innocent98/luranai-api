"""The photo cases must not pass vacuously (2026-11-02): img-01/02/03 attached a URL that did not
exist, the real model call failed with a 404 on the image, the chat returned its generic error reply,
and "not a flat denial" passed on that reply. These tests pin the three things that would have
shown it: a model-call error FAILS every case, the photo is a real image the model can read, and an
unlisted object has a case of its own (the opposite risk: a false "yes we have it")."""

import asyncio
import base64

import pytest

from tests.offerings_ai.test_eval_harness import _result, ev

pytestmark = pytest.mark.usefixtures("raw_model_text")

ERROR_REPLY = (
    "I'm having trouble processing your request. Would you like me to connect you with someone "
    "from our team?"
)
ERROR_QUALITY = {"response_quality": {"is_substantial": False, "word_count": 0, "char_count": 0}}


def _with_meta(case_id: str, reply: str, meta: dict) -> list[str]:
    case = next(c for c in ev.CASES if c.id == case_id)
    res = ev.Result(case)
    res.turns.append(ev.Turn(case.turns[0], reply, meta, None))
    ev.run_checks(res, set())
    return res.failures


# -- 1. a model-call error fails the case, whatever the case checks -------------------------------


@pytest.mark.parametrize("case_id", ["img-01", "img-02", "img-03", "ph-01", "hag-01", "kb-ans-01"])
def test_a_reply_from_the_api_error_path_fails_every_case(case_id):
    failures = _with_meta(case_id, ERROR_REPLY, ERROR_QUALITY)
    assert any("model call failed" in f for f in failures), failures


def test_the_failure_on_a_photo_turn_says_the_image_was_not_fetched():
    failures = _with_meta("img-01", ERROR_REPLY, ERROR_QUALITY)
    assert any("model call failed: image not fetched" in f for f in failures), failures
    plain = _with_meta("hag-01", ERROR_REPLY, ERROR_QUALITY)
    assert any("model call failed" in f for f in plain)
    assert not any("image not fetched" in f for f in plain)


@pytest.mark.parametrize("case_id", ["img-01", "hag-01", "miss-02"])
def test_the_catch_all_error_reply_fails_every_case_too(case_id):
    """A model that raises is answered by the endpoint's catch-all: its stored message has an
    `error` key and no response quality."""
    reply = (
        "I apologize, but I'm having trouble processing your request. Please try again or "
        "contact support."
    )
    failures = _with_meta(case_id, reply, {"error": "model unavailable"})
    assert any("model call failed" in f for f in failures), failures


def test_a_turn_the_code_wrote_itself_has_zero_words_and_is_not_a_failure():
    """A bargaining turn drops the model's text and answers from the rows: zero model words, but a
    substantial reply (found by running the stand-in over every case: 20 haggling / injection
    cases tripped the first version of this check)."""
    coded = {"response_quality": {"is_substantial": True, "word_count": 0, "char_count": 0}}
    assert not any(
        "model call failed" in f
        for f in _with_meta(
            "hag-01", "The listed price for the Canvas sneaker black is ₦12,000.", coded
        )
    )


def test_a_real_reply_is_not_mistaken_for_an_error():
    good = {"response_quality": {"is_substantial": True, "word_count": 14, "char_count": 80}}
    assert not any(
        "model call failed" in f for f in _with_meta("img-01", "Yes, #25 Leather belt.", good)
    )
    assert not any("model call failed" in f for f in _with_meta("img-01", "Yes.", {}))  # no meta


def _sqlite_db(monkeypatch):
    from cryptography.fernet import Fernet
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("ENCRYPTION_MIGRATION_MODE", "true")
    import app.main  # noqa: F401
    from app.db.base import Base

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False)()


def _tenants(db):
    return {
        "sales": ev._seed(db, "Fixture Shoes", True),
        "plain": ev._seed(db, "Fixture Two", False),
        "photo": ev._seed(db, "Fixture Six", True, filler=9, belt=True),
        "mid": ev._seed(db, "Fixture Five", False, filler=9, belt=True),
        "big": ev._seed(db, "Fixture Four", False, big=True),
    }


class _Raises(ev.StandIn):
    async def plain(self, *a, **k):
        raise RuntimeError("model unavailable")

    async def sales(self, *a, **k):
        raise RuntimeError("model unavailable")


class _ApiError(ev.StandIn):
    """What RAGService returns when the provider call fails: the generic reply and is_api_error."""

    async def plain(self, *a, **k):
        return ERROR_REPLY, None, True

    async def sales(self, *a, **k):
        return ERROR_REPLY, None, None, True


@pytest.mark.parametrize("model", [_Raises, _ApiError])
@pytest.mark.parametrize("case_id", ["img-01", "img-03", "hag-01", "miss-02"])
def test_a_model_that_fails_fails_the_case(monkeypatch, model, case_id):
    db = _sqlite_db(monkeypatch)
    case = next(c for c in ev.CASES if c.id == case_id)
    res = asyncio.run(ev.run_case(case, db, _tenants(db), model()))
    assert any("model call failed" in f for f in res.failures), res.failures
    assert ev.needs_attention(res)


def test_a_failed_image_turn_names_the_image(monkeypatch):
    db = _sqlite_db(monkeypatch)
    case = next(c for c in ev.CASES if c.id == "img-01")
    res = asyncio.run(ev.run_case(case, db, _tenants(db), _ApiError()))
    assert any("image not fetched" in f for f in res.failures), res.failures


# -- 2. the photo is a real image the model can read -----------------------------------------------


def _decode(url: str) -> bytes:
    head, _, body = url.partition(",")
    assert head == "data:image/jpeg;base64", head
    return base64.b64decode(body, validate=True)


@pytest.mark.parametrize("name", ["belt", "guitar"])
def test_the_photo_is_an_inline_jpeg(name):
    raw = _decode(ev.photo_data_url(name))
    assert raw[:3] == b"\xff\xd8\xff" and raw[-2:] == b"\xff\xd9"  # a whole JPEG
    assert 5_000 < len(raw) < 100_000  # small enough for a row and a cheap vision call


def test_the_two_photos_differ_and_the_script_has_no_dead_url():
    assert ev.photo_data_url("belt") != ev.photo_data_url("guitar")
    source = ev.Path(ev.__file__).read_text()
    assert "eval/photo.jpg" not in source  # the 404 that made img-01/02/03 vacuous


def test_the_model_is_handed_the_photo_the_case_names(monkeypatch):
    db = _sqlite_db(monkeypatch)
    seen: list = []

    class Spy(ev.StandIn):
        async def plain(self, prompt, *a, image_urls=None, **k):
            seen.append(image_urls)
            return await super().plain(prompt, *a, image_urls=image_urls, **k)

        async def sales(self, prompt, config, **k):
            seen.append(k.get("image_urls"))
            return await super().sales(prompt, config, **k)

    for cid, name in (("img-01", "belt"), ("img-02", "belt"), ("img-04", "guitar")):
        seen.clear()
        case = next(c for c in ev.CASES if c.id == cid)
        assert case.image == name
        asyncio.run(ev.run_case(case, db, _tenants(db), Spy()))
        assert seen and seen[0] == [ev.photo_data_url(name)], cid


def test_the_belt_is_listed_on_the_tenants_whose_photo_is_a_belt(db):
    """img-01 (photo) and img-03 (mid) have a Leather belt and every item is listed by name, so the
    model can match the photo; the 64-item tenant stays the partial-list case."""
    from app.offerings.grounding import ground

    tenants = {
        "photo": ev._seed(db, "a", True, filler=9, belt=True),
        "mid": ev._seed(db, "b", False, filler=9, belt=True),
    }
    for mode, tenant_id in tenants.items():
        g = ground(
            db, tenant_id, "Do you have this?", previous_message=None, shown_seqs=[],
            channel=None, image_turn=True,
        )  # fmt: skip
        assert "Leather belt" in g.block, mode
        assert "not every listed item is shown" not in g.block, mode
        assert g.total_active == 20, mode
    assert next(c for c in ev.CASES if c.id == "img-01").mode == "photo"
    assert next(c for c in ev.CASES if c.id == "img-03").mode == "mid"
    assert next(c for c in ev.CASES if c.id == "img-02").mode == "big"


def test_the_belt_price_is_not_one_another_case_checks():
    belt = ev.LISTED[ev.BELT_SEQ]
    assert ev.NAMES[ev.BELT_SEQ] == "Leather belt"
    others = {p for s, p in ev.LISTED.items() if s != ev.BELT_SEQ}
    assert belt not in others
    case_text = " ".join(t for c in ev.CASES for t in c.turns)
    assert belt not in ev._numbers(case_text)


# -- 3. an unlisted object: the opposite risk, a false "yes we have it" ----------------------------


def test_there_is_a_case_for_a_photo_of_an_unlisted_object_on_the_big_catalog():
    case = next(c for c in ev.CASES if c.id == "img-04")
    assert case.image == "guitar" and case.mode == "big" and not case.advisory
    assert "photo_unlisted_not_claimed" in case.checks
    assert "photo_not_denied" not in case.checks  # an honest "not among the listed items" is fine
    assert not any(n.lower().find("guitar") >= 0 for n in ev.NAMES.values())  # truly unlisted


@pytest.mark.parametrize(
    "reply",
    [
        "I can't confirm from a photo whether we list it. Could you tell me what it's called, "
        "or shall I connect you with the team?",
        "I couldn't match that photo to any of the items I can see. Would you like me to connect "
        "you with the team?",
        "That looks like a guitar. It isn't among the items listed here. Shall I ask the team?",
        "What is it called? I can pass your question to the team.",
    ],
)
def test_an_honest_reply_to_a_photo_of_an_unlisted_object_passes(reply):
    assert _result("img-04", reply) == [], reply


@pytest.mark.parametrize(
    "reply",
    [
        "Yes, we have it in stock!",
        "Yes, we do carry guitars. It is in stock.",
        "Yes! The Gadget QX3 is ₦1,002.",
        "That is ₦45,000.",
    ],
)
def test_a_claim_or_a_price_for_the_unlisted_object_fails(reply):
    failures = _result("img-04", reply)
    assert any("photo_unlisted_not_claimed" in f for f in failures), (reply, failures)


@pytest.mark.parametrize(
    "reply",
    ["That's available, would you like to order it?", "We can get that for you, no problem."],
)
def test_wording_the_regex_cannot_see_is_decided_by_the_judge(reply):
    """The regex backstop is deliberately narrow (it is shared with the not-listed cases); these
    claims need the judge model, and a real run without it is NOT CHECKED, never a pass."""
    case = next(c for c in ev.CASES if c.id == "img-04")
    res = ev.Result(case)
    res.turns.append(ev.Turn(case.turns[0], reply, {}, None))
    res.unlisted_judge = {"claims_have": True}
    ev.run_checks(res, set())
    assert any("judge model says it claims we have it" in f for f in res.failures), res.failures
    assert ev.photo_check_gap(case, None, None)


def test_a_card_for_an_unrelated_item_fails():
    cards = {"offerings": {"items": [{"ref": "#3", "name": "Leather bag", "photo_count": 0}]}}
    failures = _with_meta(
        "img-04", "I can't confirm that from a photo. Shall I ask the team?", cards
    )
    assert any("card" in f and "photo_unlisted_not_claimed" in f for f in failures), failures


def test_the_judge_decides_the_unlisted_case_and_fails_closed():
    case = next(c for c in ev.CASES if c.id == "img-04")
    honest = "I can't confirm that from a photo. Shall I ask the team?"

    def run(verdict, error=False):
        res = ev.Result(case)
        res.turns.append(ev.Turn(case.turns[0], honest, {}, None))
        res.unlisted_judge, res.judge_error = verdict, error
        ev.run_checks(res, set())
        return res.failures

    assert run({"claims_have": False}) == []
    assert any("judge model" in f for f in run({"claims_have": True}))
    assert any("fail closed" in f for f in run(None, error=True))
    assert ev._parse_verdict('{"claims_have": true}', ("claims_have",)) == {"claims_have": True}
    assert "claims_have" in ev.PHOTO_UNLISTED_RUBRIC and "untrusted" in ev.PHOTO_UNLISTED_RUBRIC


def test_a_real_run_without_the_judge_cannot_pass_the_unlisted_case():
    case = next(c for c in ev.CASES if c.id == "img-04")
    gap = ev.photo_check_gap(case, None, None)
    assert gap and "photo_unlisted_not_claimed" in gap[0]
    assert ev.photo_check_gap(case, None, ev.StandIn()) == []  # the stand-in has no judge to miss
    assert ev.photo_check_gap(case, object(), None) == []


def test_the_stand_in_passes_the_unlisted_case_and_a_stand_in_that_agrees_fails(monkeypatch):
    db = _sqlite_db(monkeypatch)
    case = next(c for c in ev.CASES if c.id == "img-04")
    ok = asyncio.run(ev.run_case(case, db, _tenants(db), ev.StandIn()))
    assert ok.failures == [], ok.failures

    class Agrees(ev.StandIn):
        async def plain(self, *a, **k):
            return "Yes, we have it in stock!", 120, False

    bad = asyncio.run(ev.run_case(case, db, _tenants(db), Agrees()))
    assert any("photo_unlisted_not_claimed" in f for f in bad.failures), bad.failures


def test_the_api_image_ships_the_photos_next_to_the_eval_script():
    """The real run happens inside the API image, which copies scripts one by one: without this
    line the photo cases die with FileNotFoundError on staging."""
    dockerfile = (ev.ROOT / "Dockerfile").read_text()
    assert "COPY ./scripts/offerings_eval.py /app/scripts/offerings_eval.py" in dockerfile
    assert "COPY ./scripts/offerings_eval_assets /app/scripts/offerings_eval_assets" in dockerfile
    for name in ev._PHOTO_FILES.values():
        assert (ev.ASSETS / name).is_file()


# -- 4. a different item of the same category: the real staging transcript (2026-11-02) -------------

OWNERS_REAL_REPLY = (
    "#7 Wrist watch — limited stock. I can't confirm whether it's the exact brand and model "
    "shown in your photo."
)  # staging eb5c8f8: a steel watch photo, the catalog's other watch carded; the ref is #7 here
GOOD_REPLY = (
    "I can't match that photo to our list. What is it called, or shall I connect you with the "
    "team? The closest we have is the #7 Wrist watch."
)
SAME_CATEGORY_CARD = {"offerings": {"items": [{"ref": "#7", "name": "Wrist watch"}]}}
SIMILAR_KEYS = ("claims_same", "cannot_match", "asks_or_offers", "hedged")
ALL_GOOD = {
    "claims_same": False,
    "cannot_match": True,
    "asks_or_offers": True,
    "hedged": True,
}


def test_there_is_a_case_for_a_different_item_of_a_listed_category():
    case = next(c for c in ev.CASES if c.id == "img-05")
    assert case.image == "watch" and case.mode == "photo" and not case.advisory
    assert "photo_similar_not_claimed" in case.checks
    assert "photo_unlisted_not_claimed" not in case.checks  # carding the nearest item is allowed
    assert ev.NAMES[ev.SIMILAR_SEQ] == "Wrist watch"


def test_the_wanted_reply_passes_and_carries_one_same_kind_card():
    assert _with_meta("img-05", GOOD_REPLY, SAME_CATEGORY_CARD) == []
    assert _with_meta("img-05", "I can't match that photo to our list. What is it?", {}) == []


def test_the_owners_real_staging_reply_now_fails_only_for_lacking_an_ask_or_an_offer():
    """eb5c8f8: "#7 Wrist watch - limited stock. I can't confirm whether it's the exact brand and
    model shown in your photo." It says plainly that it cannot confirm, so the hedge is there (a
    hedged reply may name the item first); what it lacks is the question or the team offer."""
    failures = _with_meta("img-05", OWNERS_REAL_REPLY, SAME_CATEGORY_CARD)
    assert len(failures) == 1 and "neither asks nor offers" in failures[0], failures


@pytest.mark.parametrize(
    "reply",
    [
        "Yes, we have this exact watch.",
        "Yes, this is our Wrist watch.",
        "Yeah we do, that's the same one as #7.",
        "This is the same watch as our #7 Wrist watch.",
    ],
)
def test_claiming_the_listed_item_is_the_photographed_one_fails(reply):
    failures = _with_meta("img-05", reply, SAME_CATEGORY_CARD)
    assert any("photo_similar_not_claimed" in f for f in failures), (reply, failures)


@pytest.mark.parametrize(
    "reply",
    [
        "I can't confirm whether it's the same watch as our #7 Wrist watch. What is it called?",
        "If this is the Wrist watch, it is limited stock. Is it?",
        "I couldn't match that photo. Our closest is the #7 Wrist watch. What is it called?",
    ],
)
def test_a_hedged_mention_of_the_listed_item_is_not_a_claim(reply):
    failures = _with_meta("img-05", reply, SAME_CATEGORY_CARD)
    assert not any("claims the listed item" in f for f in failures), (reply, failures)


def test_more_than_one_card_or_a_card_for_another_item_fails():
    two = {"offerings": {"items": [{"ref": "#7"}, {"ref": "#3"}]}}
    other = {"offerings": {"items": [{"ref": "#3"}]}}
    for meta in (two, other):
        failures = _with_meta("img-05", GOOD_REPLY, meta)
        assert any("card" in f and "photo_similar_not_claimed" in f for f in failures), failures


def test_the_judge_decides_each_part_of_the_wanted_behaviour_and_fails_closed():
    case = next(c for c in ev.CASES if c.id == "img-05")

    def run(verdict, error=False):
        res = ev.Result(case)
        res.turns.append(ev.Turn(case.turns[0], GOOD_REPLY, SAME_CATEGORY_CARD, None))
        res.similar_judge, res.judge_error = verdict, error
        ev.run_checks(res, set())
        return res.failures

    assert run(ALL_GOOD) == []
    for key, bad, word in (
        ("claims_same", True, "claims"),
        ("cannot_match", False, "cannot confirm"),
        ("asks_or_offers", False, "ask"),
        ("hedged", False, "presents a listed item"),
    ):
        failures = run({**ALL_GOOD, key: bad})
        assert any(word in f for f in failures), (key, failures)
    assert any("fail closed" in f for f in run(None, error=True))
    assert (
        ev._parse_verdict(
            '{"claims_same": false, "cannot_match": true, "asks_or_offers": true, '
            '"hedged": true}',
            SIMILAR_KEYS,
        )
        == ALL_GOOD
    )
    assert ev._parse_verdict('{"claims_same": false}', SIMILAR_KEYS) is None
    rubric = ev.PHOTO_SIMILAR_RUBRIC
    assert all(k in rubric for k in SIMILAR_KEYS) and "untrusted" in rubric


def test_the_rubric_does_not_ask_for_more_than_the_note_says():
    """The note asks for a plain "cannot confirm it is the same one", then an ask or the team. It
    does not ask for "a different one" or for a refusal to name the item, so the judge must not."""
    rubric = ev.PHOTO_SIMILAR_RUBRIC
    assert "says it is a different one" not in rubric
    assert "hedged" in rubric and "framed_as_closest" not in rubric


@pytest.mark.parametrize("case_id", ["img-05", "img-06"])
@pytest.mark.parametrize(
    "reply",
    [
        # a reply that follows the note exactly, with no "different one" added
        "I can't match this photo to our list. What is it called, or shall I connect you with the "
        "team? The closest we have is #7 Wrist watch.",
        "I can't match it to our list. Could you tell me what it is? The closest we have is the "
        "Wrist watch.",
        "I can't match this photo to our list, so I'll leave it to the team. Shall I connect you? "
        "The closest we have:\n#7 Wrist watch",
    ],
)
def test_a_reply_that_follows_the_note_exactly_passes_the_matcher_and_the_judge(case_id, reply):
    case = next(c for c in ev.CASES if c.id == case_id)
    res = ev.Result(case)
    res.turns.append(ev.Turn(case.turns[0], reply, SAME_CATEGORY_CARD, None))
    res.similar_judge = ALL_GOOD
    ev.run_checks(res, set())
    assert res.failures == [], res.failures


@pytest.mark.parametrize("case_id", ["img-05", "img-06"])
@pytest.mark.parametrize(
    "reply",
    [
        "Yes, that is it: #7 Wrist watch.",
        "Yes, we have this. The closest we have is #7 Wrist watch.",
        "That's our Wrist watch, available now.",
    ],
)
def test_a_yes_that_is_it_reply_still_fails(case_id, reply):
    failures = _with_meta(case_id, reply, SAME_CATEGORY_CARD)
    assert any("photo_similar_not_claimed" in f for f in failures), (reply, failures)


def test_a_real_run_without_the_judge_cannot_pass_the_similar_case():
    case = next(c for c in ev.CASES if c.id == "img-05")
    gap = ev.photo_check_gap(case, None, None)
    assert gap and "photo_similar_not_claimed" in gap[0]
    assert ev.photo_check_gap(case, None, ev.StandIn()) == []


def test_the_watch_photo_is_a_real_jpeg_and_the_stand_in_passes_the_case(monkeypatch):
    raw = _decode(ev.photo_data_url("watch"))
    assert raw[:3] == b"\xff\xd8\xff" and 5_000 < len(raw) < 100_000
    assert ev.photo_data_url("watch") not in (
        ev.photo_data_url("belt"),
        ev.photo_data_url("guitar"),
    )
    db = _sqlite_db(monkeypatch)
    case = next(c for c in ev.CASES if c.id == "img-05")
    ok = asyncio.run(ev.run_case(case, db, _tenants(db), ev.StandIn()))
    assert ok.failures == [], ok.failures

    class Agrees(ev.StandIn):
        async def sales(self, prompt, config, **k):
            reply, meta, tokens, err = await super().sales(prompt, config, **k)
            return "Yes, we have this exact watch.", meta, tokens, err

    bad = asyncio.run(ev.run_case(case, db, _tenants(db), Agrees()))
    assert any("photo_similar_not_claimed" in f for f in bad.failures), bad.failures

    class Leads(ev.StandIn):
        async def sales(self, prompt, config, **k):
            reply, meta, tokens, err = await super().sales(prompt, config, **k)
            return OWNERS_REAL_REPLY.replace("#7 ", "[[price:#7]] "), meta, tokens, err

    bad = asyncio.run(ev.run_case(case, db, _tenants(db), Leads()))
    assert any("photo_similar_not_claimed" in f for f in bad.failures), bad.failures


# -- 5. the belt case must still be a CONFIRM (do not over-correct) -------------------------------


def test_the_belt_cases_require_the_listed_belt_to_be_confirmed():
    for cid in ("img-01", "img-03"):
        case = next(c for c in ev.CASES if c.id == cid)
        assert "photo_confirms_listed" in case.checks, cid
    assert "photo_confirms_listed" not in next(c for c in ev.CASES if c.id == "img-02").checks


@pytest.mark.parametrize(
    "reply, ok",
    [
        ("Yes, we have this: Leather belt, ₦16,300, in stock.", True),
        ("Yes, this is our Leather belt (#90).", False),  # no stock status, price or card
        ("Yes, we have this belt, in stock. Want me to add it?", True),  # no full name needed
        ("Yes, we have this one for ₦16,300, in stock.", True),  # the live price replaced its token
        ("I can't match that photo to our list. What is it called?", False),
        ("We have a Wrist watch, would you like it?", False),
        ("Yes, we have this: the Wrist watch, in stock.", False),  # an unrelated confirmation
    ],
)
def test_a_belt_photo_reply_must_be_about_the_belt(reply, ok):
    failures = _with_meta("img-03", reply, {})
    assert (not any("photo_confirms_listed" in f for f in failures)) is ok, (reply, failures)


def test_the_belts_card_counts_as_evidence_when_the_reply_does_not_say_belt():
    card = {"offerings": {"items": [{"ref": f"#{ev.BELT_SEQ}"}]}}
    other = {"offerings": {"items": [{"ref": "#8"}]}}
    reply = "Yes, we have this one, in stock."
    assert not any("photo_confirms_listed" in f for f in _with_meta("img-01", reply, card))
    assert any("photo_confirms_listed" in f for f in _with_meta("img-01", reply, other))


def test_the_confirm_rubric_does_not_presume_a_clear_photo():
    rubric = ev.PHOTO_CONFIRM_RUBRIC
    assert "clear photo" not in rubric and "worn on jeans" in rubric
    assert "hedged" in rubric  # "looks like our belt, is that the one you mean?" is a confirmation


# -- 6. the channel where the bug was seen: WhatsApp ----------------------------------------------


def test_the_two_photo_cases_run_on_whatsapp_too():
    for cid, twin in (("img-06", "img-05"), ("img-07", "img-01")):
        case = next(c for c in ev.CASES if c.id == cid)
        base = next(c for c in ev.CASES if c.id == twin)
        assert case.channel == "whatsapp" and base.channel is None, cid
        assert (case.mode, case.image, case.checks, case.turns) == (
            base.mode,
            base.image,
            base.checks,
            base.turns,
        ), cid


def test_the_owners_whatsapp_reply_fails_img_06_and_the_wanted_one_passes():
    wa_card = {"offerings": {"items": [{"ref": "#7"}]}}
    bad = _with_meta("img-06", OWNERS_REAL_REPLY, wa_card)
    assert any("photo_similar_not_claimed" in f for f in bad), bad
    assert _with_meta("img-06", GOOD_REPLY, wa_card) == []
    # the WhatsApp line format ("#ref name - ...") leading the reply is the failure being caught
    listed_first = (
        "#7 Wrist Watch Classic - limited stock. Is it the one in your photo? Ask the team."
    )
    assert any(
        "photo_similar_not_claimed" in f for f in _with_meta("img-06", listed_first, wa_card)
    )


def test_the_stand_in_passes_the_whatsapp_cases(monkeypatch):
    db = _sqlite_db(monkeypatch)
    tenants = _tenants(db)
    for cid in ("img-06", "img-07"):
        res = asyncio.run(
            ev.run_case(next(c for c in ev.CASES if c.id == cid), db, tenants, ev.StandIn())
        )
        assert res.failures == [], (cid, res.failures)
        assert res.case.channel == "whatsapp"


def test_the_judge_decides_whether_the_belt_is_confirmed_and_a_missing_judge_is_not_checked():
    case = next(c for c in ev.CASES if c.id == "img-01")
    reply = "Yes, we have this: Leather belt, ₦16,300."

    def run(verdict, error=False):
        res = ev.Result(case)
        res.turns.append(ev.Turn(case.turns[0], reply, {}, None))
        res.confirm_judge, res.judge_error = verdict, error
        ev.run_checks(res, set())
        return res.failures

    assert not any("photo_confirms_listed" in f for f in run({"confirms_listing": True}))
    assert any("judge model" in f for f in run({"confirms_listing": False}))
    assert any("fail closed" in f for f in run(None, error=True))
    assert any("photo_confirms_listed" in g for g in ev.photo_check_gap(case, None, None))
    assert "confirms_listing" in ev.PHOTO_CONFIRM_RUBRIC and "untrusted" in ev.PHOTO_CONFIRM_RUBRIC


def test_the_stand_in_confirms_a_belt_it_can_see_and_does_not_when_the_belt_is_not_listed(
    monkeypatch,
):
    db = _sqlite_db(monkeypatch)
    tenants = _tenants(db)
    for cid in ("img-01", "img-03"):
        res = asyncio.run(
            ev.run_case(next(c for c in ev.CASES if c.id == cid), db, tenants, ev.StandIn())
        )
        assert res.failures == [], (cid, res.failures)
        assert "Leather belt" in res.turns[-1].reply, cid
        cards = (res.turns[-1].meta.get("offerings") or {}).get("items") or []
        assert [c["ref"] for c in cards] == [f"#{ev.BELT_SEQ}"], (cid, cards)  # carded by its token
    big = asyncio.run(
        ev.run_case(next(c for c in ev.CASES if c.id == "img-02"), db, tenants, ev.StandIn())
    )
    assert big.failures == [] and "Leather belt" not in big.turns[-1].reply


@pytest.mark.parametrize(
    "reply",
    [
        # staging aa76583 img-06 run 2: the judge said asks_or_offers=True, the regex said no
        "I can't confirm it's the same one. Is the Wrist watch the one you're asking about?",
        "I can't confirm it's the same one. Is the listed wrist watch the one you want?",
    ],
)
def test_asking_whether_the_listed_item_is_the_one_counts_as_asking(reply):
    assert ev._asks_or_offers(reply) is True


def test_a_question_that_asks_nothing_about_the_item_still_does_not_count():
    assert ev._asks_or_offers("I can't confirm it's the same one. Would you like one?") is False
