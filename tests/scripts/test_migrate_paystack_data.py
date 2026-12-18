"""scripts/migrate_paystack_data.py: move the plaintext paystack_data off the rows, then clear it.

Runs the real script against a mirror of payment_transactions in a throwaway Postgres schema
(the columns the script touches, with the real column types), so the shared test tables are
never touched. Payloads here are placeholders; the tests also check no value reaches the output.
"""

import importlib.util
import io
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from app.core.encryption import EncryptedString, encrypt_field
from app.db.models.payment import PaymentTransaction
from app.services.billing.payment_data import card_fingerprint, stripped_payload_json

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "migrate_paystack_data.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("migrate_paystack_data", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


mig = _load_script()

STAMP = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
PII = ("buyer@example.com", "CUS_placeholder", "203.0.113.9", "4081", "SIG_placeholder_card_a")

CHARGE = {
    "status": "success",
    "reference": "ref_placeholder",
    "amount": 5000000,
    "currency": "NGN",
    "channel": "card",
    "paid_at": "2026-12-01T12:00:00.000Z",
    "ip_address": "203.0.113.9",
    "customer": {"email": "buyer@example.com", "customer_code": "CUS_placeholder"},
    "authorization": {
        "authorization_code": "AUTH_placeholder",
        "last4": "4081",
        "signature": "SIG_placeholder_card_a",
    },
}
OFFER = {"offer_id": "11111111-1111-1111-1111-111111111111", "provider_plan_id": "PLN_x"}
CREDIT = {
    "upgrade_credit_minor": 750,
    "credit_period_start": "2026-11-16T12:00:00+00:00",
    "credit_old_subscription_id": "4242",
    "credit_created_at": "2026-12-01T12:00:00+00:00",
}


@pytest.fixture
def scratch(pg_engine):
    schema = f"mig_{uuid.uuid4().hex[:10]}"
    md = sa.MetaData()
    table = sa.Table(
        "payment_transactions",
        md,
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column("paystack_data", JSON(none_as_null=True)),
        sa.Column("paystack_data_encrypted", EncryptedString),
        sa.Column("billing_meta", JSON(none_as_null=True)),
        sa.Column("card_fingerprint_hash", sa.String(64)),
        sa.Column("updated_at", sa.DateTime(timezone=True), onupdate=sa.func.now()),
        schema=schema,
    )
    with pg_engine.begin() as conn:
        conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    md.create_all(pg_engine)
    try:
        yield table
    finally:
        with pg_engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))


def _seed(engine, table, plaintext="sql_null", **cols) -> uuid.UUID:
    row_id = uuid.uuid4()
    values = {"id": row_id, "updated_at": STAMP, **cols}
    if plaintext == "json_null":
        values["paystack_data"] = sa.literal_column("'null'::json")
    elif plaintext != "sql_null":
        values["paystack_data"] = plaintext
    with engine.begin() as conn:
        conn.execute(sa.insert(table).values(values))
    return row_id


def _row(engine, table, row_id):
    t = table.c
    with engine.connect() as conn:
        return conn.execute(
            sa.select(
                sa.cast(t.paystack_data, sa.Text).label("plain"),
                t.paystack_data_encrypted,
                sa.type_coerce(t.paystack_data_encrypted, sa.Text).label("token"),
                t.billing_meta,
                t.card_fingerprint_hash,
                t.updated_at,
            ).where(t.id == row_id)
        ).one()


def _run(engine, table, mode=mig.MIGRATE, batch_size=2):
    out = io.StringIO()
    report = mig.process(engine, table, mode, batch_size, out)
    mig.print_report(report, mode, out)
    return report, out.getvalue()


@pytest.fixture
def seeded(pg_engine, scratch):
    """One row of every kind the old code produced, plus the ones that must be left alone."""
    e, t = pg_engine, scratch
    ids = {
        "charge": _seed(e, t, CHARGE),
        "backfilled": _seed(e, t, CHARGE, paystack_data_encrypted=stripped_payload_json(CHARGE)),
        "offer": _seed(e, t, OFFER),
        "credit": _seed(e, t, CREDIT),
        "out_of_order": _seed(e, t, {"out_of_order": True}),
        "json_null": _seed(e, t, "json_null"),
        "merge": _seed(e, t, {**OFFER, "out_of_order": True}, billing_meta={"out_of_order": False}),
        "new_style": _seed(e, t, "sql_null", billing_meta=CREDIT, card_fingerprint_hash="f" * 64),
    }
    return e, t, ids


