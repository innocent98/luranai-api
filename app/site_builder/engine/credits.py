"""T8: credits. One credit is `SITE_CREDIT_USD` (default USD 0.01) of provider cost, rounded up.

The customer's allowance is counted in credits, so a tenant pays for what a request really cost the
platform (a restyle that costs USD 0.04 is 4 credits, a whole new site about 9) and a request that fails
costs the customer nothing: the provider cost is still recorded on the job row.

There is no new table. The job row (`site_generation_jobs`) is the ledger, and each job keeps its credits
in `request["credits"] = {"reserved": int, "spent": int, "unit_usd": float}`:

    reserve  at accept time (S4 calls `reserve_credits`; the engine calls it again if the job has none):
             holds `SITE_CREDIT_RESERVE_BUILD_USD` / `..._EDIT_USD` worth of credits, or what is left
             of the allowance if that is less, and refuses with 402 `credits_exhausted` when none are left;
    settle   on success: `reserved` -> 0, `spent` = ceil(actual USD / unit), at least 1;
    release  on failure, decline or cancel: `reserved` -> 0, `spent` stays 0.

`spent` this month = sum of `spent` over the tenant's succeeded jobs created this month, `reserved` = sum
of `reserved` over its queued or running jobs. A job older than the stall window is not counted as
reserved (the reaper fails it, which releases it). The allowance comes from the entitlement value
`max_site_credits_per_month` when the plan has one, else from `SITE_CREDITS_ALLOWANCE_JSON`
(`{"lite": 300, ...}` by tier), else it is unlimited (`None`).
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import SiteGenerationJob, SiteJobKind, SiteJobStatus
from app.services.entitlements import Entitlements, get_entitlements_for_tenant_id
from app.services.plan_catalog import upgrade_tier_for
from app.site_builder import ledger
from app.site_builder.errors import SiteError
from app.site_builder.usage import month_bounds

ENTITLEMENT_KEY = "max_site_credits_per_month"
UPGRADE_URL = "/dashboard/billing"
MESSAGE = "You have used all of this month's website credits."
_CREDIT_KINDS = (SiteJobKind.GENERATE, SiteJobKind.EDIT)


class CreditsExhausted(SiteError):
    """402 `credits_exhausted`: nothing left to start (or to carry on) a request with."""

    def __init__(self, snap: Snapshot) -> None:
        super().__init__(
            402,
            "credits_exhausted",
            MESSAGE,
            allowance=snap.allowance or 0,
            spent=snap.spent,
            remaining=0,
            resets_at=snap.resets_at.isoformat(),
            subscription_tier=snap.tier,
            upgrade_tier=snap.upgrade_tier,
            upgrade_url=UPGRADE_URL,
        )
        self.snapshot = snap


@dataclass(frozen=True)
class Snapshot:
    """Where a tenant stands this month. `allowance` and `remaining` are None when unlimited."""

    allowance: int | None
    spent: int
    reserved: int
    resets_at: datetime
    tier: str
    upgrade_tier: str | None

    @property
    def remaining(self) -> int | None:
        if self.allowance is None:
            return None
        return max(self.allowance - self.spent - self.reserved, 0)

    def out(self) -> dict[str, Any]:
        """The `GET /credits` body fields, reserved credits counted as spent (they are about to be)."""
        return {
            "allowance": self.allowance,
            "spent": self.spent,
            "remaining": self.remaining,
            "resets_at": self.resets_at,
            "subscription_tier": self.tier,
            "upgrade_tier": self.upgrade_tier,
        }


DEFAULT_CREDIT_USD = 0.01


def unit_usd() -> float:
    """What one credit is worth in provider cost. The ONE place that reads `SITE_CREDIT_USD`, which the
    chat API's config owns; the default applies until that setting exists."""
    return max(float(getattr(settings, "SITE_CREDIT_USD", DEFAULT_CREDIT_USD)), 1e-6)


def credits_for_usd(usd: float) -> int:
    """ceil(actual / unit), at least 1 for any real spend (a rounding hazard: floats like 0.03 / 0.01
    must not round up to 4, so the division is rounded to 6 places first)."""
    if usd <= 0:
        return 0
    return max(math.ceil(round(usd / unit_usd(), 6)), 1)


def reserve_amount(kind: SiteJobKind) -> int:
    usd = (
        settings.SITE_CREDIT_RESERVE_BUILD_USD
        if kind == SiteJobKind.GENERATE
        else settings.SITE_CREDIT_RESERVE_EDIT_USD
    )
    return max(credits_for_usd(float(usd)), 1)


