"""explore_b0_location: additive location columns, partial index, reversible (real Postgres)."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.db.base import Base
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "dc10_dual_currency_billing"
INDEX = "ix_tenants_listed_region"
TENANT_COLUMNS = ("country_code", "region_slug", "city_slug", "service_reach")
CUSTOMER_COLUMNS = (
    "location_country_code",
    "location_region_slug",
    "location_city_slug",
    "location_source",
    "location_updated_at",
    "explore_location_choice",
    "explore_personalisation_enabled",
)
CUSTOMER_NULLABLE = tuple(c for c in CUSTOMER_COLUMNS if c != "explore_personalisation_enabled")


def _cols(engine, table):
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


def test_single_head_and_b0_sits_on_dc10():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1
    assert scripts.get_revision("explore_b0_location").down_revision == PRIOR


def test_upgrade_adds_columns_index_and_downgrade_reverses(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, "head")

    tenant_cols = _cols(scratch_db, "tenants")
    customer_cols = _cols(scratch_db, "customer_users")
    tenant_model = Base.metadata.tables["tenants"]
    customer_model = Base.metadata.tables["customer_users"]
    for name in TENANT_COLUMNS:
        assert name in tenant_cols, name
        assert tenant_cols[name]["nullable"] == tenant_model.columns[name].nullable, name
        assert tenant_cols[name]["nullable"] is True
    for name in CUSTOMER_COLUMNS:
        assert name in customer_cols, name
        assert customer_cols[name]["nullable"] == customer_model.columns[name].nullable, name
    assert customer_cols["explore_personalisation_enabled"]["nullable"] is False
    widths = {
        ("tenants", "country_code"): 2,
        ("tenants", "region_slug"): 40,
        ("tenants", "city_slug"): 60,
        ("tenants", "service_reach"): 16,
        ("customer_users", "location_country_code"): 2,
        ("customer_users", "location_region_slug"): 40,
        ("customer_users", "location_city_slug"): 60,
        ("customer_users", "location_source"): 16,
        ("customer_users", "explore_location_choice"): 16,
    }
    for (table, name), width in widths.items():
        cols = tenant_cols if table == "tenants" else customer_cols
        assert cols[name]["type"].length == width, f"{table}.{name}"
    assert INDEX in {i["name"] for i in inspect(scratch_db).get_indexes("tenants")}

    command.downgrade(cfg, PRIOR)  # exactly one step back
    tenant_cols = _cols(scratch_db, "tenants")
    customer_cols = _cols(scratch_db, "customer_users")
    for name in TENANT_COLUMNS:
        assert name not in tenant_cols, name
    for name in CUSTOMER_COLUMNS:
        assert name not in customer_cols, name
    assert INDEX not in {i["name"] for i in inspect(scratch_db).get_indexes("tenants")}
    assert "category" in tenant_cols  # nothing else was touched
    assert "chat_user_key" in customer_cols

    command.upgrade(cfg, "head")  # and it comes back cleanly
    assert set(TENANT_COLUMNS) <= set(_cols(scratch_db, "tenants"))
    assert set(CUSTOMER_COLUMNS) <= set(_cols(scratch_db, "customer_users"))
    assert INDEX in {i["name"] for i in inspect(scratch_db).get_indexes("tenants")}


def test_existing_rows_get_nulls_and_personalisation_true(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:
        tenant_not_null = [
            c
            for c in inspect(conn).get_columns("tenants")
            if not c["nullable"] and c["default"] is None and not c.get("autoincrement")
        ]
        customer_not_null = [
            c
            for c in inspect(conn).get_columns("customer_users")
            if not c["nullable"] and c["default"] is None and not c.get("autoincrement")
        ]
        tenant_id = _insert_row(conn, "tenants", tenant_not_null, "t")
        customer_id = _insert_row(conn, "customer_users", customer_not_null, "c")

    command.upgrade(cfg, "head")

    with scratch_db.connect() as conn:
        t = conn.execute(
            text(f"SELECT {', '.join(TENANT_COLUMNS)} FROM tenants WHERE id = :i"),
            {"i": tenant_id},
        ).one()
        assert all(v is None for v in t)
        c = (
            conn.execute(
                text(f"SELECT {', '.join(CUSTOMER_COLUMNS)} FROM customer_users WHERE id = :i"),
                {"i": customer_id},
            )
            .mappings()
            .one()
        )
        for name in CUSTOMER_NULLABLE:
            assert c[name] is None, name
        assert c["explore_personalisation_enabled"] is True


def _insert_row(conn, table, not_null_cols, tag):
    """Insert one row with plain values for every NOT NULL column that has no default."""
    import uuid
    from sqlalchemy.dialects import postgresql

    values = {}
    for col in not_null_cols:
        typ = col["type"]
        name = col["name"]
        if isinstance(typ, postgresql.ENUM):
            values[name] = typ.enums[0]
        elif isinstance(typ, postgresql.UUID):
            values[name] = str(uuid.uuid4())
        elif "BOOL" in str(typ).upper():
            values[name] = False
        elif "INT" in str(typ).upper():
            values[name] = 0
        elif "TIMESTAMP" in str(typ).upper():
            values[name] = "2026-01-01T00:00:00+00"
        elif "JSON" in str(typ).upper():
            values[name] = "{}"
        else:
            text_value = f"{tag}-{name}-{uuid.uuid4().hex[:8]}"
            values[name] = text_value[: getattr(typ, "length", None) or 255]
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    conn.execute(text(f"INSERT INTO {table} ({cols}) VALUES ({params})"), values)
    return values["id"]


def test_upgrade_tolerates_a_column_that_already_exists(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:
        conn.execute(text("ALTER TABLE tenants ADD COLUMN country_code VARCHAR(2)"))
    command.upgrade(cfg, "head")  # would raise DuplicateColumn if not guarded
    assert set(TENANT_COLUMNS) <= set(_cols(scratch_db, "tenants"))


def test_upgrade_and_downgrade_tolerate_an_existing_index_and_missing_objects(scratch_db):
    """A create_all-built database already has the columns and may already have the index; the
    upgrade skips them, and a downgrade over a partly missing set does not fail."""
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:
        for name, ddl in (
            ("country_code", "VARCHAR(2)"),
            ("region_slug", "VARCHAR(40)"),
            ("city_slug", "VARCHAR(60)"),
            ("service_reach", "VARCHAR(16)"),
        ):
            conn.execute(text(f"ALTER TABLE tenants ADD COLUMN {name} {ddl}"))
        conn.execute(
            text(
                f"CREATE INDEX {INDEX} ON tenants (country_code, region_slug) "
                "WHERE is_publicly_listed = true"
            )
        )
    command.upgrade(cfg, "head")  # would raise on the existing columns or the existing index
    assert set(TENANT_COLUMNS) <= set(_cols(scratch_db, "tenants"))
    assert set(CUSTOMER_COLUMNS) <= set(_cols(scratch_db, "customer_users"))
    indexes = [i["name"] for i in inspect(scratch_db).get_indexes("tenants")]
    assert indexes.count(INDEX) == 1

    # Downgrade over a database that already lost the index and some columns.
    with scratch_db.begin() as conn:
        conn.execute(text(f"DROP INDEX {INDEX}"))
        conn.execute(text("ALTER TABLE tenants DROP COLUMN city_slug"))
        conn.execute(text("ALTER TABLE customer_users DROP COLUMN location_source"))
    command.downgrade(cfg, PRIOR)  # the guards skip what is already gone
    for name in TENANT_COLUMNS:
        assert name not in _cols(scratch_db, "tenants"), name
    for name in CUSTOMER_COLUMNS:
        assert name not in _cols(scratch_db, "customer_users"), name
