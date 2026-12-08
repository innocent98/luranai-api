#!/usr/bin/env python3
"""Re-encrypt every encrypted column under the current ENCRYPTION_KEY.

This is the key-rotation tool. The ``backfill_encrypt_*.py`` scripts are NOT:
they cover only the tables of the April 2026 rollout and exist for restoring a
pre-encryption dump.

Columns are discovered from ``Base.metadata``: every column whose type is
``EncryptedString`` or ``EncryptedJSON``, in every model under ``app.db.models``.
A new encrypted column is covered without editing this script.

Report columns: current = decrypts with ENCRYPTION_KEY; old = decrypts only
with ENCRYPTION_KEY_PREVIOUS; invalid = no valid token under any configured key
(under --verify without ENCRYPTION_KEY_PREVIOUS, old-key values count here).

Modes:
    (default)   rotate: re-wrap every value still under ENCRYPTION_KEY_PREVIOUS
                with MultiFernet.rotate (plaintext unchanged), commit per batch.
    --dry-run   classify and count only; writes nothing.
    --verify    read-only; decrypt every value with ONLY the current key.
                Exit 0 only if every non-null value is under the current key.

Rotate and --dry-run refuse to run without ENCRYPTION_KEY_PREVIOUS.

Safety:
    * Values are read and written raw (Core, typed as Text), so the column's
      TypeDecorator never decrypts or re-encrypts them.
    * Rows are walked by primary key (keyset), never OFFSET.
    * The UPDATE matches the token it read (compare-and-swap): a value the app
      changed in between is left alone (the app writes under the current key).
    * ORM ``onupdate`` columns (``updated_at``) are kept as they were. Tables
      with a database trigger on UPDATE (platform_admins, session_ratings)
      still get ``updated_at`` bumped by the trigger.
    * A value that is no valid token under either key is never rewritten; it is
      listed (table, column, primary key) and the run exits 3.
    * A value already under the current key is skipped, so a re-run after a
      crash resumes where it stopped and a second full run writes nothing.

Exit codes: 0 done / all under the current key; 2 refused or bad arguments
(nothing ran); 3 invalid values found, or (--verify) values not under the
current key; 1 crash (traceback).

Progress is printed per batch and per table while it runs.

Before rotating, EVERY app container (api, worker, any service that loads the
app .env) must already run with the new ENCRYPTION_KEY and the old key as
ENCRYPTION_KEY_PREVIOUS: a process holding only the old key cannot read the
re-wrapped values. Full runbook: docs/sop/cd_drop_oneoff_backfills.md.

Usage (in the api container, with the environment's .env):
    python /app/scripts/rotate_encryption_key.py --dry-run
    python /app/scripts/rotate_encryption_key.py
    python /app/scripts/rotate_encryption_key.py --verify
"""

from __future__ import annotations

import argparse
import importlib
import os
import pkgutil
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sqlalchemy as sa  # noqa: E402
from cryptography.fernet import Fernet, InvalidToken, MultiFernet  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

from app.core.encryption import EncryptedJSON, EncryptedString  # noqa: E402

ROTATE, DRY_RUN, VERIFY = "rotate", "dry-run", "verify"
MAX_LISTED_INVALID = 200
EXIT_OK, EXIT_CRASH, EXIT_REFUSED, EXIT_NOT_CLEAN = 0, 1, 2, 3


@dataclass(frozen=True)
class EncryptedTable:
    table: sa.Table
    pk: tuple[sa.Column, ...]
    columns: tuple[sa.Column, ...]


@dataclass
class ColumnStats:
    current: int = 0
    old: int = 0
    invalid: int = 0
    rotated: int = 0
    changed_concurrently: int = 0


@dataclass
class Report:
    stats: dict[tuple[str, str], ColumnStats] = field(default_factory=dict)
    invalid: list[tuple[str, str, tuple]] = field(default_factory=list)

    def col(self, table: str, column: str) -> ColumnStats:
        return self.stats.setdefault((table, column), ColumnStats())

    @property
    def invalid_total(self) -> int:
        return sum(s.invalid for s in self.stats.values())

    @property
    def old_total(self) -> int:
        return sum(s.old for s in self.stats.values())

    @property
    def rotated_total(self) -> int:
        return sum(s.rotated for s in self.stats.values())


