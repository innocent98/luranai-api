"""Editing a draft: AI chat edits, direct (non-AI) ops, undo and redo.

Every path ends in `SiteService.create_version` (or, for undo/redo, a draft-pointer move), so the
same contract gate, slug stamp and version numbering apply. What differs is who pays:

| Action                         | Version written             | Counts against the monthly edits |
|--------------------------------|-----------------------------|----------------------------------|
| AI chat edit, applied          | `source=edit`, author `ai`  | yes (one)                        |
| AI chat edit, answered only    | none                        | no (free; capped separately)     |
| AI chat edit, failed           | none                        | no (free; capped separately)     |
| Direct ops                     | `source=direct`, author user| **no**                           |
| Undo / redo                    | none (pointer move)         | no                               |

Concurrency: every request names the draft it was built on (`base_version_id`). If the draft moved
in the meantime the answer is 409 `stale_draft` (an AI edit that finishes after the draft moved is
discarded and costs the owner nothing), so one tab can never silently overwrite another.
"""

from __future__ import annotations

import hashlib
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy.orm import Session

from app.db.models.site import (
    Site,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    SiteVersion,
    VersionAuthor,
    VersionSource,
)
from app.services.entitlements import Entitlements
from app.site_builder import editor, ledger
from app.site_builder.contract import parse_site_spec
from app.site_builder.edit_diff import describe_changes, summarize_changes
from app.site_builder.edit_engine import apply_edit_ops, evaluate_edit_safety
from app.site_builder.edit_guard import platform_field_errors
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService

UNDOABLE_SOURCES = (VersionSource.EDIT, VersionSource.DIRECT)
INTERNAL_ERROR = "internal_error"

# What the owner is told when an edit fails: no provider names, no internals.
PUBLIC_MESSAGES = {
    editor.MODEL_ERROR: "The editor had a problem. Please try again in a few minutes.",
    editor.PROVIDER_UNAVAILABLE: "The editor is temporarily unavailable. Please try again later.",
    editor.TIMED_OUT: "The editor took too long. Please try again.",
    "edit_rejected": (
        "The editor could not turn that into a safe change, so nothing was changed. "
        "Try saying it differently, or make the change by hand."
    ),
    "stale_draft": "The site changed while the editor was working. Reload and try again.",
    INTERNAL_ERROR: "Something went wrong on our side. Please try again.",
}


# --- shared helpers --------------------------------------------------------------------------------


def _draft(service: SiteService, tenant_id: UUID, site: Site, base_version_id: UUID) -> SiteVersion:
    """The draft version the caller built their request on; 409 if the draft has moved on."""
    if site.draft_version_id is None:
        raise SiteError(
            409, "no_draft", "This site has no content yet. Generate it first, then edit."
        )
    if site.draft_version_id != base_version_id:
        raise SiteError(
            409,
            "stale_draft",
            "The site changed since you loaded it. Reload and try again.",
            current_version_id=str(site.draft_version_id),
        )
    return service.get_version(tenant_id, site.id, site.draft_version_id)


def _editable_spec(version: SiteVersion) -> dict[str, Any]:
    """The draft as a parsed spec (migrated, defaults filled) that edits are checked against."""
    spec, errors = parse_site_spec(version.spec)
    if spec is None:
        raise SiteError(
            422,
            "version_not_editable",
            "This version no longer meets the current site rules and cannot be edited. "
            "Restore an earlier version.",
            errors=[{"code": e.code, "path": e.path, "message": e.message} for e in errors[:25]],
        )
    return spec


def can_undo(service: SiteService, site: Site) -> bool:
    if site.draft_version_id is None:
        return False
    draft = service.db.get(SiteVersion, site.draft_version_id)
    return bool(
        draft is not None
        and draft.source in UNDOABLE_SOURCES
        and draft.parent_version_id is not None
        and service.db.get(SiteVersion, draft.parent_version_id) is not None
    )


def _result(
    service: SiteService,
    site: Site,
    version: SiteVersion | None,
    **extra: Any,
) -> dict[str, Any]:
    draft = version or (
        service.db.get(SiteVersion, site.draft_version_id) if site.draft_version_id else None
    )
    out: dict[str, Any] = {
        "site": service.site_dict(site),
        "version": service.version_dict(draft, site) if draft is not None else None,
        "can_undo": can_undo(service, site),
    }
    out.update(extra)
    return out


