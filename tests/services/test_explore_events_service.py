"""ExploreEventsService against the SQLite `db` fixture (flag at its default ON)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.core.config import settings
from app.db.models.customer_engagement import (
    ChannelPostStatus,
    CustomerBusinessFollow,
    TenantChannelPost,
)
from app.db.models.customer_user import CustomerUser
from app.db.models.explore import ExploreEvent
from app.db.models.tenant import Tenant
from app.schemas.explore_feed import ExploreEventsRequest
from app.services.explore_events_service import ExploreEventsService
from app.services.explore_ranking import ranking_variant_for
from app.utils.datetime import utcnow_aware

NOW = datetime(2026, 11, 12, 12, 30, tzinfo=UTC)


def _customer(db, *, personalise: bool = True) -> CustomerUser:
    c = CustomerUser(
        full_name="Test Customer",
        email=f"t+{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        is_active=True,
        explore_personalisation_enabled=personalise,
    )
    db.add(c)
    db.commit()
    return c


def _tenant(db, *, listed: bool = True) -> Tenant:
    t = Tenant(
        name=f"biz_{uuid.uuid4().hex[:8]}",
        display_name="Biz",
        api_key_hash=f"hash_{uuid.uuid4().hex}",
        public_slug=f"biz-{uuid.uuid4().hex[:6]}",
        is_publicly_listed=listed,
    )
    db.add(t)
    db.commit()
    return t


def _post(db, tenant) -> TenantChannelPost:
    p = TenantChannelPost(
        tenant_id=tenant.id,
        title="A post",
        excerpt="An excerpt long enough",
        content="Some content that is long enough to be valid.",
        status=ChannelPostStatus.PUBLISHED,
        published_at=utcnow_aware() - timedelta(hours=1),
    )
    db.add(p)
    db.commit()
    return p


def _req(*events: dict, variant: str | None = None) -> ExploreEventsRequest:
    return ExploreEventsRequest.model_validate({"ranking_variant": variant, "events": list(events)})


def _impression(post_id, surface="explore_posts", position=0) -> dict:
    return {
        "type": "impression",
        "subject_type": "post",
        "subject_id": str(post_id),
        "surface": surface,
        "position": position,
    }


def _rows(db, customer) -> list[ExploreEvent]:
    db.expire_all()
    return list(
        db.scalars(select(ExploreEvent).where(ExploreEvent.customer_user_id == customer.id))
    )


def test_flag_off_writes_nothing(db, monkeypatch):
    monkeypatch.setattr(settings, "EXPLORE_EVENTS_ENABLED", False)
    c = _customer(db)
    post = _post(db, _tenant(db))
    assert ExploreEventsService(db).record(c.id, _req(_impression(post.id))) == 0
    assert _rows(db, c) == []


def test_personalisation_off_writes_nothing(db):
    c = _customer(db, personalise=False)
    post = _post(db, _tenant(db))
    assert ExploreEventsService(db).record(c.id, _req(_impression(post.id))) == 0
    assert _rows(db, c) == []


def test_switch_off_after_on_stops_writes_but_keeps_old_rows(db):
    c = _customer(db)
    post = _post(db, _tenant(db))
    svc = ExploreEventsService(db)
    assert svc.record(c.id, _req(_impression(post.id)), now=NOW) == 1
    c.explore_personalisation_enabled = False
    db.commit()
    assert svc.record(c.id, _req(_impression(post.id)), now=NOW + timedelta(hours=2)) == 0
    assert len(_rows(db, c)) == 1


def test_mixed_batch_stores_only_visible_deduped_events(db):
    c = _customer(db)
    listed = _tenant(db)
    hidden = _tenant(db, listed=False)
    good_post = _post(db, listed)
    hidden_post = _post(db, hidden)
    req = _req(
        _impression(good_post.id),
        _impression(uuid.uuid4()),
        _impression(hidden_post.id),
        {
            "type": "tap",
            "subject_type": "business",
            "subject_id": str(listed.id),
            "surface": "explore_businesses",
        },
        {"type": "visit", "subject_type": "page", "surface": "channels_page"},
    )
    assert ExploreEventsService(db).record(c.id, req, now=NOW) == 3
    assert len(_rows(db, c)) == 3


def test_business_event_for_unlisted_followed_tenant_is_kept_unfollowed_dropped(db):
    c = _customer(db)
    followed = _tenant(db, listed=False)
    other = _tenant(db, listed=False)
    db.add(CustomerBusinessFollow(customer_user_id=c.id, tenant_id=followed.id))
    db.commit()
    ev = lambda t: {  # noqa: E731
        "type": "tap",
        "subject_type": "business",
        "subject_id": str(t.id),
        "surface": "explore_businesses",
    }
    ExploreEventsService(db).record(c.id, _req(ev(followed), ev(other)), now=NOW)
    assert [r.tenant_id for r in _rows(db, c)] == [followed.id]


def test_duplicate_impression_in_one_request_is_stored_once(db):
    c = _customer(db)
    post = _post(db, _tenant(db))
    ExploreEventsService(db).record(
        c.id, _req(_impression(post.id), _impression(post.id, position=3)), now=NOW
    )
    assert len(_rows(db, c)) == 1


def test_same_impression_next_hour_is_stored_again(db):
    c = _customer(db)
    post = _post(db, _tenant(db))
    svc = ExploreEventsService(db)
    svc.record(c.id, _req(_impression(post.id)), now=NOW)
    svc.record(c.id, _req(_impression(post.id)), now=NOW + timedelta(minutes=10))
    assert len(_rows(db, c)) == 1
    svc.record(c.id, _req(_impression(post.id)), now=NOW + timedelta(hours=1))
    assert len(_rows(db, c)) == 2


def test_other_surface_same_hour_is_a_separate_impression(db):
    c = _customer(db)
    post = _post(db, _tenant(db))
    ExploreEventsService(db).record(
        c.id, _req(_impression(post.id), _impression(post.id, surface="channels_page")), now=NOW
    )
    assert len(_rows(db, c)) == 2


def test_duplicate_taps_are_not_deduped(db):
    c = _customer(db)
    post = _post(db, _tenant(db))
    tap = {
        "type": "tap",
        "subject_type": "post",
        "subject_id": str(post.id),
        "surface": "explore_posts",
    }
    svc = ExploreEventsService(db)
    svc.record(c.id, _req(tap), now=NOW)
    svc.record(c.id, _req(tap), now=NOW)
    assert len(_rows(db, c)) == 2


def test_server_variant_and_time_win(db):
    c = _customer(db)
    post = _post(db, _tenant(db))
    ev = _impression(post.id) | {"occurred_at": "2020-01-01T00:00:00Z"}
    ExploreEventsService(db).record(c.id, _req(ev, variant="zzz"))
    (row,) = _rows(db, c)
    assert row.ranking_variant == ranking_variant_for(c.id)
    created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=UTC)
    assert abs(utcnow_aware() - created) < timedelta(minutes=1)
    assert row.occurred_hour.year != 2020


def test_post_event_sets_tenant_post_and_subject_ids_business_event_sets_tenant_only_page_event_none(
    db,
):
    c = _customer(db)
    tenant = _tenant(db)
    post = _post(db, tenant)
    req = _req(
        {
            "type": "tap",
            "subject_type": "post",
            "subject_id": str(post.id),
            "surface": "post_detail",
            "position": 4,
        },
        {
            "type": "tap",
            "subject_type": "business",
            "subject_id": str(tenant.id),
            "surface": "explore_businesses",
        },
        {"type": "visit", "subject_type": "page", "surface": "explore_posts"},
    )
    ExploreEventsService(db).record(c.id, req, now=NOW)
    by_subject = {r.subject_type: r for r in _rows(db, c)}
    assert (by_subject["post"].tenant_id, by_subject["post"].post_id) == (tenant.id, post.id)
    assert by_subject["post"].subject_id == post.id
    assert by_subject["post"].position == 4
    assert (by_subject["business"].tenant_id, by_subject["business"].post_id) == (tenant.id, None)
    assert by_subject["business"].subject_id == tenant.id
    page = by_subject["page"]
    assert (page.tenant_id, page.post_id, page.subject_id) == (None, None, None)


def test_share_event_stores_method(db):
    c = _customer(db)
    post = _post(db, _tenant(db))
    ev = {
        "type": "share",
        "subject_type": "post",
        "subject_id": str(post.id),
        "surface": "post_detail",
        "method": "copy",
    }
    ExploreEventsService(db).record(c.id, _req(ev), now=NOW)
    (row,) = _rows(db, c)
    assert (row.event_type, row.method) == ("share", "copy")


def test_events_land_only_on_the_given_customer(db):
    a, b = _customer(db), _customer(db)
    post = _post(db, _tenant(db))
    ExploreEventsService(db).record(a.id, _req(_impression(post.id)), now=NOW)
    assert db.scalar(select(func.count()).select_from(ExploreEvent)) == 1
    assert _rows(db, b) == []


def _tap(post_id) -> dict:
    return {
        "type": "tap",
        "subject_type": "post",
        "subject_id": str(post_id),
        "surface": "explore_posts",
    }


def test_identical_events_in_one_request_collapse(db):
    c = _customer(db)
    tenant = _tenant(db)
    p1, p2 = _post(db, tenant), _post(db, tenant)
    svc = ExploreEventsService(db)
    svc.record(c.id, _req(*[_tap(p1.id)] * 50), now=NOW)
    assert len(_rows(db, c)) == 1
    svc.record(c.id, _req(_tap(p1.id), _tap(p2.id)), now=NOW)
    assert len(_rows(db, c)) == 3  # the same tap in a new request is stored again


def test_listed_business_without_slug_is_dropped(db):
    c = _customer(db)
    t = _tenant(db)
    t.public_slug = None
    db.commit()
    ev = {
        "type": "tap",
        "subject_type": "business",
        "subject_id": str(t.id),
        "surface": "explore_businesses",
    }
    ExploreEventsService(db).record(c.id, _req(ev), now=NOW)
    assert _rows(db, c) == []


def test_fk_race_returns_zero_and_rolls_back(db, monkeypatch):
    from sqlalchemy.exc import IntegrityError

    c = _customer(db)
    post = _post(db, _tenant(db))
    svc = ExploreEventsService(db)
    real_execute = db.execute
    rolled_back = []

    def execute(stmt, *a, **k):
        if getattr(stmt, "is_insert", False):
            raise IntegrityError("insert", {}, Exception("fk"))
        return real_execute(stmt, *a, **k)

    monkeypatch.setattr(db, "execute", execute)
    monkeypatch.setattr(db, "rollback", lambda: rolled_back.append(True))
    assert svc.record(c.id, _req(_tap(post.id)), now=NOW) == 0
    assert rolled_back == [True]


def test_partial_index_conflict_target_works_on_postgres(db_session):
    """ON CONFLICT must repeat the partial predicate or Postgres cannot infer the unique index."""
    db = db_session
    c = _customer(db)
    post = _post(db, _tenant(db))
    svc = ExploreEventsService(db)
    tap = {
        "type": "tap",
        "subject_type": "post",
        "subject_id": str(post.id),
        "surface": "explore_posts",
    }
    svc.record(c.id, _req(_impression(post.id), _impression(post.id), tap), now=NOW)
    svc.record(c.id, _req(tap), now=NOW)
    svc.record(c.id, _req(_impression(post.id)), now=NOW + timedelta(minutes=5))
    kinds = sorted(r.event_type for r in _rows(db, c))
    assert kinds == ["impression", "tap", "tap"]
    svc.record(c.id, _req(_impression(post.id)), now=NOW + timedelta(hours=1))
    assert len(_rows(db, c)) == 4
