"""The secure address of a site: which hosts are one, and what they may do.

Checkout lives on `<slug>--secure.<sites domain>` (always) or `secure.<custom domain>` (when the owner
published that record and it has a certificate). Review Focus 1 and 2: a shop that is not showing sells
nothing there, and a missing `secure.` record never stops a buyer.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.core.config import settings
from app.db.models.site import (
    BOUND_DOMAIN_STATUSES,
    DomainKind,
    DomainStatus,
    Site,
    SiteDomain,
    SiteRetiredDomain,
    SiteSlugAlias,
    SiteStatus,
)
from app.db.models.site_commerce import SiteOrder
from app.db.models.tenant import Tenant, TenantStatus
from app.site_builder import addresses, domains, secure_hosts
from app.site_builder.domain_policy import secure_hostname
from app.site_builder.slugs import validate_slug
from tests.entitlements.helpers import make_tenant
from tests.site_builder.commerce_helpers import (  # noqa: F401  (fixtures)
    _checkout_settings,
    checkout_body,
    get_config,
    get_return,
    make_offering,
    make_order,
    paystack,
    post_checkout,
    set_keys,
)
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    BASE,
    KEY,
    by_host,
    host_of,
    public_api_settings,
    published_site,
    renderer,
    secure_host_of,
)

SECURE_HOST = "/api/v1/public/sites/secure-host"


def lookup(client, host, key=KEY):
    return client.get(SECURE_HOST, params={"host": host}, headers=renderer(key))


def _assert_public_404(r):
    """The renderer reads any other 404 body as an outage and answers 503."""
    assert r.status_code == 404, r.text
    body = r.json()
    assert set(body) == {"error"} and body["error"]["code"] == "site_not_found", body
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]


def make_site(db, *, status=SiteStatus.PUBLISHED, slug=None):
    tenant = make_tenant(db, "professional")
    site = Site(tenant_id=tenant.id, name="S", slug=slug or f"s-{uuid4().hex[:8]}", status=status)
    db.add(site)
    db.commit()
    return site


def add_row(db, site, hostname, *, status=DomainStatus.ACTIVE, primary=False, report=None):
    row = SiteDomain(
        site_id=site.id,
        tenant_id=site.tenant_id,
        hostname=hostname,
        kind=DomainKind.CUSTOM,
        status=status,
        is_primary=primary,
        dns_report=report,
    )
    db.add(row)
    db.commit()
    return row


READY = {"secure": "ok", "secure_tls": "ok"}


# --- the two shapes -------------------------------------------------------------------------------------


def test_the_platform_secure_host_is_the_slug_with_a_double_hyphen_suffix(db_session):
    site = make_site(db_session)
    assert secure_hosts.platform_secure_host(site) == f"{site.slug}--secure.{BASE}"


def test_there_is_no_platform_secure_host_without_a_sites_domain(db_session, monkeypatch):
    site = make_site(db_session)
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "")
    assert secure_hosts.platform_secure_host(site) is None
    assert secure_hosts.checkout_host(db_session, site) is None
    assert secure_hosts.resolve_secure_host(db_session, f"{site.slug}--secure.{BASE}") is None


def test_no_site_can_be_named_like_a_secure_host():
    assert validate_slug("shop--secure") is not None


def test_nobody_can_take_secure_as_a_site_address(pg_client, db_session):
    """`secure.<sites domain>` reads as the platform's own checkout: a tenant's site must not be there."""
    from tests.site_builder.conftest import URL, create_site, new_tenant

    assert validate_slug("secure") == "reserved"
    _, _, headers = new_tenant(db_session)
    r = pg_client.post(URL, json={"name": "Shop", "slug": "secure"}, headers=headers)
    assert r.status_code == 409 and r.json()["code"] == "slug_taken", r.text
    # a business that is merely called that still gets a site, at another address
    assert create_site(pg_client, headers, name="Secure")["slug"] != "secure"


def test_the_longest_slug_still_makes_a_legal_dns_label(db_session):
    from app.site_builder.hosts import normalise_host

    site = make_site(db_session, slug="a" * 40)
    host = secure_hosts.platform_secure_host(site)
    assert normalise_host(host) == host


@pytest.mark.parametrize("status", list(SiteStatus))
def test_the_platform_shape_resolves_whatever_the_sites_status(db_session, status):
    site = make_site(db_session, status=status)
    found = secure_hosts.resolve_secure_host(db_session, f"{site.slug}--secure.{BASE}")
    assert found.id == site.id


@pytest.mark.parametrize(
    "shape",
    [
        "{slug}.{base}",  # the public address is not a secure one
        "{slug}-secure.{base}",
        "{slug}--secure--secure.{base}",
        "--secure.{base}",
        "secure.{slug}.{base}",
        "x.{slug}--secure.{base}",
        "{slug}--secure.{base}.evil.example",
        "{slug}--secure.evil{base}",
        "{slug}--secure.example",
        "nobody--secure.{base}",
        "secure.{base}",
        "{base}",
        "",
    ],
)
def test_nothing_else_on_the_sites_domain_is_a_secure_host(db_session, shape):
    site = make_site(db_session)
    host = shape.format(slug=site.slug, base=BASE)
    assert secure_hosts.resolve_secure_host(db_session, host) is None


def _alias(db, site, slug, *, days):
    db.add(
        SiteSlugAlias(
            slug=slug,
            site_id=site.id,
            tenant_id=site.tenant_id,
            expires_at=datetime.now(UTC) + timedelta(days=days),
        )
    )
    db.commit()


def test_an_old_address_keeps_its_secure_host_while_it_redirects(db_session):
    """A buyer who is paying when the owner renames the site comes back to the old secure host."""
    site = make_site(db_session)
    _alias(db_session, site, "old-name", days=5)
    assert secure_hosts.resolve_secure_host(db_session, f"old-name--secure.{BASE}").id == site.id


def test_an_expired_old_address_has_no_secure_host(db_session):
    site = make_site(db_session)
    _alias(db_session, site, "old-name", days=-1)
    assert secure_hosts.resolve_secure_host(db_session, f"old-name--secure.{BASE}") is None


@pytest.mark.parametrize(
    "domain, secure",
    [
        ("www.shop.example", "secure.shop.example"),
        ("shop.example", "secure.shop.example"),
        ("store.shop.example", "secure.store.shop.example"),
    ],
)
def test_secure_dot_resolves_through_the_active_domain(db_session, domain, secure):
    site = make_site(db_session)
    add_row(db_session, site, domain)
    assert secure_hosts.resolve_secure_host(db_session, secure).id == site.id


def test_only_the_exact_secure_name_of_a_domain_resolves(db_session):
    site = make_site(db_session)
    add_row(db_session, site, "www.shop.example")
    for host in (
        "secure.www.shop.example",
        "secure.secure.shop.example",
        "secure.store.shop.example",
        "secure.example",
        "shop.example",
        "www.shop.example",
    ):
        assert secure_hosts.resolve_secure_host(db_session, host) is None, host


@pytest.mark.parametrize("status", [s for s in DomainStatus if s != DomainStatus.ACTIVE])
def test_a_domain_that_is_not_active_has_no_secure_host(db_session, status):
    site = make_site(db_session)
    add_row(db_session, site, "www.shop.example", status=status, report=dict(READY))
    assert secure_hosts.resolve_secure_host(db_session, "secure.shop.example") is None


@pytest.mark.parametrize(
    "hostname, expected",
    [
        # `www` IS the registrable name here: dropping it would name somebody else's domain
        ("www.com", "secure.www.com"),
        ("www.com.ng", "secure.www.com.ng"),
        ("www.github.io", "secure.www.github.io"),
        ("www.shop.com", "secure.shop.com"),
        ("www.shop.com.ng", "secure.shop.com.ng"),
    ],
)
def test_the_secure_name_never_leaves_the_owners_own_domain(hostname, expected):
    assert secure_hostname(hostname) == expected


def test_the_owner_of_www_com_gets_no_say_over_secure_com(db_session):
    site = make_site(db_session)
    add_row(db_session, site, "www.com", report=dict(READY))
    assert secure_hosts.resolve_secure_host(db_session, "secure.com") is None
    assert secure_hosts.resolve_secure_host(db_session, "secure.www.com").id == site.id


@pytest.mark.parametrize("first", ["shop.example", "www.shop.example"])
def test_when_two_sites_share_a_secure_name_the_bare_domain_has_it(db_session, first):
    """`secure.shop.example` lives in the zone of `shop.example`: proving `www.shop.example` (which can
    be delegated on its own) must not take the bare domain's checkout, whichever was added first."""
    bare, www = make_site(db_session), make_site(db_session)
    rows = {"shop.example": bare, "www.shop.example": www}
    for name in sorted(rows, key=lambda n: n != first):
        add_row(db_session, rows[name], name, primary=True, report=dict(READY))
    assert secure_hosts.resolve_secure_host(db_session, "secure.shop.example").id == bare.id
    assert secure_hosts.checkout_host(db_session, bare) == "secure.shop.example"
    # the other shop is never sent to a host that would sell the first shop's goods
    assert secure_hosts.checkout_host(db_session, www) == f"{www.slug}--secure.{BASE}"


