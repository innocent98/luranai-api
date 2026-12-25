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
* Each picture that is delivered becomes an `image` job row on the ledger (succeeded, its cost recorded), so it
  counts against the monthly picture cap and costs `ceil(cost / SITE_CREDIT_USD)` credits like a picture
  made from the editor. A picture the provider never made is not charged and not recorded. One that the
  provider made (and billed) but that is not delivered (the upload failed, it came too late, or a concurrent
  build took the last allowance) is a FAILED `image` row: free for the customer, its cost kept for our report.
* The rows share the build's transaction, so a build that fails after its pictures leaves no row behind: the
  pictures' provider cost (`Run.picture_usd`) is then added to the failed build's own recorded cost.
* The allowance is checked twice: before the provider is called, and again under the tenant lock right
  before the rows are written (two builds of one tenant cannot both take the last pictures or credits).
* A failure here never fails the build: every error leaves the slot empty and the build goes on.

An EDIT paints too (`paint_edit_pictures`, stream Q8): the empty slots the edit added or re-described, or every
empty slot when the owner's message is about pictures, within `SITE_AI_EDIT_IMAGES_MAX`, with the same rules
and safeguards. An edit can also ask for free stock photos (`@@slot ... stock="search words"`): those are
downloaded, stored as `stock` assets with the photographer's credit, and cost no picture and no credits.
Nothing is silent: every build and edit gets a `PictureReport` that says what was made, what was left and
why, which becomes a short note on the assistant's reply and the job's `pictures` detail.
"""

from __future__ import annotations

import re
import threading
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
from app.site_builder import ledger, stock, usage
from app.site_builder.bundle.model import (
    Bundle,
    OpSetSlot,
    Patch,
    Slot,
    SlotFilled,
    SlotNone,
)
from app.site_builder.bundle.patch import PatchError, apply_patch
from app.site_builder.chat.images import (
    PUBLIC_MESSAGES,
    GeneratedImage,
    ImageError,
    get_image_client,
)
from app.site_builder.engine.calls import Run
from app.site_builder.engine.credits import credits_for_usd
from app.site_builder.engine.credits import snapshot as credit_snapshot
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


_PICTURE_WORDS = re.compile(
    r"\b(?:images?|pictures?|photos?|photographs?|pics?|imagery|visuals?|illustrations?)\b", re.I
)
_STOCK_WORDS = re.compile(
    r"\b(?:stock|unsplash|pexels|freepik|pixabay|shutterstock|free\s+(?:images?|photos?|pictures?))\b",
    re.I,
)
_PORTFOLIO = ("photograph", "portfolio", "gallery", "artist", "studio", "film", "video", "design")


def wants_pictures(message: str) -> bool:
    return bool(_PICTURE_WORDS.search(message or ""))


def wants_stock(message: str) -> bool:
    return bool(_STOCK_WORDS.search(message or ""))


def _name(slot: str) -> str:
    return slot.replace("-", " ")


def _names(slots: list[str]) -> str:
    shown = [_name(s) for s in slots[:4]]
    more = f" and {len(slots) - 4} more" if len(slots) > 4 else ""
    return ", ".join(shown[:-1]) + (" and " if len(shown) > 1 else "") + shown[-1] + more


# What each reason says to the owner (plain words, no provider names or codes).
_WHY = {
    "plan_pictures": "this month's AI pictures on your plan are used up",
    "credits": "your credits for this month are used up",
    "plan_has_no_pictures": "your plan does not include AI pictures",
    "disabled": "AI pictures are switched off",
    "no_time": "there was no time left in this request",
    "image_not_configured": "AI pictures are not set up on our side yet",
    "image_auth": "our picture service key was refused",
    "image_org_unverified": "our picture service account still has to be approved",
    "image_model_unavailable": "the picture model is not available",
    "image_bad_request": "our picture settings were refused",
    "image_quota": "our picture service account is out of balance",
    "image_rate_limited": "the picture service is busy",
    "image_timeout": "the picture service took too long",
    "image_refused": "the picture service would not make that description",
    "image_failed": "the picture service failed",
    "upload_failed": "the picture could not be saved",
    "timed_out": "the picture was not ready in time",
    "over_allowance": "the allowance ran out while it was being made",
    "not_applied": "the picture could not be placed",
}


@dataclass
class PictureReport:
    """What the pass did, for the log, the reply note, the job detail and the tests."""

    mode: str = "build"
    made: int = 0
    cost_usd: Decimal = Decimal("0")
    credits: int = 0
    slots: list[str] = field(default_factory=list)  # slots filled with an AI picture
    stock_slots: list[str] = field(default_factory=list)  # slots filled with a free stock photo
    skipped: str | None = None  # why nothing was tried, if so
    people: list[str] = field(
        default_factory=list
    )  # slots left empty on purpose (a person or a mark)
    failed: dict[str, str] = field(
        default_factory=dict
    )  # slot -> why its picture was not delivered
    stock_failed: dict[str, str] = field(
        default_factory=dict
    )  # slot -> why its stock photo was not added
    stock_unavailable: bool = False  # stock was wanted but no key is configured
    left: int = 0  # empty slots a picture was wanted for but not tried (cap)
    ops: list[OpSetSlot] = field(
        default_factory=list
    )  # the slot writes, to re-apply on a newer head
    first_pictures: bool = False  # the first AI picture or stock photo of this site
    ai_left: int | None = (
        None  # AI pictures this plan can still make now (set when stock was asked for)
    )
    stock_providers: str = (
        ""  # the providers a stock photo came from, for the reply ("Unsplash and Pixabay")
    )

    def attempted(self) -> bool:
        return bool(
            self.slots
            or self.stock_slots
            or self.failed
            or self.stock_failed
            or self.stock_unavailable
        )

    def detail(self) -> dict[str, Any]:
        """The job's `pictures` detail: what the dashboard can show under the reply."""
        failed = [
            {"slot": slot, "code": code, "message": _WHY.get(code, code)}
            for slot, code in self.failed.items()
        ]
        failed += [
            {"slot": slot, "code": code, "message": stock.MESSAGES.get(code, code)}
            for slot, code in self.stock_failed.items()
        ]
        return {
            "generated": list(self.slots),
            "stock": list(self.stock_slots),
            "failed": failed,
            "left_empty_for_people": list(self.people),
            "not_tried": self.left,
            "reason": self.skipped,
            "stock_available": not self.stock_unavailable,
            "notice": self.first_pictures,
        }

    def _instead(self) -> str:
        """What Luran can do instead of the stock photos that were asked for: honest and specific."""
        if self.ai_left is None:
            ai = "Luran can paint AI pictures for empty spaces"
        elif self.ai_left > 0:
            ai = (
                f"I can paint AI pictures for the empty spaces instead: you can still make {self.ai_left} "
                f"this month on your plan"
            )
        else:
            ai = "I can paint AI pictures for empty spaces, but this month's allowance on your plan is used up"
        return f"{ai}, or you can upload your own photos; until then an empty space shows designed artwork."

    def note(self, brief: Brief, *, asked: bool) -> str:
        """The sentences added to the assistant's reply, truthful about what happened. A build or an edit
        that did not ask for pictures mentions only what went wrong or what was made; the stand-in notice is
        said once per site (`first_pictures`), never again."""
        parts: list[str] = []
        if self.slots:
            parts.append(
                f"I made {len(self.slots)} AI picture{'s' * (len(self.slots) > 1)} ({_names(self.slots)})."
            )
        if self.stock_slots:
            parts.append(
                f"I added {len(self.stock_slots)} free stock photo{'s' * (len(self.stock_slots) > 1)} "
                f"from {self.stock_providers or 'a free photo library'} ({_names(self.stock_slots)}); "
                "the photographers are credited on the page."
            )
        if self.stock_unavailable:
            parts.append(
                "Free stock photos from Unsplash or Pixabay are not switched on for Luran yet (the Luran "
                "team has to add a key), and I cannot browse Unsplash, Freepik or other sites myself. "
                + self._instead()
            )
        for slot, code in self.stock_failed.items():
            parts.append(
                f"I could not add a stock photo for {_name(slot)}: {stock.MESSAGES.get(code, code)}."
            )
        if self.stock_failed and not self.stock_slots and not self.stock_unavailable:
            parts.append(self._instead())
        if (
            asked
            and self.skipped == "stock_asked"
            and not (self.stock_slots or self.stock_failed or self.stock_unavailable)
        ):
            parts.append(
                "You asked for free stock photos, but I did not add any: tell me which picture space "
                "(for example the hero) and what it should show, and I will look for a free photo."
            )
        reasons: dict[str, list[str]] = {}
        for slot, code in self.failed.items():
            reasons.setdefault(code, []).append(slot)
        for code, slots in reasons.items():
            parts.append(
                f"I could not make the picture for {_names(slots)}: {_WHY.get(code, 'it failed')}. "
                "The space shows artwork until you upload a photo."
            )
        if self.people and (asked or self.attempted()):
            parts.append(
                f"I left {_names(self.people)} empty on purpose: pictures of people should be your own real photos."
            )
        if self.left and (asked or self.attempted()):
            parts.append(
                f"{self.left} more picture space{'s' * (self.left > 1)} still empty; I painted the main ones first."
            )
        if self.skipped in _WHY and not self.attempted() and asked and self.skipped != "no_slots":
            parts.append(
                f"I did not make AI pictures because {_WHY[self.skipped]}. Empty spaces show artwork until "
                "you upload your own photos."
            )
        if self.first_pictures and (self.slots or self.stock_slots):
            industry = str((brief.business or {}).get("industry") or "").lower()
            if any(word in industry for word in _PORTFOLIO):
                parts.append(
                    "One note for a portfolio site: these pictures are stand-ins, so replace them with your "
                    "own work before you publish."
                )
            else:
                parts.append(
                    "One note: these pictures are stand-ins, so replace them with your own before you "
                    "publish if visitors should see your real photos."
                )
        return " ".join(parts)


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