def load_all_models() -> sa.MetaData:
    """Import the model registry and every module under app.db.models."""
    import app.db.models as models_pkg
    from app.db.base import Base

    for mod in pkgutil.iter_modules(models_pkg.__path__):
        importlib.import_module(f"{models_pkg.__name__}.{mod.name}")
    return Base.metadata


def discover_encrypted_tables(metadata: sa.MetaData) -> list[EncryptedTable]:
    """Every table with at least one EncryptedString / EncryptedJSON column."""
    found: list[EncryptedTable] = []
    for table in sorted(metadata.tables.values(), key=lambda t: t.fullname):
        cols = tuple(
            c for c in table.columns if isinstance(c.type, EncryptedString | EncryptedJSON)
        )
        if not cols:
            continue
        pk = tuple(table.primary_key.columns)
        if not pk:
            raise RuntimeError(
                f"{table.fullname} has encrypted columns but no primary key; cannot walk it safely"
            )
        found.append(EncryptedTable(table=table, pk=pk, columns=cols))
    return found


def _classify(token: str, current: Fernet, previous: Fernet | None) -> str:
    raw = token.encode()
    try:
        current.decrypt(raw)
        return "current"
    except InvalidToken:
        pass
    if previous is not None:
        try:
            previous.decrypt(raw)
            return "old"
        except InvalidToken:
            pass
    return "invalid"


def _raw(col: sa.Column) -> sa.ColumnElement:
    # type_coerce to Text: SQL is unchanged, but the TypeDecorator is bypassed.
    return sa.type_coerce(col, sa.Text())


def _keyset_after(pk: Sequence[sa.Column], last: tuple) -> sa.ColumnElement:
    if len(pk) == 1:
        return pk[0] > sa.bindparam(None, last[0], type_=pk[0].type)
    return sa.tuple_(*pk) > sa.tuple_(
        *[sa.bindparam(None, v, type_=c.type) for c, v in zip(pk, last, strict=True)]
    )


def swap_token(
    conn: sa.Connection, et: EncryptedTable, col: sa.Column, pk_values: tuple, old: str, new: str
) -> int:
    """UPDATE one value from ``old`` to ``new`` raw token; returns rows changed (0 or 1)."""
    values: dict = {col.name: sa.literal(new, sa.Text())}
    # Keep onupdate columns (e.g. updated_at) as they are: rotation is not an edit.
    for c in et.table.columns:
        if c.name != col.name and (c.onupdate is not None or c.server_onupdate is not None):
            values[c.name] = c
    stmt = (
        sa.update(et.table)
        .where(
            *[
                c == sa.bindparam(None, v, type_=c.type)
                for c, v in zip(et.pk, pk_values, strict=True)
            ]
        )
        .where(_raw(col) == sa.literal(old, sa.Text()))
        .values(values)
    )
    return conn.execute(stmt).rowcount


