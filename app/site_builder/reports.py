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
import ipaddress
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import ReportReason, ReportStatus, Site, SiteReport, SiteStatus
from app.services.enhanced_audit_service import EnhancedAuditService
from app.site_builder.errors import SiteError
from app.site_builder.hosts import normalise_host, resolve_host
from app.site_builder.secure_hosts import resolve_secure_host

MAX_DETAILS = 1000


def visitor_key(ip: str) -> str:
    """What identifies a reporter: an IPv4 address, or an IPv6 /64 (one home or phone network owns
    billions of addresses inside it, so keying on the full address would let one person file
    unlimited "distinct" reports and burn a site's allowance)."""
    ip = (ip or "").split("%", 1)[
        0
    ]  # an IPv6 scope suffix ("fe80::1%eth0") is not part of the address
    try:
        addr = ipaddress.ip_address(ip)
        if isinstance(addr, ipaddress.IPv6Address):
            if addr.ipv4_mapped is not None:
                return str(addr.ipv4_mapped)
            return str(ipaddress.ip_network(f"{addr}/64", strict=False))
        return str(addr)
    except ValueError:
        return ip


def reporter_hash(ip: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(), b"report-ip:" + visitor_key(ip).encode(), hashlib.sha256
    ).hexdigest()


def find_site(db: Session, target: str) -> Site | None:
    """The site a reporter means: a full address (`https://x.sites.example/page`, `x.sites.example`)
    or just the site's address name."""
    raw = (target or "").strip()
    host = normalise_host(raw.split("//", 1)[-1].split("/", 1)[0].split("?", 1)[0]) if raw else None
    if host:
        site = resolve_host(db, host) or resolve_secure_host(db, host)
        if site is not None:
            return site
    slug = raw.lower()
    if slug and "." not in slug and "/" not in slug:
        return db.execute(select(Site).where(Site.slug == slug)).scalar_one_or_none()
    return None


def already_reported(db: Session, site: Site, ip_hash: str) -> bool:
    """The same visitor reported the same site in the last day (a repeat is not stored, and must not
    use up the site's daily allowance of reports)."""
    since = datetime.now(UTC) - timedelta(days=1)
    return bool(
        db.execute(
            select(func.count())
            .select_from(SiteReport)
            .where(
                SiteReport.site_id == site.id,
                SiteReport.reporter_ip_hash == ip_hash,
                SiteReport.created_at >= since,
            )
        ).scalar_one()
    )


def add_report(
    db: Session, site: Site, *, reason: ReportReason, details: str | None, ip_hash: str
) -> None:
    text = " ".join((details or "").split())[:MAX_DETAILS] or None
    db.add(
        SiteReport(
            site_id=site.id,
            site_slug=site.slug,
            tenant_id=site.tenant_id,
            reason=reason,
            details=text,
            reporter_ip_hash=ip_hash,
        )
    )
    db.flush()


def note_overflow(db: Session, site: Site) -> None:
    """A report arrived past the site's daily allowance: it is not stored, but the site's newest open
    report counts it (`overflow_count`), so staff see the queue understates the volume. If every
    report of the site is already handled, one open report is created to carry the count. A
    transaction-scoped advisory lock per site makes two concurrent overflows share that one report
    instead of each creating one."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"site-report-overflow:{site.id}"},
        )
    newest = db.execute(
        select(SiteReport.id)
        .where(SiteReport.site_id == site.id, SiteReport.status == ReportStatus.OPEN)
        .order_by(SiteReport.created_at.desc(), SiteReport.id)
        .limit(1)
    ).scalar_one_or_none()
    if newest is None:
        db.add(
            SiteReport(
                site_id=site.id,
                site_slug=site.slug,
                tenant_id=site.tenant_id,
                reason=ReportReason.OTHER,
                details="Reports past the site's daily allowance (none stored).",
                overflow_count=1,
            )
        )
    else:
        db.execute(
            update(SiteReport)
            .where(SiteReport.id == newest)
            .values(overflow_count=SiteReport.overflow_count + 1)
        )
    db.flush()


def _view(r: SiteReport, site: Site | None) -> dict:
    return {
        "id": str(r.id),
        "site_id": str(r.site_id) if r.site_id else None,  # None once the site was deleted
        "tenant_id": str(r.tenant_id),
        "slug": site.slug if site else r.site_slug,
        "site_status": site.status.value if site else "deleted",
        "reason": r.reason.value,
        "details": r.details,
        "status": r.status.value,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "handled_at": r.handled_at.isoformat() if r.handled_at else None,
        "resolution_note": r.resolution_note,
        "overflow_count": r.overflow_count,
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
                select(Site).where(Site.id.in_({r.site_id for r in rows if r.site_id}))
            ).scalars()
        }
        if rows
        else {}
    )
    return [_view(r, sites.get(r.site_id)) for r in rows], db.execute(count).scalar_one()


def resolve(
    db: Session,
    report_id: UUID,
    *,
    action: ReportStatus,
    note: str | None,
    admin_id: UUID,
    admin_email: str | None = None,
) -> dict:
    """Close a report. `actioned` means the site was dealt with: it must be suspended (or gone), or
    the note must say why not (a fix the owner made, a warning given). Every resolution is written to
    the audit log, as a takedown is."""
    if action == ReportStatus.OPEN:
        raise SiteError(422, "invalid_resolution", "Resolve a report as dismissed or actioned.")
    report = db.execute(
        select(SiteReport).where(SiteReport.id == report_id).with_for_update()
    ).scalar_one_or_none()
    if report is None:
        raise SiteError(404, "report_not_found", "Report not found")
    if report.status != ReportStatus.OPEN:
        raise SiteError(409, "already_resolved", "This report was already handled.")
    site = db.get(Site, report.site_id) if report.site_id else None
    clean_note = " ".join((note or "").split())[:500] or None
    site_status = site.status.value if site else "deleted"
    if action == ReportStatus.ACTIONED and site is not None and site.status != SiteStatus.SUSPENDED:
        if not clean_note:
            raise SiteError(
                409,
                "site_not_suspended",
                "Mark a report actioned only after the site is suspended, or say in the note "
                "what was done instead.",
                site_status=site_status,
            )
    report.status = action
    report.handled_by_admin_id = admin_id
    report.handled_at = datetime.now(UTC)
    report.resolution_note = clean_note
    db.flush()
    EnhancedAuditService(db).log_action(  # commits the resolution and the audit row together
        action_type="site_report_resolved",
        performed_by_type="platform_admin",
        performed_by_id=admin_id,
        performed_by_name=admin_email or str(admin_id),
        target_type="site" if report.site_id else "site_report",
        target_id=report.site_id or report.id,
        description=f"site report {action.value}: {site.slug if site else report.site_slug}",
        severity="medium",
        metadata={
            "report_id": str(report.id),
            "action": action.value,
            "site_status": site_status,
            "note": clean_note,
        },
        tenant_id=report.tenant_id,
    )
    return _view(report, site)
