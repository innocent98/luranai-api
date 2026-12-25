"""Collections: form definitions, submission validation, the inbox, retention and export.

Rules that matter (the Opus review should start here):

* A visitor's entry is customer PII. It is stored only as `site_entries.payload` (`EncryptedJSON`)
  and never written to a log line, an exception message or a metric label. The visitor's address is
  kept only as a keyed hash (`ip_hash`).
* Everything is scoped by tenant AND site: every query here filters both, so an id from another
  tenant answers 404 like a missing one.
* A public submit never reveals more than the contract allows: honeypot and too-fast submissions look
  exactly like accepted ones.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import ipaddress
import json
import math
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import and_, delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import Site
from app.db.models.site_collection import (
    CollectionKind,
    CollectionStatus,
    EntrySource,
    EntryStatus,
    SiteCollection,
    SiteEntry,
)
from app.site_builder.errors import SiteError

MAX_COLLECTIONS_PER_SITE = 10
MAX_FIELDS = 20
MAX_STORED_ENTRIES = 20_000  # per collection: past this the form stops accepting (owner must clear)
MIN_FILL_SECONDS = 2  # a form submitted faster than this was not filled by a person
DEFAULT_RETENTION_DAYS = 365
DEFAULT_PAGE = 25
MAX_PAGE = 100
MAX_EXPORT_ROWS = 10_000
SPAM_RETENTION_DAYS = 30  # filed-as-spam entries are kept this long, whatever the form's retention
DEDUPE_WINDOW_SECONDS = 300  # a retry inside this window of the same form view is one entry
SPAM_LINKS = 3  # this many links in the text of one entry file it under spam

_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_KEY = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
_EMAIL = re.compile(r"^[^\s@<>()\[\]\\,;:\"]+@[^\s@<>()\[\]\\,;:\"]+\.[^\s@<>()\[\]\\,;:\"]{2,}$")
_TIME = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")  # 24-hour HH:MM, what an <input type=time> sends
_PHONE_CHARS = re.compile(r"^[+0-9 ()\-.]+$")
_URL = re.compile(r"(?:https?://|www\.)", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_DEFAULT_MAX = {"text": 200, "textarea": 2000, "email": 254, "phone": 30}
_HARD_MAX = {"text": 1000, "textarea": 5000, "email": 254, "phone": 30}

TEMPLATES: dict[str, dict[str, Any]] = {
    "enquiry": {
        "key": "enquiry",
        "kind": "form",
        "title": "Send an enquiry",
        "submit_label": "Send",
        "success_message": "Thanks, we will reply soon.",
        "fields": [
            {
                "name": "name",
                "type": "text",
                "label": "Your name",
                "required": True,
                "maxLength": 80,
            },
            {"name": "email", "type": "email", "label": "Email", "required": False},
            {"name": "phone", "type": "phone", "label": "Phone or WhatsApp", "required": False},
            {"name": "message", "type": "textarea", "label": "Your message", "required": True},
        ],
    },
    "quote_request": {
        "key": "quote",
        "kind": "form",
        "title": "Request a quote",
        "submit_label": "Request a quote",
        "success_message": "Thanks, we will send you a quote soon.",
        "fields": [
            {
                "name": "name",
                "type": "text",
                "label": "Your name",
                "required": True,
                "maxLength": 80,
            },
            {"name": "phone", "type": "phone", "label": "Phone or WhatsApp", "required": True},
            {"name": "email", "type": "email", "label": "Email", "required": False},
            {"name": "details", "type": "textarea", "label": "What do you need?", "required": True},
            {"name": "needed_by", "type": "date", "label": "Needed by", "required": False},
        ],
    },
    "booking_request": {
        "key": "booking",
        "kind": "form",
        "title": "Request a booking",
        "submit_label": "Request a booking",
        "success_message": "Thanks, we will confirm your booking soon.",
        "fields": [
            {
                "name": "name",
                "type": "text",
                "label": "Your name",
                "required": True,
                "maxLength": 80,
            },
            {"name": "phone", "type": "phone", "label": "Phone or WhatsApp", "required": True},
            {"name": "date", "type": "date", "label": "Preferred date", "required": True},
            {"name": "guests", "type": "number", "label": "Number of people", "required": False},
            {
                "name": "notes",
                "type": "textarea",
                "label": "Anything we should know?",
                "required": False,
            },
        ],
    },
    "order": {
        "key": "order",
        "kind": "order",
        "title": "Place an order",
        "submit_label": "Place order",
        "success_message": "Thanks, we got your order and will confirm it on WhatsApp.",
        "fields": [
            {
                "name": "name",
                "type": "text",
                "label": "Your name",
                "required": True,
                "maxLength": 80,
            },
            {"name": "phone", "type": "phone", "label": "WhatsApp number", "required": True},
            {
                "name": "items",
                "type": "textarea",
                "label": "What would you like?",
                "required": True,
            },
            {
                "name": "address",
                "type": "text",
                "label": "Delivery address",
                "required": False,
                "maxLength": 300,
            },
        ],
    },
}


def _bad(field: str, why: str) -> SiteError:
    return SiteError(422, "validation_failed", f"{field}: {why}", field=field)


def collection_not_found() -> SiteError:
    return SiteError(404, "collection_not_found", "Collection not found")


def entry_not_found() -> SiteError:
    return SiteError(404, "entry_not_found", "Entry not found")


# --- definitions ---------------------------------------------------------------------------------------


def normalise_fields(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The stored shape of a form's fields, or a 422 naming the first problem. Output keys are the
    contract's (`maxLength`, `choices`), and absent options are omitted."""
    if not raw:
        raise _bad("fields", "a form needs at least one field")
    if len(raw) > MAX_FIELDS:
        raise _bad("fields", f"at most {MAX_FIELDS} fields")
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in raw:
        name = str(item.get("name", ""))
        ftype = item.get("type")
        if not _NAME.match(name):
            raise _bad(
                "fields", f"'{name}' is not a valid field name (lowercase letters, digits, _)"
            )
        if name in seen:
            raise _bad("fields", f"duplicate field '{name}'")
        seen.add(name)
        field: dict[str, Any] = {
            "name": name,
            "type": ftype,
            "label": str(item["label"]).strip(),
            "required": bool(item.get("required", False)),
        }
        if not field["label"]:
            raise _bad("fields", f"'{name}' needs a label")
        max_length = item.get("maxLength")
        if ftype in _HARD_MAX:
            if max_length is not None and max_length > _HARD_MAX[ftype]:
                raise _bad("fields", f"'{name}': maxLength is at most {_HARD_MAX[ftype]}")
            field["maxLength"] = int(max_length or _DEFAULT_MAX[ftype])
        elif max_length is not None:
            raise _bad("fields", f"'{name}': maxLength only applies to text-like fields")
        choices = item.get("choices")
        if ftype == "select":
            clean = [str(c).strip() for c in (choices or [])]
            if not 1 <= len(clean) <= 20 or any(not c or len(c) > 80 for c in clean):
                raise _bad(
                    "fields", f"'{name}': a select needs 1 to 20 choices of up to 80 characters"
                )
            if len(set(clean)) != len(clean):
                raise _bad("fields", f"'{name}': choices must be different")
            field["choices"] = clean
        elif choices:
            raise _bad("fields", f"'{name}': choices only apply to a select")
        out.append(field)
    return out


