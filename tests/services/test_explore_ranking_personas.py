"""Persona golden tests for the pure Explore ranking (no database).

Each persona asserts behaviours with a margin larger than the jitter spread
(checked on `total - jitter`) and compares the full order to a golden file.
Set UPDATE_GOLDEN=1 to rewrite the goldens, then read them against intent.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from app.services import explore_ranking_weights as w
from app.services.explore_ranking import (
    BusinessScore,
    CustomerPlace,
    CustomerSignals,
    TenantRow,
    order_businesses,
    popularity_points,
    score_business,
)

GOLDEN_DIR = Path(__file__).parent / "golden" / "explore_ranking"
NOW = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)
OLD = datetime(2025, 1, 1, tzinfo=UTC)
CUSTOMER = UUID("00000000-0000-0000-0000-00000000c001")


def _t(n, name, category, country, region, city, reach, *, featured=False, created=OLD):
    return TenantRow(
        id=UUID(int=n),
        display_name=name,
        category=category,
        country_code=country,
        region_slug=region,
        city_slug=city,
        service_reach=reach,
        is_featured=featured,
        created_at=created,
    )


CATALOGUE: list[TenantRow] = [
    _t(1, "Lagos Bakery", "food", "NG", "lagos", "ikeja", "local"),
    _t(2, "Lagos Tailor", "fashion", "NG", "lagos", "lekki", "local"),
    _t(3, "Kano Grill", "food", "NG", "kano", "kano-city", "local"),
    _t(4, "Kano Fabrics", "fashion", "NG", "kano", "kano-city", "nationwide"),
    _t(5, "Ibadan Suya", "food", "NG", "oyo", "ibadan", "local"),
    _t(6, "Ibadan Gadgets", "electronics", "NG", "oyo", "ibadan", "local"),
    _t(7, "Lagos Shoes Online", "fashion", "NG", "lagos", "lekki", "nationwide"),
    _t(8, "Accra Cafe", "food", "GH", "greater-accra", "accra", "local"),
    _t(9, "Global Design", "services", "US", None, None, "worldwide"),
    _t(10, "Featured Salon", "beauty", "NG", "lagos", "ikeja", "nationwide", featured=True),
    _t(
        11,
        "Fresh Studio",
        "beauty",
        "NG",
        "lagos",
        "ikeja",
        "nationwide",
        created=NOW - timedelta(days=5),
    ),  # fmt: skip
    _t(12, "Popular Mart", "retail", "NG", "lagos", "ikeja", "nationwide"),
    _t(13, "Lagos Shoes Local", "fashion", "NG", "lagos", "lekki", "local"),
    _t(14, "Ibadan Buka", "food", "NG", "oyo", "ibadan", "local"),
]
BY_ID = {t.id: t for t in CATALOGUE}
BY_NAME = {t.display_name: t for t in CATALOGUE}
CATEGORY = {t.id: t.category for t in CATALOGUE}


def _signals(place=None, *, personalised=True, followed=(), reacted=(), chatted=()):
    return CustomerSignals(
        customer_id=CUSTOMER,
        place=place,
        personalised=personalised,
        followed=frozenset(BY_NAME[n].id for n in followed),
        chatted_recent=frozenset(BY_NAME[n].id for n in chatted),
        chatted_affinity=frozenset(BY_NAME[n].id for n in chatted),
        experience_mean={},
        reacted_positive=frozenset(BY_NAME[n].id for n in reacted),
        affinity_category=CATEGORY,
    )


def _rank(signals, people=None):
    people = people or {}
    scores = [
        score_business(t, signals, popularity_points(people.get(t.display_name, 0)), NOW)
        for t in CATALOGUE
    ]
    ordered = order_businesses(scores, BY_ID)
    return {BY_ID[s.tenant_id].display_name: s for s in ordered}, ordered


def _base(score: BusinessScore) -> float:
    """Total without jitter: persona margins are checked on this."""
    return score.total - score.terms["jitter"]


def _check_golden(persona: str, ordered: list[BusinessScore]) -> None:
    actual = {
        "persona": persona,
        "now": NOW.isoformat(),
        "order": [
            {
                "key": BY_ID[s.tenant_id].display_name,
                "total": round(s.total, 1),
                "reasons": list(s.reasons),
            }
            for s in ordered
        ],
    }
    path = GOLDEN_DIR / f"{persona}.json"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(actual, indent=2) + "\n")
        return
    expected = json.loads(path.read_text())
    assert actual == expected, (
        f"golden mismatch for {persona}:\n"
        f"expected: {json.dumps(expected, indent=1)}\nactual: {json.dumps(actual, indent=1)}"
    )


def test_new_customer_in_lagos():
    by, ordered = _rank(_signals(CustomerPlace("NG", "lagos", "ikeja")))
    assert _base(by["Lagos Bakery"]) - _base(by["Kano Grill"]) >= 20
    assert _base(by["Kano Fabrics"]) > _base(by["Kano Grill"])
    assert "in_your_area" in by["Lagos Bakery"].reasons
    _check_golden("new_customer_in_lagos", ordered)


def test_follows_two_food_in_ibadan():
    s = _signals(CustomerPlace("NG", "oyo", "ibadan"), followed=("Ibadan Suya", "Ibadan Buka"))
    by, ordered = _rank(s)
    assert _base(by["Ibadan Suya"]) - _base(by["Kano Grill"]) >= 30
    assert "category_match" in by["Kano Grill"].reasons
    assert "following" in by["Ibadan Suya"].reasons
    _check_golden("follows_two_food_in_ibadan", ordered)


def test_anywhere():
    by, ordered = _rank(_signals(None))
    assert all(s.terms["location"] == 0 for s in by.values())
    assert all("in_your_area" not in s.reasons for s in by.values())
    _check_golden("anywhere", ordered)


def test_brand_new_no_place():
    by, ordered = _rank(_signals(None), people={"Popular Mart": 50})
    assert ordered
    assert by["Popular Mart"].terms["popularity"] == pytest.approx(w.POPULARITY_MAX)
    # fresh (5) vs featured (6) differ by less than the jitter spread: only
    # popular-first and featured-over-plain are asserted.
    assert _base(by["Popular Mart"]) > _base(by["Featured Salon"])
    assert _base(by["Featured Salon"]) > _base(by["Lagos Tailor"])
    assert all("following" not in s.reasons for s in by.values())
    _check_golden("brand_new_no_place", ordered)


def test_kano_customer_nationwide_not_buried():
    by, ordered = _rank(_signals(CustomerPlace("NG", "kano", "kano-city")))
    nationwide, local = by["Lagos Shoes Online"], by["Lagos Shoes Local"]
    assert nationwide.terms["location"] == w.LOCATION_NATIONWIDE
    assert local.terms["location"] == w.LOCATION_ELSEWHERE
    assert _base(nationwide) - _base(local) > 2 * w.JITTER_AMPLITUDE
    # A Kano-local tenant legitimately outranks both: being in the customer's
    # own city (+20) beats a nationwide seller from elsewhere (+8).
    assert _base(by["Kano Grill"]) > _base(nationwide) > _base(local)
    _check_golden("kano_customer_nationwide_not_buried", ordered)


def test_personalisation_off_ignores_reaction_affinity():
    place = CustomerPlace("NG", "lagos", "ikeja")
    reacted = ("Ibadan Suya", "Ibadan Buka")
    _, with_reactions = _rank(_signals(place, personalised=False, reacted=reacted))
    _, without = _rank(_signals(place, personalised=False))
    assert [(s.tenant_id, s.total) for s in with_reactions] == [
        (s.tenant_id, s.total) for s in without
    ]
    # Sanity: the same reactions do change the order when personalised.
    _, on = _rank(_signals(place, personalised=True, reacted=reacted))
    assert [s.total for s in on] != [s.total for s in without]
    _check_golden("personalisation_off_ignores_reaction_affinity", with_reactions)
