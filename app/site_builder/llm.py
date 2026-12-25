"""Model access for Site Builder: one narrow interface, the provider and model chosen per task.

`LLMClient.complete` takes chat messages plus an optional JSON-schema response format and returns
text and usage. Nothing outside this module knows which vendor answered; which model serves which
task is configuration (`SITE_BUILDER_*` in `app/core/config.py`), never a literal in code.

Providers
* `openai`: live. Same call shape as `RAGService` and the knowledge writer (chat.completions;
  reasoning models take `reasoning_effort` and `max_completion_tokens`).
* `anthropic`: live (Messages API). Structured output is a forced tool call whose `input_schema` is
  the same strict JSON schema the OpenAI path sends as `response_format`; the tool input comes back
  as the JSON text. `reasoning_effort` is sent as `output_config.effort`. Without a key the client
  raises `ProviderUnavailable`, which fails the job with a clear code.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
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
# Chat-first bundle engine (`app/site_builder/engine/`): provider follows the model name.
TASK_BUILD = "build"
TASK_BUNDLE_EDIT = "bundle_edit"
TASK_BUNDLE_REPAIR = "bundle_repair"
TASK_DIRECTION = "direction"
TASK_MEMORY = "memory"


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

    def stream(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        reasoning_effort: str,
        max_tokens: int,
        on_text: Callable[[str], None],
    ) -> ModelResponse: ...


def is_reasoning_model(model: str) -> bool:
    return any((model or "").lower().startswith(p) for p in _REASONING_MODEL_PREFIXES)


# A message's `content` is a string, or (a request with pictures) a list of blocks in one neutral shape:
#   {"type": "text", "text": "..."}   and   {"type": "image", "media_type": "image/jpeg", "data": "<base64>"}
# Each client turns that into its provider's own shape (`anthropic_content`, `openai_content`).
CHARS_PER_IMAGE_TOKEN = 3  # the failure estimate (`calls.Run._failed`) divides characters by 3


def image_tokens(block: dict[str, Any]) -> int:
    """What a picture bills (the block carries the patch count when the engine built it); otherwise a rough
    guess from the size of the data. Only used to estimate a call that died before it reported usage.
    """
    if block.get("tokens"):
        return int(block["tokens"])
    return max(1, len(str(block.get("data") or "")) * 3 // 4 // 600)


def content_size(content: Any) -> int:
    """Characters of a message's content for the failed-call cost estimate; a picture counts as its tokens
    times three characters (the unit the estimate divides by)."""
    if isinstance(content, str):
        return len(content)
    total = 0
    for block in content or []:
        if block.get("type") == "image":
            total += image_tokens(block) * CHARS_PER_IMAGE_TOKEN
        else:
            total += len(block.get("text") or "")
    return total


def anthropic_content(content: Any, cache: bool = False) -> Any:
    """`content` in the Messages API shape. `cache` puts a prompt-cache breakpoint on its last block."""
    if isinstance(content, str):
        return _cache_blocks(content, True) if cache else content
    out: list[dict[str, Any]] = []
    for block in content:
        if block.get("type") == "image":
            out.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": block["media_type"],
                        "data": block["data"],
                    },
                }
            )
        else:
            out.append({"type": "text", "text": block.get("text") or ""})
    if cache and out:
        out[-1] = {**out[-1], "cache_control": {"type": "ephemeral"}}
    return out


def openai_content(content: Any) -> Any:
    """`content` in the chat.completions shape (a picture is a data URL)."""
    if isinstance(content, str):
        return content
    out: list[dict[str, Any]] = []
    for block in content:
        if block.get("type") == "image":
            url = f"data:{block['media_type']};base64,{block['data']}"
            out.append({"type": "image_url", "image_url": {"url": url}})
        else:
            out.append({"type": "text", "text": block.get("text") or ""})
    return out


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


def provider_for_model(model: str) -> str:
    """`claude-*` is served by Anthropic, anything else by OpenAI (the engine's tasks pick a model)."""
    return "anthropic" if (model or "").lower().startswith("claude") else "openai"


def _engine_effort(task: str) -> str:
    if task == TASK_BUILD:
        return settings.SITE_ENGINE_BUILD_EFFORT
    if task == TASK_BUNDLE_EDIT:
        return settings.SITE_ENGINE_EDIT_EFFORT
    if task == TASK_BUNDLE_REPAIR:
        return settings.SITE_ENGINE_REPAIR_EFFORT
    return settings.SITE_ENGINE_SMALL_EFFORT  # direction and project memory


def _engine_choice(task: str) -> ModelChoice:
    build = settings.SITE_ENGINE_BUILD_MODEL
    small = settings.SITE_ENGINE_SMALL_MAX_OUTPUT_TOKENS
    if task == TASK_BUILD:
        model, tokens = build, settings.SITE_ENGINE_BUILD_MAX_OUTPUT_TOKENS
    elif task == TASK_BUNDLE_EDIT:
        model = settings.SITE_ENGINE_EDIT_MODEL or build
        tokens = settings.SITE_ENGINE_EDIT_MAX_OUTPUT_TOKENS
    elif task == TASK_BUNDLE_REPAIR:
        model = settings.SITE_ENGINE_REPAIR_MODEL or build
        tokens = settings.SITE_ENGINE_BUILD_MAX_OUTPUT_TOKENS
    elif task == TASK_DIRECTION:
        model, tokens = settings.SITE_ENGINE_DIRECTION_MODEL or build, small
    else:  # TASK_MEMORY
        model, tokens = settings.SITE_ENGINE_MEMORY_MODEL or build, small
    return ModelChoice(
        task=task,
        provider=provider_for_model(model),
        model=model,
        effort=_engine_effort(task),
        max_tokens=tokens,
    )


def choose(task: str) -> ModelChoice:
    """Provider, model and effort for `task`, from settings (empty model = OPENAI_LLM_MODEL)."""
    if task in (TASK_BUILD, TASK_BUNDLE_EDIT, TASK_BUNDLE_REPAIR, TASK_DIRECTION, TASK_MEMORY):
        return _engine_choice(task)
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
            messages=[{**m, "content": openai_content(m["content"])} for m in messages],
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

    def stream(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        reasoning_effort: str,
        max_tokens: int,
        on_text: Callable[[str], None],
    ) -> ModelResponse:
        """Like `complete` without a response format, handing each piece of text to `on_text` as it
        arrives. `on_text` may raise to stop the call; the exception passes through unchanged."""
        plain = [
            {
                **{k: v for k, v in m.items() if k != "cache"},
                "content": openai_content(m["content"]),
            }
            for m in messages
        ]
        kwargs = build_kwargs(
            model=model,
            messages=plain,
            max_tokens=max_tokens,
            response_format=None,
            reasoning_effort=reasoning_effort,
        )
        kwargs["stream"] = True
        kwargs["stream_options"] = {"include_usage": True}
        started = time.monotonic()
        limit = float(settings.SITE_ENGINE_CALL_TIMEOUT_S)
        parts: list[str] = []
        finish: str | None = None
        usage = None
        try:
            for chunk in self._client.chat.completions.create(**kwargs):
                if getattr(chunk, "usage", None) is not None:
                    usage = chunk.usage
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                piece = getattr(choices[0].delta, "content", None)
                if piece:
                    parts.append(piece)
                    on_text(piece)
                if choices[0].finish_reason:
                    finish = choices[0].finish_reason
                if time.monotonic() - started > limit:
                    raise ModelCallError(
                        "The model took too long to answer.", retryable=True, timed_out=True
                    )
        except self._openai.APITimeoutError as exc:
            raise ModelCallError(
                str(exc)[:600], status=None, retryable=True, timed_out=True
            ) from exc
        except self._openai.APIError as exc:
            status = getattr(exc, "status_code", None)
            raise ModelCallError(
                str(exc)[:600], status=status, retryable=status is None or status >= 429
            ) from exc
        details = getattr(usage, "completion_tokens_details", None)
        return ModelResponse(
            content="".join(parts),
            usage=Usage(
                input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
                reasoning_tokens=int(getattr(details, "reasoning_tokens", 0) or 0),
            ),
            seconds=time.monotonic() - started,
            finish_reason=finish,
        )


_TOOL_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]")
# Claude models that answered a forced `tool_choice` with a 400 (per process; see `complete`).
_NO_FORCED_TOOL_CHOICE: set[str] = set()
# Claude models that rejected `output_config.effort` (asked again without it, once, per process).
_NO_EFFORT: set[str] = set()
# Models that answer a forced `tool_choice` with a 400 (Sonnet and Opus 5.5 and later, Fable and Mythos
# 5.1 and later): ask with `auto` straight away instead of paying a rejected request first.
_NO_FORCED_TOOL_MODEL = re.compile(r"^claude-(?:(?:sonnet|opus)-5-[5-9]|(?:fable|mythos)-5-[1-9])")
_ANTHROPIC_EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})
# The Claude 5 family takes `output_config.effort`; an older model is not sent it.
_EFFORT_MODEL = re.compile(r"^claude-(?:fable|mythos|opus|sonnet|haiku)-5")


