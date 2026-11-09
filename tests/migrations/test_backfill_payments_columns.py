"""Regression: the CD backfills run at an intermediate alembic revision.

CD runs `alembic upgrade 145bebe88ecb`, then the backfill scripts, and only then
`alembic upgrade head`. A backfill that does a bare `select(Model)` compiles against
every column of the CURRENT model, including columns that later migrations add (for
payment_transactions: `provider`, from dc10), and crashes the deploy with
UndefinedColumn on a database that is not at head yet.

This runs the real script `main()` against a fake session and inspects the statement
it actually executes, so reverting the script to a bare select fails the test.
"""

import importlib.util
from pathlib import Path

from sqlalchemy.dialects import postgresql

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backfill_encrypt_payments.py"


class _Result:
    def scalars(self):
        return self

    def all(self):
        return []


class _FakeSession:
    def __init__(self):
        self.statements = []

    def execute(self, stmt):
        self.statements.append(stmt)
        return _Result()

    def commit(self):
        pass

    def close(self):
        pass


def _run_script_and_capture_sql() -> str:
    spec = importlib.util.spec_from_file_location("backfill_encrypt_payments", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    session = _FakeSession()
    module.create_engine = lambda *_a, **_k: object()
    module.sessionmaker = lambda **_k: (lambda: session)
    module.main()

    assert len(session.statements) == 1
    return str(session.statements[0].compile(dialect=postgresql.dialect()))


def test_payments_backfill_selects_only_the_columns_it_needs():
    sql = _run_script_and_capture_sql()
    assert "payment_transactions.provider" not in sql
    for needed in ("authorization_code", "paystack_data", "paystack_data_encrypted"):
        assert f"payment_transactions.{needed}" in sql
