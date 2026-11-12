from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from uuid import UUID

import pytest

from app.services import explore_ranking_weights as w
from app.services.explore_ranking import (
    BusinessScore,
    CustomerPlace,
    CustomerSignals,
    TenantRow,
    business_fit_points,
    category_affinity_points,
    default_order,
    jitter,
    location_points,
    order_businesses,
    popularity_points,
    post_is_eligible_age,
    post_score,
    quality_points,
    reasons_for,
    score_business,
    select_diverse_posts,
)

NOW = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)
CUSTOMER = UUID(int=1)


def uid(n: int) -> UUID:
    return UUID(int=1000 + n)


def tenant(
    n: int = 100,
    *,
    name: str = "T",
    category: str | None = "food",
    country: str | None = "NG",
    region: str | None = "lagos",
    city: str | None = "ikeja",
    reach: str | None = "local",
    featured: bool = False,
    created: datetime | None = None,
) -> TenantRow:
    return TenantRow(
        id=uid(n),
        display_name=name,
        category=category,
        country_code=country,
        region_slug=region,
        city_slug=city,
        service_reach=reach,
        is_featured=featured,
        created_at=created or datetime(2025, 1, 1, tzinfo=UTC),
    )


def signals(**kw) -> CustomerSignals:
    base = {
        "customer_id": CUSTOMER,
        "place": None,
        "personalised": True,
        "followed": frozenset(),
        "chatted_recent": frozenset(),
        "chatted_affinity": frozenset(),
        "experience_mean": {},
        "reacted_positive": frozenset(),
        "affinity_category": {},
    }
    base.update(kw)
    return CustomerSignals(**base)


# ---------- location (R14) ----------

NG_LAGOS_IKEJA = CustomerPlace("NG", "lagos", "ikeja")


@pytest.mark.parametrize(
    ("place", "t", "expected"),
    [
        (None, tenant(), 0.0),
        (NG_LAGOS_IKEJA, tenant(country=None), 0.0),
        (NG_LAGOS_IKEJA, tenant(city="ikeja"), w.LOCATION_CITY),
        (NG_LAGOS_IKEJA, tenant(city="lekki"), w.LOCATION_REGION),
        (NG_LAGOS_IKEJA, tenant(city=None), w.LOCATION_REGION),
        (CustomerPlace("NG", "lagos", None), tenant(city="ikeja"), w.LOCATION_REGION),
        (NG_LAGOS_IKEJA, tenant(region="kano", city="kano"), w.LOCATION_ELSEWHERE),
        (NG_LAGOS_IKEJA, tenant(country="GH", region="accra"), w.LOCATION_ELSEWHERE),
        (CustomerPlace("NG"), tenant(), 0.0),
        (NG_LAGOS_IKEJA, tenant(reach="nationwide", region="kano"), w.LOCATION_NATIONWIDE),
        (NG_LAGOS_IKEJA, tenant(reach="nationwide", country="GH"), 0.0),
        (NG_LAGOS_IKEJA, tenant(reach=None, region="kano"), w.LOCATION_NATIONWIDE),
        (NG_LAGOS_IKEJA, tenant(reach="local", region=None, city=None), w.LOCATION_NATIONWIDE),
        (NG_LAGOS_IKEJA, tenant(reach="worldwide", country="US"), w.LOCATION_WORLDWIDE),
        (None, tenant(reach="worldwide", country="US"), 0.0),
    ],
)
def test_location_points_matrix(place, t, expected):
    assert location_points(place, t) == expected


# ---------- relationship, experience ----------


def test_following_and_chatted_are_capped_at_40_together():
    t = tenant()
    s = signals(followed=frozenset({t.id}), chatted_recent=frozenset({t.id}))
    score = score_business(t, s, 0.0, NOW)
    assert score.terms["following"] == w.FOLLOWING
    assert score.terms["chatted_recently"] == w.CHATTED_RECENTLY
    assert score.total - score.terms["jitter"] == pytest.approx(w.RELATIONSHIP_CAP)
    assert business_fit_points(score) == pytest.approx(w.RELATIONSHIP_CAP)


