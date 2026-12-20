"""Site orders: pricing a cart, starting the Paystack payment, verifying it, and the owner's view.

Money rules (the Opus review starts here):

* **The server prices the cart.** The browser says which offerings and how many; every amount comes from
  the catalogue, in whole currency units times 100 (integer minor units, no float anywhere). Anything
  else a browser sends (prices, totals, amounts) is never read.
* **"Paid" is only ever set by `verify_order`**, which asks Paystack with the tenant's secret key and
  requires status `success` AND the amount AND the currency to equal what we stored. A webhook, a
  return page and the poller all call it; none of them is trusted on its own.
* `paid` is set once. A second verify of a paid order is a no-op (`paid_at` never moves, the owner is
  told once). `mismatch` (money taken, wrong amount) is terminal and tells the owner.
* A verify that fails (timeout, Paystack down, an unreadable answer) leaves the order as it was.
* Customer PII (the buyer) is `EncryptedJSON`; nothing here puts it in a log line, an exception, an
  audit record or a Paystack request (except the buyer's email, which Paystack needs for its receipt).
"""

from __future__ import annotations

import csv
import io
import re
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.offering import (
    Offering,
    OfferingAvailability,
    OfferingPriceMode,
    OfferingStatus,
    TenantOfferingsSettings,
)
from app.db.models.site import Site
from app.db.models.site_commerce import OrderStatus, SiteOrder, SitePaymentSettings
from app.services.enhanced_audit_service import EnhancedAuditService
from app.site_builder import payments
from app.site_builder.bound import _poses_as_brand
from app.site_builder.collections import (
    _CONTROL,
    _EMAIL,
    _PHONE_CHARS,
    _csv_cell,
    _decode_cursor,
    _encode_cursor,
)
from app.site_builder.errors import SiteError
from app.site_builder.payments import MINOR_PER_MAJOR, PaystackError
from app.site_builder.public_errors import PublicApiError

MAX_LINES = 40
MAX_QTY = 50
# A sanity ceiling on one order (minor units): 100,000,000 naira. Paystack has its own per-merchant
# limits; this only stops an absurd cart from being sent.
MAX_ORDER_MINOR = 10_000_000_000
DEFAULT_CURRENCY = "NGN"
DEFAULT_PAGE = 25
MAX_PAGE = 100
MAX_EXPORT_ROWS = 10_000
# What "available" means to a buyer: these availabilities can be added to a cart.
_BUYABLE = {OfferingAvailability.IN_STOCK, OfferingAvailability.LIMITED}
# A pending order is re-verified at most this often by the poller.
POLL_MIN_AGE = timedelta(seconds=90)
POLL_BATCH = 50
_LIMITS = {"name": 120, "phone": 30, "email": 254, "address": 500, "note": 500}


def _invalid(code: str, message: str, status: int = 422) -> PublicApiError:
    return PublicApiError(status, code, message)


# --- the buyer ----------------------------------------------------------------------------------------


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return (
            ""  # a number, a list or an object where text belongs: refused by the caller as invalid
        )
    return _CONTROL.sub("", value).strip()


def clean_buyer(raw: Any) -> dict[str, str]:
    """The buyer as stored: name and phone required, email needed for Paystack's receipt (unless a
    fallback mailbox is configured), address and note optional. Control characters are removed; the
    text is otherwise kept as typed (whoever shows it must render it as text)."""
    errors: dict[str, str] = {}
    if not isinstance(raw, dict):
        raise PublicApiError(
            422,
            "validation_failed",
            "Please check the highlighted fields.",
            details={"fields": {"buyer": "required"}},
        )
    out: dict[str, str] = {}
    for field in ("name", "phone", "email", "address", "note"):
        sent = raw.get(field)
        if sent is not None and not isinstance(sent, str):
            errors[field] = "invalid"
            continue
        text = _clean(sent) or ""
        if len(text) > _LIMITS[field]:
            errors[field] = "too_long"
        elif text:
            out[field] = text
        elif field in ("name", "phone"):
            errors[field] = "required"
    phone = out.get("phone")
    if phone and "phone" not in errors:
        digits = sum(ch.isdigit() for ch in phone)
        if not _PHONE_CHARS.match(phone) or not 7 <= digits <= 15:
            errors["phone"] = "invalid"
    email = out.get("email")
    if email and "email" not in errors and not _EMAIL.match(email):
        errors["email"] = "invalid"
    if not email and "email" not in errors and not settings.SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN:
        errors["email"] = "required"
    if errors:
        raise PublicApiError(
            422,
            "validation_failed",
            "Please check the highlighted fields.",
            details={"fields": errors},
        )
    return out


