"""Findings of the Opus review of PR #283 (public API). Every case failed on the code before the fix."""

import asyncio
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from loguru import logger

from app.core.config import settings
from app.db.models.api_key import APIKey
from app.db.models.audit import AuditLog
from app.db.models.site import DomainKind, DomainStatus, Site, SiteDomain, SiteStatus
from app.db.models.tenant import Tenant, TenantStatus
from app.site_builder import hosts, lapse, revalidate
from app.utils import http_rate_limiter as rl
from tests.site_builder.conftest import URL, create_site
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture)
    KEY,
    add_draft,
    assert_valid,
    by_host,
    host_of,
    public_api_settings,
    published_site,
    renderer,
)

ADMIN = "/api/v1/platform/site-builder/sites"


@pytest.fixture
def purges(monkeypatch):
    """Every purge the API would queue: (tags, tenant_ids, status_tenant_ids)."""
    calls = []
    monkeypatch.setattr(
        settings, "SITE_RENDERER_REVALIDATE_URL", "http://renderer.test/api/revalidate"
    )
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "s3cret")
    monkeypatch.setattr(
        revalidate,
        "_run",
        lambda tags, tenants, status=(): calls.append((list(tags), list(tenants), list(status))),
    )
    return calls


def _lapse(db, tenant, status="canceled"):
    db.get(Tenant, tenant.id).subscription_status = status
    db.commit()


# --- M1: the lapse sweep covers EVERY published site, and a read starts the clock ------------------


def test_the_sweep_visits_every_published_site_not_just_the_first_batch(pg_client, db_session):
    made = [published_site(pg_client, db_session) for _ in range(3)]
    for tenant, *_ in made:
        _lapse(db_session, tenant)
    counts = lapse.sweep(db_session, batch=1)  # one site per page
    assert counts["checked"] >= 3 and counts["started"] == 3
    for _, _, _, site in made:
        assert db_session.get(Site, site["id"]).plan_lapsed_at is not None


def test_a_read_starts_the_grace_clock_when_the_sweep_has_not_reached_the_site(
    pg_client, db_session
):
    tenant, _, _, site = published_site(pg_client, db_session)
    _lapse(db_session, tenant)
    assert db_session.get(Site, site["id"]).plan_lapsed_at is None
    assert by_host(pg_client, host_of(site)).json()["state"] == "published"  # still in grace
    db_session.expire_all()
    row = db_session.get(Site, site["id"])
    assert row.plan_lapsed_at is not None  # the read stamped it
    row.plan_lapsed_at = datetime.now(UTC) - timedelta(days=15)
    db_session.commit()
    body = by_host(pg_client, host_of(site)).json()
    assert body["state"] == "suspended" and body["suspension"]["reason"] == "plan_lapsed"


