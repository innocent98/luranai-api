"""Captures for the gaps of three guides: the public API, forms (collections) and the address rename.
Not collected by CI (the name does not start with `test_`):

    python -m pytest tests/site_builder/capture_guide_gaps_b_public.py --no-cov -q

The app is real (routing, auth, Postgres, Redis limiters, the arq queue and worker). The renderer is a
small local HTTP stub that only records purge requests. Timers are forced by setting dates back in the
database. Files land in `docs/fe-integration-captures/<guide>/gaps-*.json`.
NOTE: `scripts/capture_site_public_api.py` and `capture_site_collections.py` empty their folders, so
re-run this after them.
"""

import asyncio
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import UUID

import pytest
import redis
from arq.connections import RedisSettings
from arq.worker import Worker

from app.core.config import settings
from app.db.models.api_key import APIKey
from app.db.models.audit import AuditLog
from app.db.models.site import (
    Site,
    SiteSlugAlias,
    SiteVersion,
    VersionAuthor,
    VersionSource,
)
from app.db.models.site_collection import SiteEntry
from app.db.models.tenant import Tenant, TenantStatus
from app.db.models.user import UserRole
from app.site_builder import collections as coll
from app.site_builder import lapse, revalidate
from app.site_builder.service import SiteService
from app.utils import http_rate_limiter as limiters
from app.workers import site_builder as worker_module
from tests.entitlements.helpers import make_user
from tests.site_builder.capture_guide_gaps_b_common import Recorder, ago
from tests.site_builder.conftest import URL, new_tenant
from tests.site_builder.public_helpers import (
    KEY,
    KEY2,
    add_offering,
    by_host,
    renderer,
)
from tests.site_builder.public_helpers import published_site as _published_site

pub = Recorder("site-builder-public-api")
forms = Recorder("site-builder-collections")
ren = Recorder("site-address-rename")

ADMIN = "/api/v1/platform/site-builder/sites"
P = "/api/v1/public/sites"
GOOD = {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"}
OLD = "2026-01-01T00:00:00Z"
_ips = iter(range(1, 100_000))


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "sites.example.test")
    monkeypatch.setattr(settings, "SITE_RENDERER_KEYS", f"{KEY},{KEY2}")
    for name in dir(limiters):
        limiter = getattr(limiters, name)
        if name.startswith("site_") and hasattr(limiter, "_redis"):
            limiter._redis = None  # a new test client means a new event loop


def host(site):
    return f"{site['slug']}.{settings.SITES_BASE_DOMAIN}"


def published(client, db, name="Glow Salon"):
    return _published_site(client, db, name=name)


def flush_redis():
    assert settings.REDIS_URL.startswith("redis://127.0.0.1:56398/"), "scratch Redis only"
    redis.Redis.from_url(settings.REDIS_URL).flushdb()


def fresh_ip():
    n = next(_ips)
    return f"198.51.{n // 250}.{n % 250 + 1}"


def submit(client, site, key="enquiry", *, fields=None, ip=None, headers=None, **body):
    body.setdefault("startedAt", OLD)
    body.setdefault("page", "/contact")
    sent = {
        **renderer(),
        "X-Luran-Client-Ip": ip or fresh_ip(),
        "X-Luran-Host": host(site),
        **(headers or {}),
    }
    return client.post(
        f"{P}/{site['id']}/collections/{key}/entries",
        json={"fields": GOOD if fields is None else fields, **body},
        headers=sent,
    )


