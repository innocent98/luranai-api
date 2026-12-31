"""sb34_site_shop_delivery: shop settings, discount codes and the order's delivery and discount columns."""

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

PRIOR = "sb33_site_chat_attachments"
REVISION = "sb34_site_shop_delivery"
TABLES = {"site_shop_settings", "site_discount_codes"}
COLUMNS = {
    "discount_code_id",
    "discount_code",
    "discount_minor",
    "delivery_id",
    "delivery_name",
    "delivery_fee_minor",
}


def _order_columns(engine) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns("site_orders")}


def test_single_head_and_sb34_sits_on_sb33():
    scripts = ScriptDirectory.from_config(_cfg())
    heads = scripts.get_heads()
    assert len(heads) == 1
    # later migrations may sit on top of sb34: it must still be in the head's ancestry
    assert REVISION in {r.revision for r in scripts.iterate_revisions(heads[0], PRIOR)}
    assert scripts.get_revision(REVISION).down_revision == PRIOR


def test_upgrade_downgrade_and_upgrade_again(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert not TABLES & set(inspect(scratch_db).get_table_names())
    assert not COLUMNS & _order_columns(scratch_db)
    for _ in range(2):
        command.upgrade(cfg, REVISION)
        assert TABLES <= set(inspect(scratch_db).get_table_names())
        assert COLUMNS <= _order_columns(scratch_db)
        command.downgrade(cfg, PRIOR)
        assert not TABLES & set(inspect(scratch_db).get_table_names())
        assert not COLUMNS & _order_columns(scratch_db)


def test_running_it_twice_is_harmless(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, REVISION)
    command.stamp(cfg, PRIOR)
    command.upgrade(cfg, REVISION)
    assert COLUMNS <= _order_columns(scratch_db)


def test_the_models_match_the_migration(scratch_db):
    command.upgrade(_cfg(), REVISION)
    with scratch_db.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)

    def mine(entry) -> bool:
        if isinstance(
            entry, list
        ):  # modify_* entries come grouped: (op, schema, table, column, ...)
            return any(e[2] in TABLES or (e[2] == "site_orders" and e[3] in COLUMNS) for e in entry)
        text = " ".join(
            part.name if isinstance(part, Table) else str(part)
            for part in entry[1:]
            if part is not None
        )
        table = next(
            (p.table.name for p in entry[1:] if getattr(p, "table", None) is not None), None
        )
        if table in TABLES or any(name in text for name in TABLES):
            return True
        return any(column in text for column in COLUMNS)

    assert [d for d in diff if mine(d)] == []
