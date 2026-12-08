"""Currency-lock helpers for dual-currency billing (spec §16 soft lock)."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from loguru import logger
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.billing import registry
from app.services.billing.money import Currency, tenant_currency
from app.services.billing.provider_status import is_subscription_stopped
from app.services.billing.providers.base import ProviderError
from app.services.plan_catalog import NO_PAID_SUBSCRIPTION_TIERS
from app.utils.datetime import ensure_utc_aware

if TYPE_CHECKING:
    from app.db.models.tenant import Tenant

# Enterprise is billed per offer, outside the self-serve soft lock.
_NO_PAID_TIERS = NO_PAID_SUBSCRIPTION_TIERS | {"enterprise"}
_NO_PAID_STATUSES = {"trialing", "trial_expired"}
_OPEN_ENDED_STATUSES = {"active", "past_due", "expiring"}
# A Paystack subscription code. Anything else (a stale Flutterwave numeric id left after a
# USD -> NGN switch, a malformed or hostile value) is never sent to Paystack.
_PAYSTACK_SUBSCRIPTION_CODE = re.compile(r"SUB_[A-Za-z0-9]+")


def _is_paystack_subscription_code(value: object) -> bool:
    return isinstance(value, str) and _PAYSTACK_SUBSCRIPTION_CODE.fullmatch(value) is not None


def has_active_paid_subscription(tenant: "Tenant", now: datetime) -> bool:
    """True while the tenant holds a paid (not Free, Trial or Enterprise) subscription period."""
    if tenant.subscription_tier in _NO_PAID_TIERS:
        return False
    if tenant.subscription_status in _NO_PAID_STATUSES:
        return False
    ends_at = ensure_utc_aware(tenant.subscription_ends_at)
    if ends_at is not None:
        return ends_at > (ensure_utc_aware(now) or now)
    return tenant.subscription_status in _OPEN_ENDED_STATUSES


def normalize_country(value: object) -> str | None:
    """Two upper-case ASCII letters (ISO-2 shape) or None; never raises."""
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    # ASCII check before upper-casing: "ß".upper() is "SS", which would pass as ISO-2.
    if len(stripped) == 2 and stripped.isascii() and stripped.isalpha():
        return stripped.upper()
    return None


def currency_for_country(country: str | None) -> Currency:
    """Location-only currency rule (spec §16): Nigeria pays NGN, everywhere else USD."""
    return "NGN" if normalize_country(country) == "NG" else "USD"


def confirm_billing_currency(tenant: "Tenant", currency: Currency, now: datetime) -> None:
    """A successful charge is the authority on the tenant's currency (spec §16 soft lock).

    Called on every paid charge, so a lapsed tenant who re-subscribes from abroad moves to USD.
    ``billing_currency_locked_at`` records when a payment last confirmed the currency.
    """
    tenant.billing_currency = currency
    tenant.billing_currency_locked_at = now


class TenantNotFoundError(ValueError):
    """The tenant does not exist."""


class CurrencyUnchangedError(ValueError):
    """The tenant already bills in the requested currency."""


class OverrideNotRecordedError(Exception):
    """The provider subscription was cancelled but the override could not be written.

    Nothing of the override is in the database; retrying the override is safe (the provider
    reports the subscription as stopped, so it is not cancelled twice).
    """


@dataclass(frozen=True)
class _ProviderOutcome:
    """What the provider told us while cancelling (only Paystack gives a next payment date)."""

    next_payment: datetime | None = None


def _stored_subscription_code(
    db: Session,
    tenant: "Tenant",
    provider: str | None,
    exclude_transaction_id: UUID | None = None,
) -> str | None:
    """The provider subscription reference WE stored for this tenant, never a guess.

    Flutterwave: ``provider_subscription_id``. Paystack never writes that column; its code is on
    the tenant's latest successful Paystack payment row (set by the ``subscription.create``
    webhook), with ``provider_subscription_id`` winning when present. For Paystack only values
    shaped ``SUB_<alphanumeric>`` count (others are ignored, never sent to the provider).
    ``exclude_transaction_id`` leaves one payment row out (the row that was just settled, whose
    code is the NEW one).
    """
    from app.db.models.payment import PaymentTransaction

    stored = tenant.provider_subscription_id
    if provider != "paystack":
        return str(stored) if stored else None
    # Paystack only accepts ``SUB_<alphanumeric>``: a stored value of any other shape (e.g. a
    # stale Flutterwave id) is ignored here and never reaches a Paystack call.
    if _is_paystack_subscription_code(stored):
        return str(stored)
    query = select(PaymentTransaction.subscription_code).where(
        PaymentTransaction.tenant_id == tenant.id,
        PaymentTransaction.provider == "paystack",
        PaymentTransaction.status == "success",
        PaymentTransaction.subscription_code.is_not(None),
    )
    if exclude_transaction_id is not None:
        query = query.where(PaymentTransaction.id != exclude_transaction_id)
    for code in db.scalars(query.order_by(PaymentTransaction.created_at.desc())):
        if _is_paystack_subscription_code(code):
            return str(code)
    return None


def _paystack_source_customer(db: Session, tenant: "Tenant", code: str) -> str | None:
    """The Paystack customer code on this tenant's own payment row for ``code``, if any."""
    from app.db.models.payment import PaymentTransaction

    value = db.scalar(
        select(PaymentTransaction.customer_code)
        .where(
            PaymentTransaction.tenant_id == tenant.id,
            PaymentTransaction.subscription_code == code,
            PaymentTransaction.customer_code.is_not(None),
        )
        .order_by(PaymentTransaction.created_at.desc())
        .limit(1)
    )
    return str(value) if value else None