def _hold(db, hostname, tenant_id, *, until, abuse=False):
    db.add(
        SiteRetiredDomain(
            hostname=hostname,
            former_tenant_id=tenant_id,
            reserved_until=until,
            abuse_hold=abuse,
        )
    )
    db.commit()


def _assert_www_owns_nothing(db, site):
    """No host, no checkout URL and no certificate for `secure.shop.example`."""
    assert secure_hosts.resolve_secure_host(db, "secure.shop.example") is None
    assert secure_hosts.checkout_host(db, site) == f"{site.slug}--secure.{BASE}"
    assert not domains.may_issue_certificate(db, "secure.shop.example")
    assert domains.certificate_hostnames(db) == ["www.shop.example"]


def _assert_www_owns_the_secure_name(db, site):
    assert secure_hosts.resolve_secure_host(db, "secure.shop.example").id == site.id
    assert secure_hosts.checkout_host(db, site) == "secure.shop.example"
    assert domains.certificate_hostnames(db) == ["secure.shop.example", "www.shop.example"]


@pytest.mark.parametrize("status", [s for s in BOUND_DOMAIN_STATUSES if s != DomainStatus.ACTIVE])
def test_www_owns_no_secure_name_while_another_tenant_has_the_bare_domain_bound(db_session, status):
    """The bare domain's owner has proved it but is not live yet: `secure.` is already theirs."""
    www, bare = make_site(db_session), make_site(db_session)
    add_row(db_session, www, "www.shop.example", primary=True, report=dict(READY))
    add_row(db_session, bare, "shop.example", status=status)
    # (a bare name waiting for its certificate is listed itself; its `secure.` name is nobody's yet)
    assert secure_hosts.resolve_secure_host(db_session, "secure.shop.example") is None
    assert secure_hosts.checkout_host(db_session, www) == f"{www.slug}--secure.{BASE}"
    assert not domains.may_issue_certificate(db_session, "secure.shop.example")
    assert "secure.shop.example" not in domains.certificate_hostnames(db_session)


