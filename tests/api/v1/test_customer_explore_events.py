"""Integration tests for POST /api/v1/customer/explore/events."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.api.v1.endpoints import customer_explore
from app.core.config import settings
from app.core.security import create_access_token
from app.db.models.customer_engagement import ChannelPostStatus, TenantChannelPost
from app.db.models.customer_user import CustomerUser
from app.db.models.explore import ExploreEvent
from app.db.models.tenant import Tenant
from app.utils.datetime import utcnow_aware

URL = "/api/v1/customer/explore/events"
UNAUTHORIZED = {"detail": "Could not validate customer credentials"}


def _create_customer(db) -> CustomerUser:
    customer = CustomerUser(
        full_name="Test Customer",
        email=f"test+{uuid.uuid4().hex[:8]}@example.com",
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


def _post(db) -> TenantChannelPost:
    t = Tenant(
        name=f"biz_{uuid.uuid4().hex[:8]}",
        display_name="Biz",
        api_key_hash=f"hash_{uuid.uuid4().hex}",
        public_slug=f"biz-{uuid.uuid4().hex[:6]}",
        is_publicly_listed=True,
    )
    db.add(t)
    db.commit()
    p = TenantChannelPost(
        tenant_id=t.id,
        title="A post",
        excerpt="An excerpt long enough",
        content="Some content that is long enough to be valid.",
        status=ChannelPostStatus.PUBLISHED,
        published_at=utcnow_aware() - timedelta(hours=1),
    )
    db.add(p)
    db.commit()
    return p


def _count(db, customer_id: uuid.UUID) -> int:
    """Count by id: the client's get_db override closes the shared session after each request."""
    db.expire_all()
    return len(
        list(db.scalars(select(ExploreEvent).where(ExploreEvent.customer_user_id == customer_id)))
    )


def _imp(post_id) -> dict:
    return {
        "type": "impression",
        "subject_type": "post",
        "subject_id": str(post_id),
        "surface": "explore_posts",
        "position": 2,
    }


PAGE = {"type": "visit", "subject_type": "page", "surface": "explore_businesses"}
FAKE = "00000000-0000-0000-0000-0000000000b1"


@pytest.fixture
def signed_in(db):
    customer = _create_customer(db)
    return customer.id, _headers(customer)


class _CountingLimiter:
    max_calls = 30
    window_seconds = 60

    def __init__(self) -> None:
        self.calls: dict[str, int] = {}

    async def try_acquire(self, identifier: str) -> bool:
        if self.calls.get(identifier, 0) >= self.max_calls:
            return False
        self.calls[identifier] = self.calls.get(identifier, 0) + 1
        return True


@pytest.fixture(autouse=True)
def stub_limiter(monkeypatch):
    limiter = _CountingLimiter()
    monkeypatch.setattr(customer_explore, "explore_events_rate_limiter", limiter)
    return limiter


def test_requires_customer_token(client):
    resp = client.post(URL, json={"events": [PAGE]})
    assert resp.status_code == 401
    assert resp.json() == UNAUTHORIZED


def test_valid_batch_is_204_with_empty_body(db, client, signed_in):
    customer_id, headers = signed_in
    post = _post(db)
    body = {"ranking_variant": "v1", "events": [_imp(post.id), PAGE]}
    resp = client.post(URL, json=body, headers=headers)
    assert resp.status_code == 204
    assert resp.content == b""
    assert _count(db, customer_id) == 2


@pytest.mark.parametrize("n", [0, 51])
def test_zero_and_fifty_one_events_are_422(client, signed_in, n):
    _, headers = signed_in
    resp = client.post(URL, json={"events": [PAGE] * n}, headers=headers)
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"] == ["body", "events"]


def test_fifty_events_is_204(client, signed_in):
    _, headers = signed_in
    assert client.post(URL, json={"events": [PAGE] * 50}, headers=headers).status_code == 204


def test_unknown_type_is_422(client, signed_in):
    _, headers = signed_in
    resp = client.post(URL, json={"events": [PAGE | {"type": "scroll"}]}, headers=headers)
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"][:3] == ["body", "events", 0]


def _post_ev(**kw) -> dict:
    return {
        "type": "tap",
        "subject_type": "post",
        "subject_id": FAKE,
        "surface": "explore_posts",
    } | kw