def _paystack_conflict(db: Session, tenant: "Tenant", code: str) -> str | None:
    """Why ``code`` must NOT be cancelled on behalf of ``tenant``, or None when it is safe.

    The code is read from payment rows that a payer's e-mail can influence, so before any
    provider call: another tenant's payment must not reference the same code
    (``held_by_other_tenant``), and the customer behind it must not also fund another tenant
    (``ambiguous_customer``). Either way nothing is cancelled and the admin stops it by hand.
    """
    from app.db.models.payment import PaymentTransaction

    other_holds_code = db.scalar(
        select(PaymentTransaction.id)
        .where(
            PaymentTransaction.subscription_code == code,
            PaymentTransaction.tenant_id != tenant.id,
        )
        .limit(1)
    )
    if other_holds_code is not None:
        return "held_by_other_tenant"
    customer = _paystack_source_customer(db, tenant, code)
    if customer is None:
        return None
    other_pays_for_customer = db.scalar(
        select(PaymentTransaction.id)
        .where(
            PaymentTransaction.customer_code == customer,
            PaymentTransaction.status == "success",
            PaymentTransaction.tenant_id != tenant.id,
        )
        .limit(1)
    )
    return "ambiguous_customer" if other_pays_for_customer is not None else None


def _parse_provider_datetime(value: Any) -> datetime | None:
    """A provider ISO timestamp as an aware datetime; None for anything unreadable."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return ensure_utc_aware(parsed)


def _response_customer_code(subscription: Any) -> str | None:
    customer = subscription.get("customer") if isinstance(subscription, dict) else None
    if isinstance(customer, dict):
        customer = customer.get("customer_code")
    return str(customer) if isinstance(customer, str) and customer else None


def _response_plan_code(subscription: Any) -> str | None:
    plan = subscription.get("plan") if isinstance(subscription, dict) else None
    if isinstance(plan, dict):
        plan = plan.get("plan_code")
    return str(plan) if isinstance(plan, str) and plan else None


async def _cancel_at_provider(
    db: Session,
    provider_name: str,
    code: str,
    tenant_id: UUID,
    customer_code: str | None = None,
    forbidden_plan: str | None = None,
    require_customer: bool = False,
) -> _ProviderOutcome:
    """Stop renewals of ``code`` at its provider. Raises ``ProviderError`` on any doubt.

    A retry after a cancel that went through but was never recorded is a success: the provider
    already reports the subscription as stopped. The Paystack e-mail token is fetched from the
    provider and goes nowhere but the cancel call (never logged, stored or returned). A Paystack
    code that is not ``SUB_<alphanumeric>`` is refused before any call. When the Paystack
    response names a customer it must be the customer on our payment row; with the default
    (lenient) rule a response or row without one is accepted (that field's shape is unverified
    on the sandbox), with ``require_customer`` the call fails closed unless our row has a
    customer code AND the response names the same one. A Paystack subscription on
    ``forbidden_plan`` is refused unless the response names a DIFFERENT plan (a response without
    a plan code is refused): it could be the subscription just bought, not the one replaced.
    """
    try:
        provider = registry.get_provider(provider_name, db)
        if provider_name == "paystack":
            if not _is_paystack_subscription_code(code):
                raise ProviderError("Payment provider error")
            if require_customer and customer_code is None:
                raise ProviderError("Payment provider error")
            data = await provider.get_subscription(code)
            theirs = _response_customer_code(data)
            if require_customer and theirs is None:
                raise ProviderError("Payment provider error")
            if customer_code is not None and theirs is not None and theirs != customer_code:
                raise ProviderError("Payment provider error")
            if forbidden_plan is not None:
                plan_code = _response_plan_code(data)
                if plan_code is None or plan_code == forbidden_plan:
                    raise ProviderError("Payment provider error")
            next_payment = _parse_provider_datetime(
                data.get("next_payment_date") if isinstance(data, dict) else None
            )
            if is_subscription_stopped("paystack", data):
                return _ProviderOutcome(next_payment=next_payment)
            token = data.get("email_token") if isinstance(data, dict) else None
            if not token:
                raise ProviderError("Payment provider error")
            await provider.cancel(code, email_token=str(token))
            return _ProviderOutcome(next_payment=next_payment)
        try:
            await provider.cancel(code)
        except Exception:  # noqa: BLE001 - maybe cancelled by an earlier attempt; verified below
            if not is_subscription_stopped(provider_name, await provider.get_subscription(code)):
                raise
            return _ProviderOutcome()
        return _ProviderOutcome()
    except Exception as exc:  # noqa: BLE001 - surfaced as a 502, details stay out of the response
        logger.error(
            "Cancelling {} subscription {} of tenant {} failed: {}",
            provider_name,
            code if provider_name != "paystack" or _is_paystack_subscription_code(code) else "?",
            tenant_id,
            type(exc).__name__,
        )
        raise ProviderError("Payment provider error") from None


def _scheduled_end(
    tenant: "Tenant",
    now: datetime,
    *,
    paystack: bool,
    outcome: _ProviderOutcome | None,
) -> tuple[datetime, str]:
    """(end of access, status) once the provider subscription is stopped.

    An end already scheduled in the future stays. Otherwise:

    * Flutterwave (USD): ``starts + one period`` (its renewals move ``subscription_starts_at``);
      no period left means access ends now and the status is ``canceled``, as in the USD cancel.
    * Paystack: renewals never move ``subscription_starts_at`` (and create no payment rows) and
      ``subscription_ends_at`` stays NULL, so the paid period end is the provider's
      ``next_payment_date``, else the first ``starts + k * period`` boundary after now, with the
      status unchanged even when the provider reports the subscription as stopped (a stopped
      subscription says nothing about money already paid). Access ends now (``canceled``) only
      for ``past_due``. A tenant already ``canceled`` by the ``subscription.disable`` webhook
      keeps the end that webhook scheduled (the first rule).
    """
    from app.services.billing.settlement import period_length

    existing = ensure_utc_aware(tenant.subscription_ends_at)
    if existing is not None and existing > now:
        return existing, tenant.subscription_status
    period = period_length(str(tenant.billing_cycle or "monthly"))
    starts = ensure_utc_aware(tenant.subscription_starts_at)
    if not paystack:
        if starts is not None and starts + period > now:
            return starts + period, tenant.subscription_status
        return now, "canceled"
    if tenant.subscription_status == "past_due":
        return now, "canceled"
    if outcome is not None and outcome.next_payment is not None and outcome.next_payment > now:
        return outcome.next_payment, tenant.subscription_status
    if starts is not None:
        boundary = starts + period * max(1, (now - starts) // period + 1)
        return boundary, tenant.subscription_status
    return now, "canceled"


async def cancel_previous_paystack_subscription(
    db: Session,
    tenant_id: UUID,
    exclude_transaction_id: UUID,
    forbidden_plan: str | None = None,
) -> str:
    """Stop the tenant's PREVIOUS Paystack subscription after an Enterprise settlement.

    Same guarded resolution as the currency override: the code WE stored (``provider_subscription_id``,
    else the latest Paystack payment row with a code, leaving the just-settled row out), never one
    another tenant holds, never an ambiguous customer, the e-mail token fetched from the provider
    (the payer-supplied e-mail is never used), and never a subscription on ``forbidden_plan``
    (the one just bought). Fails CLOSED: our payment row for the code must carry a customer code,
    the provider response must name the same customer, and (when ``forbidden_plan`` is given) a
    plan different from it; otherwise nothing is cancelled (``provider_error``, flagged). Returns ``"ok"``, ``"not_found"`` (no previous subscription: normal for
    a first purchase), ``"held_by_other_tenant"``, ``"ambiguous_customer"`` or
    ``"provider_error"``; it never raises. The caller flags every outcome except ok/not_found.
    """
    from app.db.models.payment import PaymentTransaction
    from app.db.models.tenant import Tenant
    from app.services.billing.checkout import held_by_other_tenant

    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        return "not_found"
    code = _stored_subscription_code(db, tenant, "paystack", exclude_transaction_id)
    if code is None:
        return "not_found"
    new_row_code = db.scalar(
        select(PaymentTransaction.subscription_code).where(
            PaymentTransaction.id == exclude_transaction_id
        )
    )
    if new_row_code is not None and str(new_row_code) == code:
        return "provider_error"  # the stored id IS the new subscription: never cancel it
    if held_by_other_tenant(db, code, tenant_id):
        return "held_by_other_tenant"
    conflict = _paystack_conflict(db, tenant, code)
    if conflict is not None:
        return conflict
    try:
        await _cancel_at_provider(
            db,
            "paystack",
            code,
            tenant_id,
            _paystack_source_customer(db, tenant, code),
            forbidden_plan=forbidden_plan,
            require_customer=True,
        )
    except ProviderError:
        return "provider_error"
    return "ok"


def _has_live_subscription(tenant: "Tenant", now: datetime) -> bool:
    """Whether the override must stop a provider subscription before changing the currency.

    The soft-lock rule (``has_active_paid_subscription``) plus a paying Enterprise tenant: an
    active, past-due or expiring Enterprise subscription whose period has not ended (or that has
    no recorded end) is billed by the provider and must be cancelled like a paid tier's. The soft
    lock itself, and the ``billing_currency_locked`` response field, are deliberately unchanged.
    """
    if has_active_paid_subscription(tenant, now):
        return True
    if tenant.subscription_tier != "enterprise" or tenant.subscription_status not in (
        _OPEN_ENDED_STATUSES
    ):
        return False
    ends_at = ensure_utc_aware(tenant.subscription_ends_at)
    return ends_at is None or ends_at > (ensure_utc_aware(now) or now)


def _configured_provider(currency: Currency) -> str | None:
    return settings.BILLING_PROVIDER_NGN if currency == "NGN" else settings.BILLING_PROVIDER_USD


async def override_billing_currency(
    db: Session,
    tenant_id: UUID,
    new_currency: Currency,
    reason: str,
    admin_id: UUID,
    admin_name: str,
) -> dict[str, Any]:
    """Platform admin sets a tenant's billing currency (the admin's choice, spec §13/§16).

    Under the §16 soft lock the override changes what a trial or lapsed tenant is shown and
    starts with; checkout re-derives the currency from the request country once there is no
    active paid subscription. The tenant's open Enterprise offers are voided with it (they are
    priced in the old currency); their ids go to the history and audit metadata.

    With a live paid subscription (the soft-lock rule) its provider subscription is cancelled at
    the STORED id only (Paystack: ``email_token`` from ``get_subscription``; Flutterwave:
    ``cancel(id)``; never an id another tenant holds, never a lookup by e-mail). Access runs to
    the period end and the tenant re-subscribes in the new currency (spec §13). A subscription
    that cannot be cancelled (no stored id) is NOT guessed at: nothing is cancelled, the override
    and period end still apply and the result says ``cancelled_subscription: False``.

    Order: read, provider call WITHOUT a lock, then lock the tenant row, re-check the snapshot
    (``SubscriptionChangedError`` if it moved), write, commit (history + audit with the change).
    Raises ``CurrencyUnchangedError`` / ``TenantNotFoundError`` (both ``ValueError``) and
    ``ProviderError`` (provider failed: nothing was changed).
    """
    from app.db.models.enterprise_offer import EnterpriseOffer
    from app.db.models.subscription import SubscriptionHistory
    from app.db.models.tenant import Tenant
    from app.services.billing.checkout import held_by_other_tenant
    from app.services.enhanced_audit_service import EnhancedAuditService
    from app.services.subscription_service import SubscriptionChangedError

    def _load(*, lock: bool) -> Tenant | None:
        query = select(Tenant).where(Tenant.id == tenant_id)
        if lock:
            query = query.with_for_update()
        return db.execute(query.execution_options(populate_existing=True)).scalar_one_or_none()

    tenant = _load(lock=False)
    if tenant is None:
        raise TenantNotFoundError("Tenant not found")
    previous = tenant_currency(tenant)
    if previous == new_currency:
        raise CurrencyUnchangedError("already")

    now = datetime.now(UTC)
    live = _has_live_subscription(tenant, now)
    # An NGN tenant with no recorded provider can only be on Paystack (the only NGN provider
    # before dual-currency billing).
    provider_name = tenant.billing_provider or ("paystack" if previous == "NGN" else None)
    code = _stored_subscription_code(db, tenant, provider_name) if live else None

    is_paystack = provider_name == "paystack"

    def _conflict(row: "Tenant", row_code: str | None) -> str | None:
        if is_paystack and row_code is not None:
            return _paystack_conflict(db, row, row_code)
        return None

    def _snapshot(row: "Tenant", row_code: str | None, row_live: bool) -> tuple:
        return (
            row.provider_subscription_id,
            row_code,
            ensure_utc_aware(row.subscription_starts_at),
            row.billing_currency,
            row_live,
        )

    snapshot = _snapshot(tenant, code, live) + (_conflict(tenant, code) if live else None,)

    provider_cancel: str | None = None
    cancelled = False
    outcome: _ProviderOutcome | None = None
    if live:
        if provider_name is None:
            provider_cancel = "no_provider"
        elif code is None:
            provider_cancel = "not_found"
        elif held_by_other_tenant(db, code, tenant_id):
            provider_cancel = "held_by_other_tenant"
        elif is_paystack and (conflict := _paystack_conflict(db, tenant, code)) is not None:
            provider_cancel = conflict
        else:
            source_customer = _paystack_source_customer(db, tenant, code) if is_paystack else None
            outcome = await _cancel_at_provider(db, provider_name, code, tenant_id, source_customer)
            provider_cancel, cancelled = "ok", True
        if not cancelled:
            logger.error(
                "No provider subscription cancelled for the currency override of tenant {} ({}); "
                "renewals must be stopped manually if the customer is still charged",
                tenant_id,
                provider_cancel,
            )

    locked = _load(lock=True)
    if locked is None:  # deleted during the provider call
        db.rollback()
        raise TenantNotFoundError("Tenant not found")
    locked_live = _has_live_subscription(locked, now)
    locked_code = _stored_subscription_code(db, locked, provider_name) if live else None
    locked_conflict = _conflict(locked, locked_code) if live else None
    if snapshot != _snapshot(locked, locked_code, locked_live) + (locked_conflict,):
        # A checkout settled, or another admin acted, during the provider call: what we cancelled
        # or computed is stale. Write nothing; the admin reviews and retries.
        db.commit()  # release the lock
        logger.warning("Subscription of tenant {} changed during a currency override", tenant_id)
        raise SubscriptionChangedError(str(tenant_id))

    ends_at: datetime | None = None
    try:
        previous_status = locked.subscription_status
        if live:
            ends_at, new_status = _scheduled_end(locked, now, paystack=is_paystack, outcome=outcome)
            locked.subscription_ends_at = ends_at
            locked.subscription_status = new_status
        locked.billing_currency = new_currency
        locked.billing_currency_locked_at = now
        if cancelled:
            locked.billing_provider = None
            locked.provider_subscription_id = None
        elif not live and locked.billing_provider == _configured_provider(previous):
            locked.billing_provider = None

        # The tenant's open offers are priced and backed in the OLD currency: void them in this
        # same write (tenant lock held), so they stop being payable and a checkout started
        # before the override cannot settle and silently undo it.
        voided_offer_ids = [
            str(offer.id)
            for offer in db.execute(
                select(EnterpriseOffer)
                .where(EnterpriseOffer.tenant_id == tenant_id, EnterpriseOffer.status == "open")
                .with_for_update()
                .execution_options(populate_existing=True)
            ).scalars()
        ]
        if voided_offer_ids:
            db.execute(
                update(EnterpriseOffer)
                .where(EnterpriseOffer.tenant_id == tenant_id, EnterpriseOffer.status == "open")
                .values(status="void")
            )

        event_metadata: dict[str, Any] = {
            "from": previous,
            "to": new_currency,
            "cancelled_subscription": cancelled,
        }
        if voided_offer_ids:
            event_metadata["voided_offer_ids"] = voided_offer_ids
        if live:
            event_metadata["provider"] = provider_name
            event_metadata["provider_cancel"] = provider_cancel
        db.add(
            SubscriptionHistory(
                tenant_id=tenant_id,
                action="currency_override",
                previous_tier=locked.subscription_tier,
                new_tier=locked.subscription_tier,
                previous_status=previous_status,
                new_status=locked.subscription_status,
                changed_by_type="platform_admin",
                changed_by_id=admin_id,
                changed_by_name=admin_name,
                reason=reason,
                event_metadata=event_metadata,
            )
        )
        # log_action commits: the tenant change, the history row and the audit row land together.
        EnhancedAuditService(db).log_action(
            action_type="billing_currency_override",
            performed_by_type="platform_admin",
            performed_by_id=admin_id,
            performed_by_name=admin_name,
            target_type="tenant",
            target_id=tenant_id,
            description=f"Billing currency changed from {previous} to {new_currency}",
            severity="high",
            metadata={
                "from": previous,
                "to": new_currency,
                "reason": reason,
                "cancelled_subscription": cancelled,
                **({"voided_offer_ids": voided_offer_ids} if voided_offer_ids else {}),
            },
            tenant_id=tenant_id,
        )
    except Exception as exc:
        db.rollback()  # releases the lock; nothing of the override stays
        if not cancelled:
            raise
        logger.error(
            "Provider subscription of tenant {} was cancelled but the currency override was not "
            "recorded ({}); retry the override",
            tenant_id,
            type(exc).__name__,
        )
        raise OverrideNotRecordedError(str(tenant_id)) from None
    return {
        "tenant_id": tenant_id,
        "billing_currency": new_currency,
        "billing_currency_locked_at": now,  # what was written; the row is not reloaded after commit
        "cancelled_subscription": cancelled,
        "subscription_ends_at": ends_at,
    }