# --- the cart ------------------------------------------------------------------------------------------


def parse_cart(raw: Any) -> list[tuple[UUID, int, str | None]]:
    """`[(offering_id, qty, sent_currency)]` with duplicate offerings merged. Only the offering id, the
    quantity and an optional currency (which can only be checked, never used) are read from a line.
    """
    if not isinstance(raw, list) or not raw:
        raise _invalid("empty_cart", "Your cart is empty.")
    if len(raw) > MAX_LINES:
        raise _invalid("too_many_items", f"A cart can hold at most {MAX_LINES} different items.")
    merged: dict[UUID, int] = {}
    currencies: set[str] = set()
    for line in raw:
        if not isinstance(line, dict):
            raise _invalid("unknown_offering", "One of the items is not available.")
        try:
            offering_id = (
                UUID(str(line["offering_id"])) if isinstance(line.get("offering_id"), str) else None
            )
        except ValueError:
            offering_id = None
        if offering_id is None:
            raise _invalid("unknown_offering", "One of the items is not available.")
        qty = line.get("qty")
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
            raise _invalid("invalid_quantity", f"Each item needs a quantity from 1 to {MAX_QTY}.")
        merged[offering_id] = merged.get(offering_id, 0) + qty
        if merged[offering_id] > MAX_QTY:
            raise _invalid("invalid_quantity", f"Each item needs a quantity from 1 to {MAX_QTY}.")
        sent = line.get("currency")
        if sent is not None:
            currencies.add(str(sent).strip().upper()[:8])
    if len(currencies) > 1:
        raise _invalid("mixed_currency", "A cart can only be paid in one currency.")
    sent_currency = next(iter(currencies), None)
    return [(oid, qty, sent_currency) for oid, qty in merged.items()]


def catalogue_currency(db: Session, tenant_id: UUID) -> str:
    row = db.execute(
        select(TenantOfferingsSettings).where(TenantOfferingsSettings.tenant_id == tenant_id)
    ).scalar_one_or_none()
    return ((row.currency if row else None) or DEFAULT_CURRENCY).upper()[:3]


def offering_currency(db: Session, offering: Offering, default: str) -> str:
    """The currency an offering is priced in. Offerings have no currency of their own today (the
    catalogue has one per tenant); this is where a per-offering currency would plug in, and
    `price_cart` refuses a cart whose offerings disagree."""
    return default


def price_cart(
    db: Session, tenant_id: UUID, lines: list[tuple[UUID, int, str | None]]
) -> tuple[list[dict[str, Any]], str, int]:
    """Price `lines` from the catalogue: `(items, currency, amount_minor)`. Raises PublicApiError.

    Another tenant's offering, a missing, archived or hidden one all answer `unknown_offering` (the
    same body), so the response says nothing about what exists elsewhere."""
    settings_row = db.execute(
        select(TenantOfferingsSettings).where(TenantOfferingsSettings.tenant_id == tenant_id)
    ).scalar_one_or_none()
    catalogue_hidden = settings_row is not None and not settings_row.enabled
    found = {
        o.id: o
        for o in db.execute(
            select(Offering).where(
                Offering.tenant_id == tenant_id, Offering.id.in_([oid for oid, _, _ in lines])
            )
        ).scalars()
    }
    default = catalogue_currency(db, tenant_id)
    items: list[dict[str, Any]] = []
    currencies: set[str] = set()
    total = 0
    for oid, qty, sent_currency in lines:
        offering = found.get(oid)
        if (
            catalogue_hidden
            or offering is None
            or offering.status != OfferingStatus.ACTIVE
            or offering.archived_at is not None
            or _poses_as_brand(offering, tenant_id)
        ):
            raise _invalid("unknown_offering", "One of the items is not available.")
        if offering.availability not in _BUYABLE:
            raise _invalid(
                "offering_unavailable", f"{offering.name[:60]} is not available right now."
            )
        if (
            offering.price_mode != OfferingPriceMode.FIXED
            or offering.price is None
            or offering.price <= 0
        ):
            raise _invalid(
                "not_purchasable",
                f"{offering.name[:60]} cannot be paid for online. Please contact the shop.",
            )
        currency = offering_currency(db, offering, default).upper()
        currencies.add(currency)
        if sent_currency is not None and sent_currency != currency:
            raise _invalid("mixed_currency", "That currency does not match the shop's prices.")
        unit = int(offering.price) * MINOR_PER_MAJOR
        line_total = unit * qty
        total += line_total
        items.append(
            {
                "offering_id": str(offering.id),
                "name": offering.name[:160],
                "qty": qty,
                "unit_amount_minor": unit,
                "line_amount_minor": line_total,
            }
        )
    if len(currencies) != 1:
        raise _invalid("mixed_currency", "A cart can only be paid in one currency.")
    (currency,) = currencies
    if currency not in payments.SUPPORTED_CURRENCIES:
        raise _invalid(
            "currency_not_supported", "This shop's currency cannot be paid for online yet."
        )
    if total <= 0 or total > MAX_ORDER_MINOR:
        raise _invalid("order_too_large", "That order is too large to pay for online.")
    return items, currency, total


