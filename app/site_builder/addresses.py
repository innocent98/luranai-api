"""Changing a site's web address (its subdomain slug) at any time, and what happens to the old one.

The owner may rename a site's address whether or not it is published (docs/sop/site-builder-address-rename.md).
What keeps that safe:

* The NEW address passes exactly the checks of a new site (`slugs.allocate_slug`: format, length, reserved
  and brand words, uniqueness against live sites, retired holds AND redirecting old addresses).
* A PUBLISHED site's old address is kept as a redirect alias (`SiteSlugAlias`) for `SITE_ADDRESS_ALIAS_DAYS`
  days: the renderer answers it with a permanent redirect to the same path on the site's current address
  (`hosts.resolve_host` maps the old host to the site; the by-host body's `primaryHost` differs from `host`,
  which the renderer already redirects). While it lasts nobody else can claim it; only the SAME site may take it
  back. A draft's old address was never live, so it is freed at once (as before) and no redirect is made.
* Every rename is a row in the `SiteAddressChange` ledger (old, new, who, when) and counts toward
  `SITE_ADDRESS_CHANGES_PER_DAY` for a published site.
* A site keeps at most `SITE_ADDRESS_ALIASES_MAX` redirecting old addresses; the oldest is released first. The owner
  can release one earlier (`release`). After expiry the address is free for everyone.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from loguru import logger
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import Site, SiteAddressChange, SiteSlugAlias, SiteStatus
from app.site_builder import slugs
from app.site_builder.errors import SiteError
from app.site_builder.hosts import subdomain_host

RATE_WINDOW = timedelta(hours=24)


def _aware(moment: datetime) -> datetime:
    return (
        moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment
    )  # SQLite hands back naive


def alias_days() -> int:
    """How long an old address keeps redirecting (0 = it does not)."""
    return max(0, int(settings.SITE_ADDRESS_ALIAS_DAYS))


def active_aliases(db: Session, site: Site, now: datetime | None = None) -> list[SiteSlugAlias]:
    """The site's old addresses that still redirect, newest first."""
    now = now or datetime.now(UTC)
    rows = (
        db.execute(
            select(SiteSlugAlias)
            .where(SiteSlugAlias.site_id == site.id)
            .order_by(SiteSlugAlias.created_at.desc(), SiteSlugAlias.slug)
        )
        .scalars()
        .all()
    )
    return [r for r in rows if _aware(r.expires_at) > now]


def alias_hosts(db: Session, site: Site) -> list[str]:
    """The hosts of the site's old addresses (for cache purges: they are never "serving" hosts)."""
    return [h for a in active_aliases(db, site) if (h := subdomain_host(a.slug))]


def site_for_alias(db: Session, slug: str, now: datetime | None = None) -> Site | None:
    """The site whose old address `slug` still is, or None (never for an expired alias)."""
    now = now or datetime.now(UTC)
    row = db.execute(
        select(Site, SiteSlugAlias.expires_at)
        .join(SiteSlugAlias, SiteSlugAlias.site_id == Site.id)
        .where(SiteSlugAlias.slug == slug)
    ).first()
    if row is None or _aware(row.expires_at) <= now:
        return None
    return row.Site


def require_rate(db: Session, site: Site, now: datetime | None = None) -> None:
    """A published site may change its address `SITE_ADDRESS_CHANGES_PER_DAY` times in 24 hours: 429
    `slug_change_rate_limited` (with `retry_after_seconds`) past that."""
    limit = int(settings.SITE_ADDRESS_CHANGES_PER_DAY)
    if limit <= 0:
        return
    now = now or datetime.now(UTC)
    recent = (
        db.execute(
            select(SiteAddressChange.changed_at)
            .where(
                SiteAddressChange.site_id == site.id,
                SiteAddressChange.was_published.is_(True),
                SiteAddressChange.changed_at > now - RATE_WINDOW,
            )
            .order_by(SiteAddressChange.changed_at)
        )
        .scalars()
        .all()
    )
    if len(recent) < limit:
        return
    # The window frees a slot when the change that is `limit` places from the newest ages out.
    frees_at = _aware(recent[len(recent) - limit]) + RATE_WINDOW
    wait = max(1, int((frees_at - now).total_seconds()) + 1)
    raise SiteError(
        429,
        "slug_change_rate_limited",
        f"This address was changed {limit} times in the last 24 hours. Try again later.",
        headers={"Retry-After": str(wait)},
        retry_after_seconds=wait,
        limit=limit,
    )


