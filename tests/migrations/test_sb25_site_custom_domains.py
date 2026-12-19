"""sb25_site_custom_domains: the claim state machine and the retired-domain hold; reversible."""

import uuid

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from tests.migrations.test_kbw10_kb_writer_capability import _insert
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb24_site_report_keeps_site"
NEW = "sb25_site_custom_domains"


def _cols(engine, table):
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


def _indexes(engine):
    return {i["name"]: i for i in inspect(engine).get_indexes("site_domains")}


def _seed(conn, slug):
    tenant = str(uuid.uuid4())
    _insert(conn, "tenants", {"id": tenant, "name": f"sb_{uuid.uuid4().hex[:10]}"})
    site = str(uuid.uuid4())
    conn.execute(
        text("INSERT INTO sites (id, tenant_id, name, slug) VALUES (:i, :t, 'S', :s)"),
        {"i": site, "t": tenant, "s": slug},
    )
    return tenant, site


def _domain(conn, tenant, site, host, status):
    conn.execute(
        text(
            "INSERT INTO site_domains (id, site_id, tenant_id, hostname, kind, status) "
            "VALUES (:i, :s, :t, :h, 'custom', :st)"
        ),
        {"i": str(uuid.uuid4()), "s": site, "t": tenant, "h": host, "st": status},
    )


def test_single_head_and_sb25_sits_on_sb24():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1
    assert scripts.get_revision(NEW).down_revision == PRIOR


def test_upgrade_downgrade_round_trip(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert _indexes(scratch_db)["ix_site_domains_hostname"]["unique"]
    assert "site_retired_domains" not in inspect(scratch_db).get_table_names()
    with scratch_db.begin() as conn:  # a pre-existing row in the OLD vocabulary
        tenant, site = _seed(conn, "legacy-site")
        _domain(conn, tenant, site, "legacy.example.ng", "pending")

    command.upgrade(cfg, NEW)
    cols = _cols(scratch_db, "site_domains")
    for name in (
        "is_apex",
        "active_at",
        "claim_expires_at",
        "proof_lost_at",
        "removed_at",
        "check_count",
        "next_check_at",
        "check_failures",
        "failure_code",
        "dns_report",
    ):
        assert name in cols, name
    assert cols["is_apex"]["nullable"] is False and cols["check_count"]["nullable"] is False
    idx = _indexes(scratch_db)
    assert idx["ix_site_domains_hostname"]["unique"] in (False, None, 0)
    assert idx["uq_site_domains_bound_hostname"]["unique"]
    assert idx["uq_site_domains_tenant_hostname_live"]["unique"]
    assert "site_retired_domains" in inspect(scratch_db).get_table_names()
    with scratch_db.connect() as conn:
        assert conn.execute(text("SELECT status FROM site_domains")).scalar_one() == "pending_dns"

    # the constraint rejects an unknown state and accepts the new ones
    with scratch_db.begin() as conn:
        tenant, site = _seed(conn, "second-site")
        for n, status in enumerate(("pending_tls", "removed", "failed")):
            _domain(conn, tenant, site, f"ok{n}.example.ng", status)
    with pytest.raises(IntegrityError), scratch_db.begin() as conn:
        _domain(conn, tenant, site, "bad.example.ng", "pending")
    # a hostname is a plain lowercase name
    for bad in ("trailing.example.ng.", "has space.example.ng", "-lead.example.ng"):
        with pytest.raises(IntegrityError), scratch_db.begin() as conn:
            _domain(conn, tenant, site, bad, "pending_dns")

    command.downgrade(cfg, PRIOR)
    assert "ix_site_domains_next_check" not in _indexes(scratch_db)
    assert "ck_site_domains_hostname_shape" not in {
        c["name"] for c in inspect(scratch_db).get_check_constraints("site_domains")
    }
    assert "site_retired_domains" not in inspect(scratch_db).get_table_names()
    assert "is_apex" not in _cols(scratch_db, "site_domains")
    assert _indexes(scratch_db)["ix_site_domains_hostname"]["unique"]
    with scratch_db.connect() as conn:
        rows = dict(conn.execute(text("SELECT hostname, status FROM site_domains")).all())
    assert rows["legacy.example.ng"] == "pending"
    assert rows["ok0.example.ng"] == "verified"  # pending_tls folds back to verified
    assert "ok1.example.ng" not in rows  # the removed tombstone is gone

    command.upgrade(cfg, NEW)  # round trip
    assert "uq_site_domains_bound_hostname" in _indexes(scratch_db)


def test_uniqueness_is_per_bound_name_not_per_claim(scratch_db):
    command.upgrade(_cfg(), NEW)
    with scratch_db.begin() as conn:
        a_tenant, a_site = _seed(conn, "site-a")
        b_tenant, b_site = _seed(conn, "site-b")
        _domain(conn, a_tenant, a_site, "shop.example.ng", "pending_dns")
        _domain(conn, b_tenant, b_site, "shop.example.ng", "pending_dns")  # unproven claims coexist
        _domain(
            conn, a_tenant, a_site, "shop.example.ng", "removed"
        )  # a tombstone next to a live claim
    with scratch_db.begin() as conn:
        conn.execute(
            text(
                "UPDATE site_domains SET status = 'verified' WHERE tenant_id = :t AND status = 'pending_dns'"
            ),
            {"t": a_tenant},
        )
    with pytest.raises(IntegrityError), scratch_db.begin() as conn:  # the second proof loses
        conn.execute(
            text(
                "UPDATE site_domains SET status = 'verified' WHERE tenant_id = :t AND status = 'pending_dns'"
            ),
            {"t": b_tenant},
        )
    with (
        pytest.raises(IntegrityError),
        scratch_db.begin() as conn,
    ):  # one live claim per tenant and name
        _domain(conn, a_tenant, a_site, "shop.example.ng", "pending_dns")


def test_the_hostname_check_is_added_safely_over_existing_rows(scratch_db):
    """Rows written before the constraint: names that only need tidying are normalised, names that
    could never have been served are deleted, and the migration still completes."""
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    with scratch_db.begin() as conn:
        tenant, site = _seed(conn, "old-rows")
        _domain(conn, tenant, site, "shop.example.ng.", "pending")  # trailing dot
        _domain(conn, tenant, site, "has space.example.ng", "pending")  # unusable
        _domain(conn, tenant, site, "fine.example.ng", "verified")
    command.upgrade(cfg, NEW)
    with scratch_db.connect() as conn:
        names = sorted(r[0] for r in conn.execute(text("SELECT hostname FROM site_domains")))
        validated = conn.execute(
            text(
                "SELECT convalidated FROM pg_constraint WHERE conname = 'ck_site_domains_hostname_shape'"
            )
        ).scalar_one()
    assert names == ["fine.example.ng", "shop.example.ng"]
    assert validated is True
    command.downgrade(cfg, PRIOR)
