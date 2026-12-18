"""Manage tenant subscriptions and tier changes."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.subscription import SubscriptionHistory
from app.db.models.subscription_plan import SubscriptionPlan
from app.db.models.tenant import Tenant, TenantCapabilities
from app.db.models.user import User
from app.services.billing.currency import has_active_paid_subscription
from app.services.billing import enterprise, registry
from app.services.billing.money import plan_price_minor, tenant_currency
from app.services.billing.payment_data import stripped_payload_json
from app.services.billing.provider_status import is_subscription_stopped
from app.services.billing.providers.base import ProviderError
from app.services.billing.registry import provider_for_currency
from app.services.entitlements import apply_plan_to_capabilities
from app.services.plan_catalog import NO_PAID_SUBSCRIPTION_TIERS, TIER_RANK
from app.services.plan_service import PlanService
from app.utils.datetime import ensure_utc_aware

_NEUTRAL_ACTOR_NAME = "Account owner"
_USD_DOWNGRADE_TARGETS = ("lite", "professional", "growth")
_CANCEL_TRIAL_ERROR = "Cannot cancel trial subscription. Trial will expire automatically."
_CANCEL_FREE_ERROR = "You are on the Free plan. There is no paid subscription to cancel."
_DOWNGRADE_TO_NO_PAID_ERROR = (
    "Free and Trial are not downgrade targets. Choose a paid plan, or cancel your subscription."
)
_PROVIDER_NOT_FOUND_NOTICE = (
    "We could not find your subscription with our payment provider. If you are still being "
    "charged, please contact support so renewals can be stopped."
)


# Where an ended trial lands (Free tier spec 2026-12-07 §3). Free is an ordinary, non-lapsed plan,
# so it reuses "active". This constant is the only place that status choice is made: a dedicated
# "free" status later is a one-line change here (plus LAPSED_STATUSES staying clear of it).
FREE_TIER = "free"
FREE_TIER_STATUS = "active"
TRIAL_STATUSES = frozenset({"trialing", "trial"})


def trial_has_ended(tenant: Tenant, now: datetime | None = None) -> bool:
    """True when the tenant is still on a trial status but its trial end date has passed."""
    if tenant.subscription_status not in TRIAL_STATUSES:
        return False
    ends = ensure_utc_aware(tenant.trial_ends_at)
    return ends is not None and (now or datetime.now(UTC)) > ends


def free_landing_due(tenant: Tenant, now: datetime | None = None) -> bool:
    """True when the tenant should be on Free: a trial past its end date, or a stored
    `trial_expired` (the pre-Free lockout status, which the lazy paths self-heal)."""
    return tenant.subscription_status == "trial_expired" or trial_has_ended(tenant, now)


def settle_ended_trial(db: Session, tenant: Tenant) -> bool:
    """The lazy check every request path runs (staff API, chat, websocket, WhatsApp inbound).

    When `free_landing_due`, moves the tenant to Free and commits. It commits even when
    `move_tenant_to_free` returns False (another request won the race): that ends the row lock
    instead of holding it for the rest of the request. Returns whether this call moved it.
    """
    if not free_landing_due(tenant):
        return False
    moved = move_tenant_to_free(db, tenant)
    db.commit()
    return moved


def move_tenant_to_free(db: Session, tenant: Tenant, *, now: datetime | None = None) -> bool:
    """Drop a tenant whose trial has ended onto the permanent Free plan.

    Sets tier "free" with `FREE_TIER_STATUS`, clears `subscription_ends_at` (so `is_lapsed` cannot
    read a stale end date), syncs the stored capabilities to the Free plan row and records a
    `trial_to_free` history entry. `trial_ends_at` is kept as history: analytics and the win-back
    cohort read it, and nothing treats it as lapsed once the status is no longer a trial status.

    Capabilities are written with `respect_overrides=False`: Trial -> Free is a downgrade, so a
    limit a platform admin raised by hand during the trial must not carry onto a free plan.

    Locks the tenant row and re-reads it first, so concurrent requests on the first visit after
    expiry move it once, and a tenant that upgraded (or whose trial was extended) in the meantime
    is left alone. Eligible: a trial status past `trial_ends_at`, or a stored `trial_expired`.

    Returns True when the tenant was moved, False when there was nothing to do. Raises ValueError,
    before changing anything, if the Free plan row or the tenant's capabilities row is missing.
    Flushes but never commits: the caller owns the transaction.
    """
    db.refresh(tenant, with_for_update=True)
    if not free_landing_due(tenant, now):
        return False

    config = PlanService(db).get_plan_config(FREE_TIER)
    capabilities = (
        db.query(TenantCapabilities).filter(TenantCapabilities.tenant_id == tenant.id).first()
    )
    if capabilities is None:
        raise ValueError(f"Capabilities not found for tenant {tenant.id}")

    previous_tier, previous_status = tenant.subscription_tier, tenant.subscription_status
    tenant.subscription_tier = FREE_TIER
    tenant.subscription_status = FREE_TIER_STATUS
    tenant.subscription_ends_at = None
    apply_plan_to_capabilities(capabilities, config, respect_overrides=False)
    db.add(
        SubscriptionHistory(
            tenant_id=tenant.id,
            action="trial_to_free",
            previous_tier=previous_tier,
            new_tier=FREE_TIER,
            previous_status=previous_status,
            new_status=FREE_TIER_STATUS,
            changed_by_type="system",
            changed_by_name="Trial expiry",
            reason="Trial ended; moved to the Free plan",
            event_metadata={
                "trial_ends_at": (
                    tenant.trial_ends_at.isoformat() if tenant.trial_ends_at else None
                )
            },
        )
    )
    db.flush()
    logger.info("Tenant {} trial ended; moved to the Free plan", tenant.id)
    return True


class SubscriptionChangedError(Exception):
    """The tenant's subscription changed while a USD cancel/downgrade was talking to the
    provider (e.g. a checkout settled). Nothing was written; the caller answers 409."""


class SubscriptionService:
    """Manage tenant subscriptions and tier changes."""

    def __init__(self, db: Session):
        """Initialize subscription service with database session."""
        self.db = db
        self.plan_service = PlanService(db)

    def upgrade_subscription(
        self, tenant_id: UUID, tier: str, billing_cycle: str = "monthly", *, commit: bool = True
    ) -> Tenant:
        """
        Upgrade tenant to paid tier.

        Args:
            tenant_id: Tenant UUID
            tier: New tier (lite, professional, enterprise)
            billing_cycle: monthly or annual
            commit: when False, flush instead of committing (and skip the refresh) so the
                caller can finish a larger unit of work and commit once

        Returns:
            Updated tenant

        Raises:
            ValueError: If tenant not found or invalid tier
        """
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if not tenant:
            raise ValueError("Tenant not found")

        if not self.plan_service.validate_tier(tier):
            raise ValueError(f"Invalid tier: {tier}")

        # Update tenant subscription
        tenant.subscription_tier = tier
        tenant.subscription_status = "active"
        tenant.billing_cycle = billing_cycle
        tenant.subscription_starts_at = datetime.now(UTC)
        tenant.trial_ends_at = None  # Clear trial

        # Update capabilities based on tier. Upgrades preserve manual overrides.
        self._update_capabilities_for_tier(tenant_id, tier, respect_overrides=True, commit=commit)

        if commit:
            self.db.commit()
            self.db.refresh(tenant)
        else:
            self.db.flush()

        return tenant

    def _update_capabilities_for_tier(
        self,
        tenant_id: UUID,
        tier: str,
        respect_overrides: bool = False,
        *,
        commit: bool = True,
    ):
        """
        Update tenant capabilities based on tier.

        respect_overrides controls whether a super admin's manual capability
        override (tracked in override_flags) survives this sync. Callers
        pass it explicitly rather than have it inferred from tier
        comparison -- the caller already knows its own direction
        (downgrade_subscription validates that direction against its own
        tier_order check before ever reaching this call), so a second,
        inferred source of truth for direction would only invite drift.

        - True (what upgrade_subscription passes): a field listed in
          override_flags is left untouched. This is the decided intent --
          a platform admin's manual grant should not be undone by a
          routine tier bump.
        - False (what downgrade_subscription passes, and the default so a
          caller that forgets to pass this explicitly cannot accidentally
          leak a capability past a downgrade): every field in the tier's
          plan config is written unconditionally, and any override flag
          for a field this sync just overwrote is cleared. Keeping a
          manually-raised limit past a downgrade would be undetected
          revenue leakage; clearing the flag (not just the value) also
          prevents that field from staying permanently exempt from every
          future ordinary sync -- same fix as
          PlatformSubscriptionService._update_capabilities_with_overrides's
          bypass mode.
        """
        config = self.plan_service.get_plan_config(tier)

        capabilities = (
            self.db.query(TenantCapabilities)
            .filter(TenantCapabilities.tenant_id == tenant_id)
            .first()
        )

        if not capabilities:
            raise ValueError("Capabilities not found")

        apply_plan_to_capabilities(capabilities, config, respect_overrides=respect_overrides)

        if commit:
            self.db.commit()
        else:
            self.db.flush()

    def get_my_subscription(self, tenant_id: UUID) -> dict[str, Any]:
        """
        Get user's current subscription details.

        Args:
            tenant_id: Tenant UUID

        Returns:
            Dict with subscription details including status, dates, and capabilities

        Raises:
            ValueError: If tenant not found
        """
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if not tenant:
            raise ValueError("Tenant not found")

        now = datetime.now(UTC)
        is_trial = tenant.subscription_tier == "trial"
        # Free and Trial hold no paid subscription: no next bill, nothing to cancel, no plan price.
        no_paid = tenant.subscription_tier in NO_PAID_SUBSCRIPTION_TIERS
        trial_ends_at = ensure_utc_aware(tenant.trial_ends_at)
        subscription_ends_at = ensure_utc_aware(tenant.subscription_ends_at)

        # Calculate days until expiry
        days_until_expiry = None
        if is_trial and trial_ends_at:
            days_until_expiry = (trial_ends_at - now).days
        elif subscription_ends_at:
            days_until_expiry = (subscription_ends_at - now).days

        # Calculate next billing date (for active subscriptions)
        next_billing_date = None
        if tenant.subscription_status == "active" and not no_paid:
            if tenant.subscription_starts_at and tenant.billing_cycle:
                if tenant.billing_cycle == "monthly":
                    next_billing_date = tenant.subscription_starts_at + timedelta(days=30)
                elif tenant.billing_cycle == "annual":
                    next_billing_date = tenant.subscription_starts_at + timedelta(days=365)

        # Determine if user can upgrade or cancel
        can_upgrade = no_paid or tenant.subscription_tier in ["lite", "professional"]
        can_cancel = tenant.subscription_status == "active" and not no_paid

        currency = tenant_currency(tenant)
        current_plan_price: int | None = None
        if not no_paid and tenant.subscription_tier != "enterprise":
            plan = (
                self.db.query(SubscriptionPlan)
                .filter(SubscriptionPlan.tier == tenant.subscription_tier)
                .first()
            )
            if plan is not None:
                current_plan_price = plan_price_minor(
                    plan, currency, "annual" if tenant.billing_cycle == "annual" else "monthly"
                )

        return {
            "tenant_id": tenant.id,
            "tenant_name": tenant.name,
            "subscription_tier": tenant.subscription_tier,
            "subscription_status": tenant.subscription_status,
            "billing_cycle": tenant.billing_cycle,
            "trial_ends_at": tenant.trial_ends_at,
            "subscription_starts_at": tenant.subscription_starts_at,
            "subscription_ends_at": tenant.subscription_ends_at,
            "next_billing_date": next_billing_date,
            "can_upgrade": can_upgrade,
            "can_cancel": can_cancel,
            "is_trial": is_trial,
            "days_until_expiry": days_until_expiry,
            "billing_currency": currency,
            "billing_provider": tenant.billing_provider,
            "billing_currency_locked": has_active_paid_subscription(tenant, now),
            "checkout_available": provider_for_currency(currency, self.db) is not None,
            "current_plan_price": current_plan_price,
            "enterprise_offer": enterprise.summary_view(
                enterprise.get_open_offer(self.db, tenant.id, now)
            ),
        }

    def cancel_subscription(
        self,
        tenant_id: UUID,
        reason: str | None = None,
        immediate: bool = False,
        user_id: UUID | None = None,
        user_email: str | None = None,
    ) -> dict[str, Any]:
        """
        Cancel user's subscription.

        Args:
            tenant_id: Tenant UUID
            reason: Reason for cancellation (optional)
            immediate: If True, cancel immediately. If False, cancel at end of billing period.
            user_id: User ID who initiated cancellation
            user_email: User email who initiated cancellation

        Returns:
            Dict with cancellation details

        Raises:
            ValueError: If tenant not found, already canceled, or on trial
        """
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if not tenant:
            raise ValueError("Tenant not found")

        self._ensure_cancellable(tenant)

        # Store previous state
        previous_status = tenant.subscription_status
        previous_tier = tenant.subscription_tier

        now = datetime.now(UTC)

        if immediate:
            # Cancel immediately
            tenant.subscription_status = "canceled"
            tenant.subscription_ends_at = now
            message = "Subscription canceled immediately"
            refund_eligible = True  # May be eligible for prorated refund
            can_reactivate_until = now + timedelta(days=30)  # 30-day grace period
        else:
            # Cancel at end of billing period
            tenant.subscription_status = "active"  # Keep active until end

            # Calculate end date based on billing cycle
            if tenant.subscription_starts_at and tenant.billing_cycle:
                if tenant.billing_cycle == "monthly":
                    ends_at = tenant.subscription_starts_at + timedelta(days=30)
                elif tenant.billing_cycle == "annual":
                    ends_at = tenant.subscription_starts_at + timedelta(days=365)
                else:
                    ends_at = now + timedelta(days=30)  # Default 30 days

                tenant.subscription_ends_at = ends_at
                message = f"Subscription will be canceled on {ends_at.strftime('%Y-%m-%d')}"
                refund_eligible = False  # No refund if canceled at end of period
                can_reactivate_until = ends_at
            else:
                # No billing cycle info, cancel immediately
                tenant.subscription_ends_at = now
                tenant.subscription_status = "canceled"
                message = "Subscription canceled immediately"
                refund_eligible = False
                can_reactivate_until = now + timedelta(days=30)

        # Record cancellation in subscription history
        history = SubscriptionHistory(
            tenant_id=tenant_id,
            action="cancellation",
            previous_tier=previous_tier,
            new_tier=tenant.subscription_tier,
            previous_status=previous_status,
            new_status=tenant.subscription_status,
            changed_by_type="user",
            changed_by_id=user_id,
            changed_by_name=user_email or "Unknown User",
            reason=reason or "User requested cancellation",
            event_metadata={
                "immediate": immediate,
                "ends_at": (
                    tenant.subscription_ends_at.isoformat() if tenant.subscription_ends_at else None
                ),
            },
        )
        self.db.add(history)

        self.db.commit()
        self.db.refresh(tenant)

        return {
            "message": message,
            "status": tenant.subscription_status,
            "ends_at": tenant.subscription_ends_at,
            "refund_eligible": refund_eligible,
            "can_reactivate_until": can_reactivate_until,
        }

    # ---- USD (Flutterwave) cancel: always end of period -------------------------------

    @staticmethod
    def _ensure_cancellable(tenant: Tenant) -> None:
        """Raise ValueError when there is no paid subscription to cancel.

        Free must never be cancelled: it would drop the tenant into ``canceled`` (a lockout).
        """
        if tenant.subscription_tier == "trial":
            raise ValueError(_CANCEL_TRIAL_ERROR)
        if tenant.subscription_tier in NO_PAID_SUBSCRIPTION_TIERS:
            raise ValueError(_CANCEL_FREE_ERROR)
        if tenant.subscription_status in ["canceled", "trial_expired"]:
            raise ValueError("Subscription is already canceled")

    def _usd_cancel_already_scheduled(self, tenant: Tenant) -> bool:
        """True when the provider subscription was already cancelled for this very period.

        Read from the history: a successful USD cancel pins the period start; a Flutterwave
        ``subscription.cancelled`` webhook row counts when it was written after the period
        began. A repeated request then neither calls the provider again nor reports a false
        "not found".
        """
        if tenant.provider_subscription_id is not None:
            return False
        latest = self.db.scalars(
            select(SubscriptionHistory)
            .where(
                SubscriptionHistory.tenant_id == tenant.id,
                SubscriptionHistory.action.in_(("cancellation", "downgrade_scheduled")),
            )
            .order_by(SubscriptionHistory.created_at.desc())
            .limit(1)
        ).first()
        starts = ensure_utc_aware(tenant.subscription_starts_at)
        if latest is None or starts is None:
            return False
        meta = latest.event_metadata or {}
        if (
            meta.get("provider") == "flutterwave"
            and meta.get("provider_cancel") == "ok"
            and meta.get("period_start") == starts.isoformat()
        ):
            return True
        created = ensure_utc_aware(latest.created_at)
        return (
            latest.action == "cancellation"
            and latest.changed_by_type == "webhook"
            and created is not None
            and created >= starts
        )

    async def _usd_subscription_is_inactive(self, provider: Any, subscription_id: str) -> bool:
        """True only when the provider positively reports the subscription as cancelled.

        Used after a failed cancel call: the cancel may have gone through earlier (a retry), in
        which case the subscription is already stopped. Any doubt answers False.
        """
        try:
            subscription = await provider.get_subscription(subscription_id)
        except Exception as exc:  # noqa: BLE001 - doubt means "not proven cancelled"
            logger.error(
                "Checking Flutterwave subscription {} after a failed cancel failed: {}",
                subscription_id,
                type(exc).__name__,
            )
            return False
        return is_subscription_stopped("flutterwave", subscription)

    async def _find_usd_subscription_id(
        self, provider: Any, tenant: Tenant, user_email: str | None
    ) -> str | None:
        """The tenant's Flutterwave subscription id when none is recorded, else None.

        Only the AUTHENTICATED user's e-mail is used: the e-mail on a payment row is the payer's
        after settlement and proves nothing about this tenant. A subscription another tenant
        references is never returned. A provider failure raises ``ProviderError`` (it is not
        "not found": the customer retries).
        """
        from app.services.billing.checkout import held_by_other_tenant

        if not user_email:
            return None
        try:
            plan_id = provider.plan_id(
                str(tenant.subscription_tier), str(tenant.billing_cycle or "monthly")
            )
        except Exception:  # noqa: BLE001 - no provider plan configured for this tier
            logger.warning("No provider plan id for the tier of tenant {}", tenant.id)
            return None
        try:
            found = await provider.find_subscription_id(user_email, plan_id)
        except Exception as exc:  # noqa: BLE001 - surfaced as a 502, details stay in the log
            logger.error(
                "Looking up the subscription of tenant {} failed: {}", tenant.id, type(exc).__name__
            )
            raise ProviderError("Payment provider error") from None
        if found is None:
            return None
        if held_by_other_tenant(self.db, found, tenant.id):
            logger.error(
                "Subscription {} found for tenant {} is held by another tenant; not cancelled",
                found,
                tenant.id,
            )
            return None
        return found

    async def cancel_usd_subscription(
        self,
        tenant: Tenant,
        reason: str | None,
        user_id: UUID | None,
        user_email: str | None,
        *,
        action: str = "cancellation",
        extra_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cancel a Flutterwave (USD) subscription at the end of the paid period.

        Stops provider renewals (the recorded subscription id, else a lookup by the
        authenticated user's e-mail), keeps the status and the tier, and sets
        ``subscription_ends_at`` to the period end. ``immediate`` does not exist for USD: there
        is no refund path. Raises ``ValueError`` (nothing to cancel) and ``ProviderError`` (the
        provider failed: nothing was changed). When no provider subscription can be found, the
        end of access is still recorded and ``provider_cancel`` is ``"not_found"``.

        Order: read (lookup), provider call, then lock the tenant, re-check, write, commit; the
        lock is never held across a provider call.
        """
        tenant_id = tenant.id
        self._ensure_cancellable(tenant)
        # What the provider work below is based on; compared again under the lock.
        snapshot = (
            tenant.provider_subscription_id,
            ensure_utc_aware(tenant.subscription_starts_at),
        )
        already = self._usd_cancel_already_scheduled(tenant)
        if already and action == "cancellation":
            return self._usd_cancel_outcome(tenant, "ok")  # a repeat request: nothing to do
        provider_cancel = "ok"
        if not already:
            provider = registry.get_provider("flutterwave", self.db)
            subscription_id = tenant.provider_subscription_id
            if subscription_id is None:
                subscription_id = await self._find_usd_subscription_id(provider, tenant, user_email)
            if subscription_id is None:
                provider_cancel = "not_found"
                logger.error(
                    "No Flutterwave subscription found to cancel for tenant {}; renewals must be "
                    "stopped manually if the customer is still charged",
                    tenant_id,
                )
            else:
                try:
                    await provider.cancel(subscription_id)
                except Exception as exc:  # noqa: BLE001 - surfaced as a 502, nothing changed
                    logger.error(
                        "Cancelling Flutterwave subscription {} of tenant {} failed: {}",
                        subscription_id,
                        tenant_id,
                        type(exc).__name__,
                    )
                    # A retry after a cancel that went through but was never recorded: the
                    # provider now says it is not active, so the outcome is the same.
                    if not await self._usd_subscription_is_inactive(provider, subscription_id):
                        raise ProviderError("Payment provider error") from None

        locked = self.db.execute(
            select(Tenant)
            .where(Tenant.id == tenant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one()
        try:
            self._ensure_cancellable(locked)  # it may have changed during the provider call
        except ValueError:
            self.db.commit()  # nothing written: release the lock
            raise
        if snapshot != (
            locked.provider_subscription_id,
            ensure_utc_aware(locked.subscription_starts_at),
        ):
            # A checkout settled during the provider call: the id we cancelled or the period we
            # computed from is stale. Write nothing; the customer reviews and retries.
            self.db.commit()  # release the lock
            logger.warning("Subscription of tenant {} changed during a USD cancel", tenant_id)
            raise SubscriptionChangedError(str(tenant_id))

        outcome = self._usd_cancel_outcome(locked, provider_cancel)
        ends_at, new_status = outcome["ends_at"], outcome["status"]
        cycle = str(locked.billing_cycle or "monthly")
        starts = ensure_utc_aware(locked.subscription_starts_at)
        previous_status = locked.subscription_status

        locked.subscription_ends_at = ends_at
        locked.subscription_status = new_status
        locked.provider_subscription_id = None
        self.db.add(
            SubscriptionHistory(
                tenant_id=tenant_id,
                action=action,
                previous_tier=locked.subscription_tier,
                new_tier=locked.subscription_tier,
                previous_status=previous_status,
                new_status=new_status,
                changed_by_type="user",
                changed_by_id=user_id,
                # The history is shown to platform admins: a name, never the user's e-mail.
                changed_by_name=self._actor_display_name(user_id),
                reason=reason or "User requested cancellation",
                event_metadata={
                    "provider": "flutterwave",
                    "provider_cancel": provider_cancel,
                    "immediate": False,
                    "ends_at": ends_at.isoformat(),
                    "billing_cycle": cycle,
                    "period_start": starts.isoformat() if starts is not None else None,
                    **(extra_metadata or {}),
                },
            )
        )
        self.db.commit()
        return outcome

    def _actor_display_name(self, user_id: UUID | None) -> str:
        """The user's full name for a history row, else a neutral label (never an e-mail)."""
        name = None
        if user_id is not None:
            try:
                user = self.db.get(User, user_id)
                name = (user.full_name or "").strip() if user is not None else None
            except Exception as exc:  # noqa: BLE001 - a name is cosmetic; never fail the cancel
                logger.warning(
                    "Could not read the user name for a history row: {}", type(exc).__name__
                )
        return name or _NEUTRAL_ACTOR_NAME

    @staticmethod
    def _usd_cancel_outcome(tenant: Tenant, provider_cancel: str) -> dict[str, Any]:
        """What a USD cancel does to ``tenant`` now, as the response dict (nothing is written)."""
        from app.services.billing.settlement import period_length

        now = datetime.now(UTC)
        cycle = str(tenant.billing_cycle or "monthly")
        starts = ensure_utc_aware(tenant.subscription_starts_at)
        if starts is not None and starts + period_length(cycle) > now:
            ends_at = starts + period_length(cycle)
            new_status = tenant.subscription_status
            message = f"Subscription will be canceled on {ends_at.strftime('%Y-%m-%d')}"
            can_reactivate_until = ends_at
        else:
            # The paid period is already over: nothing is left to keep.
            ends_at = now
            new_status = "canceled"
            message = "Subscription canceled"
            can_reactivate_until = now + timedelta(days=30)
        if provider_cancel == "not_found":
            message = f"{message}. {_PROVIDER_NOT_FOUND_NOTICE}"
        return {
            "message": message,
            "status": new_status,
            "ends_at": ends_at,
            "refund_eligible": False,
            "can_reactivate_until": can_reactivate_until,
            "provider_cancel": provider_cancel,
        }

    def get_subscription_history(
        self,
        tenant_id: UUID,
        limit: int = 20,
    ) -> list[SubscriptionHistory]:
        """
        Get subscription change history for a tenant.

        Args:
            tenant_id: Tenant UUID
            limit: Maximum number of history records to return (default 20)

        Returns:
            List of SubscriptionHistory records, most recent first

        Raises:
            ValueError: If tenant not found
        """
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if not tenant:
            raise ValueError("Tenant not found")

        history = (
            self.db.query(SubscriptionHistory)
            .filter(SubscriptionHistory.tenant_id == tenant_id)
            .order_by(SubscriptionHistory.created_at.desc())
            .limit(limit)
            .all()
        )

        return history

    async def downgrade_subscription(
        self,
        tenant_id: UUID,
        new_tier: str,
        reason: str | None = None,
        user_id: UUID | None = None,
        user_email: str | None = None,
    ) -> dict[str, Any]:
        """
        Downgrade tenant to lower tier (immediate, no refund).

        This method:
        1. Validates the new tier exists and is lower than current
        2. Validates tenant data fits within new tier limits
        3. Updates tenant subscription immediately
        4. Updates Paystack subscription to new plan (critical for correct renewal pricing)
        5. Updates capabilities based on new tier
        6. Records downgrade in subscription history

        Args:
            tenant_id: Tenant UUID
            new_tier: Target tier (must be lower than current)
            reason: User-provided reason (optional)
            user_id: User initiating downgrade
            user_email: User email

        Returns:
            Dict with downgrade details including new tier, next billing info, warnings

        Raises:
            ValueError: If validation fails, invalid tier, or not a downgrade
        """
        from uuid import uuid4

        from loguru import logger

        from app.db.models.payment import PaymentTransaction
        from app.services.paystack_service import PaystackService
        from app.services.subscription_validation_service import SubscriptionValidationService

        # 1. Get current tenant state
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if not tenant:
            raise ValueError("Tenant not found")

        current_tier = tenant.subscription_tier

        # 2. Validate new tier exists
        if not self.plan_service.validate_tier(new_tier):
            raise ValueError(f"Invalid tier: {new_tier}")

        # Landing a paid tenant on Free or Trial would leave its provider subscription renewing at
        # the old price; a paid cancellation landing on Free is a follow-up (Free tier spec).
        if new_tier in NO_PAID_SUBSCRIPTION_TIERS:
            raise ValueError(_DOWNGRADE_TO_NO_PAID_ERROR)

        # 3. Validate downgrade direction (not upgrade)
        tier_order = TIER_RANK
        if tier_order.get(new_tier, -1) >= tier_order.get(current_tier, -1):
            raise ValueError("Use upgrade endpoint for tier increases")

        # USD (Flutterwave): the target must be a plan the customer can check out on later.
        if tenant.billing_provider == "flutterwave" and new_tier not in _USD_DOWNGRADE_TARGETS:
            raise ValueError("Choose lite, professional or growth to downgrade to")

        # 4. Validate data fits new tier limits
        validation_service = SubscriptionValidationService(self.db)
        validation_result = validation_service.validate_tier_change(tenant_id, new_tier)

        if not validation_result.valid:
            raise ValueError(
                {
                    "error": "data_exceeds_limits",
                    "violations": [v.dict() for v in validation_result.violations],
                    "message": "Your current usage exceeds the new tier's limits",
                }
            )

        if tenant.billing_provider == "flutterwave":
            return await self._downgrade_usd(
                tenant, new_tier, reason, user_id, user_email, validation_result.warnings
            )

        # 5. Store previous state for audit
        previous_tier = tenant.subscription_tier
        previous_status = tenant.subscription_status

        # 6. Update tenant subscription (immediate downgrade)
        tenant.subscription_tier = new_tier
        # Keep status as "active" (still paid subscription)
        # Keep billing_cycle unchanged
        # Keep subscription_starts_at unchanged (for next billing calculation)

        # 7. Update Paystack subscription to new plan (CRITICAL for correct auto-renewal)
        try:
            # Get the most recent transaction with subscription_code
            transaction = (
                self.db.query(PaymentTransaction)
                .filter(
                    PaymentTransaction.tenant_id == tenant_id,
                    PaymentTransaction.subscription_code.isnot(None),
                    PaymentTransaction.status == "success",
                )
                .order_by(PaymentTransaction.created_at.desc())
                .first()
            )

            if transaction and transaction.subscription_code and transaction.authorization_code:
                # Create new subscription with new plan (replaces old one)
                paystack_service = PaystackService(self.db)
                if not tenant.billing_cycle:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Missing billing cycle for tenant",
                    )
                billing_cycle = str(tenant.billing_cycle)
                new_plan_code = paystack_service.get_plan_code(new_tier, billing_cycle)

                # Create new subscription with new plan
                if not transaction.customer_code:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Missing customer code for subscription",
                    )
                new_subscription = await paystack_service.create_subscription(
                    customer_code=transaction.customer_code,
                    plan_code=new_plan_code,
                    authorization_code=transaction.authorization_code,
                )

                # Create new transaction record for the downgrade
                new_amount = self.plan_service.get_pricing(new_tier, billing_cycle)
                new_transaction = PaymentTransaction(
                    tenant_id=tenant_id,
                    reference=f"luran_downgrade_{tenant_id}_{uuid4().hex[:8]}",
                    amount=new_amount,
                    currency="NGN",
                    status="success",  # Downgrade is immediate, no payment needed
                    tier=new_tier,
                    billing_cycle=tenant.billing_cycle,
                    customer_email=transaction.customer_email,
                    customer_code=transaction.customer_code,
                    authorization_code=transaction.authorization_code,
                    subscription_code=new_subscription["subscription_code"],
                    paystack_data_encrypted=stripped_payload_json(new_subscription),
                )
                self.db.add(new_transaction)

                logger.info(
                    f"Updated Paystack subscription: {new_subscription['subscription_code']} "
                    f"(plan: {new_plan_code})"
                )

        except Exception as e:
            logger.error(f"Failed to update Paystack subscription: {e}")
            # Don't fail the whole downgrade - tier is updated in our DB
            # Platform admin can manually fix Paystack subscription if needed
            # But log it clearly for monitoring
            validation_result.warnings.append(
                "Downgrade completed, but billing system update may require manual adjustment"
            )

        # 8. Update capabilities based on new tier. Downgrades ignore manual
        # overrides -- a tenant landing on a lower tier gets that tier's
        # real limits, including any field a super admin previously raised
        # by hand (see _update_capabilities_for_tier's docstring).
        self._update_capabilities_for_tier(tenant_id, new_tier, respect_overrides=False)

        # 9. Record in subscription history
        history = SubscriptionHistory(
            tenant_id=tenant_id,
            action="downgrade",
            previous_tier=previous_tier,
            new_tier=new_tier,
            previous_status=previous_status,
            new_status=tenant.subscription_status,
            changed_by_type="user",
            changed_by_id=user_id,
            changed_by_name=user_email or "Unknown User",
            reason=reason or "User requested downgrade",
            event_metadata={
                "billing_cycle": tenant.billing_cycle,
                "validation_warnings": validation_result.warnings,
                "immediate": True,
                "refund_issued": False,
            },
        )
        self.db.add(history)

        self.db.commit()
        self.db.refresh(tenant)

        # 10. Calculate next billing info
        next_billing_date = None
        if tenant.subscription_starts_at and tenant.billing_cycle:
            if tenant.billing_cycle == "monthly":
                next_billing_date = tenant.subscription_starts_at + timedelta(days=30)
            elif tenant.billing_cycle == "annual":
                next_billing_date = tenant.subscription_starts_at + timedelta(days=365)

        # 11. Get new tier pricing
        new_pricing = self.plan_service.get_plan(new_tier)

        return {
            "success": True,
            "message": f"Successfully downgraded to {new_tier}",
            "previous_tier": previous_tier,
            "new_tier": new_tier,
            "next_billing_date": next_billing_date,
            "next_billing_amount_kobo": (
                new_pricing.monthly_price_kobo
                if tenant.billing_cycle == "monthly"
                else new_pricing.annual_price_kobo
            ),
            "warnings": validation_result.warnings,
        }

    async def _downgrade_usd(
        self,
        tenant: Tenant,
        new_tier: str,
        reason: str | None,
        user_id: UUID | None,
        user_email: str | None,
        validation_warnings: list[str],
    ) -> dict[str, Any]:
        """USD downgrade: stop the Flutterwave renewals now, keep the current tier until the
        paid period ends, then the customer checks out on the smaller plan (no refund, no
        proration, and no provider call that could change the plan in place)."""
        previous_tier = str(tenant.subscription_tier)
        cycle = str(tenant.billing_cycle or "monthly")
        warnings = list(validation_warnings)
        # Priced first: nothing may be cancelled at the provider if the quote cannot be built.
        new_price = plan_price_minor(self.plan_service.get_plan(new_tier), "USD", cycle)
        cancel = await self.cancel_usd_subscription(
            tenant,
            reason or "User requested downgrade",
            user_id,
            user_email,
            action="downgrade_scheduled",
            extra_metadata={
                "target_tier": new_tier,
                "validation_warnings": warnings,
                "refund_issued": False,
            },
        )
        if cancel["provider_cancel"] == "not_found":
            warnings.append(_PROVIDER_NOT_FOUND_NOTICE)
        ends_at = cancel["ends_at"]
        return {
            "success": True,
            "message": (
                f"Your plan will change to {new_tier} when your current period ends on "
                f"{ends_at.strftime('%Y-%m-%d')}. Until then you keep {previous_tier}."
            ),
            "previous_tier": previous_tier,
            "new_tier": new_tier,
            "next_billing_date": ends_at,
            "next_billing_amount_kobo": None,
            "next_billing_amount": new_price,
            "next_billing_currency": "USD",
            "effective_at": ends_at,
            "checkout_required": True,
            "warnings": warnings,
        }
