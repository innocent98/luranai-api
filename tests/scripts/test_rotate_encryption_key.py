"""scripts/rotate_encryption_key.py: key rotation over every encrypted column.

The Postgres tests run the real rotation against mirror tables in a throwaway
schema (primary key + the real model's encrypted columns + updated_at), so the
shared test tables and their rows, encrypted under the session key, are never
touched. Values are written through the real column types under the "old" key,
the way the app wrote them, and read back through those types under the "new"
key alone.
"""

import importlib.util
import io
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from cryptography.fernet import Fernet, MultiFernet

from app.core.encryption import EncryptedJSON, EncryptedString
from app.db.models.lead import Lead
from app.db.models.referral import Marketer

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "rotate_encryption_key.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("rotate_encryption_key", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rot = _load_script()

OLD_KEY = Fernet.generate_key().decode()
NEW_KEY = Fernet.generate_key().decode()

# Tables the five backfill_encrypt_*.py scripts never touched.
OUTSIDE_THE_BACKFILLS = {
    "audit_reports",
    "leads",
    "marketers",
    "message_attachments",
    "session_ratings",
    "tenant_sales_agent_config",
    "whatsapp_chats",
    "whatsapp_connections",
    "whatsapp_contact_exclusions",
}


def _use_keys(monkeypatch, current, previous=None, strict=False):
    monkeypatch.setenv("ENCRYPTION_KEY", current)
    if previous:
        monkeypatch.setenv("ENCRYPTION_KEY_PREVIOUS", previous)
    else:
        monkeypatch.delenv("ENCRYPTION_KEY_PREVIOUS", raising=False)
    monkeypatch.setenv("ENCRYPTION_MIGRATION_MODE", "false" if strict else "true")


# ---------------------------------------------------------------------------
# Discovery (no database)
# ---------------------------------------------------------------------------


def test_discovers_every_encrypted_column_including_tables_the_backfills_missed():
    targets = rot.discover_encrypted_tables(rot.load_all_models())
    found = {t.table.name: {c.name for c in t.columns} for t in targets}

    assert OUTSIDE_THE_BACKFILLS <= set(found)
    assert found["leads"] == {"name", "email"}
    assert found["marketers"] == {"email", "bank_code", "account_number", "account_name"}
    assert "reply_to_snapshot" in found["messages"]  # added after the April 2026 backfills

    # Independent count: every Encrypted* column on every mapped model.
    from app.db.base import Base

    expected = {
        (m.local_table.name, c.name)
        for m in Base.registry.mappers
        for c in m.local_table.columns
        if isinstance(c.type, EncryptedString | EncryptedJSON)
    }
    assert {(t, c) for t, cols in found.items() for c in cols} == expected


def test_payment_transactions_encrypted_columns_are_all_covered_by_rotation():
    """The provider payload lives only in ``paystack_data_encrypted`` now: rotation and --verify
    must cover it. The two plaintext helper columns hold no PII (bookkeeping keys; a keyed hash)
    and are deliberately not encrypted, so they must not be (or need to be) discovered."""
    targets = rot.discover_encrypted_tables(rot.load_all_models())
    cols = {c.name for t in targets if t.table.name == "payment_transactions" for c in t.columns}
    assert cols == {"authorization_code", "paystack_data_encrypted"}


def test_discovery_refuses_a_table_without_primary_key():
    md = sa.MetaData()
    sa.Table("no_pk", md, sa.Column("secret", EncryptedString))
    with pytest.raises(RuntimeError, match="no primary key"):
        rot.discover_encrypted_tables(md)


@pytest.mark.parametrize(
    ("argv", "previous", "message"),
    [
        ([], None, "ENCRYPTION_KEY_PREVIOUS is not set"),
        (["--dry-run"], None, "ENCRYPTION_KEY_PREVIOUS is not set"),
        ([], NEW_KEY, "equals ENCRYPTION_KEY"),
    ],
)
def test_rotate_and_dry_run_refuse_without_a_distinct_previous_key(
    monkeypatch, argv, previous, message
):
    _use_keys(monkeypatch, NEW_KEY, previous)
    out = io.StringIO()
    assert rot.main(argv, out=out) == 2
    assert message in out.getvalue()


