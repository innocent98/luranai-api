"""explore_b1_events: table, indexes, FK cascades, impression dedupe, idempotent and reversible."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.base import Base
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)

PRIOR = "kbw11_kb_writer_usage"
TABLE = "explore_events"
INDEXES = {
    "ix_explore_events_customer_created",
    "ix_explore_events_tenant_created",
    "ix_explore_events_post_type",
    "ix_explore_events_created_at",
    "ix_explore_events_id",
    "uq_explore_events_impression_hour",
}
NOT_NULL = {
    "id",
    "customer_user_id",
    "event_type",
    "subject_type",
    "surface",
    "ranking_variant",
    "occurred_hour",
    "created_at",
}
NULLABLE = {"tenant_id", "post_id", "subject_id", "position", "method"}


def _index_names(engine) -> set[str]:
    return {i["name"] for i in inspect(engine).get_indexes(TABLE)}


def test_single_head_and_b1_sits_on_the_setup_head():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1
    assert scripts.get_revision("explore_b1_events").down_revision == PRIOR


def test_upgrade_creates_table_indexes_and_downgrade_removes_them(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, "head")

    cols = {c["name"]: c for c in inspect(scratch_db).get_columns(TABLE)}
    assert set(cols) == NOT_NULL | NULLABLE
    for name in NOT_NULL:
        assert cols[name]["nullable"] is False, name
    for name in NULLABLE:
        assert cols[name]["nullable"] is True, name
    model = Base.metadata.tables[TABLE]
    for name, col in model.columns.items():
        assert cols[name]["nullable"] == col.nullable, name
    assert INDEXES <= _index_names(scratch_db)

    fks = {fk["constrained_columns"][0]: fk for fk in inspect(scratch_db).get_foreign_keys(TABLE)}
    assert set(fks) == {"customer_user_id", "tenant_id", "post_id"}
    for fk in fks.values():
        assert fk["options"].get("ondelete") == "CASCADE"

    command.downgrade(cfg, PRIOR)
    assert TABLE not in inspect(scratch_db).get_table_names()
    command.upgrade(cfg, "head")
    assert INDEXES <= _index_names(scratch_db)


def test_upgrade_tolerates_a_table_that_already_exists(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    Base.metadata.tables[TABLE].create(scratch_db)
    command.upgrade(cfg, "head")
    assert INDEXES <= _index_names(scratch_db)


def _insert_customer(conn) -> str:
    cid = str(uuid4())
    conn.execute(
        text(
            "INSERT INTO customer_users (id, full_name, email, hashed_password, chat_user_key, email_hash) "
            "VALUES (:id, 'Test Customer', :email, 'x', :key, :key)"
        ),
        {"id": cid, "email": f"{cid[:8]}@example.com", "key": cid},
    )
    return cid


def _insert_event(conn, customer_id, event_type, hour, subject_id):
    conn.execute(
        text(
            "INSERT INTO explore_events (id, customer_user_id, subject_id, event_type, "
            "subject_type, surface, ranking_variant, occurred_hour) VALUES "
            "(:id, :c, :s, :t, 'business', 'explore', 'control', :h)"
        ),
        {"id": str(uuid4()), "c": customer_id, "s": subject_id, "t": event_type, "h": hour},
    )


def test_duplicate_impression_in_the_same_hour_is_rejected_but_taps_are_not(scratch_db):
    command.upgrade(_cfg(), "head")
    hour = datetime(2026, 11, 12, 10, tzinfo=UTC)
    subject = str(uuid4())
    with scratch_db.begin() as conn:
        customer = _insert_customer(conn)
        _insert_event(conn, customer, "impression", hour, subject)
    with pytest.raises(IntegrityError), scratch_db.begin() as conn:
        _insert_event(conn, customer, "impression", hour, subject)
    with scratch_db.begin() as conn:
        _insert_event(conn, customer, "tap", hour, subject)
        _insert_event(conn, customer, "tap", hour, subject)
        _insert_event(conn, customer, "impression", hour + timedelta(hours=1), subject)
        count = conn.execute(text("SELECT count(*) FROM explore_events")).scalar_one()
    assert count == 4


def test_hard_deleting_a_customer_cascades_events(scratch_db):
    command.upgrade(_cfg(), "head")
    hour = datetime(2026, 11, 12, 10, tzinfo=UTC)
    with scratch_db.begin() as conn:
        customer = _insert_customer(conn)
        _insert_event(conn, customer, "tap", hour, str(uuid4()))
        assert conn.execute(text("SELECT count(*) FROM explore_events")).scalar_one() == 1
        conn.execute(text("DELETE FROM customer_users WHERE id = :id"), {"id": customer})
        assert conn.execute(text("SELECT count(*) FROM explore_events")).scalar_one() == 0
