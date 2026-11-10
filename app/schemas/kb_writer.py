"""Knowledge Writer request and response bodies (frozen API contract)."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.core.config import settings
from app.utils.kb_writer_errors import (
    DRAFT_TOO_LONG,
    INTERVIEW_TOO_LONG,
    INVALID_REQUEST,
    MESSAGE_TOO_LONG,
    KbWriterError,
)

ALLOWED_ROLES = ("user", "assistant")


class WriterMessage(BaseModel):
    # A plain string on purpose: a Literal would turn a forged `system` role into FastAPI's
    # default 422 body. `validate_request` rejects it as `kb_writer_invalid_request` instead.
    role: str = Field(json_schema_extra={"enum": list(ALLOWED_ROLES)})
    content: str


class WriterTurnRequest(BaseModel):
    messages: list[WriterMessage]
    draft: str = ""


class WriterTurnResponse(BaseModel):
    reply: str
    draft: str
    topics_covered: list[str]
    turns_used: int
    turns_limit: int | None


class WriterUsageResponse(BaseModel):
    enabled: bool
    turns_used: int
    turns_limit: int | None
    period_start: datetime
    free_source_slots: int | None


def validate_request(req: WriterTurnRequest, *, require_last_user: bool = True) -> None:
    """Reject a request the model must never see. Lengths count characters, not bytes.

    `/turn` needs the last message to come from the tenant. `/draft` (regenerate) passes
    `require_last_user=False`: after an interview the transcript normally ends with an assistant
    message, but it must still contain at least one tenant message.
    """
    messages = req.messages
    if not messages:
        raise KbWriterError(INVALID_REQUEST, "Send at least one message.")
    if len(messages) > settings.KB_WRITER_MAX_HISTORY_MESSAGES:
        raise KbWriterError(INTERVIEW_TOO_LONG)
    if any(m.role not in ALLOWED_ROLES for m in messages):
        raise KbWriterError(INVALID_REQUEST, "Messages must come from the user or the assistant.")
    if require_last_user:
        if messages[-1].role != "user":
            raise KbWriterError(INVALID_REQUEST, "The last message must be from you.")
    elif not any(m.role == "user" for m in messages):
        raise KbWriterError(INVALID_REQUEST, "Send at least one message from you.")
    if any(not m.content.strip() for m in messages):
        raise KbWriterError(INVALID_REQUEST, "Messages cannot be empty.")
    for m in messages:
        # The cap is on what the tenant types. An earlier assistant reply may be longer, but it
        # is still untrusted input from the browser, so it is bounded by the draft ceiling.
        limit = (
            settings.KB_WRITER_MAX_MESSAGE_CHARS
            if m.role == "user"
            else settings.KB_WRITER_MAX_DRAFT_CHARS
        )
        if len(m.content) > limit:
            raise KbWriterError(MESSAGE_TOO_LONG)
    if len(req.draft) > settings.KB_WRITER_MAX_DRAFT_CHARS:
        raise KbWriterError(DRAFT_TOO_LONG)
