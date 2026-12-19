"""Opus review of #285: abuse of the public submit endpoint, retention, export (failing-first)."""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event

from app.core.config import settings
from app.db.models.audit import AuditLog
from app.db.models.site import Site, SiteStatus
from app.db.models.site_collection import EntryStatus, SiteEntry
from app.db.models.tenant import Tenant
from app.site_builder import collections as coll
from app.utils import http_rate_limiter as limiters
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    add_draft,
    public_api_settings,
    published_site,
    renderer,
)
from tests.site_builder.test_collections import (  # noqa: F401
    GOOD,
    OLD,
    entries,
    fresh_ip,
    live,
    make_form,
    submit,
)

SPAMMY = {"name": "Eve", "message": "http://a.example http://b.example http://c.example"}


# --- H1: the form cap is not a handle for denial of service -----------------------------------------


def test_the_form_cap_is_charged_only_for_entries_that_are_stored(
    pg_client, db_session, live, monkeypatch
):
    _, _, site, _ = live
    monkeypatch.setattr(limiters.site_form_collection_day_limiter, "max_calls", 2)
    for _ in range(4):
        assert submit(pg_client, site, hp="gotcha").status_code == 202  # honeypot
        assert submit(pg_client, site, startedAt=datetime.now(UTC).isoformat()).status_code == 202
        assert submit(pg_client, site, fields={"name": ""}).status_code == 422  # invalid
    assert submit(pg_client, site).status_code == 202
    assert submit(pg_client, site, fields={"name": "Bola", "message": "hello"}).status_code == 202
    assert submit(pg_client, site, fields={"name": "Chi", "message": "hi"}).status_code == 429


def test_ipv6_visitors_share_one_budget_per_64(pg_client, db_session, live, monkeypatch):
    _, _, site, _ = live
    monkeypatch.setattr(limiters.site_form_ip_minute_limiter, "max_calls", 2)
    codes = [
        submit(
            pg_client, site, ip=f"2001:db8:1:2:{i}::1", fields={"name": f"n{i}", "message": "m"}
        ).status_code
        for i in range(1, 4)
    ]
    assert codes == [202, 202, 429]  # three addresses of one /64 are one visitor
    assert submit(pg_client, site, ip="2001:db8:1:3::1").status_code == 202  # another /64
    assert coll.ip_hash("2001:db8:1:2::1") == coll.ip_hash("2001:db8:1:2:ffff::9")
    assert coll.ip_hash("2001:db8:1:2::1") != coll.ip_hash("2001:db8:1:3::1")
    assert coll.ip_hash("203.0.113.5") != coll.ip_hash("203.0.113.6")


def test_the_owner_sees_once_a_day_that_the_form_was_capped_without_any_personal_data(
    pg_client, db_session, live, monkeypatch
):
    tenant, _, site, form = live
    monkeypatch.setattr(limiters.site_form_collection_day_limiter, "max_calls", 1)
    assert submit(pg_client, site).status_code == 202
    for i in range(3):
        assert (
            submit(pg_client, site, fields={"name": f"Secret{i}", "message": "x"}).status_code
            == 429
        )
    db_session.expire_all()
    rows = db_session.query(AuditLog).filter(AuditLog.action == "site_form_capped").all()
    assert len(rows) == 1 and rows[0].tenant_id == tenant.id
    assert "Secret" not in json.dumps(rows[0].changes, default=str)


def test_the_form_limiter_fails_closed_when_redis_is_down(pg_client, db_session, live, monkeypatch):
    _, _, site, _ = live

    async def down(self, identifier):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(limiters.RedisRateLimiter, "try_acquire", down)
    r = submit(pg_client, site)
    assert r.status_code == 429 and r.headers["retry-after"] == "60"
    assert entries(db_session, site) == []
    assert (
        submit(pg_client, site, hp="x").status_code == 202
    )  # not stored, so never needed the limiter


# --- M1: spam does not fill the form; insert-then-check is race safe ----------------------------------


def test_spam_rows_do_not_count_toward_the_stored_cap(pg_client, db_session, live, monkeypatch):
    _, _, site, _ = live
    monkeypatch.setattr(coll, "MAX_STORED_ENTRIES", 2)
    for _ in range(3):
        assert submit(pg_client, site, fields=SPAMMY).status_code == 202
    assert {e.status for e in entries(db_session, site)} == {EntryStatus.SPAM}
    assert submit(pg_client, site).status_code == 202
    assert submit(pg_client, site, fields={"name": "B", "message": "m"}).status_code == 202
    assert submit(pg_client, site, fields={"name": "C", "message": "m"}).status_code == 429


def test_old_spam_is_purged_but_old_real_entries_wait_for_their_retention(
    pg_client, db_session, live
):
    _, _, site, _ = live
    submit(pg_client, site, fields=SPAMMY)
    submit(pg_client, site)
    spam, real = entries(db_session, site)
    long_ago = datetime.now(UTC) - timedelta(days=coll.SPAM_RETENTION_DAYS + 1)
    spam.created_at = real.created_at = long_ago
    db_session.commit()
    assert coll.CollectionService(db_session).purge_expired() == 1
    assert [e.id for e in entries(db_session, site)] == [real.id]


