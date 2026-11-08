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
from app.services.billing.providers.base import BillingProvider, VerifiedCharge
from app.services.billing.settlement import period_length, settle_successful_charge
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

PROCESSED = {"status": "processed"}
ALREADY_PROCESSED = {"status": "already_processed"}
SKIPPED = {"status": "skipped"}
IGNORED = {"status": "ignored"}


def _utcnow() -> datetime:
    return datetime.now(UTC)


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


class FlutterwaveWebhookService:
    def __init__(self, db: Session, provider: BillingProvider):
        self.db = db
        self.provider = provider

    async def handle(self, event: str, data: dict) -> dict:
        if event == "charge.completed":
            return await self._charge_completed(data)
        if event == "subscription.cancelled":
            return self._subscription_cancelled(data)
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
        """The charge answers one of our pending checkouts (matched by tx_ref)."""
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
        if row.status != "pending":
            self.db.commit()  # release the row lock
            if charge.status == "success":
                # Paid, but the checkout was already settled by another charge or refused
                # earlier: the customer may need a refund.
                logger.error(
                    "Paid Flutterwave charge {} arrived for transaction {} (tenant {}) that is "
                    "already {}; reconcile or refund",
                    charge.transaction_id,
                    row_id,
                    tenant_id,
                    row.status,
                )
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

    async def _renewal_charge(self, charge: VerifiedCharge) -> dict:
        """A charge under no checkout we know: a recurring renewal of a Flutterwave tenant."""
        provider_tx = charge.transaction_id
        if charge.currency != "USD":
            logger.error("Flutterwave renewal charge {} is not in USD; skipped", provider_tx)
            return dict(SKIPPED)
        if charge.status not in ("success", "failed"):
            return dict(SKIPPED)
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

        tenant = self.db.execute(
            select(Tenant)
            .where(Tenant.id == tenant_ids[0])
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        tenant_id = tenant_ids[0]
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

        row = PaymentTransaction(
            tenant_id=tenant_id,
            reference=f"flw_{provider_tx}",
            amount=charge.amount,
            currency=charge.currency,
            provider="flutterwave",
            provider_transaction_id=provider_tx,
            tier=tier,
            billing_cycle=cycle,
            status="pending",
            customer_email=charge.customer_email,
        )
        try:
            with self.db.begin_nested():
                self.db.add(row)
                self.db.flush()
        except IntegrityError:
            # The unique (provider, provider_transaction_id) index is the backstop for a race.
            self.db.commit()
            return dict(ALREADY_PROCESSED)

        if charge.status == "failed":
            return await self._failed_renewal(tenant, row, charge)

        expected = self._expected_price(tier, cycle)
        if expected is not None and charge.amount != expected:
            logger.error(
                "Flutterwave renewal charge {} (tenant {}) is not the plan price; settled anyway",
                provider_tx,
                tenant_id,
            )
        row_id = row.id
        with self.db.begin_nested():
            reward_id = settle_successful_charge(
                self.db, row, charge, actor_name="Flutterwave webhook"
            )
            # The period just moved: every credited pending checkout is stale now.
            void_other_credited_pending(self.db, tenant_id, row_id)
        self.db.commit()
        if reward_id is not None:
            referral_notifications.send_conversion_notices(self.db, [reward_id])
        return dict(PROCESSED)

    def _expected_price(self, tier: str, cycle: str) -> int | None:
        """The plan's USD price, or None when it is not a fixed price (enterprise)."""
        if tier not in checkout.PAID_TIERS:
            return None
        return plan_price_minor(PlanService(self.db).get_plan(tier), "USD", cycle)

    async def _failed_renewal(
        self, tenant: Tenant, row: PaymentTransaction, charge: VerifiedCharge
    ) -> dict:
        tenant_id, row_id = tenant.id, row.id
        row.status = "failed"
        row.error_message = RENEWAL_FAILED_ERROR
        if tenant.subscription_status == "active":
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

    def _subscription_cancelled(self, data: dict) -> dict:
        subscription_id = _provider_id(data.get("id"))
        tenant_id = self._cancelled_tenant(subscription_id, _customer_email(data))
        if tenant_id is None:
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
        if (
            subscription_id is not None
            and tenant.provider_subscription_id is not None
            and tenant.provider_subscription_id != subscription_id
        ):
            self.db.commit()
            return dict(SKIPPED)  # an older plan we replaced: it does not end the current one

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
            logger.error("Flutterwave dispute event for an unknown transaction; no reward held")
            return dict(SKIPPED)
        referral_rewards.record_dispute(self.db, row.tenant_id)
        self.db.commit()
        return dict(PROCESSED)

    def _disputed_transaction(self, data: dict) -> PaymentTransaction | None:
        """The payment a dispute refers to: by transaction id, then tx_ref, then (last resort)
        the event's own id, which may be the dispute's rather than the transaction's."""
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
        provider_id = _provider_id(data.get("id"))
        return self._find_by_provider_id(provider_id) if provider_id is not None else None
