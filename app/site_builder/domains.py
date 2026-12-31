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
   certificate (`ask`, and the list the edge keeps certificates for, `certificate_hostnames`). A
   suspended site, a lapsed plan or a deactivated tenant stops both.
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
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from loguru import logger
from sqlalchemy import case, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.tenant import Tenant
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
from app.site_builder import dns_check, domain_policy, revalidate, secure_hosts, tls_probe
from app.site_builder.errors import SiteError
from app.site_builder.hosts import hold_blocks

TOKEN_BYTES = 24  # 32 URL-safe characters
# How soon to look again while the `secure.` record is there without a certificate. Also how long after
# a "no record" answer for a serving `secure.` name a second one must come before it is believed.
SECURE_TLS_RECHECK = timedelta(minutes=5)
# How often a `secure.` name that serves is looked at again: carts are sent to it, so a deleted record
# must not go unnoticed for the day an active domain otherwise waits.
SECURE_RECHECK = timedelta(hours=1)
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
            "add_again"
            if row.failure_code == "claim_expired"
            else "contact_support" if row.failure_code in SUPPORT_CODES else "fix_and_recheck"
        ),
        DomainStatus.REMOVED: "none",
    }[row.status]


FAILURES = {
    "claim_expired": "The proof record was not found in time. Remove this domain and add it again.",
    "proof_lost": "The verification record is no longer in your DNS, so this domain stopped being "
    "served. Add the record back and check again.",
    "domain_in_use": "This domain is already connected to another Luran account. If it is yours, "
    "contact support.",
    "domain_unavailable": "This domain cannot be connected right now. Contact support.",
}
SUPPORT_CODES = ("domain_in_use", "domain_unavailable")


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
            # asked for now, served later: reported only, it never moves `status`
            "secure": {
                "type": "CNAME",
                "name": domain_policy.secure_hostname(row.hostname),
                "value": dns_check.target_host(),
                "status": report.get("secure", "not_checked"),
            },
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
        # when the name was found routed to us: what the wait for a certificate is counted from
        "routed_at": (
            report.get("routed_at")
            if row.status in (DomainStatus.PENDING_TLS, DomainStatus.ACTIVE)
            else None
        ),
        "active_at": _iso(row.active_at),
        "last_checked_at": _iso(row.last_checked_at),
        "check_count": row.check_count,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# --- the service -------------------------------------------------------------------------------------


# --- one check without holding a lock: what we look at, what we saw -------------------------------------


@dataclass(frozen=True)
class Slot:
    """What a check needs to look at the network (copied out of the row, so nothing is held)."""

    id: UUID
    tenant_id: UUID
    hostname: str
    token: str | None
    status: DomainStatus

    @classmethod
    def of(cls, row: SiteDomain) -> Slot:
        return cls(row.id, row.tenant_id, row.hostname, row.verification_token, row.status)


@dataclass
class Observation:
    """The answers of the DNS and edge lookups. Anything we could not learn is `unknown`/None, which
    decides nothing."""

    proof: str = "unknown"  # found | missing | unknown
    proof_values: list[str] = field(default_factory=list)
    routing: str | None = None  # ok | missing | unknown (None: not looked at)
    cname: list[str] = field(default_factory=list)
    addresses: list[str] = field(default_factory=list)
    secure: str | None = None  # the `secure.` record, looked at with routing; decides nothing
    tls: tls_probe.TlsResult | None = None
    secure_tls: tls_probe.TlsResult | None = None  # the certificate of the `secure.` name
    timed_out: bool = False  # the lookups ran out of time (or broke): nothing was learned


