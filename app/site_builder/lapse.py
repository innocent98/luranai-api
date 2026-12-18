"""The plan-lapse grace rule.

A tenant that loses the right to publish (`site_publish`: the plan no longer includes it, the trial
ended, the subscription is cancelled or past due) keeps its published sites online for
`SITE_PLAN_GRACE_DAYS` (14). After that the public API reports the site as suspended with reason
`plan_lapsed` (the renderer answers 503 "temporarily unavailable"). Nothing is deleted: when the
plan comes back the site is simply live again, immediately on the next request.

Two parts, kept deliberately small:

* `view` is the READ-TIME answer used by the public API. It asks the entitlement resolver live
  (so an upgrade restores the site at once) and uses the stored grace clock `sites.plan_lapsed_at`.
* `sweep` (a worker cron, every 10 minutes) keeps that clock: it stamps `plan_lapsed_at` the first
  time it sees a published site without the right, clears it when the right returns, and purges the
  renderer's cache when a site crosses into or out of the offline state. A missed sweep delays the
  start of the clock; it never takes a site offline early.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import Site, SiteStatus
from app.services.entitlements import get_entitlements_for_tenant_id

FEATURE = "site_publish"


def grace() -> timedelta:
    return timedelta(days=max(0, settings.SITE_PLAN_GRACE_DAYS))


def tenant_may_publish(db: Session, tenant_id: UUID) -> bool:
    entitlements = get_entitlements_for_tenant_id(db, tenant_id)
    return entitlements is not None and entitlements.enabled(FEATURE)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


@dataclass(frozen=True)
class Lapse:
    lapsed: bool  # the tenant has lost the right to publish right now
    since: datetime | None  # when the grace clock started (None until the sweep has seen it)
    offline_at: datetime | None  # when the site goes offline (since + grace)
    offline: bool  # the grace period is over


OK = Lapse(False, None, None, False)


def view(site: Site, may_publish: bool, now: datetime | None = None) -> Lapse:
    """Where a site stands, given a live answer to "may this tenant publish?"."""
    if may_publish:
        return OK
    now = now or datetime.now(UTC)
    since = _aware(site.plan_lapsed_at)
    if since is None:
        return Lapse(True, None, None, False)
    offline_at = since + grace()
    return Lapse(True, since, offline_at, now >= offline_at)


def start_clock_if_needed(db: Session, site: Site, may_publish: bool, now: datetime) -> None:
    """Read-time safety net: a published site whose tenant may not publish gets its grace clock
    stamped the first time anything reads it, so a site the sweep has not reached yet (or a sweep
    that is down) cannot stay online past the grace period."""
    if may_publish or site.status != SiteStatus.PUBLISHED or site.plan_lapsed_at is not None:
        return
    site.plan_lapsed_at = now
    try:
        db.commit()
    except Exception:  # noqa: BLE001 - a read must not fail because the stamp could not be saved
        db.rollback()
        logger.exception("could not stamp the plan-lapse clock of site {}", site.id)


def stored_view(site: Site, now: datetime | None = None) -> Lapse:
    """The same from the stored clock only (for the tenant's own site payload, no entitlement call)."""
    since = _aware(site.plan_lapsed_at)
    if since is None:
        return OK
    now = now or datetime.now(UTC)
    offline_at = since + grace()
    return Lapse(True, since, offline_at, now >= offline_at)


def sweep(db: Session, now: datetime | None = None, batch: int = 500) -> dict[str, int]:
    """Maintain the grace clocks of every published site. Returns counts for the log."""
    from app.site_builder import revalidate

    now = now or datetime.now(UTC)
    counts = {"checked": 0, "started": 0, "cleared": 0, "offline": 0}
    allowed: dict[UUID, bool] = {}
    after: UUID | None = None
    while (
        True
    ):  # keyset pages (id > last seen): every published site is visited, whatever the count
        query = (
            select(Site).where(Site.status == SiteStatus.PUBLISHED).order_by(Site.id).limit(batch)
        )
        if after is not None:
            query = query.where(Site.id > after)
        sites = db.execute(query).scalars().all()
        if not sites:
            break
        after = sites[-1].id
        purge: list[UUID] = []
        for site in sites:
            counts["checked"] += 1
            ok = allowed.setdefault(site.tenant_id, tenant_may_publish(db, site.tenant_id))
            if ok:
                if site.plan_lapsed_at is not None or site.plan_offline_notified_at is not None:
                    if site.plan_offline_notified_at is not None:
                        purge.append(site.id)
                    site.plan_lapsed_at = None
                    site.plan_offline_notified_at = None
                    counts["cleared"] += 1
                continue
            if site.plan_lapsed_at is None:
                site.plan_lapsed_at = now
                counts["started"] += 1
            elif (
                site.plan_offline_notified_at is None
                and now >= _aware(site.plan_lapsed_at) + grace()
            ):
                site.plan_offline_notified_at = now
                counts["offline"] += 1
                purge.append(site.id)
        db.commit()  # per page: a failure later keeps what earlier pages did
        for site_id in purge:
            revalidate.site_changed(db, site_id)
    if counts["started"] or counts["cleared"] or counts["offline"]:
        logger.info("site plan-lapse sweep: {}", counts)
    return counts