def test_migrates_every_kind_of_row_and_clears_the_plaintext(seeded):
    e, t, ids = seeded
    report, _ = _run(e, t)

    charge = _row(e, t, ids["charge"])
    assert charge.plain is None
    assert json.loads(charge.paystack_data_encrypted) == json.loads(stripped_payload_json(CHARGE))
    assert charge.card_fingerprint_hash == card_fingerprint("SIG_placeholder_card_a")
    assert charge.billing_meta is None
    assert charge.updated_at == STAMP  # a migration is not an edit

    backfilled = _row(e, t, ids["backfilled"])
    assert (
        backfilled.plain is None
        and backfilled.card_fingerprint_hash == charge.card_fingerprint_hash
    )

    assert _row(e, t, ids["offer"]).billing_meta == OFFER
    assert _row(e, t, ids["offer"]).paystack_data_encrypted is None
    assert _row(e, t, ids["credit"]).billing_meta == CREDIT
    assert _row(e, t, ids["out_of_order"]).billing_meta == {"out_of_order": True}
    assert _row(e, t, ids["json_null"]).plain is None
    # An existing billing_meta wins over the legacy key; the other legacy keys come across.
    assert _row(e, t, ids["merge"]).billing_meta == {**OFFER, "out_of_order": False}
    # Bookkeeping-only payloads hold no PII: kept as the rollback mirror, billing_meta filled.
    assert json.loads(_row(e, t, ids["offer"]).plain) == OFFER
    assert json.loads(_row(e, t, ids["credit"]).plain) == CREDIT
    assert json.loads(_row(e, t, ids["merge"]).plain) == {**OFFER, "out_of_order": True}

    untouched = _row(e, t, ids["new_style"])  # SQL NULL plaintext: not a candidate
    assert untouched.billing_meta == CREDIT and untouched.card_fingerprint_hash == "f" * 64

    assert report.scanned == 7 and report.cleared == 2  # charge + backfilled; 1 JSON null
    assert report.kept_mirror == 4
    assert report.json_null_cleared == 1 and report.failed_total == 0
    assert mig.exit_code(report, mig.MIGRATE) == 0


def test_no_payload_value_is_ever_printed(seeded):
    e, t, _ = seeded
    _, dry = _run(e, t, mig.DRY_RUN)
    _, real = _run(e, t)
    verify_out = io.StringIO()
    mig.print_report(mig.verify(e, t), mig.VERIFY, verify_out)
    for output in (dry, real, verify_out.getvalue()):
        for value in PII:
            assert value not in output


def test_the_encrypted_copy_is_a_token_not_readable_json(seeded):
    e, t, ids = seeded
    _run(e, t)
    token = _row(e, t, ids["charge"]).token
    assert token.startswith("gAAAA") and "ref_placeholder" not in token


def test_second_run_writes_nothing_and_resumes_cleanly(seeded):
    e, t, ids = seeded
    _run(e, t)
    snapshot = {k: tuple(_row(e, t, v)) for k, v in ids.items()}
    report, _ = _run(e, t)
    assert report.cleared == 0 and report.kept_mirror == 4  # only the mirrors are scanned again
    assert report.meta_written == report.encrypted_written == report.fingerprint_written == 0
    assert {k: tuple(_row(e, t, v)) for k, v in ids.items()} == snapshot


def test_dry_run_counts_and_writes_nothing(seeded):
    e, t, ids = seeded
    before = {k: tuple(_row(e, t, v)) for k, v in ids.items()}
    report, out = _run(e, t, mig.DRY_RUN)
    assert {k: tuple(_row(e, t, v)) for k, v in ids.items()} == before
    assert report.scanned == 7 and report.cleared == 2 and report.json_null_cleared == 1
    assert report.encrypted_written == 1 and report.fingerprint_written == 2
    assert report.meta_written == 4
    assert "would clear plaintext: 2" in out


