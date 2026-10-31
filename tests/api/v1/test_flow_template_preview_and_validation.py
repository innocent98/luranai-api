"""Flow template detail preview, action-call validation on update/activate, and
the single-execution endpoint the dashboard's execution page calls.

Auth is overridden the same way as the other endpoint tests; the DB is the real
(rolled-back) test database, never mocked.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, verify_subscription_active
from app.db.models.conversation import ConversationSession, SessionStatus
from app.db.models.flow import (
    Flow,
    FlowExecution,
    FlowExecutionStatus,
    FlowStatus,
    FlowTemplate,
)
from app.db.models.tenant import TenantCapabilities
from app.main import app
from tests.api.v1.test_flow_action_call_regressions import (
    _add_action,
    _create_manual_flow,
    _create_tenant_base,
    _ensure_subscription_plan,
)

BASE = "/api/v1/flows"


@pytest.fixture
def as_tenant_admin() -> Iterator:
    """Return a setter that authenticates requests as an admin of a given tenant."""

    def _set(tenant_id: UUID) -> None:
        app.dependency_overrides[get_current_tenant_admin] = lambda: SimpleNamespace(
            id=uuid4(), tenant_id=tenant_id, email="admin@example.test"
        )
        app.dependency_overrides[verify_subscription_active] = lambda: None

    yield _set
    app.dependency_overrides.pop(get_current_tenant_admin, None)
    app.dependency_overrides.pop(verify_subscription_active, None)


def _msg_end_nodes(*, next_id: str = "end") -> dict:
    return {
        "start_node_id": "hello",
        "nodes": [
            {
                "id": "hello",
                "type": "message",
                "config": {"message": "Hi", "next_node_id": next_id},
            },
            {"id": "end", "type": "end", "config": {"message": "Bye"}},
        ],
        "edges": [],
    }


def _action_call_nodes(action_id: str | None) -> dict:
    config: dict = {"next_node_id": "end"}
    if action_id is not None:
        config["action_id"] = action_id
    return {
        "start_node_id": "act",
        "nodes": [
            {"id": "act", "type": "action_call", "config": config},
            {"id": "end", "type": "end", "config": {"message": "Done"}},
        ],
        "edges": [],
    }


def _make_flow(db: Session, tenant_id: UUID, nodes: dict, *, active: bool) -> Flow:
    flow = _create_manual_flow(db, tenant_id=tenant_id, name=f"f-{uuid4().hex[:6]}", nodes=nodes)
    flow.status = FlowStatus.ACTIVE if active else FlowStatus.DRAFT
    flow.is_active = active
    db.commit()
    return flow


# ---------------------------------------------------------------------------
# (a) template detail: template_nodes + preview
# ---------------------------------------------------------------------------


def _make_template(db: Session) -> FlowTemplate:
    template = FlowTemplate(
        id=uuid4(),
        name=f"tpl-{uuid4().hex[:8]}",
        description="Greets then ends",
        category="support",
        template_nodes={
            "start_node_id": "hello",
            "nodes": [
                {
                    "id": "hello",
                    "type": "message",
                    "config": {"message": "Hi", "next_node_id": "q"},
                },
                {
                    "id": "q",
                    "type": "text_input",
                    "config": {"prompt": "Name?", "save_to": "name", "next_node_id": "end"},
                },
                {"id": "end", "type": "end", "config": {"message": "Bye"}},
            ],
            "edges": [{"from": "hello", "to": "q"}, {"source": "q", "target": "end"}],
        },
        trigger_config={"trigger_type": "manual"},
        min_tier="trial",
        is_active=True,
    )
    db.add(template)
    db.commit()
    return template


def test_template_detail_returns_template_nodes_and_preview(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="tpl_detail")
    template = _make_template(db)
    as_tenant_admin(tenant.id)

    response = client.get(f"{BASE}/templates/{template.id}")

    assert response.status_code == 200, response.text
    body = response.json()
    # `nodes` is unchanged (backwards compatible) and `template_nodes` mirrors it
    assert set(body["nodes"]) == {"start_node_id", "nodes", "edges"}
    assert body["nodes"]["start_node_id"] == "hello"
    assert body["template_nodes"] == body["nodes"]
    # legacy from/to edges are normalised to source/target in both
    assert body["template_nodes"]["edges"] == [
        {"source": "hello", "target": "q"},
        {"source": "q", "target": "end"},
    ]
    assert body["preview"]["node_count"] == 3
    assert body["preview"]["node_types"] == ["end", "message", "text_input"]
    assert body["preview"]["trigger_type"] == body["trigger_config"].get("trigger_type", "manual")


def test_template_detail_preview_matches_template_list(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="tpl_list")
    template = _make_template(db)
    as_tenant_admin(tenant.id)

    listing = client.get(f"{BASE}/templates").json()["templates"]
    listed = next(t for t in listing if t["id"] == str(template.id))
    detail = client.get(f"{BASE}/templates/{template.id}").json()

    assert detail["preview"]["trigger_type"] == listed["preview"]["trigger_type"]
    assert detail["preview"]["node_count"] == listed["preview"]["node_count"]
    assert sorted(detail["preview"]["node_types"]) == sorted(listed["preview"]["node_types"])


def test_template_detail_unknown_template_is_404(client: TestClient, db: Session, as_tenant_admin):
    tenant = _create_tenant_base(db, name_prefix="tpl_404")
    as_tenant_admin(tenant.id)
    assert client.get(f"{BASE}/templates/{uuid4()}").status_code == 404


# ---------------------------------------------------------------------------
# (b) action-call validation on update / activate
# ---------------------------------------------------------------------------


def test_update_rejects_action_call_with_unknown_action(
    client: TestClient, db: Session, as_tenant_admin, mocker
):
    tenant = _create_tenant_base(db, name_prefix="upd_bad_action")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=False)
    as_tenant_admin(tenant.id)
    missing = str(uuid4())
    commit = mocker.spy(db, "commit")

    response = client.put(f"{BASE}/{flow.id}", json={"nodes": _action_call_nodes(missing)})

    assert response.status_code == 400, response.text
    assert missing in response.json()["detail"]
    commit.assert_not_called()  # rejected before anything was written


def test_update_rejects_action_call_with_malformed_action_id(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="upd_bad_uuid")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=False)
    as_tenant_admin(tenant.id)

    response = client.put(f"{BASE}/{flow.id}", json={"nodes": _action_call_nodes("not-a-uuid")})

    assert response.status_code == 400, response.text
    assert (
        response.json()["detail"]
        == "ACTION_CALL node 'act' references unknown action_id: not-a-uuid"
    )


def test_update_rejects_action_call_using_another_tenants_action(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="upd_x_tenant")
    other = _create_tenant_base(db, name_prefix="upd_x_other")
    foreign = _add_action(db, tenant_id=other.id, name="Foreign", slug="foreign")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=False)
    as_tenant_admin(tenant.id)

    response = client.put(f"{BASE}/{flow.id}", json={"nodes": _action_call_nodes(str(foreign.id))})

    assert response.status_code == 400, response.text


def test_update_accepts_action_call_with_own_action(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="upd_ok_action")
    action = _add_action(db, tenant_id=tenant.id, name="Mine", slug="mine")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=False)
    as_tenant_admin(tenant.id)

    response = client.put(f"{BASE}/{flow.id}", json={"nodes": _action_call_nodes(str(action.id))})

    assert response.status_code == 200, response.text
    assert response.json()["nodes"]["start_node_id"] == "act"


def test_update_structure_error_keeps_existing_400_and_body(
    client: TestClient, db: Session, as_tenant_admin
):
    # Existing behaviour must not change: only action-reference errors get the clean message.
    tenant = _create_tenant_base(db, name_prefix="upd_struct")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=False)
    as_tenant_admin(tenant.id)
    bad = {"start_node_id": "nope", "nodes": _msg_end_nodes()["nodes"], "edges": []}

    response = client.put(f"{BASE}/{flow.id}", json={"nodes": bad})

    assert response.status_code == 400, response.text
    assert (
        response.json()["detail"] == "Failed to update flow: Start node 'nope' not found in nodes"
    )


def _webhook_nodes(count: int) -> dict:
    nodes = [
        {
            "id": f"wh{i}",
            "type": "webhook",
            "config": {
                "url": f"https://example.test/h{i}",
                "method": "POST",
                "next_node_id": f"wh{i + 1}" if i < count - 1 else "end",
            },
        }
        for i in range(count)
    ]
    nodes.append({"id": "end", "type": "end", "config": {"message": "Done"}})
    return {"start_node_id": "wh0", "nodes": nodes, "edges": []}


def test_update_plan_limit_errors_keep_existing_400_and_body(
    client: TestClient, db: Session, as_tenant_admin
):
    # The dashboard's global 402 handler navigates away from the builder, and the builder
    # autosaves with PUT {nodes}; plan-limit errors on update must stay 400 with the old body.
    _ensure_subscription_plan(
        db, tier="lite", max_flows=5, can_use_webhooks=False, max_webhooks_per_flow=0
    )
    tenant = _create_tenant_base(db, name_prefix="upd_plan")
    tenant.subscription_tier = "lite"
    db.commit()
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=False)
    as_tenant_admin(tenant.id)

    response = client.put(f"{BASE}/{flow.id}", json={"nodes": _webhook_nodes(1)})

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == (
        "Failed to update flow: Webhook nodes are not available on your current plan. "
        "Please upgrade to use webhook integrations."
    )


def test_update_webhook_count_limit_keeps_existing_400_and_body(
    client: TestClient, db: Session, as_tenant_admin
):
    _ensure_subscription_plan(
        db, tier="professional", max_flows=10, can_use_webhooks=True, max_webhooks_per_flow=1
    )
    tenant = _create_tenant_base(db, name_prefix="upd_plan_count")
    tenant.subscription_tier = "professional"
    capabilities = (
        db.query(TenantCapabilities).filter(TenantCapabilities.tenant_id == tenant.id).one()
    )
    capabilities.can_use_webhooks = True
    capabilities.max_webhooks_per_flow = 1
    db.commit()
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=False)
    as_tenant_admin(tenant.id)

    response = client.put(f"{BASE}/{flow.id}", json={"nodes": _webhook_nodes(2)})

    assert response.status_code == 400, response.text
    assert response.json()["detail"].startswith("Failed to update flow: Webhook node limit reached")


def test_update_action_reference_error_is_clean_400(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="upd_action_clean")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=False)
    as_tenant_admin(tenant.id)
    missing = str(uuid4())

    response = client.put(f"{BASE}/{flow.id}", json={"nodes": _action_call_nodes(missing)})

    assert response.status_code == 400
    assert response.json()["detail"] == (
        f"ACTION_CALL node 'act' references unknown action_id: {missing}"
    )


def test_update_activating_without_nodes_checks_the_stored_action(
    client: TestClient, db: Session, as_tenant_admin, mocker
):
    # PUT {"status": "active", "is_active": true} must not bypass the /activate guard.
    tenant = _create_tenant_base(db, name_prefix="upd_act_bypass")
    action = _add_action(db, tenant_id=tenant.id, name="Gone", slug="gone-upd")
    flow = _make_flow(db, tenant.id, _action_call_nodes(str(action.id)), active=False)
    db.delete(action)
    db.commit()
    as_tenant_admin(tenant.id)
    commit = mocker.spy(db, "commit")

    response = client.put(f"{BASE}/{flow.id}", json={"status": "active", "is_active": True})

    assert response.status_code == 400, response.text
    assert "unknown action_id" in response.json()["detail"]
    commit.assert_not_called()


def test_update_activating_without_nodes_succeeds_when_action_is_valid(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="upd_act_ok")
    action = _add_action(db, tenant_id=tenant.id, name="Mine", slug="mine-upd")
    flow = _make_flow(db, tenant.id, _action_call_nodes(str(action.id)), active=False)
    as_tenant_admin(tenant.id)

    response = client.put(f"{BASE}/{flow.id}", json={"status": "active", "is_active": True})

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "active"


def test_update_without_activation_does_not_check_stored_actions(
    client: TestClient, db: Session, as_tenant_admin
):
    # Renaming a flow whose action is gone must keep working (only activation is guarded).
    tenant = _create_tenant_base(db, name_prefix="upd_rename")
    flow = _make_flow(db, tenant.id, _action_call_nodes(str(uuid4())), active=False)
    as_tenant_admin(tenant.id)

    response = client.put(f"{BASE}/{flow.id}", json={"name": "Renamed"})

    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Renamed"


def test_activate_valid_flow_with_valid_action_succeeds(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="act_ok")
    action = _add_action(db, tenant_id=tenant.id, name="Mine", slug="mine-act")
    flow = _make_flow(db, tenant.id, _action_call_nodes(str(action.id)), active=False)
    as_tenant_admin(tenant.id)

    response = client.post(f"{BASE}/{flow.id}/activate")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "active"
    assert response.json()["is_active"] is True


def test_activate_refuses_flow_whose_action_no_longer_exists(
    client: TestClient, db: Session, as_tenant_admin, mocker
):
    tenant = _create_tenant_base(db, name_prefix="act_dangling")
    action = _add_action(db, tenant_id=tenant.id, name="Gone", slug="gone")
    flow = _make_flow(db, tenant.id, _action_call_nodes(str(action.id)), active=False)
    db.delete(action)
    db.commit()
    as_tenant_admin(tenant.id)
    commit = mocker.spy(db, "commit")

    response = client.post(f"{BASE}/{flow.id}/activate")

    assert response.status_code == 400, response.text
    assert "unknown action_id" in response.json()["detail"]
    commit.assert_not_called()  # the flow was not flipped to active


def test_activate_refuses_action_call_without_action_id(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="act_noid")
    flow = _make_flow(db, tenant.id, _action_call_nodes(None), active=False)
    as_tenant_admin(tenant.id)

    response = client.post(f"{BASE}/{flow.id}/activate")

    assert response.status_code == 400, response.text
    assert "must include 'action_id'" in response.json()["detail"]


def test_activate_legacy_flow_with_loose_structure_still_succeeds(
    client: TestClient, db: Session, as_tenant_admin
):
    # Regression guard for the decision NOT to run full structural validation on
    # activate: flows made from templates are never validated at creation, and a
    # linear node with no next_node_id (or legacy from/to edges) activates today.
    tenant = _create_tenant_base(db, name_prefix="act_legacy")
    loose = {
        "start_node_id": "hello",
        "nodes": [
            {"id": "hello", "type": "message", "config": {"message": "Hi"}},  # no next_node_id
            {"id": "end", "type": "end", "config": {"message": "Bye"}},
        ],
        "edges": [{"from": "hello", "to": "end"}],
    }
    flow = _make_flow(db, tenant.id, loose, active=False)
    flow_id = flow.id
    as_tenant_admin(tenant.id)

    response = client.post(f"{BASE}/{flow.id}/activate")

    assert response.status_code == 200, response.text
    db.expire_all()
    assert db.get(Flow, flow_id).nodes == loose  # activation does not rewrite nodes


def test_activate_already_active_legacy_flow_is_idempotent(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="act_again")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=True)
    as_tenant_admin(tenant.id)

    response = client.post(f"{BASE}/{flow.id}/activate")

    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is True


def test_activate_flow_without_nodes_still_succeeds(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="act_empty")
    flow = _make_flow(db, tenant.id, {}, active=False)
    as_tenant_admin(tenant.id)

    assert client.post(f"{BASE}/{flow.id}/activate").status_code == 200


def test_activate_tolerates_malformed_stored_node_entries(
    client: TestClient, db: Session, as_tenant_admin
):
    # Stored data we did not write: a non-dict element must never turn a 200 into a 400.
    tenant = _create_tenant_base(db, name_prefix="act_malformed")
    odd = {
        "start_node_id": "hello",
        "nodes": [
            "not-a-node",
            {"id": "hello", "type": "message", "config": None},
            {"id": "end", "type": "end", "config": {"message": "Bye"}},
        ],
        "edges": [],
    }
    flow = _make_flow(db, tenant.id, odd, active=False)
    as_tenant_admin(tenant.id)

    response = client.post(f"{BASE}/{flow.id}/activate")

    assert response.status_code == 200, response.text


def test_activate_still_refuses_action_call_with_non_dict_config(
    client: TestClient, db: Session, as_tenant_admin
):
    tenant = _create_tenant_base(db, name_prefix="act_badcfg")
    nodes = {
        "start_node_id": "act",
        "nodes": [{"id": "act", "type": "action_call", "config": None}],
        "edges": [],
    }
    flow = _make_flow(db, tenant.id, nodes, active=False)
    as_tenant_admin(tenant.id)

    response = client.post(f"{BASE}/{flow.id}/activate")

    assert response.status_code == 400, response.text
    assert "must include 'action_id'" in response.json()["detail"]


# ---------------------------------------------------------------------------
# (c) single execution
# ---------------------------------------------------------------------------


def _make_execution(db: Session, flow: Flow) -> FlowExecution:
    session = ConversationSession(
        id=uuid4(),
        tenant_id=flow.tenant_id,
        user_identifier=f"exec-{uuid4().hex[:6]}",
        status=SessionStatus.ACTIVE,
        meta={},
    )
    db.add(session)
    db.commit()
    execution = FlowExecution(
        id=uuid4(),
        flow_id=flow.id,
        session_id=session.id,
        current_node_id="hello",
        collected_data={"name": "Ada"},
        status=FlowExecutionStatus.RUNNING,
    )
    db.add(execution)
    db.commit()
    db.refresh(execution)
    return execution


def test_get_execution_returns_it(client: TestClient, db: Session, as_tenant_admin):
    tenant = _create_tenant_base(db, name_prefix="exec_ok")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=True)
    execution = _make_execution(db, flow)
    as_tenant_admin(tenant.id)

    response = client.get(f"{BASE}/{flow.id}/executions/{execution.id}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == str(execution.id)
    assert body["flow_id"] == str(flow.id)
    assert body["collected_data"] == {"name": "Ada"}
    assert body["status"] == "running"


def test_get_execution_of_other_flow_is_404(client: TestClient, db: Session, as_tenant_admin):
    tenant = _create_tenant_base(db, name_prefix="exec_wrongflow")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=True)
    other_flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=True)
    execution = _make_execution(db, other_flow)
    as_tenant_admin(tenant.id)

    response = client.get(f"{BASE}/{flow.id}/executions/{execution.id}")

    assert response.status_code == 404
    assert response.json()["detail"] == "Execution not found"


def test_get_execution_unknown_ids_are_404(client: TestClient, db: Session, as_tenant_admin):
    tenant = _create_tenant_base(db, name_prefix="exec_404")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=True)
    as_tenant_admin(tenant.id)

    assert client.get(f"{BASE}/{flow.id}/executions/{uuid4()}").status_code == 404
    unknown_flow = client.get(f"{BASE}/{uuid4()}/executions/{uuid4()}")
    assert unknown_flow.status_code == 404
    assert unknown_flow.json()["detail"] == "Flow not found"


def test_get_execution_of_another_tenants_flow_is_403(
    client: TestClient, db: Session, as_tenant_admin
):
    owner = _create_tenant_base(db, name_prefix="exec_owner")
    intruder = _create_tenant_base(db, name_prefix="exec_intruder")
    flow = _make_flow(db, owner.id, _msg_end_nodes(), active=True)
    execution = _make_execution(db, flow)
    as_tenant_admin(intruder.id)

    response = client.get(f"{BASE}/{flow.id}/executions/{execution.id}")

    assert response.status_code == 403


def test_get_execution_requires_authentication(client: TestClient, db: Session):
    tenant = _create_tenant_base(db, name_prefix="exec_noauth")
    flow = _make_flow(db, tenant.id, _msg_end_nodes(), active=True)
    execution = _make_execution(db, flow)

    response = client.get(f"{BASE}/{flow.id}/executions/{execution.id}")

    assert response.status_code in (401, 403)
