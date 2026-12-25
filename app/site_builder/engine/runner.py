"""The job body: what a worker runs for one chat-built generate or edit job.

`run_generate(db, job_id)` and `run_edit(db, job_id)` take a queued `site_generation_jobs` row, do the
whole job and leave the row in a terminal state; neither raises (a crash is recorded on the row as a failed,
free job). The shape mirrors the earlier spec path (`jobs.run_generation`): redelivery of a job that is
no longer queued does nothing, every terminal write takes the job row lock and only acts on a job that is
still `running`, and spend is recorded even when the job fails.

What the job row's `request` JSON carries (S4 writes it when it accepts the message; every key is optional
except the text):

    {"prompt": "...",                    generate: what the customer asked for
     "text": "...",                      edit: the chat message
     "selected": {"page": "/", "id": "hero"},
     "message_id": "<uuid>",             stored on the version
     "project_brief": "...",             the running summary (memory.py)
     "user_messages": ["...", ...],      the customer's recent messages
     "credits": {...}}                   written by credits.py

Progress goes through the chat API's `JobSink` (`chat/runner.py`): non-terminal events with `sink.emit`;
once the ledger row is closed and committed, exactly one `sink.finish_ok(text, version_id)` (after a
`credits` event) or `sink.finish_failed(code, message)`. `run_chat_job` is the entry point for a `ChatJob`
(its text, selection and message id override the request JSON).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import (
    Site,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    VersionAuthor,
    VersionSource,
)
from app.services.entitlements import get_entitlements_for_tenant_id
from app.site_builder import jobs as legacy
from app.site_builder import ledger
from app.site_builder.bundle.model import Bundle, validate_bundle
from app.site_builder.engine import credits as credit_ledger
from app.site_builder.engine.brief import build_brief
from app.site_builder.engine.build import build_bundle
from app.site_builder.engine.calls import Run
from app.site_builder.engine.direction import plan_direction
from app.site_builder.engine import owner_images, pictures
from app.site_builder.engine.edit import Finished, Saved, VersionInfo, edit_bundle
from app.site_builder.engine.events import CollectingSink, credits_event, safe_emit, version_saved
from app.site_builder.engine.memory import (
    load_customer_messages,
    load_recent_turns,
    load_site_brief,
    save_site_brief,
    update_project_brief,
)
from app.site_builder.engine.types import (
    CREDITS_EXHAUSTED,
    JOB_CREDIT_LIMIT,
    TIMED_OUT,
    Brief,
    GenerationFailed,
)
from app.site_builder.chat import attachments as chat_attachments
from app.db.models.site_chat import ChatRole, SiteChatAttachment, SiteMessage
from sqlalchemy import select
from app.site_builder.chat.runner import ChatJob, JobSink
from app.site_builder.errors import SiteChanged, SiteError
from app.site_builder.llm import TASK_BUILD, TASK_BUNDLE_EDIT, choose
from app.site_builder.service import SiteService

INTERNAL_ERROR = legacy.INTERNAL_ERROR
SITE_GONE = legacy.SITE_GONE
SERVICE_MESSAGES = {
    "feature_disabled": "Website generation is switched off at the moment.",
    "plan_changed": "Your plan no longer includes website generation.",
    INTERNAL_ERROR: legacy.PUBLIC_MESSAGES[INTERNAL_ERROR],
    SITE_GONE: legacy.PUBLIC_MESSAGES[SITE_GONE],
}
VERSIONS_LOOKED_AT = 50


@dataclass
class RequestThread:
    """A `ThreadContext` read from the job's request JSON."""

    project_brief: str = ""
    user_messages: list[str] = field(default_factory=list)
    recent_turns: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class JobResult:
    status: str  # the job's final status value
    code: str | None = None
    message: str | None = None
    version_id: UUID | None = None
    version_no: int | None = None
    reply: str = ""
    project_brief: str | None = None
    credits_spent: int = 0
    usd: float = 0.0
    seconds: float = 0.0


