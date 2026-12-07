"""What a Free tenant can and cannot do, proved at the real entry points (Free tier spec §4-§5).

(a) Base Q&A still answers from the knowledge base with `can_use_ai_chat_automation=False`.
(b) The 51st conversation in the month gets the 402 `conversation_limit_reached`.
(c) Switching on a gated feature (`sales_close`) gets the flat 403 `feature_not_in_plan`.
(d) WhatsApp inbound counts against the same monthly cap and is refused at it.

Postgres session with the seeded plans; the Free tenant's capabilities are copied from the real
Free plan row. Only the model call, the query embedding and the vector search are faked.
"""

from __future__ import annotations

from random import randint
from unittest.mock import patch
from uuid import uuid4

import pytest

from app.db.models.automation import TenantAction, TenantActionStatus
from app.db.models.conversation import ConversationSession
from app.db.models.knowledge import KnowledgeChunk, KnowledgeSource, SourceType
from app.db.models.sales_agent_config import TenantSalesAgentConfig
from app.services.chat_automation_orchestrator import ChatAutomationOrchestrator
from app.services.conversation_counting import count_conversations_this_month
from app.services.plan_catalog import plan_capabilities
from app.services.rag_service import RAGService
from app.services.whatsapp_inbound import handle_event
from tests.entitlements.helpers import caps_of, make_tenant, make_user
from tests.whatsapp.conftest import (  # noqa: F401  (fixtures)
    capacity_hook_calls,
    connect,
    fake_sidecar,
    inbound,
    llm,
    queue,
    wa_settings,
)

FREE_CAP = plan_capabilities("free")["max_conversations_per_month"]
MESSAGE_URL = "/api/v1/chat/message"
KB_FACT = "Placeholder Bakery opens at 9am and closes at 5pm, Monday to Friday."
ANSWER = "We open at 9am and close at 5pm, Monday to Friday."


@pytest.fixture
def free_tenant(db_session):
    tenant = make_tenant(db_session, "free")
    caps = caps_of(db_session, tenant)
    # The plan values this suite relies on, read off the stored row (not the catalog).
    assert caps.max_conversations_per_month == FREE_CAP == 50
    assert caps.can_use_ai_chat_automation is False
    assert caps.can_use_sales_close is False
    assert caps.can_use_whatsapp is True
    return tenant


def _seed_conversations(db, tenant_id, n: int) -> None:
    """`n` counted conversations this month (one row each, as the counter defines them)."""
    db.add_all(
        ConversationSession(tenant_id=tenant_id, user_identifier=f"seed-{uuid4().hex[:10]}")
        for _ in range(n)
    )
    db.commit()


def _post_message(client, tenant, identifier: str, text="When do you open?", session_id=None):
    body = {"message": text, "tenant_id": str(tenant.id), "user_identifier": identifier}
    if session_id is not None:
        body["session_id"] = session_id
    return client.post(MESSAGE_URL, json=body)


# --------------------------------------------------------------------------- (a) base Q&A


@pytest.fixture
def kb_chunk(db_session, free_tenant):
    source = KnowledgeSource(
        tenant_id=free_tenant.id,
        name="Opening hours",
        source_type=SourceType.FAQ,
        content_hash=uuid4().hex,
    )
    db_session.add(source)
    db_session.flush()
    chunk = KnowledgeChunk(
        tenant_id=free_tenant.id,
        source_id=source.id,
        content=KB_FACT,
        chunk_index=0,
        vector_id=uuid4().hex,
    )
    db_session.add(chunk)
    db_session.commit()
    return chunk


@pytest.fixture
def vector_hit(monkeypatch, kb_chunk):
    """The two external retrieval calls: the query embedding and the Qdrant search. The chunk
    lookup, re-ranking, scope and grounding policy all run for real against the database."""
    from app.utils.embedding import embedding_service
    from app.utils.qdrant_client import qdrant_manager

    async def _embed(text, use_rate_limit=True):
        return [0.1] * 8

    searched: list[dict] = []

    def _search(*, query_vector, tenant_id, limit, score_threshold, **kw):
        searched.append({"tenant_id": tenant_id})
        return [{"chunk_id": str(kb_chunk.id), "score": 0.93}]

    monkeypatch.setattr(embedding_service, "generate_query_embedding", _embed)
    monkeypatch.setattr(qdrant_manager, "search", _search)
    return searched


@pytest.fixture
def model():
    """The answer model (OpenAI) and the automation tool-router: record, never reach the network."""
    seen = {"prompts": [], "routed": [], "turns": []}

    async def _generate(
        self, prompt, max_tokens=800, model_name=None, system_message=None, image_urls=None
    ):
        seen["prompts"].append(prompt.full_prompt)  # the assembled PromptComponents
        return ANSWER, 30, False

    async def _route(self, *args, **kwargs):
        seen["routed"].append(kwargs)
        raise AssertionError("automation routing must not run for a Free tenant")

    real_handle_turn = ChatAutomationOrchestrator.handle_turn

    async def _handle_turn(self, **kwargs):
        result = await real_handle_turn(self, **kwargs)  # the real gate decides
        seen["turns"].append(result)
        return result

    with (
        patch.object(RAGService, "generate_ai_response", new=_generate),
        patch.object(RAGService, "route_action_via_tools", new=_route),
        patch.object(ChatAutomationOrchestrator, "handle_turn", new=_handle_turn),
    ):
        yield seen


