"""The concrete `JobSink`: what the engine calls to talk to the customer and to close its job.

`finish_ok` / `finish_failed` do three things in this order, so a customer who reloads at any moment
sees a consistent picture: (1) close the ledger row if the runner has not (a failed job is free),
(2) write the assistant message that tells the story, commit, (3) emit the terminal event
(`done` / `error`). The database is the truth; the stream is the fast path to it. If the process dies
between 2 and 3 the events endpoint synthesises the terminal event from the job row.

A sink works with the session it is given (the request's, used by the synchronous stub) or opens a
short-lived one per call (used by a queue worker through `sink_for`), so it is safe to rebuild in a
different process from `ChatJob.to_dict()`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.site import SiteGenerationJob, SiteJobStatus
from app.db.models.site_chat import ChatRole, SiteMessage
from app.site_builder import ledger
from app.site_builder.chat import events
from app.site_builder.chat.runner import ChatJob
from app.site_builder.chat.events import TERMINAL_TYPES, StreamClosed

_ACTIVE = (SiteJobStatus.QUEUED, SiteJobStatus.RUNNING)


def _session_factory() -> Session:
    from app.db.session import SessionLocal

    return SessionLocal()


class ChatJobSink:
    def __init__(
        self, job: ChatJob, db: Session | None = None, factory: Callable[[], Session] | None = None
    ):
        self._job = job
        self._db = db
        self._factory = factory or _session_factory

    @contextmanager
    def _session(self):
        if self._db is not None:
            yield self._db
            return
        session = self._factory()
        try:
            yield session
        finally:
            session.close()

    # --- JobSink ------------------------------------------------------------------------------

    def emit(self, event: Mapping[str, Any]) -> None:
        if event.get("type") in TERMINAL_TYPES:
            raise ValueError("a runner ends a job with finish_ok / finish_failed, not emit")
        try:
            events.emit(self._job.job_id, event)
        except StreamClosed:
            logger.warning("job {} emitted after its end; dropped", self._job.job_id)

    def finish_ok(self, *, text: str, version_id: UUID | None) -> None:
        with self._session() as db:
            self._write_assistant(db, text=text, version_id=version_id, error_code=None)
            db.commit()
        self._terminal({"type": "done"})

    def finish_failed(self, *, code: str, message: str) -> None:
        with self._session() as db:
            job = db.get(SiteGenerationJob, self._job.job_id)
            if job is not None and job.status in _ACTIVE:
                ledger.record_failure(db, job, code=code, message=message)
            self._write_assistant(db, text=message, version_id=None, error_code=code)
            db.commit()
        self._terminal({"type": "error", "code": code, "message": message})

    # --- internals ----------------------------------------------------------------------------

    def _write_assistant(
        self, db: Session, *, text: str, version_id: UUID | None, error_code: str | None
    ) -> None:
        if self._job.thread_id is None:
            return  # picture jobs have no conversation
        exists = db.execute(
            select(SiteMessage.id).where(
                SiteMessage.job_id == self._job.job_id, SiteMessage.role == ChatRole.ASSISTANT
            )
        ).first()
        if exists is not None:
            return  # a redelivered job must not write its answer twice
        db.add(
            SiteMessage(
                thread_id=self._job.thread_id,
                tenant_id=self._job.tenant_id,
                role=ChatRole.ASSISTANT,
                text=text,
                version_id=version_id,
                job_id=self._job.job_id,
                error_code=error_code,
            )
        )
        db.flush()

    def _terminal(self, event: Mapping[str, Any]) -> None:
        try:
            events.emit(self._job.job_id, event)
        except StreamClosed:
            pass  # already ended: the first terminal event wins
        except Exception:  # noqa: BLE001 - Redis down must not undo a closed job
            logger.exception("could not publish the end of job {}", self._job.job_id)


def sink_for(
    job: ChatJob, db: Session | None = None, factory: Callable[[], Session] | None = None
) -> ChatJobSink:
    """The sink for `job`. A queue worker calls `sink_for(ChatJob.from_dict(payload))`."""
    return ChatJobSink(job, db, factory)
