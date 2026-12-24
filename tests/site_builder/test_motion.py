"""Motion: the guide's vocabulary passes the safety scans, and the static checks that keep motion safe."""

from __future__ import annotations

import re

import pytest

from app.site_builder.bundle.css_rules import scan_css
from app.site_builder.bundle.html_rules import scan_html
from app.site_builder.bundle.js_rules import scan_js
from app.site_builder.bundle.model import validate_bundle
from app.site_builder.engine import design_checks, motion_checks, playbooks
from app.site_builder.engine.prompts import design_guide
from tests.site_builder.bundle_helpers import bundle as bundle_doc
from tests.site_builder.bundle_helpers import page, section


def _fenced() -> list[str]:
    return re.findall(r"```\n(.*?)```", design_guide(), flags=re.S)


def _guide_block(start: str) -> str:
    return next(b for b in _fenced() if b.startswith(start))


# --- the guide's patterns ------------------------------------------------------------------------------------


def test_the_motion_patterns_in_the_guide_pass_every_scan_they_will_be_judged_by():
    css = _guide_block("/* motion */")
    js = _guide_block("document.documentElement.classList.add('js')")
    html = _guide_block('<ul class="grid">')
    assert scan_css(css) == [], scan_css(css)
    assert scan_js(js) == [], scan_js(js)
    for line in html.strip().splitlines():
        if line.strip().startswith(("<li", "</ul", "<ul")):
            continue
        assert scan_html(f'<section id="x">{line}</section>') == [], line
    assert scan_html(f'<section id="x">{html}</section>') == []


def test_the_motion_patterns_in_the_guide_meet_their_own_motion_rules():
    css = _guide_block("/* motion */")
    assert motion_checks.motion_shortfalls(css) == []
    assert motion_checks.has_reduced_motion_block(css)
    # the first statement of the script is the gate the CSS hides behind
    assert _guide_block("document.documentElement").startswith(
        "document.documentElement.classList.add('js');"
    )


def test_the_guide_states_the_motion_rules_and_how_to_read_a_vague_ask():
    guide = design_guide()
    for phrase in (
        "# Motion: lively, elegant, never in the way",
        "prefers-reduced-motion",
        "behind the class `js`",
        "no GIFs",
        "no autoplay sound or video",
        "Count-up numbers are only for facts the owner gave",
        'When the owner asks for "more premium"',
        "Layout:",
        "Typography:",
        "Colour:",
        "Artwork:",
        "Motion:",
        "`@@css_replace`",
        "Never refuse",
    ):
        assert phrase in guide, phrase


def test_every_playbook_names_motion_that_suits_its_kind_of_site():
    for key in playbooks.SITE_TYPES:
        assert "\nMotion " in playbooks.playbook_text(key), key


# --- the static checks ---------------------------------------------------------------------------------------


def test_a_stylesheet_that_animates_needs_a_reduced_motion_block():
    css = "@keyframes a{to{transform:none}}.x{animation:a 1s}"
    assert motion_checks.animates(css) and not motion_checks.has_reduced_motion_block(css)
    out = motion_checks.motion_shortfalls(css)
    assert len(out) == 1 and "prefers-reduced-motion" in out[0]
    ok = css + "@media (prefers-reduced-motion: reduce){.x{animation:none}}"
    assert motion_checks.motion_shortfalls(ok) == []
    assert motion_checks.motion_shortfalls("body{margin:0}.a{color:red}") == []


@pytest.mark.parametrize(
    "css,flagged",
    [
        (".rv{opacity:0;transform:translateY(20px)}", [".rv"]),
        (".a,.b{visibility:hidden}", [".a", ".b"]),
        (".js .rv{opacity:0}", []),  # gated behind the script's class
        ("html.js .rv{opacity:0}", []),
        (".card:hover .tip{opacity:0}", []),
        (".menu[hidden]{opacity:0}", []),
        (".card::after{opacity:0}", []),  # decorative pseudo-element
        ("luran-nav .drawer{visibility:hidden}", []),
        (".modal{opacity:0}", []),  # a hidden-by-design UI
        ("@keyframes a{from{opacity:0}to{opacity:1}}", []),  # a keyframe is not a start state
        ("@media (prefers-reduced-motion:reduce){.rv{opacity:0}}", []),
        (".x{opacity:.5}.y{opacity:0.9}", []),
        ("@media (min-width:700px){.rv{opacity:0}}", [".rv"]),  # a width query does not gate it
    ],
)
def test_content_that_starts_hidden_must_sit_behind_the_js_class(css, flagged):
    assert motion_checks.unguarded_hidden(css) == flagged


def test_a_hidden_start_with_no_gate_is_reported_with_its_selector():
    out = motion_checks.motion_shortfalls(".reveal{opacity:0}")
    assert len(out) == 1 and "`.reveal`" in out[0] and "classList.add('js')" in out[0]


@pytest.mark.parametrize(
    "css,expect",
    [
        ("@keyframes a{to{width:100%}}", ["width"]),
        ("@keyframes a{from{margin-left:0}to{margin-left:10px}}", ["margin-left"]),
        (".a{transition:padding .3s ease,transform .3s}", ["padding"]),
        (".a{transition-property:height}", ["height"]),
        ("@keyframes a{to{transform:translateX(10px);opacity:1}}", []),
        (".a{transition:all .3s}", []),  # too common to judge; reduced-motion block still required
        (".a{transition:transform .2s,box-shadow .2s,background-color .2s}", []),
        (".a{width:100%;margin:0 auto}", []),  # layout properties outside an animation are fine
        ("@keyframes d{to{stroke-dashoffset:0}}", []),
    ],
)
def test_animating_a_layout_property_is_reported(css, expect):
    found = motion_checks.layout_animations(css)
    assert [f.split(" ")[0] for f in found] == expect


def test_the_parser_reads_nested_at_rules_and_ignores_comments():
    css = "/* .x{opacity:0} */@media (min-width:600px){@supports (display:grid){.a{opacity:0}}}"
    parsed = motion_checks.rules(css)
    assert [(s, "opacity" in b) for _, s, b in parsed] == [(".a", True)]
    assert parsed[0][0] == ("@media (min-width:600px)", "@supports (display:grid)")


# --- in the bundle's design bar ------------------------------------------------------------------------------


def _site(css: str):
    doc = bundle_doc(pages=[page("/", [section(f"part-{i}", "<h2>x</h2>") for i in range(6)])])
    doc["css"] = css
    built, errors = validate_bundle(doc)
    assert built is not None, errors
    return built


def test_motion_problems_join_the_design_bar_and_a_safe_sheet_adds_nothing():
    bad = design_checks.design_shortfalls(_site(".rv{opacity:0;transition:width 1s}"))
    assert any("prefers-reduced-motion" in s for s in bad)
    assert any("`.rv`" in s for s in bad) and any("layout property" in s for s in bad)
    safe = _guide_block("/* motion */")
    assert [s for s in design_checks.design_shortfalls(_site(safe)) if "motion" in s.lower()] == []
