"""Knowledge Writer: per-tenant, per-month usage counter

Revision ID: kbw11_kb_writer_usage
Revises: kbw10_kb_writer_capability
Create Date: 2026-11-10

* New table `kb_writer_usage`: one row per tenant per calendar month (UTC), holding `turns_used`
  (what the monthly cap counts) and the prompt/completion token totals (cost review only).
* `UNIQUE (tenant_id, period_start)` is what makes the atomic reserve statement
  (`INSERT ... ON CONFLICT DO UPDATE ... WHERE ...`) safe under concurrency.
* `tenant_id` references `tenants.id` with ON DELETE CASCADE, so account deletion removes the rows.

Additive and reversible: a brand-new empty table, nothing existing is touched, and the downgrade
drops it. The downgrade is LOSSY: it deletes every stored count. Counts are not derivable from
anything else, so a rollback resets every tenant's month to zero (more generous, never stricter).

Idempotent (create only when the table is missing: databases built by create_all drift).

Locking: CREATE TABLE with a foreign key takes a brief SHARE ROW EXCLUSIVE lock on `tenants` (a hot
table). `SET LOCAL lock_timeout = '5s'` makes the migration roll back cleanly instead of queueing
behind a long transaction and stalling reads.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "kbw11_kb_writer_usage"
down_revision: str | Sequence[str] | None = "kbw10_kb_writer_capability"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "kb_writer_usage"


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    if sa.inspect(bind).has_table(TABLE):
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.DateTime(), nullable=False),
        sa.Column("turns_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "period_start", name="uq_kb_writer_usage_tenant_period"),
    )
    op.create_index("ix_kb_writer_usage_id", TABLE, ["id"])


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    if sa.inspect(bind).has_table(TABLE):
        op.drop_table(TABLE)  # drops its index and constraints with it
