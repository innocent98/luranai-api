"""Model access for the site generator.

Same call shape as `RAGService._call_openai_raw` / the knowledge writer (`openai` SDK,
chat.completions, reasoning models take `reasoning_effort` + `max_completion_tokens`). The two
tiny helpers below mirror `app.services.rag_service.build_chat_completion_kwargs`; they are copied
rather than imported because importing `rag_service` instantiates the app Settings (needs the whole
production env) and this module must stay importable in tests and scripts.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.site_builder.cost import Usage

_REASONING_MODEL_PREFIXES = ("o1", "o3", "o4", "gpt-5", "gpt-6")
_VALID_EFFORTS = frozenset({"none", "low", "medium", "high", "xhigh"})
REASONING_HEADROOM = {"none": 0, "low": 1024, "medium": 2048, "high": 4096, "xhigh": 8192}


def is_reasoning_model(model: str) -> bool:
    return any((model or "").lower().startswith(p) for p in _REASONING_MODEL_PREFIXES)


def default_model() -> str:
    return os.environ.get("OPENAI_LLM_MODEL") or "gpt-6-luna"


def build_kwargs(
    *,
    model: str,
    messages: list[dict[str, str]],
    max_tokens: int,
    response_format: dict[str, Any] | None,
    reasoning_effort: str,
    temperature: float = 0.7,
) -> dict[str, Any]:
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


class ModelCallError(Exception):
    """The API rejected or failed the call. `schema_rejected` marks a 400 about response_format."""

    def __init__(self, message: str, *, status: int | None = None, schema_rejected: bool = False):
        super().__init__(message)
        self.status = status
        self.schema_rejected = schema_rejected


@dataclass
class ModelResponse:
    content: str
    usage: Usage
    seconds: float
    finish_reason: str | None = None


class ModelClient(Protocol):
    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        response_format: dict[str, Any] | None,
        reasoning_effort: str,
        max_tokens: int,
    ) -> ModelResponse: ...


def load_api_key() -> str:
    """OPENAI_API_KEY from the environment, else from a `.env` file. Never printed or logged.

    Looks at $LURAN_ENV_FILE, then `.env` in the cwd, then the main checkout of this repo (a git
    worktree has no `.env` of its own).
    """
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        return key
    candidates = [os.environ.get("LURAN_ENV_FILE"), ".env"]
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".git").exists():
            candidates.append(str(parent / ".env"))
            # worktree: <main>/.claude/worktrees/<name> -> <main>/.env
            if ".claude" in parent.parts:
                idx = parent.parts.index(".claude")
                candidates.append(str(Path(*parent.parts[:idx]) / ".env"))
            break
    for cand in candidates:
        if not cand or not Path(cand).is_file():
            continue
        for line in Path(cand).read_text().splitlines():
            line = line.strip()
            if line.startswith("OPENAI_API_KEY="):
                return line.split("=", 1)[1].strip().strip("'\"")
    raise RuntimeError("OPENAI_API_KEY not found in the environment or a .env file")


class OpenAIClient:
    def __init__(self, api_key: str | None = None, timeout: float = 300.0):
        import openai

        self._openai = openai
        self._client = openai.OpenAI(
            api_key=api_key or load_api_key(), timeout=timeout, max_retries=2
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
        except self._openai.APIError as exc:
            raise ModelCallError(str(exc)[:600], status=getattr(exc, "status_code", None)) from exc
        elapsed = time.monotonic() - started
        usage = getattr(resp, "usage", None)
        details = getattr(usage, "completion_tokens_details", None)
        u = Usage(
            input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            reasoning_tokens=int(getattr(details, "reasoning_tokens", 0) or 0),
        )
        choice = resp.choices[0]
        return ModelResponse(
            content=choice.message.content or "",
            usage=u,
            seconds=elapsed,
            finish_reason=choice.finish_reason,
        )
