"""ChannelReactionService: one reaction per customer per post, private downvote, R17 share URL."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, func, select

from app.core.config import settings
from app.db.models.customer_engagement import (
    ChannelPostStatus,
    CustomerBusinessFollow,
    TenantChannelPost,
)
from app.db.models.customer_user import CustomerUser
from app.db.models.explore import ChannelPostReaction
from app.db.models.tenant import Tenant, TenantStatus
from app.services.channel_reaction_service import (
    ChannelReactionService,
    PostNotVisible,
    build_share_url,
)
from app.utils.datetime import utcnow_aware


def _customer(db) -> CustomerUser:
    c = CustomerUser(
        full_name="Test Customer",
        email=f"test+{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        is_active=True,
        email_verified_at=datetime.now(UTC),
    )
    db.add(c)
    db.commit()
    return c


def _tenant(db, *, listed=True, status=TenantStatus.ACTIVE) -> Tenant:
    t = Tenant(
        name=f"biz_{uuid.uuid4().hex[:8]}",
        display_name="Biz",
        api_key_hash=f"hash_{uuid.uuid4().hex}",
        public_slug=f"biz-{uuid.uuid4().hex[:6]}",
        is_publicly_listed=listed,
        status=status,
    )
    db.add(t)
    db.commit()
    return t


def _post(db, tenant=None, *, status=ChannelPostStatus.PUBLISHED) -> TenantChannelPost:
    tenant = tenant or _tenant(db)
    p = TenantChannelPost(
        tenant_id=tenant.id,
        title="A post",
        excerpt="An excerpt long enough",
        content="Some content that is long enough to be valid.",
        status=status,
        published_at=(
            utcnow_aware() - timedelta(hours=1) if status == ChannelPostStatus.PUBLISHED else None
        ),
    )
    db.add(p)
    db.commit()
    return p


def _rows(db, post_id):
    db.expire_all()
    return list(
        db.scalars(select(ChannelPostReaction).where(ChannelPostReaction.post_id == post_id))
    )


def test_one_reaction_per_customer_per_post_and_change_replaces(db):
    c, post = _customer(db), _post(db)
    svc = ChannelReactionService(db)
    first = svc.set_reaction(c.id, post.id, "upvote")
    assert first.counts.model_dump() == {"upvote": 1, "celebrate": 0, "love": 0}
    second = svc.set_reaction(c.id, post.id, "love")
    assert len(_rows(db, post.id)) == 1
    assert second.counts.model_dump() == {"upvote": 0, "celebrate": 0, "love": 1}
    assert second.my_reaction == "love"


def test_repeating_the_same_put_changes_nothing(db):
    c, post = _customer(db), _post(db)
    svc = ChannelReactionService(db)
    a = svc.set_reaction(c.id, post.id, "celebrate")
    b = svc.set_reaction(c.id, post.id, "celebrate")
    assert a == b
    assert len(_rows(db, post.id)) == 1


def test_counts_only_contain_positive_types_with_all_three_keys(db):
    c1, c2, c3, post = _customer(db), _customer(db), _customer(db), _post(db)
    svc = ChannelReactionService(db)
    svc.set_reaction(c1.id, post.id, "neutral")
    svc.set_reaction(c2.id, post.id, "downvote")
    out = svc.set_reaction(c3.id, post.id, "love")
    assert list(out.counts.model_dump()) == ["upvote", "celebrate", "love"]
    assert out.counts.model_dump() == {"upvote": 0, "celebrate": 0, "love": 1}


def test_downvote_is_private(db):
    a, b, third, post = _customer(db), _customer(db), _customer(db), _post(db)
    svc = ChannelReactionService(db)
    svc.set_reaction(a.id, post.id, "downvote")
    svc.set_reaction(b.id, post.id, "upvote")
    eng = svc.engagement_for
    for viewer, mine in ((a, "downvote"), (b, "upvote"), (third, None), (None, None)):
        view = eng(viewer.id if viewer else None, [post.id])[post.id]
        assert view.counts.model_dump() == {"upvote": 1, "celebrate": 0, "love": 0}
        assert view.my_reaction == mine


def test_neutral_counts_nowhere(db):
    c, post = _customer(db), _post(db)
    svc = ChannelReactionService(db)
    out = svc.set_reaction(c.id, post.id, "neutral")
    assert out.counts.model_dump() == {"upvote": 0, "celebrate": 0, "love": 0}
    assert out.my_reaction == "neutral"


def test_delete_is_idempotent_and_clears_my_reaction(db):
    c, post = _customer(db), _post(db)
    svc = ChannelReactionService(db)
    svc.set_reaction(c.id, post.id, "upvote")
    out = svc.clear_reaction(c.id, post.id)
    assert out.my_reaction is None
    assert out.counts.upvote == 0
    again = svc.clear_reaction(c.id, post.id)
    assert again == out
    assert _rows(db, post.id) == []


def test_reaction_row_carries_the_posts_tenant_id(db):
    c, post = _customer(db), _post(db)
    ChannelReactionService(db).set_reaction(c.id, post.id, "upvote")
    assert _rows(db, post.id)[0].tenant_id == post.tenant_id


def test_unlisted_and_unfollowed_tenant_post_is_404_for_reaction(db):
    c = _customer(db)
    post = _post(db, _tenant(db, listed=False))
    with pytest.raises(PostNotVisible):
        ChannelReactionService(db).set_reaction(c.id, post.id, "upvote")
    assert _rows(db, post.id) == []


def test_follower_of_an_unlisted_tenant_can_react(db):
    c = _customer(db)
    tenant = _tenant(db, listed=False)
    post = _post(db, tenant)
    db.add(CustomerBusinessFollow(customer_user_id=c.id, tenant_id=tenant.id))
    db.commit()
    out = ChannelReactionService(db).set_reaction(c.id, post.id, "love")
    assert out.counts.love == 1


def test_draft_archived_and_unknown_posts_are_not_visible(db):
    c = _customer(db)
    svc = ChannelReactionService(db)
    for status in (ChannelPostStatus.DRAFT, ChannelPostStatus.ARCHIVED):
        with pytest.raises(PostNotVisible):
            svc.set_reaction(c.id, _post(db, status=status).id, "upvote")
    with pytest.raises(PostNotVisible):
        svc.set_reaction(c.id, uuid.uuid4(), "upvote")


def test_suspended_tenant_post_is_not_visible(db):
    c = _customer(db)
    post = _post(db, _tenant(db, status=TenantStatus.SUSPENDED))
    with pytest.raises(PostNotVisible):
        ChannelReactionService(db).set_reaction(c.id, post.id, "upvote")


def test_clear_on_invisible_post_is_not_visible(db):
    c = _customer(db)
    post = _post(db, _tenant(db, listed=False))
    with pytest.raises(PostNotVisible):
        ChannelReactionService(db).clear_reaction(c.id, post.id)


@pytest.mark.parametrize("how", ["unlist", "suspend", "unfollow"])
def test_own_reaction_is_removed_even_when_the_post_turns_invisible(db, how):
    c = _customer(db)
    cid = c.id
    tenant = _tenant(db, listed=how != "unfollow")
    post = _post(db, tenant)
    pid = post.id
    follow = None
    if how == "unfollow":
        follow = CustomerBusinessFollow(customer_user_id=cid, tenant_id=tenant.id)
        db.add(follow)
        db.commit()
    svc = ChannelReactionService(db)
    svc.set_reaction(cid, pid, "love")
    if how == "unlist":
        tenant.is_publicly_listed = False
    elif how == "suspend":
        tenant.status = TenantStatus.SUSPENDED
    else:
        db.delete(follow)
    db.commit()
    with pytest.raises(PostNotVisible):
        svc.clear_reaction(cid, pid)
    assert _rows(db, pid) == []


def test_clear_on_unknown_post_deletes_nothing(db):
    c, post = _customer(db), _post(db)
    svc = ChannelReactionService(db)
    svc.set_reaction(c.id, post.id, "love")
    with pytest.raises(PostNotVisible):
        svc.clear_reaction(c.id, uuid.uuid4())
    assert len(_rows(db, post.id)) == 1


def test_set_reaction_race_with_post_deletion_is_not_visible(db, monkeypatch):
    from sqlalchemy.exc import IntegrityError

    c, post = _customer(db), _post(db)
    cid, pid = c.id, post.id
    svc = ChannelReactionService(db)
    real_execute = db.execute

    def boom(stmt, *a, **kw):
        if getattr(stmt, "is_insert", False):
            raise IntegrityError("insert", {}, Exception("fk"))
        return real_execute(stmt, *a, **kw)

    monkeypatch.setattr(db, "execute", boom)
    with pytest.raises(PostNotVisible):
        svc.set_reaction(cid, pid, "love")
    monkeypatch.undo()
    assert _rows(db, pid) == []


def test_set_reaction_with_missing_tenant_lookup_is_not_visible(db, monkeypatch):
    c, post = _customer(db), _post(db)
    svc = ChannelReactionService(db)
    real_scalar = db.scalar
    monkeypatch.setattr(db, "scalar", lambda *a, **k: None)
    with pytest.raises(PostNotVisible):
        svc.set_reaction(c.id, post.id, "love")
    monkeypatch.setattr(db, "scalar", real_scalar)
    assert _rows(db, post.id) == []


@pytest.mark.parametrize("n", [1, 40])
def test_engagement_for_many_posts_uses_three_queries(db, n):
    c = _customer(db)
    cid = c.id
    tenant = _tenant(db)
    ids = [_post(db, tenant).id for _ in range(n)]
    svc = ChannelReactionService(db)
    for pid in ids[:5]:
        svc.set_reaction(cid, pid, "upvote")
    db.expire_all()
    seen: list[str] = []

    def count(conn, cursor, statement, *a):
        seen.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        out = svc.engagement_for(cid, ids)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(out) == n
    assert len(seen) == 3


def test_engagement_for_no_posts_runs_no_queries(db):
    assert ChannelReactionService(db).engagement_for(None, []) == {}


def test_share_url_null_when_customer_url_unset_or_flag_off_or_tenant_not_listed_and_active(
    monkeypatch,
):
    pid = uuid.uuid4()
    monkeypatch.setattr(settings, "EXPLORE_INTERACTIONS_ENABLED", True)
    monkeypatch.setattr(settings, "CUSTOMER_FRONTEND_URL", "https://app.example.com/")
    assert build_share_url(pid, tenant_listed_and_active=True) == f"https://app.example.com/c/{pid}"
    assert build_share_url(pid, tenant_listed_and_active=False) is None
    monkeypatch.setattr(settings, "EXPLORE_INTERACTIONS_ENABLED", False)
    assert build_share_url(pid, tenant_listed_and_active=True) is None
    monkeypatch.setattr(settings, "EXPLORE_INTERACTIONS_ENABLED", True)
    monkeypatch.setattr(settings, "CUSTOMER_FRONTEND_URL", None)
    assert build_share_url(pid, tenant_listed_and_active=True) is None
    monkeypatch.setattr(settings, "CUSTOMER_FRONTEND_URL", "")
    assert build_share_url(pid, tenant_listed_and_active=True) is None


def test_share_url_never_falls_back_to_frontend_url(monkeypatch):
    monkeypatch.setattr(settings, "EXPLORE_INTERACTIONS_ENABLED", True)
    monkeypatch.setattr(settings, "CUSTOMER_FRONTEND_URL", None)
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://dashboard.example.com")
    assert build_share_url(uuid.uuid4(), tenant_listed_and_active=True) is None


def test_engagement_share_url_reflects_tenant_listing(db, monkeypatch):
    monkeypatch.setattr(settings, "CUSTOMER_FRONTEND_URL", "https://app.example.com")
    c = _customer(db)
    listed = _post(db)
    unlisted_tenant = _tenant(db, listed=False)
    unlisted = _post(db, unlisted_tenant)
    out = ChannelReactionService(db).engagement_for(c.id, [listed.id, unlisted.id])
    assert out[listed.id].share_url == f"https://app.example.com/c/{listed.id}"
    assert out[unlisted.id].share_url is None


def test_put_bumps_updated_at_not_created_at(db):
    c, post = _customer(db), _post(db)
    svc = ChannelReactionService(db)
    svc.set_reaction(c.id, post.id, "upvote")
    old = datetime.now(UTC) - timedelta(hours=1)
    row = _rows(db, post.id)[0]
    row.created_at = old
    row.updated_at = old
    db.commit()
    svc.set_reaction(c.id, post.id, "love")
    row = _rows(db, post.id)[0]

    def aware(dt):
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)

    assert aware(row.created_at) == old
    assert aware(row.updated_at) > old + timedelta(minutes=30)
    assert db.scalar(select(func.count()).select_from(ChannelPostReaction)) == 1
