"""Shared "settle a successful charge" core, used by every billing provider.

The Paystack ``charge.success`` handler keeps its own flow (and calls the helpers here);
Flutterwave settles through :func:`settle_successful_charge`. Money is integer minor units.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from loguru import logger
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.billing_flag import BillingReviewFlag
from app.db.models.payment import PaymentTransaction
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant
from app.services.billing import enterprise
from app.services.billing.currency import (
    confirm_billing_currency,
    has_active_paid_subscription,
    normalize_country,
)
from app.services.billing.money import normalize_currency, tenant_currency
from app.services.billing.payment_data import get_billing_meta
from app.services.billing.providers.base import VerifiedCharge
from app.services.referral import rewards as referral_rewards
from app.services.subscription_service import SubscriptionService

USD_GRACE = timedelta(days=3)
NON_NG_CARD_ON_NAIRA = "non_ng_card_on_naira"
CURRENCY_LOCKED_FLAG = "currency_locked_charge_refused"
CURRENCY_LOCKED_ERROR = "Charge currency differs from the active subscription's billing currency"


def violates_currency_lock(tenant: Tenant, currency: object, paid_at: datetime) -> bool:
    """Spec §16 soft lock at settlement: an active paid period only takes its own currency.

    A checkout started before another one settled (an abandoned link paid later) must not flip
    the tenant's currency/provider while the other provider's subscription is still live.
    """
    return has_active_paid_subscription(tenant, paid_at) and normalize_currency(
        currency
    ) != tenant_currency(tenant)


def period_length(billing_cycle: str) -> timedelta:
    """Length of one paid period: annual 365 days, anything else (monthly) 30 days."""
    return timedelta(days=365) if billing_cycle == "annual" else timedelta(days=30)


def create_referral_reward(db: Session, transaction: PaymentTransaction) -> UUID | None:
    """Create the referral reward for a just-settled payment, without ever affecting it.

    Runs inside a SAVEPOINT and swallows every failure (including a failed SQL statement,
    which would otherwise abort the Postgres transaction): the payment, the upgrade and the
    history row are already in the session and must still commit. Logs ids only. A reward lost
    here is recreated by the daily ``reconcile_missing_rewards`` job, because a replay of this
    event returns early and would never retry it.

    Returns the id of the reward this call newly created, or ``None`` (not earned, already
    rewarded, or a swallowed failure), so the caller sends the conversion notice once, after
    its own commit.
    """
    tenant_id, reference, paid_at = (
        transaction.tenant_id,
        transaction.reference,
        transaction.paid_at,
    )
    reward_id: UUID | None = None
    try:
        with db.begin_nested():
            reward = referral_rewards.create_reward_for_first_payment(
                db, tenant_id, reference, paid_at
            )
            if reward is not None:
                reward_id = reward.id  # read inside the block: attributes expire on release
    except Exception as exc:  # noqa: BLE001 - rewarding must never break the payment path
        logger.error(
            f"Referral reward creation failed for tenant {tenant_id}, payment {reference}: "
            f"{type(exc).__name__}"
        )
        return None
    return reward_id


def _is_earliest_success(db: Session, transaction: PaymentTransaction) -> bool:
    """True when no other successful Naira payment of the tenant precedes this one.

    Ordered by ``paid_at``, ties broken by ``created_at``; the transaction itself is excluded.
    """
    if transaction.paid_at is None:
        return False
    earlier = db.scalar(
        select(PaymentTransaction.id)
        .where(
            PaymentTransaction.tenant_id == transaction.tenant_id,
            PaymentTransaction.status == "success",
            PaymentTransaction.currency == "NGN",
            PaymentTransaction.id != transaction.id,
            PaymentTransaction.paid_at.is_not(None),
            or_(
                PaymentTransaction.paid_at < transaction.paid_at,
                and_(
                    PaymentTransaction.paid_at == transaction.paid_at,
                    PaymentTransaction.created_at < transaction.created_at,
                ),
            ),
        )
        .limit(1)
    )
    return earlier is None


def flag_foreign_card_on_first_naira_charge(
    db: Session,
    tenant_id: UUID,
    transaction: PaymentTransaction,
    card_country: str | None,
) -> BillingReviewFlag | None:
    """Raise one open review flag when a non-Nigerian card paid the tenant's first Naira charge.

    Never blocks or reverses the payment (the money is taken). The insert runs in a SAVEPOINT;
    the (tenant_id, reason) unique key makes it once-only, and a violation returns ``None``.
    """
    if transaction.currency != "NGN":
        return None
    country = normalize_country(card_country)
    if country is None or country == "NG":
        return None
    if not _is_earliest_success(db, transaction):
        return None
    try:
        with db.begin_nested():
            flag = BillingReviewFlag(
                tenant_id=tenant_id,
                payment_id=transaction.id,
                reason=NON_NG_CARD_ON_NAIRA,
                card_country=country,
                status="open",
            )
            db.add(flag)
        return flag
    except IntegrityError:
        return None


def raise_review_flag(
    db: Session, tenant_id: UUID, reason: str, payment_id: UUID | None = None
) -> BillingReviewFlag | None:
    """Make a manual step visible in the admin flags list. Does NOT commit (the caller does).

    One flag per (tenant, reason): an open one stays as it is (the log has the ids of every
    incident); a resolved one is reopened and pointed at the new payment, so a later incident is
    never lost behind the unique key. Ids only, never an e-mail.
    """
    existing = db.execute(
        select(BillingReviewFlag)
        .where(BillingReviewFlag.tenant_id == tenant_id, BillingReviewFlag.reason == reason)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if existing is not None:
        if existing.status != "open":
            previous = existing.resolution or ""
            existing.status = "open"
            existing.payment_id = payment_id
            existing.reviewed_by = None
            existing.reviewed_at = None
            existing.resolution = f"(reopened) previous resolution: {previous}"[:2000]
        return existing
    try:
        with db.begin_nested():
            flag = BillingReviewFlag(
                tenant_id=tenant_id, payment_id=payment_id, reason=reason, status="open"
            )
            db.add(flag)
        return flag
    except IntegrityError:
        return None


def settle_successful_charge(
    db: Session,
    transaction: PaymentTransaction,
    charge: VerifiedCharge,
    *,
    actor_name: str,
) -> UUID | None:
    """Apply a verified successful charge to its pending transaction and the tenant.

    The caller holds the transaction row lock and has checked ``transaction.status != "success"``.
    Atomic and does NOT commit: the upgrade runs with ``commit=False`` (flush only), so the
    status, tier, period, provider, currency and history row all commit together in the caller,
    which then sends the referral conversion notice for the returned reward id. Any exception
    propagates with nothing committed (the caller should roll back, leaving the transaction
    pending). The caller decides what to do: a deterministic failure (e.g. an invalid tier) must
    be recorded and answered with a 200, not retried forever.
    """
    now = datetime.now(UTC)
    paid_at = charge.paid_at or now

    if enterprise.has_offer(transaction):
        # Defence in depth: the callers check (and refuse gracefully) before settling. This
        # locks the offer and refuses a second settlement however this function is reached.
        reason = enterprise.offer_refusal(
            db, transaction, amount=charge.amount, currency=charge.currency, paid_at=paid_at
        )
        if reason is not None:
            raise enterprise.OfferRefusedError(reason)

    transaction.status = "success"
    transaction.paid_at = paid_at
    transaction.customer_email = charge.customer_email or transaction.customer_email
    transaction.provider_transaction_id = charge.transaction_id
    transaction.channel = "card"

    tenant = db.query(Tenant).filter(Tenant.id == transaction.tenant_id).first()
    previous_tier = tenant.subscription_tier if tenant else None
    previous_status = tenant.subscription_status if tenant else None

    SubscriptionService(db).upgrade_subscription(
        tenant_id=transaction.tenant_id,
        tier=transaction.tier,
        billing_cycle=transaction.billing_cycle,
        commit=False,
    )
    logger.info(
        f"Upgraded tenant {transaction.tenant_id} to {transaction.tier} {transaction.billing_cycle}"
    )

    if enterprise.has_offer(transaction):
        # Same transaction as the tier write: a paid offer can never settle a second time.
        enterprise.mark_offer_paid(db, transaction)

    tenant = db.query(Tenant).filter(Tenant.id == transaction.tenant_id).first()
    if tenant is not None:
        if transaction.provider == "flutterwave":
            tenant.subscription_starts_at = paid_at
            tenant.subscription_ends_at = (
                paid_at + period_length(transaction.billing_cycle) + USD_GRACE
            )
        tenant.billing_provider = transaction.provider
        confirm_billing_currency(tenant, transaction.currency, paid_at)  # type: ignore[arg-type]

    event_metadata: dict = {
        "transaction_reference": transaction.reference,
        "amount": transaction.amount,
        "billing_cycle": transaction.billing_cycle,
    }
    credit = get_billing_meta(transaction).get("upgrade_credit_minor")
    if isinstance(credit, int) and not isinstance(credit, bool):
        event_metadata["upgrade_credit_minor"] = credit  # USD mid-period upgrade credit

    db.add(
        SubscriptionHistory(
            tenant_id=transaction.tenant_id,
            action="upgrade",
            previous_tier=previous_tier,
            new_tier=transaction.tier,
            previous_status=previous_status,
            new_status="active",
            changed_by_type="webhook",
            changed_by_name=actor_name,
            reason=f"Payment successful for {transaction.tier} {transaction.billing_cycle}",
            event_metadata=event_metadata,
            payment_reference=transaction.reference,
        )
    )

    try:
        from app.services.promotional_grant_service import PromotionalGrantService

        PromotionalGrantService(db).mark_converted_for_tenant(
            tenant_id=transaction.tenant_id,
            paid_tier=transaction.tier,
            paid_billing_cycle=transaction.billing_cycle,
        )
    except Exception as promo_exc:  # noqa: BLE001 - never breaks the payment path
        logger.error(
            f"Promo conversion mark failed for tenant {transaction.tenant_id}: {promo_exc}"
        )

    new_reward_id = create_referral_reward(db, transaction)

    try:
        flag_foreign_card_on_first_naira_charge(
            db, transaction.tenant_id, transaction, charge.card_country
        )
    except Exception as exc:  # noqa: BLE001 - a review flag must never break the payment path
        logger.error(
            f"Foreign-card flag failed for tenant {transaction.tenant_id}: {type(exc).__name__}"
        )

    return new_reward_id
