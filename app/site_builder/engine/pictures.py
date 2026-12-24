"""Pictures painted while a site is built (stream Q2).

After the model has written the site and before the first version is saved, `paint_build_pictures` fills
the site's key picture slots (the hero first, then the main sections in page order) with AI pictures, so the
owner's first look is a site with real pictures instead of placeholders.

Rules, in the order they bite:

* Off when `SITE_AI_IMAGES_ENABLED` is false, or the plan has no pictures (`max_site_ai_images_per_month`
  is 0: Free), or the picture provider is not configured. A site then keeps its empty slots, and the
  renderer draws designed fallback art in them (never an empty box).
* Only slots that are still empty are painted, so a picture the owner chose (an upload, an Offerings photo)
  is never replaced. Slots that would show a PERSON or a brand mark (team, founder, avatar, testimonial,
  logo) are left empty on purpose: an invented face is a made-up person, and the claim-grounding rule
  forbids inventing customers and staff. They keep the fallback art until the owner uploads a real photo.
* How many: at most `SITE_AI_BUILD_IMAGES_MAX` per build, at most half of the plan's monthly pictures (at
  least one), at most what is left of this month's pictures, and only what the credit allowance can pay for
  after the build's own cost. Nothing is started that the customer could not be charged for.
* Each picture that is made becomes an `image` job row on the ledger (succeeded, its cost recorded), so it
  counts against the monthly picture cap and costs `ceil(cost / SITE_CREDIT_USD)` credits like a picture
  made from the editor. A picture that fails is simply not made, not charged and not recorded as a job.
* A failure here never fails the build: every error leaves the slot empty and the build goes on.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait as wait_futures
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from loguru import logger
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import (
    AssetSource,
    SiteAsset,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
)
from app.services.entitlements import Entitlements, get_entitlements_for_tenant_id
from app.site_builder import usage
from app.site_builder.bundle.model import (
    Bundle,
    OpSetSlot,
    Patch,
    Slot,
    SlotFilled,
    SlotNone,
)
from app.site_builder.bundle.patch import PatchError, apply_patch
from app.site_builder.chat.images import GeneratedImage, ImageError, get_image_client
from app.site_builder.engine.calls import Run
from app.site_builder.engine.credits import credits_for_usd
from app.site_builder.engine.types import Brief
from app.utils.cloudinary_client import cloudinary_manager

# A picture takes up to this long (the provider call times out at 90 s, then the upload): a build with less
# time left than this does not start one.
PICTURE_SECONDS = 100
# Slot names and descriptions that mean a person or a brand mark: never painted (see the module doc).
_PEOPLE = (
    "team",
    "staff",
    "founder",
    "owner",
    "avatar",
    "headshot",
    "portrait",
    "testimonial",
    "customer",
    "client",
    "author",
    "speaker",
    "logo",
    "icon",
    "favicon",
    "badge",
)
_STYLE = (
    "Professional website photograph, natural light, shallow depth of field, rich but realistic colour, "
    "no text, no letters, no logos, no watermark, no people's faces in focus."
)


@dataclass
class PictureReport:
    """What the pass did, for the log and the tests."""

    made: int = 0
    cost_usd: Decimal = Decimal("0")
    credits: int = 0
    slots: list[str] = field(default_factory=list)
    skipped: str | None = None  # why nothing was tried, if so


def is_person_or_mark(slot: Slot) -> bool:
    text = f"{slot.slot} {slot.alt}".lower().replace("-", " ")
    words = {w.strip(".,;:!?()\"'") for w in text.split()}
    words |= {w[:-1] for w in words if w.endswith("s")}  # team-members -> member, owners -> owner
    return any(w in words for w in _PEOPLE)


def picture_prompt(alt: str, brief: Brief) -> str:
    """The prompt for one slot: what the picture shows (the alt text the model wrote), for which
    business, and the house style. The business details are the owner's own words from the brief."""
    business = brief.business or {}
    about = business.get("name") or ""
    industry = business.get("industry") or ""
    context = ", ".join(x for x in (about, industry) if x)
    lead = f"{alt.strip()}." if alt.strip() else "A welcoming photograph for a business website."
    return f"{lead} For the website of {context}. {_STYLE}" if context else f"{lead} {_STYLE}"


def _locations(bundle: Bundle) -> dict[str, int]:
    """Slot name -> index of the first page section that uses it (the home page first), for ordering.
    Slots used only in the header or footer, or not at all in a section, are left out."""
    import re

    mark = re.compile(r"""data-slot\s*=\s*["']([a-z][a-z0-9-]{1,40})["']""")
    pages = sorted(bundle.pages, key=lambda p: (p.path != "/", 0))
    where: dict[str, int] = {}
    index = 0
    for page in pages:
        for section in page.sections:
            for name in mark.findall(section.html):
                where.setdefault(name, index)
            index += 1
    return where


