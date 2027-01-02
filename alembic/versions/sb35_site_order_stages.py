"""Site orders: fulfilment stage, the email queue and the private tracking links

Revision ID: sb35_site_order_stages
Revises: sb34_site_shop_delivery
Create Date: 2026-12-31

Docs: docs/sop/site_order_stages.md.

* `site_orders` gains `stage` and `stage_updated_at`. Orders already paid become `received` since their
  `paid_at`; they get no email and no link (their first move emails the buyer, with a link).
* `site_order_emails`: one row per order and kind. No address, name or token. `site_id` has no foreign
  key on purpose (it would lock the site row from inside the paid step).
* `site_order_links`: the SHA-256 of each tracking token sent.

Idempotent (skips what exists) and reversible. The downgrade is LOSSY: stages, queued emails and every
tracking link are dropped. Locking: the new order columns are nullable with no default, so the table is
not rewritten; the check and the backfill run under a 5 s `lock_timeout`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sb35_site_order_stages"
down_revision: str | Sequence[str] | None = "sb34_site_shop_delivery"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECK = "ck_site_orders_stage"
STAGES = "'received', 'packed', 'shipped', 'delivered', 'cancelled'"
KINDS = "'paid_buyer', 'paid_owner', 'packed', 'shipped', 'delivered', 'cancelled'"
STATUSES = "'queued', 'sending', 'sent', 'failed', 'skipped'"


def _order_columns() -> list[sa.Column]:
    return [
        sa.Column("stage", sa.String(10), nullable=True),
        sa.Column("stage_updated_at", sa.DateTime(timezone=True), nullable=True),
    ]


def _tenant() -> sa.Column:
    return sa.Column(
        "tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )


def _order() -> sa.Column:
    return sa.Column(
        "order_id", sa.Uuid(), sa.ForeignKey("site_orders.id", ondelete="CASCADE"), nullable=False
    )


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    present = {c["name"] for c in inspector.get_columns("site_orders")}
    for column in _order_columns():
        if column.name not in present:
            op.add_column("site_orders", column)
    if CHECK not in {c["name"] for c in sa.inspect(bind).get_check_constraints("site_orders")}:
        op.create_check_constraint(CHECK, "site_orders", f"stage IN ({STAGES})")
    op.execute(
        "UPDATE site_orders SET stage = 'received', stage_updated_at = paid_at "
        "WHERE status = 'paid' AND stage IS NULL"
    )

    if "site_order_emails" not in tables:
        op.create_table(
            "site_order_emails",
            sa.Column("id", sa.Uuid(), primary_key=True),
            _tenant(),
            sa.Column("site_id", sa.Uuid(), nullable=False),
            _order(),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "next_attempt_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
            _created(),
            sa.UniqueConstraint("order_id", "kind", name="uq_site_order_emails_order_kind"),
            sa.CheckConstraint(f"kind IN ({KINDS})", name="ck_site_order_emails_kind"),
            sa.CheckConstraint(f"status IN ({STATUSES})", name="ck_site_order_emails_status"),
        )
        op.create_index(
            "ix_site_order_emails_due", "site_order_emails", ["status", "next_attempt_at"]
        )
        op.create_index(
            "ix_site_order_emails_site_claimed", "site_order_emails", ["site_id", "claimed_at"]
        )

    if "site_order_links" not in tables:
        op.create_table(
            "site_order_links",
            sa.Column("token_sha256", sa.CHAR(64), primary_key=True),
            _tenant(),
            _order(),
            _created(),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_site_order_links_order_id", "site_order_links", ["order_id"])


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    for name in ("site_order_links", "site_order_emails"):
        if name in tables:
            op.drop_table(name)
    if "site_orders" in tables:
        present = {c["name"] for c in inspector.get_columns("site_orders")}
        for column in _order_columns():
            if column.name in present:
                op.drop_column("site_orders", column.name)  # takes its check with it
