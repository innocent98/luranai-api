"""Provider-routed checkout: start (initialize) and complete (verify) a subscription payment.

Currency follows the spec §16 soft lock: while the tenant holds an active paid subscription its
own currency and provider apply; otherwise the checkout country decides (Nigeria pays NGN,
everywhere else USD). With no usable country the answer is USD (owner ruling 2026-11-08,
"default to USD"): the tenant's stored currency is not consulted. Money is integer minor units
(kobo / cents).

Paystack (NGN) keeps today's flow: the webhook settles, verify is for UI feedback only.
Flutterwave (USD) settles here, server-side, after re-verifying the charge with the provider.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.payment import PaymentTransaction
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant
from app.services.billing import enterprise, registry, settlement
from app.services.billing.currency import (
    currency_for_country,
    has_active_paid_subscription,
)
from app.services.billing.money import Currency, plan_price_minor, tenant_currency
from app.services.billing.payment_data import get_billing_meta
from app.services.billing.providers.base import CheckoutSession, ProviderError, VerifiedCharge
from app.services.billing.settlement import period_length, settle_successful_charge
from app.services.billing.upgrade_credit import (
    CREDIT_INVALID_ERROR,
    credit_is_valid,
    credit_metadata,
    first_charge_minor,
    unused_credit_minor,
    void_other_credited_pending,
)
from app.services.plan_catalog import TIER_RANK
from app.services.plan_service import PlanService
from app.services.referral import notifications as referral_notifications
from app.services.webhook_handler_service import WebhookHandlerService
from app.utils.datetime import ensure_utc_aware

PREVIOUS_SUBSCRIPTION_FLAG = "previous_subscription_not_cancelled"
PREVIOUS_SUBSCRIPTION_UNCHANGED_FLAG = "previous_subscription_unchanged"
PAID_TIERS = ("lite", "professional", "growth")
_TIER_RANK = TIER_RANK  # Free is the floor: it may buy any paid tier
# A lapsed tenant may buy any paid tier again. Paystack/NGN keeps today's rule except for
# canceled/expired (a recorded, deliberate relaxation); the Flutterwave path also relaxes
# past_due.
_LAPSED_STATUSES_PAYSTACK = {"canceled", "expired"}
_LAPSED_STATUSES_FLUTTERWAVE = {"canceled", "expired", "past_due"}
_PROVIDER_CURRENCY = enterprise.PROVIDER_CURRENCY
_FW_TRANSACTION_ID = re.compile(r"[0-9]{1,20}")

ENTERPRISE_OFFER_REQUIRED_ERROR = (
    "Enterprise needs an offer from our team first. Contact sales to get your Enterprise offer."
)
ENTERPRISE_CYCLE_ERROR = "The billing cycle does not match your Enterprise offer."
ENTERPRISE_STALE_ERROR = (
    "Your Enterprise offer is no longer valid for your billing currency. "
    "Contact sales for a new offer."
)
MISMATCH_ERROR = "Charge did not match the checkout (status, reference, currency or amount)"
SETTLE_ERROR = "Settlement failed; retry or reconcile manually"
DOWNGRADE_ERROR = (
    "Lower-tier changes must use the downgrade flow. "
    "Please use the downgrade page to move to a lower plan."
)


class CheckoutUnavailable(Exception):
    """No usable provider is configured for the checkout currency."""


class CheckoutMismatch(Exception):
    """The provider's charge does not match the pending checkout; nothing was activated."""


class CheckoutSettleError(Exception):
    """Settlement failed for a non-provider reason; the row is left pending."""


class InvalidTransactionReference(Exception):
    """Missing or malformed provider transaction id."""


class TransactionNotFound(Exception):
    """No payment transaction with this reference."""


class TransactionForbidden(Exception):
    """The transaction belongs to another tenant."""


@dataclass(frozen=True)
class CheckoutOutcome:
    """Result of ``complete_checkout``.

    ``charge`` is the provider's fresh verification (Paystack path, for UI feedback) or the
    one just settled (Flutterwave); ``None`` when the transaction was already settled.
    """

    transaction: PaymentTransaction
    charge: VerifiedCharge | None = None


