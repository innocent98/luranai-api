"""Integration tests for the Explore privacy controls: Clear my activity and the Personalise switch."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.api.v1.endpoints import customer_explore
from app.core.config import settings
from app.core.security import create_access_token
from app.db.models.customer_user import CustomerUser
from app.db.models.customer_engagement import TenantChannelPost
from app.db.models.explore import ChannelPostReaction, ExploreEvent
from app.db.models.tenant import Tenant

BASE = "/api/v1/customer/explore"
ACTIVITY = f"{BASE}/activity"
EVENTS = f"{BASE}/events"
PREFS = f"{BASE}/preferences"
PAGE = {"type": "visit", "subject_type": "page", "surface": "explore_businesses"}
CLEARED_BODY = {
    "deleted": {"events": 2},
    "reactions_deleted": False,
    "message": (
        "Your Explore activity history was cleared. Your reactions were not removed; "
        "remove a reaction from the post itself."
    ),
}


def _create_customer(db) -> CustomerUser:
    customer = CustomerUser(
        full_name="Privacy Customer",
        email=f"privacy+{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        is_active=True,
        email_verified_at=datetime.now(UTC),
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def _headers(customer: CustomerUser) -> dict[str, str]:
    token = create_access_token(
        subject=str(customer.id), additional_claims={"auth_type": "customer"}
    )
    return {"Authorization": f"Bearer {token}"}


def _seed_events(db, customer_id: uuid.UUID, n: int) -> None:
    hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    for _ in range(n):
        db.add(
            ExploreEvent(
                customer_user_id=customer_id,
                event_type="visit",
                subject_type="page",
                surface="explore_businesses",
                ranking_variant="v1",
                occurred_hour=hour,
            )
        )
    db.commit()


def _seed_reaction(db, customer_id: uuid.UUID) -> None:
    tenant = Tenant(
        name=f"privacy-{uuid.uuid4().hex[:8]}",
        display_name="Privacy Biz",
        api_key_hash=uuid.uuid4().hex,
    )
    db.add(tenant)
    db.flush()
    post = TenantChannelPost(tenant_id=tenant.id, title="Hi", excerpt="s", content="c")
    db.add(post)
    db.flush()
    db.add(
        ChannelPostReaction(
            post_id=post.id,
            tenant_id=tenant.id,
            customer_user_id=customer_id,
            reaction_type="love",
        )
    )
    db.commit()


def _reaction_count(db, customer_id: uuid.UUID) -> int:
    db.expire_all()
    return db.scalar(
        select(func.count())
        .select_from(ChannelPostReaction)
        .where(ChannelPostReaction.customer_user_id == customer_id)
    )


def _count(db, customer_id: uuid.UUID) -> int:
    db.expire_all()
    return db.scalar(
        select(func.count())
        .select_from(ExploreEvent)
        .where(ExploreEvent.customer_user_id == customer_id)
    )


class _CountingLimiter:
    def __init__(self, max_calls: int, window_seconds: int = 60) -> None:
        self.max_calls = max_calls
        self.window_seconds = window_seconds
        self.calls: dict[str, int] = {}

    async def try_acquire(self, identifier: str) -> bool:
        if self.calls.get(identifier, 0) >= self.max_calls:
            return False
        self.calls[identifier] = self.calls.get(identifier, 0) + 1
        return True


@pytest.fixture(autouse=True)
def stub_limiters(monkeypatch):
    activity = _CountingLimiter(5)
    monkeypatch.setattr(customer_explore, "explore_activity_rate_limiter", activity)
    monkeypatch.setattr(customer_explore, "explore_events_rate_limiter", _CountingLimiter(30))
    monkeypatch.setattr(customer_explore, "explore_location_rate_limiter", _CountingLimiter(10))
    return activity


@pytest.fixture
def signed_in(db):
    customer = _create_customer(db)
    return customer.id, _headers(customer)


def test_delete_activity_requires_token(client):
    resp = client.delete(ACTIVITY)
    assert resp.status_code == 401


def test_delete_activity_is_200_with_zero_events_when_nothing_exists(client, signed_in):
    _, headers = signed_in
    resp = client.delete(ACTIVITY, headers=headers)
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    assert resp.json() == {**CLEARED_BODY, "deleted": {"events": 0}}


def test_delete_activity_body_says_reactions_were_kept(db, client, signed_in):
    customer_id, headers = signed_in
    _seed_events(db, customer_id, 2)
    _seed_reaction(db, customer_id)
    resp = client.delete(ACTIVITY, headers=headers)
    assert resp.status_code == 200
    assert resp.json() == CLEARED_BODY
    assert resp.json()["reactions_deleted"] is False
    assert _count(db, customer_id) == 0
    assert _reaction_count(db, customer_id) == 1


def test_delete_activity_works_with_the_events_flag_off(db, client, signed_in, monkeypatch):
    customer_id, headers = signed_in
    _seed_events(db, customer_id, 2)
    monkeypatch.setattr(settings, "EXPLORE_EVENTS_ENABLED", False)
    resp = client.delete(ACTIVITY, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["deleted"] == {"events": 2}
    assert _count(db, customer_id) == 0


def test_delete_activity_leaves_other_customers_alone(db, client, signed_in):
    customer_id, headers = signed_in
    other_id = _create_customer(db).id
    _seed_events(db, customer_id, 2)
    _seed_events(db, other_id, 3)
    resp = client.delete(ACTIVITY, headers=headers)
    assert resp.status_code == 200
    assert _count(db, customer_id) == 0
    assert _count(db, other_id) == 3


def test_delete_activity_is_rate_limited_to_5_per_minute(client, signed_in, stub_limiters):
    customer_id, headers = signed_in
    for _ in range(5):
        assert client.delete(ACTIVITY, headers=headers).status_code == 200
    resp = client.delete(ACTIVITY, headers=headers)
    assert resp.status_code == 429
    assert resp.json()["detail"] == {
        "error": "Rate limit exceeded",
        "limit": 5,
        "window_seconds": 60,
        "retry_after_seconds": 60,
    }
    assert resp.headers["retry-after"] == "60"
    assert list(stub_limiters.calls) == [str(customer_id)]


def test_switch_off_then_events_write_nothing_end_to_end(db, client, signed_in):
    customer_id, headers = signed_in

    off = client.put(PREFS, json={"personalisation_enabled": False}, headers=headers)
    assert off.status_code == 200
    resp = client.post(EVENTS, json={"events": [PAGE]}, headers=headers)
    assert resp.status_code == 204
    assert _count(db, customer_id) == 0

    on = client.put(PREFS, json={"personalisation_enabled": True}, headers=headers)
    assert on.status_code == 200
    resp = client.post(EVENTS, json={"events": [PAGE]}, headers=headers)
    assert resp.status_code == 204
    assert _count(db, customer_id) == 1


def test_ranked_endpoints_still_answer_with_switch_off(client, signed_in):
    _, headers = signed_in
    assert (
        client.put(PREFS, json={"personalisation_enabled": False}, headers=headers).status_code
        == 200
    )
    assert client.get(f"{BASE}/businesses", headers=headers).status_code == 200
    assert client.get(f"{BASE}/channel-posts", headers=headers).status_code == 200