# --- creating a checkout -------------------------------------------------------------------------------


def create_checkout(
    db: Session, site: Site, host: str, raw: dict[str, Any], visitor_hash: str | None = None
) -> dict[str, str]:
    """Price the cart, store the order, start the Paystack payment. Returns what the buyer needs:
    `{authorization_url, reference}`. Nothing is stored for a refused cart. `host` is the (already
    verified) site host the buyer is on: Paystack sends them back to it."""
    keys = payments.get_settings(db, site.tenant_id)
    if keys is None:
        raise PublicApiError(
            409, "payments_not_configured", "This shop is not set up to take payments yet."
        )
    lines = parse_cart(raw.get("items"))
    buyer = clean_buyer(raw.get("buyer"))
    items, currency, amount_minor = price_cart(db, site.tenant_id, lines)

    # Cap per visitor, not per shop: a shop-wide cap on unpaid orders would let one abuser fill it
    # (each order is a cheap, never-paid row) and lock every real buyer out of the shop.
    if visitor_hash:
        pending = db.execute(
            select(func.count())
            .select_from(SiteOrder)
            .where(
                SiteOrder.site_id == site.id,
                SiteOrder.visitor_hash == visitor_hash,
                SiteOrder.status == OrderStatus.PENDING,
                SiteOrder.created_at >= datetime.now(UTC) - timedelta(hours=1),
            )
        ).scalar_one()
        if pending >= settings.SITE_CHECKOUT_MAX_PENDING_PER_VISITOR:
            raise PublicApiError(
                429,
                "checkout_busy",
                "You have several unpaid orders open already. Finish one or try again later.",
                headers={"Retry-After": "600"},
            )

    reference = f"lo-{secrets.token_hex(16)}"
    order = SiteOrder(
        tenant_id=site.tenant_id,
        site_id=site.id,
        reference=reference,
        status=OrderStatus.PENDING,
        mode=keys.mode,
        currency=currency,
        amount_minor=amount_minor,
        buyer=buyer,
        items=items,
        visitor_hash=visitor_hash,
    )
    db.add(order)
    db.commit()  # the order exists before Paystack hears of it, so a crash cannot lose a payment

    email = buyer.get("email") or f"{reference}@{settings.SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN}"
    try:
        url = payments.initialize_transaction(
            keys.secret_key,
            reference=reference,
            amount_minor=amount_minor,
            currency=currency,
            email=email,
            callback_url=settings.SITE_CHECKOUT_CALLBACK_TEMPLATE.format(host=host),
            metadata={"order_reference": reference, "site_id": str(site.id)},
        )
    except PaystackError as exc:
        order.status = OrderStatus.FAILED
        order.status_note = "key_rejected" if exc.kind == "rejected" else "init_failed"
        db.commit()
        logger.warning(
            "site checkout: paystack initialise failed for order {} ({})", order.id, exc.kind
        )
        if exc.kind == "rejected":
            raise PublicApiError(
                503, "payments_unavailable", "This shop cannot take payments right now."
            ) from None
        raise PublicApiError(
            502, "payment_provider_error", "We could not start the payment. Please try again."
        ) from None
    return {"authorization_url": url, "reference": reference}


