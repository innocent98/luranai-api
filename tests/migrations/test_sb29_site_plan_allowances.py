"""sb29_site_plan_allowances: the owner's real builder allowances replace sb27's provisional ones,
only where a row still holds the old value, and the downgrade restores them."""

import uuid

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import text

from tests.migrations.test_kbw10_kb_writer_capability import _insert
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

BASE = "sb10_site_builder_tables"
PRIOR = "sb27_site_chat"
REVISION = "sb29_site_plan_allowances"
FIELDS = ("max_site_credits_per_month", "max_site_ai_images_per_month", "max_sites")

# Written by hand, not read from the migration: (credits, pictures, sites). None = unlimited.
SB27 = {
    "free": (100, 0, 1),
    "trial": (200, 2, 1),
    "lite": (500, 10, 1),
    "professional": (2000, 40, 3),
    "growth": (6000, 150, 10),
    "enterprise": (None, None, None),
}
OWNERS = {
    "free": (50, 0, 1),
    "trial": (100, 2, 1),
    "lite": (500, 8, 1),
    "professional": (1500, 50, 3),
    "growth": (3000, 80, 8),
    "enterprise": (None, None, None),
}


def _row(conn, table, key_col, key):
    return tuple(
        conn.execute(
            text(f"SELECT {', '.join(FIELDS)} FROM {table} WHERE {key_col} = :k"), {"k": key}
        ).one()
    )


def _seed_plans(conn):
    existing = {r[0] for r in conn.execute(text("SELECT tier FROM subscription_plans"))}
    for tier in SB27:
        if tier not in existing:
            _insert(
                conn,
                "subscription_plans",
                {"id": str(uuid.uuid4()), "tier": tier, "display_name": tier},
            )


def _tenant(conn, tier):
    tenant_id = str(uuid.uuid4())
    _insert(
        conn,
        "tenants",
        {"id": tenant_id, "name": f"sb29_{uuid.uuid4().hex[:10]}", "subscription_tier": tier},
    )
    _insert(conn, "tenant_capabilities", {"tenant_id": tenant_id})
    return tenant_id


def _override(conn, tenant_id, **values):
    """What a support edit does: store the value and record it in override_flags."""
    sets = ", ".join(f"{k} = {v}" for k, v in values.items())
    flags = "{" + ", ".join(f'"{k}": true' for k in values) + "}"
    conn.execute(
        text(
            f"UPDATE tenant_capabilities SET {sets}, override_flags = CAST(:f AS json) "
            "WHERE tenant_id = :t"
        ),
        {"f": flags, "t": tenant_id},
    )


def _at_sb27(scratch_db, tiers=()):
    """A database as production has it: plans and tenants exist, sb20 and sb27 have backfilled them."""
    cfg = _cfg()
    command.upgrade(cfg, BASE)
    tenants = {}
    with scratch_db.begin() as conn:
        _seed_plans(conn)
        for name, tier in tiers:
            tenants[name] = _tenant(conn, tier)
    command.upgrade(cfg, PRIOR)
    return cfg, tenants


def _set_plan(conn, tier, **values):
    sets = ", ".join(f"{k} = :{k}" for k in values)
    conn.execute(
        text(f"UPDATE subscription_plans SET {sets} WHERE tier = :t"), {**values, "t": tier}
    )


def test_single_head_and_sb29_sits_on_sb27():
    scripts = ScriptDirectory.from_config(_cfg())
    heads = scripts.get_heads()
    assert len(heads) == 1
    # later migrations may sit on top of sb29: it must still be in the head's ancestry
    assert REVISION in {r.revision for r in scripts.iterate_revisions(heads[0], PRIOR)}
    assert scripts.get_revision(REVISION).down_revision == PRIOR


def test_the_plan_rows_move_to_the_owners_numbers(scratch_db):
    cfg, _ = _at_sb27(scratch_db)
    with scratch_db.connect() as conn:
        for tier, expected in SB27.items():
            assert _row(conn, "subscription_plans", "tier", tier) == expected, tier
    command.upgrade(cfg, REVISION)
    with scratch_db.connect() as conn:
        for tier, expected in OWNERS.items():
            assert _row(conn, "subscription_plans", "tier", tier) == expected, tier


