"""sb24_site_report_keeps_site: reports keep their address and outlive the site; reversible."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb23_site_report_overflow"
NEW = "sb24_site_report_keeps_site"


def _cols(engine, table):
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


def _on_delete(engine):
    for fk in inspect(engine).get_foreign_keys("site_reports"):
        if fk["referred_table"] == "sites":
            return (fk.get("options") or {}).get("ondelete")


def test_single_head_and_sb24_sits_on_sb23():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1  # later migrations sit on top of sb24
    assert scripts.get_revision(NEW).down_revision == PRIOR


def test_upgrade_downgrade_round_trip(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert "site_slug" not in _cols(scratch_db, "site_reports")
    assert _cols(scratch_db, "site_reports")["site_id"]["nullable"] is False
    assert _on_delete(scratch_db) == "CASCADE"
    command.upgrade(cfg, NEW)
    reports = _cols(scratch_db, "site_reports")
    assert "site_slug" in reports and reports["site_id"]["nullable"] is True
    assert _on_delete(scratch_db) == "SET NULL"
    hold = _cols(scratch_db, "site_retired_slugs")["abuse_hold"]
    assert hold["nullable"] is False
    command.downgrade(cfg, PRIOR)
    assert "site_slug" not in _cols(scratch_db, "site_reports")
    assert _cols(scratch_db, "site_reports")["site_id"]["nullable"] is False
    assert _on_delete(scratch_db) == "CASCADE"
    assert "abuse_hold" not in _cols(scratch_db, "site_retired_slugs")
    command.upgrade(cfg, NEW)  # round trip
    assert "abuse_hold" in _cols(scratch_db, "site_retired_slugs")
