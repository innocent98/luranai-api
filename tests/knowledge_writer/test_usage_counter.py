"""Knowledge Writer monthly turn counter: atomic reserve, refund, rollover, token totals.

These run on real Postgres: the guarantee under test is one atomic upsert, which SQLite cannot
reproduce.
"""

import threading
import time
from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import sessionmaker

from app.db.models.kb_writer_usage import KbWriterUsage
from app.db.models.tenant import Tenant
from app.services.conversation_counting import month_start
from app.services.kb_writer_usage import (
    CapReached,
    Reservation,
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
    assert reserve_turns(db_session, tenant_id, 1, 10, NOW).turns_used == 1
    assert reserve_turns(db_session, tenant_id, 3, 10, NOW).turns_used == 4
    assert get_usage(db_session, tenant_id, NOW) == 4


def test_reserve_at_limit_raises_and_does_not_change_count(db_session, tenant_id):
    for expected in (1, 2, 3):
        assert reserve_turns(db_session, tenant_id, 1, 3, NOW).turns_used == expected
    with pytest.raises(CapReached) as exc:
        reserve_turns(db_session, tenant_id, 1, 3, NOW)
    assert exc.value.turns_used == 3
    assert exc.value.turns_limit == 3
    assert get_usage(db_session, tenant_id, NOW) == 3


def test_draft_needs_three_left(db_session, tenant_id):
    assert reserve_turns(db_session, tenant_id, 1, 3, NOW).turns_used == 1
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
    assert reserve_turns(db_session, tenant_id, 1, None, NOW).turns_used == 1
    assert reserve_turns(db_session, tenant_id, 3, None, NOW).turns_used == 4
    assert get_usage(db_session, tenant_id, NOW) == 4


def test_refund_restores_and_floors_at_zero(db_session, tenant_id):
    reservation = reserve_turns(db_session, tenant_id, 3, 10, NOW)
    assert reservation == Reservation(turns_used=3, period_start=datetime(2026, 11, 1), n=3)
    refund_turns(db_session, tenant_id, reservation)
    assert get_usage(db_session, tenant_id, NOW) == 0
    refund_turns(db_session, tenant_id, reservation)  # a double refund must not go negative
    assert get_usage(db_session, tenant_id, NOW) == 0
    ghost = Reservation(turns_used=1, period_start=datetime(2026, 11, 1), n=1)
    refund_turns(db_session, make_tenant(db_session, "lite").id, ghost)  # no row at all: a no-op


def test_refund_with_a_non_positive_reservation_is_a_noop(db_session, tenant_id):
    reserve_turns(db_session, tenant_id, 3, 10, NOW)

    refund_turns(
        db_session, tenant_id, Reservation(turns_used=3, period_start=month_start(NOW), n=0)
    )
    refund_turns(
        db_session, tenant_id, Reservation(turns_used=3, period_start=month_start(NOW), n=-2)
    )

    assert get_usage(db_session, tenant_id, NOW) == 3  # a negative n must never ADD turns


def test_refund_goes_to_the_reserved_period_after_month_rollover(db_session, tenant_id):
    nov = datetime(2026, 11, 30, 23, 59, 59)
    dec = datetime(2026, 12, 1, 0, 0, 1)
    in_nov = reserve_turns(db_session, tenant_id, 3, 10, nov)
    reserve_turns(db_session, tenant_id, 1, 10, dec)  # the new month already has a turn
    refund_turns(db_session, tenant_id, in_nov)  # the model failed after midnight
    assert get_usage(db_session, tenant_id, nov) == 0  # November got its 3 back
    assert get_usage(db_session, tenant_id, dec) == 1  # December untouched


def test_period_rollover(db_session, tenant_id):
    nov = datetime(2026, 11, 30, 23, 59, 59)
    dec = datetime(2026, 12, 1, 0, 0, 0)
    assert reserve_turns(db_session, tenant_id, 3, 3, nov).turns_used == 3
    with pytest.raises(CapReached):
        reserve_turns(db_session, tenant_id, 1, 3, nov)
    assert (
        reserve_turns(db_session, tenant_id, 1, 3, dec).turns_used == 1
    )  # new month, fresh counter
    assert get_usage(db_session, tenant_id, nov) == 3
    assert get_usage(db_session, tenant_id, dec) == 1
    rows = db_session.query(KbWriterUsage).filter_by(tenant_id=tenant_id).all()
    assert sorted(r.period_start for r in rows) == [datetime(2026, 11, 1), datetime(2026, 12, 1)]


def test_record_tokens_accumulates(db_session, tenant_id):
    reservation = reserve_turns(db_session, tenant_id, 1, 10, NOW)
    record_tokens(db_session, tenant_id, reservation, 100, 40)
    record_tokens(db_session, tenant_id, reservation, 50, 10)
    row = db_session.query(KbWriterUsage).filter_by(tenant_id=tenant_id).one()
    assert (row.prompt_tokens, row.completion_tokens) == (150, 50)
    assert row.turns_used == 1  # tokens never charge a turn


def test_record_tokens_goes_to_the_reserved_period(db_session, tenant_id):
    nov = datetime(2026, 11, 30, 23, 59, 59)
    dec = datetime(2026, 12, 1, 0, 0, 1)
    in_nov = reserve_turns(db_session, tenant_id, 1, 10, nov)
    record_tokens(db_session, tenant_id, in_nov, 70, 20)  # the model answered after midnight
    rows = {
        r.period_start: r for r in db_session.query(KbWriterUsage).filter_by(tenant_id=tenant_id)
    }
    assert list(rows) == [datetime(2026, 11, 1)]  # no December row was created
    assert (
        rows[datetime(2026, 11, 1)].prompt_tokens,
        rows[datetime(2026, 11, 1)].completion_tokens,
    ) == (70, 20)
    assert get_usage(db_session, tenant_id, dec) == 0


def test_tz_aware_now_is_read_as_utc(db_session, tenant_id):
    """23:30 on 30 Nov in UTC-5 is 04:30 on 1 Dec in UTC: December, not November."""
    aware = datetime(2026, 11, 30, 23, 30, tzinfo=timezone(timedelta(hours=-5)))
    reservation = reserve_turns(db_session, tenant_id, 1, 10, aware)
    assert reservation.period_start == datetime(2026, 12, 1)
    assert get_usage(db_session, tenant_id, aware) == 1
    assert get_usage(db_session, tenant_id, datetime(2026, 12, 15)) == 1
    assert get_usage(db_session, tenant_id, datetime(2026, 11, 15)) == 0
    utc_aware = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    assert reserve_turns(db_session, tenant_id, 1, 10, utc_aware).turns_used == 2


def _cleanup(factory, tenant_id):
    cleanup = factory()
    cleanup.query(KbWriterUsage).filter_by(tenant_id=tenant_id).delete()
    cleanup.query(Tenant).filter_by(id=tenant_id).delete()
    cleanup.commit()
    cleanup.close()


def test_concurrent_reserves_one_turn_left(pg_engine):
    """Two requests race for the last turn: exactly one wins (committed data, real sessions)."""
    factory = sessionmaker(bind=pg_engine)
    setup = factory()
    tenant_id = make_tenant(setup, "trial").id
    assert reserve_turns(setup, tenant_id, 2, 3, NOW).turns_used == 2  # limit 3, one turn left
    setup.commit()
    setup.close()

    results = _race(factory, tenant_id, 3)
    try:
        assert sorted(results, key=str) == [3, "cap"]
        check = factory()
        assert get_usage(check, tenant_id, NOW) == 3
        check.close()
    finally:
        _cleanup(factory, tenant_id)


def test_first_of_month_race_exactly_one_wins(pg_engine):
    """No row yet and one turn allowed: both INSERTs collide on the unique key; one wins."""
    factory = sessionmaker(bind=pg_engine)
    setup = factory()
    tenant_id = make_tenant(setup, "trial").id
    setup.close()

    results = _race(factory, tenant_id, 1)
    try:
        assert sorted(results, key=str) == [1, "cap"]
        check = factory()
        assert get_usage(check, tenant_id, NOW) == 1
        assert check.query(KbWriterUsage).filter_by(tenant_id=tenant_id).count() == 1
        check.close()
    finally:
        _cleanup(factory, tenant_id)


def _race(factory, tenant_id, limit):
    results: list[object] = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def worker():
        session = factory()
        try:
            barrier.wait()
            outcome: object = reserve_turns(session, tenant_id, 1, limit, NOW).turns_used
            session.commit()
        except CapReached:
            session.rollback()
            outcome = "cap"
        finally:
            session.close()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def test_reserve_blocks_behind_an_uncommitted_last_turn_then_is_refused(pg_engine):
    """Deterministic: A holds the last turn uncommitted; B must wait, and loses once A commits."""
    factory = sessionmaker(bind=pg_engine)
    setup = factory()
    tenant_id = make_tenant(setup, "trial").id
    assert reserve_turns(setup, tenant_id, 2, 3, NOW).turns_used == 2
    setup.commit()
    setup.close()

    session_a = factory()
    outcome: list[object] = []

    def worker_b():
        session_b = factory()
        try:
            outcome.append(reserve_turns(session_b, tenant_id, 1, 3, NOW).turns_used)
            session_b.commit()
        except CapReached as exc:
            session_b.rollback()
            outcome.append(("cap", exc.turns_used, exc.turns_limit))
        finally:
            session_b.close()

    thread_b = threading.Thread(target=worker_b)
    try:
        assert reserve_turns(session_a, tenant_id, 1, 3, NOW).turns_used == 3  # not committed
        thread_b.start()
        time.sleep(1.0)
        assert thread_b.is_alive(), "B should be waiting on A's row lock"
        assert outcome == []
        session_a.commit()
        thread_b.join(timeout=10)
        assert not thread_b.is_alive()
        assert outcome == [("cap", 3, 3)]
    finally:
        session_a.close()
        thread_b.join(timeout=10)
        _cleanup(factory, tenant_id)
