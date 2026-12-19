"""Site Builder abuse reports: count of reports dropped past a site's daily allowance

Revision ID: sb23_site_report_overflow
Revises: sb22_site_collections
Create Date: 2026-12-19

Docs: docs/sop/site_builder_abuse_gates.md.

`site_reports` gains one column, `overflow_count` (INTEGER NOT NULL DEFAULT 0). When a site has used up
its daily allowance of reports, the extra reports are not stored one by one (that is the cap); the
newest open report of the site has this counter raised instead, so staff see in the queue that more
were filed and are not told nothing happened.

Idempotent (the add checks first) and reversible (the downgrade drops the column, losing the counts).
A constant default on a nullable-free column is a metadata-only change on PostgreSQL 11+.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sb23_site_report_overflow"
down_revision: str | Sequence[str] | None = "sb22_site_collections"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns(bind) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns("site_reports")}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    if "overflow_count" not in _columns(bind):
        op.add_column(
            "site_reports",
            sa.Column("overflow_count", sa.Integer(), nullable=False, server_default="0"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    if "overflow_count" in _columns(bind):
        op.drop_column("site_reports", "overflow_count")
