"""`bound`: the live tenant data the renderer binds into a published site (public-api.md 1.1).

The spec holds copy and structure; this holds what changes without a republish. Everything here is
read for ONE tenant (the site's) and nothing else: every query filters by `tenant_id`.

Sources today:
* `offerings`: the tenant's active offerings (the catalogue module), cover photo, price in major
  units, availability. Exposed only when the tenant has the catalogue switched on. A renderer that
  sends `X-Renderer-Features: options` also gets `priceFrom` and an item's `options`; one that does
  not gets no price for an item with options, so it cannot offer it at its lowest price. One that
  sends `gallery` (the header lists several features, comma separated) also gets each item's
  `images`: every photo, the cover first.
* `collections`: the site's active form definitions (`site_collections`, public-api.md section 4).
* A spec (legacy) site: `reviews`, `hours` and `contact` are returned empty (`items: []`, `hours:
  null`, every contact field `null`), which the contract defines as "fall back to the spec": the
  owner's contact and hours live in the spec and the spec's `liveReviews` stays off.
* A chat-built (bundle) site has no spec to fall back to, so these come from what the owner already
  confirmed, and only for the parts the pages actually place (a number or an address leaves the
  platform only when a page asks for it):
  - `contact.whatsapp`: the tenant's linked, connected WhatsApp number (`whatsapp_connections`),
    for `<luran-whatsapp>` and the WhatsApp fallback of `<luran-chat>`.
  - `hours`: the company profile's `support_hours`, as display text only (no weekly table exists,
    so no "open now" line is ever claimed), for `<luran-hours>`.
  - `contact.address`: the company profile's `business_address`, for `<luran-map>`.
  - `reviews`: always empty. The only review data the platform holds is the private, anonymous
    satisfaction rating a customer gives a support chat (encrypted, no name, no consent to be
    quoted); it is never published. An owner-approved testimonial store would plug in here.
  - `contact.phone`, `email`, `geo`, `social`: not exposed (no part reads them, and an owner's
    private phone or email is never served).
  A tenant that has none of these gets `null`, and the part draws nothing: nothing is invented.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.site_builder import brands
from app.site_builder.collections import bound_collections
from app.db.models.tenant import Tenant
from app.db.models.whatsapp import WhatsAppConnection, WhatsAppStatus
from app.db.models.offering import (
    Offering,
    OfferingAvailability,
    OfferingImage,
    OfferingPriceMode,
    OfferingStatus,
    OfferingVariant,
    TenantOfferingsSettings,
)
from app.services.offering_service import load_variants, values_of, variant_label

MAX_OFFERINGS = 200
MAX_DESCRIPTION = 1000  # what the renderer receives, and exactly what the brand check reads
DEFAULT_CURRENCY = "NGN"
MAX_IMAGES = 20  # the most the contract's `images` takes (plans allow far fewer per item)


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


def _option_texts(offering: Offering, variants: list[OfferingVariant] | None) -> dict[str, str]:
    """The option texts as a visitor reads them, each checked whole so that words which only clash
    once joined are seen: each option's name over its list of values, the name beside every value,
    and each combination's values and label ("<name> (L, Red)")."""
    names = list(offering.option_names or [])
    texts = {"option_names": ", ".join(names)}
    rows = [values_of(offering, variant) for variant in variants or []]
    for n, name in enumerate(names):
        listed = list(dict.fromkeys(row[n] for row in rows if n < len(row) and row[n]))
        texts[f"choices_{n}"] = f"{name}: {', '.join(listed)}"
        for j, value in enumerate(listed):
            texts[f"choice_{n}_{j}"] = f"{name}: {value}"
    for i, values in enumerate(rows):
        texts[f"values_{i}"] = ", ".join(values)
        texts[f"label_{i}"] = variant_label(offering.name, values)
    return texts


def _poses_as_brand(
    offering: Offering, tenant_id: UUID, variants: list[OfferingVariant] | None = None
) -> bool:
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
            **_option_texts(offering, variants),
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


def _options(
    offering: Offering,
    variants: list[OfferingVariant],
    photos: dict[UUID, str],
    currency: str,
) -> dict[str, Any]:
    sellable = offering.availability != OfferingAvailability.OUT_OF_STOCK
    return {
        "names": list(offering.option_names or []),
        "variants": [
            {
                "id": str(v.id),
                "values": values_of(offering, v),
                "price": {"amount": v.price, "currency": currency},
                "available": sellable and v.stock != 0,  # never the count itself
                "imageUrl": photos.get(v.image_id) if v.image_id else None,
            }
            for v in variants
        ],
    }


