"""Free stock photos on a site: the `stock` asset source and the photographer's credit

Revision ID: sb31_site_stock_photos
Revises: sb30_tenant_business_address
Create Date: 2026-12-25

Docs: docs/sop/site-builder-pictures-edit-stock.md.

* `site_assets.source` accepts `stock` (the CHECK constraint is replaced).
* `site_assets.credit` (nullable JSONB): provider, photographer, photographer link and photo page of a
  stock photo. No backfill: every existing asset has no credit.

Idempotent (each step checks first) and reversible. The downgrade is LOSSY for stock rows only: it deletes
the stock assets (the old constraint would refuse them) before it restores the old constraint and drops the
column. A bundle slot that pointed at one then shows the designed fallback art. Locking: the nullable column
is metadata-only; the CHECK swap scans the small `site_assets` table under a 5 s lock_timeout.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb31_site_stock_photos"
down_revision: str | Sequence[str] | None = "sb30_tenant_business_address"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECK = "ck_site_assets_source"
NEW = ("upload", "offering", "illustration", "generated", "stock")
OLD = ("upload", "offering", "illustration", "generated")


def _expr(values: Sequence[str]) -> str:
    return f"source IN ({', '.join(repr(v) for v in values)})"


def _swap(bind, values: Sequence[str]) -> None:
    names = {c["name"] for c in sa.inspect(bind).get_check_constraints("site_assets")}
    if CHECK in names:
        op.drop_constraint(CHECK, "site_assets", type_="check")
    op.create_check_constraint(CHECK, "site_assets", _expr(values))


def _has_credit(bind) -> bool:
    return "credit" in {c["name"] for c in sa.inspect(bind).get_columns("site_assets")}


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    if not _has_credit(bind):
        op.add_column("site_assets", sa.Column("credit", postgresql.JSONB(), nullable=True))
    _swap(bind, NEW)


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DELETE FROM site_assets WHERE source = 'stock'")
    _swap(bind, OLD)
    if _has_credit(bind):
        op.drop_column("site_assets", "credit")
