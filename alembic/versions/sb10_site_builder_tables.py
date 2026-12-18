"""Site Builder core tables: sites, site_versions, site_domains, site_assets, site_generation_jobs, site_reports, site_retired_slugs, site_pending_asset_deletions

Revision ID: sb10_site_builder_tables
Revises: fr10_free_tier
Create Date: 2026-12-18

Docs: docs/superpowers/specs/2026-12-18-site-builder-design.md (section 4).

* Eight new tables, six of them tenant-scoped (the other two, `site_retired_slugs` and
  `site_pending_asset_deletions`, must outlive a tenant, so they carry no tenant FK) (`tenant_id` FK to tenants, ON DELETE CASCADE). Enum-typed
  columns are VARCHAR guarded by named CHECK constraints.
* `sites` and `site_versions` reference each other: `site_versions.site_id` is created with the
  table, the two pointers on `sites` (`draft_version_id`, `published_version_id`, ON DELETE SET
  NULL) are added afterwards.
* `site_versions` rows are immutable. A BEFORE UPDATE trigger rejects any change to the spec or
  its provenance; the only allowed change is `author_user_id` / `parent_version_id` becoming NULL,
  because that is what `ON DELETE SET NULL` does when a user or an older version is deleted.
* Slugs and hostnames are unique platform-wide and must be lower-case (CHECK), so a plain unique
  index is case-safe.
* `site_generation_jobs` is the job table and the credits ledger. `site_id` is SET NULL on delete:
  the ledger outlives the site. `(tenant_id, idempotency_key)` is unique where a key was sent.

Idempotent (every create checks first) and reversible: the downgrade drops the trigger, the
function, the pointers and the six tables. It is LOSSY (all site data is dropped); take a backup
first if any real site exists.

Locking: only new tables and one new function, so no existing table is locked.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb10_site_builder_tables"
down_revision: str | Sequence[str] | None = "fr10_free_tier"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "site_pending_asset_deletions",
    "site_retired_slugs",
    "site_reports",
    "site_generation_jobs",
    "site_assets",
    "site_domains",
    "site_versions",
    "sites",
)

TRIGGER_FN = """
CREATE OR REPLACE FUNCTION site_versions_immutable() RETURNS trigger AS $$
BEGIN
    IF NEW.site_id IS DISTINCT FROM OLD.site_id
       OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
       OR NEW.version_no IS DISTINCT FROM OLD.version_no
       OR NEW.spec IS DISTINCT FROM OLD.spec
       OR NEW.schema_version IS DISTINCT FROM OLD.schema_version
       OR NEW.spec_bytes IS DISTINCT FROM OLD.spec_bytes
       OR NEW.author_type IS DISTINCT FROM OLD.author_type
       OR NEW.source IS DISTINCT FROM OLD.source
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR (NEW.author_user_id IS DISTINCT FROM OLD.author_user_id AND NEW.author_user_id IS NOT NULL)
       OR (NEW.parent_version_id IS DISTINCT FROM OLD.parent_version_id
           AND NEW.parent_version_id IS NOT NULL)
    THEN
        RAISE EXCEPTION 'site_versions rows are immutable' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _uuid() -> postgresql.UUID:
    return postgresql.UUID(as_uuid=True)


def _spec_json():
    return postgresql.JSONB()


def _ts(name: str, *, nullable: bool = False, default: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.func.now() if default else None,
        nullable=nullable,
    )


