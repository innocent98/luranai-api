"""Chat-first Site Builder API (`/api/v1/projects`, `/threads`, `/jobs`, `/credits`).

The contract is `app/schemas/site_chat.py` and `docs/fe-integration-guide-site-chat.md`. A project is
the existing `sites` row; this router is thin, the rules live in `app/site_builder/chat/service.py`.
Reads are open to any staff role, writes need a tenant admin. Every lookup is tenant-scoped: another
tenant's id answers 404, never 403. Errors are the module's flat `{code, message}` body (SiteError).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from fastapi.routing import APIRoute
from fastapi import APIRouter, Depends, File, Header, Query, Request, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from loguru import logger
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_current_user, get_db
from app.api.v1.endpoints.sites import (
    _IDEMPOTENCY_KEY,
    _entitlements,
    _limited,
    require_site_builder_enabled,
)
from app.db.models.site import SiteGenerationJob, SiteJobStatus
from app.core.config import settings
from app.schemas.site_chat import (
    CreateProjectRequest,
    CreateThreadRequest,
    GenerateImageRequest,
    SendMessageRequest,
    SetSlotRequest,
)
from app.schemas.user import UserResponse
from app.site_builder.chat import events
from app.site_builder.chat.events import TERMINAL_TYPES
from app.site_builder.chat.images import start_image_job
from app.site_builder.chat.service import MESSAGE_PAGE, ChatService
from app.site_builder.chat.slots import SlotService
from app.site_builder.errors import SiteError
from app.site_builder.service import DEFAULT_VERSION_PAGE, MAX_VERSION_PAGE
from app.utils.http_rate_limiter import site_edit_rate_limiter, site_ops_rate_limiter

router = APIRouter(dependencies=[Depends(require_site_builder_enabled)])

_edit_limit = _limited(site_edit_rate_limiter, "edit")
_upload_limit = _limited(site_ops_rate_limiter, "upload")

# SSE tuning. A read blocks up to READ_BLOCK_MS; a quiet stream gets a comment line so proxies keep
# the connection; the whole stream ends after MAX_STREAM_S and the browser reconnects with its
# Last-Event-ID (nothing is lost, the stream keeps the events for 24 h).
READ_BLOCK_MS = 15_000
MAX_STREAM_S = 20 * 60
RETRY_MS = 3000


class _CappedBody(APIRoute):
    """Refuse an upload whose declared size is far over the limit BEFORE the form is parsed (the
    parser would otherwise spool the whole body to disk first). A request with no Content-Length
    (chunked) is still bounded by the reverse proxy's body limit and by the read cap below."""

    def limit_mb(self) -> int:
        return settings.SITE_UPLOAD_MAX_MB

    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            declared = request.headers.get("content-length", "")
            limit = self.limit_mb()
            cap = limit * 1024 * 1024 + 64 * 1024  # multipart overhead
            if declared.isdigit() and int(declared) > cap:
                raise SiteError(
                    413, "file_too_large", f"That picture is too big. The limit is {limit} MB."
                )
            return await original(request)

        return handler


class _CappedChatBody(_CappedBody):
    """The same guard with the smaller limit of pictures attached to a chat message."""

    def limit_mb(self) -> int:
        return settings.SITE_CHAT_IMAGE_MAX_MB


upload_router = APIRouter(route_class=_CappedBody)
attachment_router = APIRouter(route_class=_CappedChatBody)


def _require_key(idempotency_key: str | None, what: str) -> str:
    if not idempotency_key or not _IDEMPOTENCY_KEY.match(idempotency_key):
        raise SiteError(
            422,
            "idempotency_key_required",
            f"Send an Idempotency-Key header (8 to 80 letters, digits or - _ . :) so a retry cannot "
            f"use a second {what}.",
        )
    return idempotency_key


def reader(
    db: Session = Depends(get_db), user: UserResponse = Depends(get_current_user)
) -> ChatService:
    return ChatService(db, user, _entitlements(db, user))