def _entry(
    offering: Offering,
    variants: list[OfferingVariant],
    cover: str | None,
    photos: dict[UUID, str],
    currency: str,
    with_options: bool,
) -> dict[str, Any]:
    has_options = offering.option_names is not None
    price = _price(offering, currency)
    available = offering.availability != OfferingAvailability.OUT_OF_STOCK
    if has_options:
        available = available and any(v.stock != 0 for v in variants)
        if not (with_options and variants):
            price = None
    entry = {
        "id": str(offering.id),
        "name": offering.name[:160],
        "description": (offering.description or None) and offering.description[:MAX_DESCRIPTION],
        "price": price,
        "imageUrl": cover,
        "category": offering.category,
        "available": available,
        "updatedAt": iso(offering.updated_at),
    }
    if with_options and price is not None:
        if offering.price_mode == OfferingPriceMode.FROM:
            entry["priceFrom"] = True
        if has_options:
            entry["options"] = _options(offering, variants, photos, currency)
    return entry


def _galleries(db: Session, tenant_id: UUID, offering_ids: list[UUID]) -> dict[UUID, list[str]]:
    """Each item's photo addresses in the owner's order (position 0, the cover, first)."""
    out: dict[UUID, list[str]] = {}
    if offering_ids:
        for offering_id, url in db.execute(
            select(OfferingImage.offering_id, OfferingImage.url)
            .where(
                OfferingImage.tenant_id == tenant_id,
                OfferingImage.offering_id.in_(offering_ids),
            )
            .order_by(OfferingImage.offering_id, OfferingImage.position)
        ):
            out.setdefault(offering_id, []).append(url)
    return out


def offerings_bound(
    db: Session,
    tenant_id: UUID,
    fallback_currency: str | None,
    *,
    with_options: bool = False,
    with_gallery: bool = False,
) -> list[dict]:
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
    variants = load_variants(db, tenant_id, [r.id for r in rows if r.option_names is not None])
    rows = [o for o in rows if not _poses_as_brand(o, tenant_id, variants.get(o.id))]
    photos: dict[UUID, str] = {}
    wanted = [v.image_id for group in variants.values() for v in group if v.image_id]
    if with_options and wanted:
        photos = dict(
            db.execute(
                select(OfferingImage.id, OfferingImage.url).where(
                    OfferingImage.tenant_id == tenant_id, OfferingImage.id.in_(wanted)
                )
            ).all()
        )
    entries = [
        _entry(o, variants.get(o.id, []), covers.get(o.id), photos, currency, with_options)
        for o in rows
    ]
    if with_gallery:
        galleries = _galleries(db, tenant_id, [o.id for o in rows])
        for offering, entry in zip(rows, entries, strict=True):
            entry["images"] = galleries.get(offering.id, [])[:MAX_IMAGES]
    return entries


# --- the parts a bundle's pages place ------------------------------------------------------

_PART = re.compile(r"<(luran-[a-z]+(?:-[a-z]+)*)\b", re.I)
WHATSAPP_DIGITS = re.compile(r"^\d{8,15}$")  # what the renderer's `waLink` accepts
MAX_ADDRESS = 200  # what the renderer's map part reads
MAX_HOURS_TEXT = 120


def parts_in_bundle(bundle: dict[str, Any] | None) -> frozenset[str]:
    """Every Luran part (`luran-whatsapp`, ...) any section, the header or the footer of this bundle
    places. A bundle that is not a dict (or is None) places none."""
    if not isinstance(bundle, dict):
        return frozenset()
    htmls: list[str] = []
    layout = bundle.get("layout") if isinstance(bundle.get("layout"), dict) else {}
    for key in ("header", "footer"):
        sec = layout.get(key)
        if isinstance(sec, dict) and isinstance(sec.get("html"), str):
            htmls.append(sec["html"])
    for page in bundle.get("pages") or []:
        for sec in (page.get("sections") if isinstance(page, dict) else None) or []:
            if isinstance(sec, dict) and isinstance(sec.get("html"), str):
                htmls.append(sec["html"])
    return frozenset(m.group(1).lower() for h in htmls for m in _PART.finditer(h))


