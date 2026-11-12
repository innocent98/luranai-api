"""ExploreFeedService and the signals loader, against the SQLite `db` fixture."""

import uuid
from datetime import timedelta

from app.db.models.conversation import ConversationSession
from app.db.models.customer_engagement import CustomerBusinessFollow
from app.db.models.customer_user import CustomerUser
from app.db.models.review import SessionRating
from app.db.models.tenant import Tenant, TenantStatus
from app.schemas.explore import TenantCategory
from app.services import explore_ranking_weights as w
from app.services.explore_feed_service import ExploreFeedService
from app.services.explore_ranking import default_order, ranking_variant_for
from app.services.explore_signals import load_customer_signals, load_popularity
from app.services.visitor_service import VisitorService
from app.utils.datetime import utcnow_aware

KNOWN_REASONS = set(w.REASON_ORDER)


def _customer(db, *, variant: str | None = w.VARIANT_RANKED, **kwargs) -> CustomerUser:
    """Create a customer; `variant` picks an id that lands in that ranking variant."""
    cid = uuid.uuid4()
    while variant is not None and ranking_variant_for(cid) != variant:
        cid = uuid.uuid4()
    c = CustomerUser(
        id=cid,
        full_name="Test Customer",
        email=f"t+{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        is_active=True,
        **kwargs,
    )
    db.add(c)
    db.commit()
    return c


def _tenant(db, name: str, **kwargs) -> Tenant:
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


def _session(db, customer, tenant, *, last_message_at=None, created_at=None) -> ConversationSession:
    s = ConversationSession(
        tenant_id=tenant.id,
        user_identifier=f"customer-{uuid.uuid4().hex[:8]}",
        customer_user_id=customer.id if customer else None,
    )
    if last_message_at is not None:
        s.last_message_at = last_message_at
    if created_at is not None:
        s.created_at = created_at
    db.add(s)
    db.commit()
    return s


def _rate(db, session, score: int) -> None:
    db.add(
        SessionRating(
            tenant_id=session.tenant_id,
            session_id=session.id,
            score=score,
            user_identifier="v",
        )
    )
    db.commit()


def _follow(db, customer, tenant) -> None:
    db.add(CustomerBusinessFollow(customer_user_id=customer.id, tenant_id=tenant.id))
    db.commit()


def _list(db, customer, **kw):
    params = {"q": None, "category": None, "page": 1, "page_size": 50}
    params.update(kw)
    return ExploreFeedService(db).ranked_businesses(customer.id, **params)


def _names(resp) -> list[str]:
    return [b.display_name for b in resp.businesses]


def test_only_listed_active_slugged_tenants_are_candidates(db):
    me = _customer(db)
    _tenant(db, "Visible")
    _tenant(db, "Unlisted", is_publicly_listed=False)
    _tenant(db, "Suspended", status=TenantStatus.SUSPENDED)
    _tenant(db, "Slugless", public_slug=None)
    resp = _list(db, me)
    assert _names(resp) == ["Visible"]
    assert resp.total == 1
    assert all(b.is_private is False for b in resp.businesses)


def test_q_matches_the_public_directory_for_listed_tenants(db):
    me = _customer(db)
    _tenant(db, "Needle Bakery")
    _tenant(db, "Plain A", description="we sell NEEDLE cakes")
    _tenant(db, "Plain B", support_headline="needle fans")
    _tenant(db, "Plain C", support_subheadline="the needle shop")
    _tenant(db, "Plain D", description="nothing here")
    _tenant(db, "Needle Private", is_publicly_listed=False)
    ranked = {b.public_slug for b in _list(db, me, q="needle").businesses}
    public = VisitorService(db).list_public_businesses(query="needle", page_size=100)
    expected = {b.public_slug for b in public.businesses if not b.is_private}
    assert ranked == expected
    assert len(ranked) == 4


def test_category_filter(db):
    me = _customer(db)
    _tenant(db, "Cakes", category=TenantCategory.FOOD_BEVERAGE.value)
    _tenant(db, "Code", category=TenantCategory.SOFTWARE_SAAS.value)
    resp = _list(db, me, category=TenantCategory.FOOD_BEVERAGE)
    assert _names(resp) == ["Cakes"]
    assert resp.total == 1


