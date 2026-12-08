"""kbw10_kb_writer_capability: the monthly Knowledge Writer turn cap on plans and tenants.

Runs the real migration chain against a scratch Postgres database (see test_wa10 for the fixture).
"""

import uuid

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.dialects import postgresql

from app.db.base import Base
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "explore_b0_location"
COLUMN = "max_kb_writer_turns_per_month"
TABLES = ("subscription_plans", "tenant_capabilities")

# Written out by hand (not read from the migration or the catalog) so a wrong number in either
# cannot hide behind a test that reads the same value.
EXPECTED = {"trial": 40, "lite": 100, "professional": 300, "growth": 600, "enterprise": None}


def _cols(engine, table):
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


def _insert(conn, table, overrides):
    """Insert one row: `overrides` plus a plain value for every other NOT NULL column without a
    default, so the test does not depend on the table's full column list."""
    values = dict(overrides)
    for col in inspect(conn).get_columns(table):
        name, typ = col["name"], col["type"]
        if name in values or col["nullable"] or col["default"] is not None:
            continue
        if isinstance(typ, postgresql.ENUM):
            values[name] = typ.enums[0]
        elif isinstance(typ, postgresql.UUID):
            values[name] = str(uuid.uuid4())
        elif "BOOL" in str(typ).upper():
            values[name] = False
        elif "INT" in str(typ).upper():
            values[name] = 0
        elif "TIMESTAMP" in str(typ).upper():
            values[name] = "2026-01-01T00:00:00+00"
        elif "JSON" in str(typ).upper():
            values[name] = "{}"
        else:
            values[name] = f"{name}-{uuid.uuid4().hex[:8]}"[: getattr(typ, "length", None) or 255]
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    conn.execute(text(f"INSERT INTO {table} ({cols}) VALUES ({params})"), values)


def _seed_plans(conn):
    """Every tier has a plan row (the migrations only seed some of them)."""
    existing = {r[0] for r in conn.execute(text("SELECT tier FROM subscription_plans"))}
    for tier in EXPECTED:
        if tier not in existing:
            _insert(
                conn,
                "subscription_plans",
                {"id": str(uuid.uuid4()), "tier": tier, "display_name": tier},
            )


def test_single_head_and_kbw10_sits_on_explore_b0():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1
    assert scripts.get_revision("kbw10_kb_writer_capability").down_revision == PRIOR


def test_upgrade_adds_columns_and_backfills_plans(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:
        _seed_plans(conn)

    command.upgrade(cfg, "head")

    for table in TABLES:
        col = _cols(scratch_db, table)[COLUMN]
        assert col["nullable"] is True, table
        assert col["default"] is None, table  # NULL means unlimited, so no column default
        assert str(col["type"]).upper() == "INTEGER", table
        assert col["nullable"] == Base.metadata.tables[table].columns[COLUMN].nullable, table
    with scratch_db.connect() as conn:
        rows = dict(conn.execute(text(f"SELECT tier, {COLUMN} FROM subscription_plans")).all())
    # Free arrived later (fr10_free_tier) and owns its own backfill; compare only the tiers kbw10
    # froze. A missing expected tier still fails, since the dict would then differ from EXPECTED.
    rows = {tier: value for tier, value in rows.items() if tier in EXPECTED}
    assert rows == EXPECTED


def test_existing_tenant_capabilities_get_plan_value(scratch_db):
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
                    "name": f"kbw_{uuid.uuid4().hex[:10]}",
                    "subscription_tier": tier,
                },
            )
            _insert(conn, "tenant_capabilities", {"tenant_id": tenant_id})
            tenants[tier] = tenant_id

    command.upgrade(cfg, "head")

    with scratch_db.connect() as conn:
        for tier, tenant_id in tenants.items():
            value = conn.execute(
                text(f"SELECT {COLUMN} FROM tenant_capabilities WHERE tenant_id = :t"),
                {"t": tenant_id},
            ).scalar_one()
            # a tenant on a tier with no plan row is left NULL (unlimited), never a guessed number
            assert value == EXPECTED.get(tier), tier


def test_downgrade_drops_columns(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, "head")
    for table in TABLES:
        assert COLUMN in _cols(scratch_db, table)

    command.downgrade(cfg, PRIOR)  # exactly one step back
    for table in TABLES:
        assert COLUMN not in _cols(scratch_db, table), table
    assert "max_audits_per_month" in _cols(scratch_db, "subscription_plans")  # nothing else touched

    command.upgrade(cfg, "head")  # and it comes back cleanly
    for table in TABLES:
        assert COLUMN in _cols(scratch_db, table)


def test_upgrade_tolerates_a_column_that_already_exists(scratch_db):
    """A database built by create_all already has the columns; the upgrade must not fail on it."""
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:
        for table in TABLES:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {COLUMN} INTEGER"))
    command.upgrade(cfg, "head")
    for table in TABLES:
        assert COLUMN in _cols(scratch_db, table)
