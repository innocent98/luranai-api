"""`bound`: the live tenant data the renderer binds into a published site (public-api.md 1.1).

The spec holds copy and structure; this holds what changes without a republish. Everything here is
read for ONE tenant (the site's) and nothing else: every query filters by `tenant_id`.

Sources today:
* `offerings`: the tenant's active offerings (the catalogue module), cover photo, price in major
  units, availability. Exposed only when the tenant has the catalogue switched on.
* `reviews`, `hours`, `contact`: the platform has no tenant-level store for these yet (the owner's
  contact and hours live in the spec; testimonials are curated in the spec). They are returned
  empty (`items: []`, `hours: null`, every contact field `null`), which the contract defines as
  "fall back to the spec". Adding a store later changes this module only.
* `collections`: the site's active form definitions (`site_collections`, public-api.md section 4).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.site_builder import brands
from app.site_builder.collections import bound_collections
from app.db.models.offering import (
    Offering,
    OfferingAvailability,
    OfferingImage,
    OfferingPriceMode,
    OfferingStatus,
    TenantOfferingsSettings,
)

MAX_OFFERINGS = 200
MAX_DESCRIPTION = 1000  # what the renderer receives, and exactly what the brand check reads
DEFAULT_CURRENCY = "NGN"


def iso(value: datetime | None) -> str:
    """ISO-8601 UTC with a `Z`, the contract's timestamp form."""
    if value is None:
        value = datetime.now(UTC)
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _price(offering: Offering, currency: str) -> dict[str, Any] | None:
    if offering.price_mode == OfferingPriceMode.ON_REQUEST or offering.price is None:
        return None
    return {"amount": offering.price, "currency": currency}


def _poses_as_brand(offering: Offering, tenant_id: UUID) -> bool:
    """Offerings are served live, without a republish, so a product renamed to "Paystack Official
    Refund Desk" after the site was reviewed would skip the publish-time check. They are checked here
    (an impersonation word beside a brand, a disguise, hidden characters) and left out of what the
    renderer gets; the owner still sees them in the catalogue. The description is checked at exactly
    the length the renderer receives (`MAX_DESCRIPTION`), and every result is cached per text."""
    hits = brands.check_fields(
        {
            "name": offering.name,
            "category": offering.category,
            "description": (offering.description or "")[:MAX_DESCRIPTION],
        },
        tenant_id,
    )
    if hits:
        logger.warning(
            "offering {} withheld from the public site: looks like {}",
            offering.id,
            ",".join(sorted({h.brand for h in hits})),
        )
    return bool(hits)


def offerings_bound(db: Session, tenant_id: UUID, fallback_currency: str | None) -> list[dict]:
    settings_row = db.execute(
        select(TenantOfferingsSettings).where(TenantOfferingsSettings.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if settings_row is not None and not settings_row.enabled:
        return []
    currency = (
        (settings_row.currency if settings_row else None) or fallback_currency or DEFAULT_CURRENCY
    ).upper()[:3]
    rows = (
        db.execute(
            select(Offering)
            .where(
                Offering.tenant_id == tenant_id,
                Offering.status == OfferingStatus.ACTIVE,
                Offering.archived_at.is_(None),
            )
            .order_by(Offering.seq, Offering.id)
            .limit(MAX_OFFERINGS)
        )
        .scalars()
        .all()
    )
    covers: dict[UUID, str] = {}
    if rows:
        images = db.execute(
            select(OfferingImage.offering_id, OfferingImage.url).where(
                OfferingImage.tenant_id == tenant_id,
                OfferingImage.position == 0,
                OfferingImage.offering_id.in_([r.id for r in rows]),
            )
        ).all()
        covers = dict(images)
    rows = [o for o in rows if not _poses_as_brand(o, tenant_id)]
    return [
        {
            "id": str(o.id),
            "name": o.name[:160],
            "description": (o.description or None) and o.description[:MAX_DESCRIPTION],
            "price": _price(o, currency),
            "imageUrl": covers.get(o.id),
            "category": o.category,
            "available": o.availability != OfferingAvailability.OUT_OF_STOCK,
            "updatedAt": iso(o.updated_at),
        }
        for o in rows
    ]


def bound_data(
    db: Session, tenant_id: UUID, spec: dict[str, Any] | None, site_id: UUID | None = None
) -> dict[str, Any]:
    currency = ((spec or {}).get("meta") or {}).get("currency")
    return {
        "offerings": offerings_bound(db, tenant_id, currency),
        "reviews": {"summary": None, "items": []},
        "hours": None,
        "contact": {
            "whatsapp": None,
            "phone": None,
            "email": None,
            "address": None,
            "geo": None,
            "social": [],
        },
        "collections": bound_collections(db, site_id) if site_id else [],
    }
