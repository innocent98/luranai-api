"""Design quality (stream Q3): the playbooks, the site type, the design guide's shell, the structural
bar (home sections, `<luran-nav>`), the soft improvement pass and the thinking effort."""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.site_builder import llm
from app.site_builder.cost import Usage, cost_usd, price_for
from app.site_builder.bundle.css_rules import scan_css
from app.site_builder.bundle.html_rules import scan_html
from app.site_builder.bundle.model import validate_bundle
from app.site_builder.engine import design_checks, playbooks
from app.site_builder.engine.build import build_bundle
from app.site_builder.engine.direction import SCHEMA, clean_direction
from app.site_builder.engine.prompts import (
    build_system_prompt,
    build_user_message,
    design_guide,
    improve_message,
)
from app.site_builder.llm import AnthropicClient
from tests.site_builder.bundle_helpers import bundle as bundle_doc
from tests.site_builder.bundle_helpers import page, section
from tests.site_builder.engine_helpers import (
    answer,
    brief,
    corpus,
    direction,
    edit_answer,
    run_with,
)

NAV_HEADER = (
    '<div class="head"><a class="brand" href="/">Ada</a>'
    '<luran-nav label="Menu"><a href="/">Home</a><a href="/menu">Menu</a></luran-nav></div>'
)


ART = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/></svg>'


def site(sections: int, *, nav: bool, art: bool = True):
    doc = bundle_doc(
        pages=[
            page(
                "/",
                [
                    section(
                        f"part-{i}",
                        f"<h2>Part {i}</h2><p>Words {i}.</p>" + (ART if art and i < 3 else ""),
                    )
                    for i in range(sections)
                ],
            )
        ]
    )
    if nav:
        doc["layout"]["header"] = section("site-header", NAV_HEADER)
    built, errors = validate_bundle(doc)
    assert built is not None, errors
    return built


# --- playbooks and the site type ------------------------------------------------------------------------


def test_every_playbook_lays_out_at_least_the_minimum_home_sections():
    assert playbooks.MIN_HOME_SECTIONS >= 6
    for key in playbooks.SITE_TYPES:
        pb = playbooks.playbook(key)
        assert len(pb.home) >= playbooks.MIN_HOME_SECTIONS, key
        assert any(line.startswith("hero:") for line in pb.home), key
        assert any("faq" in line for line in pb.home), key
    # the seven kinds the owner asked for, plus the plain default
    assert {
        "portfolio",
        "ecommerce",
        "organisation",
        "restaurant",
        "agency",
        "event",
        "landing",
    } <= set(playbooks.SITE_TYPES)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("A restaurant in Lekki that sells jollof and suya", "restaurant"),
        ("an online shop for ankara fashion and bags", "ecommerce"),
        ("my photography portfolio", "portfolio"),
        ("website for our church and youth ministry", "organisation"),
        ("a two day tech conference in Abuja", "event"),
        ("a landing page for my mobile app waitlist", "landing"),
        ("law firm, we handle contracts", "agency"),
        ("hello", "general"),
        ("", "general"),
    ],
)
def test_the_site_type_can_be_guessed_from_the_words_when_the_model_does_not_say(text, expected):
    assert playbooks.infer_site_type(text) == expected


def test_the_art_director_chooses_from_the_site_types_and_nothing_else():
    enum = SCHEMA["json_schema"]["schema"]["properties"]["site_type"]["enum"]
    assert enum == list(playbooks.SITE_TYPES)
    assert "site_type" in SCHEMA["json_schema"]["schema"]["required"]
    b = brief("A bakery website")
    assert clean_direction({"site_type": "Restaurant"}, b).site_type == "restaurant"
    assert clean_direction({"site_type": "spaceship"}, brief()).site_type == "general"
    assert (
        clean_direction({"site_type": "spaceship"}, b).site_type == "restaurant"
    )  # guessed: bakery
    assert clean_direction(None, brief("a church website")).site_type == "organisation"


def test_the_playbook_travels_in_the_user_message_and_the_system_prompt_stays_one_block():
    d = direction()
    d.site_type = "restaurant"
    message = build_user_message(brief(), d, "n0nce")
    assert "Site type: restaurant" in message and "at least 6 sections" in message
    assert "<luran-hours>" in message
    assert "Site type" not in build_system_prompt()  # cached once, the same for every site type
    other = direction()
    other.site_type = "portfolio"
    assert build_user_message(brief(), other, "n0nce") != message


