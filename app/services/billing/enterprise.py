"""Enterprise by member count: quote, the admin-created offer, and its settlement rules.

Price (owner decision 2026-11-08, spec §16): NGN 300_000 kobo / USD 300 cents per member per
month; annual = 10 x monthly. Enterprise pays by card, in the tenant's own currency, through a
custom provider plan an admin creates on demand (an "offer"). All money is integer minor units;
the amount is always computed here from members + cycle + currency, never taken from a client.

Offer lifecycle: ``open`` -> ``paid`` (settled once, never again) or ``void`` (replaced by a newer
offer). A tenant has one open offer at most. Expiry (``ENTERPRISE_OFFER_TTL_DAYS``) is judged
lazily from ``created_at``; payment is judged at the moment the customer paid, not when we verify.

Lock order, wherever more than one row is locked: payment transaction -> tenant -> offer. Offer
creation locks tenant -> offer (it never locks a payment row).
"""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from loguru import logger
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models.enterprise_offer import EnterpriseOffer
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant
from app.services.billing import registry
from app.services.billing.currency import TenantNotFoundError
from app.services.billing.money import Currency, format_money, tenant_currency
from app.services.enhanced_audit_service import EnhancedAuditService
from app.services.plan_catalog import (
    ENTERPRISE_NGN_KOBO_PER_MEMBER_MONTH,
    ENTERPRISE_USD_CENTS_PER_MEMBER_MONTH,
)
from app.utils.datetime import ensure_utc_aware

if TYPE_CHECKING:
    from app.db.models.payment import PaymentTransaction

ENTERPRISE_OFFER_TTL_DAYS = 14
# payment_transactions.amount is a 32-bit Integer (max 2_147_483_647): an offer above this could
# never be recorded as a payment, so it is refused up front.
MAX_AMOUNT_MINOR = 2_000_000_000
# The one currency each provider can take (also used by checkout).
PROVIDER_CURRENCY = {"paystack": "NGN", "flutterwave": "USD"}
_CYCLES = ("monthly", "annual")
# Billing review flag reasons (ids only, never an e-mail): a refused PAID Paystack charge, a
# Paystack subscription of a void offer that could not be disabled, and a previous subscription
# that could not be cancelled after an Enterprise settlement. Each needs a manual step.
REFUSED_CHARGE_FLAG = "enterprise_charge_refused"
SUBSCRIPTION_NOT_DISABLED_FLAG = "enterprise_subscription_not_disabled"
PREVIOUS_NOT_CANCELLED_FLAG = "enterprise_previous_subscription_not_cancelled"
TENANT_CURRENCY_CHANGED = "tenant_currency_changed"  # offer_refusal reason (log code)
OFFER_REFUSAL_MESSAGE = "Enterprise offer is not payable or does not match the charge"

__all__ = [
    "ENTERPRISE_OFFER_TTL_DAYS",
    "MAX_AMOUNT_MINOR",
    "PROVIDER_CURRENCY",
    "MembersTooLargeError",
    "OfferNotRecordedError",
    "OfferRefusedError",
    "OfferUnavailableError",
    "create_offer",
    "enterprise_quote",
    "get_open_offer",
    "offer_is_open_at",
    "offer_view",
    "summary_view",
]


class MembersTooLargeError(ValueError):
    """The computed total exceeds ``MAX_AMOUNT_MINOR``."""


class OfferUnavailableError(Exception):
    """No usable card provider is configured for the tenant's currency."""


class OfferNotRecordedError(Exception):
    """The provider plan exists but the offer could not be saved (an orphan plan, harmless)."""


class OfferRefusedError(Exception):
    """A charge cannot settle against its offer (defensive: callers check first)."""


# ---- pricing ----------------------------------------------------------------------------


def per_member_monthly(currency: Currency) -> int:
    return (
        ENTERPRISE_NGN_KOBO_PER_MEMBER_MONTH
        if currency == "NGN"
        else ENTERPRISE_USD_CENTS_PER_MEMBER_MONTH
    )


