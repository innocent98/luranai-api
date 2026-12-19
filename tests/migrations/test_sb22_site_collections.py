"""sb22_site_collections: two new tables (form definitions, visitor entries), idempotent, reversible."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from app.db.base import Base
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb21_site_public_api"
TABLES = ("site_collections", "site_entries")


def test_single_head_and_sb22_sits_on_sb21():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1  # later migrations (sb23) sit on top of sb22
    assert scripts.get_revision("sb22_site_collections").down_revision == PRIOR


def test_upgrade_creates_tables_matching_the_models_and_downgrade_drops_them(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert not set(TABLES) & set(inspect(scratch_db).get_table_names())
    command.upgrade(cfg, "sb22_site_collections")
    insp = inspect(scratch_db)
    for table in TABLES:
        built = {c["name"]: c for c in insp.get_columns(table)}
        model = Base.metadata.tables[table].columns
        assert set(built) == {c.name for c in model}, table
        for column in model:
            assert built[column.name]["nullable"] == column.nullable, (table, column.name)
    entry_indexes = {i["name"]: i for i in insp.get_indexes("site_entries")}
    assert entry_indexes["uq_site_entries_idempotency"]["unique"] is True
    assert {"ix_site_entries_inbox", "ix_site_entries_expires"} <= set(entry_indexes)
    uniques = {u["name"] for u in insp.get_unique_constraints("site_collections")}
    assert "uq_site_collections_site_key" in uniques
    command.downgrade(cfg, PRIOR)
    assert not set(TABLES) & set(inspect(scratch_db).get_table_names())
    command.upgrade(cfg, "sb22_site_collections")  # round trip: upgrade again is clean
    assert set(TABLES) <= set(inspect(scratch_db).get_table_names())


def test_the_encrypted_columns_are_text_and_entries_cascade_with_the_tenant(scratch_db):
    command.upgrade(_cfg(), "sb22_site_collections")
    insp = inspect(scratch_db)
    cols = {c["name"]: str(c["type"]) for c in insp.get_columns("site_entries")}
    assert cols["payload"] == "TEXT" and cols["note"] == "TEXT"
    for table in TABLES:
        fks = {
            fk["referred_table"]: fk["options"].get("ondelete")
            for fk in insp.get_foreign_keys(table)
        }
        assert fks["tenants"] == "CASCADE" and fks["sites"] == "CASCADE", table
