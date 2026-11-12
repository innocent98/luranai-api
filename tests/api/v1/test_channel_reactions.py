"""Integration tests for PUT/DELETE /api/v1/customer/channels/{post_id}/reaction."""

import uuid

import pytest
from sqlalchemy import select, update

from app.api.v1.endpoints import customer_engagement
from app.core.config import settings
from app.db.models.explore import ChannelPostReaction
from app.db.models.tenant import Tenant
from tests.services.test_channel_reaction_service import _customer, _post, _tenant
from tests.api.v1.test_customer_explore_events import _headers

UNAUTHORIZED = {"detail": "Could not validate customer credentials"}
NOT_FOUND = {"detail": "Channel post not found"}


def _cust(db):
    c = _customer(db)
    return c.id, _headers(c)


def _pid(db, *args, **kwargs):
    return _post(db, *args, **kwargs).id


def _url(post_id) -> str:
    return f"/api/v1/customer/channels/{post_id}/reaction"


class _CountingLimiter:
    max_calls = 60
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
    monkeypatch.setattr(customer_engagement, "explore_reactions_rate_limiter", limiter)
    return limiter


@pytest.fixture(autouse=True)
def customer_url(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOMER_FRONTEND_URL", "https://app.example.com")


def _count(db, post_id) -> int:
    db.expire_all()
    return len(
        list(db.scalars(select(ChannelPostReaction).where(ChannelPostReaction.post_id == post_id)))
    )


def test_put_returns_engagement_200_with_exact_keys(db, client):
    _, h = _cust(db)
    pid = _pid(db)
    resp = client.put(_url(pid), json={"type": "love"}, headers=h)
    assert resp.status_code == 200
    assert resp.json() == {
        "counts": {"upvote": 0, "celebrate": 0, "love": 1},
        "my_reaction": "love",
        "share_url": f"https://app.example.com/c/{pid}",
    }


def test_delete_returns_engagement_with_null_my_reaction(db, client):
    _, h = _cust(db)
    pid = _pid(db)
    client.put(_url(pid), json={"type": "upvote"}, headers=h)
    resp = client.delete(_url(pid), headers=h)
    assert resp.status_code == 200
    assert resp.json()["my_reaction"] is None
    assert resp.json()["counts"] == {"upvote": 0, "celebrate": 0, "love": 0}
    assert _count(db, pid) == 0


@pytest.mark.parametrize("body", [{"type": "angry"}, {"type": "love", "extra": 1}, {}])
def test_unknown_type_is_422_and_extra_key_is_422(db, client, body):
    _, h = _cust(db)
    pid = _pid(db)
    resp = client.put(_url(pid), json=body, headers=h)
    assert resp.status_code == 422
    assert _count(db, pid) == 0


def test_invisible_post_is_404_with_the_contract_string_never_403(db, client):
    _, h = _cust(db)
    hidden = _pid(db, _tenant(db, listed=False))
    for pid in (hidden, uuid.uuid4()):
        for method, kwargs in (("put", {"json": {"type": "love"}}), ("delete", {})):
            resp = getattr(client, method)(_url(pid), headers=h, **kwargs)
            assert resp.status_code == 404
            assert resp.json() == NOT_FOUND
    assert _count(db, hidden) == 0


def test_requires_customer_token(db, client):
    pid = _pid(db)
    for resp in (
        client.put(_url(pid), json={"type": "love"}),
        client.delete(_url(pid)),
    ):
        assert resp.status_code == 401
        assert resp.json() == UNAUTHORIZED


def test_flag_off_is_404_not_found_even_without_a_token_and_writes_no_row(
    db, client, monkeypatch, stub_limiter
):
    monkeypatch.setattr(settings, "EXPLORE_INTERACTIONS_ENABLED", False)
    _, h = _cust(db)
    pid = _pid(db)
    for kwargs in ({}, {"headers": h}):
        resp = client.put(_url(pid), json={"type": "love"}, **kwargs)
        assert resp.status_code == 404
        assert resp.json() == {"detail": "Not Found"}
        resp = client.delete(_url(pid), **kwargs)
        assert resp.status_code == 404
        assert resp.json() == {"detail": "Not Found"}
    assert _count(db, pid) == 0
    assert stub_limiter.calls == {}


def test_sixty_first_request_is_429(db, client):
    _, h = _cust(db)
    pid = _pid(db)
    for _ in range(60):
        assert client.put(_url(pid), json={"type": "love"}, headers=h).status_code == 200
    resp = client.put(_url(pid), json={"type": "love"}, headers=h)
    assert resp.status_code == 429
    assert resp.headers["Retry-After"] == "60"
    assert resp.json() == {
        "detail": {
            "error": "Rate limit exceeded",
            "limit": 60,
            "window_seconds": 60,
            "retry_after_seconds": 60,
        }
    }


def test_put_and_delete_share_one_bucket(db, client):
    _, h = _cust(db)
    pid = _pid(db)
    for i in range(60):
        if i % 2:
            assert client.delete(_url(pid), headers=h).status_code == 200
        else:
            assert client.put(_url(pid), json={"type": "upvote"}, headers=h).status_code == 200
    assert client.delete(_url(pid), headers=h).status_code == 429


def test_limit_is_per_customer(db, client):
    _, ha = _cust(db)
    _, hb = _cust(db)
    pid = _pid(db)
    for _ in range(60):
        client.put(_url(pid), json={"type": "love"}, headers=ha)
    assert client.put(_url(pid), json={"type": "love"}, headers=ha).status_code == 429
    assert client.put(_url(pid), json={"type": "love"}, headers=hb).status_code == 200


def test_other_customers_downvote_never_changes_my_view(db, client):
    _, ha = _cust(db)
    _, hb = _cust(db)
    pid = _pid(db)
    client.put(_url(pid), json={"type": "downvote"}, headers=ha)
    resp = client.put(_url(pid), json={"type": "upvote"}, headers=hb)
    assert resp.json()["counts"] == {"upvote": 1, "celebrate": 0, "love": 0}
    assert resp.json()["my_reaction"] == "upvote"
    again = client.delete(_url(pid), headers=hb)
    assert again.json()["counts"] == {"upvote": 0, "celebrate": 0, "love": 0}
    assert "downvote" not in again.text


def test_cannot_react_as_another_customer(db, client):
    aid, ha = _cust(db)
    bid, _ = _cust(db)
    pid = _pid(db)
    resp = client.put(_url(pid), json={"type": "love", "customer_user_id": str(bid)}, headers=ha)
    assert resp.status_code == 422
    client.put(_url(pid), json={"type": "love"}, headers=ha)
    db.expire_all()
    row = db.scalars(select(ChannelPostReaction)).one()
    assert row.customer_user_id == aid


def test_delete_after_unlisting_is_404_and_removes_the_row(db, client):
    _, h = _cust(db)
    tenant = _tenant(db)
    tid = tenant.id
    pid = _pid(db, tenant)
    client.put(_url(pid), json={"type": "love"}, headers=h)
    assert _count(db, pid) == 1
    db.execute(update(Tenant).where(Tenant.id == tid).values(is_publicly_listed=False))
    db.commit()
    resp = client.delete(_url(pid), headers=h)
    assert resp.status_code == 404
    assert resp.json() == NOT_FOUND
    assert _count(db, pid) == 0