def test_paging_concatenates_to_the_full_order_without_duplicates(db):
    me = _customer(db)
    for i in range(5):
        _tenant(db, f"Biz {i}")
    full = [b.tenant_id for b in _list(db, me, page_size=50).businesses]
    paged: list = []
    for page in (1, 2, 3):
        r = _list(db, me, page=page, page_size=2)
        assert r.total == 5
        assert r.total_pages == 3
        paged += [b.tenant_id for b in r.businesses]
    assert paged == full
    assert len(set(paged)) == 5


def test_page_past_the_end_is_empty_with_correct_total_pages(db):
    me = _customer(db)
    for i in range(3):
        _tenant(db, f"Biz {i}")
    r = _list(db, me, page=9, page_size=2)
    assert r.businesses == []
    assert r.total == 3
    assert r.total_pages == 2
    assert r.page == 9


def test_followed_tenant_outranks_an_otherwise_identical_one(db):
    me = _customer(db)
    a = _tenant(db, "Alpha")
    b = _tenant(db, "Beta")
    _follow(db, me, b)
    resp = _list(db, me)
    assert resp.businesses[0].tenant_id == b.id
    assert resp.businesses[0].is_followed is True
    assert "following" in resp.businesses[0].reasons
    assert resp.businesses[1].tenant_id == a.id
    assert resp.businesses[1].is_followed is False


def test_ratings_join_through_sessions_and_are_per_customer(db):
    a_cust = _customer(db)
    b_cust = _customer(db)
    x = _tenant(db, "Xray")
    _tenant(db, "Yankee")
    _rate(db, _session(db, a_cust, x), 5)
    a_resp = _list(db, a_cust)
    assert a_resp.businesses[0].tenant_id == x.id
    assert "good_experience" in a_resp.businesses[0].reasons
    b_resp = _list(db, b_cust)
    assert all("good_experience" not in b.reasons for b in b_resp.businesses)
    sig = load_customer_signals(db, b_cust.id, now=utcnow_aware())
    assert dict(sig.experience_mean) == {}


def test_chat_windows_30_vs_180_days(db):
    me = _customer(db)
    old = _tenant(db, "Old chat", category=TenantCategory.FOOD_BEVERAGE.value)
    recent = _tenant(db, "Recent chat")
    ancient = _tenant(db, "Ancient chat")
    now = utcnow_aware()
    _session(db, me, old, last_message_at=now - timedelta(days=40))
    _session(db, me, recent, last_message_at=now - timedelta(days=2))
    _session(db, me, ancient, last_message_at=now - timedelta(days=200))
    sig = load_customer_signals(db, me.id, now=now)
    assert sig.chatted_recent == frozenset({recent.id})
    assert sig.chatted_affinity == frozenset({old.id, recent.id})
    assert sig.affinity_category[old.id] == TenantCategory.FOOD_BEVERAGE.value


def test_popularity_counts_a_person_once_across_follow_and_chat(db):
    p1 = _customer(db)
    p2 = _customer(db)
    t = _tenant(db, "Busy")
    _follow(db, p1, t)
    _session(db, p1, t)
    assert load_popularity(db, utcnow_aware()) == {t.id: 1}
    _session(db, p2, t)
    assert load_popularity(db, utcnow_aware()) == {t.id: 2}


def test_anonymous_visitor_sessions_do_not_count_toward_popularity(db):
    t = _tenant(db, "Quiet")
    _session(db, None, t)
    _session(db, None, t)
    assert load_popularity(db, utcnow_aware()) == {}


def test_popularity_ignores_activity_older_than_the_window(db):
    p = _customer(db)
    t = _tenant(db, "Stale")
    _session(db, p, t, created_at=utcnow_aware() - timedelta(days=9))
    assert load_popularity(db, utcnow_aware()) == {}


