"""One rule for "this provider subscription is STOPPED" (renewals will not be charged).

Used after a failed cancel call (the cancel may have gone through on an earlier attempt) and
before a cancel call (nothing left to cancel). Any doubt answers False: an unknown, missing or
unreadable status is never treated as stopped.
"""

from typing import Any

_STOPPED_STATUSES: dict[str, frozenset[str]] = {
    # Flutterwave: only an explicit cancellation. "inactive"/"expired"/"paused" prove nothing.
    "flutterwave": frozenset({"cancelled", "canceled"}),
    # Paystack: "non-renewing" is what a disable leaves behind; the others are terminal.
    "paystack": frozenset({"non-renewing", "cancelled", "canceled", "complete", "completed"}),
}


def subscription_status_text(subscription: Any) -> str:
    """The subscription's status, trimmed and lower-cased; "" when absent or unreadable."""
    raw = subscription.get("status") if isinstance(subscription, dict) else None
    return str(raw).strip().lower() if raw is not None else ""


def is_subscription_stopped(provider: str, subscription: Any) -> bool:
    """True only when ``provider`` positively reports ``subscription`` as stopped."""
    return subscription_status_text(subscription) in _STOPPED_STATUSES.get(provider, frozenset())