def _allowance_table() -> dict[str, int]:
    raw = (settings.SITE_CREDITS_ALLOWANCE_JSON or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        logger.error("SITE_CREDITS_ALLOWANCE_JSON is not valid JSON; treating plans as unlimited")
        return {}
    return {str(k).lower(): int(v) for k, v in data.items() if isinstance(v, int) and v >= 0}


def allowance_for(entitlements: Entitlements) -> int | None:
    """The monthly credits of the tenant's plan, None = unlimited."""
    value = entitlements.values.get(ENTITLEMENT_KEY)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return _allowance_table().get(str(entitlements.tier).lower())


def _credits(job: SiteGenerationJob) -> dict[str, Any]:
    data = (job.request or {}).get("credits")
    return data if isinstance(data, dict) else {}


def _set_credits(job: SiteGenerationJob, **fields: Any) -> None:
    """Rewrite the job's credits entry. The JSON column is replaced, not mutated in place, so the
    change is seen by SQLAlchemy."""
    request = dict(job.request or {})
    request["credits"] = {**_credits(job), **fields, "unit_usd": unit_usd()}
    job.request = request


def snapshot(db: Session, tenant_id: UUID, entitlements: Entitlements | None = None) -> Snapshot:
    """The tenant's credits this month (the source for `GET /credits` and the `credits` event)."""
    entitlements = entitlements or get_entitlements_for_tenant_id(db, tenant_id)
    start, end = month_bounds()
    rows = db.execute(
        select(SiteGenerationJob).where(
            SiteGenerationJob.tenant_id == tenant_id,
            SiteGenerationJob.kind.in_(_CREDIT_KINDS),
            SiteGenerationJob.created_at >= start,
            SiteGenerationJob.created_at < end,
            SiteGenerationJob.status.in_(
                [SiteJobStatus.QUEUED, SiteJobStatus.RUNNING, SiteJobStatus.SUCCEEDED]
            ),
        )
    ).scalars()
    spent = reserved = 0
    for job in rows:
        held = _credits(job)
        if job.status == SiteJobStatus.SUCCEEDED:
            spent += int(held.get("spent") or 0)
        else:
            reserved += int(held.get("reserved") or 0)
    tier = entitlements.tier if entitlements is not None else "free"
    return Snapshot(
        allowance=allowance_for(entitlements) if entitlements is not None else None,
        spent=spent,
        reserved=reserved,
        resets_at=end,
        tier=tier,
        upgrade_tier=upgrade_tier_for(tier),
    )


def reserve_credits(
    db: Session, job: SiteGenerationJob, entitlements: Entitlements | None = None
) -> Snapshot:
    """Hold credits for `job`, or raise `CreditsExhausted`. Idempotent: a job that already holds a
    reservation keeps it. Runs under the tenant lock so two requests cannot both take the last credits.
    The caller commits."""
    if _credits(job).get("reserved") or _credits(job).get("spent"):
        return snapshot(db, job.tenant_id, entitlements)
    ledger.lock_tenant(db, job.tenant_id, "credits")
    entitlements = entitlements or get_entitlements_for_tenant_id(db, job.tenant_id)
    snap = snapshot(db, job.tenant_id, entitlements)
    amount = reserve_amount(job.kind)
    if snap.remaining is not None:
        if snap.remaining <= 0:
            raise CreditsExhausted(snap)
        amount = min(amount, snap.remaining)
    _set_credits(job, reserved=amount, spent=0)
    db.flush()
    return snapshot(db, job.tenant_id, entitlements)


def settle_credits(db: Session, job: SiteGenerationJob, usd: float) -> int:
    """The job succeeded: its reservation becomes what the work really cost. Returns the credits."""
    spent = credits_for_usd(usd)
    _set_credits(job, reserved=0, spent=spent)
    db.flush()
    return spent


def release_credits(db: Session, job: SiteGenerationJob) -> None:
    """The job failed, declined or was cancelled: the customer pays nothing."""
    if _credits(job):
        _set_credits(job, reserved=0, spent=0)
        db.flush()


def spend_guard(job: SiteGenerationJob, usd_so_far: Callable[[], float]) -> Callable[[], None]:
    """A `Run.guard`: stop before a model call when the job has already used up what it holds.

    With no reservation (an unlimited plan, or a job started without one) there is nothing to hold it to.
    """
    held = int(_credits(job).get("reserved") or 0)

    def guard() -> None:
        if held and credits_for_usd(usd_so_far()) >= held:
            raise CreditsRanOut(held)

    return guard


class CreditsRanOut(Exception):
    """The job used up the credits it held before it finished. The runner turns this into a failed,
    free job and a `credits_exhausted` error event (the next request is refused with the 402)."""

    def __init__(self, held: int) -> None:
        super().__init__(f"the job used its {held} reserved credits")
        self.held = held
