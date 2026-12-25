"""T5: edit a bundle by chat.

The model sees the brief and the current site (the whole bundle when it is small, else an outline plus
the selected section and its neighbours) and answers with a few edit blocks, which become patch ops
(plan 2.2) and are applied by S1's `apply_patch` (atomic, re-validated, re-scanned). The result is saved
as a new version on the head the edit was made on. Three things happen without a model call or without
a change: "go back" asks for an earlier version (restored as a new head, never rewritten), a reply with no
edit blocks is an answer or a question (nothing is saved, nothing is charged), and a stale head is
retried once: if the sections the patch touches did not change under it the same patch is applied to the
new head, else the model is asked again on the new head; a second stale head raises `site_changed`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from collections.abc import Callable
from typing import Any, Protocol
from uuid import UUID

from app.core.config import settings
from app.site_builder.bundle.model import Bundle, OpSetSlot, Patch, SlotNone
from app.site_builder.bundle.patch import PatchError, apply_patch
from app.site_builder.bundle.samples import mark_photo_samples
from app.site_builder.engine.calls import Run
from app.site_builder.engine.events import emit_reply, section_ready, version_saved
from app.site_builder.engine.grounding import find_ungrounded_claims
from app.site_builder.engine.follow_through import (
    clean_reply,
    diff_summary,
    is_multi_part,
    read_intent,
    spaces_listing,
    wants_pictures,
    wants_stock,
)
from app.site_builder.engine.prompts.images import guide_for, with_images
from app.site_builder.engine.prompts import (
    brief_block,
    conversation_block,
    edit_system_prompt,
    new_nonce,
    request_block,
)
from app.site_builder.engine.repair import (
    REFUSED_MESSAGE,
    Checked,
    apply_answer_ops,
    conversation_for_repair,
    failure_for,
    issue_lines,
    looks_cut_off,
)
from app.site_builder.engine.directives import DirectiveParser, Problem, plan_text
from app.site_builder.engine.types import (
    EDIT_NOT_APPLICABLE,
    REQUEST_DECLINED,
    SITE_CHANGED,
    Brief,
    GenerationFailed,
)
from app.site_builder import stock
from app.site_builder.errors import SiteChanged
from app.site_builder.llm import TASK_BUNDLE_EDIT, TASK_BUNDLE_REPAIR, choose

CHARS_PER_TOKEN = 4
CSS_OUTLINE_CHARS = 12_000
JS_OUTLINE_CHARS = 8_000
OUTLINE_TEXT_CHARS = 90
EDIT_REPAIR_NOTE = (
    "Your previous answer could not be applied; nothing was changed. Write the corrected COMPLETE set "
    "of edit blocks for the owner's request again (not only the fixes), ending with @@reply and @@end. "
    "Do not add any fact that is not in the business facts or the owner's words."
)


# -- what the engine needs from storage ---------------------------------------------------------


@dataclass(frozen=True)
class Saved:
    version_id: UUID
    number: int


@dataclass(frozen=True)
class VersionInfo:
    version_id: UUID
    number: int
    is_head: bool = False
    has_bundle: bool = True


class BundleStore(Protocol):
    """One site's versions. `ServiceStore` (runner.py) is the database implementation; tests use a
    small in-memory one. `save` raises `SiteChanged` when `base_version_id` is no longer the head.
    """

    def head(self) -> tuple[UUID | None, Bundle | None]: ...

    def versions(self) -> list[VersionInfo]: ...  # newest first

    def save(
        self, bundle: Bundle, base_version_id: UUID | None, *, note: str, summary: str | None
    ) -> Saved: ...

    def restore(self, version_id: UUID) -> Saved: ...


# -- "go back" -----------------------------------------------------------------------------------

_BACK = re.compile(
    r"^\W*(?:(?:please|pls|hey|ok(?:ay)?|can you|could you|would you|i want to|let'?s|just)\s+)*"
    r"(?:go\s+back|undo|revert|roll\s*back|restore|put\s+(?:it|that)\s+back|take\s+(?:it|that)\s+back)"
    r"\b(?P<rest>[^.!?\n]{0,60})",
    re.I,
)
_VERSION_NO = re.compile(r"\bversion\s*(?:no\.?|number|#)?\s*(\d{1,5})\b|\bv\s?(\d{1,5})\b", re.I)
_EDIT_WORDS = re.compile(
    r"\b(?:button|section|menu|page|link|header|footer|navbar|nav|hero|color|colour|font|image)\b",
    re.I,
)


@dataclass(frozen=True)
class RestoreIntent:
    version_no: int | None  # None = the version before the current one


def detect_restore_intent(message: str) -> RestoreIntent | None:
    """ "go back", "undo that", "restore version 3": a request to bring an earlier version back. Only a
    short message that BEGINS with the command counts, so "add a go back button" is an edit."""
    text = (message or "").strip()
    if len(text) > 100:
        return None
    found = _BACK.match(text)
    if not found:
        return None
    rest = found.group("rest") or ""
    if _EDIT_WORDS.search(rest) and not _VERSION_NO.search(rest):
        return None  # "go back to the old menu" is a request to change the site
    number = _VERSION_NO.search(rest)
    return RestoreIntent(int(number.group(1) or number.group(2)) if number else None)


def restore_target(intent: RestoreIntent, versions: list[VersionInfo]) -> VersionInfo | None:
    """The version to bring back: the named one, or the newest one before the head."""
    usable = [v for v in versions if v.has_bundle]
    if intent.version_no is not None:
        return next((v for v in usable if v.number == intent.version_no and not v.is_head), None)
    return next((v for v in usable if not v.is_head), None)


# -- what the model is shown ---------------------------------------------------------------------


def _q(value: str) -> str:
    return '"' + value.replace('"', "'").replace("\n", " ") + '"'


def _plain(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def render_site(
    bundle: Bundle, full_ids: set[str] | None = None, *, css_chars: int | None = None
) -> str:
    """The site in the block format. `full_ids=None` writes everything; otherwise only those sections
    are written in full and the rest are one-line outlines."""
    out = ["@@meta", canonical_json_meta(bundle)]

    def part(kind: str, section: Any) -> None:
        if full_ids is None or section.id in full_ids:
            out.extend([f"@@{kind} id={section.id}", section.html])
        else:
            out.append(
                f"[outline] {kind} id={section.id}: {_plain(section.html)[:OUTLINE_TEXT_CHARS]}"
            )

    if bundle.layout.header is not None:
        part("header", bundle.layout.header)
    for page in bundle.pages:
        out.append(
            f"@@page path={page.path} title={_q(page.title)} description={_q(page.description)}"
        )
        for sec in page.sections:
            part("section", sec)
    if bundle.layout.footer is not None:
        part("footer", bundle.layout.footer)
    css = bundle.css
    if css_chars is not None and len(css) > css_chars:
        css = (
            css[:css_chars]
            + "\n/* ...stylesheet continues; append overrides instead of rewriting... */"
        )
    out.extend(["@@css", css])
    js = bundle.js
    if css_chars is not None and len(js) > JS_OUTLINE_CHARS:
        js = js[:JS_OUTLINE_CHARS] + "\n/* ...script continues... */"
    out.extend(["@@js", js])
    if bundle.assets:
        for slot in bundle.assets:
            out.append(f"@@slot id={slot.slot} alt={_q(slot.alt)}")
    return "\n".join(out)


def canonical_json_meta(bundle: Bundle) -> str:
    return json.dumps(bundle.meta.model_dump(mode="json"), ensure_ascii=False)


def estimate_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN


def _words(message: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", message.lower()))


def site_context(bundle: Bundle, message: str, selected: dict[str, str] | None) -> tuple[str, str]:
    """(text, mode): the whole site when it is under the token limit, else the outline plus the selected
    section and its neighbours (or, with no selection, the first section of each page and any section
    whose id the message names)."""
    whole = render_site(bundle)
    if estimate_tokens(whole) <= settings.SITE_ENGINE_WHOLE_BUNDLE_TOKENS:
        return whole, "whole"
    full: set[str] = set()
    for page in bundle.pages:
        ids = [s.id for s in page.sections]
        if selected and selected.get("page") == page.path and selected.get("id") in ids:
            at = ids.index(selected["id"])
            full.update(ids[max(0, at - 1) : at + 2])
    if not full:
        words = _words(message)
        for page in bundle.pages:
            full.add(page.sections[0].id)
            full.update(s.id for s in page.sections if words & set(s.id.split("-")))
    for part in (bundle.layout.header, bundle.layout.footer):
        if part is not None:
            full.add(part.id)
    return render_site(bundle, full, css_chars=CSS_OUTLINE_CHARS), "outline"


def valid_selection(bundle: Bundle, selected: dict[str, str] | None) -> dict[str, str] | None:
    """The selection if it names a section that exists (a stale or forged one is ignored)."""
    if not selected:
        return None
    page, section_id = selected.get("page"), selected.get("id")
    for pg in bundle.pages:
        if pg.path == page and any(s.id == section_id for s in pg.sections):
            return {"page": pg.path, "id": str(section_id)}
    return None


def edit_messages(
    brief: Brief, bundle: Bundle, message: str, selected: dict[str, str] | None
) -> list[dict[str, Any]]:
    nonce = new_nonce()
    site_text, mode = site_context(bundle, message, selected)
    note = ""
    if selected:
        note = (
            f"\nThe owner clicked the section '{selected['id']}' on page '{selected['page']}': "
            '"this" or "this section" means that one.'
        )
    if mode == "outline":
        note += (
            "\nThe site is large: sections shown as [outline] are summarised. Replace one of them only "
            "if the request needs it, and then write it out completely."
        )
    note += (
        '\nFree stock photos: AVAILABLE (use stock="search words" on @@slot).'
        if stock.available()
        else "\nFree stock photos: NOT available (no Unsplash or Pixabay key is set up). Do not use stock=."
    )
    spaces = spaces_listing(bundle)
    if spaces:
        note += f"\n{spaces}"
    intent = read_intent(message, brief.user_messages[:-1])
    if intent.practice:
        note += (
            "\nThe owner has said this site is practice or not going public: they want it complete, "
            "so fill every picture space, people spaces included (Luran marks those as samples)."
        )
    context = conversation_block(brief.recent_turns, nonce)
    return [
        {"role": "system", "content": edit_system_prompt() + guide_for(brief), "cache": True},
        {
            "role": "user",
            "content": f"{brief_block(brief, nonce)}\n\nThe current site:\n{site_text}",
            "cache": True,
        },
        {
            "role": "user",
            "content": with_images(
                (context + "\n\n" if context else "")
                + f"{request_block(message, nonce)}{note}\nMake this change with edit blocks.",
                brief.images,
            ),
        },
    ]


# -- changes introduced by an edit ---------------------------------------------------------------


def new_claims(before: Bundle, after: Bundle, brief: Brief) -> list[Any]:
    """Claims the edit introduced: those in `after` that `before` did not already carry. A site built
    from facts the customer gave many messages ago must not block today's unrelated edit."""
    old = {(c.kind, c.text) for c in find_ungrounded_claims(before, brief)}
    return [c for c in find_ungrounded_claims(after, brief) if (c.kind, c.text) not in old]