# --- the design guide: its shell is real, valid markup ---------------------------------------------------


def _fenced(guide: str) -> list[str]:
    return re.findall(r"```\n(.*?)```", guide, flags=re.S)


def test_the_guide_asks_for_depth_the_nav_part_samples_and_a_real_footer():
    guide = design_guide()
    for phrase in (
        "`<luran-nav>`",
        "AT LEAST 6 sections",
        "data-luran-sample",
        "Sample customer",
        "--lp-nav-bg",
        "foot-grid",
        "The page shell",
        "Page depth",
    ):
        assert phrase in guide, phrase
    assert "4 to 8 sections" not in guide and "leave that section out" not in guide


def test_the_artwork_examples_in_the_guide_pass_the_scan_and_the_guide_asks_for_drawings():
    guide = design_guide()
    assert "# Artwork: you draw it" in guide and "Photographs of real people" in guide
    drawings = [b for b in _fenced(guide) if b.startswith("<svg")]
    assert len(drawings) == 1
    for line in drawings[0].strip().splitlines():
        assert scan_html(f'<section id="x">{line}</section>') == [], line


def test_every_site_type_has_artwork_ideas_in_its_playbook_text():
    for key in playbooks.SITE_TYPES:
        text = playbooks.playbook_text(key)
        assert "\nArtwork: draw" in text, key


def test_the_shell_in_the_guide_passes_the_scan_it_will_be_judged_by():
    blocks = _fenced(design_guide())
    header = next(b for b in blocks if b.startswith("@@header"))
    footer = next(b for b in blocks if b.startswith("@@footer"))
    css = [b for b in blocks if b.startswith((".head", ".foot"))]
    assert len(css) == 2
    for html in (header, footer):
        body = html.split("\n", 1)[1]
        assert scan_html(body) == [], body
    for sheet in css:
        assert scan_css(sheet) == [], sheet


# --- the structural bar ------------------------------------------------------------------------------------


def test_a_thin_site_or_one_with_no_nav_part_falls_short_and_a_good_one_does_not():
    assert design_checks.design_shortfalls(site(6, nav=True)) == []
    thin = design_checks.design_shortfalls(site(3, nav=False))
    assert len(thin) == 2 and "3 sections" in thin[0] and "luran-nav" in thin[1]
    assert design_checks.design_shortfalls(site(7, nav=False)) == [thin[1]]
    no_art = design_checks.design_shortfalls(site(6, nav=True, art=False))
    assert len(no_art) == 1 and "<svg>" in no_art[0] and "Artwork" in no_art[0]
    assert design_checks.design_shortfalls(site(2, nav=True))[0].startswith("The home page has 2")


def test_the_improve_note_lists_each_point_and_asks_for_edit_blocks():
    note = improve_message(["The home page has 3 sections", "The header does not use x"])
    assert "- The home page has 3 sections" in note and "edit blocks" in note


# --- the soft improvement pass -------------------------------------------------------------------------------

ADD = [
    ("steps", "<h2>How it works</h2><ol><li>Tell us what you need</li><li>We reply</li></ol>"),
    ("gallery", '<h2>Gallery</h2><img data-slot="gallery-1" alt="The shop">'),
    (
        "questions",
        "<h2>Questions</h2><details><summary>How do I order?</summary><p>Message us.</p></details>",
    ),
    ("closing", '<h2>Ready when you are</h2><p><a href="/menu">See the menu</a></p>'),
]


def improvement(reply: str = "Improved.") -> str:
    blocks = ["@@header id=site-header", NAV_HEADER]
    after = "part-2"
    for sid, html in ADD:
        blocks += [f"@@add_after page=/ after={after} id={sid}", html]
        after = sid
    blocks += ["@@css_append", "luran-nav{--lp-nav-bg:#fff;--lp-nav-fg:#111}"]
    return edit_answer(*blocks, reply=reply)


@pytest.fixture
def improving(monkeypatch):
    monkeypatch.setattr(settings, "SITE_ENGINE_IMPROVE_PASS", True)


def test_a_thin_first_build_gets_one_improvement_that_adds_sections_and_the_nav(improving):
    thin = site(3, nav=False)
    run, fake, _ = run_with(answer(thin), improvement())
    out = build_bundle(brief(), direction(), run)
    assert len(fake.calls) == 2 and run.meter.calls == 2
    assert design_checks.design_shortfalls(out.bundle) == []
    assert len(out.bundle.pages[0].sections) == 7
    assert out.reply == "I built the site."  # the first reply stays: the owner reads one voice
    assert fake.calls[1]["reasoning_effort"] == settings.SITE_ENGINE_REPAIR_EFFORT
    assert "below the quality bar" in fake.calls[1]["messages"][-1]["content"]


