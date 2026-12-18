"""Brief -> SiteSpec: prompt, strict structured output, validate-and-repair, ground, lint.

The model never has the last word. Every answer is checked against the vendored contract; an
invalid or ungrounded answer gets up to `SITE_BUILDER_MAX_REPAIRS` repair turns that show the exact
faults; two mechanical fixes (palette contrast, contact values) run in code; and the linter's
claim-grounding errors are a HARD GATE: a site that states a phone number, price, offer or statistic
the brief does not contain is never returned, the generation fails (and is free for the tenant).

Pure with respect to the database: callers pass the brief and an `LLMClient` and get a
`GenerationOutcome` with the spec (or the failure) plus tokens, cost and latency.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings
from app.site_builder.blueprints import load_blueprint, pick_blueprint
from app.site_builder.contract import validate_site_spec
from app.site_builder.cost import CostMeter, Usage
from app.site_builder.linter import Finding, fix_contrast, ground_contact, lint_spec
from app.site_builder.llm import (
    TASK_GENERATE,
    TASK_REPAIR,
    LLMClient,
    ModelCallError,
    ProviderUnavailable,
    choose,
)
from app.site_builder.prompt import (
    build_lint_repair_message,
    build_messages,
    build_repair_message,
    new_nonce,
)
from app.site_builder.schema_tools import MAX_STRICT_LEVEL, strict_response_format, strip_nulls

# Failure codes a job can end with (stored on the ledger row, shown to the tenant).
INVALID_OUTPUT = "invalid_output"
CLAIMS_NOT_GROUNDED = "claims_not_grounded"
MODEL_ERROR = "model_error"
PROVIDER_UNAVAILABLE = "provider_unavailable"
TIMED_OUT = "timed_out"

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


@dataclass
class Attempt:
    kind: str  # "first" | "repair<n>" | "lint-repair<n>"
    seconds: float
    usage: Usage
    errors: list[str]
    finish_reason: str | None = None
    model: str = ""


@dataclass
class GenerationOutcome:
    blueprint: str
    provider: str
    model: str
    effort: str
    ok: bool = False
    spec: dict[str, Any] | None = None
    code: str | None = None
    message: str | None = None
    first_pass_valid: bool = False
    lint_repairs: int = 0
    effort_downgrades: int = 0
    strict_level: int = 0
    schema_fallbacks: int = 0
    attempts: list[Attempt] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)
    meter: CostMeter = field(default_factory=CostMeter)
    seconds: float = 0.0

    @property
    def repairs(self) -> int:
        return max(len(self.attempts) - 1, 0)

    def metrics(self) -> dict[str, Any]:
        u = self.meter.usage
        return {
            "blueprint": self.blueprint,
            "provider": self.provider,
            "model": self.model,
            "ok": self.ok,
            "code": self.code,
            "first_pass_valid": self.first_pass_valid,
            "repairs": self.repairs,
            "lint_repairs": self.lint_repairs,
            "effort_downgrades": self.effort_downgrades,
            "strict_level": self.strict_level,
            "schema_fallbacks": self.schema_fallbacks,
            "calls": len(self.attempts),
            "input_tokens": u.input_tokens,
            "output_tokens": u.output_tokens,
            "reasoning_tokens": u.reasoning_tokens,
            "seconds": round(self.seconds, 2),
            "usd": round(self.meter.usd, 6),
            "cost_unknown": self.meter.cost_unknown,
            "warnings": sum(1 for f in self.findings if f.severity == "warn"),
            "errors": sum(1 for f in self.findings if f.severity == "error"),
            "fixes": self.fixes,
        }


def parse_model_json(content: str) -> Any:
    """The model's JSON, tolerating a markdown fence or text around the object."""
    text = _FENCE.sub("", (content or "").strip()).strip()
    if not text:
        raise ValueError("empty response")
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


def _check(content: str) -> tuple[dict[str, Any] | None, list[str]]:
    """Parse and validate one answer against the contract: `(spec or None, error lines)`."""
    try:
        data = parse_model_json(content)
    except ValueError as exc:
        return None, [f"(root): not valid JSON ({exc})"]
    if not isinstance(data, dict):
        return None, ["(root): expected a JSON object"]
    data = strip_nulls(data)
    return data, [str(e) for e in validate_site_spec(data)[:25]]