def touched_sections(patch: Patch) -> list[tuple[str, str]]:
    """(page, id) of each section an edit wrote, for `section_ready`."""
    out: list[tuple[str, str]] = []
    for op in patch.ops:
        kind = op.op
        if kind in ("replace", "add_after"):
            out.append((op.page, op.id))  # type: ignore[union-attr]
        elif kind == "add_page":
            out.extend((op.page.path, s.id) for s in op.page.sections)  # type: ignore[union-attr]
        elif kind == "set_layout":
            for part in (op.header, op.footer):  # type: ignore[union-attr]
                if part is not None:
                    out.append(("/", part.id))  # header or footer: the contract wants a page path
    return out


def _differences(old: Bundle, new: Bundle) -> set[tuple[str, str]]:
    """What differs between two heads, in the vocabulary of `_targets`."""
    diff: set[tuple[str, str]] = set()
    old_secs = {s.id: s.html for p in old.pages for s in p.sections}
    new_secs = {s.id: s.html for p in new.pages for s in p.sections}
    for sid in old_secs.keys() | new_secs.keys():
        if old_secs.get(sid) != new_secs.get(sid):
            diff.add(("sec", sid))
    old_pages = {p.path: [s.id for s in p.sections] for p in old.pages}
    new_pages = {p.path: [s.id for s in p.sections] for p in new.pages}
    for path in old_pages.keys() | new_pages.keys():
        if old_pages.get(path) != new_pages.get(path):
            diff.add(("page", path))
    if old.layout != new.layout:
        diff.add(("layout", ""))
    if old.css != new.css:
        diff.add(("css", ""))
    if old.js != new.js:
        diff.add(("js", ""))
    if old.meta != new.meta:
        diff.add(("meta", ""))
    for slot in {s.slot for s in old.assets} | {s.slot for s in new.assets}:
        if next((s for s in old.assets if s.slot == slot), None) != next(
            (s for s in new.assets if s.slot == slot), None
        ):
            diff.add(("slot", slot))
    return diff