def writer(
    db: Session = Depends(get_db), user: UserResponse = Depends(get_current_tenant_admin)
) -> ChatService:
    return ChatService(db, user, _entitlements(db, user))


# --- projects ---------------------------------------------------------------------------------


@router.post("/projects", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(_edit_limit)])
def create_project(
    body: CreateProjectRequest,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    chat: ChatService = Depends(writer),
):
    """Create a project from the first prompt and start building it. Follow `GET /jobs/{id}/events`."""
    key = _require_key(idempotency_key, "website")
    result, created = chat.create_project(body.prompt, key, body.attachment_ids)
    if not created:
        response.status_code = status.HTTP_200_OK
    return {"data": result}


@router.get("/projects")
def list_projects(chat: ChatService = Depends(reader)):
    return {"data": chat.list_projects()}


@router.get("/projects/{site_id}")
def get_project(site_id: UUID, chat: ChatService = Depends(reader)):
    return {"data": chat.get_project(site_id)}


# --- threads and messages ---------------------------------------------------------------------


@router.get("/projects/{site_id}/threads")
def list_threads(site_id: UUID, chat: ChatService = Depends(reader)):
    return {"data": chat.list_threads(site_id)}


@router.post("/projects/{site_id}/threads", status_code=status.HTTP_201_CREATED)
def create_thread(site_id: UUID, body: CreateThreadRequest, chat: ChatService = Depends(writer)):
    return {"data": chat.create_thread(site_id, body.title)}


@router.get("/threads/{thread_id}/messages")
def list_messages(
    thread_id: UUID,
    limit: int = Query(MESSAGE_PAGE, ge=1, le=100),
    before: UUID | None = Query(None, description="A message id: return messages older than it"),
    chat: ChatService = Depends(reader),
):
    data, next_before, active_job_id = chat.list_messages(thread_id, limit=limit, before=before)
    return {
        "data": data,
        "meta": {
            "next_before": str(next_before) if next_before else None,
            "active_job_id": str(active_job_id) if active_job_id else None,
        },
    }


