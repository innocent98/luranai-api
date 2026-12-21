"""Forms (collections), the public submit endpoint and the inbox (B5, collections slice)."""

from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from loguru import logger
from sqlalchemy import text

from app.core.config import settings
from app.db.models.site import Site, SiteStatus
from app.db.models.site_collection import EntryStatus, SiteEntry
from app.db.models.tenant import TenantStatus
from app.db.models.user import UserRole
from app.site_builder import collections as coll
from app.utils import http_rate_limiter as limiters
from tests.site_builder.conftest import URL, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    assert_valid,
    by_host,
    host_of,
    public_api_settings,
    published_site,
    renderer,
)

_ips = count(10)
OLD = "2026-01-01T00:00:00Z"  # a form shown long ago: not "too fast"
GOOD = {"name": "Ada", "message": "Do you do weddings?"}


def fresh_ip() -> str:
    return f"203.0.113.{next(_ips) % 250 + 1}"


def make_form(client, headers, site, template="enquiry", **body):
    r = client.post(
        f"{URL}/{site['id']}/collections", json={"template": template, **body}, headers=headers
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def submit(client, site, key="enquiry", fields=None, ip=None, host=None, headers=None, **body):
    body.setdefault("startedAt", OLD)
    sent = {
        **renderer(),
        "X-Luran-Client-Ip": ip or fresh_ip(),
        "X-Luran-Host": host or host_of(site),
        **(headers or {}),
    }
    return client.post(
        f"/api/v1/public/sites/{site['id']}/collections/{key}/entries",
        json={"fields": GOOD if fields is None else fields, **body},
        headers=sent,
    )


@pytest.fixture
def live(pg_client, db_session):
    tenant, user, headers, site = published_site(pg_client, db_session)
    form = make_form(pg_client, headers, site)
    return tenant, headers, site, form


def entries(db, site):
    db.expire_all()
    return list(
        db.query(SiteEntry).filter(SiteEntry.site_id == site["id"]).order_by(SiteEntry.created_at)
    )


# --- definitions ----------------------------------------------------------------------------------------


def test_the_templates_are_offered(pg_client, db_session):
    _, _, headers = new_tenant(db_session)
    site = pg_client.post(URL, json={"name": "A shop"}, headers=headers).json()["data"]
    data = pg_client.get(f"{URL}/{site['id']}/collections/templates", headers=headers).json()[
        "data"
    ]
    assert {t["template"] for t in data} == {"enquiry", "quote_request", "booking_request", "order"}


def test_a_form_created_from_a_template_is_served_to_the_renderer(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session)
    form = make_form(pg_client, headers, site)
    assert form["key"] == "enquiry" and form["status"] == "active" and form["retention_days"] == 365
    body = by_host(pg_client, host_of(site)).json()
    assert_valid("public-api-by-host", body)
    served = body["bound"]["collections"]
    assert [c["key"] for c in served] == ["enquiry"]
    assert set(served[0]) == {"key", "title", "submitLabel", "successMessage", "fields"}
    assert served[0]["fields"][0] == {
        "name": "name",
        "type": "text",
        "label": "Your name",
        "required": True,
        "maxLength": 80,
    }


@pytest.mark.parametrize(
    "fields",
    [
        [{"name": "Name", "type": "text", "label": "x"}],  # not lowercase
        [{"name": "a", "type": "text", "label": "x"}, {"name": "a", "type": "text", "label": "y"}],
        [{"name": "c", "type": "select", "label": "x"}],  # a select needs choices
        [{"name": "c", "type": "text", "label": "x", "choices": ["a"]}],  # choices only on select
        [{"name": "c", "type": "checkbox", "label": "x", "maxLength": 5}],
        [{"name": "c", "type": "text", "label": "x", "maxLength": 3000}],  # over the hard cap
        [{"name": f"f{i}", "type": "text", "label": "x"} for i in range(21)],
        [],
    ],
)
def test_bad_field_definitions_are_refused(pg_client, db_session, fields):
    _, _, headers, site = published_site(pg_client, db_session)
    r = pg_client.post(
        f"{URL}/{site['id']}/collections", json={"key": "x", "fields": fields}, headers=headers
    )
    assert r.status_code == 422, r.text


def test_a_site_has_at_most_ten_forms_and_a_key_is_unique(pg_client, db_session, monkeypatch):
    _, _, headers, site = published_site(pg_client, db_session)
    make_form(pg_client, headers, site)
    dup = pg_client.post(
        f"{URL}/{site['id']}/collections", json={"template": "enquiry"}, headers=headers
    )
    assert dup.status_code == 409 and dup.json()["code"] == "collection_exists"
    monkeypatch.setattr(coll, "MAX_COLLECTIONS_PER_SITE", 1)
    over = pg_client.post(
        f"{URL}/{site['id']}/collections", json={"template": "order"}, headers=headers
    )
    assert over.status_code == 409 and over.json()["code"] == "collection_limit"


def test_changing_a_form_changes_what_the_renderer_gets_and_archiving_removes_it(
    pg_client, db_session
):
    _, _, headers, site = published_site(pg_client, db_session)
    make_form(pg_client, headers, site)
    r = pg_client.patch(
        f"{URL}/{site['id']}/collections/enquiry",
        json={"title": "Ask us anything", "retention_days": 30},
        headers=headers,
    )
    assert r.status_code == 200 and r.json()["data"]["retention_days"] == 30
    assert (
        by_host(pg_client, host_of(site)).json()["bound"]["collections"][0]["title"]
        == "Ask us anything"
    )
    pg_client.patch(
        f"{URL}/{site['id']}/collections/enquiry", json={"status": "archived"}, headers=headers
    )
    assert by_host(pg_client, host_of(site)).json()["bound"]["collections"] == []
    assert submit(pg_client, site).status_code == 404


def test_retention_is_bounded(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    for days in (6, 3651):
        r = pg_client.post(
            f"{URL}/{site['id']}/collections",
            json={"template": "enquiry", "retention_days": days},
            headers=headers,
        )
        assert r.status_code == 422


def test_deleting_a_form_deletes_its_entries(pg_client, db_session, live):
    _, headers, site, _ = live
    assert submit(pg_client, site).status_code == 202
    r = pg_client.delete(f"{URL}/{site['id']}/collections/enquiry", headers=headers)
    assert r.json()["data"] == {"deleted": True, "entries_deleted": 1}
    assert entries(db_session, site) == []


def test_another_tenant_cannot_see_or_change_a_form_or_its_entries(pg_client, db_session, live):
    _, headers, site, _ = live
    submit(pg_client, site)
    entry_id = str(entries(db_session, site)[0].id)
    _, _, other = new_tenant(db_session)
    sid = site["id"]
    for method, path, kw in [
        ("get", f"{URL}/{sid}/collections", {}),
        ("get", f"{URL}/{sid}/collections/enquiry", {}),
        ("patch", f"{URL}/{sid}/collections/enquiry", {"json": {"title": "x"}}),
        ("delete", f"{URL}/{sid}/collections/enquiry", {}),
        ("get", f"{URL}/{sid}/entries", {}),
        ("get", f"{URL}/{sid}/entries/{entry_id}", {}),
        ("patch", f"{URL}/{sid}/entries/{entry_id}", {"json": {"status": "done"}}),
        ("delete", f"{URL}/{sid}/entries/{entry_id}", {}),
        ("get", f"{URL}/{sid}/collections/enquiry/export", {}),
        ("post", f"{URL}/{sid}/collections/enquiry/entries", {"json": {"fields": GOOD}}),
    ]:
        r = getattr(pg_client, method)(path, headers=other, **kw)
        assert r.status_code == 404, (method, path, r.status_code)
    assert len(entries(db_session, site)) == 1


def test_only_a_tenant_admin_can_reach_the_inbox(pg_client, db_session, live):
    tenant, headers, site, _ = live
    submit(pg_client, site)
    from tests.entitlements.helpers import make_user

    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):
        _, agent = make_user(db_session, tenant, role=role)
        assert pg_client.get(f"{URL}/{site['id']}/entries", headers=agent).status_code == 403
    assert pg_client.get(f"{URL}/{site['id']}/entries").status_code in (401, 403)


# --- the public submit endpoint ---------------------------------------------------------------------------


def test_a_submission_is_accepted_and_stored_encrypted(pg_client, db_session, live):
    _, _, site, form = live
    r = submit(pg_client, site, ip="198.51.100.9", page="/contact")
    assert r.status_code == 202
    assert r.json() == {"status": "received", "message": "Thanks, we will reply soon."}
    assert r.headers["cache-control"] == "no-store"
    [entry] = entries(db_session, site)
    assert entry.payload == GOOD and entry.status == EntryStatus.NEW and entry.page == "/contact"
    assert entry.expires_at is not None
    raw = db_session.execute(text("select payload from site_entries")).scalars().all()
    assert raw and all("Ada" not in v and "weddings" not in v for v in raw)
    assert entry.ip_hash and "198.51.100.9" not in entry.ip_hash and len(entry.ip_hash) == 64


def test_the_visitors_address_is_never_stored_raw(pg_client, db_session, live):
    _, _, site, _ = live
    submit(pg_client, site, ip="198.51.100.77")
    rows = db_session.execute(text("select * from site_entries")).mappings().all()
    assert not any("198.51.100.77" in str(v) for row in rows for v in row.values())


def test_validation_errors_use_the_contract_codes_and_do_not_echo_values(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    make_form(
        pg_client,
        headers,
        site,
        key="full",
        fields=[
            {"name": "name", "type": "text", "label": "Name", "required": True, "maxLength": 5},
            {"name": "email", "type": "email", "label": "Email"},
            {"name": "phone", "type": "phone", "label": "Phone"},
            {"name": "plan", "type": "select", "label": "Plan", "choices": ["a", "b"]},
            {"name": "guests", "type": "number", "label": "Guests"},
            {"name": "day", "type": "date", "label": "Day"},
            {"name": "agree", "type": "checkbox", "label": "Agree", "required": True},
        ],
    )
    r = submit(
        pg_client,
        site,
        key="full",
        fields={
            "name": "SecretNameTooLong",
            "email": "not-an-email",
            "phone": "12",
            "plan": "z",
            "guests": "lots",
            "day": "2026-13-45",
            "extra": "x",
        },
    )
    assert r.status_code == 422
    error = r.json()["error"]
    assert (
        error["code"] == "validation_failed"
        and error["message"] == "Please check the highlighted fields."
    )
    assert error["details"]["fields"] == {
        "extra": "unknown_field",
        "name": "too_long",
        "email": "invalid_email",
        "phone": "invalid_phone",
        "plan": "invalid_choice",
        "guests": "invalid_number",
        "day": "invalid_date",
        "agree": "required",
    }
    assert "SecretNameTooLong" not in r.text
    assert db_session.query(SiteEntry).count() == 0


def test_required_and_optional_fields(pg_client, db_session, live):
    _, _, site, _ = live
    r = submit(pg_client, site, fields={"name": "  ", "message": ""})
    assert r.json()["error"]["details"]["fields"] == {"name": "required", "message": "required"}
    ok = submit(pg_client, site, fields={"name": "Ada", "message": "hi"})  # email, phone optional
    assert ok.status_code == 202


def test_a_honeypot_or_a_too_fast_submit_looks_accepted_but_stores_nothing(
    pg_client, db_session, live
):
    _, _, site, _ = live
    real = submit(pg_client, site).json()
    bot = submit(pg_client, site, hp="http://spam.example")
    fast = submit(pg_client, site, startedAt=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert bot.status_code == fast.status_code == 202
    assert bot.json() == fast.json() == real
    assert len(entries(db_session, site)) == 1  # only the real one


def test_a_bot_that_sends_garbage_with_the_honeypot_learns_nothing(pg_client, db_session, live):
    _, _, site, _ = live
    r = submit(pg_client, site, fields={"zzz": "x"}, hp="x")
    assert r.status_code == 202 and r.json()["status"] == "received"


def test_a_missing_or_wrong_renderer_key_is_401(pg_client, live):
    _, _, site, _ = live
    path = f"/api/v1/public/sites/{site['id']}/collections/enquiry/entries"
    assert pg_client.post(path, json={"fields": GOOD}).status_code == 401
    r = pg_client.post(path, json={"fields": GOOD}, headers={"X-Renderer-Key": "wrong" * 8})
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


def test_unknown_unpublished_suspended_and_unserved_sites_are_all_404(pg_client, db_session, live):
    tenant, headers, site, _ = live
    assert (
        submit(pg_client, {"id": "00000000-0000-0000-0000-000000000000", "slug": "x"}).status_code
        == 404
    )
    assert submit(pg_client, {"id": "nope", "slug": "x"}).status_code == 404
    assert submit(pg_client, site, key="missing").json()["error"]["code"] == "collection_not_found"
    # the account is suspended
    t = db_session.get(type(tenant), tenant.id)
    t.status = TenantStatus.SUSPENDED
    db_session.commit()
    r = submit(pg_client, site)
    assert r.status_code == 404 and r.json()["error"]["code"] == "site_not_found"
    t.status = TenantStatus.ACTIVE
    db_session.commit()
    # unpublished
    pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    assert submit(pg_client, site).status_code == 404
    # suspended by a takedown
    row = db_session.get(Site, site["id"])
    row.status = SiteStatus.SUSPENDED
    db_session.commit()
    assert submit(pg_client, site).status_code == 404
    assert db_session.query(SiteEntry).count() == 0


def test_the_host_must_be_one_of_the_sites_hosts(pg_client, db_session, live):
    _, _, site, _ = live
    other = by_host  # noqa: F841
    assert submit(pg_client, site, host="evil.example.com").status_code == 404
    assert submit(pg_client, site, host="other-site.sites.test").status_code == 404
    missing = pg_client.post(
        f"/api/v1/public/sites/{site['id']}/collections/enquiry/entries",
        json={"fields": GOOD},
        headers={**renderer(), "X-Luran-Client-Ip": fresh_ip()},
    )
    assert missing.status_code == 400 and missing.json()["error"]["code"] == "invalid_request"
    assert db_session.query(SiteEntry).count() == 0


@pytest.mark.parametrize("ip", [None, "", "not-an-ip", "1.2.3.4.5", "999.1.1.1"])
def test_the_client_address_header_is_required_and_must_be_an_ip(pg_client, live, ip):
    _, _, site, _ = live
    headers = {**renderer(), "X-Luran-Host": host_of(site)}
    if ip is not None:
        headers["X-Luran-Client-Ip"] = ip
    r = pg_client.post(
        f"/api/v1/public/sites/{site['id']}/collections/enquiry/entries",
        json={"fields": GOOD},
        headers=headers,
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request"


def test_an_ipv6_visitor_is_fine(pg_client, db_session, live):
    _, _, site, _ = live
    assert submit(pg_client, site, ip="2001:db8::1").status_code == 202


def test_the_body_is_capped_at_16_kib_and_must_be_json(pg_client, db_session, live):
    _, _, site, _ = live
    big = submit(pg_client, site, fields={"name": "Ada", "message": "x" * 20000})
    assert big.status_code == 413 and big.json()["error"]["code"] == "payload_too_large"
    path = f"/api/v1/public/sites/{site['id']}/collections/enquiry/entries"
    base = {**renderer(), "X-Luran-Client-Ip": fresh_ip(), "X-Luran-Host": host_of(site)}
    form = pg_client.post(path, data="fields=1", headers=base)
    assert form.status_code == 415 and form.json()["error"]["code"] == "unsupported_media_type"
    bad = pg_client.post(
        path, content=b"{not json", headers={**base, "Content-Type": "application/json"}
    )
    assert bad.status_code == 422
    assert (
        pg_client.post(
            path, content=b"[1]", headers={**base, "Content-Type": "application/json"}
        ).status_code
        == 422
    )
    assert db_session.query(SiteEntry).count() == 0


def test_unknown_top_level_keys_are_422(pg_client, live):
    _, _, site, _ = live
    r = submit(pg_client, site, surprise="x")
    assert r.status_code == 422
    assert r.json()["error"]["details"]["fields"] == {"surprise": "unknown_field"}


def test_a_turnstile_token_is_accepted_and_ignored(pg_client, live):
    _, _, site, _ = live
    assert submit(pg_client, site, turnstileToken="token").status_code == 202


def test_per_visitor_limits_answer_429_with_retry_after(pg_client, db_session, live, monkeypatch):
    _, _, site, _ = live
    monkeypatch.setattr(limiters.site_form_ip_minute_limiter, "max_calls", 2)
    ip = fresh_ip()
    assert [submit(pg_client, site, ip=ip).status_code for _ in range(2)] == [202, 202]
    r = submit(pg_client, site, ip=ip)
    assert r.status_code == 429
    assert r.json() == {
        "error": {
            "code": "rate_limited",
            "message": "Too many submissions. Try again in a few minutes.",
            "details": {"retryAfterSeconds": 300},
        }
    }
    assert r.headers["retry-after"] == "300"
    assert submit(pg_client, site, ip=fresh_ip()).status_code == 202  # another visitor is fine
    # the two identical submits from one visitor are one entry (retry guard); the other visitor's is a second
    assert len(entries(db_session, site)) == 2


def test_the_daily_limit_per_visitor(pg_client, live, monkeypatch):
    _, _, site, _ = live
    monkeypatch.setattr(limiters.site_form_ip_day_limiter, "max_calls", 1)
    ip = fresh_ip()
    assert submit(pg_client, site, ip=ip).status_code == 202
    assert submit(pg_client, site, ip=ip).status_code == 429
    assert submit(pg_client, site, ip=fresh_ip()).status_code == 202


def test_the_daily_limit_per_form(pg_client, live, monkeypatch):
    _, _, site, _ = live
    monkeypatch.setattr(limiters.site_form_collection_day_limiter, "max_calls", 2)
    assert [submit(pg_client, site).status_code for _ in range(3)] == [202, 202, 429]


def test_a_full_form_stops_taking_entries(pg_client, db_session, live, monkeypatch):
    _, _, site, _ = live
    monkeypatch.setattr(coll, "MAX_STORED_ENTRIES", 1)
    assert submit(pg_client, site).status_code == 202
    r = submit(pg_client, site)
    assert r.status_code == 429 and r.headers["retry-after"] == "3600"


def test_a_retried_submit_is_stored_once(pg_client, db_session, live, monkeypatch):
    _, _, site, _ = live
    monkeypatch.setattr(limiters.site_form_ip_minute_limiter, "max_calls", 50)
    ip = fresh_ip()
    # derived key: same visitor, same page load, same content
    first = submit(pg_client, site, ip=ip)
    again = submit(pg_client, site, ip=ip)
    assert first.status_code == again.status_code == 202 and first.json() == again.json()
    assert len(entries(db_session, site)) == 1
    # a different page load of the same content is a new entry
    submit(pg_client, site, ip=ip, startedAt="2026-01-02T00:00:00Z")
    assert len(entries(db_session, site)) == 2
    # an explicit Idempotency-Key makes a retry match even when the page-load time differs...
    keyed = {"Idempotency-Key": "order-123"}
    same = {"name": "A", "message": "one"}
    submit(pg_client, site, ip=ip, headers=keyed, fields=same, startedAt="2026-02-01T00:00:00Z")
    submit(pg_client, site, ip=ip, headers=keyed, fields=same, startedAt="2026-02-02T00:00:00Z")
    assert len(entries(db_session, site)) == 3
    # ...but it can never suppress anyone else's submission: another visitor, or other content,
    # under the same key is a separate entry
    submit(pg_client, site, ip=fresh_ip(), headers=keyed, fields=same)
    submit(pg_client, site, ip=ip, headers=keyed, fields={"name": "A", "message": "two"})
    assert len(entries(db_session, site)) == 5


def test_link_stuffed_entries_are_filed_as_spam(pg_client, db_session, live):
    _, _, site, _ = live
    spammy = "http://a.example http://b.example www.c.example buy now"
    assert submit(pg_client, site, fields={"name": "Bot", "message": spammy}).status_code == 202
    [entry] = entries(db_session, site)
    assert entry.status == EntryStatus.SPAM and entry.spam_score == 3


def test_no_personal_data_reaches_the_logs(pg_client, db_session, live):
    _, _, site, _ = live
    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(str(m)), level="DEBUG")
    marker = "ZXQ-visitor-marker-77"
    try:
        submit(pg_client, site, ip="198.51.100.200", fields={"name": marker, "message": marker})
        submit(pg_client, site, ip="198.51.100.200", fields={"name": marker, "email": marker})
        submit(
            pg_client,
            site,
            ip="198.51.100.201",
            fields={"name": marker, "message": "x", "evil": marker},
        )
    finally:
        logger.remove(sink)
    joined = "\n".join(lines)
    assert marker not in joined and "198.51.100.200" not in joined


def test_form_submits_keep_working_when_the_builder_kill_switch_is_off(
    pg_client, db_session, live, monkeypatch
):
    _, headers, site, _ = live
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    assert submit(pg_client, site).status_code == 202
    # the owner can still read, export and delete what arrived; changing forms is switched off
    assert pg_client.get(f"{URL}/{site['id']}/entries", headers=headers).status_code == 200
    assert (
        pg_client.get(f"{URL}/{site['id']}/collections/enquiry/export", headers=headers).status_code
        == 200
    )
    assert (
        pg_client.patch(
            f"{URL}/{site['id']}/collections/enquiry", json={"title": "x"}, headers=headers
        ).status_code
        == 503
    )


# --- the inbox --------------------------------------------------------------------------------------------


def test_the_inbox_lists_newest_first_with_pagination_and_filters(pg_client, db_session, live):
    _, headers, site, _ = live
    for n in range(5):
        submit(pg_client, site, fields={"name": f"Visitor {n}", "message": "hi"})
    page1 = pg_client.get(f"{URL}/{site['id']}/entries?limit=2", headers=headers).json()
    assert [e["fields"]["name"] for e in page1["data"]] == ["Visitor 4", "Visitor 3"]
    assert page1["next_cursor"]
    page2 = pg_client.get(
        f"{URL}/{site['id']}/entries?limit=2&cursor={page1['next_cursor']}", headers=headers
    ).json()
    assert [e["fields"]["name"] for e in page2["data"]] == ["Visitor 2", "Visitor 1"]
    page3 = pg_client.get(
        f"{URL}/{site['id']}/entries?limit=2&cursor={page2['next_cursor']}", headers=headers
    ).json()
    assert [e["fields"]["name"] for e in page3["data"]] == ["Visitor 0"] and page3[
        "next_cursor"
    ] is None
    one = page1["data"][0]
    assert set(one) == {
        "id", "collection_key", "collection_title", "status", "source", "page", "note",
        "is_test", "fields", "created_at", "status_changed_at", "expires_at",
    }  # fmt: skip
    pg_client.patch(
        f"{URL}/{site['id']}/entries/{one['id']}", json={"status": "done"}, headers=headers
    )
    done = pg_client.get(f"{URL}/{site['id']}/entries?status=done", headers=headers).json()["data"]
    assert [e["id"] for e in done] == [one["id"]]
    assert (
        pg_client.get(f"{URL}/{site['id']}/entries?collection=missing", headers=headers).status_code
        == 404
    )
    assert (
        pg_client.get(f"{URL}/{site['id']}/entries?limit=500", headers=headers).status_code == 422
    )
    assert (
        pg_client.get(f"{URL}/{site['id']}/entries?cursor=garbage", headers=headers).status_code
        == 422
    )
    assert (
        pg_client.get(f"{URL}/{site['id']}/entries?status=bogus", headers=headers).status_code
        == 422
    )


def test_entries_move_through_the_status_workflow_with_a_note(pg_client, db_session, live):
    _, headers, site, _ = live
    submit(pg_client, site)
    entry = pg_client.get(f"{URL}/{site['id']}/entries", headers=headers).json()["data"][0]
    assert entry["status"] == "new" and entry["status_changed_at"] is None
    for status in ("read", "in_progress", "done", "archived"):
        r = pg_client.patch(
            f"{URL}/{site['id']}/entries/{entry['id']}",
            json={"status": status, "note": f"now {status}"},
            headers=headers,
        )
        assert r.status_code == 200
        assert r.json()["data"]["status"] == status and r.json()["data"]["note"] == f"now {status}"
    assert r.json()["data"]["status_changed_at"]
    raw_note = db_session.execute(text("select note from site_entries")).scalar_one()
    assert "archived" not in raw_note  # the note is encrypted too
    bad = pg_client.patch(
        f"{URL}/{site['id']}/entries/{entry['id']}", json={"status": "deleted"}, headers=headers
    )
    assert bad.status_code == 422


def test_an_entry_can_be_deleted_by_the_owner(pg_client, db_session, live):
    _, headers, site, _ = live
    submit(pg_client, site)
    entry_id = pg_client.get(f"{URL}/{site['id']}/entries", headers=headers).json()["data"][0]["id"]
    assert (
        pg_client.delete(f"{URL}/{site['id']}/entries/{entry_id}", headers=headers).status_code
        == 204
    )
    assert (
        pg_client.get(f"{URL}/{site['id']}/entries/{entry_id}", headers=headers).status_code == 404
    )
    assert entries(db_session, site) == []


def test_the_owner_can_record_a_whatsapp_order(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    make_form(pg_client, headers, site, template="order")
    ok = pg_client.post(
        f"{URL}/{site['id']}/collections/order/entries",
        json={
            "fields": {
                "name": "Tunde",
                "phone": "+234 803 000 0000",
                "items": "2 trays of puff-puff",
            },
            "source": "whatsapp",
            "note": "Paid by transfer",
        },
        headers=headers,
    )
    assert ok.status_code == 201
    data = ok.json()["data"]
    assert (
        data["source"] == "whatsapp"
        and data["status"] == "new"
        and data["note"] == "Paid by transfer"
    )
    bad = pg_client.post(
        f"{URL}/{site['id']}/collections/order/entries",
        json={"fields": {"name": "T"}},
        headers=headers,
    )
    assert bad.status_code == 422 and bad.json()["fields"]["items"] == "required"
    other = pg_client.post(
        f"{URL}/{site['id']}/collections/order/entries",
        json={"fields": {"name": "T"}, "source": "form"},
        headers=headers,
    )
    assert other.status_code == 422  # a manual entry cannot pretend to be a form submission


def test_export_csv_is_complete_and_safe_for_spreadsheets(pg_client, db_session, live):
    _, headers, site, _ = live
    submit(pg_client, site, fields={"name": '=HYPERLINK("http://x")', "message": "+1 and, comma"})
    submit(pg_client, site, fields={"name": "Bola", "message": "normal"})
    r = pg_client.get(f"{URL}/{site['id']}/collections/enquiry/export", headers=headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="enquiry-entries.csv"' in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    lines = r.text.strip().splitlines()
    assert lines[0] == "id,created_at,status,source,page,note,name,email,phone,message"
    assert len(lines) == 3
    assert "'=HYPERLINK" in r.text and "'+1 and" in r.text
    assert "Bola" in r.text


def test_export_json_and_unknown_formats(pg_client, db_session, live):
    _, headers, site, _ = live
    submit(pg_client, site)
    r = pg_client.get(f"{URL}/{site['id']}/collections/enquiry/export?format=json", headers=headers)
    assert r.status_code == 200 and r.json()["data"][0]["fields"] == GOOD
    assert (
        pg_client.get(
            f"{URL}/{site['id']}/collections/enquiry/export?format=xml", headers=headers
        ).status_code
        == 422
    )


def test_collection_listing_counts_entries_per_status(pg_client, db_session, live):
    _, headers, site, _ = live
    submit(pg_client, site)
    submit(pg_client, site, fields={"name": "B", "message": "http://a.b http://c.d http://e.f"})
    [form] = pg_client.get(f"{URL}/{site['id']}/collections", headers=headers).json()["data"]
    assert form["entry_counts"] == {"new": 1, "spam": 1}
    one = pg_client.get(f"{URL}/{site['id']}/collections/enquiry", headers=headers).json()["data"]
    assert one["entry_counts"] == {"new": 1, "spam": 1}


# --- retention --------------------------------------------------------------------------------------------


def test_entries_expire_after_the_forms_retention_and_the_job_deletes_them(
    pg_client, db_session, live
):
    _, headers, site, _ = live
    pg_client.patch(
        f"{URL}/{site['id']}/collections/enquiry", json={"retention_days": 30}, headers=headers
    )
    submit(pg_client, site)
    submit(pg_client, site, fields={"name": "Keep", "message": "m"})
    old, keep = entries(db_session, site)
    assert 29 <= (old.expires_at - datetime.now(UTC)).days <= 30
    old.expires_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    assert coll.CollectionService(db_session).purge_expired() == 1
    assert [e.id for e in entries(db_session, site)] == [keep.id]
    assert coll.CollectionService(db_session).purge_expired() == 0


def test_the_retention_job_is_scheduled_daily():
    from app.workers.site_builder import WorkerSettings, purge_expired_site_entries

    assert any(j.coroutine is purge_expired_site_entries for j in WorkerSettings.cron_jobs)


def test_the_definition_helpers_cover_the_contract_field_types():
    fields = coll.normalise_fields(
        [
            {"name": t, "type": t, "label": t, **({"choices": ["a"]} if t == "select" else {})}
            for t in ("text", "textarea", "email", "phone", "select", "checkbox", "number", "date")
        ]
    )
    assert [f["type"] for f in fields][-1] == "date"
    assert fields[1]["maxLength"] == 2000 and "maxLength" not in fields[5]
    clean, errors = coll.validate_submission(
        fields,
        {"text": "a", "textarea": "b", "email": "a@b.co", "phone": "+2348030000000", "select": "a",
         "checkbox": True, "number": "4.5", "date": "2026-12-25"},
    )  # fmt: skip
    assert errors == {} and clean["number"] == 4.5 and clean["checkbox"] is True


# --- card details are refused on the way in (Opus round 3) --------------------------------------------------


def test_a_submission_holding_a_card_number_is_refused_and_never_stored(
    pg_client, db_session, live
):
    from tests.site_builder.test_card_backstop import with_check_digit

    _, _, site, _ = live
    number = with_check_digit("4" + "24242424242424")
    r = submit(pg_client, site, fields={"name": "Ada", "message": f"card {number} exp 12/29"})
    assert r.status_code == 422, r.text
    error = r.json()["error"]
    assert error["code"] == "validation_failed"
    assert error["message"] == "Please do not enter card details here."
    assert error["details"]["fields"] == {"message": "invalid"}
    assert number not in r.text  # the value is never echoed back
    assert entries(db_session, site) == []


def test_an_ordinary_message_with_a_phone_number_and_a_reference_is_stored(
    pg_client, db_session, live
):
    _, _, site, _ = live
    r = submit(
        pg_client,
        site,
        fields={"name": "Ada", "message": "Call +2348012345678 about order ORD-20260115-0042"},
    )
    assert r.status_code == 202, r.text
    assert len(entries(db_session, site)) == 1