def _utcnow() -> datetime:
    return datetime.now(UTC)


def checkout_currency(tenant: Tenant, checkout_country: str | None, now: datetime) -> Currency:
    """Spec §16 soft lock. An active paid subscription keeps its currency; otherwise the
    country decides, and a missing or invalid country means USD (``currency_for_country``)."""
    if has_active_paid_subscription(tenant, now):
        return tenant_currency(tenant)
    return currency_for_country(checkout_country)


def _check_tier_rule(
    tenant: Tenant, requested_tier: str, provider_name: str | None, now: datetime
) -> None:
    """Active tenants may only move up; a lapsed one may buy any paid tier again.

    What counts as lapsed depends on the resolved provider (see the module constants), so this
    runs after the checkout currency and provider are known. On the Flutterwave path a period
    that has ended counts as lapsed whatever the status says: a cancelled or downgrade-scheduled
    tenant stays ``active`` until a job flips it, and must be able to re-buy meanwhile.
    """
    if provider_name == "flutterwave":
        if tenant.subscription_status in _LAPSED_STATUSES_FLUTTERWAVE:
            return
        ends_at = ensure_utc_aware(tenant.subscription_ends_at)
        if ends_at is not None and ends_at <= now:
            return
    elif tenant.subscription_status in _LAPSED_STATUSES_PAYSTACK:
        return
    if _TIER_RANK.get(requested_tier, -1) <= _TIER_RANK.get(str(tenant.subscription_tier), -1):
        raise ValueError(DOWNGRADE_ERROR)


def _upgrade_credit(
    db: Session, tenant: Tenant, currency: Currency, new_price_minor: int, now: datetime
) -> int:
    """Credit (USD cents) for the unused part of an active Flutterwave period; else 0."""
    if (
        currency != "USD"
        or tenant.subscription_status != "active"
        or tenant.subscription_tier not in PAID_TIERS
        or tenant.billing_provider != "flutterwave"
        or tenant.subscription_starts_at is None
    ):
        return 0
    cycle = str(tenant.billing_cycle or "monthly")
    start = ensure_utc_aware(tenant.subscription_starts_at)
    if start is None:
        return 0
    old_plan = PlanService(db).get_plan(str(tenant.subscription_tier))
    old_price = plan_price_minor(old_plan, "USD", cycle)
    return unused_credit_minor(old_price, start, start + period_length(cycle), now)


async def start_checkout(
    db: Session,
    tenant: Tenant,
    user_email: str,
    tier: str,
    billing_cycle: str,
    callback_url: str,
    checkout_country: str | None,
) -> CheckoutSession:
    """Create the provider checkout and the pending ``PaymentTransaction``.

    Raises ``ValueError`` (tier rule / provider-side validation), ``CheckoutUnavailable`` and
    ``ProviderError``.
    """
    now = _utcnow()
    if tier == "enterprise":
        return await _start_enterprise_checkout(
            db, tenant, user_email, billing_cycle, callback_url, now
        )
    currency = checkout_currency(tenant, checkout_country, now)
    provider = registry.provider_for_currency(currency, db)
    if provider is None:
        raise CheckoutUnavailable(currency)
    provider_name = getattr(provider, "name", None)
    supported = _PROVIDER_CURRENCY.get(str(provider_name))
    if supported is not None and supported != currency:
        # Misconfiguration (e.g. BILLING_PROVIDER_USD=paystack): the provider cannot take this
        # currency, so checkout is unavailable rather than a provider failure.
        logger.error("Billing provider {} cannot take {} checkouts", provider_name, currency)
        raise CheckoutUnavailable(currency)
    _check_tier_rule(tenant, tier, provider_name, now)

    credit = 0
    if currency == "NGN":
        # Today's flow: the amount comes from PaystackService.
        reference = ""
        amount_minor = None
    else:
        reference = f"luran_usd_{tenant.id.hex[:8]}_{uuid4().hex[:12]}"
        new_price = plan_price_minor(PlanService(db).get_plan(tier), "USD", billing_cycle)
        credit = _upgrade_credit(db, tenant, currency, new_price, now)
        amount_minor = first_charge_minor(new_price, credit) if credit else new_price
    # Pinned to the subscription it was computed from: settlement refuses it once that period
    # or subscription has changed (credit_is_valid) and records it in the history. Written in
    # the same commit as the row, so a credited amount never exists without its marker.
    credit_data = credit_metadata(credit, tenant, now) if credit else None

    try:
        session = await provider.initialize_subscription(
            tenant_id=str(tenant.id),
            email=user_email,
            tier=tier,
            billing_cycle=billing_cycle,
            currency=currency,
            amount_minor=amount_minor,
            reference=reference,
            callback_url=callback_url,
        )
    except ProviderError as exc:
        if str(exc) == "checkout_unavailable":
            # The provider is not configured for this plan (e.g. no FLUTTERWAVE_PLAN_<TIER>_<CYCLE>)
            # or has no key: unavailable, not a provider failure.
            logger.error("Billing provider {} is not configured for this checkout", provider_name)
            raise CheckoutUnavailable(currency) from exc
        raise

    WebhookHandlerService(db).create_transaction(
        tenant_id=tenant.id,
        reference=session.reference,
        amount=session.amount,
        tier=tier,
        billing_cycle=billing_cycle,
        customer_email=user_email,
        currency=session.currency,
        provider=session.provider,
        billing_meta=credit_data,
    )
    return session


