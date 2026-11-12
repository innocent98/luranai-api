"""ExploreFeedService.ranked_channel_posts against the SQLite `db` fixture."""

import uuid
from datetime import timedelta

from app.db.models.customer_engagement import (
    ChannelPostStatus,
    CustomerBusinessFollow,
    TenantChannelPost,
)
from app.db.models.customer_user import CustomerUser
from app.db.models.tenant import Tenant
from app.services import explore_ranking_weights as w
from app.services.explore_feed_service import ExploreFeedService
from app.services.explore_ranking import ranking_variant_for
from app.utils.datetime import utcnow_aware


def _customer(db, *, variant: str = w.VARIANT_RANKED) -> CustomerUser:
    cid = uuid.uuid4()
    while ranking_variant_for(cid) != variant:
        cid = uuid.uuid4()
    c = CustomerUser(
        id=cid,
        full_name="Test Customer",
        email=f"t+{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(c)
    db.commit()
    return c


def _tenant(db, name: str = "Biz", **kwargs) -> Tenant:
    values = {
        "name": f"{name}_{uuid.uuid4().hex[:8]}",
        "display_name": name,
        "api_key_hash": f"hash_{uuid.uuid4().hex}",
        "public_slug": f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}",
        "is_publicly_listed": True,
    }
    values.update(kwargs)
    t = Tenant(**values)
    db.add(t)
    db.commit()
    return t


def _post(
    db, tenant, *, age_hours: float = 1, pinned: bool = False, title="A post"
) -> TenantChannelPost:
    p = TenantChannelPost(
        tenant_id=tenant.id,
        title=title,
        excerpt="An excerpt long enough",
        content="Some content that is long enough to be valid.",
        status=ChannelPostStatus.PUBLISHED,
        is_pinned=pinned,
        published_at=utcnow_aware() - timedelta(hours=age_hours),
    )
    db.add(p)
    db.commit()
    return p


def _follow(db, customer, tenant) -> None:
    db.add(CustomerBusinessFollow(customer_user_id=customer.id, tenant_id=tenant.id))
    db.commit()


def _ids(resp) -> list:
    return [p.id for p in resp.posts]


def _run(db, customer, limit: int = 12):
    return ExploreFeedService(db).ranked_channel_posts(customer.id, limit=limit)


def test_posts_older_than_30_days_are_not_eligible(db):
    me = _customer(db)
    t = _tenant(db)
    fresh = _post(db, t, age_hours=24)
    _post(db, t, age_hours=24 * 31)
    assert _ids(_run(db, me)) == [fresh.id]


def test_limit_caps_the_column(db):
    me = _customer(db)
    for i in range(6):
        _post(db, _tenant(db, f"Biz {i}"))
    assert len(_run(db, me, limit=4).posts) == 4


def test_at_most_two_posts_per_tenant(db):
    me = _customer(db)
    chatty = _tenant(db, "Chatty")
    for i in range(6):
        _post(db, chatty, age_hours=i + 1)
    quiet = [_post(db, _tenant(db, f"Quiet {i}"), age_hours=100) for i in range(3)]
    resp = _run(db, me)
    assert len(resp.posts) == 5
    assert sum(1 for p in resp.posts if p.tenant_id == chatty.id) == 2
    assert {q.id for q in quiet} <= set(_ids(resp))


def test_followed_tenants_post_outranks_an_identical_unfollowed_one(db):
    me = _customer(db)
    followed = _tenant(db, "Followed")
    other = _tenant(db, "Other")
    _follow(db, me, followed)
    _post(db, other, age_hours=24)
    mine = _post(db, followed, age_hours=24)
    resp = _run(db, me)
    assert resp.posts[0].id == mine.id
    assert resp.posts[0].is_following is True


def test_pin_boost_lasts_seven_days(db):
    me = _customer(db)
    pinned_recent = _post(db, _tenant(db, "A"), age_hours=24 * 3, pinned=True)
    newer = _post(db, _tenant(db, "B"), age_hours=24 * 2)
    assert _ids(_run(db, me))[:2] == [pinned_recent.id, newer.id]

    db.query(TenantChannelPost).delete()
    db.commit()
    pinned_old = _post(db, _tenant(db, "C"), age_hours=24 * 10, pinned=True)
    newer_unpinned = _post(db, _tenant(db, "D"), age_hours=24 * 9)
    assert _ids(_run(db, me))[:2] == [newer_unpinned.id, pinned_old.id]


def test_holdout_order_is_pinned_then_newest_with_no_diversity(db):
    me = _customer(db, variant=w.VARIANT_HOLDOUT)
    chatty = _tenant(db, "Chatty")
    old_pinned = _post(db, chatty, age_hours=24 * 20, pinned=True)
    posts = [_post(db, chatty, age_hours=i + 1) for i in range(4)]
    resp = _run(db, me)
    assert resp.ranking_variant == w.VARIANT_HOLDOUT
    # Pinned first (even old), then newest first; more than 2 from one tenant is allowed.
    assert _ids(resp) == [old_pinned.id] + [p.id for p in posts]


def test_holdout_and_ranked_share_one_eligible_set(db):
    ranked_me = _customer(db, variant=w.VARIANT_RANKED)
    holdout_me = _customer(db, variant=w.VARIANT_HOLDOUT)
    unlisted = _tenant(db, "Unlisted", is_publicly_listed=False)
    for i in range(3):
        _post(db, _tenant(db, f"Biz {i}"), age_hours=i + 1)
    _post(db, unlisted)
    _post(db, _tenant(db, "Old"), age_hours=24 * 40)
    assert set(_ids(_run(db, ranked_me))) == set(_ids(_run(db, holdout_me)))
    assert len(_ids(_run(db, ranked_me))) == 3


def test_no_eligible_posts_is_200_empty(db):
    resp = _run(db, _customer(db))
    assert resp.posts == []
    assert resp.ranking_variant in (w.VARIANT_RANKED, w.VARIANT_HOLDOUT)


def test_unlisted_and_unfollowed_tenant_post_never_appears(db):
    me = _customer(db)
    _post(db, _tenant(db, "Hidden", is_publicly_listed=False))
    assert _run(db, me).posts == []


def test_followed_unlisted_tenant_post_appears(db):
    me = _customer(db)
    t = _tenant(db, "Hidden", is_publicly_listed=False)
    _follow(db, me, t)
    p = _post(db, t)
    assert _ids(_run(db, me)) == [p.id]


def test_naive_row_datetimes_do_not_crash_scoring(db):
    # SQLite hands timestamps back naive; ranked and holdout both must cope.
    for variant in (w.VARIANT_RANKED, w.VARIANT_HOLDOUT):
        me = _customer(db, variant=variant)
        p = _post(db, _tenant(db, "Naive"), pinned=True)
        db.expire_all()
        assert p.id in _ids(_run(db, me))


def test_reasons_are_the_business_fit_subset(db):
    me = _customer(db)
    t = _tenant(db, "Followed", is_featured=True)
    _follow(db, me, t)
    _post(db, t)
    resp = _run(db, me)
    reasons = resp.posts[0].reasons
    assert "following" in reasons
    assert len(reasons) <= 3
    # popular_now / new / featured are business-list reasons, not post-fit reasons.
    assert not ({"popular_now", "new", "featured"} & set(reasons))
