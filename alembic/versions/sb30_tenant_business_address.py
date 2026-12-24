"""Tenant business address: the one fact a website's map part needs that no table held

Revision ID: sb30_tenant_business_address
Revises: sb29_site_plan_allowances
Create Date: 2026-12-24

Docs: docs/sop/site-bundle-live-data.md.

A chat-built site's `<luran-map>` draws the owner's address, and its `<luran-hours>` the owner's hours.
Hours already live on the company profile (`tenants.support_hours`); an address lived nowhere (the
owner typing it into the chat only reaches the AI's free-text summary, which is not a source a public
page may read). This adds the column the company profile edits and the public site reads. Nullable, no
default, no backfill: a tenant that never set one has none, and the map part then draws nothing.

Reversible and cheap: one nullable column (a metadata-only change in Postgres). Idempotent in both
directions, like the other column migrations here (the model-built test databases already have it).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sb30_tenant_business_address"
down_revision: str | Sequence[str] | None = "sb29_site_plan_allowances"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_column(bind) -> bool:
    return "business_address" in {c["name"] for c in sa.inspect(bind).get_columns("tenants")}


def upgrade() -> None:
    # Idempotent: a database built from the models (tests, a fresh dev DB) already has the column.
    if not _has_column(op.get_bind()):
        op.add_column(
            "tenants", sa.Column("business_address", sa.String(length=255), nullable=True)
        )


def downgrade() -> None:
    if _has_column(op.get_bind()):
        op.drop_column("tenants", "business_address")
