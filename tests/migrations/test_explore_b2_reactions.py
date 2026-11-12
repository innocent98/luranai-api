"""explore_b2_reactions: table, constraints, indexes, FK cascades, idempotent and reversible."""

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

PRIOR = "explore_b1_events"
TABLE = "channel_post_reactions"
INDEXES = {
    "ix_channel_post_reactions_post_type",
    "ix_channel_post_reactions_customer_updated",
    "ix_channel_post_reactions_id",
}
COLUMNS = {
    "id",
    "post_id",
    "tenant_id",
    "customer_user_id",
    "reaction_type",
    "created_at",
    "updated_at",
}
UNIQUE = "uq_channel_post_reactions_post_customer"
CHECK = "ck_channel_post_reactions_type"


def _index_names(engine) -> set[str]:
    return {i["name"] for i in inspect(engine).get_indexes(TABLE)}


def _assert_schema(engine) -> None:
    insp = inspect(engine)
    cols = {c["name"]: c for c in insp.get_columns(TABLE)}
    assert set(cols) == COLUMNS
    for name, col in Base.metadata.tables[TABLE].columns.items():
        assert cols[name]["nullable"] == col.nullable, name
        assert cols[name]["nullable"] is False, name
    assert INDEXES <= _index_names(engine)
    assert UNIQUE in {u["name"] for u in insp.get_unique_constraints(TABLE)}
    checks = {c["name"]: c["sqltext"] for c in insp.get_check_constraints(TABLE)}
    assert CHECK in checks
    for value in ("upvote", "celebrate", "love", "neutral", "downvote"):
        assert value in checks[CHECK]
    fks = {fk["constrained_columns"][0]: fk for fk in insp.get_foreign_keys(TABLE)}
    assert set(fks) == {"post_id", "tenant_id", "customer_user_id"}
    for fk in fks.values():
        assert fk["options"].get("ondelete") == "CASCADE"


def test_single_head_and_b2_sits_on_b1():
    scripts = ScriptDirectory.from_config(_cfg())
    assert len(scripts.get_heads()) == 1
    assert scripts.get_revision("explore_b2_reactions").down_revision == PRIOR


def test_upgrade_creates_table_constraints_indexes_and_downgrade_removes_them(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, "head")
    _assert_schema(scratch_db)

    command.downgrade(cfg, PRIOR)
    assert TABLE not in inspect(scratch_db).get_table_names()
    command.upgrade(cfg, "head")
    _assert_schema(scratch_db)


def test_upgrade_tolerates_a_table_that_already_exists(scratch_db):
    cfg = _cfg()
    command.upgrade(cfg, PRIOR)
    Base.metadata.tables[TABLE].create(scratch_db)
    command.upgrade(cfg, "head")
    _assert_schema(scratch_db)


def _insert_tenant(conn) -> str:
    tid = str(uuid4())
    conn.execute(
        text(
            "INSERT INTO tenants (id, name, display_name, status, api_key_hash, "
            "is_publicly_listed, is_featured, widget_show_unread_badge, widget_allow_file_upload) "
            "VALUES (:id, :name, 'T', 'ACTIVE', :name, false, false, true, true)"
        ),
        {"id": tid, "name": f"t-{tid[:8]}"},
    )
    return tid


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


def _insert_post(conn, tenant_id) -> str:
    pid = str(uuid4())
    conn.execute(
        text(
            "INSERT INTO tenant_channel_posts (id, tenant_id, title, excerpt, content) "
            "VALUES (:id, :t, 'Update', 'short', 'long')"
        ),
        {"id": pid, "t": tenant_id},
    )
    return pid


def _insert_reaction(conn, post_id, tenant_id, customer_id, reaction_type="love") -> None:
    conn.execute(
        text(
            "INSERT INTO channel_post_reactions (id, post_id, tenant_id, customer_user_id, "
            "reaction_type) VALUES (:id, :p, :t, :c, :r)"
        ),
        {"id": str(uuid4()), "p": post_id, "t": tenant_id, "c": customer_id, "r": reaction_type},
    )


def _count(conn) -> int:
    return conn.execute(text("SELECT count(*) FROM channel_post_reactions")).scalar_one()


def test_second_reaction_by_the_same_customer_on_the_same_post_is_rejected(scratch_db):
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant = _insert_tenant(conn)
        customer = _insert_customer(conn)
        other = _insert_customer(conn)
        post = _insert_post(conn, tenant)
        _insert_reaction(conn, post, tenant, customer)
    with pytest.raises(IntegrityError), scratch_db.begin() as conn:
        _insert_reaction(conn, post, tenant, customer, "upvote")
    with scratch_db.begin() as conn:
        _insert_reaction(conn, post, tenant, other, "upvote")
        assert _count(conn) == 2


def test_check_rejects_an_unknown_reaction_type(scratch_db):
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant = _insert_tenant(conn)
        customer = _insert_customer(conn)
        post = _insert_post(conn, tenant)
    with pytest.raises(IntegrityError), scratch_db.begin() as conn:
        _insert_reaction(conn, post, tenant, customer, "angry")


def test_hard_deleting_a_customer_cascades_reactions(scratch_db):
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant = _insert_tenant(conn)
        customer = _insert_customer(conn)
        post = _insert_post(conn, tenant)
        _insert_reaction(conn, post, tenant, customer)
        assert _count(conn) == 1
        conn.execute(text("DELETE FROM customer_users WHERE id = :id"), {"id": customer})
        assert _count(conn) == 0


def test_deleting_a_post_cascades_reactions(scratch_db):
    command.upgrade(_cfg(), "head")
    with scratch_db.begin() as conn:
        tenant = _insert_tenant(conn)
        customer = _insert_customer(conn)
        post = _insert_post(conn, tenant)
        _insert_reaction(conn, post, tenant, customer)
        assert _count(conn) == 1
        conn.execute(text("DELETE FROM tenant_channel_posts WHERE id = :id"), {"id": post})
        assert _count(conn) == 0
