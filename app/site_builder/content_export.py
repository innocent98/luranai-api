"""The owner's content export: their own words, offerings and photo list, as JSON or a ZIP.

Scope (decided with the owner of the product): the owner's OWN content only. It is NOT a rendered or
static copy of the website (that is Release 2), and it does not include form entries (those have their
own export per form). Photos are listed by address; the files themselves are not bundled.

Availability: an owner can always take their content out while their plan lets them publish, and for
the 14-day grace period after it lapses. Once the grace period is over the export is refused
(`export_unavailable`) until the plan comes back: the site is offline by then, but nothing is deleted.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.offering import (
    Offering,
    OfferingImage,
    OfferingStatus,
    TenantOfferingsSettings,
)
from app.db.models.site import Site, SiteAsset, SiteStatus, SiteVersion
from app.services.offering_service import load_variants, values_of
from app.site_builder import lapse
from app.site_builder.bound import DEFAULT_CURRENCY, iso
from app.site_builder.errors import SiteError

FORMAT_VERSION = 1
MAX_OFFERINGS = 1000
_URL = re.compile(r"^(https?:)?//", re.IGNORECASE)
_IMAGE = re.compile(r"\.(png|jpe?g|webp|gif|avif|svg)(\?|#|$)", re.IGNORECASE)
# Keys whose string values are structure, not the owner's words.
_STRUCTURE = frozenset(
    {
        "type", "id", "variant", "layout", "align", "icon", "theme", "style", "anchor", "slug",
        "currency", "locale", "language", "kind", "key", "name_key", "target", "rel", "mode",
        "font", "palette", "density", "radius", "size", "tone", "background", "columns", "shape",
        "href", "src", "url", "offeringId", "offering_id", "platform", "publicKey", "tenantId",
        "pageSlug", "network", "sectionId",
    }
)  # fmt: skip


def export_unavailable() -> SiteError:
    return SiteError(
        403,
        "export_unavailable",
        "Your plan no longer includes this site and the grace period has ended. "
        "Upgrade to export it; nothing has been deleted.",
    )


def check_available(db: Session, site: Site, now: datetime | None = None) -> None:
    """Raise `export_unavailable` once the plan has lapsed and the grace period is over."""
    now = now or datetime.now(UTC)
    may_publish = lapse.tenant_may_publish(db, site.tenant_id)
    if may_publish:
        return
    if site.status == SiteStatus.PUBLISHED:
        # A site the sweep has not reached yet: its grace period starts at the first look, so a
        # missing clock never means "unlimited".
        lapse.start_clock_if_needed(db, site, may_publish, now)
    view = lapse.view(site, may_publish, now)
    if view.since is None or view.offline:
        # No right to publish and no grace running (never published, or unpublished): there is no
        # grace period to spend.
        raise export_unavailable()


def _walk(node: Any, path: str, texts: list[dict[str, str]], photos: set[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            _walk(value, f"{path}.{key}" if path else str(key), texts, photos)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            _walk(value, f"{path}[{i}]", texts, photos)
    elif isinstance(node, str) and node.strip() and not path.startswith("theme"):
        leaf = re.split(r"[.\[]", path)[-1].rstrip("]")
        if _URL.match(node):
            if _IMAGE.search(node) or leaf in (
                "image",
                "imageUrl",
                "logo",
                "photo",
                "src",
                "cover",
            ):
                photos.add(node)
            return
        if leaf not in _STRUCTURE:
            texts.append({"path": path, "text": node})


def _offerings(db: Session, tenant_id: UUID) -> tuple[list[dict[str, Any]], set[str]]:
    settings_row = db.execute(
        select(TenantOfferingsSettings).where(TenantOfferingsSettings.tenant_id == tenant_id)
    ).scalar_one_or_none()
    currency = ((settings_row.currency if settings_row else None) or DEFAULT_CURRENCY).upper()[:3]
    rows = list(
        db.execute(
            select(Offering)
            .where(
                Offering.tenant_id == tenant_id,
                Offering.status != OfferingStatus.ARCHIVED,
                Offering.archived_at.is_(None),
            )
            .order_by(Offering.seq, Offering.id)
            .limit(MAX_OFFERINGS)
        ).scalars()
    )
    images: dict[UUID, list[str]] = {}
    urls: dict[UUID, str] = {}  # photo id to address, for the combinations
    if rows:
        for image_id, oid, url in db.execute(
            select(OfferingImage.id, OfferingImage.offering_id, OfferingImage.url)
            .where(
                OfferingImage.tenant_id == tenant_id,
                OfferingImage.offering_id.in_([r.id for r in rows]),
            )
            .order_by(OfferingImage.offering_id, OfferingImage.position)
        ):
            images.setdefault(oid, []).append(url)
            urls[image_id] = url
    variants = load_variants(db, tenant_id, [r.id for r in rows])
    out = [
        {
            "name": o.name,
            "description": o.description,
            "category": o.category,
            "kind": o.kind.value,
            "price": o.price,
            "currency": currency,
            "price_mode": o.price_mode.value,
            "price_note": o.price_note,
            "availability": o.availability.value,
            "images": images.get(o.id, []),
            "options": (
                None
                if o.option_names is None
                else {
                    "names": list(o.option_names),
                    "variants": [
                        {
                            "values": values_of(o, v),
                            "price": v.price,
                            "stock": v.stock,
                            "image": urls.get(v.image_id),
                        }
                        for v in variants.get(o.id, [])
                    ],
                }
            ),
        }
        for o in rows
    ]
    return out, {u for urls in images.values() for u in urls}


def build(db: Session, site: Site, now: datetime | None = None) -> dict[str, Any]:
    """Everything the export contains, as one JSON-able document."""
    now = now or datetime.now(UTC)
    version = db.get(SiteVersion, site.draft_version_id) if site.draft_version_id else None
    spec = version.spec if version else None
    texts: list[dict[str, str]] = []
    spec_photos: set[str] = set()
    if spec:
        _walk(spec, "", texts, spec_photos)
    offerings, offering_photos = _offerings(db, site.tenant_id)
    asset_rows = db.execute(
        select(SiteAsset).where(SiteAsset.site_id == site.id, SiteAsset.tenant_id == site.tenant_id)
    ).scalars()
    photos: dict[str, dict[str, Any]] = {}
    for url in sorted(spec_photos):
        photos[url] = {"url": url, "source": "site", "alt": None}
    for asset in asset_rows:
        photos[asset.url] = {"url": asset.url, "source": asset.source.value, "alt": asset.alt}
    for url in sorted(offering_photos):
        photos.setdefault(url, {"url": url, "source": "offering", "alt": None})
    return {
        "export": {
            "format_version": FORMAT_VERSION,
            "exported_at": iso(now),
            "contents": "the owner's own content: site text and structure, offerings, photo list",
            "not_included": ["a rendered copy of the website", "form entries (export each form)"],
        },
        "site": {
            "id": str(site.id),
            "name": site.name,
            "slug": site.slug,
            "status": site.status.value,
            "blueprint": site.blueprint,
            "published_at": iso(site.published_at) if site.published_at else None,
        },
        "version": (
            {"id": str(version.id), "number": version.version_no, "note": version.note}
            if version
            else None
        ),
        "spec": spec,
        "texts": texts,
        "offerings": offerings,
        "photos": list(photos.values()),
    }


def to_zip(document: dict[str, Any]) -> bytes:
    """The same content as separate files, for people who open it in an editor or a spreadsheet."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("content.json", json.dumps(document, indent=2, ensure_ascii=False))
        archive.writestr(
            "text.txt", "\n".join(f"[{t['path']}]\n{t['text']}\n" for t in document["texts"])
        )
        archive.writestr(
            "offerings.json", json.dumps(document["offerings"], indent=2, ensure_ascii=False)
        )
        archive.writestr(
            "photos.json", json.dumps(document["photos"], indent=2, ensure_ascii=False)
        )
        archive.writestr(
            "README.txt",
            "Your website content, exported from Luran.\n\n"
            "content.json   everything below in one file (site text, structure, offerings, photos)\n"
            "text.txt       the words on your site, one block per place they appear\n"
            "offerings.json your products and services\n"
            "photos.json    the addresses of the photos you use (the photo files are not included)\n\n"
            "This is your content, not a copy of the website itself. Form entries are exported\n"
            "separately from each form in your dashboard.\n",
        )
    return buffer.getvalue()
