"""How a payment row stores provider data and billing bookkeeping.

Three separate homes, none of them plaintext provider JSON:

* ``billing_meta``: internal bookkeeping keys only (``BILLING_META_KEYS``), never provider data.
* ``paystack_data_encrypted``: the provider payload cut down to ``PAYSTACK_DATA_ALLOWED_KEYS``
  and encrypted at rest. Nothing reads it for logic; it is a record for reconciliation.
* ``card_fingerprint_hash``: a keyed HMAC of the card signature, so the same-card fraud check
  can compare cards without the signature (or the rest of the payload) being stored.

The plaintext column ``paystack_data`` no longer exists (dropped by ``pay02_drop_paystack_data``).
"""

import hashlib
import hmac
import json
from typing import Any

from app.core.config import settings
from app.db.models.payment import (
    PaymentTransaction,
    strip_paystack_data,
    validate_billing_meta,
)

_FINGERPRINT_DOMAIN = "luran:card-fingerprint:v1"


def _fingerprint_key() -> bytes:
    pepper = settings.CARD_FINGERPRINT_KEY
    if pepper:
        return pepper.encode()
    # Derived, domain-separated: the JWT secret itself is never used as the HMAC key.
    return hmac.new(
        settings.SECRET_KEY.encode(), _FINGERPRINT_DOMAIN.encode(), hashlib.sha256
    ).digest()


def card_fingerprint(signature: object) -> str | None:
    """Keyed HMAC-SHA256 (hex) of a card signature; None when it is not a usable string."""
    if not isinstance(signature, str) or not signature.strip():
        return None
    return hmac.new(_fingerprint_key(), signature.strip().encode(), hashlib.sha256).hexdigest()


def payload_signature(payload: object) -> str | None:
    """``authorization.signature`` of a provider payload (null/absent for non-card channels)."""
    if not isinstance(payload, dict):
        return None
    authorization = payload.get("authorization")
    if not isinstance(authorization, dict):
        return None
    signature = authorization.get("signature")
    return signature.strip() if isinstance(signature, str) and signature.strip() else None


def payload_fingerprint(payload: object) -> str | None:
    return card_fingerprint(payload_signature(payload))


def stripped_payload_json(payload: object) -> str | None:
    """The JSON text stored in ``paystack_data_encrypted``; None when nothing is allowed to stay."""
    if not isinstance(payload, dict):
        return None
    stripped = strip_paystack_data(payload)
    return json.dumps(stripped, sort_keys=True) if stripped else None


def get_billing_meta(transaction: PaymentTransaction) -> dict:
    """The row's bookkeeping (``billing_meta``). Never None."""
    meta = transaction.billing_meta
    return meta if isinstance(meta, dict) else {}


def set_billing_meta(transaction: PaymentTransaction, meta: dict[str, Any] | None) -> None:
    """Replace the row's bookkeeping (whitelisted keys only, else ``ValueError``)."""
    transaction.billing_meta = validate_billing_meta(meta) or None


def record_provider_payload(transaction: PaymentTransaction, payload: object) -> None:
    """Store a provider payload the safe way and stop keeping it readable.

    Writes the stripped encrypted copy and the card fingerprint; the rest of the payload is
    dropped.
    """
    transaction.paystack_data_encrypted = stripped_payload_json(payload)
    fingerprint = payload_fingerprint(payload)
    if fingerprint is not None:
        transaction.card_fingerprint_hash = fingerprint