def test_a_site_with_no_drawings_gets_one_improvement_that_adds_them(improving):
    plain = site(6, nav=True, art=False)
    sections = [s.id for s in plain.pages[0].sections]
    add = edit_answer(
        *[
            block
            for sid in sections[:3]
            for block in (
                f"@@replace page=/ id={sid}",
                f"<h2>Part {sid}</h2><p>Words.</p>{ART}",
            )
        ],
        reply="Drew it.",
    )
    run, fake, _ = run_with(answer(plain), add)
    out = build_bundle(brief(), direction(), run)
    assert len(fake.calls) == 2
    assert "inline <svg>" in fake.calls[1]["messages"][-1]["content"]
    assert design_checks.home_svg_count(out.bundle) == 3
    assert design_checks.design_shortfalls(out.bundle) == []


def test_a_site_that_meets_the_bar_costs_no_second_call(improving):
    run, fake, _ = run_with(answer(site(6, nav=True)))
    out = build_bundle(brief(), direction(), run)
    assert len(fake.calls) == 1 and not out.repaired


def test_the_pass_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(settings, "SITE_ENGINE_IMPROVE_PASS", False)
    run, fake, _ = run_with(answer(site(3, nav=False)), improvement())
    out = build_bundle(brief(), direction(), run)
    assert len(fake.calls) == 1 and len(out.bundle.pages[0].sections) == 3


@pytest.mark.parametrize(
    "second",
    [
        "I could not.",  # no @@end: cut off
        edit_answer(reply="Nothing to add."),  # no ops at all
        edit_answer("@@replace page=/ id=nope", "<p>x</p>"),  # an op that cannot be applied
        edit_answer(  # unsafe markup is refused by the scan, so the first site stays
            "@@add_after page=/ after=part-2 id=more", "<p>Call 0803 555 0199 now, voted best</p>"
        ),
    ],
)
def test_an_improvement_that_fails_or_does_not_help_never_fails_the_build(improving, second):
    thin = site(3, nav=False)
    run, fake, _ = run_with(answer(thin), second)
    out = build_bundle(brief(), direction(), run)
    assert out.bundle == thin and len(fake.calls) == 2 and run.usd > 0


def test_the_spend_guard_stopping_the_improvement_keeps_the_first_site(improving):
    from app.site_builder.engine.credits import CreditsRanOut

    thin = site(3, nav=False)
    run, fake, _ = run_with(answer(thin), improvement())
    calls = []

    def guard():
        calls.append(1)
        if len(calls) == 2:  # the first build was paid for; the optional pass is over budget
            raise CreditsRanOut(25)

    run.guard = guard
    out = build_bundle(brief(), direction(), run)
    assert out.bundle == thin and len(fake.calls) == 1


def test_a_refused_improvement_keeps_the_first_site(improving):
    from tests.site_builder.engine_helpers import response

    thin = site(3, nav=False)
    run, fake, _ = run_with(answer(thin), response("", finish="refusal"))
    assert build_bundle(brief(), direction(), run).bundle == thin


def test_a_corpus_site_is_judged_by_the_same_bar():
    for name in ("law-firm", "portfolio-developer", "restaurant", "store-fashion"):
        shortfalls = design_checks.design_shortfalls(corpus(name))
        known = ("luran-nav", "sections", "<svg>", "reduced-motion", "start content hidden")
        assert all(any(k in s for k in known) for s in shortfalls)


# --- thinking effort -----------------------------------------------------------------------------------------


def test_effort_is_set_per_task_from_settings_and_no_longer_hard_coded_low():
    assert llm.choose(llm.TASK_BUILD).effort == settings.SITE_ENGINE_BUILD_EFFORT == "high"
    assert llm.choose(llm.TASK_BUNDLE_EDIT).effort == "medium"
    assert llm.choose(llm.TASK_BUNDLE_REPAIR).effort == "medium"
    assert llm.choose(llm.TASK_DIRECTION).effort == "medium"
    assert llm.choose(llm.TASK_MEMORY).effort == "medium"
    for task in (llm.TASK_BUILD, llm.TASK_BUNDLE_EDIT, llm.TASK_BUNDLE_REPAIR, llm.TASK_DIRECTION):
        assert llm.choose(task).effort != "low"


