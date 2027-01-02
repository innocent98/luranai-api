"""sb37_site_offering_options: option names on items, their combinations, the oversold flag."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Table, inspect, text

from app.db.base import Base
from app.db.models import offering, site_commerce  # noqa: F401  (registers the tables)
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb36_site_buyer_accounts"
REVISION = "sb37_site_offering_options"
TABLE = "offering_variants"
COLUMNS = {("offerings", "option_names"), ("site_orders", "oversold")}


def _present(engine) -> tuple[bool, set[tuple[str, str]]]:
    inspector = inspect(engine)
    return (
        TABLE in inspector.get_table_names(),
        {(t, c) for t, c in COLUMNS if c in {x["name"] for x in inspector.get_columns(t)}},
    )


def test_round_trip(scratch_db):
    scripts = ScriptDirectory.from_config(_cfg())
    assert scripts.get_heads() == [REVISION]
    assert scripts.get_revision(REVISION).down_revision == PRIOR

    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert _present(scratch_db) == (False, set())
    for _ in range(2):
        command.upgrade(cfg, REVISION)
        assert _present(scratch_db) == (True, COLUMNS)
        command.downgrade(cfg, PRIOR)
        assert _present(scratch_db) == (False, set())

    # running it over itself is harmless, and it leaves what the models describe
    command.upgrade(cfg, REVISION)
    command.stamp(cfg, PRIOR)
    command.upgrade(cfg, REVISION)
    assert _present(scratch_db) == (True, COLUMNS)
    with scratch_db.connect() as conn:
        checks = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT conname FROM pg_constraint WHERE conrelid = 'offering_variants'::regclass"
                )
            )
        }
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert {
        "ck_offering_variants_price",
        "ck_offering_variants_stock",
        "uq_offering_variants_values",
    } <= checks

    names = {c for _, c in COLUMNS}

    def mine(entry) -> bool:
        parts = entry if isinstance(entry, list) else [entry]
        for part in parts:
            words = " ".join(
                p.name if isinstance(p, Table) else str(p) for p in part[1:] if p is not None
            )
            table = next(
                (p.table.name for p in part[1:] if getattr(p, "table", None) is not None), None
            )
            if table == TABLE or any(name in words for name in {TABLE, *names}):
                return True
        return False

    assert [d for d in diff if mine(d)] == []