class ServiceStore:
    """`BundleStore` over one site in the database."""

    def __init__(
        self,
        db: Session,
        tenant_id: UUID,
        site_id: UUID,
        user_id: UUID | None,
        *,
        source: VersionSource,
        message_id: UUID | None = None,
        before_write: Callable[[], None] | None = None,
    ) -> None:
        self.before_write = before_write or (lambda: None)
        self.db = db
        self.tenant_id, self.site_id, self.user_id = tenant_id, site_id, user_id
        self.source, self.message_id = source, message_id
        self.service = SiteService(db)

    def head(self) -> tuple[UUID | None, Bundle | None]:
        site = self.service.get(self.tenant_id, self.site_id, for_update=False)
        self.db.refresh(site)
        if site.draft_version_id is None:
            return None, None
        version = self.service.get_version(self.tenant_id, self.site_id, site.draft_version_id)
        if version.bundle is None:
            return version.id, None  # a version made by the earlier spec builder
        bundle, errors = validate_bundle(version.bundle)
        return version.id, bundle if not errors else None

    def versions(self) -> list[VersionInfo]:
        site = self.service.get(self.tenant_id, self.site_id)
        rows, _ = self.service.list_versions(self.tenant_id, self.site_id, limit=VERSIONS_LOOKED_AT)
        return [
            VersionInfo(
                version_id=row.id, number=row.version_no, is_head=row.id == site.draft_version_id
            )
            for row in rows
        ]

    def save(
        self, bundle: Bundle, base_version_id: UUID | None, *, note: str, summary: str | None
    ) -> Saved:
        self.before_write()
        version = self.service.save_bundle_version(
            self.tenant_id,
            self.site_id,
            bundle,
            author_type=VersionAuthor.AI,
            source=self.source,
            base_version_id=base_version_id,
            author_user_id=self.user_id,
            note=note,
            summary=summary,
            message_id=self.message_id,
        )
        return Saved(version.id, version.version_no)

    def restore(self, version_id: UUID) -> Saved:
        self.before_write()
        version = self.service.restore(self.tenant_id, self.site_id, version_id, self.user_id)
        return Saved(version.id, version.version_no)


def _uuid(value: Any) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except ValueError:
        return None


def thread_from_request(request: dict[str, Any]) -> RequestThread:
    messages = request.get("user_messages")
    return RequestThread(
        project_brief=str(request.get("project_brief") or ""),
        user_messages=[str(m) for m in messages] if isinstance(messages, list) else [],
    )


def _deadline_guard(run: Run) -> Callable[[], None]:
    budget = legacy._generation_deadline()

    def guard() -> None:
        if run.seconds() > budget:
            raise GenerationFailed(
                TIMED_OUT, "Generation took too long and was stopped. Please try again."
            )

    return guard


def _refused(db: Session, job: SiteGenerationJob) -> str | None:
    """Before spending anything: the kill switch is off or the plan changed while the job waited."""
    code = None
    if not settings.SITE_BUILDER_ENABLED:
        code = "feature_disabled"
    else:
        feature = "site_generations" if job.kind == SiteJobKind.GENERATE else "site_edits"
        entitlements = get_entitlements_for_tenant_id(db, job.tenant_id)
        if entitlements is None or not entitlements.enabled(feature):
            code = "plan_changed"
    if code is None:
        return None
    job.status = SiteJobStatus.CANCELED
    job.error_code, job.error_message = code, SERVICE_MESSAGES[code]
    job.finished_at = datetime.now(UTC)
    credit_ledger.release_credits(db, job)
    db.commit()
    logger.warning("site engine job {} cancelled before running: {}", job.id, code)
    return code


def run_generate(
    db: Session,
    job_id: UUID,
    sink: JobSink | None = None,
    *,
    run: Run | None = None,
    thread: RequestThread | None = None,
    overrides: dict[str, Any] | None = None,
) -> JobResult:
    """Build a whole site for a queued GENERATE job."""
    return _run(db, job_id, SiteJobKind.GENERATE, sink, run, thread, overrides)


def run_edit(
    db: Session,
    job_id: UUID,
    sink: JobSink | None = None,
    *,
    run: Run | None = None,
    thread: RequestThread | None = None,
    overrides: dict[str, Any] | None = None,
) -> JobResult:
    """Change a site for a queued EDIT job."""
    return _run(db, job_id, SiteJobKind.EDIT, sink, run, thread, overrides)


