"""The one shared post visibility predicate (Explore posts column + post detail)."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db.models.customer_engagement import (
    ChannelPostStatus,
    CustomerBusinessFollow,
    TenantChannelPost,
)
from app.db.models.customer_user import CustomerUser
from app.db.models.tenant import Tenant, TenantStatus
from app.services.channel_post_visibility import is_post_visible, visible_posts_select
from app.utils.datetime import utcnow_aware


def _customer(db) -> CustomerUser:
    c = CustomerUser(
        full_name="Test Customer",
        email=f"t+{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(c)
    db.commit()
    return c


def _tenant(db, **kwargs) -> Tenant:
    values = {
        "name": f"t_{uuid.uuid4().hex[:8]}",
        "display_name": "Biz",
        "api_key_hash": f"hash_{uuid.uuid4().hex}",
        "public_slug": f"biz-{uuid.uuid4().hex[:6]}",
        "is_publicly_listed": True,
    }
    values.update(kwargs)
    t = Tenant(**values)
    db.add(t)
    db.commit()
    return t


def _post(db, tenant, *, status=ChannelPostStatus.PUBLISHED, published=True) -> TenantChannelPost:
    p = TenantChannelPost(
        tenant_id=tenant.id,
        title="A post title",
        excerpt="An excerpt long enough",
        content="Some content that is long enough to be valid.",
        status=status,
        published_at=utcnow_aware() - timedelta(hours=1) if published else None,
    )
    db.add(p)
    db.commit()
    return p


def _follow(db, customer, tenant) -> None:
    db.add(CustomerBusinessFollow(customer_user_id=customer.id, tenant_id=tenant.id))
    db.commit()


@pytest.mark.parametrize(
    ("listed", "followed", "tenant_status", "post_status", "published", "visible"),
    [
        (True, False, TenantStatus.ACTIVE, ChannelPostStatus.PUBLISHED, True, True),
        (False, True, TenantStatus.ACTIVE, ChannelPostStatus.PUBLISHED, True, True),
        (False, False, TenantStatus.ACTIVE, ChannelPostStatus.PUBLISHED, True, False),
        (True, True, TenantStatus.SUSPENDED, ChannelPostStatus.PUBLISHED, True, False),
        (True, True, TenantStatus.ACTIVE, ChannelPostStatus.DRAFT, True, False),
        (True, True, TenantStatus.ACTIVE, ChannelPostStatus.ARCHIVED, True, False),
        (True, True, TenantStatus.ACTIVE, ChannelPostStatus.PUBLISHED, False, False),
    ],
)
def test_predicate_matrix(db, listed, followed, tenant_status, post_status, published, visible):
    me = _customer(db)
    t = _tenant(db, is_publicly_listed=listed, status=tenant_status)
    p = _post(db, t, status=post_status, published=published)
    if followed:
        _follow(db, me, t)
    ids = db.execute(visible_posts_select(me.id, TenantChannelPost.id)).scalars().all()
    assert (p.id in ids) is visible
    assert is_post_visible(db, me.id, p.id) is visible


def test_is_post_visible_matches_the_select(db):
    me = _customer(db)
    listed = _tenant(db)
    unlisted = _tenant(db, is_publicly_listed=False)
    posts = [_post(db, listed), _post(db, unlisted), _post(db, listed, published=False)]
    selected = set(db.execute(visible_posts_select(me.id, TenantChannelPost.id)).scalars().all())
    for p in posts:
        assert is_post_visible(db, me.id, p.id) is (p.id in selected)
    assert is_post_visible(db, me.id, uuid.uuid4()) is False


def test_follow_of_another_customer_does_not_make_it_visible(db):
    me, other = _customer(db), _customer(db)
    unlisted = _tenant(db, is_publicly_listed=False)
    p = _post(db, unlisted)
    _follow(db, other, unlisted)
    assert is_post_visible(db, me.id, p.id) is False
    assert is_post_visible(db, other.id, p.id) is True
    ids = db.execute(select(visible_posts_select(me.id, TenantChannelPost.id).subquery())).all()
    assert ids == []