def valid_key(key: str) -> str:
    if not _KEY.match(key or ""):
        raise _bad("key", "use lowercase letters, digits and hyphens, starting with a letter")
    return key


def public_definition(collection: SiteCollection) -> dict[str, Any]:
    """The form definition as the renderer's `bound.collections[]` carries it."""
    return {
        "key": collection.key,
        "title": collection.title,
        "submitLabel": collection.submit_label,
        "successMessage": collection.success_message,
        "fields": collection.fields,
    }


def bound_collections(db: Session, site_id: UUID) -> list[dict[str, Any]]:
    rows = db.execute(
        select(SiteCollection)
        .where(SiteCollection.site_id == site_id, SiteCollection.status == CollectionStatus.ACTIVE)
        .order_by(SiteCollection.created_at, SiteCollection.id)
        .limit(20)
    ).scalars()
    return [public_definition(c) for c in rows]


# --- submission validation -----------------------------------------------------------------------------


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return _CONTROL.sub("", value).strip()


def validate_submission(
    fields_def: list[dict[str, Any]], submitted: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """(clean payload, {field: code}). Codes are the contract's: required, too_long, too_short,
    invalid_email, invalid_phone, invalid_choice, invalid_number, invalid_date, invalid_time,
    unknown_field."""
    errors: dict[str, str] = {}
    known = {f["name"] for f in fields_def}
    for name in submitted:
        if name not in known:
            errors[str(name)[:40]] = "unknown_field"
    clean: dict[str, Any] = {}
    for field in fields_def:
        name, ftype = field["name"], field["type"]
        value = submitted.get(name)
        empty = value is None or (isinstance(value, str) and not value.strip())
        if ftype == "checkbox":
            if value is not None and not isinstance(value, bool):
                errors[name] = "invalid_choice"
            elif field["required"] and value is not True:
                errors[name] = "required"
            else:
                clean[name] = bool(value)
            continue
        if empty:
            if field["required"]:
                errors[name] = "required"
            continue
        if ftype in ("text", "textarea", "email", "phone", "select", "date", "time"):
            text = _clean_text(value)
            if text is None:
                errors[name] = "invalid_choice" if ftype == "select" else "required"
                continue
            if len(text) > field.get("maxLength", 5000):
                errors[name] = "too_long"
            elif ftype == "email" and not _EMAIL.match(text):
                errors[name] = "invalid_email"
            elif ftype == "phone" and not (
                _PHONE_CHARS.match(text) and 7 <= sum(c.isdigit() for c in text) <= 15
            ):
                errors[name] = "invalid_phone"
            elif ftype == "select" and text not in field["choices"]:
                errors[name] = "invalid_choice"
            elif ftype == "time":
                if _TIME.match(text):
                    clean[name] = text
                else:
                    errors[name] = "invalid_time"
            elif ftype == "date":
                try:
                    date.fromisoformat(text)
                except ValueError:
                    errors[name] = "invalid_date"
                else:
                    clean[name] = text
            else:
                clean[name] = text
        elif ftype == "number":
            if isinstance(value, bool) or not isinstance(value, int | float | str):
                errors[name] = "invalid_number"
                continue
            try:
                number = float(value)
            except ValueError:
                errors[name] = "invalid_number"
                continue
            if not math.isfinite(number) or abs(number) > 1e12:
                errors[name] = "invalid_number"
            else:
                clean[name] = int(number) if number == int(number) else number
    return clean, errors


# --- card details typed into a form that was never meant to take them -------------------------------------
#
# A look-alike payment form on a customer site can post a card number to the site's own inbox (the
# form part makes the POST, the tenant reads the entry). The scans stop most of those; this is the
# backstop on the way in: a submission holding what is plainly a card number or its security code is
# refused, never stored.

# 12 to 19 digits as one run, or grouped the way a card is printed (4-4-4-4, 4-6-5 for Amex): a run that
# follows a "+" or a digit, or starts with 0, is a phone number or a reference, not a card.
_CARD_RUN = re.compile(
    r"(?<![\d+])(?:\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{1,7}|\d{4}[ -]\d{6}[ -]\d{4,5}|\d{12,19})(?!\d)"
)
_CVV_TOKENS = frozenset({"cvv", "cvv2", "cvc", "cvc2", "csc"})
_CVV_JOINED = ("securitycode", "cardcode", "cardverification")
_CVV_IN_TEXT = re.compile(
    r"(?:\bcvv2?|\bcvc2?|\bcsc|security[ _-]?code)\b\D{0,8}\d{3,4}(?!\d)", re.IGNORECASE
)
_EXEMPT_FROM_CARD_CHECK = frozenset({"date", "time", "select", "checkbox"})


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        n = ord(char) - 48
        if index % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _says_cvv(text: str) -> bool:
    lowered = text.lower()
    ordered = [t for t in re.split(r"[^a-z0-9]+", lowered) if t]  # in order: "security" then "code"
    joined = "".join(ordered)
    return bool(set(ordered) & _CVV_TOKENS) or any(word in joined for word in _CVV_JOINED)


def card_details_in(fields_def: list[dict[str, Any]], payload: dict[str, Any]) -> list[str]:
    """Names of the fields of an accepted submission that hold a card number (12 to 19 digits that pass
    the Luhn check) or a security code (3 or 4 digits in a field that says cvv, cvc or security code, or
    written next to those words). Never stores or returns the values."""
    by_name = {f["name"]: f for f in fields_def}
    found: list[str] = []
    for name, value in payload.items():
        field = by_name.get(name, {})
        if field.get("type") in _EXEMPT_FROM_CARD_CHECK:
            continue
        if isinstance(value, bool) or not isinstance(value, str | int | float):
            continue
        text = str(value)
        if _says_cvv(name) or _says_cvv(str(field.get("label", ""))):
            if re.fullmatch(r"\s*\d{3,4}\s*", text):
                found.append(name)
                continue
        if _CVV_IN_TEXT.search(text):
            found.append(name)
            continue
        for run in _CARD_RUN.finditer(text):
            digits = re.sub(r"\D", "", run.group(0))
            if 12 <= len(digits) <= 19 and digits[0] != "0" and _luhn(digits):
                found.append(name)
                break
    return found + _split_card(fields_def, payload, set(found))


def _split_card(
    fields_def: list[dict[str, Any]], payload: dict[str, Any], already: set[str]
) -> list[str]:
    """A number cut over neighbouring fields (4-4-4-4, or the number and then the code): digit-only values
    next to each other, joined in field order, that make up a card number."""
    parts: list[tuple[str, str]] = []  # (field, digits) in the form's order
    for field in fields_def:
        name = field["name"]
        value = payload.get(name)
        if field.get("type") in _EXEMPT_FROM_CARD_CHECK or isinstance(value, bool):
            parts.append(("", ""))  # a break: not part of a number
        elif isinstance(value, str | int | float) and re.fullmatch(r"\s*\d+\s*", str(value)):
            parts.append((name, str(value).strip()))
        else:
            parts.append(("", ""))
    flagged: list[str] = []
    for start in range(len(parts)):
        digits = ""
        for end in range(start, len(parts)):
            name, chunk = parts[end]
            if not name or len(digits) + len(chunk) > 19:
                break
            digits += chunk
            if end > start and len(digits) >= 12 and digits[0] != "0" and _luhn(digits):
                for member, _ in parts[start : end + 1]:
                    if member not in already and member not in flagged:
                        flagged.append(member)
    return flagged


def spam_score(payload: dict[str, Any]) -> int:
    """How many links the visitor's text carries (a person asking a question rarely sends three)."""
    return sum(len(_URL.findall(v)) for v in payload.values() if isinstance(v, str))


def too_fast(started_at: str | None, now: datetime) -> bool:
    """Submitted within `MIN_FILL_SECONDS` of when the form was shown (advisory; a missing or
    unreadable value is not held against the visitor)."""
    if not started_at:
        return False
    try:
        shown = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if shown.tzinfo is None:
        shown = shown.replace(tzinfo=UTC)
    return (now - shown).total_seconds() < MIN_FILL_SECONDS


# --- signed `startedAt` -----------------------------------------------------------------------------------
#
# The renderer cannot know when a visitor was shown a form (pages are cached), so the browser asks it for a
# moment of its own (`GET /_luran/forms/<key>/start`) and sends it back with the entry. A bare ISO time can be
# written by anyone, which is why it was only advisory. The renderer now signs it:
#
#     startedAt = "<epoch seconds>.<22 characters of base64url>"          (33 characters, the field's limit is 40)
#     mac       = HMAC-SHA256( HMAC-SHA256(renderer_key, "luran-form-started-at-v1"), "<siteId>\n<formKey>\n<epoch>" )
#                 first 128 bits, base64url without padding
#
# The key is a renderer key the API already holds (`SITE_RENDERER_KEYS`; both of them are tried, so a rotation by
# overlap keeps working). The value is bound to ONE form of ONE site, so a value minted for another form is
# refused. It is not bound to a visitor and may be reused until it is too old: it proves "the form was shown at
# least this long ago", not "one entry". The legacy ISO form is still read (an older renderer keeps working).

STARTED_AT_CONTEXT = b"luran-form-started-at-v1"
STARTED_AT_FUTURE_SKEW_SECONDS = 30  # renderer and API clocks may differ a little
_SIGNED_STARTED_AT = re.compile(r"^(\d{9,11})\.([A-Za-z0-9_-]{22})$")


def sign_started_at(renderer_key: str, site_id: str, form_key: str, epoch: int) -> str:
    """What the renderer sends. Lives here so the API's tests (and the live capture) mint real values; the
    renderer has its own implementation (luran-sites `src/api/started-at.ts`) pinned to the same test vector.
    """
    derived = hmac.new(renderer_key.encode(), STARTED_AT_CONTEXT, hashlib.sha256).digest()
    mac = hmac.new(derived, f"{site_id}\n{form_key}\n{epoch}".encode(), hashlib.sha256).digest()
    return f"{epoch}.{base64.urlsafe_b64encode(mac).decode().rstrip('=')[:22]}"


def started_at_verdict(
    started_at: str | None,
    *,
    site_id: str,
    form_key: str,
    renderer_keys: list[str],
    now: datetime,
    max_age_s: int | None = None,
) -> tuple[str, int | None]:
    """How much to trust `startedAt`: `(reason, age_seconds)`.

    reasons: `ok` (signed, fresh, old enough), `too_fast` (signed, shown under `MIN_FILL_SECONDS` ago),
    `expired` (signed, older than the maximum age), `future` (signed, from the future), `invalid` (shaped like
    a signed value but the mac does not match any key: tampered, another form's, or a key that was never
    configured), `unsigned` (an ISO time, anything else, or nothing). `age_seconds` is set when the value
    was signed and the mac matched."""
    max_age = settings.SITE_FORM_STARTED_AT_MAX_AGE_S if max_age_s is None else max_age_s
    match = _SIGNED_STARTED_AT.match(started_at or "")
    if not match:
        return "unsigned", None
    epoch = int(match.group(1))
    good = False
    for key in renderer_keys:
        # Every key is tried and none exits early: no timing difference between "wrong key" and "wrong mac".
        good |= hmac.compare_digest(
            sign_started_at(key, site_id, form_key, epoch).encode(), (started_at or "").encode()
        )
    if not good:
        return "invalid", None
    age = int(now.timestamp()) - epoch
    if age < -STARTED_AT_FUTURE_SKEW_SECONDS:
        return "future", age
    if age > max_age:
        return "expired", age
    if age < MIN_FILL_SECONDS:
        return "too_fast", age
    return "ok", age


def visitor_key(ip: str) -> str:
    """What identifies a visitor for limits: an IPv4 address, or an IPv6 /64 (one customer's home or
    phone network hands out billions of addresses inside it, so the full address would be no limit).
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)


def _ip_key() -> bytes:
    """A key of its own for visitor hashes, derived so SECRET_KEY itself never keys a stored value."""
    return hmac.new(settings.SECRET_KEY.encode(), b"form-ip-v1", hashlib.sha256).digest()


def ip_hash(ip: str) -> str:
    """A keyed hash of the visitor (see `visitor_key`): usable to count abuse, useless to recover
    the address."""
    return hmac.new(_ip_key(), visitor_key(ip).encode(), hashlib.sha256).hexdigest()


def idempotency_hash(
    collection_id: UUID,
    header: str | None,
    ip_digest: str,
    started_at: str | None,
    payload: dict,
    now: datetime | None = None,
) -> str:
    """The key that makes a retried submit land on one entry.

    It always includes WHO sent it (the hashed address) and WHAT they sent, so nobody can suppress
    another visitor's submission by reusing or guessing a key: a different visitor, or different
    content, is a different entry whatever the header says. An explicit `Idempotency-Key` makes a
    retry match even when the page-load time differs; without one the page-load time (`startedAt`)
    stands in for it, so a double click or a network retry of the same form is stored once. A cached
    page can hand the same `startedAt` to a visitor's second, genuine submission, so that stand-in
    is also bucketed by time (`DEDUPE_WINDOW_SECONDS`): a retry lands in the same bucket, a later
    entry does not. (A retry that straddles a bucket edge is stored twice: a duplicate, never a loss.)
    """
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    if header:
        token = f"h:{header}"
    else:
        bucket = int((now or datetime.now(UTC)).timestamp()) // DEDUPE_WINDOW_SECONDS
        token = f"d:{started_at or ''}:{bucket}"
    return hashlib.sha256(f"{collection_id}:{ip_digest}:{token}:{canonical}".encode()).hexdigest()


class CollectionFull(Exception):
    """The form holds as many entries as it may; the owner must clear some."""


# --- service -------------------------------------------------------------------------------------------


def _aware(value: datetime | None) -> datetime | None:
    """The moment as UTC (a naive value is taken to be UTC): one offset in every response."""
    if value is None:
        return None
    return (value.replace(tzinfo=UTC) if value.tzinfo is None else value).astimezone(UTC)


def entry_dict(entry: SiteEntry, collection: SiteCollection) -> dict[str, Any]:
    return {
        "id": str(entry.id),
        "collection_key": collection.key,
        "collection_title": collection.title,
        "status": entry.status.value,
        "source": entry.source.value,
        "page": entry.page,
        "note": entry.note,
        "is_test": entry.is_test,
        "fields": entry.payload,
        "created_at": _aware(entry.created_at).isoformat() if entry.created_at else None,
        "status_changed_at": (
            _aware(entry.status_changed_at).isoformat() if entry.status_changed_at else None
        ),
        "expires_at": _aware(entry.expires_at).isoformat() if entry.expires_at else None,
    }


def collection_dict(collection: SiteCollection, counts: dict[str, int] | None = None) -> dict:
    return {
        "id": str(collection.id),
        "site_id": str(collection.site_id),
        "key": collection.key,
        "kind": collection.kind.value,
        "title": collection.title,
        "submit_label": collection.submit_label,
        "success_message": collection.success_message,
        "fields": collection.fields,
        "status": collection.status.value,
        "retention_days": collection.retention_days,
        "entry_counts": counts or {},
        "created_at": _aware(collection.created_at).isoformat() if collection.created_at else None,
        "updated_at": _aware(collection.updated_at).isoformat() if collection.updated_at else None,
    }


def _encode_cursor(created_at: datetime, entry_id: UUID) -> str:
    raw = f"{_aware(created_at).isoformat()}|{entry_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        stamp, ident = base64.urlsafe_b64decode(padded.encode()).decode().split("|")
        return datetime.fromisoformat(stamp), UUID(ident)
    except (ValueError, UnicodeDecodeError) as exc:
        raise SiteError(422, "invalid_cursor", "That page cursor is not valid.") from exc


class CollectionService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # -- definitions --

    def list(self, tenant_id: UUID, site_id: UUID) -> list[dict]:
        rows = list(
            self.db.execute(
                select(SiteCollection)
                .where(SiteCollection.tenant_id == tenant_id, SiteCollection.site_id == site_id)
                .order_by(SiteCollection.created_at, SiteCollection.id)
            ).scalars()
        )
        counts: dict[UUID, dict[str, int]] = {}
        if rows:
            for cid, status, n in self.db.execute(
                select(SiteEntry.collection_id, SiteEntry.status, func.count())
                .where(SiteEntry.tenant_id == tenant_id, SiteEntry.site_id == site_id)
                .group_by(SiteEntry.collection_id, SiteEntry.status)
            ):
                counts.setdefault(cid, {})[status.value] = n
        return [collection_dict(c, counts.get(c.id)) for c in rows]

    def get(self, tenant_id: UUID, site_id: UUID, key: str) -> SiteCollection:
        row = self.db.execute(
            select(SiteCollection).where(
                SiteCollection.tenant_id == tenant_id,
                SiteCollection.site_id == site_id,
                SiteCollection.key == key,
            )
        ).scalar_one_or_none()
        if row is None:
            raise collection_not_found()
        return row

    def create(self, tenant_id: UUID, site: Site, data: dict[str, Any]) -> SiteCollection:
        template = TEMPLATES.get(data.get("template") or "", {})
        raw_fields = data.get("fields") or template.get("fields")
        if not raw_fields:
            raise _bad("fields", "give the fields, or a template")
        key = valid_key(data.get("key") or template.get("key") or "")
        count = self.db.execute(
            select(func.count())
            .select_from(SiteCollection)
            .where(SiteCollection.site_id == site.id)
        ).scalar_one()
        if count >= MAX_COLLECTIONS_PER_SITE:
            raise SiteError(
                409,
                "collection_limit",
                f"A site can have at most {MAX_COLLECTIONS_PER_SITE} forms.",
            )
        row = SiteCollection(
            tenant_id=tenant_id,
            site_id=site.id,
            key=key,
            kind=CollectionKind(data.get("kind") or template.get("kind") or "form"),
            title=data.get("title") or template.get("title") or "Contact us",
            submit_label=data.get("submit_label") or template.get("submit_label") or "Send",
            success_message=data.get("success_message")
            or template.get("success_message")
            or "Thanks, we got your message.",
            fields=normalise_fields(raw_fields),
            retention_days=data.get("retention_days") or DEFAULT_RETENTION_DAYS,
        )
        try:
            with self.db.begin_nested():  # a savepoint: a clash must not undo the caller's work
                self.db.add(row)
        except IntegrityError as exc:
            raise SiteError(
                409, "collection_exists", "This site already has a form with that key."
            ) from exc
        return row

    def update(self, collection: SiteCollection, data: dict[str, Any]) -> SiteCollection:
        for column in ("title", "submit_label", "success_message", "retention_days"):
            if data.get(column) is not None:
                setattr(collection, column, data[column])
        if data.get("retention_days") is not None:
            # The policy applies to what is already stored, not only to future entries: shortening
            # it must not leave old entries living out the old promise.
            self.db.execute(
                SiteEntry.__table__.update()
                .where(SiteEntry.collection_id == collection.id)
                .values(expires_at=SiteEntry.created_at + timedelta(days=collection.retention_days))
            )
        if data.get("fields") is not None:
            collection.fields = normalise_fields(data["fields"])
        if data.get("status") is not None:
            collection.status = CollectionStatus(data["status"])
        self.db.flush()
        return collection

    def delete(self, collection: SiteCollection) -> int:
        """Delete the form and every entry sent to it. Returns how many entries went."""
        removed = self.db.execute(
            delete(SiteEntry).where(SiteEntry.collection_id == collection.id)
        ).rowcount
        self.db.delete(collection)
        self.db.flush()
        return removed or 0

    # -- entries --

    def _store(
        self,
        collection: SiteCollection,
        payload: dict[str, Any],
        *,
        source: EntrySource,
        status: EntryStatus = EntryStatus.NEW,
        page: str | None = None,
        ip_digest: str | None = None,
        idem: str | None = None,
        score: int = 0,
        note: str | None = None,
        now: datetime | None = None,
    ) -> SiteEntry:
        now = now or datetime.now(UTC)
        entry = SiteEntry(
            tenant_id=collection.tenant_id,
            site_id=collection.site_id,
            collection_id=collection.id,
            payload=payload,
            note=note,
            status=status,
            source=source,
            page=page,
            ip_hash=ip_digest,
            idempotency_hash=idem,
            spam_score=score,
            # Set here, not by the database's now(): that is the transaction's start time, which
            # would give a batch of entries one timestamp and an arbitrary inbox order.
            created_at=datetime.now(UTC),
            expires_at=now + timedelta(days=collection.retention_days),
        )
        self.db.add(entry)
        self.db.flush()
        return entry

    def stored_count(self, collection_id: UUID) -> int:
        """Entries that count toward the form's cap: spam does not (it is purged on its own clock,
        and junk must not be able to fill the form)."""
        return self.db.execute(
            select(func.count())
            .select_from(SiteEntry)
            .where(SiteEntry.collection_id == collection_id, SiteEntry.status != EntryStatus.SPAM)
        ).scalar_one()

    def submit_public(
        self,
        collection: SiteCollection,
        payload: dict[str, Any],
        *,
        page: str | None,
        ip_digest: str,
        idem: str,
        now: datetime | None = None,
    ) -> bool:
        """Store a visitor's entry. Returns False when it was a retry of one already stored. Commits
        (so a duplicate-key race is resolved here) and never logs the payload."""
        score = spam_score(payload)
        status = EntryStatus.SPAM if score >= SPAM_LINKS else EntryStatus.NEW
        if status != EntryStatus.SPAM:
            # Count and insert under one per-form lock (held to the commit), so concurrent
            # submissions cannot all pass the check and overshoot the cap. Postgres only: that is
            # the only database the app runs on.
            if self.db.get_bind().dialect.name == "postgresql":
                self.db.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                    {"k": f"site-entries:{collection.id}"},
                )
            if self.stored_count(collection.id) >= MAX_STORED_ENTRIES:
                raise CollectionFull()
        try:
            with self.db.begin_nested():
                self._store(
                    collection,
                    payload,
                    source=EntrySource.FORM,
                    status=status,
                    page=(page or None) and page[:200],
                    ip_digest=ip_digest,
                    idem=idem,
                    score=score,
                    now=now,
                )
        except IntegrityError:
            return False  # the savepoint is already rolled back; nothing else was touched
        self.db.commit()
        return True

    def record_manual(
        self,
        collection: SiteCollection,
        payload: dict[str, Any],
        source: EntrySource,
        note: str | None,
    ) -> SiteEntry:
        entry = self._store(collection, payload, source=source, note=note)
        self.db.flush()
        return entry

    def list_entries(
        self,
        tenant_id: UUID,
        site_id: UUID,
        *,
        collection_id: UUID | None = None,
        status: EntryStatus | None = None,
        limit: int = DEFAULT_PAGE,
        cursor: str | None = None,
    ) -> tuple[list[SiteEntry], str | None]:
        limit = max(1, min(limit, MAX_PAGE))
        stmt = select(SiteEntry).where(
            SiteEntry.tenant_id == tenant_id, SiteEntry.site_id == site_id
        )
        if collection_id is not None:
            stmt = stmt.where(SiteEntry.collection_id == collection_id)
        if status is not None:
            stmt = stmt.where(SiteEntry.status == status)
        if cursor:
            created, ident = _decode_cursor(cursor)
            stmt = stmt.where(
                (SiteEntry.created_at < created)
                | ((SiteEntry.created_at == created) & (SiteEntry.id < ident))
            )
        rows = list(
            self.db.execute(
                stmt.order_by(SiteEntry.created_at.desc(), SiteEntry.id.desc()).limit(limit + 1)
            ).scalars()
        )
        nxt = None
        if len(rows) > limit:
            rows = rows[:limit]
            nxt = _encode_cursor(rows[-1].created_at, rows[-1].id)
        return rows, nxt

    def collections_by_id(self, tenant_id: UUID, site_id: UUID) -> dict[UUID, SiteCollection]:
        rows = self.db.execute(
            select(SiteCollection).where(
                SiteCollection.tenant_id == tenant_id, SiteCollection.site_id == site_id
            )
        ).scalars()
        return {c.id: c for c in rows}

    def get_entry(self, tenant_id: UUID, site_id: UUID, entry_id: UUID) -> SiteEntry:
        row = self.db.execute(
            select(SiteEntry).where(
                SiteEntry.id == entry_id,
                SiteEntry.tenant_id == tenant_id,
                SiteEntry.site_id == site_id,
            )
        ).scalar_one_or_none()
        if row is None:
            raise entry_not_found()
        return row

    def update_entry(self, entry: SiteEntry, data: dict[str, Any]) -> SiteEntry:
        if data.get("status") is not None and EntryStatus(data["status"]) != entry.status:
            entry.status = EntryStatus(data["status"])
            entry.status_changed_at = datetime.now(UTC)
        if "note" in data:
            entry.note = data["note"] or None
        self.db.flush()
        return entry

    def delete_entry(self, entry: SiteEntry) -> None:
        self.db.delete(entry)
        self.db.flush()

    # -- retention and export --

    def purge_expired(self, now: datetime | None = None, batch: int = 1000) -> int:
        """Delete entries past their retention date, in small batches. Run by the worker daily."""
        now = now or datetime.now(UTC)
        total = 0
        while True:
            ids = list(
                self.db.execute(
                    select(SiteEntry.id)
                    .where(
                        or_(
                            SiteEntry.expires_at < now,
                            and_(
                                SiteEntry.status == EntryStatus.SPAM,
                                SiteEntry.created_at < now - timedelta(days=SPAM_RETENTION_DAYS),
                            ),
                        )
                    )
                    .limit(batch)
                ).scalars()
            )
            if not ids:
                break
            self.db.execute(delete(SiteEntry).where(SiteEntry.id.in_(ids)))
            self.db.commit()
            total += len(ids)
        if total:
            logger.info("retention: deleted {} expired form entries", total)
        return total

    def export_rows(self, collection: SiteCollection) -> Iterator[SiteEntry]:
        """The collection's entries, oldest first, in pages (never all in memory), capped."""
        last: tuple[datetime, UUID] | None = None
        sent = 0
        while sent < MAX_EXPORT_ROWS:
            stmt = select(SiteEntry).where(SiteEntry.collection_id == collection.id)
            if last:
                stmt = stmt.where(
                    (SiteEntry.created_at > last[0])
                    | ((SiteEntry.created_at == last[0]) & (SiteEntry.id > last[1]))
                )
            rows = list(
                self.db.execute(
                    stmt.order_by(SiteEntry.created_at, SiteEntry.id).limit(500)
                ).scalars()
            )
            if not rows:
                return
            for row in rows:
                yield row
                sent += 1
                if sent >= MAX_EXPORT_ROWS:
                    return
            last = (rows[-1].created_at, rows[-1].id)


