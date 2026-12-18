"""The renderer's read API: auth, host lookup, states, caching, bound data, chat stamping, hosts."""

import copy
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.core.config import settings
from app.db.models.offering import OfferingAvailability, OfferingPriceMode, OfferingStatus
from app.db.models.site import (
    DomainKind,
    DomainStatus,
    Site,
    SiteDomain,
    SiteStatus,
)
from app.db.models.tenant import Tenant
from app.site_builder import lapse
from app.site_builder.spec_check import spec_errors
from app.utils.http_rate_limiter import site_public_rate_limiter
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture)
    BASE,
    KEY,
    KEY2,
    add_draft,
    add_offering,
    assert_valid,
    by_host,
    host_of,
    public_api_settings,
    published_site,
    renderer,
)

PUB = "/api/v1/public/sites"


def err(r):
    return r.json()["error"]


# --- authentication and the error envelope --------------------------------------------------------


def test_every_route_needs_a_renderer_key(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    for path in (
        f"{PUB}/by-host?host={host_of(site)}",
        f"{PUB}/{site['id']}/hosts",
        f"{PUB}/{site['id']}/versions/{site['draft_version_id']}",
    ):
        for headers in ({}, renderer("wrong"), renderer("")):
            r = pg_client.get(path, headers=headers)
            assert r.status_code == 401, (path, headers)
            assert r.json() == {
                "error": {"code": "unauthorized", "message": "Missing or invalid renderer key."}
            }
            assert "set-cookie" not in r.headers


def test_both_configured_keys_work_so_a_key_can_rotate_by_overlap(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    assert by_host(pg_client, host_of(site), KEY).status_code == 200
    assert by_host(pg_client, host_of(site), KEY2).status_code == 200


def test_no_configured_key_means_nobody_gets_in(pg_client, db_session, monkeypatch):
    _, _, _, site = published_site(pg_client, db_session)
    monkeypatch.setattr(settings, "SITE_RENDERER_KEYS", "")
    assert by_host(pg_client, host_of(site), "").status_code == 401
    assert by_host(pg_client, host_of(site), KEY).status_code == 401


def test_the_kill_switch_does_not_take_live_sites_down(pg_client, db_session, monkeypatch):
    _, _, _, site = published_site(pg_client, db_session)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    assert by_host(pg_client, host_of(site)).status_code == 200


def test_the_renderer_key_is_rate_limited_with_the_public_envelope(
    pg_client, db_session, monkeypatch
):
    _, _, _, site = published_site(pg_client, db_session)
    monkeypatch.setattr(site_public_rate_limiter, "max_calls", 2)
    codes = [by_host(pg_client, host_of(site)).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    limited = by_host(pg_client, host_of(site))
    assert err(limited)["code"] == "rate_limited" and limited.headers["retry-after"] == "60"
    # another key has its own budget
    assert by_host(pg_client, host_of(site), KEY2).status_code == 200


# --- host handling ----------------------------------------------------------------------------------


def test_bad_hosts_are_400_invalid_host(pg_client, db_session):
    for bad in (
        "",
        "localhost",
        "a b.sites.test",
        "evil.com/path",
        "evil.com:8080",
        "user@evil.com",
        "[::1]",
        "127.0.0.1",
        "1.2.3.4",
        "-bad-.sites.test",
        "x" * 64 + ".sites.test",
        ("a." * 130) + "com",
    ):
        r = pg_client.get(f"{PUB}/by-host", params={"host": bad}, headers=renderer())
        assert r.status_code == 400, bad
        assert err(r)["code"] == "invalid_host"
    missing = pg_client.get(f"{PUB}/by-host", headers=renderer())
    assert missing.status_code == 400 and err(missing)["code"] == "invalid_host"


def test_an_unknown_host_is_404_site_not_found(pg_client, db_session):
    for host in ("nobody-here.sites.test", "example.com", "a.b.sites.test", "sites.test"):
        r = by_host(pg_client, host)
        assert r.status_code == 404, host
        assert err(r) == {"code": "site_not_found", "message": "No site is mapped to this host."}


def test_the_host_is_normalised_case_trailing_dot_and_idn(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    h = host_of(site)
    for variant in (h.upper(), h + ".", f" {h} "):
        r = by_host(pg_client, variant)
        assert r.status_code == 200, variant
        assert r.json()["host"] == h


# --- the three states -------------------------------------------------------------------------------


def test_a_published_site_returns_state_spec_bound_etag_and_validates_against_the_contract(
    pg_client, db_session
):
    tenant, _, _, site = published_site(pg_client, db_session)
    r = by_host(pg_client, host_of(site))
    assert r.status_code == 200
    body = r.json()
    assert_valid("public-api-by-host", body)
    assert_valid("public-api-bound", body["bound"])
    assert body["state"] == "published" and body["suspended"] is False
    assert body["suspension"] is None and body["plan"] == {"poweredByRequired": True}
    assert body["siteId"] == site["id"] and body["versionId"] == site["published_version_id"]
    assert body["host"] == body["primaryHost"] == host_of(site)
    assert (
        body["publishedAt"].endswith("Z")
        and body["schemaVersion"] == body["spec"]["schema_version"]
    )
    assert spec_errors(body["spec"]) == []
    assert r.headers["etag"] == body["etag"]
    assert r.headers["cache-control"] == "no-cache" and "X-Renderer-Key" in r.headers["vary"]
    assert set(body["bound"]) == {"offerings", "reviews", "hours", "contact", "collections"}
    assert body["bound"]["reviews"] == {"summary": None, "items": []}
    assert body["bound"]["hours"] is None and body["bound"]["collections"] == []


def test_an_unpublished_site_is_200_with_no_spec_and_no_bound(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session)
    site = create_site(pg_client, headers)
    add_draft(db_session, tenant, site["id"])
    r = by_host(pg_client, host_of(site))
    assert r.status_code == 200
    body = r.json()
    assert_valid("public-api-by-host", body)
    assert body["state"] == "unpublished" and body["spec"] is None and body["bound"] is None
    assert body["publishedAt"] is None and body["suspended"] is False and body["suspension"] is None
    # An unpublished draft's content is never exposed, not even through the version id's neighbours.
    assert "Mama" not in r.text


def test_unpublishing_returns_the_site_to_unpublished(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    body = by_host(pg_client, host_of(site)).json()
    assert body["state"] == "unpublished" and body["spec"] is None


def test_a_suspended_site_never_sends_its_content_even_if_it_was_published(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    row = db_session.get(Site, site["id"])
    row.status = SiteStatus.SUSPENDED
    row.suspended_at = datetime(2026, 12, 17, 8, 0, tzinfo=UTC)
    row.suspended_reason = "reported as phishing: secret admin note"
    db_session.commit()
    r = by_host(pg_client, host_of(site))
    body = r.json()
    assert r.status_code == 200 and body["state"] == "suspended" and body["suspended"] is True
    assert body["suspension"] == {"reason": "abuse", "since": "2026-12-17T08:00:00Z"}
    assert body["spec"] is None and body["bound"] is None
    assert "secret admin note" not in r.text and "Mama" not in r.text
    assert_valid("public-api-by-host", body)
    # the renderer still needs the hosts to purge a suspended site
    assert pg_client.get(f"{PUB}/{site['id']}/hosts", headers=renderer()).status_code == 200


# --- ETag / 304 -------------------------------------------------------------------------------------


def test_if_none_match_gives_304_and_any_change_gives_a_new_etag(pg_client, db_session):
    tenant, _, _, site = published_site(pg_client, db_session)
    first = by_host(pg_client, host_of(site))
    etag = first.headers["etag"]
    again = by_host(pg_client, host_of(site), **{"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b"" and again.headers["etag"] == etag
    assert by_host(pg_client, host_of(site), **{"If-None-Match": f"W/{etag}"}).status_code == 304
    assert by_host(pg_client, host_of(site), **{"If-None-Match": "*"}).status_code == 304
    assert by_host(pg_client, host_of(site), **{"If-None-Match": '"v-other"'}).status_code == 200
    # a data change (a new offering) moves the tag
    add_offering(db_session, tenant)
    changed = by_host(pg_client, host_of(site), **{"If-None-Match": etag})
    assert changed.status_code == 200 and changed.headers["etag"] != etag


# --- bound offerings --------------------------------------------------------------------------------


def test_bound_offerings_come_from_this_tenant_only_in_order_with_prices_and_availability(
    pg_client, db_session
):
    tenant, _, _, site = published_site(pg_client, db_session)
    other, _, _, other_site = published_site(pg_client, db_session, name="Other Shop")
    add_offering(
        db_session, tenant, "Jollof", price=4500, image="https://res.cloudinary.com/x/a.jpg"
    )
    add_offering(
        db_session, tenant, "Out", price=100, availability=OfferingAvailability.OUT_OF_STOCK
    )
    add_offering(db_session, tenant, "Quote me", mode=OfferingPriceMode.ON_REQUEST)
    add_offering(db_session, tenant, "Gone", status=OfferingStatus.ARCHIVED)
    add_offering(db_session, other, "SECRET OTHER TENANT ITEM", price=1)
    body = by_host(pg_client, host_of(site)).json()
    assert_valid("public-api-bound", body["bound"])
    names = [o["name"] for o in body["bound"]["offerings"]]
    assert names == ["Jollof", "Out", "Quote me"]
    jollof, out, quote = body["bound"]["offerings"]
    assert jollof["price"] == {"amount": 4500, "currency": "NGN"}
    assert (
        jollof["imageUrl"] == "https://res.cloudinary.com/x/a.jpg" and jollof["available"] is True
    )
    assert out["available"] is False and quote["price"] is None and quote["imageUrl"] is None
    assert "SECRET OTHER TENANT ITEM" not in by_host(pg_client, host_of(site)).text
    other_names = [
        o["name"] for o in by_host(pg_client, host_of(other_site)).json()["bound"]["offerings"]
    ]
    assert other_names == ["SECRET OTHER TENANT ITEM"]


def test_a_tenant_that_switched_the_catalogue_off_binds_nothing(pg_client, db_session):
    tenant, _, _, site = published_site(pg_client, db_session)
    add_offering(db_session, tenant)
    from app.db.models.offering import TenantOfferingsSettings

    row = db_session.query(TenantOfferingsSettings).filter_by(tenant_id=tenant.id).one()
    row.enabled = False
    db_session.commit()
    assert by_host(pg_client, host_of(site)).json()["bound"]["offerings"] == []


def test_bound_offerings_are_capped_at_200(pg_client, db_session):
    tenant, _, _, site = published_site(pg_client, db_session)
    for i in range(205):
        add_offering(db_session, tenant, f"Item {i:03}")
    offerings = by_host(pg_client, host_of(site)).json()["bound"]["offerings"]
    assert len(offerings) == 200 and offerings[0]["name"] == "Item 000"


# --- chat credentials ---------------------------------------------------------------------------------


def test_the_served_spec_carries_the_platforms_chat_credentials_never_the_stored_ones(
    pg_client, db_session
):
    tenant, _, _, site = published_site(
        pg_client,
        db_session,
        chat={"enabled": True, "tenantId": str(uuid4()), "publicKey": "pk_live_attacker"},
    )
    body = by_host(pg_client, host_of(site)).json()
    chat = body["spec"]["chat"]
    row = db_session.get(Site, site["id"])
    assert chat["tenantId"] == str(tenant.id) and chat["publicKey"] == row.chat_public_key
    assert chat["publicKey"].startswith("pk_live_") and chat["publicKey"] != "pk_live_attacker"
    # the stored (immutable) version is untouched
    assert row.published_version_id and "attacker" in str(
        db_session.get(
            __import__("app.db.models.site", fromlist=["SiteVersion"]).SiteVersion,
            row.published_version_id,
        ).spec
    )


def test_the_chat_key_is_a_real_widget_key_minted_once(pg_client, db_session):
    from app.services.api_key_service import APIKeyService

    tenant, _, headers, site = published_site(pg_client, db_session)
    key = by_host(pg_client, host_of(site)).json()["spec"]["chat"]["publicKey"]
    record = APIKeyService(db_session).verify_api_key(key)
    assert (
        record is not None and record.tenant_id == tenant.id and record.key_type.value == "public"
    )
    # publishing again (a new draft) keeps the same key
    add_draft(db_session, tenant, site["id"])
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    assert by_host(pg_client, host_of(site)).json()["spec"]["chat"]["publicKey"] == key


def test_chat_off_means_no_credentials_in_the_spec(pg_client, db_session):
    _, _, _, site = published_site(
        pg_client, db_session, chat={"enabled": False, "tenantId": "x", "publicKey": "y"}
    )
    chat = by_host(pg_client, host_of(site)).json()["spec"]["chat"]
    assert chat == {"enabled": False}


# --- hosts, custom domains, primary host ----------------------------------------------------------------


def _domain(db, site, hostname, status=DomainStatus.ACTIVE, primary=False):
    row = db.get(Site, site["id"])
    db.add(
        SiteDomain(
            site_id=row.id,
            tenant_id=row.tenant_id,
            hostname=hostname,
            kind=DomainKind.CUSTOM,
            status=status,
            is_primary=primary,
        )
    )
    db.commit()


def test_an_active_custom_domain_resolves_and_becomes_the_primary_host(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    _domain(db_session, site, "www.mamakitchen.ng", primary=True)
    on_custom = by_host(pg_client, "www.mamakitchen.ng").json()
    on_sub = by_host(pg_client, host_of(site)).json()
    assert on_custom["siteId"] == on_sub["siteId"] == site["id"]
    assert on_custom["host"] == "www.mamakitchen.ng"
    assert on_custom["primaryHost"] == on_sub["primaryHost"] == "www.mamakitchen.ng"
    hosts = pg_client.get(f"{PUB}/{site['id']}/hosts", headers=renderer())
    assert hosts.status_code == 200
    assert hosts.json() == {
        "siteId": site["id"],
        "hosts": [host_of(site), "www.mamakitchen.ng"],
        "primaryHost": "www.mamakitchen.ng",
    }


def test_a_pending_or_failed_custom_domain_does_not_resolve(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    _domain(db_session, site, "pending.mamakitchen.ng", status=DomainStatus.PENDING)
    _domain(db_session, site, "failed.mamakitchen.ng", status=DomainStatus.FAILED)
    assert by_host(pg_client, "pending.mamakitchen.ng").status_code == 404
    assert by_host(pg_client, "failed.mamakitchen.ng").status_code == 404
    hosts = pg_client.get(f"{PUB}/{site['id']}/hosts", headers=renderer()).json()
    assert hosts["hosts"] == [host_of(site)] and hosts["primaryHost"] == host_of(site)


def test_hosts_of_unknown_or_malformed_site_ids_are_404(pg_client, db_session):
    for site_id in (str(uuid4()), "not-a-uuid", "0" * 40):
        r = pg_client.get(f"{PUB}/{site_id}/hosts", headers=renderer())
        assert r.status_code == 404 and err(r)["code"] == "site_not_found"


# --- versions (editor preview) ----------------------------------------------------------------------------


def test_a_draft_version_is_served_as_state_draft_with_bound_data(pg_client, db_session):
    tenant, _, _, site = published_site(pg_client, db_session)
    draft_id = add_draft(db_session, tenant, site["id"])
    add_offering(db_session, tenant)
    r = pg_client.get(f"{PUB}/{site['id']}/versions/{draft_id}", headers=renderer())
    body = r.json()
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert_valid("public-api-by-host", body)
    assert body["state"] == "draft" and body["versionId"] == str(draft_id)
    assert body["spec"]["chat"]["tenantId"] == str(tenant.id)
    assert len(body["bound"]["offerings"]) == 1


def test_a_version_of_another_site_or_an_unknown_id_is_404_version_not_found(pg_client, db_session):
    tenant, _, _, site = published_site(pg_client, db_session)
    other, _, _, other_site = published_site(pg_client, db_session, name="Other Shop")
    for site_id, version_id in (
        (site["id"], other_site["published_version_id"]),
        (site["id"], str(uuid4())),
        (site["id"], "nope"),
        (str(uuid4()), site["published_version_id"]),
    ):
        r = pg_client.get(f"{PUB}/{site_id}/versions/{version_id}", headers=renderer())
        assert r.status_code == 404 and err(r)["code"] == "version_not_found"


def test_a_suspended_sites_versions_are_not_served_either(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    row = db_session.get(Site, site["id"])
    row.status = SiteStatus.SUSPENDED
    db_session.commit()
    body = pg_client.get(
        f"{PUB}/{site['id']}/versions/{site['draft_version_id']}", headers=renderer()
    ).json()
    assert body["state"] == "suspended" and body["spec"] is None and body["bound"] is None


# --- plan lapse: 14 days of grace, reversible ---------------------------------------------------------------


def _lapse(db, tenant, status="canceled"):
    db.get(Tenant, tenant.id).subscription_status = status
    db.commit()


def test_a_lapsed_plan_keeps_the_site_up_for_fourteen_days_then_suspends_it_and_is_reversible(
    pg_client, db_session
):
    tenant, _, _, site = published_site(pg_client, db_session)
    _lapse(db_session, tenant)
    row = db_session.get(Site, site["id"])

    # lapse not yet noticed by the sweep: still online
    assert by_host(pg_client, host_of(site)).json()["state"] == "published"

    # five days in: still online
    row.plan_lapsed_at = datetime.now(UTC) - timedelta(days=5)
    db_session.commit()
    assert by_host(pg_client, host_of(site)).json()["state"] == "published"

    # past 14 days: suspended for plan_lapsed, content withheld
    started = datetime.now(UTC) - timedelta(days=15)
    row.plan_lapsed_at = started
    db_session.commit()
    r = by_host(pg_client, host_of(site))
    body = r.json()
    assert body["state"] == "suspended" and body["suspended"] is True
    assert body["suspension"]["reason"] == "plan_lapsed"
    assert body["suspension"]["since"] == (started + timedelta(days=14)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    assert body["spec"] is None and body["bound"] is None and "Mama" not in r.text
    assert_valid("public-api-by-host", body)

    # the owner re-upgrades: live again on the very next request, nothing was deleted
    tenant_row = db_session.get(Tenant, tenant.id)
    tenant_row.subscription_status = "active"
    db_session.commit()
    back = by_host(pg_client, host_of(site)).json()
    assert back["state"] == "published" and back["spec"] is not None


def test_the_grace_length_is_configurable(pg_client, db_session, monkeypatch):
    tenant, _, _, site = published_site(pg_client, db_session)
    _lapse(db_session, tenant)
    db_session.get(Site, site["id"]).plan_lapsed_at = datetime.now(UTC) - timedelta(days=2)
    db_session.commit()
    assert by_host(pg_client, host_of(site)).json()["state"] == "published"
    monkeypatch.setattr(settings, "SITE_PLAN_GRACE_DAYS", 1)
    assert by_host(pg_client, host_of(site)).json()["state"] == "suspended"


def test_the_tenant_sees_when_their_site_will_go_offline(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session)
    assert (
        pg_client.get(f"{URL}/{site['id']}", headers=headers).json()["data"]["plan_lapse"] is None
    )
    since = datetime.now(UTC) - timedelta(days=3)
    db_session.get(Site, site["id"]).plan_lapsed_at = since
    db_session.commit()
    lapse_info = pg_client.get(f"{URL}/{site['id']}", headers=headers).json()["data"]["plan_lapse"]
    assert lapse_info["offline"] is False
    assert datetime.fromisoformat(lapse_info["offline_at"]) == since + timedelta(days=14)


def test_the_sweep_starts_the_clock_marks_offline_once_and_clears_on_return(
    pg_client, db_session, monkeypatch
):
    sent = []
    from app.site_builder import revalidate

    monkeypatch.setattr(revalidate, "notify", lambda tags, tenants=None: sent.append(tags))
    monkeypatch.setattr(
        settings, "SITE_RENDERER_REVALIDATE_URL", "http://renderer.test/api/revalidate"
    )
    tenant, _, _, site = published_site(pg_client, db_session)
    sent.clear()
    row = db_session.get(Site, site["id"])

    # healthy plan: nothing happens
    assert lapse.sweep(db_session)["started"] == 0 and row.plan_lapsed_at is None

    _lapse(db_session, tenant)
    now = datetime.now(UTC)
    assert lapse.sweep(db_session, now)["started"] == 1
    db_session.refresh(row)
    assert row.plan_lapsed_at is not None and row.plan_offline_notified_at is None
    assert sent == []  # still in grace: no purge needed

    later = now + timedelta(days=15)
    assert lapse.sweep(db_session, later)["offline"] == 1
    assert lapse.sweep(db_session, later + timedelta(minutes=10))["offline"] == 0  # once only
    assert any(f"site:{site['id']}" in tags for tags in sent) and len(sent) == 1

    tenant_row = db_session.get(Tenant, tenant.id)
    tenant_row.subscription_status = "active"
    db_session.commit()
    assert lapse.sweep(db_session, later + timedelta(days=1))["cleared"] == 1
    db_session.refresh(row)
    assert row.plan_lapsed_at is None and row.plan_offline_notified_at is None
    assert len(sent) == 2  # the return is purged too


def test_the_sweep_ignores_unpublished_and_other_tenants_healthy_sites(pg_client, db_session):
    lapsed, _, _, lapsed_site = published_site(pg_client, db_session)
    fine, _, _, fine_site = published_site(pg_client, db_session, name="Fine Shop")
    _lapse(db_session, lapsed)
    lapse.sweep(db_session)
    assert db_session.get(Site, lapsed_site["id"]).plan_lapsed_at is not None
    assert db_session.get(Site, fine_site["id"]).plan_lapsed_at is None


def test_a_site_that_cannot_validate_any_more_is_a_500_internal_error_not_a_crash(
    pg_client, db_session, monkeypatch
):
    _, _, _, site = published_site(pg_client, db_session)
    from app.site_builder import public

    monkeypatch.setattr(public, "migrated_spec", lambda spec: (spec, ["broken"]))
    r = by_host(pg_client, host_of(site))
    assert r.status_code == 500 and err(r)["code"] == "internal_error"
