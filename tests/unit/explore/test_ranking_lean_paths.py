"""The lean ranking paths must equal the full score_business exactly (ordering depends on it)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.services.explore_ranking import (
    CustomerPlace,
    CustomerSignals,
    TenantRow,
    business_fit_points,
    fit_points,
    jitter_prefix_day,
    score_business,
    score_total,
)

NOW = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)
CATS = ["food_beverage", "real_estate", None]


def _tenants():
    return [
        TenantRow(
            id=uuid4(),
            display_name=f"T{i}",
            category=CATS[i % 3],
            country_code="NG" if i % 4 else None,
            region_slug=f"r{i % 3}",
            city_slug=f"c{i % 2}",
            service_reach=["local", "nationwide", "worldwide", None][i % 4],
            is_featured=i % 5 == 0,
            created_at=NOW - timedelta(days=i * 7),
        )
        for i in range(24)
    ]


def test_lean_total_and_fit_match_score_business():
    tenants = _tenants()
    followed = frozenset(t.id for t in tenants[:8])
    chatted = frozenset(t.id for t in tenants[4:12])
    signals = CustomerSignals(
        customer_id=uuid4(),
        place=CustomerPlace("NG", "r1", "c0"),
        personalised=True,
        followed=followed,
        chatted_recent=frozenset(list(chatted)[:4]),
        chatted_affinity=chatted,
        experience_mean={tenants[2].id: 4.5, tenants[5].id: 1.5},
        reacted_positive=frozenset(),
        affinity_category={t.id: t.category for t in tenants[:12]},
    )
    cutoff = NOW - timedelta(days=30)
    for t in tenants:
        full = score_business(t, signals, 3.3, NOW)
        lean = score_total(
            t, signals, 3.3, NOW, fresh_cutoff=cutoff, day_iso=jitter_prefix_day(NOW)
        )
        assert lean == full.total
        assert fit_points(t, signals) == business_fit_points(full)


def test_lean_paths_match_with_reaction_affinity_and_personalisation_off():
    tenants = _tenants()
    for personalised in (True, False):
        signals = CustomerSignals(
            customer_id=uuid4(),
            place=CustomerPlace("NG", "r1", "c0"),
            personalised=personalised,
            followed=frozenset(t.id for t in tenants[:3]),
            chatted_recent=frozenset(),
            chatted_affinity=frozenset(t.id for t in tenants[3:5]),
            experience_mean={},
            reacted_positive=frozenset(t.id for t in tenants[5:10]),
            affinity_category={t.id: t.category for t in tenants[:12]},
        )
        cutoff = NOW - timedelta(days=30)
        for t in tenants:
            full = score_business(t, signals, 0.0, NOW)
            lean = score_total(
                t, signals, 0.0, NOW, fresh_cutoff=cutoff, day_iso=jitter_prefix_day(NOW)
            )
            assert lean == full.total
            assert fit_points(t, signals) == business_fit_points(full)


def test_quality_points_is_bounded_and_zero_without_positives():
    from app.services import explore_ranking_weights as w
    from app.services.explore_ranking import quality_points

    assert quality_points(0, 1000) == 0.0
    assert 0 < quality_points(1, 1000) < w.POST_QUALITY_MAX
    assert quality_points(10**6, 1) == w.POST_QUALITY_MAX
