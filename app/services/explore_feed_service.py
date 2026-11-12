"""Ranked Explore feed: the logged-in "More businesses" list."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from math import ceil
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.db.models.tenant import Tenant, TenantStatus
from app.schemas.explore import TenantCategory
from app.schemas.explore_feed import RankedBusinessesResponse, RankedBusinessItem
from app.services import explore_ranking_weights as w
from app.services.explore_ranking import (
    BusinessScore,
    TenantRow,
    default_order,
    order_businesses,
    popularity_points,
    ranking_variant_for,
    reasons_for,
    score_business,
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