def make_form(client, headers, site, template="enquiry"):
    r = client.post(f"{URL}/{site['id']}/collections", json={"template": template}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def admin(token):
    return {"Authorization": f"Bearer {token}"}


def takedown(client, token, site):
    r = client.post(
        f"{ADMIN}/{site['id']}/suspend",
        json={"reason": "capture: phishing report"},
        headers=admin(token),
    )
    assert r.status_code == 200, r.text
    return r


class RendererStub:
    """Stands in for the renderer's `POST /api/revalidate`: records what it is sent."""

    def __init__(self):
        self.received, self.answers = [], []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                status = stub.answers.pop(0) if stub.answers else 200
                stub.received.append(
                    {
                        "path": self.path,
                        "authorization": "Bearer <revalidate-secret-placeholder>",
                        "answered": status,
                        "body": body,
                    }
                )
                self.send_response(status)
                self.send_header("content-length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/revalidate"


class _Shared:
    """The worker's `SessionLocal`, pointed at the test session (which it must not close)."""

    def __init__(self, session):
        self.session = session

    def __getattr__(self, name):
        return getattr(self.session, name)

    def close(self):
        pass


@pytest.fixture
def stub(monkeypatch, db_session):
    s = RendererStub()
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", s.url)
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "local-capture-secret")
    monkeypatch.setattr(worker_module, "SessionLocal", lambda: _Shared(db_session))
    revalidate.install_listeners()
    yield s
    s.server.shutdown()


def drain(stub) -> list:
    """Run the real Site Builder worker until the queue is empty; returns what the stub received."""
    time.sleep(1.0)  # let the API's dispatcher thread finish enqueueing

    async def run():
        w = Worker(
            functions=worker_module.WorkerSettings.functions,
            redis_settings=RedisSettings.from_dsn(settings.REDIS_URL),
            queue_name=settings.SITE_BUILDER_QUEUE_NAME,
            burst=True,
            handle_signals=False,
            poll_delay=0.1,
        )
        try:
            await w.async_run()
        finally:
            await w.close()

    asyncio.run(run())
    got, stub.received = stub.received, []
    return got


# --- the public API -----------------------------------------------------------------------------------


def test_public_tenant_suspended(pg_client, db_session):
    tenant, _, h, site = published(pg_client, db_session)
    version = site["published_version_id"]
    pub(
        "gaps-01-by-host-published-no-powered-by",
        by_host(pg_client, host(site)),
        "The current answer of a published site.",
    )
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    note = "Account status set to suspended directly in the database."
    pub("gaps-02-by-host-tenant-suspended", by_host(pg_client, host(site)), note)
    pub(
        "gaps-03-version-of-suspended-tenant",
        pg_client.get(f"{P}/{site['id']}/versions/{version}", headers=renderer()),
        note,
    )


def test_public_takedown(pg_client, db_session, super_admin_token):
    from app.core.security import create_access_token
    from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole

    _, _, h, site = published(pg_client, db_session)
    url = f"{ADMIN}/{site['id']}"
    boss = admin(super_admin_token)
    reason = {"reason": "Phishing page reported"}
    pub("gaps-04-takedown-suspend", pg_client.post(f"{url}/suspend", json=reason, headers=boss))
    pub(
        "gaps-05-takedown-already-suspended-409",
        pg_client.post(f"{url}/suspend", json=reason, headers=boss),
    )
    pub("gaps-06-by-host-after-takedown", by_host(pg_client, host(site)))
    pub("gaps-07-owner-site-suspended", pg_client.get(f"{URL}/{site['id']}", headers=h))
    pub(
        "gaps-08-owner-publish-suspended-403",
        pg_client.post(f"{URL}/{site['id']}/publish", headers=h),
    )
    pub("gaps-09-takedown-unsuspend", pg_client.post(f"{url}/unsuspend", json=reason, headers=boss))
    pub(
        "gaps-10-takedown-not-suspended-409",
        pg_client.post(f"{url}/unsuspend", json=reason, headers=boss),
    )
    pub(
        "gaps-11-takedown-short-reason-422",
        pg_client.post(f"{url}/suspend", json={"reason": "no"}, headers=boss),
    )
    pub(
        "gaps-12-takedown-unknown-site-404",
        pg_client.post(f"{ADMIN}/{uuid.uuid4()}/suspend", json=reason, headers=boss),
    )
    plain = PlatformAdmin(
        email=f"support-{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="not-a-real-hash",
        full_name="Support Example",
        role=PlatformAdminRole.ADMIN,
        is_active=True,
    )
    db_session.add(plain)
    db_session.commit()
    token = create_access_token(
        subject=str(plain.id),
        additional_claims={"role": plain.role.value, "admin_type": "platform_admin"},
    )
    pub(
        "gaps-13-takedown-plain-admin-403",
        pg_client.post(f"{url}/suspend", json=reason, headers=admin(token)),
    )
    pub(
        "gaps-14-takedown-tenant-owner-refused",
        pg_client.post(f"{url}/suspend", json=reason, headers=h),
    )


def test_public_chat_key(pg_client, db_session):
    tenant, _, h, site = published(pg_client, db_session)
    db_session.expire_all()
    row = db_session.get(Site, site["id"])
    key_id, full_key = row.chat_key_id, row.chat_public_key
    listed = pg_client.get("/api/v1/api-keys", headers=h)
    pub("gaps-15-api-keys-list-with-website-key", listed)
    url = f"/api/v1/api-keys/{key_id}"
    pub("gaps-16-patch-website-key-409", pg_client.patch(url, json={"name": "mine"}, headers=h))
    pub("gaps-17-delete-website-key-409", pg_client.delete(url, headers=h))
    config = f"/api/v1/widget/public/config/{tenant.id}"
    widget = pg_client.get(config, headers={"X-API-Key": full_key})
    pub("gaps-18-widget-config-published", widget)
    assert widget.status_code == 200, widget.text
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=h).status_code == 200
    db_session.expire_all()
    db_session.get(APIKey, key_id).is_active = True  # as if the switch had been tampered with
    db_session.commit()
    pub(
        "gaps-19-widget-config-unpublished-401",
        pg_client.get(config, headers={"X-API-Key": full_key}),
        "Site unpublished, the key then forced active in the database: still refused.",
    )


