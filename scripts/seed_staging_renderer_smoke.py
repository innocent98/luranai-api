"""Seed the two sites the renderer's staging smoke test needs (luran-sites deploy/smoke-staging.sh).

  smoke-live        published, with an `enquiry` form: proves a site renders, a form post reaches this API, and which
                    client address the API saw.
  smoke-suspended   published then suspended for abuse: proves a takedown answers 410 and shows no tenant content.

Why a script and not the builder: the Site Builder stays OFF on staging (SITE_BUILDER_ENABLED=false) until the owner says
so, and the tenant API behind it answers 503. The renderer's read API (`/public/sites/*`) is deliberately NOT behind that
switch, so rows written here are served as they would be after a real publish. Nothing here switches the builder on.

Safe to repeat (idempotent) and refuses to run anywhere but ENVIRONMENT=staging (an allowlist):

  docker exec -i luran_staging_api python - < scripts/seed_staging_renderer_smoke.py

Prints names, slugs and hosts only. Creates one tenant (`staging_renderer_smoke`, no users, no billing) that nobody can sign in to.
"""

from __future__ import annotations

import copy
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

TENANT_NAME = "staging_renderer_smoke"
LIVE_SLUG = "smoke-live"
SUSPENDED_SLUG = "smoke-suspended"
SITE_NAME = "Luran staging smoke"  # the text deploy/smoke-staging.sh looks for in the page

# NOTE: no `form` section on the page. The renderer knows that section type, but the contract vendored in this repo does not yet (the
# spec gate would refuse it), and the smoke does not need it: a form post needs only the collection below, which `bound` serves.
# A complete, valid SiteSpec (contract v1) kept inline so the script runs from a bare image: the tests directory is not shipped.
# It is validated against the live contract by tests/site_builder/test_staging_smoke_seed.py.
BASE_SPEC: dict = {
    "schema_version": 1,
    "slug": LIVE_SLUG,
    "meta": {
        "name": SITE_NAME,
        "tagline": "A test site for the renderer's staging checks",
        "description": "This site exists only so Luran can test its website hosting. Nothing is sold here.",
        "locale": "en",
        "currency": "NGN",
    },
    "theme": {
        "style": "atelier",
        "fonts": "editorial-serif",
        "palette": {
            "primary": "#1e2b57",
            "accent": "#9c6b14",
            "background": "#f1f0ed",
            "surface": "#e4e2dc",
            "text": "#15171c",
            "muted": "#5d6068",
        },
        "radius": "sm",
        "density": "comfortable",
        "buttons": "solid",
        "motion": "subtle",
    },
    "nav": [{"label": "Home", "pageSlug": ""}],
    "contact": {"email": "smoke@luranai.com"},
    "chat": {"enabled": False},
    "commerce": {"checkout": False},
    "footer": {"showPoweredBy": True},
    "pages": [
        {
            "id": "home",
            "slug": "",
            "title": "Home",
            "description": "Renderer staging smoke site",
            "sections": [
                {
                    "id": "hero",
                    "tone": "default",
                    "type": "hero",
                    "variant": "split",
                    "heading": SITE_NAME,
                    "subheading": "If you can read this, hosting works.",
                },
            ],
        }
    ],
}


def build_spec(slug: str) -> dict:
    spec = copy.deepcopy(BASE_SPEC)
    spec["slug"] = slug
    return spec


def _refuse_unless_staging() -> None:
    """An ALLOWLIST: only ENVIRONMENT=staging, never "anything that is not production" (a mistyped or new environment name, or an
    unset one, must not be able to write smoke tenants into a real database)."""
    from app.core.config import settings

    env = (settings.ENVIRONMENT or "").strip().lower()
    if env != "staging":
        sys.exit(
            f"refusing to run: ENVIRONMENT is '{env or 'unset'}', this script runs on staging only (ENVIRONMENT=staging)"
        )
    base = (settings.SITES_BASE_DOMAIN or "").strip().lower()
    if not base:
        sys.exit(
            "refusing to run: SITES_BASE_DOMAIN is empty (the sites would have no public host)"
        )
    if base == "beyrictech.com" or base.endswith(".beyrictech.com"):
        sys.exit("refusing to run: beyrictech.com is never a tenant-sites domain")


