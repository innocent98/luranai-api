"""Paystack webhook event handler service."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.payment import PaymentTransaction
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant
from app.services.billing import enterprise, registry, settlement
from app.services.billing.currency import (
    cancel_previous_paystack_subscription,
    confirm_billing_currency,
)
from app.services.billing.payment_data import record_provider_payload, set_billing_meta
from app.services.plan_catalog import NO_PAID_SUBSCRIPTION_TIERS
from app.services.referral import notifications as referral_notifications
from app.services.referral import payouts as referral_payouts
from app.services.referral import rewards as referral_rewards
from app.services.subscription_service import SubscriptionService
from app.utils.datetime import parse_iso_datetime


class WebhookHandlerService:
    """Service for handling Paystack webhook events."""

    def __init__(self, db: Session):
        self.db = db
        self.subscription_service = SubscriptionService(db)
        # Provider calls a (sync) handler needs AFTER its commit. The webhook route awaits
        # ``run_deferred()``; it never raises, so a failure here cannot turn the event into a 5xx.
        self._deferred: list[Callable[[], Awaitable[None]]] = []

    async def run_deferred(self) -> None:
        """Run the provider calls queued by ``handle_event``; failures are logged, never raised."""
        pending, self._deferred = self._deferred, []
        for action in pending:
            try:
                await action()
            except Exception as exc:  # noqa: BLE001 - the event was already acknowledged
                logger.error(f"Deferred webhook action failed: {type(exc).__name__}")
                try:
                    self.db.rollback()
                except Exception:  # noqa: BLE001 - nothing more to do for a broken session
                    pass

    def handle_event(self, event_type: str, data: dict) -> dict:
        """
        Route webhook events to appropriate handlers.

        Args:
            event_type: Paystack event type (e.g., charge.success)
            data: Event data payload

        Returns:
            dict with processing result

        Raises:
            HTTPException: If event handling fails
        """
        logger.info(f"Processing webhook event: {event_type}")

        handlers = {
            "charge.success": self._handle_charge_success,
            "subscription.create": self._handle_subscription_create,
            "subscription.disable": self._handle_subscription_disable,
            "subscription.not_renew": self._handle_subscription_not_renew,
            "invoice.create": self._handle_invoice_create,
            "invoice.payment_failed": self._handle_invoice_payment_failed,
            "charge.dispute.create": self._handle_dispute_create,
            "transfer.success": self._handle_transfer_event("transfer.success"),
            "transfer.failed": self._handle_transfer_event("transfer.failed"),
            "transfer.reversed": self._handle_transfer_event("transfer.reversed"),
        }

        handler = handlers.get(event_type)
        if not handler:
            logger.warning(f"No handler for event type: {event_type}")
            return {"status": "ignored", "message": f"Event type {event_type} not handled"}

        try:
            result = handler(data)
            logger.info(f"Successfully processed {event_type}")
            return result
        except Exception as e:
            logger.error(f"Error handling {event_type}: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to process webhook: {str(e)}",
            ) from e

    def _handle_charge_success(self, data: dict) -> dict:
        """
        Handle successful payment charge.

        Updates transaction record and upgrades tenant subscription.

        Args:
            data: Charge event data

        Returns:
            dict with processing result
        """
        reference = data.get("reference")
        if not reference:
            raise ValueError("Missing reference in charge.success event")

        logger.info(f"Handling successful charge: {reference}")

        # Find transaction record. The row lock serialises parallel deliveries of the
        # same event, so the status check below cannot race with another worker.
        transaction = (
            self.db.query(PaymentTransaction)
            .filter(PaymentTransaction.reference == reference)
            .with_for_update()
            .first()
        )

        if not transaction:
            logger.warning(f"Transaction not found: {reference}")
            return {"status": "skipped", "message": "Transaction not found"}

        # Paystack retries webhooks. A replay must not re-run the tier upgrade, add a
        # second history row, or overwrite paid_at, so a settled transaction is a no-op.
        if transaction.status == "success":
            logger.info(f"charge.success replay ignored, already processed: {reference}")
            self.db.commit()  # nothing was mutated; this only releases the row lock
            return {"status": "already_processed"}

        # Only Paystack transactions settle here; a Flutterwave/other-currency row must not be
        # activated by a Paystack event (reference collision or tampered payload).
        event_currency = data.get("currency")
        if transaction.provider != "paystack" or (
            event_currency and event_currency != transaction.currency
        ):
            logger.error(
                f"charge.success rejected for transaction {transaction.id}: "
                f"provider/currency mismatch"
            )
            self.db.commit()  # nothing was mutated; this only releases the row lock
            return {"status": "skipped", "message": "Not a Paystack transaction"}

        offer_backed = enterprise.has_offer(transaction)
        # Read before the payload is recorded.
        offer_plan_id = enterprise.pending_plan_id(transaction)
        tx_id, tenant_id = transaction.id, transaction.tenant_id
        if offer_backed and not self._offer_allows_settlement(transaction, data):
            return {"status": "skipped", "message": "Enterprise offer mismatch"}

        if not offer_backed and self._currency_locked_refusal(transaction, data):
            return {"status": "skipped", "message": "Currency does not match the subscription"}

        # Update transaction record
        transaction.status = "success"
        transaction.paid_at = datetime.now(UTC)
        transaction.customer_email = data.get("customer", {}).get("email")
        transaction.customer_code = data.get("customer", {}).get("customer_code")
        transaction.channel = data.get("channel")
        transaction.authorization_code = data.get("authorization", {}).get("authorization_code")
        if offer_backed:
            # Before upgrade_subscription (it commits): the offer is paid in the SAME commit as
            # the tier write, so it can never settle a second time.
            enterprise.mark_offer_paid(self.db, transaction)
        # Readable JSON is never stored: a stripped encrypted copy and a card fingerprint are.
        record_provider_payload(transaction, data)

        # Get tenant's previous tier for history
        tenant = self.db.query(Tenant).filter(Tenant.id == transaction.tenant_id).first()
        previous_tier = tenant.subscription_tier if tenant else None
        previous_status = tenant.subscription_status if tenant else None

        # Upgrade tenant subscription
        upgraded = False
        try:
            self.subscription_service.upgrade_subscription(
                tenant_id=transaction.tenant_id,
                tier=transaction.tier,
                billing_cycle=transaction.billing_cycle,
            )
            upgraded = True

            logger.info(
                f"Upgraded tenant {transaction.tenant_id} to {transaction.tier} {transaction.billing_cycle}"
            )

            # Record subscription history
            history = SubscriptionHistory(
                tenant_id=transaction.tenant_id,
                action="upgrade",
                previous_tier=previous_tier,
                new_tier=transaction.tier,
                previous_status=previous_status,
                new_status="active",
                changed_by_type="webhook",
                changed_by_name="Paystack Webhook",
                reason=f"Payment successful for {transaction.tier} {transaction.billing_cycle}",
                event_metadata={
                    "transaction_reference": reference,
                    "amount": transaction.amount,
                    "billing_cycle": transaction.billing_cycle,
                },
                payment_reference=reference,
            )
            self.db.add(history)

            # Mark any active promotional grant as converted
            try:
                from app.services.promotional_grant_service import PromotionalGrantService

                PromotionalGrantService(self.db).mark_converted_for_tenant(
                    tenant_id=transaction.tenant_id,
                    paid_tier=transaction.tier,
                    paid_billing_cycle=transaction.billing_cycle,
                )
            except Exception as promo_exc:
                logger.error(
                    f"Promo conversion mark failed for tenant {transaction.tenant_id}: {promo_exc}"
                )

            # Dual-currency hooks: record the provider, confirm NGN as the billing currency
            # (the paid charge is the authority) and flag a foreign card on the first Naira
            # charge. Own guard so a failure here never reads as an upgrade failure.
            try:
                if tenant is not None:
                    tenant.billing_provider = "paystack"
                    # A Paystack period has no fixed end: a leftover end date (a cancel at
                    # period end, a Flutterwave period) would flip the tenant back to
                    # canceled/402 on the next request after paying.
                    tenant.subscription_ends_at = None
                    confirm_billing_currency(tenant, transaction.currency, transaction.paid_at)
                authorization = data.get("authorization") or {}
                card_country = authorization.get("country_code")
                settlement.flag_foreign_card_on_first_naira_charge(
                    self.db,
                    transaction.tenant_id,
                    transaction,
                    card_country if isinstance(card_country, str) else None,
                )
            except Exception as hook_exc:  # noqa: BLE001 - never breaks the payment path
                logger.error(
                    f"Billing currency hooks failed for tenant {transaction.tenant_id}: "
                    f"{type(hook_exc).__name__}"
                )

        except Exception as e:
            logger.error(f"Failed to upgrade tenant subscription: {e}")
            transaction.error_message = f"Subscription upgrade failed: {str(e)}"
            # Don't raise - we got the payment, will fix subscription manually

        # Referral reward for the tenant's first payment. After the upgrade (which commits
        # internally) and before the final commit, so the reward row commits with the history row.
        new_reward_id = self._create_referral_reward(transaction)

        self.db.commit()

        if offer_backed and upgraded:
            # After the commit: the settlement is durable first. The tenant's PREVIOUS Paystack
            # subscription would otherwise keep charging next to the new Enterprise one.
            self._deferred.append(
                lambda: self._cancel_previous_subscription(tenant_id, tx_id, offer_plan_id)
            )
        elif offer_backed:
            # The tier write failed and the payment is kept for a manual fix: cancelling the old
            # subscription now could leave the customer with neither. Flag it instead.
            self._flag_previous_subscription_untouched(tenant_id, tx_id)

        # After the commit, so the reward is durable first; a failure here is logged, never raised.
        if new_reward_id is not None:
            referral_notifications.send_conversion_notices(self.db, [new_reward_id])

        return {
            "status": "success",
            "message": "Payment processed and subscription upgraded",
            "transaction_id": str(transaction.id),
            "tenant_id": str(transaction.tenant_id),
        }

    def _flag_previous_subscription_untouched(self, tenant_id: UUID, tx_id: UUID) -> None:
        """The Enterprise upgrade did not apply, so the previous subscription is left running."""
        logger.error(
            f"Enterprise transaction {tx_id} (tenant {tenant_id}) was paid but the upgrade did not "
            f"apply; the previous Paystack subscription was NOT cancelled: fix the tenant by hand "
            f"first, then stop the old subscription"
        )
        try:
            settlement.raise_review_flag(
                self.db, tenant_id, enterprise.PREVIOUS_NOT_CANCELLED_FLAG, payment_id=tx_id
            )
            self.db.commit()
        except Exception as exc:  # noqa: BLE001 - never turns a paid charge into a 5xx
            self.db.rollback()
            logger.error(
                f"Could not raise the review flag for transaction {tx_id}: {type(exc).__name__}"
            )

    async def _cancel_previous_subscription(
        self, tenant_id: UUID, tx_id: UUID, new_plan_id: str | None
    ) -> None:
        """Best effort, after an Enterprise settlement; any trouble is logged (ids) and flagged.

        The settlement is never undone. ``already_processed`` redeliveries never reach this, so
        the cancel is not repeated.
        """
        try:
            outcome = await cancel_previous_paystack_subscription(
                self.db, tenant_id, tx_id, forbidden_plan=new_plan_id
            )
        except Exception as exc:  # noqa: BLE001 - flagged below
            self.db.rollback()
            outcome = f"error_{type(exc).__name__}"
        if outcome in ("ok", "not_found"):
            logger.info(
                f"Previous Paystack subscription of tenant {tenant_id} after Enterprise "
                f"transaction {tx_id}: {outcome}"
            )
            return
        logger.error(
            f"Previous Paystack subscription of tenant {tenant_id} was NOT cancelled after "
            f"Enterprise transaction {tx_id}: {outcome}; stop it by hand in Paystack"
        )
        settlement.raise_review_flag(
            self.db, tenant_id, enterprise.PREVIOUS_NOT_CANCELLED_FLAG, payment_id=tx_id
        )
        self.db.commit()

    async def _disable_void_offer_subscription(
        self, code: str, token: str | None, tenant_id: UUID, offer_id: UUID
    ) -> None:
        """Disable a Paystack subscription of a void offer; on any failure log ids and flag it."""
        try:
            if not token:
                raise ValueError("no email token in the event")
            provider = registry.get_provider("paystack", self.db)
            await provider.cancel(code, email_token=token)
            logger.info(
                f"Disabled subscription {code} of void Enterprise offer {offer_id} "
                f"(tenant {tenant_id})"
            )
        except Exception as exc:  # noqa: BLE001 - flagged for a manual stop below
            logger.error(
                f"Could not disable subscription {code} of void Enterprise offer {offer_id} "
                f"(tenant {tenant_id}): {type(exc).__name__}; stop it by hand in Paystack"
            )
            settlement.raise_review_flag(
                self.db, tenant_id, enterprise.SUBSCRIPTION_NOT_DISABLED_FLAG
            )
            self.db.commit()

    def _offer_allows_settlement(self, transaction: PaymentTransaction, data: dict) -> bool:
        """Judge an Enterprise offer-backed charge; on refusal fail the row and say so (False).

        Only offer rows are checked (today's behaviour for every other row is unchanged). The
        charge must be exactly the offer's amount and currency, the offer open and unexpired when
        the customer paid (``data.paid_at``, else now) and belonging to the row's tenant. The
        row lock is held by the caller; the offer row is locked here. A refusal is a 200 for
        Paystack (a retry cannot fix it) and is logged by id for a manual refund; the Paystack
        subscription it may have created is not cancellable here (no e-mail token) and must be
        stopped by hand.
        """
        paid_at = parse_iso_datetime(data.get("paid_at")) or datetime.now(UTC)
        # Lock order everywhere: payment row (held) -> tenant -> offer.
        self.db.execute(
            select(Tenant)
            .where(Tenant.id == transaction.tenant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        reason = enterprise.offer_refusal(
            self.db,
            transaction,
            amount=data.get("amount"),
            currency=data.get("currency"),
            paid_at=paid_at,
        )
        if reason is None:
            return True
        tx_id, tenant_id = transaction.id, transaction.tenant_id
        logger.error(
            f"Refused a PAID Paystack Enterprise charge: transaction {tx_id} (tenant {tenant_id}): "
            f"{reason}; reconcile or refund, and stop any Paystack subscription it created"
        )
        transaction.status = "failed"
        transaction.error_message = enterprise.OFFER_REFUSAL_MESSAGE
        self.db.commit()  # releases the row and offer locks
        # Visible in the admin flags list: the customer was charged and the recurring Paystack
        # subscription may be live. Ids only. A failure here never changes the answer.
        try:
            settlement.raise_review_flag(
                self.db, tenant_id, enterprise.REFUSED_CHARGE_FLAG, payment_id=tx_id
            )
            self.db.commit()
        except Exception as exc:  # noqa: BLE001 - the refusal log line above is the record
            self.db.rollback()
            logger.error(
                f"Review flag for refused transaction {tx_id} (tenant {tenant_id}) failed: "
                f"{type(exc).__name__}"
            )
        return False

    def _currency_locked_refusal(self, transaction: PaymentTransaction, data: dict) -> bool:
        """Spec §16 soft lock at settlement; on refusal fail the row, flag it, return True.

        An abandoned checkout of the other currency, paid while the tenant's own paid period is
        live, must not flip its currency/provider (two live subscriptions). Never raises out of
        the webhook: a refusal is a 200 (a retry cannot fix it), logged by id for a manual
        refund. The tenant row is locked after the payment row (the shared lock order).
        """
        tenant = self.db.execute(
            select(Tenant)
            .where(Tenant.id == transaction.tenant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        paid_at = parse_iso_datetime(data.get("paid_at")) or datetime.now(UTC)
        if tenant is None or not settlement.violates_currency_lock(
            tenant, transaction.currency, paid_at
        ):
            return False
        tx_id, tenant_id = transaction.id, transaction.tenant_id
        logger.error(
            f"Refused a PAID Paystack charge in the wrong currency: transaction {tx_id} "
            f"(tenant {tenant_id}); reconcile or refund, and stop any Paystack subscription it "
            f"created"
        )
        transaction.status = "failed"
        transaction.error_message = settlement.CURRENCY_LOCKED_ERROR
        self.db.commit()  # releases the row and tenant locks
        try:
            settlement.raise_review_flag(
                self.db, tenant_id, settlement.CURRENCY_LOCKED_FLAG, payment_id=tx_id
            )
            self.db.commit()
        except Exception as exc:  # noqa: BLE001 - the refusal log line above is the record
            self.db.rollback()
            logger.error(
                f"Review flag for refused transaction {tx_id} (tenant {tenant_id}) failed: "
                f"{type(exc).__name__}"
            )
        return True

    def _create_referral_reward(self, transaction: PaymentTransaction) -> UUID | None:
        """Delegates to the shared settlement core (kept as a method for existing callers)."""
        return settlement.create_referral_reward(self.db, transaction)

    def _handle_transfer_event(self, event_type: str):
        """Referral payout transfers: delegate to the payout module.

        The endpoint has already verified the HMAC signature. ``apply_transfer_event`` is
        idempotent and treats an unknown reference or a malformed payload as ``ignored`` (a 200
        for Paystack, never a 500 that would only make it retry).
        """

        def handler(data: dict) -> dict:
            return referral_payouts.apply_transfer_event(self.db, event_type, data)

        return handler

    @staticmethod
    def _dispute_id(data: Any) -> str:
        """Paystack's numeric dispute id as a string, or ``"unknown"``; nothing else is taken
        from the payload, so the log line can safely say which dispute needs a manual hold."""
        raw = data.get("id") if isinstance(data, dict) else None
        if isinstance(raw, int) and not isinstance(raw, bool):
            return str(raw)
        if isinstance(raw, str) and raw.isascii() and raw.isdigit() and len(raw) <= 20:
            return raw
        return "unknown"

    def _handle_dispute_create(self, data: dict) -> dict:
        """Record a payment dispute: stamp the attribution and hold the tenant's referral reward.

        Event: ``charge.dispute.create`` (named in Paystack's docs). The docs do not publish the
        payload fields, so the transaction reference is read defensively from
        ``data.transaction.reference``, then ``data.transaction_reference``, then
        ``data.reference``. A malformed payload (not a dict, non-string/over-long reference,
        unknown transaction) is skipped with a log: a redelivery cannot fix it. A genuine failure
        while recording (database, lock contention) propagates and the endpoint answers 5xx, so
        Paystack redelivers; recording is idempotent. A dispute on ANY recorded payment of an
        attributed tenant holds its reward (conservative; an admin can release it).
        """
        reference = None
        dispute_id = self._dispute_id(data)
        if isinstance(data, dict):
            transaction_data = data.get("transaction")
            reference = (
                (transaction_data.get("reference") if isinstance(transaction_data, dict) else None)
                or data.get("transaction_reference")
                or data.get("reference")
            )
        if not isinstance(reference, str) or not reference.strip() or len(reference) > 100:
            # ERROR, not warning: nothing was held, so the owner has to hold the reward by hand.
            logger.error(
                f"charge.dispute.create (dispute {dispute_id}) without a usable transaction "
                "reference; no reward was held"
            )
            return {"status": "skipped", "message": "Missing or invalid transaction reference"}
        reference = reference.strip()

        transaction = (
            self.db.query(PaymentTransaction)
            .filter(PaymentTransaction.reference == reference)
            .first()
        )
        if not transaction:
            logger.error(
                f"charge.dispute.create (dispute {dispute_id}) for an unknown transaction; "
                "no reward was held"
            )
            return {"status": "skipped", "message": "Transaction not found"}

        reward = referral_rewards.record_dispute(self.db, transaction.tenant_id)
        self.db.commit()
        return {
            "status": "success",
            "message": "Dispute recorded",
            "tenant_id": str(transaction.tenant_id),
            "reward_status": reward.status.value if reward else None,
        }

    def _handle_subscription_create(self, data: dict) -> dict:
        """
        Handle subscription creation event.

        This event is triggered when a recurring subscription is successfully created
        on Paystack after the first payment. It stores the subscription_code which
        is needed for managing the recurring subscription (cancel, check status, etc.).

        Args:
            data: Subscription event data

        Returns:
            dict with processing result
        """
        subscription_code = data.get("subscription_code")
        customer_code = data.get("customer", {}).get("customer_code")
        plan_code = data.get("plan", {}).get("plan_code")

        if not subscription_code:
            raise ValueError("Missing subscription_code in subscription.create event")

        logger.info(f"Handling subscription creation: {subscription_code} (plan: {plan_code})")

        void_offer = enterprise.void_offer_for_plan(self.db, plan_code)
        if void_offer is not None:
            # The plan belongs to an Enterprise offer that was voided: nobody can settle it, so
            # this recurring subscription would charge a customer for nothing. Disable it with
            # the EVENT's own code and token (provider-delivered, not a payer-e-mail lookup) and
            # attach it to no payment row. Open, paid and expired-but-unsettled offers are never
            # touched here: webhook order is not guaranteed.
            offer_id, offer_tenant = void_offer.id, void_offer.tenant_id
            token = data.get("email_token")
            self._deferred.append(
                lambda: self._disable_void_offer_subscription(
                    str(subscription_code),
                    token if isinstance(token, str) else None,
                    offer_tenant,
                    offer_id,
                )
            )
            return {"status": "skipped", "message": "Subscription of a void Enterprise offer"}

        # Find most recent successful transaction for this customer
        transaction = (
            self.db.query(PaymentTransaction)
            .filter(
                PaymentTransaction.customer_code == customer_code,
                PaymentTransaction.status == "success",
            )
            .order_by(PaymentTransaction.created_at.desc())
            .first()
        )

        if not transaction:
            logger.warning(f"No transaction found for customer: {customer_code}")
            return {"status": "skipped", "message": "Transaction not found"}

        # Update with subscription code
        transaction.subscription_code = subscription_code

        # Also ensure tenant subscription is upgraded (in case charge.success didn't trigger it)
        tenant = self.db.query(Tenant).filter(Tenant.id == transaction.tenant_id).first()
        # Free and Trial hold no paid subscription: a paid one created for them is the upgrade.
        if tenant and tenant.subscription_tier in NO_PAID_SUBSCRIPTION_TIERS:
            try:
                logger.info(f"Upgrading tenant {tenant.id} via subscription.create event")
                self.subscription_service.upgrade_subscription(
                    tenant_id=transaction.tenant_id,
                    tier=transaction.tier,
                    billing_cycle=transaction.billing_cycle,
                )
            except Exception as e:
                logger.error(f"Failed to upgrade tenant in subscription.create: {e}")

        self.db.commit()

        logger.info(
            f"Updated transaction {transaction.id} with subscription code {subscription_code}"
        )

        return {
            "status": "success",
            "message": "Subscription created and saved",
            "transaction_id": str(transaction.id),
            "subscription_code": subscription_code,
            "plan_code": plan_code,
        }

    def _handle_subscription_disable(self, data: dict) -> dict:
        """
        Handle subscription cancellation event.

        Updates tenant subscription status to canceled.

        Args:
            data: Subscription event data

        Returns:
            dict with processing result
        """
        subscription_code = data.get("subscription_code")

        if not subscription_code:
            raise ValueError("Missing subscription_code in subscription.disable event")

        logger.info(f"Handling subscription cancellation: {subscription_code}")

        # Find transaction with this subscription code
        transaction = (
            self.db.query(PaymentTransaction)
            .filter(PaymentTransaction.subscription_code == subscription_code)
            .first()
        )

        if not transaction:
            logger.warning(f"No transaction found for subscription: {subscription_code}")
            return {"status": "skipped", "message": "Transaction not found"}

        # Update tenant subscription status
        tenant = self.db.query(Tenant).filter(Tenant.id == transaction.tenant_id).first()
        if tenant:
            tenant.subscription_status = "canceled"
            tenant.subscription_ends_at = datetime.now(UTC)
            self.db.commit()

            logger.info(f"Cancelled subscription for tenant {tenant.id}")

            return {
                "status": "success",
                "message": "Subscription cancelled",
                "tenant_id": str(tenant.id),
            }

        return {"status": "skipped", "message": "Tenant not found"}

    def _handle_subscription_not_renew(self, data: dict) -> dict:
        """
        Handle subscription non-renewal event.

        Updates tenant subscription status.

        Args:
            data: Subscription event data

        Returns:
            dict with processing result
        """
        subscription_code = data.get("subscription_code")

        if not subscription_code:
            raise ValueError("Missing subscription_code in subscription.not_renew event")

        logger.info(f"Handling subscription non-renewal: {subscription_code}")

        # Find transaction with this subscription code
        transaction = (
            self.db.query(PaymentTransaction)
            .filter(PaymentTransaction.subscription_code == subscription_code)
            .first()
        )

        if not transaction:
            logger.warning(f"No transaction found for subscription: {subscription_code}")
            return {"status": "skipped", "message": "Transaction not found"}

        # Update tenant subscription status
        tenant = self.db.query(Tenant).filter(Tenant.id == transaction.tenant_id).first()
        if tenant:
            tenant.subscription_status = "expiring"
            # Don't set end date yet - will end at current billing cycle
            self.db.commit()

            logger.info(f"Marked subscription as expiring for tenant {tenant.id}")

            return {
                "status": "success",
                "message": "Subscription marked as expiring",
                "tenant_id": str(tenant.id),
            }

        return {"status": "skipped", "message": "Tenant not found"}

    def _handle_invoice_create(self, data: dict) -> dict:
        """
        Handle invoice creation event for recurring billing.

        This event is triggered when Paystack creates an invoice for a recurring
        subscription renewal. The invoice will be charged automatically.

        Args:
            data: Invoice event data

        Returns:
            dict with processing result
        """
        subscription_code = data.get("subscription", {}).get("subscription_code")
        invoice_code = data.get("invoice_code")
        amount = data.get("amount")

        if not subscription_code:
            logger.warning("No subscription_code in invoice.create event")
            return {"status": "skipped", "message": "No subscription code"}

        logger.info(
            f"Handling invoice creation: {invoice_code} for subscription: {subscription_code}"
        )

        # Find transaction with this subscription code
        transaction = (
            self.db.query(PaymentTransaction)
            .filter(PaymentTransaction.subscription_code == subscription_code)
            .first()
        )

        if not transaction:
            logger.warning(f"No transaction found for subscription: {subscription_code}")
            return {"status": "skipped", "message": "Transaction not found"}

        # Log the renewal invoice - actual payment will be handled by charge.success or invoice.payment_failed
        amount_value = amount or 0
        logger.info(
            f"Renewal invoice created for tenant {transaction.tenant_id}: "
            f"₦{amount_value/100:.2f} ({transaction.tier} {transaction.billing_cycle})"
        )

        return {
            "status": "success",
            "message": "Invoice logged - awaiting payment",
            "tenant_id": str(transaction.tenant_id),
            "invoice_code": invoice_code,
        }

    def _handle_invoice_payment_failed(self, data: dict) -> dict:
        """
        Handle failed invoice payment event.

        Updates tenant subscription status to past_due.

        Args:
            data: Invoice event data

        Returns:
            dict with processing result
        """
        subscription_code = data.get("subscription", {}).get("subscription_code")

        if not subscription_code:
            logger.warning("No subscription_code in invoice.payment_failed event")
            return {"status": "skipped", "message": "No subscription code"}

        logger.info(f"Handling failed payment for subscription: {subscription_code}")

        # Find transaction with this subscription code
        transaction = (
            self.db.query(PaymentTransaction)
            .filter(PaymentTransaction.subscription_code == subscription_code)
            .first()
        )

        if not transaction:
            logger.warning(f"No transaction found for subscription: {subscription_code}")
            return {"status": "skipped", "message": "Transaction not found"}

        # Update tenant subscription status
        tenant = self.db.query(Tenant).filter(Tenant.id == transaction.tenant_id).first()
        if tenant:
            tenant.subscription_status = "past_due"
            self.db.commit()

            logger.warning(f"Marked subscription as past_due for tenant {tenant.id}")

            # TODO: Send notification email to tenant admin

            return {
                "status": "success",
                "message": "Subscription marked as past_due",
                "tenant_id": str(tenant.id),
            }

        return {"status": "skipped", "message": "Tenant not found"}

    def get_transaction_by_reference(self, reference: str) -> PaymentTransaction | None:
        """
        Get payment transaction by reference.

        Args:
            reference: Transaction reference

        Returns:
            PaymentTransaction or None
        """
        return (
            self.db.query(PaymentTransaction)
            .filter(PaymentTransaction.reference == reference)
            .first()
        )

    def create_transaction(
        self,
        tenant_id: UUID,
        reference: str,
        amount: int,
        tier: str,
        billing_cycle: str,
        customer_email: str | None = None,
        currency: str = "NGN",
        provider: str = "paystack",
        billing_meta: dict | None = None,
    ) -> PaymentTransaction:
        """
        Create a new payment transaction record.

        Args:
            tenant_id: Tenant UUID
            reference: Unique transaction reference
            amount: Amount in kobo
            tier: Subscription tier
            billing_cycle: Billing cycle
            customer_email: Customer email (optional)
            currency: Currency of the amount (default NGN)
            provider: Billing provider (default paystack)
            billing_meta: Bookkeeping stored with the row in the same commit (default none;
                whitelisted keys only, see ``BILLING_META_KEYS``): the upgrade-credit marker
                or the Enterprise offer id

        Returns:
            Created PaymentTransaction
        """
        transaction = PaymentTransaction(
            tenant_id=tenant_id,
            reference=reference,
            amount=amount,
            currency=currency,
            provider=provider,
            status="pending",
            tier=tier,
            billing_cycle=billing_cycle,
            customer_email=customer_email,
        )
        set_billing_meta(transaction, billing_meta)

        self.db.add(transaction)
        self.db.commit()
        self.db.refresh(transaction)

        logger.info(f"Created transaction record: {reference}")

        return transaction
