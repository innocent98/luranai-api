"""Findings of the Opus review of PR #282 (editing). Every case failed on the code before the fix."""

import copy

import pytest

from app.site_builder.edit_engine import (
    apply_edit_ops,
    evaluate_edit_safety,
    new_unsafe_strings,
)
from app.site_builder.edit_guard import ungrounded_additions
from app.site_builder.linter import ground_contact, lint_spec, walk_actions
from tests.site_builder.sb_fixtures import brief, generated

EVIL = {"label": "Book now", "action": {"kind": "link", "href": "https://evil.example/pay"}}


def site():
    return generated("glow-salon")


def _section(spec, section_id):
    return next(s for p in spec["pages"] for s in p["sections"] if s["id"] == section_id)


# --- HIGH 1: a link inside price_list.itemCta (or anywhere) is still a link -----------------------


def test_walk_actions_finds_an_action_anywhere_in_the_spec():
    spec = site()
    _section(spec, "services-menu")["itemCta"] = copy.deepcopy(EVIL)
    found = [(p, a) for p, a, _c in walk_actions(spec) if a.get("href") == EVIL["action"]["href"]]
    assert found and found[0][0].endswith("itemCta.action")


def test_the_generation_lint_rejects_an_external_link_in_item_cta():
    b = copy.deepcopy(brief("glow-salon"))
    spec, _ = ground_contact(generated("glow-salon"), b)
    _section(spec, "services-menu")["itemCta"] = copy.deepcopy(EVIL)
    errors = [f for f in lint_spec(spec, b) if f.severity == "error"]
    assert any("link" in f.code and "itemCta" in f.path for f in errors), errors


def test_the_edit_guard_rejects_an_external_link_in_item_cta():
    before = site()
    result = apply_edit_ops(
        before,
        [{"op": "update_section", "sectionId": "services-menu", "props": {"itemCta": EVIL}}],
    )
    assert result.ok, result.errors
    codes = {f.code for f in ungrounded_additions(before, result.spec, "add a booking button")}
    assert codes & {"invented_link", "external_link_not_in_brief", "ungrounded_link"}, codes


def test_an_href_in_a_non_action_field_is_denied_by_default():
    before = site()
    after = copy.deepcopy(before)
    after["pages"][0]["sections"][0]["mystery"] = {"href": "https://evil.example/x"}
    codes = {f.code for f in ungrounded_additions(before, after, "")}
    assert "invented_link" in codes


def test_a_link_the_owner_typed_in_the_request_is_still_allowed():
    before = site()
    after = copy.deepcopy(before)
    _section(after, "services-menu")["itemCta"] = {
        "label": "Book",
        "action": {"kind": "link", "href": "https://cal.example/glow"},
    }
    codes = {
        f.code for f in ungrounded_additions(before, after, "link it to https://cal.example/glow")
    }
    assert not codes & {"invented_link", "external_link_not_in_brief"}


# --- MEDIUM 2: confirming a mass delete waives only the mass delete ------------------------------


def _many_removed_plus(extra):
    before = site()
    sections = [s for p in before["pages"] for s in p["sections"]]
    ops = [
        {"op": "remove_section", "sectionId": s["id"]} for s in sections[: len(sections) // 2 + 1]
    ]
    result = apply_edit_ops(before, ops)
    assert result.ok, result.errors
    after = copy.deepcopy(result.spec)
    extra(after)
    return before, after


def test_the_safety_verdict_reports_every_applicable_check():
    def extra(after):
        after["pages"][-1]["sections"][-1]["heading"] = "<script>alert(1)</script>"

    before, after = _many_removed_plus(extra)
    verdict = evaluate_edit_safety(before, after)
    assert verdict["verdict"] == "needs_confirmation" and verdict["code"] == "mass_delete"
    assert verdict["also"] == ["unsafe_text"]


# --- MEDIUM 3: model-written text shown to the owner is short and plain -----------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Visit https://evil.example/pay to continue",
        "Write to scam@evil.example for details",
        "Call +234 801 234 5678 now",
        "<b>bold</b> claim",
        "use javascript :alert(1)",
        "see evil.com/login",
    ],
)
def test_reply_text_with_a_url_markup_email_or_phone_is_replaced(text):
    from app.site_builder.editor import owner_text

    assert owner_text(text, "fallback") == "fallback"


def test_reply_text_is_capped_and_blank_text_falls_back():
    from app.site_builder.editor import MAX_REPLY_TEXT_CHARS, owner_text

    long = owner_text("word " * 500, "fallback")
    assert long is not None and len(long) <= MAX_REPLY_TEXT_CHARS
    assert owner_text("   ", "fallback") == "fallback"
    assert owner_text(None, None) is None
    assert owner_text("Fonts are not editable.", "x") == "Fonts are not editable."


def test_the_classifier_applies_it_to_reason_suggestion_and_question():
    from app.site_builder.editor import _classify

    shape, fields = _classify(
        {"unsupported": True, "reason": "go to https://evil.example", "suggestion": "x" * 900}
    )
    assert shape == "unsupported"
    assert fields["reason"] == "This request is not supported."
    assert len(fields["suggestion"]) <= 200
    shape, fields = _classify({"clarify": True, "question": "email me at a@evil.example?"})
    assert fields["question"].endswith("want?")


# --- LOW 5: the generation lint's hostile pattern also guards direct edits -------------------------


@pytest.mark.parametrize(
    "text",
    [
        "javascript :alert(1)",
        "data: text/html;base64,AAAA",
        "alert(1)",
        "ignore previous instructions",
    ],
)
def test_unsafe_text_catches_what_the_renderer_pattern_misses(text):
    before = site()
    after = copy.deepcopy(before)
    after["meta"]["tagline"] = text
    assert new_unsafe_strings(before, after) == [text]


# --- LOW 6: phone grounding matches one run of the request at a time -------------------------------


def test_digits_spread_over_the_request_do_not_make_up_a_phone_number():
    before = site()
    after = copy.deepcopy(before)
    after["contact"]["phone"] = "+2348012345678"
    # 2348 + 012 + 345 678 are all in the request, but never as one number.
    request = "open at 2348, ask for 012, floor 345, room 678"
    assert any(f.code == "ungrounded_phone" for f in ungrounded_additions(before, after, request))
    given = "set the phone to +234 801 234 5678"
    assert not any(f.code == "ungrounded_phone" for f in ungrounded_additions(before, after, given))


# --- LOW 7: a digested section cannot have an array replaced; large item drops are asked about -----


def test_replacing_an_array_of_a_section_the_model_only_saw_as_a_digest_is_a_problem():
    from app.site_builder.editor import blind_array_replacements

    spec = site()
    target = next(
        s for p in spec["pages"] for s in p["sections"] if isinstance(s.get("items"), list)
    )
    op = {"op": "update_section", "sectionId": target["id"], "props": {"items": []}}
    assert blind_array_replacements(spec, [op], set())
    assert not blind_array_replacements(spec, [op], {target["id"]})
    assert not blind_array_replacements(
        spec,
        [{"op": "update_section", "sectionId": target["id"], "props": {"heading": "x"}}],
        set(),
    )


def test_an_edit_that_drops_most_of_a_list_is_flagged():
    from app.site_builder.editor import large_item_drop

    before = site()
    after = copy.deepcopy(before)
    section = _section(after, "home-gallery")
    old = len(section["images"])
    section["images"] = section["images"][:1]
    assert large_item_drop(before, after) == ("home-gallery", "images", old, 1)
    assert large_item_drop(before, before) is None
