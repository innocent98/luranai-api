"""Site shop: delivery zones, pickup and discount codes

Revision ID: sb34_site_shop_delivery
Revises: sb33_site_chat_attachments
Create Date: 2026-12-31

Docs: docs/sop/site-shop-delivery-discounts.md.

* `site_shop_settings`: one row per tenant: `delivery_zones` (JSONB `[{id, name, fee_minor}]`) and
  `pickup_enabled`, and the `currency` the fees were saved in.
* `site_discount_codes`: the owner's codes, unique per tenant. `value` is a percentage (1 to 90) or an
  amount in minor units, with the `currency` it was made in.
* `site_orders` gains `discount_code_id` (SET NULL), `discount_code`, `discount_minor`, `delivery_id`,
  `delivery_name`, `delivery_fee_minor`. Existing orders read as no discount and no delivery fee.

Idempotent (skips what exists) and reversible. The downgrade is LOSSY: it drops both tables and the new
order columns (`amount_minor`, what was charged, stays). Locking: the new order columns have constant
defaults, so the table is not rewritten; the foreign key, checks and index are built under a 5 s
`lock_timeout`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb34_site_shop_delivery"
down_revision: str | Sequence[str] | None = "sb33_site_chat_attachments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FK = "fk_site_orders_discount_code"
INDEX = "ix_site_orders_code_holds"
CHECKS = {
    "ck_site_orders_discount_not_negative": "discount_minor >= 0",
    "ck_site_orders_delivery_not_negative": "delivery_fee_minor >= 0",
}


def _order_columns() -> list[sa.Column]:
    return [
        sa.Column("discount_code_id", sa.Uuid(), nullable=True),
        sa.Column("discount_code", sa.String(24), nullable=True),
        sa.Column("discount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("delivery_id", sa.String(36), nullable=True),
        sa.Column("delivery_name", sa.String(60), nullable=True),
        sa.Column("delivery_fee_minor", sa.BigInteger(), nullable=False, server_default="0"),
    ]


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    tables = set(sa.inspect(bind).get_table_names())

    if "site_shop_settings" not in tables:
        op.create_table(
            "site_shop_settings",
            sa.Column(
                "tenant_id",
                sa.Uuid(),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("delivery_zones", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("pickup_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )

    if "site_discount_codes" not in tables:
        op.create_table(
            "site_discount_codes",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "tenant_id",
                sa.Uuid(),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("code", sa.String(24), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("value", sa.BigInteger(), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("max_uses", sa.Integer(), nullable=False),
            sa.Column("used_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.UniqueConstraint("tenant_id", "code", name="uq_site_discount_codes_tenant_code"),
            sa.CheckConstraint("kind IN ('percent','fixed')", name="ck_site_discount_codes_kind"),
            sa.CheckConstraint("value > 0", name="ck_site_discount_codes_value_positive"),
            sa.CheckConstraint(
                "kind <> 'percent' OR value <= 90", name="ck_site_discount_codes_percent"
            ),
            sa.CheckConstraint(
                "max_uses BETWEEN 1 AND 100000", name="ck_site_discount_codes_max_uses"
            ),
            sa.CheckConstraint("used_count >= 0", name="ck_site_discount_codes_used_count"),
        )

    inspector = sa.inspect(bind)
    present = {c["name"] for c in inspector.get_columns("site_orders")}
    for column in _order_columns():
        if column.name not in present:
            op.add_column("site_orders", column)

    inspector = sa.inspect(bind)
    if FK not in {f["name"] for f in inspector.get_foreign_keys("site_orders")}:
        op.create_foreign_key(
            FK,
            "site_orders",
            "site_discount_codes",
            ["discount_code_id"],
            ["id"],
            ondelete="SET NULL",
        )
    checks = {c["name"] for c in inspector.get_check_constraints("site_orders")}
    for name, condition in CHECKS.items():
        if name not in checks:
            op.create_check_constraint(name, "site_orders", condition)
    if INDEX not in {i["name"] for i in inspector.get_indexes("site_orders")}:
        op.create_index(INDEX, "site_orders", ["discount_code_id", "status", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "site_orders" in tables:
        present = {c["name"] for c in inspector.get_columns("site_orders")}
        for column in _order_columns():
            if column.name in present:
                # takes its foreign key, check and index with it
                op.drop_column("site_orders", column.name)
    if "site_discount_codes" in tables:
        op.drop_table("site_discount_codes")
    if "site_shop_settings" in tables:
        op.drop_table("site_shop_settings")
