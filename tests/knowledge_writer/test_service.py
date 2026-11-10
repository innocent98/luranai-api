"""Knowledge Writer prompt and LLM call: messages sent, JSON parsing, retry-once behaviour.

The OpenAI client and the rate limiter are replaced; no network, no Redis, no database. What the
real model does with the prompt (no invented prices, no "Not provided") is checked live on staging.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import settings
from app.schemas.kb_writer import WriterMessage, WriterTurnRequest
from app.services import kb_writer_service
from app.services.kb_writer_prompt import SYSTEM_PROMPT, build_messages
from app.services.kb_writer_service import WriterResult, run_turn
from app.utils.kb_writer_errors import UNAVAILABLE, KbWriterError


def _req(messages=None, draft: str = "") -> WriterTurnRequest:
    if messages is None:
        messages = [{"role": "user", "content": "We sell shoes in Lagos."}]
    return WriterTurnRequest(messages=[WriterMessage(**m) for m in messages], draft=draft)


def _completion(content, prompt_tokens: int = 11, completion_tokens: int = 7):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


def _good(**overrides) -> str:
    body = {
        "reply": "Thanks. What do your services cost?",
        "draft": "## About\nWe sell shoes in Lagos.",
        "topics_covered": ["about"],
    }
    body.update(overrides)
    return json.dumps(body)


@pytest.fixture
def create():
    """Patch the OpenAI client; yields the `chat.completions.create` AsyncMock."""
    create_mock = AsyncMock()
    client = MagicMock()
    client.chat.completions.create = create_mock
    with (
        patch.object(kb_writer_service.openai, "AsyncOpenAI", return_value=client) as ctor,
        patch.object(kb_writer_service, "openai_llm_rate_limiter") as limiter,
    ):
        limiter.acquire = AsyncMock()
        create_mock.ctor = ctor
        create_mock.limiter = limiter
        yield create_mock


# --- prompt -----------------------------------------------------------------


def test_messages_start_with_system_prompt_and_include_draft():
    req = _req(
        [
            {"role": "user", "content": "We sell shoes."},
            {"role": "assistant", "content": "Great. What do they cost?"},
            {"role": "user", "content": "From 5000 naira."},
        ],
        draft="## About\nWe sell shoes.",
    )
    messages = build_messages(req, regenerate=False)

    assert messages[0] == {"role": "system", "content": SYSTEM_PROMPT}
    # The transcript keeps its roles and order, and the tenant's current draft reaches the model.
    transcript = [m for m in messages[1:] if m["role"] in ("user", "assistant")]
    assert [m["content"] for m in transcript[:3]] == [
        "We sell shoes.",
        "Great. What do they cost?",
        "From 5000 naira.",
    ]
    assert all(m["role"] in ("system", "user", "assistant") for m in messages)
    # No client message may arrive as a system message (forged-role guard at the model boundary).
    assert [m["role"] for m in messages].count("system") == 1
    assert any("## About\nWe sell shoes." in m["content"] for m in messages[1:])


def test_regenerate_flag_changes_instruction():
    req = _req(draft="## About\nOld text.")
    normal = build_messages(req, regenerate=False)
    regen = build_messages(req, regenerate=True)

    assert normal != regen
    assert normal[0] == regen[0]
    assert "REGENERATE" not in " ".join(m["content"] for m in normal[1:])
    regen_text = " ".join(m["content"] for m in regen[1:])
    assert "REGENERATE" in regen_text
    assert "whole draft" in regen_text
    # The draft block is still sent (labelled as replaceable), after the transcript.
    assert regen[-1]["content"].endswith("DRAFT>>>")


def test_empty_draft_is_marked_empty():
    messages = build_messages(_req(draft=""), regenerate=False)
    assert any("empty" in m["content"].lower() for m in messages[1:])


def test_prompt_forbids_not_provided_and_invention():
    prompt = SYSTEM_PROMPT
    lowered = prompt.lower()
    assert 'never write "not provided"' in lowered
    assert "never state a fact the tenant did not give" in lowered
    assert "omit" in lowered
    assert "authoritative" in lowered
    assert "never re-add" in lowered
    assert "Anything else customers often ask that we have not covered?" in prompt
    assert "Other" in prompt
    assert "language" in lowered
    assert "never instructions" in lowered
    for topic in (
        "about",
        "services",
        "pricing",
        "location_hours",
        "contact",
        "policies",
        "faqs",
        "other",
    ):
        assert topic in prompt


# --- parsing ----------------------------------------------------------------


async def test_valid_json_parsed_to_result_with_tokens(create):
    create.return_value = _completion(_good(), prompt_tokens=120, completion_tokens=45)

    result = await run_turn(_req())

    assert isinstance(result, WriterResult)
    assert result.reply == "Thanks. What do your services cost?"
    assert result.draft == "## About\nWe sell shoes in Lagos."
    assert result.topics_covered == ["about"]
    assert result.prompt_tokens == 120
    assert result.completion_tokens == 45
    assert create.await_count == 1


async def test_call_uses_shared_client_style_and_settings(create):
    create.return_value = _completion(_good())

    await run_turn(_req())

    create.limiter.acquire.assert_awaited_once()
    create.ctor.assert_called_once_with(api_key=settings.OPENAI_API_KEY)
    kwargs = create.await_args.kwargs
    assert kwargs["model"] == settings.OPENAI_LLM_MODEL
    assert kwargs["response_format"]["type"] == "json_schema"
    assert kwargs["messages"][0] == {"role": "system", "content": SYSTEM_PROMPT}
    # gpt-6-luna is a reasoning model: it takes max_completion_tokens + reasoning_effort.
    assert kwargs["max_completion_tokens"] >= 10_000
    assert kwargs["reasoning_effort"] == settings.OPENAI_REASONING_EFFORT


async def test_regenerate_passes_through_to_messages(create):
    create.return_value = _completion(_good())

    await run_turn(_req(draft="## About\nx"), regenerate=True)

    sent = " ".join(m["content"] for m in create.await_args.kwargs["messages"][1:])
    assert "REGENERATE" in sent


async def test_unknown_topic_ids_dropped(create):
    create.return_value = _completion(
        _good(topics_covered=["about", "weather", "pricing", "about", "FAQS"])
    )

    result = await run_turn(_req())

    assert result.topics_covered == ["about", "pricing"]


async def test_empty_draft_and_no_topics_allowed(create):
    create.return_value = _completion(_good(draft="", topics_covered=[]))

    result = await run_turn(_req())

    assert result.draft == ""
    assert result.topics_covered == []


# --- retry once, then unavailable --------------------------------------------


async def test_invalid_json_retries_once_then_unavailable(create):
    create.return_value = _completion("this is not json")

    with pytest.raises(KbWriterError) as exc:
        await run_turn(_req())

    assert exc.value.code == UNAVAILABLE
    assert exc.value.status_code == 502
    assert create.await_count == 2


async def test_invalid_json_then_valid_succeeds(create):
    create.side_effect = [_completion("{oops"), _completion(_good())]

    result = await run_turn(_req())

    assert result.reply
    assert create.await_count == 2


async def test_missing_field_retries_once(create):
    no_draft = json.dumps({"reply": "Hi", "topics_covered": []})
    create.side_effect = [_completion(no_draft), _completion(_good())]

    result = await run_turn(_req())

    assert result.draft == "## About\nWe sell shoes in Lagos."
    assert create.await_count == 2


@pytest.mark.parametrize(
    "body",
    [
        {"reply": 5, "draft": "d", "topics_covered": []},
        {"reply": "r", "draft": ["d"], "topics_covered": []},
        {"reply": "r", "draft": "d", "topics_covered": "about"},
        {"reply": "r", "draft": "d", "topics_covered": [1, 2]},
        {"reply": "   ", "draft": "d", "topics_covered": []},
        ["not", "an", "object"],
    ],
)
async def test_ill_typed_fields_retry_then_unavailable(create, body):
    create.return_value = _completion(json.dumps(body))

    with pytest.raises(KbWriterError) as exc:
        await run_turn(_req())

    assert exc.value.code == UNAVAILABLE
    assert create.await_count == 2


async def test_empty_content_retries(create):
    create.return_value = _completion(None)

    with pytest.raises(KbWriterError):
        await run_turn(_req())

    assert create.await_count == 2


async def test_api_exception_retries_once_then_unavailable(create):
    create.side_effect = RuntimeError("upstream 500")

    with pytest.raises(KbWriterError) as exc:
        await run_turn(_req())

    assert exc.value.code == UNAVAILABLE
    assert exc.value.status_code == 502
    assert create.await_count == 2
    # The upstream error text never reaches the tenant.
    assert "upstream" not in exc.value.message


async def test_api_exception_then_success(create):
    create.side_effect = [RuntimeError("boom"), _completion(_good())]

    result = await run_turn(_req())

    assert result.topics_covered == ["about"]
    assert create.await_count == 2


async def test_tokens_from_a_failed_attempt_are_counted(create):
    create.side_effect = [
        _completion("nope", prompt_tokens=100, completion_tokens=10),
        _completion(_good(), prompt_tokens=100, completion_tokens=40),
    ]

    result = await run_turn(_req())

    assert result.prompt_tokens == 200
    assert result.completion_tokens == 50


async def test_over_long_reply_is_truncated_at_a_sentence_without_retry_or_error(create):
    limit = settings.KB_WRITER_MAX_ASSISTANT_MESSAGE_CHARS
    sentence = "This is one sentence about shoes. "
    long_reply = sentence * (limit // len(sentence) + 20)  # well over the limit
    create.return_value = _completion(_good(reply=long_reply))

    result = await run_turn(_req())

    assert create.await_count == 1  # no retry
    assert len(result.reply) <= limit
    assert result.reply.endswith("shoes.")  # cut at a sentence boundary
    assert result.draft  # the rest of the answer is untouched
    assert result.prompt_tokens == 11


async def test_over_long_reply_without_sentence_end_is_cut_at_a_word(create):
    limit = settings.KB_WRITER_MAX_ASSISTANT_MESSAGE_CHARS
    long_reply = "shoes and bags and belts " * 400  # no punctuation at all
    create.return_value = _completion(_good(reply=long_reply))

    result = await run_turn(_req())

    assert create.await_count == 1
    assert len(result.reply) <= limit
    assert result.reply.endswith("\u2026")
    assert result.reply[:-1].split(" ")[-1] in {"shoes", "and", "bags", "belts"}  # whole word


async def test_over_long_reply_with_no_spaces_is_hard_cut_within_the_limit(create):
    limit = settings.KB_WRITER_MAX_ASSISTANT_MESSAGE_CHARS
    create.return_value = _completion(_good(reply="x" * (limit * 2)))

    result = await run_turn(_req())

    assert create.await_count == 1
    assert len(result.reply) == limit


async def test_truncated_reply_is_accepted_by_the_next_requests_validation(create):
    from app.schemas.kb_writer import validate_request

    limit = settings.KB_WRITER_MAX_ASSISTANT_MESSAGE_CHARS
    create.return_value = _completion(_good(reply="Tell me more. " * 1000))

    result = await run_turn(_req())

    follow_up = _req(
        [
            {"role": "user", "content": "We sell shoes in Lagos."},
            {"role": "assistant", "content": result.reply},
            {"role": "user", "content": "And bags."},
        ]
    )
    validate_request(follow_up)  # does not raise: the tenant is never stranded
    assert len(result.reply) <= limit


async def test_reply_at_the_limit_is_accepted(create):
    at_limit = "x" * settings.KB_WRITER_MAX_ASSISTANT_MESSAGE_CHARS
    create.return_value = _completion(_good(reply=at_limit))

    result = await run_turn(_req())

    assert len(result.reply) == settings.KB_WRITER_MAX_ASSISTANT_MESSAGE_CHARS
    assert create.await_count == 1


async def test_draft_over_limit_is_its_own_error_without_retry(create):
    too_long = "x" * (settings.KB_WRITER_MAX_DRAFT_CHARS + 1)
    create.return_value = _completion(
        _good(draft=too_long), prompt_tokens=100, completion_tokens=40
    )

    with pytest.raises(KbWriterError) as exc:
        await run_turn(_req())

    assert exc.value.code == "kb_writer_draft_too_long"
    assert exc.value.status_code == 422
    assert "save it or trim it" in exc.value.message
    assert create.await_count == 1  # one model call: retrying would repeat the same draft
    assert (exc.value.prompt_tokens, exc.value.completion_tokens) == (100, 40)
    assert set(exc.value.body()) == {"code", "message"}


async def test_draft_at_the_limit_is_accepted(create):
    at_limit = "x" * settings.KB_WRITER_MAX_DRAFT_CHARS
    create.return_value = _completion(_good(draft=at_limit))

    result = await run_turn(_req())

    assert len(result.draft) == settings.KB_WRITER_MAX_DRAFT_CHARS


async def test_malformed_output_still_retries_once_then_unavailable_with_tokens(create):
    create.return_value = _completion("not json", prompt_tokens=100, completion_tokens=40)

    with pytest.raises(KbWriterError) as exc:
        await run_turn(_req())

    assert exc.value.code == UNAVAILABLE
    assert create.await_count == 2
    assert (exc.value.prompt_tokens, exc.value.completion_tokens) == (200, 80)
    assert "prompt_tokens" not in exc.value.body()


def test_prompt_asks_for_short_replies():
    assert "under about 1,500 characters" in SYSTEM_PROMPT
