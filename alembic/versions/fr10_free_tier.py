"""Free tier: insert the Free plan row and move expired trials onto it

Revision ID: fr10_free_tier
Revises: explore_b2_reactions
Create Date: 2026-12-07

Free tier (docs/superpowers/specs/2026-12-07-free-tier-design.md). A permanent, no-cost plan
below Trial. An ended trial now lands on Free instead of being locked as `trial_expired`; the
runtime does that lazily (`move_tenant_to_free` in app/services/subscription_service.py). This
migration does the same, once, for every tenant already stored as `trial_expired`.

* Plan row: inserts `subscription_plans` tier "free" with the values of spec §1 (FREE_PLAN below,
  a frozen point-in-time copy of `build_plan_rows()`; the parity test keeps them equal). An
  existing "free" row (a dev DB that re-seeded after the catalog change) is left as it is.
* Tenant backfill, only `subscription_status = 'trial_expired'`: tier "free", status "active",
  `subscription_ends_at` NULL, `trial_ends_at` kept as history. The tenant_capabilities row is
  synced to the Free values with downgrade semantics, as `apply_plan_to_capabilities(...,
  respect_overrides=False)` does: every mirrored column is written and the override flag of every
  written column is cleared, except an admin WhatsApp revocation (flag present, stored false),
  which keeps both value and flag. One `trial_to_free` subscription_history row per tenant.
  `canceled` and `past_due` are a billing lapse, not a trial end, and are not touched.
* A trial_expired tenant without a tenant_capabilities row is still moved (tier, status, history)
  and named in a WARNING; the runtime helper raises for it instead.

Idempotent: the insert skips an existing row and a second backfill finds no trial_expired tenant.
Downgrade removes the Free row only and leaves tenants alone (see `downgrade`).
"""

import json
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fr10_free_tier"
down_revision: str | Sequence[str] | None = "explore_b2_reactions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FREE_TIER = "free"
FREE_STATUS = "active"

# Frozen point-in-time values (do not import app code into a migration): the "free" row of
# app/services/plan_catalog.build_plan_rows() at this revision, every column.
FREE_PLAN = {
    "tier": "free",
    "display_name": "Free",
    "description": "Free forever: core AI support on your website and WhatsApp.",
    "monthly_price_kobo": 0,
    "annual_price_kobo": 0,
    "monthly_price_usd_cents": 0,
    "annual_price_usd_cents": 0,
    "sort_order": -1,
    "can_access_analytics": False,
    "max_knowledge_sources": 2,
    "can_use_url_sources": False,
    "max_knowledge_mb": 10,
    "max_conversations_per_month": 50,
    "max_team_members": 1,
    "max_response_tokens": 450,
    "max_automation_actions": 0,
    "max_automation_executions_per_month": 0,
    "can_use_ai_chat_automation": False,
    "can_use_lookup_chains": False,
    "can_use_sales_close": False,
    "can_use_crm_notifications": False,
    "can_use_screen_recording": False,
    "can_export_ratings": False,
    "can_use_whatsapp": True,
    "max_whatsapp_numbers": 1,
    "max_offerings": 10,
    "max_offering_images": 4,
    "max_flows": 0,
    "max_nodes_per_flow": 0,
    "can_use_webhooks": False,
    "max_webhooks_per_flow": 0,
    "max_audit_pages_per_crawl": 10,
    "max_audits_per_month": 1,
    "max_kb_writer_turns_per_month": 20,
    "features": [
        "2 knowledge sources",
        "10MB storage",
        "50 conversations/month",
        "1 team member",
        "0 flows",
        "0 automation actions",
        "0 automation executions/month",
        "WhatsApp (beta): 1 number",
        "Offerings: up to 10 items",
        "AI support widget",
        "Community support",
    ],
    "is_active": True,
}

# Plan columns that are not a tenant capability, and capabilities kept on the plan only.
_PLAN_META = frozenset(
    {
        "tier",
        "display_name",
        "description",
        "monthly_price_kobo",
        "annual_price_kobo",
        "monthly_price_usd_cents",
        "annual_price_usd_cents",
        "features",
        "is_active",
        "sort_order",
    }
)
_PLAN_ONLY = frozenset({"max_response_tokens", "max_nodes_per_flow"})

# The columns synced onto tenant_capabilities (the mirrored plan fields).
FREE_CAPABILITIES = {
    name: value
    for name, value in FREE_PLAN.items()
    if name not in _PLAN_META and name not in _PLAN_ONLY
}

# An admin revocation of these (override key present, stored false) survives a tier sync.
_REVOCATION_FIELDS = frozenset({"can_use_whatsapp"})

HISTORY_NAME = "Free tier launch"
HISTORY_REASON = "Free tier launch backfill: trial had ended; moved to the Free plan"


