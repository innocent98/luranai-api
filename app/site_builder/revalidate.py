"""Purging the renderer's cache (public-api.md section 3).

The renderer caches each host's by-host answer for at most 60 s. When something it renders changes
the API tells it so, with `POST <renderer>/api/revalidate` `{"tags": [...]}` and
`Authorization: Bearer <secret>`:

* `site:<siteId>`   publish, unpublish, rollback, suspend, unsuspend, slug or domain change, delete,
                    plan lapse (a site going offline or coming back);
* `bound:<siteId>`  an offering (price, availability, photo, the catalogue switch) changed;
* `host:<host>`     a host stopped or started pointing at a site (send the OLD and the NEW one).

Delivery is a job on the Site Builder queue: it retries with backoff for about 5 minutes on a
non-2xx answer and then logs a failure; a missed purge self-heals through the renderer's TTL. Nothing
here can fail the request that caused it: every error is logged and swallowed. Calls are skipped
when `SITE_RENDERER_REVALIDATE_URL` is empty (local development, tests).
"""

from __future__ import annotations

import asyncio
import re
from uuid import UUID, uuid4

import anyio
from loguru import logger
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.config import settings

JOB_FUNCTION = "deliver_site_revalidation"
MAX_TAGS = 50
# Seconds to wait before attempt 2, 3, ...: about 5 minutes in all.
BACKOFF = (5, 15, 45, 90, 150)
TAG_RE = re.compile(r"^(?:(?:site|bound):[A-Za-z0-9_-]{1,64}|host:[a-z0-9.-]{1,253})$")


def enabled() -> bool:
    return bool((settings.SITE_RENDERER_REVALIDATE_URL or "").strip())


def clean_tags(tags: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for tag in tags:
        if TAG_RE.match(tag):
            seen[tag] = None
    return list(seen)[:MAX_TAGS]


async def _enqueue(tags: list[str], tenant_ids: list[str]) -> None:
    from arq import create_pool
    from arq.connections import RedisSettings

    redis = await create_pool(
        RedisSettings.from_dsn(settings.REDIS_URL),
        default_queue_name=settings.SITE_BUILDER_QUEUE_NAME,
    )
    try:
        # A fresh id every time: identical tags can mean a different state (publish, then
        # unpublish), so a purge must never be collapsed into an earlier one that already ran.
        await redis.enqueue_job(
            JOB_FUNCTION,
            tags,
            tenant_ids,
            _queue_name=settings.SITE_BUILDER_QUEUE_NAME,
            _job_id=f"site-reval-{uuid4().hex}",
        )
    finally:
        await redis.close()


def _run(tags: list[str], tenant_ids: list[str]) -> None:
    """Enqueue from sync code: inside an AnyIO worker thread (an endpoint) or a plain thread."""
    try:
        anyio.from_thread.run(_enqueue, tags, tenant_ids)
    except RuntimeError:
        asyncio.run(_enqueue(tags, tenant_ids))


def notify(tags: list[str], tenant_ids: list[UUID] | None = None) -> None:
    """Queue a purge. Never raises."""
    tags = clean_tags(tags)
    tenants = [str(t) for t in (tenant_ids or [])]
    if not enabled() or not (tags or tenants):
        return
    try:
        _run(tags, tenants)
    except Exception:  # noqa: BLE001 - a missed purge self-heals within 60 s
        logger.exception("could not queue a renderer purge for {} tags", len(tags))


def site_changed(
    db: Session, site_id: UUID, *, hosts: tuple[str, ...] = (), include_site_hosts: bool = True
) -> None:
    """Purge everything of one site, and `host:` tags for the given (old and new) hosts. Call it
    AFTER the transaction that changed the site has committed."""
    from app.db.models.site import Site
    from app.site_builder.hosts import site_hosts

    names = list(hosts)
    if include_site_hosts:
        site = db.get(Site, site_id)
        if site is not None:
            names += site_hosts(db, site)[0]
    notify([f"site:{site_id}", f"bound:{site_id}", *[f"host:{h}" for h in names]])


# --- data changes: any commit that touched a tenant's offerings purges its sites' `bound` ----------

_KEY = "site_bound_tenants"


def _watched_models() -> tuple[type, ...]:
    from app.db.models.offering import Offering, OfferingImage, TenantOfferingsSettings

    return (Offering, OfferingImage, TenantOfferingsSettings)


def _after_flush(session: Session, _ctx) -> None:
    if not enabled():
        return
    watched = _watched_models()
    touched = session.info.setdefault(_KEY, set())
    for obj in (*session.new, *session.dirty, *session.deleted):
        if isinstance(obj, watched) and getattr(obj, "tenant_id", None):
            touched.add(obj.tenant_id)


def _after_commit(session: Session) -> None:
    tenants = session.info.pop(_KEY, None)
    if tenants:
        notify([], sorted(tenants, key=str))


def _after_rollback(session: Session) -> None:
    session.info.pop(_KEY, None)


_installed = False


def install_listeners() -> None:
    """Hook every Session so a committed offering change purges the right sites. Idempotent."""
    global _installed
    if _installed:
        return
    event.listen(Session, "after_flush", _after_flush)
    event.listen(Session, "after_commit", _after_commit)
    event.listen(Session, "after_soft_rollback", lambda s, _t: _after_rollback(s))
    _installed = True


# --- delivery (runs in the Site Builder worker) -------------------------------------------------------


def tags_for_tenants(db: Session, tenant_ids: list[str]) -> list[str]:
    """`bound:<siteId>` for every published site of the given tenants."""
    from sqlalchemy import select

    from app.db.models.site import Site, SiteStatus

    ids = []
    for raw in tenant_ids:
        try:
            ids.append(UUID(raw))
        except ValueError:
            continue
    if not ids:
        return []
    rows = db.execute(
        select(Site.id).where(Site.tenant_id.in_(ids), Site.status == SiteStatus.PUBLISHED)
    ).scalars()
    return [f"bound:{site_id}" for site_id in rows]


async def post_tags(tags: list[str]) -> tuple[bool, int | None]:
    """POST the tags to the renderer. Returns (delivered, http status or None)."""
    import httpx

    url = settings.SITE_RENDERER_REVALIDATE_URL.strip()
    secret = settings.SITE_RENDERER_REVALIDATE_SECRET
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            resp = await client.post(
                url,
                json={"tags": tags},
                headers={"Authorization": f"Bearer {secret}"},
            )
    except httpx.HTTPError as exc:
        logger.warning("renderer purge failed to connect: {}", type(exc).__name__)
        return False, None
    return 200 <= resp.status_code < 300, resp.status_code