@pytest.mark.parametrize(
    "status", [DomainStatus.PENDING_DNS, DomainStatus.FAILED, DomainStatus.REMOVED]
)
def test_an_unproven_claim_on_the_bare_domain_takes_nothing_from_www(db_session, status):
    """Anyone can type a name in: only a PROVEN claim counts."""
    www, stranger = make_site(db_session), make_site(db_session)
    add_row(db_session, www, "www.shop.example", primary=True, report=dict(READY))
    add_row(db_session, stranger, "shop.example", status=status)
    _assert_www_owns_the_secure_name(db_session, www)


def test_the_same_tenants_bare_claim_takes_nothing_from_www(db_session):
    www = make_site(db_session)
    add_row(db_session, www, "www.shop.example", primary=True, report=dict(READY))
    add_row(db_session, www, "shop.example", status=DomainStatus.VERIFIED)
    _assert_www_owns_the_secure_name(db_session, www)


@pytest.mark.parametrize(
    "days, abuse, own, blocked",
    [
        (None, False, False, True),  # held for good
        (5, False, False, True),
        (-1, False, False, False),  # the hold has ended
        (None, False, True, False),  # held for this very tenant
        (-1, True, False, True),  # an abuse hold never ends, for anybody
        (-1, True, True, True),
    ],
)
def test_www_owns_no_secure_name_while_the_bare_domain_is_held(
    db_session, days, abuse, own, blocked
):
    www = make_site(db_session)
    add_row(db_session, www, "www.shop.example", primary=True, report=dict(READY))
    holder = www.tenant_id if own else make_tenant(db_session, "professional").id
    until = None if days is None else datetime.now(UTC) + timedelta(days=days)
    _hold(db_session, "shop.example", holder, until=until, abuse=abuse)
    check = _assert_www_owns_nothing if blocked else _assert_www_owns_the_secure_name
    check(db_session, www)


# --- where checkout happens -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "report",
    [
        None,
        {},
        {"secure": "missing"},
        {"secure": "unknown", "secure_tls": "ok"},
        {"secure": "missing", "secure_tls": "ok"},
        {"secure": "ok"},
        {"secure": "ok", "secure_tls": "failed"},
        {"secure": "ok", "secure_tls": "unknown"},
    ],
)
def test_checkout_stays_on_the_platform_until_the_secure_name_is_ready(db_session, report):
    site = make_site(db_session)
    add_row(db_session, site, "www.shop.example", primary=True, report=report)
    assert secure_hosts.checkout_host(db_session, site) == f"{site.slug}--secure.{BASE}"


