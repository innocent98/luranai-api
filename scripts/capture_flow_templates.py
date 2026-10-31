"""Capture REAL responses for docs/fe-integration-guide-flow-templates.md.

Writes docs/fe-integration-captures/flow-templates/NN-name.json. Every body in the guide is pasted
from these files; re-run to re-derive any claim.

How it runs: the real FastAPI app (real routers, real services, real SQLAlchemy models) is driven
in-process through Starlette's TestClient against a throwaway in-memory SQLite database that this
script creates and discards. No uvicorn, no Postgres, no network. The tenant-admin auth dependency
is overridden with a throwaway tenant (the auth line in each capture names the role); that is the
one thing not exercised live. Nothing outside this process is touched.

    # with the CI test env block exported (see below):
    python scripts/capture_flow_templates.py
"""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Non-secret defaults for settings the app requires at import. The four secret-shaped settings are
# NOT defaulted here: take them from the throwaway test block in .github/workflows/ci.yml
# (SECRET_KEY, OPENAI_API_KEY, PAYSTACK_SECRET_KEY, FIRST_SUPERUSER_PASSWORD). Nothing is sent anywhere.
for key, value in {
    "ENVIRONMENT": "test",
    "DATABASE_URL": "sqlite:///:memory:",
    "REDIS_URL": "redis://localhost:6379/0",
    "SERVER_HOST": "http://localhost:8000",
    "FRONTEND_URL": "http://localhost:3000",
    "FRONTEND_DOC_URL": "http://localhost:3002",
    "QDRANT_URL": "http://localhost:6333",
    "QDRANT_COLLECTION_NAME": "test_collection",
    "FIRST_SUPERUSER_EMAIL": "ci_admin@test.com",
}.items():
    os.environ.setdefault(key, value)

_missing = [
    k
    for k in ("SECRET_KEY", "OPENAI_API_KEY", "PAYSTACK_SECRET_KEY", "FIRST_SUPERUSER_PASSWORD")
    if not os.environ.get(k)
]
if _missing:
    sys.exit(f"Set {', '.join(_missing)} (use the throwaway test values from ci.yml) and re-run.")

from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("ENCRYPTION_KEY", Fernet.generate_key().decode())
os.environ.setdefault("ENCRYPTION_MIGRATION_MODE", "true")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from loguru import logger  # noqa: E402

from app.api.deps import get_current_tenant_admin, verify_subscription_active  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.models.flow import FlowStatus  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from tests.api.v1.test_flow_action_call_regressions import (  # noqa: E402
    _add_action,
    _create_manual_flow,
    _create_tenant_base,
    _ensure_subscription_plan,
)
from tests.api.v1.test_flow_template_preview_and_validation import (  # noqa: E402
    _action_call_nodes,
    _make_execution,
    _make_template,
    _msg_end_nodes,
)

logger.remove()  # keep the console to the capture progress lines
OUT = ROOT / "docs" / "fe-integration-captures" / "flow-templates"
OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob("*.json"):
    old.unlink()

# StaticPool: one shared connection, so the in-memory database survives rollbacks.
engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(bind=engine)
db = sessionmaker(bind=engine, autocommit=False, autoflush=False)()


def _get_db():
    yield db


app.dependency_overrides[get_db] = _get_db
client = TestClient(app)
BASE = "/api/v1/flows"
_n = {"i": 0}


def login_as(tenant_id):
    app.dependency_overrides[get_current_tenant_admin] = lambda: SimpleNamespace(
        id=uuid4(), tenant_id=tenant_id, email="admin@example.test"
    )
    app.dependency_overrides[verify_subscription_active] = lambda: None


def logout():
    app.dependency_overrides.pop(get_current_tenant_admin, None)
    app.dependency_overrides.pop(verify_subscription_active, None)


def record(name, method, path, *, body=None, note="", auth="tenant admin (dependency override)"):
    _n["i"] += 1
    response = client.request(method, path, json=body)
    try:
        payload = response.json() if response.content else None
    except ValueError:
        payload = response.text
    entry = {
        "scenario": name,
        "note": note,
        "request": {"method": method, "path": path, "auth": auth, "body": body},
        "response": {"status": response.status_code, "body": payload},
    }
    (OUT / f"{_n['i']:02d}-{name}.json").write_text(
        json.dumps(entry, indent=2, ensure_ascii=False) + "\n"
    )
    print(f"{_n['i']:02d} {name}: {response.status_code}")
    return response


def new_flow(tenant_id, nodes, *, active=False):
    flow = _create_manual_flow(db, tenant_id=tenant_id, name=f"Flow {uuid4().hex[:6]}", nodes=nodes)
    flow.status = FlowStatus.ACTIVE if active else FlowStatus.DRAFT
    flow.is_active = active
    db.commit()
    return flow


tenant = _create_tenant_base(db, name_prefix="cap_flows")
other = _create_tenant_base(db, name_prefix="cap_other")
template = _make_template(db)
login_as(tenant.id)

# --- template detail and list (same template) -------------------------------------------------
record(
    "template-detail",
    "GET",
    f"{BASE}/templates/{template.id}",
    note="Template whose stored edges use legacy from/to; both `nodes` and `template_nodes` are normalised.",
)
record(
    "template-list",
    "GET",
    f"{BASE}/templates",
    note="Same template as a list row, for comparing `preview`.",
)
record("template-detail-unknown", "GET", f"{BASE}/templates/{uuid4()}")

