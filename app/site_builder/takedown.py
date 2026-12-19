"""Platform takedown of a site: suspend and unsuspend (a staff action, never the owner's).

A suspended site is not served (the public API answers `suspended`, reason `abuse`, and sends no
content), cannot be published, renamed or deleted by its owner, and its chat key is switched off. The
published pointer is kept, so lifting the suspension puts the site back exactly as it was. Both
directions are written to the audit log in the same transaction and purge the renderer's cache right
after the commit, so a takedown does not wait for the renderer's TTL.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.site import Site, SiteStatus
from app.services.enhanced_audit_service import EnhancedAuditService
from app.site_builder import revalidate
from app.site_builder.chatkey import set_chat_key_active
from app.site_builder.errors import SiteError, site_not_found

MAX_REASON = 240


def _site(db: Session, site_id: UUID) -> Site:
    site = db.execute(select(Site).where(Site.id == site_id).with_for_update()).scalar_one_or_none()
    if site is None:
        raise site_not_found()
    return site


def _clean_reason(reason: str | None) -> str:
    text = " ".join((reason or "").split())
    if not 3 <= len(text) <= MAX_REASON:
        raise SiteError(
            422,
            "reason_invalid",
            f"Give a reason of 3 to {MAX_REASON} characters for the audit log.",
        )
    return text


def _audit(db: Session, site: Site, action: str, admin_id: UUID, admin_email: str, reason: str):
    EnhancedAuditService(db).log_action(  # commits the site change and the audit row together
        action_type=action,
        performed_by_type="platform_admin",
        performed_by_id=admin_id,
        performed_by_name=admin_email,
        target_type="site",
        target_id=site.id,
        description=f"{action.replace('_', ' ')}: {site.slug}",
        severity="high",
        metadata={"reason": reason, "slug": site.slug},
        tenant_id=site.tenant_id,
    )


def suspend(
    db: Session, site_id: UUID, *, reason: str | None, admin_id: UUID, admin_email: str
) -> Site:
    reason = _clean_reason(reason)
    site = _site(db, site_id)
    if site.status == SiteStatus.SUSPENDED:
        raise SiteError(409, "already_suspended", "This site is already suspended.")
    site.status = SiteStatus.SUSPENDED
    site.suspended_at = datetime.now(UTC)
    site.suspended_reason = reason
    set_chat_key_active(db, site, False)
    db.flush()
    _audit(db, site, "site_suspended", admin_id, admin_email, reason)
    revalidate.site_changed(db, site.id)
    return site


def unsuspend(
    db: Session, site_id: UUID, *, reason: str | None, admin_id: UUID, admin_email: str
) -> Site:
    reason = _clean_reason(reason)
    site = _site(db, site_id)
    if site.status != SiteStatus.SUSPENDED:
        raise SiteError(409, "not_suspended", "This site is not suspended.")
    # The published pointer survived the suspension: a site that was live is live again.
    site.status = SiteStatus.PUBLISHED if site.published_version_id else SiteStatus.DRAFT
    site.suspended_at = None
    site.suspended_reason = None
    if site.status == SiteStatus.PUBLISHED:
        set_chat_key_active(db, site, True)
    db.flush()
    _audit(db, site, "site_unsuspended", admin_id, admin_email, reason)
    revalidate.site_changed(db, site.id)
    return site
