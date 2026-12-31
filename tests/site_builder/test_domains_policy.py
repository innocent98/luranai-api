"""Which hostnames may be claimed: every refusal path of `domain_policy.clean` and the HTTP surface."""

import pytest

from app.core.config import settings
from app.site_builder import domain_policy
from app.site_builder.errors import SiteError
from tests.site_builder.domain_helpers import (  # noqa: F401  (fixtures)
    add_domain,
    domain_settings,
    zone,
)
from tests.site_builder.conftest import create_site, new_tenant


def refusal(raw, tenant_id=None) -> str:
    with pytest.raises(SiteError) as exc:
        domain_policy.clean(raw, tenant_id)
    assert exc.value.status_code == 422
    return exc.value.code


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        None,
        "https://www.example.ng",
        "www.example.ng/path",
        "www.example.ng:8443",
        "user@example.ng",
        "192.168.0.1",
        "10.0.0.5",
        "[::1]",
        "nodots",
        "exa mple.ng",
        "-bad-.example.ng",
        "a..example.ng",
        "under_score.example.ng",
        "x" * 64 + ".example.ng",
        "www.example.zzzznotatld",
    ],
)
def test_things_that_are_not_hostnames_are_invalid(raw):
    assert refusal(raw) == "domain_invalid"


@pytest.mark.parametrize(
    "raw", ["*.example.ng", "*example.ng", "foo.*.example.ng", " *.example.ng "]
)
def test_wildcards_are_refused(raw):
    assert refusal(raw) == "domain_wildcard"


@pytest.mark.parametrize(
    "raw", ["printer.local", "box.lan", "api.internal", "foo.test", "app.localhost", "x.home.arpa"]
)
def test_internal_names_are_refused(raw):
    assert refusal(raw) == "domain_internal"


@pytest.mark.parametrize("raw", ["co.uk", "com.ng", "github.io", "vercel.app", "com"])
def test_a_public_suffix_is_not_a_domain(raw):
    assert refusal(raw) in ("domain_public_suffix", "domain_invalid")


@pytest.mark.parametrize(
    "raw",
    [
        "sites.test",  # the sites domain itself
        "shop.sites.test",  # a subdomain of it (would shadow another tenant's slug)
        "a.b.sites.test",
        "SITES.TEST.",  # case and a trailing dot do not get around it
        "cname.sites.test",  # our CNAME target
        "luranai.com",
        "app.luranai.com",
        "staging-sites.luranai.com",
        "beyrictech.com",
    ],
)
def test_the_platform_and_our_own_domains_are_reserved(raw):
    assert refusal(raw) == "domain_reserved"


@pytest.mark.parametrize(
    "raw",
    [
        "paypa1.com",
        "kudabank-login.ng",
        "firs-tax-refund.com",
        "mypaypal.ng",
        "secure.gtbank-online.com",
    ],
)
def test_a_name_that_poses_as_a_bank_or_payment_brand_is_refused(raw):
    assert refusal(raw) == "domain_reserved"


@pytest.mark.parametrize(
    "raw",
    [
        "p\u0430ypal.com",  # a Cyrillic "a" inside a Latin word
        "w\u200bww.example.ng",  # a zero-width character
        "exam\u202eple.ng",  # a right-to-left override
    ],
)
def test_look_alike_and_hidden_characters_are_refused(raw):
    assert refusal(raw) in ("domain_idn_unsafe", "domain_invalid", "domain_reserved")


@pytest.mark.parametrize(
    "raw",
    [
        "secure.theirshop.com",
        "SECURE.MamaKitchen.NG.",
        "secure.mamakitchen.com.ng",
        "secure.www.theirshop.com",
        # the renderer serves only checkout on a `--secure` first label, so such a site would 404
        "shop--secure.mybiz.com",
        "SHOP--Secure.MyBiz.com.",
        "shop--secure.com",
        "a--secure.store.mybiz.com.ng",
    ],
)
def test_the_secure_address_of_a_domain_is_kept_for_it(raw):
    assert refusal(raw) == "domain_secure_reserved"