_FORMULA_LEADS = ("=", "+", "-", "@")
_CONTROL_LEADS = ("\t", "\r")
# Two harmless shapes that start with a formula character and are exported as typed (ASCII digits only,
# matched against the WHOLE cell, nothing before or after): an international phone number, `+` then a
# digit then digits, spaces, dashes, parentheses and dots (`+234 801 234 5678`, `+1 (555) 010-0100`); and
# a plain negative number, `-` then digits with at most one decimal point (`-5`, `-12.50`). Neither has
# an operator, function, reference or `|`/`!` (the DDE lead-in), so a spreadsheet cannot run them.
_PLAIN_PHONE = re.compile(r"\+[0-9][0-9 ()\-.]*")
_PLAIN_NEGATIVE = re.compile(r"-[0-9]+(?:\.[0-9]+)?")


def _csv_cell(value: Any) -> str:
    """A spreadsheet-safe cell (OWASP CSV injection): a cell that starts with `=`, `+`, `-` or `@`, or
    with a TAB or CARRIAGE RETURN, or with any of the four after leading whitespace (` =1+1`), would be
    run as a formula, so it gets a leading apostrophe. Text that merely contains these characters, or
    starts with whitespace and then ordinary text, is exported as typed. So are a plain phone number
    (`+2348012345678`) and a plain negative number (`-5`), which a spreadsheet cannot run (see above); a
    `+` or `-` followed by anything else (`+1+1`, `-2+3`, `+cmd|...`) is still defused."""
    text = (
        ""
        if value is None
        else ("yes" if value is True else "no" if value is False else str(value))
    )
    if _PLAIN_PHONE.fullmatch(text) or _PLAIN_NEGATIVE.fullmatch(text):
        return text
    if text[:1] in _CONTROL_LEADS or text.lstrip()[:1] in _FORMULA_LEADS:
        return "'" + text
    return text


def export_json(service: CollectionService, collection: SiteCollection) -> Iterator[str]:
    """`{"data": [...]}`, one entry at a time: the whole export is never held in memory."""
    yield '{"data":['
    first = True
    for entry in service.export_rows(collection):
        yield ("" if first else ",") + json.dumps(entry_dict(entry, collection), ensure_ascii=False)
        first = False
    yield "]}"


def export_csv(service: CollectionService, collection: SiteCollection) -> Iterator[str]:
    names = [f["name"] for f in collection.fields]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "created_at", "status", "source", "page", "note", *names])
    yield buffer.getvalue()
    for entry in service.export_rows(collection):
        buffer.seek(0)
        buffer.truncate()
        payload = entry.payload or {}
        writer.writerow(
            [
                _csv_cell(entry.id),
                _aware(entry.created_at).isoformat() if entry.created_at else "",
                entry.status.value,
                entry.source.value,
                _csv_cell(entry.page),
                _csv_cell(entry.note),
                *[_csv_cell(payload.get(n)) for n in names],
            ]
        )
        yield buffer.getvalue()
