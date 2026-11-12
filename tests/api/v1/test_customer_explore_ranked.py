"""Integration tests for GET /api/v1/customer/explore/businesses."""

import uuid
from datetime import UTC, datetime, timedelta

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
    "support_response_time",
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


# --- sort options + support_response_time ---------------------------------------------------


def _sort_fixture(db) -> dict[str, Tenant]:
    """Three tenants whose created_at order is the reverse of their name order."""
    base = datetime.now(UTC) - timedelta(days=100)
    out = {}
    for i, name in enumerate(["bravo", "Alpha", "charlie"]):
        t = _tenant(db, name)
        t.created_at = base + timedelta(days=i)  # bravo oldest, charlie newest
        db.commit()
        out[name] = t
    return out


def _names(resp) -> list[str]:
    return [b["display_name"] for b in resp.json()["businesses"]]


def test_sort_default_matches_explicit_popular(db, client):
    me = _customer(db)
    _sort_fixture(db)
    h = _headers(me)
    default = client.get(URL, headers=h).json()
    popular = client.get(URL, params={"sort": "popular"}, headers=h).json()
    assert default["businesses"] == popular["businesses"]
    assert default["ranking_variant"] == popular["ranking_variant"]


def test_sort_newest_and_az_order(db, client):
    me = _customer(db)
    _sort_fixture(db)
    h = _headers(me)
    assert _names(client.get(URL, params={"sort": "newest"}, headers=h)) == [
        "charlie",
        "Alpha",
        "bravo",
    ]
    # Case-insensitive: "Alpha" < "bravo" < "charlie" though "A" sorts before "b" either way.
    assert _names(client.get(URL, params={"sort": "az"}, headers=h)) == [
        "Alpha",
        "bravo",
        "charlie",
    ]


def test_sort_az_is_case_insensitive(db, client):
    me = _customer(db)
    for n in ["banana", "Cherry", "apple"]:
        _tenant(db, n)
    resp = client.get(URL, params={"sort": "az"}, headers=_headers(me))
    assert _names(resp) == ["apple", "banana", "Cherry"]


def test_sort_keeps_filters_and_totals(db, client):
    me = _customer(db)
    _sort_fixture(db)
    _tenant(db, "hidden", listed=False)
    h = _headers(me)
    for sort in ("popular", "newest", "az"):
        body = client.get(URL, params={"sort": sort}, headers=h).json()
        assert body["total"] == 3 and body["total_pages"] == 1
        assert "hidden" not in [b["display_name"] for b in body["businesses"]]
        assert body["ranking_variant"] in (w.VARIANT_RANKED, w.VARIANT_HOLDOUT)
        assert all(len(b["reasons"]) <= 3 for b in body["businesses"])
    q = client.get(URL, params={"sort": "az", "q": "alph"}, headers=h)
    assert _names(q) == ["Alpha"]


def test_sort_paginates_without_skip_or_duplicate(db, client):
    me = _customer(db)
    base = datetime.now(UTC) - timedelta(days=100)
    for i in range(5):
        t = _tenant(db, f"biz{i}")
        # Two share a timestamp so newest relies on the id tie-break.
        t.created_at = base + timedelta(days=min(i, 3))
        db.commit()
    h = _headers(me)
    for sort in ("popular", "newest", "az"):
        seen: list[str] = []
        for page in (1, 2, 3):
            body = client.get(
                URL, params={"sort": sort, "page": page, "page_size": 2}, headers=h
            ).json()
            assert body["total"] == 5 and body["total_pages"] == 3
            seen += [b["tenant_id"] for b in body["businesses"]]
        assert len(seen) == 5 and len(set(seen)) == 5, sort
        again = []
        for page in (1, 2, 3):
            again += [
                b["tenant_id"]
                for b in client.get(
                    URL, params={"sort": sort, "page": page, "page_size": 2}, headers=h
                ).json()["businesses"]
            ]
        if sort != "popular":
            assert seen == again


def test_sort_unknown_value_is_422(db, client):
    h = _headers(_customer(db))
    assert client.get(URL, params={"sort": "bogus"}, headers=h).status_code == 422


def test_support_response_time_passthrough_and_null(db, client):
    me = _customer(db)
    with_time = _tenant(db, "Has Time")
    with_time.support_response_time = "Usually replies within 1 hour"
    db.commit()
    _tenant(db, "No Time")
    items = {
        b["display_name"]: b for b in client.get(URL, headers=_headers(me)).json()["businesses"]
    }
    assert items["Has Time"]["support_response_time"] == "Usually replies within 1 hour"
    assert items["No Time"]["support_response_time"] is None
