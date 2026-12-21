"""sb26_site_bundles: bundle columns, the one-of-spec-or-bundle CHECK, the stronger immutability trigger.

Runs the real migration chain on a scratch Postgres database (fixture from test_wa10).
"""

import json
import uuid

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.migrations.test_sb10_site_builder_tables import _site, _tenant, _version
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "sb25_site_custom_domains"
NEW = "sb26_site_bundles"
NEW_COLUMNS = {"bundle", "parts_hash", "base_version_id", "message_id"}


def _cols(engine):
    return {c["name"]: c for c in inspect(engine).get_columns("site_versions")}


def _bundle_version(conn, tenant_id, site_id, n):
    vid = str(uuid.uuid4())
    conn.execute(
        text(
            "INSERT INTO site_versions (id, site_id, tenant_id, version_no, spec, bundle, schema_version, "
            "spec_bytes, author_type, source) VALUES (:i, :s, :t, :n, NULL, CAST(:b AS jsonb), 1, 40, "
            "'ai', 'edit')"
        ),
        {"i": vid, "s": site_id, "t": tenant_id, "n": n, "b": json.dumps({"pages": []})},
    )
    return vid


def test_single_head_and_sb26_sits_on_sb25():
    """Exactly one head, and sb26 sits on sb25 and is an ancestor of that head. Which revision is the head
    is not pinned: any later migration (sb27, sb28, ...) moves it."""
    scripts = ScriptDirectory.from_config(_cfg())
    heads = scripts.get_heads()
    assert len(heads) == 1
    assert scripts.get_revision(NEW).down_revision == PRIOR
    ancestors = {rev.revision for rev in scripts.walk_revisions(base="base", head=heads[0])}
    assert NEW in ancestors


def test_upgrade_downgrade_round_trip_keeps_spec_versions_and_drops_bundle_ones(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    assert not NEW_COLUMNS & set(_cols(scratch_db))
    assert not _cols(scratch_db)["spec"]["nullable"]
    with scratch_db.begin() as conn:
        tenant_id = _tenant(conn)
        site_id = _site(conn, tenant_id)
        old = _version(conn, tenant_id, site_id, 1)

    command.upgrade(cfg, "head")
    cols = _cols(scratch_db)
    assert NEW_COLUMNS <= set(cols) and cols["spec"]["nullable"]
    assert all(cols[c]["nullable"] for c in NEW_COLUMNS)
    names = {c["name"] for c in inspect(scratch_db).get_check_constraints("site_versions")}
    assert "ck_site_versions_content" in names
    with scratch_db.begin() as conn:
        kept = _bundle_version(conn, tenant_id, site_id, 2)
        conn.execute(
            text("UPDATE sites SET draft_version_id = :v WHERE id = :s"), {"v": kept, "s": site_id}
        )

    command.downgrade(cfg, PRIOR)  # lossy for bundle versions, by design
    assert not NEW_COLUMNS & set(_cols(scratch_db)) and not _cols(scratch_db)["spec"]["nullable"]
    with scratch_db.connect() as conn:
        ids = {str(r[0]) for r in conn.execute(text("SELECT id FROM site_versions"))}
        draft = conn.execute(text("SELECT draft_version_id FROM sites")).scalar_one()
    assert ids == {old} and draft is None

    command.upgrade(cfg, "head")  # and it comes back cleanly
    assert NEW_COLUMNS <= set(_cols(scratch_db))


def test_a_second_upgrade_after_a_round_trip_succeeds(scratch_db):
    """Running the steps twice (columns already there) must not fail."""
    cfg = _cfg()
    command.upgrade(cfg, "head")
    command.downgrade(cfg, PRIOR)
    command.upgrade(cfg, NEW)
    command.upgrade(cfg, "head")
    assert NEW_COLUMNS <= set(_cols(scratch_db))


def test_a_version_holds_exactly_one_of_spec_and_bundle(scratch_db):
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant_id = _tenant(conn)
        site_id = _site(conn, tenant_id)
    for n, (spec, bundle) in enumerate(((None, None), ("{}", "{}")), start=1):
        with pytest.raises(IntegrityError):
            with scratch_db.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO site_versions (id, site_id, tenant_id, version_no, spec, bundle, "
                        "schema_version, spec_bytes, author_type, source) VALUES (:i, :s, :t, :n, "
                        "CAST(:sp AS jsonb), CAST(:b AS jsonb), 1, 1, 'ai', 'edit')"
                    ),
                    {
                        "i": str(uuid.uuid4()),
                        "s": site_id,
                        "t": tenant_id,
                        "n": n,
                        "sp": spec,
                        "b": bundle,
                    },
                )


def test_the_trigger_freezes_bundle_pin_and_base_but_not_annotations(scratch_db):
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant_id = _tenant(conn)
        site_id = _site(conn, tenant_id)
        first = _bundle_version(conn, tenant_id, site_id, 1)
        second = _bundle_version(conn, tenant_id, site_id, 2)

    for sql in (
        "UPDATE site_versions SET bundle = CAST('{}' AS jsonb) WHERE id = :i",
        "UPDATE site_versions SET parts_hash = 'abc123def456' WHERE id = :i",
        "UPDATE site_versions SET base_version_id = :f WHERE id = :i",
    ):
        with pytest.raises(DBAPIError) as err:
            with scratch_db.begin() as conn:
                conn.execute(text(sql), {"i": second, "f": first})
        assert "immutable" in str(err.value), sql

    with scratch_db.begin() as conn:  # annotations stay editable
        conn.execute(text("UPDATE site_versions SET note = 'tidied' WHERE id = :i"), {"i": second})


def test_pruning_an_older_version_may_null_the_base_pointer(scratch_db):
    """ON DELETE SET NULL on base_version_id is an UPDATE; the trigger must let it through."""
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant_id = _tenant(conn)
        site_id = _site(conn, tenant_id)
        first = _bundle_version(conn, tenant_id, site_id, 1)
        second = str(uuid.uuid4())
        conn.execute(
            text(
                "INSERT INTO site_versions (id, site_id, tenant_id, version_no, spec, bundle, "
                "schema_version, spec_bytes, author_type, source, base_version_id) VALUES (:i, :s, :t, 2, "
                "NULL, CAST('{}' AS jsonb), 1, 1, 'ai', 'edit', :b)"
            ),
            {"i": second, "s": site_id, "t": tenant_id, "b": first},
        )
    with scratch_db.begin() as conn:
        conn.execute(text("DELETE FROM site_versions WHERE id = :i"), {"i": first})
    with scratch_db.connect() as conn:
        base = conn.execute(
            text("SELECT base_version_id FROM site_versions WHERE id = :i"), {"i": second}
        ).scalar_one()
    assert base is None
