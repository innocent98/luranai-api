"""payment_transactions: drop the plaintext paystack_data column

Revision ID: pay02_drop_paystack_data
Revises: pay01_billing_meta_card_fp
Create Date: 2026-12-18

PR 2 of 2 (docs/sop/paystack_data_encryption.md). ``pay01_billing_meta_card_fp`` added
``billing_meta`` / ``card_fingerprint_hash`` and the app stopped writing ``paystack_data``;
``scripts/migrate_paystack_data.py`` (shipped with pay01) moved the existing rows and set the
column to NULL. This drops the column.

Safety guard: if any row still holds a provider payload (SQL NULL, JSON ``null`` and
bookkeeping-only mirrors do not count), the upgrade refuses and drops nothing, so a run that skipped the data move cannot lose data. The
message carries the row count only. To proceed, run the migrate script from the previous
release (or, for a restored old dump you do not need the payloads of, clear the column by hand).

Downgrade re-adds the column, empty (the plaintext is gone for good by design).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "pay02_drop_paystack_data"
down_revision: str | Sequence[str] | None = "pay01_billing_meta_card_fp"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "payment_transactions"


# Frozen copy of BILLING_META_KEYS (a migration must not import app code): a payload made only of
# these keys is the non-PII bookkeeping mirror, not provider data.
_BOOKKEEPING_KEYS = frozenset(
    {
        "offer_id",
        "provider_plan_id",
        "upgrade_credit_minor",
        "credit_period_start",
        "credit_old_subscription_id",
        "credit_created_at",
        "out_of_order",
    }
)


def _holds_provider_data(text: str) -> bool:
    import json

    try:
        payload = json.loads(text)
    except ValueError:
        return True
    if payload is None:
        return False
    return not isinstance(payload, dict) or bool(set(payload) - _BOOKKEEPING_KEYS)


def _has_column(name: str) -> bool:
    return name in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    # Idempotent: a table built from the models (tests, dev DBs) has no such column.
    if not _has_column("paystack_data"):
        return
    rows = op.get_bind().execute(
        sa.text(f"SELECT CAST(paystack_data AS TEXT) FROM {TABLE} WHERE paystack_data IS NOT NULL")
    )
    left = sum(1 for (text,) in rows if _holds_provider_data(text))
    if left:
        raise RuntimeError(
            f"Refusing to drop payment_transactions.paystack_data: {left} row(s) still hold a "
            "provider payload. Run scripts/migrate_paystack_data.py (previous release) first."
        )
    op.drop_column(TABLE, "paystack_data")


def downgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column(
            "paystack_data",
            sa.JSON(none_as_null=True),
            nullable=True,
            comment="Restored empty by downgrade; the plaintext payload is not kept anywhere",
        ),
    )
