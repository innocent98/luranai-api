"""T3: build the whole bundle.

**Strategy: one streamed call, not parallel sections.** The model comparison measured Sonnet 5.5 at 52 s
(41 to 76 s) and about USD 0.09 for a complete site, inside the 90 s target, with no repairs in 4 of 4
runs. Fanning the sections out in parallel from the design direction would cost more (every call re-reads
the guide, the brief and the direction), need an assembly pass to make the pieces agree (one stylesheet,
unique ids, matching class names) and invite exactly the inconsistencies a single author avoids, to save
tens of seconds that the streamed `section_ready` events already hide. The direction step (a small model,
a few seconds) is what makes the first content appear early. Reconsider only if a site routinely takes
over 90 s: the block format (one block per section) already allows a split.

The model writes the block format of `directives.py`; each section is checked and announced
(`section_ready`) the moment its block closes, while the rest is still being written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from app.core.config import settings
from app.site_builder.bundle.html_rules import scan_html
from app.site_builder.bundle.model import MAX_SECTION_HTML_BYTES, Bundle
from app.site_builder.engine.calls import Run
from app.site_builder.engine.directives import (
    Block,
    owner_image_requests,
    DirectiveParser,
    Problem,
    assemble_bundle,
    contract_problems,
    reply_text,
)
from app.site_builder.engine.credits import RunawayJob
from app.site_builder.engine.design_checks import design_shortfalls
from app.site_builder.engine.events import emit_reply, section_ready
from app.site_builder.engine.prompts.images import guide_for, with_images
from app.site_builder.engine.prompts import (
    build_system_prompt,
    build_user_message,
    improve_message,
    new_nonce,
    repair_message,
)
from app.site_builder.engine.repair import (
    REFUSED_MESSAGE,
    Checked,
    apply_answer_ops,
    check_bundle,
    conversation_for_repair,
    failure_for,
    issue_lines,
    looks_cut_off,
)
from app.site_builder.engine.types import (
    REQUEST_DECLINED,
    Brief,
    Direction,
    Emit,
    GenerationFailed,
)
from app.site_builder.grounding import fold
from app.site_builder.llm import (
    TASK_BUILD,
    TASK_BUNDLE_REPAIR,
    ModelChoice,
    ModelResponse,
    choose,
)

_ID = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
MAX_DECLINE_REPLY = 400


class SectionTracker:
    """Announces each section once its block has closed and it passes the per-section checks (id shape,
    size, safe markup). A section that fails is not announced; the whole-bundle checks find it again.
    """

    def __init__(self, emit: Emit) -> None:
        self._emit = emit
        self._page = "/"
        self._seen: set[str] = set()

    def on_block(self, block: Block) -> None:
        try:
            if block.kind == "page":
                self._page = block.attrs.get("path") or "/"
            elif block.kind in ("section", "header", "footer"):
                section_id = block.attrs.get("id") or f"site-{block.kind}"
                if self._usable(section_id, block.body):
                    self._seen.add(section_id)
                    where = self._page if block.kind == "section" else "/"  # S4: a page path
                    self._emit(section_ready(where, section_id))
        except Exception:  # noqa: BLE001 - a progress hint must never break the build
            logger.exception("site engine: could not announce a section")

    def _usable(self, section_id: str, html: str) -> bool:
        if not _ID.match(section_id) or section_id in self._seen or not html.strip():
            return False
        if len(html.encode("utf-8")) > MAX_SECTION_HTML_BYTES:
            return False
        return not scan_html(html)


@dataclass
class Attempt:
    """One model answer and what the checks made of it."""

    text: str
    reply: str = ""
    bundle: Bundle | None = None
    problems: list[Problem] = field(default_factory=list)
    checked: Checked | None = None
    cut_off: str | None = None  # output_truncated / empty_output
    declined: bool = False  # the model wrote only a reply
    use: dict[str, int] = field(default_factory=dict)  # slot id -> attached picture number

    @property
    def ok(self) -> bool:
        return (
            self.bundle is not None
            and not self.problems
            and self.cut_off is None
            and self.checked is not None
            and self.checked.ok
        )


@dataclass
class BuildOutput:
    bundle: Bundle
    reply: str
    repaired: bool = False
    use: dict[str, int] = field(default_factory=dict)  # slot id -> attached picture number


def _judge(response: ModelResponse, parser: DirectiveParser, brief: Brief) -> Attempt:
    """What a finished answer is worth: complete, a readable bundle, safe, grounded."""
    reply = reply_text(parser.blocks)
    cut = looks_cut_off(response, parser.ended)
    if cut == REQUEST_DECLINED:
        return Attempt(text=response.content, reply=REFUSED_MESSAGE, declined=True)
    if cut is not None:
        return Attempt(text=response.content, reply=reply, cut_off=cut)
    kinds = {b.kind for b in parser.blocks}
    if not kinds & {"page", "section", "meta"}:
        return Attempt(text=response.content, reply=reply, declined=True)
    doc, problems = assemble_bundle(parser.blocks)
    bundle: Bundle | None = None
    if not problems:
        bundle, contract = contract_problems(doc)
        problems = contract
    checked = check_bundle(bundle, brief) if bundle is not None else None
    return Attempt(
        text=response.content,
        reply=reply,
        bundle=bundle,
        problems=problems,
        checked=checked,
        use=owner_image_requests(parser.blocks),
    )


def _stream_attempt(
    run: Run, choice: ModelChoice, messages: list[dict[str, Any]], brief: Brief
) -> Attempt:
    tracker = SectionTracker(run.emit)
    parser = DirectiveParser(on_block=tracker.on_block)
    response = run.stream(choice, messages, parser.feed)
    parser.finish()
    return _judge(response, parser, brief)


def _declined(attempt: Attempt) -> GenerationFailed:
    """The model chose to build nothing (a request it must not carry out): its own plain words, if
    it wrote some, are the customer's explanation."""
    said = " ".join(fold(attempt.reply).split())[:MAX_DECLINE_REPLY]
    message = said or "We could not build that. Describe the website you want and try again."
    return GenerationFailed(REQUEST_DECLINED, message, detail="the model declined to build")