@pytest.mark.parametrize(
    "raw",
    [
        "secure.com",  # a business whose domain IS the word
        "secure.com.ng",
        "www.secure.com",
        "securely.theirshop.com",
        "shop.secure.theirshop.com",
        "shop-secure.mybiz.com",
        "shop--secured.mybiz.com",
    ],
)
def test_a_name_that_merely_contains_secure_is_accepted(raw):
    assert domain_policy.clean(raw) == raw


@pytest.mark.parametrize(
    "hostname,expected",
    [
        ("www.shop.example", "secure.shop.example"),
        ("shop.example", "secure.shop.example"),
        ("store.shop.example", "secure.store.shop.example"),
        ("wwwshop.example", "secure.wwwshop.example"),
    ],
)
def test_the_secure_name_sits_beside_www_not_under_it(hostname, expected):
    assert domain_policy.secure_hostname(hostname) == expected


def test_a_brand_exempt_tenant_may_use_a_brand_name(monkeypatch):
    monkeypatch.setattr(
        settings, "SITE_BRAND_EXEMPT_TENANTS", "11111111-1111-1111-1111-111111111111"
    )
    assert domain_policy.clean("kudabank-login.ng", "11111111-1111-1111-1111-111111111111")
    assert refusal("kudabank-login.ng", "22222222-2222-2222-2222-222222222222") == "domain_reserved"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("www.mamakitchen.ng", "www.mamakitchen.ng"),
        ("MamaKitchen.NG", "mamakitchen.ng"),
        ("mamakitchen.ng.", "mamakitchen.ng"),
        ("  shop.mamakitchen.com.ng  ", "shop.mamakitchen.com.ng"),
        (
            "b\u00fccher.example.de",
            "xn--bcher-kva.example.de",
        ),  # one honest alphabet: allowed, as punycode
        ("\u1ecdl\u00e1.ng", "xn--ll-2ia1d.ng"),  # Yoruba letters, Latin with diacritics
    ],
)
def test_ordinary_names_are_accepted_and_stored_as_ascii(raw, expected):
    host = domain_policy.clean(raw)
    assert host.isascii() and host == domain_policy.clean(host)
    assert host == expected or host.startswith("xn--") or "xn--" in host


@pytest.mark.parametrize(
    "host,apex",
    [
        ("mamakitchen.ng", True),
        ("mamakitchen.com.ng", True),
        ("example.co.uk", True),
        ("www.mamakitchen.ng", False),
        ("shop.mamakitchen.com.ng", False),
    ],
)
def test_apex_is_the_registrable_domain_itself(host, apex):
    assert domain_policy.apex_of(host) is apex


def test_the_http_endpoint_answers_422_with_the_code_and_creates_nothing(
    pg_client, db_session, zone, owner
):
    tenant, _user, headers = owner
    site = create_site(pg_client, headers)
    for raw, code in (
        ("*.mamakitchen.ng", "domain_wildcard"),
        ("shop.sites.test", "domain_reserved"),
        ("https://mamakitchen.ng", "domain_invalid"),
        ("co.uk", "domain_public_suffix"),
    ):
        body = add_domain(pg_client, headers, site["id"], raw, expect=422)
        assert body["code"] == code and body["message"]
    from app.db.models.site import SiteDomain

    assert db_session.query(SiteDomain).filter_by(tenant_id=tenant.id).count() == 0


# --- IDNA 2008 / UTS 46 (what browsers send), deviation characters refused ---------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("xn--fa-hia.de", "xn--fa-hia.de"),
        ("bücher.de", "xn--bcher-kva.de"),
        ("BÜCHER.DE", "xn--bcher-kva.de"),
        ("www.mamakitchen.ng", "www.mamakitchen.ng"),
    ],
)
def test_normalise_host_matches_what_browsers_send(raw, expected):
    from app.site_builder.hosts import normalise_host

    assert normalise_host(raw) == expected


@pytest.mark.parametrize("raw", ["faß.de", "σας.gr", "a\u200db.com", "a\u200cb.com", "ẞ.de"])
def test_deviation_characters_are_refused_not_silently_changed(raw):
    from app.site_builder.hosts import normalise_host

    assert normalise_host(raw) is None  # IDNA 2003 would turn faß.de into fass.de: a different name
