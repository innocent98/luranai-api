"""Knowledge Writer: one stateless model call per request.

The call shape is the one `RAGService._call_openai_raw` uses (rate limiter, `openai.AsyncOpenAI`,
`build_chat_completion_kwargs`, `settings.OPENAI_LLM_MODEL`, `settings.OPENAI_REASONING_EFFORT`);
there is no second client style. Nothing is stored here and nothing touches the usage counter:
the endpoint reserves turns before calling `run_turn` and refunds if it raises. The single retry
below is therefore never charged separately.
"""

import json
from dataclasses import dataclass
from typing import Any

import openai
from loguru import logger

from app.core.config import settings
from app.schemas.kb_writer import WriterTurnRequest
from app.services.kb_writer_prompt import TOPIC_IDS, build_messages
from app.services.rag_service import build_chat_completion_kwargs
from app.utils.kb_writer_errors import UNAVAILABLE, KbWriterError
from app.utils.rate_limiter import openai_llm_rate_limiter

# A reasoning model counts its hidden reasoning tokens inside max_completion_tokens, so the budget
# covers three things: the draft itself, the JSON wrapper and reply, and the reasoning.
#   - The draft is capped at 20,000 characters (KB_WRITER_MAX_DRAFT_CHARS), and the model returns
#     the whole draft every turn. Worst case is non-Latin or heavily accented text at about two
#     characters per token: 20,000 / 2 = 10,000 tokens, plus JSON escaping of newlines and quotes.
#   - The reply is a short question or acknowledgement: well under 500 tokens.
#   - Reasoning at effort "low" (settings.OPENAI_REASONING_EFFORT): a few thousand tokens.
# 10,000 + 500 + ~5,500 headroom = 16,000. Hitting the ceiling would truncate the JSON, which is
# retried once and then reported as unavailable, so too small is worse than a little generous.
MAX_COMPLETION_TOKENS = 16_000

# One retry on any failure (API exception, empty or invalid JSON, missing or ill-typed fields).
_MAX_ATTEMPTS = 2

_RESPONSE_FORMAT: dict = {
    "type": "json_schema",
    "json_schema": {
        "name": "knowledge_writer_turn",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "reply": {"type": "string"},
                "draft": {"type": "string"},
                "topics_covered": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(TOPIC_IDS)},
                },
            },
            "required": ["reply", "draft", "topics_covered"],
        },
    },
}


@dataclass
class WriterResult:
    reply: str
    draft: str
    topics_covered: list[str]
    prompt_tokens: int
    completion_tokens: int


class _BadOutput(Exception):
    """The model answered, but not with the object we asked for."""


def _parse(raw: str | None) -> tuple[str, str, list[str]]:
    if not raw or not raw.strip():
        raise _BadOutput("empty content")
    try:
        data: Any = json.loads(raw)
    except ValueError as exc:
        raise _BadOutput("invalid JSON") from exc
    if not isinstance(data, dict):
        raise _BadOutput("not a JSON object")
    reply, draft, topics = data.get("reply"), data.get("draft"), data.get("topics_covered")
    if not isinstance(reply, str) or not reply.strip():
        raise _BadOutput("reply missing or not text")
    if not isinstance(draft, str):
        raise _BadOutput("draft missing or not text")
    if not isinstance(topics, list) or not all(isinstance(t, str) for t in topics):
        raise _BadOutput("topics_covered missing or not a list of text")
    # The reply becomes assistant history on the next request, and the draft is sent back every
    # turn: a reply or draft over the request limits would make every later call fail validation
    # and strand the tenant. Treat it as bad output so the single retry, then the refund, apply.
    if len(reply) > settings.KB_WRITER_MAX_ASSISTANT_MESSAGE_CHARS:
        raise _BadOutput("reply too long")
    if len(draft) > settings.KB_WRITER_MAX_DRAFT_CHARS:
        raise _BadOutput("draft too long")
    # Unknown ids are dropped, repeats collapsed; the order the model gave is kept.
    known = list(dict.fromkeys(t for t in topics if t in TOPIC_IDS))
    return reply, draft, known


def _usage(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    try:
        return int(usage.prompt_tokens or 0), int(usage.completion_tokens or 0)
    except (AttributeError, TypeError, ValueError):
        return 0, 0


async def run_turn(req: WriterTurnRequest, *, regenerate: bool = False) -> WriterResult:
    """Ask the model for the next reply and the whole current draft.

    Tokens from every attempt are summed (a malformed first answer was still billed upstream).
    Raises `KbWriterError(UNAVAILABLE)` once both attempts have failed; the caller refunds. The
    error carries the summed `prompt_tokens` / `completion_tokens` of the failed attempts.
    """
    messages = build_messages(req, regenerate)
    prompt_tokens = 0
    completion_tokens = 0

    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            await openai_llm_rate_limiter.acquire()
            client = openai.AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
            kwargs = build_chat_completion_kwargs(
                model=settings.OPENAI_LLM_MODEL,
                messages=messages,
                max_tokens=MAX_COMPLETION_TOKENS,
                temperature=0.2,
                top_p=0.8,
                response_format=_RESPONSE_FORMAT,
                reasoning_effort=settings.OPENAI_REASONING_EFFORT,
            )
            response = await client.chat.completions.create(**kwargs)
            used_prompt, used_completion = _usage(response)
            prompt_tokens += used_prompt
            completion_tokens += used_completion
            reply, draft, topics = _parse(response.choices[0].message.content)
            return WriterResult(
                reply=reply,
                draft=draft,
                topics_covered=topics,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
        except _BadOutput as exc:
            # Log the reason only, never the model output or the tenant's text.
            logger.warning(f"Knowledge writer bad output (attempt {attempt}): {exc}")
        except Exception as exc:
            # Log the exception type only: provider messages can echo request content.
            logger.error(
                f"Knowledge writer model call failed (attempt {attempt}): {type(exc).__name__}"
            )

    # Both attempts failed: hand the tokens that were still billed to the caller (telemetry).
    error = KbWriterError(UNAVAILABLE)
    error.prompt_tokens = prompt_tokens
    error.completion_tokens = completion_tokens
    raise error
