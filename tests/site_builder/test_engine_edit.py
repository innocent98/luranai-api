"""T5: chat edits as patches, going back, stale heads, what the model is shown."""

import pytest

from app.core.config import settings
from app.site_builder.bundle.scan import scan_bundle
from app.site_builder.engine.edit import (
    RestoreIntent,
    detect_restore_intent,
    edit_bundle,
    edit_messages,
)
from app.site_builder.engine.types import (
    CLAIMS_NOT_GROUNDED,
    SITE_CHANGED,
    GenerationFailed,
    UNSAFE_OUTPUT,
)
from tests.site_builder.engine_helpers import MemoryStore, brief, corpus, edit_answer, run_with


def store() -> MemoryStore:
    return MemoryStore(corpus("portfolio-developer"))


def test_an_edit_replaces_only_the_section_asked_for_and_saves_one_version():
    st = store()
    site = st.head()[1]
    target = site.pages[0].sections[0]
    run, fake, sink = run_with(
        edit_answer(
            f"@@replace id={target.id}", "<h1>New headline</h1>", reply="Changed the headline."
        )
    )
    out = edit_bundle(brief(), st, run, "make the headline shorter", {"page": "/", "id": target.id})
    assert out.kind == "edited" and len(st.saves) == 1 and len(st.versions_) == 2
    new = st.head()[1]
    assert new.pages[0].sections[0].html.strip() == "<h1>New headline</h1>"
    assert new.pages[0].sections[1:] == site.pages[0].sections[1:]
    assert new.css == site.css and new.js == site.js and new.layout == site.layout
    assert [e["type"] for e in sink.events][-2:] == ["section_ready", "version_saved"]
    assert sink.text() == "Changed the headline."
    assert sink.events[-1]["number"] == 2
    assert scan_bundle(new) == []


def test_the_whole_small_site_is_sent_and_cached_with_the_selected_section_named():
    st = store()
    target = st.head()[1].pages[0].sections[0]
    msgs = edit_messages(brief(), st.head()[1], "darker please", {"page": "/", "id": target.id})
    assert msgs[0]["role"] == "system" and msgs[0]["cache"] is True
    assert msgs[1]["cache"] is True and "[outline]" not in msgs[1]["content"]
    assert f"id={target.id}" in msgs[1]["content"]
    assert target.id in msgs[2]["content"] and "cache" not in msgs[2]


def test_a_large_site_is_sent_as_an_outline_with_the_selected_section_and_its_neighbours(
    monkeypatch,
):
    monkeypatch.setattr(settings, "SITE_ENGINE_WHOLE_BUNDLE_TOKENS", 200)
    site = corpus("law-firm")
    sections = [s for s in site.pages[0].sections]
    assert len(sections) >= 3
    mid = sections[1]
    msgs = edit_messages(brief(), site, "change this", {"page": "/", "id": mid.id})
    body = msgs[1]["content"]
    assert "[outline]" in body
    for near in sections[:3]:
        assert f"@@section id={near.id}" in body
    far = [s for s in sections[3:] if f"@@section id={s.id}" not in body]
    assert far, "the sections away from the selection must be outlined, not sent in full"


def test_a_stale_selection_is_ignored():
    site = corpus("portfolio-developer")
    msgs = edit_messages(brief(), site, "x", None)
    assert "clicked the section" not in msgs[2]["content"]
    st = store()
    run, fake, _ = run_with(edit_answer("@@css_append", ".a{color:#111}"))
    edit_bundle(brief(), st, run, "tweak", {"page": "/nope", "id": "ghost"})
    assert "clicked the section" not in fake.calls[0]["messages"][-1]["content"]


