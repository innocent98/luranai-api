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
