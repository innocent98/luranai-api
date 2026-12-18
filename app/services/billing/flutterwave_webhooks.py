"""Flutterwave webhook events (``POST /api/v1/webhooks/flutterwave``).

Authentication (the ``verif-hash`` header) is the endpoint's job; everything here assumes the
sender is Flutterwave and STILL trusts nothing in the payload for money: a ``charge.completed``
event only names a transaction id, which is re-verified with the provider, and only the
verified charge is used (never the payload's amount, currency, status, reference or e-mail).

Every handler is idempotent (Flutterwave redelivers, and the redirect verify may have settled
the same charge first) and returns a small status dict made of constants only: the response
body never echoes payload data. Failures propagate: the endpoint rolls back and answers 500 so
Flutterwave retries. Logs carry ids only, never e-mails, hashes or secrets.

Lock order: the pending checkout row first, then the tenant row. A renewal has no pending row
(it creates one), so it takes the tenant lock and then inserts its own row.
"""

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.payment import PaymentTransaction
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant
from app.services.billing import checkout
from app.services.billing.money import plan_price_minor
from app.services.billing.provider_status import is_subscription_stopped
from app.services.billing.providers.base import BillingProvider, VerifiedCharge
from app.services.billing.settlement import (
    period_length,
    raise_review_flag,
    settle_successful_charge,
)
from app.services.billing.upgrade_credit import void_other_credited_pending
from app.services.email_notification_service import EmailNotificationService
from app.services.plan_service import PlanService
from app.services.referral import notifications as referral_notifications
from app.services.referral import rewards as referral_rewards
from app.utils.datetime import ensure_utc_aware

_TRANSACTION_ID = re.compile(r"[0-9]{1,20}")
_RENEWABLE_TIERS = (*checkout.PAID_TIERS, "enterprise")
_CYCLES = ("monthly", "annual")
RENEWAL_FAILED_ERROR = "Renewal charge failed"
UNDERPAID_ERROR = "Renewal amount below plan price"
PAID_ON_CLOSED_CHECKOUT_FLAG = "paid_charge_on_closed_checkout"

PROCESSED = {"status": "processed"}
ALREADY_PROCESSED = {"status": "already_processed"}
SKIPPED = {"status": "skipped"}
IGNORED = {"status": "ignored"}


def _utcnow() -> datetime:
    return datetime.now(UTC)


OUT_OF_ORDER_FLAG = {"out_of_order": True}


def _not_out_of_order():
    """SQL filter: rows that are not late old-plan renewals (see ``_record_out_of_order``).

    Those rows are only a record of a payment; they must never act as the tenant's latest
    payment (expected amount, e-mail mapping).
    """
    # ``paystack_data`` is the legacy home of the flag, read until scripts/migrate_paystack_data.py ran.
    return func.coalesce(
        PaymentTransaction.billing_meta["out_of_order"].as_boolean(),
        PaymentTransaction.paystack_data["out_of_order"].as_boolean(),
        False,
    ).is_(False)


def _provider_id(value: object) -> str | None:
    """A Flutterwave numeric id from a payload value (int or digit string), else None."""
    if isinstance(value, bool):
        return None
    text = str(value) if isinstance(value, int | str) else ""
    return text if _TRANSACTION_ID.fullmatch(text) else None


def _customer_email(data: dict) -> str | None:
    customer = data.get("customer")
    if not isinstance(customer, dict):
        return None
    for key in ("email", "customer_email"):
        value = customer.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _payment_plan_id(raw: object) -> str | None:
    """The payment-plan id a verified charge carries (``plan`` / ``payment_plan``, at the top or
    under ``data``; an int, a string or an object with an ``id``), or None when it has none."""
    if not isinstance(raw, dict):
        return None
    containers = [raw]
    nested = raw.get("data")
    if isinstance(nested, dict):
        containers.append(nested)
    for container in containers:
        for key in ("plan", "payment_plan"):
            value = container.get(key)
            if isinstance(value, dict):
                value = value.get("id")
            if value is None or isinstance(value, bool):
                continue
            if isinstance(value, int | str) and str(value).strip():
                return str(value).strip()
    return None