def test_a_reply_without_edits_is_an_answer_nothing_is_saved_and_it_is_free():
    st = store()
    run, fake, sink = run_with("@@reply\nWhich section do you mean?\n@@end\n")
    out = edit_bundle(brief(), st, run, "make it pop", None)
    assert out.kind == "declined" and len(st.versions_) == 1 and st.saves == []
    assert sink.text() == "Which section do you mean?"
    assert "version_saved" not in sink.types()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("go back", RestoreIntent(None)),
        ("Go back to version 3", RestoreIntent(3)),
        ("please undo that", RestoreIntent(None)),
        ("undo", RestoreIntent(None)),
        ("revert to v2", RestoreIntent(2)),
        ("can you restore version 12?", RestoreIntent(12)),
        ("roll back", RestoreIntent(None)),
        ("add a go back button to the menu", None),
        ("go back to the old menu layout and make the buttons green", None),
        ("make the logo bigger", None),
        ("undo " + "x" * 200, None),
    ],
)
def test_the_go_back_intent(text, expected):
    assert detect_restore_intent(text) == expected


def test_go_back_restores_the_previous_version_without_calling_the_model():
    st = store()
    first_id = st.versions_[0][0]
    st.save(corpus("law-firm", clean_js=True), st.head()[0], note="", summary=None)
    run, fake, sink = run_with("never used")
    out = edit_bundle(brief(), st, run, "go back", None)
    assert out.kind == "restored" and fake.calls == []
    assert st.restores == [first_id]
    assert st.head()[1] == st.versions_[0][1]  # the restored copy is the new head, history is kept
    assert len(st.versions_) == 3
    assert sink.types()[-1] == "version_saved" and run.usd == 0


def test_go_back_to_a_numbered_version_and_to_nothing():
    st = store()
    st.save(corpus("law-firm", clean_js=True), st.head()[0], note="", summary=None)
    st.save(corpus("store-fashion", clean_js=True), st.head()[0], note="", summary=None)
    run, fake, _ = run_with("never used")
    edit_bundle(brief(), st, run, "go back to version 1", None)
    assert st.restores == [st.versions_[0][0]] and fake.calls == []
    # with only the head there is nothing to go back to: the model is asked instead
    only = store()
    run, fake, _ = run_with("@@reply\nThere is nothing earlier to go back to.\n@@end\n")
    out = edit_bundle(brief(), only, run, "go back", None)
    assert out.kind == "declined" and len(fake.calls) == 1


def test_a_head_that_moved_under_an_untouched_section_keeps_the_edit_with_no_second_model_call():
    st = store()
    site = st.head()[1]
    first, second = site.pages[0].sections[0], site.pages[0].sections[1]
    # someone else changes the second section while the model works on the first
    other = site.model_copy(deep=True)
    other.pages[0].sections[1].html = "<p>Someone else's change</p>"
    st.moves.append(other)
    run, fake, _ = run_with(edit_answer(f"@@replace id={first.id}", "<h1>Mine</h1>"))
    out = edit_bundle(brief(), st, run, "new headline", None)
    assert out.kind == "edited" and len(fake.calls) == 1
    head = st.head()[1]
    assert head.pages[0].sections[0].html.strip() == "<h1>Mine</h1>"
    assert head.pages[0].sections[1].html == "<p>Someone else's change</p>"
    assert second.id == head.pages[0].sections[1].id


def test_a_head_that_moved_under_the_same_section_asks_the_model_again_on_the_new_head():
    st = store()
    site = st.head()[1]
    first = site.pages[0].sections[0]
    other = site.model_copy(deep=True)
    other.pages[0].sections[0].html = "<h1>Their headline</h1>"
    st.moves.append(other)
    run, fake, _ = run_with(
        edit_answer(f"@@replace id={first.id}", "<h1>Mine</h1>"),
        edit_answer(f"@@replace id={first.id}", "<h1>Mine, after theirs</h1>"),
    )
    out = edit_bundle(brief(), st, run, "new headline", None)
    assert out.kind == "edited" and len(fake.calls) == 2
    assert "Their headline" in fake.calls[1]["messages"][1]["content"]  # shown the new head
    assert st.head()[1].pages[0].sections[0].html.strip() == "<h1>Mine, after theirs</h1>"


