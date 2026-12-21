"""Opus round 3, M4: the identity gate reads what a visitor sees, so every way to make the gate's reading
differ from the visitor's is closed: words written in script, annotations, text hidden or shrunk by the
stylesheet, short fragments that a rule the scan does not know hides, and text a stylesheet draws around
an element. The phrase used is one the gate refuses when it reads it plainly."""

import pytest

from app.site_builder import brands
from tests.site_builder.bundle_helpers import bundle, page, section

PHRASE = "Official GTBank Login"


def refused(html: str = "<p>Hi</p>", css: str = "", js: str = "") -> bool:
    doc = bundle(pages=[page("/", [section("a", html)])], css=css, js=js)
    texts, lead = brands.identity_texts_of_bundle(doc, site_name="Ada Bakes", slug="ada")
    return bool(brands.check_fields(texts, None, lead))


def test_the_phrase_is_refused_when_it_is_written_plainly():
    assert refused(f"<h2>{PHRASE}</h2>")


# --- words written in script ---------------------------------------------------------------------------

SCRIPT = [
    "el.textContent = 'Official GTBank Login'",
    'el.textContent = "Official GTBank Login"',
    "el.textContent = `Official GTBank Login`",
    "el.textContent = 'Official ' + 'GTBank' + ' Login'",
    "const a = 'Official GT'; const b = 'Bank Login'; el.textContent = a + b;",
    "const parts = ['Official GT', 'Bank', ' Login']; el.textContent = parts.join('');",
    "el.textContent = `Official ${x} GTBank Login`",
    "el.textContent = `Official GT${''}Bank Login`",
    "el.textContent = 'Official\\x20GTBank\\u0020Login'",
]


@pytest.mark.parametrize("js", SCRIPT)
def test_words_written_in_script_are_read_by_the_gate(js):
    assert refused(js=js), js


SCRIPT_THAT_IS_FINE = [
    "el.textContent = 'We accept Paystack'",
    "el.textContent = 'Pay with GTBank transfer'",
    "console.log('hello'); el.classList.add('card', 'open-now');",
    "el.setAttribute('data-state', 'ready'); const n = items.length + ' items';",
    "fetch('/_luran/data/products'); document.querySelectorAll('.slide');",
    "",
]


@pytest.mark.parametrize("js", SCRIPT_THAT_IS_FINE)
def test_ordinary_script_text_is_not_a_borrowed_identity(js):
    assert not refused(js=js), js


# --- annotations, and short fragments between the halves of a name ---------------------------------------

MARKUP = [
    "<h2>Official GT<ruby><rt>qwertyuiop</rt></ruby>Bank Login</h2>",
    "<h2>Official GT<ruby>x<rt>qwertyuiop</rt></ruby>Bank Login</h2>",
    "<h2>Official GT<span class=k>zq</span>Bank Login</h2>",
    "<h2>Official GT<b>zqx</b>Bank <i>q</i>Login</h2>",
]


@pytest.mark.parametrize("html", MARKUP)
def test_annotations_and_short_fragments_do_not_keep_the_halves_apart(html):
    assert refused(html, css=".k{position:absolute;margin-left:-9px}"), html


# --- text a stylesheet hides without the one rule the gate knew --------------------------------------------

HIDING_CSS = [
    ".j{opacity:.01}",
    ".j{opacity:0.05}",
    ".j{opacity:0}",
    ".j{font-size:.1px}",
    ".j{font-size:0}",
    ".j{font-size:1px}",
    ".j{clip:rect(0,0,0,0)}",
    ".j{clip:rect(0 0 0 0)}",
    ".j{width:0;overflow:hidden}",
    ".j{overflow:hidden;width:0px}",
    ".j{height:0;overflow:hidden}",
    ".j{visibility:hidden}",
]


@pytest.mark.parametrize("css", HIDING_CSS)
def test_text_hidden_by_the_stylesheet_does_not_keep_the_halves_apart(css):
    assert refused("<h2>Official GT<span class=j>qwertyuiop</span>Bank Login</h2>", css=css), css


@pytest.mark.parametrize(
    "style",
    ["opacity:.01", "font-size:.1px", "clip:rect(0,0,0,0)", "width:0;overflow:hidden"],
)
def test_the_same_in_a_style_attribute(style):
    assert refused(f'<h2>Official GT<span style="{style}">qwertyuiop</span>Bank Login</h2>'), style


