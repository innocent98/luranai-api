"""Daily 90-day retention job for explore_events (never flag-gated)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select

from app.db.models.customer_user import CustomerUser
from app.db.models.explore import ExploreEvent
from tests.workers.test_attachment_cleanup import _NoCloseSession

RETENTION = timedelta(days=90)


def _customer(db):
    c = CustomerUser(
        full_name="Ex Plorer",
        email="explorer@example.test",
        email_hash=uuid4().hex + uuid4().hex,
        hashed_password="x",
        chat_user_key=f"ck-{uuid4().hex}",
        is_active=True,
    )
    db.add(c)
    db.flush()
    return c


def _event(db, customer, created_at):
    e = ExploreEvent(
        customer_user_id=customer.id,
        event_type="tap",
        subject_type="post",
        subject_id=uuid4(),
        surface="feed",
        ranking_variant="v1",
        occurred_hour=created_at.replace(minute=0, second=0, microsecond=0),
        created_at=created_at,
    )
    db.add(e)
    db.flush()
    return e.id


def _count(db) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(ExploreEvent))


async def _run(db, monkeypatch):
    import app.workers.explore_events_retention as mod

    monkeypatch.setattr(mod, "SessionLocal", lambda: _NoCloseSession(db))
    return await mod.purge_old_explore_events({})


async def test_deletes_only_rows_older_than_90_days(db, monkeypatch):
    c = _customer(db)
    now = datetime.now(UTC)
    old = _event(db, c, now - RETENTION - timedelta(seconds=1))
    edge = _event(db, c, now - RETENTION + timedelta(seconds=1))
    new = _event(db, c, now)
    db.commit()
    assert await _run(db, monkeypatch) == 1
    db.expire_all()
    assert db.get(ExploreEvent, old) is None
    assert db.get(ExploreEvent, edge) is not None
    assert db.get(ExploreEvent, new) is not None


async def test_runs_in_batches_until_empty(db, monkeypatch):
    import app.workers.explore_events_retention as mod

    monkeypatch.setattr(mod, "BATCH_SIZE", 2)
    c = _customer(db)
    base = datetime.now(UTC) - RETENTION - timedelta(days=1)
    for i in range(5):
        _event(db, c, base + timedelta(seconds=i))
    db.commit()
    assert await _run(db, monkeypatch) == 5
    assert _count(db) == 0


async def test_stops_at_max_batches(db, monkeypatch):
    import app.workers.explore_events_retention as mod

    monkeypatch.setattr(mod, "BATCH_SIZE", 2)
    monkeypatch.setattr(mod, "MAX_BATCHES", 1)
    c = _customer(db)
    base = datetime.now(UTC) - RETENTION - timedelta(days=1)
    for i in range(5):
        _event(db, c, base + timedelta(seconds=i))
    db.commit()
    assert await _run(db, monkeypatch) == 2
    assert _count(db) == 3


async def test_runs_even_with_events_flag_off(db, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "EXPLORE_EVENTS_ENABLED", False)
    assert settings.EXPLORE_EVENTS_ENABLED is False
    c = _customer(db)
    _event(db, c, datetime.now(UTC) - RETENTION - timedelta(days=1))
    db.commit()
    assert await _run(db, monkeypatch) == 1
    assert _count(db) == 0


async def test_database_error_is_logged_and_does_not_raise(monkeypatch):
    import app.workers.explore_events_retention as mod
    from loguru import logger

    messages: list[str] = []
    sink_id = logger.add(lambda m: messages.append(str(m)), level="ERROR")

    class _Boom:
        rolled_back = False
        closed = False

        def execute(self, *a, **k):
            raise RuntimeError("secret-row-data user@example.test")

        def rollback(self):
            self.rolled_back = True

        def close(self):
            self.closed = True

    boom = _Boom()
    monkeypatch.setattr(mod, "SessionLocal", lambda: boom)
    try:
        assert await mod.purge_old_explore_events({}) == 0
    finally:
        logger.remove(sink_id)
    assert boom.rolled_back and boom.closed
    logged = "".join(messages)
    assert "RuntimeError" in logged
    assert "secret-row-data" not in logged and "user@example.test" not in logged


def test_job_is_registered_in_functions_and_cron_jobs():
    from app.workers.document_processor import WorkerSettings
    from app.workers.explore_events_retention import purge_old_explore_events

    assert purge_old_explore_events in WorkerSettings.functions
    jobs = [j for j in WorkerSettings.cron_jobs if j.coroutine is purge_old_explore_events]
    assert len(jobs) == 1
    assert jobs[0].hour == 4 and jobs[0].minute == 5
