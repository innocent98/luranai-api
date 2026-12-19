"""Site Builder collections: site_collections (form definitions) and site_entries (visitor data)

Revision ID: sb22_site_collections
Revises: sb21_site_public_api
Create Date: 2026-12-19

Docs: luran-sites docs/public-api.md section 4 and docs/sop/site_builder_collections.md.

Two NEW tables, no existing table is touched:

* `site_collections`: one form per row (fields as JSONB, retention days). Unique (site_id, key). Retention is bounded 7..3650 days by a CHECK.
* `site_entries`: visitor submissions. `payload` and `note` are Fernet-encrypted TEXT (customer PII);
  the visitor's address is only ever stored as a keyed hash. A partial unique index on
  (collection_id, idempotency_hash) makes a retried submit land on the same row.

Every row carries `tenant_id` (ON DELETE CASCADE) so account deletion removes the data. Idempotent
(skips what exists) and reversible: the downgrade drops both tables, which DELETES every stored entry,
so export first if you need them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb22_site_collections"
down_revision: str | Sequence[str] | None = "sb21_site_public_api"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json():
    return postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    tables = set(sa.inspect(bind).get_table_names())

    if "site_collections" not in tables:
        op.create_table(
            "site_collections",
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
            sa.Column("key", sa.String(40), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False, server_default="form"),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("submit_label", sa.String(40), nullable=False),
            sa.Column("success_message", sa.String(240), nullable=False),
            sa.Column("fields", _json(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
            sa.Column("retention_days", sa.Integer(), nullable=False, server_default="365"),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.Column(
                "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.UniqueConstraint("site_id", "key", name="uq_site_collections_site_key"),
            sa.CheckConstraint(
                "retention_days >= 7 AND retention_days <= 3650", name="ck_site_coll_retention"
            ),
            sa.CheckConstraint("kind IN ('form','order')", name="ck_site_collections_kind"),
            sa.CheckConstraint("status IN ('active','archived')", name="ck_site_collections_status"),
        )
        op.create_index("ix_site_collections_tenant_id", "site_collections", ["tenant_id"])
        op.create_index("ix_site_collections_site_id", "site_collections", ["site_id"])
        op.create_index(
            "ix_site_collections_tenant_site", "site_collections", ["tenant_id", "site_id"]
        )

    if "site_entries" not in tables:
        op.create_table(
            "site_entries",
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
            sa.Column(
                "collection_id",
                sa.Uuid(),
                sa.ForeignKey("site_collections.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("payload", sa.Text(), nullable=False),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="new"),
            sa.Column("source", sa.String(20), nullable=False, server_default="form"),
            sa.Column("page", sa.String(200), nullable=True),
            sa.Column("ip_hash", sa.String(64), nullable=True),
            sa.Column("idempotency_hash", sa.String(64), nullable=True),
            sa.Column("spam_score", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_test", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.CheckConstraint(
                "status IN ('new','read','in_progress','done','spam','archived')",
                name="ck_site_entries_status",
            ),
            sa.CheckConstraint(
                "source IN ('form','whatsapp','manual')", name="ck_site_entries_source"
            ),
        )
        op.create_index("ix_site_entries_tenant_id", "site_entries", ["tenant_id"])
        op.create_index("ix_site_entries_site_id", "site_entries", ["site_id"])
        op.create_index(
            "ix_site_entries_inbox",
            "site_entries",
            ["tenant_id", "site_id", "status", "created_at"],
        )
        op.create_index(
            "ix_site_entries_collection_created", "site_entries", ["collection_id", "created_at"]
        )
        op.create_index("ix_site_entries_expires", "site_entries", ["expires_at"])
        op.create_index(
            "uq_site_entries_idempotency",
            "site_entries",
            ["collection_id", "idempotency_hash"],
            unique=True,
            postgresql_where=sa.text("idempotency_hash IS NOT NULL"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "site_entries" in tables:
        op.drop_table("site_entries")  # drops its indexes with it
    if "site_collections" in tables:
        op.drop_table("site_collections")