def process(
    engine: Engine,
    targets: Iterable[EncryptedTable],
    mode: str,
    current_key: str,
    previous_key: str | None,
    batch_size: int = 500,
    out: TextIO | None = None,
) -> Report:
    current = Fernet(current_key.encode())
    previous = Fernet(previous_key.encode()) if previous_key else None
    # previous only labels values as "old" vs "invalid"; verify still passes
    # only when every value decrypts with the current key alone.
    rotator = MultiFernet([current, previous]) if previous is not None else None
    report = Report()

    for et in targets:
        tname = et.table.fullname
        for col in et.columns:
            report.col(tname, col.name)
        last: tuple | None = None
        seen = 0
        while True:
            stmt = (
                sa.select(*et.pk, *[_raw(c).label(f"enc_{i}") for i, c in enumerate(et.columns)])
                .order_by(*et.pk)
                .limit(batch_size)
            )
            if last is not None:
                stmt = stmt.where(_keyset_after(et.pk, last))
            with engine.begin() as conn:  # one transaction (commit) per batch
                rows = conn.execute(stmt).all()
                for row in rows:
                    pk_values = tuple(row[: len(et.pk)])
                    for i, col in enumerate(et.columns):
                        token = row[len(et.pk) + i]
                        if token is None:
                            continue
                        stats = report.col(tname, col.name)
                        kind = _classify(token, current, previous)
                        if kind == "current":
                            stats.current += 1
                        elif kind == "invalid":
                            stats.invalid += 1
                            if len(report.invalid) < MAX_LISTED_INVALID:
                                report.invalid.append((tname, col.name, pk_values))
                        else:
                            stats.old += 1
                            if mode == ROTATE:
                                assert rotator is not None
                                new = rotator.rotate(token.encode()).decode()
                                if swap_token(conn, et, col, pk_values, token, new):
                                    stats.rotated += 1
                                else:
                                    stats.changed_concurrently += 1
            if not rows:
                break
            seen += len(rows)
            last = tuple(rows[-1][: len(et.pk)])
            if out is not None:
                print(f"  {tname}: {seen} rows scanned", file=out, flush=True)
        if out is not None:
            print(f"done {tname}: {seen} rows", file=out, flush=True)
    return report


def print_report(report: Report, mode: str, out: TextIO) -> None:
    print(f"mode: {mode}", file=out)
    header = (
        f"{'table.column':<55} {'current':>8} {'old':>8} {'invalid':>8} {'rotated':>8} {'raced':>6}"
    )
    print(header, file=out)
    for (table, column), s in sorted(report.stats.items()):
        print(
            f"{table + '.' + column:<55} {s.current:>8} {s.old:>8} {s.invalid:>8} {s.rotated:>8} {s.changed_concurrently:>6}",
            file=out,
        )
    print(
        f"columns: {len(report.stats)}  old-key values: {report.old_total}  "
        f"rotated: {report.rotated_total}  invalid: {report.invalid_total}",
        file=out,
    )
    if report.invalid:
        print("INVALID values (not a token under any configured key; NOT rewritten):", file=out)
        for table, column, pk in report.invalid:
            print(f"  {table}.{column} pk={pk!r}", file=out)
        extra = report.invalid_total - len(report.invalid)
        if extra > 0:
            print(f"  ... and {extra} more", file=out)


def exit_code(report: Report, mode: str) -> int:
    if report.invalid_total:
        return EXIT_NOT_CLEAN
    if mode == VERIFY and report.old_total:
        return EXIT_NOT_CLEAN
    return EXIT_OK


def main(argv: Sequence[str] | None = None, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", help="count only, write nothing")
    group.add_argument(
        "--verify", action="store_true", help="read-only: everything under the current key?"
    )
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args(argv)
    mode = VERIFY if args.verify else DRY_RUN if args.dry_run else ROTATE

    current_key = os.environ.get("ENCRYPTION_KEY", "")
    previous_key = os.environ.get("ENCRYPTION_KEY_PREVIOUS", "") or None
    if not current_key:
        print("ENCRYPTION_KEY is not set.", file=out)
        return EXIT_REFUSED
    if mode != VERIFY:
        if not previous_key:
            print(f"Refusing {mode}: ENCRYPTION_KEY_PREVIOUS is not set.", file=out)
            return EXIT_REFUSED
        if previous_key == current_key:
            print(f"Refusing {mode}: ENCRYPTION_KEY_PREVIOUS equals ENCRYPTION_KEY.", file=out)
            return EXIT_REFUSED
    if args.batch_size < 1:
        print("--batch-size must be >= 1", file=out)
        return EXIT_REFUSED

    from app.core.config import settings

    targets = discover_encrypted_tables(load_all_models())
    engine = sa.create_engine(settings.DATABASE_URL)
    try:
        print(f"{mode}: {len(targets)} tables, batch size {args.batch_size}", file=out, flush=True)
        report = process(engine, targets, mode, current_key, previous_key, args.batch_size, out=out)
    finally:
        engine.dispose()
    print_report(report, mode, out)
    return exit_code(report, mode)


if __name__ == "__main__":
    sys.exit(main())
