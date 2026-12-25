"""One place every model call of a job goes through.

`Run` holds the pieces a job shares (the client lookup, the cost meter, the event sink, the credit
guard) and turns provider failures into `GenerationFailed` with a customer-safe message. Every call is
metered the moment it returns, so a job that fails later still records what it cost; a call that dies
after the provider may have billed it (a stalled stream) is booked at an estimate from the text that
arrived, never at zero.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from app.site_builder.cost import CostMeter, Usage, cost_usd
from app.site_builder.engine.types import (
    MODEL_ERROR,
    PROVIDER_UNAVAILABLE,
    TIMED_OUT,
    Emit,
    GenerationFailed,
    noop_emit,
)
from app.site_builder.llm import (
    LLMClient,
    content_size,
    ModelCallError,
    ModelChoice,
    ModelResponse,
    ProviderUnavailable,
    get_client,
)

CUSTOMER_MESSAGES = {
    MODEL_ERROR: "The website writer had a problem. Please try again in a few minutes.",
    PROVIDER_UNAVAILABLE: "Website generation is temporarily unavailable. Please try again later.",
    TIMED_OUT: "Generation took too long and was stopped. Please try again.",
}


@dataclass
class CallRecord:
    task: str
    model: str
    usage: Usage
    seconds: float
    finish_reason: str | None
    usd: float | None
    streamed: bool = False


@dataclass
class Run:
    """The shared state of one engine job."""

    emit: Emit = noop_emit
    meter: CostMeter = field(default_factory=CostMeter)
    client_for: Callable[[str], LLMClient] = get_client
    # Called before every model call; raises to stop the job (credits ran out, the job was cancelled).
    guard: Callable[[], None] = lambda: None
    calls: list[CallRecord] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    # Provider cost of AI pictures made for this job (the picture step, `engine/pictures.py`). Their ledger rows
    # live in the job's own transaction, so a job that fails afterwards adds this to its failed row.
    picture_usd: float = 0.0
    # What the picture step did (`PictureReport.detail()`): stored on the job row as `request.pictures`.
    pictures: dict[str, Any] | None = None

    def _record(self, choice: ModelChoice, response: ModelResponse, streamed: bool) -> None:
        self.meter.record(choice.model, response.usage)
        self.calls.append(
            CallRecord(
                task=choice.task,
                model=choice.model,
                usage=response.usage,
                seconds=response.seconds,
                finish_reason=response.finish_reason,
                usd=cost_usd(choice.model, response.usage),
                streamed=streamed,
            )
        )

    def _failed(self, choice: ModelChoice, exc: ModelCallError, sent_chars: int, seen: int) -> None:
        if exc.timed_out and not isinstance(exc, ProviderUnavailable):
            # The provider may have kept generating after we stopped listening.
            self.meter.record_estimate(
                choice.model, input_tokens=sent_chars // 3, max_output_tokens=max(seen // 3, 1)
            )
        code = (
            PROVIDER_UNAVAILABLE
            if isinstance(exc, ProviderUnavailable)
            else TIMED_OUT if exc.timed_out else MODEL_ERROR
        )
        logger.warning("site engine: {} call failed ({}): {}", choice.task, code, str(exc)[:200])
        raise GenerationFailed(code, CUSTOMER_MESSAGES[code], detail=str(exc)[:300]) from exc

    def complete(
        self,
        choice: ModelChoice,
        messages: list[dict[str, Any]],
        *,
        response_format: dict[str, Any] | None = None,
    ) -> ModelResponse:
        self.guard()
        sent = sum(content_size(m["content"]) for m in messages)
        try:
            client = self.client_for(choice.provider)
            response = client.complete(
                model=choice.model,
                messages=messages,
                response_format=response_format,
                reasoning_effort=choice.effort,
                max_tokens=choice.max_tokens,
            )
        except ModelCallError as exc:
            self._failed(choice, exc, sent, 0)
            raise  # unreachable: _failed always raises
        self._record(choice, response, streamed=False)
        return response

    def stream(
        self,
        choice: ModelChoice,
        messages: list[dict[str, Any]],
        on_text: Callable[[str], None],
    ) -> ModelResponse:
        self.guard()
        sent = sum(content_size(m["content"]) for m in messages)
        seen = 0

        def counted(piece: str) -> None:
            nonlocal seen
            seen += len(piece)
            on_text(piece)

        try:
            client = self.client_for(choice.provider)
            response = client.stream(
                model=choice.model,
                messages=messages,
                reasoning_effort=choice.effort,
                max_tokens=choice.max_tokens,
                on_text=counted,
            )
        except ModelCallError as exc:
            self._failed(choice, exc, sent, seen)
            raise
        self._record(choice, response, streamed=True)
        return response

    @property
    def usd(self) -> float:
        return self.meter.usd

    def seconds(self) -> float:
        return time.monotonic() - self.started