def _ensure_tenant(db):
    from app.core.security import get_password_hash
    from app.db.models.tenant import Tenant, TenantStatus

    tenant = db.query(Tenant).filter(Tenant.name == TENANT_NAME).one_or_none()
    if tenant:
        return tenant
    tenant = Tenant(
        id=uuid4(),
        name=TENANT_NAME,
        display_name="Staging renderer smoke",
        public_slug="staging-renderer-smoke",
        status=TenantStatus.ACTIVE,
        api_key_hash=get_password_hash(
            f"{uuid4()}-never-used"
        ),  # random: nobody can authenticate with it
        subscription_tier="professional",
        subscription_status="active",
        billing_cycle="monthly",
        subscription_starts_at=datetime.now(UTC) - timedelta(days=1),
    )
    db.add(tenant)
    db.flush()
    return tenant


def _ensure_site(db, tenant, slug: str):
    """The site row, its first version, published. Direct writes on purpose: see the module docstring."""
    from sqlalchemy import select

    from app.db.models.site import Site, SiteStatus, VersionAuthor, VersionSource
    from app.site_builder.service import SiteService

    site = db.execute(select(Site).where(Site.slug == slug)).scalar_one_or_none()
    if site is not None and site.tenant_id != tenant.id:
        sys.exit(f"refusing to run: the address '{slug}' belongs to another tenant")
    if site is None:
        site = Site(tenant_id=tenant.id, name=SITE_NAME, slug=slug, status=SiteStatus.DRAFT)
        db.add(site)
        db.flush()
    if site.published_version_id is None:
        version = SiteService(db).create_version(
            tenant.id,
            site.id,
            build_spec(slug),
            author_type=VersionAuthor.SYSTEM,
            source=VersionSource.DIRECT,
            note="staging renderer smoke seed",
        )
        site.published_version_id = version.id
        site.status = SiteStatus.PUBLISHED
        site.published_at = datetime.now(UTC)
        db.flush()
    return site


def _ensure_form(db, tenant, site) -> None:
    from sqlalchemy import select

    from app.db.models.site_collection import SiteCollection
    from app.site_builder.collections import CollectionService

    exists = db.execute(
        select(SiteCollection).where(
            SiteCollection.site_id == site.id, SiteCollection.key == "enquiry"
        )
    ).scalar_one_or_none()
    if exists is None:
        CollectionService(db).create(tenant.id, site, {"template": "enquiry"})


def _ensure_suspended(db, site) -> None:
    from app.db.models.site import SiteStatus

    if site.status != SiteStatus.SUSPENDED:
        site.status = SiteStatus.SUSPENDED
        site.suspended_at = datetime.now(UTC)
        site.suspended_reason = "staging smoke: takedown path"
        db.flush()


def seed(db) -> dict[str, str]:
    """Create or confirm both sites. Returns {slug: state}. Commits nothing: the caller owns the transaction."""
    tenant = _ensure_tenant(db)
    live = _ensure_site(db, tenant, LIVE_SLUG)
    _ensure_form(db, tenant, live)
    susp = _ensure_site(db, tenant, SUSPENDED_SLUG)
    _ensure_suspended(db, susp)
    return {LIVE_SLUG: live.status.value, SUSPENDED_SLUG: susp.status.value}


def main() -> None:
    from app.core.config import settings
    from app.db.session import SessionLocal

    _refuse_unless_staging()
    db = SessionLocal()
    try:
        result = seed(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    base = settings.SITES_BASE_DOMAIN.strip().lower()
    for slug, state in result.items():
        print(f"{slug}: {state}  https://{slug}.{base}/")
    print(
        "Run the smoke test: SMOKE_SITES_DOMAIN="
        + base
        + " deploy/smoke-staging.sh   (in the luran-sites repo)"
    )


if __name__ == "__main__":  # also true for `python - < this file`
    main()
