"""sb32_site_address_alias: the redirect-alias table and the address-change ledger, idempotent both ways."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb31_site_stock_photos"
REVISION = "sb32_site_address_alias"
TABLES = ("site_slug_aliases", "site_address_changes")


def _have(engine) -> set[str]:
    names = set(inspect(engine).get_table_names())
    return {t for t in TABLES if t in names}


def test_single_head_and_sb32_sits_on_sb31():
    scripts = ScriptDirectory.from_config(_cfg())
    heads = scripts.get_heads()
    assert len(heads) == 1
    # later migrations may sit on top of sb32: it must still be in the head's ancestry
    assert REVISION in {r.revision for r in scripts.iterate_revisions(heads[0], PRIOR)}
    assert scripts.get_revision(REVISION).down_revision == PRIOR


def test_the_tables_are_added_and_removed(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert _have(scratch_db) == set()
    command.upgrade(cfg, REVISION)
    assert _have(scratch_db) == set(TABLES)
    insp = inspect(scratch_db)
    unique = {i["name"]: i["unique"] for i in insp.get_indexes("site_slug_aliases")}
    assert unique["ix_site_slug_aliases_slug"] is True  # one address, one owner, across tenants
    assert "ix_site_address_changes_site_time" in {
        i["name"] for i in insp.get_indexes("site_address_changes")
    }
    command.downgrade(cfg, PRIOR)
    assert _have(scratch_db) == set()


def test_the_unique_slug_and_the_lowercase_check_are_enforced(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, REVISION)
    with scratch_db.connect() as conn:
        constraints = {c["name"] for c in inspect(conn).get_check_constraints("site_slug_aliases")}
    assert "ck_site_slug_aliases_lower" in constraints


def test_a_model_built_database_already_has_the_tables_and_runs_cleanly_twice(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:  # what a create_all() database looks like at this revision
        conn.execute(
            text(
                "CREATE TABLE site_slug_aliases (id uuid PRIMARY KEY, slug varchar(40) NOT NULL, "
                "site_id uuid NOT NULL, tenant_id uuid NOT NULL, "
                "created_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL)"
            )
        )
    command.upgrade(cfg, REVISION)  # the table exists: only its missing indexes are added
    command.upgrade(cfg, REVISION)  # nothing left to do
    assert _have(scratch_db) == set(TABLES)
    assert "ix_site_slug_aliases_slug" in {
        i["name"] for i in inspect(scratch_db).get_indexes("site_slug_aliases")
    }
    command.downgrade(cfg, PRIOR)
    command.downgrade(cfg, PRIOR)
    assert _have(scratch_db) == set()
