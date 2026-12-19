"""The publish-time QA gate: a site must pass the QA worker before it goes live.

The QA worker (luran-sites `docs/qa/service.md`) renders a site and answers `blocked: true` when any
error-level finding exists. This module is the seam the publish path calls, behind an interface so
the real HTTP client can be wired later without touching the publish code, and tests use a fake.

Policy (`settings.SITE_QA_GATE`):

* `off` (default; exactly this word): the gate is not consulted. Used while the QA worker is not deployed. A GA
  blocker: `SITE_BUILDER_ENABLED` should not be true in production with the gate off.
* `enforce` (and any other value): a publish needs a `passed` verdict. `blocked` answers 422 `qa_blocked` with the
  findings. `unavailable` (worker down, timed out, queue full, or no client wired) answers 503
  `qa_unavailable`: it is its own state and is never treated as "passed", exactly as the QA contract
  requires ("`QaUnavailable` is a separate state from failed and from passed").

What is NOT built yet: the HTTP client. It needs the draft's render URL (a preview URL the QA
worker's `QA_ALLOWED_HOSTS` accepts), which depends on preview rendering being deployed. Until a
gate is registered with `set_gate`, `enforce` mode answers `qa_unavailable` (fail closed).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from uuid import UUID

from app.core.config import settings
from app.site_builder.errors import SiteError

Status = Literal["passed", "blocked", "unavailable"]


@dataclass(frozen=True)
class QaVerdict:
    status: Status
    errors: int = 0
    warnings: int = 0
    findings: list[dict[str, Any]] = field(default_factory=list)
    not_verified: list[str] = field(default_factory=list)  # what the check could not prove: show it


class QaGate(Protocol):
    def check(self, *, site_id: UUID, slug: str, version_id: UUID) -> QaVerdict: ...


class UnwiredGate:
    """The gate in `enforce` mode with no client registered: fail closed."""

    def check(self, *, site_id: UUID, slug: str, version_id: UUID) -> QaVerdict:
        return QaVerdict("unavailable")


_gate: QaGate | None = None


def set_gate(gate: QaGate | None) -> None:
    """Register the real client (at startup) or a fake (in tests). None = back to the default."""
    global _gate
    _gate = gate


def mode() -> str:
    """`off` only when it is exactly "off"; anything else (a typo such as "enforced" or "on") is
    `enforce`, so a misspelt setting can never silently switch the gate off."""
    return "off" if (settings.SITE_QA_GATE or "").strip().lower() == "off" else "enforce"


def require_pass(*, site_id: UUID, slug: str, version_id: UUID) -> QaVerdict | None:
    """None when the gate is off; the passing verdict otherwise; raises when the site may not go live."""
    if mode() == "off":
        return None
    gate = _gate or UnwiredGate()
    try:
        verdict = gate.check(site_id=site_id, slug=slug, version_id=version_id)
    except Exception:  # noqa: BLE001 - a crashing gate is "unavailable", never "passed"
        verdict = QaVerdict("unavailable")
    if verdict.status == "passed":
        return verdict
    if verdict.status == "blocked":
        raise SiteError(
            422,
            "qa_blocked",
            "The quality check found problems that must be fixed before this site can go live.",
            findings=verdict.findings[:25],
            summary={"errors": verdict.errors, "warnings": verdict.warnings},
            not_verified=verdict.not_verified[:10],
        )
    raise SiteError(
        503,
        "qa_unavailable",
        "The quality check is not available right now, so the site was not published. Try again shortly.",
    )