def _repair_ops(
    run: Run, brief: Brief, messages: list[dict[str, Any]], first: Attempt
) -> BuildOutput:
    """The bundle is valid but the scan or the grounding gate objected: the model fixes those sections."""
    assert first.bundle is not None and first.checked is not None
    choice = choose(TASK_BUNDLE_REPAIR)
    note = repair_message(issue_lines(first.problems, first.checked), whole=False)
    conversation = conversation_for_repair(messages, first.text, note, replay_answer=True)
    parser = DirectiveParser()
    response = run.stream(choice, conversation, parser.feed)
    parser.finish()
    if response.finish_reason == "refusal":
        raise GenerationFailed(
            REQUEST_DECLINED, REFUSED_MESSAGE, detail="refused in the repair turn"
        )
    if any(block.kind == "page" for block in parser.blocks):
        # The model wrote the whole site again instead of replacing sections: judge it as a site.
        second = _judge(response, parser, brief)
        if second.declined:
            raise _declined(second)
        if not second.ok or second.bundle is None:
            raise failure_for(second.problems, second.checked, second.cut_off)
        return BuildOutput(
            second.bundle, second.reply or first.reply, repaired=True, use=second.use or first.use
        )
    applied = apply_answer_ops(first.bundle, response.content, base_version=None)
    if applied.bundle is None:
        checked = Checked(findings=applied.findings, claims=[])
        if not applied.findings and not applied.problems:
            checked = first.checked  # the model changed nothing: the original objections stand
        raise failure_for(applied.problems, checked)
    checked = check_bundle(applied.bundle, brief)
    if not checked.ok:
        raise failure_for([], checked)
    return BuildOutput(applied.bundle, applied.reply or first.reply, repaired=True, use=first.use)