def _ground_and_fix(
    spec: dict[str, Any], brief: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """Mechanical fixes; kept only if the result is still a valid contract document."""
    fixed, grounded = ground_contact(spec, brief)
    fixed, contrast = fix_contrast(fixed)
    if validate_site_spec(fixed):
        return spec, ["(mechanical fixes discarded: they broke validation)"]
    return fixed, grounded + contrast


def generate_site(
    brief: dict[str, Any],
    *,
    client: LLMClient,
    blueprint_id: str = "auto",
    max_repairs: int | None = None,
    nonce: str | None = None,
    variation_note: str | None = None,
    deadline_s: float | None = None,
    meter: CostMeter | None = None,
) -> GenerationOutcome:
    """Generate one SiteSpec from a (validated, normalised) brief.

    A caller that must account for spend even if this function raises passes its own `meter`: every
    model call is recorded on it the moment it returns.
    """
    first, repair = choose(TASK_GENERATE), choose(TASK_REPAIR)
    bp_id = pick_blueprint(brief) if blueprint_id == "auto" else blueprint_id
    outcome = GenerationOutcome(
        blueprint=bp_id, provider=first.provider, model=first.model, effort=first.effort
    )
    if meter is not None:
        outcome.meter = meter
    budget = settings.SITE_BUILDER_MAX_REPAIRS if max_repairs is None else max_repairs
    messages = build_messages(brief, load_blueprint(bp_id), nonce or new_nonce(), variation_note)
    started = time.monotonic()
    level, attempt_no = 0, 0
    best: tuple[int, dict[str, Any], list[Finding], list[str]] | None = None  # (errors, spec, ...)
    next_kind = "repair"

    def fail(code: str, message: str) -> GenerationOutcome:
        outcome.code, outcome.message = code, message
        outcome.seconds = time.monotonic() - started
        return outcome

    while True:
        if deadline_s is not None and time.monotonic() - started > deadline_s:
            return fail(TIMED_OUT, "Generation took too long and was stopped.")
        choice = first if attempt_no == 0 else repair
        kind = "first" if attempt_no == 0 else f"{next_kind}{attempt_no}"
        try:
            resp = client.complete(
                model=choice.model,
                messages=messages,
                response_format=strict_response_format(level),
                reasoning_effort="none" if outcome.effort_downgrades else choice.effort,
                max_tokens=choice.max_tokens,
            )
        except ProviderUnavailable as exc:
            return fail(PROVIDER_UNAVAILABLE, str(exc))
        except ModelCallError as exc:
            if exc.schema_rejected and level < MAX_STRICT_LEVEL:
                level += 1  # the API refused a keyword: retry with a simpler derived schema
                outcome.schema_fallbacks += 1
                continue
            if exc.timed_out:
                # ~3.5 characters a token is conservative for English; JSON is a little denser.
                prompt_chars = sum(len(m.get("content", "")) for m in messages)
                outcome.meter.record_estimate(choice.model, prompt_chars // 3, choice.max_tokens)
            return fail(MODEL_ERROR, f"The model call failed: {exc}"[:300])
        outcome.meter.record(choice.model, resp.usage)
        spec, errors = _check(resp.content)
        if resp.finish_reason == "length" and errors:
            errors = [
                *errors,
                "(root): the output was cut off by the token limit; write more concisely",
            ]
        outcome.attempts.append(
            Attempt(kind, resp.seconds, resp.usage, errors, resp.finish_reason, choice.model)
        )
        if resp.finish_reason == "length" and not (resp.content or "").strip():
            # Reasoning ate the whole token budget and nothing was written: retry without reasoning
            # instead of repeating the stall (seen live on gpt-6-luna at "low").
            outcome.effort_downgrades += 1
        if attempt_no == 0:
            outcome.first_pass_valid = not errors

        repair_msg: dict[str, str] | None = None
        if not errors and spec is not None:
            grounded, fixes = _ground_and_fix(spec, brief)
            findings = lint_spec(grounded, brief)
            lint_errors = [f for f in findings if f.severity == "error"]
            if best is None or len(lint_errors) < best[0]:
                best = (len(lint_errors), grounded, findings, fixes)
            if not lint_errors:
                break
            if attempt_no < budget:
                repair_msg = build_lint_repair_message(
                    [f"{f.path}: {f.message}" for f in lint_errors[:25]]
                )
                next_kind = "lint-repair"
                outcome.lint_repairs += 1
        elif attempt_no < budget:
            repair_msg = build_repair_message(errors)
            next_kind = "repair"
        if repair_msg is None:
            break
        attempt_no += 1
        messages = [*messages, {"role": "assistant", "content": resp.content}, repair_msg]

    outcome.strict_level = level
    outcome.seconds = time.monotonic() - started
    if best is None:
        last = outcome.attempts[-1].errors[:3] if outcome.attempts else []
        return fail(INVALID_OUTPUT, "The model could not produce a valid site: " + "; ".join(last))
    _, spec, findings, fixes = best
    outcome.spec, outcome.findings, outcome.fixes = spec, findings, fixes
    errors = [f for f in findings if f.severity == "error"]
    if errors:
        outcome.spec = None
        shown = "; ".join(f"{f.path}: {f.message}" for f in errors[:3])
        return fail(
            CLAIMS_NOT_GROUNDED,
            f"The draft stated things your details do not support: {shown}"[:480],
        )
    outcome.ok = True
    return outcome
