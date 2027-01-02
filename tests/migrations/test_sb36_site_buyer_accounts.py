"""sb36_site_buyer_accounts: buyer accounts, emailed links, sessions, the orders' email hash and the
per-site "buyers must sign in" switch."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Table, inspect

from app.db.base import Base
from app.db.models import site_commerce  # noqa: F401  (registers the tables)
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb35_site_order_stages"
REVISION = "sb36_site_buyer_accounts"
TABLES = {"site_accounts", "site_login_links", "site_sessions"}
COLUMNS = {("site_orders", "buyer_email_hash"), ("sites", "buyers_must_sign_in")}
INDEX = "ix_site_orders_buyer_email"


def _present(engine) -> tuple[set[str], set[tuple[str, str]], bool]:
    inspector = inspect(engine)
    return (
        TABLES & set(inspector.get_table_names()),
        {(t, c) for t, c in COLUMNS if c in {x["name"] for x in inspector.get_columns(t)}},
        INDEX in {i["name"] for i in inspector.get_indexes("site_orders")},
    )


def test_round_trip(scratch_db):
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1
    assert scripts.get_revision(REVISION).down_revision == PRIOR

    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert _present(scratch_db) == (set(), set(), False)
    for _ in range(2):
        command.upgrade(cfg, REVISION)
        assert _present(scratch_db) == (TABLES, COLUMNS, True)
        command.downgrade(cfg, PRIOR)
        assert _present(scratch_db) == (set(), set(), False)

    # running it over itself is harmless, and it leaves what the models describe
    command.upgrade(cfg, REVISION)
    command.stamp(cfg, PRIOR)
    command.upgrade(cfg, REVISION)
    assert _present(scratch_db) == (TABLES, COLUMNS, True)
    links = inspect(scratch_db).get_indexes("site_login_links")
    assert ["created_at"] in [i["column_names"] for i in links]  # the platform's daily count
    with scratch_db.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)

    names = TABLES | {c for _, c in COLUMNS} | {INDEX}

    def mine(entry) -> bool:
        parts = entry if isinstance(entry, list) else [entry]
        for part in parts:
            words = " ".join(
                p.name if isinstance(p, Table) else str(p) for p in part[1:] if p is not None
            )
            table = next(
                (p.table.name for p in part[1:] if getattr(p, "table", None) is not None), None
            )
            if table in TABLES or any(name in words for name in names):
                return True
        return False

    assert [d for d in diff if mine(d)] == []
