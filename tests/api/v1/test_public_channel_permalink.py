"""Integration tests for GET /api/v1/public/channels/{post_id} (no auth, listed tenants only)."""

import uuid

import pytest
from sqlalchemy import update

from app.api.v1.endpoints import public_channels
from app.core.config import settings
from app.db.models.customer_engagement import ChannelPostStatus, TenantChannelPost
from app.db.models.explore import ChannelPostReaction
from app.db.models.tenant import Tenant, TenantStatus
from tests.api.v1.test_customer_explore_events import _headers
from tests.services.test_channel_reaction_service import _customer, _post, _tenant

MISS = {"detail": "Channel post not found"}
F6_KEYS = {
    "id",
    "title",
    "excerpt",
    "cover_image_url",
    "business_name",
    "business_slug",
    "business_logo_url",
    "published_at",
    "counts",
}


def _url(post_id) -> str:
    return f"/api/v1/public/channels/{post_id}"


class _CountingLimiter:
    max_calls = 120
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
    monkeypatch.setattr(public_channels, "public_channel_rate_limiter", limiter)
    return limiter


@pytest.fixture(autouse=True)
def flag_on(monkeypatch):
    monkeypatch.setattr(settings, "EXPLORE_INTERACTIONS_ENABLED", True)


def _react(db, post_id, rtype):
    tenant_id = db.get(TenantChannelPost, post_id).tenant_id
    db.add(
        ChannelPostReaction(
            post_id=post_id,
            tenant_id=tenant_id,
            customer_user_id=_customer(db).id,
            reaction_type=rtype,
        )
    )
    db.commit()


def test_listed_published_post_is_200_with_exact_keys(db, client):
    post = _post(db)
    resp = client.get(_url(post.id))
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == F6_KEYS
    assert body["id"] == str(post.id)
    assert body["title"] == "A post"
    assert body["business_name"] == "Biz"
    assert body["counts"] == {"upvote": 0, "celebrate": 0, "love": 0}


def test_excerpt_not_content_is_returned(db, client):
    post = _post(db)
    body = client.get(_url(post.id)).json()
    assert body["excerpt"] == "An excerpt long enough"
    assert "content" not in body
    assert "Some content" not in str(body)


def test_unlisted_tenant_post_is_404(db, client):
    post = _post(db, _tenant(db, listed=False))
    resp = client.get(_url(post.id))
    assert resp.status_code == 404
    assert resp.json() == MISS


def test_suspended_tenant_post_is_404(db, client):
    post = _post(db, _tenant(db, status=TenantStatus.SUSPENDED))
    resp = client.get(_url(post.id))
    assert resp.status_code == 404
    assert resp.json() == MISS


def test_draft_and_archived_are_404(db, client):
    tenant = _tenant(db)
    ids = [
        _post(db, tenant, status=ChannelPostStatus.DRAFT).id,
        _post(db, tenant, status=ChannelPostStatus.ARCHIVED).id,
    ]
    for post_id in ids:
        resp = client.get(_url(post_id))
        assert resp.status_code == 404
        assert resp.json() == MISS


def test_published_without_timestamp_is_404(db, client):
    post = _post(db)
    post.published_at = None
    db.commit()
    resp = client.get(_url(post.id))
    assert resp.status_code == 404
    assert resp.json() == MISS


def test_unknown_post_is_404_with_the_same_body_as_every_other_miss(db, client):
    unknown = client.get(_url(uuid.uuid4()))
    unlisted = client.get(_url(_post(db, _tenant(db, listed=False)).id))
    assert unknown.status_code == unlisted.status_code == 404
    assert unknown.content == unlisted.content
    assert unknown.json() == MISS


def test_malformed_uuid_is_422(client):
    assert client.get(_url("not-a-uuid")).status_code == 422


def test_flag_off_is_404_not_found(db, client, monkeypatch):
    monkeypatch.setattr(settings, "EXPLORE_INTERACTIONS_ENABLED", False)
    post = _post(db)
    resp = client.get(_url(post.id))
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Not Found"}


def test_counts_exclude_neutral_and_downvote(db, client):
    post_id = _post(db).id
    for rtype in ("upvote", "upvote", "love", "neutral", "downvote"):
        _react(db, post_id, rtype)
    body = client.get(_url(post_id)).json()
    assert body["counts"] == {"upvote": 2, "celebrate": 0, "love": 1}


def test_cache_control_only_on_200(db, client):
    ok = client.get(_url(_post(db).id))
    miss = client.get(_url(uuid.uuid4()))
    assert ok.headers["cache-control"] == "public, max-age=60"
    assert "cache-control" not in miss.headers


def test_works_without_any_token_and_ignores_one(db, client):
    post_id = _post(db).id
    customer = _customer(db)
    headers = _headers(customer)
    _react(db, post_id, "love")
    anon = client.get(_url(post_id))
    authed = client.get(_url(post_id), headers=headers)
    assert anon.status_code == authed.status_code == 200
    assert authed.json() == anon.json()
    assert "my_reaction" not in authed.json()


def test_one_hundred_twenty_first_request_is_429_per_ip(db, client):
    post = _post(db)
    for _ in range(120):
        assert client.get(_url(post.id)).status_code == 200
    assert client.get(_url(post.id)).status_code == 429


def test_unlisting_the_tenant_makes_the_link_404_immediately(db, client):
    tenant = _tenant(db)
    tenant_id = tenant.id
    post_id = _post(db, tenant).id
    assert client.get(_url(post_id)).status_code == 200
    db.execute(update(Tenant).where(Tenant.id == tenant_id).values(is_publicly_listed=False))
    db.commit()
    resp = client.get(_url(post_id))
    assert resp.status_code == 404
    assert resp.json() == MISS