def test_holdout_customer_gets_phase_a_order_and_default_variant(db):
    me = _customer(db, variant=w.VARIANT_HOLDOUT)
    _tenant(db, "Alpha")
    _tenant(db, "Beta")
    _tenant(db, "Zed", is_featured=True)
    now = utcnow_aware()
    resp = ExploreFeedService(db, now=lambda: now).ranked_businesses(
        me.id, q=None, category=None, page=1, page_size=50
    )
    assert resp.ranking_variant == w.VARIANT_HOLDOUT
    assert _names(resp) == ["Zed", "Alpha", "Beta"]
    assert all(set(b.reasons) <= KNOWN_REASONS and len(b.reasons) <= 3 for b in resp.businesses)
    assert "featured" in resp.businesses[0].reasons


def test_holdout_order_matches_default_order_function(db):
    me = _customer(db, variant=w.VARIANT_HOLDOUT)
    for n in ("Mango", "Apple", "Cherry"):
        _tenant(db, n)
    svc = ExploreFeedService(db)
    rows = svc._candidates(q=None, category=None)
    expected = [r.display_name for r in default_order(rows, utcnow_aware())]
    assert _names(_list(db, me)) == expected


def test_ranked_variant_is_v1_for_everyone_else(db):
    me = _customer(db, variant=w.VARIANT_RANKED)
    _tenant(db, "Alpha")
    assert _list(db, me).ranking_variant == "v1"


def test_new_customer_no_place_gets_a_nonempty_sensible_order(db):
    me = _customer(db)
    for i in range(4):
        _tenant(db, f"Biz {i}")
    _tenant(db, "Star", is_featured=True)
    resp = _list(db, me)
    assert resp.total == 5
    assert len(resp.businesses) == 5
    for b in resp.businesses:
        assert len(b.reasons) <= 3
        assert set(b.reasons) <= KNOWN_REASONS
        assert "in_your_area" not in b.reasons


def test_naive_row_datetimes_do_not_crash_scoring(db):
    me = _customer(db)
    t = _tenant(db, "Naive")
    naive_now = utcnow_aware().replace(tzinfo=None)
    _session(db, me, t, last_message_at=naive_now - timedelta(days=1))
    _follow(db, me, t)
    resp = ExploreFeedService(db, now=lambda: naive_now).ranked_businesses(
        me.id, q=None, category=None, page=1, page_size=10
    )
    assert _names(resp) == ["Naive"]


def test_personalised_flag_comes_from_the_customer_row(db):
    on = _customer(db)
    off = _customer(db, explore_personalisation_enabled=False)
    now = utcnow_aware()
    assert load_customer_signals(db, on.id, now=now).personalised is True
    assert load_customer_signals(db, off.id, now=now).personalised is False


def test_place_comes_from_the_customer_row_and_anywhere_means_none(db):
    placed = _customer(
        db,
        location_country_code="NG",
        location_region_slug="lagos",
        location_city_slug="ikeja",
        explore_location_choice="place",
    )
    anywhere = _customer(db, explore_location_choice="anywhere")
    now = utcnow_aware()
    sig = load_customer_signals(db, placed.id, now=now)
    assert sig.place is not None
    assert (sig.place.country_code, sig.place.region_slug, sig.place.city_slug) == (
        "NG",
        "lagos",
        "ikeja",
    )
    assert load_customer_signals(db, anywhere.id, now=now).place is None


def _cached_list(db, customer):
    # Default clock => the 60 s candidate cache is active (injected `now` bypasses it).
    return ExploreFeedService(db).ranked_businesses(
        customer.id, q=None, category=None, page=1, page_size=50
    )


def test_unlisted_tenant_is_dropped_within_the_candidate_cache_ttl(db):
    me = _customer(db)
    _tenant(db, "Stays")
    gone = _tenant(db, "Unlisted Later")
    assert "Unlisted Later" in _names(_cached_list(db, me))  # warms the cache
    gone.is_publicly_listed = False
    db.commit()
    assert "Unlisted Later" not in _names(_cached_list(db, me))


def test_suspended_tenant_is_dropped_within_the_candidate_cache_ttl(db):
    me = _customer(db)
    _tenant(db, "Stays")
    gone = _tenant(db, "Suspended Later")
    assert "Suspended Later" in _names(_cached_list(db, me))
    gone.status = TenantStatus.SUSPENDED
    db.commit()
    resp = _cached_list(db, me)
    assert "Suspended Later" not in _names(resp)
    assert "Stays" in _names(resp)