@pytest.mark.parametrize(
    ("mean", "expected"),
    [(4.0, 10.0), (3.9, 0.0), (2.0, -15.0), (2.1, 0.0), (None, 0.0)],
)
def test_good_and_bad_experience_thresholds(mean, expected):
    t = tenant()
    exp = {} if mean is None else {t.id: mean}
    score = score_business(t, signals(experience_mean=exp), 0.0, NOW)
    assert score.terms["good_experience"] == expected


# ---------- category affinity (R13) ----------


def test_category_affinity_share():
    t = tenant(1, category="food")
    others = [uid(i) for i in range(10, 14)]
    cats = {others[0]: "food", others[1]: "food", others[2]: "fashion", others[3]: None}
    s = signals(followed=frozenset(others), affinity_category=cats)
    assert category_affinity_points(s, t) == 10.0


def test_a_followed_tenant_does_not_boost_itself_through_affinity():
    t = tenant(1, category="food")
    s = signals(followed=frozenset({t.id}), affinity_category={t.id: "food"})
    assert category_affinity_points(s, t) == 0.0


def test_empty_affinity_set_scores_zero_not_error():
    assert category_affinity_points(signals(), tenant()) == 0.0


def test_candidate_without_category_scores_zero_affinity():
    o = uid(10)
    s = signals(followed=frozenset({o}), affinity_category={o: "food"})
    assert category_affinity_points(s, tenant(category=None)) == 0.0


def test_affinity_ignores_reacted_positive_when_not_personalised():
    t = tenant(1, category="food")
    o = uid(10)
    base = {"affinity_category": {o: "food"}}
    off_with = signals(personalised=False, reacted_positive=frozenset({o}), **base)
    off_without = signals(personalised=False, **base)
    on_with = signals(personalised=True, reacted_positive=frozenset({o}), **base)
    on_without = signals(personalised=True, **base)
    assert category_affinity_points(off_with, t) == category_affinity_points(off_without, t)
    assert (
        score_business(t, off_with, 0.0, NOW).total
        == score_business(t, off_without, 0.0, NOW).total
    )
    assert category_affinity_points(on_with, t) != category_affinity_points(on_without, t)


# ---------- popularity, fresh, featured ----------


def test_popularity_points_endpoints():
    assert popularity_points(0) == 0.0
    assert popularity_points(50) == pytest.approx(10.0)
    assert popularity_points(5000) == pytest.approx(10.0)
    values = [popularity_points(n) for n in range(0, 60)]
    assert values == sorted(values)


def test_fresh_featured_points():
    fresh = tenant(created=NOW - timedelta(days=5), featured=True)
    old = tenant(created=NOW - timedelta(days=45))
    s = signals()
    assert score_business(fresh, s, 0.0, NOW).terms["fresh_tenant"] == w.FRESH_TENANT
    assert score_business(fresh, s, 0.0, NOW).terms["featured"] == w.FEATURED
    assert score_business(old, s, 0.0, NOW).terms["fresh_tenant"] == 0.0
    assert score_business(old, s, 0.0, NOW).terms["featured"] == 0.0


def test_total_is_sum_of_terms_with_cap():
    t = tenant(1, featured=True, created=NOW - timedelta(days=1))
    o = uid(10)
    s = signals(
        place=NG_LAGOS_IKEJA,
        followed=frozenset({t.id, o}),
        chatted_recent=frozenset({t.id}),
        experience_mean={t.id: 4.5},
        affinity_category={o: "food"},
    )
    score = score_business(t, s, 7.0, NOW)
    assert set(score.terms) == {
        "following", "chatted_recently", "good_experience", "category_affinity",
        "location", "popularity", "fresh_tenant", "featured", "jitter",
    }  # fmt: skip
    expected = min(
        w.RELATIONSHIP_CAP, score.terms["following"] + score.terms["chatted_recently"]
    ) + sum(v for k, v in score.terms.items() if k not in ("following", "chatted_recently"))
    assert score.total == pytest.approx(expected)
    assert w.JITTER_AMPLITUDE >= abs(score.terms["jitter"])