def test_the_stored_cap_check_runs_under_a_per_form_lock(pg_client, db_session, live):
    _, _, site, _ = live
    seen: list[str] = []

    def spy(conn, cursor, statement, *a):
        seen.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", spy)
    try:
        assert submit(pg_client, site).status_code == 202
    finally:
        event.remove(engine, "before_cursor_execute", spy)
    lock = next(i for i, s in enumerate(seen) if "pg_advisory_xact_lock" in s)
    count = next(i for i, s in enumerate(seen) if "count(" in s.lower() and "site_entries" in s)
    insert = next(i for i, s in enumerate(seen) if "INSERT INTO site_entries" in s)
    assert lock < count < insert


# --- M2: shortening retention applies to what is already stored ----------------------------------------


def test_changing_retention_moves_the_expiry_of_existing_entries(pg_client, db_session, live):
    _, headers, site, _ = live
    submit(pg_client, site)
    [entry] = entries(db_session, site)
    entry.created_at = datetime.now(UTC) - timedelta(days=40)
    db_session.commit()
    path = f"{URL}/{site['id']}/collections/enquiry"
    assert pg_client.patch(path, json={"retention_days": 30}, headers=headers).status_code == 200
    [entry] = entries(db_session, site)
    assert entry.expires_at < datetime.now(UTC)  # 40 days old, kept 30: due now
    assert coll.CollectionService(db_session).purge_expired() == 1
    submit(pg_client, site)
    [entry] = entries(db_session, site)
    assert pg_client.patch(path, json={"retention_days": 90}, headers=headers).status_code == 200
    [entry] = entries(db_session, site)
    assert abs((entry.expires_at - (entry.created_at + timedelta(days=90))).total_seconds()) < 5


# --- L1 ... L6 -------------------------------------------------------------------------------------------


def test_deeply_nested_json_is_a_422_not_a_500(pg_client, live):
    _, _, site, _ = live
    path = f"/api/v1/public/sites/{site['id']}/collections/enquiry/entries"
    from tests.site_builder.test_collections import host_of

    headers = {
        **renderer(),
        "X-Luran-Client-Ip": fresh_ip(),
        "X-Luran-Host": host_of(site),
        "Content-Type": "application/json",
    }
    r = pg_client.post(path, content=b'{"fields":' + b"[" * 16000, headers=headers)
    assert r.status_code == 422, r.text[:200]
    r = pg_client.post(
        path, content=b'{"fields":' + b"[" * 8000 + b"]" * 8000 + b"}", headers=headers
    )
    assert r.status_code == 422


def test_export_of_a_lapsed_tenant_without_a_grace_clock(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session)
    draft = create_site(pg_client, headers, name="Another")
    add_draft(db_session, tenant, draft["id"])
    db_session.get(Tenant, tenant.id).subscription_status = "canceled"
    db_session.commit()
    assert db_session.get(Site, site["id"]).plan_lapsed_at is None
    r = pg_client.get(f"{URL}/{site['id']}/export", headers=headers)
    assert r.status_code == 200  # a published site: the grace period starts now
    assert db_session.get(Site, site["id"]).plan_lapsed_at is not None
    # a site that was never published has no grace to spend: no right to publish, no export
    r = pg_client.get(f"{URL}/{draft['id']}/export", headers=headers)
    assert r.status_code == 403 and r.json()["code"] == "export_unavailable"


def test_a_genuine_second_identical_entry_later_is_not_dropped():
    cid, digest = "c1", coll.ip_hash("203.0.113.9")
    first = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    args = (cid, None, digest, "2026-12-19T09:59:00Z", {"name": "Ada"})
    same_minute = coll.idempotency_hash(*args, now=first + timedelta(seconds=40))
    assert coll.idempotency_hash(*args, now=first) == same_minute  # a double click
    assert coll.idempotency_hash(*args, now=first + timedelta(minutes=30)) != same_minute


def test_the_entry_export_is_rate_limited(pg_client, live, monkeypatch):
    _, headers, site, _ = live
    monkeypatch.setattr(limiters.site_ops_rate_limiter, "max_calls", 2)
    path = f"{URL}/{site['id']}/collections/enquiry/export"
    codes = [
        pg_client.get(path + f"?format={f}", headers=headers).status_code
        for f in ("csv", "json", "csv")
    ]
    assert codes == [200, 200, 429]


def test_the_json_export_is_streamed_in_order(pg_client, db_session, live):
    _, headers, site, _ = live
    for i in range(3):
        submit(pg_client, site, fields={"name": f"N{i}", "message": "m"})
    r = pg_client.get(f"{URL}/{site['id']}/collections/enquiry/export?format=json", headers=headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert "content-length" not in r.headers  # chunked: never built whole in memory
    data = r.json()["data"]
    assert [e["fields"]["name"] for e in data] == ["N0", "N1", "N2"]


def test_the_ip_hash_uses_its_own_derived_key():
    derived = hmac.new(settings.SECRET_KEY.encode(), b"form-ip-v1", hashlib.sha256).digest()
    expected = hmac.new(derived, b"203.0.113.5", hashlib.sha256).hexdigest()
    assert coll.ip_hash("203.0.113.5") == expected


def test_the_owner_can_always_erase_even_with_the_kill_switch_off(
    pg_client, db_session, live, monkeypatch
):
    _, headers, site, _ = live
    submit(pg_client, site)
    [entry] = entries(db_session, site)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    assert (
        pg_client.delete(f"{URL}/{site['id']}/entries/{entry.id}", headers=headers).status_code
        == 204
    )
    r = pg_client.delete(f"{URL}/{site['id']}/collections/enquiry", headers=headers)
    assert r.status_code == 200 and r.json()["data"]["deleted"] is True
