"""AI pictures for image slots (stream S4, T6). ON by default (`SITE_AI_IMAGES_ENABLED`); a build also
paints its key pictures through `app.site_builder.engine.pictures`, which shares this module's client.

A picture is a job of its own kind (`image`) on the same ledger as builds and edits, so it obeys the
same rules: one job in flight per project, the plan's monthly picture cap (`max_site_ai_images_per_month`),
the credit gate, idempotent retries, and "a failed job is free" (a failed row stops counting, so there is
nothing to refund). Its cost is the model's price per picture (`SITE_AI_IMAGE_COST_USD`) and is charged in
credits as `ceil(cost / SITE_CREDIT_USD)` once the job succeeds, like every other job.

The picture itself comes from an `ImageClient` (OpenAI here, a fake in tests), is stored through the
site image uploader as a `generated` asset, and is written into the slot as a new head version.
Image jobs run in this module's own runner, NOT in the generation engine's `JobRunner`.
"""

from __future__ import annotations

import base64
import threading
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from loguru import logger

from app.core.config import settings
from app.db.models.site import (
    AssetSource,
    SiteAsset,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    SiteVersion,
    VersionAuthor,
)
from app.services.entitlements import get_entitlements_for_tenant_id
from app.site_builder import ledger, usage
from app.site_builder.bundle.model import Bundle
from app.site_builder.chat.runner import ChatJob
from app.site_builder.engine import credits as credit_ledger
from app.site_builder.chat.service import ChatService, digest_of, image_credits
from app.site_builder.chat.sink import ChatJobSink, sink_for
from app.site_builder.chat.slots import SlotService, slot_ids, slot_not_found, write_slot
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService
from app.utils.cloudinary_client import cloudinary_manager

DEFAULT_MODEL = "gpt-image-2.6-flare"  # gpt-image-1 was shut down on 2026-10-23
IMAGE_FAILED = "image_failed"
IMAGE_REFUSED = "image_refused"
# Why the provider said no, told apart so a failure on staging names its cause (the job row's
# `error_code`, the log line and the build/edit reply) instead of one generic "failed".
IMAGE_NOT_CONFIGURED = "image_not_configured"  # no usable key on this server
IMAGE_AUTH = "image_auth"  # 401: the key is wrong or revoked
IMAGE_ORG_UNVERIFIED = (
    "image_org_unverified"  # 403: the OpenAI organisation is not verified for image models
)
IMAGE_MODEL = "image_model_unavailable"  # 404: the model name does not exist for this key
IMAGE_BAD_REQUEST = "image_bad_request"  # 400 that is not a content refusal (size, quality, format)
IMAGE_QUOTA = "image_quota"  # 429 insufficient_quota / billing limit reached
IMAGE_RATE_LIMITED = "image_rate_limited"  # 429 too many requests
IMAGE_TIMEOUT = "image_timeout"
PUBLIC_MESSAGES = {
    IMAGE_FAILED: "The picture could not be made. Please try again.",
    IMAGE_REFUSED: "That picture could not be made. Try describing it differently.",
    IMAGE_NOT_CONFIGURED: "AI pictures are not set up on our side yet. Upload your own picture for now.",
    IMAGE_AUTH: "AI pictures are not available right now (our picture service key was refused). Upload your own picture for now.",
    IMAGE_ORG_UNVERIFIED: "AI pictures are not available yet (our picture service account still has to be approved). Upload your own picture for now.",
    IMAGE_MODEL: "AI pictures are not available right now (the picture model is not available). Upload your own picture for now.",
    IMAGE_BAD_REQUEST: "AI pictures are not available right now (our picture settings were refused). Upload your own picture for now.",
    IMAGE_QUOTA: "AI pictures are paused on our side (the picture service account is out of balance). Upload your own picture for now.",
    IMAGE_RATE_LIMITED: "The picture service is busy. Please try again in a few minutes.",
    IMAGE_TIMEOUT: "The picture took too long to make. Please try again.",
    "upload_failed": "The picture was made but could not be saved. Please try again.",
    "internal_error": "Something went wrong on our side. Please try again.",
}


