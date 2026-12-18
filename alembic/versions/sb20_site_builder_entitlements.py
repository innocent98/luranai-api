"""Site Builder entitlements: six capability columns on plans and tenant capabilities

Revision ID: sb20_site_builder_entitlements
Revises: sb10_site_builder_tables
Create Date: 2026-12-18

Docs: docs/superpowers/specs/2026-12-18-site-builder-design.md (section 5.6) and the build plan,
decision O6 (numbers confirmed 2026-12-18).

* `subscription_plans` and `tenant_capabilities` each gain `max_sites`,
  `max_site_generations_per_month`, `max_site_edits_per_month` (nullable INTEGER, NULL = unlimited)
  and `can_publish_site`, `can_use_custom_domain`, `can_export_site` (BOOLEAN NOT NULL DEFAULT false).
* Plan rows are backfilled by tier (frozen values below; the live source is
  app/services/plan_catalog.py): free 1/3/30, trial 1/5/60, lite 1/10/300, professional 3/30/1000,
  growth 10/100/3000, enterprise unlimited; publishing on lite and above; custom domain on
  professional and above; export off everywhere (Release 2).
* Every existing tenant's capabilities row is backfilled from its plan, per field, only where
  `override_flags` has no key for that field (so a value an admin set by hand is kept). A tenant on
  a tier with no plan row is not touched: its new limits stay NULL (unlimited, the column
  convention) and its flags stay false, so it cannot publish.

Idempotent (the column adds check first; the data steps only fill the new columns while they still
hold their defaults) and reversible (the downgrade drops the columns). The downgrade is LOSSY: it
drops every stored value including per-tenant admin overrides; re-running the upgrade restores the
plan defaults.

Locking: each ALTER takes ACCESS EXCLUSIVE on its table for the length of the shared upgrade
transaction (nullable adds and constant-default adds rewrite nothing). `SET LOCAL lock_timeout`
makes the migration give up cleanly instead of queueing behind a long transaction; it applies to
every later migration in the same run. Run in a quiet window.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb20_site_builder_entitlements"
down_revision: str | Sequence[str] | None = "sb10_site_builder_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("subscription_plans", "tenant_capabilities")
INT_COLUMNS = ("max_sites", "max_site_generations_per_month", "max_site_edits_per_month")
BOOL_COLUMNS = ("can_publish_site", "can_use_custom_domain", "can_export_site")

# Frozen point-in-time values: tier -> (max_sites, generations/month, edits/month, publish, custom domain)
LIMITS: dict[str, tuple[int | None, int | None, int | None, bool, bool]] = {
    "free": (1, 3, 30, False, False),
    "trial": (1, 5, 60, False, False),
    "lite": (1, 10, 300, True, False),
    "professional": (3, 30, 1000, True, True),
    "growth": (10, 100, 3000, True, True),
    "enterprise": (None, None, None, True, True),
}


def _columns(bind, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    for table in TABLES:
        have = _columns(bind, table)
        for col in INT_COLUMNS:
            if col not in have:
                op.add_column(table, sa.Column(col, sa.Integer(), nullable=True))
        for col in BOOL_COLUMNS:
            if col not in have:
                op.add_column(
                    table,
                    sa.Column(col, sa.Boolean(), nullable=False, server_default="false"),
                )

    for tier, (sites, gens, edits, publish, custom) in LIMITS.items():
        # Only a plan row still on the defaults (NULL ints and all-false flags) is filled, so a row
        # an admin edited, or a second run, is left alone.
        bind.execute(
            sa.text(
                "UPDATE subscription_plans SET max_sites = :s, max_site_generations_per_month = :g, "
                "max_site_edits_per_month = :e, can_publish_site = :p, can_use_custom_domain = :c "
                "WHERE tier = :t AND max_sites IS NULL AND max_site_generations_per_month IS NULL "
                "AND max_site_edits_per_month IS NULL AND can_publish_site = false "
                "AND can_use_custom_domain = false AND can_export_site = false"
            ),
            {"s": sites, "g": gens, "e": edits, "p": publish, "c": custom, "t": tier},
        )

    # Tenant backfill from the plan, per field, unless the admin overrode that field. Built with
    # SQLAlchemy Core (identifiers are quoted objects, the override key is a bound parameter), so no
    # SQL text is assembled from strings.
    fields = (*INT_COLUMNS, *BOOL_COLUMNS)
    tc = sa.table(
        "tenant_capabilities",
        sa.column("tenant_id"),
        sa.column("override_flags"),
        *[sa.column(f) for f in fields],
    )
    tenants = sa.table("tenants", sa.column("id"), sa.column("subscription_tier"))
    plans = sa.table("subscription_plans", sa.column("tier"), *[sa.column(f) for f in fields])
    flags = sa.cast(tc.c.override_flags, postgresql.JSONB)
    for field in fields:
        overridden = sa.func.coalesce(
            sa.and_(
                sa.func.jsonb_typeof(flags) == "object",
                sa.func.jsonb_exists(flags, field),
            ),
            sa.false(),
        )
        bind.execute(
            sa.update(tc)
            .where(
                tc.c.tenant_id == tenants.c.id,
                plans.c.tier == tenants.c.subscription_tier,
                sa.not_(overridden),
            )
            .values({field: plans.c[field]})
        )

    # A tenant whose tier has no plan row must not be left with NULL (= unlimited) allowances: close
    # the model-spend limits to 0 unless an admin override names the field.
    has_plan = sa.select(plans.c.tier).where(plans.c.tier == tenants.c.subscription_tier).exists()
    for field in INT_COLUMNS:
        overridden = sa.func.coalesce(
            sa.and_(
                sa.func.jsonb_typeof(flags) == "object",
                sa.func.jsonb_exists(flags, field),
            ),
            sa.false(),
        )
        bind.execute(
            sa.update(tc)
            .where(tc.c.tenant_id == tenants.c.id, sa.not_(has_plan), sa.not_(overridden))
            .values({field: 0})
        )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    for table in reversed(TABLES):
        have = _columns(bind, table)
        for col in (*BOOL_COLUMNS, *INT_COLUMNS):
            if col in have:
                op.drop_column(table, col)
