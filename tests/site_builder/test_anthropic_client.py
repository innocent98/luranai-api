"""`AnthropicClient`: the request it builds and how it maps the SDK's answers and errors.

A fake SDK client stands in for `anthropic.Anthropic().messages`: no network and no key.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest

from app.core.config import settings
from app.site_builder import llm
from app.site_builder.cost import cost_usd, price_for
from app.site_builder.llm import AnthropicClient, ModelCallError, ProviderUnavailable
from app.site_builder.schema_tools import strict_response_format

_REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

MESSAGES = [
    {"role": "system", "content": "You write sites."},
    {"role": "system", "content": "Be brief."},
    {"role": "user", "content": "A bakery in Lagos."},
]


@pytest.fixture(autouse=True)
def _forget_forced_tool_refusals():
    llm._NO_FORCED_TOOL_CHOICE.clear()
    yield
    llm._NO_FORCED_TOOL_CHOICE.clear()


def _status_error(cls, status: int, message: str):
    return cls(message, response=httpx.Response(status, request=_REQ), body=None)


def _tool_response(payload: Any, *, stop: str = "tool_use", usage: Any = None):
    return SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="ignored preamble"),
            SimpleNamespace(type="tool_use", name="site_spec", id="t1", input=payload),
        ],
        stop_reason=stop,
        usage=usage or SimpleNamespace(input_tokens=1200, output_tokens=3400),
    )


class _FakeMessages:
    def __init__(self, result: Any):
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any):
        self.calls.append({**kwargs})
        result = self.result
        if isinstance(result, list):  # one scripted answer per call, the last one repeats
            result = result[min(len(self.calls) - 1, len(result) - 1)]
        if isinstance(result, Exception):
            raise result
        return result


def _client(result: Any) -> tuple[AnthropicClient, _FakeMessages]:
    client = AnthropicClient(api_key="sk-ant-test-not-real")
    fake = _FakeMessages(result)
    client._client = SimpleNamespace(messages=fake)  # type: ignore[assignment]
    return client, fake


def _complete(client: AnthropicClient, *, response_format=None, max_tokens: int = 4000):
    return client.complete(
        model="claude-haiku-5-5",
        messages=list(MESSAGES),
        response_format=response_format,
        reasoning_effort="low",
        max_tokens=max_tokens,
    )


def test_structured_output_is_a_forced_tool_call_with_the_same_schema():
    fmt = strict_response_format(0)
    client, fake = _client(_tool_response({"ok": True}))
    _complete(client, response_format=fmt)
    sent = fake.calls[0]
    tool = sent["tools"][0]
    assert tool["name"] == "site_spec"
    assert tool["input_schema"] == fmt["json_schema"]["schema"]
    assert sent["tool_choice"] == {"type": "tool", "name": "site_spec"}
    assert sent["model"] == "claude-haiku-5-5"
    assert sent["max_tokens"] == 4000


def test_system_messages_move_to_the_system_parameter():
    client, fake = _client(_tool_response({"ok": True}))
    _complete(client, response_format=strict_response_format(0))
    sent = fake.calls[0]
    assert sent["system"] == "You write sites.\n\nBe brief."
    assert sent["messages"] == [{"role": "user", "content": "A bakery in Lagos."}]


def test_no_system_message_omits_the_parameter_and_thinking_is_never_requested():
    client, fake = _client(_tool_response({"ok": True}))
    client.complete(
        model="claude-haiku-5-5",
        messages=[{"role": "user", "content": "hi"}],
        response_format=strict_response_format(0),
        reasoning_effort="high",
        max_tokens=100,
    )
    sent = fake.calls[0]
    assert "system" not in sent
    assert "thinking" not in sent
    assert "temperature" not in sent


def test_the_tool_input_comes_back_as_json_text():
    payload = {"name": "Crumb & Co", "pages": [{"path": "/", "n": 1}], "note": "naïve ₦"}
    client, _ = _client(_tool_response(payload))
    out = _complete(client, response_format=strict_response_format(0))
    assert json.loads(out.content) == payload
    assert "ignored preamble" not in out.content
    assert out.finish_reason == "stop"


def test_plain_text_answer_without_a_response_format():
    resp = SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="Hello "),
            SimpleNamespace(type="text", text="there"),
        ],
        stop_reason="end_turn",
        usage=SimpleNamespace(input_tokens=5, output_tokens=2),
    )
    client, fake = _client(resp)
    out = _complete(client)
    assert out.content == "Hello there"
    assert "tools" not in fake.calls[0]
    assert "tool_choice" not in fake.calls[0]


def test_usage_is_mapped_and_priced():
    client, _ = _client(_tool_response({"ok": True}))
    out = _complete(client, response_format=strict_response_format(0))
    assert (out.usage.input_tokens, out.usage.output_tokens, out.usage.reasoning_tokens) == (
        1200,
        3400,
        0,
    )
    assert out.seconds >= 0
    assert cost_usd("claude-haiku-5-5", out.usage) == pytest.approx(
        1200 * 0.10 / 1e6 + 3400 * 0.50 / 1e6
    )


def test_cache_tokens_count_as_input_and_thinking_tokens_are_reported():
    usage = SimpleNamespace(
        input_tokens=100,
        cache_creation_input_tokens=50,
        cache_read_input_tokens=25,
        output_tokens=900,
        output_tokens_details=SimpleNamespace(thinking_tokens=300),
    )
    client, _ = _client(_tool_response({"ok": True}, usage=usage))
    out = _complete(client, response_format=strict_response_format(0))
    assert out.usage.input_tokens == 175
    assert out.usage.output_tokens == 900
    assert out.usage.reasoning_tokens == 300


def test_hitting_max_tokens_is_reported_as_length():
    client, _ = _client(_tool_response({"pages": []}, stop="max_tokens"))
    out = _complete(client, response_format=strict_response_format(0))
    assert out.finish_reason == "length"


def test_a_reply_with_no_tool_call_returns_empty_content():
    resp = SimpleNamespace(
        content=[], stop_reason="end_turn", usage=SimpleNamespace(input_tokens=3, output_tokens=0)
    )
    client, _ = _client(resp)
    assert _complete(client, response_format=strict_response_format(0)).content == ""


def test_a_response_format_without_a_schema_is_rejected_before_any_call():
    client, fake = _client(_tool_response({}))
    with pytest.raises(ModelCallError) as err:
        _complete(client, response_format={"type": "json_object"})
    assert err.value.schema_rejected and err.value.status == 400
    assert fake.calls == []


def test_the_tool_name_is_made_safe():
    fmt = {"type": "json_schema", "json_schema": {"name": "my spec!", "schema": {"type": "object"}}}
    client, fake = _client(_tool_response({}))
    _complete(client, response_format=fmt)
    assert fake.calls[0]["tools"][0]["name"] == "my_spec_"


@pytest.mark.parametrize(
    "model", ["claude-sonnet-5-6", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"]
)
def test_models_known_to_refuse_a_forced_tool_are_asked_with_auto_straight_away(model):
    client, fake = _client(_tool_response({"ok": True}))
    out = client.complete(
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        response_format=strict_response_format(0),
        reasoning_effort="medium",
        max_tokens=100,
    )
    assert json.loads(out.content) == {"ok": True}
    assert len(fake.calls) == 1  # no rejected request to pay for first
    assert fake.calls[0]["tool_choice"] == {"type": "auto"}
    assert "calling the `site_spec` tool" in fake.calls[0]["system"]
    assert fake.calls[0]["output_config"] == {"effort": "medium"}
    assert "thinking" not in fake.calls[0] and "temperature" not in fake.calls[0]


def test_a_model_that_refuses_a_forced_tool_is_asked_again_with_auto():
    refusal = _status_error(
        anthropic.BadRequestError, 400, 'tool_choice: type "tool" and "any" are not supported'
    )
    client, fake = _client([refusal, _tool_response({"ok": True})])
    out = client.complete(
        model="claude-haiku-5-5",
        messages=list(MESSAGES),
        response_format=strict_response_format(0),
        reasoning_effort="low",
        max_tokens=100,
    )
    assert json.loads(out.content) == {"ok": True}
    assert len(fake.calls) == 2
    assert fake.calls[0]["tool_choice"]["type"] == "tool"
    assert fake.calls[1]["tool_choice"] == {"type": "auto"}
    assert "site_spec" in fake.calls[1]["system"] and fake.calls[1]["system"].startswith(
        "You write"
    )
    # Remembered: the next call to that model goes straight to auto (no wasted request).
    fake.calls.clear()
    fake.result = _tool_response({"ok": True})
    client.complete(
        model="claude-haiku-5-5",
        messages=list(MESSAGES),
        response_format=strict_response_format(0),
        reasoning_effort="low",
        max_tokens=100,
    )
    assert [c["tool_choice"]["type"] for c in fake.calls] == ["auto"]


def test_auto_fallback_without_a_system_message_still_tells_the_model_to_use_the_tool():
    refusal = _status_error(anthropic.BadRequestError, 400, "tool_choice not supported")
    client, fake = _client([refusal, _tool_response({"ok": True})])
    client.complete(
        model="claude-haiku-5-5-b",
        messages=[{"role": "user", "content": "hi"}],
        response_format=strict_response_format(0),
        reasoning_effort="low",
        max_tokens=100,
    )
    assert "calling the `site_spec` tool" in fake.calls[1]["system"]


def test_a_second_400_after_the_auto_retry_is_reported():
    refusal = _status_error(anthropic.BadRequestError, 400, "tool_choice not supported")
    other = _status_error(anthropic.BadRequestError, 400, "input_schema is invalid")
    client, _ = _client([refusal, other])
    with pytest.raises(ModelCallError) as caught:
        _complete(client, response_format=strict_response_format(0))
    assert caught.value.schema_rejected


# --- error mapping: the same contract as OpenAIClient -----------------------------------------


def test_a_400_about_the_schema_is_a_schema_rejection():
    err = _status_error(anthropic.BadRequestError, 400, "tools.0.input_schema: invalid schema")
    client, _ = _client(err)
    with pytest.raises(ModelCallError) as caught:
        _complete(client, response_format=strict_response_format(0))
    e = caught.value
    assert (e.status, e.schema_rejected, e.retryable, e.timed_out) == (400, True, False, False)


def test_a_400_about_something_else_is_not_a_schema_rejection():
    err = _status_error(anthropic.BadRequestError, 400, "prompt is too long: 250000 tokens")
    client, _ = _client(err)
    with pytest.raises(ModelCallError) as caught:
        _complete(client, response_format=strict_response_format(0))
    assert caught.value.status == 400 and not caught.value.schema_rejected


def test_a_400_without_a_response_format_is_never_a_schema_rejection():
    err = _status_error(anthropic.BadRequestError, 400, "invalid schema somewhere")
    client, _ = _client(err)
    with pytest.raises(ModelCallError) as caught:
        _complete(client)
    assert not caught.value.schema_rejected


def test_a_timeout_is_retryable_and_marked_timed_out():
    client, _ = _client(anthropic.APITimeoutError(request=_REQ))
    with pytest.raises(ModelCallError) as caught:
        _complete(client, response_format=strict_response_format(0))
    e = caught.value
    assert (e.status, e.retryable, e.timed_out, e.schema_rejected) == (None, True, True, False)


@pytest.mark.parametrize(
    "cls,status",
    [
        (anthropic.RateLimitError, 429),
        (anthropic.InternalServerError, 500),
        (anthropic.InternalServerError, 529),
    ],
)
def test_429_and_5xx_are_retryable(cls, status):
    client, _ = _client(_status_error(cls, status, "try later"))
    with pytest.raises(ModelCallError) as caught:
        _complete(client, response_format=strict_response_format(0))
    e = caught.value
    assert (e.status, e.retryable, e.timed_out) == (status, True, False)


def test_other_4xx_are_not_retryable():
    client, _ = _client(_status_error(anthropic.AuthenticationError, 401, "invalid x-api-key"))
    with pytest.raises(ModelCallError) as caught:
        _complete(client, response_format=strict_response_format(0))
    assert (caught.value.status, caught.value.retryable) == (401, False)


def test_a_refused_connection_is_retryable_but_not_timed_out():
    client, _ = _client(anthropic.APIConnectionError(request=_REQ))
    with pytest.raises(ModelCallError) as caught:
        _complete(client, response_format=strict_response_format(0))
    e = caught.value
    assert (e.status, e.retryable, e.timed_out) == (None, True, False)


def test_error_text_is_truncated():
    client, _ = _client(_status_error(anthropic.InternalServerError, 500, "x" * 5000))
    with pytest.raises(ModelCallError) as caught:
        _complete(client, response_format=strict_response_format(0))
    assert len(str(caught.value)) <= 600


# --- construction and registry ----------------------------------------------------------------


def test_a_missing_key_is_provider_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None)
    with pytest.raises(ProviderUnavailable):
        AnthropicClient()
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    with pytest.raises(ProviderUnavailable):
        llm.get_client("anthropic")


def test_the_registry_builds_a_real_client_from_settings_with_no_sdk_retries(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "sk-ant-test-not-real")
    monkeypatch.setattr(settings, "SITE_BUILDER_CALL_TIMEOUT_S", 150)
    client = llm.get_client("anthropic")
    assert isinstance(client, AnthropicClient)
    assert client._client.max_retries == 0
    assert client._client.timeout == 150.0
    assert llm.get_client("anthropic", timeout=45).__dict__["_client"].timeout == 45.0


def test_claude_models_have_built_in_prices():
    assert price_for("claude-haiku-5-5") == (0.10, 0.50)
    assert price_for("claude-sonnet-5-5") == (2.00, 10.00)
    assert price_for("claude-sonnet-5-6") == (2.00, 10.00)
    assert price_for("claude-opus-5-5") == (4.00, 20.00)
    assert price_for("gpt-6-luna") == (0.10, 0.50)


def test_a_full_context_window_is_reported_as_length():
    from app.site_builder.llm import _ANTHROPIC_STOP_TO_FINISH

    assert _ANTHROPIC_STOP_TO_FINISH["model_context_window_exceeded"] == "length"
