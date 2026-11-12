"""engagement object on the channels feed, post detail and the explore column (F7)."""

from datetime import timedelta

import pytest
from sqlalchemy import event

from app.core.config import settings
from app.db.models.customer_engagement import CustomerBusinessFollow
from app.db.models.explore import ChannelPostReaction
from tests.api.v1.test_customer_explore_events import _headers
from tests.services.test_channel_reaction_service import _customer as _make_customer
from app.db.models.tenant import TenantStatus
from app.utils.datetime import utcnow_aware
from tests.services.test_channel_reaction_service import _post, _tenant

CHANNELS = "/api/v1/customer/channels"
EXPLORE_POSTS = "/api/v1/customer/explore/channel-posts"
NOT_FOUND = {"detail": "Channel post not found"}


@pytest.fixture(autouse=True)
def customer_url(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOMER_FRONTEND_URL", "https://app.example.com")


class _Cust:
    """Id and headers captured up front: the request closes the session and detaches the row."""

    def __init__(self, db) -> None:
        c = _make_customer(db)
        self.id = c.id
        self.headers = _headers(c)


def _customer(db) -> _Cust:
    return _Cust(db)


def _follow(db, customer, tenant):
    db.add(CustomerBusinessFollow(customer_user_id=customer.id, tenant_id=tenant.id))
    db.commit()


def _react(db, customer, post, rtype):
    db.add(
        ChannelPostReaction(
            post_id=post.id,
            tenant_id=post.tenant_id,
            customer_user_id=customer.id,
            reaction_type=rtype,
        )
    )
    db.commit()


def _feed(client, customer, **params):
    params.setdefault("following_only", "false")
    return client.get(CHANNELS, params=params, headers=customer.headers)


def test_channels_list_posts_carry_engagement_for_the_token_customer(db, client):
    a, b = _customer(db), _customer(db)
    post = _post(db)
    _react(db, a, post, "love")
    _react(db, b, post, "upvote")
    expected = {"upvote": 1, "celebrate": 0, "love": 1}
    ra = _feed(client, a).json()["posts"][0]["engagement"]
    rb = _feed(client, b).json()["posts"][0]["engagement"]
    assert ra["counts"] == rb["counts"] == expected
    assert ra["my_reaction"] == "love"
    assert rb["my_reaction"] == "upvote"
    assert ra["share_url"] == f"https://app.example.com/c/{post.id}"


def test_channels_list_items_carry_full_content_and_keep_excerpt(db, client):
    c = _customer(db)
    post = _post(db)
    long_content = "Full body paragraph. " * 60  # well past the 320-char excerpt cap
    post.content = long_content
    db.commit()
    item = _feed(client, c).json()["posts"][0]
    assert item["content"] == long_content
    assert len(item["content"]) > 320
    assert item["excerpt"] == "An excerpt long enough"


def test_channel_detail_has_engagement(db, client):
    c = _customer(db)
    post = _post(db)
    _react(db, c, post, "celebrate")
    resp = client.get(f"{CHANNELS}/{post.id}", headers=c.headers)
    assert resp.status_code == 200
    assert resp.json()["engagement"] == {
        "counts": {"upvote": 0, "celebrate": 1, "love": 0},
        "my_reaction": "celebrate",
        "share_url": f"https://app.example.com/c/{post.id}",
    }


def test_explore_column_items_have_engagement(db, client):
    c = _customer(db)
    post = _post(db)
    _react(db, c, post, "love")
    resp = client.get(EXPLORE_POSTS, headers=c.headers)
    assert resp.status_code == 200
    items = resp.json()["posts"]
    assert items
    eng = items[0]["engagement"]
    assert eng["counts"]["love"] == 1
    assert eng["my_reaction"] == "love"


def test_engagement_is_a_sibling_key_not_inside_meta(db, client):
    c = _customer(db)
    _post(db)
    item = _feed(client, c).json()["posts"][0]
    assert "engagement" in item
    assert "meta" not in item


def test_counts_never_contain_neutral_or_downvote_keys(db, client):
    a, b = _customer(db), _customer(db)
    post = _post(db)
    _react(db, a, post, "downvote")
    _react(db, b, post, "neutral")
    eng = _feed(client, a).json()["posts"][0]["engagement"]
    assert set(eng["counts"]) == {"upvote", "celebrate", "love"}
    assert eng["counts"] == {"upvote": 0, "celebrate": 0, "love": 0}
    assert eng["my_reaction"] == "downvote"  # own reaction only


def test_flag_off_keeps_real_counts_but_null_share_url(db, client, monkeypatch):
    monkeypatch.setattr(settings, "EXPLORE_INTERACTIONS_ENABLED", False)
    c = _customer(db)
    post = _post(db)
    _react(db, c, post, "love")
    eng = _feed(client, c).json()["posts"][0]["engagement"]
    assert eng["counts"]["love"] == 1
    assert eng["share_url"] is None


def test_followed_unlisted_tenants_post_has_null_share_url(db, client):
    c = _customer(db)
    tenant = _tenant(db, listed=False)
    _post(db, tenant)
    _follow(db, c, tenant)
    posts = _feed(client, c).json()["posts"]
    assert len(posts) == 1
    assert posts[0]["engagement"]["share_url"] is None


def _count_queries(db, fn):
    seen: list[str] = []
    bind = db.get_bind()

    def _on(conn, cursor, statement, *a):
        seen.append(statement)

    event.listen(bind, "before_cursor_execute", _on)
    try:
        fn()
    finally:
        event.remove(bind, "before_cursor_execute", _on)
    return len(seen)


def test_list_engagement_costs_a_fixed_number_of_queries_not_one_per_post(db, client):
    c = _customer(db)
    tenant = _tenant(db)
    _post(db, tenant)
    h = c.headers
    one = _count_queries(
        db, lambda: client.get(CHANNELS, params={"following_only": "false"}, headers=h)
    )
    for _ in range(29):
        _post(db, tenant)
    thirty = _count_queries(
        db, lambda: client.get(CHANNELS, params={"following_only": "false"}, headers=h)
    )
    assert thirty == one


def test_has_more_cursor_behaviour_unchanged(db, client):
    c = _customer(db)
    tenant = _tenant(db)
    for _ in range(3):
        _post(db, tenant)
    body = _feed(client, c, limit=2).json()
    assert len(body["posts"]) == 2
    assert body["has_more"] is True
    body = _feed(client, c, limit=3).json()
    assert len(body["posts"]) == 3
    assert body["has_more"] is False


def _aged_post(db, tenant, hours_ago, *, pinned=False):
    post = _post(db, tenant)
    post.published_at = utcnow_aware() - timedelta(hours=hours_ago)
    post.is_pinned = pinned
    db.commit()
    return str(post.id)


def _walk(client, customer, limit):
    """Page the feed with the client rule: cursor = oldest published_at of the NON-pinned items."""
    pages, before = [], None
    for _ in range(20):
        params = {"limit": limit}
        if before:
            params["before"] = before
        body = _feed(client, customer, **params).json()
        pages.append(body)
        if not body["has_more"]:
            return pages
        before = [p for p in body["posts"] if not p["is_pinned"]][-1]["published_at"]
    raise AssertionError("pagination did not terminate")


def test_pinned_old_post_is_on_page_one_only(db, client):
    c = _customer(db)
    tenant = _tenant(db)
    pinned = _aged_post(db, tenant, 500, pinned=True)
    for h in (1, 2, 3, 4):
        _aged_post(db, tenant, h)
    pages = _walk(client, c, 2)
    assert len(pages) == 2
    assert pinned in [p["id"] for p in pages[0]["posts"]]
    assert pages[0]["posts"][0]["id"] == pinned
    assert pinned not in [p["id"] for p in pages[1]["posts"]]


def test_walking_all_pages_visits_every_post_exactly_once(db, client):
    c = _customer(db)
    tenant = _tenant(db)
    expected = {_aged_post(db, tenant, h, pinned=(h in (7, 40))) for h in range(1, 10)}
    pages = _walk(client, c, 3)
    seen = [p["id"] for page in pages for p in page["posts"]]
    assert len(seen) == len(set(seen))
    assert set(seen) == expected
    assert pages[-1]["has_more"] is False


def test_more_pinned_than_limit_all_on_page_one_and_pagination_intact(db, client):
    c = _customer(db)
    tenant = _tenant(db)
    pinned = {_aged_post(db, tenant, 100 + h, pinned=True) for h in range(5)}
    plain = {_aged_post(db, tenant, h) for h in range(1, 6)}
    pages = _walk(client, c, 2)
    first = [p["id"] for p in pages[0]["posts"]]
    assert pinned <= set(first)
    assert len(first) == 5 + 2
    seen = [p["id"] for page in pages for p in page["posts"]]
    assert len(seen) == len(set(seen))
    assert set(seen) == pinned | plain
    assert pages[-1]["has_more"] is False


def test_detail_of_an_unfollowed_unlisted_tenant_post_is_404_but_a_follower_still_resolves_it(
    db, client
):
    outsider, follower = _customer(db), _customer(db)
    tenant = _tenant(db, listed=False)
    post = _post(db, tenant)
    _follow(db, follower, tenant)

    resp = client.get(f"{CHANNELS}/{post.id}", headers=outsider.headers)
    assert resp.status_code == 404
    assert resp.json() == NOT_FOUND

    resp = client.get(f"{CHANNELS}/{post.id}", headers=follower.headers)
    assert resp.status_code == 200
    assert resp.json()["engagement"]["share_url"] is None


@pytest.mark.parametrize("following_only", ["true", "false"])
def test_list_hides_non_active_tenants_in_both_branches(db, client, following_only):
    c = _customer(db)
    active = _tenant(db)
    suspended = _tenant(db, status=TenantStatus.SUSPENDED)
    keep = _post(db, active)
    _post(db, suspended)
    _follow(db, c, active)
    _follow(db, c, suspended)
    ids = [p["id"] for p in _feed(client, c, following_only=following_only).json()["posts"]]
    assert ids == [str(keep.id)]


def test_list_cursor_unchanged_with_a_suspended_tenant_present(db, client):
    c = _customer(db)
    active = _tenant(db)
    _post(db, _tenant(db, status=TenantStatus.SUSPENDED))
    for _ in range(3):
        _post(db, active)
    body = _feed(client, c, limit=2).json()
    assert len(body["posts"]) == 2 and body["has_more"] is True
    body = _feed(client, c, limit=3).json()
    assert len(body["posts"]) == 3 and body["has_more"] is False