def _targets(patch: Patch) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for op in patch.ops:
        kind = op.op
        if kind in ("replace", "remove"):
            out.add(("sec", op.id))  # type: ignore[union-attr]
        elif kind == "add_after":
            out.add(("sec", op.id))  # type: ignore[union-attr]
            out.add(("page", op.page))  # type: ignore[union-attr]
        elif kind == "reorder":
            out.add(("page", op.page))  # type: ignore[union-attr]
        elif kind == "add_page":
            out.add(("page", op.page.path))  # type: ignore[union-attr]
        elif kind == "remove_page":
            out.add(("page", op.path))  # type: ignore[union-attr]
        elif kind == "set_layout":
            out.add(("layout", ""))
        elif kind == "css_replace":
            out.add(("css", ""))
        elif kind == "js_replace":
            out.add(("js", ""))
        elif kind == "set_meta":
            out.add(("meta", ""))
        elif kind == "set_slot":
            out.add(("slot", op.slot.slot))  # type: ignore[union-attr]
    return out


def commutes(old: Bundle, new: Bundle, patch: Patch) -> bool:
    """True when nothing the patch writes was changed between the two heads, so the same patch can be
    applied to the newer one without overwriting someone else's edit."""
    return not (_targets(patch) & _differences(old, new))


# -- the edit ------------------------------------------------------------------------------------


