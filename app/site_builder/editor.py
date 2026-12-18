"""The AI chat editor: an instruction plus the draft spec in, a validated, already-applied result out.

Flow (the renderer repo's `proposeEdit`, hardened): compact context -> model (JSON mode) -> classify
the reply (edit | unsupported | clarify) -> apply the ops with the same engine the direct editor
uses -> platform-field, safety and claim-grounding gates -> on a fixable fault, feed it back ONCE
(with the full sections involved) -> otherwise reject. Nothing unvalidated ever leaves as an edit.

Outcomes (`EditOutcome.kind`):
* `edit`         the new spec is ready to be stored as a version (this one is charged);
* `unsupported`  the editor cannot do that (also the answer to rule overrides and bulk link rewrites);
* `clarify`      the editor needs one answer (also a mass delete, and "already looks like that");
* `noop`         the change would not alter the site;
* `rejected`     the model's ops could not be made safe after one repair; nothing changed;
* `error`        the model call failed (`code` is `model_error`, `provider_unavailable` or `timed_out`).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings
from app.site_builder import edit_prompt
from app.site_builder.cost import CostMeter
from app.site_builder.edit_engine import (
    ApplyError,
    apply_edit_ops,
    evaluate_edit_safety,
)
from app.site_builder.edit_guard import platform_field_errors, ungrounded_additions
from app.site_builder.llm import (
    TASK_EDIT,
    ModelCallError,
    ProviderUnavailable,
    choose,
    get_client,
)

EDIT, UNSUPPORTED, CLARIFY, NOOP, REJECTED, ERROR = (
    "edit",
    "unsupported",
    "clarify",
    "noop",
    "rejected",
    "error",
)
MODEL_ERROR, PROVIDER_UNAVAILABLE, TIMED_OUT = "model_error", "provider_unavailable", "timed_out"
MAX_INSTRUCTION_CHARS = 1000
MAX_SUMMARY_CHARS = 200
_REPAIR_BUDGET_S = 60.0  # no second call once the first took this long


@dataclass
class EditOutcome:
    kind: str
    meter: CostMeter
    provider: str
    model: str
    seconds: float = 0.0
    summary: str | None = None
    ops: list[dict[str, Any]] = field(default_factory=list)
    spec: dict[str, Any] | None = None
    reason: str | None = None
    suggestion: str | None = None
    question: str | None = None
    message: str | None = None
    problems: list[str] = field(default_factory=list)
    code: str | None = None
    repaired: bool = False


def _extract_json(text: str) -> Any:
    cleaned = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


MAX_REPLY_TEXT_CHARS = 200
_DECLINED_FALLBACK = "This request is not supported."
_QUESTION_FALLBACK = "Could you say a little more about the change you want?"


def owner_text(value: Any, fallback: str | None) -> str | None:
    """Model-written text that is shown to the owner (and stored on the job): plain, short and free of
    anything that reaches outside the site. A URL, markup, script, e-mail or phone number (the model
    can be steered into writing one) replaces the whole text with `fallback`; otherwise it is cut to
    `MAX_REPLY_TEXT_CHARS`. The frontend must still render it as plain text."""
    if not isinstance(value, str):
        return fallback
    text = " ".join(value.split())
    if not text:
        return fallback
    from app.site_builder import grounding as g
    from app.site_builder.linter import _HOSTILE_RE

    if "<" in text or ">" in text or _HOSTILE_RE.search(g.fold(text)) or g.has_contact_detail(text):
        return fallback
    if len(text) > MAX_REPLY_TEXT_CHARS:
        text = text[: MAX_REPLY_TEXT_CHARS - 1].rstrip() + "…"
    return text


def blind_array_replacements(
    spec: dict[str, Any], ops: list[Any], seen_in_full: set[str]
) -> list[str]:
    """`update_section` replaces an array wholesale, so it is only safe for a section the model was
    shown IN FULL. For a section it only saw as a digest it would be rewriting items it never saw
    (silently dropping them). Returned as problems, which the repair turn answers with the full
    section."""
    sections = {s["id"]: s for p in spec["pages"] for s in p["sections"]}
    problems = []
    for op in ops:
        if not (isinstance(op, dict) and op.get("op") == "update_section"):
            continue
        sid, props = op.get("sectionId"), op.get("props")
        if sid in seen_in_full or sid not in sections or not isinstance(props, dict):
            continue
        for key, value in props.items():
            if isinstance(value, list) and isinstance(sections[sid].get(key), list):
                problems.append(
                    f"section '{sid}' was only summarised to you: you cannot replace its '{key}' "
                    "array without seeing it. It is shown in full below; repeat the items you keep."
                )
    return problems


def large_item_drop(
    before: dict[str, Any], after: dict[str, Any]
) -> tuple[str, str, int, int] | None:
    """`(section_id, key, old_count, new_count)` when an edit removes at least 3 items AND at least
    half of a list of 4 or more (a replaced `items`/`images`/`groups` array that quietly lost most of
    its content); otherwise None."""
    kept = {s["id"]: s for p in after["pages"] for s in p["sections"]}
    for page in before["pages"]:
        for section in page["sections"]:
            now = kept.get(section["id"])
            if now is None:
                continue
            for key, old in section.items():
                new = now.get(key)
                if isinstance(old, list) and isinstance(new, list):
                    if len(old) >= 4 and len(old) - len(new) >= 3 and len(new) * 2 <= len(old):
                        return section["id"], key, len(old), len(new)
    return None


def _classify(raw: Any) -> tuple[str, dict[str, Any]]:
    """`(shape, fields)`; shape is edit | unsupported | clarify | invalid."""
    if not isinstance(raw, dict):
        return "invalid", {"message": "the reply was not a JSON object"}
    if raw.get("unsupported") is True:
        return "unsupported", {
            "reason": owner_text(raw.get("reason"), _DECLINED_FALLBACK),
            "suggestion": owner_text(raw.get("suggestion"), None),
        }
    if raw.get("clarify") is True and isinstance(raw.get("question"), str):
        return "clarify", {"question": owner_text(raw["question"], _QUESTION_FALLBACK)}
    if isinstance(raw.get("ops"), list) and isinstance(raw.get("summary"), str):
        return "edit", {"summary": raw["summary"], "ops": raw["ops"]}
    return "invalid", {
        "message": 'the reply had none of the three shapes: {"summary","ops"} | '
        '{"unsupported":true,...} | {"clarify":true,...}'
    }


def _section_ids_in(ops: list[Any]) -> set[str]:
    ids: set[str] = set()
    for op in ops:
        if isinstance(op, dict):
            for key in ("sectionId", "afterSectionId"):
                if isinstance(op.get(key), str):
                    ids.add(op[key])
    return ids


def format_apply_errors(errors: list[ApplyError]) -> str:
    return "\n".join(
        (
            f"spec{' ' + e.path if e.path else ''}: {e.message}"
            if e.op_index is None
            else f"op {e.op_index}: {e.message}"
        )
        for e in errors
    )


def propose_edit(
    spec: dict[str, Any],
    instruction: str,
    *,
    selected_section_id: str | None = None,
    viewing_page_slug: str | None = None,
    recent: list[dict[str, str]] | None = None,
    meter: CostMeter | None = None,
) -> EditOutcome:
    """Turn `instruction` into a validated edit of `spec` (a parsed, valid spec; never mutated)."""
    started = time.monotonic()
    choice = choose(TASK_EDIT)
    meter = meter if meter is not None else CostMeter()

    def done(kind: str, **fields: Any) -> EditOutcome:
        return EditOutcome(
            kind=kind,
            meter=meter,
            provider=choice.provider,
            model=choice.model,
            seconds=time.monotonic() - started,
            **fields,
        )

    try:
        client = get_client(
            choice.provider, timeout=float(settings.SITE_BUILDER_EDIT_CALL_TIMEOUT_S)
        )
    except ProviderUnavailable:
        return done(ERROR, code=PROVIDER_UNAVAILABLE)

    site_json, full_ids, compact = edit_prompt.build_context(spec, instruction, selected_section_id)
    messages = [
        {"role": "system", "content": edit_prompt.system_prompt()},
        {
            "role": "user",
            "content": edit_prompt.build_user_message(
                site_json,
                full_ids,
                compact,
                instruction,
                selected_section_id,
                viewing_page_slug,
                recent,
            ),
        },
    ]
    max_attempts = 1 + max(0, settings.SITE_BUILDER_EDIT_MAX_REPAIRS)
    last_problems: list[str] = []
    repaired = False
    seen_in_full: set[str] = set(full_ids)

    for attempt in range(max_attempts):
        try:
            response = client.complete(
                model=choice.model,
                messages=messages,
                response_format={"type": "json_object"},
                reasoning_effort=choice.effort,
                max_tokens=choice.max_tokens,
            )
        except ProviderUnavailable:
            return done(ERROR, code=PROVIDER_UNAVAILABLE, repaired=repaired)
        except ModelCallError as exc:
            timed_out = "timed out" in str(exc).lower() or "timeout" in str(exc).lower()
            return done(ERROR, code=TIMED_OUT if timed_out else MODEL_ERROR, repaired=repaired)
        meter.record(choice.model, response.usage)

        problems: list[str]
        involved: set[str] = set()
        try:
            shape, fields = _classify(_extract_json(response.content))
        except ValueError:
            shape, fields = "invalid", {"message": "the reply was not valid JSON"}

        if shape == "unsupported":
            return done(
                UNSUPPORTED,
                reason=fields["reason"],
                suggestion=fields["suggestion"],
                repaired=repaired,
            )
        if shape == "clarify":
            return done(CLARIFY, question=fields["question"], repaired=repaired)
        if shape == "invalid":
            problems = [fields["message"]]
        else:
            ops = fields["ops"]
            involved = _section_ids_in(ops)
            summary = fields["summary"].strip()
            if not summary or len(summary) > MAX_SUMMARY_CHARS:
                problems = [f"summary must be 1 to {MAX_SUMMARY_CHARS} characters"]
            elif len(ops) > 12:
                problems = ["at most 12 ops per reply"]
            elif blind := blind_array_replacements(spec, ops, seen_in_full):
                problems = blind
            else:
                applied = apply_edit_ops(spec, ops)
                if not applied.ok:
                    problems = format_apply_errors(applied.errors).split("\n")
                else:
                    after = applied.spec
                    assert after is not None
                    if after == spec:
                        return done(
                            NOOP,
                            message="That change would not alter the site (it already looks that way).",
                            repaired=repaired,
                        )
                    problems = platform_field_errors(spec, after)
                    drop = None if problems else large_item_drop(spec, after)
                    if drop:
                        sid, key, old_n, new_n = drop
                        return done(
                            CLARIFY,
                            question=(
                                f"That would remove {old_n - new_n} of {old_n} items from "
                                f"'{sid}' ({key}). Which items should I remove?"
                            ),
                            repaired=repaired,
                        )
                    if not problems:
                        verdict = evaluate_edit_safety(spec, after)
                        if verdict["verdict"] == "needs_confirmation":
                            return done(
                                CLARIFY,
                                question=(
                                    f"That would remove {verdict['removed']} of {verdict['total']} "
                                    "sections. Which sections should I remove?"
                                ),
                                repaired=repaired,
                            )
                        if verdict.get("code") == "bulk_link_rewrite":
                            return done(
                                UNSUPPORTED,
                                reason=(
                                    "The edit would point several links at one new address "
                                    f"({verdict['host']}). Luran Sites does not rewrite links in bulk."
                                ),
                                suggestion=(
                                    "Change one link at a time, for example: set the booking "
                                    "button to a specific URL."
                                ),
                                repaired=repaired,
                            )
                        if verdict.get("code") == "unsafe_text":
                            # Never repair-and-retry around markup or script text: refuse.
                            return done(
                                UNSUPPORTED,
                                reason=(
                                    "The edit would put HTML, script or a script URL into the "
                                    "site. Luran Sites only allows plain text."
                                ),
                                suggestion=(
                                    "Describe the content you want as plain text and I will add it."
                                ),
                                repaired=repaired,
                            )
                        findings = ungrounded_additions(spec, after, instruction)
                        problems = [f"{f.path}: {f.message}" for f in findings[:8]]
                        if findings:
                            problems.insert(
                                0,
                                "these statements are not supported by the site or the request "
                                "(never invent facts; leave details for the owner to fill in):",
                            )
                    if not problems:
                        return done(
                            EDIT,
                            summary=owner_text(summary, "Made the requested change.") or "",
                            ops=ops,
                            spec=after,
                            repaired=repaired,
                        )

        last_problems = problems[:8]
        if attempt + 1 >= max_attempts or time.monotonic() - started > _REPAIR_BUDGET_S:
            break
        repaired = True
        seen_in_full |= involved  # the repair turn shows these in full
        _, repair_ids, _ = edit_prompt.build_context(
            spec, instruction, selected_section_id, extra_full_ids=involved
        )
        involved_sections = [
            s
            for p in spec["pages"]
            for s in p["sections"]
            if s["id"] in involved and s["id"] in repair_ids
        ]
        messages.append({"role": "assistant", "content": response.content[:6000]})
        messages.append(
            {
                "role": "user",
                "content": (
                    "Your reply was rejected and NOTHING was applied. Problems:\n"
                    + "\n".join(problems)
                    + "\n\nFull current JSON of the sections involved:\n"
                    + json.dumps(involved_sections, ensure_ascii=False)
                    + "\n\nReturn a corrected single JSON object (same three possible shapes). If "
                    "it truly cannot be done with the contract, return the unsupported shape."
                ),
            }
        )

    return done(
        REJECTED,
        message="The editor's change could not be applied safely, so nothing was changed.",
        problems=last_problems,
        repaired=repaired,
    )