@pytest.mark.parametrize(
    ("event", "message"),
    [
        (
            _post_ev(subject_id=None),
            "subject_id is required for post and business subjects",
        ),
        (PAGE | {"subject_id": FAKE}, "subject_id must be omitted for page subjects"),
        (
            _post_ev(type="visit"),
            "visit events must use the page subject",
        ),
        (
            {
                "type": "share",
                "subject_type": "business",
                "subject_id": FAKE,
                "surface": "post_detail",
                "method": "copy",
            },
            "share events must use the post subject",
        ),
        (_post_ev(type="share"), "method is required for share events"),
        (_post_ev(method="copy"), "method is only valid for share events"),
        (
            {"type": "tap", "subject_type": "page", "surface": "explore_posts"},
            "page subjects only support visit events",
        ),
    ],
)
def test_matrix_breach_messages(client, signed_in, event, message):
    _, headers = signed_in
    resp = client.post(URL, json={"events": [PAGE, event]}, headers=headers)
    assert resp.status_code == 422
    err = resp.json()["detail"][0]
    assert err["loc"][:2] == ["body", "events"]
    assert err["loc"][2] == 1
    assert err["msg"] == f"Value error, {message}"


def test_position_1000_is_422(client, signed_in):
    _, headers = signed_in
    resp = client.post(URL, json={"events": [PAGE | {"position": 1000}]}, headers=headers)
    assert resp.status_code == 422


def test_unknown_extra_keys_are_ignored(client, signed_in):
    _, headers = signed_in
    body = {"events": [PAGE | {"x": 1}], "whatever": True}
    assert client.post(URL, json=body, headers=headers).status_code == 204


def test_flag_off_and_personalisation_off_both_answer_204(db, client, signed_in, monkeypatch):
    customer_id, headers = signed_in
    post = _post(db)
    body = {"events": [_imp(post.id)]}
    stored = client.post(URL, json=body, headers=headers)
    assert _count(db, customer_id) == 1

    monkeypatch.setattr(settings, "EXPLORE_EVENTS_ENABLED", False)
    off = client.post(URL, json={"events": [PAGE]}, headers=headers)
    assert (off.status_code, off.content, dict(off.headers).get("content-type")) == (
        stored.status_code,
        stored.content,
        dict(stored.headers).get("content-type"),
    )
    monkeypatch.setattr(settings, "EXPLORE_EVENTS_ENABLED", True)

    row = db.get(CustomerUser, customer_id)
    row.explore_personalisation_enabled = False
    db.commit()
    off2 = client.post(URL, json={"events": [PAGE]}, headers=headers)
    assert (off2.status_code, off2.content) == (stored.status_code, stored.content)
    assert _count(db, customer_id) == 1


def test_thirty_first_request_is_429(client, signed_in, stub_limiter):
    customer_id, headers = signed_in
    for _ in range(30):
        assert client.post(URL, json={"events": [PAGE]}, headers=headers).status_code == 204
    resp = client.post(URL, json={"events": [PAGE]}, headers=headers)
    assert resp.status_code == 429
    assert resp.json()["detail"] == {
        "error": "Rate limit exceeded",
        "limit": 30,
        "window_seconds": 60,
        "retry_after_seconds": 60,
    }
    assert resp.headers["retry-after"] == "60"
    assert list(stub_limiter.calls) == [str(customer_id)]


def test_limit_is_per_customer(db, client, signed_in):
    _, headers_a = signed_in
    for _ in range(31):
        client.post(URL, json={"events": [PAGE]}, headers=headers_a)
    assert client.post(URL, json={"events": [PAGE]}, headers=headers_a).status_code == 429
    headers_b = _headers(_create_customer(db))
    assert client.post(URL, json={"events": [PAGE]}, headers=headers_b).status_code == 204


def test_invalid_body_still_counts_toward_the_limit(client, signed_in):
    _, headers = signed_in
    for _ in range(30):
        assert client.post(URL, json={"events": []}, headers=headers).status_code == 422
    assert client.post(URL, json={"events": []}, headers=headers).status_code == 429


def test_unauthenticated_request_does_not_spend_budget(client, stub_limiter):
    for _ in range(32):
        assert client.post(URL, json={"events": [PAGE]}).status_code == 401
    assert stub_limiter.calls == {}


def test_events_are_written_for_the_token_customer_only(db, client, signed_in):
    customer_id, headers = signed_in
    other_id = _create_customer(db).id
    body = {"events": [PAGE | {"customer_user_id": str(other_id)}]}
    assert client.post(URL, json=body, headers=headers).status_code == 204
    assert _count(db, customer_id) == 1
    assert _count(db, other_id) == 0
