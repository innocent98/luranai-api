#!/usr/bin/env python3
"""Backfill: encrypt authorization_code (re-save every row that has one).

Idempotent. It used to also copy a stripped paystack_data into paystack_data_encrypted; that
column no longer exists in the model (dropped by pay02_drop_paystack_data). Payload data of a
pre-encryption dump is handled in docs/sop/paystack_data_encryption.md.

Usage:
    ENCRYPTION_KEY=<key> ENCRYPTION_MIGRATION_MODE=true \
    poetry run python scripts/backfill_encrypt_payments.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import load_only, sessionmaker
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import settings
from app.db.models.payment import PaymentTransaction


def main():
    engine = create_engine(settings.DATABASE_URL)
    Session = sessionmaker(bind=engine)
    session = Session()

    # load_only pins the query to the columns this backfill touches. CD runs the
    # backfills at an intermediate alembic revision (before `alembic upgrade head`),
    # so a bare `select(PaymentTransaction)` would compile against columns added by
    # later migrations (e.g. `provider`, dc10) that do not exist yet and crash the
    # deploy. Same reason backfill_encrypt_user_admin.py uses load_only.
    txns = (
        session.execute(
            select(PaymentTransaction).options(
                load_only(
                    PaymentTransaction.id,
                    PaymentTransaction.authorization_code,
                )
            )
        )
        .scalars()
        .all()
    )
    migrated = 0

    for txn in txns:
        changed = False

        if txn.authorization_code:
            flag_modified(txn, "authorization_code")
            changed = True

        if changed:
            migrated += 1

    session.commit()
    session.close()
    print(f"Migrated {migrated} payment transaction(s).")


if __name__ == "__main__":
    main()