def rename(
    db: Session,
    site: Site,
    new: str,
    *,
    changed_by: UUID | None = None,
    now: datetime | None = None,
) -> SiteSlugAlias | None:
    """Move `site` to the (already validated and free) address `new`; returns the alias made, if any.

    The caller has run `slugs.allocate_slug(..., site_id=site.id)` and holds the site row locked; a
    unique-index race on `sites.slug` surfaces as `IntegrityError` for the caller to turn into `slug_taken`.
    """
    now = now or datetime.now(UTC)
    old = site.slug
    keeps = site.published_at is not None and alias_days() > 0
    # The new address may be this site's own old alias, or a row left by an alias that has expired.
    db.execute(delete(SiteSlugAlias).where(SiteSlugAlias.slug == new))
    # This site's expired aliases are dead rows (ignored everywhere): drop them while the row is locked.
    # (a reported site's expired address is held for good first, never just dropped: see `slugs.is_taken`)
    reported = site.published_at is not None and slugs.address_locked(db, site)
    for gone in db.execute(
        select(SiteSlugAlias).where(
            SiteSlugAlias.site_id == site.id, SiteSlugAlias.expires_at <= now
        )
    ).scalars():
        if reported and not slugs._owned_by_another_site(db, gone.slug, site):
            slugs.hold(
                db, gone.slug, site.tenant_id, ever_published=True, until=None, reported=True
            )
        db.delete(gone)
    db.flush()
    site.slug = new
    db.flush()
    alias = None
    if reported:
        # A reported site's old address is never handed to anyone else (a clone under a new account would
        # inherit its traffic): the hold outlives the redirect, and staff lift it by clearing the flag.
        slugs.hold(db, old, site.tenant_id, ever_published=True, until=None, reported=True)
    if keeps:
        db.execute(delete(SiteSlugAlias).where(SiteSlugAlias.slug == old))  # a stale, expired row
        alias = SiteSlugAlias(
            slug=old,
            site_id=site.id,
            tenant_id=site.tenant_id,
            expires_at=now + timedelta(days=alias_days()),
        )
        db.add(alias)
        db.flush()
        _enforce_cap(db, site, now)
    db.add(
        SiteAddressChange(
            site_id=site.id,
            tenant_id=site.tenant_id,
            old_slug=old,
            new_slug=new,
            changed_by_user_id=changed_by,
            was_published=site.published_at is not None,
            changed_at=now,
        )
    )
    db.flush()
    logger.info(
        "site {} address changed {} -> {} (redirect kept: {})", site.id, old, new, alias is not None
    )
    return alias


def _enforce_cap(db: Session, site: Site, now: datetime) -> None:
    cap = max(1, int(settings.SITE_ADDRESS_ALIASES_MAX))
    # The row just made is newest by `created_at` only if the clock agrees, so rank by expiry (set at
    # creation from the same `now`): the soonest to expire is the oldest.
    rows = (
        db.execute(
            select(SiteSlugAlias)
            .where(SiteSlugAlias.site_id == site.id)
            .order_by(SiteSlugAlias.expires_at.desc(), SiteSlugAlias.slug)
        )
        .scalars()
        .all()
    )
    reported = slugs.address_locked(db, site) if len(rows) > cap else False
    for stale in rows[cap:]:
        if reported:
            slugs.hold(
                db, stale.slug, site.tenant_id, ever_published=True, until=None, reported=True
            )
        db.delete(stale)
    if len(rows) > cap:
        db.flush()


def release(db: Session, site: Site, slug: str) -> None:
    """The owner lets one old address go: it stops redirecting and is free for anybody. 404
    `alias_not_found` when it is not one of this site's redirecting addresses."""
    slug = (slug or "").strip().lower()
    if site.status == SiteStatus.SUSPENDED:
        raise SiteError(409, "site_suspended", "This site is suspended.")
    row = db.execute(
        select(SiteSlugAlias).where(SiteSlugAlias.slug == slug, SiteSlugAlias.site_id == site.id)
    ).scalar_one_or_none()
    if row is None:
        raise SiteError(404, "alias_not_found", "That is not one of this site's old addresses.")
    if slugs.address_locked(db, site):  # freed to nobody: see `rename`
        slugs.hold(db, slug, site.tenant_id, ever_published=True, until=None, reported=True)
    db.delete(row)
    db.flush()


def alias_dict(alias: SiteSlugAlias) -> dict:
    host = subdomain_host(alias.slug)
    return {
        "slug": alias.slug,
        "url": f"https://{host}" if host else None,
        "expires_at": _aware(alias.expires_at).isoformat(),
    }