def test_verify_fails_while_plaintext_is_left_and_passes_after(seeded):
    e, t, ids = seeded
    report = mig.verify(e, t, 2)
    assert report.plaintext_left == 2 and mig.exit_code(report, mig.VERIFY) == 3
    _run(e, t)
    report = mig.verify(e, t, 2)
    assert (report.plaintext_left, report.bad_meta, report.bad_encrypted) == (0, 0, 0)
    assert report.scanned == 8 and report.failed_total == 0


def test_verify_flags_a_billing_meta_with_a_foreign_key_and_an_unstripped_copy(pg_engine, scratch):
    e, t = pg_engine, scratch
    bad_meta = _seed(e, t, billing_meta={"offer_id": "x", "customer": "leak"})
    unstripped = _seed(e, t, paystack_data_encrypted=json.dumps({"customer": {"email": "x"}}))
    garbage = _seed(e, t)
    with e.begin() as conn:  # a value that is no token under any key
        conn.execute(
            sa.update(t)
            .where(t.c.id == garbage)
            .values(paystack_data_encrypted=sa.literal("not-a-token", sa.Text))
        )
    report = mig.verify(e, t)
    assert report.bad_meta == 1 and report.bad_encrypted >= 1
    assert {bad_meta, unstripped} <= {i for ids in report.failed.values() for i in ids}


def test_a_row_that_cannot_be_migrated_keeps_its_plaintext_and_fails_the_run(pg_engine, scratch):
    e, t = pg_engine, scratch
    not_object = _seed(e, t, ["not", "an", "object"])
    foreign_meta = _seed(e, t, CHARGE, billing_meta={"customer": "leak"})
    bad_token = _seed(e, t, CHARGE)
    with e.begin() as conn:
        conn.execute(
            sa.update(t)
            .where(t.c.id == bad_token)
            .values(paystack_data_encrypted=sa.literal("not-a-token", sa.Text))
        )
    good = _seed(e, t, {"reference": "g_placeholder", "customer": {"email": "other@example.com"}})

    report, out = _run(e, t)

    assert report.failed["payload_not_an_object"] == [not_object]
    assert report.failed["billing_meta_unknown_keys"] == [foreign_meta]
    assert report.failed["encrypted_copy_unreadable"] == [bad_token]
    for row_id in (not_object, foreign_meta, bad_token):
        assert _row(e, t, row_id).plain is not None  # plaintext untouched
    assert _row(e, t, good).plain is None  # one bad row does not stop the others
    assert mig.exit_code(report, mig.MIGRATE) == 3
    for value in PII:
        assert value not in out


def test_a_row_that_does_not_round_trip_is_rolled_back_and_keeps_its_plaintext(seeded, monkeypatch):
    e, t, ids = seeded
    real = mig._read_back

    def broken(conn, table, row_id, plan):
        if row_id == ids["charge"]:
            raise mig._NoRoundTrip("mismatch")
        return real(conn, table, row_id, plan)

    monkeypatch.setattr(mig, "_read_back", broken)
    report, _ = _run(e, t)

    charge = _row(e, t, ids["charge"])
    assert charge.plain is not None  # plaintext kept
    assert charge.paystack_data_encrypted is None and charge.card_fingerprint_hash is None
    assert report.failed["did_not_round_trip"] == [ids["charge"]]
    assert _row(e, t, ids["backfilled"]).plain is None
    assert mig.exit_code(report, mig.MIGRATE) == 3


def test_a_row_the_app_changed_meanwhile_is_left_alone_and_reported(seeded, monkeypatch):
    e, t, ids = seeded
    real_plan = mig._plan
    newer = {"status": "failed", "reference": "newer_placeholder"}

    def plan_then_app_writes(row):
        plan = real_plan(row)
        if row.id == ids["backfilled"]:  # the app writes between our read and our update
            with e.begin() as conn:
                conn.execute(sa.update(t).where(t.c.id == row.id).values(paystack_data=newer))
        return plan

    monkeypatch.setattr(mig, "_plan", plan_then_app_writes)
    report, _ = _run(e, t)

    raced = _row(e, t, ids["backfilled"])
    assert json.loads(raced.plain) == newer  # the app's value survives
    assert raced.card_fingerprint_hash is None  # nothing from the stale read was written
    assert report.raced == 1 and mig.exit_code(report, mig.MIGRATE) == 3
    monkeypatch.setattr(mig, "_plan", real_plan)
    report, _ = _run(e, t)  # the re-run picks it up
    assert report.raced == 0 and _row(e, t, ids["backfilled"]).plain is None