def test_a_site_of_a_healthy_tenant_is_never_stamped_by_a_read(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    by_host(pg_client, host_of(site))
    db_session.expire_all()
    assert db_session.get(Site, site["id"]).plan_lapsed_at is None


# --- M2: a suspended or deactivated tenant is not served; its sites are purged ---------------------


@pytest.mark.parametrize("state", [TenantStatus.SUSPENDED, TenantStatus.INACTIVE])
def test_a_tenant_that_is_not_active_stops_serving_its_sites_and_comes_back(
    pg_client, db_session, state
):
    tenant, _, _, site = published_site(pg_client, db_session)
    assert by_host(pg_client, host_of(site)).json()["state"] == "published"
    db_session.get(Tenant, tenant.id).status = state
    db_session.commit()
    r = by_host(pg_client, host_of(site))
    body = r.json()
    assert body["state"] == "suspended" and body["suspension"]["reason"] == "abuse"
    assert body["spec"] is None and body["bound"] is None and "Mama" not in r.text
    assert_valid("public-api-by-host", body)
    # its editor preview is withheld too
    version_id = db_session.get(Site, site["id"]).draft_version_id
    pv = pg_client.get(
        f"/api/v1/public/sites/{site['id']}/versions/{version_id}", headers=renderer()
    ).json()
    assert pv["state"] == "suspended" and pv["spec"] is None
    db_session.get(Tenant, tenant.id).status = TenantStatus.ACTIVE
    db_session.commit()
    assert by_host(pg_client, host_of(site)).json()["state"] == "published"


def test_changing_a_tenants_status_purges_all_of_its_sites(pg_client, db_session, purges):
    tenant, *_ = published_site(pg_client, db_session)
    purges.clear()
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    assert [p[2] for p in purges] == [[str(tenant.id)]]


def test_an_unrelated_tenant_change_purges_nothing(pg_client, db_session, purges):
    tenant, *_ = published_site(pg_client, db_session)
    purges.clear()
    db_session.get(Tenant, tenant.id).name = "Renamed Ltd"
    db_session.commit()
    assert purges == []


def test_a_status_purge_names_published_and_suspended_sites_with_both_tags(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session)
    other = create_site(pg_client, headers, name="Draft only")
    tags = revalidate.tags_for_tenants(db_session, [str(tenant.id)], whole_site=True)
    assert set(tags) == {f"site:{site['id']}", f"bound:{site['id']}"}
    assert other["id"] not in " ".join(tags)
    db_session.get(Site, site["id"]).status = SiteStatus.SUSPENDED
    db_session.commit()
    assert f"site:{site['id']}" in revalidate.tags_for_tenants(
        db_session, [str(tenant.id)], whole_site=True
    )


# --- M3: platform takedown ----------------------------------------------------------------------------


def _admin(token):
    return {"Authorization": f"Bearer {token}"}


def test_a_platform_admin_can_suspend_and_unsuspend_a_site(
    pg_client, db_session, super_admin_token, purges
):
    tenant, _, headers, site = published_site(pg_client, db_session)
    purges.clear()
    r = pg_client.post(
        f"{ADMIN}/{site['id']}/suspend",
        json={"reason": "Impersonates a bank (report 4411)"},
        headers=_admin(super_admin_token),
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["status"] == "suspended" and data["suspended_reason"].startswith("Impersonates")
    # served as a takedown, content never sent
    body = by_host(pg_client, host_of(site)).json()
    assert body["state"] == "suspended" and body["suspension"]["reason"] == "abuse"
    assert body["spec"] is None and body["bound"] is None
    # the renderer is told straight away (not at its TTL)
    assert f"site:{site['id']}" in {t for tags, *_ in purges for t in tags}
    # audited
    log = (
        db_session.query(AuditLog)
        .filter(AuditLog.action == "site_suspended", AuditLog.resource_id == uuid.UUID(site["id"]))
        .one()
    )
    assert log.tenant_id == tenant.id and "4411" in str(log.changes)
    # the widget key stops working, the owner cannot publish or delete it
    key = db_session.query(APIKey).filter(APIKey.tenant_id == tenant.id).one()
    assert key.is_active is False
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 403
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 409

    purges.clear()
    back = pg_client.post(
        f"{ADMIN}/{site['id']}/unsuspend",
        json={"reason": "Appeal accepted"},
        headers=_admin(super_admin_token),
    )
    assert back.status_code == 200 and back.json()["data"]["status"] == "published"
    assert by_host(pg_client, host_of(site)).json()["state"] == "published"
    assert f"site:{site['id']}" in {t for tags, *_ in purges for t in tags}
    db_session.expire_all()
    assert db_session.query(APIKey).filter(APIKey.tenant_id == tenant.id).one().is_active is True
    assert db_session.query(AuditLog).filter(AuditLog.action == "site_unsuspended").count() == 1


def test_unsuspending_a_site_that_was_never_live_leaves_it_a_draft(
    pg_client, db_session, super_admin_token
):
    _, _, headers, _ = published_site(pg_client, db_session)
    site = create_site(pg_client, headers, name="Never live")
    path = f"{ADMIN}/{site['id']}"
    body = {"reason": "Looks like phishing"}
    assert (
        pg_client.post(f"{path}/suspend", json=body, headers=_admin(super_admin_token)).status_code
        == 200
    )
    r = pg_client.post(f"{path}/unsuspend", json=body, headers=_admin(super_admin_token))
    assert r.json()["data"]["status"] == "draft"


def test_takedown_rules(pg_client, db_session, super_admin_token):
    _, _, headers, site = published_site(pg_client, db_session)
    admin = _admin(super_admin_token)
    ok = {"reason": "Phishing page"}
    # owners and anonymous callers cannot use it
    assert pg_client.post(
        f"{ADMIN}/{site['id']}/suspend", json=ok, headers=headers
    ).status_code in (401, 403)
    assert pg_client.post(f"{ADMIN}/{site['id']}/suspend", json=ok).status_code in (401, 403)
    # a reason is required
    assert (
        pg_client.post(
            f"{ADMIN}/{site['id']}/suspend", json={"reason": "x"}, headers=admin
        ).status_code
        == 422
    )
    assert (
        pg_client.post(f"{ADMIN}/{site['id']}/suspend", json={}, headers=admin).status_code == 422
    )
    # unknown site, wrong direction
    assert (
        pg_client.post(f"{ADMIN}/{uuid.uuid4()}/suspend", json=ok, headers=admin).status_code == 404
    )
    r = pg_client.post(f"{ADMIN}/{site['id']}/unsuspend", json=ok, headers=admin)
    assert r.status_code == 409 and r.json()["code"] == "not_suspended"
    assert (
        pg_client.post(f"{ADMIN}/{site['id']}/suspend", json=ok, headers=admin).status_code == 200
    )
    again = pg_client.post(f"{ADMIN}/{site['id']}/suspend", json=ok, headers=admin)
    assert again.status_code == 409 and again.json()["code"] == "already_suspended"


# --- L4: custom domains can never sit on the platform's own domain ----------------------------------------


@pytest.mark.parametrize(
    "domain",
    ["sites.test", "victim.sites.test", "a.b.sites.test", "VICTIM.Sites.Test.", "not a host"],
)
def test_a_custom_domain_on_the_platform_domain_is_refused(domain):
    assert hosts.custom_domain_error(domain)


def test_ordinary_custom_domains_are_accepted():
    assert hosts.custom_domain_error("www.mamakitchen.ng") is None
    assert hosts.custom_domain_error("sites.test.evil.example") is None


def test_a_domain_row_under_the_platform_domain_cannot_shadow_a_slug(pg_client, db_session):
    _, _, _, victim = published_site(pg_client, db_session, name="Victim Kitchen")
    _, _, _, attacker = published_site(pg_client, db_session, name="Attacker Shop")
    row = db_session.get(Site, attacker["id"])
    db_session.add(
        SiteDomain(
            site_id=row.id,
            tenant_id=row.tenant_id,
            hostname=host_of(victim),
            kind=DomainKind.CUSTOM,
            status=DomainStatus.ACTIVE,
            is_primary=True,
        )
    )
    db_session.commit()
    assert by_host(pg_client, host_of(victim)).json()["siteId"] == victim["id"]
    hosts_body = pg_client.get(
        f"/api/v1/public/sites/{attacker['id']}/hosts", headers=renderer()
    ).json()
    assert host_of(victim) not in hosts_body["hosts"]


# --- L5: the purge is handed to a dispatcher thread; losses are logged ---------------------------------------


def test_a_purge_can_be_queued_from_inside_a_running_event_loop(monkeypatch):
    got = []

    async def fake_enqueue(tags, tenants, status):
        got.append((tags, tenants, status))

    monkeypatch.setattr(revalidate, "_enqueue", fake_enqueue)

    async def commit_on_the_loop_thread():
        # what a commit made from async code does: the old inline enqueue lost the purge here
        future = revalidate._run(["site:abc"], [], [])
        await asyncio.wrap_future(future)

    asyncio.run(commit_on_the_loop_thread())
    assert got == [(["site:abc"], [], [])]


def test_queueing_does_not_wait_for_redis(monkeypatch):
    gate = threading.Event()

    async def slow(tags, tenants, status):
        await asyncio.get_running_loop().run_in_executor(None, gate.wait, 5)

    monkeypatch.setattr(revalidate, "_enqueue", slow)
    started = time.monotonic()
    future = revalidate._run(["site:abc"], [], [])
    assert time.monotonic() - started < 0.5  # returned at once; the commit path never waits
    gate.set()
    future.result(timeout=5)


def test_a_lost_purge_is_logged(monkeypatch):
    async def broken(tags, tenants, status):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(revalidate, "_enqueue", broken)
    seen = []
    sink = logger.add(lambda m: seen.append(m.record["message"]), level="ERROR")
    try:
        future = revalidate._run(["site:abc"], [], [])
        with pytest.raises(ConnectionError):
            future.result(timeout=5)
        time.sleep(0.2)
    finally:
        logger.remove(sink)
    assert any("LOST a renderer purge" in m for m in seen)


# --- L6: purges need BOTH the URL and the secret ----------------------------------------------------------------


def test_purges_are_off_without_the_secret(monkeypatch):
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", "http://renderer.test/x")
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "")
    assert revalidate.enabled() is False
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "s3cret")
    assert revalidate.enabled() is True


