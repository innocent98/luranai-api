"""Integration tests for GET /api/v1/customer/explore/businesses."""

import uuid
from datetime import UTC, datetime

from app.core.security import create_access_token
from app.db.models.customer_user import CustomerUser
from app.db.models.tenant import Tenant
from app.services import explore_ranking_weights as w

URL = "/api/v1/customer/explore/businesses"

TOP_KEYS = {"businesses", "total", "page", "page_size", "total_pages", "ranking_variant"}
ITEM_KEYS = {
    "tenant_id",
    "public_slug",
    "display_name",
    "is_private",
    "description",
    "support_headline",
    "support_subheadline",
    "widget_logo_url",
    "is_featured",
    "category",
    "country_code",
    "region_slug",
    "city_slug",
    "service_reach",
    "created_at",
    "is_followed",
    "reasons",
}


def _customer(db, **kwargs) -> CustomerUser:
    c = CustomerUser(
        full_name="Test Customer",
        email=f"t+{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        is_active=True,
        email_verified_at=datetime.now(UTC),
        **kwargs,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _headers(c: CustomerUser) -> dict[str, str]:
    token = create_access_token(subject=str(c.id), additional_claims={"auth_type": "customer"})
    return {"Authorization": f"Bearer {token}"}


def _tenant(db, name: str, listed: bool = True) -> Tenant:
    t = Tenant(
        name=f"{name}_{uuid.uuid4().hex[:8]}",
        display_name=name,
        api_key_hash=f"hash_{uuid.uuid4().hex}",
        public_slug=f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}",
        is_publicly_listed=listed,
    )
    db.add(t)
    db.commit()
    return t


def test_businesses_requires_customer_token(client):
    resp = client.get(URL)
    assert resp.status_code == 401
    assert "detail" in resp.json() or "error" in resp.json()


def test_businesses_response_shape_exact_keys(db, client):
    me = _customer(db)
    _tenant(db, "Shape")
    resp = client.get(URL, headers=_headers(me))
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == TOP_KEYS
    assert body["ranking_variant"] in (w.VARIANT_RANKED, w.VARIANT_HOLDOUT)
    assert (body["total"], body["page"], body["page_size"], body["total_pages"]) == (1, 1, 12, 1)
    assert set(body["businesses"][0]) == ITEM_KEYS
    assert body["businesses"][0]["is_private"] is False


def test_businesses_cache_headers(db, client):
    me = _customer(db)
    resp = client.get(URL, headers=_headers(me))
    assert resp.headers["cache-control"] == "private, max-age=60"
    # CORS middleware may append Origin; the two we set must be present.
    vary = {v.strip() for v in resp.headers["vary"].split(",")}
    assert {"Cookie", "Authorization"} <= vary


def test_businesses_bad_params_are_422(db, client):
    h = _headers(_customer(db))
    assert client.get(URL, params={"category": "nope"}, headers=h).status_code == 422
    assert client.get(URL, params={"page": 0}, headers=h).status_code == 422
    assert client.get(URL, params={"page_size": 51}, headers=h).status_code == 422
    assert client.get(URL, params={"page_size": 0}, headers=h).status_code == 422
    assert client.get(URL, params={"q": "x" * 121}, headers=h).status_code == 422
    assert client.get(URL, params={"q": "x" * 120}, headers=h).status_code == 200


def test_businesses_works_with_personalisation_off(db, client):
    me = _customer(db, explore_personalisation_enabled=False)
    _tenant(db, "Still Here")
    resp = client.get(URL, headers=_headers(me))
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == TOP_KEYS
    assert [b["display_name"] for b in body["businesses"]] == ["Still Here"]


def test_businesses_private_tenants_never_listed(db, client):
    me = _customer(db)
    _tenant(db, "Public One")
    private_slug = _tenant(db, "Private One", listed=False).public_slug
    resp = client.get(URL, headers=_headers(me))
    slugs = [b["public_slug"] for b in resp.json()["businesses"]]
    assert private_slug not in slugs
    assert len(slugs) == 1
    found = client.get(URL, params={"q": "private"}, headers=_headers(me))
    assert found.json()["businesses"] == []


def test_reasons_are_known_codes_and_at_most_three(db, client):
    me = _customer(db)
    for i in range(3):
        _tenant(db, f"Biz {i}")
    resp = client.get(URL, headers=_headers(me))
    for item in resp.json()["businesses"]:
        assert len(item["reasons"]) <= 3
        assert set(item["reasons"]) <= set(w.REASON_ORDER)


POSTS_URL = "/api/v1/customer/explore/channel-posts"
POST_ITEM_KEYS = {
    "id",
    "tenant_id",
    "business_name",
    "business_slug",
    "business_logo_url",
    "title",
    "excerpt",
    "cover_image_url",
    "cta_label",
    "cta_url",
    "is_pinned",
    "is_following",
    "published_at",
    "reasons",
    "engagement",
}


def test_channel_posts_requires_token(client):
    assert client.get(POSTS_URL).status_code == 401


def test_channel_posts_shape_exact_keys(db, client):
    from datetime import timedelta

    from app.db.models.customer_engagement import ChannelPostStatus, TenantChannelPost
    from app.schemas.customer_engagement import CustomerChannelPostSummary

    assert POST_ITEM_KEYS == set(CustomerChannelPostSummary.model_fields) | {"reasons"}
    me = _customer(db)
    t = _tenant(db, "Poster")
    db.add(
        TenantChannelPost(
            tenant_id=t.id,
            title="A post",
            excerpt="An excerpt long enough",
            content="Some content that is long enough to be valid.",
            status=ChannelPostStatus.PUBLISHED,
            published_at=datetime.now(UTC) - timedelta(hours=1),
        )
    )
    db.commit()
    resp = client.get(POSTS_URL, headers=_headers(me))
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"posts", "ranking_variant"}
    assert set(body["posts"][0]) == POST_ITEM_KEYS
    assert resp.headers["cache-control"] == "private, max-age=60"
    vary = {v.strip() for v in resp.headers["vary"].split(",")}
    assert {"Cookie", "Authorization"} <= vary


def test_channel_posts_limit_validation(db, client):
    h = _headers(_customer(db))
    assert client.get(POSTS_URL, params={"limit": 0}, headers=h).status_code == 422
    assert client.get(POSTS_URL, params={"limit": 13}, headers=h).status_code == 422
    assert client.get(POSTS_URL, params={"limit": 12}, headers=h).status_code == 200


def test_channel_posts_empty_shape(db, client):
    resp = client.get(POSTS_URL, headers=_headers(_customer(db)))
    assert resp.status_code == 200
    body = resp.json()
    assert body["posts"] == []
    assert body["ranking_variant"] in (w.VARIANT_RANKED, w.VARIANT_HOLDOUT)