@dataclass
class EditOutcome:
    kind: str  # "edited", "restored" or "declined"
    reply: str
    version: Saved | None = None
    patch: Patch | None = None
    bundle: Bundle | None = None


@dataclass
class _Proposal:
    patch: Patch | None
    bundle: Bundle | None
    reply: str
    stock: dict[str, str] = field(default_factory=dict)  # slot -> stock photo search words
    use: dict[str, int] = field(default_factory=dict)  # slot -> number of an attached picture
    plan: str = ""  # the one-line `@@plan`: what the answer says it is about to change


@dataclass
class Finished:
    """What a `finish` hook (the picture step) did to the bundle an edit produced: the bundle with its
    pictures, the sentences to add to the reply, and the slot writes to re-apply if the head moved.
    """

    bundle: Bundle
    note: str = ""
    ops: list[OpSetSlot] = field(default_factory=list)
    ran: bool = (
        False  # the picture step had something to do (so the model's picture claims are dropped)
    )
    sampled: list[str] = field(default_factory=list)  # person spaces filled as marked samples


def reapply(
    bundle: Bundle,
    ops: list[OpSetSlot],
    sampled: list[str] | None = None,
    written: set[str] | None = None,
) -> Bundle:
    """Write the slot fillings of an earlier picture pass onto a newer head (it moved while the edit ran):
    only slots that still exist and are still empty. Anything that does not apply is dropped.

    Pictures that were filled as samples (`sampled`) keep their sample mark, whichever way they reached
    this head: written here, or already written by the patch that was just applied (`written`, the slots
    that patch filled). Only a slot Luran wrote is ever marked: a space the owner filled on the new head
    is theirs, and so is a picture of theirs placed by this edit (it is never in `sampled`).
    """
    empty = {s.slot for s in bundle.assets if isinstance(s.source, SlotNone)}
    keep = [o for o in ops if o.slot.slot in empty]
    merged = bundle
    if keep:
        try:
            merged = apply_patch(bundle, Patch(base_version=UUID(int=0), ops=keep))
        except PatchError:
            keep = []
    ours = {o.slot.slot for o in keep} | (written or set())
    filled = {s.slot for s in merged.assets if not isinstance(s.source, SlotNone)}
    marks = [n for n in (sampled or []) if n in ours and n in filled]
    return mark_photo_samples(merged, marks) if marks else merged