@router.post(
    "/threads/{thread_id}/messages",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_edit_limit)],
)
def send_message(
    thread_id: UUID,
    body: SendMessageRequest,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    chat: ChatService = Depends(writer),
):
    """Save the customer's message and start the edit. Follow `GET /jobs/{id}/events`."""
    key = _require_key(idempotency_key, "edit")
    selected = body.selected.model_dump() if body.selected else None
    result, created = chat.send_message(
        thread_id, body.text, selected, body.base_version_id, key, body.attachment_ids
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return {"data": result}


# --- jobs -------------------------------------------------------------------------------------


# `GET /jobs/{id}` already belongs to the platform's generic background-job API (`endpoints/jobs.py`,
# registered first), so the Site Builder's polling view lives at `/jobs/{id}/status`.
@router.get("/jobs/{job_id}/status")
def get_job(job_id: UUID, chat: ChatService = Depends(reader)):
    return {"data": chat.job_dict(chat.get_job_row(job_id))}


@contextmanager
def _open_session():
    """A short-lived session for the stream's own checks (the request's is released at once).
    Tests replace this to share their transaction."""
    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _job_state(job_id: UUID) -> dict[str, Any] | None:
    """The job's closed state read from the database, or None while it is still queued/running."""
    with _open_session() as db:
        job = db.get(SiteGenerationJob, job_id)
        if job is None:
            return {"missing": True}
        if job.status in (SiteJobStatus.QUEUED, SiteJobStatus.RUNNING):
            return None
        version_no = None
        if job.result_version_id:
            from app.db.models.site import SiteVersion

            version = db.get(SiteVersion, job.result_version_id)
            version_no = version.version_no if version else None
        return {
            "status": job.status.value,
            "code": job.error_code,
            "message": job.error_message,
            "version_id": str(job.result_version_id) if job.result_version_id else None,
            "version_no": version_no,
        }


def _closing_events(state: dict[str, Any]) -> list[dict[str, Any]]:
    """The events a client missed when the stream is gone but the job is closed (the stream expired,
    or Redis lost it). Derived from the job row, so a late reconnect still ends cleanly."""
    if state.get("missing"):
        return [{"type": "error", "code": "job_not_found", "message": "This job no longer exists."}]
    if state["status"] == "succeeded":
        out: list[dict[str, Any]] = []
        if state.get("version_id") and state.get("version_no"):
            out.append(
                {
                    "type": "version_saved",
                    "version_id": state["version_id"],
                    "number": state["version_no"],
                }
            )
        return [*out, {"type": "done"}]
    return [
        {
            "type": "error",
            "code": state.get("code") or "job_failed",
            "message": state.get("message") or "The job did not finish.",
        }
    ]


def _frame(event_id: str | None, event: dict[str, Any]) -> str:
    head = f"id: {event_id}\n" if event_id else ""
    return f"{head}event: {event['type']}\ndata: {json.dumps(event, separators=(',', ':'))}\n\n"


async def _stream(
    job_id: UUID, after: str | None, request: Request, *, read_block_ms: int, max_seconds: float
) -> AsyncIterator[str]:
    store = events.get_store()
    yield f"retry: {RETRY_MS}\n\n"
    deadline = time.monotonic() + max_seconds
    block = 0  # the first pass never waits: a finished job answers at once
    while time.monotonic() < deadline:
        if await request.is_disconnected():
            return
        try:
            entries = await store.read(job_id, after, block)
        except Exception:  # noqa: BLE001 - Redis down: fall back to the database
            logger.exception("event store unreadable for job {}", job_id)
            entries = []
            await asyncio.sleep(2)
        if entries:
            for entry_id, event in entries:
                after = entry_id
                yield _frame(entry_id, event)
                if event.get("type") in TERMINAL_TYPES:
                    return
            continue
        state = await run_in_threadpool(_job_state, job_id)
        if state is not None:
            try:  # the job closed: anything still in the stream goes out first
                entries = await store.read(job_id, after, 0)
            except Exception:  # noqa: BLE001
                entries = []
            for entry_id, event in entries:
                after = entry_id
                yield _frame(entry_id, event)
                if event.get("type") in TERMINAL_TYPES:
                    return
            for event in _closing_events(state):
                yield _frame(None, event)
            return
        if block:
            yield ": keepalive\n\n"
        block = read_block_ms


@router.get("/jobs/{job_id}/events")
async def job_events(
    job_id: UUID,
    request: Request,
    last_event_id: str | None = Header(None, alias="Last-Event-ID"),
    chat: ChatService = Depends(reader),
):
    """Server-sent events for one job (`id:` is the stream id, `event:` the type, `data:` the JSON).

    Reconnect with the `Last-Event-ID` the browser sends and nothing is replayed or missed. The
    stream ends after `done` or `error`. Cookie auth works with `EventSource`.
    """
    chat.get_job_row(job_id)  # 404 for a missing or foreign job, before any byte is sent
    chat.db.commit()  # release the request's connection: a stream can run for minutes
    after = last_event_id if last_event_id and events.parse_stream_id(last_event_id) else None
    return StreamingResponse(
        _stream(job_id, after, request, read_block_ms=READ_BLOCK_MS, max_seconds=MAX_STREAM_S),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# --- history ----------------------------------------------------------------------------------


@router.get("/projects/{site_id}/versions")
def list_versions(
    site_id: UUID,
    limit: int = Query(DEFAULT_VERSION_PAGE, ge=1, le=MAX_VERSION_PAGE),
    before: int | None = Query(None, ge=1, description="Return versions older than this number"),
    chat: ChatService = Depends(reader),
):
    data, next_before = chat.list_versions(site_id, limit=limit, before=before)
    return {"data": data, "meta": {"next_before": next_before}}


@router.post(
    "/projects/{site_id}/versions/{version_id}/restore", status_code=status.HTTP_201_CREATED
)
def restore_version(site_id: UUID, version_id: UUID, chat: ChatService = Depends(writer)):
    """Make an old version the head again by writing a NEW version that copies it."""
    return {"data": chat.restore(site_id, version_id)}


# --- credits ----------------------------------------------------------------------------------


@router.get("/credits")
def get_credits(chat: ChatService = Depends(reader)):
    return {"data": chat.credits()}


# --- pictures: slots and uploads ----------------------------------------------------------------


@router.get("/projects/{site_id}/slots")
def list_slots(site_id: UUID, chat: ChatService = Depends(reader)):
    return {"data": SlotService(chat).list_slots(site_id)}


@upload_router.post(
    "/projects/{site_id}/uploads",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_upload_limit)],
)
def upload_picture(
    site_id: UUID,
    file: UploadFile = File(...),
    chat: ChatService = Depends(writer),
):
    """Upload a picture (multipart field `file`). Use the returned `id` as `ref` with `kind: upload`."""
    chat.sites.get(chat.tenant_id, site_id)  # 404 before reading the body
    limit = settings.SITE_UPLOAD_MAX_MB * 1024 * 1024
    data = file.file.read(limit + 1)  # never hold more than one byte over the limit
    return {"data": SlotService(chat).upload(site_id, data)}


