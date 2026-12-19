"""Custom domains: the claim/verification state machine on site_domains and the retired-domain hold

Revision ID: sb25_site_custom_domains
Revises: sb24_site_report_keeps_site
Create Date: 2026-12-19

Docs: docs/sop/site-custom-domains.md, docs/sop/site-custom-domains-tls.md.

`site_domains` (empty in every environment: nothing wrote to it before this change):

* `status` widens to pending_dns | verified | pending_tls | active | failed | removed (the old
  `pending` becomes `pending_dns`). The CHECK constraint is replaced.
* New columns: `is_apex`, `active_at`, `claim_expires_at`, `proof_lost_at`, `removed_at`,
  `check_count`, `failure_code`, `dns_report` (JSON).
* Uniqueness changes shape. A hostname used to be globally unique; now an UNPROVEN claim must not
  block the real owner (otherwise anyone could squat a name they do not control), so:
    - `uq_site_domains_bound_hostname`: unique (hostname) WHERE status IN (verified, pending_tls,
      active): a name is bound to ONE tenant at a time, enforced by the database, race-safe;
    - `uq_site_domains_tenant_hostname_live`: unique (tenant_id, hostname) WHERE status <> 'removed':
      one live claim per tenant and name;
    - `ix_site_domains_hostname` stays as a plain (non-unique) index.

`site_retired_domains` (new): the hold on a served domain after removal, the twin of
`site_retired_slugs` (only the former tenant may claim it again; `abuse_hold` blocks everyone). No FK
to tenants on purpose: the hold must outlive an account deletion.

Idempotent and reversible. The downgrade is LOSSY for tombstones: removed rows are deleted, and where
several unproven claims share a hostname only the most advanced one is kept (the old unique index
needs one row per name). Locking: `site_domains` is small and nothing wrote to it before; the DDL
takes brief ACCESS EXCLUSIVE locks with a 5 s lock_timeout.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb25_site_custom_domains"
down_revision: str | Sequence[str] | None = "sb24_site_report_keeps_site"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_STATUSES = ("pending_dns", "verified", "pending_tls", "active", "failed", "removed")
OLD_STATUSES = ("pending", "verified", "active", "failed")
BOUND = "status IN ('verified', 'pending_tls', 'active')"
LIVE = "status <> 'removed'"

NEW_COLUMNS = (
    ("is_apex", lambda: sa.Column("is_apex", sa.Boolean(), nullable=False, server_default="false")),
    ("active_at", lambda: sa.Column("active_at", sa.DateTime(timezone=True), nullable=True)),
    (
        "claim_expires_at",
        lambda: sa.Column("claim_expires_at", sa.DateTime(timezone=True), nullable=True),
    ),
    (
        "proof_lost_at",
        lambda: sa.Column("proof_lost_at", sa.DateTime(timezone=True), nullable=True),
    ),
    ("removed_at", lambda: sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True)),
    (
        "check_count",
        lambda: sa.Column("check_count", sa.Integer(), nullable=False, server_default="0"),
    ),
    (
        "next_check_at",
        lambda: sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=True),
    ),
    (
        "check_failures",
        lambda: sa.Column("check_failures", sa.Integer(), nullable=False, server_default="0"),
    ),
    ("failure_code", lambda: sa.Column("failure_code", sa.String(40), nullable=True)),
    ("dns_report", lambda: sa.Column("dns_report", postgresql.JSONB(), nullable=True)),
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _columns(bind) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns("site_domains")}


def _indexes(bind, table: str) -> dict[str, dict]:
    return {i["name"]: i for i in sa.inspect(bind).get_indexes(table)}


def _checks(bind) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_check_constraints("site_domains")}


HOSTNAME_SHAPE = "hostname ~ '^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$'"


def _add_hostname_check() -> None:
    """Add the hostname CHECK without scanning under a heavy lock: NOT VALID (new and changed rows
    are checked at once, existing rows are not), tidy the rows that would fail, then VALIDATE (a
    SHARE UPDATE EXCLUSIVE lock: reads and writes carry on). The table is empty in every
    environment today; the tidy-up is for one that is not.

    A name written by hand with stray case, spaces or trailing dots is normalised when that cannot
    collide with another claim; whatever still fails is not a name that could ever have been
    verified or served (the lookups normalise first), so the row is deleted. Both counts are logged.
    """
    op.execute(
        f"ALTER TABLE site_domains ADD CONSTRAINT ck_site_domains_hostname_shape "
        f"CHECK ({HOSTNAME_SHAPE}) NOT VALID"
    )
    bind = op.get_bind()
    fixed = bind.execute(sa.text("""
            UPDATE site_domains d
               SET hostname = lower(regexp_replace(btrim(d.hostname), '\\.+$', ''))
             WHERE d.hostname !~ '^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$'
               AND lower(regexp_replace(btrim(d.hostname), '\\.+$', ''))
                   ~ '^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$'
               AND NOT EXISTS (
                   SELECT 1 FROM site_domains o
                    WHERE o.id <> d.id
                      AND o.hostname = lower(regexp_replace(btrim(d.hostname), '\\.+$', ''))
                      AND (o.tenant_id = d.tenant_id OR o.status IN ('verified','pending_tls','active'))
               )
            """)).rowcount
    dropped = bind.execute(
        sa.text("DELETE FROM site_domains WHERE hostname !~ '^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$'")
    ).rowcount
    if fixed or dropped:
        print(f"sb25: hostnames normalised: {fixed}, unusable rows deleted: {dropped}")
    op.execute("ALTER TABLE site_domains VALIDATE CONSTRAINT ck_site_domains_hostname_shape")


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    # 1) the wider status set; the default moves with the renamed first state
    if "ck_site_domains_status" in _checks(bind):
        op.drop_constraint("ck_site_domains_status", "site_domains", type_="check")
    op.execute("UPDATE site_domains SET status = 'pending_dns' WHERE status = 'pending'")
    op.create_check_constraint(
        "ck_site_domains_status", "site_domains", _in("status", NEW_STATUSES)
    )
    op.alter_column("site_domains", "status", server_default="pending_dns")

    # 2) the new columns
    have = _columns(bind)
    for name, make in NEW_COLUMNS:
        if name not in have:
            op.add_column("site_domains", make())

    # 3) uniqueness: bound names are unique, unproven claims may coexist
    indexes = _indexes(bind, "site_domains")
    old = indexes.get("ix_site_domains_hostname")
    if old is not None and old.get("unique"):
        op.drop_index("ix_site_domains_hostname", table_name="site_domains")
        op.create_index("ix_site_domains_hostname", "site_domains", ["hostname"])
    if "uq_site_domains_bound_hostname" not in indexes:
        op.create_index(
            "uq_site_domains_bound_hostname",
            "site_domains",
            ["hostname"],
            unique=True,
            postgresql_where=sa.text(BOUND),
        )
    if "uq_site_domains_tenant_hostname_live" not in indexes:
        op.create_index(
            "uq_site_domains_tenant_hostname_live",
            "site_domains",
            ["tenant_id", "hostname"],
            unique=True,
            postgresql_where=sa.text(LIVE),
        )

    # 3b) a hostname is a plain lowercase name: no trailing dot, no stray characters
    if "ck_site_domains_hostname_shape" not in _checks(bind):
        _add_hostname_check()
    if "ix_site_domains_next_check" not in indexes:
        op.create_index("ix_site_domains_next_check", "site_domains", ["next_check_at"])

    # 4) the hold on removed, once-served domains
    if "site_retired_domains" not in set(sa.inspect(bind).get_table_names()):
        op.create_table(
            "site_retired_domains",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("hostname", sa.String(253), nullable=False),
            sa.Column("former_tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column(
                "retired_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column("reserved_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("abuse_hold", sa.Boolean(), nullable=False, server_default="false"),
            sa.PrimaryKeyConstraint("id"),
            sa.CheckConstraint("hostname = lower(hostname)", name="ck_site_retired_domains_lower"),
        )
        op.create_index("ix_site_retired_domains_id", "site_retired_domains", ["id"])
        op.create_index(
            "ix_site_retired_domains_hostname", "site_retired_domains", ["hostname"], unique=True
        )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    if "site_retired_domains" in set(sa.inspect(bind).get_table_names()):
        op.drop_table("site_retired_domains")

    # Back to one row per hostname: drop tombstones, then keep only the most advanced claim per name.
    op.execute("DELETE FROM site_domains WHERE status = 'removed'")
    op.execute("""
        DELETE FROM site_domains d USING (
            SELECT id, row_number() OVER (
                PARTITION BY hostname
                ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'pending_tls' THEN 1
                                     WHEN 'verified' THEN 2 ELSE 3 END, created_at, id
            ) AS rn FROM site_domains
        ) ranked WHERE d.id = ranked.id AND ranked.rn > 1
        """)
    indexes = _indexes(bind, "site_domains")
    if "ck_site_domains_hostname_shape" in _checks(bind):
        op.drop_constraint("ck_site_domains_hostname_shape", "site_domains", type_="check")
    for name in (
        "ix_site_domains_next_check",
        "uq_site_domains_tenant_hostname_live",
        "uq_site_domains_bound_hostname",
    ):
        if name in indexes:
            op.drop_index(name, table_name="site_domains")
    op.drop_index("ix_site_domains_hostname", table_name="site_domains")
    op.create_index("ix_site_domains_hostname", "site_domains", ["hostname"], unique=True)

    have = _columns(bind)
    for name, _make in reversed(NEW_COLUMNS):
        if name in have:
            op.drop_column("site_domains", name)

    if "ck_site_domains_status" in _checks(bind):
        op.drop_constraint("ck_site_domains_status", "site_domains", type_="check")
    op.execute("UPDATE site_domains SET status = 'pending' WHERE status = 'pending_dns'")
    op.execute("UPDATE site_domains SET status = 'verified' WHERE status = 'pending_tls'")
    op.create_check_constraint(
        "ck_site_domains_status", "site_domains", _in("status", OLD_STATUSES)
    )
    op.alter_column("site_domains", "status", server_default="pending")