def _json_dict(raw) -> dict:
    """A JSON object as a dict; {} for anything else (NULL, JSON null, list, string, number)."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return dict(raw) if isinstance(raw, dict) else {}


def insert_free_plan(bind) -> bool:
    """Insert the Free plan row unless one exists. Returns whether it inserted."""
    columns = list(FREE_PLAN)
    values = ", ".join(
        "CAST(:features AS JSON)" if name == "features" else f":{name}" for name in columns
    )
    result = bind.execute(
        sa.text(
            f"INSERT INTO subscription_plans (id, {', '.join(columns)}, created_at, updated_at) "
            f"VALUES (:id, {values}, now(), now()) ON CONFLICT (tier) DO NOTHING"
        ),
        {**FREE_PLAN, "features": json.dumps(FREE_PLAN["features"]), "id": uuid.uuid4()},
    )
    return result.rowcount == 1


def remove_free_plan(bind) -> int:
    """Delete the Free plan row. Returns rows deleted."""
    result = bind.execute(
        sa.text("DELETE FROM subscription_plans WHERE tier = :tier"), {"tier": FREE_TIER}
    )
    return result.rowcount


def _sync_capabilities(bind, caps) -> None:
    """Free values onto one tenant_capabilities row, downgrade semantics (see module docstring)."""
    flags = _json_dict(caps.override_flags)
    updates: dict = {}
    cleared: list[str] = []
    for name, value in FREE_CAPABILITIES.items():
        if name in _REVOCATION_FIELDS and name in flags and getattr(caps, name) is False:
            continue
        updates[name] = value
        if name in flags:
            cleared.append(name)
    assignments = [f"{name} = :{name}" for name in updates]
    params = {**updates, "id": caps.id}
    if cleared:
        assignments.append("override_flags = CAST(:flags AS JSON)")
        params["flags"] = json.dumps({k: v for k, v in flags.items() if k not in cleared})
    bind.execute(
        sa.text(
            f"UPDATE tenant_capabilities SET {', '.join(assignments)}, updated_at = now() "
            "WHERE id = :id"
        ),
        params,
    )


def backfill_trial_expired(bind) -> tuple[int, list]:
    """Move every trial_expired tenant onto Free.

    Returns (tenants moved, ids of the moved tenants that had no tenant_capabilities row).
    """
    tenants = bind.execute(
        sa.text(
            "SELECT id, subscription_tier, subscription_status, trial_ends_at FROM tenants "
            "WHERE subscription_status = 'trial_expired' ORDER BY id FOR UPDATE"
        )
    ).fetchall()

    without_caps: list = []
    for tenant in tenants:
        caps = bind.execute(
            sa.text(
                f"SELECT id, override_flags, {', '.join(_REVOCATION_FIELDS)} "
                "FROM tenant_capabilities WHERE tenant_id = :t FOR UPDATE"
            ),
            {"t": tenant.id},
        ).first()
        if caps is None:
            without_caps.append(tenant.id)
        else:
            _sync_capabilities(bind, caps)

        bind.execute(
            sa.text(
                "UPDATE tenants SET subscription_tier = :tier, subscription_status = :status, "
                "subscription_ends_at = NULL, updated_at = now() WHERE id = :id"
            ),
            {"tier": FREE_TIER, "status": FREE_STATUS, "id": tenant.id},
        )
        trial_ends_at = tenant.trial_ends_at
        bind.execute(
            sa.text(
                "INSERT INTO subscription_history (id, tenant_id, action, previous_tier, "
                "new_tier, previous_status, new_status, changed_by_type, changed_by_name, reason, "
                "event_metadata, created_at, updated_at) VALUES (:id, :tenant_id, "
                "'trial_to_free', :previous_tier, :new_tier, :previous_status, :new_status, "
                "'system', :name, :reason, CAST(:metadata AS JSON), now(), now())"
            ),
            {
                "id": uuid.uuid4(),
                "tenant_id": tenant.id,
                "previous_tier": tenant.subscription_tier,
                "new_tier": FREE_TIER,
                "previous_status": tenant.subscription_status,
                "new_status": FREE_STATUS,
                "name": HISTORY_NAME,
                "reason": HISTORY_REASON,
                "metadata": json.dumps(
                    {
                        "trial_ends_at": trial_ends_at.isoformat() if trial_ends_at else None,
                        "migration": revision,
                    }
                ),
            },
        )

    if tenants:
        print(f"fr10_free_tier: moved {len(tenants)} trial_expired tenant(s) to the Free plan")
    if without_caps:
        print(
            f"WARNING: {len(without_caps)} of them had no tenant_capabilities row (tier and "
            f"status moved, no capabilities synced): {', '.join(str(i) for i in without_caps)}"
        )
    return len(tenants), without_caps


def upgrade() -> None:
    bind = op.get_bind()
    # Both tables are read on the chat path: fail fast on the lock, don't queue behind it.
    op.execute("SET LOCAL lock_timeout = '5s'")

    if not insert_free_plan(bind):
        print("fr10_free_tier: a 'free' plan row already exists; left unchanged")
    backfill_trial_expired(bind)


def downgrade() -> None:
    """Remove the Free plan row. Tenants are NOT changed (a deliberate choice, per the spec).

    Tenants moved to Free (by this migration's backfill or by the runtime since) stay on tier
    "free" with status "active", and their tenant_capabilities keep the Free values. With the
    row gone, nothing can resolve their plan: before running this downgrade in a real
    environment the operator must move them to another tier (or accept the breakage). The old
    `trial_expired` state is not restored; the subscription_history rows stay as the record.
    """
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    on_free = bind.execute(
        sa.text("SELECT count(*) FROM tenants WHERE subscription_tier = :tier"),
        {"tier": FREE_TIER},
    ).scalar()
    if on_free:
        print(
            f"WARNING: {on_free} tenant(s) are on tier 'free'; they are left as they are and "
            "have no plan row after this downgrade"
        )
    remove_free_plan(bind)
