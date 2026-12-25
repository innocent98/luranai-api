"""Pictures the owner attaches in the chat (stream Q10): the builder AI looks at them.

Two uses, decided by the model from the owner's words (see `engine/prompts/images.py`): a REFERENCE to
rebuild (a UI screenshot, a Figma export) or CONTENT to place on the site (their photo, logo, product).

The pictures are PRIVATE. A screenshot of somebody else's website or an unreleased design must not sit on a
public URL, so the cleaned bytes are stored in our own database (`site_chat_attachments.data`) and served only
through the authenticated API. A picture the model decides to place on the site is promoted to an owner upload
(`engine/owner_images.py`), the same way a picture put in a slot by hand is.

What `clean_image` does to every file, whatever it claims to be:

* the type is decided by the first bytes (JPEG, PNG or WebP). SVG, HTML, GIF, PDF and anything else are
  refused with 415, and the declared content type or file name is never consulted;
* the pixel count is checked BEFORE decoding (a small file can expand into a huge bitmap);
* the picture is decoded and written again, so EXIF (camera, GPS position, owner name), ICC profiles, comments
  and any appended bytes are gone; the camera's orientation is applied first so it still looks right;
* only the first frame of an animation is kept, and the longest edge is capped (`SITE_CHAT_IMAGE_STORE_EDGE`).
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from loguru import logger
from PIL import Image, ImageOps
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site_chat import SiteChatAttachment
from app.site_builder import ledger
from app.site_builder.errors import SiteError

ALLOWED_TYPES = ("image/jpeg", "image/png", "image/webp")
MAX_DIMENSION = 6000  # a side, as for picture uploads into slots
MAX_PIXELS = 25_000_000  # 5000 x 5000; a 4K screen is 8.3 million
JPEG_QUALITY = 88
API_PATH = "/api/v1/chat-attachments"


def disabled() -> SiteError:
    return SiteError(
        403, "chat_images_disabled", "Attaching pictures to a message is switched off for now."
    )


def attachment_not_found() -> SiteError:
    return SiteError(404, "attachment_not_found", "That picture was not found.")


def unsupported() -> SiteError:
    return SiteError(415, "unsupported_media_type", "Attach a JPEG, PNG or WebP picture.")


def too_big() -> SiteError:
    return SiteError(
        413,
        "file_too_large",
        f"That picture is too big. The limit is {settings.SITE_CHAT_IMAGE_MAX_MB} MB.",
    )


def sniff(data: bytes) -> str | None:
    """The type from the first bytes alone; None for anything that is not a JPEG, PNG or WebP."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True)
class CleanImage:
    content_type: str
    data: bytes
    width: int
    height: int


def _has_transparency(image: Image.Image) -> bool:
    if image.mode in ("RGBA", "LA"):
        low, _high = image.getchannel("A").getextrema()
        return low < 255
    return image.mode == "P" and "transparency" in image.info


def clean_image(data: bytes) -> CleanImage:
    """Validate and rewrite one picture (see the module note). Raises `SiteError` for a file that is too
    big, not a JPEG/PNG/WebP, unreadable, or larger than the pixel limits."""
    if len(data) > settings.SITE_CHAT_IMAGE_MAX_MB * 1024 * 1024:
        raise too_big()
    claimed = sniff(data)
    if claimed is None:
        raise unsupported()
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt, (width, height) = probe.format, probe.size
            if {
                "JPEG": "image/jpeg",
                "MPO": "image/jpeg",
                "PNG": "image/png",
                "WEBP": "image/webp",
            }.get(fmt) != claimed:
                raise unsupported()
            if width > MAX_DIMENSION or height > MAX_DIMENSION or width * height > MAX_PIXELS:
                raise SiteError(
                    422,
                    "image_too_large_dimensions",
                    f"That picture is larger than {MAX_DIMENSION} pixels on a side. "
                    "Resize it and try again.",
                )
            probe.seek(0)  # an animation: the first frame only
            image = ImageOps.exif_transpose(probe)
            image.load()  # decodes fully: a truncated or corrupt file fails here, not later
            edge = max(1, settings.SITE_CHAT_IMAGE_STORE_EDGE)
            if max(image.size) > edge:
                image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            transparent = _has_transparency(image)
            image.info.clear()  # comments, ICC profiles and the like never reach the stored copy
            out = io.BytesIO()
            if transparent:  # a logo with a see-through background keeps it
                image.convert("RGBA").save(out, format="PNG", optimize=True)
                content_type = "image/png"
            else:
                flat = image.convert("RGBA") if image.mode in ("P", "LA", "RGBA") else image
                if flat.mode == "RGBA":
                    base = Image.new("RGB", flat.size, (255, 255, 255))
                    base.paste(flat, mask=flat.getchannel("A"))
                    flat = base
                flat.convert("RGB").save(
                    out, format="JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True
                )
                content_type = "image/jpeg"
            return CleanImage(content_type, out.getvalue(), image.width, image.height)
    except SiteError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, EOFError):
        raise unsupported() from None


