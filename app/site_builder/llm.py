"""Model access for Site Builder: one narrow interface, the provider and model chosen per task.

`LLMClient.complete` takes chat messages plus an optional JSON-schema response format and returns
text and usage. Nothing outside this module knows which vendor answered; which model serves which
task is configuration (`SITE_BUILDER_*` in `app/core/config.py`), never a literal in code.

Providers
* `openai`: live. Same call shape as `RAGService` and the knowledge writer (chat.completions;
  reasoning models take `reasoning_effort` and `max_completion_tokens`).
* `anthropic`: the slot is wired (registry entry, config, `ProviderUnavailable` until the client is
  enabled) so adding it later is a client class, not a refactor.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.config import settings
from app.site_builder.cost import Usage

_REASONING_MODEL_PREFIXES = ("o1", "o3", "o4", "gpt-5", "gpt-6")
_VALID_EFFORTS = frozenset({"none", "low", "medium", "high", "xhigh"})
REASONING_HEADROOM = {"none": 0, "low": 1024, "medium": 2048, "high": 4096, "xhigh": 8192}

TASK_GENERATE = "generate"
TASK_REPAIR = "repair"
TASK_EDIT = "edit"  # B3


class ModelCallError(Exception):
    """The provider rejected or failed the call. `schema_rejected` marks a 400 about response_format."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        schema_rejected: bool = False,
        retryable: bool = False,
        timed_out: bool = False,
    ):
        super().__init__(message)
        self.status = status
        self.schema_rejected = schema_rejected
        self.retryable = retryable
        # The request was sent and the provider may have kept generating (and billing) after we
        # stopped waiting; a refused connection, by contrast, cost nothing.
        self.timed_out = timed_out


class ProviderUnavailable(ModelCallError):
    """The configured provider has no usable client (not enabled, or no API key)."""


@dataclass
class ModelResponse:
    content: str
    usage: Usage
    seconds: float
    finish_reason: str | None = None


@dataclass(frozen=True)
class ModelChoice:
    """What serves one task: resolved from configuration at call time."""

    task: str
    provider: str
    model: str
    effort: str
    max_tokens: int


class LLMClient(Protocol):
    provider: str

    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        response_format: dict[str, Any] | None,
        reasoning_effort: str,
        max_tokens: int,
    ) -> ModelResponse: ...


def is_reasoning_model(model: str) -> bool:
    return any((model or "").lower().startswith(p) for p in _REASONING_MODEL_PREFIXES)


def build_kwargs(
    *,
    model: str,
    messages: list[dict[str, str]],
    max_tokens: int,
    response_format: dict[str, Any] | None,
    reasoning_effort: str,
    temperature: float = 0.7,
) -> dict[str, Any]:
    """chat.completions arguments (mirrors `rag_service.build_chat_completion_kwargs`)."""
    kwargs: dict[str, Any] = {"model": model, "messages": messages}
    if is_reasoning_model(model):
        effort = reasoning_effort if reasoning_effort in _VALID_EFFORTS else "medium"
        kwargs["reasoning_effort"] = effort
        kwargs["max_completion_tokens"] = max_tokens + REASONING_HEADROOM[effort]
    else:
        kwargs["max_tokens"] = max_tokens
        kwargs["temperature"] = temperature
    if response_format is not None:
        kwargs["response_format"] = response_format
    return kwargs


