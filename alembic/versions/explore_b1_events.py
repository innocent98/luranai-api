"""Explore B1: explore_events table (impressions, taps and similar signals)

Revision ID: explore_b1_events
Revises: kbw11_kb_writer_usage
Create Date: 2026-11-12

* New table `explore_events`. It alters no existing table, so the CD backfills are unaffected.
* FKs are inline and all CASCADE: `customer_user_id` (NOT NULL), `tenant_id` and `post_id` (NULL
  for page-level events).
* Indexes: `ix_explore_events_customer_created` (customer_user_id, created_at DESC),
  `ix_explore_events_tenant_created`, partial `ix_explore_events_post_type` (post_id IS NOT NULL),
  `ix_explore_events_created_at`, and the partial unique `uq_explore_events_impression_hour`
  (event_type = 'impression') that makes an impression idempotent per customer, subject, surface
  and hour while taps are unrestricted. `ix_explore_events_id` mirrors the model's UUIDMixin
  (the project convention, see kbw11).

Idempotent (each create checks first: databases built by create_all drift) and reversible (the
downgrade drops the indexes, then the table). No data steps and no app imports.

The downgrade is LOSSY: it drops every recorded Explore event. Take a pg_dump of the table first if
the data matters.

Locking: only new objects are created on an empty table; the FKs take SHARE ROW EXCLUSIVE on
customer_users, tenants and tenant_channel_posts for milliseconds. `SET LOCAL lock_timeout = '5s'`
lasts for the whole alembic transaction: if a long transaction blocks an FK, the migration rolls
back cleanly instead of queueing behind it and stalling reads. Deploy off-peak.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "explore_b1_events"
down_revision: str | Sequence[str] | None = "kbw11_kb_writer_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "explore_events"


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
                "customer_user_id",
                sa.Uuid(),
                sa.ForeignKey("customer_users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "tenant_id",
                sa.Uuid(),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "post_id",
                sa.Uuid(),
                sa.ForeignKey("tenant_channel_posts.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column("subject_id", sa.Uuid(), nullable=True),
            sa.Column("event_type", sa.String(16), nullable=False),
            sa.Column("subject_type", sa.String(16), nullable=False),
            sa.Column("surface", sa.String(24), nullable=False),
            sa.Column("position", sa.SmallInteger(), nullable=True),
            sa.Column("method", sa.String(8), nullable=True),
            sa.Column("ranking_variant", sa.String(16), nullable=False),
            sa.Column("occurred_hour", sa.DateTime(timezone=True), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("id"),
        )

    existing = _indexes(bind, TABLE)
    if "ix_explore_events_id" not in existing:
        op.create_index("ix_explore_events_id", TABLE, ["id"])
    if "ix_explore_events_customer_created" not in existing:
        op.create_index(
            "ix_explore_events_customer_created",
            TABLE,
            ["customer_user_id", sa.text("created_at DESC")],
        )
    if "ix_explore_events_tenant_created" not in existing:
        op.create_index("ix_explore_events_tenant_created", TABLE, ["tenant_id", "created_at"])
    if "ix_explore_events_post_type" not in existing:
        op.create_index(
            "ix_explore_events_post_type",
            TABLE,
            ["post_id", "event_type"],
            postgresql_where=sa.text("post_id IS NOT NULL"),
        )
    if "ix_explore_events_created_at" not in existing:
        op.create_index("ix_explore_events_created_at", TABLE, ["created_at"])
    if "uq_explore_events_impression_hour" not in existing:
        op.create_index(
            "uq_explore_events_impression_hour",
            TABLE,
            ["customer_user_id", "subject_type", "subject_id", "surface", "occurred_hour"],
            unique=True,
            postgresql_where=sa.text("event_type = 'impression'"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    if TABLE not in _tables(bind):
        return
    existing = _indexes(bind, TABLE)
    for name in (
        "uq_explore_events_impression_hour",
        "ix_explore_events_created_at",
        "ix_explore_events_post_type",
        "ix_explore_events_tenant_created",
        "ix_explore_events_customer_created",
        "ix_explore_events_id",
    ):
        if name in existing:
            op.drop_index(name, table_name=TABLE)
    op.drop_table(TABLE)
