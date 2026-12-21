"""The checkout part (luran-sites S6b): what a tenant bundle may say about it.

`<luran-checkout label>` (plain text, at most 40 characters) and `<luran-whatsapp cart>` (`auto` or
`none`) are allowed; `<luran-checkout-return>` and any other `luran-*` element stay refused; tenant
script may use the storage key `luran-cart` and no other; the buyer's fields belong to the part (they
are drawn by the runtime on the shop's own origin), so the tenant's markup around the part is not read
as a card or credential form."""

import pytest

from app.site_builder import brands
from app.site_builder.bundle import text as bundle_text
from app.site_builder.bundle.html_rules import PART_ATTRIBUTES
from app.site_builder.bundle.js_rules import scan_js
from app.site_builder.bundle.scan import scan_bundle
from tests.site_builder.bundle_helpers import bundle, page, section, unchecked


def html_rules_of(html: str) -> set[str]:
    doc = bundle(pages=[page("/", [section("hero", html)])])
    return {f.rule for f in scan_bundle(unchecked(doc))}


def js_refused(js: str) -> bool:
    return bool({rule for rule, _ in scan_js(js)} & {"js-forbidden", "js-unparseable"})


# --- the parts the scan lets through ---------------------------------------------------------------------

CLEAN_MARKUP = [
    "<luran-checkout></luran-checkout>",
    '<luran-checkout label="Cart"></luran-checkout>',
    '<luran-checkout label="' + "a" * 40 + '"></luran-checkout>',
    '<luran-checkout label="Your basket (2)" class="cart" id="cart-btn"></luran-checkout>',
    '<luran-whatsapp message="Hi" label="Chat"></luran-whatsapp>',
    '<luran-whatsapp cart="auto"></luran-whatsapp>',
    '<luran-whatsapp cart="none" message="Hi"></luran-whatsapp>',
    '<luran-whatsapp cart="NONE"></luran-whatsapp>',
    '<luran-products layout="grid" limit="8" cta="checkout"></luran-products>',
    '<nav><a href="/">Home</a><luran-checkout label="Cart"></luran-checkout></nav>',
    "<h2>Delivery details</h2><p>Your name, phone and address are asked when you check out.</p>"
    '<luran-checkout label="Cart"></luran-checkout>',
]


@pytest.mark.parametrize("html", CLEAN_MARKUP)
def test_the_checkout_part_markup_is_clean(html):
    assert html_rules_of(html) == set(), html


HOSTILE_MARKUP = [
    # the renderer's own element, and every other luran-* name
    ("<luran-checkout-return></luran-checkout-return>", "unknown-luran-element"),
    ("<LURAN-CHECKOUT-RETURN></LURAN-CHECKOUT-RETURN>", "unknown-luran-element"),
    ('<luran-checkout-return reference="x"></luran-checkout-return>', "unknown-luran-element"),
    ("<luran-cart></luran-cart>", "unknown-luran-element"),
    ("<luran-pay></luran-pay>", "unknown-luran-element"),
    ("<luran-checkout-form></luran-checkout-form>", "unknown-luran-element"),
    # values
    ('<luran-checkout label="' + "a" * 41 + '"></luran-checkout>', "luran-part-attr"),
    ('<luran-checkout label="<b>Cart</b>"></luran-checkout>', "luran-part-attr"),
    ('<luran-checkout label="Cart&#10;now"></luran-checkout>', "luran-part-attr"),
    ('<luran-whatsapp cart="yes"></luran-whatsapp>', "luran-part-attr"),
    ('<luran-whatsapp cart=""></luran-whatsapp>', "luran-part-attr"),
    ('<luran-whatsapp cart="auto none"></luran-whatsapp>', "luran-part-attr"),
    # attributes the part does not have
    ('<luran-checkout cart="auto"></luran-checkout>', "luran-part-attr"),
    ('<luran-checkout amount="100"></luran-checkout>', "luran-part-attr"),
    ('<luran-checkout currency="NGN" label="Pay"></luran-checkout>', "luran-part-attr"),
    ('<luran-checkout href="https://evil.test/pay"></luran-checkout>', "luran-part-attr"),
    ('<luran-checkout action="https://evil.test/pay"></luran-checkout>', "luran-part-attr"),
    ('<luran-whatsapp phone="+2348012345678"></luran-whatsapp>', "luran-part-attr"),
    # a part inside a form brings its own
    ('<form><luran-checkout label="Cart"></luran-checkout></form>', "luran-part-in-form"),
]