def anthropic_output_config(model: str, effort: str) -> dict[str, Any] | None:
    """`output_config` for a call, or None when the model takes no effort or the level is unknown."""
    level = (effort or "").strip().lower()
    if level not in _ANTHROPIC_EFFORTS or model in _NO_EFFORT:
        return None
    if not _EFFORT_MODEL.match((model or "").lower()):
        return None
    return {"effort": level}


def _rejects_effort(exc: Exception) -> bool:
    text = str(exc).lower()
    return "effort" in text or "output_config" in text


_ANTHROPIC_STOP_TO_FINISH = {
    "max_tokens": "length",
    "model_context_window_exceeded": "length",  # Sonnet 5.6 stops here when the context fills
    "tool_use": "stop",
    "end_turn": "stop",
    "stop_sequence": "stop",
    "refusal": "refusal",  # the provider's own safety stop: empty or partial text, nothing to retry
}


def _tool_from_response_format(response_format: dict[str, Any]) -> dict[str, Any]:
    """The Anthropic tool definition for an OpenAI-shaped `response_format` (json_schema)."""
    spec = response_format.get("json_schema") if isinstance(response_format, dict) else None
    schema = spec.get("schema") if isinstance(spec, dict) else None
    if not isinstance(schema, dict):
        raise ModelCallError(
            "response_format must be a json_schema with a schema object.",
            status=400,
            schema_rejected=True,
        )
    name = _TOOL_NAME_RE.sub("_", str(spec.get("name") or "structured_output"))[:64]
    return {
        "name": name or "structured_output",
        "description": "Return the answer by calling this tool; the input is the answer.",
        "input_schema": schema,
    }


