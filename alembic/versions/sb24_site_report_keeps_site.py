"""Site Builder abuse reports outlive the site they are about

Revision ID: sb24_site_report_keeps_site
Revises: sb23_site_report_overflow
Create Date: 2026-12-19

Docs: docs/sop/site_builder_abuse_gates.md.

`site_reports.site_id` was ON DELETE CASCADE: an owner could delete a reported site, which wiped the
reports, then take the address again. Now:
  * `site_reports.site_id` is nullable and ON DELETE SET NULL; the address is copied into the new
    `site_reports.site_slug` (backfilled from `sites`).
  * `site_retired_slugs.abuse_hold` (BOOLEAN NOT NULL DEFAULT false): set when a site is deleted while
    it has open or actioned reports; the address cannot be reclaimed, even by its former tenant.

Idempotent (each step checks first). The downgrade restores the CASCADE foreign key and NOT NULL, so
it deletes reports whose site is already gone (they could not exist in the old shape).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sb24_site_report_keeps_site"
down_revision: str | Sequence[str] | None = "sb23_site_report_overflow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FK = "site_reports_site_id_fkey"


def _columns(bind, table: str) -> dict[str, dict]:
    return {c["name"]: c for c in sa.inspect(bind).get_columns(table)}


def _site_fk(bind) -> dict | None:
    for fk in sa.inspect(bind).get_foreign_keys("site_reports"):
        if fk["referred_table"] == "sites" and fk["constrained_columns"] == ["site_id"]:
            return fk
    return None


def _recreate_fk(bind, ondelete: str) -> None:
    fk = _site_fk(bind)
    if fk is not None:
        op.drop_constraint(fk["name"] or FK, "site_reports", type_="foreignkey")
    op.create_foreign_key(FK, "site_reports", "sites", ["site_id"], ["id"], ondelete=ondelete)


def upgrade() -> None:
    bind = op.get_bind()
    pg = bind.dialect.name == "postgresql"
    if pg:
        op.execute("SET LOCAL lock_timeout = '5s'")
    if "site_slug" not in _columns(bind, "site_reports"):
        op.add_column("site_reports", sa.Column("site_slug", sa.String(40), nullable=True))
        op.execute(
            "UPDATE site_reports SET site_slug = sites.slug FROM sites "
            "WHERE sites.id = site_reports.site_id"
        )
    if pg:  # SQLite cannot alter a foreign key in place; the model carries the change there
        fk = _site_fk(bind)
        if fk is None or (fk.get("options") or {}).get("ondelete") != "SET NULL":
            _recreate_fk(bind, "SET NULL")
        if _columns(bind, "site_reports")["site_id"]["nullable"] is False:
            op.alter_column("site_reports", "site_id", nullable=True)
    if "abuse_hold" not in _columns(bind, "site_retired_slugs"):
        op.add_column(
            "site_retired_slugs",
            sa.Column("abuse_hold", sa.Boolean(), nullable=False, server_default="false"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    pg = bind.dialect.name == "postgresql"
    if "abuse_hold" in _columns(bind, "site_retired_slugs"):
        op.drop_column("site_retired_slugs", "abuse_hold")
    if pg:
        op.execute("DELETE FROM site_reports WHERE site_id IS NULL")
        if _columns(bind, "site_reports")["site_id"]["nullable"]:
            op.alter_column("site_reports", "site_id", nullable=False)
        _recreate_fk(bind, "CASCADE")
    if "site_slug" in _columns(bind, "site_reports"):
        op.drop_column("site_reports", "site_slug")