def edit_candidates(
    before: Bundle, after: Bundle, message: str, exclude: set[str]
) -> tuple[list[Slot], list[str]]:
    """(empty slots to paint best first, slots left empty because they are a person or a mark) for an
    edit: the slots the edit added or re-described, or every empty slot when the message is about
    pictures. Slots in `exclude` (filled by a stock photo, or whose stock photo was asked for) are left out.
    """
    where = _locations(after)
    old = {s.slot: s for s in before.assets}
    asked = wants_pictures(message)
    chosen: list[Slot] = []
    people: list[str] = []
    for slot in after.assets:
        if not isinstance(slot.source, SlotNone) or slot.slot not in where or slot.slot in exclude:
            continue
        previous = old.get(slot.slot)
        if not (asked or previous is None or previous.alt != slot.alt):
            continue
        if is_person_or_mark(slot):
            people.append(slot.slot)
        else:
            chosen.append(slot)
    chosen.sort(key=lambda s: (0 if "hero" in s.slot else 1, where[s.slot]))
    return chosen, people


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
    own_reserved: int = 0,
) -> int:
    """How many of `wanted` pictures the plan and the credit allowance can take now. Counted against the
    allowance: what the tenant has spent this month (the credits ledger and the cost ledger, whichever is
    higher), what OTHER running jobs hold in reservation (`own_reserved` is this build's own hold, which the
    build's real cost so far replaces), and that cost so far (the build row is still running, so the
    ledger does not hold it yet)."""
    plan_limit = entitlements.limit("site_ai_images")
    if plan_limit is not None:
        used = usage.count_jobs(db, tenant_id, SiteJobKind.IMAGE)
        wanted = min(wanted, max(plan_limit - used, 0))
    allowance = entitlements.limit("site_credits")
    if allowance is not None:
        snap = credit_snapshot(db, tenant_id, entitlements)
        spent = max(snap.spent, usage.credits_spent(db, tenant_id))
        spent += max(snap.reserved - own_reserved, 0) + credits_for_usd(build_usd)
        wanted = min(wanted, max(allowance - spent, 0) // credits_per_picture())
    return max(wanted, 0)


def allowance_reason(
    db: Session, tenant_id: UUID, entitlements: Entitlements, build_usd: float, own: int
) -> str:
    """Why `affordable` said 0: the plan's pictures are used up, or else the credits."""
    plan_limit = entitlements.limit("site_ai_images")
    if plan_limit is not None and usage.count_jobs(db, tenant_id, SiteJobKind.IMAGE) >= plan_limit:
        return "plan_pictures"
    return "credits"


@dataclass
class Made:
    """One picture's outcome. `info` is the stored upload, None when the picture was generated (and paid
    for) but could not be kept, or never made: `code` says why and `cost_usd` is what the provider charged
    (zero when it made nothing)."""

    slot: Slot
    cost_usd: Decimal
    image: GeneratedImage | None = None
    info: dict[str, Any] | None = None
    latency_ms: int = 0
    code: str | None = None
    detail: str = ""


def _own_reservation(db: Session, build_job_id: UUID | None) -> int:
    job = db.get(SiteGenerationJob, build_job_id) if build_job_id else None
    held = ((job.request or {}).get("credits") or {}).get("reserved") if job is not None else 0
    return int(held or 0)


def _make_one(slot: Slot, prompt: str, tenant_id: UUID, site_id: UUID, stop: threading.Event):
    """Provider call and upload for one slot (a worker thread: no database here). Always returns a `Made`;
    one that the provider did not make carries its reason and costs nothing."""
    started = time.monotonic()
    try:
        image: GeneratedImage = get_image_client().generate(prompt)
    except ImageError as err:
        logger.warning("picture for slot {} not made: {} ({})", slot.slot, err.code, err.detail)
        return Made(
            slot, Decimal("0"), code=err.code, detail=err.detail,
            latency_ms=int((time.monotonic() - started) * 1000),
        )  # fmt: skip
    except Exception:  # noqa: BLE001 - one picture must never take the build down
        logger.exception("picture for slot {} crashed", slot.slot)
        return Made(slot, Decimal("0"), code="image_failed", detail="crashed")
    millis = int((time.monotonic() - started) * 1000)
    if stop.is_set():  # the build gave up waiting: do not store a picture nobody will use
        return Made(slot, image.cost_usd, code="timed_out", latency_ms=millis)
    try:
        info, error = cloudinary_manager.upload_site_image(
            image.data, tenant_id, site_id, generated=True
        )
    except Exception:  # noqa: BLE001
        logger.exception("picture for slot {} upload crashed", slot.slot)
        return Made(slot, image.cost_usd, code="upload_failed", latency_ms=millis)
    if info is None or not info.get("url"):
        logger.warning("picture for slot {} not stored: {}", slot.slot, error)
        return Made(
            slot, image.cost_usd, code="upload_failed", detail=str(error or ""), latency_ms=millis
        )
    return Made(slot, image.cost_usd, image, info, millis)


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
    report = PictureReport(mode="build")
    try:
        report.first_pictures = _first_pictures(db, site_id)
        patched = _paint(
            db, tenant_id, site_id, user_id, bundle, brief, run, build_job_id, entitlements, report
        )
    except Exception:  # noqa: BLE001 - the build is worth more than its pictures
        logger.exception("build pictures for site {} failed", site_id)
        report.skipped = "error"
        _log_outcome(site_id, report)
        return bundle, report
    report.first_pictures = report.first_pictures and bool(report.slots or report.stock_slots)
    _log_outcome(site_id, report)
    return patched, report


def paint_edit_pictures(
    db: Session,
    *,
    tenant_id: UUID,
    site_id: UUID,
    user_id: UUID | None,
    before: Bundle,
    after: Bundle,
    brief: Brief,
    run: Run,
    message: str,
    stock_requests: dict[str, str] | None = None,
    job_id: UUID | None = None,
    entitlements: Entitlements | None = None,
) -> tuple[Bundle, PictureReport]:
    """`after` (the bundle an edit produced) with its new or re-described empty slots filled, and what was
    done. Free stock photos asked for by the edit are added first. Never raises."""
    report = PictureReport(mode="edit")
    try:
        report.first_pictures = _first_pictures(db, site_id)
        patched = _paint(
            db,
            tenant_id,
            site_id,
            user_id,
            after,
            brief,
            run,
            job_id,
            entitlements,
            report,
            before=before,
            message=message,
            stock_requests=stock_requests or {},
        )
    except Exception:  # noqa: BLE001 - the edit is worth more than its pictures
        logger.exception("edit pictures for site {} failed", site_id)
        report.skipped = "error"
        _log_outcome(site_id, report)
        return after, report
    report.first_pictures = report.first_pictures and bool(report.slots or report.stock_slots)
    _log_outcome(site_id, report)
    return patched, report


def _log_outcome(site_id: UUID, report: PictureReport) -> None:
    """One INFO line per picture pass, whatever happened (no secrets): which pictures were made, which failed
    with which code, and why nothing was tried. A site job runs in the `site_worker` compose service, so the
    line is in that container's log (staging: `luran_staging_site_worker`), not in the API or the old worker.
    """
    logger.info(
        "site {} {} pictures: ai={} stock={} failed={} stock_failed={} people={} skipped={} "
        "not_tried={} stock_available={}",
        site_id,
        report.mode,
        report.slots,
        report.stock_slots,
        report.failed,
        report.stock_failed,
        report.people,
        report.skipped,
        report.left,
        not report.stock_unavailable,
    )


def _first_pictures(db: Session, site_id: UUID) -> bool:
    """True while this site has no AI picture or stock photo yet: the stand-in notice is said then, once."""
    return (
        db.query(SiteAsset.id)
        .filter(
            SiteAsset.site_id == site_id,
            SiteAsset.source.in_((AssetSource.GENERATED, AssetSource.STOCK)),
        )
        .first()
        is None
    )


def _patch(bundle: Bundle, ops: list[OpSetSlot]) -> Bundle:
    return apply_patch(bundle, Patch(base_version=uuid4(), ops=list(ops))) if ops else bundle


def _ai_left(
    db: Session,
    tenant_id: UUID,
    entitlements: Entitlements | None,
    run: Run,
    build_job_id: UUID | None,
) -> int | None:
    """How many more AI pictures this plan can make now (None when it cannot be told). For the reply."""
    try:
        entitlements = entitlements or get_entitlements_for_tenant_id(db, tenant_id)
        if entitlements is None:
            return 0
        return affordable(
            db, tenant_id, entitlements, run.usd, 100, _own_reservation(db, build_job_id)
        )
    except Exception:  # noqa: BLE001 - the count is only for the reply
        logger.exception("could not count the AI pictures left for tenant {}", tenant_id)
        return None


def _stock_fill(
    db: Session,
    tenant_id: UUID,
    site_id: UUID,
    bundle: Bundle,
    requests: dict[str, str],
    report: PictureReport,
) -> Bundle:
    """Fill the slots the edit asked a stock photo for. Free: no picture allowance, no credits, no job row."""
    if not requests:
        return bundle
    if not stock.available():
        report.stock_unavailable = True
        return bundle
    slots = {s.slot: s for s in bundle.assets}
    todo: list[tuple[Slot, str]] = []
    for name, query in list(requests.items())[: settings.SITE_STOCK_PHOTOS_MAX_PER_EDIT]:
        slot = slots.get(name)
        if slot is None:
            continue
        if isinstance(slot.source, SlotFilled) and slot.source.kind in ("upload", "offering"):
            if not _is_stock_or_generated(db, slot, tenant_id, site_id):
                report.stock_failed[name] = "owner_photo"  # never replace the owner's own photo
                continue
        if is_person_or_mark(slot):
            report.people.append(name)
            continue
        todo.append((slot, query))
    if not todo:
        return bundle
    results = _fetch_stock(tenant_id, site_id, todo)
    ops: list[OpSetSlot] = []
    providers: list[str] = []
    for slot, outcome in results:
        if isinstance(outcome, str):
            report.stock_failed[slot.slot] = outcome
            continue
        photo, info = outcome
        asset = SiteAsset(
            id=uuid4(),
            site_id=site_id,
            tenant_id=tenant_id,
            source=AssetSource.STOCK,
            url=info["url"],
            cloudinary_public_id=info.get("public_id"),
            alt=slot.alt,
            width=info.get("width"),
            height=info.get("height"),
            bytes=info.get("bytes"),
            credit=photo.credit(),
        )
        db.add(asset)
        ops.append(
            OpSetSlot(
                op="set_slot",
                slot=Slot(
                    slot=slot.slot,
                    alt=slot.alt,
                    source=SlotFilled(kind="upload", ref=str(asset.id)),
                ),
            )
        )
        report.stock_slots.append(slot.slot)
        name = stock.PROVIDER_NAMES.get(photo.provider, photo.provider)
        if name not in providers:
            providers.append(name)
    report.stock_providers = " and ".join(providers)
    if not ops:
        return bundle
    try:
        patched = _patch(bundle, ops)
    except PatchError as err:
        logger.warning("stock photos could not be written into the bundle: {}", err.code)
        for name in report.stock_slots:
            report.stock_failed[name] = "upload_failed"
        report.stock_slots.clear()
        return bundle
    db.flush()
    report.ops.extend(ops)
    return patched


def _is_stock_or_generated(db: Session, slot: Slot, tenant_id: UUID, site_id: UUID) -> bool:
    """A filled slot whose asset is one of ours (an AI picture or a stock photo): it may be swapped when the
    owner asks for a stock photo. An upload or an Offerings photo never is."""
    try:
        ident = UUID(str(slot.source.ref))  # type: ignore[union-attr]
    except ValueError:
        return False
    source = (
        db.query(SiteAsset.source)
        .filter(
            SiteAsset.id == ident, SiteAsset.tenant_id == tenant_id, SiteAsset.site_id == site_id
        )
        .scalar()
    )
    return source in (AssetSource.GENERATED, AssetSource.STOCK)


def _fetch_stock(
    tenant_id: UUID, site_id: UUID, todo: list[tuple[Slot, str]]
) -> list[tuple[Slot, str | tuple[stock.StockPhoto, dict[str, Any]]]]:
    """Find, download and store the photos a few at a time (worker threads: no database). Each result is the
    reason it failed (a `stock.MESSAGES` key) or the photo with its stored upload."""
    used: set[str] = set()
    lock = threading.Lock()

    def one(slot: Slot, query: str):
        try:
            client = stock.get_stock_client()
            with lock:
                skip = frozenset(used)
            photo = client.find(query, skip)
        except stock.StockError as err:
            logger.warning("stock photo for slot {} not found: {}", slot.slot, err.code)
            return slot, err.code
        except Exception:  # noqa: BLE001
            logger.exception("stock photo for slot {} crashed", slot.slot)
            return slot, stock.PROVIDER_ERROR
        with lock:
            used.add(photo.external_id)
        if photo.url:
            # Hotlinked (Unsplash's API rules): nothing is copied, the provider is told the photo was chosen.
            try:
                client.track(photo)
            except Exception:  # noqa: BLE001 - tracking is best effort
                logger.warning("stock photo tracking for slot {} failed", slot.slot)
            info = {"url": photo.url, "width": photo.width, "height": photo.height}
            logger.info(
                "stock photo for slot {}: {} {} hotlinked",
                slot.slot,
                photo.provider,
                photo.external_id,
            )
            return slot, (photo, info)
        try:
            info, error = cloudinary_manager.upload_site_image(
                photo.data, tenant_id, site_id, kind="stock"
            )
        except Exception:  # noqa: BLE001
            logger.exception("stock photo for slot {} upload crashed", slot.slot)
            return slot, stock.UPLOAD_FAILED
        if info is None or not info.get("url"):
            logger.warning("stock photo for slot {} not stored: {}", slot.slot, error)
            return slot, stock.UPLOAD_FAILED
        logger.info(
            "stock photo for slot {}: {} {} stored", slot.slot, photo.provider, photo.external_id
        )
        return slot, (photo, info)

    with ThreadPoolExecutor(max_workers=min(3, len(todo)), thread_name_prefix="site-stock") as pool:
        return list(pool.map(lambda pair: one(*pair), todo))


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
    *,
    before: Bundle | None = None,
    message: str = "",
    stock_requests: dict[str, str] | None = None,
) -> Bundle:
    editing = before is not None
    asked_stock = bool(stock_requests) or (editing and wants_stock(message))
    if stock_requests:
        bundle = _stock_fill(db, tenant_id, site_id, bundle, stock_requests, report)
    elif editing and asked_stock and not stock.available():
        report.stock_unavailable = True
    # An edit that asked for free stock photos does not also spend AI pictures on the same wish: the owner
    # chose the free route; the reply offers AI pictures when stock was not possible.
    if asked_stock:
        report.skipped = "stock_asked"
        if settings.SITE_AI_IMAGES_ENABLED and settings.SITE_AI_IMAGE_PROVIDER == "openai":
            report.ai_left = _ai_left(db, tenant_id, entitlements, run, build_job_id)
        else:
            report.ai_left = 0
        return bundle
    if not settings.SITE_AI_IMAGES_ENABLED:
        report.skipped = "disabled"
        return bundle
    if settings.SITE_AI_IMAGE_PROVIDER != "openai":
        report.skipped = "no_provider"
        return bundle
    entitlements = entitlements or get_entitlements_for_tenant_id(db, tenant_id)
    if entitlements is None:
        report.skipped = "no_plan"
        return bundle
    plan_limit = entitlements.limit("site_ai_images")
    cap = per_build_limit(plan_limit)
    if editing:
        cap = min(cap, max(settings.SITE_AI_EDIT_IMAGES_MAX, 0))
        empties, report.people = edit_candidates(before, bundle, message, set(report.stock_slots))
    else:
        empties = pick_slots(bundle, 10_000)
    chosen = empties[:cap]
    report.left = max(len(empties) - len(chosen), 0) if cap else 0
    if not chosen:
        report.skipped = "no_slots" if cap else "plan_has_no_pictures"
        return bundle
    own = _own_reservation(db, build_job_id)
    count = affordable(db, tenant_id, entitlements, run.usd, len(chosen), own)
    if count < len(chosen):
        if count == 0:
            report.skipped = allowance_reason(db, tenant_id, entitlements, run.usd, own)
        report.left += len(chosen) - count
    chosen = chosen[:count]
    if not chosen:
        return bundle
    from app.site_builder import jobs as legacy

    left = legacy._generation_deadline() - run.seconds()
    if left < PICTURE_SECONDS:
        report.skipped = "no_time"
        return bundle
    budget = min(float(settings.SITE_AI_BUILD_IMAGES_TIME_BUDGET_S), left - 5)

    results = _generate_all(chosen, brief, tenant_id, site_id, budget, run)
    stored = [m for m in results if m.info is not None and m.image is not None]
    lost = [m for m in results if m not in stored]
    if stored:
        # Two builds of one tenant may have passed the first check together: ask again under the tenant
        # lock, and keep only the pictures the plan and the credits can still take. The rest were made (and
        # cost us) but are not delivered or charged: they are recorded as free failed rows. Its own lock
        # scope: the lock lasts until the build's transaction ends, so it must not be the "jobs" lock that
        # every start and edit request of this tenant waits on.
        ledger.lock_tenant(db, tenant_id, "pictures")
        room = affordable(db, tenant_id, entitlements, run.usd, len(stored), own)
        for m in stored[room:]:
            lost.append(Made(m.slot, m.cost_usd, code="over_allowance", latency_ms=m.latency_ms))
        stored = stored[:room]

    ops: list[OpSetSlot] = []
    assets: list[tuple[Made, SiteAsset]] = []
    for m in stored:
        info = m.info or {}
        asset = SiteAsset(
            id=uuid4(),
            site_id=site_id,
            tenant_id=tenant_id,
            source=AssetSource.GENERATED,
            url=info["url"],
            cloudinary_public_id=info.get("public_id"),
            alt=m.slot.alt,
            width=info.get("width"),
            height=info.get("height"),
            bytes=info.get("bytes"),
        )
        assets.append((m, asset))
        ops.append(
            OpSetSlot(
                op="set_slot",
                slot=Slot(
                    slot=m.slot.slot,
                    alt=m.slot.alt,
                    source=SlotFilled(kind="generated", ref=str(asset.id)),
                ),
            )
        )
    patched = bundle
    if ops:
        try:
            patched = _patch(bundle, ops)
        except PatchError as err:
            # Should not happen (the slots exist and the refs are ours): deliver none, charge none.
            logger.warning("pictures could not be written into the bundle: {}", err.code)
            lost.extend(Made(m.slot, m.cost_usd, code="not_applied") for m, _ in assets)
            assets, ops = [], []
    report.ops.extend(ops)
    mode = report.mode
    for m, asset in assets:
        db.add(asset)
        _record_job(db, tenant_id, site_id, user_id, m, "succeeded", build_job_id, report, mode)
        report.slots.append(m.slot.slot)
    for m in lost:
        _record_job(db, tenant_id, site_id, user_id, m, "failed", build_job_id, report, mode)
        report.failed[m.slot.slot] = m.code or "image_failed"
    report.made = len(assets)
    if not assets and lost and not report.skipped:
        report.skipped = "provider_failed"
    db.flush()
    return patched


