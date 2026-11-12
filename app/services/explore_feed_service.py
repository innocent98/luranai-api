"""Ranked Explore feed: the logged-in "More businesses" list."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from math import ceil
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.db.models.customer_engagement import CustomerBusinessFollow, TenantChannelPost
from app.db.models.tenant import Tenant, TenantStatus
from app.schemas.explore import TenantCategory
from app.schemas.explore_feed import (
    RankedBusinessesResponse,
    RankedBusinessItem,
    RankedChannelPostsResponse,
    RankedPostItem,
)
from app.services import explore_ranking_weights as w
from app.services.channel_post_visibility import visible_posts_select
from app.services.explore_ranking import (
    BusinessScore,
    TenantRow,
    _aware,
    business_fit_points,
    default_order,
    order_businesses,
    popularity_points,
    ranking_variant_for,
    reasons_for,
    post_score,
    score_business,
    select_diverse_posts,
)
from app.services.explore_signals import load_customer_signals, load_popularity
from app.utils.categories import coerce_tenant_category
from app.utils.datetime import utcnow_aware


class ExploreFeedService:
    """Scores listed businesses for one customer and returns a page of them."""

    def __init__(self, db: Session, *, now: Callable[[], datetime] = utcnow_aware) -> None:
        self.db = db
        self._now = now

    def ranked_businesses(
        self,
        customer_id: UUID,
        *,
        q: str | None,
        category: TenantCategory | None,
        page: int,
        page_size: int,
    ) -> RankedBusinessesResponse:
        now = self._now()
        rows = self._candidates(q=q, category=category)
        signals = load_customer_signals(self.db, customer_id, now=now)
        variant = ranking_variant_for(customer_id)

        by_id = {r.id: r for r in rows}
        scores: dict[UUID, BusinessScore] = {}
        if variant == w.VARIANT_HOLDOUT:
            ordered_ids = [r.id for r in default_order(rows, now)]
            popularity: dict[UUID, int] = {}
        else:
            popularity = load_popularity(self.db, now)
            scored = [
                score_business(r, signals, popularity_points(popularity.get(r.id, 0)), now)
                for r in rows
            ]
            scores = {s.tenant_id: s for s in scored}
            ordered_ids = [s.tenant_id for s in order_businesses(scored, by_id)]

        total = len(ordered_ids)
        start = (page - 1) * page_size
        page_ids = ordered_ids[start : start + page_size]

        if not page_ids:
            return RankedBusinessesResponse(
                businesses=[],
                total=total,
                page=page,
                page_size=page_size,
                total_pages=ceil(total / page_size) if total else 0,
                ranking_variant=variant,
            )

        if variant == w.VARIANT_HOLDOUT:
            # Reasons are informational facts and are returned for both variants (R16).
            popularity = load_popularity(self.db, now)
            for tid in page_ids:
                scores[tid] = score_business(
                    by_id[tid], signals, popularity_points(popularity.get(tid, 0)), now
                )

        tenants = {
            t.id: t
            for t in self.db.execute(select(Tenant).where(Tenant.id.in_(page_ids))).scalars()
        }
        items = [
            self._build_item(tenants[tid], tid in signals.followed, scores[tid])
            for tid in page_ids
            if tid in tenants
        ]
        return RankedBusinessesResponse(
            businesses=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=ceil(total / page_size) if total else 0,
            ranking_variant=variant,
        )

    def ranked_channel_posts(self, customer_id: UUID, *, limit: int) -> RankedChannelPostsResponse:
        now = self._now()
        variant = ranking_variant_for(customer_id)
        rows = self._post_candidates(customer_id, now)
        if not rows:
            return RankedChannelPostsResponse(posts=[], ranking_variant=variant)

        reasons_by_tenant: dict[UUID, list[str]] = {}
        signals = load_customer_signals(self.db, customer_id, now=now)
        fit_scores: dict[UUID, BusinessScore] = {}
        for r in rows:
            if r.tenant_id in fit_scores:
                continue
            tenant_row = TenantRow(
                id=r.tenant_id,
                display_name=r.display_name,
                category=r.category,
                country_code=r.country_code,
                region_slug=r.region_slug,
                city_slug=r.city_slug,
                service_reach=r.service_reach,
                is_featured=bool(r.is_featured),
                created_at=r.tenant_created_at,
            )
            # Popularity is not part of a post's fit (it is not a fit term).
            fit_scores[r.tenant_id] = score_business(tenant_row, signals, 0.0, now)
            reasons_by_tenant[r.tenant_id] = list(
                reasons_for(
                    _fit_only(fit_scores[r.tenant_id]),
                    is_followed=r.tenant_id in signals.followed,
                )
            )

        if variant == w.VARIANT_HOLDOUT:
            ordered = sorted(
                rows,
                key=lambda r: (
                    not r.is_pinned,
                    -_aware(r.published_at).timestamp(),
                    str(r.id),
                ),
            )[:limit]
        else:
            scored = [
                (
                    post_score(
                        fit=business_fit_points(fit_scores[r.tenant_id]),
                        published_at=r.published_at,
                        is_pinned=bool(r.is_pinned),
                        quality=0.0,  # Task 14 wires post quality
                        now=now,
                    ),
                    r,
                )
                for r in rows
            ]
            scored.sort(
                key=lambda sr: (-sr[0], -_aware(sr[1].published_at).timestamp(), str(sr[1].id))
            )
            ordered = select_diverse_posts(
                [r for _, r in scored], limit, tenant_of=lambda r: r.tenant_id
            )

        return RankedChannelPostsResponse(
            posts=[
                RankedPostItem(
                    id=r.id,
                    tenant_id=r.tenant_id,
                    business_name=r.display_name,
                    business_slug=r.public_slug,
                    business_logo_url=r.widget_logo_url,
                    title=r.title,
                    excerpt=r.excerpt,
                    cover_image_url=r.cover_image_url,
                    cta_label=r.cta_label,
                    cta_url=r.cta_url,
                    is_pinned=bool(r.is_pinned),
                    is_following=bool(r.is_following),
                    published_at=_aware(r.published_at),
                    reasons=reasons_by_tenant[r.tenant_id],
                )
                for r in ordered
            ],
            ranking_variant=variant,
        )

    def _post_candidates(self, customer_id: UUID, now: datetime):
        since = _aware(now) - timedelta(days=w.POST_MAX_AGE_DAYS)
        stmt = visible_posts_select(
            customer_id,
            TenantChannelPost.id,
            TenantChannelPost.tenant_id,
            TenantChannelPost.title,
            TenantChannelPost.excerpt,
            TenantChannelPost.cover_image_url,
            TenantChannelPost.cta_label,
            TenantChannelPost.cta_url,
            TenantChannelPost.is_pinned,
            TenantChannelPost.published_at,
            Tenant.display_name,
            Tenant.public_slug,
            Tenant.widget_logo_url,
            Tenant.category,
            Tenant.country_code,
            Tenant.region_slug,
            Tenant.city_slug,
            Tenant.service_reach,
            Tenant.is_featured,
            Tenant.created_at.label("tenant_created_at"),
            CustomerBusinessFollow.id.is_not(None).label("is_following"),
        ).where(TenantChannelPost.published_at >= since)
        return self.db.execute(stmt).all()

    def _candidates(self, *, q: str | None, category: TenantCategory | None) -> list[TenantRow]:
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
                    and_(
                        or_(
                            func.lower(func.coalesce(Tenant.description, "")).like(search),
                            func.lower(func.coalesce(Tenant.support_headline, "")).like(search),
                            func.lower(func.coalesce(Tenant.support_subheadline, "")).like(search),
                        ),
                    ),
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
            is_followed=is_followed,
            reasons=list(reasons_for(score, is_followed=is_followed)),
        )


def _fit_only(score: BusinessScore) -> BusinessScore:
    """Keep only the terms that make up a post's business fit, so reasons never cite the rest."""
    keep = ("following", "chatted_recently", "good_experience", "category_affinity", "location")
    terms = {k: (v if k in keep else 0.0) for k, v in score.terms.items()}
    return BusinessScore(score.tenant_id, terms, score.total, ())
