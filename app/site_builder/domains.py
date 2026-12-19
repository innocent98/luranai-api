"""Custom domains: claim, prove, route, certify, serve, remove. The state machine lives here.

    add ─▶ pending_dns ─(TXT proof seen)─▶ verified ─(CNAME/A points at us)─▶ pending_tls
                │                              │                                   │
        (claim expires)                (proof lost for N days)              (certificate served)
                ▼                              ▼                                   ▼
              failed ◀─────────────────────────┴───────────────────────────────── active
    removed: the owner took it away from any state (a tombstone; a once-served name is also held)

Safety properties (each has a test in tests/site_builder/test_domains*.py):

1. A name is bound to a tenant only after that tenant's per-claim random token is read from
   `_luran-verify.<host>` through public DNS. Adding a name proves nothing and serves nothing.
2. Unproven claims by different tenants may coexist (so a stranger cannot squat a name they do not
   control); a PROVEN name is held by one tenant at a time, enforced by the partial unique index
   `uq_site_domains_bound_hostname`, so two simultaneous proofs cannot both win.
3. Only `active` serves (`hosts.resolve_host`); only `pending_tls` and `active` may be issued a
   certificate (`ask`). A suspended site, a lapsed plan or a deactivated tenant stops both.
4. The proof must stay in DNS. A domain whose TXT record has been missing for
   `SITE_DOMAIN_PROOF_GRACE_DAYS` stops being served (the owner may have lost the domain to someone
   whose DNS now points at us). A DNS outage never counts as "missing".
5. Removing a served domain holds it (`site_retired_domains`): only the former tenant may claim it
   again, and nobody may if the site had open abuse reports. Deleting a site or an account does too.
6. Every transition that changes who can see what is written to the audit log in the same
   transaction, and the renderer's cache for the host is purged after the commit.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from loguru import logger
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import (
    BOUND_DOMAIN_STATUSES,
    DomainKind,
    DomainStatus,
    Site,
    SiteDomain,
    SiteReport,
    SiteRetiredDomain,
    SiteStatus,
    ReportStatus,
)
from app.services.enhanced_audit_service import EnhancedAuditService
from app.services.entitlements import require_feature, tenant_has
from app.site_builder import dns_check, domain_policy, revalidate, tls_probe
from app.site_builder.errors import SiteError

TOKEN_BYTES = 24  # 32 URL-safe characters
RETRY_AFTER_DAYS_HINT = 1


class Actor:
    """Who did it, for the audit log."""

    def __init__(self, kind: str, id: UUID | None = None, name: str | None = None) -> None:
        self.kind, self.id, self.name = kind, id, name


SYSTEM = Actor("system", None, "domain sweep")


def _aware(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


def domain_not_found() -> SiteError:
    return SiteError(404, "domain_not_found", "Domain not found")


def unavailable() -> SiteError:
    return SiteError(
        503,
        "custom_domains_unavailable",
        "Custom domains are not available yet. Try again later.",
    )


def require_configured() -> None:
    if not dns_check.target_host():
        raise unavailable()


# --- presentation ------------------------------------------------------------------------------------


def _routing_instructions(row: SiteDomain) -> dict:
    target = dns_check.target_host()
    if row.is_apex:
        return {
            "type": "A or ALIAS",
            "name": row.hostname,
            "values": sorted(dns_check.edge_ips()),
            "alias_target": target,
            "note": (
                "A root domain cannot use a CNAME. Point it at the addresses above with A/AAAA "
                "records, or use your DNS host's ALIAS/ANAME/CNAME-flattening record to "
                f"{target}. Many people use www.{row.hostname} as the main address instead."
            ),
        }
    return {"type": "CNAME", "name": row.hostname, "value": target, "note": None}


def _step(row: SiteDomain) -> str:
    if row.proof_lost_at is not None and row.status in BOUND_DOMAIN_STATUSES:
        return "restore_proof_record"  # still serving, but the TXT record has gone missing
    return {
        DomainStatus.PENDING_DNS: "add_proof_record",
        DomainStatus.VERIFIED: "add_routing_record",
        DomainStatus.PENDING_TLS: "wait_for_certificate",
        DomainStatus.ACTIVE: "none",
        DomainStatus.FAILED: (
            "fix_and_recheck" if row.failure_code != "claim_expired" else "add_again"
        ),
        DomainStatus.REMOVED: "none",
    }[row.status]


FAILURES = {
    "claim_expired": "The proof record was not found in time. Remove this domain and add it again.",
    "proof_lost": "The verification record is no longer in your DNS, so this domain stopped being "
    "served. Add the record back and check again.",
}


def view(row: SiteDomain) -> dict:
    report = row.dns_report or {}
    proof_status = report.get("proof", "not_checked")
    routing_status = report.get("routing", "not_checked")
    return {
        "id": str(row.id),
        "site_id": str(row.site_id),
        "hostname": row.hostname,
        "status": row.status.value,
        "is_apex": row.is_apex,
        "is_primary": row.is_primary,
        "next_step": _step(row),
        "records": {
            "proof": {
                "type": "TXT",
                "name": dns_check.proof_name(row.hostname),
                "value": dns_check.proof_value(row.verification_token or ""),
                "status": proof_status,
            },
            "routing": {**_routing_instructions(row), "status": routing_status},
        },
        "seen": {
            "proof_values": report.get("proof_values", []),
            "cname": report.get("cname", []),
            "addresses": report.get("addresses", []),
        },
        "tls": {"status": row.tls_status, "detail": report.get("tls")},
        "failure": (
            {
                "code": row.failure_code,
                "message": FAILURES.get(row.failure_code or "", row.failure_reason or ""),
            }
            if row.failure_code and row.status == DomainStatus.FAILED
            else None
        ),
        "claim_expires_at": _iso(row.claim_expires_at),
        "proof_lost_at": _iso(row.proof_lost_at),
        "proof_grace_ends_at": _iso(
            _aware(row.proof_lost_at)
            + timedelta(days=max(1, settings.SITE_DOMAIN_PROOF_GRACE_DAYS))
            if row.proof_lost_at
            else None
        ),
        "verified_at": _iso(row.verified_at),
        "active_at": _iso(row.active_at),
        "last_checked_at": _iso(row.last_checked_at),
        "check_count": row.check_count,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# --- the service -------------------------------------------------------------------------------------


class DomainService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # reads

    def list(self, tenant_id: UUID, site_id: UUID) -> list[SiteDomain]:
        return list(
            self.db.execute(
                select(SiteDomain)
                .where(
                    SiteDomain.tenant_id == tenant_id,
                    SiteDomain.site_id == site_id,
                    SiteDomain.kind == DomainKind.CUSTOM,
                    SiteDomain.status != DomainStatus.REMOVED,
                )
                .order_by(SiteDomain.created_at, SiteDomain.id)
            ).scalars()
        )

    def get(
        self, tenant_id: UUID, site_id: UUID, domain_id: UUID, *, for_update: bool = False
    ) -> SiteDomain:
        stmt = select(SiteDomain).where(
            SiteDomain.id == domain_id,
            SiteDomain.site_id == site_id,
            SiteDomain.tenant_id
            == tenant_id,  # another tenant's domain answers 404, like a missing one
            SiteDomain.status != DomainStatus.REMOVED,
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        row = self.db.execute(stmt).scalar_one_or_none()
        if row is None:
            raise domain_not_found()
        return row

    def _live_claims(self, tenant_id: UUID) -> list[tuple[UUID, str]]:
        """(id, hostname) of every claim the tenant has not removed (what the cap counts)."""
        return [
            (row.id, row.hostname)
            for row in self.db.execute(
                select(SiteDomain.id, SiteDomain.hostname).where(
                    SiteDomain.tenant_id == tenant_id,
                    SiteDomain.kind == DomainKind.CUSTOM,
                    SiteDomain.status != DomainStatus.REMOVED,
                )
            )
        ]

    # add

    def add(
        self, tenant_id: UUID, site: Site, raw_hostname: str | None, entitlements, actor: Actor
    ) -> SiteDomain:
        require_configured()
        entitlements.require(
            "custom_domain"
        )  # the plan includes custom domains (Professional and up)
        if site.status == SiteStatus.SUSPENDED:
            raise SiteError(409, "site_suspended", "A suspended site cannot get a custom domain.")
        hostname = domain_policy.clean(raw_hostname, tenant_id)
        live = self._live_claims(tenant_id)
        if any(h == hostname for _id, h in live):
            raise SiteError(409, "domain_exists", "You have already added this domain.")
        if len(live) >= max(1, settings.SITE_DOMAIN_MAX_PER_TENANT):
            raise SiteError(
                409,
                "domain_limit_reached",
                f"You can connect up to {settings.SITE_DOMAIN_MAX_PER_TENANT} domains. "
                "Remove one you no longer use first.",
                limit=settings.SITE_DOMAIN_MAX_PER_TENANT,
            )
        now = datetime.now(UTC)
        row = SiteDomain(
            site_id=site.id,
            tenant_id=tenant_id,
            hostname=hostname,
            kind=DomainKind.CUSTOM,
            status=DomainStatus.PENDING_DNS,
            is_apex=domain_policy.apex_of(hostname),
            verification_token=secrets.token_urlsafe(TOKEN_BYTES),
            tls_status="none",
            claim_expires_at=now + timedelta(days=max(1, settings.SITE_DOMAIN_CLAIM_TTL_DAYS)),
            dns_report={"proof": "not_checked", "routing": "not_checked"},
        )
        try:
            with self.db.begin_nested():  # a savepoint: a lost race must not undo the caller's work
                self.db.add(row)
                self.db.flush()
        except IntegrityError as exc:  # two requests added the same name at once
            raise SiteError(409, "domain_exists", "You have already added this domain.") from exc
        self._audit(row, "site_domain_added", actor, {"is_apex": row.is_apex})
        return row

    # check

    def check(
        self,
        tenant_id: UUID,
        site_id: UUID,
        domain_id: UUID,
        actor: Actor,
        *,
        now: datetime | None = None,
        enforce_cooldown: bool = True,
    ) -> SiteDomain:
        require_configured()
        now = now or datetime.now(UTC)
        row = self.get(tenant_id, site_id, domain_id, for_update=True)
        if row.failure_code == "claim_expired" and row.status == DomainStatus.FAILED:
            raise SiteError(
                409, "claim_expired", "This claim expired. Remove the domain and add it again."
            )
        last = _aware(row.last_checked_at)
        cooldown = settings.SITE_DOMAIN_CHECK_COOLDOWN_S
        if enforce_cooldown and last is not None and (now - last).total_seconds() < cooldown:
            wait = max(1, int(cooldown - (now - last).total_seconds()))
            raise SiteError(
                429,
                "check_too_soon",
                f"This domain was just checked. Try again in {wait} seconds.",
                headers={"Retry-After": str(wait)},
                retry_after_seconds=wait,
            )
        if row.status != DomainStatus.ACTIVE and not tenant_has(
            self.db, tenant_id, "custom_domain"
        ):
            # Moving a claim forward (binding the name, issuing a certificate) is a use of the
            # feature: a tenant that has since lost the plan cannot finish connecting a domain.
            # The housekeeping still runs (claims expire, a bound name whose proof is gone is
            # released), otherwise a downgraded tenant could park a name for ever.
            self._advance(row, actor, now, allow_forward=False)
            require_feature(self.db, tenant_id, "custom_domain")  # raises the plan error
        self._advance(row, actor, now)
        return row

    def _advance(
        self, row: SiteDomain, actor: Actor, now: datetime, *, allow_forward: bool = True
    ) -> None:
        """Run every step that can run now, in order. Commits (through the audit log or directly).
        `allow_forward=False` (the plan is gone) still expires claims and runs the proof grace,
        but binds nothing, never moves a claim towards `active` and never activates."""
        before = row.status
        host = row.hostname
        report = dict(row.dns_report or {})
        row.last_checked_at = now
        row.check_count = (row.check_count or 0) + 1
        resolver = dns_check.get_resolver()

        if row.status == DomainStatus.PENDING_DNS and _expired(row, now):
            self._fail(row, "claim_expired", actor, now)
            return self._commit(row, before, actor, report)

        proof, seen = dns_check.proof_status(host, row.verification_token or "", resolver)
        report["proof"], report["proof_values"] = proof, seen
        if proof == "found":
            row.proof_lost_at = None
            if allow_forward and row.status in (DomainStatus.PENDING_DNS, DomainStatus.FAILED):
                self._bind(row, actor, now)  # may raise 409 domain_in_use / domain_unavailable
        elif proof == "missing" and row.status in BOUND_DOMAIN_STATUSES:
            if row.proof_lost_at is None:
                row.proof_lost_at = now
            grace = timedelta(days=max(1, settings.SITE_DOMAIN_PROOF_GRACE_DAYS))
            if now - _aware(row.proof_lost_at) >= grace:
                self._fail(row, "proof_lost", actor, now)
        # proof == "unknown": a DNS outage decides nothing

        if row.status in (DomainStatus.VERIFIED, DomainStatus.PENDING_TLS, DomainStatus.ACTIVE):
            routing, route_seen = dns_check.routing_status(host, resolver)
            report["routing"] = routing
            report["cname"], report["addresses"] = route_seen["cname"], route_seen["addresses"]
            if allow_forward and routing == "ok" and row.status == DomainStatus.VERIFIED:
                row.status, row.tls_status = DomainStatus.PENDING_TLS, "pending"
            # an ACTIVE domain whose routing record vanished is only reported: nothing reaches us
            # through it, and flipping a live site off over one failed lookup would be worse.

        if allow_forward and row.status == DomainStatus.PENDING_TLS:
            result = tls_probe.get_probe().probe(host)
            report["tls"] = result.detail
            if result.ok is True:
                self._activate(row, now)
            elif result.ok is False:
                row.tls_status = "pending"
        self._commit(row, before, actor, report)

    def _commit(self, row: SiteDomain, before: DomainStatus, actor: Actor, report: dict) -> None:
        row.dns_report = report
        self.db.flush()
        after = row.status
        if before == DomainStatus.ACTIVE and after != DomainStatus.ACTIVE:
            ensure_primary(self.db, row.site_id)  # another active domain becomes the main address
        if after != before:
            event = {
                DomainStatus.VERIFIED: "site_domain_verified",
                DomainStatus.PENDING_TLS: "site_domain_routing_ok",
                DomainStatus.ACTIVE: "site_domain_activated",
                DomainStatus.FAILED: "site_domain_failed",
            }.get(after, "site_domain_changed")
            self._audit(row, event, actor, {"from": before.value, "to": after.value})
        else:
            self.db.commit()
        if DomainStatus.ACTIVE in (before, after) and before != after:
            self._purge(row)

    def _bind(self, row: SiteDomain, actor: Actor, now: datetime) -> None:
        """The proof holds: bind the name to this tenant, unless a hold or another tenant says no."""
        self._refuse_if_held(row, now)
        try:
            with self.db.begin_nested():  # a savepoint (it flushes what is pending first)
                row.status = DomainStatus.VERIFIED
                row.verified_at = now
                row.failure_code = row.failure_reason = None
                row.claim_expires_at = None
                self.db.flush()  # the partial unique index decides a race here
                # The unique index makes this statement wait for a concurrent removal of the name
                # to commit, and that removal writes its hold in the same transaction. The check
                # above ran before that, so look again now (a new statement, so it sees the hold).
                self._refuse_if_held(row, now)  # raising rolls the savepoint back
        except IntegrityError as exc:
            raise SiteError(
                409,
                "domain_in_use",
                "This domain is already connected to another Luran account. If it is yours, "
                "contact support.",
            ) from exc

    def _refuse_if_held(self, row: SiteDomain, now: datetime) -> None:
        hold = self.db.execute(
            select(SiteRetiredDomain).where(SiteRetiredDomain.hostname == row.hostname)
        ).scalar_one_or_none()
        if hold is None:
            return
        until = _aware(hold.reserved_until)
        blocked = hold.abuse_hold or (
            hold.former_tenant_id != row.tenant_id and (until is None or until > now)
        )
        if blocked:
            raise SiteError(
                409,
                "domain_unavailable",
                "This domain cannot be connected right now. Contact support.",
            )

    def _fail(self, row: SiteDomain, code: str, actor: Actor, now: datetime) -> None:
        # A name that served and now stops (proof gone) is held exactly like a removed one: the
        # abuse hold and the former-tenant hold must not be avoidable by letting the proof lapse.
        retire_domain(self.db, row, reported=_site_reported(self.db, row.site_id))
        row.status = DomainStatus.FAILED
        row.failure_code = code
        row.failure_reason = FAILURES.get(code)
        row.is_primary = False

    def _activate(self, row: SiteDomain, now: datetime) -> None:
        row.status, row.tls_status = DomainStatus.ACTIVE, "active"
        row.active_at = row.active_at or now
        self.db.flush()
        ensure_primary(self.db, row.site_id)

    # remove / primary

    def remove(self, tenant_id: UUID, site_id: UUID, domain_id: UUID, actor: Actor) -> SiteDomain:
        row = self.get(tenant_id, site_id, domain_id, for_update=True)
        was_served = row.status == DomainStatus.ACTIVE
        site = self.db.get(Site, row.site_id)
        retire_domain(self.db, row, reported=_site_reported(self.db, row.site_id))
        row.status = DomainStatus.REMOVED
        row.removed_at = datetime.now(UTC)
        row.is_primary = False
        row.tls_status = "none"
        self.db.flush()
        if site is not None:
            ensure_primary(self.db, site.id)
        self._audit(row, "site_domain_removed", actor, {"was_served": was_served})
        self._purge(row)
        return row

    def make_primary(
        self, tenant_id: UUID, site_id: UUID, domain_id: UUID, actor: Actor
    ) -> SiteDomain:
        row = self.get(tenant_id, site_id, domain_id, for_update=True)
        if row.status != DomainStatus.ACTIVE:
            raise SiteError(
                409,
                "domain_not_active",
                "Only a domain that is already working can be the main address.",
            )
        others = self.db.execute(
            select(SiteDomain).where(
                SiteDomain.site_id == site_id,
                SiteDomain.id != row.id,
                SiteDomain.is_primary.is_(True),
            )
        ).scalars()
        for other in others:
            other.is_primary = False
        row.is_primary = True
        self._audit(row, "site_domain_primary_set", actor, {})
        self._purge(row)
        return row

    # internals

    def _audit(self, row: SiteDomain, action: str, actor: Actor, extra: dict) -> None:
        EnhancedAuditService(self.db).log_action(  # commits the change and the audit row together
            action_type=action,
            performed_by_type=actor.kind,
            performed_by_id=actor.id,
            performed_by_name=actor.name,
            target_type="site_domain",
            target_id=row.id,
            description=f"{action.replace('_', ' ')}: {row.hostname}",
            severity=(
                "high" if action in ("site_domain_activated", "site_domain_failed") else "medium"
            ),
            metadata={"hostname": row.hostname, "site_id": str(row.site_id), **extra},
            tenant_id=row.tenant_id,
        )

    def _purge(self, row: SiteDomain) -> None:
        revalidate.site_changed(self.db, row.site_id, hosts=(row.hostname,))


def _expired(row: SiteDomain, now: datetime) -> bool:
    deadline = _aware(row.claim_expires_at)
    return deadline is not None and now >= deadline


# --- primary host -------------------------------------------------------------------------------------


def ensure_primary(db: Session, site_id: UUID) -> None:
    """A site with an active custom domain has exactly one primary (the renderer redirects every host
    to it). Called after a domain starts or stops serving."""
    active = list(
        db.execute(
            select(SiteDomain)
            .where(SiteDomain.site_id == site_id, SiteDomain.status == DomainStatus.ACTIVE)
            .order_by(SiteDomain.active_at, SiteDomain.hostname)
        ).scalars()
    )
    primaries = [d for d in active if d.is_primary]
    for stray in db.execute(
        select(SiteDomain).where(
            SiteDomain.site_id == site_id,
            SiteDomain.is_primary.is_(True),
            SiteDomain.status != DomainStatus.ACTIVE,
        )
    ).scalars():
        stray.is_primary = False
    if not active:
        return
    keep = primaries[0] if primaries else active[0]
    for domain in active:
        domain.is_primary = domain is keep
    db.flush()


# --- retirement (removal, site deletion, account deletion) --------------------------------------------


def _site_reported(db: Session, site_id: UUID) -> bool:
    return (
        db.execute(
            select(SiteReport.id)
            .where(
                SiteReport.site_id == site_id,
                SiteReport.status.in_((ReportStatus.OPEN, ReportStatus.ACTIONED)),
            )
            .limit(1)
        ).first()
        is not None
    )


def retire_domain(db: Session, row: SiteDomain, *, reported: bool) -> None:
    """Hold a once-served domain. A name that never reached `active` never carried traffic, so
    nothing is held. The hold never gets weaker: a permanent one stays permanent."""
    if row.active_at is None and row.status != DomainStatus.ACTIVE:
        return
    days = settings.SITE_DOMAIN_RETIRE_HOLD_DAYS
    until = None if days <= 0 else datetime.now(UTC) + timedelta(days=days)
    existing = db.execute(
        select(SiteRetiredDomain).where(SiteRetiredDomain.hostname == row.hostname)
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            SiteRetiredDomain(
                hostname=row.hostname,
                former_tenant_id=row.tenant_id,
                reserved_until=until,
                abuse_hold=reported,
            )
        )
    else:
        existing.former_tenant_id = row.tenant_id
        existing.reserved_until = None if existing.reserved_until is None else until
        existing.abuse_hold = existing.abuse_hold or reported
    db.flush()


def retire_site_domains(db: Session, site: Site) -> None:
    """Call before a site (or its whole account) is deleted: its served domains are held."""
    reported = _site_reported(db, site.id)
    for row in db.execute(
        select(SiteDomain).where(
            SiteDomain.site_id == site.id, SiteDomain.status != DomainStatus.REMOVED
        )
    ).scalars():
        retire_domain(db, row, reported=reported)


def _may_advance(db: Session, tenant_id: UUID) -> bool:
    """Does the tenant's plan still include custom domains? (Unknown tenant: no.)"""
    return tenant_has(db, tenant_id, "custom_domain")


