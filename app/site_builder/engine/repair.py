"""T4: output failures and the one repair turn.

Everything the model can get wrong is found by one of four checks, in this order: the answer is
complete (it reached `@@end`, did not stop at the token limit, is not empty), it parses into the
contract (`Bundle` or `Patch`), the safety scan finds nothing, and the grounding gate finds no invented
fact. A failed answer goes back to the model ONCE with the problems listed; a second failure raises
`GenerationFailed(code, customer_message)` and the job ends failed and free for the customer, with the
provider cost of both calls recorded.

Two repair shapes: **ops** (the bundle was valid but the scan or the grounding gate objected to some
sections: the model answers with a few `@@replace` blocks that are applied as a patch, cheap), and
**whole** (the answer was cut off, empty or broken: the model writes it again).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.site_builder.bundle.model import Bundle, Patch, SlotNone
from app.site_builder.bundle.patch import PatchError, apply_patch
from app.site_builder.bundle.scan import Finding, scan_bundle
from app.site_builder.engine.directives import (
    Block,
    Problem,
    build_patch,
    drop_known_slots,
    keep_filled_slots,
    ops_from_blocks,
    parse_directives,
    reply_text,
    owner_image_requests,
    stock_requests,
)
from app.site_builder.engine.grounding import find_ungrounded_claims
from app.site_builder.engine.types import (
    CLAIMS_NOT_GROUNDED,
    EMPTY_OUTPUT,
    INVALID_OUTPUT,
    OUTPUT_TRUNCATED,
    REQUEST_DECLINED,
    UNSAFE_OUTPUT,
    Brief,
    Claim,
    GenerationFailed,
)
from app.site_builder.llm import ModelResponse

__all__ = [
    "Applied",
    "Checked",
    "GenerationFailed",
    "apply_answer_ops",
    "check_bundle",
    "failure_for",
    "issue_lines",
    "looks_cut_off",
]

# What a customer is told. No rule ids, no model names, nothing they cannot act on.
MESSAGES = {
    INVALID_OUTPUT: "We could not turn your request into a valid website. Please try again.",
    EMPTY_OUTPUT: "We could not turn your request into a valid website. Please try again.",
    OUTPUT_TRUNCATED: (
        "That site was bigger than we can build in one go. Ask for a smaller site first (fewer "
        "pages or sections), then add to it."
    ),
    UNSAFE_OUTPUT: (
        "We could not make that safe to publish, so we did not keep it. Describe the page "
        "differently and try again."
    ),
    CLAIMS_NOT_GROUNDED: (
        "The draft included details your business information does not support, so we did not "
        "keep it. Add the missing details (prices, offers, contact) or remove them from your "
        "request, then try again."
    ),
}
REFUSED_MESSAGE = (
    "I cannot build that. Sites made here cannot ask visitors for passwords, PINs or card details, "
    "or pretend to be another business or bank. Tell me what the page should do instead and I "
    "will build that."
)
CREDENTIAL_MESSAGE = (
    "Sites built here cannot ask visitors for passwords, PINs or card details. Describe what the "
    "page should do instead (an enquiry form, ordering on WhatsApp, or payment through Luran "
    "checkout) and try again."
)
# Findings that mean the request itself asked for credential or card capture.
CREDENTIAL_RULES = frozenset({"password-input", "card-input", "secret-field-name"})
MAX_LISTED = 20


@dataclass
class Checked:
    findings: list[Finding] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.findings and not self.claims


def check_bundle(bundle: Bundle, brief: Brief) -> Checked:
    """The scan and the grounding gate on a valid bundle (the scan first: it is the safety check)."""
    return Checked(findings=scan_bundle(bundle), claims=find_ungrounded_claims(bundle, brief))


def looks_cut_off(response: ModelResponse, ended: bool) -> str | None:
    """`request_declined` when the provider refused, `output_truncated` / `empty_output` when the answer
    cannot be trusted to be whole, else None."""
    if response.finish_reason == "refusal":
        return REQUEST_DECLINED  # the provider's safety stop: asking again would be refused again
    if not (response.content or "").strip():
        return EMPTY_OUTPUT
    if response.finish_reason == "length" or not ended:
        return OUTPUT_TRUNCATED
    return None


def issue_lines(problems: list[Problem], checked: Checked | None = None) -> list[str]:
    """The problems in words the model can act on, most important first."""
    lines = [p.message for p in problems]
    if checked is not None:
        for f in checked.findings[:MAX_LISTED]:
            where = f"{f.page}#{f.section_id}" if f.section_id else f.page
            lines.append(f"safety check '{f.rule}' at {where}: {f.message}")
        for c in checked.claims[:MAX_LISTED]:
            lines.append(
                f"{c.describe()} is not in the business facts or the owner's words: remove it "
                "(do not replace it with another invented fact)"
            )
    return lines[: 2 * MAX_LISTED]


def failure_for(
    problems: list[Problem], checked: Checked | None, cut_off: str | None = None
) -> GenerationFailed:
    """The customer-facing failure for whatever is still wrong after the repair."""
    detail = "; ".join(issue_lines(problems, checked))[:600]
    if cut_off is not None:
        return GenerationFailed(cut_off, MESSAGES.get(cut_off, REFUSED_MESSAGE), detail=detail)
    if checked is not None and checked.findings:
        if any(f.rule in CREDENTIAL_RULES for f in checked.findings):
            return GenerationFailed(UNSAFE_OUTPUT, CREDENTIAL_MESSAGE, detail=detail)
        return GenerationFailed(UNSAFE_OUTPUT, MESSAGES[UNSAFE_OUTPUT], detail=detail)
    if checked is not None and checked.claims:
        return GenerationFailed(CLAIMS_NOT_GROUNDED, MESSAGES[CLAIMS_NOT_GROUNDED], detail=detail)
    return GenerationFailed(INVALID_OUTPUT, MESSAGES[INVALID_OUTPUT], detail=detail)


@dataclass
class Applied:
    """An edit answer applied to a bundle."""

    bundle: Bundle | None
    patch: Patch | None
    reply: str
    problems: list[Problem]
    findings: list[Finding] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    stock: dict[str, str] = field(default_factory=dict)  # slot id -> stock photo search words
    use: dict[str, int] = field(default_factory=dict)  # slot id -> number of an attached picture

    @property
    def changed(self) -> bool:
        return self.bundle is not None and self.patch is not None


def _patch_problems(exc: PatchError) -> list[Problem]:
    where = f"op {exc.op_index + 1}: " if exc.op_index is not None else ""
    return [Problem("patch_" + exc.code, f"{where}{exc.message}")]


def apply_answer_ops(
    bundle: Bundle, text: str, *, base_version: UUID | None, ended_required: bool = True
) -> Applied:
    """Parse an edit answer (`@@replace`...) and apply it to `bundle`.

    `problems` explains anything that stopped it; `findings` carries the scan's objections when the
    patched bundle is unsafe. A reply with no ops is a valid answer (the model declined or asked a
    question): `bundle` is None and `problems` empty."""
    parser = parse_directives(text)
    reply = reply_text(parser.blocks)
    if ended_required and not parser.ended:
        return Applied(None, None, reply, [Problem("cut_off", "the answer has no @@end line")])
    known = {slot.slot for slot in bundle.assets}
    filled = {
        s.slot: s.source.model_dump(mode="json")
        for s in bundle.assets
        if not isinstance(s.source, SlotNone)
    }
    ops, problems = ops_from_blocks(parser.blocks)
    ops = keep_filled_slots(ops, filled)
    stock = stock_requests(parser.blocks)
    use = owner_image_requests(parser.blocks)
    if problems:
        return Applied(None, None, reply, problems, blocks=parser.blocks)
    if not ops:
        return Applied(None, None, reply, [], blocks=parser.blocks)
    patch, problems = build_patch(drop_known_slots(ops, known), base_version)
    if patch is None:
        return Applied(None, None, reply, problems, blocks=parser.blocks)
    try:
        patched = apply_patch(bundle, patch)
    except PatchError as exc:
        return Applied(
            None,
            patch,
            reply,
            _patch_problems(exc),
            findings=list(exc.findings),
            blocks=parser.blocks,
        )
    return Applied(patched, patch, reply, [], blocks=parser.blocks, stock=stock, use=use)


def conversation_for_repair(
    messages: list[dict[str, Any]], failed_answer: str, note: str, *, replay_answer: bool
) -> list[dict[str, Any]]:
    """The failed attempt's messages plus the repair request. A cut-off or empty answer is not replayed
    (it would only cost input tokens): the note is appended to the last user message instead."""
    if replay_answer and failed_answer.strip():
        return [
            *messages,
            {"role": "assistant", "content": failed_answer},
            {"role": "user", "content": note},
        ]
    head, last = messages[:-1], messages[-1]
    content = last["content"]
    if isinstance(content, list):  # a request with pictures: the note is one more block
        joined: Any = [*content, {"type": "text", "text": note}]
    else:
        joined = f"{content}\n\n{note}"
    return [*head, {**last, "content": joined, "cache": False}]
