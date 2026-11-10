"""Knowledge Writer monthly turn counter: atomic reserve, refund, rollover, token totals.

These run on real Postgres: the guarantee under test is one atomic upsert, which SQLite cannot
reproduce.
"""

import threading
from datetime import datetime

import pytest
from sqlalchemy.orm import sessionmaker

from app.db.models.kb_writer_usage import KbWriterUsage
from app.db.models.tenant import Tenant
from app.services.kb_writer_usage import (
    CapReached,
    get_usage,
    record_tokens,
    refund_turns,
    reserve_turns,
)
from tests.entitlements.helpers import make_tenant

NOW = datetime(2026, 11, 10, 12, 0, 0)


@pytest.fixture
def tenant_id(db_session):
    return make_tenant(db_session, "professional").id


def test_reserve_counts_and_returns_total(db_session, tenant_id):
    assert get_usage(db_session, tenant_id, NOW) == 0
    assert reserve_turns(db_session, tenant_id, 1, 10, NOW) == 1
    assert reserve_turns(db_session, tenant_id, 3, 10, NOW) == 4
    assert get_usage(db_session, tenant_id, NOW) == 4


def test_reserve_at_limit_raises_and_does_not_change_count(db_session, tenant_id):
    for expected in (1, 2, 3):
        assert reserve_turns(db_session, tenant_id, 1, 3, NOW) == expected
    with pytest.raises(CapReached) as exc:
        reserve_turns(db_session, tenant_id, 1, 3, NOW)
    assert exc.value.turns_used == 3
    assert exc.value.turns_limit == 3
    assert get_usage(db_session, tenant_id, NOW) == 3


def test_draft_needs_three_left(db_session, tenant_id):
    assert reserve_turns(db_session, tenant_id, 1, 3, NOW) == 1
    with pytest.raises(CapReached) as exc:
        reserve_turns(db_session, tenant_id, 3, 3, NOW)
    assert exc.value.turns_used == 1
    assert get_usage(db_session, tenant_id, NOW) == 1  # no partial charge


def test_first_reserve_larger_than_limit_inserts_nothing(db_session, tenant_id):
    """A brand-new month with a draft (3 turns) against a limit of 2 must not create a row."""
    with pytest.raises(CapReached) as exc:
        reserve_turns(db_session, tenant_id, 3, 2, NOW)
    assert exc.value.turns_used == 0
    assert get_usage(db_session, tenant_id, NOW) == 0
    assert db_session.query(KbWriterUsage).filter_by(tenant_id=tenant_id).count() == 0


def test_unlimited_still_counts(db_session, tenant_id):
    assert reserve_turns(db_session, tenant_id, 1, None, NOW) == 1
    assert reserve_turns(db_session, tenant_id, 3, None, NOW) == 4
    assert get_usage(db_session, tenant_id, NOW) == 4


def test_refund_restores_and_floors_at_zero(db_session, tenant_id):
    reserve_turns(db_session, tenant_id, 3, 10, NOW)
    refund_turns(db_session, tenant_id, 3, NOW)
    assert get_usage(db_session, tenant_id, NOW) == 0
    refund_turns(db_session, tenant_id, 5, NOW)  # nothing left to give back
    assert get_usage(db_session, tenant_id, NOW) == 0
    refund_turns(db_session, make_tenant(db_session, "lite").id, 1, NOW)  # no row at all: a no-op


def test_period_rollover(db_session, tenant_id):
    nov = datetime(2026, 11, 30, 23, 59, 59)
    dec = datetime(2026, 12, 1, 0, 0, 0)
    assert reserve_turns(db_session, tenant_id, 3, 3, nov) == 3
    with pytest.raises(CapReached):
        reserve_turns(db_session, tenant_id, 1, 3, nov)
    assert reserve_turns(db_session, tenant_id, 1, 3, dec) == 1  # new month, fresh counter
    assert get_usage(db_session, tenant_id, nov) == 3
    assert get_usage(db_session, tenant_id, dec) == 1
    rows = db_session.query(KbWriterUsage).filter_by(tenant_id=tenant_id).all()
    assert sorted(r.period_start for r in rows) == [datetime(2026, 11, 1), datetime(2026, 12, 1)]


def test_record_tokens_accumulates(db_session, tenant_id):
    record_tokens(db_session, tenant_id, 100, 40, NOW)
    record_tokens(db_session, tenant_id, 50, 10, NOW)
    row = db_session.query(KbWriterUsage).filter_by(tenant_id=tenant_id).one()
    assert (row.prompt_tokens, row.completion_tokens) == (150, 50)
    assert row.turns_used == 0  # tokens never charge a turn


def test_concurrent_reserves_one_turn_left(pg_engine):
    """Two requests race for the last turn: exactly one wins (committed data, real sessions)."""
    factory = sessionmaker(bind=pg_engine)
    setup = factory()
    tenant_id = make_tenant(setup, "trial").id
    assert reserve_turns(setup, tenant_id, 2, 3, NOW) == 2  # limit 3, one turn left
    setup.commit()
    setup.close()

    results: list[object] = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def worker():
        session = factory()
        try:
            barrier.wait()
            outcome: object = reserve_turns(session, tenant_id, 1, 3, NOW)
            session.commit()
        except CapReached:
            session.rollback()
            outcome = "cap"
        finally:
            session.close()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sorted(results, key=str) == [3, "cap"]
        check = factory()
        assert get_usage(check, tenant_id, NOW) == 3
        check.close()
    finally:
        cleanup = factory()
        cleanup.query(KbWriterUsage).filter_by(tenant_id=tenant_id).delete()
        cleanup.query(Tenant).filter_by(id=tenant_id).delete()
        cleanup.commit()
        cleanup.close()
