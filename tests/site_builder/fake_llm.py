"""A scripted `LLMClient` for tests: no network, no key, deterministic."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from app.site_builder.cost import Usage
from app.site_builder.llm import ModelCallError, ModelResponse


@dataclass
class FakeLLM:
    """Replays `script` in order; each step is a spec dict, raw text, a ModelResponse or an exception."""

    script: list[Any]
    provider: str = "openai"
    calls: list[dict[str, Any]] = field(default_factory=list)
    usage: Usage = field(default_factory=lambda: Usage(input_tokens=4000, output_tokens=6000))

    def complete(self, *, model, messages, response_format, reasoning_effort, max_tokens):
        self.calls.append(
            {
                "model": model,
                "messages": list(messages),
                "response_format": response_format,
                "reasoning_effort": reasoning_effort,
                "max_tokens": max_tokens,
            }
        )
        step = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        if isinstance(step, Exception):
            raise step
        if isinstance(step, ModelResponse):
            return step
        text = step if isinstance(step, str) else json.dumps(step, ensure_ascii=False)
        return ModelResponse(content=text, usage=self.usage, seconds=0.5, finish_reason="stop")

    def stream(self, *, model, messages, reasoning_effort, max_tokens, on_text):
        """Same script as `complete`; the text reaches `on_text` in small pieces, like a real stream."""
        self.calls.append(
            {
                "model": model,
                "messages": list(messages),
                "response_format": None,
                "reasoning_effort": reasoning_effort,
                "max_tokens": max_tokens,
                "streamed": True,
            }
        )
        step = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        if isinstance(step, Exception):
            raise step
        response = (
            step
            if isinstance(step, ModelResponse)
            else ModelResponse(
                content=step if isinstance(step, str) else json.dumps(step, ensure_ascii=False),
                usage=self.usage,
                seconds=0.5,
                finish_reason="stop",
            )
        )
        text = response.content
        for start in range(0, len(text), 37):
            on_text(text[start : start + 37])
        return response


def rejected_schema(message: str = "Invalid schema for response_format") -> ModelCallError:
    return ModelCallError(message, status=400, schema_rejected=True)