# --- verifying a payment -------------------------------------------------------------------------------


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def get_by_reference(db: Session, reference: str) -> SiteOrder | None:
    if not payments.REFERENCE.match(reference or ""):
        return None
    return db.execute(
        select(SiteOrder).where(SiteOrder.reference == reference)
    ).scalar_one_or_none()


def _locked(db: Session, order: SiteOrder) -> SiteOrder:
    """The order row, locked for the rest of the transaction and re-read (a concurrent verify may
    have settled it while we were talking to Paystack)."""
    return db.execute(
        select(SiteOrder)
        .where(SiteOrder.id == order.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def _notify_owner(db: Session, order: SiteOrder, kind: str, **details: Any) -> None:
    """Tell the owner (their audit log, the same notice path the forms use) that an order was paid or
    needs a look. Carries no buyer data: a reference, an amount, a site. Never raises."""
    try:
        EnhancedAuditService(db).log_action(
            action_type=f"site_order_{kind}",
            performed_by_type="system",
            performed_by_id=None,
            performed_by_name="Site Builder",
            target_type="site_order",
            target_id=order.id,
            description={
                "paid": "A customer paid for an order on your site",
                "mismatch": "A payment did not match its order and needs your attention",
            }[kind],
            severity="low" if kind == "paid" else "high",
            metadata={
                "site_id": str(order.site_id),
                "reference": order.reference,
                "currency": order.currency,
                "amount_minor": order.amount_minor,
                "mode": order.mode.value,
                **details,
            },
            tenant_id=order.tenant_id,
        )
    except Exception:  # noqa: BLE001 - a notice must never undo a settled payment
        logger.exception("could not record the owner notice for order {}", order.id)


def verify_order(db: Session, order: SiteOrder, *, now: datetime | None = None) -> SiteOrder:
    """Ask Paystack, with the tenant's own secret key, whether `order` was paid, and record the answer.

    `paid` needs status `success` AND an amount and currency equal to the stored order. A different
    amount or currency on a successful charge is `mismatch` (the owner is told). A failed or reversed
    charge is `failed`. Anything unclear, and any error, leaves the order exactly as it was (only the
    check time moves). Safe to call any number of times, from any number of places: `paid_at` is set
    once and the owner hears about a payment once.
    """
    now = now or datetime.now(UTC)
    if order.status in (OrderStatus.PAID, OrderStatus.MISMATCH):
        return order  # settled: nothing a later call could add
    keys = db.get(SitePaymentSettings, order.tenant_id)
    result: dict[str, Any] | None = None
    if keys is not None:
        try:
            result = payments.verify_transaction(keys.secret_key, order.reference)
        except PaystackError as exc:
            if exc.kind != "not_found":  # not_found: the buyer has not reached Paystack yet
                logger.warning("site order {} verify did not complete ({})", order.id, exc.kind)

    locked = _locked(db, order)
    locked.last_checked_at = now
    locked.verify_attempts = (locked.verify_attempts or 0) + 1
    transitioned: str | None = None
    details: dict[str, Any] = {}
    if result is not None and locked.status not in (OrderStatus.PAID, OrderStatus.MISMATCH):
        if result["status"] == "success":
            if result["currency"] != locked.currency:
                locked.status, locked.status_note = OrderStatus.MISMATCH, "currency_mismatch"
                transitioned, details = "mismatch", {"reason": "currency_mismatch"}
            elif result["amount"] != locked.amount_minor:
                locked.status, locked.status_note = OrderStatus.MISMATCH, "amount_mismatch"
                transitioned = "mismatch"
                details = {"reason": "amount_mismatch", "received_amount_minor": result["amount"]}
            else:
                locked.status, locked.status_note = OrderStatus.PAID, None
                if locked.paid_at is None:
                    locked.paid_at = now
                transitioned = "paid"
        elif result["status"] in ("failed", "reversed") and locked.status == OrderStatus.PENDING:
            locked.status, locked.status_note = OrderStatus.FAILED, result["status"]
    db.commit()
    if transitioned:
        _notify_owner(db, locked, transitioned, **details)
    return locked


def buyer_view(order: SiteOrder) -> dict[str, Any]:
    """What the buyer's return page may see: the order's state and what they bought, plus their own
    first name field back. The reference is the only key, so it carries nothing else personal."""
    return {
        "reference": order.reference,
        "status": order.status.value,
        "currency": order.currency,
        "amount_minor": order.amount_minor,
        "items": [
            {
                "name": i["name"],
                "qty": i["qty"],
                "unit_amount_minor": i["unit_amount_minor"],
                "line_amount_minor": i["line_amount_minor"],
            }
            for i in order.items
        ],
        "buyer_name": (order.buyer or {}).get("name"),
        "created_at": _aware(order.created_at).isoformat(),
        "paid_at": _aware(order.paid_at).isoformat() if order.paid_at else None,
    }


def verify_for_buyer(db: Session, order: SiteOrder, *, now: datetime | None = None) -> SiteOrder:
    """The return page's verify: skipped for a settled order and for one checked a moment ago, so the
    page cannot be used to hammer the tenant's Paystack account."""
    now = now or datetime.now(UTC)
    if order.status in (OrderStatus.PAID, OrderStatus.MISMATCH):
        return order
    gap = timedelta(seconds=settings.SITE_CHECKOUT_RETURN_MIN_INTERVAL_S)
    if order.last_checked_at and now - _aware(order.last_checked_at) < gap:
        return order
    return verify_order(db, order, now=now)


# --- the poller ---------------------------------------------------------------------------------------


def poll_pending(
    db: Session, *, now: datetime | None = None, batch: int = POLL_BATCH
) -> dict[str, int]:
    """One poll: re-verify recent pending orders, then give the ones past the TTL a last look and
    expire what is still unpaid. Bounded per run; a Paystack outage changes nothing."""
    now = now or datetime.now(UTC)
    ttl = timedelta(hours=settings.SITE_CHECKOUT_PENDING_TTL_HOURS)
    stats = {"checked": 0, "paid": 0, "expired": 0}

    recent = (
        db.execute(
            select(SiteOrder)
            .where(
                SiteOrder.status == OrderStatus.PENDING,
                SiteOrder.created_at > now - ttl,
                (SiteOrder.last_checked_at.is_(None))
                | (SiteOrder.last_checked_at < now - POLL_MIN_AGE),
            )
            .order_by(SiteOrder.last_checked_at.asc().nullsfirst(), SiteOrder.created_at)
            .limit(batch)
        )
        .scalars()
        .all()
    )
    for order in recent:
        stats["checked"] += 1
        if verify_order(db, order, now=now).status == OrderStatus.PAID:
            stats["paid"] += 1

    due = (
        db.execute(
            select(SiteOrder)
            .where(SiteOrder.status == OrderStatus.PENDING, SiteOrder.created_at <= now - ttl)
            .order_by(SiteOrder.created_at)
            .limit(batch)
        )
        .scalars()
        .all()
    )
    for order in due:
        settled = verify_order(db, order, now=now)  # a payment that arrived late still counts
        if settled.status == OrderStatus.PAID:
            stats["paid"] += 1
            continue
        locked = _locked(db, order)
        if locked.status == OrderStatus.PENDING:
            locked.status, locked.status_note = OrderStatus.EXPIRED, "unpaid_after_ttl"
            stats["expired"] += 1
        db.commit()
    return stats


# --- the owner's view ---------------------------------------------------------------------------------


def order_dict(order: SiteOrder) -> dict[str, Any]:
    return {
        "id": str(order.id),
        "site_id": str(order.site_id),
        "reference": order.reference,
        "status": order.status.value,
        "status_note": order.status_note,
        "mode": order.mode.value,
        "currency": order.currency,
        "amount_minor": order.amount_minor,
        "buyer": order.buyer,
        "items": order.items,
        "created_at": _aware(order.created_at).isoformat(),
        "paid_at": _aware(order.paid_at).isoformat() if order.paid_at else None,
    }


class OrderService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def _scoped(self, tenant_id: UUID, site_id: UUID | None, status: OrderStatus | None):
        stmt = select(SiteOrder).where(SiteOrder.tenant_id == tenant_id)
        if site_id is not None:
            stmt = stmt.where(SiteOrder.site_id == site_id)
        if status is not None:
            stmt = stmt.where(SiteOrder.status == status)
        return stmt

    def list(
        self,
        tenant_id: UUID,
        *,
        site_id: UUID | None = None,
        status: OrderStatus | None = None,
        limit: int = DEFAULT_PAGE,
        cursor: str | None = None,
    ) -> tuple[list[SiteOrder], str | None]:
        limit = max(1, min(limit, MAX_PAGE))
        stmt = self._scoped(tenant_id, site_id, status)
        if cursor:
            created, ident = _decode_cursor(cursor)
            stmt = stmt.where(
                (SiteOrder.created_at < created)
                | ((SiteOrder.created_at == created) & (SiteOrder.id < ident))
            )
        rows = list(
            self.db.execute(
                stmt.order_by(SiteOrder.created_at.desc(), SiteOrder.id.desc()).limit(limit + 1)
            ).scalars()
        )
        nxt = None
        if len(rows) > limit:
            rows = rows[:limit]
            nxt = _encode_cursor(rows[-1].created_at, rows[-1].id)
        return rows, nxt

    def get(self, tenant_id: UUID, order_id: UUID) -> SiteOrder:
        row = self.db.execute(
            select(SiteOrder).where(SiteOrder.tenant_id == tenant_id, SiteOrder.id == order_id)
        ).scalar_one_or_none()
        if row is None:
            raise SiteError(404, "order_not_found", "Order not found")
        return row

    def export_rows(
        self, tenant_id: UUID, site_id: UUID | None, status: OrderStatus | None
    ) -> Iterator[SiteOrder]:
        """Oldest first, in pages (never all in memory), capped."""
        last: tuple[datetime, UUID] | None = None
        sent = 0
        while sent < MAX_EXPORT_ROWS:
            stmt = self._scoped(tenant_id, site_id, status)
            if last:
                stmt = stmt.where(
                    (SiteOrder.created_at > last[0])
                    | ((SiteOrder.created_at == last[0]) & (SiteOrder.id > last[1]))
                )
            rows = list(
                self.db.execute(
                    stmt.order_by(SiteOrder.created_at, SiteOrder.id).limit(500)
                ).scalars()
            )
            if not rows:
                return
            for row in rows:
                if sent >= MAX_EXPORT_ROWS:
                    return
                sent += 1
                yield row
            last = (_aware(rows[-1].created_at), rows[-1].id)


_PLAIN_PHONE = re.compile(r"^\+[0-9][0-9 ()\-.]*$")


def _phone_cell(value: str | None) -> str:
    """A phone number such as `+2348012345678` is digits only (it cannot run as a formula), so it is
    exported as typed instead of with the formula guard's leading quote."""
    return value if value and _PLAIN_PHONE.match(value) else _csv_cell(value)


def money(amount_minor: int) -> str:
    """`2099900` -> `20999.00`: integer arithmetic only."""
    whole, minor = divmod(amount_minor, MINOR_PER_MAJOR)
    return f"{whole}.{minor:02d}"


CSV_HEADER = [
    "reference",
    "created_at",
    "paid_at",
    "status",
    "mode",
    "currency",
    "amount",
    "items",
    "buyer_name",
    "buyer_phone",
    "buyer_email",
    "buyer_address",
    "buyer_note",
]


def export_csv(
    service: OrderService, tenant_id: UUID, site_id: UUID | None, status: OrderStatus | None
) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADER)
    yield buffer.getvalue()
    for order in service.export_rows(tenant_id, site_id, status):
        buffer.seek(0)
        buffer.truncate()
        buyer = order.buyer or {}
        cells = [
            _csv_cell(v)
            for v in (
                order.reference,
                _aware(order.created_at).isoformat(),
                _aware(order.paid_at).isoformat() if order.paid_at else "",
                order.status.value,
                order.mode.value,
                order.currency,
                money(order.amount_minor),
                "; ".join(f"{i['qty']} x {i['name']}" for i in order.items),
                buyer.get("name"),
            )
        ]
        cells.append(_phone_cell(buyer.get("phone")))
        cells += [_csv_cell(buyer.get(k)) for k in ("email", "address", "note")]
        writer.writerow(cells)
        yield buffer.getvalue()