def _gather(
    slot: Slot,
    allow_forward: bool,
    resolver,
    probe,
    decided: Callable[[Observation], None],
) -> Observation:
    """The network half of a check. Touches no database. Looks only where the state machine will
    look: routing once the proof is found or the name is already bound, the edge only when the
    claim could move to (or sits in) `pending_tls`. The `secure.` record and its certificate come
    last: `decided` is handed everything learned before each, so they cannot cost the check."""
    observation = Observation()
    proof, seen = dns_check.proof_status(slot.hostname, slot.token or "", resolver)
    observation.proof, observation.proof_values = proof, seen
    if proof == "found" or slot.status in BOUND_DOMAIN_STATUSES:
        routing, route_seen = dns_check.routing_status(slot.hostname, resolver)
        observation.routing = routing
        observation.cname, observation.addresses = route_seen["cname"], route_seen["addresses"]
        if allow_forward and routing == "ok" and slot.status != DomainStatus.ACTIVE:
            observation.tls = probe.probe(slot.hostname)
        decided(replace(observation, secure="unknown"))
        secure = domain_policy.secure_hostname(slot.hostname)
        observation.secure = dns_check.routing_status(secure, resolver)[0]
        # Only for a domain that is (or with this check becomes) active: no other may be issued one.
        serving = slot.status == DomainStatus.ACTIVE or (
            observation.tls is not None and observation.tls.ok is True
        )
        if observation.secure == "ok" and serving:
            decided(replace(observation))
            observation.secure_tls = probe.probe(secure)
    return observation


def gather_bounded(slot: Slot, allow_forward: bool) -> Observation:
    """`_gather` with a ceiling on the total time (`SITE_DOMAIN_CHECK_BUDGET_S`). Past it, the check
    learns nothing (everything `unknown`), unless only the `secure.` name was still being looked at:
    then the rest stands. The lookup thread is left to finish on its own: it holds no connection and no
    lock, its own timeouts end it, and being a daemon thread it cannot delay a shutdown."""
    outcome: dict = {}
    finished = threading.Event()
    resolver, probe = dns_check.get_resolver(), tls_probe.get_probe()

    def decided(observation: Observation) -> None:
        outcome["decided"] = observation

    def run() -> None:
        try:
            outcome["observation"] = _gather(slot, allow_forward, resolver, probe, decided)
        except Exception:  # noqa: BLE001 - a broken lookup is "unknown", never a verdict
            logger.exception("domain check lookup failed for {}", slot.id)
        finally:
            finished.set()

    threading.Thread(target=run, name="domain-check", daemon=True).start()
    if not finished.wait(max(0.5, float(settings.SITE_DOMAIN_CHECK_BUDGET_S))):
        logger.warning("domain check for {} ran out of time", slot.id)
    return outcome.get("observation") or outcome.get("decided") or Observation(timed_out=True)


_in_flight: dict[UUID, int] = {}
_in_flight_lock = threading.Lock()


@contextmanager
def _admission(tenant_id: UUID):
    """At most `SITE_DOMAIN_CHECKS_IN_FLIGHT_PER_TENANT` checks per tenant run at once in this
    process, so one account cannot tie up the worker threads with slow lookups."""
    limit = max(1, settings.SITE_DOMAIN_CHECKS_IN_FLIGHT_PER_TENANT)
    with _in_flight_lock:
        if _in_flight.get(tenant_id, 0) >= limit:
            raise SiteError(
                429,
                "check_busy",
                "Other checks for your domains are still running. Try again in a few seconds.",
                headers={"Retry-After": "5"},
                retry_after_seconds=5,
            )
        _in_flight[tenant_id] = _in_flight.get(tenant_id, 0) + 1
    try:
        yield
    finally:
        with _in_flight_lock:
            _in_flight[tenant_id] -= 1
            if _in_flight[tenant_id] <= 0:
                _in_flight.pop(tenant_id, None)


def _interval(row: SiteDomain, now: datetime) -> timedelta | None:
    """How soon to look at the row again when nothing is failing (`None`: it is not swept). A claim
    not serving yet is looked at often while its owner is likely to be watching, then less."""
    slowest = SWEEP_INTERVALS.get(row.status)
    report = row.dns_report
    if row.status == DomainStatus.ACTIVE and report is not None:
        if report.get("secure") == "ok" and report.get("secure_tls") == "ok":
            return SECURE_RECHECK
    if row.status not in CLAIM_PACE:
        return slowest
    # An unproven claim ages from when it was added, a proven one from when the proof was found, and
    # the wait for a certificate from when the name was routed to us (however late that was).
    since = row.created_at
    if row.status != DomainStatus.PENDING_DNS:
        since = row.verified_at or since
    if row.status == DomainStatus.PENDING_TLS and report and report.get("routed_at"):
        since = datetime.fromisoformat(report["routed_at"])
    age = now - _aware(since)
    return next((every for under, every in CLAIM_PACE[row.status] if age < under), slowest)


