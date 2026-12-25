"""sb31_site_stock_photos: the `stock` asset source and the credit column, idempotent both ways."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb30_tenant_business_address"
REVISION = "sb31_site_stock_photos"


def _has_credit(engine) -> bool:
    return "credit" in {c["name"] for c in inspect(engine).get_columns("site_assets")}


def _check(engine) -> str:
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'ck_site_assets_source'"
            )
        ).scalar_one()


def test_single_head_and_sb31_sits_on_sb30():
    scripts = ScriptDirectory.from_config(_cfg())
    heads = scripts.get_heads()
    assert len(heads) == 1
    # later migrations may sit on top of sb31: it must still be in the head's ancestry
    assert REVISION in {r.revision for r in scripts.iterate_revisions(heads[0], PRIOR)}
    assert scripts.get_revision(REVISION).down_revision == PRIOR


def test_the_column_and_the_source_are_added_and_removed(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert not _has_credit(scratch_db) and "'stock'" not in _check(scratch_db)
    command.upgrade(cfg, REVISION)
    column = next(
        c for c in inspect(scratch_db).get_columns("site_assets") if c["name"] == "credit"
    )
    assert column["nullable"] is True
    assert "'stock'" in _check(scratch_db)
    command.downgrade(cfg, PRIOR)
    assert not _has_credit(scratch_db) and "'stock'" not in _check(scratch_db)


def test_a_model_built_database_already_has_both_and_runs_cleanly_twice(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:  # what a create_all() database looks like at this revision
        conn.execute(text("ALTER TABLE site_assets ADD COLUMN credit JSONB"))
    command.upgrade(cfg, REVISION)
    command.upgrade(cfg, REVISION)  # already there: a no-op
    assert _has_credit(scratch_db) and "'stock'" in _check(scratch_db)
    command.downgrade(cfg, PRIOR)
    command.downgrade(cfg, PRIOR)
    assert not _has_credit(scratch_db) and "'stock'" not in _check(scratch_db)