def _generate_all(
    chosen: list[Slot],
    brief: Brief,
    tenant_id: UUID,
    site_id: UUID,
    budget: float,
    run: Run,
) -> list[Made]:
    """Make the pictures a few at a time. One that is not done within `budget` seconds is given up on (a
    thread cannot be cancelled, so it may still be billed: it is recorded at the configured price).
    """
    workers = max(1, min(settings.SITE_AI_BUILD_IMAGE_WORKERS, len(chosen)))
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="site-build-image")
    stop = threading.Event()
    results: list[Made] = []
    try:
        futures = {
            pool.submit(_make_one, s, picture_prompt(s.alt, brief), tenant_id, site_id, stop): s
            for s in chosen
        }
        done, late = wait_futures(list(futures), timeout=budget)
        stop.set()
        results = [m for m in (f.result() for f in done) if m is not None]
        results += [
            Made(futures[f], Decimal(str(settings.SITE_AI_IMAGE_COST_USD)), code="timed_out")
            for f in late
        ]
    finally:
        stop.set()
        pool.shutdown(wait=False, cancel_futures=True)
    run.picture_usd += float(sum((m.cost_usd for m in results), Decimal("0")))
    order = {s.slot: i for i, s in enumerate(chosen)}
    return sorted(results, key=lambda m: order[m.slot.slot])