def _next_check(row: SiteDomain, now: datetime) -> datetime | None:
    """When the sweep should look at the row again; each failure in a row doubles the wait (at most
    a day), so a row that keeps failing cannot sit at the head of the queue."""
    interval = _interval(row, now)
    if interval is None:
        return None
    wait = min(interval * (2 ** max(0, min(row.check_failures or 0, 10))), timedelta(days=1))
    return now + max(wait, interval)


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
        # One add at a time per tenant, so the cap below cannot be passed by parallel requests.
        # FOR NO KEY UPDATE: serialises the adds of one tenant without blocking the inserts of
        # unrelated rows that reference the tenant (those take FOR KEY SHARE on it).
        self.db.execute(
            select(Tenant.id).where(Tenant.id == tenant_id).with_for_update(key_share=True)
        )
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
        """Look at the DNS now and move the claim as far as it can go.

        Three short steps, so no database lock or connection is held while the network answers:
        (1) lock the row, enforce the cooldown, stamp the check and commit; (2) ask DNS and the edge
        (bounded by `SITE_DOMAIN_CHECK_BUDGET_S`, no lock, no open transaction); (3) lock again, make
        sure the row is still what we looked at, and apply what was seen."""
        require_configured()
        now = now or datetime.now(UTC)
        self.get(tenant_id, site_id, domain_id)  # 404 for another tenant's or a removed row
        with _admission(tenant_id):
            slot = self._take_slot(
                tenant_id, site_id, domain_id, now, enforce_cooldown=enforce_cooldown
            )
            # Decided from the status of the row as it was LOCKED (not from the unlocked read
            # above, which another request may have outdated): a row that was active a moment ago
            # and has since failed must not get the "already serving" pass.
            allow_forward = slot.status == DomainStatus.ACTIVE or tenant_has(
                self.db, tenant_id, "custom_domain"
            )
            observation = gather_bounded(slot, allow_forward)
            row = self._apply_locked(slot, observation, actor, now, allow_forward)
        if not allow_forward and row.status != DomainStatus.ACTIVE:
            # The plan is gone: claims still expire and a lost proof still runs out (above), but
            # nothing moves forward and the owner is told why.
            require_feature(self.db, tenant_id, "custom_domain")  # raises the plan error
        return row

    def _take_slot(
        self,
        tenant_id: UUID,
        site_id: UUID,
        domain_id: UUID,
        now: datetime,
        *,
        enforce_cooldown: bool,
    ) -> Slot:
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
        slot = Slot.of(row)
        row.last_checked_at = now
        row.check_count = (row.check_count or 0) + 1
        row.next_check_at = _next_check(row, now)
        self.db.commit()  # releases the row lock and the connection before any network call
        return slot

    def _apply_locked(
        self, slot: Slot, observation: Observation, actor: Actor, now: datetime, forward: bool
    ) -> SiteDomain:
        row = self.db.execute(
            select(SiteDomain)
            .where(SiteDomain.id == slot.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if row is None or row.status == DomainStatus.REMOVED:
            raise domain_not_found()  # removed while we were looking: nothing to apply
        if row.status != slot.status or row.verification_token != slot.token:
            self.db.commit()
            return row  # another request moved it on; what we saw may be stale, so apply nothing
        self._advance(row, actor, now, observation, allow_forward=forward)
        return row

    def _advance(
        self,
        row: SiteDomain,
        actor: Actor,
        now: datetime,
        observation: Observation,
        *,
        allow_forward: bool = True,
    ) -> None:
        """Apply what the lookups saw, in order, to the (locked) row. Commits (through the audit log
        or directly). `allow_forward=False` (the plan is gone) still expires claims and runs the
        proof grace, but binds nothing, never moves a claim towards `active` and never activates."""
        before = row.status
        report = dict(row.dns_report or {})

        if row.status == DomainStatus.PENDING_DNS and _expired(row, now):
            self._fail(row, "claim_expired", actor, now)
            return self._commit(row, before, actor, report, now)

        proof, seen = observation.proof, observation.proof_values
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
        # proof == "unknown": a DNS outage (or running out of time) decides nothing

        if row.status in (DomainStatus.VERIFIED, DomainStatus.PENDING_TLS, DomainStatus.ACTIVE):
            routing = observation.routing or "unknown"
            report["routing"] = routing
            _note_secure(report, observation, now)
            report["cname"], report["addresses"] = observation.cname, observation.addresses
            if allow_forward and routing == "ok" and row.status == DomainStatus.VERIFIED:
                row.status, row.tls_status = DomainStatus.PENDING_TLS, "pending"
                report["routed_at"] = now.isoformat()
            # an ACTIVE domain whose routing record vanished is only reported: nothing reaches us
            # through it, and flipping a live site off over one failed lookup would be worse.
        else:  # no longer bound: what we knew about its routing and `secure.` name must not stay
            report.pop("routed_at", None)
            report.pop("secure", None)
            report.pop("secure_tls", None)
            report.pop("secure_missed_at", None)

        if allow_forward and row.status == DomainStatus.PENDING_TLS:
            result = observation.tls
            if result is not None:
                report["tls"] = result.detail
                if result.ok is True:
                    self._activate(row, now)
                elif result.ok is False:
                    row.tls_status = "pending"
        # A check that ran out of time, or a claim whose proof or routing lookup went unanswered,
        # counts as a failure so the row backs off like one that errors; otherwise the streak is
        # over. A serving domain keeps its pace then, so it does not put off its `secure.` checks.
        unanswered = "unknown" in (proof, observation.routing)
        failed = observation.timed_out or (unanswered and row.status != DomainStatus.ACTIVE)
        row.check_failures = (row.check_failures or 0) + 1 if failed else 0
        self._commit(row, before, actor, report, now)

    def _commit(
        self, row: SiteDomain, before: DomainStatus, actor: Actor, report: dict, now: datetime
    ) -> None:
        row.dns_report = report
        # When to look again follows the state the row is in NOW (a claim that just became
        # verified is polled about once a minute, not at the pace of the state it left), its age in
        # that state, and the failure streak.
        row.next_check_at = _next_check(row, now)
        if (
            row.status == DomainStatus.ACTIVE
            and report.get("secure") == "ok"
            and not row.check_failures
        ):
            missed = report.get("secure_missed_at")
            if missed:  # the second look, at its own time even if someone pressed "check" since
                due = datetime.fromisoformat(missed) + SECURE_TLS_RECHECK
                row.next_check_at = due if due > now else now + SECURE_TLS_RECHECK
            elif report.get("secure_tls") != "ok":
                row.next_check_at = now + SECURE_TLS_RECHECK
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
                # above ran before that, so look again now. This only works because each statement
                # takes a fresh snapshot (READ COMMITTED); under REPEATABLE READ the re-check would
                # not see the hold, so refuse to run there rather than fail open.
                self._require_read_committed()
                self._refuse_if_held(row, now)  # raising rolls the savepoint back
        except IntegrityError as exc:
            raise SiteError(
                409,
                "domain_in_use",
                "This domain is already connected to another Luran account. If it is yours, "
                "contact support.",
            ) from exc

    def _require_read_committed(self) -> None:
        if self.db.get_bind().dialect.name != "postgresql":
            return
        level = self.db.execute(text("SHOW transaction_isolation")).scalar()
        if level != "read committed":
            raise RuntimeError(
                f"domain binding needs READ COMMITTED transactions (this one is {level}): the hold "
                "re-check would not see a hold committed after the snapshot"
            )

    def _refuse_if_held(self, row: SiteDomain, now: datetime) -> None:
        hold = self.db.execute(
            select(SiteRetiredDomain)
            .where(SiteRetiredDomain.hostname == row.hostname)
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if hold is not None and hold_blocks(hold, row.tenant_id, now):
            raise SiteError(
                409,
                "domain_unavailable",
                "This domain cannot be connected right now. Contact support.",
            )

    def _fail(self, row: SiteDomain, code: str, actor: Actor, now: datetime) -> None:
        # A name that served and now stops (proof gone) is held exactly like a removed one: the
        # abuse hold and the former-tenant hold must not be avoidable by letting the proof lapse.
        retire_domain(
            self.db, row, reported=_site_reported(self.db, row.site_id), lapsed=code == "proof_lost"
        )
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

    # sweep helpers

    def _take_sweep_slot(self, domain_id: UUID, now: datetime) -> tuple[Slot | None, int]:
        """Claim one row for the sweep: lock it (skipping rows another worker has), make sure it is
        still due, push its next look out and commit. Returns the slot and its failure streak."""
        row = self.db.execute(
            select(SiteDomain)
            .where(SiteDomain.id == domain_id)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if row is None or row.status not in SWEEP_INTERVALS:
            self.db.commit()
            return None, 0
        due = _aware(row.next_check_at)
        if due is not None and due > now:
            self.db.commit()
            return None, 0
        failures = row.check_failures or 0
        slot = Slot.of(row)
        row.last_checked_at = now
        row.check_count = (row.check_count or 0) + 1
        row.next_check_at = _next_check(row, now)
        self.db.commit()
        return slot, failures

    def _back_off(self, slot: Slot, failures: int, now: datetime) -> None:
        """An unexpected error: count it and wait longer next time (fresh transaction)."""
        row = self.db.get(SiteDomain, slot.id)
        if row is None or row.status not in SWEEP_INTERVALS:
            return
        row.check_failures = failures + 1
        row.next_check_at = _next_check(row, now)
        self.db.commit()

    def _park(self, slot: Slot, code: str, now: datetime) -> None:
        """The name is refused for this claim (another account has it, or it is held): mark the claim
        `failed` with the reason so the owner sees it, and take it out of the sweep."""
        row = self.db.execute(
            select(SiteDomain)
            .where(SiteDomain.id == slot.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if row is None or row.status != slot.status:
            self.db.commit()
            return
        before = row.status
        self._fail(row, code, SYSTEM, now)
        row.next_check_at = None
        self.db.flush()
        self._audit(row, "site_domain_failed", SYSTEM, {"from": before.value, "to": "failed"})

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


def _note_secure(report: dict, observation: Observation, now: datetime) -> None:
    """Record what was seen of the `secure.` name. The edge DELETES the certificate of a name the list
    stops naming, so for a name whose certificate is "ok": an answer we could not get changes nothing,
    and "no record" counts only when seen again `SECURE_TLS_RECHECK` later (a DNS host move can leave
    a short gap). `secure_missed_at` is when the first such answer came.
    """
    seen = observation.secure or "unknown"
    if seen == "ok":
        report.pop("secure_missed_at", None)
    elif seen == "missing" and report.get("secure") == "ok" and report.get("secure_tls") == "ok":
        first = datetime.fromisoformat(report.setdefault("secure_missed_at", now.isoformat()))
        if now - first < SECURE_TLS_RECHECK:
            return
        del report["secure_missed_at"]
    if seen != "unknown" or report.get("secure") != "ok":
        report["secure"] = seen
    if report["secure"] != "ok":
        report.pop("secure_tls", None)
        return
    result = observation.secure_tls
    if result is not None and result.ok is not None:
        report["secure_tls"] = "ok" if result.ok else "failed"
    else:
        report.setdefault("secure_tls", "unknown")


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
    """Should the domain of this site be held for EVERYONE when it stops serving? Only when staff
    acted on a report about the site (an ACTIONED report: that is how abuse is established, and it
    is what suspends a reported site). Neither an open report (anyone can file one) nor a bare
    suspension counts: a suspension carries only a free-text audit reason, so it cannot tell abuse
    from a non-abuse takedown, and it must not lock an owner out of its own name."""
    return (
        db.execute(
            select(SiteReport.id)
            .where(SiteReport.site_id == site_id, SiteReport.status == ReportStatus.ACTIONED)
            .limit(1)
        ).first()
        is not None
    )


def retire_domain(db: Session, row: SiteDomain, *, reported: bool, lapsed: bool = False) -> None:
    """Hold a once-served domain. A name that never reached `active` never carried traffic, so
    nothing is held. The hold never gets weaker: a permanent one stays permanent, an abuse hold
    stays until staff lift it. A hold made because the proof lapsed (the domain may have changed
    hands) always ends. Written as one INSERT .. ON CONFLICT so two retirements cannot collide."""
    if row.active_at is None and row.status != DomainStatus.ACTIVE:
        return
    days = settings.SITE_DOMAIN_RETIRE_HOLD_DAYS
    if lapsed and days <= 0:
        days = max(1, settings.SITE_DOMAIN_LAPSE_HOLD_DAYS)
    until = None if days <= 0 else datetime.now(UTC) + timedelta(days=days)
    if db.get_bind().dialect.name == "postgresql":
        table = SiteRetiredDomain.__table__
        stmt = pg_insert(table).values(
            id=uuid4(),
            hostname=row.hostname,
            former_tenant_id=row.tenant_id,
            reserved_until=until,
            abuse_hold=reported,
        )
        db.execute(
            stmt.on_conflict_do_update(
                index_elements=[table.c.hostname],
                set_={
                    "former_tenant_id": stmt.excluded.former_tenant_id,
                    "reserved_until": case(
                        (table.c.reserved_until.is_(None), None), else_=stmt.excluded.reserved_until
                    ),
                    "abuse_hold": or_(table.c.abuse_hold, stmt.excluded.abuse_hold),
                },
            )
        )
        return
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


# --- TLS certificates ---------------------------------------------------------------------------------

CERTIFICATE_STATUSES = (DomainStatus.PENDING_TLS, DomainStatus.ACTIVE)


def may_issue_certificate(db: Session, raw_host: str | None) -> bool:
    """May the edge obtain a certificate for this host? Yes only for a custom domain that is bound to
    a tenant, routed to us, and whose site is not taken down, and for the `secure.` name of an ACTIVE
    one whose record we have seen. A suspended site, a lapsed account or a deactivated tenant gets
    nothing, so a takedown also stops new certificates. The ONE predicate behind `ask` and the list.
    """
    from app.site_builder.hosts import normalise_host

    host = normalise_host(raw_host)
    if host is None or domain_policy.is_reserved(host):
        return False
    row = db.execute(
        select(SiteDomain).where(
            SiteDomain.hostname == host,
            SiteDomain.status.in_(CERTIFICATE_STATUSES),
        )
    ).scalar_one_or_none()
    if row is None:
        row = secure_hosts.secure_domain(db, host)
        if row is None or (row.dns_report or {}).get("secure") != "ok":
            return False
    return _may_hold_certificate(db, row)


def _may_hold_certificate(db: Session, row: SiteDomain) -> bool:
    """Do the site and account behind this bound domain still allow a certificate?"""
    from app.site_builder import lapse
    from app.db.models.tenant import Tenant, TenantStatus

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


def certificate_hostnames(db: Session) -> list[str]:
    """Every name the edge may hold a certificate for, sorted: exactly those
    `may_issue_certificate` allows. The edge DELETES the certificate of any name missing here, so
    nothing is caught: an error fails the whole call instead of shortening the list."""
    rows = db.execute(
        select(SiteDomain.hostname, SiteDomain.status).where(
            SiteDomain.status.in_(CERTIFICATE_STATUSES)
        )
    ).all()
    candidates = {row.hostname for row in rows} | {
        domain_policy.secure_hostname(row.hostname)
        for row in rows
        if row.status == DomainStatus.ACTIVE
    }
    return sorted(host for host in candidates if may_issue_certificate(db, host))


# --- the periodic sweep ------------------------------------------------------------------------------

# The statuses the sweep visits, each with its slowest interval.
SWEEP_INTERVALS = {
    DomainStatus.PENDING_DNS: timedelta(minutes=30),
    DomainStatus.VERIFIED: timedelta(minutes=5),
    DomainStatus.PENDING_TLS: timedelta(minutes=5),
    DomainStatus.ACTIVE: timedelta(hours=24),
}
# "Every minute": short of 60 s, so a once-a-minute cron never skips a tick over a little jitter.
SOON = timedelta(seconds=50)
# For a claim not serving yet, by age: (younger than, look again after). Older than the last step:
# the status's interval above.
_BOUND_PACE = ((timedelta(minutes=30), SOON),)
CLAIM_PACE = {
    DomainStatus.PENDING_DNS: (
        (timedelta(minutes=30), SOON),
        (timedelta(hours=2), timedelta(minutes=5)),
        (timedelta(hours=24), timedelta(minutes=10)),
    ),
    DomainStatus.VERIFIED: _BOUND_PACE,
    DomainStatus.PENDING_TLS: _BOUND_PACE,
}
SWEEP_BATCH = 50
# Rows of one tenant looked at per run, so one account's slow lookups cannot use up the run.
SWEEP_PER_TENANT = 3
# Each run starts no new row after this many seconds (what is left stays due), to hand its worker
# slot back to website-building jobs. Runs queued while every slot was busy can still overlap; rows
# are safe then, as a locked row is skipped and a row is taken only if it is still due.
SWEEP_BUDGET_S = 40


def _undo(db: Session) -> None:
    """Drop what a failed step left pending. (A function of its own so the tests, whose session
    wraps everything in one outer transaction, can swap a full rollback for an `expire_all`.)"""
    db.rollback()


def sweep(db: Session, now: datetime | None = None, batch: int = SWEEP_BATCH) -> dict[str, int]:
    """Keep claims moving without the owner pressing a button, and keep the proof honest: advance
    waiting claims, expire unproven ones, re-read the TXT proof of live domains once a day and stop
    serving a domain whose proof has been gone past the grace period. Bounded per run, in rows
    (`batch`, and `SWEEP_PER_TENANT` of one tenant) and in time (`SWEEP_BUDGET_S`).

    A row's next look (`next_check_at`) is written and committed BEFORE its lookups, so a row that
    errors, times out or is refused cannot stay at the head of the queue and starve the others.
    Rows the name is refused for (`domain_in_use`, `domain_unavailable`) become `failed` with that
    code and leave the sweep; the owner can re-check after the other claim is gone."""
    if not dns_check.target_host():
        return {"checked": 0}
    started = time.monotonic()
    now = now or datetime.now(UTC)
    counts = {"checked": 0, "expired": 0, "failed": 0, "activated": 0, "errors": 0}
    # Each tenant's rows are numbered oldest-due first and cut BEFORE the batch limit, so the ones
    # left for later take no room from other tenants.
    oldest = (SiteDomain.next_check_at.asc().nullsfirst(), SiteDomain.id)
    turns = (
        select(
            SiteDomain.id,
            SiteDomain.next_check_at,
            func.row_number()
            .over(partition_by=SiteDomain.tenant_id, order_by=oldest)
            .label("turn"),
        )
        .where(
            SiteDomain.kind == DomainKind.CUSTOM,
            SiteDomain.status.in_(list(SWEEP_INTERVALS)),
            or_(SiteDomain.next_check_at.is_(None), SiteDomain.next_check_at <= now),
        )
        .subquery()
    )
    due = (
        db.execute(
            select(turns.c.id)
            .where(turns.c.turn <= SWEEP_PER_TENANT)
            .order_by(turns.c.next_check_at.asc().nullsfirst(), turns.c.id)
            .limit(batch)
        )
        .scalars()
        .all()
    )
    service = DomainService(db)
    for domain_id in due:
        if time.monotonic() - started >= SWEEP_BUDGET_S:
            break  # before anything is written to the row: it stays due for the next run
        slot, failures = service._take_sweep_slot(domain_id, now)
        if slot is None:
            continue
        forward = slot.status == DomainStatus.ACTIVE or tenant_has(
            db, slot.tenant_id, "custom_domain"
        )  # no plan: claims still expire and a lost proof still runs out, nothing moves forward
        try:
            observation = gather_bounded(slot, forward)
            row = service._apply_locked(slot, observation, SYSTEM, now, forward)
        except SiteError as exc:  # a hold or a lost race for the name, or the row was removed
            _undo(db)
            counts["errors"] += 1
            if exc.code in SUPPORT_CODES:
                service._park(slot, exc.code, now)
                counts["failed"] += 1
            continue
        except Exception:  # noqa: BLE001 - one bad row must not stop the sweep
            _undo(db)
            logger.exception("domain sweep failed for {}", domain_id)
            counts["errors"] += 1
            service._back_off(slot, failures, now)
            continue
        counts["checked"] += 1
        if row.status != slot.status:
            if row.status == DomainStatus.ACTIVE:
                counts["activated"] += 1
            elif row.status == DomainStatus.FAILED:
                counts["expired" if row.failure_code == "claim_expired" else "failed"] += 1
    if any(counts[k] for k in ("expired", "failed", "activated", "errors")):
        logger.info("site domain sweep: {}", counts)
    return counts