def _repair_whole(
    run: Run, brief: Brief, messages: list[dict[str, Any]], first: Attempt
) -> BuildOutput:
    """The answer was cut off, empty or did not fit the contract: the model writes it again."""
    choice = choose(TASK_BUNDLE_REPAIR)
    note = repair_message(issue_lines(first.problems, first.checked), whole=True)
    conversation = conversation_for_repair(
        messages, first.text, note, replay_answer=first.cut_off is None
    )
    second = _stream_attempt(run, choice, conversation, brief)
    if second.declined:
        raise _declined(second)
    if not second.ok:
        raise failure_for(second.problems, second.checked, second.cut_off)
    assert second.bundle is not None
    return BuildOutput(second.bundle, second.reply, repaired=True, use=second.use)


def repair_once(
    run: Run, brief: Brief, messages: list[dict[str, Any]], first: Attempt
) -> BuildOutput:
    """The one repair a failed first answer gets (plan T4). A valid bundle that the scan or the grounding
    gate objected to is fixed by a few replaced sections; an answer that was cut off, empty or invalid is
    written again. Whatever is still wrong afterwards raises `GenerationFailed`; there is no third call.
    """
    logger.info(
        "site engine: repairing the first answer: cut_off={} problems={}",
        first.cut_off,
        issue_lines(first.problems, first.checked)[:8],
    )
    if first.bundle is not None and not first.problems and first.cut_off is None:
        return _repair_ops(run, brief, messages, first)
    return _repair_whole(run, brief, messages, first)


def improve_once(
    run: Run, brief: Brief, messages: list[dict[str, Any]], first: Attempt, out: BuildOutput
) -> BuildOutput:
    """One soft improvement pass for a valid but thin or unpolished site (too few home sections, no
    `<luran-nav>`). It is best effort: the site is already good enough to keep, so a refused, cut-off or
    unsafe improvement, or one that does not help, leaves the first bundle as it was and never fails the
    job (what the call cost is still recorded)."""
    if not settings.SITE_ENGINE_IMPROVE_PASS:
        return out
    shortfalls = design_shortfalls(out.bundle)
    if not shortfalls:
        return out
    logger.info("site engine: improving a thin first answer: {}", shortfalls)
    try:
        conversation = conversation_for_repair(
            messages, first.text, improve_message(shortfalls), replay_answer=True
        )
        parser = DirectiveParser()
        response = run.stream(choose(TASK_BUNDLE_REPAIR), conversation, parser.feed)
        parser.finish()
        if response.finish_reason == "refusal" or any(b.kind == "page" for b in parser.blocks):
            return out  # a refusal, or a whole new site instead of additions: keep the first
        applied = apply_answer_ops(out.bundle, response.content, base_version=None)
    except (GenerationFailed, RunawayJob) as exc:
        # The spend guard stopping an optional pass is not a failed build: the first site stands.
        logger.warning(
            "site engine: the improvement pass stopped ({}), keeping the first",
            getattr(exc, "code", type(exc).__name__),
        )
        return out
    if applied.bundle is None or not check_bundle(applied.bundle, brief).ok:
        return out
    if len(design_shortfalls(applied.bundle)) >= len(shortfalls):
        return out
    return BuildOutput(applied.bundle, out.reply, repaired=out.repaired, use=out.use)


def build_bundle(brief: Brief, direction: Direction, run: Run) -> BuildOutput:
    """Write the site: one streamed call, at most one repair, the reply emitted once it is trusted."""
    choice = choose(TASK_BUILD)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": build_system_prompt() + guide_for(brief), "cache": True},
        {
            "role": "user",
            "content": with_images(build_user_message(brief, direction, new_nonce()), brief.images),
            # With pictures the repair and improvement turns re-read this message: cache it.
            **({"cache": True} if brief.images else {}),
        },
    ]
    first = _stream_attempt(run, choice, messages, brief)
    if first.declined:
        raise _declined(first)
    if first.ok:
        assert first.bundle is not None
        out = improve_once(
            run, brief, messages, first, BuildOutput(first.bundle, first.reply, use=first.use)
        )
    else:
        out = repair_once(run, brief, messages, first)
    emit_reply(run.emit, out.reply)
    return out
