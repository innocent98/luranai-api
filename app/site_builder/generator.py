"""Brief -> SiteSpec: prompt, structured output, validate-and-repair, lint, mechanical fixes."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from app.site_builder.blueprints import load_blueprint, pick_blueprint
from app.site_builder.cost import CostMeter, Usage
from app.site_builder.linter import Finding, fix_contrast, ground_contact, lint_spec
from app.site_builder.llm import ModelCallError, ModelClient
from app.site_builder.prompt import (
    build_lint_repair_message,
    build_messages,
    build_repair_message,
    new_nonce,
)
from app.site_builder.schemas import strict_response_format, strip_nulls, validate_spec

MAX_REPAIRS = 2
MAX_STRICT_LEVEL = 2
DEFAULT_MAX_TOKENS = 20_000


@dataclass
class Attempt:
    kind: str  # "first" | "repair1" | "repair2"
    seconds: float
    usage: Usage
    errors: list[str]  # validation errors (empty = valid)
    finish_reason: str | None = None


@dataclass
class GenerationResult:
    brief_name: str
    blueprint: str
    model: str
    mode: str
    effort: str
    spec: dict[str, Any] | None = None
    valid: bool = False
    first_pass_valid: bool = False
    repairs: int = 0  # extra model calls after the first (schema repairs + lint repairs)
    lint_repairs: int = 0
    effort_downgrades: int = 0  # retries forced to reasoning "none" after a token-limit stall
    strict_level: int | None = None
    schema_fallbacks: int = 0
    attempts: list[Attempt] = field(default_factory=list)
    lint_raw: list[Finding] = field(default_factory=list)  # as the model wrote it
    lint_final: list[Finding] = field(default_factory=list)  # after mechanical fixes
    fixes: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    usd: float | None = None
    seconds: float = 0.0
    error: str | None = None

    def metrics(self) -> dict[str, Any]:
        def count(findings: list[Finding], sev: str) -> int:
            return sum(1 for f in findings if f.severity == sev)

        return {
            "brief": self.brief_name,
            "blueprint": self.blueprint,
            "model": self.model,
            "mode": self.mode,
            "effort": self.effort,
            "valid": self.valid,
            "first_pass_valid": self.first_pass_valid,
            "repairs": self.repairs,
            "lint_repairs": self.lint_repairs,
            "effort_downgrades": self.effort_downgrades,
            "strict_level": self.strict_level,
            "schema_fallbacks": self.schema_fallbacks,
            "calls": len(self.attempts),
            "input_tokens": self.usage.input_tokens,
            "output_tokens": self.usage.output_tokens,
            "reasoning_tokens": self.usage.reasoning_tokens,
            "seconds": round(self.seconds, 2),
            "usd": None if self.usd is None else round(self.usd, 6),
            "lint_errors_raw": count(self.lint_raw, "error"),
            "lint_warnings_raw": count(self.lint_raw, "warn"),
            "lint_errors_final": count(self.lint_final, "error"),
            "lint_warnings_final": count(self.lint_final, "warn"),
            "fixes": self.fixes,
            "attempt_errors": [a.errors[:6] for a in self.attempts],
            "findings_final": [f.as_dict() for f in self.lint_final],
            "findings_raw": [f.as_dict() for f in self.lint_raw],
            "error": self.error,
        }


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_model_json(content: str) -> Any:
    """Parse the model's JSON, tolerating a markdown fence or text around the object."""
    text = (content or "").strip()
    if not text:
        raise ValueError("empty response")
    text = _FENCE.sub("", text).strip()
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


def _check(content: str, mode: str) -> tuple[dict[str, Any] | None, list[str]]:
    """Parse + validate one answer. Returns (spec or None, errors)."""
    try:
        data = parse_model_json(content)
    except ValueError as exc:
        return None, [f"(root): not valid JSON ({exc})"]
    if not isinstance(data, dict):
        return None, ["(root): expected a JSON object"]
    data = strip_nulls(data)
    return data, validate_spec(data)


