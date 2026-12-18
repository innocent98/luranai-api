"""sb10_site_builder_tables: six tables, the version-immutability trigger, and the round trip.

Runs the real migration chain on a scratch Postgres database (fixture from test_wa10).
"""

import uuid

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, DataError, IntegrityError

from app.db.base import Base
from tests.migrations.test_kbw10_kb_writer_capability import _insert
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "fr10_free_tier"
TABLES = (
    "sites",
    "site_versions",
    "site_domains",
    "site_assets",
    "site_generation_jobs",
    "site_reports",
    "site_retired_slugs",
    "site_pending_asset_deletions",
)


def _tenant(conn):
    tenant_id = str(uuid.uuid4())
    _insert(conn, "tenants", {"id": tenant_id, "name": f"sb_{uuid.uuid4().hex[:10]}"})
    return tenant_id


def _site(conn, tenant_id, slug=None):
    site_id = str(uuid.uuid4())
    conn.execute(
        text("INSERT INTO sites (id, tenant_id, name, slug) VALUES (:i, :t, 'S', :s)"),
        {"i": site_id, "t": tenant_id, "s": slug or f"site-{uuid.uuid4().hex[:8]}"},
    )
    return site_id


def _version(conn, tenant_id, site_id, n=1):
    vid = str(uuid.uuid4())
    conn.execute(
        text(
            "INSERT INTO site_versions (id, site_id, tenant_id, version_no, spec, schema_version, "
            "spec_bytes, author_type, source) VALUES (:i, :s, :t, :n, CAST(:spec AS jsonb), 1, 40, "
            "'ai', 'generate')"
        ),
        {
            "i": vid,
            "s": site_id,
            "t": tenant_id,
            "n": n,
            "spec": '{"schema_version": 1, "pages": [{}]}',
        },
    )
    return vid


def test_single_head_and_sb10_sits_on_fr10():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1
    assert scripts.get_revision("sb10_site_builder_tables").down_revision == PRIOR


