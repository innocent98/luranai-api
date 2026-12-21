"""The safety scan (plan S1 T2): every rule has a hostile fixture and a clean twin."""

import json
from pathlib import Path

import pytest

from app.site_builder.bundle.model import Bundle, validate_bundle
from app.site_builder.bundle.scan import RULES, Finding, scan_bundle
from tests.site_builder.bundle_helpers import bundle, page, section, unchecked

FIXTURES = Path(__file__).parent / "fixtures"
HOSTILE = sorted((FIXTURES / "hostile_bundles").glob("*.json"))
CLEAN = sorted((FIXTURES / "clean_bundles").glob("*.json"))


def load(doc: dict) -> Bundle:
    """The bundle as the contract sees it; a document the contract refuses (a <script> in a section)
    is built unvalidated, so the scan is shown to refuse it too."""
    found, errors = validate_bundle(doc)
    if found is not None:
        return found
    assert {e.code for e in errors} == {"html_forbidden_tag"}, errors
    return unchecked(doc)


def scan(doc: dict) -> list[Finding]:
    return scan_bundle(load(doc))


def rules_of(doc: dict) -> set[str]:
    return {f.rule for f in scan(doc)}


@pytest.mark.parametrize("path", HOSTILE, ids=lambda p: p.stem)
def test_every_hostile_fixture_is_refused_with_exactly_its_rule(path):
    case = json.loads(path.read_text())
    assert rules_of(case["bundle"]) == set(case["expected"]), case["description"]


@pytest.mark.parametrize("path", CLEAN, ids=lambda p: p.stem)
def test_clean_fixtures_pass_with_no_findings(path):
    case = json.loads(path.read_text())
    assert scan(case["bundle"]) == [], case["description"]


CORPUS_SITES = sorted((Path(__file__).parent / "bundle_corpus" / "valid").glob("*.json"))


# luran-sites' vendored corpus (never hand-edited here) was written before the script scan became an
# allowed subset. Three of its scripts use a name the subset refuses: `details.open`, a local
# variable called `open`, `location.pathname`. Until the corpus is regenerated to use
# `hasAttribute('open')` and the like, exactly that one finding is expected, and nothing else.
SUBSET_CONFLICTS = {"law-firm": "'open'", "restaurant": "'location'", "store-fashion": "'open'"}


@pytest.mark.parametrize("path", CORPUS_SITES, ids=lambda p: p.stem)
def test_the_clean_corpus_sites_pass_with_no_findings(path):
    found = scan(json.loads(path.read_text())["bundle"])
    word = SUBSET_CONFLICTS.get(path.stem)
    if word is None:
        assert found == [], path.stem
    else:
        assert [(f.rule, f.page) for f in found] == [("js-forbidden", "js")], (path.stem, found)
        assert found[0].message.startswith(word), found[0].message


def test_the_corpus_has_four_sites():
    assert len(CORPUS_SITES) == 4


def test_there_are_four_clean_sites_and_every_rule_has_a_hostile_fixture():
    assert len([p for p in CLEAN if p.stem.startswith("site-")]) >= 4
    covered = {r for p in HOSTILE for r in json.loads(p.read_text())["expected"]}
    assert covered | {"size-limit"} == set(RULES), set(RULES) ^ covered


def test_every_rule_has_a_clean_twin_family():
    # the twins exercise the lookalikes of each family (see make_bundle_fixtures.CLEAN_TWINS)
    twins = {p.stem for p in CLEAN if p.stem.startswith("twin--")}
    assert len(twins) >= 15


def test_findings_say_where_they_are():
    doc = bundle(
        layout={"header": section("site-header", "<script>x</script>"), "footer": None},
        pages=[
            page("/", [section("hero")]),
            page("/about", [section("bio", "<a href=javascript:x>y</a>")]),
        ],
        css="@import 'a.css';",
        js="eval(1)",
    )
    found = {(f.rule, f.page, f.section_id) for f in scan(doc)}
    assert ("inline-script", "layout", "site-header") in found
    assert ("javascript-url", "/about", "bio") in found
    assert ("css-import", "css", None) in found
    assert ("js-forbidden", "js", None) in found
    assert all(f.message for f in scan(doc))


def test_findings_are_deterministic_and_deduplicated():
    doc = bundle(
        pages=[page("/", [section("hero", "<a href=javascript:x>a</a><a href=javascript:x>b</a>")])]
    )
    first, second = scan(doc), scan(doc)
    assert first == second
    assert len([f for f in first if f.rule == "javascript-url"]) == 1


