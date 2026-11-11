"""Knowledge Writer errors: one exception type rendered as a flat `{code, message[, ...]}` body.

The codes and statuses are the frozen API contract the dashboard builds against. The handlers
are registered in `app/main.py` (same mechanism as `KnowledgeError`).
"""

from typing import Any

from fastapi import Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.config import settings

DISABLED = "kb_writer_disabled"
CAP_REACHED = "kb_writer_cap_reached"
INTERVIEW_TOO_LONG = "kb_writer_interview_too_long"
MESSAGE_TOO_LONG = "kb_writer_message_too_long"
DRAFT_TOO_LONG = "kb_writer_draft_too_long"
INVALID_REQUEST = "kb_writer_invalid_request"
RATE_LIMITED = "kb_writer_rate_limited"
UNAVAILABLE = "kb_writer_unavailable"

# code -> (HTTP status, default message)
_ERRORS: dict[str, tuple[int, str]] = {
    DISABLED: (503, "The Knowledge Writer is switched off right now. Please try again later."),
    CAP_REACHED: (403, "You have used all your Knowledge Writer turns for this month."),
    INTERVIEW_TOO_LONG: (
        422,
        "This interview has got too long. Save your draft and start a new one.",
    ),
    MESSAGE_TOO_LONG: (422, "That message is too long. Please shorten it."),
    DRAFT_TOO_LONG: (422, "The draft is too long. Please shorten it."),
    INVALID_REQUEST: (422, "That request is not valid."),
    RATE_LIMITED: (429, "You are sending messages too quickly. Please wait a moment."),
    UNAVAILABLE: (502, "The Knowledge Writer could not answer just now. Please try again."),
}


class KbWriterError(Exception):
    """Mapped to a flat `{code, message, **extra}` JSON body by the registered handler."""

    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        headers: dict[str, str] | None = None,
        **extra: Any,
    ) -> None:
        status_code, default_message = _ERRORS[code]
        self.code = code
        self.message = message or default_message
        self.status_code = status_code
        self.extra: dict[str, Any] = extra
        self.headers = headers
        # Model tokens already billed when a call failed (set by `run_turn`). Cost telemetry for
        # the caller; deliberately not part of `body()`, so they never reach the response.
        self.prompt_tokens = 0
        self.completion_tokens = 0
        super().__init__(self.message)

    def body(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


async def kb_writer_error_handler(request: Request, exc: KbWriterError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.body(), headers=exc.headers)


async def kb_writer_request_validation_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Writer endpoints answer a malformed body with the flat error; every other route is untouched.

    Roles and lengths are checked by `validate_request`, so this only catches a body that is not
    shaped like `{messages: [{role, content}], draft}` at all.
    """
    if request.url.path.startswith(f"{settings.API_V1_STR}/knowledge/writer"):
        return await kb_writer_error_handler(request, KbWriterError(INVALID_REQUEST))
    return await request_validation_exception_handler(request, exc)
