"""The nav part (Q3): what a tenant bundle may say about `<luran-nav>`.

`<luran-nav label breakpoint>` wraps the header's links: `label` is plain text of at most 30
characters (the menu button's name) and `breakpoint` is a whole number of pixels from 600 to 1200.
Nothing else is an attribute of the part."""

import pytest

from app.site_builder.bundle.html_rules import PART_ATTRIBUTES, PARTS
from app.site_builder.bundle.scan import scan_bundle
from tests.site_builder.bundle_helpers import bundle, page, section, unchecked

LINKS = '<a href="/">Home</a><a href="/about">About</a>'


def rules_of(html: str) -> set[str]:
    doc = bundle(pages=[page("/", [section("hero", html)])])
    return {f.rule for f in scan_bundle(unchecked(doc))}


def test_the_nav_part_is_registered():
    assert "luran-nav" in PARTS
    assert PART_ATTRIBUTES["luran-nav"] == {"label", "breakpoint"}


CLEAN = [
    f"<luran-nav>{LINKS}</luran-nav>",
    f'<luran-nav label="Menu" breakpoint="860">{LINKS}</luran-nav>',
    f'<luran-nav label="{"a" * 30}" breakpoint="600">{LINKS}</luran-nav>',
    f'<luran-nav breakpoint=" 1200 " class="top" id="site-nav" aria-label="Main">{LINKS}</luran-nav>',
    f'<header><a href="/">Brand</a><luran-nav>{LINKS}</luran-nav></header>',
]


@pytest.mark.parametrize("html", CLEAN)
def test_nav_markup_is_clean(html):
    assert rules_of(html) == set(), html


HOSTILE = [
    (f'<luran-nav label="{"a" * 31}">{LINKS}</luran-nav>', "luran-part-attr"),
    (f'<luran-nav label="Me<b>nu">{LINKS}</luran-nav>', "luran-part-attr"),
    (f'<luran-nav breakpoint="599">{LINKS}</luran-nav>', "luran-part-attr"),
    (f'<luran-nav breakpoint="1201">{LINKS}</luran-nav>', "luran-part-attr"),
    (f'<luran-nav breakpoint="wide">{LINKS}</luran-nav>', "luran-part-attr"),
    (f'<luran-nav breakpoint="860px">{LINKS}</luran-nav>', "luran-part-attr"),
    (f'<luran-nav src="https://evil.example/">{LINKS}</luran-nav>', "luran-part-attr"),
    (f"<luran-nav-drawer>{LINKS}</luran-nav-drawer>", "unknown-luran-element"),
]


@pytest.mark.parametrize("html,rule", HOSTILE)
def test_nav_markup_that_breaks_the_rules_is_refused(html, rule):
    assert rule in rules_of(html), html