UNSUPPORTED_KIND = "unsupported_job"


def run_chat_job(db: Session, job: ChatJob, sink: JobSink, *, run: Run | None = None) -> JobResult:
    """The worker's entry for one `ChatJob` from the chat API. Its text, selection and message id are
    what the customer just sent; the project brief and recent messages come from the row's request.
    """
    if job.kind not in ("generate", "edit"):
        message = "This kind of request is not handled by the site engine."
        sink.finish_failed(code=UNSUPPORTED_KIND, message=message)
        return JobResult("failed", code=UNSUPPORTED_KIND, message=message)
    overrides: dict[str, Any] = {"prompt" if job.kind == "generate" else "text": job.text}
    if job.selected:
        overrides["selected"] = job.selected
    if job.message_id:
        overrides["message_id"] = str(job.message_id)
    if job.attachment_ids:
        overrides["attachment_ids"] = list(job.attachment_ids)
    kind = SiteJobKind.GENERATE if job.kind == "generate" else SiteJobKind.EDIT
    return _run(db, job.job_id, kind, sink, run, None, overrides)


def _run(
    db: Session,
    job_id: UUID,
    kind: SiteJobKind,
    sink: JobSink | None,
    run: Run | None,
    thread: RequestThread | None,
    overrides: dict[str, Any] | None,
) -> JobResult:
    job = db.get(SiteGenerationJob, job_id)
    if job is None or job.kind != kind:
        return JobResult("missing")
    if job.status != SiteJobStatus.QUEUED:
        return JobResult(job.status.value)  # redelivered or handled: never spend twice
    sink = sink if sink is not None else CollectingSink()
    refused = _refused(db, job)
    if refused is not None:
        _finish_failed_once(sink, refused, SERVICE_MESSAGES[refused])
        return JobResult(
            SiteJobStatus.CANCELED.value, code=refused, message=SERVICE_MESSAGES[refused]
        )
    request = {**(job.request or {}), **(overrides or {})}
    tenant_id, site_id, user_id = job.tenant_id, job.site_id, job.requested_by_user_id
    run = run or Run()
    run.emit = safe_emit(sink)
    run.guard = _deadline_guard(run)
    started = time.monotonic()

    ledger.mark_running(db, job)
    db.commit()

    def close_failed(code: str, message: str) -> JobResult:
        if not db.is_active:
            db.rollback()  # a failed flush left the session unusable
        locked = legacy._lock_running(db, job_id)
        if locked is None:
            legacy._add_spend_to_closed_job(db, job_id, run.meter)
        else:
            who = _who(kind)
            legacy._finish_failed(
                db, locked, run.meter, code, message, seconds=time.monotonic() - started, **who
            )
            if run.picture_usd:  # pictures paid for but never delivered: still our cost
                locked.cost_usd = Decimal(str(locked.cost_usd or 0)) + Decimal(str(run.picture_usd))
            credit_ledger.release_credits(db, locked)
            db.commit()
        _finish_failed_once(sink, code, message)
        return JobResult(
            db.get(SiteGenerationJob, job_id).status.value,
            code=code,
            message=message,
            usd=run.usd,
            seconds=time.monotonic() - started,
        )

    try:
        site = db.get(Site, site_id) if site_id else None
        if site is None or site.tenant_id != tenant_id:
            return close_failed(SITE_GONE, SERVICE_MESSAGES[SITE_GONE])
        credit_ledger.reserve_credits(db, job)
        db.commit()
        run.guard = _compose(_deadline_guard(run), credit_ledger.spend_guard(job, lambda: run.usd))
        thread = thread or thread_from_request(request)
        if not thread.project_brief:
            thread = replace(thread, project_brief=load_site_brief(db, tenant_id, site_id))
        if not thread.user_messages:
            thread = replace(thread, user_messages=load_customer_messages(db, tenant_id, site_id))
        if kind == SiteJobKind.EDIT and not thread.recent_turns:
            # What was said just before (the assistant's own replies included): an edit that reads only the
            # newest message cannot resolve "these", "the ones you sketched" or "all of them".
            thread = replace(
                thread,
                recent_turns=load_recent_turns(
                    db,
                    tenant_id,
                    site_id,
                    _uuid(request.get("thread_id")),
                    skip_message=_uuid(request.get("message_id")),
                ),
            )
        text = str(request.get("prompt" if kind == SiteJobKind.GENERATE else "text") or "")
        if not text.strip():
            return close_failed("invalid_request", "There was no request to work on.")
        store = ServiceStore(
            db,
            tenant_id,
            site.id,
            user_id,
            source=VersionSource.GENERATE if kind == SiteJobKind.GENERATE else VersionSource.EDIT,
            message_id=_uuid(request.get("message_id")),
            before_write=lambda: _still_running(db, job_id),
        )
        # Everything the work writes is one savepoint: a failure undoes it and leaves the job row alone.
        with db.begin_nested():
            brief = build_brief(db, site, text, thread)
            brief.images = _load_images(db, tenant_id, request)
            if kind == SiteJobKind.GENERATE:
                outcome = _generate(db, brief, store, run, job_id)
            else:
                outcome = _edit(db, brief, store, run, text, request.get("selected"), job_id)
            result = _finish_ok(db, job_id, kind, run, outcome, thread, text, started)
        db.commit()
        _announce(db, job_id, sink, result)
        return result
    except JobClosed:
        logger.warning("site engine job {} was closed while it ran; its result is dropped", job_id)
        legacy._add_spend_to_closed_job(db, job_id, run.meter)
        _finish_failed_once(sink, "job_closed", "This request was stopped before it finished.")
        return JobResult(
            db.get(SiteGenerationJob, job_id).status.value, usd=run.usd, seconds=run.seconds()
        )
    except credit_ledger.RunawayJob:
        return close_failed(JOB_CREDIT_LIMIT, credit_ledger.JOB_LIMIT_MESSAGE)
    except credit_ledger.CreditsExhausted as exc:
        return close_failed(CREDITS_EXHAUSTED, exc.message)
    except GenerationFailed as exc:
        logger.warning("site engine job {} failed: {} ({})", job_id, exc.code, exc.detail[:500])
        return close_failed(exc.code, exc.customer_message)
    except SiteChanged:
        return close_failed(
            "site_changed", "The site changed while this was being made. Please try again."
        )
    except SiteError as exc:
        logger.warning(
            "site engine job {} refused by the store: {} {}", job_id, exc.code, exc.message
        )
        return close_failed(SITE_GONE if exc.status_code == 404 else exc.code, exc.message)
    except Exception:  # noqa: BLE001 - the ledger row must always reach a terminal state
        logger.exception("site engine job {} crashed", job_id)
        return close_failed(INTERNAL_ERROR, SERVICE_MESSAGES[INTERNAL_ERROR])


