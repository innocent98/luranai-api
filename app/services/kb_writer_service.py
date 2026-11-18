"""Knowledge Writer: one stateless model call per request.

The call shape is the one `RAGService._call_openai_raw` uses (rate limiter, `openai.AsyncOpenAI`,
`build_chat_completion_kwargs`, `settings.OPENAI_LLM_MODEL`, `settings.KB_WRITER_REASONING_EFFORT`);
there is no second client style. Nothing is stored here and nothing touches the usage counter:
the endpoint reserves turns before calling `run_turn` and refunds if it raises. The single retry
below is therefore never charged separately.
"""

import json
import re
from dataclasses import dataclass
from typing import Any

import openai
from loguru import logger

from app.core.config import settings
from app.schemas.kb_writer import WriterTurnRequest
from app.services.kb_writer_prompt import (
    TOPIC_IDS,
    build_messages,
    draft_close_marker,
    draft_open_marker,
    new_nonce,
)
from app.services.rag_service import build_chat_completion_kwargs
from app.utils.kb_writer_errors import DRAFT_TOO_LONG, UNAVAILABLE, KbWriterError
from app.utils.rate_limiter import openai_llm_rate_limiter

# A reasoning model counts its hidden reasoning tokens inside max_completion_tokens, so the budget
# covers three things: the draft itself, the JSON wrapper and reply, and the reasoning.
#   - The draft is capped at 20,000 characters (KB_WRITER_MAX_DRAFT_CHARS), and the model returns
#     the whole draft every turn. Worst case is non-Latin or heavily accented text at about two
#     characters per token: 20,000 / 2 = 10,000 tokens, plus JSON escaping of newlines and quotes.
#   - The reply is a short question or acknowledgement: well under 500 tokens.
#   - Reasoning at effort "low" (settings.KB_WRITER_REASONING_EFFORT, kept at low when the chat
#     default moved to medium): a few thousand tokens.
# 10,000 + 500 + ~5,500 headroom = 16,000. Hitting the ceiling would truncate the JSON, which is
# retried once and then reported as unavailable, so too small is worse than a little generous.
# build_chat_completion_kwargs adds REASONING_HEADROOM on top (1,024 at "low"), so the request
# sends 17,024; the figure here is the draft budget the code relies on.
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


class _DraftTooLong(Exception):
    """The model's draft is over the draft limit: not retried (see `_parse`)."""


# Bounded runs: an unbounded `[.!?]+` backtracks quadratically on a long run of "!" (defect 4).
_SENTENCE_END = re.compile(r"[.!?]{1,3}[\"')\]]{0,3}(?=\s|$)")
_ELLIPSIS = "\u2026"


def _fit_reply(reply: str, limit: int) -> str:
    """Cut an over-long reply to at most `limit` characters, at a sentence end if one is
    reasonably far in, else at a word boundary (marked with an ellipsis), else hard."""
    if len(reply) <= limit:
        return reply
    # Scan only the part that can matter (one extra character for the look-ahead).
    ends = [m.end() for m in _SENTENCE_END.finditer(reply[: limit + 1]) if m.end() <= limit]
    if ends and ends[-1] >= limit // 2:
        return reply[: ends[-1]].rstrip()
    room = reply[: limit - 1]
    cut = room.rfind(" ")
    if cut < limit // 2:  # no usable space (e.g. one very long token): hard cut
        cut = len(room)
    return room[:cut].rstrip(" ,;:-") + _ELLIPSIS


def _strip_marker_lines(draft: str, nonce: str) -> str:
    """Drop any line that is exactly this request's draft marker. The model may echo the
    delimiters it was given; the owner cannot know the nonce, so no owner text is ever lost."""
    markers = {draft_open_marker(nonce), draft_close_marker(nonce)}
    lines = draft.split("\n")
    kept = [ln for ln in lines if ln.strip() not in markers]
    return draft if len(kept) == len(lines) else "\n".join(kept).strip("\n")


def _parse(raw: str | None, nonce: str = "") -> tuple[str, str, list[str]]:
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
    # turn, so each must stay within what `validate_request` accepts or every later call would
    # fail and strand the tenant.
    # - An over-long reply is cut to the limit (not an error: a tenant could otherwise trigger
    #   retries on purpose, e.g. by asking for a 6,000 character reply).
    # - An over-long draft cannot be cut safely (it is the tenant's document) and a retry would
    #   just repeat it, so it is its own error: no retry, the caller refunds.
    if nonce:
        draft = _strip_marker_lines(draft, nonce)
    reply = _fit_reply(reply, settings.KB_WRITER_MAX_ASSISTANT_MESSAGE_CHARS)
    if len(draft) > settings.KB_WRITER_MAX_DRAFT_CHARS:
        raise _DraftTooLong()
    # Unknown ids are dropped, repeats collapsed; the order the model gave is kept.
    known = list(dict.fromkeys(t for t in topics if t in TOPIC_IDS))
    return reply, draft, known


def _usage(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    try:
        return int(usage.prompt_tokens or 0), int(usage.completion_tokens or 0)
    except (AttributeError, TypeError, ValueError):
        return 0, 0


async def run_turn(
    req: WriterTurnRequest, *, regenerate: bool = False, nonce: str | None = None
) -> WriterResult:
    """Ask the model for the next reply and the whole current draft.

    Tokens from every attempt are summed (a malformed first answer was still billed upstream).
    Raises `KbWriterError(UNAVAILABLE)` once both attempts have failed, or `kb_writer_draft_too_long`
    at once (no retry) when the model's draft is over the draft limit; the caller refunds either
    way (within its refund budget). The error carries the summed `prompt_tokens` /
    `completion_tokens` of the failed attempts. An over-long reply is truncated, not an error.
    """
    # One nonce per request: both attempts send the same messages.
    nonce = nonce or new_nonce()
    messages = build_messages(req, regenerate, nonce)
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
                reasoning_effort=settings.KB_WRITER_REASONING_EFFORT,
            )
            response = await client.chat.completions.create(**kwargs)
            used_prompt, used_completion = _usage(response)
            prompt_tokens += used_prompt
            completion_tokens += used_completion
            reply, draft, topics = _parse(response.choices[0].message.content, nonce)
            return WriterResult(
                reply=reply,
                draft=draft,
                topics_covered=topics,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
        except _DraftTooLong:
            logger.warning("Knowledge writer draft over the limit (attempt {})", attempt)
            error = KbWriterError(
                DRAFT_TOO_LONG,
                "The draft has grown too long for the Knowledge Writer to continue. "
                "Please save it or trim it, then try again.",
            )
            error.prompt_tokens = prompt_tokens
            error.completion_tokens = completion_tokens
            raise error from None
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
