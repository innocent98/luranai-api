"""Currency -> billing provider registry."""

from loguru import logger
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.billing.money import Currency
from app.services.billing.providers.base import BillingProvider
from app.services.billing.providers.flutterwave import FlutterwaveProvider
from app.services.billing.providers.paystack import PaystackProvider

_warned_missing_flutterwave_key = False


def get_provider(name: str, db: Session) -> BillingProvider:
    if name == "paystack":
        return PaystackProvider(db)
    if name == "flutterwave":
        return FlutterwaveProvider(db)
    raise ValueError(f"Unknown billing provider: {name!r}")


def provider_for_currency(currency: Currency, db: Session) -> BillingProvider | None:
    """Provider configured for a currency, or None when checkout is unavailable."""
    global _warned_missing_flutterwave_key
    name = settings.BILLING_PROVIDER_NGN if currency == "NGN" else settings.BILLING_PROVIDER_USD
    if not name:
        return None
    if name == "flutterwave" and not settings.FLUTTERWAVE_SECRET_KEY:
        if not _warned_missing_flutterwave_key:
            logger.warning(
                "Billing provider 'flutterwave' selected for {} but FLUTTERWAVE_SECRET_KEY "
                "is empty; checkout disabled",
                currency,
            )
            _warned_missing_flutterwave_key = True
        return None
    return get_provider(name, db)
