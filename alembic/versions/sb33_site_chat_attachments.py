"""Pictures the owner attaches in the site chat (private, stored in the database)

Revision ID: sb33_site_chat_attachments
Revises: sb32_site_address_alias
Create Date: 2026-12-25

Docs: docs/sop/site-builder-chat-image-input.md.

* New table `site_chat_attachments`: the cleaned bytes of a picture the owner attached to a chat message
  (`data`), its type and size, the tenant, the user, the project once the message is sent (`site_id`,
  `message_id`; both NULL while the picture is only uploaded). Tenant and site delete cascade; deleting the
  message only unlinks (SET NULL), so the cleanup sweep can reap it.

Idempotent (the table and its indexes are checked first) and reversible. The downgrade is LOSSY: it drops
the table and every attached picture with it. Locking: a new table, nothing existing is rewritten.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb33_site_chat_attachments"
down_revision: str | Sequence[str] | None = "sb32_site_address_alias"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "site_chat_attachments"


def _indexes(bind) -> set[str]:
    return {i["name"] for i in sa.inspect(bind).get_indexes(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    if TABLE not in sa.inspect(bind).get_table_names():
        op.create_table(
            TABLE,
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "tenant_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "user_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "site_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("sites.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "message_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("site_messages.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("content_type", sa.String(20), nullable=False),
            sa.Column("width", sa.Integer(), nullable=False),
            sa.Column("height", sa.Integer(), nullable=False),
            sa.Column("size", sa.Integer(), nullable=False),
            sa.Column("data", sa.LargeBinary(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
    have = _indexes(bind)
    if "ix_site_chat_attachments_tenant" not in have:
        op.create_index("ix_site_chat_attachments_tenant", TABLE, ["tenant_id", "created_at"])
    if "ix_site_chat_attachments_message" not in have:
        op.create_index("ix_site_chat_attachments_message", TABLE, ["message_id"])


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    if TABLE in sa.inspect(bind).get_table_names():
        op.drop_table(TABLE)
