"""Reactions feeding the Explore ranking (Task 14): downvote exclusion, quality, affinity."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import event

from app.db.models.explore import ChannelPostReaction
from app.services import explore_ranking_weights as w
from app.services.explore_feed_service import ExploreFeedService
from app.services.explore_ranking import quality_points
from app.services.explore_signals import (
    load_post_quality_inputs,
    reset_popularity_cache,
    load_customer_signals,
    load_popularity,
)
from app.utils.datetime import utcnow_aware
from tests.services.test_explore_feed_posts import (
    _customer,
    _follow,
    _ids,
    _post,
    _run,
    _tenant,
)
from tests.services.test_explore_feed_service import _session


def _react(db, customer, post, kind: str) -> ChannelPostReaction:
    r = ChannelPostReaction(
        post_id=post.id,
        tenant_id=post.tenant_id,
        customer_user_id=customer.id,
        reaction_type=kind,
    )
    db.add(r)
    db.commit()
    return r


def test_downvote_hides_only_that_post_for_that_customer(db):
    me, other = _customer(db), _customer(db)
    t = _tenant(db)
    bad, good = _post(db, t, age_hours=1), _post(db, t, age_hours=2)
    _react(db, me, bad, "downvote")
    assert _ids(_run(db, me)) == [good.id]
    assert set(_ids(_run(db, other))) == {bad.id, good.id}


def test_other_customers_downvote_never_hides_my_post(db):
    me, other = _customer(db), _customer(db)
    post = _post(db, _tenant(db))
    _react(db, other, post, "downvote")
    assert _ids(_run(db, me)) == [post.id]


def test_downvote_exclusion_survives_personalisation_off(db):
    me = _customer(db)
    me.explore_personalisation_enabled = False
    db.commit()
    t = _tenant(db)
    bad, good = _post(db, t, age_hours=1), _post(db, t, age_hours=2)
    _react(db, me, bad, "downvote")
    assert _ids(_run(db, me)) == [good.id]


def test_undo_restores_the_post(db):
    me = _customer(db)
    post = _post(db, _tenant(db))
    r = _react(db, me, post, "downvote")
    assert _ids(_run(db, me)) == []
    db.delete(r)
    db.commit()
    assert _ids(_run(db, me)) == [post.id]


def test_neutral_has_no_ranking_effect(db):
    me = _customer(db)
    t = _tenant(db)
    a, b = _post(db, t, age_hours=1), _post(db, _tenant(db, "Other"), age_hours=5)
    before = _ids(_run(db, me))
    _react(db, me, a, "neutral")
    assert _ids(_run(db, me)) == before == [a.id, b.id]
    assert load_customer_signals(db, me.id, now=utcnow_aware()).reacted_positive == frozenset()


def _business_reasons(db, me):
    resp = ExploreFeedService(db).ranked_businesses(
        me.id, q=None, category=None, page=1, page_size=50
    )
    return {b.display_name: b.reasons for b in resp.businesses}


def test_reaction_affinity_adds_category_match_only_when_personalised(db):
    me = _customer(db)
    liked = _tenant(db, "Liked Cafe", category="food_beverage")
    _tenant(db, "Other Cafe", category="food_beverage")
    _react(db, me, _post(db, liked), "love")

    assert "category_match" in _business_reasons(db, me)["Other Cafe"]

    me.explore_personalisation_enabled = False
    db.commit()
    assert "category_match" not in _business_reasons(db, me)["Other Cafe"]
    off = load_customer_signals(db, me.id, now=utcnow_aware())
    assert off.reacted_positive == frozenset()


def test_quality_moves_order_within_its_cap(db):
    me = _customer(db)
    plain = _post(db, _tenant(db, "Plain"), age_hours=1)
    loved = _post(db, _tenant(db, "Loved"), age_hours=2)  # slightly older
    for _ in range(5):  # 5 / floor 25 = saturation rate 0.20 -> the full 10 points
        _react(db, _customer(db), loved, "upvote")
    assert _ids(_run(db, me)) == [loved.id, plain.id]
    assert quality_points(500, 25) == w.POST_QUALITY_MAX


def test_quality_with_zero_followers_uses_the_floor():
    assert quality_points(3, 0) == quality_points(3, w.POST_QUALITY_AUDIENCE_FLOOR)
    assert quality_points(0, 0) == 0.0


def test_popularity_counts_a_person_once_across_follow_chat_and_reaction(db):
    me, other = _customer(db), _customer(db)
    t = _tenant(db)
    post = _post(db, t)
    _follow(db, me, t)
    _session(db, me, t)
    _react(db, me, post, "upvote")
    assert load_popularity(db, utcnow_aware()) == {t.id: 1}
    _react(db, other, post, "celebrate")
    assert load_popularity(db, utcnow_aware()) == {t.id: 2}
    _react(db, _customer(db), post, "downvote")
    assert load_popularity(db, utcnow_aware()) == {t.id: 2}


def test_holdout_also_excludes_downvoted_posts(db):
    me = _customer(db, variant=w.VARIANT_HOLDOUT)
    t = _tenant(db)
    bad, good = _post(db, t, age_hours=1), _post(db, t, age_hours=2)
    _react(db, me, bad, "downvote")
    resp = _run(db, me)
    assert resp.ranking_variant == w.VARIANT_HOLDOUT
    assert _ids(resp) == [good.id]


def test_old_reactions_outside_the_affinity_window_do_not_count(db):
    me = _customer(db)
    post = _post(db, _tenant(db, "Liked Cafe", category="food_beverage"))
    r = _react(db, me, post, "love")
    r.updated_at = utcnow_aware() - timedelta(days=w.AFFINITY_REACTION_WINDOW_DAYS + 1)
    db.commit()
    assert load_customer_signals(db, me.id, now=utcnow_aware()).reacted_positive == frozenset()


def test_post_quality_inputs_are_cached_for_the_ttl_and_reset_clears_them(db):
    post = _post(db, _tenant(db))
    post_id = post.id  # read before counting: an expired attribute would issue its own query
    _react(db, _customer(db), post, "upvote")
    since = utcnow_aware() - timedelta(days=30)
    queries: list[str] = []
    bind = db.get_bind()

    def _count(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    event.listen(bind, "before_cursor_execute", _count)
    try:
        first = load_post_quality_inputs(db, published_since=since, cache=True)
        used = len(queries)
        assert used > 0 and first[post_id][0] == 1
        assert load_post_quality_inputs(db, published_since=since, cache=True) == first
        assert len(queries) == used  # served from the cache: no query
        load_post_quality_inputs(db, published_since=since)  # cache=False always queries
        assert len(queries) > used
        used = len(queries)
        reset_popularity_cache()
        load_post_quality_inputs(db, published_since=since, cache=True)
        assert len(queries) > used
    finally:
        event.remove(bind, "before_cursor_execute", _count)
