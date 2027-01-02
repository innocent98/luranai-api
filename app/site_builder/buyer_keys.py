"""How a buyer's email address is normalised and hashed (`SITE_BUYER_EMAIL_PEPPER`).

* The address kept is the typed one, trimmed, with **only ASCII letters lowered**: full lower-casing
  folds some non-ASCII letters into ASCII ones (the Kelvin sign becomes "k"), which would make a
  look-alike address the same account. Mail goes to exactly the string that is hashed.
* `email_hash` includes the site, so accounts of two sites cannot be joined by comparing rows.
* `mailbox_hash` does not, and is used only for the send limits.
"""

from __future__ import annotations

import hashlib
import hmac
import string
import unicodedata
from typing import Any
from uuid import UUID

from app.core.config import _UNDEPLOYED_ENVIRONMENTS, settings
from app.site_builder.collections import _EMAIL

MAX_EMAIL = 254
MIN_PEPPER = 32
_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def pepper() -> bytes | None:
    """The key, or None when there is none to use. A short one is not used on a deployed server:
    hashes made with it would be lost when it is replaced."""
    value = settings.SITE_BUYER_EMAIL_PEPPER
    if not value:
        return None
    deployed = settings.ENVIRONMENT.strip().lower() not in _UNDEPLOYED_ENVIRONMENTS
    if deployed and len(value) < MIN_PEPPER:
        return None
    return value.encode()


def normalise_email(value: Any) -> str | None:
    """The address to store, hash and send to, or None when `value` is not one. Anything holding a
    control, invisible or unassigned character (Unicode category C) is refused."""
    if not isinstance(value, str):
        return None
    email = value.strip().translate(_ASCII_LOWER)
    if len(email) > MAX_EMAIL or any(unicodedata.category(c)[0] == "C" for c in email):
        return None
    return email if _EMAIL.match(email) else None


def _digest(*parts: str) -> str:
    key = pepper()
    if key is None:
        raise RuntimeError("SITE_BUYER_EMAIL_PEPPER is not set")
    return hmac.new(key, "\x00".join(parts).encode(), hashlib.sha256).hexdigest()


def email_hash(site_id: UUID, email: str) -> str:
    return _digest("site", str(site_id), email)


def mailbox_hash(email: str) -> str:
    return _digest("mailbox", email)


def order_hash(site_id: UUID, raw_email: Any) -> str | None:
    """`site_orders.buyer_email_hash`: None without a pepper, "" for an order with no usable address."""
    if pepper() is None:
        return None
    email = normalise_email(raw_email)
    return email_hash(site_id, email) if email else ""