# --- TLS "ask" ---------------------------------------------------------------------------------------


def may_issue_certificate(db: Session, raw_host: str | None) -> bool:
    """May the edge obtain a certificate for this host? Yes only for a custom domain that is bound to
    a tenant, routed to us, and whose site is not taken down. A suspended site, a lapsed account or
    a deactivated tenant gets nothing, so a takedown also stops new certificates."""
    from app.site_builder import lapse
    from app.site_builder.hosts import normalise_host
    from app.db.models.tenant import Tenant, TenantStatus

    host = normalise_host(raw_host)
    if host is None or domain_policy.is_reserved(host):
        return False
    row = db.execute(
        select(SiteDomain).where(
            SiteDomain.hostname == host,
            SiteDomain.status.in_((DomainStatus.PENDING_TLS, DomainStatus.ACTIVE)),
        )
    ).scalar_one_or_none()
    if row is None:
        return False
    site = db.get(Site, row.site_id)
    if site is None or site.status == SiteStatus.SUSPENDED:
        return False
    tenant = db.get(Tenant, site.tenant_id)
    if tenant is None or tenant.status != TenantStatus.ACTIVE:
        return False
    if row.status != DomainStatus.ACTIVE and not _may_advance(db, site.tenant_id):
        return False  # a first certificate needs the plan; renewals of a served domain do not
    if site.status == SiteStatus.PUBLISHED and lapse.stored_view(site).offline:
        return False
    return True