def test_public_config_and_keys(pg_client, db_session, monkeypatch):
    _, _, h, site = published(pg_client, db_session)
    pub(
        "gaps-20-preview-not-configured-503",
        pg_client.post(f"{URL}/{site['id']}/preview-token", json={}, headers=h),
        "No preview signing key configured.",
    )
    pub(
        "gaps-21-by-host-second-renderer-key",
        by_host(pg_client, host(site), key=KEY2),
        "The second of the two configured keys (rotation by overlap).",
    )
    monkeypatch.setattr(settings, "SITE_RENDERER_KEYS", "short-key")
    pub(
        "gaps-22-by-host-configured-key-too-short-401",
        by_host(pg_client, host(site), key="short-key"),
        "The only configured key is shorter than 32 characters.",
    )
    monkeypatch.setattr(settings, "SITE_RENDERER_KEYS", f"{KEY},{KEY2}")
    flush_redis()
    for name in dir(limiters):
        if name == "site_public_auth_fail_limiter":
            getattr(limiters, name)._redis = None
    codes = [by_host(pg_client, host(site), key="w" * 40).status_code for _ in range(20)]
    pub(
        "gaps-23-by-host-wrong-key-rate-limited-429",
        by_host(pg_client, host(site), key="w" * 40),
        f"21st wrong key within a minute from one address (the 20 before answered {set(codes)}).",
    )
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    r = pub(
        "gaps-24-by-host-kill-switch-off",
        by_host(pg_client, host(site)),
        "SITE_BUILDER_ENABLED=false: a live site is still served.",
    )
    assert r.json()["state"] == "published"


def test_public_lapse_sweep(pg_client, db_session):
    tenant, _, h, site = published(pg_client, db_session)
    db_session.get(Tenant, tenant.id).subscription_status = "canceled"
    db_session.commit()
    counts = lapse.sweep(db_session)
    r = pub(
        "gaps-25-site-after-lapse-sweep",
        pg_client.get(f"{URL}/{site['id']}", headers=h),
        f"Subscription cancelled in the database, then the sweep job called directly: {counts}.",
    )
    assert r.json()["data"]["plan_lapse"], r.text


def test_public_purges(pg_client, db_session, stub):
    flush_redis()
    tenant, _, h, site = published(pg_client, db_session)
    drain(stub)
    offering = add_offering(db_session, tenant, "Signature braids", price=25000)
    drain(stub)
    r = pg_client.patch(f"/api/v1/offerings/{offering.id}", json={"price": 27000}, headers=h)
    assert r.status_code == 200, r.text
    pub.data(
        "gaps-26-purge-after-offering-change",
        "An offering's price changed through the API; what the renderer stub received from the real "
        "worker.",
        drain(stub),
    )
    old = host(site)
    r = pg_client.patch(f"{URL}/{site['id']}", json={"slug": "glow-salon-lekki"}, headers=h)
    assert r.status_code == 200, r.text
    pub.data(
        "gaps-27-purge-after-address-change",
        f"Address changed from {old}; what the renderer stub received.",
        drain(stub),
    )
    stub.answers = [500]
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=h).status_code == 200
    started = time.monotonic()
    got = drain(stub)
    pub.data(
        "gaps-28-purge-retried-after-500",
        "The stub answered 500 once; the same job was delivered again "
        f"{time.monotonic() - started:.0f} s later.",
        got,
    )
    assert [g["answered"] for g in got] == [500, 200], got
    assert pg_client.delete(f"{URL}/{site['id']}", headers=h).status_code in (200, 204)
    pub.data(
        "gaps-29-purge-after-delete",
        "Site deleted; what the renderer stub received.",
        drain(stub),
    )


