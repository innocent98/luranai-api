"""Putting the owner's own pictures (attached in the chat) into picture spaces of the site (stream Q10).

The model decides which picture goes where with `@@slot id=hero-photo alt="..." use=image-2` (see
`prompts/images.py`); it never writes an address. This step does the rest, after the model has answered and
BEFORE any AI picture or stock photo is considered (those only fill spaces that are still empty):

* the picture is saved as an owner upload of the project (the same asset the Pictures panel makes), from the
  cleaned copy kept in `site_chat_attachments`, through the site image uploader;
* the space is filled with that asset (`SlotFilled(kind="upload")`), as a new head version like any slot write;
* what really happened is said in a sentence after the model's reply. The model is not trusted to say it: a
  space it named may not exist, and an upload can fail.

It never raises: a picture that cannot be placed is reported in the note and the build or edit goes on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID, uuid4

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import AssetSource, SiteAsset
from app.db.models.site_chat import SiteChatAttachment
from app.site_builder.bundle.model import Bundle, OpSetSlot, Patch, Slot, SlotFilled
from app.site_builder.bundle.patch import PatchError, apply_patch
from app.site_builder.chat.attachments import ModelImage
from app.utils.cloudinary_client import cloudinary_manager

UPLOAD_FAILED = "upload_failed"
LIMIT_REACHED = "limit"


@dataclass
class Placed:
    bundle: Bundle
    ops: list[OpSetSlot] = field(default_factory=list)  # to re-apply if the head moved (edits)
    slots: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)  # slot -> reason

    def note(self) -> str:
        """One or two plain sentences about what was done with the owner's pictures ('' when none was
        asked for)."""
        parts: list[str] = []
        if self.slots:
            names = _names(self.slots)
            many = len(self.slots) > 1
            parts.append(f"I put your picture{'s' if many else ''} in the {names}.")
        if self.failed:
            reasons = set(self.failed.values())
            if reasons == {LIMIT_REACHED}:
                why = "this website has reached its picture upload limit"
            elif UPLOAD_FAILED in reasons:
                why = "picture upload is not available right now"
            else:
                why = "I could not find the picture space"
            count = len(self.failed)
            parts.append(
                f"I could not place {count} picture{'s' if count > 1 else ''} ({why}). "
                "You can add it with the Pictures button."
            )
        return " ".join(parts)


def _names(slots: list[str]) -> str:
    shown = [s.replace("-", " ") for s in slots[:4]]
    more = f" and {len(slots) - 4} more" if len(slots) > 4 else ""
    return ", ".join(shown[:-1]) + (" and " if len(shown) > 1 else "") + shown[-1] + more


def _upload_count(db: Session, tenant_id: UUID, site_id: UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(SiteAsset)
            .where(
                SiteAsset.site_id == site_id,
                SiteAsset.tenant_id == tenant_id,
                SiteAsset.source == AssetSource.UPLOAD,
            )
        )
        or 0
    )


def place_owner_images(
    db: Session,
    *,
    tenant_id: UUID,
    site_id: UUID,
    bundle: Bundle,
    requests: dict[str, int],
    images: list[ModelImage],
) -> Placed:
    """Fill the spaces the model tied to a picture. `requests` maps slot id -> the picture's number."""
    out = Placed(bundle)
    if not requests or not images:
        return out
    by_number = {image.number: image for image in images}
    slots = {s.slot: s for s in bundle.assets}
    assets: dict[UUID, SiteAsset] = {}  # one asset per picture, reused when it fills several spaces
    uploads = _upload_count(db, tenant_id, site_id)
    for name, number in requests.items():
        slot, image = slots.get(name), by_number.get(number)
        if slot is None or image is None:
            continue  # a space or a picture that does not exist: nothing to say about it
        asset = assets.get(image.attachment_id)
        if asset is None:
            if uploads >= settings.SITE_UPLOAD_MAX_PER_PROJECT:
                out.failed[name] = LIMIT_REACHED
                continue
            asset = _promote(db, tenant_id, site_id, image, slot.alt)
            if asset is None:
                out.failed[name] = UPLOAD_FAILED
                continue
            assets[image.attachment_id] = asset
            uploads += 1
        out.ops.append(
            OpSetSlot(
                op="set_slot",
                slot=Slot(
                    slot=name,
                    alt=slot.alt or "A picture from the owner",
                    source=SlotFilled(kind="upload", ref=str(asset.id)),
                ),
            )
        )
        out.slots.append(name)
    if not out.ops:
        return out
    try:
        out.bundle = apply_patch(bundle, Patch(base_version=uuid4(), ops=list(out.ops)))
    except PatchError as err:
        logger.warning("owner pictures could not be written into the bundle: {}", err.code)
        for name in out.slots:
            out.failed[name] = UPLOAD_FAILED
        out.slots.clear()
        out.ops.clear()
        return out
    db.flush()
    return out


def _promote(
    db: Session, tenant_id: UUID, site_id: UUID, image: ModelImage, alt: str
) -> SiteAsset | None:
    """The attached picture as an owner upload of the site (None when it cannot be saved)."""
    row = db.execute(
        select(SiteChatAttachment).where(
            SiteChatAttachment.id == image.attachment_id,
            SiteChatAttachment.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    info, error = cloudinary_manager.upload_site_image(row.data, tenant_id, site_id)
    if info is None or not info.get("url"):
        logger.warning("owner picture for site {} was not saved: {}", site_id, error)
        return None
    asset = SiteAsset(
        id=uuid4(),
        site_id=site_id,
        tenant_id=tenant_id,
        source=AssetSource.UPLOAD,
        url=info["url"],
        cloudinary_public_id=info.get("public_id"),
        alt=(alt or None) and alt[:300],
        width=info.get("width") or row.width,
        height=info.get("height") or row.height,
        bytes=info.get("bytes") or row.size,
    )
    db.add(asset)
    db.flush()
    return asset
