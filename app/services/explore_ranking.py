"""Pure Explore ranking: no database, no clock reads (`now` is a parameter)."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, Mapping, Sequence
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from datetime import UTC, date, datetime, timedelta
from typing import TypeVar
from uuid import UUID

from app.services import explore_ranking_weights as w


def as_aware(dt: datetime) -> datetime:
    """Row datetimes can be naive (UTC by convention); make them comparable."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


T = TypeVar("T")


@dataclass(frozen=True)
class TenantRow:
    id: UUID
    display_name: str
    category: str | None
    country_code: str | None
    region_slug: str | None
    city_slug: str | None
    service_reach: str | None
    is_featured: bool
    created_at: datetime


@dataclass(frozen=True)
class CustomerPlace:
    country_code: str
    region_slug: str | None = None
    city_slug: str | None = None


@dataclass(frozen=True)
class CustomerSignals:
    customer_id: UUID
    place: CustomerPlace | None
    personalised: bool
    followed: frozenset[UUID]
    chatted_recent: frozenset[UUID]
    chatted_affinity: frozenset[UUID]
    experience_mean: Mapping[UUID, float]
    reacted_positive: frozenset[UUID]  # empty until Task 14
    affinity_category: Mapping[UUID, str | None]  # category of every affinity tenant

    @cached_property
    def affinity_stats(self) -> tuple[frozenset[UUID], Counter[str | None], int]:
        """The affinity set, its per-category counts and its size: constant per customer."""
        affinity = set(self.followed) | set(self.chatted_affinity)
        if self.personalised:
            affinity |= set(self.reacted_positive)
        counts = Counter(self.affinity_category.get(t) for t in affinity)
        return frozenset(affinity), counts, len(affinity)


@dataclass(frozen=True)
class BusinessScore:
    tenant_id: UUID
    terms: Mapping[str, float]
    total: float
    reasons: tuple[str, ...]


def _digest_int(text: str) -> int:
    return int.from_bytes(hashlib.blake2b(text.encode(), digest_size=8).digest(), "big")


def ranking_variant_for(customer_id: UUID) -> str:
    if _digest_int(f"explore-holdout:{customer_id}") % 100 < w.HOLDOUT_PERCENT:
        return w.VARIANT_HOLDOUT
    return w.VARIANT_RANKED


def jitter(customer_id: UUID, tenant_id: UUID, day: date) -> float:
    h = _digest_int(f"{customer_id}:{tenant_id}:{day.isoformat()}")
    unit = (h >> 11) / float(1 << 53)  # [0, 1) with no float rounding to 1.0
    return (unit * 2 - 1) * w.JITTER_AMPLITUDE


def location_points(place: CustomerPlace | None, tenant: TenantRow) -> float:
    if place is None or tenant.country_code is None:
        return 0.0
    reach = tenant.service_reach
    # Unknown reach (None) is treated like a local tenant with no region: nationwide.
    if reach is None or (reach == "local" and not tenant.region_slug):
        reach = "nationwide"
    same_country = place.country_code == tenant.country_code
    if reach == "worldwide":
        return float(w.LOCATION_WORLDWIDE)
    if reach == "nationwide":
        return float(w.LOCATION_NATIONWIDE) if same_country else 0.0
    # local
    if not same_country:
        return float(w.LOCATION_ELSEWHERE)
    if place.region_slug is None:
        return 0.0
    if place.region_slug != tenant.region_slug:
        return float(w.LOCATION_ELSEWHERE)
    if (
        place.city_slug is not None
        and tenant.city_slug is not None
        and place.city_slug == tenant.city_slug
    ):
        return float(w.LOCATION_CITY)
    return float(w.LOCATION_REGION)


def category_affinity_points(signals: CustomerSignals, tenant: TenantRow) -> float:
    if tenant.category is None:
        return 0.0
    affinity, counts, size = signals.affinity_stats
    matches = counts.get(tenant.category, 0)
    if tenant.id in affinity:  # a tenant never counts toward its own affinity
        size -= 1
        if signals.affinity_category.get(tenant.id) == tenant.category:
            matches -= 1
    if size <= 0:
        return 0.0
    return w.CATEGORY_AFFINITY_MAX * matches / size


