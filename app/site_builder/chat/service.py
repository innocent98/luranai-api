"""The chat-first project API's business logic (stream S4): projects, threads, messages, jobs, history.

A project IS a `sites` row. Everything here is scoped to the caller's tenant and answers 404 for
another tenant's row exactly like a missing one. The router is thin; this module owns the order of
checks that makes a request safe to retry and safe to race:

  1. an idempotent replay (same `Idempotency-Key`) answers first and never re-checks state;
  2. the per-tenant advisory lock is taken, then the one-job-per-project rule and the head check;
  3. the credits gate, then the plan limits (`ledger.reserve_job`), then the rows, then COMMIT;
  4. only after the commit is the runner told (`JobRunner.submit`), so a worker never sees a job
     that is not durable.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import (
    Site,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    SiteVersion,
)
from app.db.models.site_chat import ChatRole, SiteMessage, SiteThread
from app.schemas.user import UserResponse
from app.services.entitlements import Entitlements
from app.services.plan_catalog import upgrade_tier_for
from app.db.models.tenant import Tenant
from app.site_builder import ledger, naming, usage
from app.site_builder.chat import attachments as chat_attachments
from app.site_builder.chat.runner import (
    ENGINE_UNAVAILABLE,
    ENGINE_UNAVAILABLE_MESSAGE,
    ChatJob,
    get_runner,
)
from app.site_builder.chat.sink import sink_for
from app.site_builder.errors import SiteError, site_not_found
from app.site_builder.service import DEFAULT_VERSION_PAGE, SiteService

MESSAGE_PAGE = 30
DEFAULT_THREAD_TITLE = "New chat"
PICTURE_THREAD_TITLE = "Attached picture"
# What the engine is told when the owner sent pictures and no words (the saved message text stays empty).
IMAGE_ONLY_TEXT = (
    "(The owner attached the picture(s) below without writing anything. Work out from the picture(s) "
    "what they most likely want. If it is not clear whether to rebuild a design or to use a picture on "
    "the site, ask one short question and change nothing.)"
)
THREAD_TITLE_MAX = 80
ACTIVE = (SiteJobStatus.QUEUED, SiteJobStatus.RUNNING)
# Kinds that count as "a job in flight on this project". QA runs are internal and never block.
BLOCKING_KINDS = (SiteJobKind.GENERATE, SiteJobKind.EDIT, SiteJobKind.IMAGE)


def thread_not_found() -> SiteError:
    return SiteError(404, "thread_not_found", "Thread not found")


def job_not_found() -> SiteError:
    return SiteError(404, "job_not_found", "Job not found")


def digest_of(*parts: Any) -> str:
    raw = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _title_from(text: str) -> str:
    one_line = " ".join(text.split())
    return one_line[:THREAD_TITLE_MAX] or DEFAULT_THREAD_TITLE


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class ChatService:
    def __init__(self, db: Session, user: UserResponse, entitlements: Entitlements) -> None:
        self.db = db
        self.user = user
        self.tenant_id = user.tenant_id
        self.ent = entitlements
        self.sites = SiteService(db)

    # --- credits ------------------------------------------------------------------------------

    def credits(self) -> dict:
        allowance = self.ent.limit("site_credits")
        spent = usage.credits_spent(self.db, self.tenant_id)
        _, resets = usage.month_bounds()
        image_limit = self.ent.limit("site_ai_images")
        enabled = bool(settings.SITE_AI_IMAGES_ENABLED)
        images_used = usage.count_jobs(self.db, self.tenant_id, SiteJobKind.IMAGE)
        return {
            "allowance": allowance,
            "spent": spent,
            "remaining": None if allowance is None else max(0, allowance - spent),
            "resets_at": resets.isoformat(),
            "subscription_tier": self.ent.tier,
            "upgrade_tier": upgrade_tier_for(self.ent.tier),
            "chat_images": chat_attachments.limits(),
            "ai_images": {
                "enabled": enabled,
                "limit": image_limit,
                "used": images_used,
                "credits_per_image": image_credits() if enabled else None,
                "remaining": (None if image_limit is None else max(image_limit - images_used, 0)),
            },
        }

    def require_credits(self, *, at_least: int = 1) -> None:
        """402 `credits_exhausted` when the month's allowance cannot cover another job."""
        allowance = self.ent.limit("site_credits")
        if allowance is None:
            return
        spent = usage.credits_spent(self.db, self.tenant_id)
        if allowance - spent >= at_least:
            return
        _, resets = usage.month_bounds()
        raise SiteError(
            402,
            "credits_exhausted",
            "You have used all of this month's website credits.",
            allowance=allowance,
            spent=spent,
            remaining=max(0, allowance - spent),
            resets_at=resets.isoformat(),
            subscription_tier=self.ent.tier,
            upgrade_tier=upgrade_tier_for(self.ent.tier),
            upgrade_url="/dashboard/billing",
        )

    # --- projects -----------------------------------------------------------------------------

    def project_dict(
        self,
        site: Site,
        extras: dict | None = None,
        pages: list[dict] | None = None,
        numbers: dict | None = None,
    ) -> dict:
        out = self.sites.site_dict(site, numbers)
        out.pop("blueprint", None)
        if extras is None:
            extras = self._extras([site.id]).get(site.id, {})
        out["thread_count"] = extras.get("thread_count", 0)
        out["last_message_at"] = _iso(extras.get("last_message_at"))
        out["active_job_id"] = str(extras["active_job_id"]) if extras.get("active_job_id") else None
        out["pages"] = self._pages([site]).get(site.id, []) if pages is None else pages
        return out

    def _pages(self, sites: list[Site]) -> dict[UUID, list[dict]]:
        """`[{path, title}]` of each project's head bundle, in the bundle's order. A project with no
        head, or a head the old spec generator wrote (no bundle), has none. The stored bundle was
        validated when it was saved, so it is read as plain data."""
        heads = {s.draft_version_id: s.id for s in sites if s.draft_version_id}
        out: dict[UUID, list[dict]] = {s.id: [] for s in sites}
        if not heads:
            return out
        for version_id, bundle in self.db.execute(
            select(SiteVersion.id, SiteVersion.bundle).where(SiteVersion.id.in_(list(heads)))
        ):
            pages = (bundle or {}).get("pages") or []
            out[heads[version_id]] = [
                {"path": page["path"], "title": page["title"]} for page in pages
            ]
        return out

    def _extras(self, site_ids: list[UUID]) -> dict[UUID, dict]:
        out: dict[UUID, dict] = {sid: {} for sid in site_ids}
        if not site_ids:
            return out
        for site_id, count in self.db.execute(
            select(SiteThread.site_id, func.count())
            .where(SiteThread.tenant_id == self.tenant_id, SiteThread.site_id.in_(site_ids))
            .group_by(SiteThread.site_id)
        ):
            out[site_id]["thread_count"] = count
        for site_id, last in self.db.execute(
            select(SiteThread.site_id, func.max(SiteMessage.created_at))
            .join(SiteMessage, SiteMessage.thread_id == SiteThread.id)
            .where(SiteThread.tenant_id == self.tenant_id, SiteThread.site_id.in_(site_ids))
            .group_by(SiteThread.site_id)
        ):
            out[site_id]["last_message_at"] = last
        for job in self.db.execute(
            select(SiteGenerationJob)
            .where(
                SiteGenerationJob.tenant_id == self.tenant_id,
                SiteGenerationJob.site_id.in_(site_ids),
                SiteGenerationJob.kind.in_(BLOCKING_KINDS),
                SiteGenerationJob.status.in_(ACTIVE),
            )
            .order_by(SiteGenerationJob.created_at)
        ).scalars():
            out[job.site_id]["active_job_id"] = job.id
        return out

    def list_projects(self) -> list[dict]:
        sites = self.sites.list_sites(self.tenant_id)
        extras = self._extras([s.id for s in sites])
        pages = self._pages(sites)
        numbers = self.sites.version_numbers(
            {v for s in sites for v in (s.draft_version_id, s.published_version_id)}
        )
        rows = [
            self.project_dict(s, extras.get(s.id, {}), pages.get(s.id, []), numbers) for s in sites
        ]
        rows.sort(key=lambda r: r["last_message_at"] or r["created_at"] or "", reverse=True)
        return rows

    def get_project(self, site_id: UUID) -> dict:
        return self.project_dict(self.sites.get(self.tenant_id, site_id))

    def active_job(self, site_id: UUID) -> SiteGenerationJob | None:
        return self.db.execute(
            select(SiteGenerationJob)
            .where(
                SiteGenerationJob.tenant_id == self.tenant_id,
                SiteGenerationJob.site_id == site_id,
                SiteGenerationJob.kind.in_(BLOCKING_KINDS),
                SiteGenerationJob.status.in_(ACTIVE),
            )
            .order_by(SiteGenerationJob.created_at)
            .limit(1)
        ).scalar_one_or_none()

    def require_idle(self, site_id: UUID) -> None:
        """One build, edit or picture job per project at a time: 409 `job_in_progress`."""
        running = self.active_job(site_id)
        if running is not None:
            raise SiteError(
                409,
                "job_in_progress",
                "Your website is being updated. Wait for it to finish.",
                job_id=str(running.id),
            )

    def require_head(self, site: Site, base_version_id: UUID | None) -> None:
        if base_version_id is None or base_version_id == site.draft_version_id:
            return
        number = (
            self.sites.version_numbers({site.draft_version_id}).get(site.draft_version_id)
            if site.draft_version_id
            else None
        )
        raise SiteError(
            409,
            "site_changed",
            "The site changed since you started this edit. Reload and try again.",
            head_version_id=str(site.draft_version_id) if site.draft_version_id else None,
            head_version_no=number,
        )

    # --- starting a job (shared by create, message, image) ----------------------------------

    def _replay(
        self, key: str, kind_ok: tuple[SiteJobKind, ...], digest: str, site_id: UUID | None
    ):
        prior = ledger.find_by_key(self.db, self.tenant_id, key)
        if prior is None:
            return None
        request = prior.request or {}
        if (
            prior.kind not in kind_ok
            or request.get("digest") != digest
            or (site_id is not None and prior.site_id != site_id)
            or prior.site_id is None
        ):
            raise SiteError(
                409,
                "idempotency_key_reused",
                "That Idempotency-Key was already used for a different request.",
            )
        return prior

    def _reserve(
        self, kind: SiteJobKind, site_id: UUID, key: str, request: dict
    ) -> tuple[SiteGenerationJob, bool]:
        return ledger.reserve_job(
            self.db,
            self.ent,
            kind,
            site_id=site_id,
            user_id=self.user.id,
            idempotency_key=key,
            request=request,
        )

    def _submit(self, chat_job: ChatJob) -> None:
        """After the commit: hand the job to the engine. A runner that raises ends the job as
        `engine_unavailable` (free for the customer) instead of leaving it queued forever."""
        sink = sink_for(chat_job, db=self.db)
        try:
            get_runner().submit(chat_job, sink)
        except Exception:  # noqa: BLE001 - whatever the engine does, the customer gets an answer
            logger.exception("runner refused job {}", chat_job.job_id)
            sink.finish_failed(code=ENGINE_UNAVAILABLE, message=ENGINE_UNAVAILABLE_MESSAGE)

    # --- create project -----------------------------------------------------------------------

    def attachments(self) -> chat_attachments.AttachmentService:
        return chat_attachments.AttachmentService(self.db, self.tenant_id, self.user.id)

    def create_project(
        self, prompt: str, key: str, attachment_ids: list[UUID] | None = None
    ) -> tuple[dict, bool]:
        prompt = prompt.strip()
        ids = list(dict.fromkeys(attachment_ids or []))
        if not prompt and not ids:
            raise SiteError(422, "prompt_empty", "Tell us about the website you want.")
        digest = digest_of("create", prompt, [str(i) for i in ids])
        prior = self._replay(key, (SiteJobKind.GENERATE,), digest, None)
        if prior is not None:
            return self._created_body(prior), False

        try:
            pictures = self.attachments().claim(ids)
        except SiteError as refused:
            # The same request sent twice at once: the first one won the picture and started the job.
            if refused.code == "attachment_already_used":
                prior = self._replay(key, (SiteJobKind.GENERATE,), digest, None)
                if prior is not None:
                    return self._created_body(prior), False
            raise
        self.require_credits()
        thread_id, message_id = uuid4(), uuid4()
        try:
            with self.db.begin_nested():  # a refusal below must not leave an empty project behind
                # The title and the web address come from the BUSINESS name, not from the request text.
                site = self.sites.create(
                    self.tenant_id,
                    self.user.id,
                    self.ent,
                    name=naming.initial_site_name(self.db.get(Tenant, self.tenant_id), prompt),
                    slug_fallback=naming.name_from_prompt(prompt),
                )
                request = {
                    "chat": 1,
                    "digest": digest,
                    "thread_id": str(thread_id),
                    "message_id": str(message_id),
                }
                if ids:
                    request["attachment_ids"] = [str(i) for i in ids]
                job, created = self._reserve(SiteJobKind.GENERATE, site.id, key, request)
                if not created:
                    raise _LostRace(job)
                self._add_thread_and_message(
                    site.id,
                    thread_id,
                    message_id,
                    job.id,
                    _title_from(prompt) if prompt else PICTURE_THREAD_TITLE,
                    prompt,
                    None,
                    None,
                )
                self.attachments().link(pictures, site.id, message_id)
        except _LostRace as race:
            return self._created_body(race.job), False
        self.db.commit()
        self._submit(
            ChatJob(
                job_id=job.id,
                tenant_id=self.tenant_id,
                site_id=site.id,
                kind="generate",
                text=prompt or IMAGE_ONLY_TEXT,
                user_id=self.user.id,
                thread_id=thread_id,
                message_id=message_id,
                attachment_ids=[str(i) for i in ids] or None,
            )
        )
        return self._created_body(job), True

    @staticmethod
    def _created_body(job: SiteGenerationJob) -> dict:
        request = job.request or {}
        return {
            "site_id": str(job.site_id),
            "thread_id": request.get("thread_id"),
            "job_id": str(job.id),
            "message_id": request.get("message_id"),
        }

    def _add_thread_and_message(
        self,
        site_id: UUID,
        thread_id: UUID,
        message_id: UUID,
        job_id: UUID,
        title: str,
        text: str,
        selected: dict | None,
        version_id: UUID | None,
    ) -> None:
        self.db.add(
            SiteThread(id=thread_id, site_id=site_id, tenant_id=self.tenant_id, title=title)
        )
        self.db.flush()
        self._add_user_message(message_id, thread_id, job_id, text, selected, version_id)

    def _add_user_message(
        self,
        message_id: UUID,
        thread_id: UUID,
        job_id: UUID,
        text: str,
        selected: dict | None,
        version_id: UUID | None,
    ) -> None:
        self.db.add(
            SiteMessage(
                id=message_id,
                thread_id=thread_id,
                tenant_id=self.tenant_id,
                role=ChatRole.USER,
                text=text,
                selected=selected,
                version_id=version_id,
                job_id=job_id,
            )
        )
        self.db.flush()

    # --- threads ------------------------------------------------------------------------------

    def get_thread(self, thread_id: UUID) -> SiteThread:
        thread = self.db.execute(
            select(SiteThread).where(
                SiteThread.id == thread_id, SiteThread.tenant_id == self.tenant_id
            )
        ).scalar_one_or_none()
        if thread is None:
            raise thread_not_found()
        return thread

    def thread_dict(self, thread: SiteThread, count: int, last: datetime | None) -> dict:
        return {
            "id": str(thread.id),
            "site_id": str(thread.site_id),
            "title": thread.title,
            "message_count": count,
            "last_message_at": _iso(last),
            "created_at": _iso(thread.created_at),
        }

    def list_threads(self, site_id: UUID) -> list[dict]:
        self.sites.get(self.tenant_id, site_id)
        threads = list(
            self.db.execute(
                select(SiteThread).where(
                    SiteThread.site_id == site_id, SiteThread.tenant_id == self.tenant_id
                )
            ).scalars()
        )
        stats = {
            tid: (n, last)
            for tid, n, last in self.db.execute(
                select(SiteMessage.thread_id, func.count(), func.max(SiteMessage.created_at))
                .where(
                    SiteMessage.tenant_id == self.tenant_id,
                    SiteMessage.thread_id.in_([t.id for t in threads] or [None]),
                )
                .group_by(SiteMessage.thread_id)
            )
        }
        rows = [self.thread_dict(t, *stats.get(t.id, (0, None))) for t in threads]
        rows.sort(key=lambda r: r["last_message_at"] or r["created_at"] or "", reverse=True)
        return rows

    def create_thread(self, site_id: UUID, title: str | None) -> dict:
        self.sites.get(self.tenant_id, site_id)
        thread = SiteThread(
            site_id=site_id,
            tenant_id=self.tenant_id,
            title=(title or "").strip() or DEFAULT_THREAD_TITLE,
        )
        self.db.add(thread)
        self.db.flush()
        out = self.thread_dict(thread, 0, None)
        self.db.commit()
        return out

    # --- messages -----------------------------------------------------------------------------

    def message_dict(
        self,
        message: SiteMessage,
        numbers: dict[UUID, int],
        pictures: dict[UUID, list[dict]] | None = None,
    ) -> dict:
        return {
            "id": str(message.id),
            "thread_id": str(message.thread_id),
            "role": message.role.value,
            "text": message.text,
            "selected": message.selected,
            "version_id": str(message.version_id) if message.version_id else None,
            "version_no": numbers.get(message.version_id) if message.version_id else None,
            "job_id": str(message.job_id) if message.job_id else None,
            "error_code": message.error_code,
            "attachments": (pictures or {}).get(message.id, []),
            "created_at": _iso(message.created_at),
        }

    def list_messages(
        self, thread_id: UUID, *, limit: int = MESSAGE_PAGE, before: UUID | None = None
    ) -> tuple[list[dict], UUID | None, UUID | None]:
        thread = self.get_thread(thread_id)
        limit = max(1, min(limit, 100))
        stmt = (
            select(SiteMessage)
            .where(SiteMessage.thread_id == thread.id, SiteMessage.tenant_id == self.tenant_id)
            .order_by(SiteMessage.created_at.desc(), SiteMessage.id.desc())
            .limit(limit + 1)
        )
        if before is not None:
            anchor = self.db.execute(
                select(SiteMessage).where(
                    SiteMessage.id == before, SiteMessage.thread_id == thread.id
                )
            ).scalar_one_or_none()
            if anchor is not None:
                stmt = stmt.where(
                    (SiteMessage.created_at < anchor.created_at)
                    | ((SiteMessage.created_at == anchor.created_at) & (SiteMessage.id < anchor.id))
                )
        rows = list(self.db.execute(stmt).scalars())
        more = len(rows) > limit
        page = rows[:limit]
        next_before = page[-1].id if more and page else None
        numbers = self.sites.version_numbers({m.version_id for m in page if m.version_id})
        active = self.active_job(thread.site_id)
        pictures = self.attachments().by_message([m.id for m in page if m.role == ChatRole.USER])
        data = [self.message_dict(m, numbers, pictures) for m in reversed(page)]
        return data, next_before, (active.id if active else None)

    def send_message(
        self,
        thread_id: UUID,
        text: str,
        selected: dict | None,
        base_version_id: UUID | None,
        key: str,
        attachment_ids: list[UUID] | None = None,
    ) -> tuple[dict, bool]:
        thread = self.get_thread(thread_id)
        text = text.strip()
        ids = list(dict.fromkeys(attachment_ids or []))
        if not text and not ids:
            raise SiteError(422, "message_empty", "Write what you would like to change.")
        digest = digest_of(
            "message", str(thread.id), text, selected, str(base_version_id), [str(i) for i in ids]
        )
        prior = self._replay(key, (SiteJobKind.GENERATE, SiteJobKind.EDIT), digest, thread.site_id)
        if prior is not None:
            return self._accepted_body(prior), False
        try:
            pictures = self.attachments().claim(ids)
        except SiteError as refused:
            if refused.code == "attachment_already_used":
                prior = self._replay(
                    key, (SiteJobKind.GENERATE, SiteJobKind.EDIT), digest, thread.site_id
                )
                if prior is not None:
                    return self._accepted_body(prior), False
            raise

        ledger.lock_tenant(self.db, self.tenant_id, "jobs")
        site = self.sites.get(self.tenant_id, thread.site_id, for_update=True)
        self.require_idle(site.id)
        self.require_head(site, base_version_id)
        self.require_credits()
        kind = SiteJobKind.GENERATE if site.draft_version_id is None else SiteJobKind.EDIT
        message_id = uuid4()
        request = {
            "chat": 1,
            "digest": digest,
            "thread_id": str(thread.id),
            "message_id": str(message_id),
            "selected": selected,
            "base_version_id": str(base_version_id) if base_version_id else None,
        }
        if ids:
            request["attachment_ids"] = [str(i) for i in ids]
        job, created = self._reserve(kind, site.id, key, request)
        if not created:
            return self._accepted_body(job), False
        self._add_user_message(message_id, thread.id, job.id, text, selected, site.draft_version_id)
        self.attachments().link(pictures, site.id, message_id)
        if thread.title == DEFAULT_THREAD_TITLE:
            thread.title = _title_from(text) if text else PICTURE_THREAD_TITLE
        self.db.commit()
        self._submit(
            ChatJob(
                job_id=job.id,
                tenant_id=self.tenant_id,
                site_id=site.id,
                kind=kind.value,
                text=text or IMAGE_ONLY_TEXT,
                user_id=self.user.id,
                thread_id=thread.id,
                message_id=message_id,
                selected=selected,
                base_version_id=site.draft_version_id,
                attachment_ids=[str(i) for i in ids] or None,
            )
        )
        return self._accepted_body(job), True

    @staticmethod
    def _accepted_body(job: SiteGenerationJob) -> dict:
        return {"job_id": str(job.id), "message_id": (job.request or {}).get("message_id")}

    # --- jobs ---------------------------------------------------------------------------------

    def get_job_row(self, job_id: UUID) -> SiteGenerationJob:
        job = self.db.execute(
            select(SiteGenerationJob).where(
                SiteGenerationJob.id == job_id,
                SiteGenerationJob.tenant_id == self.tenant_id,
                SiteGenerationJob.kind.in_(BLOCKING_KINDS),
            )
        ).scalar_one_or_none()
        if job is None or job.site_id is None:
            raise job_not_found()
        return job

    def job_dict(self, job: SiteGenerationJob) -> dict:
        numbers = (
            self.sites.version_numbers({job.result_version_id}) if job.result_version_id else {}
        )
        active = job.status in ACTIVE
        return {
            "id": str(job.id),
            "kind": job.kind.value,
            "status": job.status.value,
            "site_id": str(job.site_id),
            "thread_id": (job.request or {}).get("thread_id"),
            "result_version_id": str(job.result_version_id) if job.result_version_id else None,
            "result_version_no": numbers.get(job.result_version_id),
            "error": (
                {"code": job.error_code, "message": job.error_message or ""}
                if job.status == SiteJobStatus.FAILED
                else None
            ),
            "duration_ms": job.latency_ms,
            "pictures": (job.request or {}).get("pictures"),
            "poll_after_ms": 2000 if active else None,
            "created_at": _iso(job.created_at),
            "started_at": _iso(job.started_at),
            "finished_at": _iso(job.finished_at),
        }

    # --- versions (linear history) ------------------------------------------------------------

    def version_dict(self, version: SiteVersion, site: Site) -> dict:
        return {
            "id": str(version.id),
            "version_no": version.version_no,
            "author_type": version.author_type.value,
            "source": version.source.value,
            "parent_version_id": (
                str(version.parent_version_id) if version.parent_version_id else None
            ),
            "message_id": str(version.message_id) if version.message_id else None,
            "note": version.note,
            "summary": version.summary,
            "is_draft": version.id == site.draft_version_id,
            "is_published": version.id == site.published_version_id,
            "created_at": _iso(version.created_at),
        }

    def list_versions(
        self, site_id: UUID, *, limit: int = DEFAULT_VERSION_PAGE, before: int | None = None
    ) -> tuple[list[dict], int | None]:
        site = self.sites.get(self.tenant_id, site_id)
        rows, next_before = self.sites.list_versions(
            self.tenant_id, site_id, limit=limit, before=before
        )
        return [self.version_dict(v, site) for v in rows], next_before

    def restore(self, site_id: UUID, version_id: UUID) -> dict:
        """Restoring writes a NEW head that copies the old one (history stays linear)."""
        ledger.lock_tenant(self.db, self.tenant_id, "jobs")
        site = self.sites.get(self.tenant_id, site_id)
        self.sites.get_version(self.tenant_id, site_id, version_id)  # 404 before 409
        self.require_idle(site_id)
        version = self.sites.restore(self.tenant_id, site_id, version_id, self.user.id)
        self.db.commit()
        self.db.refresh(site)
        return {"version": self.version_dict(version, site), "project": self.project_dict(site)}


class _LostRace(Exception):
    """Another request with the same key created the job first; roll the savepoint back."""

    def __init__(self, job: SiteGenerationJob) -> None:
        super().__init__("idempotency race")
        self.job = job


def image_credits() -> int:
    """What a picture typically costs in credits (shown before generating; the job is metered)."""
    credit = Decimal(str(settings.SITE_CREDIT_USD))
    if credit <= 0:
        return 0
    return max(1, math.ceil(Decimal(str(settings.SITE_AI_IMAGE_COST_USD)) / credit))


__all__ = [
    "ChatService",
    "digest_of",
    "image_credits",
    "job_not_found",
    "site_not_found",
    "thread_not_found",
]
