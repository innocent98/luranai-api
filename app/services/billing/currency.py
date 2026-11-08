"""Currency-lock helpers for dual-currency billing (spec §16 soft lock)."""

from datetime import datetime
from typing import TYPE_CHECKING

from app.utils.datetime import ensure_utc_aware

if TYPE_CHECKING:
    from app.db.models.tenant import Tenant

_NO_PAID_TIERS = {"trial", "enterprise"}
_NO_PAID_STATUSES = {"trialing", "trial_expired"}
_OPEN_ENDED_STATUSES = {"active", "past_due", "expiring"}


def has_active_paid_subscription(tenant: "Tenant", now: datetime) -> bool:
    """True while the tenant holds a paid (non-trial, non-enterprise) subscription period."""
    if tenant.subscription_tier in _NO_PAID_TIERS:
        return False
    if tenant.subscription_status in _NO_PAID_STATUSES:
        return False
    ends_at = ensure_utc_aware(tenant.subscription_ends_at)
    if ends_at is not None:
        return ends_at > (ensure_utc_aware(now) or now)
    return tenant.subscription_status in _OPEN_ENDED_STATUSES
