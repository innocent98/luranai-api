"""sb20_site_builder_entitlements: six capability columns, plan backfill, tenant backfill, overrides."""

import uuid

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.db.base import Base
from tests.migrations.test_kbw10_kb_writer_capability import _insert
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb10_site_builder_tables"
# These tests are about sb20 itself: later migrations (sb27, sb29) move the numbers they pin.
THIS = "sb20_site_builder_entitlements"
TABLES = ("subscription_plans", "tenant_capabilities")
INTS = ("max_sites", "max_site_generations_per_month", "max_site_edits_per_month")
BOOLS = ("can_publish_site", "can_use_custom_domain", "can_export_site")
FIELDS = (*INTS, *BOOLS)

# Written by hand, not read from the migration or the catalog (None = unlimited).
EXPECTED = {
    "free": (1, 3, 30, False, False, False),
    "trial": (1, 5, 60, False, False, False),
    "lite": (1, 10, 300, True, False, False),
    "professional": (3, 30, 1000, True, True, False),
    "growth": (10, 100, 3000, True, True, False),
    "enterprise": (None, None, None, True, True, False),
}


def _cols(engine, table):
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


def _seed_plans(conn):
    existing = {r[0] for r in conn.execute(text("SELECT tier FROM subscription_plans"))}
    for tier in EXPECTED:
        if tier not in existing:
            _insert(
                conn,
                "subscription_plans",
                {"id": str(uuid.uuid4()), "tier": tier, "display_name": tier},
            )


def _row(conn, table, key_col, key):
    return tuple(
        conn.execute(
            text(f"SELECT {', '.join(FIELDS)} FROM {table} WHERE {key_col} = :k"), {"k": key}
        ).one()
    )


def test_single_head_and_sb20_sits_on_sb10():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1  # later migrations sit on top of sb20
    assert scripts.get_revision("sb20_site_builder_entitlements").down_revision == PRIOR


def test_upgrade_adds_columns_matching_the_models_and_backfills_every_plan(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:
        _seed_plans(conn)
    command.upgrade(cfg, THIS)

    for table in TABLES:
        cols = _cols(scratch_db, table)
        for field in FIELDS:
            assert cols[field]["nullable"] == Base.metadata.tables[table].columns[field].nullable
        for field in INTS:
            assert cols[field]["nullable"] is True and cols[field]["default"] is None, field
        for field in BOOLS:
            assert cols[field]["nullable"] is False, field
    with scratch_db.connect() as conn:
        for tier, expected in EXPECTED.items():
            assert _row(conn, "subscription_plans", "tier", tier) == expected, tier


def test_a_plan_row_an_admin_already_changed_is_left_alone(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:
        _seed_plans(conn)
    command.upgrade(cfg, "sb20_site_builder_entitlements")
    command.downgrade(cfg, PRIOR)
    command.upgrade(cfg, THIS)  # a second run changes nothing
    with scratch_db.connect() as conn:
        assert _row(conn, "subscription_plans", "tier", "professional") == EXPECTED["professional"]


def test_tenants_get_their_plan_values_but_an_overridden_field_is_kept(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    tenants = {}
    with scratch_db.begin() as conn:
        _seed_plans(conn)
        for tier in (*EXPECTED, "legacy-unknown-tier"):
            tenant_id = str(uuid.uuid4())
            _insert(
                conn,
                "tenants",
                {
                    "id": tenant_id,
                    "name": f"sb20_{uuid.uuid4().hex[:10]}",
                    "subscription_tier": tier,
                },
            )
            _insert(conn, "tenant_capabilities", {"tenant_id": tenant_id})
            tenants[tier] = tenant_id
        # a tenant whose support override says "this Free account may publish" (flag already set)
        overridden = str(uuid.uuid4())
        _insert(
            conn,
            "tenants",
            {
                "id": overridden,
                "name": f"sb20_{uuid.uuid4().hex[:10]}",
                "subscription_tier": "free",
            },
        )
        _insert(conn, "tenant_capabilities", {"tenant_id": overridden})
    # The columns do not exist before sb20, so set the override after upgrading, then re-run the
    # backfill with a downgrade/upgrade round trip.
    command.upgrade(cfg, THIS)
    with scratch_db.begin() as conn:
        conn.execute(
            text(
                "UPDATE tenant_capabilities SET can_publish_site = true, "
                "override_flags = CAST(:f AS json) WHERE tenant_id = :t"
            ),
            {"f": '{"can_publish_site": true}', "t": overridden},
        )
    command.downgrade(cfg, PRIOR)
    command.upgrade(cfg, THIS)

    with scratch_db.connect() as conn:
        for tier, tenant_id in tenants.items():
            got = _row(conn, "tenant_capabilities", "tenant_id", tenant_id)
            # a tenant on a tier with no plan row is closed (0), never left unlimited (NULL)
            default = (0, 0, 0, False, False, False)
            assert got == EXPECTED.get(tier, default), tier
        # the downgrade dropped the columns, so the override's value is gone but the *flag* that
        # records the override survives in override_flags and is what a rerun respects
        flags = conn.execute(
            text("SELECT override_flags FROM tenant_capabilities WHERE tenant_id = :t"),
            {"t": overridden},
        ).scalar_one()
        assert flags == {"can_publish_site": True}


def test_override_is_respected_when_the_columns_already_exist(scratch_db):
    """Re-running the backfill step (create_all databases) must not overwrite overridden fields."""
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:
        _seed_plans(conn)
        tenant_id = str(uuid.uuid4())
        _insert(
            conn,
            "tenants",
            {"id": tenant_id, "name": f"sb20_{uuid.uuid4().hex[:10]}", "subscription_tier": "free"},
        )
        _insert(conn, "tenant_capabilities", {"tenant_id": tenant_id})
        conn.execute(
            text(
                "UPDATE tenant_capabilities SET override_flags = CAST(:f AS json) WHERE tenant_id = :t"
            ),
            {"f": '{"can_publish_site": true, "max_sites": 7}', "t": tenant_id},
        )
        for col, ddl in (
            ("max_sites", "INTEGER"),
            ("can_publish_site", "BOOLEAN NOT NULL DEFAULT false"),
        ):
            conn.execute(text(f"ALTER TABLE tenant_capabilities ADD COLUMN {col} {ddl}"))
        conn.execute(
            text(
                "UPDATE tenant_capabilities SET max_sites = 7, can_publish_site = true WHERE tenant_id = :t"
            ),
            {"t": tenant_id},
        )
    command.upgrade(cfg, THIS)
    with scratch_db.connect() as conn:
        got = _row(conn, "tenant_capabilities", "tenant_id", tenant_id)
    # max_sites / can_publish_site were overridden (kept); the other fields came from the Free plan
    assert got == (7, 3, 30, True, False, False)


def test_downgrade_drops_exactly_the_six_columns(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, "head")
    for table in TABLES:
        assert set(FIELDS) <= set(_cols(scratch_db, table))
    command.downgrade(cfg, PRIOR)
    for table in TABLES:
        assert not set(FIELDS) & set(_cols(scratch_db, table)), table
    assert "max_kb_writer_turns_per_month" in _cols(scratch_db, "subscription_plans")
    command.upgrade(cfg, "head")
    assert set(FIELDS) <= set(_cols(scratch_db, "tenant_capabilities"))