# ---------- reasons ----------


def _score(**terms: float) -> BusinessScore:
    full = dict.fromkeys(
        (
            "following", "chatted_recently", "good_experience", "category_affinity",
            "location", "popularity", "fresh_tenant", "featured", "jitter",
        ),
        0.0,
    )  # fmt: skip
    full.update(terms)
    return BusinessScore(uid(1), full, sum(full.values()), ())


def test_reasons_thresholds_and_order():
    assert reasons_for(_score(), is_followed=False) == ()
    assert reasons_for(_score(), is_followed=True) == ("following",)
    # thresholds
    assert "in_your_area" not in reasons_for(_score(location=13.9), is_followed=False)
    assert "in_your_area" in reasons_for(_score(location=14), is_followed=False)
    assert "in_your_area" not in reasons_for(
        _score(location=w.LOCATION_NATIONWIDE), is_followed=False
    )
    assert "in_your_area" not in reasons_for(_score(location=-8), is_followed=False)
    assert "popular_now" not in reasons_for(_score(popularity=4.9), is_followed=False)
    assert "popular_now" in reasons_for(_score(popularity=5), is_followed=False)
    assert "category_match" not in reasons_for(_score(category_affinity=9.9), is_followed=False)
    assert "category_match" in reasons_for(_score(category_affinity=10), is_followed=False)
    assert reasons_for(_score(chatted_recently=15), is_followed=False) == ("chatted_recently",)
    assert reasons_for(_score(good_experience=10), is_followed=False) == ("good_experience",)
    assert reasons_for(_score(fresh_tenant=5), is_followed=False) == ("new",)
    assert reasons_for(_score(featured=6), is_followed=False) == ("featured",)
    # at most 3, by contribution
    many = _score(
        chatted_recently=15, good_experience=10, location=20, popularity=8,
        fresh_tenant=5, featured=6, category_affinity=12,
    )  # fmt: skip
    assert reasons_for(many, is_followed=True) == ("following", "in_your_area", "chatted_recently")
    # equal contributions fall back to REASON_ORDER
    tie = _score(good_experience=10, category_affinity=10, featured=10, popularity=10)
    assert reasons_for(tie, is_followed=False) == ("good_experience", "popular_now", "featured")


# ---------- ordering ----------


def test_default_order_is_phase_a():
    featured_old = tenant(1, name="Zed", featured=True)
    fresh_b = tenant(2, name="Bee", created=NOW - timedelta(days=3))
    fresh_a = tenant(3, name="Ant", created=NOW - timedelta(days=10))
    plain_a = tenant(4, name="Aaa")
    plain_c = tenant(5, name="Ccc")
    ordered = default_order([plain_c, fresh_b, plain_a, featured_old, fresh_a], NOW)
    assert [t.display_name for t in ordered] == ["Zed", "Ant", "Bee", "Aaa", "Ccc"]


def test_order_breaks_ties_by_name_then_id():
    t_b = tenant(1, name="bravo")
    t_a = tenant(2, name="Alpha")
    t_a2 = tenant(3, name="alpha")
    tenants = {t.id: t for t in (t_b, t_a, t_a2)}
    scores = [BusinessScore(t.id, {}, 5.0, ()) for t in (t_b, t_a2, t_a)]
    ordered = order_businesses(scores, tenants)
    assert [s.tenant_id for s in ordered] == [t_a.id, t_a2.id, t_b.id]


# ---------- posts ----------


def test_recency_half_life():
    kw = {"fit": 0.0, "is_pinned": False, "quality": 0.0, "now": NOW}
    assert post_score(published_at=NOW - timedelta(days=3), **kw) == 20.0
    assert post_score(published_at=NOW, **kw) == 40.0
    assert post_score(published_at=NOW + timedelta(hours=1), **kw) == 40.0  # clamped