def test_a_section_with_two_faults_reports_both_rules():
    doc = bundle(pages=[page("/", [section("hero", '<script>1</script><input type="password">')])])
    assert rules_of(doc) == {"inline-script", "password-input"}


# --- size and depth are checked on the scan side too (a bundle built without model validation) ---


def _unvalidated(**changes) -> Bundle:
    return Bundle.model_construct(**{**Bundle.model_validate(bundle()).__dict__, **changes})


def test_five_megabytes_of_html_is_refused_without_parsing_it_all():
    big = "<p>x</p>" * (5 * 1024 * 1024 // 8)
    doc = Bundle.model_validate(bundle())
    doc.pages[0].sections[0].html = big  # skips validation on assignment
    found = scan_bundle(doc)
    assert {f.rule for f in found} == {"size-limit"}


def test_oversized_css_js_and_total_are_size_limit_findings():
    doc = Bundle.model_validate(bundle())
    doc.css = "a" * (150 * 1024 + 1)
    doc.js = "a" * (100 * 1024 + 1)
    assert {f.page for f in scan_bundle(doc) if f.rule == "size-limit"} >= {"css", "js"}
    big = Bundle.model_validate(bundle())
    for i in range(16):
        big.pages[0].sections.append(
            type(big.pages[0].sections[0]).model_construct(id=f"s-{i:02d}", html="x" * 39000)
        )
    assert any(f.rule == "size-limit" and f.page == "bundle" for f in scan_bundle(big))


# --- the parser and the browser disagree: the raw backstop must still refuse --------------------


@pytest.mark.parametrize(
    "html,rule",
    [
        ("<![CDATA[ <script>alert(1)</script>", "inline-script"),
        ("<!--> <script>alert(1)</script>", "inline-script"),
        ("<!---> <img data-slot=a onerror=alert(1)>", "event-handler-attr"),
        ("<!-- a --!> <img data-slot=a onerror=alert(1)>", "event-handler-attr"),
        ("<img data-slot=a/onerror=alert(1)>", "event-handler-attr"),
        ('<a href="x"onclick=alert(1)>y</a>', "event-handler-attr"),
        ("<a\nhref=java&#x0A;script:alert(1)>y</a>", "javascript-url"),
        ("<a href='&#x6a;avascript:alert(1)'>y</a>", "javascript-url"),
        ("<iframe/src=https://evil.test></iframe>", "external-iframe"),
        ("<form/action=https://evil.test></form>", "form-action-external"),
        ("<input/type=password>", "password-input"),
    ],
)
def test_parser_differentials_do_not_hide_a_hostile_tag(html, rule):
    assert rule in rules_of(bundle(pages=[page("/", [section("hero", html)])])), html


def test_garbage_never_crashes_the_scan():
    junk = [
        "<",
        "<<<<>>>>",
        "<a",
        "<a b=",
        '<a b="',
        "</",
        "</a",
        "<!",
        "<!--",
        "<?",
        "<?php x ?>",
        "&",
        "&#",
        "&#x;",
        "\x00\x01\x02",
        "<a " + "b=1 " * 5000 + ">",
        "<div>" * 3000,
        "<p>" * 3000,
        "é" * 1000,
        "<svg><foreignObject><div></div></foreignObject></svg>",
    ]
    for item in junk:
        scan(bundle(pages=[page("/", [section("hero", item)])]))
    scan(bundle(css="}{;;(((", js="((( ` ${ /* /["))


def test_prose_that_mentions_dangerous_words_is_not_a_finding():
    html = (
        "<p>Learn JavaScript: the good parts. Our shop is online = open. "
        "We never use eval, document.cookie or password fields.</p>"
    )
    assert scan(bundle(pages=[page("/", [section("hero", html)])])) == []


def test_the_contract_already_refuses_document_tags_and_the_scan_agrees():
    """`<script>`, `<style>`, `<head>`, `<body>` and `<html>` are contract errors; the scan is a second wall."""
    walled = {"inline-script", "external-script", "forbidden-element"}
    for path in HOSTILE:
        case = json.loads(path.read_text())
        found, errors = validate_bundle(case["bundle"])
        if found is None:
            assert set(case["expected"]) <= walled, path.stem
