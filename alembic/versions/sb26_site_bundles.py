"""Chat-first Site Builder: store bundles on site_versions

Revision ID: sb26_site_bundles
Revises: sb25_site_custom_domains
Create Date: 2026-12-20

Docs: docs/sop/site-bundles.md.

`site_versions` gains the home of a chat-built site:
  * `bundle` (jsonb, null): the validated bundle. Exactly one of `spec` and `bundle` is set
    (`ck_site_versions_content`), so `spec` becomes nullable; it is dropped with the old path later.
  * `parts_hash` (varchar 64, null): the parts-runtime build a PUBLISHED version loads, pinned at publish.
  * `base_version_id` (uuid, null, FK site_versions ON DELETE SET NULL): the head the edit was made on.
  * `message_id` (uuid, null): the chat message that caused the version; no FK until the chat tables exist.

The immutability trigger is replaced so a stored bundle, its pinned hash and its base can never
change (a base may become NULL, which is what ON DELETE SET NULL does when an older version is pruned).

Idempotent (each step checks first) and reversible. The downgrade is LOSSY for chat-built sites: it
deletes the versions that hold a bundle (they cannot exist in the old shape, where `spec` is NOT NULL);
sites pointing at them fall back to no draft/published version (the pointers are SET NULL).

Locking: ADD COLUMN with no default and DROP NOT NULL are metadata-only; the CHECK is added after the
columns (a table scan of `site_versions`, which is small).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sb26_site_bundles"
down_revision: str | Sequence[str] | None = "sb25_site_custom_domains"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECK = "ck_site_versions_content"
BASE_FK = "site_versions_base_version_id_fkey"

TRIGGER_FN_NEW = """
CREATE OR REPLACE FUNCTION site_versions_immutable() RETURNS trigger AS $$
BEGIN
    IF NEW.site_id IS DISTINCT FROM OLD.site_id
       OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
       OR NEW.version_no IS DISTINCT FROM OLD.version_no
       OR NEW.spec IS DISTINCT FROM OLD.spec
       OR NEW.bundle IS DISTINCT FROM OLD.bundle
       OR NEW.parts_hash IS DISTINCT FROM OLD.parts_hash
       OR NEW.schema_version IS DISTINCT FROM OLD.schema_version
       OR NEW.spec_bytes IS DISTINCT FROM OLD.spec_bytes
       OR NEW.author_type IS DISTINCT FROM OLD.author_type
       OR NEW.source IS DISTINCT FROM OLD.source
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR (NEW.author_user_id IS DISTINCT FROM OLD.author_user_id AND NEW.author_user_id IS NOT NULL)
       OR (NEW.parent_version_id IS DISTINCT FROM OLD.parent_version_id
           AND NEW.parent_version_id IS NOT NULL)
       OR (NEW.base_version_id IS DISTINCT FROM OLD.base_version_id
           AND NEW.base_version_id IS NOT NULL)
    THEN
        RAISE EXCEPTION 'site_versions rows are immutable' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

TRIGGER_FN_OLD = """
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


def _columns(bind) -> dict[str, dict]:
    return {c["name"]: c for c in sa.inspect(bind).get_columns("site_versions")}


def _checks(bind) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_check_constraints("site_versions")}


def _fks(bind) -> set[str]:
    return {fk["name"] for fk in sa.inspect(bind).get_foreign_keys("site_versions")}


def upgrade() -> None:
    bind = op.get_bind()
    cols = _columns(bind)
    if "bundle" not in cols:
        op.add_column("site_versions", sa.Column("bundle", postgresql.JSONB(), nullable=True))
    if "parts_hash" not in cols:
        op.add_column("site_versions", sa.Column("parts_hash", sa.String(64), nullable=True))
    if "base_version_id" not in cols:
        op.add_column(
            "site_versions",
            sa.Column("base_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
    if "message_id" not in cols:
        op.add_column(
            "site_versions", sa.Column("message_id", postgresql.UUID(as_uuid=True), nullable=True)
        )
    if BASE_FK not in _fks(bind):
        op.create_foreign_key(
            BASE_FK,
            "site_versions",
            "site_versions",
            ["base_version_id"],
            ["id"],
            ondelete="SET NULL",
        )
    if not _columns(bind)["spec"]["nullable"]:
        op.alter_column("site_versions", "spec", existing_type=postgresql.JSONB(), nullable=True)
    if CHECK not in _checks(bind):
        op.create_check_constraint(CHECK, "site_versions", "(spec IS NULL) <> (bundle IS NULL)")
    op.execute(TRIGGER_FN_NEW)


def downgrade() -> None:
    bind = op.get_bind()
    # A version that holds a bundle has no spec and cannot exist in the old shape.
    op.execute("DELETE FROM site_versions WHERE spec IS NULL")
    op.execute(TRIGGER_FN_OLD)
    if CHECK in _checks(bind):
        op.drop_constraint(CHECK, "site_versions", type_="check")
    if _columns(bind)["spec"]["nullable"]:
        op.alter_column("site_versions", "spec", existing_type=postgresql.JSONB(), nullable=False)
    if BASE_FK in _fks(bind):
        op.drop_constraint(BASE_FK, "site_versions", type_="foreignkey")
    for name in ("message_id", "base_version_id", "parts_hash", "bundle"):
        if name in _columns(bind):
            op.drop_column("site_versions", name)