@pytest.mark.parametrize(("html", "rule"), HOSTILE_MARKUP)
def test_the_checkout_part_markup_that_is_refused(html, rule):
    assert rule in html_rules_of(html), html


def test_a_tenant_cannot_draw_its_own_buyer_fields_inside_the_part():
    """The part draws its own fields; a tenant that adds card or password inputs around it is read as
    any other form: refused."""
    html = (
        '<luran-checkout label="Cart"></luran-checkout><label>Card number</label><input name="n">'
    )
    assert "card-input" in html_rules_of(html)
    html = '<luran-checkout label="Cart"></luran-checkout><input type="password" name="p">'
    assert "password-input" in html_rules_of(html)


def test_the_checkout_buyer_fields_are_not_tenant_fields():
    """Delivery wording near the part is ordinary copy: it is not a card or credential form."""
    html = (
        "<h2>Your details</h2><p>Name, phone number, email and delivery address.</p>"
        '<luran-checkout label="Cart"></luran-checkout>'
    )
    assert html_rules_of(html) == set()


def test_every_part_attribute_is_read_by_the_identity_gate():
    declared = set().union(*PART_ATTRIBUTES.values())
    assert "cart" in declared
    assert declared == bundle_text.PART_TEXT_ATTRS | bundle_text.PART_STRUCTURAL_ATTRS
    assert "cart" in bundle_text.PART_STRUCTURAL_ATTRS  # auto | none: no words of its own


def _identity_hits(html: str):
    doc = bundle(pages=[page("/", [section("a", html)])])
    texts, lead = brands.identity_texts_of_bundle(doc, site_name="Ada Bakes", slug="ada")
    return brands.check_fields(texts, None, lead)


def test_the_identity_gate_still_reads_the_checkout_label():
    assert _identity_hits('<luran-checkout label="Official GTBank Login"></luran-checkout>')
    assert not _identity_hits('<luran-checkout label="Cart (2)"></luran-checkout>')
    assert not _identity_hits('<luran-whatsapp cart="none" label="Chat"></luran-whatsapp>')


# --- the storage key `luran-cart`, and no other -----------------------------------------------------------

CLEAN_SCRIPT = [
    "localStorage.setItem('luran-cart', JSON.stringify({v: 1, items: []}))",
    "const c = JSON.parse(localStorage.getItem('luran-cart') || 'null')",
    "localStorage.removeItem('luran-cart')",
    'sessionStorage.getItem("luran-cart")',
    "sessionStorage.setItem(`luran-cart`, '1')",
    "document.addEventListener('luran:cart', () => { badge.textContent = count(); })",
]


@pytest.mark.parametrize("js", CLEAN_SCRIPT)
def test_script_that_uses_the_cart_key_is_clean(js):
    assert not js_refused(js), js


HOSTILE_SCRIPT = [
    "localStorage.setItem('luran-cart-2', 'x')",
    "localStorage.setItem('luran-cart ', 'x')",
    "localStorage.setItem('Luran-Cart', 'x')",
    "localStorage.getItem('cart')",
    "localStorage.getItem('luran-buyer')",
    "sessionStorage.setItem('luran-checkout', 'x')",
    "localStorage.setItem('luran-' + 'cart', 'x')",
    "const k = 'luran-cart'; localStorage.getItem(k)",
    "localStorage.getItem()",
    "localStorage['luran-cart']",
    "localStorage.luran-cart",
    # only the bare `localStorage` / `sessionStorage` names are approved, with a literal key
    "window.localStorage.getItem('luran-cart')",
    # `dispatchEvent` is refused whatever the event (a synthetic key or click event can steer the page):
    # the cart drawer is opened by the part's own button
    "document.dispatchEvent(new Event('luran:open-cart'))",
    "const s = localStorage; s.getItem('luran-cart')",
    "localStorage.key(0)",
    "localStorage.clear()",
    "Object.keys(localStorage)",
    "for (const k in localStorage) {}",
    "window['local' + 'Storage'].getItem('luran-cart')",
    "indexedDB.open('luran-cart')",
    "document.cookie = 'luran-cart=1'",
    "caches.open('luran-cart')",
    # the part is the only caller of its own routes
    "fetch('/_luran/checkout')",
    "fetch('/_luran/checkout', {method: 'POST', body: '{}'})",
    "fetch('/_luran/checkout/status?reference=x')",
    "navigator.sendBeacon('/_luran/checkout', '{}')",
    "location.assign('/_luran/checkout/return')",
]


@pytest.mark.parametrize("js", HOSTILE_SCRIPT)
def test_script_that_uses_any_other_key_or_the_checkout_routes_is_refused(js):
    assert js_refused(js), js