# ---------------------------------------------------------------------------
# Rotation against Postgres (throwaway schema)
# ---------------------------------------------------------------------------


def _mirror(source: sa.Table, md: sa.MetaData, schema: str) -> sa.Table:
    cols = []
    for c in source.columns:
        if c.primary_key or isinstance(c.type, EncryptedString | EncryptedJSON):
            cols.append(sa.Column(c.name, c.type, primary_key=c.primary_key))
    cols.append(sa.Column("updated_at", sa.DateTime(timezone=True), onupdate=sa.func.now()))
    return sa.Table(source.name, md, *cols, schema=schema)


@pytest.fixture
def scratch(pg_engine):
    schema = f"rot_{uuid.uuid4().hex[:10]}"
    md = sa.MetaData()
    leads = _mirror(Lead.__table__, md, schema)
    marketers = _mirror(Marketer.__table__, md, schema)
    pairs = sa.Table(  # composite primary key + EncryptedJSON
        "pairs",
        md,
        sa.Column("a", sa.Integer, primary_key=True),
        sa.Column("b", sa.String(10), primary_key=True),
        sa.Column("payload", EncryptedJSON),
        sa.Column("note", EncryptedString),
        sa.Column("updated_at", sa.DateTime(timezone=True), onupdate=sa.func.now()),
        schema=schema,
    )
    with pg_engine.begin() as conn:
        conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    md.create_all(pg_engine)
    try:
        yield {"md": md, "leads": leads, "marketers": marketers, "pairs": pairs}
    finally:
        with pg_engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))


STAMP = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _seed(engine, t, monkeypatch):
    """Write rows through the real column types under OLD_KEY (as the app did)."""
    _use_keys(monkeypatch, OLD_KEY)
    leads = [
        {
            "id": uuid.uuid4(),
            "name": f"Lead {i}",
            "email": f"lead{i}@example.com",
            "updated_at": STAMP,
        }
        for i in range(5)
    ]
    leads.append({"id": uuid.uuid4(), "name": None, "email": None, "updated_at": STAMP})
    marketer = {
        "id": uuid.uuid4(),
        "email": "placeholder@example.com",
        "bank_code": "000",
        "account_number": "0000000000",
        "account_name": None,
        "updated_at": STAMP,
    }
    pairs = [
        {"a": 1, "b": "x", "payload": {"k": [1, 2]}, "note": "one", "updated_at": STAMP},
        {"a": 1, "b": "y", "payload": None, "note": "two", "updated_at": STAMP},
        {"a": 2, "b": "x", "payload": {"k": "v"}, "note": None, "updated_at": STAMP},
        # batch_size=2 puts the page boundary between (1, "y") and (1, "z"):
        # the keyset must not skip or repeat rows sharing the first key column.
        {"a": 1, "b": "z", "payload": {"k": 3}, "note": "three", "updated_at": STAMP},
    ]
    with engine.begin() as conn:
        conn.execute(sa.insert(t["leads"]), leads)
        conn.execute(sa.insert(t["marketers"]), [marketer])
        conn.execute(sa.insert(t["pairs"]), pairs)
    return leads, marketer, pairs


def _raw_values(engine, table):
    cols = [sa.type_coerce(c, sa.Text()) for c in table.columns if c.name != "updated_at"]
    pk = list(table.primary_key.columns)
    with engine.connect() as conn:
        return conn.execute(sa.select(*cols).order_by(*pk)).all()


def _run(engine, t, mode, current, previous, batch_size=2):
    targets = rot.discover_encrypted_tables(t["md"])
    report = rot.process(engine, targets, mode, current, previous, batch_size=batch_size)
    return report, rot.exit_code(report, mode)


