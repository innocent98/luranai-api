"""The seam between the chat API (stream S4) and the generation engine (stream S3).

S4 owns everything that must be atomic with the request: the idempotency key, the one-job-per-project
lock, the plan and credit gates, the ledger row, the saved user message. When all of that is committed it
calls `JobRunner.submit(job, sink)` and answers 202. The runner owns the model work; it reports back
through a `JobSink`. S3's `EngineJobRunner` (`app/site_builder/engine/jobs.py`) is the default; `UnavailableRunner`
answers every job with `engine_unavailable` and is installed explicitly (`set_runner`), by tests only.

Runner contract (S3 reads this):

1. `submit` returns quickly. It must not call a model. A queue-based runner serialises the job
   (`ChatJob.to_dict`) onto the Site Builder arq queue and returns; the worker rebuilds it with
   `ChatJob.from_dict` and creates its own sink with `app.site_builder.chat.sink.sink_for(job)`. The `sink`
   passed to `submit` is only for in-process runners (it holds the request's session).
2. The job row (`site_generation_jobs`) is already `queued`. The runner marks it running and, when the
   work ends, closes it with `ledger.record_success` / `record_failure` (cost and tokens recorded; a
   failed job is free for the tenant).
3. AFTER the row is closed and committed, the runner calls exactly one of `sink.finish_ok(...)` or
   `sink.finish_failed(...)`. They save the assistant message and emit the terminal event (`done` /
   `error`), so a client that refetches on the terminal event always sees the final state.
4. Between start and finish the runner may call `sink.emit(event)` with any of the non-terminal events of
   plan 2.5 (`design_direction`, `message_delta`, `section_ready`, `version_saved`, `credits`).
5. The runner never raises into the caller of `submit` for a job failure: it ends the job through the
   sink. (An exception from `submit` itself is treated by S4 as `engine_unavailable`.)
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

from loguru import logger

ENGINE_UNAVAILABLE = "engine_unavailable"
ENGINE_UNAVAILABLE_MESSAGE = "The website builder is not available yet."

JobKindName = Literal["generate", "edit", "image"]


@dataclass(frozen=True)
class ChatJob:
    """Everything the engine needs to run one job, all plain values (safe to queue as JSON)."""

    job_id: UUID
    tenant_id: UUID
    site_id: UUID
    kind: JobKindName
    text: str  # the prompt, the customer's message, or the picture prompt
    user_id: UUID | None = None
    thread_id: UUID | None = None
    message_id: UUID | None = None  # the saved user message (None for an image job)
    selected: dict[str, str] | None = None  # {"page": "/", "id": "hero"} from the preview
    base_version_id: UUID | None = None  # the head the customer was looking at, if they said
    attachment_ids: list[str] | None = None  # pictures sent with the message (chat_attachments ids)
    slot: str | None = None  # image jobs: the slot to fill
    alt: str | None = None  # image jobs: the alt text to store with the picture

    def to_dict(self) -> dict[str, Any]:
        return {k: (str(v) if isinstance(v, UUID) else v) for k, v in asdict(self).items()}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ChatJob:
        uuids = (
            "job_id",
            "tenant_id",
            "site_id",
            "user_id",
            "thread_id",
            "message_id",
            "base_version_id",
        )
        values = {k: (UUID(v) if k in uuids and v else v) for k, v in data.items()}
        return cls(**values)


class JobSink(Protocol):
    """How a runner reports progress and the ending of one job (S4 implements it)."""

    def emit(self, event: Mapping[str, Any]) -> None:
        """Append a non-terminal event (validated; `done` and `error` are refused here)."""

    def finish_ok(self, *, text: str, version_id: UUID | None) -> None:
        """Save the assistant reply (`text`) tied to `version_id`, then emit `done`."""

    def finish_failed(self, *, code: str, message: str) -> None:
        """Save a failure message (`message` is plain English for the customer, `code` is kept on
        the message), then emit `error`. Also closes the ledger row as failed if the runner did not.
        """


class JobRunner(Protocol):
    #: True only for the placeholder that answers `engine_unavailable`.
    is_stub: bool

    def submit(self, job: ChatJob, sink: JobSink) -> None: ...


class UnavailableRunner:
    """A stand-in that ends every job with `error{code:'engine_unavailable'}`.

    NOT a production state, and no longer the default (`_default_runner` is the engine); tests install
    it with `set_runner`. `get_runner()` logs a warning whenever it is the runner in use.
    """

    is_stub = True

    def submit(self, job: ChatJob, sink: JobSink) -> None:
        sink.finish_failed(code=ENGINE_UNAVAILABLE, message=ENGINE_UNAVAILABLE_MESSAGE)


_runner: JobRunner | None = None
_warned = False


def get_runner() -> JobRunner:
    """The runner in use. S3 changes `_default_runner` to build its engine."""
    global _warned
    runner = _runner or _default_runner()
    if getattr(runner, "is_stub", False) and not _warned:
        _warned = True
        logger.warning(
            "site chat: the engine is the engine_unavailable stub; every chat job will fail "
            "(stream S3 must replace it before customers use the builder)"
        )
    return runner


def set_runner(runner: JobRunner | None) -> None:
    """Install a runner (tests, or the engine at startup); `None` restores the default."""
    global _runner
    _runner = runner


def _default_runner() -> JobRunner:
    from app.site_builder.engine.jobs import EngineJobRunner

    return EngineJobRunner()