def enterprise_quote(currency: Currency, members: int, billing_cycle: str) -> dict[str, Any]:
    """The Enterprise price for ``members`` seats, in integer minor units."""
    if billing_cycle not in _CYCLES:
        raise ValueError(f"Unknown billing cycle: {billing_cycle!r}")
    if isinstance(members, bool) or not isinstance(members, int) or members < 1:
        raise ValueError("members must be a positive integer")
    rate = per_member_monthly(currency)
    monthly_total = rate * members
    total = monthly_total if billing_cycle == "monthly" else 10 * monthly_total
    return {
        "currency": currency,
        "members": members,
        "billing_cycle": billing_cycle,
        "per_member_monthly": rate,
        "monthly_total": monthly_total,
        "total": total,
        "total_display": format_money(total, currency),
    }


# ---- offer state ------------------------------------------------------------------------


def offer_is_open_at(offer: EnterpriseOffer, at: datetime) -> bool:
    """True when the offer is still ``open`` and ``at`` is within its TTL (inclusive)."""
    if offer.status != "open":
        return False
    created = ensure_utc_aware(offer.created_at)
    moment = ensure_utc_aware(at)
    if created is None or moment is None:
        return False
    return moment <= created + timedelta(days=ENTERPRISE_OFFER_TTL_DAYS)


def get_open_offer(
    db: Session, tenant_id: UUID, now: datetime | None = None
) -> EnterpriseOffer | None:
    """The tenant's open, unexpired offer, looked up by the tenant id only."""
    moment = now or datetime.now(UTC)
    rows = db.execute(
        select(EnterpriseOffer)
        .where(EnterpriseOffer.tenant_id == tenant_id, EnterpriseOffer.status == "open")
        .order_by(EnterpriseOffer.created_at.desc())
    ).scalars()
    return next((row for row in rows if offer_is_open_at(row, moment)), None)


def offer_view(offer: EnterpriseOffer) -> dict[str, Any]:
    """The admin shape (create / get)."""
    return {
        "offer_id": offer.id,
        "currency": offer.currency,
        "members": offer.members,
        "billing_cycle": offer.billing_cycle,
        "amount": int(offer.amount_minor),
        "amount_display": format_money(int(offer.amount_minor), offer.currency),  # type: ignore[arg-type]
        "provider": offer.provider,
        "status": offer.status,
    }


def summary_view(offer: EnterpriseOffer | None) -> dict[str, Any] | None:
    """The tenant shape for ``my-subscription`` (no provider, no status)."""
    if offer is None:
        return None
    view = offer_view(offer)
    del view["provider"], view["status"]
    return view


# ---- creation (admin) -------------------------------------------------------------------