# Called with (the head the edit was made on, the bundle the edit produced, the stock photos it asked
# for) right before the first save. It must never raise (the engine does not catch it).
FinishHook = Callable[[Bundle, Bundle, dict[str, str]], Finished]


class Placing(Protocol):
    """What `place` (the owner's attached pictures, `owner_images.place_owner_images`) returns."""

    bundle: Bundle
    ops: list[OpSetSlot]

    def note(self) -> str: ...


# Called with (the bundle the edit produced, slot -> attached picture number) before `finish`.
PlaceHook = Callable[[Bundle, dict[str, int]], Placing]


def _ask(
    run: Run,
    brief: Brief,
    bundle: Bundle,
    messages: list[dict[str, Any]],
    base_version: UUID | None,
    message: str = "",
) -> _Proposal:
    """One model answer, checked; one repair when it fails; GenerationFailed when that fails too."""
    choice = choose(TASK_BUNDLE_EDIT)
    if is_multi_part(message) and choice.effort not in ("high", "xhigh", "max"):
        choice = replace(
            choice, effort="high"
        )  # several asks in one message: give it room to think
    parser = DirectiveParser()
    response = run.stream(choice, messages, parser.feed)
    parser.finish()
    cut = looks_cut_off(response, parser.ended)
    if cut == REQUEST_DECLINED:
        return _Proposal(
            None, None, REFUSED_MESSAGE
        )  # the provider refused: an answer, not a failure
    problems: list[Problem] = []
    checked: Checked | None = None
    if cut is None:
        applied = apply_answer_ops(bundle, response.content, base_version=base_version)
        problems = applied.problems
        if applied.bundle is not None:
            claims = new_claims(bundle, applied.bundle, brief)
            if not claims:
                return _Proposal(
                    applied.patch,
                    applied.bundle,
                    applied.reply,
                    applied.stock,
                    applied.use,
                    plan_text(applied.blocks),
                )
            checked = Checked(claims=claims)
        elif not problems:
            # an answer or a question: nothing to apply
            return _Proposal(None, None, applied.reply, plan=plan_text(applied.blocks))
        else:
            checked = Checked(findings=applied.findings)

    # one repair: the same request again with what was wrong
    note = (
        EDIT_REPAIR_NOTE
        + "\nProblems:\n"
        + "\n".join(f"- {line}" for line in issue_lines(problems, checked))
    )
    repair_choice = choose(TASK_BUNDLE_REPAIR)
    conversation = conversation_for_repair(
        messages, response.content, note, replay_answer=cut is None
    )
    parser = DirectiveParser()
    second = run.stream(repair_choice, conversation, parser.feed)
    parser.finish()
    cut = looks_cut_off(second, parser.ended)
    if cut == REQUEST_DECLINED:
        return _Proposal(None, None, REFUSED_MESSAGE)
    if cut is not None:
        raise failure_for([], None, cut)
    again = apply_answer_ops(bundle, second.content, base_version=base_version)
    if again.bundle is None:
        if not again.problems:
            return _Proposal(None, None, again.reply)
        raise failure_for(again.problems, Checked(findings=again.findings))
    claims = new_claims(bundle, again.bundle, brief)
    if claims:
        raise failure_for([], Checked(claims=claims))
    return _Proposal(
        again.patch, again.bundle, again.reply, again.stock, again.use, plan_text(again.blocks)
    )