def test_upgrade_creates_tables_that_match_the_models_and_downgrade_removes_them(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert not [t for t in TABLES if inspect(scratch_db).has_table(t)]

    command.upgrade(cfg, "head")
    insp = inspect(scratch_db)
    for table in TABLES:
        model = Base.metadata.tables[table]
        cols = {c["name"]: c for c in insp.get_columns(table)}
        assert set(cols) == set(model.columns.keys()), table
        for name, col in model.columns.items():
            assert cols[name]["nullable"] == col.nullable, f"{table}.{name} nullability drifted"
        fks = {
            (fk["constrained_columns"][0], fk["referred_table"], fk["options"].get("ondelete"))
            for fk in insp.get_foreign_keys(table)
        }
        for fk in model.foreign_keys:
            expected = (fk.parent.name, fk.column.table.name, fk.ondelete)
            assert expected in fks, (table, expected)
    uniques = {tuple(u["column_names"]) for u in insp.get_unique_constraints("site_versions")}
    assert ("site_id", "version_no") in uniques

    command.downgrade(cfg, PRIOR)  # exactly the sb10 + sb20 steps back
    insp = inspect(scratch_db)
    assert not [t for t in TABLES if insp.has_table(t)]
    with scratch_db.connect() as conn:
        fn = conn.execute(
            text("SELECT count(*) FROM pg_proc WHERE proname = 'site_versions_immutable'")
        ).scalar_one()
    assert fn == 0  # the trigger function is dropped with the table

    command.upgrade(cfg, "head")  # and it comes back cleanly
    assert all(inspect(scratch_db).has_table(t) for t in TABLES)


def test_upgrade_tolerates_tables_that_already_exist(scratch_db):
    """A database built by create_all already has the tables (and not the trigger)."""
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    Base.metadata.create_all(
        scratch_db, tables=[Base.metadata.tables[t] for t in ("sites", "site_versions")]
    )
    command.upgrade(cfg, "head")
    assert all(inspect(scratch_db).has_table(t) for t in TABLES)


def test_the_trigger_blocks_edits_to_a_stored_version_but_not_inserts_or_deletes(scratch_db):
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant_id = _tenant(conn)
        site_id = _site(conn, tenant_id)
        vid = _version(conn, tenant_id, site_id)

    for sql, params in (
        ("UPDATE site_versions SET spec = CAST(:v AS jsonb) WHERE id = :i", {"v": '{"x": 1}'}),
        ("UPDATE site_versions SET version_no = 9 WHERE id = :i", {}),
        ("UPDATE site_versions SET spec_bytes = 1 WHERE id = :i", {}),
        ("UPDATE site_versions SET source = 'edit' WHERE id = :i", {}),
        ("UPDATE site_versions SET author_type = 'user' WHERE id = :i", {}),
        ("UPDATE site_versions SET created_at = now() - interval '1 day' WHERE id = :i", {}),
    ):
        with pytest.raises(DBAPIError) as err:
            with scratch_db.begin() as conn:
                conn.execute(text(sql), {"i": vid, **params})
        assert "immutable" in str(err.value), sql

    # annotations (note, summary) are descriptive and may be corrected
    with scratch_db.begin() as conn:
        conn.execute(text("UPDATE site_versions SET note = 'fixed typo' WHERE id = :i"), {"i": vid})
        assert conn.execute(text("SELECT note FROM site_versions")).scalar_one() == "fixed typo"


def test_deleting_the_site_still_works_with_the_trigger_in_place(scratch_db):
    """ON DELETE SET NULL on the self-reference and the author are UPDATEs; they must pass."""
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant_id = _tenant(conn)
        site_id = _site(conn, tenant_id)
        v1 = _version(conn, tenant_id, site_id, 1)
        v2 = _version(conn, tenant_id, site_id, 2)
        conn.execute(
            text("UPDATE sites SET draft_version_id = :v, published_version_id = :p WHERE id = :s"),
            {"v": v2, "p": v1, "s": site_id},
        )
    with scratch_db.begin() as conn:
        conn.execute(text("DELETE FROM site_versions WHERE id = :i"), {"i": v1})
        # deleting the published version nulls the pointer rather than failing
        assert conn.execute(text("SELECT published_version_id FROM sites")).scalar_one() is None
    with scratch_db.begin() as conn:
        conn.execute(text("UPDATE sites SET draft_version_id = NULL, published_version_id = NULL"))
        conn.execute(text("DELETE FROM sites WHERE id = :s"), {"s": site_id})
        assert conn.execute(text("SELECT count(*) FROM site_versions")).scalar_one() == 0
    with scratch_db.begin() as conn:  # and deleting a whole tenant cascades everything
        t2 = _tenant(conn)
        s2 = _site(conn, t2)
        _version(conn, t2, s2)
        conn.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": t2})
        assert (
            conn.execute(
                text("SELECT count(*) FROM sites WHERE tenant_id = :t"), {"t": t2}
            ).scalar_one()
            == 0
        )


def test_constraints_reject_bad_rows(scratch_db):
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant_id = _tenant(conn)
        _site(conn, tenant_id, "taken-slug")

    def fails(sql, **params):
        with pytest.raises((IntegrityError, DataError)):
            with scratch_db.begin() as conn:
                conn.execute(text(sql), params)

    insert = "INSERT INTO sites (id, tenant_id, name, slug{extra}) VALUES (:i, :t, 'S', :s{vals})"
    base = {"i": str(uuid.uuid4()), "t": tenant_id}
    fails(insert.format(extra="", vals=""), **base, s="taken-slug")  # slug unique platform-wide
    fails(insert.format(extra="", vals=""), **base, s="Upper-Case")  # lower-case only
    fails(insert.format(extra="", vals=""), **base, s="ab")  # too short
    fails(insert.format(extra="", vals=""), **base, s="x" * 41)  # too long
    fails(insert.format(extra=", status", vals=", 'bogus'"), **base, s="fine-slug")
    fails(insert.format(extra="", vals=""), i=str(uuid.uuid4()), t=str(uuid.uuid4()), s="no-tenant")


def test_idempotency_key_is_unique_per_tenant_only_when_sent(scratch_db):
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        a, b = _tenant(conn), _tenant(conn)

    def job(conn, tenant, key):
        conn.execute(
            text(
                "INSERT INTO site_generation_jobs (id, tenant_id, kind, status, idempotency_key) "
                "VALUES (:i, :t, 'generate', 'queued', :k)"
            ),
            {"i": str(uuid.uuid4()), "t": tenant, "k": key},
        )

    with scratch_db.begin() as conn:
        job(conn, a, "k1")
        job(conn, b, "k1")  # same key, other tenant: fine
        job(conn, a, None)
        job(conn, a, None)  # no key: any number
    with pytest.raises(IntegrityError):
        with scratch_db.begin() as conn:
            job(conn, a, "k1")
