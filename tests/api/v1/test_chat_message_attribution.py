"""POST /api/v1/chat/message stores source/source_meta on the NEW session only (F-4)."""

from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.conversation import ConversationSession
from app.db.models.tenant import Tenant, TenantAIConfig, TenantCapabilities

POST_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"


def _make_tenant(db: Session) -> UUID:
    prefix = uuid4().hex[:8]
    tenant = Tenant(
        id=uuid4(),
        name=f"tenant_{prefix}",
        display_name=f"Tenant {prefix}",
        api_key_hash=uuid4().hex,
        subscription_tier="trial",
        subscription_status="trialing",
    )
    db.add(tenant)
    db.flush()
    db.add(
        TenantAIConfig(
            id=uuid4(),
            tenant_id=tenant.id,
            brand_voice={},
            escalation_keywords=[],
            max_response_tokens=250,
            grounding_requirement=True,
        )
    )
    db.add(
        TenantCapabilities(
            id=uuid4(),
            tenant_id=tenant.id,
            can_create_tickets=True,
            can_access_analytics=True,
            can_upload_knowledge=True,
            max_conversations_per_month=1000,
        )
    )
    db.commit()
    return tenant.id


def _stubs():
    from app.services.chat_automation_orchestrator import AutomationTurnResult

    async def _gen(
        self, prompt, max_tokens=800, model_name=None, system_message=None, image_urls=None
    ):
        return "Here is your answer.", 30, False

    async def _retr(self, *, tenant_id, query, max_chunks, score_threshold):
        return [], []

    async def _auto(self, **kwargs):
        return AutomationTurnResult(handled=False)

    return (
        patch("app.services.rag_service.RAGService.generate_ai_response", new=_gen),
        patch("app.services.rag_service.RAGService.retrieve_relevant_chunks", new=_retr),
        patch(
            "app.services.chat_automation_orchestrator.ChatAutomationOrchestrator.handle_turn",
            new=_auto,
        ),
    )


def _post(client, tenant_id: UUID, **extra):
    body = {
        "message": "hello there",
        "tenant_id": str(tenant_id),
        "user_identifier": f"v-{uuid4().hex[:8]}",
        **extra,
    }
    s1, s2, s3 = _stubs()
    with s1, s2, s3:
        return client.post("/api/v1/chat/message", json=body)


def _row(db: Session, session_id: str) -> ConversationSession:
    db.expire_all()
    return db.execute(
        select(ConversationSession).where(ConversationSession.id == UUID(session_id))
    ).scalar_one()


def test_new_session_stores_source_and_post_id_from_the_request(client, db: Session):
    tenant_id = _make_tenant(db)
    r = _post(
        client,
        tenant_id,
        source="explore_channel_post",
        source_meta={"post_id": POST_ID, "position": 2, "ranked": True, "reason": "new"},
    )
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source == "explore_channel_post"
    assert row.source_meta["post_id"] == POST_ID
    assert row.source_meta["position"] == 2
    assert row.source_meta["ranked"] is True
    assert row.source_meta["reason"] == "new"


def test_explore_browse_with_ranked_and_reason_is_stored(client, db: Session):
    tenant_id = _make_tenant(db)
    r = _post(
        client,
        tenant_id,
        source="explore_browse",
        source_meta={"ranked": False, "reason": "popular_now", "page": 1},
    )
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source == "explore_browse"
    assert row.source_meta["ranked"] is False
    assert row.source_meta["reason"] == "popular_now"


def test_unknown_source_is_coerced_to_unknown_and_the_chat_still_starts(client, db: Session):
    tenant_id = _make_tenant(db)
    r = _post(client, tenant_id, source="from_mars")
    assert r.status_code == 200, r.text
    assert _row(db, r.json()["session_id"]).source == "unknown"


def test_malformed_source_meta_does_not_fail_the_first_message(client, db: Session):
    tenant_id = _make_tenant(db)
    r = _post(
        client,
        tenant_id,
        source="explore_browse",
        source_meta={"category_filter": "not_a_category"},
    )
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source == "explore_browse"
    assert row.source_meta is None


def test_no_source_keeps_todays_behaviour(client, db: Session):
    tenant_id = _make_tenant(db)
    r = _post(client, tenant_id)
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source == "unknown"
    assert row.source_meta is None


def test_reused_session_keeps_its_original_source(client, db: Session):
    tenant_id = _make_tenant(db)
    r1 = _post(client, tenant_id, source="explore_browse", user_identifier="v-reuse")
    assert r1.status_code == 200, r1.text
    sid = r1.json()["session_id"]
    r2 = _post(
        client,
        tenant_id,
        session_id=sid,
        user_identifier="v-reuse",
        source="explore_channel_post",
        source_meta={"post_id": POST_ID},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["session_id"] == sid
    row = _row(db, sid)
    assert row.source == "explore_browse"
    assert row.source_meta is None


def test_whatsapp_context_var_still_wins_when_the_request_has_none(client, db: Session):
    tenant_id = _make_tenant(db)
    var = MagicMock()
    var.get.return_value = ("whatsapp", {"provider": "twilio"})
    with patch("app.api.v1.endpoints.chat.new_session_attribution", var):
        r = _post(client, tenant_id)
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source == "whatsapp"
    assert row.source_meta["provider"] == "twilio"


def test_visitor_bootstrap_accepts_the_new_keys(client, db: Session):
    tenant_id = _make_tenant(db)
    r = client.post(
        "/api/v1/chat/sessions",
        json={
            "tenant_id": str(tenant_id),
            "user_identifier": "boot-1",
            "source": "explore_channel_post",
            "source_meta": {"post_id": POST_ID.upper(), "ranked": True, "reason": "new"},
        },
    )
    assert r.status_code == 201, r.text
    row = _row(db, r.json()["id"])
    assert row.source == "explore_channel_post"
    assert row.source_meta["post_id"] == POST_ID


def test_wrong_typed_source_fields_never_fail_the_message(client, db: Session):
    tenant_id = _make_tenant(db)
    for extra in (
        {"source": ["x"]},
        {"source": 5},
        {"source": "x" * 500},
        {"source_meta": "abc"},
        {"source_meta": [1]},
    ):
        r = _post(client, tenant_id, **extra)
        assert r.status_code == 200, (extra, r.text)
        row = _row(db, r.json()["session_id"])
        assert row.source == "unknown"
        assert row.source_meta is None


def test_oversize_provider_is_not_stored_and_message_succeeds(client, db: Session):
    tenant_id = _make_tenant(db)
    r = _post(
        client,
        tenant_id,
        source="explore_browse",
        source_meta={"provider": "p" * 10240, "position": 10**9, "page": -1, "ranked": True},
    )
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source_meta["provider"] is None
    assert row.source_meta["position"] is None
    assert row.source_meta["page"] is None
    assert row.source_meta["ranked"] is True


def test_request_cannot_claim_whatsapp_source(client, db: Session):
    tenant_id = _make_tenant(db)
    r = _post(client, tenant_id, source="whatsapp", source_meta={"provider": "twilio"})
    assert r.status_code == 200, r.text
    assert _row(db, r.json()["session_id"]).source == "unknown"


def test_context_var_applies_per_field(client, db: Session):
    tenant_id = _make_tenant(db)
    var = MagicMock()
    var.get.return_value = ("whatsapp", {"provider": "twilio"})
    with patch("app.api.v1.endpoints.chat.new_session_attribution", var):
        r = _post(client, tenant_id, source_meta={"position": 3})
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source == "whatsapp"
    assert row.source_meta["position"] == 3
