"""fr10_free_tier: Free plan row, trial_expired -> Free backfill, idempotent, real up/down/up."""

import importlib.util
import json
import os
import uuid
from datetime import UTC, datetime, timedelta

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.db.models.subscription import SubscriptionHistory
from app.db.models.subscription_plan import SubscriptionPlan
from app.db.models.tenant import Tenant
from app.services.entitlements import plan_capability_fields
from app.services.plan_catalog import build_plan_rows
from tests.entitlements.helpers import caps_of, make_tenant
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MIGRATION = os.path.join(_ROOT, "alembic", "versions", "fr10_free_tier.py")
REV = "fr10_free_tier"
PRIOR = "explore_b2_reactions"
# Capability columns added by later migrations (sb20, sb27: the Site Builder). fr10 froze the Free row
# before they existed, so everything below compares only what fr10 itself owns.
LATER_FIELDS = frozenset(
    {
        "max_sites",
        "max_site_generations_per_month",
        "max_site_edits_per_month",
        "can_publish_site",
        "can_use_custom_domain",
        "can_export_site",
        "max_site_credits_per_month",
        "max_site_ai_images_per_month",
    }
)
FREE_CATALOG = {
    k: v
    for k, v in next(r for r in build_plan_rows() if r["tier"] == "free").items()
    if k not in LATER_FIELDS
}


