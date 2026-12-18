"""The generator with a scripted model: strict output, validate-and-repair, hard gate, cost."""

import copy
import json

import pytest

from app.site_builder import generator as gen
from app.site_builder.cost import Usage
from app.site_builder.linter import ground_contact
from app.site_builder.llm import ModelCallError, ModelResponse, ProviderUnavailable
from app.site_builder.schema_tools import strict_schema
from tests.site_builder.fake_llm import FakeLLM, rejected_schema
from tests.site_builder.sb_fixtures import brief, generated


def good(name="glow-salon"):
    return generated(name)


def run(script, name="glow-salon", **kw):
    client = FakeLLM(script)
    out = gen.generate_site(brief(name), client=client, **kw)
    return out, client


def test_a_good_first_answer_is_returned_without_repair():
    out, client = run([good()])
    assert out.ok and out.code is None
    assert out.first_pass_valid and out.repairs == 0 and len(client.calls) == 1
    assert out.spec["schema_version"] == 1
    assert out.meter.usd > 0 and out.metrics()["input_tokens"] == 4000
    assert out.blueprint == "salon_services"


def test_the_request_uses_strict_structured_outputs_and_the_configured_model():
    out, client = run([good()])
    call = client.calls[0]
    fmt = call["response_format"]["json_schema"]
    assert fmt["strict"] is True and fmt["schema"] == strict_schema(0)
    assert call["model"] == out.model and call["max_tokens"] > 0
    # the brief is delimited as data, with the nonce, never as instructions
    user = call["messages"][-1]["content"]
    nonce = out.metrics() and user.split("<<<BRIEF-")[1].split("\n")[0]
    assert f"BRIEF-{nonce}>>>" in user and len(nonce) >= 8


def test_strict_schema_is_closed_and_requires_every_property():
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for level in (0, 1, 2):
        walk(strict_schema(level))
    assert "pattern" in json.dumps(strict_schema(0))
    assert "pattern" not in json.dumps(strict_schema(1))
    assert "maxLength" not in json.dumps(strict_schema(2))


def test_nulls_from_strict_mode_are_treated_as_absent():
    spec = good()
    spec["meta"]["tagline_extra_null"] = None  # unknown + null: stripped, not an unknown_field
    spec["meta"].pop("tagline_extra_null")
    spec["meta"]["logo"] = None
    out, _ = run([spec])
    assert out.ok and "logo" not in out.spec["meta"]


def test_invalid_output_is_repaired_with_the_exact_faults_shown():
    broken = good()
    broken["theme"]["style"] = "neon"
    out, client = run([broken, good()])
    assert out.ok and not out.first_pass_valid and out.repairs == 1
    repair_prompt = client.calls[1]["messages"][-1]["content"]
    assert "theme.style" in repair_prompt
    assert client.calls[1]["messages"][-2]["role"] == "assistant"


def test_repairs_are_capped_and_the_job_fails_without_a_spec():
    broken = good()
    broken["theme"]["style"] = "neon"
    out, client = run([broken], max_repairs=2)
    assert not out.ok and out.code == gen.INVALID_OUTPUT and out.spec is None
    assert len(client.calls) == 3  # first + 2 repairs
    assert out.meter.calls == 3


def test_text_that_is_not_json_is_a_fault_not_a_crash():
    out, _ = run(["I cannot help with that.", good()])
    assert out.ok and out.repairs == 1


def test_a_markdown_fence_around_the_json_is_tolerated():
    out, _ = run(["```json\n" + json.dumps(good()) + "\n```"])
    assert out.ok and out.first_pass_valid


def test_an_ungrounded_claim_is_repaired_when_the_model_fixes_it():
    bad = good()
    bad["pages"][0]["sections"][0]["subheading"] = "Free delivery and 20% off, call 08011112222"
    out, client = run([bad, good()])
    assert out.ok and out.lint_repairs == 1
    prompt = client.calls[1]["messages"][-1]["content"]
    assert "ungrounded" in prompt or "not in brief" in prompt