def test_a_head_that_keeps_moving_ends_in_site_changed():
    st = store()
    site = st.head()[1]
    first = site.pages[0].sections[0]
    a, b = site.model_copy(deep=True), site.model_copy(deep=True)
    a.pages[0].sections[0].html = "<h1>A</h1>"
    b.pages[0].sections[0].html = "<h1>B</h1>"
    st.moves.extend([a, b])
    run, fake, _ = run_with(
        edit_answer(f"@@replace id={first.id}", "<h1>1</h1>"),
        edit_answer(f"@@replace id={first.id}", "<h1>2</h1>"),
    )
    with pytest.raises(Exception) as err:
        edit_bundle(brief(), st, run, "headline", None)
    assert getattr(err.value, "code", "") == "site_changed"
    assert len(fake.calls) == 2


def test_an_edit_that_would_make_the_site_unsafe_is_repaired_once_then_refused():
    st = store()
    first = st.head()[1].pages[0].sections[0]
    bad = edit_answer(f"@@replace id={first.id}", '<form><input type="password" name="pw"></form>')
    run, fake, _ = run_with(bad, bad)
    with pytest.raises(GenerationFailed) as err:
        edit_bundle(brief(), st, run, "add a bank login form", None)
    assert err.value.code == UNSAFE_OUTPUT and len(fake.calls) == 2
    assert len(st.versions_) == 1 and run.meter.calls == 2  # nothing saved, both calls metered


def test_an_edit_that_invents_a_fact_is_refused_but_an_old_unrelated_claim_does_not_block():
    st = store()
    first = st.head()[1].pages[0].sections[0]
    bad = edit_answer(
        f"@@replace id={first.id}", "<p>Rated 4.9 stars by 1,200 customers. Call 0803 555 0199</p>"
    )
    run, fake, _ = run_with(bad, bad)
    with pytest.raises(GenerationFailed) as err:
        edit_bundle(brief(), st, run, "add social proof", None)
    assert err.value.code == CLAIMS_NOT_GROUNDED
    # a site that already carried a claim from earlier is not blamed for it on an unrelated edit
    site = st.head()[1].model_copy(deep=True)
    site.pages[0].sections[0].html = "<p>Call 0803 555 0199</p>"
    st2 = MemoryStore(site)
    run, fake, _ = run_with(edit_answer("@@css_append", ".x{color:#222}"))
    out = edit_bundle(brief(), st2, run, "make text darker", None)
    assert out.kind == "edited"


def test_the_repair_of_an_edit_is_the_same_request_with_the_problems_listed():
    st = store()
    first = st.head()[1].pages[0].sections[0]
    bad = edit_answer(f"@@replace id={first.id}", '<form><input type="password" name="pw"></form>')
    good = edit_answer(f"@@replace id={first.id}", "<p>Contact us on WhatsApp.</p>")
    run, fake, _ = run_with(bad, good)
    out = edit_bundle(brief(), st, run, "add a login", None)
    assert out.kind == "edited" and len(fake.calls) == 2
    note = fake.calls[1]["messages"][-1]["content"]
    assert "password" in note.lower() and "could not be applied" in note


def test_an_edit_with_no_ai_built_draft_says_so():
    run, fake, _ = run_with("never used")
    with pytest.raises(GenerationFailed) as err:
        edit_bundle(brief(), MemoryStore(), run, "make it blue", None)
    assert err.value.code == "edit_not_applicable" and fake.calls == []


def test_a_provider_refusal_on_an_edit_is_an_answer_not_a_failure_and_costs_one_call():
    from tests.site_builder.engine_helpers import response

    st = store()
    run, fake, sink = run_with(response("", finish="refusal"))
    out = edit_bundle(brief(), st, run, "add a page where people type their card PIN", None)
    assert out.kind == "declined" and len(fake.calls) == 1 and len(st.versions_) == 1
    assert "passwords" in sink.text()