def whatsapp_number(db: Session, tenant_id: UUID) -> str | None:
    """The tenant's linked WhatsApp number as digits with the country code, or None. Only a
    CONNECTED line counts (a pairing that never finished, or a logged-out one, is not a number a
    customer can reach); with several, the one linked first, so the choice never flips."""
    rows = (
        db.execute(
            select(WhatsAppConnection)
            .where(
                WhatsAppConnection.tenant_id == tenant_id,
                WhatsAppConnection.status == WhatsAppStatus.CONNECTED.value,
            )
            .order_by(WhatsAppConnection.created_at, WhatsAppConnection.id)
        )
        .scalars()
        .all()
    )
    for row in rows:
        digits = re.sub(r"\D", "", row.phone_e164 or "")
        if WHATSAPP_DIGITS.match(digits):
            return digits
    return None


def _one_line(text: str | None, limit: int) -> str | None:
    value = " ".join((text or "").split())[:limit].strip()
    return value or None


def _profile_texts(tenant: Tenant | None) -> tuple[str | None, str | None]:
    """(hours text, address text) the owner's profile would publish, or (None, None) when they pose
    as a brand. The profile is served live, without a republish, so (like an offering) its text is
    checked when it is served: an impersonation word beside a brand, a disguise, hidden characters.
    Both texts are checked in ONE call, because a brand in one and "OTP" or "verify" in the other is
    a hit only together (`site (combined)`). A hit withholds both from the public site and from the
    brief; the owner still sees them in the profile."""
    if tenant is None:
        return None, None
    hours = _one_line(tenant.support_hours, MAX_HOURS_TEXT)
    address = _one_line(tenant.business_address, MAX_ADDRESS)
    texts = {k: v for k, v in (("hours", hours), ("address", address)) if v}
    hits = brands.check_fields(texts, tenant.id) if texts else []
    if hits:
        logger.warning(
            "tenant {} profile hours and address withheld from the public site: looks like {}",
            tenant.id,
            ",".join(sorted({h.brand for h in hits})),
        )
        return None, None
    return hours, address


def profile_hours(tenant: Tenant | None) -> dict[str, Any] | None:
    """The company profile's hours as the contract's `hours` object, display text only: `weekly` is
    empty (the profile holds one free-text line, and "open now" is never guessed from prose). None
    when the owner set none, or the profile text poses as a brand. `timezone` is required by the
    contract but unused while `weekly` is empty, so it is the neutral "UTC" and not a claim about
    where the business is."""
    text, _address = _profile_texts(tenant)
    if text is None:
        return None
    return {"timezone": "UTC", "weekly": [], "display": [{"days": "Opening hours", "hours": text}]}


def profile_address(tenant: Tenant | None) -> str | None:
    return _profile_texts(tenant)[1]


def data_on_file(db: Session, tenant_id: UUID) -> dict[str, bool]:
    """Which owner-confirmed facts a bundle's parts could draw: what the generator is told so it
    never places a part that would draw nothing. `reviews` is always False (see the module doc)."""
    tenant = db.get(Tenant, tenant_id)
    return {
        "whatsapp": whatsapp_number(db, tenant_id) is not None,
        "hours": profile_hours(tenant) is not None,
        "address": profile_address(tenant) is not None,
        "reviews": False,
    }


def _bundle_bound(db: Session, tenant_id: UUID, bundle: dict[str, Any]) -> dict[str, Any]:
    """`reviews`, `hours` and `contact` for a chat-built site: only what a placed part reads."""
    used = parts_in_bundle(bundle)
    tenant = db.get(Tenant, tenant_id)
    wants_whatsapp = bool(used & {"luran-whatsapp", "luran-chat"})
    return {
        "reviews": {"summary": None, "items": []},
        "hours": profile_hours(tenant) if "luran-hours" in used else None,
        "contact": {
            "whatsapp": whatsapp_number(db, tenant_id) if wants_whatsapp else None,
            "phone": None,
            "email": None,
            "address": profile_address(tenant) if "luran-map" in used else None,
            "geo": None,
            "social": [],
        },
    }


def bound_data(
    db: Session,
    tenant_id: UUID,
    spec: dict[str, Any] | None,
    site_id: UUID | None = None,
    bundle: dict[str, Any] | None = None,
    *,
    with_options: bool = False,
    with_gallery: bool = False,
) -> dict[str, Any]:
    currency = ((spec or {}).get("meta") or {}).get("currency")
    out: dict[str, Any] = {
        "offerings": offerings_bound(
            db, tenant_id, currency, with_options=with_options, with_gallery=with_gallery
        ),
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
    if bundle is not None:
        out.update(_bundle_bound(db, tenant_id, bundle))
    return out