class JobClosed(Exception):
    """The reaper or a cancel ended the job while it ran: it must not save a version."""


def _still_running(db: Session, job_id: UUID) -> None:
    """Take the job's row lock and make sure it is still `running` (called right before a write, so the
    reaper cannot close the job between the check and the save: both need this lock)."""
    if legacy._lock_running(db, job_id) is None:
        raise JobClosed()


def _compose(*guards: Callable[[], None]) -> Callable[[], None]:
    def guard() -> None:
        for g in guards:
            g()

    return guard


def _who(kind: SiteJobKind) -> dict[str, str]:
    choice = choose(TASK_BUILD if kind == SiteJobKind.GENERATE else TASK_BUNDLE_EDIT)
    return {"provider": choice.provider, "model": choice.model}


@dataclass
class _Outcome:
    kind: str  # "built", "edited", "restored", "declined"
    reply: str
    saved: Saved | None = None


_QUESTION_CODES = ("no_change", "request_declined")


def _uuids(values: Any) -> list[UUID]:
    out: list[UUID] = []
    for value in values if isinstance(values, list) else []:
        ident = _uuid(value)
        if ident is not None:
            out.append(ident)
    return out


def _earlier_picture_ids(db: Session, tenant_id: UUID, request: dict[str, Any]) -> list[UUID]:
    """The pictures of the owner's PREVIOUS message in this thread when the assistant answered it with a
    question or nothing changed: the owner's reply ("yes, copy it") is about those pictures, and the engine
    does not replay the conversation, so they come along once more."""
    thread_id, message_id = _uuid(request.get("thread_id")), _uuid(request.get("message_id"))
    if thread_id is None:
        return []
    stmt = (
        select(SiteMessage.id, SiteGenerationJob.error_code)
        .join(SiteGenerationJob, SiteGenerationJob.id == SiteMessage.job_id)
        .where(
            SiteMessage.thread_id == thread_id,
            SiteMessage.tenant_id == tenant_id,
            SiteMessage.role == ChatRole.USER,
        )
        .order_by(SiteMessage.created_at.desc(), SiteMessage.id.desc())
    )
    if message_id is not None:
        stmt = stmt.where(SiteMessage.id != message_id)
    previous = db.execute(stmt.limit(1)).first()
    if previous is None or previous.error_code not in _QUESTION_CODES:
        return []
    return list(
        db.execute(
            select(SiteChatAttachment.id)
            .where(
                SiteChatAttachment.message_id == previous.id,
                SiteChatAttachment.tenant_id == tenant_id,
            )
            .order_by(SiteChatAttachment.created_at, SiteChatAttachment.id)
        ).scalars()
    )