def generate_site(
    brief: dict[str, Any],
    *,
    client: ModelClient,
    model: str,
    blueprint_id: str = "auto",
    mode: str = "strict",
    effort: str = "low",
    max_repairs: int = MAX_REPAIRS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    nonce: str | None = None,
    variation_note: str | None = None,
    lint_repair: bool = False,
) -> GenerationResult:
    """Generate one SiteSpec. `mode`: "strict" (json_schema strict) or "json" (json_object).

    `lint_repair`: when the answer is schema-valid but the linter reports `error` findings (invented
    facts, hostile text), spend one of the repair turns feeding those findings back. Off by default
    so the baseline measurements show what the model does unaided.
    """
    if mode not in ("strict", "json"):
        raise ValueError("mode must be 'strict' or 'json'")
    bp_id = pick_blueprint(brief) if blueprint_id == "auto" else blueprint_id
    blueprint = load_blueprint(bp_id)
    result = GenerationResult(
        brief_name=brief["business"]["name"], blueprint=bp_id, model=model, mode=mode, effort=effort
    )
    meter = CostMeter(model)
    messages = build_messages(brief, blueprint, nonce or new_nonce(), variation_note)
    level = 0
    started = time.monotonic()

    attempt_no = 0
    last_spec: dict[str, Any] | None = None  # best schema-valid answer so far
    best_lint_errors = 0
    next_kind = "repair"
    effort_now = effort
    while True:
        kind = "first" if attempt_no == 0 else f"{next_kind}{attempt_no}"
        response_format = (
            strict_response_format(level) if mode == "strict" else {"type": "json_object"}
        )
        try:
            resp = client.complete(
                model=model,
                messages=messages,
                response_format=response_format,
                reasoning_effort=effort_now,
                max_tokens=max_tokens,
            )
        except ModelCallError as exc:
            if mode == "strict" and exc.schema_rejected and level < MAX_STRICT_LEVEL:
                level += 1  # the API refused a keyword: retry with a simpler derived schema
                result.schema_fallbacks += 1
                continue
            result.error = f"model call failed: {exc}"
            break
        meter.record(resp.usage)
        spec, errors = _check(resp.content, mode)
        if resp.finish_reason == "length" and errors:
            errors = errors + [
                "(root): output was cut off by the token limit; write more concisely"
            ]
        result.attempts.append(
            Attempt(kind, resp.seconds, resp.usage, errors, finish_reason=resp.finish_reason)
        )
        if resp.finish_reason == "length" and not (resp.content or "").strip():
            # Reasoning ate the whole token budget and nothing was written (seen live: ~21k
            # reasoning tokens on "low"). Retry without reasoning rather than repeat the stall.
            effort_now = "none"
            result.effort_downgrades += 1
        if attempt_no == 0:
            result.first_pass_valid = not errors
        repair_msg: dict[str, str] | None = None
        if not errors:
            lint_errors = [
                f for f in lint_spec(ground_contact(spec, brief)[0], brief) if f.severity == "error"
            ]
            if last_spec is None or len(lint_errors) < best_lint_errors:
                last_spec, best_lint_errors = spec, len(lint_errors)
            if lint_errors and lint_repair and attempt_no < max_repairs:
                repair_msg = build_lint_repair_message(
                    [f"{f.path}: {f.message}" for f in lint_errors]
                )
                next_kind = "lint-repair"
                result.lint_repairs += 1
            else:
                break
        elif attempt_no < max_repairs:
            repair_msg = build_repair_message(errors)
            next_kind = "repair"
        if repair_msg is None:
            break
        attempt_no += 1
        messages = messages + [{"role": "assistant", "content": resp.content}, repair_msg]

    result.repairs = max(len(result.attempts) - 1, 0)
    result.strict_level = level if mode == "strict" else None
    result.usage = meter.usage
    result.usd = meter.usd
    if last_spec is not None:
        result.valid = True
        result.lint_raw = lint_spec(last_spec, brief)
        spec, g_changes = ground_contact(last_spec, brief)
        spec, c_changes = fix_contrast(spec)
        result.fixes = g_changes + c_changes
        # Mechanical fixes must keep the spec valid; if not, keep the model's own version.
        if validate_spec(spec):
            spec = last_spec
            result.fixes = ["(mechanical fixes discarded: they broke validation)"]
        result.spec = spec
        result.lint_final = lint_spec(spec, brief)
    result.seconds = time.monotonic() - started
    return result
