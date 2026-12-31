"""Hostnames: normalising what the renderer sends, and which hosts serve which site.

A site is reachable on its platform subdomain (`<slug>.<SITES_BASE_DOMAIN>`, always, once published)
and on every ACTIVE custom domain row. A renamed published site's OLD subdomain also resolves to it (for
`SITE_ADDRESS_ALIAS_DAYS`), but only to be redirected: it is never one of `site_hosts` (those serve). `normalise_host` is the one place a host from outside is
parsed: the renderer normalises first and this normalises again, so a host that gets past it is a
plain lowercase DNS name (IDN as punycode) of valid labels, never an address, a port or a path.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from uuid import UUID

import idna
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import DomainStatus, Site, SiteDomain, SiteRetiredDomain

_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_NUMERIC_TLD = re.compile(r"^[0-9]+$")


_IDNA_DEVIATIONS = frozenset("\u00df\u03c2\u200c\u200d")  # ß ς and the zero-width (non-)joiners


def normalise_host(raw: str | None) -> str | None:
    """A valid lowercase hostname (punycode for IDN), or None when `raw` is not a hostname."""
    if not raw or not isinstance(raw, str) or len(raw) > 300:
        return None
    host = raw.strip().lower().rstrip(".")
    if not host or any(ch in host for ch in ":/?#@\\ \t\r\n%[]"):
        return None  # a port, a path, a userinfo, an IPv6 literal or whitespace is never a host
    if not host.isascii():
        # IDNA 2008 with UTS #46 mapping, non-transitional: what browsers send. (The `idna` codec in
        # the standard library is IDNA 2003, which turns "faß.de" into "fass.de", a different name
        # from the "xn--fa-hia.de" a browser asks for.) The deviation characters, which the two
        # standards treat differently, are refused outright.
        if any(ch in _IDNA_DEVIATIONS for ch in host):
            return None
        try:
            host = idna.encode(host, uts46=True, transitional=False).decode("ascii")
        except (idna.IDNAError, UnicodeError):
            return None
    if len(host) > 253 or "." not in host:
        return None
    labels = host.split(".")
    if not all(_LABEL.match(label) for label in labels):
        return None
    if _NUMERIC_TLD.match(labels[-1]):
        return None  # an IPv4 address (or something shaped like one) is not a site host
    return host


def base_domain() -> str:
    return (settings.SITES_BASE_DOMAIN or "").strip().strip(".").lower()


def subdomain_host(slug: str) -> str | None:
    base = base_domain()
    return f"{slug}.{base}" if base else None


def on_platform_domain(host: str) -> bool:
    """Is `host` the sites domain itself or anything under it? Those hosts belong to the platform
    (subdomains map to sites by slug) and must never be claimed as a tenant's custom domain."""
    base = base_domain()
    return bool(base) and (host == base or host.endswith("." + base))


def hold_blocks(hold: SiteRetiredDomain, tenant_id: UUID, now: datetime) -> bool:
    """Does the hold on a retired domain keep it from `tenant_id`? An abuse hold keeps it from
    everyone; any other from everyone but the former tenant, until `reserved_until` (None = for good).
    """
    until = hold.reserved_until
    if until is not None and until.tzinfo is None:
        until = until.replace(tzinfo=UTC)
    return hold.abuse_hold or (
        hold.former_tenant_id != tenant_id and (until is None or until > now)
    )


def custom_domain_error(raw: str | None) -> str | None:
    """Why `raw` cannot be registered as a custom domain, or None when it can. The minimum every
    claim must pass; `domain_policy.clean` (which the domain endpoints call) adds the rest. Without
    this a tenant could register `victim.<SITES_BASE_DOMAIN>` and `resolve_host` would serve their
    site there instead of the victim's (custom domains are checked before slugs)."""
    host = normalise_host(raw)
    if host is None:
        return "That is not a valid domain name."
    if on_platform_domain(host):
        return "That domain belongs to the platform."
    return None


def _slug_of(host: str) -> str | None:
    """`<slug>` when `host` is exactly one label under the sites domain, else None."""
    base = base_domain()
    if not base or not host.endswith("." + base):
        return None
    label = host[: -(len(base) + 1)]
    return label if label and "." not in label else None


def resolve_host(db: Session, host: str) -> Site | None:
    """The site a normalised host points at, or None. Never filters by status: the caller decides
    what an unpublished or suspended site shows."""
    domain = (
        None
        if on_platform_domain(host)  # defence in depth: a custom-domain row can never shadow a slug
        else db.execute(
            select(SiteDomain).where(
                SiteDomain.hostname == host, SiteDomain.status == DomainStatus.ACTIVE
            )
        ).scalar_one_or_none()
    )
    if domain is not None:
        return db.get(Site, domain.site_id)
    slug = _slug_of(host)
    if slug is None:
        return None
    site = db.execute(select(Site).where(Site.slug == slug)).scalar_one_or_none()
    if site is not None:
        return site
    # A renamed published site's old address: it resolves to the site, and the by-host body's
    # `primaryHost` (the current address) differs from `host`, which the renderer answers with a 308.
    from app.site_builder.addresses import site_for_alias  # addresses imports this module

    return site_for_alias(db, slug)


def site_hosts(db: Session, site: Site) -> tuple[list[str], str | None]:
    """Every host that serves the site, and the canonical one (an active primary custom domain,
    else the platform subdomain). Custom domains first-listed order is stable (by hostname)."""
    rows = (
        db.execute(
            select(SiteDomain)
            .where(SiteDomain.site_id == site.id, SiteDomain.status == DomainStatus.ACTIVE)
            .order_by(SiteDomain.hostname)
        )
        .scalars()
        .all()
    )
    sub = subdomain_host(site.slug)
    rows = [r for r in rows if not on_platform_domain(r.hostname)]
    hosts = ([sub] if sub else []) + [r.hostname for r in rows if r.hostname != sub]
    primary = next((r.hostname for r in rows if r.is_primary), None) or sub
    return hosts, primary
