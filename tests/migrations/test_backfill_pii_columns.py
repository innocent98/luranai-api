"""Regression: the CD pii backfill runs at an intermediate alembic revision.

CD runs `alembic upgrade 145bebe88ecb`, then the backfill scripts, and only then
`alembic upgrade head`. A bare `select(CustomerUser)` compiles against every column of
the CURRENT model, including columns that later migrations add (`location_country_code`,
`explore_location_choice`, `explore_personalisation_enabled` from explore_b0_location,
and `avatar_url`), and crashes the deploy with UndefinedColumn on a database that is not
at head yet.

This runs the real script `main()` against a fake session and inspects the first
statement it actually executes (the customer_users query), so reverting the script to a
bare select fails the test.
"""

import importlib.util
from pathlib import Path

from sqlalchemy.dialects import postgresql

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backfill_encrypt_pii.py"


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


def _run_script_and_capture_first_sql() -> str:
    spec = importlib.util.spec_from_file_location("backfill_encrypt_pii", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    session = _FakeSession()
    module.create_engine = lambda *_a, **_k: object()
    module.sessionmaker = lambda **_k: (lambda: session)
    module.main()

    # customers, visitors and the first visitor_sessions batch.
    assert len(session.statements) >= 1
    return str(session.statements[0].compile(dialect=postgresql.dialect()))


def test_pii_backfill_selects_only_the_columns_it_needs():
    sql = _run_script_and_capture_first_sql()
    assert "FROM customer_users" in sql
    for later in (
        "location_country_code",
        "explore_location_choice",
        "explore_personalisation_enabled",
        "avatar_url",
    ):
        assert f"customer_users.{later}" not in sql
    for needed in ("email", "full_name", "email_hash"):
        assert f"customer_users.{needed}" in sql
