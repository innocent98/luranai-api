"""How a payment row stores provider data and billing bookkeeping.

Three separate homes, none of them plaintext provider JSON:

* ``billing_meta``: internal bookkeeping keys only (``BILLING_META_KEYS``), never provider data.
* ``paystack_data_encrypted``: the provider payload cut down to ``PAYSTACK_DATA_ALLOWED_KEYS``
  and encrypted at rest. Nothing reads it for logic; it is a record for reconciliation.
* ``card_fingerprint_hash``: a keyed HMAC of the card signature, so the same-card fraud check
  can compare cards without the signature (or the rest of the payload) being stored.

The legacy column ``paystack_data`` never receives provider JSON any more. The only thing written
there is a mirror of the whitelisted ``billing_meta`` flags (the model's ``billing_meta`` validator
does it), so a container still running the previous release keeps working during a deploy or a
rollback. Reads prefer ``billing_meta`` and fall back to the legacy column only for rows
``scripts/migrate_paystack_data.py`` has not reached yet. The mirror goes away with the column drop.
"""

import hashlib
import hmac
import json
from typing import Any

from app.core.config import settings
from app.db.models.payment import (
    BILLING_META_KEYS,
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


def legacy_billing_meta(paystack_data: object) -> dict:
    """The bookkeeping keys found in an old plaintext ``paystack_data`` (nothing else)."""
    if not isinstance(paystack_data, dict):
        return {}
    return {k: v for k, v in paystack_data.items() if k in BILLING_META_KEYS}


def get_billing_meta(transaction: PaymentTransaction) -> dict:
    """The row's bookkeeping: ``billing_meta``, else the legacy plaintext keys. Never None."""
    meta = transaction.billing_meta
    if isinstance(meta, dict):
        return meta
    return legacy_billing_meta(transaction.paystack_data)


def set_billing_meta(transaction: PaymentTransaction, meta: dict[str, Any] | None) -> None:
    """Replace the row's bookkeeping (whitelisted keys only, else ``ValueError``)."""
    transaction.billing_meta = validate_billing_meta(meta) or None


def record_provider_payload(transaction: PaymentTransaction, payload: object) -> None:
    """Store a provider payload the safe way and stop keeping it readable.

    Carries any legacy bookkeeping over to ``billing_meta`` first, then writes the stripped
    encrypted copy and the card fingerprint, and clears the plaintext column.
    """
    if transaction.billing_meta is None:
        carried = legacy_billing_meta(transaction.paystack_data)
        if carried:
            set_billing_meta(transaction, carried)
    transaction.paystack_data_encrypted = stripped_payload_json(payload)
    fingerprint = payload_fingerprint(payload)
    if fingerprint is not None:
        transaction.card_fingerprint_hash = fingerprint
    transaction.paystack_data = None