async def _start_enterprise_checkout(
    db: Session,
    tenant: Tenant,
    user_email: str,
    billing_cycle: str,
    callback_url: str,
    now: datetime,
) -> CheckoutSession:
    """Checkout for the tenant's open Enterprise offer.

    The offer is looked up by the authenticated tenant only. Currency, provider, plan and amount
    come from the offer, never from the request or ``checkout_country``. The tier rule and the
    upgrade credit do not apply (the offer is the price). The pending row carries the offer id so
    settlement can lock and judge it.
    """
    offer = enterprise.get_open_offer(db, tenant.id, now)
    if offer is None:
        raise ValueError(ENTERPRISE_OFFER_REQUIRED_ERROR)
    if billing_cycle != offer.billing_cycle:
        raise ValueError(ENTERPRISE_CYCLE_ERROR)
    currency: Currency = offer.currency  # type: ignore[assignment]
    if tenant_currency(tenant) != currency:
        raise ValueError(ENTERPRISE_STALE_ERROR)
    provider = registry.provider_for_currency(currency, db)
    if provider is None or getattr(provider, "name", None) != offer.provider:
        # The configuration changed since the offer was made: its plan lives at another provider.
        logger.error(
            "Enterprise offer {} (tenant {}) is for provider {} but {} is configured",
            offer.id,
            tenant.id,
            offer.provider,
            getattr(provider, "name", None),
        )
        raise CheckoutUnavailable(currency)
    offer_id, amount, plan_id = offer.id, int(offer.amount_minor), offer.provider_plan_id
    metadata = enterprise.checkout_metadata(offer)
    # Flutterwave takes our reference; Paystack makes its own (`luran_ent_...`) and we use it.
    reference = (
        f"luran_usd_{tenant.id.hex[:8]}_{uuid4().hex[:12]}"
        if offer.provider == "flutterwave"
        else ""
    )

    session = await provider.initialize_subscription(
        tenant_id=str(tenant.id),
        email=user_email,
        tier="enterprise",
        billing_cycle=billing_cycle,
        currency=currency,
        amount_minor=amount,
        reference=reference,
        callback_url=callback_url,
        plan_id=plan_id,
    )
    if session.amount != amount or session.currency != currency:
        logger.error("Provider checkout for Enterprise offer {} did not match the offer", offer_id)
        raise ProviderError("Payment provider error")

    WebhookHandlerService(db).create_transaction(
        tenant_id=tenant.id,
        reference=session.reference,
        amount=amount,
        tier="enterprise",
        billing_cycle=billing_cycle,
        customer_email=user_email,
        currency=currency,
        provider=session.provider,
        billing_meta=metadata,
    )
    return session


def _mark_failed(db: Session, transaction_id: UUID, message: str = MISMATCH_ERROR) -> None:
    transaction = db.get(PaymentTransaction, transaction_id)
    if transaction is not None and transaction.status != "success":
        transaction.status = "failed"
        transaction.error_message = message
    db.commit()