async def create_offer(
    db: Session,
    tenant_id: UUID,
    members: int,
    billing_cycle: str,
    reason: str,
    admin_id: UUID,
    admin_name: str | None,
) -> EnterpriseOffer:
    """Create the provider plan, then store the offer and void the previous open one(s).

    Order (a provider call never runs under a lock): validate -> create the provider plan with
    no lock held -> ONE transaction that locks the tenant row, voids the previous open offers,
    inserts the offer, writes history and audit, and commits. Raises ``TenantNotFoundError``,
    ``MembersTooLargeError``, ``OfferUnavailableError`` (no provider for the currency),
    ``ProviderError`` (plan creation failed: nothing stored), ``SubscriptionChangedError`` (the
    tenant's currency changed meanwhile: nothing stored) and ``OfferNotRecordedError`` (commit
    failed after the plan exists; the orphan plan costs nothing and is logged by id).
    """
    from app.services.subscription_service import SubscriptionChangedError

    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise TenantNotFoundError("Tenant not found")
    currency = tenant_currency(tenant)
    quote = enterprise_quote(currency, members, billing_cycle)
    amount = quote["total"]
    if amount > MAX_AMOUNT_MINOR:
        raise MembersTooLargeError(str(members))

    provider = registry.provider_for_currency(currency, db)
    if provider is None:
        raise OfferUnavailableError(currency)
    provider_name = str(getattr(provider, "name", ""))
    supported = PROVIDER_CURRENCY.get(provider_name)
    if supported is not None and supported != currency:
        logger.error("Billing provider {} cannot take {} Enterprise plans", provider_name, currency)
        raise OfferUnavailableError(currency)

    offer_id = uuid4()
    plan_name = f"luran-enterprise-{currency}-{members}m-{billing_cycle}-{offer_id.hex[:8]}"
    plan_id = await provider.create_plan(plan_name, amount, billing_cycle, currency)

    now = datetime.now(UTC)
    try:
        locked = db.execute(
            select(Tenant)
            .where(Tenant.id == tenant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if locked is None:  # deleted during the provider call
            db.rollback()
            raise TenantNotFoundError("Tenant not found")
        if tenant_currency(locked) != currency:
            db.commit()  # release the lock; the plan is in the old currency
            logger.warning(
                "Tenant {} changed currency during Enterprise offer creation; plan {} orphaned",
                tenant_id,
                plan_id,
            )
            raise SubscriptionChangedError(str(tenant_id))

        voided = list(
            db.execute(
                select(EnterpriseOffer.id).where(
                    EnterpriseOffer.tenant_id == tenant_id, EnterpriseOffer.status == "open"
                )
            ).scalars()
        )
        if voided:
            db.execute(
                update(EnterpriseOffer)
                .where(EnterpriseOffer.id.in_(voided), EnterpriseOffer.status == "open")
                .values(status="void")
            )
        offer = EnterpriseOffer(
            id=offer_id,
            tenant_id=tenant_id,
            currency=currency,
            members=members,
            billing_cycle=billing_cycle,
            amount_minor=amount,
            provider=provider_name,
            provider_plan_id=plan_id,
            status="open",
            created_by=admin_id,
            created_at=now,
        )
        db.add(offer)
        detail = {
            "offer_id": str(offer_id),
            "currency": currency,
            "members": members,
            "billing_cycle": billing_cycle,
            "amount": amount,
            "provider": provider_name,
            "provider_plan_id": plan_id,
            "voided_offer_ids": [str(v) for v in voided],
        }
        db.add(
            SubscriptionHistory(
                tenant_id=tenant_id,
                action="enterprise_offer",
                previous_tier=locked.subscription_tier,
                new_tier=locked.subscription_tier,
                previous_status=locked.subscription_status,
                new_status=locked.subscription_status,
                changed_by_type="platform_admin",
                changed_by_id=admin_id,
                changed_by_name=admin_name,
                reason=reason,
                event_metadata=detail,
            )
        )
        # log_action commits: the voids, the offer, the history row and the audit row land together.
        EnhancedAuditService(db).log_action(
            action_type="enterprise_offer_created",
            performed_by_type="platform_admin",
            performed_by_id=admin_id,
            performed_by_name=admin_name,
            target_type="tenant",
            target_id=tenant_id,
            description=f"Enterprise offer created: {members} members, {billing_cycle}, {currency}",
            severity="high",
            metadata={**detail, "reason": reason},
            tenant_id=tenant_id,
        )
    except (TenantNotFoundError, SubscriptionChangedError):
        raise
    except Exception as exc:
        db.rollback()  # releases the lock; nothing of the offer stays
        logger.error(
            "Enterprise offer for tenant {} not recorded ({}); provider plan {} ({}) is an orphan",
            tenant_id,
            type(exc).__name__,
            plan_id,
            provider_name,
        )
        raise OfferNotRecordedError(str(tenant_id)) from None
    return offer


# ---- settlement -------------------------------------------------------------------------


def has_offer(transaction: "PaymentTransaction") -> bool:
    """True when the pending row was created for an Enterprise offer (carries ``offer_id``)."""
    data = transaction.paystack_data
    return isinstance(data, dict) and "offer_id" in data


def pending_plan_id(transaction: "PaymentTransaction") -> str | None:
    """The offer's custom provider plan id stored on the pending row, if any."""
    data = transaction.paystack_data
    value = data.get("provider_plan_id") if isinstance(data, dict) else None
    return value if isinstance(value, str) and value else None


def checkout_metadata(offer: EnterpriseOffer) -> dict[str, str]:
    """What the pending row carries so settlement can find and judge the offer."""
    return {"offer_id": str(offer.id), "provider_plan_id": offer.provider_plan_id}


def _lock_offer(db: Session, transaction: "PaymentTransaction") -> EnterpriseOffer | None:
    data = transaction.paystack_data if isinstance(transaction.paystack_data, dict) else {}
    try:
        offer_id = UUID(str(data.get("offer_id")))
    except ValueError:
        return None
    return db.execute(
        select(EnterpriseOffer)
        .where(EnterpriseOffer.id == offer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()


def offer_refusal(
    db: Session,
    transaction: "PaymentTransaction",
    *,
    amount: Any,
    currency: Any,
    paid_at: datetime,
) -> str | None:
    """Lock the row's offer (FOR UPDATE) and say why this charge cannot settle it, else None.

    The reason is a short code for the log. The charge must match the offer exactly in amount and
    currency, the offer must be ``open``, unexpired at ``paid_at`` and belong to the row's tenant,
    and the pending row itself must agree with the offer.
    """
    offer = _lock_offer(db, transaction)
    if offer is None:
        return "offer_not_found"
    if offer.tenant_id != transaction.tenant_id:
        return "tenant_mismatch"
    if offer.status != "open":
        return f"offer_{offer.status}"
    if not offer_is_open_at(offer, paid_at):
        return "offer_expired"
    tenant = db.get(Tenant, transaction.tenant_id)
    if tenant is None or tenant_currency(tenant) != offer.currency:
        # The tenant's currency moved after the checkout started (an admin override): paying
        # this must not settle, or it would silently undo that override.
        return TENANT_CURRENCY_CHANGED
    if (
        isinstance(amount, bool)
        or not isinstance(amount, int)
        or amount != offer.amount_minor
        or currency != offer.currency
    ):
        return "amount_mismatch"
    if (
        transaction.tier != "enterprise"
        or transaction.billing_cycle != offer.billing_cycle
        or transaction.amount != offer.amount_minor
        or transaction.currency != offer.currency
    ):
        return "row_mismatch"
    return None


def void_offer_for_plan(db: Session, plan_code: object) -> EnterpriseOffer | None:
    """The VOID Paystack offer behind ``plan_code``, only when every offer with that plan is void.

    An open, paid or expired-but-unsettled offer on the plan means a payment may still be (or
    already was) legitimately settled, so nothing is returned and the subscription is left alone.
    """
    if not isinstance(plan_code, str) or not plan_code:
        return None
    offers = list(
        db.execute(
            select(EnterpriseOffer)
            .where(
                EnterpriseOffer.provider == "paystack",
                EnterpriseOffer.provider_plan_id == plan_code,
            )
            .order_by(EnterpriseOffer.created_at.desc())
        ).scalars()
    )
    if not offers or any(o.status != "void" for o in offers):
        return None
    return offers[0]


def mark_offer_paid(db: Session, transaction: "PaymentTransaction") -> None:
    """Mark the row's offer paid with our reference. Call inside the settlement transaction,
    after ``offer_refusal`` returned None (the offer row is already locked)."""
    offer = _lock_offer(db, transaction)
    if offer is None or offer.status != "open":
        raise OfferRefusedError("offer_not_open")
    offer.status = "paid"
    offer.paid_reference = transaction.reference
