"""Product options: item option names, their combinations, and the oversold flag on orders

Revision ID: sb37_site_offering_options
Revises: sb36_site_buyer_accounts
Create Date: 2027-01-02

Docs: docs/sop/site_product_options.md.

* `offerings.option_names` (JSON, null = the item has no options).
* `offering_variants`: one combination with its price, stock and photo.
* `site_orders.oversold`, false.

Idempotent (skips what exists) and reversible. The downgrade is LOSSY: every option, combination,
stock count and oversold flag is dropped. No item changes price: an item that had options keeps
`price_mode = from` at its lowest price, which the older code shows and refuses to sell. Locking:
both new columns are nullable or have a constant default, so no table is rewritten; everything runs
under a 5 s `lock_timeout`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sb37_site_offering_options"
down_revision: str | Sequence[str] | None = "sb36_site_buyer_accounts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "offering_variants"
MAX_PRICE = 10_000_000_000


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    tables = _tables()
    if "offerings" in tables and "option_names" not in _columns("offerings"):
        op.add_column("offerings", sa.Column("option_names", sa.JSON(), nullable=True))
    if TABLE not in tables and {"offerings", "offering_images"} <= tables:
        op.create_table(
            TABLE,
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "tenant_id",
                sa.Uuid(),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "offering_id",
                sa.Uuid(),
                sa.ForeignKey("offerings.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("value1", sa.String(40), nullable=False),
            sa.Column("value2", sa.String(40), nullable=False, server_default=""),
            sa.Column("price", sa.BigInteger(), nullable=False),
            sa.Column("stock", sa.Integer(), nullable=True),
            sa.Column(
                "image_id",
                sa.Uuid(),
                sa.ForeignKey("offering_images.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.UniqueConstraint(
                "offering_id", "value1", "value2", name="uq_offering_variants_values"
            ),
            sa.CheckConstraint(
                f"price > 0 AND price <= {MAX_PRICE}", name="ck_offering_variants_price"
            ),
            sa.CheckConstraint("stock IS NULL OR stock >= 0", name="ck_offering_variants_stock"),
        )
        for column in ("tenant_id", "offering_id", "image_id"):
            op.create_index(f"ix_{TABLE}_{column}", TABLE, [column])
    if "site_orders" in tables and "oversold" not in _columns("site_orders"):
        op.add_column(
            "site_orders",
            sa.Column("oversold", sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    tables = _tables()
    if "site_orders" in tables and "oversold" in _columns("site_orders"):
        op.drop_column("site_orders", "oversold")
    if TABLE in tables:
        op.drop_table(TABLE)
    if "offerings" in tables and "option_names" in _columns("offerings"):
        op.drop_column("offerings", "option_names")
