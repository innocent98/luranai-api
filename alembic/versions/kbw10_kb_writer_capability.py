"""Knowledge Writer: monthly turn cap on plans and tenant capabilities

Revision ID: kbw10_kb_writer_capability
Revises: explore_b0_location
Create Date: 2026-11-10

* `subscription_plans` and `tenant_capabilities` each gain `max_kb_writer_turns_per_month`
  (nullable INTEGER, no default: NULL means unlimited, the same convention as the other monthly
  limits).
* Plan rows are backfilled by tier: trial 40, lite 100, professional 300, growth 600, enterprise
  NULL. A tier with no row, or a custom tier, is left NULL.
* Every existing tenant's capabilities row is backfilled from its plan (a tenant on a tier with
  no plan row stays NULL = unlimited, never a guessed number).

Idempotent (the column add checks first, and the data steps only fill NULLs, so a re-run never
overwrites a value an admin has edited) and reversible (the downgrade drops the columns).

The downgrade is LOSSY: it drops every stored cap, including per-tenant admin overrides. The
column is derived from the plan, so re-running the upgrade restores the plan defaults.

Locking: each ALTER takes ACCESS EXCLUSIVE on its table, and the lock is held until the whole
`alembic upgrade head` run commits, not just for the ALTER: env.py runs the entire upgrade in ONE
transaction (a nullable column add rewrites nothing, but the lock still lasts that long). Run it
in a quiet window. `SET LOCAL lock_timeout = '5s'` makes this migration give up and roll back
cleanly instead of queueing behind a long transaction and stalling reads; because it is
transaction-local and the transaction is shared, it also applies to every LATER migration in the
same run.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "kbw10_kb_writer_capability"
down_revision: str | Sequence[str] | None = "explore_b0_location"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMN = "max_kb_writer_turns_per_month"
TABLES = ("subscription_plans", "tenant_capabilities")


def _columns(bind, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    for table in TABLES:
        if COLUMN not in _columns(bind, table):
            op.add_column(table, sa.Column(COLUMN, sa.Integer(), nullable=True))

    op.execute(
        """
        UPDATE subscription_plans SET
            max_kb_writer_turns_per_month = CASE tier
                WHEN 'trial' THEN 40 WHEN 'lite' THEN 100
                WHEN 'professional' THEN 300 WHEN 'growth' THEN 600 ELSE NULL END
        WHERE max_kb_writer_turns_per_month IS NULL
        """
    )
    op.execute(
        """
        UPDATE tenant_capabilities tc
        SET max_kb_writer_turns_per_month = sp.max_kb_writer_turns_per_month
        FROM tenants t
        JOIN subscription_plans sp ON sp.tier = t.subscription_tier
        WHERE tc.tenant_id = t.id AND tc.max_kb_writer_turns_per_month IS NULL
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    for table in reversed(TABLES):
        if COLUMN in _columns(bind, table):
            op.drop_column(table, COLUMN)