# --- the periodic sweep ------------------------------------------------------------------------------

SWEEP_INTERVALS = {
    DomainStatus.PENDING_DNS: timedelta(minutes=30),
    DomainStatus.VERIFIED: timedelta(minutes=5),
    DomainStatus.PENDING_TLS: timedelta(minutes=5),
    DomainStatus.ACTIVE: timedelta(hours=24),
}
SWEEP_BATCH = 50


def sweep(db: Session, now: datetime | None = None, batch: int = SWEEP_BATCH) -> dict[str, int]:
    """Keep claims moving without the owner pressing a button, and keep the proof honest: advance
    waiting claims, expire unproven ones, re-read the TXT proof of live domains once a day and stop
    serving a domain whose proof has been gone past the grace period. Bounded per run."""
    if not dns_check.target_host():
        return {"checked": 0}
    now = now or datetime.now(UTC)
    counts = {"checked": 0, "expired": 0, "failed": 0, "activated": 0, "errors": 0}
    due = []
    rows = db.execute(
        select(SiteDomain)
        .where(
            SiteDomain.kind == DomainKind.CUSTOM,
            SiteDomain.status.in_(list(SWEEP_INTERVALS)),
        )
        .order_by(SiteDomain.last_checked_at.asc().nullsfirst(), SiteDomain.id)
        .limit(batch * 4)
    ).scalars()
    for row in rows:
        last = _aware(row.last_checked_at)
        if last is None or now - last >= SWEEP_INTERVALS[row.status]:
            due.append(row.id)
        if len(due) >= batch:
            break
    service = DomainService(db)
    for domain_id in due:
        row = db.execute(
            select(SiteDomain).where(SiteDomain.id == domain_id).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if row is None or row.status not in SWEEP_INTERVALS:
            continue
        forward = row.status == DomainStatus.ACTIVE or _may_advance(db, row.tenant_id)
        before = row.status
        try:
            # no plan: claims still expire and a lost proof still runs out, but nothing moves forward
            service._advance(row, SYSTEM, now, allow_forward=forward)
        except SiteError:  # a hold or a lost race: the claim stays as it is
            db.rollback()
            counts["errors"] += 1
            continue
        except Exception:  # noqa: BLE001 - one bad row must not stop the sweep
            db.rollback()
            logger.exception("domain sweep failed for {}", domain_id)
            counts["errors"] += 1
            continue
        counts["checked"] += 1
        if row.status != before:
            if row.status == DomainStatus.ACTIVE:
                counts["activated"] += 1
            elif row.status == DomainStatus.FAILED:
                counts["expired" if row.failure_code == "claim_expired" else "failed"] += 1
    if any(counts[k] for k in ("expired", "failed", "activated", "errors")):
        logger.info("site domain sweep: {}", counts)
    return counts