def _load_images(
    db: Session, tenant_id: UUID, request: dict[str, Any]
) -> list[chat_attachments.ModelImage]:
    """The pictures this job gives the model. Never fails the job: a missing or unreadable picture is left
    out (the model then works from the words alone)."""
    ids = _uuids(request.get("attachment_ids"))
    try:
        earlier = (
            _earlier_picture_ids(db, tenant_id, request)
            if settings.SITE_CHAT_IMAGES_ENABLED
            else []
        )
        return chat_attachments.load_for_model(db, tenant_id, ids, earlier=earlier)
    except Exception:  # noqa: BLE001 - pictures are an addition to the request, not the request
        logger.exception("could not load the pictures of a site job")
        return []


def _generate(
    db: Session, brief: Brief, store: ServiceStore, run: Run, job_id: UUID | None = None
) -> _Outcome:
    direction = plan_direction(brief, run)
    built = build_bundle(brief, direction, run)
    # The owner's own pictures go into the spaces the model tied them to, before any AI picture is considered.
    placed = owner_images.place_owner_images(
        db,
        tenant_id=store.tenant_id,
        site_id=store.site_id,
        bundle=built.bundle,
        requests=built.use,
        images=brief.images,
    )
    built.bundle = placed.bundle
    # The key pictures are painted before the first save, so the site opens with real pictures; a plan
    # with none, a spent allowance or a provider failure just leaves the slots empty (never fails a build).
    built.bundle, report = pictures.paint_build_pictures(
        db,
        tenant_id=store.tenant_id,
        site_id=store.site_id,
        user_id=store.user_id,
        bundle=built.bundle,
        brief=brief,
        run=run,
        build_job_id=job_id,
    )
    run.pictures = report.detail()
    reply = _with_note(_with_note(built.reply, placed.note()), report.note(brief, asked=False))
    head_id, _ = store.head()
    try:
        saved = store.save(
            built.bundle, head_id, note="Built from your request", summary=built.reply[:300] or None
        )
    except SiteChanged:
        db.rollback()
        head_id, _ = store.head()  # the head moved while the model worked: this build replaces it
        saved = store.save(
            built.bundle, head_id, note="Built from your request", summary=built.reply[:300] or None
        )
    run.emit(version_saved(saved.version_id, saved.number))
    return _Outcome("built", reply, saved)


def _with_note(reply: str, note: str) -> str:
    """The assistant's reply with the picture note after it (what was made, what was left and why)."""
    if not note:
        return reply
    return f"{reply.rstrip()}\n\n{note}" if reply.strip() else note