def test_rotation_rewraps_old_values_keeps_plaintext_and_passes_verify(
    pg_engine, scratch, monkeypatch
):
    leads, marketer, pairs = _seed(pg_engine, scratch, monkeypatch)

    # Before: verify fails, everything non-null is still under the old key.
    report, code = _run(pg_engine, scratch, rot.VERIFY, NEW_KEY, OLD_KEY)
    assert code == rot.EXIT_NOT_CLEAN
    assert report.stats[(scratch["leads"].fullname, "name")].old == 5
    assert report.stats[(scratch["marketers"].fullname, "account_number")].old == 1
    assert (
        report.old_total == 10 + 3 + 6
    )  # leads 5+5, marketer 3 non-null, pairs 2 payloads + 2 notes

    report, code = _run(pg_engine, scratch, rot.ROTATE, NEW_KEY, OLD_KEY)
    assert code == 0
    assert report.rotated_total == report.old_total == 19
    assert report.invalid_total == 0

    report, code = _run(pg_engine, scratch, rot.VERIFY, NEW_KEY, None)
    assert code == 0, report.stats
    assert report.old_total == 0 and report.invalid_total == 0

    # Plaintext unchanged, readable with the NEW key alone in strict mode.
    _use_keys(monkeypatch, NEW_KEY, strict=True)
    with pg_engine.connect() as conn:
        got_leads = {r.id: r for r in conn.execute(sa.select(scratch["leads"]))}
        got_marketer = conn.execute(sa.select(scratch["marketers"])).one()
        got_pairs = {(r.a, r.b): r for r in conn.execute(sa.select(scratch["pairs"]))}
    for lead in leads:
        assert got_leads[lead["id"]].name == lead["name"]
        assert got_leads[lead["id"]].email == lead["email"]
        assert got_leads[lead["id"]].updated_at == STAMP  # rotation is not an edit
    assert got_marketer.account_number == "0000000000"
    assert got_marketer.bank_code == "000"
    assert got_marketer.account_name is None
    assert got_marketer.updated_at == STAMP
    for p in pairs:
        row = got_pairs[(p["a"], p["b"])]
        assert row.payload == p["payload"]
        assert row.note == p["note"]
        assert row.updated_at == STAMP


def test_nulls_are_left_alone_and_a_second_run_is_a_noop(pg_engine, scratch, monkeypatch):
    _seed(pg_engine, scratch, monkeypatch)
    _run(pg_engine, scratch, rot.ROTATE, NEW_KEY, OLD_KEY)
    before = {
        name: _raw_values(pg_engine, scratch[name]) for name in ("leads", "marketers", "pairs")
    }

    report, code = _run(pg_engine, scratch, rot.ROTATE, NEW_KEY, OLD_KEY)
    assert code == 0
    assert report.rotated_total == 0 and report.old_total == 0

    after = {
        name: _raw_values(pg_engine, scratch[name]) for name in ("leads", "marketers", "pairs")
    }
    assert after == before  # byte-identical tokens
    null_lead = [r._mapping for r in after["leads"] if r._mapping["name"] is None]
    assert len(null_lead) == 1 and null_lead[0]["email"] is None


def test_dry_run_counts_and_writes_nothing(pg_engine, scratch, monkeypatch):
    _seed(pg_engine, scratch, monkeypatch)
    before = _raw_values(pg_engine, scratch["leads"])
    report, code = _run(pg_engine, scratch, rot.DRY_RUN, NEW_KEY, OLD_KEY)
    assert code == 0
    assert report.old_total == 19 and report.rotated_total == 0
    assert _raw_values(pg_engine, scratch["leads"]) == before