# --- direct (non-AI) ops ---------------------------------------------------------------------------


def apply_direct(
    db: Session,
    entitlements: Entitlements,
    *,
    tenant_id: UUID,
    user_id: UUID,
    site_id: UUID,
    base_version_id: UUID,
    ops: list[Any],
    label: str | None,
    confirm_mass_delete: bool,
) -> dict[str, Any]:
    """Apply EditOps typed by the owner (the editor's own tools). Free: never touches the meter."""
    entitlements.require("site_edits")  # a lapsed account cannot edit; the allowance is not used
    service = SiteService(db)
    site = service.get(tenant_id, site_id, for_update=True)
    before = _editable_spec(_draft(service, tenant_id, site, base_version_id))

    applied = apply_edit_ops(before, ops)
    if not applied.ok:
        raise SiteError(
            422,
            "edit_invalid",
            "That change could not be applied, so nothing was changed.",
            errors=[e.as_dict() for e in applied.errors[:25]],
        )
    after = applied.spec
    assert after is not None
    protected = platform_field_errors(before, after)
    if protected:
        raise SiteError(
            422,
            "edit_invalid",
            "That change could not be applied, so nothing was changed.",
            errors=[{"code": "platform_field", "op_index": None, "message": m} for m in protected],
        )
    if after == before:
        return _result(service, site, None, changed=False, changes=[])

    verdict = evaluate_edit_safety(before, after)
    if verdict["verdict"] == "needs_confirmation" and not confirm_mass_delete:
        raise SiteError(
            409,
            "confirmation_required",
            f"This removes {verdict['removed']} of {verdict['total']} sections. Confirm to continue.",
            removed=verdict["removed"],
            total=verdict["total"],
        )
    # Confirming waives ONLY the mass delete: whatever else is wrong with the edit still refuses it.
    refusal = verdict["code"] if verdict["verdict"] == "refused" else None
    if refusal is None and verdict["verdict"] == "needs_confirmation" and verdict.get("also"):
        refusal = verdict["also"][0]
    if refusal is not None:
        raise SiteError(
            422,
            "edit_refused",
            "That change was refused because it is not safe for a public site.",
            reason=refusal,
        )

    changes = describe_changes(before, after)
    version = service.create_version(
        tenant_id,
        site_id,
        after,
        author_type=VersionAuthor.USER,
        author_user_id=user_id,
        source=VersionSource.DIRECT,
        note=label,
        summary=summarize_changes(changes),
        parent_version_id=site.draft_version_id,
    )
    db.commit()
    return _result(service, site, version, changed=True, changes=changes)


# --- undo / redo -----------------------------------------------------------------------------------


def undo(
    db: Session,
    entitlements: Entitlements,
    *,
    tenant_id: UUID,
    site_id: UUID,
    base_version_id: UUID,
) -> dict[str, Any]:
    """Move the draft back to the version before the last edit. Only edits can be undone: the first
    version (generation, import) and restores are history, not edits."""
    entitlements.require("site_edits")
    service = SiteService(db)
    site = service.get(tenant_id, site_id, for_update=True)
    current = _draft(service, tenant_id, site, base_version_id)
    if current.source not in UNDOABLE_SOURCES or current.parent_version_id is None:
        raise SiteError(409, "nothing_to_undo", "There is no edit to undo.")
    if db.get(SiteVersion, current.parent_version_id) is None:
        raise SiteError(409, "nothing_to_undo", "The earlier version is no longer available.")
    service.move_draft(tenant_id, site_id, current.parent_version_id, expected_current=current.id)
    db.commit()
    return _result(service, site, None, redo_version_id=str(current.id))


def redo(
    db: Session,
    entitlements: Entitlements,
    *,
    tenant_id: UUID,
    site_id: UUID,
    base_version_id: UUID,
    version_id: UUID,
) -> dict[str, Any]:
    """Move the draft forward to an edit that was just undone (the id `undo` returned)."""
    entitlements.require("site_edits")
    service = SiteService(db)
    site = service.get(tenant_id, site_id, for_update=True)
    current = _draft(service, tenant_id, site, base_version_id)
    target = service.get_version(tenant_id, site_id, version_id)
    if target.parent_version_id != current.id or target.source not in UNDOABLE_SOURCES:
        raise SiteError(409, "nothing_to_redo", "That edit cannot be redone from here.")
    service.move_draft(tenant_id, site_id, target.id, expected_current=current.id)
    db.commit()
    return _result(service, site, None)


