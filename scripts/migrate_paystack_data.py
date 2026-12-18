#!/usr/bin/env python3
"""Move payment_transactions.paystack_data off plaintext, then clear it.

``paystack_data`` held the whole provider webhook payload as readable JSON (customer e-mail and
code, card details, IP) mixed with internal bookkeeping. The app no longer writes it. This script
moves the rows already stored, one row at a time:

    paystack_data (plaintext JSON)
        bookkeeping keys (BILLING_META_KEYS) ........ -> billing_meta
        payload cut to PAYSTACK_DATA_ALLOWED_KEYS ... -> paystack_data_encrypted (encrypted)
        authorization.signature ..................... -> card_fingerprint_hash (keyed HMAC)
    then paystack_data := NULL

Safety:
    * Each row is written, READ BACK (the encrypted copy is decrypted and compared) and only then
      is the plaintext cleared, all in one savepoint. A row that does not round-trip is rolled
      back, keeps its plaintext and is listed; the run exits 3.
    * The plaintext is cleared with a compare-and-swap on its own text: a row the app changed in
      between is left alone (re-run to pick it up).
    * Rows are walked by primary key (keyset), a batch per transaction. Cleared rows no longer
      match, so a re-run or a crashed run resumes where it stopped and a second run writes nothing.
    * ``updated_at`` is kept as it was: this is not an edit of the payment.
    * A payload made only of billing_meta keys (offer id, upgrade credit, out-of-order flag) holds
      no PII and is the rollback mirror of billing_meta (see the model): it is kept, billing_meta
      is filled from it. Every other payload is provider data and is cleared.
    * After the pass a recount of the table runs (the id walk can miss a row written behind it);
      anything left makes the run exit 3. ALWAYS follow with --verify.
    * Payload values are never printed or logged. Output is counts and row ids only.
    * A JSON ``null`` left by older code in paystack_data is normalised to SQL NULL.

Modes:
    (default)   migrate and clear.
    --dry-run   classify and count only; writes nothing.
    --verify    read-only. Exit 0 only if no provider payload is left in paystack_data, every
                billing_meta uses whitelisted keys only, and every encrypted copy decrypts and
                holds only allowed keys. It proves "nothing readable left"; it does NOT prove the
                data moved. The movement evidence is the per-row read-back during the run and
                the counts it prints: keep them.

Exit codes: 0 done / clean; 2 refused (bad arguments or ENCRYPTION_KEY missing); 3 rows left or
failed (listed); 1 crash (the exception class only is printed).

Run it in the api container AFTER the migration pay01_billing_meta_card_fp and AFTER every app
container runs the code that no longer writes paystack_data (an old container would write fresh
plaintext rows behind it; re-run, it is idempotent). Runbook: docs/sop/paystack_data_encryption.md.

Usage:
    python /app/scripts/migrate_paystack_data.py --dry-run
    python /app/scripts/migrate_paystack_data.py
    python /app/scripts/migrate_paystack_data.py --verify
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sqlalchemy as sa  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

MIGRATE, DRY_RUN, VERIFY = "migrate", "dry-run", "verify"
MAX_LISTED = 200
EXIT_OK, EXIT_CRASH, EXIT_REFUSED, EXIT_NOT_CLEAN = 0, 1, 2, 3


@dataclass
class Report:
    scanned: int = 0
    json_null_cleared: int = 0  # paystack_data held JSON null: normalised to SQL NULL
    meta_written: int = 0
    encrypted_written: int = 0
    fingerprint_written: int = 0
    cleared: int = 0  # plaintext set to NULL
    kept_mirror: int = 0  # bookkeeping-only payloads (no PII): left as the rollback mirror
    raced: int = 0  # the app changed the row in between: left for a re-run
    failed: dict[str, list[uuid.UUID]] = field(default_factory=dict)

    # verify mode
    plaintext_left: int = 0
    bad_meta: int = 0
    bad_encrypted: int = 0

    def fail(self, why: str, row_id: uuid.UUID) -> None:
        self.failed.setdefault(why, []).append(row_id)

    @property
    def failed_total(self) -> int:
        return sum(len(v) for v in self.failed.values())


class _NoRoundTrip(Exception):
    """The row did not read back as written; its savepoint is rolled back."""


def _raw(col: sa.Column) -> sa.ColumnElement:
    # type_coerce to Text: SQL is unchanged, but the TypeDecorator is bypassed (we decrypt here).
    return sa.type_coerce(col, sa.Text())


def _payload_text(col: sa.Column) -> sa.ColumnElement:
    return sa.cast(col, sa.Text())


def _decode_encrypted(token: str | None) -> tuple[bool, dict | None]:
    """(ok, parsed). ``ok`` False when the token cannot be decrypted or is not a JSON object."""
    from app.core.encryption import decrypt_field

    if token is None:
        return True, None
    try:
        parsed = json.loads(decrypt_field(token))
    except Exception:  # noqa: BLE001 - never echo the cause: it may quote the data
        return False, None
    return (True, parsed) if isinstance(parsed, dict) else (False, None)


def _keyset_after(pk: sa.Column, last: uuid.UUID) -> sa.ColumnElement:
    return pk > sa.bindparam(None, last, type_=pk.type)


def _keep_onupdate(table: sa.Table, values: dict) -> dict:
    """Not an edit of the payment: keep ``updated_at`` (any onupdate column) as it is."""
    for c in table.columns:
        if c.name not in values and (c.onupdate is not None or c.server_onupdate is not None):
            values[c.name] = c
    return values


def _plan(row) -> dict:
    """Decide what one row needs: the target state of its new columns.

    Raises ValueError("<why>") for a row that cannot be migrated safely (never carries data).
    """
    from app.db.models.payment import BILLING_META_KEYS, validate_billing_meta
    from app.services.billing.payment_data import (
        legacy_billing_meta,
        payload_fingerprint,
        stripped_payload_json,
    )

    try:
        payload = json.loads(row.payload_text)
    except ValueError:
        raise ValueError("payload_not_json") from None
    if payload is not None and not isinstance(payload, dict):
        raise ValueError("payload_not_an_object")
    payload = payload or {}

    existing_meta = row.billing_meta
    if existing_meta is not None and not isinstance(existing_meta, dict):
        raise ValueError("billing_meta_not_an_object")
    meta_target = {**legacy_billing_meta(payload), **(existing_meta or {})} or None
    try:
        validate_billing_meta(meta_target)
    except ValueError:
        raise ValueError("billing_meta_unknown_keys") from None

    ok, existing_enc = _decode_encrypted(row.enc_token)
    if not ok:
        raise ValueError("encrypted_copy_unreadable")
    enc_json = stripped_payload_json(payload)
    enc_target = json.loads(enc_json) if enc_json is not None else existing_enc

    fingerprint_target = payload_fingerprint(payload) or row.card_fingerprint_hash

    return {
        # A payload of bookkeeping keys only is the non-PII rollback mirror of billing_meta
        # (see the model): it stays. Anything else is provider data: it is cleared.
        "clear": bool(set(payload) - BILLING_META_KEYS),
        "meta": meta_target,
        "meta_changed": meta_target != existing_meta,
        "enc": enc_target,
        "enc_changed": enc_target != existing_enc,
        "fingerprint": fingerprint_target,
        "fingerprint_changed": fingerprint_target != row.card_fingerprint_hash,
    }


def migrate_batch(conn: sa.Connection, table: sa.Table, rows, mode: str, report: Report) -> None:
    c = table.c
    for row in rows:
        report.scanned += 1
        try:
            plan = _plan(row)
        except ValueError as exc:
            report.fail(str(exc), row.id)
            continue
        if mode == DRY_RUN:
            report.meta_written += plan["meta_changed"]
            report.encrypted_written += plan["enc_changed"]
            report.fingerprint_written += plan["fingerprint_changed"]
            report.cleared += plan["clear"]
            report.kept_mirror += not plan["clear"]
            continue

        values: dict = {}
        if plan["meta_changed"]:
            values["billing_meta"] = plan["meta"]
        if plan["enc_changed"]:
            # Written through the column type, so it is encrypted exactly as the app does.
            values["paystack_data_encrypted"] = json.dumps(plan["enc"], sort_keys=True)
        if plan["fingerprint_changed"]:
            values["card_fingerprint_hash"] = plan["fingerprint"]

        unchanged = _payload_text(c.paystack_data) == sa.literal(row.payload_text, sa.Text())
        try:
            with conn.begin_nested():
                if values:
                    n = conn.execute(
                        sa.update(table)
                        .where(c.id == row.id, unchanged)
                        .values(_keep_onupdate(table, dict(values)))
                    ).rowcount
                    if n != 1:
                        raise _NoRoundTrip("raced")
                    _read_back(conn, table, row.id, plan)
                if plan["clear"]:
                    n = conn.execute(
                        sa.update(table)
                        .where(c.id == row.id, unchanged)
                        .values(_keep_onupdate(table, {"paystack_data": sa.null()}))
                    ).rowcount
                    if n != 1:
                        raise _NoRoundTrip("raced")
        except _NoRoundTrip as exc:
            if str(exc) == "raced":
                report.raced += 1
            else:
                report.fail("did_not_round_trip", row.id)
            continue
        except sa.exc.SQLAlchemyError as exc:
            # Only the exception class is reported: the message can quote the row's values.
            report.fail(f"database_error_{type(exc).__name__}", row.id)
            continue
        report.meta_written += plan["meta_changed"]
        report.encrypted_written += plan["enc_changed"]
        report.fingerprint_written += plan["fingerprint_changed"]
        report.cleared += plan["clear"]
        report.kept_mirror += not plan["clear"]


def _read_back(conn: sa.Connection, table: sa.Table, row_id: uuid.UUID, plan: dict) -> None:
    c = table.c
    got = conn.execute(
        sa.select(
            c.billing_meta,
            _raw(c.paystack_data_encrypted).label("enc_token"),
            c.card_fingerprint_hash,
        ).where(c.id == row_id)
    ).one()
    ok, enc = _decode_encrypted(got.enc_token)
    if not ok or enc != plan["enc"] or got.billing_meta != plan["meta"]:
        raise _NoRoundTrip("mismatch")
    if got.card_fingerprint_hash != plan["fingerprint"]:
        raise _NoRoundTrip("mismatch")


def process(
    engine: Engine,
    table: sa.Table,
    mode: str,
    batch_size: int = 100,
    out: TextIO | None = None,
) -> Report:
    c = table.c
    report = Report()
    last: uuid.UUID | None = None
    while True:
        stmt = (
            sa.select(
                c.id,
                _payload_text(c.paystack_data).label("payload_text"),
                c.billing_meta,
                _raw(c.paystack_data_encrypted).label("enc_token"),
                c.card_fingerprint_hash,
            )
            .where(c.paystack_data.is_not(None))
            .order_by(c.id)
            .limit(batch_size)
        )
        if last is not None:
            stmt = stmt.where(_keyset_after(c.id, last))
        with engine.begin() as conn:  # one transaction (commit) per batch
            rows = conn.execute(stmt).all()
            nulls = [r for r in rows if r.payload_text == "null"]
            for r in nulls:  # JSON null (not SQL NULL) from older code: nothing to move
                if mode == MIGRATE:
                    conn.execute(
                        sa.update(table)
                        .where(c.id == r.id, _payload_text(c.paystack_data) == "null")
                        .values(_keep_onupdate(table, {"paystack_data": sa.null()}))
                    )
                report.scanned += 1
                report.json_null_cleared += 1
            real = [r for r in rows if r.payload_text != "null"]
            migrate_batch(conn, table, real, mode, report)
        if not rows:
            break
        last = rows[-1].id
        if out is not None:
            print(f"  {report.scanned} rows scanned", file=out, flush=True)
    if mode == MIGRATE:
        # The walk is by id: a plaintext row written behind the cursor would be missed. Count
        # what is really left, from the table, not from what this pass did.
        report.plaintext_left = verify(engine, table, batch_size).plaintext_left
    return report


def _holds_provider_data(payload_text: str | None) -> bool:
    """True for a stored payload that is more than the non-PII billing_meta mirror."""
    from app.db.models.payment import BILLING_META_KEYS

    if payload_text is None or payload_text == "null":
        return False
    try:
        payload = json.loads(payload_text)
    except ValueError:
        return True
    return not isinstance(payload, dict) or bool(set(payload) - BILLING_META_KEYS)


def verify(engine: Engine, table: sa.Table, batch_size: int = 100) -> Report:
    from app.db.models.payment import BILLING_META_KEYS, PAYSTACK_DATA_ALLOWED_KEYS

    c = table.c
    report = Report()
    last: uuid.UUID | None = None
    while True:
        stmt = (
            sa.select(
                c.id,
                _payload_text(c.paystack_data).label("payload_text"),
                c.billing_meta,
                _raw(c.paystack_data_encrypted).label("enc_token"),
            )
            .order_by(c.id)
            .limit(batch_size)
        )
        if last is not None:
            stmt = stmt.where(_keyset_after(c.id, last))
        with engine.connect() as conn:
            rows = conn.execute(stmt).all()
        for r in rows:
            report.scanned += 1
            if _holds_provider_data(r.payload_text):
                report.plaintext_left += 1
                report.fail("plaintext_left", r.id)
            if r.billing_meta is not None and (
                not isinstance(r.billing_meta, dict) or set(r.billing_meta) - BILLING_META_KEYS
            ):
                report.bad_meta += 1
                report.fail("bad_billing_meta", r.id)
            ok, enc = _decode_encrypted(r.enc_token)
            if not ok or (enc is not None and set(enc) - PAYSTACK_DATA_ALLOWED_KEYS):
                report.bad_encrypted += 1
                report.fail("bad_encrypted_copy", r.id)
        if not rows:
            break
        last = rows[-1].id
    return report


def print_report(report: Report, mode: str, out: TextIO) -> None:
    print(f"mode: {mode}", file=out)
    if mode == VERIFY:
        print(
            f"rows: {report.scanned}  plaintext payloads left: {report.plaintext_left}  "
            f"bad billing_meta: {report.bad_meta}  bad encrypted copies: {report.bad_encrypted}",
            file=out,
        )
    else:
        verb = "would " if mode == DRY_RUN else ""
        print(
            f"rows with a plaintext paystack_data: {report.scanned}  "
            f"({report.json_null_cleared} were JSON null)\n"
            f"{verb}write billing_meta: {report.meta_written}  "
            f"encrypted copy: {report.encrypted_written}  "
            f"card fingerprint: {report.fingerprint_written}\n"
            f"{verb}clear plaintext: {report.cleared}  "
            f"kept as non-PII mirror: {report.kept_mirror}  "
            f"changed by the app meanwhile (re-run): {report.raced}  "
            f"failed: {report.failed_total}",
            file=out,
        )
        if mode == MIGRATE:
            print(
                f"plaintext payloads still left after the pass (recount): {report.plaintext_left}",
                file=out,
            )
    for why, ids in sorted(report.failed.items()):
        print(f"{why} ({len(ids)}), plaintext kept; first ids:", file=out)
        for row_id in ids[:MAX_LISTED]:
            print(f"  {row_id}", file=out)
        if len(ids) > MAX_LISTED:
            print(f"  ... and {len(ids) - MAX_LISTED} more", file=out)


def exit_code(report: Report, mode: str) -> int:
    if report.failed_total:
        return EXIT_NOT_CLEAN
    if mode == MIGRATE and (report.raced or report.plaintext_left):
        return EXIT_NOT_CLEAN  # something is still writing plaintext: re-run
    return EXIT_OK


def main(argv: Sequence[str] | None = None, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", help="count only, write nothing")
    group.add_argument("--verify", action="store_true", help="read-only: is any plaintext left?")
    parser.add_argument("--batch-size", type=int, default=100)
    args = parser.parse_args(argv)
    mode = VERIFY if args.verify else DRY_RUN if args.dry_run else MIGRATE

    if not os.environ.get("ENCRYPTION_KEY"):
        print("ENCRYPTION_KEY is not set.", file=out)
        return EXIT_REFUSED
    if args.batch_size < 1:
        print("--batch-size must be >= 1", file=out)
        return EXIT_REFUSED

    from app.core.config import settings
    from app.db.models.payment import PaymentTransaction

    # hide_parameters: a database error must never echo the payload it was writing.
    engine = sa.create_engine(settings.DATABASE_URL, hide_parameters=True)
    table = PaymentTransaction.__table__
    try:
        if mode == VERIFY:
            report = verify(engine, table, args.batch_size)
        else:
            report = process(engine, table, mode, args.batch_size, out)
        print_report(report, mode, out)
        code = exit_code(report, mode)
        if mode == VERIFY and report.failed_total:
            code = EXIT_NOT_CLEAN
        return code
    except Exception as exc:  # noqa: BLE001 - report the class only, never a message or traceback
        print(f"crashed: {type(exc).__name__} (message withheld: it may quote row data)", file=out)
        return EXIT_CRASH
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
