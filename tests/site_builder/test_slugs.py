"""Slug rules: format, reserved words, brand tokens, derivation and suggestions."""

import pytest

from app.db.models.site import Site
from app.site_builder import slugs
from app.site_builder.errors import SiteError
from tests.entitlements.helpers import make_tenant


@pytest.mark.parametrize(
    "slug,reason",
    [
        ("mama-nkechi", None),
        ("a1b", None),
        ("x" * 40, None),
        ("ab", "too_short"),
        ("x" * 41, "too_long"),
        ("Mama-Nkechi", "invalid_characters"),
        ("-mama", "invalid_characters"),
        ("mama-", "invalid_characters"),
        ("mama--nkechi", "invalid_characters"),
        ("xn--abc", "invalid_characters"),
        ("mama_nkechi", "invalid_characters"),
        ("mama.nkechi", "invalid_characters"),
        ("mama nkechi", "invalid_characters"),
        ("www", "reserved"),
        ("api", "reserved"),
        ("admin", "reserved"),
        ("login", "reserved"),
        ("paypal-checkout", "reserved"),
        ("my-gtbank-loans", "reserved"),
        ("luranai", "reserved"),
        ("kuda-kitchen", None),
        ("kudabank-login", "reserved"),
        ("opaypos", "reserved"),
        ("firsrefund", "reserved"),
        ("whatsapp-orders", None),  # a channel word, not an impersonation: same policy as names
        # these read like a shop's `--secure` checkout host
        ("victim-secure", "reserved"),
        ("secure-victim", "reserved"),
        ("a-shop-secure", "reserved"),
        ("my-secure-shop", None),
        ("securely-yours", None),
        ("securehomes", None),
        ("insecure", None),
        ("shop-secured", None),
    ],
)
def test_validate_slug(slug, reason):
    assert slugs.validate_slug(slug) == reason


def test_a_word_that_merely_contains_a_brand_is_allowed():
    # Only whole hyphen-separated tokens are blocked, so "visage" (contains "visa") is fine.
    assert slugs.validate_slug("visage-studio") is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Mama Nkechi's Kitchen", "mama-nkechis-kitchen"),
        ("  Ọlá & Sons  Ltd.  ", "ola-sons-ltd"),
        ("Crème Brûlée Café", "creme-brulee-cafe"),
        ("!!!", ""),
        ("A" * 80, "a" * 40),
        ("🍕 Pizza Place 🍕", "pizza-place"),
        ("Ṣọ́lá's Bàbá Ìbejì Stores", "solas-baba-ibeji-stores"),
        (
            "The Very Long Name Of The Famous Mama Nkechi Kitchen And Catering",
            "the-very-long-name-of-the-famous-mama",
        ),
        ("Nkechi" * 10, "nkechi" * 6 + "nkec"),
    ],
)
def test_slugify(text, expected):
    assert slugs.slugify(text) == expected


def test_derived_slug_is_numbered_when_taken(db_session):
    tenant = make_tenant(db_session, "professional")
    db_session.add(Site(tenant_id=tenant.id, name="x", slug="glow-salon"))
    db_session.flush()
    assert slugs.allocate_slug(db_session, None, "Glow Salon") == "glow-salon-2"


def test_derived_slug_from_an_unusable_name_still_gets_a_valid_slug(db_session):
    for name in ("!!", "Admin", "PayPal"):
        slug = slugs.allocate_slug(db_session, None, name)
        assert slugs.validate_slug(slug) is None, (name, slug)


def test_explicit_slug_is_refused_not_adjusted(db_session):
    tenant = make_tenant(db_session, "professional")
    db_session.add(Site(tenant_id=tenant.id, name="x", slug="glow-salon"))
    db_session.flush()
    with pytest.raises(SiteError) as taken:
        slugs.allocate_slug(db_session, "glow-salon", "whatever")
    assert taken.value.status_code == 409 and taken.value.code == "slug_taken"
    assert "glow-salon-2" in taken.value.extra["suggestions"]
    with pytest.raises(SiteError) as bad:
        slugs.allocate_slug(db_session, "Admin!", "whatever")
    assert (bad.value.status_code, bad.value.code) == (422, "slug_invalid")
    assert bad.value.extra["reason"] == "invalid_characters"