def _record_job(
    db: Session,
    tenant_id: UUID,
    site_id: UUID,
    user_id: UUID | None,
    made: Made,
    outcome: str,
    build_job_id: UUID | None,
    report: PictureReport,
    auto: str = "build",
) -> None:
    """One `image` row per picture tried. A delivered one is `succeeded`: it counts against the monthly cap
    and the credits. One that was not delivered (the provider said no, not stored, too late, over the
    allowance) is `failed` with its reason in `error_code` and `request.detail`: free for the customer, its
    provider cost (zero when nothing was made) kept for our cost report."""
    now = datetime.now(UTC)
    delivered = outcome == "succeeded" and made.image is not None
    spent = credits_for_usd(float(made.cost_usd)) if delivered else 0
    code = made.code or "image_failed"
    request: dict[str, Any] = {
        "auto": auto,
        "slot": made.slot.slot,
        "build_job_id": str(build_job_id) if build_job_id else None,
    }
    if made.detail:
        request["detail"] = made.detail[:200]
    if delivered:
        request["credits"] = {"reserved": 0, "spent": spent, "unit_usd": settings.SITE_CREDIT_USD}
    job = SiteGenerationJob(
        tenant_id=tenant_id,
        site_id=site_id,
        kind=SiteJobKind.IMAGE,
        status=SiteJobStatus.SUCCEEDED if delivered else SiteJobStatus.FAILED,
        requested_by_user_id=user_id,
        request=request,
        provider=made.image.provider if made.image else "openai",
        model=made.image.model if made.image else (settings.SITE_AI_IMAGE_MODEL or None),
        input_tokens=0,
        output_tokens=0,
        reasoning_tokens=0,
        cost_usd=made.cost_usd,
        latency_ms=made.latency_ms,
        started_at=now,
        finished_at=now,
        attempts=1,
        error_code=None if delivered else code,
        error_message=(
            None if delivered else PUBLIC_MESSAGES.get(code, "A picture that was not delivered.")
        ),
    )
    db.add(job)
    report.cost_usd += Decimal(str(made.cost_usd))
    report.credits += spent
