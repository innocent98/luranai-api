"""The secure address of a site: a second host that carries only Luran-written pages (checkout).

Two shapes, and nothing else:

* `<slug>--secure.<SITES_BASE_DOMAIN>`: every site has it, under the platform's wildcard certificate.
  No slug can contain `--` (`slugs.validate_slug`), so it can never be another site's address.
* `secure.<domain>`: beside an ACTIVE custom domain (`domain_policy.secure_hostname`).

Two ACTIVE domains can share one secure name (`shop.example` and `www.shop.example`). The bare domain
has it: the `secure.` record lives in its zone, while `www.` can be delegated to somebody else.
`resolve_secure_host` is the only place a secure host is mapped to a site; checkout, the certificate
list and the URL a cart is sent to all go through it, so they cannot disagree.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.site import DomainStatus, Site, SiteDomain
from app.site_builder.domain_policy import SECURE_LABEL, secure_hostname
from app.site_builder.hosts import _slug_of, base_domain, on_platform_domain, site_hosts

PLATFORM_SUFFIX = f"--{SECURE_LABEL}"


def platform_secure_host(site: Site) -> str | None:
    base = base_domain()
    return f"{site.slug}{PLATFORM_SUFFIX}.{base}" if base else None


def secure_domain(db: Session, host: str) -> SiteDomain | None:
    """The ACTIVE custom domain whose secure name `host` is, or None."""
    label, _, rest = host.partition(".")
    if label != SECURE_LABEL or not rest or on_platform_domain(host):
        return None
    rows = db.execute(
        select(SiteDomain).where(
            SiteDomain.hostname.in_((rest, f"www.{rest}")),
            SiteDomain.status == DomainStatus.ACTIVE,
        )
    ).scalars()
    owners = [row for row in rows if secure_hostname(row.hostname) == host]
    return min(owners, key=lambda row: row.hostname != rest, default=None)


def resolve_secure_host(db: Session, host: str) -> Site | None:
    """The site a normalised secure host belongs to, or None. Never filters by status: the caller
    decides what an unpublished or suspended site does."""
    if on_platform_domain(host):
        label = _slug_of(host)
        if label is None or not label.endswith(PLATFORM_SUFFIX):
            return None
        slug = label.removesuffix(PLATFORM_SUFFIX)
        return db.execute(select(Site).where(Site.slug == slug)).scalar_one_or_none()
    domain = secure_domain(db, host)
    return db.get(Site, domain.site_id) if domain is not None else None


def checkout_host(db: Session, site: Site) -> str | None:
    """Where the site's buyers check out: `secure.` beside its main custom domain once that record
    is seen AND serving a certificate, else the platform secure host, which always works."""
    primary = site_hosts(db, site)[1]
    row = db.execute(
        select(SiteDomain).where(
            SiteDomain.site_id == site.id,
            SiteDomain.hostname == primary,
            SiteDomain.status == DomainStatus.ACTIVE,
        )
    ).scalar_one_or_none()
    if row is not None:
        report = row.dns_report or {}
        if report.get("secure") == "ok" and report.get("secure_tls") == "ok":
            host = secure_hostname(row.hostname)
            owner = secure_domain(db, host)
            if owner is not None and owner.site_id == site.id:
                return host
    return platform_secure_host(site)