def test_explicit_slug_is_lower_cased_and_trimmed(db_session):
    assert slugs.allocate_slug(db_session, "  Fresh-Cuts ", "x") == "fresh-cuts"


def test_a_long_business_name_is_cut_at_a_word_not_in_the_middle_of_one(db_session):
    name = "The Very Long Name Of The Famous Mama Nkechi Kitchen And Catering"
    slug = slugs.allocate_slug(db_session, None, name)
    assert slug == "the-very-long-name-of-the-famous-mama"
    assert slugs.validate_slug(slug) is None and len(slug) <= slugs.MAX_LEN


@pytest.mark.parametrize("name", ["", "   ", "🍕🍕", "李小龍", "ab", "!!"])
def test_a_name_with_nothing_to_use_falls_back_to_the_second_name_then_a_random_one(
    db_session, name
):
    assert (
        slugs.allocate_slug(db_session, None, name, fallback_name="A bakery in Lagos")
        == "a-bakery-in-lagos"
    )
    random_slug = slugs.allocate_slug(db_session, None, name)
    assert random_slug.startswith("site-") and slugs.validate_slug(random_slug) is None


def test_a_reserved_business_name_gets_a_valid_address(db_session):
    # "Admin" and a brand are not usable as an address, so the slug is adjusted and the NAME is untouched
    assert slugs.allocate_slug(db_session, None, "Admin") == "admin-site"
    assert slugs.validate_slug(slugs.allocate_slug(db_session, None, "PayPal Pizza")) is None


def test_a_retired_address_is_not_handed_to_another_tenant(db_session):
    former = make_tenant(db_session, "professional")
    other = make_tenant(db_session, "professional")
    site = Site(tenant_id=former.id, name="Glow Salon", slug="glow-salon")
    db_session.add(site)
    db_session.flush()
    slugs.retire_slug(db_session, site)
    db_session.delete(site)
    db_session.flush()
    assert slugs.allocate_slug(db_session, None, "Glow Salon", other.id).startswith("glow-salon-")
    assert slugs.allocate_slug(db_session, None, "Glow Salon", former.id) == "glow-salon"


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Acme Secure", "acme-secure-site"),
        ("Secure Homes", "securehomes"),
        ("Secure", "securesite"),
        ("Secure Acme Secure", "secureacme-secure-site"),
        ("A" * 33 + " Secure", None),  # 40 characters: the suffix is added without overflowing
        ("A" * 33 + " Secure Services", None),  # cut right after "-secure"
    ],
)
def test_a_business_called_secure_still_gets_an_address(db_session, name, expected):
    slug = slugs.allocate_slug(db_session, None, name)
    assert slugs.validate_slug(slug) is None, (name, slug)
    assert not slug.startswith("site-"), "the address should still come from the name"
    if expected:
        assert slug == expected


@pytest.mark.parametrize("wanted", ["victim-secure", "secure-victim", "secure", "paypal-secure"])
def test_a_refused_secure_address_comes_with_others_that_work(db_session, wanted):
    with pytest.raises(SiteError) as refused:
        slugs.allocate_slug(db_session, wanted, "x")
    assert refused.value.code == "slug_taken"
    offered = refused.value.extra["suggestions"]
    assert offered and all(slugs.validate_slug(s) is None for s in offered), offered


@pytest.mark.parametrize(
    "wanted,first",
    [
        ("secure-paypal", "securesite"),
        ("secure-firs-lodge", "securelodge"),
        # no one word is the problem, but joined it reads as the brand ("securekuda")
        ("secure-kuda", "securesite"),
        ("secure-whatsapp", "securesite"),
    ],
)
def test_the_brand_word_is_dropped_before_the_secure_hyphen(db_session, wanted, first):
    """Joining first would glue "secure" to the brand and hide the word to drop."""
    offered = slugs.suggestions(db_session, wanted)
    assert len(offered) == 3 and offered[0] == first, offered
    assert all(slugs.validate_slug(s) is None for s in offered), offered


def test_a_site_for_a_business_called_secure_can_be_created(pg_client, db_session):
    from tests.site_builder.conftest import create_site, new_tenant

    _, _, headers = new_tenant(db_session)
    assert create_site(pg_client, headers, name="Acme Secure")["slug"] == "acme-secure-site"
