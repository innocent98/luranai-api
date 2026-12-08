"""Platform admin subscription management service."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db.models.billing_flag import BillingReviewFlag
from app.db.models.email_notification import EmailNotification
from app.db.models.payment import PaymentTransaction
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant, TenantCapabilities
from app.schemas.platform_subscription import (
    BillingFlagResponse,
    PaymentTransactionResponse,
    PricingPlanResponse,
    SubscriptionHistoryResponse,
    SubscriptionOverrideResponse,
    TrialReminderHistoryResponse,
    TrialReminderNotificationResponse,
    TenantSubscriptionDetailResponse,
    TrialExtensionResponse,
)
from app.utils.datetime import ensure_utc_aware
from app.services.billing.currency import has_active_paid_subscription
from app.services.billing.money import Currency, format_money, plan_price_minor, tenant_currency
from app.services.billing.registry import provider_for_currency
from app.services.entitlements import apply_plan_to_capabilities
from app.services.plan_catalog import NO_PAID_SUBSCRIPTION_TIERS
from app.services.plan_service import PlanService
from app.services.subscription_service import FREE_TIER, FREE_TIER_STATUS, SubscriptionService


class PlatformSubscriptionService:
    """Platform admin operations for subscription management."""

    def __init__(self, db: Session):
        """Initialize platform subscription service."""
        self.db = db
        self.subscription_service = SubscriptionService(db)
        self.plan_service = PlanService(db)

    def override_tenant_subscription(
        self,
        tenant_id: UUID,
        tier: str,
        billing_cycle: str | None,
        reason: str,
        admin_id: UUID,
        admin_name: str,
        apply_tier_capabilities: bool = True,
    ) -> SubscriptionOverrideResponse:
        """
        Manually override a tenant's subscription (platform admin only).

        Args:
            tenant_id: Tenant UUID
            tier: New tier to assign
            billing_cycle: Billing cycle (null for free and trial)
            reason: Reason for override (audit trail)
            admin_id: Platform admin ID making the change
            admin_name: Platform admin name
            apply_tier_capabilities: Reset capabilities to tier defaults

        Returns:
            SubscriptionOverrideResponse

        Raises:
            ValueError: If tenant not found or invalid tier
        """
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if not tenant:
            raise ValueError("Tenant not found")

        if not self.plan_service.validate_tier(tier):
            raise ValueError(f"Invalid tier: {tier}")

        # Validate billing cycle. Free and Trial are not billed, so they take none.
        if tier not in NO_PAID_SUBSCRIPTION_TIERS and not billing_cycle:
            raise ValueError("Billing cycle required for paid tiers")
        if tier in NO_PAID_SUBSCRIPTION_TIERS:
            billing_cycle = None

        # Store previous state
        previous_tier = tenant.subscription_tier
        previous_status = tenant.subscription_status

        # Update tenant subscription
        tenant.subscription_tier = tier
        tenant.subscription_status = "active" if tier != "trial" else "trialing"
        tenant.billing_cycle = billing_cycle

        if tier == FREE_TIER:
            # As `move_tenant_to_free` leaves a tenant: the Free status and no end date (a past
            # paid end date would read as lapsed). Not a paid start, so subscription_starts_at
            # and trial_ends_at (history) are left as they are.
            tenant.subscription_status = FREE_TIER_STATUS
            tenant.subscription_ends_at = None
        elif tier != "trial":
            tenant.subscription_starts_at = datetime.now(UTC)
            tenant.trial_ends_at = None
        else:
            # If moving back to trial, set trial end date
            now = datetime.now(UTC)
            trial_ends_at = ensure_utc_aware(tenant.trial_ends_at)
            if not trial_ends_at or trial_ends_at < now:
                tenant.trial_ends_at = datetime.now(UTC) + timedelta(days=14)

        # Update capabilities
        if apply_tier_capabilities:
            self._update_capabilities_with_overrides(tenant_id, tier, respect_overrides=False)
        else:
            self._update_capabilities_with_overrides(tenant_id, tier, respect_overrides=True)

        # Record history
        history = SubscriptionHistory(
            tenant_id=tenant_id,
            action="override",
            previous_tier=previous_tier,
            new_tier=tier,
            previous_status=previous_status,
            new_status=tenant.subscription_status,
            changed_by_type="platform_admin",
            changed_by_id=admin_id,
            changed_by_name=admin_name,
            reason=reason,
            event_metadata={
                "billing_cycle": billing_cycle,
                "capabilities_applied": apply_tier_capabilities,
            },
        )
        self.db.add(history)

        self.db.commit()

        return SubscriptionOverrideResponse(
            success=True,
            message=f"Successfully overridden subscription to {tier}",
            tenant_id=tenant_id,
            previous_tier=previous_tier,
            new_tier=tier,
            capabilities_applied=apply_tier_capabilities,
        )

    def extend_trial(
        self,
        tenant_id: UUID,
        days: int,
        reason: str,
        admin_id: UUID,
        admin_name: str,
    ) -> TrialExtensionResponse:
        """
        Extend trial period for a tenant.

        Args:
            tenant_id: Tenant UUID
            days: Number of days to extend
            reason: Reason for extension (audit trail)
            admin_id: Platform admin ID making the change
            admin_name: Platform admin name

        Returns:
            TrialExtensionResponse

        Raises:
            ValueError: If tenant not found or not on trial tier
        """
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if not tenant:
            raise ValueError("Tenant not found")

        if tenant.subscription_tier != "trial":
            raise ValueError("Can only extend trial tier subscriptions")

        # Calculate new trial end date
        if not tenant.trial_ends_at:
            # If no trial end date, start from now
            previous_end = datetime.now(UTC)
        else:
            previous_end = ensure_utc_aware(tenant.trial_ends_at) or datetime.now(UTC)

        # If trial already expired, extend from now
        if previous_end < datetime.now(UTC):
            new_end = datetime.now(UTC) + timedelta(days=days)
            # Reactivate if expired
            if tenant.subscription_status == "trial_expired":
                tenant.subscription_status = "trialing"
        else:
            # Extend from current end date
            new_end = previous_end + timedelta(days=days)

        tenant.trial_ends_at = new_end

        # Record history
        history = SubscriptionHistory(
            tenant_id=tenant_id,
            action="extend_trial",
            previous_tier="trial",
            new_tier="trial",
            previous_status=tenant.subscription_status,
            new_status="trialing",
            changed_by_type="platform_admin",
            changed_by_id=admin_id,
            changed_by_name=admin_name,
            reason=reason,
            event_metadata={
                "days_extended": days,
                "previous_end": previous_end.isoformat(),
                "new_end": new_end.isoformat(),
            },
        )
        self.db.add(history)

        self.db.commit()

        return TrialExtensionResponse(
            success=True,
            message=f"Trial extended by {days} days",
            tenant_id=tenant_id,
            previous_trial_end=previous_end,
            new_trial_end=new_end,
            days_extended=days,
        )

    def get_subscription_details(
        self,
        tenant_id: UUID,
    ) -> TenantSubscriptionDetailResponse:
        """
        Get complete subscription details for a tenant (platform admin view).

        Args:
            tenant_id: Tenant UUID

        Returns:
            TenantSubscriptionDetailResponse with full details

        Raises:
            ValueError: If tenant not found
        """
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if not tenant:
            raise ValueError("Tenant not found")

        # Get capabilities and override flags
        capabilities = (
            self.db.query(TenantCapabilities)
            .filter(TenantCapabilities.tenant_id == tenant_id)
            .first()
        )

        override_flags = capabilities.override_flags if capabilities else {}
        has_overrides = bool(override_flags)
        override_fields = list(override_flags.keys()) if override_flags else []

        # Get recent history (last 10 changes)
        history = (
            self.db.query(SubscriptionHistory)
            .filter(SubscriptionHistory.tenant_id == tenant_id)
            .order_by(SubscriptionHistory.created_at.desc())
            .limit(10)
            .all()
        )

        history_responses = [SubscriptionHistoryResponse.model_validate(h) for h in history]

        # Payment stats. Money is never summed across currencies: one total per currency.
        currency_key = func.upper(func.trim(PaymentTransaction.currency))
        revenue_rows = (
            self.db.query(
                currency_key,
                func.count(PaymentTransaction.id),
                func.coalesce(func.sum(PaymentTransaction.amount), 0),
            )
            .filter(
                and_(
                    PaymentTransaction.tenant_id == tenant_id,
                    PaymentTransaction.status == "success",
                )
            )
            .group_by(currency_key)
            .all()
        )
        revenue_by_currency = {str(cur): int(total) for cur, _count, total in revenue_rows}
        total_payments = sum(int(count) for _cur, count, _total in revenue_rows)
        total_revenue_naira = revenue_by_currency.get("NGN", 0) / 100

        return TenantSubscriptionDetailResponse(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            subscription_tier=tenant.subscription_tier,
            subscription_status=tenant.subscription_status,
            billing_cycle=tenant.billing_cycle,
            trial_ends_at=tenant.trial_ends_at,
            subscription_starts_at=tenant.subscription_starts_at,
            has_overrides=has_overrides,
            override_fields=override_fields,
            billing_currency=tenant_currency(tenant),
            billing_provider=tenant.billing_provider,
            billing_currency_locked=has_active_paid_subscription(tenant, datetime.now(UTC)),
            recent_changes=history_responses,
            total_payments=total_payments,
            total_revenue_naira=total_revenue_naira,
            revenue_by_currency=revenue_by_currency,
        )

    def get_tenants_by_subscription(
        self,
        subscription_status: str | None = None,
        subscription_tier: str | None = None,
        trial_expiring_days: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Tenant]:
        """
        Filter tenants by subscription criteria.

        Args:
            subscription_status: Filter by status (trial, active, trial_expired, etc.)
            subscription_tier: Filter by tier (trial, lite, professional, enterprise)
            trial_expiring_days: Find trials expiring within N days
            limit: Maximum results
            offset: Pagination offset

        Returns:
            List of tenants matching criteria
        """
        query = self.db.query(Tenant)

        if subscription_status:
            query = query.filter(Tenant.subscription_status == subscription_status)

        if subscription_tier:
            query = query.filter(Tenant.subscription_tier == subscription_tier)

        if trial_expiring_days is not None:
            # Find trials expiring within N days
            now = datetime.now(UTC)
            expiry_threshold = now + timedelta(days=trial_expiring_days)
            query = query.filter(
                and_(
                    Tenant.subscription_tier == "trial",
                    Tenant.trial_ends_at.isnot(None),
                    Tenant.trial_ends_at <= expiry_threshold,
                    Tenant.trial_ends_at > now,  # Not already expired
                )
            )

        query = query.limit(limit).offset(offset)
        return query.all()

    def get_payment_transactions(
        self,
        tenant_id: UUID | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[PaymentTransactionResponse]:
        """
        Get payment transactions with filters (platform admin view).

        Args:
            tenant_id: Filter by tenant
            status: Filter by payment status
            limit: Maximum results
            offset: Pagination offset

        Returns:
            List of payment transactions with tenant names
        """
        query = self.db.query(PaymentTransaction, Tenant.name.label("tenant_name")).join(
            Tenant, PaymentTransaction.tenant_id == Tenant.id
        )

        if tenant_id:
            query = query.filter(PaymentTransaction.tenant_id == tenant_id)

        if status:
            query = query.filter(PaymentTransaction.status == status)

        query = query.order_by(PaymentTransaction.created_at.desc())
        query = query.limit(limit).offset(offset)

        results = query.all()

        return [
            PaymentTransactionResponse(
                id=payment.id,
                tenant_id=payment.tenant_id,
                tenant_name=tenant_name,
                reference=payment.reference,
                amount=payment.amount,
                currency=payment.currency,
                provider=payment.provider,
                status=payment.status,
                tier=payment.tier,
                billing_cycle=payment.billing_cycle,
                customer_email=payment.customer_email,
                paid_at=payment.paid_at,
                created_at=payment.created_at,
            )
            for payment, tenant_name in results
        ]

    def list_billing_flags(self, status: str = "open") -> list[BillingFlagResponse]:
        """Billing review flags, newest first (platform admin view).

        Never selects the payer e-mail: only the payment reference of the flagged charge.

        Args:
            status: "open", "resolved" or "all"
        """
        query = (
            self.db.query(
                BillingReviewFlag,
                Tenant.name.label("tenant_name"),
                PaymentTransaction.reference.label("payment_reference"),
            )
            .join(Tenant, BillingReviewFlag.tenant_id == Tenant.id)
            .outerjoin(PaymentTransaction, BillingReviewFlag.payment_id == PaymentTransaction.id)
        )
        if status != "all":
            query = query.filter(BillingReviewFlag.status == status)
        # Newest = last activity: a resolved flag reopened by a new incident (updated_at moves)
        # must lead, not sit where it was first created.
        rows = query.order_by(
            func.greatest(BillingReviewFlag.created_at, BillingReviewFlag.updated_at).desc(),
            BillingReviewFlag.id,
        ).all()
        return [self._flag_response(flag, name, ref) for flag, name, ref in rows]

    def resolve_billing_flag(
        self, flag_id: UUID, admin_id: UUID, admin_name: str, resolution: str
    ) -> BillingFlagResponse:
        """Close an open billing flag (row-locked, so a double click resolves it once).

        Raises:
            LookupError: unknown flag
            ValueError: the flag is already resolved
        """
        from app.services.enhanced_audit_service import EnhancedAuditService

        flag = self.db.execute(
            select(BillingReviewFlag)
            .where(BillingReviewFlag.id == flag_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if flag is None:
            raise LookupError("Billing flag not found")
        if flag.status != "open":
            self.db.commit()  # nothing written: release the lock
            raise ValueError("already resolved")
        flag.status = "resolved"
        flag.reviewed_by = admin_id
        flag.reviewed_at = datetime.now(UTC)
        flag.resolution = resolution
        # log_action commits: the resolution and its audit row land together.
        EnhancedAuditService(self.db).log_action(
            action_type="billing_flag_resolved",
            performed_by_type="platform_admin",
            performed_by_id=admin_id,
            performed_by_name=admin_name,
            target_type="billing_review_flag",
            target_id=flag.id,
            description="Billing review flag resolved",
            metadata={"reason": flag.reason},
            tenant_id=flag.tenant_id,
        )
        tenant_name = self.db.scalar(select(Tenant.name).where(Tenant.id == flag.tenant_id))
        reference = (
            self.db.scalar(
                select(PaymentTransaction.reference).where(PaymentTransaction.id == flag.payment_id)
            )
            if flag.payment_id
            else None
        )
        return self._flag_response(flag, tenant_name or "", reference)

    @staticmethod
    def _flag_response(
        flag: BillingReviewFlag, tenant_name: str, payment_reference: str | None
    ) -> BillingFlagResponse:
        return BillingFlagResponse(
            id=flag.id,
            tenant_id=flag.tenant_id,
            tenant_name=tenant_name,
            reason=flag.reason,
            card_country=flag.card_country,
            status=flag.status,
            payment_reference=payment_reference,
            created_at=flag.created_at,
            reviewed_by=flag.reviewed_by,
            reviewed_at=flag.reviewed_at,
            resolution=flag.resolution,
        )

    def get_trial_reminder_history(
        self,
        tenant_id: UUID | None = None,
        days_remaining: int | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> TrialReminderHistoryResponse:
        """
        Get paginated trial reminder email history (platform admin view).

        Args:
            tenant_id: Optional tenant filter
            days_remaining: Optional reminder window filter (e.g., 14, 7, 3, 1, 0)
            status: Optional status filter (sent, failed, skipped)
            limit: Page size
            offset: Pagination offset
        """
        query = self.db.query(EmailNotification, Tenant.name.label("tenant_name")).join(
            Tenant, EmailNotification.tenant_id == Tenant.id
        )

        query = query.filter(EmailNotification.notification_type.like("trial_expiring%"))

        if tenant_id:
            query = query.filter(EmailNotification.tenant_id == tenant_id)

        if status:
            query = query.filter(EmailNotification.status == status)

        if days_remaining is not None:
            target_type = (
                "trial_expiring_today"
                if days_remaining == 0
                else f"trial_expiring_{days_remaining}d"
            )
            query = query.filter(EmailNotification.notification_type == target_type)

        total = query.count()

        rows = query.order_by(EmailNotification.created_at.desc()).offset(offset).limit(limit).all()

        items = [
            TrialReminderNotificationResponse(
                id=notification.id,
                tenant_id=notification.tenant_id,
                tenant_name=tenant_name,
                notification_type=notification.notification_type,
                days_remaining=self._extract_days_remaining(notification.notification_type),
                recipient_email=notification.recipient_email,
                status=notification.status,
                subject=notification.subject,
                sent_at=notification.sent_at,
                created_at=notification.created_at,
            )
            for notification, tenant_name in rows
        ]

        return TrialReminderHistoryResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_renewal_reminder_history(
        self,
        tenant_id: UUID | None = None,
        days_remaining: int | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> TrialReminderHistoryResponse:
        """
        Get paginated subscription renewal reminder history (platform admin view).

        Args:
            tenant_id: Optional tenant filter
            days_remaining: Optional reminder window filter (e.g., 7, 3, 1)
            status: Optional status filter (sent, failed, skipped)
            limit: Page size
            offset: Pagination offset
        """
        query = self.db.query(EmailNotification, Tenant.name.label("tenant_name")).join(
            Tenant, EmailNotification.tenant_id == Tenant.id
        )

        query = query.filter(EmailNotification.notification_type.like("subscription_renewal_%"))

        if tenant_id:
            query = query.filter(EmailNotification.tenant_id == tenant_id)

        if status:
            query = query.filter(EmailNotification.status == status)

        if days_remaining is not None:
            target_type = f"subscription_renewal_{days_remaining}d"
            query = query.filter(EmailNotification.notification_type == target_type)

        total = query.count()

        rows = query.order_by(EmailNotification.created_at.desc()).offset(offset).limit(limit).all()

        items = [
            TrialReminderNotificationResponse(
                id=notification.id,
                tenant_id=notification.tenant_id,
                tenant_name=tenant_name,
                notification_type=notification.notification_type,
                days_remaining=self._extract_days_remaining(notification.notification_type),
                recipient_email=notification.recipient_email,
                status=notification.status,
                subject=notification.subject,
                sent_at=notification.sent_at,
                created_at=notification.created_at,
            )
            for notification, tenant_name in rows
        ]

        return TrialReminderHistoryResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_pricing_plans(self, currency: Currency = "NGN") -> list[PricingPlanResponse]:
        """
        Get public pricing information for all tiers.

        The legacy ``*_kobo``/``*_naira`` fields always carry NGN; the new
        ``monthly_price``/``annual_price`` fields are minor units of ``currency``.

        Note: Enterprise tier is excluded from public plans (contact-only).

        Returns:
            List of pricing plans with capabilities and features
        """
        plans = []
        checkout_available = provider_for_currency(currency, self.db) is not None

        # Get all active plans from database
        db_plans = self.plan_service.get_all_plans(active_only=True)

        for plan in db_plans:
            # Exclude enterprise from public pricing (contact-only)
            if plan.tier == "enterprise":
                continue

            monthly_kobo = plan.monthly_price_kobo
            annual_kobo = plan.annual_price_kobo
            monthly_naira = monthly_kobo / 100
            annual_naira = annual_kobo / 100

            # Calculate savings (legacy NGN, naira)
            annual_equivalent = monthly_naira * 12
            annual_savings = annual_equivalent - annual_naira

            # Requested-currency prices, integer minor units
            monthly_minor = plan_price_minor(plan, currency, "monthly")
            annual_minor = plan_price_minor(plan, currency, "annual")
            savings_minor = monthly_minor * 12 - annual_minor
            annual_discount_pct = (
                savings_minor * 100 / (monthly_minor * 12) if monthly_minor > 0 else 0
            )

            pricing_plan = PricingPlanResponse(
                tier=str(plan.tier),
                display_name=str(plan.display_name),
                description=str(plan.description),
                monthly_price_kobo=int(monthly_kobo),
                annual_price_kobo=int(annual_kobo),
                monthly_price_naira=float(monthly_naira),
                annual_price_naira=float(annual_naira),
                annual_savings_naira=float(annual_savings),
                annual_discount_percentage=round(annual_discount_pct, 1),
                currency=currency,
                monthly_price=monthly_minor,
                annual_price=annual_minor,
                monthly_price_display=format_money(monthly_minor, currency),
                annual_price_display=format_money(annual_minor, currency),
                annual_savings=savings_minor,
                checkout_available=checkout_available,
                capabilities=plan.get_capabilities(),
                features=list(plan.features or []),
                is_popular=str(plan.tier) == "professional",  # Mark professional as popular
            )
            plans.append(pricing_plan)

        return plans

    @staticmethod
    def _extract_days_remaining(notification_type: str) -> int | None:
        """Parse day window from notification type."""
        if notification_type == "trial_expiring_today":
            return 0
        suffix = "d"
        if notification_type.endswith(suffix):
            for prefix in ("trial_expiring_", "subscription_renewal_"):
                if notification_type.startswith(prefix):
                    days_part = notification_type[len(prefix) : -len(suffix)]
                    if days_part.isdigit():
                        return int(days_part)
        return None

    def _update_capabilities_with_overrides(
        self,
        tenant_id: UUID,
        tier: str,
        respect_overrides: bool = True,
    ):
        """
        Update tenant capabilities based on tier.

        When respect_overrides is True (the normal tier sync -- upgrade,
        downgrade, webhook-confirmed payment), any field listed in
        override_flags is left untouched: a platform admin's manual
        capability grant survives.

        When respect_overrides is False (a deliberate bypass -- reached via
        override_tenant_subscription(apply_tier_capabilities=True) and both
        PromotionalGrantService call sites, create_grant and
        _revert_tenant_to_snapshot), every field in the tier's plan config
        is reset to the tier default regardless of override_flags. Because
        that reset makes the field no longer "manually overridden," its
        entry (if any) is also removed from override_flags -- otherwise the
        flag would keep exempting that field from every future ordinary
        sync, pinned to whatever value this bypass happened to write, with
        no admin action responsible for the pin. Fields the bypass's plan
        config doesn't mention keep their existing flags untouched.

        Args:
            tenant_id: Tenant UUID
            tier: New tier
            respect_overrides: If True, preserve fields in override_flags;
                if False, reset every config field to the tier default and
                clear its override flag.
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

        self.db.commit()