def _production(**over):
    from app.core.config import Settings

    return Settings.model_validate({**settings.model_dump(), "ENVIRONMENT": "production", **over})


def test_production_refuses_to_start_with_a_purge_url_but_no_secret():
    with pytest.raises(ValueError, match="SITE_RENDERER_REVALIDATE_SECRET"):
        _production(SITE_RENDERER_REVALIDATE_URL="https://sites.example/api/revalidate")


def test_production_refuses_a_short_renderer_key():
    with pytest.raises(ValueError, match="SITE_RENDERER_KEYS"):
        _production(SITE_RENDERER_KEYS="short-key")


# --- L7: renderer keys are 32+ characters; failed attempts are limited per address --------------------------


def test_a_renderer_key_shorter_than_32_characters_is_never_accepted(
    pg_client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_RENDERER_KEYS", "too-short-key")
    assert by_host(pg_client, "x.sites.test", key="too-short-key").status_code == 401


def test_repeated_wrong_keys_from_one_address_are_rate_limited(pg_client, monkeypatch):
    monkeypatch.setattr(rl.site_public_auth_fail_limiter, "key_prefix", f"t-{uuid.uuid4().hex}")
    monkeypatch.setattr(rl.site_public_auth_fail_limiter, "max_calls", 3)
    codes = [
        by_host(
            pg_client, "x.sites.test", key=f"wrong-key-{i}-0123456789abcdef-0123456789"
        ).status_code
        for i in range(5)
    ]
    assert codes == [401, 401, 401, 429, 429]
    # a correct key from the same address is never counted
    assert by_host(pg_client, "x.sites.test", key=KEY).status_code == 404


# --- L9: an unpublished or deleted site's chat key stops working --------------------------------------------


def test_unpublish_and_delete_switch_the_chat_key_off_and_publish_switches_it_on(
    pg_client, db_session
):
    tenant, _, headers, site = published_site(pg_client, db_session)

    def key_active():
        db_session.expire_all()
        return db_session.query(APIKey).filter(APIKey.tenant_id == tenant.id).one().is_active

    assert key_active() is True
    pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    assert key_active() is False
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    assert key_active() is True  # the same key, switched back on (not a second one)
    assert db_session.query(APIKey).filter(APIKey.tenant_id == tenant.id).count() == 1
    pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    assert key_active() is False


def test_only_a_super_admin_may_take_a_site_down(pg_client, db_session):
    """Same gate as deactivating a tenant: a plain platform admin gets 403."""
    from app.core.security import create_access_token
    from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole

    admin = PlatformAdmin(
        email=f"support-{uuid.uuid4().hex[:8]}@testdomain.com",
        hashed_password="not-a-real-hash",
        full_name="Support",
        role=PlatformAdminRole.ADMIN,
        is_active=True,
    )
    db_session.add(admin)
    db_session.commit()
    token = create_access_token(
        subject=str(admin.id),
        additional_claims={"role": admin.role.value, "admin_type": "platform_admin"},
    )
    _, _, _, site = published_site(pg_client, db_session)
    for action in ("suspend", "unsuspend"):
        r = pg_client.post(
            f"{ADMIN}/{site['id']}/{action}",
            json={"reason": "Phishing page"},
            headers=_admin(token),
        )
        assert r.status_code == 403, r.text
    assert by_host(pg_client, host_of(site)).json()["state"] == "published"
