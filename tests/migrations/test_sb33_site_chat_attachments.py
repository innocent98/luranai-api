"""sb33_site_chat_attachments: the private chat-picture table, idempotent both ways."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb32_site_address_alias"
REVISION = "sb33_site_chat_attachments"
TABLE = "site_chat_attachments"


def _has_table(engine) -> bool:
    return TABLE in inspect(engine).get_table_names()


def test_single_head_and_sb33_sits_on_sb32():
    scripts = ScriptDirectory.from_config(_cfg())
    heads = scripts.get_heads()
    assert len(heads) == 1
    assert REVISION in {r.revision for r in scripts.iterate_revisions(heads[0], PRIOR)}
    assert scripts.get_revision(REVISION).down_revision == PRIOR


def test_the_table_is_added_and_removed(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert not _has_table(scratch_db)
    command.upgrade(cfg, REVISION)
    columns = {c["name"]: c for c in inspect(scratch_db).get_columns(TABLE)}
    assert {"tenant_id", "site_id", "message_id", "content_type", "data", "size"} <= set(columns)
    assert columns["site_id"]["nullable"] is True and columns["message_id"]["nullable"] is True
    assert columns["data"]["nullable"] is False
    names = {i["name"] for i in inspect(scratch_db).get_indexes(TABLE)}
    assert {"ix_site_chat_attachments_tenant", "ix_site_chat_attachments_message"} <= names
    command.downgrade(cfg, PRIOR)
    assert not _has_table(scratch_db)


def test_a_model_built_database_already_has_the_table_and_runs_cleanly_twice(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:  # what a create_all() database looks like at this revision
        conn.execute(
            text(
                "CREATE TABLE site_chat_attachments (id uuid PRIMARY KEY, tenant_id uuid, user_id uuid, "
                "site_id uuid, message_id uuid, content_type varchar(20), width int, height int, "
                "size int, data bytea, created_at timestamptz)"
            )
        )
    command.upgrade(cfg, REVISION)
    command.upgrade(cfg, REVISION)  # already there: a no-op
    assert _has_table(scratch_db)
    assert "ix_site_chat_attachments_message" in {
        i["name"] for i in inspect(scratch_db).get_indexes(TABLE)
    }
    command.downgrade(cfg, PRIOR)
    command.downgrade(cfg, PRIOR)
    assert not _has_table(scratch_db)