def test_a_database_error_on_one_row_fails_that_row_only_and_leaks_no_values(seeded, monkeypatch):
    e, t, ids = seeded
    real = mig._read_back

    def boom(conn, table, row_id, plan):
        if row_id == ids["charge"]:
            raise sa.exc.IntegrityError("UPDATE ...", {"p": "buyer@example.com"}, Exception("x"))
        return real(conn, table, row_id, plan)

    monkeypatch.setattr(mig, "_read_back", boom)
    report, out = _run(e, t)

    assert report.failed == {"database_error_IntegrityError": [ids["charge"]]}
    assert _row(e, t, ids["charge"]).plain is not None  # savepoint rolled back, plaintext kept
    assert _row(e, t, ids["backfilled"]).plain is None  # the rest still migrated
    assert mig.exit_code(report, mig.MIGRATE) == 3
    assert "buyer@example.com" not in out


def test_a_crash_prints_the_class_only_never_the_message(monkeypatch):
    def explode(*a, **k):
        raise RuntimeError("secret buyer@example.com")

    monkeypatch.setattr(mig, "process", explode)
    out = io.StringIO()
    assert mig.main([], out=out) == 1
    assert "RuntimeError" in out.getvalue() and "buyer@example.com" not in out.getvalue()


def test_batches_walk_every_row_with_a_tiny_batch_size(pg_engine, scratch):
    e, t = pg_engine, scratch
    ids = [_seed(e, t, {**CHARGE, "reference": f"ref_{i}"}) for i in range(7)]
    report, _ = _run(e, t, batch_size=2)
    assert report.cleared == 7
    assert all(_row(e, t, i).plain is None for i in ids)


def test_the_cli_refuses_without_an_encryption_key(monkeypatch):
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    out = io.StringIO()
    assert mig.main(["--verify"], out=out) == 2
    assert "ENCRYPTION_KEY is not set" in out.getvalue()


def test_the_cli_refuses_a_bad_batch_size():
    assert mig.main(["--batch-size", "0"], out=io.StringIO()) == 2


def test_the_mirror_matches_the_real_columns_the_script_relies_on():
    cols = PaymentTransaction.__table__.c
    for name in ("paystack_data", "billing_meta", "card_fingerprint_hash", "updated_at"):
        assert name in cols
    assert isinstance(cols.paystack_data_encrypted.type, EncryptedString)
    assert cols.paystack_data.type.none_as_null and cols.billing_meta.type.none_as_null
    assert encrypt_field("x")  # the key is configured for this test session


def test_a_plaintext_row_written_behind_the_cursor_fails_the_run(seeded, monkeypatch):
    """The walk is by id; the final recount from the table catches what it missed."""
    e, t, ids = seeded
    real = mig.migrate_batch
    calls = []

    def batch_then_late_write(conn, table, rows, mode, report):
        real(conn, table, rows, mode, report)
        if not calls:  # the app writes a row whose id sorts before the cursor
            calls.append(1)
            with e.begin() as other:
                other.execute(
                    sa.insert(t).values(id=uuid.UUID(int=1), paystack_data=CHARGE, updated_at=STAMP)
                )

    monkeypatch.setattr(mig, "migrate_batch", batch_then_late_write)
    report, out = _run(e, t)

    assert report.plaintext_left == 1 and mig.exit_code(report, mig.MIGRATE) == 3
    assert "recount): 1" in out
    monkeypatch.setattr(mig, "migrate_batch", real)
    report, _ = _run(e, t)  # the re-run picks it up
    assert report.plaintext_left == 0 and mig.exit_code(report, mig.MIGRATE) == 0


def test_verify_treats_the_bookkeeping_mirror_as_clean_and_a_payload_as_not(pg_engine, scratch):
    e, t = pg_engine, scratch
    _seed(e, t, OFFER, billing_meta=OFFER)
    assert mig.verify(e, t).plaintext_left == 0
    _seed(e, t, {**OFFER, "customer": {"email": "x@example.com"}})
    assert mig.verify(e, t).plaintext_left == 1