def _record_settle_error(db: Session, transaction_id: UUID) -> None:
    transaction = db.get(PaymentTransaction, transaction_id)
    if transaction is not None and transaction.status != "success":
        transaction.error_message = SETTLE_ERROR
    db.commit()


def _add_history_note(db: Session, reference: str, key: str, value: str) -> None:
    row = db.execute(
        select(SubscriptionHistory)
        .where(
            SubscriptionHistory.payment_reference == reference,
            SubscriptionHistory.action == "upgrade",
        )
        .order_by(SubscriptionHistory.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is not None:
        row.event_metadata = {**(row.event_metadata or {}), key: value}


def held_by_other_tenant(db: Session, subscription_id: str, tenant_id: UUID) -> bool:
    """True when another tenant row already references this provider subscription id.

    Shared rule: a subscription another tenant holds is never cancelled or bound on behalf of
    this one (checkout cleanup, the swap, and the USD cancel).
    """
    return (
        db.scalar(
            select(Tenant.id)
            .where(Tenant.provider_subscription_id == subscription_id, Tenant.id != tenant_id)
            .limit(1)
        )
        is not None
    )


async def _lookup_new_subscription(
    db: Session,
    provider,
    *,
    tenant_id: UUID,
    transaction_id: UUID,
    tier: str,
    billing_cycle: str,
    stored_email: str | None,
    plan_id: str | None = None,
) -> str | None:
    """Find the subscription the checkout enrolled, or None when it cannot be trusted.

    The lookup key is ONLY the e-mail stored on the checkout row (taken from the authenticated
    user at initialize), never the payer-supplied e-mail on the charge: a payer who types
    someone else's address must not be able to make us cancel or bind that person's subscription.
    A subscription another tenant already references is never returned.
    """
    if not stored_email:
        return None
    # An Enterprise checkout enrolled the offer's custom plan, not a tier plan.
    plan_id = plan_id or provider.plan_id(tier, billing_cycle)
    new_id = await provider.find_subscription_id(stored_email, plan_id)
    if new_id is None:
        return None
    if held_by_other_tenant(db, new_id, tenant_id):
        logger.error(
            "Subscription found for transaction {} (tenant {}) is held by another tenant; "
            "not used",
            transaction_id,
            tenant_id,
        )
        return None
    return new_id


def _flag_previous_subscription(
    db: Session,
    tenant_id: UUID,
    transaction_id: UUID,
    reason: str = PREVIOUS_SUBSCRIPTION_FLAG,
) -> None:
    """The previous subscription was not cancelled: visible to an admin (ids only). Never raises."""
    try:
        settlement.raise_review_flag(db, tenant_id, reason, payment_id=transaction_id)
    except Exception as exc:  # noqa: BLE001 - the settlement stands; the error log is the record
        logger.error(
            "Review flag for the previous subscription of tenant {} (transaction {}) failed: {}",
            tenant_id,
            transaction_id,
            type(exc).__name__,
        )


async def _swap_provider_subscription(
    db: Session,
    provider,
    transaction: PaymentTransaction,
    stored_email: str | None,
    old_id: str | None,
) -> None:
    """Cancel the tenant's previous Flutterwave plan and record the new one. Best effort.

    Runs for ANY settled Flutterwave checkout, not only credited upgrades. ``old_id`` is read
    BEFORE settlement (which rewrites ``billing_provider``) and is only set when it was a
    Flutterwave subscription. ``stored_email`` is the checkout row's e-mail as it was BEFORE
    settlement (settlement overwrites it with the charge's e-mail). The old subscription is
    cancelled only when it differs from the new one and no other tenant holds it; any trouble
    raises a review flag and an ids-only error log (the settlement stands).
    """
    tenant = db.get(Tenant, transaction.tenant_id)
    if tenant is None:
        return
    tenant_id, transaction_id = tenant.id, transaction.id
    try:
        new_id = await _lookup_new_subscription(
            db,
            provider,
            tenant_id=tenant_id,
            transaction_id=transaction_id,
            tier=transaction.tier,
            billing_cycle=transaction.billing_cycle,
            stored_email=stored_email,
            plan_id=enterprise.pending_plan_id(transaction),
        )
    except Exception as exc:  # noqa: BLE001 - a missing id is resolved at cancel time
        logger.warning(
            "Looking up the new subscription for tenant {} (transaction {}, previous "
            "subscription {}) failed: {}",
            tenant_id,
            transaction_id,
            old_id,
            type(exc).__name__,
        )
        new_id = None
    cancelled = old_id is None
    if old_id is not None and new_id == old_id:
        # The lookup cannot tell the new subscription from the one already recorded: cancelling
        # could kill the one just bought, keeping it may leave two. Nothing is cancelled and an
        # admin must look (ids only).
        cancelled = True
        logger.error(
            "Subscription {} found for transaction {} (reference {}, tenant {}) is the one "
            "already recorded; nothing cancelled, check for a second live subscription",
            old_id,
            transaction_id,
            transaction.reference,
            tenant_id,
        )
        _add_history_note(db, transaction.reference, "old_subscription_cancel", "same_id")
        _flag_previous_subscription(
            db, tenant_id, transaction_id, PREVIOUS_SUBSCRIPTION_UNCHANGED_FLAG
        )
    elif old_id is not None and held_by_other_tenant(db, old_id, tenant_id):
        logger.error(
            "Previous subscription {} of tenant {} is held by another tenant; not cancelled "
            "(transaction {})",
            old_id,
            tenant_id,
            transaction_id,
        )
        _add_history_note(db, transaction.reference, "old_subscription_cancel", "held_by_other")
        _flag_previous_subscription(db, tenant_id, transaction_id)
    elif old_id is not None:
        try:
            await provider.cancel(old_id)
            cancelled = True
            _add_history_note(db, transaction.reference, "old_subscription_cancel", "ok")
        except Exception as exc:  # noqa: BLE001 - never undo a settled payment
            logger.error(
                "Cancelling previous subscription {} for tenant {} failed: {}",
                old_id,
                tenant_id,
                type(exc).__name__,
            )
            _add_history_note(db, transaction.reference, "old_subscription_cancel", "failed")
            _flag_previous_subscription(db, tenant_id, transaction_id)
    if new_id is not None:
        tenant.provider_subscription_id = new_id
        logger.info(
            "Bound subscription {} to tenant {} (transaction {}, previous subscription {})",
            new_id,
            tenant_id,
            transaction_id,
            old_id,
        )
    elif cancelled:
        # No id is recorded. It is resolved at cancel time (SubscriptionService.
        # cancel_usd_subscription looks it up with the authenticated user's e-mail; the row
        # e-mail is the payer's after settlement and is not trusted); until then renewals can
        # only be stopped manually.
        tenant.provider_subscription_id = None


async def _cancel_refused_subscription(
    db: Session,
    provider,
    *,
    tenant_id: UUID,
    transaction_id: UUID,
    tier: str,
    billing_cycle: str,
    stored_email: str | None,
    keep_ids: set[str | None],
    plan_id: str | None = None,
) -> None:
    """Best effort: cancel the subscription a refused PAID charge enrolled (payment_plan).

    The row is already failed and committed (no locks held). ``keep_ids`` are the tenant's own
    subscription ids, which are never cancelled. Never raises; logs ids only. The lookup uses
    the stored e-mail only and skips any subscription another tenant references; whenever the
    cancel is skipped the refusal log line stays the record for manual reconciliation.
    """
    try:
        new_id = await _lookup_new_subscription(
            db,
            provider,
            tenant_id=tenant_id,
            transaction_id=transaction_id,
            tier=tier,
            billing_cycle=billing_cycle,
            stored_email=stored_email,
            plan_id=plan_id,
        )
        if new_id is None or new_id in keep_ids:
            return
        await provider.cancel(new_id)
    except Exception as exc:  # noqa: BLE001 - reconciliation is logged above; never raise
        logger.error(
            "Cancelling the subscription of refused transaction {} (tenant {}) failed: {}",
            transaction_id,
            tenant_id,
            type(exc).__name__,
        )


def _sibling_settled_since_credit(db: Session, tenant_id: UUID, credit_created_at: object) -> bool:
    """True when the tenant has a successful payment newer than the credit (or it is unreadable).

    A sibling checkout that settled meanwhile may have created the subscription a lookup would
    find, so the automatic cancel must be skipped. Fails closed on an unreadable timestamp.
    """
    created = None
    if isinstance(credit_created_at, str):
        try:
            created = ensure_utc_aware(datetime.fromisoformat(credit_created_at))
        except ValueError:
            created = None
    if created is None:
        return True
    return (
        db.scalar(
            select(PaymentTransaction.id)
            .where(
                PaymentTransaction.tenant_id == tenant_id,
                PaymentTransaction.status == "success",
                PaymentTransaction.updated_at > created,
            )
            .limit(1)
        )
        is not None
    )


async def _refuse_charge(
    db: Session,
    provider,
    transaction: PaymentTransaction,
    charge: VerifiedCharge,
    *,
    message: str,
    cancel_new_subscription: bool,
    stale_credit: bool = False,
    credit_old_id: str | None = None,
    flag_reason: str | None = None,
) -> None:
    """Mark the checkout failed, log it for reconciliation, clean up, raise CheckoutMismatch."""
    tx_id, tenant_id, reference = transaction.id, transaction.tenant_id, transaction.reference
    tier, billing_cycle = transaction.tier, transaction.billing_cycle
    stored_email = transaction.customer_email
    offer_plan_id = enterprise.pending_plan_id(transaction)  # read before the row is expired
    credit_created_at = get_billing_meta(transaction).get("credit_created_at")
    tenant = db.get(Tenant, tenant_id)
    keep_ids = {
        tenant.provider_subscription_id if tenant is not None else None,
        credit_old_id,
    }
    paid = charge.status == "success"
    provider_tx = charge.transaction_id
    _mark_failed(db, tx_id, message)  # commits: no lock is held across the provider calls
    if flag_reason is not None:
        # A manual step is needed (ids only): visible in the admin flags list.
        try:
            settlement.raise_review_flag(db, tenant_id, flag_reason, payment_id=tx_id)
            db.commit()
        except Exception as exc:  # noqa: BLE001 - the refusal (409) must survive a DB error
            db.rollback()
            logger.error(
                "Review flag for refused transaction {} (tenant {}) failed: {}",
                tx_id,
                tenant_id,
                type(exc).__name__,
            )
    if paid:
        logger.error(
            "Refused a PAID Flutterwave charge: transaction {} (tenant {}, provider "
            "transaction {}); reconcile or refund",
            tx_id,
            tenant_id,
            provider_tx,
        )
        sibling_settled = check_failed = False
        if cancel_new_subscription and stale_credit:
            try:
                sibling_settled = _sibling_settled_since_credit(db, tenant_id, credit_created_at)
            except Exception as exc:  # noqa: BLE001 - the refusal (409) must survive a DB error
                db.rollback()
                check_failed = True  # fail closed: no automatic cancel
                logger.error(
                    "Checking sibling settlements of tenant {} for refused transaction {} "
                    "failed: {}",
                    tenant_id,
                    tx_id,
                    type(exc).__name__,
                )
        if check_failed:
            pass  # already logged above; the refusal log line is the reconciliation record
        elif sibling_settled:
            logger.error(
                "A sibling checkout of tenant {} settled meanwhile; not auto-cancelling the "
                "subscription of refused transaction {}",
                tenant_id,
                tx_id,
            )
        elif cancel_new_subscription:
            await _cancel_refused_subscription(
                db,
                provider,
                tenant_id=tenant_id,
                transaction_id=tx_id,
                tier=tier,
                billing_cycle=billing_cycle,
                stored_email=stored_email,
                keep_ids=keep_ids,
                plan_id=offer_plan_id,
            )
    raise CheckoutMismatch(reference)


async def settle_pending_flutterwave_charge(
    db: Session,
    provider,
    transaction: PaymentTransaction,
    charge: VerifiedCharge,
    *,
    actor_name: str,
) -> None:
    """Settle ONE provider-verified initial Flutterwave charge against its pending row.

    Shared by the redirect verify (``complete_checkout``) and the webhook, so the two cannot
    diverge. The caller holds the row lock on ``transaction`` (taken FIRST; the tenant row is
    locked here, after it), has checked ``transaction.status != "success"`` and that
    ``charge`` is not ``pending``. Raises ``CheckoutMismatch`` (a refused charge: row failed
    and committed, cleanup done), ``ProviderError`` or ``CheckoutSettleError``; every path
    commits or rolls back, so no lock is held when it returns or raises. The settlement is
    committed BEFORE any slow provider call (the subscription swap) and a second short commit
    records the swap.
    """
    tenant_id = transaction.tenant_id
    reference = transaction.reference
    tx_id = transaction.id
    if transaction.status != "pending":
        # A closed row (refused earlier, or settled) never settles from here: the refusal
        # judged conditions that may have changed since, and the money needs a manual review.
        logger.warning(
            "Flutterwave settlement refused for transaction {} (tenant {}): row is {}",
            tx_id,
            tenant_id,
            transaction.status,
        )
        db.commit()  # release the row lock
        raise CheckoutMismatch(reference)
    if charge.status != "success" or charge.reference != reference:
        # A declined attempt (the customer can retry under the same tx_ref) or a charge that
        # belongs to another checkout says nothing about THIS row: answer 409 but leave it
        # payable, so a later matching paid charge still settles it.
        logger.warning(
            "Flutterwave verify did not match transaction {} (tenant {}): row left as is",
            tx_id,
            tenant_id,
        )
        db.commit()  # nothing written; release the row lock
        raise CheckoutMismatch(reference)
    if charge.currency != transaction.currency or charge.amount != transaction.amount:
        logger.warning(
            "Flutterwave verify mismatch for transaction {} (tenant {})", tx_id, tenant_id
        )
        await _refuse_charge(
            db,
            provider,
            transaction,
            charge,
            message=MISMATCH_ERROR,
            cancel_new_subscription=True,
        )

    # Lock the tenant row (after the transaction row; the webhook must keep this order) so two
    # credited checkouts of one tenant cannot both settle against the same old period.
    tenant = db.execute(
        select(Tenant)
        .where(Tenant.id == transaction.tenant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    # Judged when the customer paid, not when we verify (a slow redirect must not void it).
    paid_at = charge.paid_at or _utcnow()
    if not enterprise.has_offer(transaction) and settlement.violates_currency_lock(
        tenant, charge.currency, paid_at
    ):
        # Spec §16 soft lock: an abandoned link of the other currency, paid while this tenant's
        # own paid period is live, must not flip its currency/provider (two live subscriptions).
        logger.warning(
            "Charge currency differs from the active subscription of tenant {} "
            "(transaction {}): refused",
            tenant_id,
            tx_id,
        )
        await _refuse_charge(
            db,
            provider,
            transaction,
            charge,
            message=settlement.CURRENCY_LOCKED_ERROR,
            cancel_new_subscription=True,
            flag_reason=settlement.CURRENCY_LOCKED_FLAG,
        )
    if enterprise.has_offer(transaction):
        # Locks the offer row (after the tenant row: the shared lock order). The charge must be
        # exactly the offer's, the offer open and unexpired when the customer paid, and ours.
        reason = enterprise.offer_refusal(
            db, transaction, amount=charge.amount, currency=charge.currency, paid_at=paid_at
        )
        if reason is not None:
            logger.warning(
                "Enterprise offer refused for transaction {} (tenant {}): {}",
                tx_id,
                tenant_id,
                reason,
            )
            await _refuse_charge(
                db,
                provider,
                transaction,
                charge,
                message=enterprise.OFFER_REFUSAL_MESSAGE,
                # The offer was paid by ANOTHER reference: a lookup by the plan could return that
                # legitimately paid subscription, so fail closed (log ids + flag, cancel nothing).
                cancel_new_subscription=reason != "offer_paid",
                flag_reason=(
                    enterprise.REFUSED_CHARGE_FLAG
                    if reason in ("offer_paid", enterprise.TENANT_CURRENCY_CHANGED)
                    else None
                ),
            )
    if not credit_is_valid(transaction, tenant, paid_at):
        logger.warning(
            "Upgrade credit no longer valid for transaction {} (tenant {})", tx_id, tenant_id
        )
        await _refuse_charge(
            db,
            provider,
            transaction,
            charge,
            message=CREDIT_INVALID_ERROR,
            cancel_new_subscription=True,
            stale_credit=True,
            credit_old_id=get_billing_meta(transaction).get("credit_old_subscription_id"),
        )

    old_subscription_id = (
        tenant.provider_subscription_id
        if tenant is not None and tenant.billing_provider == "flutterwave"
        else None
    )
    # Settlement overwrites the row's e-mail with the charge's (payer-supplied): keep ours.
    stored_email = transaction.customer_email
    try:
        # A savepoint keeps a failed settlement from leaving partial writes without a full
        # session rollback.
        with db.begin_nested():
            reward_id = settle_successful_charge(db, transaction, charge, actor_name=actor_name)
            # The period just moved: every other credited pending checkout is now stale.
            void_other_credited_pending(db, tenant_id, tx_id)
    except ProviderError:
        db.commit()
        raise
    except Exception as exc:  # noqa: BLE001 - never echoed to the caller
        logger.error("Settling transaction {} failed: {}", tx_id, type(exc).__name__)
        _record_settle_error(db, tx_id)
        raise CheckoutSettleError(reference) from None

    # The settlement is durable (and the row/tenant locks released) BEFORE any provider call.
    db.commit()
    try:
        await _swap_provider_subscription(
            db, provider, transaction, stored_email, old_subscription_id
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001 - never undo a settled payment
        logger.error(
            "Provider subscription swap for transaction {} (tenant {}, previous subscription "
            "{}) failed: {}",
            tx_id,
            tenant_id,
            old_subscription_id,
            type(exc).__name__,
        )
        db.rollback()
    if reward_id is not None:
        referral_notifications.send_conversion_notices(db, [reward_id])


async def complete_checkout(
    db: Session, tenant_id: UUID, reference: str, transaction_id: str | None
) -> CheckoutOutcome:
    """Verify (Paystack) or verify-and-settle (Flutterwave) a checkout the tenant started."""
    transaction = db.execute(
        select(PaymentTransaction).where(PaymentTransaction.reference == reference)
    ).scalar_one_or_none()
    if transaction is None:
        raise TransactionNotFound(reference)
    if transaction.tenant_id != tenant_id:
        raise TransactionForbidden(reference)

    if transaction.provider != "flutterwave":
        if transaction.status == "failed":
            # The webhook refused this charge (an Enterprise offer that was void, expired, paid
            # or not the offer's amount; a currency-lock refusal): Paystack's live "success"
            # must not be shown as an upgrade.
            raise CheckoutMismatch(reference)
        # Today's behaviour: verify for UI feedback; the webhook settles.
        provider = registry.get_provider(transaction.provider, db)
        charge = await provider.verify(reference)
        return CheckoutOutcome(transaction, charge)

    if not transaction_id or not _FW_TRANSACTION_ID.fullmatch(transaction_id):
        raise InvalidTransactionReference(reference)

    if transaction.status == "success":
        return CheckoutOutcome(transaction)

    # Ask the provider BEFORE taking the row lock: a slow provider must not hold a lock the
    # webhook needs. The row is re-checked under the lock below.
    provider = registry.get_provider("flutterwave", db)
    charge = await provider.verify(transaction_id)

    # Serialise concurrent verifies / the webhook on the pending row.
    db.refresh(transaction, with_for_update=True)
    if transaction.status == "success":
        db.commit()  # settled while we were verifying (the webhook): release the row lock
        return CheckoutOutcome(transaction)
    if transaction.status != "pending":
        db.commit()  # refused earlier: never settled from here; release the row lock
        raise CheckoutMismatch(reference)

    if charge.status == "pending":
        db.commit()
        return CheckoutOutcome(transaction, charge)

    await settle_pending_flutterwave_charge(
        db, provider, transaction, charge, actor_name="Flutterwave checkout"
    )
    db.refresh(transaction)
    return CheckoutOutcome(transaction, charge)
