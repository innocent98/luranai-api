"""payment_transactions: billing_meta + card_fingerprint_hash (move off plaintext paystack_data)

Revision ID: pay01_billing_meta_card_fp
Revises: sb20_site_builder_entitlements
Create Date: 2026-12-18

Schema only. ``payment_transactions.paystack_data`` held the whole provider webhook payload as
readable JSON, and also internal bookkeeping (offer id, upgrade credit, out-of-order flag).

* ``billing_meta`` JSON: the bookkeeping keys, whitelisted in application code.
* ``card_fingerprint_hash`` VARCHAR(64), indexed: keyed HMAC of the card signature (same-card
  fraud check), so the signature itself need not be kept.

Existing rows are moved by ``scripts/migrate_paystack_data.py`` (batched, resumable, dry-run and
verify modes), which then clears the provider payload from ``paystack_data`` (bookkeeping-only
payloads stay as a non-PII mirror for rollback). Run it after this migration and after
every app container runs the new code. The plaintext column is dropped by a later migration.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "pay01_billing_meta_card_fp"
down_revision: str | Sequence[str] | None = "sb20_site_builder_entitlements"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "payment_transactions"
INDEX = "ix_payment_transactions_card_fingerprint_hash"


def _columns(inspector: sa.Inspector) -> set[str]:
    return {c["name"] for c in inspector.get_columns(TABLE)}


def upgrade() -> None:
    # Idempotent: tests (and a dev DB) build tables from the models before running migrations.
    inspector = sa.inspect(op.get_bind())
    existing = _columns(inspector)
    if "billing_meta" not in existing:
        op.add_column(
            TABLE,
            sa.Column(
                "billing_meta",
                sa.JSON(none_as_null=True),
                nullable=True,
                comment="Internal billing bookkeeping, keys limited to BILLING_META_KEYS (no PII)",
            ),
        )
    if "card_fingerprint_hash" not in existing:
        op.add_column(
            TABLE,
            sa.Column(
                "card_fingerprint_hash",
                sa.String(length=64),
                nullable=True,
                comment="Keyed HMAC-SHA256 of the card signature, for same-card fraud checks",
            ),
        )
    if INDEX not in {i["name"] for i in inspector.get_indexes(TABLE)}:
        op.create_index(INDEX, TABLE, ["card_fingerprint_hash"])


def downgrade() -> None:
    # What a downgrade loses. billing_meta: nothing (pending rows mirror it in paystack_data).
    # card_fingerprint_hash: it is derived from card signatures that are not stored anywhere
    # else, so once the app has settled a payment or scripts/migrate_paystack_data.py has run, it
    # cannot be rebuilt and same-card fraud flags go blind for those rows. Revert the code, not
    # this migration, after that. See docs/sop/paystack_data_encryption.md ("Roll back").
    inspector = sa.inspect(op.get_bind())
    existing = _columns(inspector)
    if INDEX in {i["name"] for i in inspector.get_indexes(TABLE)}:
        op.drop_index(INDEX, table_name=TABLE)
    for column in ("card_fingerprint_hash", "billing_meta"):
        if column in existing:
            op.drop_column(TABLE, column)
