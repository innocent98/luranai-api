"""sb30_tenant_business_address: one nullable column, idempotent both ways."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb29_site_plan_allowances"
REVISION = "sb30_tenant_business_address"


def _has(scratch_db) -> bool:
    return "business_address" in {c["name"] for c in inspect(scratch_db).get_columns("tenants")}


def test_single_head_and_sb30_sits_on_sb29():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1
    assert scripts.get_revision(REVISION).down_revision == PRIOR


def test_the_column_is_added_nullable_and_dropped_again(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert not _has(scratch_db)
    command.upgrade(cfg, REVISION)
    column = next(
        c for c in inspect(scratch_db).get_columns("tenants") if c["name"] == "business_address"
    )
    assert column["nullable"] is True and column["default"] is None
    command.downgrade(cfg, PRIOR)
    assert not _has(scratch_db)


def test_a_database_built_from_the_models_already_has_the_column(scratch_db):
    """create_all() databases (tests, a fresh dev DB) hold it before alembic runs: no DuplicateColumn,
    and a second downgrade is a no-op."""
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:  # what a create_all() database looks like at this revision
        conn.execute(text("ALTER TABLE tenants ADD COLUMN business_address VARCHAR(255)"))
    assert _has(scratch_db)
    command.upgrade(cfg, REVISION)
    assert _has(scratch_db)
    command.downgrade(cfg, PRIOR)
    command.downgrade(cfg, PRIOR)  # already there: no-op
    assert not _has(scratch_db)