def test_post_older_than_30_days_is_ineligible():
    assert post_is_eligible_age(NOW - timedelta(days=30), NOW)
    assert not post_is_eligible_age(NOW - timedelta(days=30, seconds=1), NOW)


def test_pin_boost_only_under_7_days():
    young = NOW - timedelta(days=6)
    old = NOW - timedelta(days=8)
    kw = {"fit": 0.0, "quality": 0.0, "now": NOW}
    assert post_score(published_at=young, is_pinned=True, **kw) - post_score(
        published_at=young, is_pinned=False, **kw
    ) == pytest.approx(w.POST_PIN_BOOST)
    assert post_score(published_at=old, is_pinned=True, **kw) == post_score(
        published_at=old, is_pinned=False, **kw
    )


def test_post_score_includes_fit_factor_and_quality():
    s = post_score(fit=50.0, published_at=NOW, is_pinned=False, quality=4.0, now=NOW)
    assert s == pytest.approx(0.6 * 50 + 40 + 4)


def test_quality_points():
    assert quality_points(0, 100) == 0.0
    assert quality_points(0, 0) == 0.0
    assert quality_points(5, 25) == pytest.approx(10.0)
    assert quality_points(1, 0) == pytest.approx(2.0)
    assert quality_points(1, 10) == pytest.approx(2.0)  # floor of 25 applies
    assert quality_points(50, 25) == 10.0
    assert quality_points(6, 25) == 10.0


def test_select_diverse_posts_caps_two_per_tenant_and_never_three_in_a_row():
    a, b, c = uid(1), uid(2), uid(3)
    ranked = [(a, 1), (a, 2), (a, 3), (b, 4), (a, 5), (c, 6), (b, 7), (b, 8)]
    out = select_diverse_posts(ranked, 12, tenant_of=lambda p: p[0])
    assert [p[1] for p in out] == [1, 2, 4, 6, 7]
    counts: dict[UUID, int] = {}
    for tid, _ in out:
        counts[tid] = counts.get(tid, 0) + 1
    assert max(counts.values()) <= 2
    limited = select_diverse_posts(ranked, 3, tenant_of=lambda p: p[0])
    assert [p[1] for p in limited] == [1, 2, 4]


def test_select_diverse_posts_returns_fewer_when_one_tenant_only():
    a = uid(1)
    ranked = [(a, i) for i in range(6)]
    assert len(select_diverse_posts(ranked, 6, tenant_of=lambda p: p[0])) == 2


# ---------- naive datetimes ----------


def test_naive_row_datetimes_do_not_crash_scoring():
    aware_created = datetime(2026, 11, 1, 8, 0, tzinfo=UTC)
    naive_created = aware_created.replace(tzinfo=None)
    s = signals()
    a = score_business(tenant(created=aware_created), s, 0.0, NOW)
    n = score_business(tenant(created=naive_created), s, 0.0, NOW)
    assert a.total == n.total
    naive_now = NOW.replace(tzinfo=None)
    assert score_business(tenant(created=aware_created), s, 0.0, naive_now).total == a.total
    pub = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    kw = {"fit": 10.0, "is_pinned": True, "quality": 1.0, "now": NOW}
    assert post_score(published_at=pub, **kw) == post_score(
        published_at=pub.replace(tzinfo=None), **kw
    )
    assert post_is_eligible_age(pub.replace(tzinfo=None), NOW)
    assert default_order([tenant(created=naive_created)], NOW)


def test_jitter_day_is_the_utc_day_for_non_utc_now():
    lagos = timezone(timedelta(hours=1))
    # 2026-11-13 00:30 in UTC+1 is still 2026-11-12 in UTC.
    late = datetime(2026, 11, 13, 0, 30, tzinfo=lagos)
    same_instant_utc = late.astimezone(UTC)
    t = tenant(1)
    a = score_business(t, signals(), 0.0, late)
    b = score_business(t, signals(), 0.0, same_instant_utc)
    assert a.terms["jitter"] == b.terms["jitter"]
    assert a.terms["jitter"] == jitter(CUSTOMER, t.id, date(2026, 11, 12))
