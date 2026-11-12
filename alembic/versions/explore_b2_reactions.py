"""Explore B2: channel_post_reactions table (one reaction per customer per post)

Revision ID: explore_b2_reactions
Revises: explore_b1_events
Create Date: 2026-11-12

* New table `channel_post_reactions`. It alters no existing table, so the CD backfills are
  unaffected.
* FKs are inline and all CASCADE and NOT NULL: `post_id`, `tenant_id` (denormalised from the post)
  and `customer_user_id`.
* `uq_channel_post_reactions_post_customer` UNIQUE (post_id, customer_user_id) is the upsert target:
  a customer holds at most one reaction per post.
* `ck_channel_post_reactions_type` CHECK limits `reaction_type` to upvote, celebrate, love, neutral,
  downvote. It is created inline with the table, so it is guarded by the table-exists check.
* Indexes: `ix_channel_post_reactions_post_type` (post_id, reaction_type) for per-post counts,
  `ix_channel_post_reactions_customer_updated` (customer_user_id, updated_at) for a customer's
  recent reactions, and `ix_channel_post_reactions_id` mirroring the model's UUIDMixin (the project
  convention, see kbw11).

Idempotent (each create checks first: databases built by create_all drift) and reversible (the
downgrade drops the indexes, then the table). No data steps and no app imports.

The downgrade is LOSSY: it drops every recorded reaction. Take a pg_dump of the table first if the
data matters.

Locking: only new objects are created on an empty table; the FKs take SHARE ROW EXCLUSIVE on
customer_users, tenants and tenant_channel_posts for milliseconds. `SET LOCAL lock_timeout = '5s'`
lasts for the whole alembic transaction: if a long transaction blocks an FK, the migration rolls
back cleanly instead of queueing behind it and stalling reads. Deploy off-peak.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "explore_b2_reactions"
down_revision: str | Sequence[str] | None = "explore_b1_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "channel_post_reactions"


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _indexes(bind, table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(bind).get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    if TABLE not in _tables(bind):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column(
                "post_id",
                sa.Uuid(),
                sa.ForeignKey("tenant_channel_posts.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "tenant_id",
                sa.Uuid(),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "customer_user_id",
                sa.Uuid(),
                sa.ForeignKey("customer_users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("reaction_type", sa.String(16), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "post_id", "customer_user_id", name="uq_channel_post_reactions_post_customer"
            ),
            sa.CheckConstraint(
                "reaction_type IN ('upvote','celebrate','love','neutral','downvote')",
                name="ck_channel_post_reactions_type",
            ),
        )

    existing = _indexes(bind, TABLE)
    if "ix_channel_post_reactions_id" not in existing:
        op.create_index("ix_channel_post_reactions_id", TABLE, ["id"])
    if "ix_channel_post_reactions_post_type" not in existing:
        op.create_index("ix_channel_post_reactions_post_type", TABLE, ["post_id", "reaction_type"])
    if "ix_channel_post_reactions_customer_updated" not in existing:
        op.create_index(
            "ix_channel_post_reactions_customer_updated", TABLE, ["customer_user_id", "updated_at"]
        )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    if TABLE not in _tables(bind):
        return
    existing = _indexes(bind, TABLE)
    for name in (
        "ix_channel_post_reactions_customer_updated",
        "ix_channel_post_reactions_post_type",
        "ix_channel_post_reactions_id",
    ):
        if name in existing:
            op.drop_index(name, table_name=TABLE)
    op.drop_table(TABLE)