# --- forms ----------------------------------------------------------------------------------------------


@pytest.fixture
def live(pg_client, db_session):
    flush_redis()
    tenant, _, h, site = published(pg_client, db_session)
    make_form(pg_client, h, site)
    return tenant, h, site


def inbox(client, h, site, name, note=""):
    return forms(name, client.get(f"{URL}/{site['id']}/entries", headers=h), note)


def test_forms_site_not_serving(pg_client, db_session, live, super_admin_token):
    tenant, h, site = live
    db_session.get(Tenant, tenant.id).subscription_status = "canceled"
    db_session.get(Site, site["id"]).plan_lapsed_at = ago(days=settings.SITE_PLAN_GRACE_DAYS + 1)
    db_session.commit()
    forms(
        "gaps-01-submit-plan-lapsed-404",
        submit(pg_client, site),
        "Subscription cancelled and the grace clock set back 15 days in the database.",
    )
    db_session.get(Tenant, tenant.id).subscription_status = "active"
    db_session.get(Site, site["id"]).plan_lapsed_at = None
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    forms(
        "gaps-02-submit-account-suspended-404",
        submit(pg_client, site),
        "Account status set to suspended in the database.",
    )
    db_session.get(Tenant, tenant.id).status = TenantStatus.ACTIVE
    db_session.commit()
    takedown(pg_client, super_admin_token, site)
    forms("gaps-03-submit-site-suspended-404", submit(pg_client, site), "Site taken down.")
    pg_client.post(
        f"{ADMIN}/{site['id']}/unsuspend",
        json={"reason": "capture done"},
        headers=admin(super_admin_token),
    )
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=h).status_code == 200
    r = forms("gaps-04-submit-unpublished-404", submit(pg_client, site), "Site unpublished.")
    assert r.status_code == 404


def test_forms_retry_and_spam(pg_client, db_session, live):
    _, h, site = live
    ip = "203.0.113.60"
    once = {"Idempotency-Key": "capture-retry-key-1"}
    forms("gaps-05-submit-with-idempotency-key", submit(pg_client, site, ip=ip, headers=once))
    forms("gaps-06-submit-retried-same-202", submit(pg_client, site, ip=ip, headers=once))
    r = inbox(pg_client, h, site, "gaps-07-inbox-after-retry", "Two submits, one entry.")
    assert len(r.json()["data"]) == 1, r.text
    spam = {
        "name": "Seo Example",
        "email": "seo@example.com",
        "message": "See http://one.example http://two.example http://three.example",
    }
    forms("gaps-08-submit-three-links-202", submit(pg_client, site, fields=spam))
    r = forms(
        "gaps-09-inbox-spam-filter",
        pg_client.get(f"{URL}/{site['id']}/entries?status=spam", headers=h),
    )
    assert len(r.json()["data"]) == 1, r.text
    row = db_session.get(SiteEntry, UUID(r.json()["data"][0]["id"]))
    row.created_at = ago(days=coll.SPAM_RETENTION_DAYS + 1)
    db_session.commit()
    removed = coll.CollectionService(db_session).purge_expired()
    r = inbox(
        pg_client,
        h,
        site,
        "gaps-10-inbox-after-retention-job",
        f"Spam entry dated 31 days back, retention job called directly (deleted {removed}).",
    )
    assert removed == 1 and len(r.json()["data"]) == 1


def test_forms_daily_cap(pg_client, db_session, live):
    tenant, h, site = live
    for _ in range(settings.SITE_FORM_COLLECTION_PER_DAY):
        r = submit(pg_client, site)
        assert r.status_code == 202, r.text
    r = forms(
        "gaps-11-submit-form-daily-cap-429",
        submit(pg_client, site),
        f"Entry {settings.SITE_FORM_COLLECTION_PER_DAY + 1} of the day for one form, each from a "
        "different visitor.",
    )
    assert r.status_code == 429
    assert submit(pg_client, site).status_code == 429
    rows = db_session.query(AuditLog).filter_by(tenant_id=tenant.id).all()
    capped = [r for r in rows if r.action == "site_form_capped"]
    forms.data(
        "gaps-12-audit-form-capped",
        "Read from audit_logs after two refused submissions.",
        [
            {"action": r.action, "resource_type": r.resource_type, "changes": r.changes}
            for r in capped
        ],
    )
    assert len(capped) == 1