def test_tenant_rows_follow_their_plan_but_an_override_is_kept(scratch_db):
    cfg, tenants = _at_sb27(
        scratch_db,
        [(tier, tier) for tier in SB27]
        + [("growth-override", "growth"), ("pro-override", "professional")],
    )
    with scratch_db.begin() as conn:
        _override(conn, tenants["growth-override"], max_sites=12)
        _override(conn, tenants["pro-override"], max_site_credits_per_month=5000)
    with scratch_db.connect() as conn:  # the starting point is sb27's numbers
        assert _row(conn, "tenant_capabilities", "tenant_id", tenants["growth"]) == SB27["growth"]

    command.upgrade(cfg, REVISION)
    with scratch_db.connect() as conn:
        for tier, expected in OWNERS.items():
            assert _row(conn, "tenant_capabilities", "tenant_id", tenants[tier]) == expected, tier
        # the overridden field stays; the others follow the plan
        assert _row(conn, "tenant_capabilities", "tenant_id", tenants["growth-override"]) == (
            3000,
            80,
            12,
        )
        assert _row(conn, "tenant_capabilities", "tenant_id", tenants["pro-override"]) == (
            5000,
            50,
            3,
        )


def test_a_value_an_admin_changed_by_hand_is_never_overwritten(scratch_db):
    cfg, tenants = _at_sb27(scratch_db, [("pro", "professional")])
    with scratch_db.begin() as conn:
        # Pro: credits hand-edited to 1800, pictures still the provisional 40.
        _set_plan(conn, "professional", max_site_credits_per_month=1800)
        # Growth: sites hand-edited to 12 (not the provisional 10), credits and pictures untouched.
        _set_plan(conn, "growth", max_sites=12)
        # Free: pictures hand-set to 3 (not a column the owner changed); credits untouched.
        _set_plan(conn, "free", max_site_ai_images_per_month=3)

    command.upgrade(cfg, REVISION)
    with scratch_db.connect() as conn:
        assert _row(conn, "subscription_plans", "tier", "professional") == (1800, 50, 3)
        assert _row(conn, "subscription_plans", "tier", "growth") == (3000, 80, 12)
        assert _row(conn, "subscription_plans", "tier", "free") == (50, 3, 1)
        # a tenant snapshot that held the old value follows the plan row as it now stands
        assert _row(conn, "tenant_capabilities", "tenant_id", tenants["pro"]) == (1800, 50, 3)


def test_a_second_run_changes_nothing_and_the_downgrade_restores_sb27(scratch_db):
    cfg, tenants = _at_sb27(scratch_db, [("growth", "growth")])

    command.upgrade(cfg, REVISION)
    command.downgrade(cfg, PRIOR)
    with scratch_db.connect() as conn:
        for tier, expected in SB27.items():
            assert _row(conn, "subscription_plans", "tier", tier) == expected, tier
        assert _row(conn, "tenant_capabilities", "tenant_id", tenants["growth"]) == SB27["growth"]

    command.upgrade(cfg, REVISION)
    command.upgrade(cfg, REVISION)  # nothing left to change
    with scratch_db.connect() as conn:
        for tier, expected in OWNERS.items():
            assert _row(conn, "subscription_plans", "tier", tier) == expected, tier
        assert _row(conn, "tenant_capabilities", "tenant_id", tenants["growth"]) == OWNERS["growth"]


def test_the_downgrade_leaves_a_hand_edited_value_alone(scratch_db):
    cfg, _ = _at_sb27(scratch_db)
    command.upgrade(cfg, REVISION)
    with scratch_db.begin() as conn:
        _set_plan(
            conn, "growth", max_site_credits_per_month=3500
        )  # an admin edit after the owner's numbers
    command.downgrade(cfg, PRIOR)
    with scratch_db.connect() as conn:
        assert _row(conn, "subscription_plans", "tier", "growth") == (3500, 150, 10)


@pytest.mark.parametrize("tier", ["enterprise"])
def test_unchanged_tiers_are_untouched(scratch_db, tier):
    cfg, _ = _at_sb27(scratch_db)
    command.upgrade(cfg, REVISION)
    with scratch_db.connect() as conn:
        assert _row(conn, "subscription_plans", "tier", tier) == SB27[tier] == OWNERS[tier]
