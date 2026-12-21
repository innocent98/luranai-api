"""Site commerce: site_payment_settings (the tenant's own Paystack keys) and site_orders

Revision ID: sb28_site_commerce
Revises: sb26_site_bundles
Create Date: 2026-12-20

Docs: docs/sop/site-payments.md and docs/fe-integration-guide-site-payments.md.

Two NEW tables, no existing table is touched:

* `site_payment_settings`: one row per tenant (primary key `tenant_id`). `secret_key` is Fernet-encrypted
  TEXT; `public_key` is the public half. `mode` is `test` or `live`.
* `site_orders`: one row per checkout. `reference` is unique (the Paystack reference). `amount_minor` is a
  BIGINT in the currency's minor unit (kobo) and must be positive. `buyer` is Fernet-encrypted TEXT
  (customer PII); `items` is JSONB. Indexed for the owner's inbox (tenant, site, status, newest) and for
  the poller (status, created_at).

Every row carries `tenant_id` (ON DELETE CASCADE) so account deletion removes the data. Idempotent
(skips what exists) and reversible: the downgrade drops both tables, which DELETES every stored order
and the stored keys, so export first if you need them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb28_site_commerce"
down_revision: str | Sequence[str] | None = "sb26_site_bundles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    tables = set(sa.inspect(bind).get_table_names())

    if "site_payment_settings" not in tables:
        op.create_table(
            "site_payment_settings",
            sa.Column(
                "tenant_id",
                sa.Uuid(),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("provider", sa.String(20), nullable=False, server_default="paystack"),
            sa.Column("public_key", sa.String(200), nullable=False),
            sa.Column("secret_key", sa.Text(), nullable=False),
            sa.Column("mode", sa.String(20), nullable=False),
            sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.CheckConstraint("provider = 'paystack'", name="ck_site_payment_settings_provider"),
            sa.CheckConstraint("mode IN ('test','live')", name="ck_site_payment_settings_mode"),
        )

    if "site_orders" not in tables:
        op.create_table(
            "site_orders",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "tenant_id",
                sa.Uuid(),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "site_id", sa.Uuid(), sa.ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
            ),
            sa.Column("reference", sa.String(64), nullable=False, unique=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("mode", sa.String(20), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("amount_minor", sa.BigInteger(), nullable=False),
            sa.Column("buyer", sa.Text(), nullable=False),
            sa.Column("items", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("status_note", sa.String(40), nullable=True),
            sa.Column("verify_attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("visitor_hash", sa.String(64), nullable=True),
            sa.Column("idempotency_hash", sa.String(64), nullable=True),
            sa.Column("authorization_url", sa.String(500), nullable=True),
            sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("check_failed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("key_fingerprint", sa.String(16), nullable=True),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
            sa.CheckConstraint("amount_minor > 0", name="ck_site_orders_amount_positive"),
            sa.CheckConstraint(
                "status IN ('pending','paid','failed','expired','mismatch')",
                name="ck_site_orders_status",
            ),
            sa.CheckConstraint("mode IN ('test','live')", name="ck_site_orders_mode"),
        )
        op.create_index("ix_site_orders_tenant_id", "site_orders", ["tenant_id"])
        op.create_index("ix_site_orders_site_id", "site_orders", ["site_id"])
        op.create_index(
            "ix_site_orders_inbox", "site_orders", ["tenant_id", "site_id", "status", "created_at"]
        )
        op.create_index("ix_site_orders_status_created", "site_orders", ["status", "created_at"])
        op.create_index(
            "ix_site_orders_visitor", "site_orders", ["site_id", "visitor_hash", "created_at"]
        )
        op.create_index("ix_site_orders_due", "site_orders", ["status", "next_check_at"])
        op.create_index("ix_site_orders_idem", "site_orders", ["site_id", "idempotency_hash"])


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "site_orders" in tables:
        op.drop_table("site_orders")  # drops its indexes with it
    if "site_payment_settings" in tables:
        op.drop_table("site_payment_settings")