def test_a_value_under_no_key_fails_loudly_and_is_not_rewritten(pg_engine, scratch, monkeypatch):
    leads, _, _ = _seed(pg_engine, scratch, monkeypatch)
    bad_id = uuid.uuid4()
    with pg_engine.begin() as conn:  # plaintext / foreign-key junk written raw, bypassing the type
        conn.execute(
            sa.insert(scratch["leads"]).values(
                id=bad_id,
                name=sa.literal("plain text name", sa.Text()),
                email=sa.literal(Fernet(Fernet.generate_key()).encrypt(b"x").decode(), sa.Text()),
            )
        )

    report, code = _run(pg_engine, scratch, rot.ROTATE, NEW_KEY, OLD_KEY)
    assert code == rot.EXIT_NOT_CLEAN
    assert report.invalid_total == 2
    assert {(c, pk) for _, c, pk in report.invalid} == {("name", (bad_id,)), ("email", (bad_id,))}
    assert report.rotated_total == 19  # everything else still rotated

    with pg_engine.connect() as conn:
        raw = conn.execute(
            sa.select(sa.type_coerce(scratch["leads"].c.name, sa.Text())).where(
                scratch["leads"].c.id == bad_id
            )
        ).scalar_one()
    assert raw == "plain text name"

    out = io.StringIO()
    rot.print_report(report, rot.ROTATE, out)
    assert "INVALID values" in out.getvalue() and str(bad_id) in out.getvalue()

    report, code = _run(pg_engine, scratch, rot.VERIFY, NEW_KEY, None)
    assert code == rot.EXIT_NOT_CLEAN and report.invalid_total == 2


def test_swap_skips_a_value_the_app_changed_in_between(pg_engine, scratch, monkeypatch):
    """A real app write lands between the script's read and its UPDATE."""
    leads, _, _ = _seed(pg_engine, scratch, monkeypatch)
    et = next(
        t for t in rot.discover_encrypted_tables(scratch["md"]) if t.table is scratch["leads"]
    )
    table = scratch["leads"]
    lead_id = leads[0]["id"]
    with pg_engine.connect() as conn:  # the script's read
        stale = conn.execute(
            sa.select(sa.type_coerce(table.c.name, sa.Text())).where(table.c.id == lead_id)
        ).scalar_one()
    rewrapped = MultiFernet([Fernet(NEW_KEY), Fernet(OLD_KEY)]).rotate(stale.encode()).decode()

    _use_keys(monkeypatch, NEW_KEY, OLD_KEY)  # the app, already on the new key, edits the row
    with pg_engine.begin() as conn:
        conn.execute(sa.update(table).where(table.c.id == lead_id).values(name="Edited by app"))

    with pg_engine.begin() as conn:
        assert rot.swap_token(conn, et, table.c.name, (lead_id,), stale, rewrapped) == 0

    _use_keys(monkeypatch, NEW_KEY, strict=True)
    with pg_engine.connect() as conn:
        name = conn.execute(sa.select(table.c.name).where(table.c.id == lead_id)).scalar_one()
    assert name == "Edited by app"  # the app's write survived


def test_cli_verify_rotate_verify_exit_codes(pg_engine, scratch, monkeypatch):
    _seed(pg_engine, scratch, monkeypatch)
    monkeypatch.setattr(rot, "load_all_models", lambda: scratch["md"])

    _use_keys(monkeypatch, NEW_KEY)
    out = io.StringIO()
    assert rot.main(["--verify", "--batch-size", "2"], out=out) == rot.EXIT_NOT_CLEAN
    assert "invalid: 19" in out.getvalue()  # no previous key: old-key values count as invalid

    _use_keys(monkeypatch, NEW_KEY, OLD_KEY)
    out = io.StringIO()
    assert rot.main(["--batch-size", "2"], out=out) == rot.EXIT_OK
    text = out.getvalue()
    assert "rotated: 19" in text and "rows scanned" in text and "done " in text

    _use_keys(monkeypatch, NEW_KEY)
    out = io.StringIO()
    assert rot.main(["--verify"], out=out) == rot.EXIT_OK
    assert "old-key values: 0" in out.getvalue() and "invalid: 0" in out.getvalue()
