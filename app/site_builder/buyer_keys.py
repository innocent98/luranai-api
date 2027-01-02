"""How a buyer's email address is normalised and hashed (`SITE_BUYER_EMAIL_PEPPER`).

* The address kept is the typed one, trimmed, with **only ASCII letters lowered**: full lower-casing
  folds some non-ASCII letters into ASCII ones (the Kelvin sign becomes "k"), which would make a
  look-alike address the same account. Mail goes to exactly the string that is hashed.
  Only what can be mailed is accepted: an ASCII local part (not every mail server takes anything
  else) and a well-formed domain, which may be non-ASCII and is then mailed in its IDNA form.
* `email_hash` includes the site, so accounts of two sites cannot be joined by comparing rows.
* `mailbox_hash` does not, and is used only for the send limits. It is of the mailbox that receives
  the mail: `+tag` dropped, Gmail's dots ignored, `googlemail.com` read as `gmail.com`.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import string
import unicodedata
from typing import Any
from uuid import UUID

import idna  # installed with email-validator

from app.core.config import _UNDEPLOYED_ENVIRONMENTS, settings
from app.site_builder.collections import _EMAIL

MAX_EMAIL = 254
MIN_PEPPER = 32
MAX_LOCAL = 64
# RFC 5321 dot-atom: no leading, trailing or doubled dot
_LOCAL = re.compile(r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_GMAIL = ("gmail.com", "googlemail.com")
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


def _ascii_domain(domain: str) -> str | None:
    """The domain as mail is sent to it, or None when it is not one."""
    if not domain.isascii():
        try:
            domain = idna.encode(domain).decode()
        except idna.IDNAError:
            return None
    labels = domain.split(".")
    if len(domain) > 253 or len(labels) < 2 or labels[-1].isdigit():
        return None
    return domain if all(_LABEL.fullmatch(label) for label in labels) else None


def delivery_address(email: str) -> str:
    """What the mail server is given for a normalised address."""
    local, _, domain = email.rpartition("@")
    return f"{local}@{_ascii_domain(domain) or domain}"


def normalise_email(value: Any) -> str | None:
    """The address to store, hash and send to, or None when `value` is not one. Anything holding a
    control, invisible or unassigned character (Unicode category C) is refused."""
    if not isinstance(value, str):
        return None
    email = value.strip().translate(_ASCII_LOWER)
    if len(email) > MAX_EMAIL or any(unicodedata.category(c)[0] == "C" for c in email):
        return None
    if not _EMAIL.match(email):
        return None
    local, _, domain = email.partition("@")
    if len(local) > MAX_LOCAL or not _LOCAL.fullmatch(local) or _ascii_domain(domain) is None:
        return None
    return email


def _digest(*parts: str) -> str:
    key = pepper()
    if key is None:
        raise RuntimeError("SITE_BUYER_EMAIL_PEPPER is not set")
    return hmac.new(key, "\x00".join(parts).encode(), hashlib.sha256).hexdigest()


def email_hash(site_id: UUID, email: str) -> str:
    return _digest("site", str(site_id), email)


def mailbox_hash(email: str) -> str:
    local, _, domain = delivery_address(email).rpartition("@")
    local = local.split("+", 1)[0] or local
    if domain in _GMAIL:
        local, domain = local.replace(".", ""), "gmail.com"
    return _digest("mailbox", f"{local}@{domain}")


def order_hash(site_id: UUID, raw_email: Any) -> str | None:
    """`site_orders.buyer_email_hash`: None without a pepper, "" for an order with no usable address."""
    if pepper() is None:
        return None
    email = normalise_email(raw_email)
    return email_hash(site_id, email) if email else ""
