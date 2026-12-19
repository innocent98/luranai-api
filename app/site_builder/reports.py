"""Abuse reports ("Report this site"): the public form, and the staff queue.

A visitor files a report from the page the "Report this site" link opens. Nothing is revealed back:
every well-formed report is answered the same way, whether or not the site exists, so the form
cannot be used to find out which addresses are taken. A report never takes a site down by itself
(anyone could grief a competitor); staff read the queue and use the existing takedown. Per visitor
address and per site there are caps, a honeypot field, and the same visitor reporting the same site
twice inside a day is stored once.

The visitor's address is only kept as a keyed hash; no e-mail or name is collected.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import ReportReason, ReportStatus, Site, SiteReport
from app.site_builder.errors import SiteError
from app.site_builder.hosts import normalise_host, resolve_host

MAX_DETAILS = 1000


def reporter_hash(ip: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(), b"report-ip:" + ip.encode(), hashlib.sha256
    ).hexdigest()


def find_site(db: Session, target: str) -> Site | None:
    """The site a reporter means: a full address (`https://x.sites.example/page`, `x.sites.example`)
    or just the site's address name."""
    raw = (target or "").strip()
    host = normalise_host(raw.split("//", 1)[-1].split("/", 1)[0].split("?", 1)[0]) if raw else None
    if host:
        site = resolve_host(db, host)
        if site is not None:
            return site
    slug = raw.lower()
    if slug and "." not in slug and "/" not in slug:
        return db.execute(select(Site).where(Site.slug == slug)).scalar_one_or_none()
    return None


def file_report(
    db: Session, *, target: str, reason: ReportReason, details: str | None, ip: str
) -> bool:
    """Store a report. False when it was not stored (unknown site, a repeat from the same visitor):
    the caller answers the same either way."""
    site = find_site(db, target)
    if site is None:
        return False
    ip_hash = reporter_hash(ip)
    since = datetime.now(UTC) - timedelta(days=1)
    again = db.execute(
        select(func.count())
        .select_from(SiteReport)
        .where(
            SiteReport.site_id == site.id,
            SiteReport.reporter_ip_hash == ip_hash,
            SiteReport.created_at >= since,
        )
    ).scalar_one()
    if again:
        return False
    text = " ".join((details or "").split())[:MAX_DETAILS] or None
    db.add(
        SiteReport(
            site_id=site.id,
            tenant_id=site.tenant_id,
            reason=reason,
            details=text,
            reporter_ip_hash=ip_hash,
        )
    )
    db.flush()
    return True


def _view(r: SiteReport, site: Site | None) -> dict:
    return {
        "id": str(r.id),
        "site_id": str(r.site_id),
        "tenant_id": str(r.tenant_id),
        "slug": site.slug if site else None,
        "site_status": site.status.value if site else None,
        "reason": r.reason.value,
        "details": r.details,
        "status": r.status.value,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "handled_at": r.handled_at.isoformat() if r.handled_at else None,
        "resolution_note": r.resolution_note,
    }


def list_reports(
    db: Session, *, status: ReportStatus | None, limit: int, offset: int
) -> tuple[list[dict], int]:
    query = select(SiteReport)
    count = select(func.count()).select_from(SiteReport)
    if status is not None:
        query = query.where(SiteReport.status == status)
        count = count.where(SiteReport.status == status)
    rows = (
        db.execute(
            query.order_by(SiteReport.created_at.desc(), SiteReport.id).limit(limit).offset(offset)
        )
        .scalars()
        .all()
    )
    sites = (
        {
            s.id: s
            for s in db.execute(
                select(Site).where(Site.id.in_({r.site_id for r in rows}))
            ).scalars()
        }
        if rows
        else {}
    )
    return [_view(r, sites.get(r.site_id)) for r in rows], db.execute(count).scalar_one()


def resolve(
    db: Session, report_id: UUID, *, action: ReportStatus, note: str | None, admin_id: UUID
) -> dict:
    if action == ReportStatus.OPEN:
        raise SiteError(422, "invalid_resolution", "Resolve a report as dismissed or actioned.")
    report = db.execute(
        select(SiteReport).where(SiteReport.id == report_id).with_for_update()
    ).scalar_one_or_none()
    if report is None:
        raise SiteError(404, "report_not_found", "Report not found")
    if report.status != ReportStatus.OPEN:
        raise SiteError(409, "already_resolved", "This report was already handled.")
    report.status = action
    report.handled_by_admin_id = admin_id
    report.handled_at = datetime.now(UTC)
    report.resolution_note = " ".join((note or "").split())[:500] or None
    db.flush()
    return _view(report, db.get(Site, report.site_id))