def _load():
    spec = importlib.util.spec_from_file_location("fr10_free_tier", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _expired_tenant(db, *, with_caps=True, override_flags=None, **caps_values):
    """A tenant as the pre-Free code left it: tier trial, status trial_expired."""
    tenant = make_tenant(db, "trial", with_caps=with_caps)
    if with_caps:
        caps = caps_of(db, tenant)  # expires the session: set the tenant fields after this
        for name, value in caps_values.items():
            setattr(caps, name, value)
        caps.override_flags = override_flags
    tenant.subscription_status = "trial_expired"
    tenant.trial_ends_at = datetime.now(UTC) - timedelta(days=3)
    tenant.subscription_ends_at = datetime.now(UTC) - timedelta(days=3)
    db.commit()
    return tenant


def _tenant_with_status(db, status, tier="lite"):
    tenant = make_tenant(db, tier)
    tenant.subscription_status = status
    db.commit()
    return tenant


def _history(db, tenant):
    db.expire_all()
    return db.query(SubscriptionHistory).filter_by(tenant_id=tenant.id).all()


def _drop_free_row(db):
    db.execute(text("DELETE FROM subscription_plans WHERE tier = 'free'"))
    db.expire_all()


# --- revision graph -------------------------------------------------------------------------


def test_single_head_and_fr10_sits_on_explore_b2():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1  # later migrations sit on top of fr10
    assert scripts.get_revision(REV).down_revision == PRIOR


def test_the_migration_never_imports_app_code():
    with open(_MIGRATION, encoding="utf-8") as f:
        imports = [line for line in f if line.startswith(("import ", "from "))]
    assert imports and not [line for line in imports if line.split()[1].startswith("app")]


def test_the_synced_tenant_columns_are_the_mirrored_plan_fields():
    mod = _load()
    assert set(mod.FREE_CAPABILITIES) == set(plan_capability_fields()) - LATER_FIELDS
    for name, value in mod.FREE_CAPABILITIES.items():
        assert FREE_CATALOG[name] == value, name


# --- plan row -------------------------------------------------------------------------------


def test_insert_free_plan_writes_the_frozen_row_and_is_idempotent(db_session):
    mod = _load()
    _drop_free_row(db_session)
    conn = db_session.connection()
    assert mod.insert_free_plan(conn) is True
    assert mod.insert_free_plan(conn) is False
    db_session.expire_all()
    rows = db_session.query(SubscriptionPlan).filter_by(tier="free").all()
    assert len(rows) == 1
    plan = rows[0]
    for key, value in FREE_CATALOG.items():
        assert getattr(plan, key) == value, key
    assert plan.max_conversations_per_month == 50
    assert plan.sort_order == -1 and plan.max_team_members == 1
    assert plan.monthly_price_kobo == plan.annual_price_kobo == 0


def test_an_existing_free_row_is_left_as_it_is(db_session):
    mod = _load()
    db_session.query(SubscriptionPlan).filter_by(tier="free").update({"max_offerings": 77})
    db_session.commit()
    assert mod.insert_free_plan(db_session.connection()) is False
    db_session.expire_all()
    assert db_session.query(SubscriptionPlan).filter_by(tier="free").one().max_offerings == 77


def test_remove_free_plan_deletes_only_the_free_row(db_session):
    mod = _load()
    before = {p.tier for p in db_session.query(SubscriptionPlan).all()}
    assert mod.remove_free_plan(db_session.connection()) == 1
    db_session.expire_all()
    assert {p.tier for p in db_session.query(SubscriptionPlan).all()} == before - {"free"}
    assert mod.remove_free_plan(db_session.connection()) == 0


# --- tenant backfill ------------------------------------------------------------------------


def test_a_trial_expired_tenant_moves_to_free_with_synced_caps_and_a_history_row(db_session):
    mod = _load()
    tenant = _expired_tenant(
        db_session,
        override_flags={"max_conversations_per_month": True, "can_use_voice": True},
        max_conversations_per_month=999,
        can_use_sales_close=True,
        can_use_voice=True,
    )
    trial_ends_at = tenant.trial_ends_at
    moved, without_caps = mod.backfill_trial_expired(db_session.connection())
    assert moved >= 1 and without_caps == []

    db_session.expire_all()
    tenant = db_session.get(Tenant, tenant.id)
    assert tenant.subscription_tier == "free"
    assert tenant.subscription_status == "active"
    assert tenant.subscription_ends_at is None
    assert tenant.trial_ends_at == trial_ends_at  # kept as history

    caps = caps_of(db_session, tenant)
    for name in set(plan_capability_fields()) - LATER_FIELDS:
        assert getattr(caps, name) == FREE_CATALOG[name], name
    # The overwritten field's flag is cleared; a flag on a field the plan does not carry stays.
    assert caps.override_flags == {"can_use_voice": True}
    assert caps.can_use_voice is True

    (entry,) = _history(db_session, tenant)
    assert entry.action == "trial_to_free"
    assert (entry.previous_tier, entry.new_tier) == ("trial", "free")
    assert (entry.previous_status, entry.new_status) == ("trial_expired", "active")
    assert entry.changed_by_type == "system"
    assert entry.reason and "backfill" in entry.reason.lower()
    assert entry.event_metadata["trial_ends_at"] == trial_ends_at.isoformat()


def test_an_admin_whatsapp_revocation_survives_the_backfill(db_session):
    mod = _load()
    tenant = _expired_tenant(
        db_session, override_flags={"can_use_whatsapp": True}, can_use_whatsapp=False
    )
    mod.backfill_trial_expired(db_session.connection())
    caps = caps_of(db_session, tenant)
    assert caps.can_use_whatsapp is False
    assert caps.override_flags == {"can_use_whatsapp": True}
    assert caps.max_conversations_per_month == 50


def test_an_admin_whatsapp_grant_is_reset_like_any_other_field(db_session):
    mod = _load()
    tenant = _expired_tenant(
        db_session, override_flags={"can_use_whatsapp": True}, can_use_whatsapp=True
    )
    mod.backfill_trial_expired(db_session.connection())
    caps = caps_of(db_session, tenant)
    assert caps.can_use_whatsapp is True
    assert caps.override_flags == {}


def test_a_tenant_without_capabilities_still_moves_and_is_reported(db_session):
    mod = _load()
    tenant = _expired_tenant(db_session, with_caps=False)
    moved, without_caps = mod.backfill_trial_expired(db_session.connection())
    assert moved >= 1
    assert tenant.id in without_caps
    db_session.expire_all()
    tenant = db_session.get(Tenant, tenant.id)
    assert (tenant.subscription_tier, tenant.subscription_status) == ("free", "active")
    assert len(_history(db_session, tenant)) == 1


def test_other_statuses_are_left_alone(db_session):
    mod = _load()
    others = {
        status: _tenant_with_status(db_session, status)
        for status in ("canceled", "past_due", "active")
    }
    trialing = make_tenant(db_session, "trial")
    before = {s: caps_of(db_session, t).max_conversations_per_month for s, t in others.items()}
    mod.backfill_trial_expired(db_session.connection())
    db_session.expire_all()
    for status, tenant in others.items():
        row = db_session.get(Tenant, tenant.id)
        assert (row.subscription_tier, row.subscription_status) == ("lite", status)
        assert caps_of(db_session, tenant).max_conversations_per_month == before[status]
        assert _history(db_session, tenant) == []
    row = db_session.get(Tenant, trialing.id)
    assert (row.subscription_tier, row.subscription_status) == ("trial", "trialing")


def test_backfill_is_idempotent(db_session):
    mod = _load()
    tenant = _expired_tenant(db_session)
    conn = db_session.connection()
    assert mod.backfill_trial_expired(conn)[0] >= 1
    assert mod.backfill_trial_expired(conn) == (0, [])
    assert len(_history(db_session, tenant)) == 1


def test_non_object_override_flags_count_as_no_override_and_never_abort(db_session):
    mod = _load()
    tenant = _expired_tenant(db_session, max_conversations_per_month=999)
    db_session.execute(
        text(
            "UPDATE tenant_capabilities SET override_flags = CAST(:f AS JSON) "
            "WHERE tenant_id = :t"
        ),
        {"f": json.dumps(["max_conversations_per_month"]), "t": tenant.id},
    )
    mod.backfill_trial_expired(db_session.connection())
    assert caps_of(db_session, tenant).max_conversations_per_month == 50


# --- the real upgrade() / downgrade() on a scratch Postgres database ------------------------


def _seed_tenants(engine):
    """Tenants as they stand at explore_b2_reactions (no Free row yet)."""
    ids = {}
    ended = datetime.now(UTC) - timedelta(days=5)
    with engine.begin() as conn:
        for name, tier, status, with_caps, flags in (
            ("te-caps", "trial", "trial_expired", True, {"max_conversations_per_month": True}),
            ("te-nocaps", "trial", "trial_expired", False, None),
            ("canceled", "lite", "canceled", True, {}),
            ("past-due", "professional", "past_due", True, {}),
            ("trialing", "trial", "trialing", True, {}),
        ):
            tid = uuid.uuid4()
            ids[name] = tid
            conn.execute(
                text(
                    "INSERT INTO tenants (id,name,display_name,status,api_key_hash,"
                    "subscription_tier,subscription_status,is_publicly_listed,trial_ends_at,"
                    "subscription_ends_at,created_at,updated_at) VALUES (:id,:n,:n,'ACTIVE','x',"
                    ":t,:s,false,:e,:e,now(),now())"
                ),
                {"id": tid, "n": name, "t": tier, "s": status, "e": ended},
            )
            if not with_caps:
                continue
            conn.execute(
                text(
                    "INSERT INTO tenant_capabilities (id,tenant_id,can_create_tickets,"
                    "can_access_analytics,can_upload_knowledge,max_knowledge_mb,"
                    "can_use_url_sources,can_use_voice,can_use_whatsapp,max_whatsapp_numbers,"
                    "can_use_ai_chat_automation,can_use_lookup_chains,can_use_webhooks,"
                    "max_automation_actions,max_conversations_per_month,can_use_sales_close,"
                    "override_flags,created_at,updated_at) VALUES "
                    "(:cid,:id,true,true,true,100,true,false,true,1,true,false,false,5,999,true,"
                    "CAST(:f AS JSON),now(),now())"
                ),
                {"cid": uuid.uuid4(), "id": tid, "f": json.dumps(flags)},
            )
    return ids


def _tenants(engine):
    with engine.connect() as conn:
        return {
            r.name: r
            for r in conn.execute(
                text(
                    "SELECT t.name, t.subscription_tier AS tier, t.subscription_status AS status, "
                    "t.subscription_ends_at AS ends, t.trial_ends_at AS trial_ends, "
                    "c.max_conversations_per_month AS convs, c.can_use_sales_close AS sales, "
                    "c.can_use_ai_chat_automation AS ai, c.override_flags AS flags, "
                    "(SELECT count(*) FROM subscription_history h WHERE h.tenant_id = t.id) "
                    "AS history FROM tenants t LEFT JOIN tenant_capabilities c "
                    "ON c.tenant_id = t.id"
                )
            )
        }


def _free_rows(engine):
    with engine.connect() as conn:
        return [
            dict(r._mapping)
            for r in conn.execute(text("SELECT * FROM subscription_plans WHERE tier = 'free'"))
        ]


def test_real_upgrade_downgrade_upgrade_round_trip(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert _free_rows(scratch_db) == []
    _seed_tenants(scratch_db)
    before = _tenants(scratch_db)

    command.upgrade(cfg, REV)
    (row,) = _free_rows(scratch_db)
    for key, value in FREE_CATALOG.items():
        assert row[key] == value, key
    after = _tenants(scratch_db)
    for name in ("te-caps", "te-nocaps"):
        assert (after[name].tier, after[name].status) == ("free", "active"), name
        assert after[name].ends is None and after[name].trial_ends == before[name].trial_ends
        assert after[name].history == 1, name
    assert after["te-caps"].convs == 50
    assert after["te-caps"].sales is False and after["te-caps"].ai is False
    assert after["te-caps"].flags == {}
    for name in ("canceled", "past-due", "trialing"):
        assert after[name] == before[name], name

    # Re-running the data steps changes nothing.
    mod = _load()
    with scratch_db.begin() as conn:
        assert mod.insert_free_plan(conn) is False
        assert mod.backfill_trial_expired(conn) == (0, [])

    command.downgrade(cfg, PRIOR)
    assert _free_rows(scratch_db) == []
    assert _tenants(scratch_db) == after  # downgrade is a no-op on tenants

    command.upgrade(cfg, "head")
    assert len(_free_rows(scratch_db)) == 1
    assert _tenants(scratch_db) == after  # no second history row, nothing re-synced
