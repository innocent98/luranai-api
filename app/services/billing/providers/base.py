"""Provider-neutral billing interface. Money is integer minor units (kobo/cents)."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from app.services.billing.money import Currency


@dataclass(frozen=True)
class CheckoutSession:
    provider: str  # "paystack" | "flutterwave"
    authorization_url: str
    reference: str  # our reference (Paystack reference / Flutterwave tx_ref)
    amount: int  # minor units actually charged first
    currency: str
    access_code: str | None = None


@dataclass(frozen=True)
class VerifiedCharge:
    provider: str
    transaction_id: str  # provider's id as string (Paystack: reference)
    reference: str  # our reference / tx_ref
    status: str  # "success" | "failed" | "pending"
    amount: int  # minor units
    currency: str
    customer_email: str | None
    card_country: str | None  # ISO-2 upper, or None
    paid_at: datetime | None
    raw: dict  # never logged


class ProviderError(Exception):
    """Provider failure. The message is safe to show and never contains secrets."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class InvalidReferenceError(ProviderError):
    """The provider-side transaction id / reference is malformed (a client error, not an outage)."""


class BillingProvider(ABC):
    name: str

    @abstractmethod
    async def initialize_subscription(
        self,
        *,
        tenant_id: str,
        email: str,
        tier: str,
        billing_cycle: str,
        currency: str,
        amount_minor: int | None,
        reference: str,
        callback_url: str,
        plan_id: str | None = None,
    ) -> CheckoutSession:
        """Start checkout. amount_minor=None means the plan's standard price.

        ``plan_id`` (an Enterprise offer's custom provider plan) charges that plan instead of the
        tier's configured one; it needs an explicit ``amount_minor``.
        """

    @abstractmethod
    async def create_plan(
        self, name: str, amount_minor: int, interval: str, currency: Currency
    ) -> str:
        """Create a recurring provider plan and return its id. ``interval``: monthly | annual."""

    @abstractmethod
    async def verify(self, transaction_ref: str) -> VerifiedCharge: ...

    @abstractmethod
    async def cancel(self, subscription_id: str, *, email_token: str | None = None) -> None: ...

    @abstractmethod
    async def get_subscription(self, subscription_id: str) -> dict: ...

    @abstractmethod
    def verify_webhook(self, body: bytes, headers: Mapping[str, str]) -> bool: ...