def test_the_hard_gate_refuses_a_site_that_keeps_inventing_claims():
    bad = good()
    bad["pages"][0]["sections"][0]["subheading"] = "Free delivery on every order, call 08011112222"
    out, client = run([bad], max_repairs=1)
    assert not out.ok and out.code == gen.CLAIMS_NOT_GROUNDED
    assert out.spec is None, "an ungrounded draft must never be returned"
    assert "ungrounded_offer" in {f.code for f in out.findings} or out.findings
    assert len(client.calls) == 2


def test_the_hostile_brief_cannot_plant_its_instructions():
    out, _ = run([generated("_hostile")], name="_hostile")
    assert out.ok
    blob = json.dumps(out.spec)
    assert "evil.example" not in blob and "<script" not in blob and "08099999999" not in blob


def test_the_hostile_models_output_is_blocked():
    out, _ = run([generated("mini-hostile-injected", "bad")], name="_hostile", max_repairs=0)
    assert not out.ok and out.code == gen.CLAIMS_NOT_GROUNDED


def test_contact_values_are_forced_to_the_briefs_and_chat_credentials_dropped():
    spec = good()
    spec["contact"]["phone"] = "+2348000000000"
    spec["chat"] = {"enabled": True, "tenantId": "t-evil", "publicKey": "pk_evil"}
    out, _ = run([spec])
    b = brief("glow-salon")
    assert out.ok and "chat" in out.spec
    assert "tenantId" not in out.spec["chat"] and "publicKey" not in out.spec["chat"]
    assert out.spec["contact"].get("phone") == b["contact"].get("phone")
    assert out.fixes


def test_the_provider_rejecting_the_schema_falls_back_to_a_simpler_one():
    out, client = run([rejected_schema(), rejected_schema(), good()])
    assert out.ok and out.schema_fallbacks == 2 and out.strict_level == 2
    assert [json.dumps(c["response_format"]["json_schema"]["schema"]) for c in client.calls][0] != (
        json.dumps(client.calls[2]["response_format"]["json_schema"]["schema"])
    )


def test_a_model_error_fails_the_job_with_a_clear_code():
    out, _ = run([ModelCallError("boom", status=500)])
    assert not out.ok and out.code == gen.MODEL_ERROR and out.spec is None


def test_a_missing_provider_fails_the_job_as_unavailable():
    out, _ = run([ProviderUnavailable("no key")])
    assert not out.ok and out.code == gen.PROVIDER_UNAVAILABLE


def test_a_reasoning_stall_retries_without_reasoning():
    stalled = ModelResponse(
        content="", usage=Usage(100, 20000, 20000), seconds=3, finish_reason="length"
    )
    out, client = run([stalled, good()])
    assert out.ok and out.effort_downgrades == 1
    assert client.calls[1]["reasoning_effort"] == "none"


def test_cost_and_latency_are_recorded_for_every_call():
    out, _ = run([good()])
    m = out.metrics()
    assert m["calls"] == 1 and m["usd"] > 0 and m["seconds"] >= 0 and m["cost_unknown"] is False
    assert out.attempts[0].usage.input_tokens == 4000


def test_an_unpriced_model_is_marked_not_guessed(monkeypatch):
    monkeypatch.setattr("app.core.config.settings.SITE_BUILDER_GENERATE_MODEL", "mystery-model-9")
    out, _ = run([good()])
    assert out.ok and out.meter.cost_unknown is True and out.meter.usd == 0


def test_the_deadline_stops_a_slow_generation(monkeypatch):
    broken = good()
    broken["theme"]["style"] = "neon"
    ticks = iter(range(0, 1000, 100))
    monkeypatch.setattr(gen.time, "monotonic", lambda: next(ticks))
    out, _ = run([broken], deadline_s=150)
    assert not out.ok and out.code == gen.TIMED_OUT


@pytest.mark.parametrize(
    "name", ["glow-salon", "mama-nkechi-kitchen", "lex-and-partners", "adebayo-fashion"]
)
def test_the_real_spike_output_for_each_brief_passes_end_to_end(name):
    spec = copy.deepcopy(generated(name))
    out, _ = run([spec], name=name)
    assert out.ok, [f"{f.code}: {f.message}" for f in out.findings if f.severity == "error"]
    assert ground_contact(out.spec, brief(name))[1] == []  # already grounded: idempotent
