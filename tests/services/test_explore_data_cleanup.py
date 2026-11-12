"""Tests for the customer Explore data cleanup (events only until reactions land)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select

from app.db.models.customer_user import CustomerUser
from app.db.models.explore import ExploreEvent
from app.services.explore_data_cleanup import (
    delete_customer_explore_data,
    delete_customer_explore_events,
)


def _customer(db) -> CustomerUser:
    customer = CustomerUser(
        full_name="Cleanup Customer",
        email=f"cleanup+{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        is_active=True,
        email_verified_at=datetime.now(UTC),
    )
    db.add(customer)
    db.flush()
    return customer


def _events(db, customer: CustomerUser, n: int) -> None:
    hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    for _ in range(n):
        db.add(
            ExploreEvent(
                customer_user_id=customer.id,
                event_type="visit",
                subject_type="page",
                surface="explore_businesses",
                ranking_variant="v1",
                occurred_hour=hour,
            )
        )
    db.flush()


def _count(db, customer_id) -> int:
    return db.scalar(
        select(func.count())
        .select_from(ExploreEvent)
        .where(ExploreEvent.customer_user_id == customer_id)
    )


def test_deletes_only_the_callers_events(db_session):
    a, b = _customer(db_session), _customer(db_session)
    _events(db_session, a, 3)
    _events(db_session, b, 2)

    assert delete_customer_explore_events(db_session, a.id) == 3

    assert _count(db_session, a.id) == 0
    assert _count(db_session, b.id) == 2


def test_returns_counts_and_is_idempotent(db_session):
    a = _customer(db_session)
    _events(db_session, a, 2)

    assert delete_customer_explore_data(db_session, a.id) == {"events": 2}
    assert delete_customer_explore_data(db_session, a.id) == {"events": 0}
    assert delete_customer_explore_events(db_session, a.id) == 0


def test_hard_deleting_a_customer_cascades_events_on_postgres(db_session):
    a = _customer(db_session)
    _events(db_session, a, 2)
    customer_id = a.id

    db_session.execute(delete(CustomerUser).where(CustomerUser.id == customer_id))

    assert _count(db_session, customer_id) == 0


def test_cleanup_then_cascade_leaves_nothing(db_session):
    a = _customer(db_session)
    _events(db_session, a, 2)
    customer_id = a.id

    assert delete_customer_explore_data(db_session, customer_id) == {"events": 2}
    db_session.execute(delete(CustomerUser).where(CustomerUser.id == customer_id))

    assert _count(db_session, customer_id) == 0
