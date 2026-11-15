"""Platform-admin AI vs Flow comparison analytics (``GET /platform/analytics/ai-flows``).

Regression: ``Message.meta`` is an ``EncryptedJSON`` column (Fernet ciphertext in a TEXT
column), so the service's old ``Message.meta["flow_triggered"]`` SQL expression raised
``NotImplementedError: Operator 'getitem' is not supported on this expression`` on every
call, even with zero rows, and the endpoint returned 500. The flow flag can only be read
after decryption, so classification now happens in Python.

Real Postgres (``db_session`` shared with the app through ``pg_client``); no external calls.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.db.models.conversation import (
    ConversationSession,
    Message,
    MessageRole,
    SessionStatus,
    Ticket,
)
from app.db.models.flow import (
    Flow,
    FlowExecution,
    FlowExecutionStatus,
    FlowStatus,
    FlowTriggerType,
)
from app.db.models.tenant import Tenant
from app.services.platform_analytics_service import PlatformAnalyticsService

URL = "/api/v1/platform/analytics/ai-flows"


def _tenant(db, label: str) -> Tenant:
    prefix = uuid4().hex[:8]
    tenant = Tenant(
        name=f"{label}_{prefix}",
        display_name=f"{label} {prefix}",
        api_key_hash=uuid4().hex,
        subscription_tier="trial",
        subscription_status="trialing",
    )
    db.add(tenant)
    db.flush()
    return tenant


def _session(db, tenant: Tenant, status=SessionStatus.ACTIVE) -> ConversationSession:
    session = ConversationSession(
        tenant_id=tenant.id, user_identifier=f"u_{uuid4().hex[:8]}", status=status
    )
    db.add(session)
    db.flush()
    return session


def _msg(db, session, role=MessageRole.ASSISTANT, meta=None, created_at=None) -> Message:
    msg = Message(session_id=session.id, role=role, content="hello", meta=meta)
    if created_at is not None:
        msg.created_at = created_at
    db.add(msg)
    db.flush()
    return msg


def _flow(db, tenant: Tenant) -> Flow:
    flow = Flow(
        tenant_id=tenant.id,
        name=f"flow_{uuid4().hex[:6]}",
        status=FlowStatus.ACTIVE,
        trigger_type=FlowTriggerType.KEYWORD,
        nodes={},
    )
    db.add(flow)
    db.flush()
    return flow


def _execution(db, flow, session, status) -> FlowExecution:
    ex = FlowExecution(flow_id=flow.id, session_id=session.id, status=status)
    db.add(ex)
    db.flush()
    return ex


def _ticket(db, session) -> Ticket:
    ticket = Ticket(
        tenant_id=session.tenant_id,
        session_id=session.id,
        ticket_number=f"TKT-TEST-{uuid4().hex[:8]}",
        summary="needs a human",
    )
    db.add(ticket)
    db.flush()
    return ticket


@pytest.fixture
def auth(super_admin_token):
    return {"Authorization": f"Bearer {super_admin_token}"}


@pytest.fixture
def seeded(db_session):
    """Two tenants; AI-only, flow-only and mixed sessions; one out-of-window message.

    Expected (days=30):
      ai_interactions=5 (m1 m2 m3 m7 m8), flow_interactions=3 (m4 m5 m6)
      flow executions: 1 completed + 1 failed -> 50.0 / 50.0
      AI sessions (non-flow-execution sessions with a non-flow reply): s1 s2 s5 -> 2 resolved
      escalations: ai=1 (s2), flow=1 (s3)
    """
    db = db_session
    tenant_a = _tenant(db, "tenant_a")
    tenant_b = _tenant(db, "tenant_b")
    flow_a = _flow(db, tenant_b)

    s1 = _session(db, tenant_a, SessionStatus.RESOLVED)
    _msg(db, s1, MessageRole.USER)
    _msg(
        db,
        s1,
        meta={
            "retrieval_hit": True,
            "avg_similarity": 0.8,
            "token_breakdown": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        },
    )
    _msg(
        db,
        s1,
        meta={
            "retrieval_hit": False,
            "avg_similarity": 0.2,
            "token_breakdown": {
                "prompt_tokens": 200,
                "completion_tokens": 100,
                "total_tokens": 300,
            },
            "response_quality": {"has_uncertainty": True},
        },
    )
    # Outside the 30 day window: must not be counted.
    _msg(db, s1, meta=None, created_at=datetime.now(UTC) - timedelta(days=60))

    s2 = _session(db, tenant_a)
    _msg(db, s2, meta=None)
    _ticket(db, s2)

    s3 = _session(db, tenant_b)
    _msg(db, s3, meta={"flow_triggered": True, "flow_id": str(flow_a.id)})
    _msg(db, s3, meta={"flow_triggered": True})
    _execution(db, flow_a, s3, FlowExecutionStatus.COMPLETED)
    _ticket(db, s3)

    # Mixed: has a flow execution (so not an "AI session") but one non-flow reply.
    s4 = _session(db, tenant_b)
    _msg(db, s4, meta={"flow_triggered": True})
    _msg(db, s4, meta={"flow_triggered": False})
    _execution(db, flow_a, s4, FlowExecutionStatus.FAILED)

    s5 = _session(db, tenant_b, SessionStatus.RESOLVED)
    _msg(db, s5, meta={"retrieval_hit": True, "avg_similarity": 0.6})
    db.flush()
    return {"tenant_a": tenant_a, "tenant_b": tenant_b}


def test_empty_database_returns_zeroes_not_500(db_session):
    result = PlatformAnalyticsService(db_session).get_ai_flow_comparison_metrics(days=30)

    kpis = result["kpis"]
    assert kpis["ai_interactions"] == 0
    assert kpis["flow_interactions"] == 0
    assert kpis["ai_escalations"] == 0
    assert kpis["flow_escalations"] == 0
    assert kpis["ai_resolution_rate"] == 0
    assert kpis["flow_completion_rate"] == 0
    assert kpis["flow_failure_rate"] == 0
    assert result["daily_trend"] == []
    assert result["top_tenants"] == []
    assert result["rag_quality"]["samples"] == 0


def test_service_numbers_on_seeded_data(db_session, seeded):
    result = PlatformAnalyticsService(db_session).get_ai_flow_comparison_metrics(days=30)

    kpis = result["kpis"]
    assert kpis["ai_interactions"] == 5
    assert kpis["flow_interactions"] == 3
    assert kpis["ai_escalations"] == 1
    assert kpis["flow_escalations"] == 1
    assert kpis["ai_resolution_rate"] == pytest.approx(66.67)
    assert kpis["flow_completion_rate"] == 50.0
    assert kpis["flow_failure_rate"] == 50.0

    assert result["outcomes"] == {
        "ai": {"resolved": 2, "escalated": 1},
        "flow": {"completed": 1, "failed": 1, "escalated": 1},
    }

    assert sum(d["ai_interactions"] for d in result["daily_trend"]) == 5
    assert sum(d["flow_interactions"] for d in result["daily_trend"]) == 3

    top = result["top_tenants"]
    assert [t["tenant_id"] for t in top] == [
        str(seeded["tenant_b"].id),
        str(seeded["tenant_a"].id),
    ]
    assert top[0]["ai_interactions"] == 2
    assert top[0]["flow_interactions"] == 3
    assert top[0]["total_interactions"] == 5
    assert top[0]["flow_share_percentage"] == 60.0
    assert top[1]["ai_interactions"] == 3
    assert top[1]["flow_interactions"] == 0
    assert top[1]["flow_share_percentage"] == 0.0

    rag = result["rag_quality"]
    assert rag["samples"] == 4  # non-flow replies that carry a metadata dict
    assert rag["retrieval_hit_rate"] == 50.0
    assert rag["retrieval_miss_rate"] == 50.0
    assert rag["avg_similarity"] == pytest.approx(0.533, abs=1e-3)
    assert rag["uncertainty_rate"] == 25.0
    assert rag["prompt_tokens_total"] == 300
    assert rag["prompt_tokens_avg"] == 150.0


def test_window_excludes_old_rows(db_session, seeded):
    # days=7 is the endpoint minimum; everything seeded "now" is still inside it, the
    # 60-day-old message stays out in both.
    result = PlatformAnalyticsService(db_session).get_ai_flow_comparison_metrics(days=7)
    assert result["kpis"]["ai_interactions"] == 5


def test_endpoint_returns_200_with_numbers(pg_client, auth, seeded):
    resp = pg_client.get(f"{URL}?days=30", headers=auth)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["period_days"] == 30
    assert body["kpis"]["ai_interactions"] == 5
    assert body["kpis"]["flow_interactions"] == 3
    assert body["kpis"]["flow_completion_rate"] == 50.0


def test_endpoint_returns_200_when_empty(pg_client, auth):
    resp = pg_client.get(f"{URL}?days=30", headers=auth)

    assert resp.status_code == 200, resp.text
    assert resp.json()["kpis"]["ai_interactions"] == 0


def test_endpoint_requires_platform_admin(pg_client, regular_user_token):
    assert pg_client.get(URL).status_code in (401, 403)
    resp = pg_client.get(URL, headers={"Authorization": f"Bearer {regular_user_token}"})
    assert resp.status_code in (401, 403)


def test_endpoint_failure_does_not_leak_exception_text(pg_client, auth, monkeypatch):
    def boom(self, days=30):
        raise RuntimeError("secret internal detail: postgres://user:pw@host/db")

    monkeypatch.setattr(PlatformAnalyticsService, "get_ai_flow_comparison_metrics", boom)

    resp = pg_client.get(URL, headers=auth)

    assert resp.status_code == 500
    assert "secret internal detail" not in resp.text
    assert "postgres://" not in resp.text
    assert resp.json()["detail"] == "Failed to fetch AI/Flow comparison metrics"
