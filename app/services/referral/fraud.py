"""Fraud flags for referral rewards: signals for an admin to review, never a reason to block.

``evaluate_flags`` is called inside the first-payment webhook transaction (flag-and-hold: a flagged
reward is held for review, the signup and the payment always go through). It is therefore
read-only, issues a handful of small queries, and is tolerant of odd stored data: a malformed
domain or payload is skipped, never raised. It does not swallow database errors, which would leave
a Postgres transaction aborted behind the caller's back; those propagate.

A person who runs several different businesses is legitimate, so sharing a *marketer* is never a
flag by itself; the signals are shared infrastructure (domain, card, origin), self-referral, and
unnatural signup volume.
"""

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.payment import PaymentTransaction
from app.db.models.referral import ReferralAttribution, SignupOrigin
from app.db.models.tenant import Tenant
from app.services.billing.payment_data import payload_fingerprint
from app.services.referral.domains import tenant_domain_sources

SHARED_DOMAIN = "shared_domain"
SHARED_CARD = "shared_card"
SHARED_ORIGIN = "shared_origin"
SELF_REFERRAL = "self_referral"
MARKETER_BURST = "marketer_burst"

# Fixed order of the returned reasons.
FLAG_ORDER = (SHARED_DOMAIN, SHARED_CARD, SHARED_ORIGIN, SELF_REFERRAL, MARKETER_BURST)

BURST_WINDOW = timedelta(hours=24)
BURST_THRESHOLD = 10  # strictly more than this many attributions in the window flags


@dataclass(frozen=True)
class SharedDomainMatch:
    """Another tenant that shares a registrable domain with the one under review."""

    other_tenant_id: UUID
    other_tenant_name: str  # the other tenant's display name
    domain: str  # the shared registrable domain
    # Evidence sources ("audit", "knowledge_url", "widget"), sorted, through which the domain was
    # found for the other tenant / for the tenant under review. Lets an admin discount weak
    # evidence (e.g. only a widget host or a knowledge url).
    sources: tuple[str, ...]
    own_sources: tuple[str, ...]


def shared_domain_tenants(db: Session, tenant_id: UUID) -> list[SharedDomainMatch]:
    """Every other tenant (referred or not, any marketer) sharing a domain with ``tenant_id``.

    One entry per (other tenant, domain), sorted by tenant name, then domain, then tenant id.
    """
    all_sources = tenant_domain_sources(db)
    mine = all_sources.get(tenant_id, {})
    if not mine:
        return []
    pairs = {
        (other_id, domain)
        for other_id, domains in all_sources.items()
        if other_id != tenant_id
        for domain in domains.keys() & mine.keys()
    }
    if not pairs:
        return []
    names = dict(
        db.execute(
            select(Tenant.id, Tenant.display_name).where(Tenant.id.in_({p[0] for p in pairs}))
        ).all()
    )
    matches = [
        SharedDomainMatch(
            oid,
            names.get(oid) or "",
            domain,
            tuple(sorted(all_sources[oid][domain])),
            tuple(sorted(mine[domain])),
        )
        for oid, domain in pairs
    ]
    return sorted(matches, key=lambda m: (m.other_tenant_name, m.domain, str(m.other_tenant_id)))


def _card_fingerprints(rows) -> set[str]:
    """Card fingerprints of the given ``(card_fingerprint_hash, paystack_data)`` rows.

    The stored keyed hash is what counts. A row ``scripts/migrate_paystack_data.py`` has not
    reached yet still has the payload in the legacy plaintext column: its fingerprint is
    derived from that, so the check works before, during and after the migration.
    """
    fingerprints: set[str] = set()
    for stored, legacy_payload in rows:
        try:
            fingerprint = stored or payload_fingerprint(legacy_payload)
        except Exception:  # noqa: BLE001 - one bad row must not hide the others
            logger.warning("fraud flags: unreadable payment fingerprint; skipping it")
            continue
        if fingerprint:
            fingerprints.add(fingerprint)
    return fingerprints


def _shares_card(db: Session, tenant_id: UUID, marketer_id: UUID) -> bool:
    """Same card on a successful payment of another tenant of the same marketer."""
    columns = (PaymentTransaction.card_fingerprint_hash, PaymentTransaction.paystack_data)
    mine = _card_fingerprints(
        db.execute(
            select(*columns).where(
                PaymentTransaction.tenant_id == tenant_id,
                PaymentTransaction.status == "success",
            )
        )
    )
    if not mine:
        return False
    theirs = _card_fingerprints(
        db.execute(
            select(*columns)
            .join(
                ReferralAttribution, ReferralAttribution.tenant_id == PaymentTransaction.tenant_id
            )
            .where(
                ReferralAttribution.marketer_id == marketer_id,
                PaymentTransaction.tenant_id != tenant_id,
                PaymentTransaction.status == "success",
            )
        )
    )
    return bool(mine & theirs)


def _shares_origin(db: Session, tenant_id: UUID, marketer_id: UUID) -> bool:
    """Another tenant of the same marketer signed up from the same (hashed) IP + user agent."""
    own_hash = db.scalar(
        select(SignupOrigin.origin_hash).where(SignupOrigin.tenant_id == tenant_id)
    )
    if not own_hash:
        return False
    return (
        db.scalar(
            select(SignupOrigin.id)
            .join(ReferralAttribution, ReferralAttribution.tenant_id == SignupOrigin.tenant_id)
            .where(
                ReferralAttribution.marketer_id == marketer_id,
                SignupOrigin.tenant_id != tenant_id,
                SignupOrigin.origin_hash == own_hash,
            )
            .limit(1)
        )
        is not None
    )


def _is_burst(db: Session, attribution: ReferralAttribution) -> bool:
    """True when the marketer has more than 10 attributions in the 24 hours up to this one.

    Window: ``attributed_at`` of this tenant's attribution, looking back 24 hours; both ends are
    inclusive (``attribution - 24h <= attributed_at <= attribution``). The tenant's own
    attribution is counted, so the 11th referred signup inside the window is flagged and the 10th
    is not ("more than 10" is strictly greater). Signups after this attribution are not counted.
    """
    end = attribution.attributed_at
    count = db.scalar(
        select(func.count(ReferralAttribution.id)).where(
            ReferralAttribution.marketer_id == attribution.marketer_id,
            ReferralAttribution.attributed_at >= end - BURST_WINDOW,
            ReferralAttribution.attributed_at <= end,
        )
    )
    return (count or 0) > BURST_THRESHOLD


def evaluate_flags(db: Session, tenant_id: UUID) -> list[str]:
    """Reasons to hold the tenant's reward for review, in the fixed order of ``FLAG_ORDER``.

    ``shared_domain`` applies to any tenant. The rest compare against other tenants of the *same*
    marketer (or the marketer's behaviour), so an unattributed tenant gets none of them.
    Read-only; returns ``[]`` for an unknown tenant.
    """
    flags: list[str] = []
    if shared_domain_tenants(db, tenant_id):
        flags.append(SHARED_DOMAIN)

    attribution = db.scalar(
        select(ReferralAttribution).where(ReferralAttribution.tenant_id == tenant_id)
    )
    if attribution is None:
        return flags

    if _shares_card(db, tenant_id, attribution.marketer_id):
        flags.append(SHARED_CARD)
    if _shares_origin(db, tenant_id, attribution.marketer_id):
        flags.append(SHARED_ORIGIN)
    if attribution.self_referral:
        flags.append(SELF_REFERRAL)
    if _is_burst(db, attribution):
        flags.append(MARKETER_BURST)
    return flags
