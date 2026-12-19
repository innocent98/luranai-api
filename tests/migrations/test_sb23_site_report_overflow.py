"""sb23_site_report_overflow: one NOT NULL column with a 0 default on site_reports, idempotent, reversible."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from app.db.base import Base
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb22_site_collections"
NEW = "sb23_site_report_overflow"


def _cols(engine):
    return {c["name"]: c for c in inspect(engine).get_columns("site_reports")}


def test_single_head_and_sb23_sits_on_sb22():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1  # later migrations (sb24) sit on top of sb23
    assert scripts.get_revision(NEW).down_revision == PRIOR


def test_upgrade_adds_the_counter_matching_the_model_and_downgrade_removes_it(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert "overflow_count" not in _cols(scratch_db)
    command.upgrade(cfg, NEW)
    col = _cols(scratch_db)["overflow_count"]
    assert col["nullable"] is False and str(col["default"]) in ("0", "'0'::integer")
    assert Base.metadata.tables["site_reports"].columns["overflow_count"].nullable is False
    command.downgrade(cfg, PRIOR)
    assert "overflow_count" not in _cols(scratch_db)
    command.upgrade(cfg, NEW)  # round trip
    assert "overflow_count" in _cols(scratch_db)
