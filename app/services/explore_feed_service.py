"""Ranked Explore feed: the logged-in "More businesses" list."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime, timedelta
from math import ceil
from uuid import UUID

from loguru import logger
from sqlalchemy import String, cast, exists, func, or_, select
from sqlalchemy.orm import Session

from app.db.models.customer_engagement import CustomerBusinessFollow, TenantChannelPost
from app.db.models.explore import ChannelPostReaction
from app.db.models.tenant import Tenant, TenantStatus
from app.schemas.explore import TenantCategory
from app.schemas.explore_feed import (
    ExploreSort,
    RankedBusinessesResponse,
    RankedBusinessItem,
    RankedChannelPostsResponse,
    RankedPostItem,
)
from app.services import explore_ranking_weights as w
from app.services.channel_post_visibility import visible_posts_select
from app.services.channel_reaction_service import ChannelReactionService
from app.services.explore_ranking import (
    BusinessScore,
    TenantRow,
    as_aware,
    default_order,
    fit_points,
    jitter_prefix_day,
    popularity_points,
    post_score,
    quality_points,
    ranking_variant_for,
    reasons_for,
    score_business,
    score_total,
    select_diverse_posts,
)
from app.services.explore_signals import (
    load_customer_signals,
    load_popularity,
    load_post_quality_inputs,
    reset_popularity_cache,
)
from app.utils.categories import coerce_tenant_category
from app.utils.datetime import utcnow_aware

# Process-local 60 s cache of the customer-independent candidate list, keyed on category only.
# Free-text searches (q) are never cached: the key space would be unbounded.
CANDIDATE_CACHE_TTL_SECONDS = 60.0
_CANDIDATE_CACHE: dict[str | None, tuple[float, list[TenantRow]]] = {}


def reset_explore_caches() -> None:
    """Drop every process-local Explore cache (tests, admin tooling)."""
    _CANDIDATE_CACHE.clear()
    reset_popularity_cache()


def sort_rows(rows: list[TenantRow], sort: ExploreSort) -> list[TenantRow]:
    """Deterministic non-popular order. Tenant id is the final tie-break so pages never skip/dup."""
    by_id = sorted(rows, key=lambda r: r.id)
    if sort == "newest":
        # Stable sort over the id-ordered list: newest first, ties stay in id order.
        return sorted(by_id, key=lambda r: as_aware(r.created_at), reverse=True)
    return sorted(by_id, key=lambda r: r.display_name.casefold())


def _log_call(endpoint: str, candidates: int, size: int, variant: str, started: float) -> None:
    """One structured line per ranked call so prod latency can be read from logs.

    Counts and timings only: no customer, tenant or post ids.
    """
    logger.info(
        "explore_ranked endpoint={} candidates={} size={} variant={} elapsed_ms={}",
        endpoint,
        candidates,
        size,
        variant,
        round((time.perf_counter() - started) * 1000, 1),
    )


class ExploreFeedService:
    """Scores listed businesses for one customer and returns a page of them."""

    def __init__(self, db: Session, *, now: Callable[[], datetime] = utcnow_aware) -> None:
        self.db = db
        self._now = now
        # The popularity cache is for the real clock only; an injected `now` always recomputes.
        self._cache_popularity = now is utcnow_aware

    def ranked_businesses(
        self,
        customer_id: UUID,
        *,
        q: str | None,
        category: TenantCategory | None,
        page: int,
        page_size: int,
        sort: ExploreSort = "popular",
    ) -> RankedBusinessesResponse:
        started = time.perf_counter()
        now = self._now()
        rows = self._candidates(q=q, category=category)
        signals = load_customer_signals(self.db, customer_id, now=now)
        variant = ranking_variant_for(customer_id)

        by_id = {r.id: r for r in rows}
        scores: dict[UUID, BusinessScore] = {}
        if sort != "popular":
            # Explicit sort: same candidates, same total/pagination, only the order changes.
            # Scores are still built for the page below, so `reasons` describe the viewer's
            # relationship to each business, not why it sits at this position.
            ordered_ids = [r.id for r in sort_rows(rows, sort)]
            popularity: dict[UUID, int] = {}
        elif variant == w.VARIANT_HOLDOUT:
            ordered_ids = [r.id for r in default_order(rows, now)]
            popularity = {}
        else:
            popularity = load_popularity(self.db, now, cache=self._cache_popularity)
            aware_now = as_aware(now)
            fresh_cutoff = aware_now - timedelta(days=w.FRESH_TENANT_DAYS)
            day_iso = jitter_prefix_day(aware_now)
            totals = [
                (
                    score_total(
                        r,
                        signals,
                        popularity_points(popularity.get(r.id, 0)),
                        aware_now,
                        fresh_cutoff=fresh_cutoff,
                        day_iso=day_iso,
                    ),
                    r,
                )
                for r in rows
            ]
            totals.sort(key=lambda tr: (-tr[0], tr[1].display_name.casefold(), tr[1].id))
            ordered_ids = [r.id for _, r in totals]

        total = len(ordered_ids)
        start = (page - 1) * page_size
        page_ids = ordered_ids[start : start + page_size]

        if not page_ids:
            _log_call("businesses", len(rows), page_size, variant, started)
            return RankedBusinessesResponse(
                businesses=[],
                total=total,
                page=page,
                page_size=page_size,
                total_pages=ceil(total / page_size) if total else 0,
                ranking_variant=variant,
            )

        # Full terms and reasons are built for the page only (R16: reasons for both variants).
        if sort != "popular" or variant == w.VARIANT_HOLDOUT:
            popularity = load_popularity(self.db, now, cache=self._cache_popularity)
        for tid in page_ids:
            scores[tid] = score_business(
                by_id[tid], signals, popularity_points(popularity.get(tid, 0)), now
            )

        # The candidate list can be up to CANDIDATE_CACHE_TTL_SECONDS old, so visibility is
        # re-checked here: a tenant unlisted or suspended inside the TTL is dropped from the page
        # (total/total_pages may lag by the TTL; accepted).
        tenants = {
            t.id: t
            for t in self.db.execute(
                select(Tenant).where(
                    Tenant.id.in_(page_ids),
                    Tenant.is_publicly_listed.is_(True),
                    Tenant.status == TenantStatus.ACTIVE,
                    Tenant.public_slug.is_not(None),
                )
            ).scalars()
        }
        items = [
            self._build_item(tenants[tid], tid in signals.followed, scores[tid])
            for tid in page_ids
            if tid in tenants
        ]
        _log_call("businesses", len(rows), page_size, variant, started)
        return RankedBusinessesResponse(
            businesses=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=ceil(total / page_size) if total else 0,
            ranking_variant=variant,
        )

    def ranked_channel_posts(self, customer_id: UUID, *, limit: int) -> RankedChannelPostsResponse:
        started = time.perf_counter()
        now = self._now()
        variant = ranking_variant_for(customer_id)
        holdout = variant == w.VARIANT_HOLDOUT
        rows = self._post_candidates(customer_id, now, holdout_limit=limit if holdout else None)
        if not rows:
            _log_call("channel_posts", 0, limit, variant, started)
            return RankedChannelPostsResponse(posts=[], ranking_variant=variant)

        signals = load_customer_signals(self.db, customer_id, now=now)

        if holdout:
            # Already ordered and limited in SQL (pinned first, newest first, id).
            ordered = list(rows)
        else:
            # Business fit is the same for every post of a tenant: compute it once per tenant.
            # Only tenants named in a signal set need a real UUID; the rest (most of ~10k rows)
            # would miss every lookup anyway, so skip constructing a UUID per tenant.
            known = {
                u.hex: u
                for u in (
                    signals.followed
                    | signals.chatted_recent
                    | signals.chatted_affinity
                    | signals.reacted_positive
                    | signals.experience_mean.keys()
                    | signals.affinity_category.keys()
                )
            }
            # Per-post quality (R12): customer-independent, loaded once for the post window and
            # keyed by hex so the ~10k candidate rows need no UUID construction.
            quality_inputs = {
                pid.hex: v
                for pid, v in load_post_quality_inputs(
                    self.db,
                    published_since=as_aware(now) - timedelta(days=w.POST_MAX_AGE_DAYS),
                    cache=self._cache_popularity,
                ).items()
            }
            fit_by_tenant: dict[str, float] = {}
            scored = []
            for r in rows:
                fit = fit_by_tenant.get(r.tenant_id)
                if fit is None:
                    tid = known.get(r.tenant_id.replace("-", ""), _UNKNOWN_TENANT)
                    fit = fit_by_tenant[r.tenant_id] = fit_points(
                        _tenant_row(r, tenant_id=tid), signals
                    )
                published_ts = as_aware(r.published_at).timestamp()
                positives, followers = quality_inputs.get(r.id.replace("-", ""), (0, 0))
                scored.append(
                    (
                        -post_score(
                            fit=fit,
                            published_at=r.published_at,
                            is_pinned=bool(r.is_pinned),
                            quality=quality_points(positives, followers),
                            now=now,
                        ),
                        -published_ts,
                        r.id,
                        r,
                    )
                )
            scored.sort(key=lambda t: t[:3])
            ordered = select_diverse_posts(
                [t[3] for t in scored], limit, tenant_of=lambda r: r.tenant_id
            )

        if not ordered:
            _log_call("channel_posts", len(rows), limit, variant, started)
            return RankedChannelPostsResponse(posts=[], ranking_variant=variant)

        # Heavy post/tenant text is read for the returned posts only, through the shared
        # visibility predicate again so a post hidden since the candidate read is dropped.
        detail = {
            d.id: d
            for d in self.db.execute(
                visible_posts_select(
                    customer_id,
                    TenantChannelPost.id,
                    TenantChannelPost.title,
                    TenantChannelPost.excerpt,
                    TenantChannelPost.cover_image_url,
                    TenantChannelPost.cta_label,
                    TenantChannelPost.cta_url,
                    Tenant.display_name,
                    Tenant.public_slug,
                    Tenant.widget_logo_url,
                ).where(TenantChannelPost.id.in_([UUID(r.id) for r in ordered]))
            )
        }
        reasons_by_tenant: dict[str, list[str]] = {}
        for r in ordered:
            if r.tenant_id in reasons_by_tenant or UUID(r.id) not in detail:
                continue
            tenant_row = _tenant_row(r, detail[UUID(r.id)].display_name)
            # Popularity is not part of a post's fit (it is not a fit term).
            fit_score = score_business(tenant_row, signals, 0.0, now)
            reasons_by_tenant[r.tenant_id] = list(
                reasons_for(_fit_only(fit_score), is_followed=tenant_row.id in signals.followed)
            )

        engagement = ChannelReactionService(self.db).engagement_for(
            customer_id, [UUID(r.id) for r in ordered if UUID(r.id) in detail]
        )
        posts = []
        for r in ordered:
            d = detail.get(UUID(r.id))
            if d is None:
                continue
            posts.append(
                RankedPostItem(
                    id=UUID(r.id),
                    tenant_id=UUID(r.tenant_id),
                    business_name=d.display_name,
                    business_slug=d.public_slug,
                    business_logo_url=d.widget_logo_url,
                    title=d.title,
                    excerpt=d.excerpt,
                    cover_image_url=d.cover_image_url,
                    cta_label=d.cta_label,
                    cta_url=d.cta_url,
                    is_pinned=bool(r.is_pinned),
                    is_following=bool(r.is_following),
                    published_at=as_aware(r.published_at),
                    reasons=reasons_by_tenant[r.tenant_id],
                    engagement=engagement[UUID(r.id)],
                )
            )
        _log_call("channel_posts", len(rows), limit, variant, started)
        return RankedChannelPostsResponse(posts=posts, ranking_variant=variant)

    def _post_candidates(
        self, customer_id: UUID, now: datetime, *, holdout_limit: int | None = None
    ):
        """Narrow columns only: the ranking needs ids, dates and the tenant's fit fields."""
        since = as_aware(now) - timedelta(days=w.POST_MAX_AGE_DAYS)
        stmt = visible_posts_select(
            customer_id,
            # Ids come back as text (no per-row UUID construction over ~10k rows); only the
            # returned posts are converted back.
            cast(TenantChannelPost.id, String).label("id"),
            cast(TenantChannelPost.tenant_id, String).label("tenant_id"),
            TenantChannelPost.is_pinned,
            TenantChannelPost.published_at,
            Tenant.category,
            Tenant.country_code,
            Tenant.region_slug,
            Tenant.city_slug,
            Tenant.service_reach,
            Tenant.is_featured,
            Tenant.created_at.label("tenant_created_at"),
            CustomerBusinessFollow.id.is_not(None).label("is_following"),
        ).where(
            TenantChannelPost.published_at >= since,
            # The customer's own downvote hides that one post (R10/R11), in both variants and
            # whatever the Personalise switch says. Indexed by (post_id, customer) uniqueness.
            ~exists().where(
                ChannelPostReaction.post_id == TenantChannelPost.id,
                ChannelPostReaction.customer_user_id == customer_id,
                ChannelPostReaction.reaction_type == "downvote",
            ),
        )
        if holdout_limit is not None:
            # Holdout has no scoring and no diversity cap: same eligibility, top N in SQL.
            stmt = stmt.order_by(
                TenantChannelPost.is_pinned.desc(),
                TenantChannelPost.published_at.desc(),
                TenantChannelPost.id,
            ).limit(holdout_limit)
        return self.db.execute(stmt).all()

    def _candidates(self, *, q: str | None, category: TenantCategory | None) -> list[TenantRow]:
        cacheable = self._cache_popularity and not (q or "").strip()
        key = category.value if category is not None else None
        if cacheable:
            hit = _CANDIDATE_CACHE.get(key)
            if hit is not None and time.monotonic() - hit[0] < CANDIDATE_CACHE_TTL_SECONDS:
                return hit[1]
        rows = self._load_candidates(q=q, category=category)
        if cacheable:
            _CANDIDATE_CACHE[key] = (time.monotonic(), rows)
        return rows

    def _load_candidates(
        self, *, q: str | None, category: TenantCategory | None
    ) -> list[TenantRow]:
        filters = [
            Tenant.is_publicly_listed.is_(True),
            Tenant.status == TenantStatus.ACTIVE,
            Tenant.public_slug.is_not(None),
        ]
        if category is not None:
            filters.append(Tenant.category == category.value)
        normalized = (q or "").strip()
        if normalized:
            search = f"%{normalized.lower()}%"
            # Same four-field match as VisitorService.list_public_businesses, listed tenants only.
            filters.append(
                or_(
                    func.lower(Tenant.display_name).like(search),
                    func.lower(func.coalesce(Tenant.description, "")).like(search),
                    func.lower(func.coalesce(Tenant.support_headline, "")).like(search),
                    func.lower(func.coalesce(Tenant.support_subheadline, "")).like(search),
                )
            )
        result = self.db.execute(
            select(
                Tenant.id,
                Tenant.display_name,
                Tenant.category,
                Tenant.country_code,
                Tenant.region_slug,
                Tenant.city_slug,
                Tenant.service_reach,
                Tenant.is_featured,
                Tenant.created_at,
            ).where(*filters)
        ).all()
        return [
            TenantRow(
                id=r.id,
                display_name=r.display_name,
                category=r.category,
                country_code=r.country_code,
                region_slug=r.region_slug,
                city_slug=r.city_slug,
                service_reach=r.service_reach,
                is_featured=bool(r.is_featured),
                created_at=r.created_at,
            )
            for r in result
        ]

    @staticmethod
    def _build_item(tenant: Tenant, is_followed: bool, score: BusinessScore) -> RankedBusinessItem:
        return RankedBusinessItem(
            tenant_id=tenant.id,
            public_slug=tenant.public_slug or "",
            display_name=tenant.display_name,
            is_private=False,
            description=tenant.description,
            support_headline=tenant.support_headline,
            support_subheadline=tenant.support_subheadline,
            widget_logo_url=tenant.widget_logo_url,
            is_featured=tenant.is_featured,
            category=coerce_tenant_category(tenant.category),
            country_code=tenant.country_code,
            region_slug=tenant.region_slug,
            city_slug=tenant.city_slug,
            service_reach=tenant.service_reach,
            created_at=tenant.created_at,
            support_response_time=tenant.support_response_time,
            is_followed=is_followed,
            reasons=list(reasons_for(score, is_followed=is_followed)),
        )


# Stands in for a tenant id that appears in none of the customer's signal sets: every lookup
# against those sets misses, exactly as the real id would.
_UNKNOWN_TENANT = UUID(int=0)


def _tenant_row(r, display_name: str = "", tenant_id: UUID | None = None) -> TenantRow:
    """A TenantRow from a post-candidate row; display_name is not a ranking input."""
    return TenantRow(
        id=tenant_id if tenant_id is not None else UUID(r.tenant_id),
        display_name=display_name,
        category=r.category,
        country_code=r.country_code,
        region_slug=r.region_slug,
        city_slug=r.city_slug,
        service_reach=r.service_reach,
        is_featured=bool(r.is_featured),
        created_at=r.tenant_created_at,
    )


def _fit_only(score: BusinessScore) -> BusinessScore:
    """Keep only the terms that make up a post's business fit, so reasons never cite the rest."""
    keep = ("following", "chatted_recently", "good_experience", "category_affinity", "location")
    terms = {k: (v if k in keep else 0.0) for k, v in score.terms.items()}
    return BusinessScore(score.tenant_id, terms, score.total, ())
