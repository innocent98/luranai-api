"""payment_transactions: billing_meta + card_fingerprint_hash (move off plaintext paystack_data)

Revision ID: pay01_billing_meta_card_fp
Revises: fr10_free_tier
Create Date: 2026-12-18

Schema only. ``payment_transactions.paystack_data`` held the whole provider webhook payload as
readable JSON, and also internal bookkeeping (offer id, upgrade credit, out-of-order flag).

* ``billing_meta`` JSON: the bookkeeping keys, whitelisted in application code.
* ``card_fingerprint_hash`` VARCHAR(64), indexed: keyed HMAC of the card signature (same-card
  fraud check), so the signature itself need not be kept.

Existing rows are moved by ``scripts/migrate_paystack_data.py`` (batched, resumable, dry-run and
verify modes), which then sets ``paystack_data`` to NULL. Run it after this migration and after
every app container runs the new code. The plaintext column is dropped by a later migration.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "pay01_billing_meta_card_fp"
down_revision: str | Sequence[str] | None = "fr10_free_tier"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "payment_transactions"
INDEX = "ix_payment_transactions_card_fingerprint_hash"


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column(
            "billing_meta",
            sa.JSON(none_as_null=True),
            nullable=True,
            comment="Internal billing bookkeeping, keys limited to BILLING_META_KEYS (no PII)",
        ),
    )
    op.add_column(
        TABLE,
        sa.Column(
            "card_fingerprint_hash",
            sa.String(length=64),
            nullable=True,
            comment="Keyed HMAC-SHA256 of the card signature, for same-card fraud checks",
        ),
    )
    op.create_index(INDEX, TABLE, ["card_fingerprint_hash"])


def downgrade() -> None:
    # Data in these two columns is derived from paystack_data, which this revision leaves in
    # place, so dropping them loses nothing until scripts/migrate_paystack_data.py has cleared
    # that column. After it ran, a downgrade drops the only home of the bookkeeping keys.
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, "card_fingerprint_hash")
    op.drop_column(TABLE, "billing_meta")
