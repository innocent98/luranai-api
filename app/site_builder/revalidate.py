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
import contextlib
import re
import threading
from uuid import UUID, uuid4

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
    """Purges are on only when BOTH the renderer URL and the shared secret are configured."""
    return bool((settings.SITE_RENDERER_REVALIDATE_URL or "").strip()) and bool(
        settings.SITE_RENDERER_REVALIDATE_SECRET
    )


MAX_TOTAL_TAGS = 2000  # a sanity ceiling for one job (40 requests); beyond it the cut is logged


def clean_tags(tags: list[str]) -> list[str]:
    """Valid, de-duplicated tags (order kept). Not cut to 50: delivery sends them in chunks."""
    seen: dict[str, None] = {}
    for tag in tags:
        if TAG_RE.match(tag):
            seen[tag] = None
    out = list(seen)
    if len(out) > MAX_TOTAL_TAGS:
        logger.error("renderer purge cut from {} to {} tags", len(out), MAX_TOTAL_TAGS)
        out = out[:MAX_TOTAL_TAGS]
    return out


def chunks(tags: list[str], size: int = MAX_TAGS) -> list[list[str]]:
    """The contract takes 1 to 50 tags per request."""
    return [tags[i : i + size] for i in range(0, len(tags), size)]


ENQUEUE_TIMEOUT_S = 5.0  # a stuck Redis must not pile purges up on the dispatcher
MAX_PENDING = 1000  # purges waiting for the dispatcher; beyond this they are dropped and logged

_pool = None  # one arq connection pool, owned by the dispatcher thread's loop
_pool_lock: asyncio.Lock | None = None


async def _get_pool():
    """The shared pool, created once (a lock stops concurrent purges each opening their own)."""
    global _pool, _pool_lock
    if _pool is not None:
        return _pool
    if _pool_lock is None:
        _pool_lock = asyncio.Lock()
    async with _pool_lock:
        if _pool is None:
            from arq import create_pool
            from arq.connections import RedisSettings

            _pool = await create_pool(
                RedisSettings.from_dsn(settings.REDIS_URL),
                default_queue_name=settings.SITE_BUILDER_QUEUE_NAME,
            )
    return _pool


async def _enqueue(tags: list[str], tenant_ids: list[str], status_tenant_ids: list[str]) -> None:
    await asyncio.wait_for(
        _enqueue_once(tags, tenant_ids, status_tenant_ids), timeout=ENQUEUE_TIMEOUT_S
    )


async def _enqueue_once(
    tags: list[str], tenant_ids: list[str], status_tenant_ids: list[str]
) -> None:
    global _pool
    for attempt in (1, 2):
        pool = await _get_pool()
        try:
            # A fresh id every time: identical tags can mean a different state (publish, then
            # unpublish), so a purge must never be collapsed into an earlier one that already ran.
            await pool.enqueue_job(
                JOB_FUNCTION,
                tags,
                tenant_ids,
                status_tenant_ids,
                _queue_name=settings.SITE_BUILDER_QUEUE_NAME,
                _job_id=f"site-reval-{uuid4().hex}",
            )
            return
        except Exception:  # noqa: BLE001 - a stale connection: drop the pool and try once more
            _pool = None
            with contextlib.suppress(Exception):
                await pool.close()
            if attempt == 2:
                raise


_loop: asyncio.AbstractEventLoop | None = None
_loop_lock = threading.Lock()


def _dispatcher_loop() -> asyncio.AbstractEventLoop:
    """A private event loop on a daemon thread. Enqueueing from here means a commit never waits on
    Redis (the old inline enqueue blocked the committing thread, and on the API's event-loop thread
    it could not run at all) and a connection pool is shared instead of opened per purge."""
    global _loop
    with _loop_lock:
        if _loop is None or _loop.is_closed():
            loop = asyncio.new_event_loop()
            threading.Thread(
                target=loop.run_forever, name="site-purge-dispatcher", daemon=True
            ).start()
            _loop = loop
        return _loop


_pending = 0
_pending_lock = threading.Lock()


def _log_loss(future, tag_count: int) -> None:
    global _pending
    with _pending_lock:
        _pending = max(0, _pending - 1)
    exc = future.exception()
    if exc is not None:
        logger.error(
            "LOST a renderer purge ({} tags): {}; the renderer's 60 s cache will self-heal",
            tag_count,
            type(exc).__name__,
        )