def popularity_points(distinct_people: int) -> float:
    if distinct_people <= 0:
        return 0.0
    ratio = math.log1p(distinct_people) / math.log1p(w.POPULARITY_SATURATION)
    return w.POPULARITY_MAX * min(1.0, ratio)


def _experience_points(mean: float | None) -> float:
    if mean is None:
        return 0.0
    if mean >= w.GOOD_MIN_MEAN:
        return float(w.GOOD_EXPERIENCE)
    if mean <= w.BAD_MAX_MEAN:
        return float(w.BAD_EXPERIENCE)
    return 0.0


def score_business(
    tenant: TenantRow, signals: CustomerSignals, popularity: float, now: datetime
) -> BusinessScore:
    now = as_aware(now)
    is_fresh = now - as_aware(tenant.created_at) <= timedelta(days=w.FRESH_TENANT_DAYS)
    terms: dict[str, float] = {
        "following": float(w.FOLLOWING) if tenant.id in signals.followed else 0.0,
        "chatted_recently": (
            float(w.CHATTED_RECENTLY) if tenant.id in signals.chatted_recent else 0.0
        ),
        "good_experience": _experience_points(signals.experience_mean.get(tenant.id)),
        "category_affinity": category_affinity_points(signals, tenant),
        "location": location_points(signals.place, tenant),
        "popularity": popularity,
        "fresh_tenant": float(w.FRESH_TENANT) if is_fresh else 0.0,
        "featured": float(w.FEATURED) if tenant.is_featured else 0.0,
        "jitter": jitter(signals.customer_id, tenant.id, now.astimezone(UTC).date()),
    }
    relationship = min(float(w.RELATIONSHIP_CAP), terms["following"] + terms["chatted_recently"])
    total = relationship + sum(
        v for k, v in terms.items() if k not in ("following", "chatted_recently")
    )
    score = BusinessScore(tenant.id, terms, total, ())
    return BusinessScore(
        tenant.id,
        terms,
        total,
        reasons_for(score, is_followed=tenant.id in signals.followed),
    )


def jitter_prefix_day(now: datetime) -> str:
    return as_aware(now).astimezone(UTC).date().isoformat()


def score_total(
    tenant: TenantRow,
    signals: CustomerSignals,
    popularity: float,
    now: datetime,
    *,
    fresh_cutoff: datetime,
    day_iso: str,
) -> float:
    """Just the numeric total of score_business (same float order), for ranking all candidates.

    `now` must already be aware; fresh_cutoff = now - FRESH_TENANT_DAYS; day_iso from
    jitter_prefix_day(now). Full terms and reasons are built only for the page.
    """
    tid = tenant.id
    rel = min(
        float(w.RELATIONSHIP_CAP),
        (float(w.FOLLOWING) if tid in signals.followed else 0.0)
        + (float(w.CHATTED_RECENTLY) if tid in signals.chatted_recent else 0.0),
    )
    unit = (_digest_int(f"{signals.customer_id}:{tid}:{day_iso}") >> 11) / float(1 << 53)
    return rel + sum(
        (
            _experience_points(signals.experience_mean.get(tid)),
            category_affinity_points(signals, tenant),
            location_points(signals.place, tenant),
            popularity,
            float(w.FRESH_TENANT) if as_aware(tenant.created_at) >= fresh_cutoff else 0.0,
            float(w.FEATURED) if tenant.is_featured else 0.0,
            (unit * 2 - 1) * w.JITTER_AMPLITUDE,
        )
    )


def fit_points(tenant: TenantRow, signals: CustomerSignals) -> float:
    """Same value as business_fit_points(score_business(...)) without building the score."""
    tid = tenant.id
    return (
        min(
            float(w.RELATIONSHIP_CAP),
            (float(w.FOLLOWING) if tid in signals.followed else 0.0)
            + (float(w.CHATTED_RECENTLY) if tid in signals.chatted_recent else 0.0),
        )
        + _experience_points(signals.experience_mean.get(tid))
        + category_affinity_points(signals, tenant)
        + location_points(signals.place, tenant)
    )