# --- AI chat edit ----------------------------------------------------------------------------------


def request_digest(
    instruction: str, base_version_id: UUID, selected: str | None, viewing: str | None
) -> str:
    raw = "\x1f".join([instruction, str(base_version_id), selected or "", viewing or ""])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _stored_outcome(job: SiteGenerationJob) -> dict[str, Any]:
    return dict((job.request or {}).get("outcome") or {})


def _remember(job: SiteGenerationJob, outcome: dict[str, Any]) -> None:
    request = dict(job.request or {})
    request["outcome"] = outcome
    job.request = request  # reassigned: a mutated JSON column is not tracked


def ai_edit(
    db: Session,
    entitlements: Entitlements,
    *,
    tenant_id: UUID,
    user_id: UUID,
    site_id: UUID,
    base_version_id: UUID,
    instruction: str,
    selected_section_id: str | None,
    viewing_page_slug: str | None,
    recent: list[dict[str, str]] | None,
    idempotency_key: str,
) -> tuple[dict[str, Any], bool]:
    """Run one chat edit. Returns `(result, created)`; `created` is False for an idempotent replay.

    The model call happens with no database transaction open (a slow provider must not hold a
    connection or a lock), and an edit is only stored if the draft is still the one it was built on.
    """
    service = SiteService(db)
    site = service.get(tenant_id, site_id)
    digest = request_digest(instruction, base_version_id, selected_section_id, viewing_page_slug)

    prior = ledger.find_by_key(db, tenant_id, idempotency_key)
    if prior is None:
        # Checked before the reservation so a stale or empty draft is never charged or recorded.
        draft_version = _draft(service, tenant_id, site, base_version_id)
        before = _editable_spec(draft_version)
    job, created = ledger.reserve_job(
        db,
        entitlements,
        SiteJobKind.EDIT,
        site_id=site_id,
        user_id=user_id,
        idempotency_key=idempotency_key,
        request={"digest": digest, "instruction_chars": len(instruction)},
    )
    if not created:
        if (job.request or {}).get("digest") != digest:
            raise SiteError(
                409,
                "idempotency_key_reused",
                "That Idempotency-Key was already used for a different request.",
            )
        if job.status in (SiteJobStatus.QUEUED, SiteJobStatus.RUNNING):
            raise SiteError(
                409, "edit_in_progress", "This edit is still being made.", job_id=str(job.id)
            )
        stored = _stored_outcome(job)
        if not stored:  # failed before an outcome was recorded
            raise SiteError(
                _failure_status(job.error_code),
                job.error_code or INTERNAL_ERROR,
                job.error_message or PUBLIC_MESSAGES[INTERNAL_ERROR],
            )
        site = service.get(tenant_id, site_id)
        return _replay(service, site, job, stored), False

    ledger.mark_running(db, job)
    job_id = job.id
    db.commit()  # the model call below runs with no transaction open

    outcome: editor.EditOutcome | None = None
    try:
        outcome = editor.propose_edit(
            before,
            instruction,
            selected_section_id=selected_section_id,
            viewing_page_slug=viewing_page_slug,
            recent=recent,
        )
        return (
            _finish(
                db,
                service,
                tenant_id,
                user_id,
                site_id,
                job_id,
                base_version_id,
                instruction,
                outcome,
            ),
            True,
        )
    except SiteError:
        raise
    except Exception:  # noqa: BLE001 - the job must end on its ledger row, whatever happened
        logger.exception("site edit job {} crashed", job_id)
        db.rollback()
        _fail_job(db, job_id, INTERNAL_ERROR, outcome)
        raise SiteError(500, INTERNAL_ERROR, PUBLIC_MESSAGES[INTERNAL_ERROR]) from None


def _failure_status(code: str | None) -> int:
    return 409 if code == "stale_draft" else 503


def _usage_kwargs(outcome: editor.EditOutcome | None) -> dict[str, Any]:
    if outcome is None:
        return {}
    usage = outcome.meter.usage
    return {
        "provider": outcome.provider,
        "model": outcome.model,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "reasoning_tokens": usage.reasoning_tokens,
        "cost_usd": outcome.meter.usd,
        "latency_ms": int(outcome.seconds * 1000),
    }


