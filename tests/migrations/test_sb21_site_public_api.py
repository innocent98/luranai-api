"""sb21_site_public_api: three nullable columns on sites, idempotent, reversible."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from app.db.base import Base
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "pay01_billing_meta_card_fp"
NEW = ("plan_lapsed_at", "plan_offline_notified_at", "chat_public_key", "chat_key_id")


def _cols(engine):
    return {c["name"]: c for c in inspect(engine).get_columns("sites")}


def test_sb21_sits_on_pay01_and_is_in_the_history():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1  # still one head, whatever sits on top of sb21 now
    assert scripts.get_revision("sb21_site_public_api").down_revision == PRIOR


def test_upgrade_adds_nullable_columns_matching_the_model_and_downgrade_removes_them(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert not set(NEW) & set(_cols(scratch_db))
    command.upgrade(cfg, "sb21_site_public_api")
    cols = _cols(scratch_db)
    model = Base.metadata.tables["sites"].columns
    for name in NEW:
        assert cols[name]["nullable"] is True and cols[name]["default"] is None, name
        assert model[name].nullable is True
    command.downgrade(cfg, PRIOR)
    assert not set(NEW) & set(_cols(scratch_db))
    command.upgrade(cfg, "sb21_site_public_api")  # round trip: upgrade again is clean
    assert set(NEW) <= set(_cols(scratch_db))