def _emit_saved(run: Run, patch: Patch, saved: Saved, reply: str) -> None:
    emit_reply(run.emit, reply)
    seen: set[tuple[str, str]] = set()
    for page, section_id in touched_sections(patch):
        if (page, section_id) not in seen:
            seen.add((page, section_id))
            run.emit(section_ready(page, section_id))
    run.emit(version_saved(saved.version_id, saved.number))


def edit_bundle(
    brief: Brief,
    store: BundleStore,
    run: Run,
    message: str,
    selected: dict[str, str] | None = None,
    finish: FinishHook | None = None,
    place: PlaceHook | None = None,
) -> EditOutcome:
    """Carry out one chat request against the site in `store`. See the module note for the three ways
    it can end without a model-written change. `finish` (the picture step) runs on the answer before it
    is saved: it may fill picture slots and add a note to the reply. `place` runs first and puts the owner's
    attached pictures into the spaces the answer tied them to."""
    intent = detect_restore_intent(message)
    if intent is not None:
        target = restore_target(intent, store.versions())
        if target is not None:
            saved = store.restore(target.version_id)
            reply = f"I went back to version {target.number}; it is now the current draft."
            emit_reply(run.emit, reply)
            run.emit(version_saved(saved.version_id, saved.number))
            return EditOutcome("restored", reply, version=saved)
        # nothing to go back to: fall through, the model may still understand the request

    head_id, bundle = store.head()
    if bundle is None:
        raise GenerationFailed(
            EDIT_NOT_APPLICABLE,
            "This site has no AI-built draft to change yet. Describe the website you want first.",
        )
    selection = valid_selection(bundle, selected)
    proposal = _ask(
        run, brief, bundle, edit_messages(brief, bundle, message, selection), head_id, message
    )
    finished: Finished | None = None
    if (proposal.patch is None or proposal.bundle is None) and _owes_pictures(
        message, proposal.reply, finish
    ):
        # The model answered without a change, but the owner asked for pictures: the picture step does not
        # need the model's help to fill the spaces that exist, so it runs on the site as it is.
        assert finish is not None
        finished = finish(bundle, bundle, {})
        if finished.ops:
            proposal = _Proposal(
                Patch(base_version=head_id or UUID(int=0), ops=finished.ops),
                bundle,
                proposal.reply,
                plan=proposal.plan,
            )
    if proposal.patch is None or proposal.bundle is None:
        # An answer or a question is passed on as written; only a picture sweep that changed nothing adds the
        # verified note about what is still empty and why.
        reply = (
            proposal.reply
            if finished is None
            else _compose_reply(proposal, finished, bundle, bundle, message)
        )
        emit_reply(run.emit, reply or "I did not change anything.")
        return EditOutcome("declined", reply)

    note = " ".join(message.split())[:200]
    summary = proposal.reply[:300] or None
    placed = place(proposal.bundle, proposal.use) if place and proposal.use else None
    after = placed.bundle if placed else proposal.bundle
    if finished is None:
        finished = finish(bundle, after, proposal.stock) if finish else None
    to_save = finished.bundle if finished else after
    try:
        saved = store.save(to_save, head_id, note=note, summary=summary)
    except SiteChanged:
        saved = _retry_on_new_head(
            run, brief, store, message, selection, bundle, proposal, note, summary,
            [*(placed.ops if placed else []), *(finished.ops if finished else [])],
            finished.sampled if finished else [],
        )  # fmt: skip
        if isinstance(saved, tuple):  # the model was asked again on the new head
            saved, proposal = saved
    reply = _compose_reply(proposal, finished, bundle, to_save, message)
    if placed and placed.note():  # a verified note about the owner's own pictures, after the rest
        reply = f"{reply.rstrip()}\n\n{placed.note()}" if reply.strip() else placed.note()
    _emit_saved(run, proposal.patch, saved, reply)
    return EditOutcome("edited", reply, version=saved, patch=proposal.patch, bundle=to_save)