def _edit(
    db: Session,
    brief: Brief,
    store: ServiceStore,
    run: Run,
    text: str,
    selected: Any,
    job_id: UUID | None = None,
) -> _Outcome:
    chosen = {str(k): str(v) for k, v in selected.items()} if isinstance(selected, dict) else None

    def finish(before: Bundle, after: Bundle, stock: dict[str, str]) -> Finished:
        """The picture step of an edit: stock photos it asked for, then AI pictures for the empty slots it
        added or re-described (when the owner is asking about pictures). Never fails the edit."""
        painted, report = pictures.paint_edit_pictures(
            db,
            tenant_id=store.tenant_id,
            site_id=store.site_id,
            user_id=store.user_id,
            before=before,
            after=after,
            brief=brief,
            run=run,
            message=text,
            stock_requests=stock,
            job_id=job_id,
        )
        run.pictures = report.detail()
        note = report.note(brief, asked=pictures.wants_pictures(text) or pictures.wants_stock(text))
        return Finished(
            painted,
            note,
            report.ops,
            ran=bool(report.targets or report.attempted()),
            sampled=list(report.sample_slots),
        )

    def place(after: Bundle, use: dict[str, int]) -> owner_images.Placed:
        return owner_images.place_owner_images(
            db,
            tenant_id=store.tenant_id,
            site_id=store.site_id,
            bundle=after,
            requests=use,
            images=brief.images,
        )

    outcome = edit_bundle(brief, store, run, text, chosen, finish, place)
    return _Outcome(outcome.kind, outcome.reply, outcome.version)


def _finish_ok(
    db: Session,
    job_id: UUID,
    kind: SiteJobKind,
    run: Run,
    outcome: _Outcome,
    thread: RequestThread,
    text: str,
    started: float,
) -> JobResult:
    changed = outcome.saved is not None
    brief_text = (
        thread.project_brief
        if outcome.kind == "restored"
        else update_project_brief(run, thread.project_brief, text, outcome.reply, changed=changed)
    )
    locked = legacy._lock_running(db, job_id)
    seconds = time.monotonic() - started
    if locked is None:
        raise JobClosed()  # reaped or cancelled while it ran: that state stands
    if brief_text != thread.project_brief:
        save_site_brief(db, locked.tenant_id, locked.site_id, brief_text)
    if (
        run.pictures
    ):  # what the picture step did, for the job status (a new dict: JSON change tracking)
        locked.request = {**(locked.request or {}), "pictures": run.pictures}
    usage = run.meter.usage
    who = _who(kind)
    spend = {
        "provider": who["provider"],
        "model": who["model"],
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "reasoning_tokens": usage.reasoning_tokens,
        "cost_usd": Decimal(str(run.usd)),
        "latency_ms": int(seconds * 1000),
    }
    if outcome.kind == "declined":
        # An answer or a question: nothing changed, so it is free. Cost still recorded.
        ledger.record_declined(db, locked, code="no_change", **spend)
        credit_ledger.release_credits(db, locked)
        spent = 0
    else:
        ledger.record_success(
            db,
            locked,
            result_version_id=outcome.saved.version_id if outcome.saved else None,
            **spend,
        )
        spent = credit_ledger.settle_credits(
            db, locked, run.usd if outcome.kind != "restored" else 0.0
        )
    return JobResult(
        locked.status.value,
        version_id=outcome.saved.version_id if outcome.saved else None,
        version_no=outcome.saved.number if outcome.saved else None,
        reply=outcome.reply,
        project_brief=brief_text,
        credits_spent=spent,
        usd=run.usd,
        seconds=seconds,
    )


def _announce(db: Session, job_id: UUID, sink: JobSink, result: JobResult) -> None:
    """The ending of a job that finished, sent once its row is committed: the credits the customer has
    left, then the one terminal call that saves the reply and emits `done`."""
    job = db.get(SiteGenerationJob, job_id)
    snap = credit_ledger.snapshot(db, job.tenant_id)
    safe_emit(sink)(credits_event(snap.spent, snap.remaining))
    try:
        sink.finish_ok(text=result.reply, version_id=result.version_id)
    except Exception:  # noqa: BLE001 - the row is already closed; the customer can refetch
        logger.exception("site engine job {}: finish_ok failed", job_id)


def _finish_failed_once(sink: JobSink, code: str, message: str) -> None:
    try:
        sink.finish_failed(code=code, message=message)
    except Exception:  # noqa: BLE001 - the row is already closed
        logger.exception("site engine: finish_failed({}) failed", code)