def test_free_tenant_gets_a_kb_grounded_answer_with_automation_off(
    pg_client, db_session, free_tenant, vector_hit, model
):
    # An AI action left over from the trial, live in chat: the orchestrator would route to it
    # if the automation gate were open, so this proves the gate, not an empty action list.
    db_session.add(
        TenantAction(
            tenant_id=free_tenant.id,
            name="Check order",
            slug=f"check_order_{uuid4().hex[:6]}",
            description="Look up an order",
            method="GET",
            url_template="https://api.example.com/orders",
            input_schema={},
            status=TenantActionStatus.ACTIVE,
            available_in_ai_chat=True,
        )
    )
    db_session.commit()

    r = _post_message(pg_client, free_tenant, "visitor-a")

    assert r.status_code == 200, r.text
    assert r.json()["message"]["content"] == ANSWER
    # Grounded: the vector search ran for this tenant and the KB chunk reached the model prompt.
    assert [s["tenant_id"] for s in vector_hit] == [free_tenant.id]
    assert len(model["prompts"]) == 1 and KB_FACT in model["prompts"][0]
    # Automation stayed off: the turn was declined by the plan gate, no tool routing happened.
    assert model["routed"] == []
    assert [t.handled for t in model["turns"]] == [False]
    assert count_conversations_this_month(db_session, free_tenant.id) == 1


# --------------------------------------------------------------------------- (b) the cap


def test_the_51st_conversation_in_the_month_gets_the_402(
    pg_client, db_session, free_tenant, llm  # noqa: F811
):
    _seed_conversations(db_session, free_tenant.id, FREE_CAP - 1)

    fiftieth = _post_message(pg_client, free_tenant, "visitor-50")
    assert fiftieth.status_code == 200, fiftieth.text
    assert count_conversations_this_month(db_session, free_tenant.id) == FREE_CAP

    fifty_first = _post_message(pg_client, free_tenant, "visitor-51")

    assert fifty_first.status_code == 402
    detail = fifty_first.json()["detail"]
    assert detail["error"] == "conversation_limit_reached"
    assert detail["message"] == "Monthly conversation limit of 50 reached."
    assert (detail["current_count"], detail["limit"]) == (50, 50)
    assert (detail["subscription_tier"], detail["upgrade_tier"]) == ("free", "lite")
    assert count_conversations_this_month(db_session, free_tenant.id) == FREE_CAP  # none opened


def test_a_returning_visitor_at_the_cap_continues_without_a_402(
    pg_client, db_session, free_tenant, llm  # noqa: F811
):
    """The cap stops NEW conversations only: someone already talking is not cut off."""
    _seed_conversations(db_session, free_tenant.id, FREE_CAP - 1)
    first = _post_message(pg_client, free_tenant, "visitor-50")
    assert first.status_code == 200, first.text

    again = _post_message(
        pg_client, free_tenant, "visitor-50", "And on Saturday?", first.json()["session_id"]
    )

    assert again.status_code == 200, again.text
    assert again.json()["session_id"] == first.json()["session_id"]
    assert count_conversations_this_month(db_session, free_tenant.id) == FREE_CAP


# --------------------------------------------------------------------------- (c) feature gate


def test_free_tenant_turning_on_sales_close_gets_the_flat_403(pg_client, db_session, free_tenant):
    _, headers = make_user(db_session, free_tenant)

    r = pg_client.patch(
        "/api/v1/sales/config", headers=headers, json={"meeting_booking_enabled": True}
    )

    assert r.status_code == 403
    assert r.json() == {
        "code": "feature_not_in_plan",
        "feature": "sales_close",
        "min_tier": "professional",
        "message": (
            "Your plan does not include meeting booking and quotes. "
            "Upgrade to Professional to use it."
        ),
    }
    assert db_session.query(TenantSalesAgentConfig).filter_by(tenant_id=free_tenant.id).count() == 0


# --------------------------------------------------------------------------- (d) WhatsApp


def _wa_ref() -> str:
    return f"{randint(10**9, 10**10 - 1)}@lid"


async def test_whatsapp_inbound_shares_the_monthly_cap(
    pg_client,
    db_session,
    free_tenant,
    fake_sidecar,  # noqa: F811
    queue,  # noqa: F811
    llm,  # noqa: F811
    capacity_hook_calls,  # noqa: F811
):
    conn = connect(db_session, fake_sidecar, free_tenant, f"234{randint(10**9, 10**10 - 1)}")
    _seed_conversations(db_session, free_tenant.id, FREE_CAP - 1)  # 49 from the web widget

    # The 50th conversation arrives on WhatsApp: answered, and counted in the same monthly count.
    assert await handle_event(db_session, inbound(conn, ref=_wa_ref())) == "ai_reply"
    assert count_conversations_this_month(db_session, free_tenant.id) == FREE_CAP
    assert len(queue.sends) == 1

    # A new WhatsApp contact at the cap: refused, nothing opened, nothing said to the customer.
    llm.calls = 0
    assert await handle_event(db_session, inbound(conn, ref=_wa_ref())) == "plan_limit"
    assert llm.calls == 0 and len(queue.sends) == 1
    assert count_conversations_this_month(db_session, free_tenant.id) == FREE_CAP

    # And the web widget sees the same cap the WhatsApp conversation used up.
    web = _post_message(pg_client, free_tenant, "visitor-web")
    assert web.status_code == 402
    assert web.json()["detail"]["current_count"] == FREE_CAP