class FlutterwaveWebhookService:
    def __init__(self, db: Session, provider: BillingProvider):
        self.db = db
        self.provider = provider

    async def handle(self, event: str, data: dict) -> dict:
        if event == "charge.completed":
            return await self._charge_completed(data)
        if event == "subscription.cancelled":
            return await self._subscription_cancelled(data)
        if event.startswith(("chargeback", "charge.dispute")):
            return self._dispute(data)
        return dict(IGNORED)

    # ---- charge.completed ------------------------------------------------------------

    async def _charge_completed(self, data: dict) -> dict:
        provider_id = _provider_id(data.get("id"))
        if provider_id is None:
            logger.warning("Flutterwave charge.completed without a usable transaction id")
            return dict(SKIPPED)

        # Always re-verify: only the provider's own answer is used from here on.
        charge = await self.provider.verify(provider_id)

        if self._find_by_provider_id(charge.transaction_id) is not None:
            return dict(ALREADY_PROCESSED)

        row = self.db.scalar(
            select(PaymentTransaction).where(PaymentTransaction.reference == charge.reference)
        )
        if row is not None:
            return await self._initial_charge(row, charge)
        return await self._renewal_charge(charge)

    def _find_by_provider_id(self, provider_transaction_id: str) -> PaymentTransaction | None:
        return self.db.scalar(
            select(PaymentTransaction).where(
                PaymentTransaction.provider == "flutterwave",
                PaymentTransaction.provider_transaction_id == provider_transaction_id,
            )
        )

    async def _initial_charge(self, row: PaymentTransaction, charge: VerifiedCharge) -> dict:
        """The charge answers a checkout we know (matched by tx_ref)."""
        row_id, tenant_id = row.id, row.tenant_id
        if row.provider != "flutterwave":
            logger.error(
                "Flutterwave charge {} references transaction {} of another provider",
                charge.transaction_id,
                row_id,
            )
            return dict(SKIPPED)

        # Serialise with the redirect verify and with a concurrent delivery.
        self.db.refresh(row, with_for_update=True)
        if row.provider_transaction_id == charge.transaction_id:
            # This very charge was settled between the pre-check and the lock.
            self.db.commit()
            return dict(ALREADY_PROCESSED)
        if (
            row.status == "success"
            and row.provider_transaction_id is not None
            and not row.reference.startswith("flw_")
        ):
            # The checkout was paid by another charge and this tx_ref was used again: a later
            # charge of the same subscription, not a second payment for the checkout. Our own
            # `flw_` renewal rows are excluded: their reference is derived, never a checkout's.
            self.db.commit()
            return await self._renewal_charge(charge, tenant_id=tenant_id)
        if row.status != "pending":
            self.db.commit()  # release the row lock
            if charge.status == "success":
                # Paid, but the checkout was refused earlier: the customer may need a refund.
                logger.error(
                    "Paid Flutterwave charge {} arrived for transaction {} (tenant {}) that is "
                    "already {}; reconcile or refund",
                    charge.transaction_id,
                    row_id,
                    tenant_id,
                    row.status,
                )
                self._flag_paid_on_closed_checkout(tenant_id, row_id)
            return dict(SKIPPED)
        if charge.status != "success":
            # Pending, or a failed attempt: the customer can retry under the same tx_ref, so the
            # checkout stays payable.
            self.db.commit()
            return dict(SKIPPED)

        try:
            await checkout.settle_pending_flutterwave_charge(
                self.db, self.provider, row, charge, actor_name="Flutterwave webhook"
            )
        except checkout.CheckoutMismatch:
            # Already marked failed and logged for reconciliation; a 5xx would only make
            # Flutterwave retry a deterministic refusal.
            return dict(SKIPPED)
        return dict(PROCESSED)

    def _flag_paid_on_closed_checkout(self, tenant_id: UUID, row_id: UUID) -> None:
        """Money was taken for a checkout that is already closed: make it visible to an admin.

        One open flag per (tenant, reason), so a redelivery adds nothing. Never raises: the
        webhook answers 200 either way (the error log above is the fallback record).
        """
        try:
            raise_review_flag(self.db, tenant_id, PAID_ON_CLOSED_CHECKOUT_FLAG, payment_id=row_id)
            self.db.commit()
        except Exception as exc:  # noqa: BLE001 - a flag failure must not turn into a retry loop
            self.db.rollback()
            logger.error(
                "Review flag for paid charge on closed transaction {} (tenant {}) failed: {}",
                row_id,
                tenant_id,
                type(exc).__name__,
            )

    async def _renewal_charge(self, charge: VerifiedCharge, tenant_id: UUID | None = None) -> dict:
        """A charge that is not a first checkout payment: a recurring renewal.

        ``tenant_id`` is given when the charge reused the tx_ref of an already paid checkout
        (the tenant is then known); otherwise the tenant is mapped by the verified e-mail.
        """
        provider_tx = charge.transaction_id
        if charge.currency != "USD":
            logger.error("Flutterwave renewal charge {} is not in USD; skipped", provider_tx)
            return dict(SKIPPED)
        if charge.status not in ("success", "failed"):
            return dict(SKIPPED)

        mapped_by_tx_ref = tenant_id is not None
        if tenant_id is None:
            if not charge.customer_email:
                logger.error(
                    "Flutterwave renewal charge {} has no customer e-mail; skipped", provider_tx
                )
                return dict(SKIPPED)
            tenant_ids = self._tenants_for_email(charge.customer_email)
            if len(tenant_ids) != 1:
                # Never settle on an ambiguous or missing mapping: reconcile by hand.
                logger.error(
                    "Flutterwave renewal charge {} matched {} tenants; not settled (reconcile "
                    "manually)",
                    provider_tx,
                    len(tenant_ids),
                )
                return dict(SKIPPED)
            tenant_id = tenant_ids[0]

        tenant = self.db.execute(
            select(Tenant)
            .where(Tenant.id == tenant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        cycle = str(tenant.billing_cycle or "monthly") if tenant is not None else ""
        if (
            tenant is None
            or tenant.billing_provider != "flutterwave"
            or tenant.subscription_tier not in _RENEWABLE_TIERS
            or cycle not in _CYCLES
        ):
            self.db.commit()
            logger.error(
                "Flutterwave renewal charge {} maps to tenant {} which is not renewable; skipped",
                provider_tx,
                tenant_id,
            )
            return dict(SKIPPED)
        tier = str(tenant.subscription_tier)

        # Re-check under the tenant lock: a concurrent delivery of this charge has committed by now.
        if self._find_by_provider_id(provider_tx) is not None:
            self.db.commit()
            return dict(ALREADY_PROCESSED)

        expected = self._expected_amount(tenant_id, tier, cycle)
        if expected is None:
            self.db.commit()
            logger.error(
                "Flutterwave renewal charge {} (tenant {}): the expected amount is unknown; "
                "skipped (reconcile manually)",
                provider_tx,
                tenant_id,
            )
            return dict(SKIPPED)

        if charge.status == "failed":
            if mapped_by_tx_ref:
                # The tenant came from a reused tx_ref alone: nothing proves this failure is the
                # tenant's own renewal, so it is never allowed to flag the tenant.
                self.db.commit()
                logger.error(
                    "Flutterwave failed charge {} (tenant {}) reached through a reused tx_ref; "
                    "tenant left unchanged (reconcile manually)",
                    provider_tx,
                    tenant_id,
                )
                return dict(SKIPPED)
            return await self._failed_renewal(tenant, charge, tier, cycle, expected)

        # Before the amount check: a late, legitimately paid renewal of an older plan is a
        # success that must not move the period, whatever it cost.
        starts = ensure_utc_aware(tenant.subscription_starts_at)
        paid_at = ensure_utc_aware(charge.paid_at)
        if paid_at is not None and starts is not None and paid_at < starts:
            floor = self._price_floor()
            if floor is None or charge.amount < floor:
                # Not a plan price at all: never recorded as a success.
                return self._store_underpaid(tenant_id, charge, tier, cycle, floor or 0)
            row = self._insert_row(
                tenant_id, charge, tier, cycle, "pending", billing_meta=dict(OUT_OF_ORDER_FLAG)
            )
            if row is None:
                return dict(ALREADY_PROCESSED)
            self._record_out_of_order(tenant, row, charge, paid_at)
            self.db.commit()
            return dict(PROCESSED)

        if charge.amount < expected:
            # E.g. the old plan renewed after a failed upgrade swap: not this tenant's renewal.
            return self._store_underpaid(tenant_id, charge, tier, cycle, expected)
        if charge.amount > expected:
            logger.error(
                "Flutterwave renewal charge {} (tenant {}) is {} above the plan price; settled "
                "anyway",
                provider_tx,
                tenant_id,
                charge.amount - expected,
            )

        self._log_renewal_after_cancel(tenant, charge)
        row = self._insert_row(tenant_id, charge, tier, cycle, "pending")
        if row is None:
            return dict(ALREADY_PROCESSED)
        row_id = row.id

        try:
            with self.db.begin_nested():
                reward_id = settle_successful_charge(
                    self.db, row, charge, actor_name="Flutterwave webhook"
                )
                # The period just moved: every credited pending checkout is stale now.
                void_other_credited_pending(self.db, tenant_id, row_id)
        except Exception as exc:
            # Re-raised: the endpoint rolls back (no row is stored) and answers 500 so
            # Flutterwave retries a transient failure. Ids only, never the exception text.
            logger.error(
                "Settling Flutterwave renewal charge {} (tenant {}) failed: {}",
                provider_tx,
                tenant_id,
                type(exc).__name__,
            )
            raise
        self.db.commit()
        if reward_id is not None:
            referral_notifications.send_conversion_notices(self.db, [reward_id])
        return dict(PROCESSED)

    def _log_renewal_after_cancel(self, tenant: Tenant, charge: VerifiedCharge) -> None:
        """Flag (log only) a renewal that arrives after the tenant cancelled or scheduled a
        downgrade and has no recorded subscription: the provider may still be charging, so
        someone must refund it or cancel at the provider. Settlement is not affected."""
        if tenant.provider_subscription_id is not None:
            return
        latest = self.db.scalar(
            select(SubscriptionHistory.action)
            .where(SubscriptionHistory.tenant_id == tenant.id)
            .order_by(SubscriptionHistory.created_at.desc())
            .limit(1)
        )
        if latest in ("cancellation", "downgrade_scheduled"):
            logger.error(
                "Flutterwave renewal charge {} (tenant {}) arrived after a cancellation or "
                "downgrade; reconcile (refund it or cancel at the provider)",
                charge.transaction_id,
                tenant.id,
            )

    def _store_underpaid(
        self, tenant_id: UUID, charge: VerifiedCharge, tier: str, cycle: str, expected: int
    ) -> dict:
        """Store a renewal below the price it had to meet as failed; the tenant is untouched."""
        if self._insert_row(tenant_id, charge, tier, cycle, "failed", UNDERPAID_ERROR) is None:
            return dict(ALREADY_PROCESSED)
        self.db.commit()
        logger.error(
            "Flutterwave renewal charge {} (tenant {}) is {} below the plan price; not "
            "settled (reconcile manually)",
            charge.transaction_id,
            tenant_id,
            max(expected - charge.amount, 0),
        )
        return dict(SKIPPED)

    def _price_floor(self) -> int | None:
        """The cheapest USD paid-plan price (Lite monthly), or None when unreadable."""
        try:
            price = plan_price_minor(PlanService(self.db).get_plan("lite"), "USD", "monthly")
        except Exception:  # noqa: BLE001 - an unreadable plan means "unknown": fail closed
            return None
        return price if price > 0 else None

    def _insert_row(
        self,
        tenant_id: UUID,
        charge: VerifiedCharge,
        tier: str,
        cycle: str,
        status: str,
        error_message: str | None = None,
        billing_meta: dict | None = None,
    ) -> PaymentTransaction | None:
        """Store the renewal charge as a payment row; None when a concurrent delivery won.

        The unique (provider, provider_transaction_id) index is the backstop for a race: the
        session is committed (lock released) before returning None.
        """
        row = PaymentTransaction(
            tenant_id=tenant_id,
            reference=f"flw_{charge.transaction_id}",
            amount=charge.amount,
            currency=charge.currency,
            provider="flutterwave",
            provider_transaction_id=charge.transaction_id,
            tier=tier,
            billing_cycle=cycle,
            status=status,
            error_message=error_message,
            customer_email=charge.customer_email,
            billing_meta=billing_meta,
        )
        try:
            with self.db.begin_nested():
                self.db.add(row)
                self.db.flush()
        except IntegrityError:
            self.db.commit()
            return None
        return row

    def _expected_amount(self, tenant_id: UUID, tier: str, cycle: str) -> int | None:
        """What one renewal of this tenant must cost (USD cents), or None when unknown.

        A paid tier has a fixed plan price; enterprise is custom, so its expectation is the
        amount of the tenant's latest successful enterprise Flutterwave payment of the same
        billing cycle (no such payment: unknown, fail closed).
        """
        if tier in checkout.PAID_TIERS:
            try:
                price = plan_price_minor(PlanService(self.db).get_plan(tier), "USD", cycle)
            except Exception:  # noqa: BLE001 - an unreadable plan means "unknown": fail closed
                return None
            return price if price > 0 else None
        latest = self.db.scalar(
            select(PaymentTransaction.amount)
            .where(
                PaymentTransaction.tenant_id == tenant_id,
                PaymentTransaction.provider == "flutterwave",
                PaymentTransaction.status == "success",
                PaymentTransaction.tier == "enterprise",
                PaymentTransaction.billing_cycle == cycle,
                _not_out_of_order(),
            )
            .order_by(
                PaymentTransaction.paid_at.desc().nulls_last(),
                PaymentTransaction.created_at.desc(),
            )
            .limit(1)
        )
        return latest if latest is not None and latest > 0 else None

    def _record_out_of_order(
        self, tenant: Tenant, row: PaymentTransaction, charge: VerifiedCharge, paid_at: datetime
    ) -> None:
        """A renewal paid before the current period began (delivered late): keep the payment,
        never move the period backwards."""
        row.status = "success"
        row.paid_at = paid_at
        row.channel = "card"
        self.db.add(
            SubscriptionHistory(
                tenant_id=tenant.id,
                action="renewal_out_of_order",
                previous_tier=tenant.subscription_tier,
                new_tier=tenant.subscription_tier,
                previous_status=tenant.subscription_status,
                new_status=tenant.subscription_status,
                changed_by_type="webhook",
                changed_by_name="Flutterwave Webhook",
                reason="Renewal paid before the current period began; period not changed",
                event_metadata={
                    "transaction_reference": row.reference,
                    "amount": row.amount,
                    "billing_cycle": row.billing_cycle,
                },
                payment_reference=row.reference,
            )
        )
        logger.warning(
            "Flutterwave renewal charge {} (tenant {}) is older than the current period; "
            "recorded without moving it",
            charge.transaction_id,
            tenant.id,
        )

    async def _failed_renewal(
        self, tenant: Tenant, charge: VerifiedCharge, tier: str, cycle: str, expected: int
    ) -> dict:
        """A verified FAILED charge marks the tenant past_due only when it is provably the
        tenant's own renewal: the plan price, a recorded subscription, an active tenant and (when
        the payload names a payment plan) the tenant's plan."""
        tenant_id = tenant.id
        reason = self._failed_charge_rejection(tenant, charge, tier, cycle, expected)
        if reason is not None:
            self.db.commit()
            logger.error(
                "Flutterwave failed charge {} (tenant {}) is not provably the tenant's renewal "
                "({}); tenant left unchanged",
                charge.transaction_id,
                tenant_id,
                reason,
            )
            return dict(SKIPPED)
        row = self._insert_row(tenant_id, charge, tier, cycle, "failed", RENEWAL_FAILED_ERROR)
        if row is None:
            return dict(ALREADY_PROCESSED)
        row_id = row.id
        tenant.subscription_status = "past_due"
        self.db.commit()
        logger.warning(
            "Flutterwave renewal charge {} failed for tenant {}", charge.transaction_id, tenant_id
        )
        try:
            await EmailNotificationService(self.db).send_payment_failure_notification(
                tenant_id=tenant_id, payment_id=row_id, grace_days=7, failure_reason=None
            )
        except Exception as exc:  # noqa: BLE001 - a notice must never fail the webhook
            logger.error(
                "Payment failure notice for tenant {} (payment {}) failed: {}",
                tenant_id,
                row_id,
                type(exc).__name__,
            )
        return dict(PROCESSED)

    def _failed_charge_rejection(
        self, tenant: Tenant, charge: VerifiedCharge, tier: str, cycle: str, expected: int
    ) -> str | None:
        """Why a failed charge must not flag the tenant (a constant), or None when it may."""
        if charge.amount != expected:
            return "amount"
        if not tenant.provider_subscription_id:
            return "no recorded subscription"
        if tenant.subscription_status != "active":
            return "tenant not active"
        payload_plan = _payment_plan_id(charge.raw)
        if payload_plan is not None:
            try:
                own_plan = self.provider.plan_id(tier, cycle)
            except Exception:  # noqa: BLE001 - cannot prove it is our plan: fail closed
                return "plan unknown"
            if payload_plan != str(own_plan):
                return "payment plan"
        return None

    # ---- tenant mapping by e-mail ----------------------------------------------------

    def _tenants_for_email(self, email: str) -> list[UUID]:
        """Flutterwave tenants whose LATEST successful Flutterwave payment was made with this
        e-mail (case-insensitive). The caller treats anything but exactly one as unmapped."""
        lowered = email.strip().lower()
        candidates = self.db.scalars(
            select(PaymentTransaction.tenant_id)
            .join(Tenant, Tenant.id == PaymentTransaction.tenant_id)
            .where(
                Tenant.billing_provider == "flutterwave",
                PaymentTransaction.provider == "flutterwave",
                PaymentTransaction.status == "success",
                func.lower(PaymentTransaction.customer_email) == lowered,
                _not_out_of_order(),
            )
            .distinct()
        ).all()
        matched: list[UUID] = []
        for tenant_id in candidates:
            latest = self.db.scalar(
                select(PaymentTransaction.customer_email)
                .where(
                    PaymentTransaction.tenant_id == tenant_id,
                    PaymentTransaction.provider == "flutterwave",
                    PaymentTransaction.status == "success",
                    _not_out_of_order(),
                )
                .order_by(
                    PaymentTransaction.paid_at.desc().nulls_last(),
                    PaymentTransaction.created_at.desc(),
                )
                .limit(1)
            )
            if latest is not None and latest.strip().lower() == lowered:
                matched.append(tenant_id)
        return matched

    # ---- subscription.cancelled ------------------------------------------------------

    async def _subscription_cancelled(self, data: dict) -> dict:
        subscription_id = _provider_id(data.get("id"))
        tenant_id = self._cancelled_tenant(subscription_id, _customer_email(data))
        if tenant_id is None:
            return dict(SKIPPED)
        # The payload is not trusted: only the provider's own answer may end a period. Asked
        # before any lock is taken (a provider call is slow).
        if subscription_id is None or not await self._provider_says_stopped(
            subscription_id, tenant_id
        ):
            return dict(SKIPPED)

        tenant = self.db.execute(
            select(Tenant)
            .where(Tenant.id == tenant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if tenant is None or tenant.billing_provider != "flutterwave":
            self.db.commit()
            return dict(SKIPPED)
        if tenant.provider_subscription_id is None and tenant.subscription_ends_at is not None:
            self.db.commit()  # a replay: the end of the period is already recorded
            return dict(SKIPPED)
        if tenant.provider_subscription_id is not None and (
            subscription_id is None or tenant.provider_subscription_id != subscription_id
        ):
            # An older plan we replaced, or an event that does not say which subscription it is
            # about: neither may end the current one.
            self.db.commit()
            logger.warning(
                "Flutterwave subscription.cancelled does not match the recorded subscription of "
                "tenant {} (event subscription {}); ignored",
                tenant.id,
                subscription_id,
            )
            return dict(SKIPPED)

        now = _utcnow()
        cycle = str(tenant.billing_cycle or "monthly")
        period_end = now
        if tenant.subscription_starts_at is not None:
            starts = ensure_utc_aware(tenant.subscription_starts_at)
            if starts is not None and starts + period_length(cycle) > now:
                period_end = starts + period_length(cycle)
        tenant.subscription_ends_at = period_end
        tenant.provider_subscription_id = None
        self.db.add(
            SubscriptionHistory(
                tenant_id=tenant.id,
                action="cancellation",
                previous_tier=tenant.subscription_tier,
                new_tier=tenant.subscription_tier,
                previous_status=tenant.subscription_status,
                new_status=tenant.subscription_status,
                changed_by_type="webhook",
                changed_by_name="Flutterwave Webhook",
                reason="Flutterwave subscription cancelled; access continues until the period ends",
                event_metadata={"subscription_ends_at": period_end.isoformat()},
            )
        )
        self.db.commit()
        return dict(PROCESSED)

    async def _provider_says_stopped(self, subscription_id: str, tenant_id: UUID) -> bool:
        """True only when the provider positively reports the subscription as stopped.

        Any trouble (provider error, subscription not listed, any other status) is "not
        confirmed": logged by id (never the payload, an e-mail or the provider's answer) and
        the event is skipped, so the webhook still answers 200.
        """
        try:
            subscription = await self.provider.get_subscription(subscription_id)
        except Exception as exc:  # noqa: BLE001 - never a 5xx: a retry would ask the same question
            logger.error(
                "Could not confirm Flutterwave subscription {} (tenant {}) is stopped: {}; "
                "cancellation event skipped",
                subscription_id,
                tenant_id,
                type(exc).__name__,
            )
            return False
        if is_subscription_stopped("flutterwave", subscription):
            return True
        logger.warning(
            "Flutterwave subscription.cancelled for subscription {} (tenant {}) but the "
            "provider does not report it stopped; ignored",
            subscription_id,
            tenant_id,
        )
        return False

    def _cancelled_tenant(self, subscription_id: str | None, email: str | None) -> UUID | None:
        """The tenant a cancellation applies to: by the subscription id we recorded when the
        payload has one, else by the customer e-mail (exactly one tenant, or nothing)."""
        if subscription_id is not None:
            owners = self.db.scalars(
                select(Tenant.id).where(
                    Tenant.provider_subscription_id == subscription_id,
                    Tenant.billing_provider == "flutterwave",
                )
            ).all()
            if len(owners) == 1:
                return owners[0]
            if len(owners) > 1:
                logger.error(
                    "Flutterwave subscription {} is recorded on {} tenants; not applied",
                    subscription_id,
                    len(owners),
                )
                return None
        if email is None:
            logger.warning("Flutterwave subscription.cancelled without a usable e-mail or id")
            return None
        matched = self._tenants_for_email(email)
        if len(matched) != 1:
            logger.error(
                "Flutterwave subscription.cancelled (subscription {}) matched {} tenants; not "
                "applied",
                subscription_id,
                len(matched),
            )
            return None
        return matched[0]

    # ---- chargebacks / disputes ------------------------------------------------------

    def _dispute(self, data: dict) -> dict:
        row = self._disputed_transaction(data)
        if row is None:
            logger.error("Flutterwave unmapped dispute event; no reward held (hold it manually)")
            return dict(SKIPPED)
        referral_rewards.record_dispute(self.db, row.tenant_id)
        self.db.commit()
        return dict(PROCESSED)

    def _disputed_transaction(self, data: dict) -> PaymentTransaction | None:
        """The payment a dispute refers to, by a field that identifies OUR transaction: the
        transaction id or the tx_ref (also inside a nested ``transaction`` object). The event's
        own ``id`` is never used: it may be the dispute's id and hit another tenant's payment."""
        sources: list[dict[str, Any]] = [data]
        nested = data.get("transaction")
        if isinstance(nested, dict):
            sources.append(nested)
        for source in sources:
            provider_id = _provider_id(source.get("transaction_id"))
            if provider_id is not None:
                row = self._find_by_provider_id(provider_id)
                if row is not None:
                    return row
            tx_ref = source.get("tx_ref")
            if isinstance(tx_ref, str) and 0 < len(tx_ref) <= 100:
                row = self.db.scalar(
                    select(PaymentTransaction).where(
                        PaymentTransaction.provider == "flutterwave",
                        PaymentTransaction.reference == tx_ref,
                    )
                )
                if row is not None:
                    return row
        return None