def business_fit_points(score: BusinessScore) -> float:
    t = score.terms
    return (
        min(float(w.RELATIONSHIP_CAP), t["following"] + t["chatted_recently"])
        + t["good_experience"]
        + t["category_affinity"]
        + t["location"]
    )


def order_businesses(
    scores: Sequence[BusinessScore], tenants: Mapping[UUID, TenantRow]
) -> list[BusinessScore]:
    return sorted(
        scores,
        key=lambda s: (
            -s.total,
            tenants[s.tenant_id].display_name.casefold(),
            str(s.tenant_id),
        ),
    )


def default_order(tenants: Sequence[TenantRow], now: datetime) -> list[TenantRow]:
    now = as_aware(now)
    cutoff = now - timedelta(days=w.FRESH_TENANT_DAYS)
    return sorted(
        tenants,
        key=lambda t: (
            not t.is_featured,
            not (as_aware(t.created_at) >= cutoff),
            t.display_name.casefold(),
            str(t.id),
        ),
    )


def reasons_for(score: BusinessScore, *, is_followed: bool) -> tuple[str, ...]:
    t = score.terms
    contributions: dict[str, float] = {}
    if is_followed:
        # Only reached when is_followed: use the weight if the score term is absent or zero.
        contributions["following"] = t.get("following") or float(w.FOLLOWING)
    if t.get("chatted_recently", 0) > 0:
        contributions["chatted_recently"] = t["chatted_recently"]
    if t.get("good_experience", 0) > 0:
        contributions["good_experience"] = t["good_experience"]
    if t.get("location", 0) >= w.REASON_AREA_MIN_POINTS:
        contributions["in_your_area"] = t["location"]
    if t.get("popularity", 0) >= w.REASON_POPULAR_MIN_POINTS:
        contributions["popular_now"] = t["popularity"]
    if t.get("fresh_tenant", 0) > 0:
        contributions["new"] = t["fresh_tenant"]
    if t.get("featured", 0) > 0:
        contributions["featured"] = t["featured"]
    if t.get("category_affinity", 0) >= w.REASON_CATEGORY_MIN_POINTS:
        contributions["category_match"] = t["category_affinity"]
    ordered = sorted(contributions, key=lambda r: (-contributions[r], w.REASON_ORDER.index(r)))
    return tuple(ordered[: w.MAX_REASONS])


def _age_days(published_at: datetime, now: datetime) -> float:
    return max(0.0, (as_aware(now) - as_aware(published_at)).total_seconds() / 86400)


def post_is_eligible_age(published_at: datetime, now: datetime) -> bool:
    return _age_days(published_at, now) <= w.POST_MAX_AGE_DAYS


def quality_points(positive_reactions: int, follower_count: int) -> float:
    if positive_reactions <= 0:
        return 0.0
    rate = positive_reactions / max(follower_count, w.POST_QUALITY_AUDIENCE_FLOOR)
    return w.POST_QUALITY_MAX * min(1.0, rate / w.POST_QUALITY_SATURATION_RATE)


def post_score(
    *,
    fit: float,
    published_at: datetime,
    is_pinned: bool,
    quality: float,
    now: datetime,
) -> float:
    age = _age_days(published_at, now)
    recency = w.POST_RECENCY_MAX * 0.5 ** (age / w.POST_RECENCY_HALF_LIFE_DAYS)
    pin = float(w.POST_PIN_BOOST) if is_pinned and age < w.POST_PIN_DAYS else 0.0
    return w.POST_FIT_FACTOR * fit + recency + quality + pin


def select_diverse_posts(
    ranked: Sequence[T],
    limit: int,
    *,
    tenant_of: Callable[[T], UUID],
    max_per_tenant: int = w.MAX_POSTS_PER_TENANT,
) -> list[T]:
    taken: dict[UUID, int] = {}
    out: list[T] = []
    for item in ranked:
        if len(out) >= limit:
            break
        tid = tenant_of(item)
        if taken.get(tid, 0) >= max_per_tenant:
            continue
        taken[tid] = taken.get(tid, 0) + 1
        out.append(item)
    return out