def test_checkout_moves_to_the_custom_secure_name_when_it_is_ready(db_session):
    site = make_site(db_session)
    add_row(db_session, site, "www.shop.example", primary=True, report=dict(READY))
    assert secure_hosts.checkout_host(db_session, site) == "secure.shop.example"


def test_checkout_follows_the_primary_domain_only(db_session):
    site = make_site(db_session)
    add_row(db_session, site, "www.other.example", report=dict(READY))
    add_row(db_session, site, "www.shop.example", primary=True, report={"secure": "missing"})
    assert secure_hosts.checkout_host(db_session, site) == f"{site.slug}--secure.{BASE}"


def test_checkout_without_a_custom_domain_is_on_the_platform(db_session):
    site = make_site(db_session)
    assert secure_hosts.checkout_host(db_session, site) == f"{site.slug}--secure.{BASE}"


# --- what the renderer is told about a secure host ------------------------------------------------------


@pytest.fixture
def shop(pg_client, db_session, paystack):
    """A published site whose tenant has test keys and one priced offering."""
    tenant, _, headers, site = published_site(pg_client, db_session)
    set_keys(db_session, tenant)
    rice = make_offering(db_session, tenant, name="Jollof rice (family pack)", price=2500)
    return tenant, site, rice


def test_secure_host_answers_for_both_shapes(pg_client, db_session, shop):
    tenant, site, rice = shop
    row = db_session.get(Site, UUID(site["id"]))
    r = lookup(pg_client, secure_host_of(site))
    assert r.status_code == 200, r.text
    sign_in_off = {"enabled": False, "required": False}
    assert r.json() == {
        "siteId": site["id"],
        "publicHost": host_of(site),
        "state": "published",
        "signIn": sign_in_off,
    }
    assert r.headers["cache-control"] == "no-store"
    add_row(db_session, row, "www.shop.example", primary=True)
    custom = lookup(pg_client, "SECURE.Shop.Example.")
    assert custom.json() == {
        "siteId": site["id"],
        "publicHost": "www.shop.example",
        "state": "published",
        "signIn": sign_in_off,
    }


@pytest.mark.parametrize(
    "host",
    [
        "nobody--secure.sites.test",
        "secure.sites.test",
        "secure.nobody.example",
        "not a host",
        "1.2.3.4",
        "a:80",
        "",
        "secure." + "x" * 400 + ".example",
    ],
)
def test_secure_host_is_404_for_anything_else(pg_client, shop, host):
    _assert_public_404(lookup(pg_client, host))


def test_secure_host_is_404_for_a_public_host_and_without_a_host(pg_client, shop):
    tenant, site, rice = shop
    _assert_public_404(lookup(pg_client, host_of(site)))
    _assert_public_404(pg_client.get(SECURE_HOST, headers=renderer()))


def test_secure_host_needs_the_renderer_key(pg_client, shop):
    tenant, site, rice = shop
    params = {"host": secure_host_of(site)}
    assert pg_client.get(SECURE_HOST, params=params).status_code == 401
    assert lookup(pg_client, secure_host_of(site), key="x" * 40).status_code == 401


def test_the_public_lookup_does_not_know_the_secure_hosts(pg_client, db_session, shop):
    tenant, site, rice = shop
    add_row(db_session, db_session.get(Site, UUID(site["id"])), "www.shop.example")
    assert by_host(pg_client, secure_host_of(site)).status_code == 404
    assert by_host(pg_client, "secure.shop.example").status_code == 404


def _suspend(db, tenant, site):
    db.get(Site, UUID(site["id"])).status = SiteStatus.SUSPENDED


def _unpublish(db, tenant, site):
    db.get(Site, UUID(site["id"])).status = SiteStatus.DRAFT


def _deactivate(db, tenant, site):
    db.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED


def _lapse(db, tenant, site):
    db.get(Tenant, tenant.id).subscription_status = "canceled"
    db.get(Site, UUID(site["id"])).plan_lapsed_at = datetime.now(UTC) - timedelta(
        days=settings.SITE_PLAN_GRACE_DAYS + 1
    )


@pytest.mark.parametrize("trouble", [_suspend, _unpublish, _deactivate, _lapse])
def test_a_shop_that_is_not_showing_sells_nothing_on_its_secure_host(
    pg_client, db_session, shop, paystack, trouble
):
    tenant, site, rice = shop
    add_row(db_session, db_session.get(Site, UUID(site["id"])), "www.shop.example", primary=True)
    trouble(db_session, tenant, site)
    db_session.commit()
    for host in (secure_host_of(site), "secure.shop.example"):
        assert lookup(pg_client, host).json()["state"] == "offline"
        r = post_checkout(pg_client, host, checkout_body((rice, 1)))
        assert r.status_code == 404 and r.json()["error"]["code"] == "site_not_found"
    assert paystack.calls_to("/transaction/initialize") == []