def _split_messages(
    messages: list[dict[str, str]],
) -> tuple[str, list[dict[str, str]]]:
    """Anthropic takes the system prompt as its own parameter, not as a message."""
    system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
    rest = [
        {"role": m["role"], "content": anthropic_content(m["content"])}
        for m in messages
        if m.get("role") != "system"
    ]
    return system, rest


def _cache_blocks(text: str, cache: bool) -> list[dict[str, Any]]:
    block: dict[str, Any] = {"type": "text", "text": text}
    if cache:
        block["cache_control"] = {"type": "ephemeral"}
    return [block]


def _split_messages_cached(
    messages: list[dict[str, Any]],
) -> tuple[str | list[dict[str, Any]], list[dict[str, Any]]]:
    """Like `_split_messages`, but a message carrying `cache: True` becomes a text block with a prompt
    cache breakpoint (everything up to and including it is cached for a few minutes). Anthropic allows
    four breakpoints; the engine uses at most three (system prompt, project context, the site)."""
    system_msgs = [m for m in messages if m.get("role") == "system"]
    if any(m.get("cache") for m in system_msgs):
        system: str | list[dict[str, Any]] = [
            block
            for m in system_msgs
            for block in _cache_blocks(m["content"], bool(m.get("cache")))
        ]
    else:
        system = "\n\n".join(m["content"] for m in system_msgs)
    chat: list[dict[str, Any]] = []
    for m in messages:
        if m.get("role") == "system":
            continue
        chat.append(
            {"role": m["role"], "content": anthropic_content(m["content"], bool(m.get("cache")))}
        )
    return system, chat