def test_forms_limiter_down_and_stored_cap(pg_client, db_session, live, monkeypatch):
    _, h, site = live

    async def broken(identifier):
        raise ConnectionError("limiter unavailable")

    with monkeypatch.context() as m:
        m.setattr(limiters.site_form_collection_day_limiter, "try_acquire", broken)
        r = forms(
            "gaps-13-submit-limiter-down-429",
            submit(pg_client, site),
            "The form's daily limiter forced to fail (stands in for a Redis outage).",
        )
        assert r.status_code == 429
    assert submit(pg_client, site).status_code == 202
    monkeypatch.setattr(coll, "MAX_STORED_ENTRIES", 1)
    r = forms(
        "gaps-14-submit-form-full-429",
        submit(pg_client, site),
        "Stored-entry cap lowered from 20000 to 1 for this capture; one entry is stored.",
    )
    assert r.status_code == 429


def test_forms_visitor_limits(pg_client, db_session, live):
    _, h, site = live
    make_form(pg_client, h, site, "order")

    def clear_minute():
        r = redis.Redis.from_url(settings.REDIS_URL)
        for k in r.scan_iter("http_site_form_ip_min*"):
            r.delete(k)

    for i in range(5):
        assert submit(pg_client, site, ip=f"2001:db8:1:2::{i + 1:x}").status_code == 202
    r = forms(
        "gaps-15-submit-same-ipv6-64-429",
        submit(pg_client, site, ip="2001:db8:1:2:ffff::9"),
        "6th in a minute, each from a different address inside one IPv6 /64.",
    )
    assert r.status_code == 429
    ip = "203.0.113.70"
    share = settings.SITE_FORM_COLLECTION_PER_DAY * settings.SITE_FORM_VISITOR_SHARE_PERCENT // 100
    for i in range(share):
        if i % 5 == 0:
            clear_minute()
        assert submit(pg_client, site, ip=ip).status_code == 202
    clear_minute()
    r = forms(
        "gaps-16-submit-visitor-share-of-one-form-429",
        submit(pg_client, site, ip=ip),
        f"Entry {share + 1} of the day from one visitor to one form (the per-minute counter cleared "
        "between batches).",
    )
    assert r.status_code == 429, r.text
    # the per-site daily limit also counts the refused attempt above
    order = {"name": "Ada Example", "phone": "+2348000000000", "order": "Two boxes"}
    sent = share + 1
    while sent < settings.SITE_FORM_IP_PER_DAY:
        clear_minute()
        r = submit(pg_client, site, "order", ip=ip, fields=order)
        assert r.status_code in (202, 422), r.text
        sent += 1
    clear_minute()
    r = forms(
        "gaps-17-submit-visitor-day-limit-429",
        submit(pg_client, site, "order", ip=ip, fields=order),
        f"Request {sent + 1} of the day from one visitor to one site, across two forms.",
    )
    assert r.status_code == 429, r.text


def test_forms_roles_and_switch_off(pg_client, db_session, live, monkeypatch):
    tenant, h, site = live
    assert submit(pg_client, site).status_code == 202
    base = f"{URL}/{site['id']}"
    for n, role in (("18", UserRole.VIEWER), ("19", UserRole.SUPPORT_AGENT)):
        _, other = make_user(db_session, tenant, role=role)
        r = forms(
            f"gaps-{n}-inbox-{role.value.replace('_', '-')}-403",
            pg_client.get(f"{base}/entries", headers=other),
        )
        assert r.status_code == 403
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    note = "SITE_BUILDER_ENABLED=false."
    forms(
        "gaps-20-create-form-switched-off-503",
        pg_client.post(f"{base}/collections", json={"template": "order"}, headers=h),
        note,
    )
    forms(
        "gaps-21-update-form-switched-off-503",
        pg_client.patch(f"{base}/collections/enquiry", json={"title": "Ask us"}, headers=h),
        note,
    )
    inbox(pg_client, h, site, "gaps-22-inbox-switched-off-200", note)
    forms(
        "gaps-23-delete-form-switched-off-200",
        pg_client.delete(f"{base}/collections/enquiry", headers=h),
        note,
    )


