"""Dual-currency billing: USD plan prices, tenant currency/provider, payment provider, review flags

Revision ID: dc10_dual_currency_billing
Revises: of10offerings
Create Date: 2026-11-08

Docs: docs/superpowers/specs/2026-11-08-dual-currency-billing-design.md.

* `subscription_plans` gains `monthly_price_usd_cents` / `annual_price_usd_cents` (NOT NULL,
  default 0). Lite 1500/15000, Professional 4000/40000, Growth 7000/70000 (annual = 10 x monthly);
  Trial and Enterprise stay 0.
* `tenants` gains `billing_currency`, `billing_currency_locked_at`, `billing_provider`,
  `provider_subscription_id` (all nullable). Backfill: every existing tenant is NGN; the lock time
  is its first successful payment (paid_at, else created_at); a tenant with any payment row is
  `paystack`. Tenants created later get their currency at signup.
* `payment_transactions` gains `provider` (NOT NULL, default `paystack`, so existing rows are
  Paystack) and `provider_transaction_id`, with a unique index on the pair.
* New table `billing_review_flags` (one flag per tenant and reason).
* New table `enterprise_offers` (an admin-created Enterprise price per tenant: members x the
  per-member rate, a custom provider plan, at most one open offer per tenant).

Idempotent (each step checks first; data steps converge) and reversible (the downgrade undoes
the steps in the opposite order). Prices are frozen here (no app imports); the live values sit in
app/services/plan_catalog.py and a test guards against drift.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "dc10_dual_currency_billing"
down_revision: str | Sequence[str] | None = "of10offerings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen point-in-time values. tier: (monthly_usd_cents, annual_usd_cents)
USD_PRICES: dict[str, tuple[int, int]] = {
    "lite": (1500, 15000),
    "professional": (4000, 40000),
    "growth": (7000, 70000),
}

TENANT_COLUMNS = (
    "billing_currency",
    "billing_currency_locked_at",
    "billing_provider",
    "provider_subscription_id",
)
PAYMENT_INDEX = "ux_payment_transactions_provider_txn"
FLAGS_TABLE = "billing_review_flags"
OFFERS_TABLE = "enterprise_offers"


def _columns(bind, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _index_names(bind, table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(bind).get_indexes(table)}


def _add_plan_columns(bind) -> None:
    cols = _columns(bind, "subscription_plans")
    for name in ("monthly_price_usd_cents", "annual_price_usd_cents"):
        if name not in cols:
            op.add_column(
                "subscription_plans",
                sa.Column(name, sa.Integer(), nullable=False, server_default="0"),
            )
    for tier, (monthly, annual) in USD_PRICES.items():
        bind.execute(
            sa.text(
                "UPDATE subscription_plans SET monthly_price_usd_cents = :m, "
                "annual_price_usd_cents = :a WHERE tier = :t"
            ),
            {"m": monthly, "a": annual, "t": tier},
        )


def _add_tenant_columns(bind) -> None:
    cols = _columns(bind, "tenants")
    if "billing_currency" not in cols:
        op.add_column("tenants", sa.Column("billing_currency", sa.String(3), nullable=True))
    if "billing_currency_locked_at" not in cols:
        op.add_column(
            "tenants",
            sa.Column("billing_currency_locked_at", sa.DateTime(timezone=True), nullable=True),
        )
    if "billing_provider" not in cols:
        op.add_column("tenants", sa.Column("billing_provider", sa.String(20), nullable=True))
    if "provider_subscription_id" not in cols:
        op.add_column(
            "tenants", sa.Column("provider_subscription_id", sa.String(100), nullable=True)
        )

    # Backfill (only fills what is still empty, so a second run changes nothing).
    bind.execute(
        sa.text("UPDATE tenants SET billing_currency = 'NGN' WHERE billing_currency IS NULL")
    )
    if sa.inspect(bind).has_table("payment_transactions"):
        bind.execute(
            sa.text(
                "UPDATE tenants SET billing_currency_locked_at = ("
                "SELECT MIN(COALESCE(p.paid_at, p.created_at)) FROM payment_transactions p "
                "WHERE p.tenant_id = tenants.id AND p.status = 'success') "
                "WHERE billing_currency_locked_at IS NULL AND EXISTS ("
                "SELECT 1 FROM payment_transactions p "
                "WHERE p.tenant_id = tenants.id AND p.status = 'success')"
            )
        )
        bind.execute(
            sa.text(
                "UPDATE tenants SET billing_provider = 'paystack' "
                "WHERE billing_provider IS NULL AND EXISTS ("
                "SELECT 1 FROM payment_transactions p WHERE p.tenant_id = tenants.id)"
            )
        )


def _add_payment_columns(bind) -> None:
    cols = _columns(bind, "payment_transactions")
    if "provider" not in cols:
        op.add_column(
            "payment_transactions",
            sa.Column("provider", sa.String(20), nullable=False, server_default="paystack"),
        )
    if "provider_transaction_id" not in cols:
        op.add_column(
            "payment_transactions",
            sa.Column("provider_transaction_id", sa.String(100), nullable=True),
        )
    if PAYMENT_INDEX not in _index_names(bind, "payment_transactions"):
        op.create_index(
            PAYMENT_INDEX,
            "payment_transactions",
            ["provider", "provider_transaction_id"],
            unique=True,
        )


def _create_flags_table(bind) -> None:
    if sa.inspect(bind).has_table(FLAGS_TABLE):
        return
    op.create_table(
        FLAGS_TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "payment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("payment_transactions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reason", sa.String(50), nullable=False),
        sa.Column("card_country", sa.String(8), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resolution", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "reason", name="ux_billing_review_flags_tenant_reason"),
    )
    op.create_index("ix_billing_review_flags_id", FLAGS_TABLE, ["id"])
    op.create_index("ix_billing_review_flags_tenant_id", FLAGS_TABLE, ["tenant_id"])


def _create_offers_table(bind) -> None:
    if sa.inspect(bind).has_table(OFFERS_TABLE):
        return
    op.create_table(
        OFFERS_TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("members", sa.Integer(), nullable=False),
        sa.Column("billing_cycle", sa.String(20), nullable=False),
        # BigInteger although capped at 2_000_000_000: payments.amount is a 32-bit Integer.
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("provider_plan_id", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("paid_reference", sa.String(100), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_enterprise_offers_id", OFFERS_TABLE, ["id"])
    op.create_index("ix_enterprise_offers_tenant_status", OFFERS_TABLE, ["tenant_id", "status"])
    op.create_index(
        "ux_enterprise_offers_one_open",
        OFFERS_TABLE,
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    _add_plan_columns(bind)
    _add_tenant_columns(bind)
    _add_payment_columns(bind)
    _create_flags_table(bind)
    _create_offers_table(bind)


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")

    if sa.inspect(bind).has_table(OFFERS_TABLE):
        op.drop_table(OFFERS_TABLE)  # drops its indexes with it

    if sa.inspect(bind).has_table(FLAGS_TABLE):
        op.drop_table(FLAGS_TABLE)  # drops its indexes with it

    if PAYMENT_INDEX in _index_names(bind, "payment_transactions"):
        op.drop_index(PAYMENT_INDEX, table_name="payment_transactions")
    for name in ("provider_transaction_id", "provider"):
        if name in _columns(bind, "payment_transactions"):
            op.drop_column("payment_transactions", name)

    for name in reversed(TENANT_COLUMNS):
        if name in _columns(bind, "tenants"):
            op.drop_column("tenants", name)

    for name in ("annual_price_usd_cents", "monthly_price_usd_cents"):
        if name in _columns(bind, "subscription_plans"):
            op.drop_column("subscription_plans", name)