class ImageError(Exception):
    """A picture the provider could not or would not make; `code` is a PUBLIC_MESSAGES key."""

    def __init__(self, code: str = IMAGE_FAILED, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        # What the provider said, for our logs and the ledger row only (a status and its error code, never
        # the prompt): it is never shown to the customer.
        self.detail = detail


@dataclass(frozen=True)
class GeneratedImage:
    data: bytes
    cost_usd: Decimal
    provider: str
    model: str


class ImageClient(Protocol):
    def generate(self, prompt: str) -> GeneratedImage:
        """One picture for `prompt`. Raises `ImageError`; any other exception is an internal error."""
        ...


class OpenAIImageClient:
    """OpenAI's image endpoint (`POST /v1/images/generations`). Not exercised against the real service in
    this repo's tests: the cost is the configured flat price per picture, not read from the response.
    The answer is always read as base64 (`data[0].b64_json`); `response_format` is not sent because the
    GPT Image models do not take it."""

    def generate(self, prompt: str) -> GeneratedImage:
        import openai

        model = settings.SITE_AI_IMAGE_MODEL or DEFAULT_MODEL
        try:
            client = openai.OpenAI(api_key=settings.OPENAI_API_KEY, timeout=90)
            response = client.images.generate(
                model=model,
                prompt=prompt,
                size=settings.SITE_AI_IMAGE_SIZE,
                quality=settings.SITE_AI_IMAGE_QUALITY,
                output_format="jpeg",
                n=1,
            )
            encoded = response.data[0].b64_json
            if not encoded:
                raise ImageError(IMAGE_FAILED)
            return GeneratedImage(
                data=base64.b64decode(encoded),
                cost_usd=Decimal(str(settings.SITE_AI_IMAGE_COST_USD)),
                provider="openai",
                model=model,
            )
        except ImageError:
            raise
        except Exception as exc:  # noqa: BLE001 - never leak provider text to the customer
            error = classify_openai_error(exc)
            logger.error(
                "image generation failed: {} -> {} ({})",
                type(exc).__name__,
                error.code,
                error.detail,
            )
            raise error from exc


def classify_openai_error(exc: Exception) -> ImageError:
    """The `ImageError` for what OpenAI's SDK raised: the code names the cause, the detail is the HTTP
    status and the provider's own error code (`organization_must_be_verified`, `model_not_found`, ...).
    """
    status = getattr(exc, "status_code", None)
    body = getattr(exc, "body", None)
    inner = body.get("error", body) if isinstance(body, dict) else {}
    provider_code = str((inner or {}).get("code") or (inner or {}).get("type") or "")
    text = str((inner or {}).get("message") or "").lower()
    detail = f"{type(exc).__name__} http={status} code={provider_code or '-'}"[:200]
    name = type(exc).__name__
    if name in ("APITimeoutError", "Timeout"):
        return ImageError(IMAGE_TIMEOUT, detail)
    if name == "AuthenticationError" or status == 401:
        return ImageError(IMAGE_AUTH, detail)
    if status == 403 or "verif" in text:
        return ImageError(IMAGE_ORG_UNVERIFIED, detail)
    if status == 404 or provider_code == "model_not_found":
        return ImageError(IMAGE_MODEL, detail)
    if status == 429:
        quota = provider_code in ("insufficient_quota", "billing_hard_limit_reached")
        return ImageError(IMAGE_QUOTA if quota else IMAGE_RATE_LIMITED, detail)
    if status == 400:
        refused = provider_code in ("content_policy_violation", "moderation_blocked") or (
            "safety" in text or "policy" in text
        )
        return ImageError(IMAGE_REFUSED if refused else IMAGE_BAD_REQUEST, detail)
    return ImageError(IMAGE_FAILED, detail)


_client: ImageClient | None = None


def get_image_client() -> ImageClient:
    global _client
    if _client is None:
        if settings.SITE_AI_IMAGE_PROVIDER != "openai":
            raise ImageError(IMAGE_NOT_CONFIGURED, f"provider={settings.SITE_AI_IMAGE_PROVIDER}")
        if not (settings.OPENAI_API_KEY or "").strip():
            raise ImageError(IMAGE_NOT_CONFIGURED, "no OPENAI_API_KEY")
        _client = OpenAIImageClient()
    return _client


def set_image_client(client: ImageClient | None) -> None:
    """Swap the provider (tests); `None` restores the configured one."""
    global _client
    _client = client


class ImageRunner(Protocol):
    def submit(self, job: ChatJob, sink: ChatJobSink) -> None: ...


class ThreadImageRunner:
    """Runs the job on a daemon thread after the response is sent. A process that dies mid-job leaves
    the row `running`; `reap_stalled_jobs` then fails it (free for the customer)."""

    def submit(self, job: ChatJob, sink: ChatJobSink) -> None:
        threading.Thread(
            target=run_image_job, args=(job, sink), name=f"site-image-{job.job_id}", daemon=True
        ).start()


_runner: ImageRunner | None = None


def get_image_runner() -> ImageRunner:
    return _runner or ThreadImageRunner()


def set_image_runner(runner: ImageRunner | None) -> None:
    global _runner
    _runner = runner


def _fail(
    job: ChatJob, sink: ChatJobSink, code: str, started: float, cost: Decimal = Decimal("0")
) -> None:
    """Close the row as failed (the provider cost, if any, stays on it for our cost report), then tell
    the customer. A failed job is free: it no longer counts toward the cap or the credits."""
    message = PUBLIC_MESSAGES.get(code, PUBLIC_MESSAGES["internal_error"])
    with sink.session() as db:
        row = db.get(SiteGenerationJob, job.job_id)
        if row is not None and row.status in (SiteJobStatus.QUEUED, SiteJobStatus.RUNNING):
            ledger.record_failure(
                db,
                row,
                code=code,
                message=message,
                cost_usd=cost,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
            db.commit()
    sink.finish_failed(code=code, message=message)


def run_image_job(job: ChatJob, sink: ChatJobSink) -> None:
    """The whole job body. Never raises: every outcome ends on the ledger row and the stream."""
    started = time.monotonic()
    image: GeneratedImage | None = None
    try:
        with sink.session() as db:
            row = db.get(SiteGenerationJob, job.job_id)
            if row is None or row.status != SiteJobStatus.QUEUED:
                return  # a redelivery, or a job already reaped
            ledger.mark_running(db, row)
            db.commit()
        image = get_image_client().generate(job.text)
        info, error = cloudinary_manager.upload_site_image(
            image.data, job.tenant_id, job.site_id, generated=True
        )
        if info is None or not info.get("url"):
            logger.warning("generated picture not stored for job {}: {}", job.job_id, error)
            return _fail(job, sink, "upload_failed", started, image.cost_usd)
        with sink.session() as db:
            row = db.get(SiteGenerationJob, job.job_id)
            sites = SiteService(db)
            site = sites.get(job.tenant_id, job.site_id, for_update=True)
            head = db.get(SiteVersion, site.draft_version_id) if site.draft_version_id else None
            if head is None or head.bundle is None:
                return _fail(job, sink, "internal_error", started, image.cost_usd)
            asset = SiteAsset(
                site_id=site.id,
                tenant_id=job.tenant_id,
                source=AssetSource.GENERATED,
                url=info["url"],
                cloudinary_public_id=info.get("public_id"),
                alt=job.alt,
                width=info.get("width"),
                height=info.get("height"),
                bytes=info.get("bytes"),
            )
            db.add(asset)
            db.flush()
            _, saved = write_slot(
                sites,
                site,
                head,
                Bundle.model_validate(head.bundle),
                job.slot or "",
                "generated",
                str(asset.id),
                job.alt or "",
                user_id=job.user_id,
                author=VersionAuthor.AI,
                note=f"AI picture for {job.slot}",
            )
            ledger.record_success(
                db,
                row,
                provider=image.provider,
                model=image.model,
                input_tokens=0,
                output_tokens=0,
                reasoning_tokens=0,
                cost_usd=image.cost_usd,
                latency_ms=int((time.monotonic() - started) * 1000),
                result_version_id=saved.id,
            )
            credit_ledger.settle_credits(db, row, float(image.cost_usd))
            db.commit()
            spent = usage.credits_spent(db, job.tenant_id)
            entitlements = get_entitlements_for_tenant_id(db, job.tenant_id)
            allowance = entitlements.limit("site_credits") if entitlements else None
            version_id, number = saved.id, saved.version_no
        sink.emit({"type": "version_saved", "version_id": str(version_id), "number": number})
        sink.emit(
            {
                "type": "credits",
                "spent": spent,
                "remaining": None if allowance is None else max(0, allowance - spent),
            }
        )
        sink.finish_ok(text="", version_id=version_id)
    except ImageError as err:
        _fail(job, sink, err.code, started)
    except SiteError as err:  # the head moved, or the slot patch was refused
        logger.warning("image job {} could not write its slot: {}", job.job_id, err.code)
        _fail(
            job,
            sink,
            "internal_error" if err.status_code >= 500 else IMAGE_FAILED,
            started,
            image.cost_usd if image else Decimal("0"),
        )
    except Exception:  # noqa: BLE001 - a job never raises into its thread
        logger.exception("image job {} crashed", job.job_id)
        _fail(job, sink, "internal_error", started, image.cost_usd if image else Decimal("0"))


def start_image_job(
    chat: ChatService, site_id: UUID, slot: str, prompt: str, alt: str, key: str
) -> tuple[dict, bool]:
    """Validate, reserve the ledger row, commit, then hand the job to the image runner."""
    site = chat.sites.get(chat.tenant_id, site_id)
    if not settings.SITE_AI_IMAGES_ENABLED:
        raise SiteError(
            403,
            "ai_images_disabled",
            "AI pictures are not available yet. Upload your own picture instead.",
        )
    prompt = prompt.strip()
    digest = digest_of("image", slot, prompt, alt.strip())
    prior = chat._replay(key, (SiteJobKind.IMAGE,), digest, site.id)
    if prior is not None:
        return {"job_id": str(prior.id)}, False

    ledger.lock_tenant(chat.db, chat.tenant_id, "jobs")
    site = chat.sites.get(chat.tenant_id, site_id, for_update=True)
    head = SlotService(chat).head_bundle(site)
    if head is None or slot not in slot_ids(head[1]):
        raise slot_not_found()
    chat.require_idle(site.id)
    chat.require_credits(at_least=image_credits())
    job, created = chat._reserve(
        SiteJobKind.IMAGE, site.id, key, {"chat": 1, "digest": digest, "slot": slot}
    )
    if not created:
        return {"job_id": str(job.id)}, False
    chat.db.commit()
    chat_job = ChatJob(
        job_id=job.id,
        tenant_id=chat.tenant_id,
        site_id=site.id,
        kind="image",
        text=prompt,
        user_id=chat.user.id,
        slot=slot,
        alt=alt.strip(),
    )
    sink = sink_for(chat_job)  # its own short sessions: the request's closes before the job ends
    try:
        get_image_runner().submit(chat_job, sink)
    except Exception:  # noqa: BLE001
        logger.exception("image runner refused job {}", job.id)
        _fail(chat_job, sink, IMAGE_FAILED, time.monotonic())
    return {"job_id": str(job.id)}, True