def for_model(row_data: bytes, content_type: str) -> tuple[str, bytes, int, int]:
    """The picture as the model gets it: the stored copy, shrunk when its longest edge is over
    `SITE_CHAT_IMAGE_MODEL_EDGE` (the model reads at most about that and would only bill the pixels).
    """
    edge = max(1, settings.SITE_CHAT_IMAGE_MODEL_EDGE)
    with Image.open(io.BytesIO(row_data)) as image:
        image.load()
        if max(image.size) <= edge:
            return content_type, row_data, image.width, image.height
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        if content_type == "image/png":
            image.save(out, format="PNG", optimize=True)
        else:
            image.convert("RGB").save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        return content_type, out.getvalue(), image.width, image.height


def attachment_url(attachment_id: UUID | str) -> str:
    return f"{API_PATH}/{attachment_id}/content"


def attachment_dict(row: SiteChatAttachment) -> dict:
    return {
        "id": str(row.id),
        "url": attachment_url(row.id),
        "content_type": row.content_type,
        "width": row.width,
        "height": row.height,
        "bytes": row.size,
    }


def limits() -> dict:
    """What the composer needs to check a picture before it is sent (`GET /credits` -> `chat_images`)."""
    return {
        "enabled": bool(settings.SITE_CHAT_IMAGES_ENABLED),
        "max_per_message": settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE,
        "max_mb": settings.SITE_CHAT_IMAGE_MAX_MB,
        "types": list(ALLOWED_TYPES),
    }


