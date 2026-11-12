"""Signed-in POST /api/v1/customer/conversations/message forwards source/source_meta (F-4)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.conversation import ConversationSession, SessionStatus
from app.db.models.customer_user import CustomerUser
from app.db.models.tenant import Tenant, TenantAIConfig, TenantCapabilities
from tests.api.v1.test_chat_message_attribution import POST_ID, _stubs
from tests.api.v1.test_customer_conversations import _customer_headers

URL = "/api/v1/customer/conversations/message"


def _setup(db: Session) -> tuple[UUID, dict[str, str]]:
    prefix = uuid4().hex[:8]
    tenant = Tenant(
        id=uuid4(),
        name=f"t_{prefix}",
        display_name=f"T {prefix}",
        api_key_hash=uuid4().hex,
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
    customer = CustomerUser(
        id=uuid4(),
        full_name="Attr Customer",
        email=f"attr-{prefix}@example.com",
        hashed_password="hashed",
        is_active=True,
        email_verified_at=datetime.now(UTC),
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return tenant.id, _customer_headers(customer)


def _post(client, tenant_id, headers, **extra):
    s1, s2, s3 = _stubs()
    with s1, s2, s3:
        return client.post(
            URL,
            headers=headers,
            json={"message": "hi", "tenant_id": str(tenant_id), **extra},
        )


def _row(db: Session, session_id: str) -> ConversationSession:
    db.expire_all()
    return db.execute(
        select(ConversationSession).where(ConversationSession.id == UUID(session_id))
    ).scalar_one()


def test_signed_in_new_conversation_stores_explore_channel_post_and_post_id(client, db: Session):
    tenant_id, headers = _setup(db)
    r = _post(
        client,
        tenant_id,
        headers,
        source="explore_channel_post",
        source_meta={"post_id": POST_ID, "position": 1, "ranked": True, "reason": "following"},
    )
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source == "explore_channel_post"
    assert row.source_meta["post_id"] == POST_ID
    assert row.source_meta["reason"] == "following"
    assert row.source_meta["ranked"] is True


def test_signed_in_message_reusing_a_session_inside_the_reuse_window_keeps_its_source(
    client, db: Session
):
    tenant_id, headers = _setup(db)
    first = _post(client, tenant_id, headers, source="explore_browse")
    assert first.status_code == 200, first.text
    second = _post(
        client,
        tenant_id,
        headers,
        source="explore_channel_post",
        source_meta={"post_id": POST_ID},
    )
    assert second.status_code == 200, second.text
    assert second.json()["session_id"] == first.json()["session_id"]
    row = _row(db, first.json()["session_id"])
    assert row.status == SessionStatus.ACTIVE
    assert row.source == "explore_browse"
    assert row.source_meta is None


def test_signed_in_malformed_source_meta_does_not_fail_the_message(client, db: Session):
    tenant_id, headers = _setup(db)
    r = _post(
        client,
        tenant_id,
        headers,
        source="explore_channel_post",
        source_meta={"category_filter": "bogus"},
    )
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source == "explore_channel_post"
    assert row.source_meta is None


def test_signed_in_wrong_typed_or_spoofed_source_never_fails_the_message(client, db: Session):
    tenant_id, headers = _setup(db)
    r = _post(client, tenant_id, headers, source=["x"], source_meta="abc")
    assert r.status_code == 200, r.text
    row = _row(db, r.json()["session_id"])
    assert row.source == "unknown"
    assert row.source_meta is None

    tenant_id, headers = _setup(db)
    r = _post(client, tenant_id, headers, source="whatsapp", source_meta=[1])
    assert r.status_code == 200, r.text
    assert _row(db, r.json()["session_id"]).source == "unknown"
