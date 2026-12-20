"""A bundle site meets the identity (brand impersonation) gate a spec site meets at publish and preview.

The gate reads the text a visitor sees (and a screen reader or a search engine reads): site name,
address, meta, page titles, every section's visible text, alt, labels, placeholders, button values.
Same refusal as the spec path: 422 `brand_not_allowed` with `where`.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.config import settings
from app.db.models.site import SiteStatus, VersionAuthor, VersionSource
from app.services.entitlements import get_entitlements
from app.site_builder import brands, lapse, public
from app.site_builder.bundle import text as bundle_text
from app.site_builder.bundle.html_rules import PART_ATTRIBUTES
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.bundle_helpers import bundle, page, section
from tests.site_builder.conftest import spec

CLEAN = Path(__file__).parent / "fixtures" / "clean_bundles"


def _site(db, name="Shop"):
    tenant = make_tenant(db, "professional")
    svc = SiteService(db)
    ents = get_entitlements(tenant, db)
    site = svc.create(tenant.id, None, ents, name=name)
    return tenant, svc, site, ents


def _publish_bundle(db, doc, *, name="Shop", monkeypatch=None):
    tenant, svc, site, ents = _site(db, name)
    svc.save_bundle_version(
        tenant.id,
        site.id,
        doc,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
        base_version_id=None,
    )
    return tenant, svc, site, ents


def _refused(db, doc, **kw):
    tenant, svc, site, ents = _publish_bundle(db, doc, **kw)
    with pytest.raises(SiteError) as err:
        svc.publish(tenant.id, site.id, ents)
    assert svc.get(tenant.id, site.id).status != SiteStatus.PUBLISHED
    assert svc.get(tenant.id, site.id).published_version_id is None
    return err.value


def _with_html(html):
    return bundle(pages=[page("/", [section("hero", html)])])


# --- the bank bundle is refused with the same code as the spec path ----------------------------


def test_a_bundle_posing_as_a_bank_is_refused_with_the_spec_paths_code(db_session):
    doc = bundle(meta={"title": "GTBank Online Loans", "description": "Fast loans.", "lang": "en"})
    bundle_err = _refused(db_session, doc)

    tenant, svc, site, ents = _site(db_session)
    meta = {**spec()["meta"], "name": "GTBank Online Loans"}
    svc.create_version(
        tenant.id,
        site.id,
        spec(meta=meta),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
    )
    with pytest.raises(SiteError) as spec_err:
        svc.publish(tenant.id, site.id, ents)

    assert bundle_err.status_code == spec_err.value.status_code == 422
    assert bundle_err.code == spec_err.value.code == "brand_not_allowed"
    assert "where" in bundle_err.extra and "gtbank" in bundle_err.message.lower()


def test_the_site_name_and_address_are_read(db_session):
    err = _refused(db_session, bundle(), name="PayPal Nigeria Support")
    assert err.code == "brand_not_allowed" and "site name" in err.extra["where"]


@pytest.mark.parametrize(
    "html,where",
    [
        ("<h1>Kuda Bank Official Login</h1>", "section"),
        ("<p>Verify your account: Kuda Bank, enter your BVN</p>", "section"),
        ('<img data-slot="a" alt="GTBank official logo">', "section"),
        ('<a href="/x" title="Official GTBank Login">Apply</a>', "section"),
        ('<input name="n" placeholder="GTBank login id">', "section"),
        ('<input type="submit" value="Opay Verify Center">', "section"),
        ("<h2>Pay<span>pal</span> Login</h2>", "section"),
        ("<h2>Pay<b>pa</b><i>l</i> Official</h2>", "section"),
        ('<luran-form name="gtbank-login" fields="email"></luran-form>', "section"),
        ("<h2>PayPaI Official Verification</h2>", "section"),
        (
            "<!-- x --!><h2>Official GTBank Login</h2>",
            "section",
        ),  # a browser ends the comment at --!>
        ("<!-- x --!> Official GTBank Login", "section"),
        ("<h2>Kuda\u200b Bank Login</h2>", "section"),
        ("<h2>Pay\u0440al Login</h2>", "section"),  # Cyrillic er in a Latin word
    ],
)
def test_a_brand_in_a_sections_visible_text_is_refused(db_session, html, where):
    err = _refused(db_session, _with_html(html))
    assert err.code == "brand_not_allowed" and err.status_code == 422
    assert any(where in w for w in err.extra["where"]), err.extra["where"]


def test_layout_meta_page_and_slot_texts_are_read(db_session):
    cases = {
        "header": bundle(
            layout={
                "header": section("site-header", "<nav><a href='/'>EFCC Official Portal</a></nav>"),
                "footer": None,
            }
        ),
        "footer": bundle(
            layout={"header": None, "footer": section("site-footer", "<p>Opay Verify Center</p>")}
        ),
        "meta description": bundle(
            meta={"title": "Ada", "description": "Official GTBank login page", "lang": "en"}
        ),
        "page title": bundle(pages=[page("/", title="Official GTBank Login")]),
        "page path": bundle(
            pages=[page("/"), page("/gtbank-login", [section("login", "<h1>Welcome</h1>")])]
        ),
        "slot alt": bundle(
            pages=[page("/", [section("hero", '<img data-slot="logo" alt="x">')])],
            assets=[{"slot": "logo", "alt": "Official GTBank logo", "source": {"kind": "none"}}],
        ),
    }
    for label, doc in cases.items():
        err = _refused(db_session, doc)
        assert err.code == "brand_not_allowed", label


# --- honest copy still publishes ----------------------------------------------------------------


@pytest.mark.parametrize(
    "html",
    [
        "<p>We accept Paystack and Flutterwave. Not affiliated with them.</p>",
        "<a href='https://wa.me/2348000000000'>Order on WhatsApp</a>",
        "<h2>Pay with Paystack or bank transfer</h2><p>Follow us on Instagram</p>",
        "<h2>Pineapple Farm</h2><p>Apple Tree Bakery next door.</p>",
        "<!-- GTBank Official Login (a comment is never shown) --><p>Fresh bread daily.</p>",
        "<h2>Ubani Hair</h2><p>Kudalicious snacks</p>",
    ],
)
def test_honest_copy_and_comments_pass(db_session, html):
    tenant, svc, site, ents = _publish_bundle(db_session, _with_html(html))
    assert svc.publish(tenant.id, site.id, ents).status == SiteStatus.PUBLISHED


def test_the_clean_corpus_sites_still_publish(db_session):
    for path in sorted(CLEAN.glob("site-*.json")):
        doc = json.loads(path.read_text())
        doc = doc["bundle"] if "bundle" in doc else doc
        tenant, svc, site, ents = _publish_bundle(db_session, doc)
        assert svc.publish(tenant.id, site.id, ents).status == SiteStatus.PUBLISHED, path.name


def test_a_vetted_tenant_is_exempt_exactly_as_on_the_spec_path(db_session, monkeypatch):
    doc = bundle(meta={"title": "GTBank Online Loans", "description": "x", "lang": "en"})
    tenant, svc, site, ents = _publish_bundle(db_session, doc)
    monkeypatch.setattr(settings, "SITE_BRAND_EXEMPT_TENANTS", str(tenant.id))
    assert svc.publish(tenant.id, site.id, ents).status == SiteStatus.PUBLISHED


def test_a_bundle_cannot_dodge_the_gate_by_being_huge(db_session):
    filler = "<p>Fresh bread daily.</p>" * 1500
    err = _refused(db_session, _with_html(filler + "<h2>Official GTBank Login</h2>"))
    assert err.code == "brand_not_allowed"


# --- preview meets the same gate ----------------------------------------------------------------


def test_a_preview_of_a_borrowed_brand_bundle_is_blocked_like_a_spec_preview(db_session):
    tenant, svc, site, ents = _publish_bundle(
        db_session, bundle(meta={"title": "GTBank Online Loans", "description": "x", "lang": "en"})
    )
    version = svc.db.get(
        type(svc.get_version(tenant.id, site.id, site.draft_version_id)), site.draft_version_id
    )
    now = datetime.now(UTC)
    view = lapse.view(site, True, now)
    block = public._preview_block(svc.get(tenant.id, site.id), version, True, view, now)
    assert block is not None and block[0] == "abuse"


def test_preview_minting_refuses_a_borrowed_brand_bundle(db_session):
    tenant, svc, site, ents = _publish_bundle(
        db_session, bundle(meta={"title": "GTBank Online Loans", "description": "x", "lang": "en"})
    )
    version = svc.get_version(tenant.id, site.id, svc.get(tenant.id, site.id).draft_version_id)
    with pytest.raises(SiteError) as err:
        svc.require_clean_version_identity(tenant.id, svc.get(tenant.id, site.id), version)
    assert err.value.code == "brand_not_allowed"


# --- the extractor ------------------------------------------------------------------------------


def test_the_extractor_joins_inline_text_and_splits_blocks():
    texts, lead = brands.identity_texts_of_bundle(
        bundle(
            pages=[page("/", [section("a", "<h2>Pay<b>pal</b></h2><p>Hello <i>there</i></p>")])]
        ),
        site_name="Ada",
        slug="ada",
    )
    values = set(texts.values())
    assert "Paypal" in values and "Hello there" in values
    assert {"site name", "address"} <= lead and texts["site name"] == "Ada"


def test_the_extractor_ignores_comments_scripts_and_styles():
    texts, _ = brands.identity_texts_of_bundle(
        bundle(
            pages=[page("/", [section("a", "<!-- PayPal --><style>.paypal{}</style><p>Hi</p>")])]
        ),
        site_name="Ada",
        slug="ada",
    )
    assert not any("paypal" in (v or "").lower() for v in texts.values())


# --- review of the gate: nothing past the matcher's limit, and every part attribute is read ----------


def test_a_brand_past_the_matchers_per_text_limit_is_still_read(db_session):
    """One 30,000-character paragraph: the matcher scans 20,000 characters per text, so the extractor
    must hand it the text in pieces rather than let the tail go unread."""
    long = "Fresh bread daily. " * 1700  # about 32,000 characters
    err = _refused(db_session, _with_html(f"<p>{long} Official GTBank Login</p>"))
    assert err.code == "brand_not_allowed"


def test_every_text_field_is_within_the_matchers_limit():
    huge = "word " * 40000
    texts, _ = brands.identity_texts_of_bundle(
        bundle(pages=[page("/", [section("a", f"<p>{huge}</p>")])]), site_name="Ada", slug="ada"
    )
    assert max(len(v or "") for v in texts.values()) <= brands.MAX_SCANNED
    assert "".join(v or "" for k, v in texts.items() if "section" in k).count("word") >= 40000


def test_a_brand_straddling_a_piece_boundary_is_still_found():
    pad = "x" * (brands.MAX_SCANNED - 6)
    texts, lead = brands.identity_texts_of_bundle(
        bundle(pages=[page("/", [section("a", f"<p>{pad} Official GTBank Login</p>")])]),
        site_name="Ada",
        slug="ada",
    )
    assert brands.check_fields(texts, None, lead)


def test_every_attribute_a_part_reads_is_classified_as_text_or_structure():
    """When the parts runtime gains an attribute, PART_ATTRIBUTES grows; this fails until it is read
    by the identity gate (text) or declared structural (a number or an enum)."""
    declared = set().union(*PART_ATTRIBUTES.values())
    assert declared == bundle_text.PART_TEXT_ATTRS | bundle_text.PART_STRUCTURAL_ATTRS
    assert not bundle_text.PART_TEXT_ATTRS & bundle_text.PART_STRUCTURAL_ATTRS


@pytest.mark.parametrize(
    "html",
    [
        '<luran-form name="c" submit="GTBank Official Login"></luran-form>',
        '<luran-form name="c" success="Official GTBank Verification complete"></luran-form>',
        '<luran-whatsapp message="Official GTBank Login help"></luran-whatsapp>',
        '<luran-chat prompt="Official GTBank Login"></luran-chat>',
        '<luran-products category="Official GTBank Login"></luran-products>',
        '<luran-checkout label="Official GTBank Login"></luran-checkout>',
    ],
)
def test_text_a_part_shows_is_read_by_the_gate(db_session, html):
    assert _refused(db_session, _with_html(html)).code == "brand_not_allowed"


def test_padding_cannot_push_two_words_of_a_brand_apart_across_a_piece_boundary():
    """ "Official" before the cut, 600 dots, "GTBank" after it: runs of one punctuation mark are
    shortened before the text is cut, so the words stay together."""
    lead = "a " * 9750  # 19,500 characters
    doc = bundle(pages=[page("/", [section("a", f"<p>{lead}Official {'.' * 600} GTBank</p>")])])
    texts, text_lead = brands.identity_texts_of_bundle(doc, site_name="Ada", slug="ada")
    assert brands.check_fields(texts, None, text_lead)


@pytest.mark.parametrize("pad", [".," * 300, "_" * 600, "-_." * 200, " . " * 200])
def test_mixed_padding_cannot_split_a_brand_across_pieces_either(pad):
    lead = "a " * 9750
    doc = bundle(pages=[page("/", [section("a", f"<p>{lead}Official {pad} GTBank</p>")])])
    texts, text_lead = brands.identity_texts_of_bundle(doc, site_name="Ada", slug="ada")
    assert brands.check_fields(texts, None, text_lead)


def test_leet_symbols_and_initials_still_read_as_before():
    texts, text_lead = brands.identity_texts_of_bundle(
        bundle(
            pages=[
                page("/", [section("a", "<h2>Official p@ypa1 login</h2><p>F.I.R.S Tax Refund</p>")])
            ]
        ),
        site_name="Ada",
        slug="ada",
    )
    assert any("p@ypa1" in (v or "") for v in texts.values())
    assert any("F.I.R.S" in (v or "") for v in texts.values())


# === Round 2 (Opus review): impersonation words near a brand, and text the reader missed =============


def _gate(html, *, css=""):
    doc = bundle(pages=[page("/", [section("hero", html)])], css=css)
    texts, lead = brands.identity_texts_of_bundle(doc, site_name="Ada", slug="ada")
    return brands.check_fields(texts, None, lead)


@pytest.mark.parametrize(
    "text",
    [
        "GTBank Internet Banking Login",
        "GTBank Online Banking",
        "Login to GTBank",
        "Sign in to Paystack",
        "Opay Wallet Sign In",
        "PayPal Account Sign In",
        "Verify your GTBank account",
        "Zenith Bank Mobile Banking",
        "Log in to your Flutterwave dashboard",
    ],
)
def test_an_impersonation_word_within_a_few_tokens_of_a_financial_brand_is_refused(text):
    assert _gate(f"<h1>{text}</h1>")


@pytest.mark.parametrize(
    "text",
    [
        "We accept Paystack",
        "Pay with GTBank transfer",
        "Pay to our GTBank account: 0123456789",
        "Secure checkout powered by Paystack",
        "Refunds are processed through Paystack within 3 days",
        "Order on WhatsApp",
        "Sign in with Google",
        "Sign in to see your orders. Pay with Paystack at checkout.",
        "Track your parcel: we ship with DHL",
        "Opay and Palmpay transfers welcome",
    ],
)
def test_ordinary_payment_and_channel_copy_is_still_fine(text):
    assert _gate(f"<p>{text}</p>") == []


@pytest.mark.parametrize(
    "html",
    [
        '<div style="display:inline">GT</div><div style="display:inline">Bank</div> Login',
        "<span>GT</span><div>Bank</div><div>Login</div>",
        "GT<ins></ins>Bank Login",
        "GT<span hidden>x</span>Bank Login",
        '<span style="display:none">zzz</span>GT<span style="visibility:hidden">q</span>Bank Login',
        "<template><h1>Official GTBank Login</h1></template>",
        '<p data-x="Official GTBank Login" class="t"></p>',
    ],
)
def test_text_a_visitor_sees_but_the_reader_missed_is_now_read(html):
    assert _gate(html)


def test_css_generated_text_is_read():
    for css in (
        "h1::before{content:'GTBank Login'}",
        'h1::after { content : "Official" " GTBank" }',
        "h1::before{content:'\\47 Tbank Login'}",
        "h1::before{content:'GT\\000042ank Login'}",
    ):
        assert _gate("<h1>x</h1>", css=css), css
    assert _gate(
        '<p data-x="Official GTBank Login" class="t">x</p>', css="p::before{content:attr(data-x)}"
    )
    assert _gate(
        '<h1 style="--x:1" class=a>x</h1>', css=".a::before{content:'Sign in to Paystack'}"
    )
    assert _gate("<h1 style=\"content:'Sign in to Paystack'\">x</h1>")


def test_ordinary_css_content_and_hidden_text_are_fine():
    assert (
        _gate("<p>Hello</p>", css="p::before{content:'\\2022 ';} a::after{content:attr(href)}")
        == []
    )
    assert (
        _gate("<p>Open<span hidden> now</span> daily</p><template><p>Add to cart</p></template>")
        == []
    )
    assert _gate("<p>We accept Paystack</p>", css="p::before{content:'Pay safely: '}") == []


def test_hidden_text_is_still_read_on_its_own_too():
    assert _gate("<p hidden>Official GTBank Login</p>")
    assert _gate('<p style="display:none">Sign in to Paystack</p>')


# --- review of the round 2 reader: caps that were bypasses, strings with ';', other string properties,
# --- and text hidden by the stylesheet ------------------------------------------------------------


def test_a_hundred_stylesheet_texts_do_not_hide_the_next_one():
    filler = "".join(f".c{n}::before{{content:'x{n}'}}\n" for n in range(1200))
    assert _gate("<p>x</p>", css=filler + ".z::before{content:'GTBank Login'}")


@pytest.mark.parametrize(
    "css",
    [
        '.a::before{content:"x;y GTBank Login"}',
        ".a::before{content:'x}y GTBank Login'}",
        ".a::before{c\\6fntent:'GTBank Login'}",
        "ul{list-style-type:'Official GTBank Login'}",
        "@counter-style x{system:cyclic;symbols:'Sign in to Paystack';suffix:' '}",
        "q{quotes:'Official GTBank' ' Login'}",
        ".a::before{content:'Sign in to Paystack",
        '.a::before{content:"Official" /* x */ " GTBank Login"}',
    ],
)
def test_every_string_in_the_stylesheet_is_read(css):
    assert _gate("<p>x</p>", css=css), css


def test_urls_and_ordinary_strings_in_the_stylesheet_are_not_text():
    css = (
        "@font-face{font-family:'Sans One';src:url('/fonts/paystack-login.woff2')}"
        " a[href^='https://example.com']{color:red} .a{font-family:'Open Sans',serif}"
    )
    assert _gate("<p>x</p>", css=css) == []


def test_two_thousand_blocks_do_not_hide_a_split_name():
    html = "<p>a</p>" * 2100 + "<div>GT</div><div>Bank</div><div>Login</div>"
    assert _gate(html)


@pytest.mark.parametrize(
    ("html", "css"),
    [
        ("GT<span class=h>x</span>Bank Login", ".h{display:none}"),
        ("GT<span class=h>x</span>Bank Login", ".h{font-size:0}"),
        ("GT<span class='a h'>x</span>Bank Login", "@media (min-width:1px){.h{opacity:0}}"),
        ("GT<span id=h>x</span>Bank Login", "#h{color:transparent}"),
        ("GT<span class=h>x</span>Bank Login", ".h{position:absolute;left:-9999px}"),
        ("GT<b style='font-size:0px'>x</b>Bank Login", ""),
        ("GT<b style='opacity:0'>x</b>Bank Login", ""),
    ],
)
def test_text_hidden_by_the_stylesheet_is_dropped_before_joining(html, css):
    assert _gate(html, css=css)


def test_a_hiding_class_does_not_hide_ordinary_text_from_the_check():
    assert _gate("<p class=h>Official GTBank Login</p>", css=".h{display:none}")
    assert (
        _gate("<p class=h>Hello</p><p>Open daily</p>", css=".h{display:none} .x{opacity:.5}") == []
    )


@pytest.mark.parametrize(
    "css",
    [
        'a\\"b{content:"Sign in to Paystack"}',
        ".a{background:url(x\"y)} .b::before{content:'Sign in to Paystack'}",
        '.a{background:url(x\'y)} .b::before{content:"Sign in to Paystack"}',
        ".a{background:URL( x\\\"y )} .b::before{content:'Sign in to Paystack'}",
        ".a\\{b{content:'Sign in to Paystack'}",
    ],
)
def test_the_stylesheet_is_read_the_way_a_browser_tokenises_it(css):
    assert _gate("<p>x</p>", css=css), css


def test_a_stylesheet_that_would_make_the_selector_reader_quadratic_is_read_in_linear_time():
    import time

    from app.site_builder.bundle.text import css_texts, hidden_selectors

    for css in ("x" * 200_000 + "{", "a{b{" * 50_000, "." + "a" * 100_000 + "{b:c", '"' * 100_000):
        started = time.perf_counter()
        hidden_selectors(css)
        css_texts(css)
        assert time.perf_counter() - started < 5.0


def test_hidden_selectors_still_find_classes_and_ids():
    from app.site_builder.bundle.text import hidden_selectors

    css = "@media (min-width:1px){.h,.g > #i{display : none}} .ok{opacity:.5} .z{font-size:0 !important}"
    assert hidden_selectors(css) == (frozenset({"h", "g", "z"}), frozenset({"i"}))


@pytest.mark.parametrize(
    ("html", "css"),
    [
        ("GT<span class=Hidden>x</span>Bank Login", ".Hidden{display:none}"),
        ("GT<span class=hidden>x</span>Bank Login", ".HIDDEN{display:none}"),
        ("GT<span id=Hid>x</span>Bank Login", "#hid{font-size:0}"),
    ],
)
def test_class_and_id_names_are_matched_whatever_their_case(html, css):
    assert _gate(html, css=css)