def _run(tags: list[str], tenant_ids: list[str], status_tenant_ids: list[str]):
    """Hand the purge to the dispatcher thread and return at once (safe on any thread, including
    the event loop's). A failure is logged by a callback, never raised into the request."""
    global _pending
    with _pending_lock:
        if _pending >= MAX_PENDING:
            logger.error(
                "DROPPED a renderer purge ({} tags): {} are already waiting for Redis",
                len(tags),
                _pending,
            )
            return None
        _pending += 1
    future = asyncio.run_coroutine_threadsafe(
        _enqueue(tags, tenant_ids, status_tenant_ids), _dispatcher_loop()
    )
    future.add_done_callback(lambda f: _log_loss(f, len(tags)))
    return future


def notify(
    tags: list[str],
    tenant_ids: list[UUID] | None = None,
    status_tenant_ids: list[UUID] | None = None,
) -> None:
    """Queue a purge. Never raises.

    `tenant_ids`: purge `bound:` of each tenant's published sites (an offering changed).
    `status_tenant_ids`: purge `site:` and `bound:` of each tenant's published AND suspended sites
    (the tenant was suspended, restored or deactivated)."""
    tags = clean_tags(tags)
    tenants = [str(t) for t in (tenant_ids or [])]
    status_tenants = [str(t) for t in (status_tenant_ids or [])]
    if not enabled() or not (tags or tenants or status_tenants):
        return
    try:
        _run(tags, tenants, status_tenants)
    except Exception:  # noqa: BLE001 - a missed purge self-heals within 60 s
        logger.exception("could not queue a renderer purge for {} tags", len(tags))


def site_changed(
    db: Session, site_id: UUID, *, hosts: tuple[str, ...] = (), include_site_hosts: bool = True
) -> None:
    """Purge everything of one site, and `host:` tags for the given (old and new) hosts. Call it
    AFTER the transaction that changed the site has committed."""
    from app.db.models.site import Site
    from app.site_builder.addresses import alias_hosts
    from app.site_builder.hosts import site_hosts

    names = list(hosts)
    if include_site_hosts:
        site = db.get(Site, site_id)
        if site is not None:
            # The redirecting old addresses too: a publish, unpublish or takedown changes what they answer.
            names += [*site_hosts(db, site)[0], *alias_hosts(db, site)]
    notify([f"site:{site_id}", f"bound:{site_id}", *[f"host:{h}" for h in names]])


# --- data changes: any commit that touched a tenant's offerings purges its sites' `bound` ----------

_KEY = "site_bound_tenants"
_STATUS_KEY = "site_status_tenants"


def _watched_models() -> tuple[type, ...]:
    from app.db.models.offering import (
        Offering,
        OfferingImage,
        OfferingVariant,
        TenantOfferingsSettings,
    )

    return (Offering, OfferingImage, OfferingVariant, TenantOfferingsSettings)


def _after_flush(session: Session, _ctx) -> None:
    if not enabled():
        return
    from sqlalchemy import inspect

    from app.db.models.tenant import Tenant

    watched = _watched_models()
    touched = session.info.setdefault(_KEY, set())
    status_touched = session.info.setdefault(_STATUS_KEY, set())
    for obj in (*session.new, *session.dirty, *session.deleted):
        if isinstance(obj, watched) and getattr(obj, "tenant_id", None):
            touched.add(obj.tenant_id)
        elif isinstance(obj, Tenant) and obj in session.dirty:
            if inspect(obj).attrs.status.history.has_changes():
                status_touched.add(obj.id)


def _after_commit(session: Session) -> None:
    tenants = session.info.pop(_KEY, None)
    status_tenants = session.info.pop(_STATUS_KEY, None)
    if tenants or status_tenants:
        notify([], sorted(tenants or (), key=str), sorted(status_tenants or (), key=str))


def _after_rollback(session: Session) -> None:
    session.info.pop(_KEY, None)
    session.info.pop(_STATUS_KEY, None)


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


def tags_for_tenants(db: Session, tenant_ids: list[str], *, whole_site: bool = False) -> list[str]:
    """`bound:<siteId>` for every published site of the given tenants. With `whole_site` (a tenant
    status change): `site:` and `bound:` for every published or suspended site."""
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
    wanted = [SiteStatus.PUBLISHED, SiteStatus.SUSPENDED] if whole_site else [SiteStatus.PUBLISHED]
    rows = db.execute(
        select(Site.id).where(Site.tenant_id.in_(ids), Site.status.in_(wanted))
    ).scalars()
    out: list[str] = []
    for site_id in rows:
        out.append(f"bound:{site_id}")
        if whole_site:
            out.append(f"site:{site_id}")
    return out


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