def test_every_engine_task_runs_on_sonnet_5_6_and_has_room_for_its_thinking():
    for task in (
        llm.TASK_BUILD,
        llm.TASK_BUNDLE_EDIT,
        llm.TASK_BUNDLE_REPAIR,
        llm.TASK_DIRECTION,
        llm.TASK_MEMORY,
    ):
        choice = llm.choose(task)
        assert (choice.provider, choice.model) == ("anthropic", "claude-sonnet-5-6"), task
    # thinking counts toward max_tokens on Sonnet 5.6: a build needs far more than the page itself
    assert llm.choose(llm.TASK_BUILD).max_tokens >= 64000
    assert llm.choose(llm.TASK_BUNDLE_EDIT).max_tokens >= 32000
    assert llm.choose(llm.TASK_DIRECTION).max_tokens >= 8000
    assert price_for("claude-sonnet-5-6") == (2.00, 10.00)
    cost = cost_usd("claude-sonnet-5-6", Usage(input_tokens=1_000_000, output_tokens=1_000_000))
    assert cost == pytest.approx(12.0)


def test_an_override_in_settings_reaches_the_choice(monkeypatch):
    monkeypatch.setattr(settings, "SITE_ENGINE_BUILD_EFFORT", "xhigh")
    monkeypatch.setattr(settings, "SITE_ENGINE_BUILD_MODEL", "claude-opus-5-5")
    choice = llm.choose(llm.TASK_BUILD)
    assert (choice.model, choice.effort) == ("claude-opus-5-5", "xhigh")


@pytest.mark.parametrize(
    "model,effort,expected",
    [
        ("claude-sonnet-5-5", "high", {"effort": "high"}),
        ("claude-opus-5-5", "XHIGH", {"effort": "xhigh"}),
        ("claude-haiku-5-5", "low", {"effort": "low"}),
        ("claude-sonnet-5-5", "turbo", None),
        ("claude-sonnet-4-6", "high", None),
        ("gpt-5", "high", None),
    ],
)
def test_only_claude_five_models_with_a_known_level_are_sent_an_effort(model, effort, expected):
    assert llm.anthropic_output_config(model, effort) == expected


class _Handle:
    def __init__(self, text="ok"):
        self.text = text

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @property
    def text_stream(self):
        yield self.text

    def get_final_message(self):
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.text)],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        )


@pytest.fixture(autouse=True)
def _forget_effort_refusals():
    llm._NO_EFFORT.clear()
    yield
    llm._NO_EFFORT.clear()


def _stream(model, effort, stream_fn):
    client = AnthropicClient(api_key="sk-ant-test-not-real")
    client._client = SimpleNamespace(messages=SimpleNamespace(stream=stream_fn))  # type: ignore[assignment]
    return client.stream(
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        reasoning_effort=effort,
        max_tokens=100,
        on_text=lambda _t: None,
    )


def test_the_anthropic_stream_sends_the_effort_as_output_config():
    sent = []

    def stream(**kwargs):
        sent.append(kwargs)
        return _Handle()

    _stream("claude-sonnet-5-5", "high", stream)
    assert sent[0]["output_config"] == {"effort": "high"}
    _stream("claude-sonnet-4-6", "high", stream)
    assert "output_config" not in sent[1]


def test_a_model_that_rejects_the_effort_is_asked_again_without_it_and_remembered():
    import anthropic
    import httpx

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    error = anthropic.BadRequestError(
        "output_config.effort is not supported for this model",
        response=httpx.Response(400, request=req),
        body=None,
    )
    sent = []

    def stream(**kwargs):
        sent.append(dict(kwargs))
        if "output_config" in kwargs:
            raise error
        return _Handle()

    out = _stream("claude-sonnet-5-5", "high", stream)
    assert out.content == "ok" and len(sent) == 2 and "output_config" not in sent[1]
    _stream("claude-sonnet-5-5", "high", stream)
    assert len(sent) == 3 and "output_config" not in sent[2]  # remembered: no second try


def test_the_anthropic_complete_sends_the_effort_too():
    from tests.site_builder.test_anthropic_client import _client, _tool_response

    client, fake = _client(_tool_response({"ok": True}))
    client.complete(
        model="claude-haiku-5-5",
        messages=[{"role": "user", "content": "hi"}],
        response_format=None,
        reasoning_effort="low",
        max_tokens=100,
    )
    assert fake.calls[0]["output_config"] == {"effort": "low"}