def test_a_deleted_site_has_no_secure_host(pg_client, db_session, shop, paystack):
    tenant, site, rice = shop
    db_session.delete(db_session.get(Site, UUID(site["id"])))
    db_session.commit()
    assert lookup(pg_client, secure_host_of(site)).status_code == 404
    r = post_checkout(pg_client, secure_host_of(site), checkout_body((rice, 1)))
    assert r.status_code == 404


# --- checkout is on the secure host only ----------------------------------------------------------------


def test_the_public_hosts_no_longer_take_a_checkout(pg_client, db_session, shop, paystack):
    tenant, site, rice = shop
    add_row(db_session, db_session.get(Site, UUID(site["id"])), "www.shop.example", primary=True)
    for host in (host_of(site), "www.shop.example"):
        r = post_checkout(pg_client, host, checkout_body((rice, 1)))
        assert r.status_code == 404 and r.json()["error"]["code"] == "site_not_found", host
    assert paystack.calls_to("/transaction/initialize") == []
    assert db_session.query(SiteOrder).filter_by(tenant_id=tenant.id).count() == 0


@pytest.mark.parametrize("custom", [False, True])
def test_a_secure_host_takes_the_checkout_and_the_buyer_returns_to_it(
    pg_client, db_session, shop, paystack, custom
):
    tenant, site, rice = shop
    add_row(db_session, db_session.get(Site, UUID(site["id"])), "www.shop.example", primary=True)
    host = "secure.shop.example" if custom else secure_host_of(site)
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert r.status_code == 201, r.text
    (init,) = paystack.calls_to("/transaction/initialize")
    assert init["json"]["callback_url"] == f"https://{host}/_luran/checkout/return"
    back = get_return(pg_client, host, r.json()["reference"])
    assert back.status_code == 200 and back.json()["order"]["status"] == "pending"


def test_a_buyer_comes_back_to_the_old_secure_host_of_a_renamed_shop(
    pg_client, db_session, shop, paystack
):
    tenant, site, rice = shop
    _, _, _, other = published_site(pg_client, db_session, name="Other Shop")
    old = secure_host_of(site)
    order = make_order(db_session, tenant, site)
    theirs = db_session.get(Site, UUID(other["id"]))
    theirs_order = make_order(db_session, db_session.get(Tenant, theirs.tenant_id), other)
    row = db_session.get(Site, UUID(site["id"]))
    addresses.rename(db_session, row, "a-brand-new-name")
    db_session.commit()
    back = get_return(pg_client, old, order.reference)
    assert back.status_code == 200, back.text
    assert back.json()["order"]["reference"] == order.reference
    assert lookup(pg_client, old).json()["siteId"] == site["id"]
    assert post_checkout(pg_client, old, checkout_body((rice, 1))).status_code == 201
    assert get_return(pg_client, old, theirs_order.reference).status_code == 404


def test_another_shops_secure_host_does_not_show_the_order(pg_client, db_session, shop):
    tenant, site, rice = shop
    _, _, _, other = published_site(pg_client, db_session, name="Other Shop")
    order = make_order(db_session, tenant, site)
    r = get_return(pg_client, secure_host_of(other), order.reference)
    assert r.status_code == 404 and r.json()["error"]["code"] == "order_not_found"


# --- the cart is told where to go -----------------------------------------------------------------------


def test_the_config_names_the_checkout_url(pg_client, db_session, shop):
    tenant, site, rice = shop
    body = get_config(pg_client, host_of(site)).json()
    assert body["checkout_url"] == f"https://{secure_host_of(site)}/_luran/checkout"
    add_row(
        db_session,
        db_session.get(Site, UUID(site["id"])),
        "www.shop.example",
        primary=True,
        report=dict(READY),
    )
    body = get_config(pg_client, "www.shop.example").json()
    assert body["checkout_url"] == "https://secure.shop.example/_luran/checkout"


def test_the_config_has_no_checkout_url_when_the_shop_cannot_take_payments(
    pg_client, db_session, shop, monkeypatch
):
    tenant, site, rice = shop
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")  # test keys
    assert get_config(pg_client, host_of(site)).json() == {
        "enabled": False,
        "currency": None,
        "mode_ok": False,
        "checkout_url": None,
        "account_url": None,
    }
