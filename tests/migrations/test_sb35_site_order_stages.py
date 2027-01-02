"""sb35_site_order_stages: the order's stage, the email queue and the tracking links."""

from datetime import UTC, datetime
from uuid import uuid4

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Table, inspect, text

from app.db.base import Base
from app.db.models import site_commerce  # noqa: F401  (registers the tables)
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb34_site_shop_delivery"
REVISION = "sb35_site_order_stages"
TABLES = {"site_order_emails", "site_order_links"}
COLUMNS = {"stage", "stage_updated_at"}


def _present(engine) -> tuple[set[str], set[str]]:
    inspector = inspect(engine)
    return (
        TABLES & set(inspector.get_table_names()),
        COLUMNS & {c["name"] for c in inspector.get_columns("site_orders")},
    )


def test_round_trip(scratch_db):
    scripts = ScriptDirectory.from_config(_cfg())
    heads = scripts.get_heads()
    assert len(heads) == 1
    assert REVISION in {r.revision for r in scripts.iterate_revisions(heads[0], PRIOR)}
    assert scripts.get_revision(REVISION).down_revision == PRIOR

    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert _present(scratch_db) == (set(), set())
    for _ in range(2):
        command.upgrade(cfg, REVISION)
        assert _present(scratch_db) == (TABLES, COLUMNS)
        command.downgrade(cfg, PRIOR)
        assert _present(scratch_db) == (set(), set())

    # running it over itself is harmless, and it leaves what the models describe
    command.upgrade(cfg, REVISION)
    command.stamp(cfg, PRIOR)
    command.upgrade(cfg, REVISION)
    assert _present(scratch_db) == (TABLES, COLUMNS)
    with scratch_db.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)

    def mine(entry) -> bool:
        if isinstance(entry, list):  # modify_*: (op, schema, table, column, ...)
            return any(e[2] in TABLES or (e[2] == "site_orders" and e[3] in COLUMNS) for e in entry)
        words = " ".join(
            part.name if isinstance(part, Table) else str(part)
            for part in entry[1:]
            if part is not None
        )
        table = next(
            (p.table.name for p in entry[1:] if getattr(p, "table", None) is not None), None
        )
        return table in TABLES or any(name in words for name in TABLES | {"stage"})

    assert [d for d in diff if mine(d)] == []


def _insert_order(conn, tenant_id, site_id, status: str, paid_at=None) -> str:
    order_id = str(uuid4())
    conn.execute(
        text(
            "INSERT INTO site_orders (id, tenant_id, site_id, reference, status, mode, currency, "
            "amount_minor, buyer, items, created_at, paid_at) VALUES (:id, :tenant, :site, "
            ":reference, :status, 'test', 'NGN', 100, 'x', '[]', now(), :paid_at)"
        ),
        {
            "id": order_id,
            "tenant": tenant_id,
            "site": site_id,
            "reference": f"lo-{uuid4().hex}",
            "status": status,
            "paid_at": paid_at,
        },
    )
    return order_id


def test_backfills_paid_only(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    tenant_id, site_id = str(uuid4()), str(uuid4())
    paid_at = datetime(2026, 12, 30, 10, 0, tzinfo=UTC)
    with scratch_db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tenants (id, name, display_name, status, api_key_hash, "
                "subscription_tier, subscription_status, is_publicly_listed, created_at, "
                "updated_at) VALUES (:id, :id, 'T', 'ACTIVE', 'x', 'professional', 'active', "
                "false, now(), now())"
            ),
            {"id": tenant_id},
        )
        conn.execute(
            text(
                "INSERT INTO sites (id, tenant_id, name, slug, created_at, updated_at) "
                "VALUES (:id, :tenant, 'Shop', 'backfill-shop', now(), now())"
            ),
            {"id": site_id, "tenant": tenant_id},
        )
        paid = _insert_order(conn, tenant_id, site_id, "paid", paid_at)
        others = [
            _insert_order(conn, tenant_id, site_id, status)
            for status in ("pending", "failed", "expired", "mismatch")
        ]

    command.upgrade(cfg, REVISION)

    with scratch_db.connect() as conn:
        rows = {
            str(r.id): (r.stage, r.stage_updated_at)
            for r in conn.execute(text("SELECT id, stage, stage_updated_at FROM site_orders"))
        }
        assert rows[paid] == ("received", paid_at)
        assert [rows[o] for o in others] == [(None, None)] * 4
        # no email and no link for what was paid before this shipped
        for table in sorted(TABLES):
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