# --- update ------------------------------------------------------------------------------------
flow = new_flow(tenant.id, _msg_end_nodes())
record(
    "update-unknown-action",
    "PUT",
    f"{BASE}/{flow.id}",
    body={"nodes": _action_call_nodes(str(uuid4()))},
    note="action_id that does not exist for this tenant.",
)
record(
    "update-malformed-action-id",
    "PUT",
    f"{BASE}/{flow.id}",
    body={"nodes": _action_call_nodes("not-a-uuid")},
)
foreign = _add_action(db, tenant_id=other.id, name="Foreign action", slug="foreign")
record(
    "update-other-tenants-action",
    "PUT",
    f"{BASE}/{flow.id}",
    body={"nodes": _action_call_nodes(str(foreign.id))},
    note="action_id that belongs to a different tenant is reported exactly like an unknown one.",
)
mine = _add_action(db, tenant_id=tenant.id, name="My action", slug="my-action")
record(
    "update-valid-action",
    "PUT",
    f"{BASE}/{flow.id}",
    body={"nodes": _action_call_nodes(str(mine.id))},
)
record(
    "update-structure-error",
    "PUT",
    f"{BASE}/{flow.id}",
    body={"nodes": {"start_node_id": "nope", "nodes": _msg_end_nodes()["nodes"], "edges": []}},
    note="Unchanged behaviour: structural errors on update stay 400 with the 'Failed to update flow:' prefix.",
)
_ensure_subscription_plan(
    db, tier="lite", max_flows=5, can_use_webhooks=False, max_webhooks_per_flow=0
)
tenant.subscription_tier = "lite"
db.commit()
record(
    "update-webhook-not-on-plan",
    "PUT",
    f"{BASE}/{flow.id}",
    body={
        "nodes": {
            "start_node_id": "wh",
            "nodes": [
                {
                    "id": "wh",
                    "type": "webhook",
                    "config": {
                        "url": "https://example.test/hook",
                        "method": "POST",
                        "next_node_id": "end",
                    },
                },
                {"id": "end", "type": "end", "config": {"message": "Done"}},
            ],
            "edges": [],
        }
    },
    note="Unchanged behaviour: plan-limit errors on update stay 400 (NOT 402), because the dashboard's global 402 handler would navigate away from the flow builder.",
)

# --- activate ----------------------------------------------------------------------------------
ok_action = _add_action(db, tenant_id=tenant.id, name="Activation action", slug="act-ok")
ok_flow = new_flow(tenant.id, _action_call_nodes(str(ok_action.id)))
record("activate-valid", "POST", f"{BASE}/{ok_flow.id}/activate")

gone_action = _add_action(db, tenant_id=tenant.id, name="Deleted later", slug="act-gone")
gone_flow = new_flow(tenant.id, _action_call_nodes(str(gone_action.id)))
db.delete(gone_action)
db.commit()
record(
    "activate-dangling-action",
    "POST",
    f"{BASE}/{gone_flow.id}/activate",
    note="The flow's action was deleted after the flow was built.",
)
record(
    "activate-action-call-without-action-id",
    "POST",
    f"{BASE}/{new_flow(tenant.id, _action_call_nodes(None)).id}/activate",
)
loose = {
    "start_node_id": "hello",
    "nodes": [
        {"id": "hello", "type": "message", "config": {"message": "Hi"}},
        {"id": "end", "type": "end", "config": {"message": "Bye"}},
    ],
    "edges": [{"from": "hello", "to": "end"}],
}
record(
    "activate-legacy-loose-structure",
    "POST",
    f"{BASE}/{new_flow(tenant.id, loose).id}/activate",
    note="No next_node_id and legacy from/to edges: still activates (structure is not validated on activate).",
)

# --- execution ---------------------------------------------------------------------------------
exec_flow = new_flow(tenant.id, _msg_end_nodes(), active=True)
execution = _make_execution(db, exec_flow)
record("execution-detail", "GET", f"{BASE}/{exec_flow.id}/executions/{execution.id}")
record(
    "execution-not-in-this-flow",
    "GET",
    f"{BASE}/{new_flow(tenant.id, _msg_end_nodes(), active=True).id}/executions/{execution.id}",
)
record("execution-flow-unknown", "GET", f"{BASE}/{uuid4()}/executions/{execution.id}")
login_as(other.id)
record(
    "execution-other-tenant",
    "GET",
    f"{BASE}/{exec_flow.id}/executions/{execution.id}",
    auth="tenant admin of a DIFFERENT tenant (dependency override)",
)
logout()
record(
    "execution-no-auth",
    "GET",
    f"{BASE}/{exec_flow.id}/executions/{execution.id}",
    auth="none",
)
login_as(tenant.id)
record(
    "update-activate-via-put-dangling-action",
    "PUT",
    f"{BASE}/{gone_flow.id}",
    body={"status": "active", "is_active": True},
    note="Activating through PUT without `nodes` is guarded exactly like POST /activate (same flow as capture 11).",
)
print("done ->", OUT)
