"""Chat-first Site Builder: threads, messages, project brief, picture jobs and plan allowances

Revision ID: sb27_site_chat
Revises: sb28_site_commerce
Create Date: 2026-12-21

Docs: docs/sop/site-chat-api.md.

* New tables `site_threads`, `site_messages`, `site_briefs` (all tenant-scoped, ON DELETE CASCADE from
  the site and the tenant). `site_messages.text` is encrypted by the application.
* `site_versions.message_id` (added by sb26 without a foreign key) gets its FK to `site_messages`
  (ON DELETE SET NULL). The immutability trigger does not read `message_id`, so this stays valid.
* `site_generation_jobs.kind` accepts `image` (an AI picture) and `site_assets.source` accepts
  `generated`: both CHECK constraints are replaced.
* `subscription_plans` and `tenant_capabilities` gain `max_site_credits_per_month` and
  `max_site_ai_images_per_month` (nullable INTEGER, NULL = unlimited), backfilled from frozen
  PROVISIONAL numbers (the owner sets the real allowances after the model comparison); a tenant on a
  tier with no plan row is closed to 0 unless an admin override names the field.

Idempotent (each step checks first) and reversible. The downgrade is LOSSY: it deletes the picture
jobs and generated assets (they cannot exist under the old constraints) and the three chat tables.
Locking: new tables and nullable columns are metadata-only; the CHECK swaps and the FK scan small tables
(`site_generation_jobs`, `site_assets`, `site_versions`) under a 5 s lock_timeout.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb27_site_chat"
down_revision: str | Sequence[str] | None = "sb28_site_commerce"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("subscription_plans", "tenant_capabilities")
INT_COLUMNS = ("max_site_credits_per_month", "max_site_ai_images_per_month")
MESSAGE_FK = "fk_site_versions_message"

# Frozen point-in-time PROVISIONAL values: tier -> (credits per month, AI pictures per month).
LIMITS: dict[str, tuple[int | None, int | None]] = {
    "free": (100, 0),
    "trial": (200, 2),
    "lite": (500, 10),
    "professional": (2000, 40),
    "growth": (6000, 150),
    "enterprise": (None, None),
}


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _checks(bind, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_check_constraints(table)}


def _swap_check(bind, table: str, name: str, expression: str) -> None:
    if name in _checks(bind, table):
        op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, expression)


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    have = _tables(bind)

    if "site_threads" not in have:
        op.create_table(
            "site_threads",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "site_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("sites.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "tenant_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("title", sa.String(80), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_site_threads_site_created", "site_threads", ["site_id", "created_at"])
        op.create_index("ix_site_threads_tenant_id", "site_threads", ["tenant_id"])

    if "site_messages" not in have:
        op.create_table(
            "site_messages",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "thread_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("site_threads.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "tenant_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("role", sa.String(20), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("selected", postgresql.JSONB(none_as_null=True), nullable=True),
            sa.Column(
                "version_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("site_versions.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "job_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("site_generation_jobs.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("error_code", sa.String(60), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(_in("role", ("user", "assistant")), name="ck_site_messages_role"),
        )
        op.create_index(
            "ix_site_messages_thread_created", "site_messages", ["thread_id", "created_at"]
        )
        op.create_index("ix_site_messages_job", "site_messages", ["job_id"])
        op.create_index("ix_site_messages_tenant_id", "site_messages", ["tenant_id"])

    if "site_briefs" not in have:
        op.create_table(
            "site_briefs",
            sa.Column(
                "site_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("sites.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column(
                "tenant_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_site_briefs_tenant_id", "site_briefs", ["tenant_id"])

    fks = {fk["name"] for fk in sa.inspect(bind).get_foreign_keys("site_versions")}
    if MESSAGE_FK not in fks:
        # A message id written before this FK existed would block it; sb26 filled none.
        op.execute(
            "UPDATE site_versions SET message_id = NULL WHERE message_id IS NOT NULL AND message_id "
            "NOT IN (SELECT id FROM site_messages)"
        )
        op.create_foreign_key(
            MESSAGE_FK,
            "site_versions",
            "site_messages",
            ["message_id"],
            ["id"],
            ondelete="SET NULL",
        )

    _swap_check(
        bind,
        "site_generation_jobs",
        "ck_site_jobs_kind",
        _in("kind", ("generate", "edit", "qa", "image")),
    )
    _swap_check(
        bind,
        "site_assets",
        "ck_site_assets_source",
        _in("source", ("upload", "offering", "illustration", "generated")),
    )

    for table in TABLES:
        existing = _columns(bind, table)
        for col in INT_COLUMNS:
            if col not in existing:
                op.add_column(table, sa.Column(col, sa.Integer(), nullable=True))

    for tier, (credits, images) in LIMITS.items():
        # Only a plan row still on the defaults (both NULL) is filled, so a row an admin edited, or a
        # second run, is left alone.
        bind.execute(
            sa.text(
                "UPDATE subscription_plans SET max_site_credits_per_month = :c, "
                "max_site_ai_images_per_month = :i WHERE tier = :t "
                "AND max_site_credits_per_month IS NULL AND max_site_ai_images_per_month IS NULL"
            ),
            {"c": credits, "i": images, "t": tier},
        )

    tc = sa.table(
        "tenant_capabilities",
        sa.column("tenant_id"),
        sa.column("override_flags"),
        *[sa.column(f) for f in INT_COLUMNS],
    )
    tenants = sa.table("tenants", sa.column("id"), sa.column("subscription_tier"))
    plans = sa.table("subscription_plans", sa.column("tier"), *[sa.column(f) for f in INT_COLUMNS])
    flags = sa.cast(tc.c.override_flags, postgresql.JSONB)
    has_plan = sa.select(plans.c.tier).where(plans.c.tier == tenants.c.subscription_tier).exists()
    for field in INT_COLUMNS:
        overridden = sa.func.coalesce(
            sa.and_(
                sa.func.jsonb_typeof(flags) == "object",
                sa.func.jsonb_exists(flags, field),
            ),
            sa.false(),
        )
        bind.execute(
            sa.update(tc)
            .where(
                tc.c.tenant_id == tenants.c.id,
                plans.c.tier == tenants.c.subscription_tier,
                sa.not_(overridden),
            )
            .values({field: plans.c[field]})
        )
        # No plan row for the tier: closed (0), never NULL (= unlimited), unless an admin set it.
        bind.execute(
            sa.update(tc)
            .where(tc.c.tenant_id == tenants.c.id, sa.not_(has_plan), sa.not_(overridden))
            .values({field: 0})
        )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    for table in reversed(TABLES):
        existing = _columns(bind, table)
        for col in INT_COLUMNS:
            if col in existing:
                op.drop_column(table, col)

    # LOSSY: rows the old constraints would refuse cannot be kept.
    op.execute("DELETE FROM site_generation_jobs WHERE kind = 'image'")
    op.execute("DELETE FROM site_assets WHERE source = 'generated'")
    _swap_check(
        bind, "site_generation_jobs", "ck_site_jobs_kind", _in("kind", ("generate", "edit", "qa"))
    )
    _swap_check(
        bind,
        "site_assets",
        "ck_site_assets_source",
        _in("source", ("upload", "offering", "illustration")),
    )

    fks = {fk["name"] for fk in sa.inspect(bind).get_foreign_keys("site_versions")}
    if MESSAGE_FK in fks:
        op.drop_constraint(MESSAGE_FK, "site_versions", type_="foreignkey")

    have = _tables(bind)
    for table in ("site_briefs", "site_messages", "site_threads"):
        if table in have:
            op.drop_table(table)