class AnthropicClient:
    """Claude models through the Anthropic Messages API (same `LLMClient` shape as OpenAI's).

    Structured output: the OpenAI-shaped `response_format` is turned into one forced tool whose
    `input_schema` is the same strict schema; the tool input is returned as JSON text, so callers
    parse it exactly as they parse an OpenAI reply. `reasoning_effort` is sent as
    `output_config.effort` to the Claude 5 family (thinking itself is the model's own adaptive
    thinking; it cannot be switched off on Sonnet 5.5 or Opus 5.5, and effort is the one control over
    how much of it is spent). Before this was wired up the argument was ignored and every call ran at
    the model's default effort. Thinking tokens, if the SDK ever reports them,
    are surfaced in `Usage.reasoning_tokens` (they are already inside `output_tokens`).
    """

    provider = "anthropic"

    def __init__(self, api_key: str | None = None, timeout: float | None = None):
        key = api_key or settings.ANTHROPIC_API_KEY
        if not key:
            raise ProviderUnavailable(
                "ANTHROPIC_API_KEY is not set; the anthropic provider is off."
            )
        import anthropic

        self._anthropic = anthropic
        # No SDK retries, for the same reason as `OpenAIClient`: one call = one bill, one timeout.
        self._client = anthropic.Anthropic(
            api_key=key,
            timeout=timeout or float(settings.SITE_BUILDER_CALL_TIMEOUT_S),
            max_retries=0,
        )

    @staticmethod
    def _set_tool_choice(kwargs: dict[str, Any], tool_name: str, forced: bool, system: str) -> None:
        if forced:
            kwargs["tool_choice"] = {"type": "tool", "name": tool_name}
            return
        kwargs["tool_choice"] = {"type": "auto"}
        note = f"Answer only by calling the `{tool_name}` tool; never reply in prose."
        kwargs["system"] = f"{system}\n\n{note}" if system else note

    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        response_format: dict[str, Any] | None,
        reasoning_effort: str,
        max_tokens: int,
    ) -> ModelResponse:
        system, chat = _split_messages(messages)
        kwargs: dict[str, Any] = {"model": model, "messages": chat, "max_tokens": max_tokens}
        config = anthropic_output_config(model, reasoning_effort)
        if config is not None:
            kwargs["output_config"] = config
        if system:
            kwargs["system"] = system
        tool_name: str | None = None
        forced = False
        if response_format is not None:
            tool = _tool_from_response_format(response_format)
            tool_name = tool["name"]
            kwargs["tools"] = [tool]
            forced = model not in _NO_FORCED_TOOL_CHOICE and not _NO_FORCED_TOOL_MODEL.match(model)
            self._set_tool_choice(kwargs, tool_name, forced, system)
        started = time.monotonic()
        try:
            try:
                resp = self._client.messages.create(**kwargs)
            except self._anthropic.BadRequestError as exc:
                if "output_config" in kwargs and _rejects_effort(exc):
                    # A rejected request is not billed: remember the model takes no effort, ask again.
                    _NO_EFFORT.add(model)
                    kwargs.pop("output_config")
                    resp = self._client.messages.create(**kwargs)
                elif forced and "tool_choice" in str(exc).lower():
                    # Some Claude models (Sonnet and Opus 5.5 at the time of writing) refuse a forced
                    # tool. A rejected request is not billed: remember it and ask once with `auto`.
                    _NO_FORCED_TOOL_CHOICE.add(model)
                    self._set_tool_choice(kwargs, tool_name, False, system)
                    resp = self._client.messages.create(**kwargs)
                else:
                    raise
        except self._anthropic.BadRequestError as exc:
            text = str(exc)
            rejected = response_format is not None and any(
                w in text.lower() for w in ("schema", "tool", "strict")
            )
            raise ModelCallError(text[:600], status=400, schema_rejected=rejected) from exc
        except self._anthropic.APITimeoutError as exc:
            raise ModelCallError(
                str(exc)[:600], status=None, retryable=True, timed_out=True
            ) from exc
        except self._anthropic.APIError as exc:
            status = getattr(exc, "status_code", None)
            raise ModelCallError(
                str(exc)[:600], status=status, retryable=status is None or status >= 429
            ) from exc
        elapsed = time.monotonic() - started

        blocks = list(getattr(resp, "content", None) or [])
        content = ""
        if tool_name is not None:
            tool_blocks = [b for b in blocks if getattr(b, "type", None) == "tool_use"]
            if tool_blocks:
                content = json.dumps(tool_blocks[0].input, ensure_ascii=False)
        if not content:
            content = "".join(
                getattr(b, "text", "") or "" for b in blocks if getattr(b, "type", None) == "text"
            )
        usage = getattr(resp, "usage", None)
        details = getattr(usage, "output_tokens_details", None)
        stop = getattr(resp, "stop_reason", None)
        return ModelResponse(
            content=content,
            usage=Usage(
                # Cache reads/writes are billed at their own rates; counting them at the input rate
                # is the same conservative approximation `cost.py` makes for OpenAI cached input.
                input_tokens=int(getattr(usage, "input_tokens", 0) or 0)
                + int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
                + int(getattr(usage, "cache_read_input_tokens", 0) or 0),
                output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
                reasoning_tokens=int(getattr(details, "thinking_tokens", 0) or 0),
            ),
            seconds=elapsed,
            finish_reason=_ANTHROPIC_STOP_TO_FINISH.get(stop or "", stop),
        )

    def stream(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        reasoning_effort: str,
        max_tokens: int,
        on_text: Callable[[str], None],
    ) -> ModelResponse:
        """A plain-text answer, handing each piece to `on_text` as it arrives (no tool call: the engine
        reads a delimited text format, so a section is usable the moment its block closes). Prompt
        cache breakpoints come from `cache: True` on a message. `on_text` may raise to stop the call;
        the exception passes through unchanged."""
        system, chat = _split_messages_cached(messages)
        kwargs: dict[str, Any] = {"model": model, "messages": chat, "max_tokens": max_tokens}
        config = anthropic_output_config(model, reasoning_effort)
        if config is not None:
            kwargs["output_config"] = config
        if system:
            kwargs["system"] = system
        started = time.monotonic()
        limit = float(settings.SITE_ENGINE_CALL_TIMEOUT_S)

        def run_stream() -> Any:
            with self._client.messages.stream(**kwargs) as handle:
                for piece in handle.text_stream:
                    on_text(piece)
                    if time.monotonic() - started > limit:
                        raise ModelCallError(
                            "The model took too long to answer.", retryable=True, timed_out=True
                        )
                return handle.get_final_message()

        try:
            try:
                resp = run_stream()
            except self._anthropic.BadRequestError as exc:
                if "output_config" not in kwargs or not _rejects_effort(exc):
                    raise
                # Rejected before any text arrived (so nothing was billed or announced): ask again
                # without the effort and remember that this model does not take it.
                _NO_EFFORT.add(model)
                kwargs.pop("output_config")
                resp = run_stream()
        except self._anthropic.BadRequestError as exc:
            raise ModelCallError(str(exc)[:600], status=400) from exc
        except self._anthropic.APITimeoutError as exc:
            raise ModelCallError(
                str(exc)[:600], status=None, retryable=True, timed_out=True
            ) from exc
        except self._anthropic.APIError as exc:
            status = getattr(exc, "status_code", None)
            raise ModelCallError(
                str(exc)[:600], status=status, retryable=status is None or status >= 429
            ) from exc
        content = "".join(
            getattr(b, "text", "") or ""
            for b in list(getattr(resp, "content", None) or [])
            if getattr(b, "type", None) == "text"
        )
        usage = getattr(resp, "usage", None)
        details = getattr(usage, "output_tokens_details", None)
        stop = getattr(resp, "stop_reason", None)
        return ModelResponse(
            content=content,
            usage=Usage(
                # Billing-equivalent input tokens: a cache write costs 1.25x the input price and a
                # cache read 0.1x, so the cost the meter computes is what Anthropic bills.
                input_tokens=int(getattr(usage, "input_tokens", 0) or 0)
                + round(1.25 * int(getattr(usage, "cache_creation_input_tokens", 0) or 0))
                + round(0.1 * int(getattr(usage, "cache_read_input_tokens", 0) or 0)),
                output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
                reasoning_tokens=int(getattr(details, "thinking_tokens", 0) or 0),
            ),
            seconds=time.monotonic() - started,
            finish_reason=_ANTHROPIC_STOP_TO_FINISH.get(stop or "", stop),
        )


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
    if timeout is not None and cls in (OpenAIClient, AnthropicClient):
        return cls(timeout=timeout)
    return cls()