def choose(task: str) -> ModelChoice:
    """Provider, model and effort for `task`, from settings (empty model = OPENAI_LLM_MODEL)."""
    if task == TASK_EDIT:
        return ModelChoice(
            task=task,
            provider=settings.SITE_BUILDER_GENERATE_PROVIDER,
            model=settings.SITE_BUILDER_EDIT_MODEL
            or settings.SITE_BUILDER_GENERATE_MODEL
            or settings.OPENAI_LLM_MODEL,
            effort=settings.SITE_BUILDER_EDIT_EFFORT,
            max_tokens=settings.SITE_BUILDER_EDIT_MAX_OUTPUT_TOKENS,
        )
    if task == TASK_REPAIR:
        model = settings.SITE_BUILDER_REPAIR_MODEL or settings.SITE_BUILDER_GENERATE_MODEL
        effort = settings.SITE_BUILDER_REPAIR_EFFORT
    else:
        model = settings.SITE_BUILDER_GENERATE_MODEL
        effort = settings.SITE_BUILDER_GENERATE_EFFORT
    return ModelChoice(
        task=task,
        provider=settings.SITE_BUILDER_GENERATE_PROVIDER,
        model=model or settings.OPENAI_LLM_MODEL,
        effort=effort,
        max_tokens=settings.SITE_BUILDER_MAX_OUTPUT_TOKENS,
    )


class OpenAIClient:
    provider = "openai"

    def __init__(self, api_key: str | None = None, timeout: float | None = None):
        import openai

        self._openai = openai
        # No SDK retries: a hidden retry would double the spend and the wall-clock of one call, and
        # the job's deadline arithmetic assumes one call takes at most the call timeout.
        self._client = openai.OpenAI(
            api_key=api_key or settings.OPENAI_API_KEY,
            timeout=timeout or float(settings.SITE_BUILDER_CALL_TIMEOUT_S),
            max_retries=0,
        )

    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        response_format: dict[str, Any] | None,
        reasoning_effort: str,
        max_tokens: int,
    ) -> ModelResponse:
        kwargs = build_kwargs(
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            response_format=response_format,
            reasoning_effort=reasoning_effort,
        )
        started = time.monotonic()
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except self._openai.BadRequestError as exc:
            text = str(exc)
            rejected = response_format is not None and any(
                w in text.lower() for w in ("schema", "response_format", "strict")
            )
            raise ModelCallError(text[:600], status=400, schema_rejected=rejected) from exc
        except self._openai.APITimeoutError as exc:
            raise ModelCallError(
                str(exc)[:600], status=None, retryable=True, timed_out=True
            ) from exc
        except self._openai.APIError as exc:
            status = getattr(exc, "status_code", None)
            raise ModelCallError(
                str(exc)[:600], status=status, retryable=status is None or status >= 429
            ) from exc
        elapsed = time.monotonic() - started
        usage = getattr(resp, "usage", None)
        details = getattr(usage, "completion_tokens_details", None)
        choice = resp.choices[0]
        return ModelResponse(
            content=choice.message.content or "",
            usage=Usage(
                input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
                reasoning_tokens=int(getattr(details, "reasoning_tokens", 0) or 0),
            ),
            seconds=elapsed,
            finish_reason=choice.finish_reason,
        )


class AnthropicClient:
    """The slot for Claude models. Not enabled: selecting it fails the job with a clear code.

    To enable: implement `complete` with the `anthropic` SDK (structured output through a forced
    tool call whose input_schema is the same derived strict schema), return the tool input as the
    JSON text, and map `usage` to `Usage`. Nothing else changes.
    """

    provider = "anthropic"

    def complete(self, **_: Any) -> ModelResponse:
        raise ProviderUnavailable("The anthropic provider is not enabled yet.")


_REGISTRY: dict[str, type] = {"openai": OpenAIClient, "anthropic": AnthropicClient}
_override: LLMClient | None = None  # tests inject a fake here


def set_client_for_tests(client: LLMClient | None) -> None:
    global _override
    _override = client


def get_client(provider: str, timeout: float | None = None) -> LLMClient:
    """The client for `provider`; `timeout` (seconds per call) overrides the default for providers
    that take one (an in-request call needs a much shorter budget than a background job)."""
    if _override is not None:
        return _override
    cls = _REGISTRY.get(provider)
    if cls is None:
        raise ProviderUnavailable(f"Unknown model provider {provider!r}.")
    if timeout is not None and cls is OpenAIClient:
        return OpenAIClient(timeout=timeout)
    return cls()