def pick_slots(bundle: Bundle, limit: int) -> list[Slot]:
    """The empty slots to paint, best first: a hero, then page order. At most `limit`."""
    where = _locations(bundle)
    empty = [
        s
        for s in bundle.assets
        if isinstance(s.source, SlotNone) and s.slot in where and not is_person_or_mark(s)
    ]
    empty.sort(key=lambda s: (0 if "hero" in s.slot else 1, where[s.slot]))
    return empty[: max(limit, 0)]


def per_build_limit(plan_limit: int | None) -> int:
    """How many pictures one build may make on a plan with `plan_limit` pictures a month (None =
    unlimited): the configured maximum, but never more than half the month's pictures, at least one.
    """
    most = max(settings.SITE_AI_BUILD_IMAGES_MAX, 0)
    if plan_limit is None:
        return most
    if plan_limit <= 0:
        return 0
    return min(most, max(plan_limit // 2, 1))


def credits_per_picture() -> int:
    return max(credits_for_usd(float(settings.SITE_AI_IMAGE_COST_USD)), 1)


def affordable(
    db: Session,
    tenant_id: UUID,
    entitlements: Entitlements,
    build_usd: float,
    wanted: int,
) -> int:
    """How many of `wanted` pictures the plan and the credit allowance can take now. The build's own cost
    so far is counted as spent (the build row is still running, so the ledger does not hold it yet).
    """
    plan_limit = entitlements.limit("site_ai_images")
    if plan_limit is not None:
        used = usage.count_jobs(db, tenant_id, SiteJobKind.IMAGE)
        wanted = min(wanted, max(plan_limit - used, 0))
    allowance = entitlements.limit("site_credits")
    if allowance is not None:
        spent = usage.credits_spent(db, tenant_id) + credits_for_usd(build_usd)
        wanted = min(wanted, max(allowance - spent, 0) // credits_per_picture())
    return max(wanted, 0)


def _make_one(slot: Slot, prompt: str, tenant_id: UUID, site_id: UUID):
    """Provider call and upload for one slot (a worker thread: no database here). Returns
    `(slot, image, upload_info)` or None when the picture could not be made."""
    started = time.monotonic()
    try:
        image: GeneratedImage = get_image_client().generate(prompt)
        info, error = cloudinary_manager.upload_site_image(
            image.data, tenant_id, site_id, generated=True
        )
    except ImageError as err:
        logger.warning("build picture for slot {} not made: {}", slot.slot, err.code)
        return None
    except Exception:  # noqa: BLE001 - one picture must never take the build down
        logger.exception("build picture for slot {} crashed", slot.slot)
        return None
    if info is None or not info.get("url"):
        logger.warning("build picture for slot {} not stored: {}", slot.slot, error)
        return None
    return slot, image, info, int((time.monotonic() - started) * 1000)


def paint_build_pictures(
    db: Session,
    *,
    tenant_id: UUID,
    site_id: UUID,
    user_id: UUID | None,
    bundle: Bundle,
    brief: Brief,
    run: Run,
    build_job_id: UUID | None = None,
    entitlements: Entitlements | None = None,
) -> tuple[Bundle, PictureReport]:
    """The bundle with its key pictures filled, and what was done. Never raises; on any trouble it returns
    the bundle it was given (or with the pictures that did get made)."""
    report = PictureReport()
    try:
        return _paint(
            db,
            tenant_id,
            site_id,
            user_id,
            bundle,
            brief,
            run,
            build_job_id,
            entitlements,
            report,
        )
    except Exception:  # noqa: BLE001 - the build is worth more than its pictures
        logger.exception("build pictures for site {} failed", site_id)
        report.skipped = "error"
        return bundle, report


def _paint(
    db: Session,
    tenant_id: UUID,
    site_id: UUID,
    user_id: UUID | None,
    bundle: Bundle,
    brief: Brief,
    run: Run,
    build_job_id: UUID | None,
    entitlements: Entitlements | None,
    report: PictureReport,
) -> tuple[Bundle, PictureReport]:
    if not settings.SITE_AI_IMAGES_ENABLED:
        report.skipped = "disabled"
        return bundle, report
    if settings.SITE_AI_IMAGE_PROVIDER != "openai":
        report.skipped = "no_provider"
        return bundle, report
    entitlements = entitlements or get_entitlements_for_tenant_id(db, tenant_id)
    if entitlements is None:
        report.skipped = "no_plan"
        return bundle, report
    cap = per_build_limit(entitlements.limit("site_ai_images"))
    chosen = pick_slots(bundle, cap)
    if not chosen:
        report.skipped = "no_slots" if cap else "plan_has_no_pictures"
        return bundle, report
    count = affordable(db, tenant_id, entitlements, run.usd, len(chosen))
    if count < len(chosen):
        report.skipped = "allowance" if count == 0 else None
    chosen = chosen[:count]
    if not chosen:
        return bundle, report
    from app.site_builder import jobs as legacy

    left = legacy._generation_deadline() - run.seconds()
    if left < PICTURE_SECONDS:
        report.skipped = "no_time"
        return bundle, report
    budget = min(float(settings.SITE_AI_BUILD_IMAGES_TIME_BUDGET_S), left - 5)

    made = _generate_all(chosen, brief, tenant_id, site_id, budget)
    if not made:
        report.skipped = report.skipped or "provider_failed"
        return bundle, report

    ops: list[OpSetSlot] = []
    for slot, image, info, latency_ms in made:
        asset = SiteAsset(
            site_id=site_id,
            tenant_id=tenant_id,
            source=AssetSource.GENERATED,
            url=info["url"],
            cloudinary_public_id=info.get("public_id"),
            alt=slot.alt,
            width=info.get("width"),
            height=info.get("height"),
            bytes=info.get("bytes"),
        )
        db.add(asset)
        db.flush()
        ops.append(
            OpSetSlot(
                op="set_slot",
                slot=Slot(
                    slot=slot.slot,
                    alt=slot.alt,
                    source=SlotFilled(kind="generated", ref=str(asset.id)),
                ),
            )
        )
        _record_job(
            db, tenant_id, site_id, user_id, image, slot.slot, latency_ms, build_job_id, report
        )
        report.slots.append(slot.slot)
    report.made = len(made)
    try:
        patched = apply_patch(bundle, Patch(base_version=uuid4(), ops=ops))
    except PatchError as err:
        # Should not happen (the slots exist and the refs are ours); keep the build without pictures.
        logger.warning("build pictures could not be written into the bundle: {}", err.code)
        raise
    db.flush()
    logger.info(
        "site {} build pictures: made={} cost_usd={} slots={}",
        site_id,
        report.made,
        report.cost_usd,
        report.slots,
    )
    return patched, report


def _generate_all(
    chosen: list[Slot], brief: Brief, tenant_id: UUID, site_id: UUID, budget: float
) -> list[tuple[Slot, GeneratedImage, dict[str, Any], int]]:
    """Make the pictures a few at a time; whatever is not done within `budget` seconds is dropped."""
    workers = max(1, min(settings.SITE_AI_BUILD_IMAGE_WORKERS, len(chosen)))
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="site-build-image")
    try:
        futures = [
            pool.submit(_make_one, s, picture_prompt(s.alt, brief), tenant_id, site_id)
            for s in chosen
        ]
        done, _late = wait_futures(futures, timeout=budget)
        results = [f.result() for f in futures if f in done]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    order = {s.slot: i for i, s in enumerate(chosen)}
    return sorted((r for r in results if r), key=lambda r: order[r[0].slot])


def _record_job(
    db: Session,
    tenant_id: UUID,
    site_id: UUID,
    user_id: UUID | None,
    image: GeneratedImage,
    slot: str,
    latency_ms: int,
    build_job_id: UUID | None,
    report: PictureReport,
) -> None:
    """One succeeded `image` row per picture: it counts against the monthly cap and the credits, and its
    provider cost is on the ledger."""
    now = datetime.now(UTC)
    spent = credits_for_usd(float(image.cost_usd))
    job = SiteGenerationJob(
        tenant_id=tenant_id,
        site_id=site_id,
        kind=SiteJobKind.IMAGE,
        status=SiteJobStatus.SUCCEEDED,
        requested_by_user_id=user_id,
        request={
            "auto": "build",
            "slot": slot,
            "build_job_id": str(build_job_id) if build_job_id else None,
            "credits": {"reserved": 0, "spent": spent, "unit_usd": settings.SITE_CREDIT_USD},
        },
        provider=image.provider,
        model=image.model,
        input_tokens=0,
        output_tokens=0,
        reasoning_tokens=0,
        cost_usd=image.cost_usd,
        latency_ms=latency_ms,
        started_at=now,
        finished_at=now,
        attempts=1,
    )
    db.add(job)
    report.cost_usd += Decimal(str(image.cost_usd))
    report.credits += spent