def _fail_job(db: Session, job_id: UUID, code: str, outcome: editor.EditOutcome | None) -> None:
    job = db.get(SiteGenerationJob, job_id)
    if job is None or job.status != SiteJobStatus.RUNNING:
        db.commit()
        return
    ledger.record_failure(
        db, job, code=code, message=PUBLIC_MESSAGES.get(code, PUBLIC_MESSAGES[INTERNAL_ERROR]),
        **_usage_kwargs(outcome),
    )  # fmt: skip
    db.commit()


def _replay(
    service: SiteService, site: Site, job: SiteGenerationJob, stored: dict[str, Any]
) -> dict[str, Any]:
    version = None
    if job.result_version_id is not None:
        version = service.db.get(SiteVersion, job.result_version_id)
    extra = {k: v for k, v in stored.items() if k != "changes"}
    return _result(
        service, site, version, job_id=str(job.id), changes=stored.get("changes", []), **extra
    )


def _finish(
    db: Session,
    service: SiteService,
    tenant_id: UUID,
    user_id: UUID,
    site_id: UUID,
    job_id: UUID,
    base_version_id: UUID,
    instruction: str,
    outcome: editor.EditOutcome,
) -> dict[str, Any]:
    job = db.get(SiteGenerationJob, job_id)
    if job is None or job.status != SiteJobStatus.RUNNING:
        raise SiteError(409, "edit_cancelled", "This edit was cancelled.")
    usage = _usage_kwargs(outcome)

    if outcome.kind == editor.ERROR:
        code = outcome.code or editor.MODEL_ERROR
        ledger.record_failure(db, job, code=code, message=PUBLIC_MESSAGES.get(code, ""), **usage)
        db.commit()
        raise SiteError(503, code, PUBLIC_MESSAGES.get(code, PUBLIC_MESSAGES[INTERNAL_ERROR]))

    if outcome.kind == editor.REJECTED:
        logger.info("site edit {} rejected: {}", job_id, outcome.problems)
        message = PUBLIC_MESSAGES["edit_rejected"]
        ledger.record_failure(db, job, code="edit_rejected", message=message, **usage)
        stored = {"outcome": "rejected", "message": message}
        _remember(job, stored)
        db.commit()
        site = service.get(tenant_id, site_id)
        return _result(service, site, None, job_id=str(job_id), changes=[], **stored)

    if outcome.kind != editor.EDIT:
        stored = _declined_payload(outcome)
        ledger.record_declined(db, job, code=outcome.kind, **usage)
        _remember(job, stored)
        db.commit()
        site = service.get(tenant_id, site_id)
        return _result(service, site, None, job_id=str(job_id), changes=[], **stored)

    # An applied edit: store it only if the draft is still the one it was built on.
    site = service.get(tenant_id, site_id, for_update=True)
    if site.draft_version_id != base_version_id:
        ledger.record_failure(
            db, job, code="stale_draft", message=PUBLIC_MESSAGES["stale_draft"], **usage
        )
        db.commit()
        raise SiteError(
            409,
            "stale_draft",
            PUBLIC_MESSAGES["stale_draft"],
            current_version_id=str(site.draft_version_id) if site.draft_version_id else None,
        )
    assert outcome.spec is not None
    before = _editable_spec(service.get_version(tenant_id, site_id, base_version_id))
    changes = describe_changes(before, outcome.spec)
    version = service.create_version(
        tenant_id,
        site_id,
        outcome.spec,
        author_type=VersionAuthor.AI,
        author_user_id=user_id,
        source=VersionSource.EDIT,
        note=instruction[:240],
        summary=outcome.summary,
        parent_version_id=base_version_id,
    )
    ledger.record_success(db, job, result_version_id=version.id, **usage)
    stored = {"outcome": "applied", "summary": outcome.summary, "changes": changes}
    _remember(job, stored)
    db.commit()
    site = service.get(tenant_id, site_id)
    version = db.get(SiteVersion, version.id)
    return _result(service, site, version, job_id=str(job_id), **stored)


def _declined_payload(outcome: editor.EditOutcome) -> dict[str, Any]:
    if outcome.kind == editor.UNSUPPORTED:
        return {
            "outcome": "unsupported",
            "reason": outcome.reason,
            "suggestion": outcome.suggestion,
        }
    if outcome.kind == editor.CLARIFY:
        return {"outcome": "clarify", "question": outcome.question}
    return {"outcome": "noop", "message": outcome.message}