@router.put("/projects/{site_id}/slots/{slot}")
def set_slot(site_id: UUID, slot: str, body: SetSlotRequest, chat: ChatService = Depends(writer)):
    """Put an upload or an offering photo into a slot. Writes a new head version."""
    return {"data": SlotService(chat).set_slot(site_id, slot, body.kind, body.ref, body.alt)}


@router.post(
    "/projects/{site_id}/slots/{slot}/generate",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_edit_limit)],
)
def generate_picture(
    site_id: UUID,
    slot: str,
    body: GenerateImageRequest,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    chat: ChatService = Depends(writer),
):
    """Make a picture with AI and put it in the slot. Follow `GET /jobs/{id}/events`.

    Off unless the platform enables it (`GET /credits` -> `ai_images.enabled`): 403 `ai_images_disabled`.
    """
    key = _require_key(idempotency_key, "picture")
    result, created = start_image_job(chat, site_id, slot, body.prompt, body.alt, key)
    if not created:
        response.status_code = status.HTTP_200_OK
    return {"data": result}


# --- pictures attached to a message ---------------------------------------------------------------


@attachment_router.post(
    "/chat-attachments",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_upload_limit)],
)
def upload_attachment(file: UploadFile = File(...), chat: ChatService = Depends(writer)):
    """Upload one picture for a chat message (multipart field `file`; JPEG, PNG or WebP). Send its `id` in
    `attachment_ids` of `POST /projects` or `POST /threads/{id}/messages`. Private to the tenant."""
    limit = settings.SITE_CHAT_IMAGE_MAX_MB * 1024 * 1024
    data = file.file.read(limit + 1)  # never hold more than one byte over the limit
    return {"data": chat.attachments().upload(data)}


@router.get("/chat-attachments/{attachment_id}/content")
def get_attachment_content(attachment_id: UUID, chat: ChatService = Depends(reader)):
    """The picture itself (what the message bubble shows). Only the owner's team can read it."""
    row = chat.attachments().get(attachment_id, with_data=True)
    chat.db.commit()
    return Response(
        content=row.data,
        media_type=row.content_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.delete("/chat-attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_attachment(attachment_id: UUID, chat: ChatService = Depends(writer)):
    """Remove a picture that was not sent yet (the thumbnail's remove button)."""
    chat.attachments().delete(attachment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


router.include_router(upload_router)
router.include_router(attachment_router)