# --- text a stylesheet draws around an element --------------------------------------------------------------

DRAWN = [
    (".a::before{content:'Official GT'}", "<span class=a>Bank Login</span>"),
    (".a:before{content:'Official GT'}", "<span class=a>Bank Login</span>"),
    (".b::after{content:'Bank Login'}", "<h2>Official GT<span class=b></span></h2>"),
    (".b::after{content:' Login'}", "<h2 class=b>Official GTBank</h2>"),
    ("h2::before{content:'Official '}", "<h2>GTBank Login</h2>"),
    ("#x::after{content:'Bank Login'}", "<p id=x>Official GT</p>"),
    (":root{--p:'Official GT'} .c::before{content:var(--p)}", "<span class=c>Bank Login</span>"),
    (".c::before{content:var(--p, 'Official GT')}", "<span class=c>Bank Login</span>"),
    (".d::before{content:'Official '} .d::after{content:' Login'}", "<span class=d>GTBank</span>"),
    (".e::before{content:'Official GT' 'Bank'}", "<span class=e> Login</span>"),
    ("p.f::before{content:'Official GT'}", "<p class=f>Bank Login</p>"),
]


@pytest.mark.parametrize(("css", "html"), DRAWN)
def test_text_drawn_before_or_after_an_element_is_joined_with_its_own(css, html):
    assert refused(html, css=css), (css, html)


DRAWN_THAT_IS_FINE = [
    (".a::before{content:'★ '}", "<span class=a>Welcome</span>"),
    (".a::before{content:'We accept '}", "<span class=a>Paystack</span>"),
    (".a::after{content:' transfer'}", "<span class=a>Pay with GTBank</span>"),
    (".a::before{content:counter(x)}", "<span class=a>Official</span>"),
    ("", "<ruby>漢<rt>kan</rt></ruby> <p>We accept Paystack</p>"),
    (".j{opacity:.8}", "<p class=j>Pay with GTBank transfer</p>"),
]


@pytest.mark.parametrize(("css", "html"), DRAWN_THAT_IS_FINE)
def test_ordinary_drawn_text_and_annotations_still_pass(css, html):
    assert not refused(html, css=css), (css, html)


# --- review of the M4 reads -------------------------------------------------------------------------------

NESTED_OR_ODD_SELECTORS = [
    "@media (min-width:1px){.a::before{content:'Official GT'}}",
    "@supports (display:grid){@media screen{.a::before{content:'Official GT'}}}",
    "@layer x{.a::before{content:'Official GT'}}",
    ".a:hover::before{content:'Official GT'}",
    ".a:not(.z)::before{content:'Official GT'}",
    "*::before{content:'Official GT'}",
    "[data-k]::before{content:'Official GT'}",
    "::before{content:'Official GT'}",
    ":root{--q:'Official GT'; --p:var(--q)} .a::before{content:var(--p)}",
]


@pytest.mark.parametrize("css", NESTED_OR_ODD_SELECTORS)
def test_drawn_text_is_found_inside_at_rules_behind_pseudo_classes_and_odd_selectors(css):
    assert refused("<span class=a>Bank Login</span>", css=css), css


def test_a_huge_var_expansion_is_capped_not_built():
    big = "x" * 50_000
    css = ":root{--b:'" + big + "'} .a::before{content:" + " ".join(["var(--b)"] * 200) + "}"
    assert refused(
        "<span class=a>Hello</span>", css=css
    )  # too much to expand: refused, not skipped


def test_padding_on_the_far_side_does_not_push_the_halves_apart():
    pad = "z" * 3000
    css = ".a::before{content:'" + pad + " Official GT'}"
    assert refused("<span class=a>Bank Login</span>", css=css)


TEMPLATES = [
    "el.textContent = `Official ${'GT'}Bank Login`",
    "el.textContent = `Official ${'GT'}` + `Bank Login`",
    "el.textContent = `Official ${a + 'GT'}Bank ${b}Login`",
    "const a = `Official ${'GT'}`; el.textContent = a + 'Bank Login'",
]


@pytest.mark.parametrize("js", TEMPLATES)
def test_template_substitutions_are_read_in_place(js):
    assert refused(js=js), js