def _owes_pictures(message: str, reply: str, finish: FinishHook | None) -> bool:
    """True when the owner asked for pictures and the answer made no change and is not a question."""
    if finish is None or reply.rstrip().endswith("?"):
        return False
    intent = read_intent(message)
    return bool(wants_pictures(message) or wants_stock(message) or intent.all_spaces)


def _sentence(text: str) -> str:
    text = text.strip()
    return text if not text or text[-1] in ".!?" else text + "."


def _compose_reply(
    proposal: _Proposal, finished: Finished | None, before: Bundle, after: Bundle, message: str
) -> str:
    """The reply the owner reads: the one-line plan, the model's own sentences (without claims it cannot
    know yet), a `Changed:` line counted from the site itself when the edit was bigger than one thing, and
    the picture step's verified note. Every number in it comes from the bundles, not from the model.
    """
    diff = diff_summary(before, after)
    ran = (finished.ran if finished else False) or wants_pictures(message) or wants_stock(message)
    body = clean_reply(proposal.reply, pictures_ran=ran, diff=diff)
    pieces = [_sentence(proposal.plan), body]
    pieces_changed = (
        diff.sentence() if diff.kinds - bool(diff.slots_filled or diff.slots_replaced) >= 2 else ""
    )
    pieces.append(pieces_changed)
    if finished and finished.note:
        pieces.append(finished.note)
    return "\n\n".join(p for p in pieces if p)


def _retry_on_new_head(
    run: Run,
    brief: Brief,
    store: BundleStore,
    message: str,
    selection: dict[str, str] | None,
    old: Bundle,
    proposal: _Proposal,
    note: str,
    summary: str | None,
    painted: list[OpSetSlot] | None = None,
    sampled: list[str] | None = None,
) -> Saved | tuple[Saved, _Proposal]:
    """The head moved while the model was working. Once: apply the same patch to the new head when
    nothing it writes changed, else ask again on the new head. Still stale: `site_changed`."""
    assert proposal.patch is not None
    new_head, new_bundle = store.head()
    if new_bundle is None:
        raise GenerationFailed(SITE_CHANGED, "The site changed while this edit was being made.")
    try:
        if commutes(old, new_bundle, proposal.patch):
            moved = proposal.patch.model_copy(
                update={"base_version": new_head or proposal.patch.base_version}
            )
            merged = apply_patch(new_bundle, moved)
            # The patch itself may fill the picture spaces (a picture-only answer is carried as one): the
            # sample marks are HTML, not slot writes, so they are put back on what it filled.
            patch_filled = {o.slot.slot for o in moved.ops if isinstance(o, OpSetSlot)}
            return store.save(
                reapply(merged, painted or [], sampled, patch_filled),
                new_head,
                note=note,
                summary=summary,
            )
    except PatchError:
        pass  # the patch no longer applies: ask the model on the new head below
    again = _ask(
        run,
        brief,
        new_bundle,
        edit_messages(brief, new_bundle, message, valid_selection(new_bundle, selection)),
        new_head,
        message,
    )
    if again.patch is None or again.bundle is None:
        raise GenerationFailed(SITE_CHANGED, "The site changed while this edit was being made.")
    saved = store.save(
        reapply(again.bundle, painted or [], sampled),
        new_head,
        note=note,
        summary=again.reply[:300] or None,
    )
    return saved, again