@dataclass(frozen=True)
class ModelImage:
    """One picture ready for a model call. `number` is the 1-based label the prompt uses ("Image 2")."""

    number: int
    attachment_id: UUID
    media_type: str
    data: bytes
    width: int
    height: int
    earlier: bool = (
        False  # from the owner's previous message (it asked a question and got no change)
    )

    def b64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")

    def tokens(self) -> int:
        """What the model bills for it: one token per 28x28 patch."""
        return -(-self.width // 28) * -(-self.height // 28)


class AttachmentService:
    def __init__(self, db: Session, tenant_id: UUID, user_id: UUID | None) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id

    # --- upload / read / remove ---------------------------------------------------------------

    def upload(self, data: bytes) -> dict:
        if not settings.SITE_CHAT_IMAGES_ENABLED:
            raise disabled()
        self.sweep_orphans()
        ledger.lock_tenant(
            self.db, self.tenant_id, "chat-attachments"
        )  # the count below and the insert are one step
        held = self.db.scalar(
            select(func.count())
            .select_from(SiteChatAttachment)
            .where(SiteChatAttachment.tenant_id == self.tenant_id)
        )
        if held >= settings.SITE_CHAT_IMAGES_MAX_PER_TENANT:
            raise SiteError(
                409,
                "attachment_limit_reached",
                "You have reached the limit of pictures kept in your chats.",
                limit=settings.SITE_CHAT_IMAGES_MAX_PER_TENANT,
            )
        clean = clean_image(data)
        row = SiteChatAttachment(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            content_type=clean.content_type,
            width=clean.width,
            height=clean.height,
            size=len(clean.data),
            data=clean.data,
        )
        self.db.add(row)
        self.db.flush()
        out = attachment_dict(row)
        self.db.commit()
        return out

    def get(self, attachment_id: UUID, *, with_data: bool = False) -> SiteChatAttachment:
        stmt = select(SiteChatAttachment).where(
            SiteChatAttachment.id == attachment_id, SiteChatAttachment.tenant_id == self.tenant_id
        )
        row = self.db.execute(stmt).scalar_one_or_none()
        if row is None:
            raise attachment_not_found()
        if with_data:
            _ = row.data  # loads the deferred column
        return row

    def delete(self, attachment_id: UUID) -> None:
        row = self.get(attachment_id)
        if row.message_id is not None:
            raise SiteError(409, "attachment_in_use", "That picture was already sent in a message.")
        self.db.delete(row)
        self.db.commit()

    # --- sending ------------------------------------------------------------------------------

    def claim(self, ids: list[UUID]) -> list[SiteChatAttachment]:
        """The unsent pictures a message names, in the order given. 422 when there are too many, one is
        missing or belongs to someone else (the same answer), or was already sent."""
        unique = list(dict.fromkeys(ids))
        if not unique:
            return []
        if not settings.SITE_CHAT_IMAGES_ENABLED:
            raise disabled()
        if len(unique) > settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE:
            raise SiteError(
                422,
                "too_many_attachments",
                f"You can attach up to {settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE} pictures to one message.",
                limit=settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE,
            )
        rows = {
            r.id: r
            for r in self.db.execute(
                select(SiteChatAttachment)
                .where(
                    SiteChatAttachment.id.in_(unique),
                    SiteChatAttachment.tenant_id == self.tenant_id,
                )
                .with_for_update()  # two messages racing for one picture: the second waits, then sees it used
            ).scalars()
        }
        out: list[SiteChatAttachment] = []
        for ident in unique:
            row = rows.get(ident)
            if row is None:
                raise attachment_not_found()
            if row.message_id is not None:
                raise SiteError(
                    422, "attachment_already_used", "That picture was already sent in a message."
                )
            out.append(row)
        return out

    @staticmethod
    def link(rows: list[SiteChatAttachment], site_id: UUID, message_id: UUID) -> None:
        for row in rows:
            row.site_id = site_id
            row.message_id = message_id

    def by_message(self, message_ids: list[UUID]) -> dict[UUID, list[dict]]:
        """The pictures of each message (metadata only: the bytes stay in the database)."""
        out: dict[UUID, list[dict]] = {}
        if not message_ids:
            return out
        for row in self.db.execute(
            select(SiteChatAttachment)
            .where(
                SiteChatAttachment.message_id.in_(message_ids),
                SiteChatAttachment.tenant_id == self.tenant_id,
            )
            .order_by(SiteChatAttachment.created_at, SiteChatAttachment.id)
        ).scalars():
            out.setdefault(row.message_id, []).append(attachment_dict(row))
        return out

    # --- clean-up -----------------------------------------------------------------------------

    def sweep_orphans(self) -> int:
        """Delete this tenant's pictures that were uploaded but never sent."""
        return purge_orphans(self.db, tenant_id=self.tenant_id)


def purge_orphans(db: Session, *, tenant_id: UUID | None = None) -> int:
    """Delete unsent pictures older than `SITE_CHAT_IMAGE_ORPHAN_HOURS` (one tenant, or all of them for
    the daily sweep). Returns how many. Does not commit; the caller does."""
    cutoff = datetime.now(UTC) - timedelta(hours=settings.SITE_CHAT_IMAGE_ORPHAN_HOURS)
    stmt = delete(SiteChatAttachment).where(
        SiteChatAttachment.message_id.is_(None), SiteChatAttachment.created_at < cutoff
    )
    if tenant_id is not None:
        stmt = stmt.where(SiteChatAttachment.tenant_id == tenant_id)
    removed = db.execute(stmt).rowcount or 0
    if removed and tenant_id is None:
        logger.info("chat pictures: removed {} unsent pictures", removed)
    return removed


def load_for_model(
    db: Session, tenant_id: UUID, ids: list[UUID], *, earlier: list[UUID] | None = None
) -> list[ModelImage]:
    """The pictures of a job, tenant-scoped, as the model gets them (numbered from 1: this message's pictures
    first, then `earlier` ones). A picture that was removed is skipped; one that cannot be read is skipped and
    logged, so a bad file never fails the job."""
    wanted = [(i, False) for i in dict.fromkeys(ids)] + [
        (i, True) for i in dict.fromkeys(earlier or []) if i not in ids
    ]
    if not wanted:
        return []
    rows = {
        r.id: r
        for r in db.execute(
            select(SiteChatAttachment).where(
                SiteChatAttachment.id.in_([i for i, _ in wanted]),
                SiteChatAttachment.tenant_id == tenant_id,
            )
        ).scalars()
    }
    images: list[ModelImage] = []
    for ident, was_earlier in wanted:
        row = rows.get(ident)
        if row is None:
            continue
        try:
            media_type, data, width, height = for_model(row.data, row.content_type)
        except Exception:  # noqa: BLE001 - one unreadable file must not stop the build
            logger.warning("chat picture {} could not be read for the model", ident)
            continue
        images.append(
            ModelImage(len(images) + 1, ident, media_type, data, width, height, was_earlier)
        )
        if len(images) >= settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE:
            break
    return images
