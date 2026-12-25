"""A published site's address can change: redirect aliases and the change ledger

Revision ID: sb32_site_address_alias
Revises: sb31_site_stock_photos
Create Date: 2026-12-25

Docs: docs/sop/site-builder-address-rename.md.

* `site_slug_aliases`: a renamed published site's previous address, kept as a redirect until
  `expires_at`. The slug is unique across tenants (nobody else can claim an address that still redirects).
* `site_address_changes`: one row per rename (old and new address, who, when); also the rename rate limit.

Idempotent (each table and index is checked first, so a create_all() database runs it cleanly) and
reversible. The downgrade is LOSSY: it drops both tables, so every old address stops redirecting and the
history is gone. Locking: two new tables, nothing existing is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sb32_site_address_alias"
down_revision: str | Sequence[str] | None = "sb31_site_stock_photos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _indexes(bind, table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(bind).get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    if "site_slug_aliases" not in _tables(bind):
        op.create_table(
            "site_slug_aliases",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("slug", sa.String(40), nullable=False),
            sa.Column(
                "site_id", sa.Uuid(), sa.ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
            ),
            sa.Column(
                "tenant_id",
                sa.Uuid(),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("slug = lower(slug)", name="ck_site_slug_aliases_lower"),
        )
    have = _indexes(bind, "site_slug_aliases")
    if "ix_site_slug_aliases_slug" not in have:
        op.create_index("ix_site_slug_aliases_slug", "site_slug_aliases", ["slug"], unique=True)
    if "ix_site_slug_aliases_site" not in have:
        op.create_index("ix_site_slug_aliases_site", "site_slug_aliases", ["site_id"])
    if "ix_site_slug_aliases_tenant_id" not in have:
        op.create_index("ix_site_slug_aliases_tenant_id", "site_slug_aliases", ["tenant_id"])

    if "site_address_changes" not in _tables(bind):
        op.create_table(
            "site_address_changes",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "site_id", sa.Uuid(), sa.ForeignKey("sites.id", ondelete="SET NULL"), nullable=True
            ),
            sa.Column(
                "tenant_id",
                sa.Uuid(),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("old_slug", sa.String(40), nullable=False),
            sa.Column("new_slug", sa.String(40), nullable=False),
            sa.Column(
                "changed_by_user_id",
                sa.Uuid(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("was_published", sa.Boolean(), server_default="false", nullable=False),
            sa.Column(
                "changed_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
    have = _indexes(bind, "site_address_changes")
    if "ix_site_address_changes_site_time" not in have:
        op.create_index(
            "ix_site_address_changes_site_time", "site_address_changes", ["site_id", "changed_at"]
        )
    if "ix_site_address_changes_tenant_id" not in have:
        op.create_index("ix_site_address_changes_tenant_id", "site_address_changes", ["tenant_id"])


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table in ("site_address_changes", "site_slug_aliases"):
        if table in _tables(bind):
            op.drop_table(table)
