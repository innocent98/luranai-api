"""Site payments: the tenant's own Paystack keys, and the three calls made with them.

Money rules (the Opus review starts here):

* The tenant's keys are THEIRS: money goes to their Paystack account, disputes are theirs, Luran never
  holds funds. The platform's own Paystack key (billing) is never used for a site checkout.
* The secret key is decrypted only inside this module, for exactly three things: a read-only
  `GET /balance` when the keys are saved, `POST /transaction/initialize` and
  `GET /transaction/verify/:reference`, plus the webhook signature check. It is never returned by an
  API, never logged, never put in an exception message, never sent to the renderer or a model.
* Errors raised here carry a kind and an HTTP status only: never the request, the Authorization header
  or Paystack's response body.
* Amounts are integers in the currency's minor unit (kobo for NGN). There is no float on this path;
  a verify answer whose amount is not an int is treated as unusable.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from loguru import logger
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site_commerce import PaymentMode, SitePaymentSettings
from app.site_builder.errors import SiteError

# httpx logs every request line at INFO; the URL carries the order reference. Keep it quiet.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

# Tests install an `httpx.MockTransport` here; production leaves it None (the real network).
TRANSPORT: httpx.BaseTransport | None = None

_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)
_SECRET = re.compile(r"^sk_(test|live)_[A-Za-z0-9_]{10,120}$")
_PUBLIC = re.compile(r"^pk_(test|live)_[A-Za-z0-9_]{10,120}$")
# What Paystack accepts in a reference: letters, digits, "-", "." and "="; ours are `lo-` + 32 hex.
REFERENCE = re.compile(r"^[A-Za-z0-9.=-]{8,64}$")
# Currencies a Paystack merchant can take that all have a 100-unit minor unit (kobo, pesewa, cent).
SUPPORTED_CURRENCIES = frozenset({"NGN", "GHS", "ZAR", "KES", "USD"})
MINOR_PER_MAJOR = 100
# A sanity ceiling on one order, and so on any amount an owner types in (minor units): 100,000,000
# naira. Paystack has its own per-merchant limits; this only stops an absurd cart from being sent.
MAX_ORDER_MINOR = 10_000_000_000


class PaystackError(Exception):
    """A Paystack call did not give a usable answer. Carries no request or response content.

    kinds: `rejected` (401/403: the key is wrong or revoked), `not_found` (404), `refused` (another
    4xx: Paystack understood and said no), `unavailable` (timeout, connection error, 5xx, a body we
    cannot read).
    """

    def __init__(self, kind: str, status_code: int | None = None) -> None:
        super().__init__(f"paystack {kind}" + (f" ({status_code})" if status_code else ""))
        self.kind = kind
        self.status_code = status_code


def _request(secret: str, method: str, path: str, *, json: dict | None = None) -> dict[str, Any]:
    """One Paystack call with `secret`. Returns Paystack's JSON object or raises PaystackError."""
    headers = {"Authorization": f"Bearer {secret}", "Content-Type": "application/json"}
    try:
        with httpx.Client(
            base_url=settings.PAYSTACK_BASE_URL.rstrip("/"),
            headers=headers,
            timeout=_TIMEOUT,
            transport=TRANSPORT,
        ) as client:
            response = client.request(method, path, json=json)
    except (
        httpx.HTTPError
    ):  # timeouts, connection errors: never log the exception (it can echo URLs)
        raise PaystackError("unavailable") from None
    code = response.status_code
    if code in (401, 403):
        raise PaystackError("rejected", code)
    if code == 404:
        raise PaystackError("not_found", code)
    if 400 <= code < 500:
        raise PaystackError("refused", code)
    if code >= 500:
        raise PaystackError("unavailable", code)
    try:
        body = response.json()
    except ValueError:
        raise PaystackError("unavailable", code) from None
    if not isinstance(body, dict) or body.get("status") is not True:
        raise PaystackError("refused", code)
    return body


def check_keys(secret: str) -> None:
    """A read-only call (`GET /balance`) that only succeeds with a working secret key."""
    _request(secret, "GET", "/balance")


def initialize_transaction(
    secret: str,
    *,
    reference: str,
    amount_minor: int,
    currency: str,
    email: str,
    callback_url: str,
    metadata: dict[str, str],
) -> str:
    """Start a payment. Returns the Paystack-hosted `authorization_url` the buyer is sent to."""
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or amount_minor <= 0:
        raise ValueError("amount_minor must be a positive integer")
    body = _request(
        secret,
        "POST",
        "/transaction/initialize",
        json={
            "reference": reference,
            "amount": amount_minor,
            "currency": currency,
            "email": email,
            "callback_url": callback_url,
            "metadata": metadata,
        },
    )
    data = body.get("data")
    url = data.get("authorization_url") if isinstance(data, dict) else None
    if not isinstance(url, str) or not url.startswith("https://"):
        raise PaystackError("unavailable", 200)
    return url


