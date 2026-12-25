"""Image slots and uploads of a project (stream S4, T5).

A slot is a named picture place in the head bundle. It exists when the bundle's `assets` lists it or
a section marks an `<img data-slot="...">` (the engine writes the marker; the first picture arrives
later). Filling a slot writes a NEW head version through the bundle storage (`set_slot` patch), so it
shows in the history and can be restored like any edit.

Tenant isolation lives here: a slot's `source.ref` is only a string inside the bundle, so before it is
written the ref must name an upload of THIS project or an offering of THIS tenant (404 otherwise, the
same answer as a missing id). That closes the TODO the bundle storage left for this stream.
"""

from __future__ import annotations

import io
import re
from uuid import UUID

from loguru import logger
from PIL import Image
from sqlalchemy import func, select

from app.core.config import settings
from app.db.models.offering import Offering, OfferingImage, OfferingStatus
from app.db.models.site import (
    AssetSource,
    Site,
    SiteAsset,
    SiteVersion,
    VersionAuthor,
    VersionSource,
)
from app.site_builder.bundle.model import (
    Bundle,
    OpSetSlot,
    Patch,
    Slot,
    SlotFilled,
    SlotNone,
)
from app.site_builder.bundle.patch import PatchError, apply_patch
from app.site_builder.bundle.samples import clear_photo_sample
from app.site_builder.chat.service import ChatService
from app.site_builder.errors import SiteError
from app.utils.cloudinary_client import cloudinary_manager

SLOT_MARK = re.compile(r"""data-slot\s*=\s*["']([a-z][a-z0-9-]{1,40})["']""")
CONTENT_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
MAX_DIMENSION = 6000


def slot_not_found() -> SiteError:
    return SiteError(404, "slot_not_found", "That image place is not on your website.")


def upload_not_found() -> SiteError:
    return SiteError(404, "upload_not_found", "That upload was not found.")


def offering_not_found() -> SiteError:
    return SiteError(404, "offering_not_found", "That product or service was not found.")


def _as_uuid(value: str) -> UUID | None:
    try:
        return UUID(str(value))
    except ValueError:
        return None


def slot_ids(bundle: Bundle) -> list[str]:
    """Every slot the head offers: the listed assets first, then markers found in the sections."""
    found: dict[str, None] = {slot.slot: None for slot in bundle.assets}
    sections = [s for s in (bundle.layout.header, bundle.layout.footer) if s is not None]
    sections += [s for page in bundle.pages for s in page.sections]
    for section in sections:
        for name in SLOT_MARK.findall(section.html):
            found.setdefault(name, None)
    return list(found)


def write_slot(
    sites,
    site: Site,
    version: SiteVersion,
    bundle: Bundle,
    name: str,
    kind: str,
    ref: str,
    alt: str,
    *,
    user_id: UUID | None,
    author: VersionAuthor = VersionAuthor.USER,
    note: str | None = None,
) -> tuple[Bundle, SiteVersion]:
    """Fill one slot and store the result as the new head (a `set_slot` patch on the current head)."""
    patch = Patch(
        base_version=version.id,
        ops=[
            OpSetSlot(
                op="set_slot",
                slot=Slot(slot=name, alt=alt.strip(), source=SlotFilled(kind=kind, ref=ref)),
            )
        ],
    )
    try:
        patched = apply_patch(bundle, patch)
    except PatchError as err:
        raise SiteError(422, err.code, str(err)) from err
    if kind in ("upload", "offering"):
        # The owner's own picture replaces a stand-in: it is no longer sample content (publishing may go on).
        patched = clear_photo_sample(patched, name)
    saved = sites.save_bundle_version(
        site.tenant_id,
        site.id,
        patched,
        author_type=author,
        source=VersionSource.DIRECT,
        base_version_id=version.id,
        author_user_id=user_id,
        note=note or f"Picture set for {name}",
    )
    return patched, saved