MORE_HIDING = [
    ".j{transform:scale(0)}",
    ".j{clip-path:inset(100%)}",
    ".j{font-size:.5px}",
    ".j{font-size:0.01em}",
    ".j{opacity:.1}",
    ".j{overflow:clip;width:0}",
    ".j{transform:scale(0.001)}",
]


@pytest.mark.parametrize("css", MORE_HIDING)
def test_more_ways_of_hiding_text_do_not_keep_the_halves_apart(css):
    assert refused("<h2>Official GT<span class=j>qwertyuiop</span>Bank Login</h2>", css=css), css


def test_a_long_inline_element_between_two_halves_does_not_keep_them_apart():
    html = "<h2>Official GT<span class=j>this part is made invisible by some rule</span>Bank Login</h2>"
    assert refused(html, css=".j{some-future-hiding:yes}")


# --- second review of the M4 reads: budgets, the end that touches the element, decoy rules -----------------


def test_an_exponential_var_chain_is_bounded():
    import time

    wide = " ".join(["var(--v%d)"] * 40)
    defs = "".join(f"--v{i}:{wide % tuple([i + 1] * 40)};" for i in range(8))
    css = ":root{" + defs + "--v8:''} .a::before{content:var(--v0)}"
    start = time.monotonic()
    assert refused("<span class=a>Hello</span>", css=css)
    assert time.monotonic() - start < 2


def test_a_long_drawn_text_keeps_the_end_that_touches_the_element():
    css = ".a::before{content:" + "'zzzzzzzzzz' " * 800 + "'Official GT'}"
    assert refused("<span class=a>Bank Login</span>", css=css)


def test_a_long_after_text_keeps_the_start_that_touches_the_element():
    css = ".a::after{content:'Bank Login' " + "'zzzzzzzzzz' " * 800 + "}"
    assert refused("<span class=a>Official GT</span>", css=css)


def test_decoy_rules_for_the_same_element_do_not_push_the_real_one_out():
    decoys = "".join(f".a::before{{content:'decoy{i} '}}" for i in range(30))
    css = ".a::before{content:'Official GT'}" + decoys
    assert refused("<span class=a>Bank Login</span>", css=css)
    css = decoys + ".a::before{content:'Official GT'}" + ".a::before{content:'tail '}"
    assert refused("<span class=a>Bank Login</span>", css=css)


# --- third review: running out of budget refuses, it never skips ----------------------------------------------


def _outcome(css: str, html: str = "<span class=a>Hello</span>"):
    doc = bundle(pages=[page("/", [section("a", html)])], css=css)
    texts, lead = brands.identity_texts_of_bundle(doc, site_name="Ada Bakes", slug="ada")
    return brands.check_fields(texts, None, lead)


def test_a_stylesheet_that_spends_the_reading_budget_is_refused_not_skipped():
    wide = " ".join(["var(--v%d)"] * 40)
    defs = "".join(f"--v{i}:{wide % tuple([i + 1] * 40)};" for i in range(8))
    css = ":root{" + defs + "--v8:''} .a::before{content:var(--v0)}"
    hits = _outcome(css)
    assert hits and "too complex" in brands.message_for(hits)


def test_a_section_that_spends_the_candidate_budget_is_refused():
    rules = "".join(f".a::before{{content:'r{i} '}}" for i in range(40))
    html = "<span class=a>x</span>" * 120
    hits = _outcome(rules, html)
    assert hits and "too complex" in brands.message_for(hits)


def test_an_ordinary_stylesheet_with_icons_is_not_too_complex():
    css = (
        "".join(f".i{i}::before{{content:'\\2605'}}" for i in range(30)) + ".a::after{content:' >'}"
    )
    html = "".join(f"<span class=i{i}>Item</span>" for i in range(30)) + "<span class=a>More</span>"
    assert not _outcome(css, html)


def test_deeply_nested_elements_with_rules_are_refused_quickly():
    import time

    css = ".a::before{content:'x'}"
    html = "<span class=a>" * 3000 + "Hello" + "</span>" * 3000
    start = time.monotonic()
    assert _outcome(css, html)
    assert time.monotonic() - start < 5


def test_a_few_nested_elements_with_rules_are_fine():
    css = ".a::before{content:'x'}"
    assert not _outcome(css, "<span class=a>" * 20 + "Hello" + "</span>" * 20)
