"""Explore B0: tenant and customer location columns, personalisation flag, listed-region index

Revision ID: explore_b0_location
Revises: dc10_dual_currency_billing
Create Date: 2026-11-09

* `tenants` gains `country_code`, `region_slug`, `city_slug`, `service_reach` (all nullable, no
  default), so nothing is rewritten and existing rows read NULL.
* `customer_users` gains `location_country_code`, `location_region_slug`, `location_city_slug`,
  `location_source`, `location_updated_at`, `explore_location_choice` (all nullable: NULL choice
  means the customer never chose) and `explore_personalisation_enabled` (NOT NULL, constant
  server default true: metadata-only on Postgres 11+, existing customers read true).
* Partial index `ix_tenants_listed_region` on `tenants (country_code, region_slug)` for publicly
  listed tenants. Postgres-only DDL, so it lives here and not on the model.

Idempotent (each step checks first: databases built by create_all drift) and reversible (the
downgrade drops the index, then the columns in reverse order). No data steps and no app imports.

The downgrade is LOSSY: it drops every saved tenant and customer location and every customer
personalisation choice (explore_location_choice, explore_personalisation_enabled). Take a pg_dump
of those columns first if the data matters.

Locking: each ALTER takes ACCESS EXCLUSIVE on its table for milliseconds only (tenants has about
10K rows; every added column is nullable or has a constant default, so nothing is rewritten, and
the partial index starts empty). `SET LOCAL lock_timeout = '5s'` means that if a long transaction
blocks an ALTER, the whole migration rolls back cleanly instead of queueing behind it and
stalling every read. Deploy off-peak.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "explore_b0_location"
down_revision: str | Sequence[str] | None = "dc10_dual_currency_billing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "ix_tenants_listed_region"

# (name, column factory) in creation order; the downgrade walks them in reverse.
TENANT_COLUMNS: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("country_code", sa.String(2)),
    ("region_slug", sa.String(40)),
    ("city_slug", sa.String(60)),
    ("service_reach", sa.String(16)),
)
CUSTOMER_COLUMNS: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("location_country_code", sa.String(2)),
    ("location_region_slug", sa.String(40)),
    ("location_city_slug", sa.String(60)),
    ("location_source", sa.String(16)),
    ("location_updated_at", sa.DateTime(timezone=True)),
    ("explore_location_choice", sa.String(16)),
)
PERSONALISATION = "explore_personalisation_enabled"


def _columns(bind, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _index_names(bind, table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(bind).get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    # tenants and customer_users are read on hot paths: fail fast, don't queue behind a lock.
    op.execute("SET LOCAL lock_timeout = '5s'")

    tenant_cols = _columns(bind, "tenants")
    for name, type_ in TENANT_COLUMNS:
        if name not in tenant_cols:
            op.add_column("tenants", sa.Column(name, type_, nullable=True))

    customer_cols = _columns(bind, "customer_users")
    for name, type_ in CUSTOMER_COLUMNS:
        if name not in customer_cols:
            op.add_column("customer_users", sa.Column(name, type_, nullable=True))
    if PERSONALISATION not in customer_cols:
        op.add_column(
            "customer_users",
            sa.Column(PERSONALISATION, sa.Boolean(), nullable=False, server_default=sa.true()),
        )

    if INDEX not in _index_names(bind, "tenants"):
        op.create_index(
            INDEX,
            "tenants",
            ["country_code", "region_slug"],
            postgresql_where=sa.text("is_publicly_listed = true"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    if INDEX in _index_names(bind, "tenants"):
        op.drop_index(INDEX, table_name="tenants")

    customer_cols = _columns(bind, "customer_users")
    if PERSONALISATION in customer_cols:
        op.drop_column("customer_users", PERSONALISATION)
    for name, _ in reversed(CUSTOMER_COLUMNS):
        if name in customer_cols:
            op.drop_column("customer_users", name)

    tenant_cols = _columns(bind, "tenants")
    for name, _ in reversed(TENANT_COLUMNS):
        if name in tenant_cols:
            op.drop_column("tenants", name)