def test_forms_signed_started_at_second_key(pg_client, db_session, live, monkeypatch):
    _, h, site = live
    monkeypatch.setattr(settings, "SITE_FORM_STARTED_AT_MODE", "enforce")
    signed = coll.sign_started_at(KEY2, site["id"], "enquiry", int(time.time()) - 10)
    forms(
        "gaps-24-submit-signed-with-second-key",
        submit(pg_client, site, startedAt=signed),
        "`enforce` mode; `startedAt` signed with the second renderer key (signed by the API's own "
        "helper, standing in for the renderer).",
    )
    r = inbox(pg_client, h, site, "gaps-25-inbox-after-second-key", "The entry was stored.")
    assert len(r.json()["data"]) == 1, r.text


# --- address rename ---------------------------------------------------------------------------------------


@pytest.fixture
def renaming(monkeypatch):
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "staging-sites.luranai.com")


def rename(client, h, site_id, slug):
    return client.patch(f"{URL}/{site_id}", json={"slug": slug}, headers=h)


def test_rename_suspended(pg_client, db_session, renaming, super_admin_token):
    _, _, h, site = published(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    assert rename(pg_client, h, site["id"], "fresh-cuts-new").status_code == 200
    takedown(pg_client, super_admin_token, site)
    ren("gaps-01-rename-suspended-site-409", rename(pg_client, h, site["id"], "fresh-cuts-x"))
    ren(
        "gaps-02-release-on-suspended-site-409",
        pg_client.delete(f"{URL}/{site['id']}/address/aliases/{old}", headers=h),
    )


def test_rename_brand(pg_client, db_session, renaming):
    tenant, _, h, site = published(pg_client, db_session, name="Fresh Cuts")
    row = db_session.get(Site, UUID(site["id"]))
    spec = dict(db_session.get(SiteVersion, row.published_version_id).spec)
    spec["meta"] = {**spec["meta"], "name": "GTBank Online Loans"}
    bad = SiteService(db_session).create_version(
        tenant.id,
        row.id,
        spec,
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
    )
    row.published_version_id = bad.id  # pointed straight at it, past the publish gate
    db_session.commit()
    r = ren(
        "gaps-03-rename-brand-not-allowed-422",
        rename(pg_client, h, site["id"], "fresh-cuts-new"),
        "A version posing as a bank was made live directly in the database (content that got past "
        "an older gate).",
    )
    assert r.status_code == 422, r.text


def test_rename_expiry(pg_client, db_session, renaming):
    _, _, h, site = published(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    assert rename(pg_client, h, site["id"], "fresh-cuts-new").status_code == 200
    alias = db_session.query(SiteSlugAlias).filter_by(slug=old).one()
    alias.expires_at = ago(minutes=1)
    db_session.commit()
    note = "The old address's `expires_at` set into the past in the database."
    ren("gaps-04-by-host-expired-old-address-404", by_host(pg_client, host(site)), note)
    ren(
        "gaps-05-get-address-after-expiry",
        pg_client.get(f"{URL}/{site['id']}/address", headers=h),
        note,
    )
    _, _, other = new_tenant(db_session)
    ren(
        "gaps-06-other-tenant-slug-check-expired",
        pg_client.get(f"{URL}/slug-check?slug={old}", headers=other),
        note,
    )
    r = ren(
        "gaps-07-other-tenant-creates-expired-address",
        pg_client.post(URL, json={"name": "Newcomer", "slug": old}, headers=other),
        note,
    )
    assert r.status_code == 201, r.text


def test_rename_purge_through_worker(pg_client, db_session, renaming, stub):
    flush_redis()
    _, _, h, site = published(pg_client, db_session, name="Fresh Cuts")
    drain(stub)
    assert rename(pg_client, h, site["id"], "fresh-cuts-new").status_code == 200
    got = drain(stub)
    ren.data(
        "gaps-08-purge-delivered-by-worker",
        "Published site renamed through the API; what the renderer stub received from the real "
        "worker.",
        got,
    )
    assert got, "no purge delivered"