def _tenant_fk() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE")


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())

    if "sites" not in existing:
        op.create_table(
            "sites",
            sa.Column("id", _uuid(), nullable=False),
            sa.Column("tenant_id", _uuid(), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("slug", sa.String(40), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
            sa.Column("blueprint", sa.String(40), nullable=True),
            sa.Column("draft_version_id", _uuid(), nullable=True),
            sa.Column("published_version_id", _uuid(), nullable=True),
            sa.Column("last_version_no", sa.Integer(), nullable=False, server_default="0"),
            _ts("published_at", nullable=True),
            _ts("suspended_at", nullable=True),
            sa.Column("suspended_reason", sa.String(240), nullable=True),
            sa.Column("created_by_user_id", _uuid(), nullable=True),
            _ts("created_at", default=True),
            _ts("updated_at", default=True),
            sa.PrimaryKeyConstraint("id"),
            _tenant_fk(),
            sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.CheckConstraint("slug = lower(slug)", name="ck_sites_slug_lower"),
            sa.CheckConstraint(
                "length(slug) >= 3 AND length(slug) <= 40", name="ck_sites_slug_length"
            ),
            sa.CheckConstraint(
                _in("status", ("draft", "published", "suspended")), name="ck_sites_status"
            ),
        )
        op.create_index("ix_sites_id", "sites", ["id"])
        op.create_index("ix_sites_tenant_id", "sites", ["tenant_id"])
        op.create_index("ix_sites_tenant_status", "sites", ["tenant_id", "status"])
        op.create_index("ix_sites_slug", "sites", ["slug"], unique=True)

    if "site_versions" not in existing:
        op.create_table(
            "site_versions",
            sa.Column("id", _uuid(), nullable=False),
            sa.Column("site_id", _uuid(), nullable=False),
            sa.Column("tenant_id", _uuid(), nullable=False),
            sa.Column("version_no", sa.Integer(), nullable=False),
            sa.Column("spec", _spec_json(), nullable=False),
            sa.Column("schema_version", sa.Integer(), nullable=False),
            sa.Column("spec_bytes", sa.Integer(), nullable=False),
            sa.Column("author_type", sa.String(20), nullable=False),
            sa.Column("author_user_id", _uuid(), nullable=True),
            sa.Column("source", sa.String(20), nullable=False),
            sa.Column("parent_version_id", _uuid(), nullable=True),
            sa.Column("note", sa.String(240), nullable=True),
            sa.Column("summary", sa.Text(), nullable=True),
            _ts("created_at", default=True),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="CASCADE"),
            _tenant_fk(),
            sa.ForeignKeyConstraint(["author_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(
                ["parent_version_id"], ["site_versions.id"], ondelete="SET NULL"
            ),
            sa.UniqueConstraint("site_id", "version_no", name="uq_site_versions_site_no"),
            sa.CheckConstraint(
                _in("author_type", ("user", "ai", "system")), name="ck_site_versions_author"
            ),
            sa.CheckConstraint(
                _in("source", ("generate", "edit", "direct", "restore", "import")),
                name="ck_site_versions_source",
            ),
        )
        op.create_index("ix_site_versions_id", "site_versions", ["id"])
        op.create_index("ix_site_versions_site_id", "site_versions", ["site_id"])
        op.create_index("ix_site_versions_tenant_id", "site_versions", ["tenant_id"])
        op.create_index("ix_site_versions_site_created", "site_versions", ["site_id", "created_at"])

    # The pointers on sites (created after site_versions exists).
    fks = {fk["name"] for fk in sa.inspect(bind).get_foreign_keys("sites")}
    for name, column in (
        ("fk_sites_draft_version", "draft_version_id"),
        ("fk_sites_published_version", "published_version_id"),
    ):
        if name not in fks:
            op.create_foreign_key(
                name, "sites", "site_versions", [column], ["id"], ondelete="SET NULL"
            )

    op.execute(TRIGGER_FN)
    triggers = {
        r[0]
        for r in bind.execute(
            sa.text("SELECT tgname FROM pg_trigger WHERE tgrelid = 'site_versions'::regclass")
        )
    }
    if "trg_site_versions_immutable" not in triggers:
        op.execute(
            "CREATE TRIGGER trg_site_versions_immutable BEFORE UPDATE ON site_versions "
            "FOR EACH ROW EXECUTE FUNCTION site_versions_immutable()"
        )

    if "site_domains" not in existing:
        op.create_table(
            "site_domains",
            sa.Column("id", _uuid(), nullable=False),
            sa.Column("site_id", _uuid(), nullable=False),
            sa.Column("tenant_id", _uuid(), nullable=False),
            sa.Column("hostname", sa.String(253), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("is_primary", sa.Boolean(), nullable=False, server_default="false"),
            sa.Column("verification_token", sa.String(64), nullable=True),
            _ts("verified_at", nullable=True),
            sa.Column("tls_status", sa.String(20), nullable=False, server_default="none"),
            _ts("last_checked_at", nullable=True),
            sa.Column("failure_reason", sa.String(240), nullable=True),
            _ts("created_at", default=True),
            _ts("updated_at", default=True),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="CASCADE"),
            _tenant_fk(),
            sa.CheckConstraint("hostname = lower(hostname)", name="ck_site_domains_lower"),
            sa.CheckConstraint(_in("kind", ("subdomain", "custom")), name="ck_site_domains_kind"),
            sa.CheckConstraint(
                _in("status", ("pending", "verified", "active", "failed")),
                name="ck_site_domains_status",
            ),
        )
        op.create_index("ix_site_domains_id", "site_domains", ["id"])
        op.create_index("ix_site_domains_tenant_id", "site_domains", ["tenant_id"])
        op.create_index("ix_site_domains_hostname", "site_domains", ["hostname"], unique=True)
        op.create_index("ix_site_domains_site", "site_domains", ["site_id"])

    if "site_retired_slugs" not in existing:
        # No FK to tenants on purpose: a retired address stays reserved after its tenant is gone.
        # reserved_until NULL = reserved for good (the address was published at some point).
        op.create_table(
            "site_retired_slugs",
            sa.Column("id", _uuid(), nullable=False),
            sa.Column("slug", sa.String(40), nullable=False),
            sa.Column("former_tenant_id", _uuid(), nullable=False),
            sa.Column("ever_published", sa.Boolean(), nullable=False, server_default="false"),
            _ts("retired_at", default=True),
            _ts("reserved_until", nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.CheckConstraint("slug = lower(slug)", name="ck_site_retired_slugs_lower"),
        )
        op.create_index("ix_site_retired_slugs_id", "site_retired_slugs", ["id"])
        op.create_index("ix_site_retired_slugs_slug", "site_retired_slugs", ["slug"], unique=True)

    if "site_pending_asset_deletions" not in existing:
        op.create_table(
            "site_pending_asset_deletions",
            sa.Column("id", _uuid(), nullable=False),
            sa.Column("public_id", sa.String(255), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            _ts("created_at", default=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_site_pending_asset_deletions_id", "site_pending_asset_deletions", ["id"])
        op.create_index(
            "ix_site_pending_asset_deletions_public_id",
            "site_pending_asset_deletions",
            ["public_id"],
            unique=True,
        )

    if "site_assets" not in existing:
        op.create_table(
            "site_assets",
            sa.Column("id", _uuid(), nullable=False),
            sa.Column("site_id", _uuid(), nullable=False),
            sa.Column("tenant_id", _uuid(), nullable=False),
            sa.Column("source", sa.String(20), nullable=False),
            sa.Column("url", sa.Text(), nullable=False),
            sa.Column("cloudinary_public_id", sa.String(255), nullable=True),
            sa.Column("alt", sa.String(300), nullable=True),
            sa.Column("width", sa.Integer(), nullable=True),
            sa.Column("height", sa.Integer(), nullable=True),
            sa.Column("bytes", sa.BigInteger(), nullable=True),
            _ts("created_at", default=True),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="CASCADE"),
            _tenant_fk(),
            sa.CheckConstraint(
                _in("source", ("upload", "offering", "illustration")),
                name="ck_site_assets_source",
            ),
        )
        op.create_index("ix_site_assets_id", "site_assets", ["id"])
        op.create_index("ix_site_assets_tenant_id", "site_assets", ["tenant_id"])
        op.create_index("ix_site_assets_site", "site_assets", ["site_id"])

    if "site_generation_jobs" not in existing:
        op.create_table(
            "site_generation_jobs",
            sa.Column("id", _uuid(), nullable=False),
            sa.Column("tenant_id", _uuid(), nullable=False),
            sa.Column("site_id", _uuid(), nullable=True),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
            sa.Column("idempotency_key", sa.String(80), nullable=True),
            sa.Column("requested_by_user_id", _uuid(), nullable=True),
            sa.Column("provider", sa.String(30), nullable=True),
            sa.Column("model", sa.String(80), nullable=True),
            sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("reasoning_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
            sa.Column("latency_ms", sa.Integer(), nullable=True),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_code", sa.String(60), nullable=True),
            sa.Column("error_message", sa.String(500), nullable=True),
            sa.Column("request", _spec_json(), nullable=True),
            sa.Column("result_version_id", _uuid(), nullable=True),
            _ts("created_at", default=True),
            _ts("started_at", nullable=True),
            _ts("finished_at", nullable=True),
            sa.PrimaryKeyConstraint("id"),
            _tenant_fk(),
            sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(
                ["result_version_id"], ["site_versions.id"], ondelete="SET NULL"
            ),
            sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_site_jobs_tenant_idem"),
            sa.CheckConstraint(_in("kind", ("generate", "edit", "qa")), name="ck_site_jobs_kind"),
            sa.CheckConstraint(
                _in("status", ("queued", "running", "succeeded", "failed", "canceled")),
                name="ck_site_jobs_status",
            ),
            sa.CheckConstraint(
                "input_tokens >= 0 AND output_tokens >= 0 AND reasoning_tokens >= 0 "
                "AND cost_usd >= 0",
                name="ck_site_jobs_nonnegative",
            ),
        )
        op.create_index("ix_site_generation_jobs_id", "site_generation_jobs", ["id"])
        op.create_index("ix_site_generation_jobs_site_id", "site_generation_jobs", ["site_id"])
        op.create_index(
            "ix_site_jobs_tenant_kind_created",
            "site_generation_jobs",
            ["tenant_id", "kind", "created_at"],
        )
        op.create_index("ix_site_jobs_status", "site_generation_jobs", ["status"])

    if "site_reports" not in existing:
        op.create_table(
            "site_reports",
            sa.Column("id", _uuid(), nullable=False),
            sa.Column("site_id", _uuid(), nullable=False),
            sa.Column("tenant_id", _uuid(), nullable=False),
            sa.Column("reason", sa.String(20), nullable=False),
            sa.Column("details", sa.Text(), nullable=True),
            sa.Column("reporter_ip_hash", sa.String(64), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="open"),
            sa.Column("handled_by_admin_id", _uuid(), nullable=True),
            _ts("handled_at", nullable=True),
            sa.Column("resolution_note", sa.String(500), nullable=True),
            _ts("created_at", default=True),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="CASCADE"),
            _tenant_fk(),
            sa.ForeignKeyConstraint(
                ["handled_by_admin_id"], ["platform_admins.id"], ondelete="SET NULL"
            ),
            sa.CheckConstraint(
                _in("reason", ("phishing", "impersonation", "illegal", "spam", "other")),
                name="ck_site_reports_reason",
            ),
            sa.CheckConstraint(
                _in("status", ("open", "dismissed", "actioned")), name="ck_site_reports_status"
            ),
        )
        op.create_index("ix_site_reports_id", "site_reports", ["id"])
        op.create_index("ix_site_reports_site_id", "site_reports", ["site_id"])
        op.create_index("ix_site_reports_tenant_id", "site_reports", ["tenant_id"])
        op.create_index("ix_site_reports_status_created", "site_reports", ["status", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    if "site_versions" in existing:
        op.execute("DROP TRIGGER IF EXISTS trg_site_versions_immutable ON site_versions")
    op.execute("DROP FUNCTION IF EXISTS site_versions_immutable()")

    if "sites" in existing:
        fks = {fk["name"] for fk in insp.get_foreign_keys("sites")}
        for name in ("fk_sites_draft_version", "fk_sites_published_version"):
            if name in fks:
                op.drop_constraint(name, "sites", type_="foreignkey")

    for table in TABLES:
        if table in existing:
            op.drop_table(table)