class SlotService:
    def __init__(self, chat: ChatService) -> None:
        self.chat = chat
        self.db = chat.db
        self.tenant_id = chat.tenant_id

    # --- reads --------------------------------------------------------------------------------

    def head_bundle(self, site: Site) -> tuple[SiteVersion, Bundle] | None:
        if site.draft_version_id is None:
            return None
        version = self.db.get(SiteVersion, site.draft_version_id)
        if version is None or version.bundle is None:
            return None  # a head built by the old spec generator has no slots
        return version, Bundle.model_validate(version.bundle)

    def _url_for(self, kind: str, ref: str, site_id: UUID) -> str | None:
        ident = _as_uuid(ref)
        if ident is None:
            return None
        if kind in ("upload", "generated"):
            return self.db.execute(
                select(SiteAsset.url).where(
                    SiteAsset.id == ident,
                    SiteAsset.tenant_id == self.tenant_id,
                    SiteAsset.site_id == site_id,
                )
            ).scalar_one_or_none()
        if kind == "offering":
            return self.db.execute(
                select(OfferingImage.url)
                .where(
                    OfferingImage.offering_id == ident,
                    OfferingImage.tenant_id == self.tenant_id,
                )
                .order_by(OfferingImage.position)
                .limit(1)
            ).scalar_one_or_none()
        return None

    def _asset(self, kind: str, ref: str, site_id: UUID) -> SiteAsset | None:
        ident = _as_uuid(ref)
        if ident is None or kind not in ("upload", "generated"):
            return None
        return self.db.execute(
            select(SiteAsset).where(
                SiteAsset.id == ident,
                SiteAsset.tenant_id == self.tenant_id,
                SiteAsset.site_id == site_id,
            )
        ).scalar_one_or_none()

    def slot_dict(self, slot: Slot | None, name: str, site_id: UUID) -> dict:
        if slot is None or isinstance(slot.source, SlotNone):
            return {
                "slot": name,
                "alt": slot.alt if slot else "",
                "source": {
                    "kind": "none",
                    "ref": None,
                    "url": None,
                    "origin": None,
                    "credit": None,
                },
            }
        source: SlotFilled = slot.source  # type: ignore[assignment]
        asset = self._asset(source.kind, source.ref, site_id)
        # `kind` is what the bundle stores (a stock photo is an `upload` there); `origin` is where the
        # picture really came from, so one publish-time notice can cover AI pictures and stock photos.
        origin = {"offering": "offering", "none": None}.get(source.kind)
        if asset is not None:
            origin = (
                asset.source.value if asset.source.value in ("generated", "stock") else "upload"
            )
        elif origin is None:
            origin = "upload" if source.kind == "upload" else source.kind
        return {
            "slot": name,
            "alt": slot.alt,
            "source": {
                "kind": source.kind,
                "ref": source.ref,
                "url": (
                    asset.url
                    if asset is not None
                    else self._url_for(source.kind, source.ref, site_id)
                ),
                "origin": origin,
                "credit": (
                    asset.credit
                    if asset is not None and asset.source == AssetSource.STOCK
                    else None
                ),
            },
        }

    def list_slots(self, site_id: UUID) -> list[dict]:
        site = self.chat.sites.get(self.tenant_id, site_id)
        head = self.head_bundle(site)
        if head is None:
            return []
        _, bundle = head
        filled = {s.slot: s for s in bundle.assets}
        return [self.slot_dict(filled.get(name), name, site.id) for name in slot_ids(bundle)]

    # --- writes -------------------------------------------------------------------------------

    def _check_ref(self, site: Site, kind: str, ref: str) -> str:
        """The slot kind to store: the ref must name this project's upload or this tenant's offering."""
        ident = _as_uuid(ref)
        if kind == "upload":
            asset = (
                self.db.execute(
                    select(SiteAsset).where(
                        SiteAsset.id == ident,
                        SiteAsset.tenant_id == self.tenant_id,
                        SiteAsset.site_id == site.id,
                        SiteAsset.source.in_(
                            (AssetSource.UPLOAD, AssetSource.GENERATED, AssetSource.STOCK)
                        ),
                    )
                ).scalar_one_or_none()
                if ident
                else None
            )
            if asset is None:
                raise upload_not_found()
            return (
                "generated" if asset.source == AssetSource.GENERATED else "upload"
            )  # stock: upload
        offering = (
            self.db.execute(
                select(Offering).where(
                    Offering.id == ident,
                    Offering.tenant_id == self.tenant_id,
                    Offering.status == OfferingStatus.ACTIVE,
                )
            ).scalar_one_or_none()
            if ident
            else None
        )
        if offering is None:
            raise offering_not_found()
        if self._url_for("offering", ref, site.id) is None:
            raise SiteError(
                422,
                "offering_has_no_image",
                "That product or service has no photo yet. Add one in your catalog first.",
            )
        return "offering"

    def set_slot(self, site_id: UUID, name: str, kind: str, ref: str, alt: str) -> dict:
        from app.site_builder import ledger

        ledger.lock_tenant(self.db, self.tenant_id, "jobs")
        site = self.chat.sites.get(self.tenant_id, site_id, for_update=True)
        head = self.head_bundle(site)
        if head is None or name not in slot_ids(head[1]):
            raise slot_not_found()
        self.chat.require_idle(site.id)
        stored_kind = self._check_ref(site, kind, ref)
        version, bundle = head
        patched, saved = write_slot(
            self.chat.sites,
            site,
            version,
            bundle,
            name,
            stored_kind,
            ref,
            alt,
            user_id=self.chat.user.id,
        )
        self.db.commit()
        filled = next(s for s in patched.assets if s.slot == name)
        return {
            "slot": self.slot_dict(filled, name, site.id),
            "version": {"id": str(saved.id), "version_no": saved.version_no},
        }

    # --- uploads ------------------------------------------------------------------------------

    def upload(self, site_id: UUID, data: bytes) -> dict:
        site = self.chat.sites.get(self.tenant_id, site_id)
        limit = settings.SITE_UPLOAD_MAX_MB * 1024 * 1024
        if len(data) > limit:
            raise SiteError(
                413,
                "file_too_large",
                f"That picture is too big. The limit is {settings.SITE_UPLOAD_MAX_MB} MB.",
            )
        try:
            with Image.open(io.BytesIO(data)) as probe:
                fmt, width, height = probe.format, probe.width, probe.height
                probe.verify()
        except Exception:  # noqa: BLE001 - anything unreadable is not a picture
            fmt = None
        if fmt not in CONTENT_TYPES:
            raise SiteError(
                415,
                "unsupported_media_type",
                "Upload a JPEG, PNG or WebP picture.",
            )
        if width > MAX_DIMENSION or height > MAX_DIMENSION:
            raise SiteError(
                422,
                "image_too_large_dimensions",
                f"That picture is larger than {MAX_DIMENSION} pixels on a side. Resize it and try again.",
            )
        # Serialise one project's uploads so two at once cannot both pass the count (Postgres).
        from app.site_builder import ledger

        ledger.lock_tenant(self.db, self.tenant_id, f"uploads:{site.id}")
        used = self.db.scalar(
            select(func.count())
            .select_from(SiteAsset)
            .where(
                SiteAsset.site_id == site.id,
                SiteAsset.tenant_id == self.tenant_id,
                SiteAsset.source == AssetSource.UPLOAD,
            )
        )
        if used >= settings.SITE_UPLOAD_MAX_PER_PROJECT:
            raise SiteError(
                409,
                "upload_limit_reached",
                "This website has reached its picture upload limit. Remove one you no longer use.",
                limit=settings.SITE_UPLOAD_MAX_PER_PROJECT,
            )
        info, error = cloudinary_manager.upload_site_image(data, self.tenant_id, site.id)
        if info is None or not info.get("url"):
            logger.warning("site upload failed for site {}: {}", site.id, error)
            raise SiteError(
                503, "uploads_unavailable", "Picture upload is not available right now. Try again."
            )
        asset = SiteAsset(
            site_id=site.id,
            tenant_id=self.tenant_id,
            source=AssetSource.UPLOAD,
            url=info["url"],
            cloudinary_public_id=info.get("public_id"),
            width=info.get("width") or width,
            height=info.get("height") or height,
            bytes=info.get("bytes") or len(data),
        )
        self.db.add(asset)
        self.db.flush()
        out = {
            "id": str(asset.id),
            "url": asset.url,
            "content_type": CONTENT_TYPES[fmt],  # what was sent; the stored copy is a JPEG
            "width": asset.width,
            "height": asset.height,
            "bytes": asset.bytes,
        }
        self.db.commit()
        return out
