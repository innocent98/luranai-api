"""Platform-admin visibility: conversations, WhatsApp capacity, tenant insights and activity.

Platform-wide numbers are asserted as deltas against a baseline read before seeding, so a
database that already holds rows cannot break them; per-tenant numbers are exact.
"""

from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.security import create_access_token
from app.db.models.conversation import ConversationSession, Ticket, TicketStatus
from app.db.models.knowledge import KnowledgeSource, SourceStatus, SourceType
from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole
from app.db.models.user import UserRole
from app.db.models.whatsapp import WhatsAppConnection
from tests.entitlements.helpers import make_tenant, make_user

BASE = "/api/v1/platform"
TODAY = datetime.now(UTC).date()
WHATSAPP_STATUSES = (
    "connected",
    "awaiting_pair",
    "connecting",
    "reconnecting",
    "logged_out",
    "failed",
)


@pytest.fixture
def auth(super_admin_token):
    return {"Authorization": f"Bearer {super_admin_token}"}


@pytest.fixture
def plain_admin_headers(db_session):
    """A platform admin with role ADMIN: passes the analytics guard, not the tenants guard."""
    admin = PlatformAdmin(
        email=f"plain_{uuid4().hex[:8]}@testdomain.com",
        hashed_password="x",
        full_name="Plain Admin",
        role=PlatformAdminRole.ADMIN,
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()
    token = create_access_token(
        subject=str(admin.id),
        additional_claims={"role": admin.role.value, "admin_type": "platform_admin"},
    )
    return {"Authorization": f"Bearer {token}"}


def _at(days_ago: int) -> datetime:
    """Noon UTC on the calendar day `days_ago` days before today."""
    return datetime.combine(TODAY - timedelta(days=days_ago), time(12, 0), tzinfo=UTC)


def _conversation(db, tenant, days_ago: int, source: str | None = "widget") -> ConversationSession:
    row = ConversationSession(
        tenant_id=tenant.id,
        user_identifier=f"visitor-{uuid4().hex[:8]}",
        source=source,
        created_at=_at(days_ago),
    )
    db.add(row)
    db.flush()
    return row


def _connection(db, tenant, status: str, minutes_ago: int = 0) -> WhatsAppConnection:
    tag = uuid4().hex
    row = WhatsAppConnection(
        tenant_id=tenant.id,
        status=status,
        label=f"line-{tag[:4]}",
        phone_e164="2348055500000",
        phone_hmac=tag + tag[:32],
        session_key=tag,
        consent_version="v1",
        consent_accepted_at=datetime.now(UTC),
        created_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
    )
    db.add(row)
    db.flush()
    return row


@pytest.fixture
def world(db_session):
    """Three tenants with known conversation history and WhatsApp lines."""
    a = make_tenant(db_session, "growth")
    b = make_tenant(db_session, "lite")
    c = make_tenant(db_session, "lite", whatsapp_override=False)
    d = make_tenant(db_session, "lite", with_caps=False)

    # Tenant A: 3 in the last 7 days, 4 in 30, 5 in 90, 6 ever.
    _conversation(db_session, a, 0)
    first = _conversation(db_session, a, 2)
    _conversation(db_session, a, 2, source="whatsapp")
    _conversation(db_session, a, 10, source=None)
    _conversation(db_session, a, 40)
    _conversation(db_session, a, 100)
    # Tenant B: 1 in 7, 1 in 30, 2 in 90, 2 ever.
    _conversation(db_session, b, 1, source="direct")
    _conversation(db_session, b, 35)

    # WhatsApp: A has 2 connected, 1 awaiting_pair, 1 failed; B has 1 connected, 1 logged_out.
    _connection(db_session, a, "connected", minutes_ago=50)
    _connection(db_session, a, "connected", minutes_ago=40)
    _connection(db_session, a, "awaiting_pair", minutes_ago=30)
    _connection(db_session, a, "failed", minutes_ago=20)
    _connection(db_session, b, "connected", minutes_ago=10)
    _connection(db_session, b, "logged_out", minutes_ago=5)

    # Rollups for A: 2 active users (+1 inactive), 1 active source (+1 inactive), 2 unresolved
    # tickets (open, missed) and 2 settled ones.
    make_user(db_session, a)
    other, _ = make_user(db_session, a, UserRole.SUPPORT_AGENT)
    inactive, _ = make_user(db_session, a)
    inactive.is_active = False
    for status, hash_ in ((SourceStatus.ACTIVE, "h1"), (SourceStatus.INACTIVE, "h2")):
        db_session.add(
            KnowledgeSource(
                tenant_id=a.id,
                name=f"doc-{hash_}",
                source_type=SourceType.FAQ,
                content_hash=hash_,
                status=status,
            )
        )
    for status in (
        TicketStatus.OPEN,
        TicketStatus.MISSED,
        TicketStatus.RESOLVED,
        TicketStatus.CLOSED,
    ):
        db_session.add(
            Ticket(
                tenant_id=a.id,
                session_id=first.id,
                ticket_number=f"TKT-T-{uuid4().hex[:10]}",
                status=status,
                summary="needs a human",
            )
        )
    db_session.flush()
    return {"a": a, "b": b, "c": c, "d": d, "other_user": other}


# ------------------------------------------------------------------------- auth


@pytest.mark.parametrize(
    "path",
    [
        "/analytics/conversations",
        "/analytics/whatsapp",
        "/tenants/insights",
        f"/tenants/{uuid4()}/activity",
    ],
)
def test_requires_a_platform_admin(pg_client, regular_user_token, path):
    assert pg_client.get(BASE + path).status_code == 401
    tenant_headers = {"Authorization": f"Bearer {regular_user_token}"}
    assert pg_client.get(BASE + path, headers=tenant_headers).status_code == 401


def test_tenant_routes_need_super_admin_but_analytics_do_not(pg_client, plain_admin_headers):
    assert (
        pg_client.get(f"{BASE}/analytics/conversations", headers=plain_admin_headers).status_code
        == 200
    )
    assert (
        pg_client.get(f"{BASE}/analytics/whatsapp", headers=plain_admin_headers).status_code == 200
    )
    assert pg_client.get(f"{BASE}/tenants/insights", headers=plain_admin_headers).status_code == 403
    assert (
        pg_client.get(f"{BASE}/tenants/{uuid4()}/activity", headers=plain_admin_headers).status_code
        == 403
    )


# ---------------------------------------------------------------- conversations


def test_conversation_analytics_counts_windows_sources_and_top_tenants(pg_client, auth, world):
    # Platform totals include whatever else is in the database, so they are lower-bounded here;
    # the exact delta check is test_conversation_analytics_delta_against_a_baseline.
    r = pg_client.get(f"{BASE}/analytics/conversations?days=30", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["days"] == 30
    assert body["generated_at"]
    totals = body["totals"]
    # 4 (A) + 1 (B) fall in the 30-day window; the platform total can only be at least that.
    assert body["total"] >= 5
    assert totals["last_30d"] == body["total"]  # a 30-day window IS last_30d
    assert totals["last_7d"] >= 4  # A:3 + B:1
    assert totals["last_90d"] >= 7 and totals["all_time"] >= 8
    assert totals["last_7d"] <= totals["last_30d"] <= totals["last_90d"] <= totals["all_time"]

    # previous window (days 31..60 ago) holds A's day-40 and B's day-35 conversations
    assert body["previous_period_total"] >= 2
    expected = round(
        (body["total"] - body["previous_period_total"]) * 100 / body["previous_period_total"], 1
    )
    assert body["change_pct"] == expected

    daily = body["daily"]
    assert len(daily) == 30
    assert daily[-1]["date"] == TODAY.isoformat()
    assert daily[0]["date"] == (TODAY - timedelta(days=29)).isoformat()
    assert [d["date"] for d in daily] == sorted(d["date"] for d in daily)
    assert sum(d["count"] for d in daily) == body["total"]
    by_date = {d["date"]: d["count"] for d in daily}
    assert by_date[(TODAY - timedelta(days=2)).isoformat()] >= 2
    assert by_date[(TODAY - timedelta(days=3)).isoformat()] >= 0  # zero-filled day exists

    sources = {s["source"]: s["count"] for s in body["by_source"]}
    assert sources["widget"] >= 2 and sources["whatsapp"] >= 1
    assert sources["unknown"] >= 1 and sources["direct"] >= 1  # null source -> "unknown"
    counts = [s["count"] for s in body["by_source"]]
    assert counts == sorted(counts, reverse=True)
    assert sum(counts) == body["total"]

    top = body["top_tenants"]
    assert len(top) <= 10
    by_tenant = {t["tenant_id"]: t for t in top}
    assert [t["count"] for t in top] == sorted((t["count"] for t in top), reverse=True)
    a_id, b_id = str(world["a"].id), str(world["b"].id)
    assert by_tenant[a_id]["count"] == 4 and by_tenant[b_id]["count"] == 1
    assert by_tenant[a_id]["tenant_name"] == world["a"].display_name
    assert top.index(by_tenant[a_id]) < top.index(by_tenant[b_id])


def test_conversation_analytics_delta_against_a_baseline(pg_client, auth, db_session):
    before = pg_client.get(f"{BASE}/analytics/conversations?days=7", headers=auth).json()
    tenant = make_tenant(db_session, "lite")
    _conversation(db_session, tenant, 0)
    _conversation(db_session, tenant, 6)
    _conversation(db_session, tenant, 7)  # one day outside a 7-day window
    after = pg_client.get(f"{BASE}/analytics/conversations?days=7", headers=auth).json()

    assert after["total"] - before["total"] == 2
    assert after["totals"]["last_7d"] - before["totals"]["last_7d"] == 2
    assert after["totals"]["last_30d"] - before["totals"]["last_30d"] == 3
    assert after["totals"]["all_time"] - before["totals"]["all_time"] == 3
    assert len(after["daily"]) == 7
    assert sum(d["count"] for d in after["daily"]) == after["total"]


def test_conversation_analytics_single_day_window(pg_client, auth, db_session):
    tenant = make_tenant(db_session, "lite")
    _conversation(db_session, tenant, 0)
    r = pg_client.get(f"{BASE}/analytics/conversations?days=1", headers=auth).json()
    assert len(r["daily"]) == 1 and r["daily"][0]["date"] == TODAY.isoformat()
    assert r["total"] == r["daily"][0]["count"] >= 1


def test_change_pct_is_null_when_the_previous_period_is_empty(db_session):
    from app.services.platform_visibility_service import PlatformVisibilityService

    far_future = datetime(2041, 6, 15, 10, 0, tzinfo=UTC)  # nothing in any database is this new
    body = PlatformVisibilityService(db_session, now=far_future).conversation_analytics(30)
    assert body.total == 0 and body.previous_period_total == 0 and body.change_pct is None
    assert len(body.daily) == 30 and all(d.count == 0 for d in body.daily)
    assert body.daily[-1].date == far_future.date()
    assert body.by_source == [] and body.top_tenants == []


def test_windows_are_whole_utc_days(db_session):
    from app.services.platform_visibility_service import PlatformVisibilityService

    now = datetime(2031, 3, 15, 23, 59, 59, tzinfo=UTC)
    tenant = make_tenant(db_session, "lite")
    for stamp in (
        datetime(2031, 3, 15, 0, 0, 0, tzinfo=UTC),  # first second of today
        datetime(2031, 3, 14, 23, 59, 59, tzinfo=UTC),  # last second of yesterday
        datetime(2031, 3, 9, 0, 0, 0, tzinfo=UTC),  # first second of a 7-day window
        datetime(2031, 3, 8, 23, 59, 59, tzinfo=UTC),  # one second outside it
    ):
        db_session.add(
            ConversationSession(tenant_id=tenant.id, user_identifier=uuid4().hex, created_at=stamp)
        )
    db_session.flush()

    week = PlatformVisibilityService(db_session, now=now).tenant_activity(tenant.id, 7)
    assert week.total == 3
    counts = {d.date.isoformat(): d.count for d in week.daily}
    assert list(counts)[0] == "2031-03-09" and list(counts)[-1] == "2031-03-15"
    assert counts["2031-03-09"] == counts["2031-03-14"] == counts["2031-03-15"] == 1
    assert sum(counts.values()) == 3
    assert PlatformVisibilityService(db_session, now=now).tenant_activity(tenant.id, 30).total == 4


@pytest.mark.parametrize("days", [0, 366, -3])
def test_conversation_days_is_validated(pg_client, auth, days):
    assert (
        pg_client.get(f"{BASE}/analytics/conversations?days={days}", headers=auth).status_code
        == 422
    )


# --------------------------------------------------------------------- whatsapp


def test_whatsapp_analytics_capacity_status_and_privacy(pg_client, auth, db_session, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_MAX_CONNECTIONS", 8)
    monkeypatch.setattr(settings, "WHATSAPP_CAPACITY_ALERT_PERCENT", 75)
    before = pg_client.get(f"{BASE}/analytics/whatsapp", headers=auth).json()

    a = make_tenant(db_session, "growth")
    b = make_tenant(db_session, "lite")
    make_tenant(db_session, "lite", whatsapp_override=False)  # no access
    make_tenant(db_session, "lite", with_caps=False)  # no capabilities row at all
    _connection(db_session, a, "connected", minutes_ago=50)
    _connection(db_session, a, "connected", minutes_ago=40)
    _connection(db_session, a, "awaiting_pair", minutes_ago=30)
    _connection(db_session, a, "failed", minutes_ago=20)
    _connection(db_session, b, "connected", minutes_ago=10)
    _connection(db_session, b, "logged_out", minutes_ago=5)

    r = pg_client.get(f"{BASE}/analytics/whatsapp", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()

    assert set(body["by_status"]) == set(WHATSAPP_STATUSES)  # all six keys, always
    delta = {k: body["by_status"][k] - before["by_status"][k] for k in WHATSAPP_STATUSES}
    assert delta == {
        "connected": 3,
        "awaiting_pair": 1,
        "connecting": 0,
        "reconnecting": 0,
        "logged_out": 1,
        "failed": 1,
    }

    cap, cap_before = body["capacity"], before["capacity"]
    assert cap["max_connections"] == 8 and cap["alert_percent"] == 75
    assert cap["enabled"] is settings.WHATSAPP_ENABLED
    assert cap["connected"] - cap_before["connected"] == 3
    assert cap["live"] - cap_before["live"] == 4  # connected x3 + awaiting_pair x1; not failed
    expected_live = sum(
        body["by_status"][s] for s in ("connected", "awaiting_pair", "connecting", "reconnecting")
    )
    assert cap["live"] == expected_live
    assert cap["utilization_pct"] == round(cap["live"] * 100 / 8, 1)

    assert body["tenants_with_access"] - before["tenants_with_access"] == 2
    assert body["tenants_connected"] - before["tenants_connected"] == 2

    conns = body["connections"]
    assert 0 < len(conns) <= 200
    created = [c["created_at"] for c in conns]
    assert created == sorted(created, reverse=True)  # newest first
    newest = conns[0]
    assert newest["status"] == "logged_out" and newest["tenant_id"] == str(b.id)
    assert newest["tenant_name"] == b.display_name and newest["ai_enabled"] is True
    assert newest["created_at"].endswith("Z")  # always UTC, whatever the DB session offset is
    assert set(newest) == {
        "connection_id",
        "tenant_id",
        "tenant_name",
        "label",
        "status",
        "ai_enabled",
        "last_connected_at",
        "last_disconnect_at",
        "last_disconnect_reason",
        "created_at",
    }
    for forbidden in ("2348055500000", "phone", "hmac", "session_key"):
        assert forbidden not in r.text


def test_whatsapp_capacity_with_a_zero_limit_does_not_divide_by_zero(pg_client, auth, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_MAX_CONNECTIONS", 0)
    r = pg_client.get(f"{BASE}/analytics/whatsapp", headers=auth)
    assert r.status_code == 200 and r.json()["capacity"]["utilization_pct"] == 0.0


# ---------------------------------------------------------------------- insights


def test_insights_is_not_shadowed_by_the_tenant_id_route(pg_client, auth):
    r = pg_client.get(f"{BASE}/tenants/insights", headers=auth)
    assert r.status_code == 200, r.text  # /{tenant_id} would answer 422 for a non-UUID
    assert isinstance(r.json(), list)


def test_insights_rows_carry_counts_rollups_and_capabilities(pg_client, auth, world):
    r = pg_client.get(f"{BASE}/tenants/insights?days=30", headers=auth)
    assert r.status_code == 200, r.text
    rows = {row["tenant_id"]: row for row in r.json()}
    assert len(rows) == len(r.json())  # one row per tenant

    a = rows[str(world["a"].id)]
    assert (a["conversations_7d"], a["conversations_30d"], a["conversations_90d"]) == (3, 4, 5)
    assert a["conversations_total"] == 6 and a["conversations_in_window"] == 4
    assert a["last_conversation_at"].startswith(TODAY.isoformat())
    assert (a["whatsapp_connected"], a["whatsapp_live"], a["whatsapp_total"]) == (2, 3, 4)
    assert a["can_use_whatsapp"] is True and a["whatsapp_limit"] == 5  # growth plan
    assert a["team_members"] == 2  # the inactive user is not counted
    assert a["knowledge_sources"] == 1  # inactive source not counted
    assert a["open_tickets"] == 2  # open + missed
    assert a["capabilities"]["tenant_id"] == str(world["a"].id)
    assert a["capabilities"]["can_use_whatsapp"] is True
    assert a["override_fields"] == []

    b = rows[str(world["b"].id)]
    assert (b["conversations_7d"], b["conversations_30d"], b["conversations_90d"]) == (1, 1, 2)
    assert (
        b["conversations_total"] == 2 and b["whatsapp_connected"] == 1 and b["whatsapp_total"] == 2
    )
    assert b["team_members"] == 0 and b["knowledge_sources"] == 0 and b["open_tickets"] == 0

    c = rows[str(world["c"].id)]  # access switched off by hand
    assert c["can_use_whatsapp"] is False
    assert c["override_fields"] == ["can_use_whatsapp"]
    assert c["conversations_total"] == 0 and c["last_conversation_at"] is None

    d = rows[str(world["d"].id)]  # no capabilities row
    assert d["capabilities"] is None and d["can_use_whatsapp"] is False
    assert d["whatsapp_limit"] is None and d["override_fields"] == []


def test_insights_window_follows_days(pg_client, auth, world):
    rows = {
        r["tenant_id"]: r
        for r in pg_client.get(f"{BASE}/tenants/insights?days=7", headers=auth).json()
    }
    assert rows[str(world["a"].id)]["conversations_in_window"] == 3
    rows = {
        r["tenant_id"]: r
        for r in pg_client.get(f"{BASE}/tenants/insights?days=90", headers=auth).json()
    }
    assert rows[str(world["a"].id)]["conversations_in_window"] == 5
    assert pg_client.get(f"{BASE}/tenants/insights?days=0", headers=auth).status_code == 422


def test_insights_does_not_run_a_query_per_tenant(pg_client, auth, db_session):
    from sqlalchemy import event

    for _ in range(6):
        make_tenant(db_session, "lite")
    statements: list[str] = []

    def count(conn, cursor, statement, *_):
        statements.append(statement)

    bind = db_session.get_bind()
    event.listen(bind, "before_cursor_execute", count)
    try:
        assert pg_client.get(f"{BASE}/tenants/insights", headers=auth).status_code == 200
    finally:
        event.remove(bind, "before_cursor_execute", count)

    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len(selects) <= 10, selects  # auth lookup + a fixed handful of GROUP BYs


# ---------------------------------------------------------------------- activity


def test_tenant_activity(pg_client, auth, world):
    tid = world["a"].id
    r = pg_client.get(f"{BASE}/tenants/{tid}/activity?days=7", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["tenant_id"] == str(tid) and body["days"] == 7 and body["total"] == 3
    assert len(body["daily"]) == 7 and body["daily"][-1]["date"] == TODAY.isoformat()
    by_date = {d["date"]: d["count"] for d in body["daily"]}
    assert by_date[TODAY.isoformat()] == 1
    assert by_date[(TODAY - timedelta(days=2)).isoformat()] == 2
    assert by_date[(TODAY - timedelta(days=1)).isoformat()] == 0
    assert sum(by_date.values()) == body["total"]
    assert body["by_source"] == [
        {"source": "widget", "count": 2},
        {"source": "whatsapp", "count": 1},
    ]

    conns = body["whatsapp_connections"]
    assert [c["status"] for c in conns] == ["failed", "awaiting_pair", "connected", "connected"]
    assert "tenant_id" not in conns[0] and "tenant_name" not in conns[0]
    assert "2348055500000" not in r.text and "hmac" not in r.text

    wide = pg_client.get(f"{BASE}/tenants/{tid}/activity?days=90", headers=auth).json()
    assert wide["total"] == 5 and len(wide["daily"]) == 90
    assert {"source": "unknown", "count": 1} in wide["by_source"]


def test_tenant_activity_is_scoped_to_the_tenant(pg_client, auth, world):
    body = pg_client.get(f"{BASE}/tenants/{world['b'].id}/activity?days=30", headers=auth).json()
    assert body["total"] == 1
    assert body["by_source"] == [{"source": "direct", "count": 1}]
    assert len(body["whatsapp_connections"]) == 2


def test_tenant_activity_unknown_tenant_is_404(pg_client, auth):
    r = pg_client.get(f"{BASE}/tenants/{uuid4()}/activity", headers=auth)
    assert r.status_code == 404 and r.json() == {"detail": "Tenant not found"}


def test_tenant_activity_validates_input(pg_client, auth, world):
    assert pg_client.get(f"{BASE}/tenants/not-a-uuid/activity", headers=auth).status_code == 422
    assert (
        pg_client.get(f"{BASE}/tenants/{world['a'].id}/activity?days=400", headers=auth).status_code
        == 422
    )


def test_service_failure_returns_a_generic_detail(pg_client, auth, monkeypatch):
    from app.services import platform_visibility_service as svc

    def boom(self, days):
        raise RuntimeError("secret connection string leaked")

    monkeypatch.setattr(svc.PlatformVisibilityService, "conversation_analytics", boom)
    r = pg_client.get(f"{BASE}/analytics/conversations", headers=auth)
    assert r.status_code == 500
    assert "secret" not in r.text and "RuntimeError" not in r.text
    assert r.json()["detail"].startswith("Could not load conversation analytics")