def verify_transaction(secret: str, reference: str) -> dict[str, Any]:
    """Paystack's own record of a transaction: `{status, amount, currency, reference}`.

    `amount` is an int in minor units or the call fails as unusable; `status` is Paystack's word
    (`success`, `failed`, `abandoned`, `reversed`, ...). Raises PaystackError.
    """
    if not REFERENCE.match(reference):
        raise PaystackError("not_found")
    body = _request(secret, "GET", f"/transaction/verify/{reference}")
    data = body.get("data")
    if not isinstance(data, dict):
        raise PaystackError("unavailable", 200)
    amount = data.get("amount")
    status = data.get("status")
    currency = data.get("currency")
    if (
        isinstance(amount, bool)
        or not isinstance(amount, int)
        or not isinstance(status, str)
        or not isinstance(currency, str)
        or data.get("reference") != reference
    ):
        raise PaystackError("unavailable", 200)
    requested = data.get("requested_amount")
    if requested is not None and (isinstance(requested, bool) or not isinstance(requested, int)):
        raise PaystackError("unavailable", 200)
    return {
        "status": status,
        "amount": amount,
        # What the merchant asked to be paid, present when Paystack reports it. When the merchant passes
        # fees on to the customer, `amount` (what was charged) includes the fee and this is the price.
        "requested_amount": requested,
        "currency": currency.upper(),
        "reference": reference,
    }


def signature_valid(secret: str, raw_body: bytes, header: str | None) -> bool:
    """`x-paystack-signature` is HMAC-SHA512 of the raw request body, keyed with the secret key."""
    if not header:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, header.strip().lower())


# --- the tenant's settings ----------------------------------------------------------------------------


def last4(value: str) -> str:
    return value[-4:]


def key_fingerprint(secret: str) -> str:
    """A short, one-way tag of a secret key (a hash of its last four characters and its length, never
    the key): enough to notice that the tenant swapped keys since an order was started."""
    return hashlib.sha256(f"{secret[-4:]}:{len(secret)}".encode()).hexdigest()[:16]


def parse_keys(public_key: str, secret_key: str) -> tuple[str, str, PaymentMode]:
    """Trim, check shape and require the pair to be the same mode. Never echoes a key in an error."""
    public, secret = (public_key or "").strip(), (secret_key or "").strip()
    pm, sm = _PUBLIC.match(public), _SECRET.match(secret)
    if not pm or not sm:
        raise SiteError(
            422,
            "invalid_key_format",
            "Enter your Paystack public key (pk_test_ or pk_live_) and secret key "
            "(sk_test_ or sk_live_) exactly as the Paystack dashboard shows them.",
        )
    if pm.group(1) != sm.group(1):
        raise SiteError(
            422,
            "key_mode_mismatch",
            "One key is a test key and the other is a live key. Use two test keys or two live keys.",
        )
    return public, secret, PaymentMode(sm.group(1))


def settings_dict(row: SitePaymentSettings | None) -> dict[str, Any]:
    """What the API may say about the keys: the mode and the last four characters, nothing else."""
    base = settings.SERVER_HOST.rstrip("/")
    webhook = f"{base}/api/v1/public/site-checkout/webhook"
    if row is None:
        return {
            "configured": False,
            "provider": "paystack",
            "mode": None,
            "public_key_last4": None,
            "secret_key_last4": None,
            "verified_at": None,
            "webhook_url": webhook,
        }
    return {
        "configured": True,
        "provider": row.provider,
        "mode": row.mode.value,
        "public_key_last4": last4(row.public_key),
        "secret_key_last4": last4(row.secret_key),
        "verified_at": row.verified_at.isoformat() if row.verified_at else None,
        "webhook_url": webhook,
    }


def get_settings(db: Session, tenant_id: UUID) -> SitePaymentSettings | None:
    return db.get(SitePaymentSettings, tenant_id)


def save_keys(
    db: Session, tenant_id: UUID, public_key: str, secret_key: str
) -> SitePaymentSettings:
    """Validate the pair (shape, same mode, a read-only Paystack call) and store it, replacing any
    earlier pair. Nothing is stored unless Paystack accepted the secret key."""
    public, secret, mode = parse_keys(public_key, secret_key)
    try:
        check_keys(secret)
    except PaystackError as exc:
        if exc.kind in ("rejected", "refused"):
            raise SiteError(
                422,
                "paystack_rejected_key",
                "Paystack did not accept that secret key. Check it in your Paystack dashboard "
                "(Settings, API Keys & Webhooks) and try again.",
            ) from None
        logger.warning("paystack key check unavailable for tenant {}: {}", tenant_id, exc.kind)
        raise SiteError(
            502,
            "paystack_unavailable",
            "We could not reach Paystack to check your keys. Try again in a minute.",
        ) from None
    row = db.get(SitePaymentSettings, tenant_id)
    if row is None:
        row = SitePaymentSettings(tenant_id=tenant_id, provider="paystack")
        db.add(row)
    row.public_key = public
    row.secret_key = secret
    row.mode = mode
    row.verified_at = datetime.now(UTC)
    db.flush()
    return row


def delete_keys(db: Session, tenant_id: UUID) -> bool:
    row = db.get(SitePaymentSettings, tenant_id)
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True
