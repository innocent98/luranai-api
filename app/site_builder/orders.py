"""Site orders: pricing a cart, starting the Paystack payment, verifying it, and the owner's view.

Money rules (the Opus review starts here):

* **The server prices the cart.** The browser says which offerings and how many, which delivery choice
  and which discount code; every amount comes from the catalogue (whole currency units times 100) and the
  shop's own settings (`shop.py`), in integer minor units, no float anywhere. The charge is
  items - discount + delivery. Anything else a browser sends (prices, totals, amounts) is never read.
* A line's `offering_id` is a buyable id: an item without options, or ONE combination of an item with
  them (the order line then keeps the item as `offering_id` and the combination as `variant_id`). An
  item with options is never sold by its own id, whose price is only the lowest.
* Stock of combinations is checked at checkout and taken only in the move to `paid`
  (`option_stock.take`), after the order row and before the discount code row.
* A discount code's use is held by an order that could still be paid and counted once, when
  `verify_order` moves the order to paid. **The order row is always locked before the code row.**
* **"Paid" is only ever set by `verify_order`**, which asks Paystack with the tenant's secret key and
  requires status `success` AND the amount AND the currency to equal what we stored. A webhook, a
  return page and the poller all call it; none of them is trusted on its own.
* `paid` is set once. A second verify of a paid order is a no-op (`paid_at` never moves, the owner is
  told once). `mismatch` (money taken, wrong amount) is terminal and tells the owner.
* A verify that fails (timeout, Paystack down, an unreadable answer) leaves the order as it was, and an
  order whose last look failed is never expired (an outage must not cost a seller a sale).
* When the merchant passes Paystack's fee on to the customer, `amount` (charged) includes the fee and
  `requested_amount` is the price: the price must equal the stored amount and the charge must cover it.
* The move to `paid` also sets the order's first `stage` and queues the two "you have an order" emails,
  in the same commit. It only adds rows: no new lock, and no network or Redis call.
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
from sqlalchemy import and_, exists, func, or_, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.offering import (
    Offering,
    OfferingAvailability,
    OfferingPriceMode,
    OfferingStatus,
    OfferingVariant,
    TenantOfferingsSettings,
)
from app.db.models.site import Site
from app.db.models.site_commerce import (
    NEVER_STARTED_NOTES,
    EmailKind,
    OrderStage,
    OrderStatus,
    PaymentMode,
    SiteDiscountCode,
    SiteOrder,
    SitePaymentSettings,
)
from app.services.enhanced_audit_service import EnhancedAuditService
from app.services.offering_service import load_variants, values_of, variant_label
from app.site_builder import buyer_keys, option_stock, order_emails, payments, shop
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
from app.site_builder.payments import MAX_ORDER_MINOR, MINOR_PER_MAJOR, PaystackError
from app.site_builder.public_errors import PublicApiError
from app.site_builder.secure_hosts import checkout_host

MAX_LINES = 40
MAX_QTY = 50
DEFAULT_CURRENCY = "NGN"
DEFAULT_PAGE = 25
MAX_PAGE = 100
MAX_EXPORT_ROWS = 10_000
# What "available" means to a buyer: these availabilities can be added to a cart.
_BUYABLE = {OfferingAvailability.IN_STOCK, OfferingAvailability.LIMITED}
# A pending order is re-verified at most this often by the poller.
POLL_BATCH = 50
POLL_TENANT_QUOTA = (
    10  # orders one tenant may have looked at per poll run: one noisy shop cannot starve others
)
BACKOFF_MINUTES = (1, 2, 5, 15, 30)  # then hourly
BACKOFF_STEADY_MINUTES = 60
# A pending order the poller must leave alone (it cannot be checked with the keys now on file).
STOP_NOTES = ("key_changed", "keys_removed")
# How long after its last look an unpaid or uncheckable order still blocks deleting its site.
UNPAID_ORDER_HOLD = timedelta(days=7)
CAP_WINDOW = timedelta(hours=1)
_CURRENCY_CODE = re.compile(r"[A-Za-z]{3}")
_LIMITS = {"name": 120, "phone": 30, "email": 254, "address": 500, "note": 500}


# What a buyer reads for each refusal of `POST .../checkout`: what happened, then what to do. The CODES
# and statuses are the contract and never change with the wording. The renderer words these again for its
# own pages (luran-sites `CHECKOUT_COPY`), so anything a buyer sees is plain whichever side wrote it.
# `offering_unavailable` is built per item and must keep ending " is not available right now.": the
# renderer reads the item's name out of that sentence. Listed code by code in
# docs/sop/site-builder-naming-checkout.md.
CHECKOUT_MESSAGES: dict[str, str] = {
    "empty_cart": "Your cart is empty. Add an item first.",
    "too_many_items": f"Your cart has more than {MAX_LINES} different items. Remove some, and order the rest separately.",
    "unknown_offering": "One of the items in your cart is no longer for sale. Remove it, or refresh the page, and try again.",
    "invalid_quantity": f"Each item needs a quantity from 1 to {MAX_QTY}. Change the quantity in your cart and try again.",
    "mixed_currency": "The prices in your cart are not in the shop's currency, or are in two currencies. Empty the cart, add your items again and try once more.",
    "currency_not_supported": "This shop cannot take payments in its currency online yet. Please contact the shop to order another way.",
    "order_too_large": "This order is too large to pay for online. Please order a smaller amount or contact the shop.",
    "payments_not_configured": "This shop has not connected a payment account yet, so it cannot take payments online. Please contact the shop to order.",
    "payments_test_mode": "This shop is not taking real payments yet. Please contact the shop to order.",
    "payments_unavailable": "This shop's payment account is not working right now, so it cannot take payments. Please contact the shop to order.",
    "payment_provider_refused": "The payment service did not accept this order. The total may be very small, or the shop's account may not take this currency. Please contact the shop.",
    "payment_provider_unreachable": "We could not reach the payment service. You have not been charged. Please try again in a minute.",
    "checkout_busy": "You already have unpaid orders open. Finish paying for one, or try again in about ten minutes.",
    "checkout_in_progress": "Your payment is still being set up. One moment.",
    "idempotency_key_reused": "Your cart changed. Please try paying again.",
    "price_changed": "The price of something in your cart changed. Check the new total, then pay.",
    "delivery_required": "Choose delivery or pickup for your order, then pay.",
    "unknown_delivery": "That delivery choice is no longer offered. Choose another one, then pay.",
    "delivery_unavailable": "This shop's delivery prices need updating. Please contact the shop to order.",
    "invalid_discount_code": shop.BAD_CODE_MESSAGE,
    "order_too_small": "This total is too small to pay for online. Remove the discount code or add another item.",
}


def offering_unavailable_message(name: str) -> str:
    return f"{name[:60]} is not available right now."


def not_purchasable_message(name: str) -> str:
    return f"{name[:60]} cannot be paid for online (it has no fixed price). Please contact the shop to order it."


def choose_option_message(name: str) -> str:
    return (
        f"{name[:60]} comes in more than one option. Remove it from your cart, choose one in the "
        "shop, and try again."
    )


def out_of_stock_message(line_name: str) -> str:
    """Names the line, never how many are left. The renderer reads the name out of this sentence."""
    return f"{line_name} does not have enough in stock."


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
    """The buyer as stored: name, phone and email (Paystack's receipt goes there) required, note
    optional. The address is optional here and required later for delivery to a zone
    (`create_checkout`). Control characters are removed; the text is otherwise kept as typed (whoever
    shows it must render it as text)."""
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
        elif field in ("name", "phone", "email"):
            errors[field] = "required"
    phone = out.get("phone")
    if phone and "phone" not in errors:
        digits = sum(ch.isdigit() for ch in phone)
        if not _PHONE_CHARS.match(phone) or not 7 <= digits <= 15:
            errors["phone"] = "invalid"
    email = out.get("email")
    if email and "email" not in errors and not _EMAIL.match(email):
        errors["email"] = "invalid"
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
        raise _invalid("empty_cart", CHECKOUT_MESSAGES["empty_cart"])
    if len(raw) > MAX_LINES:
        raise _invalid("too_many_items", CHECKOUT_MESSAGES["too_many_items"])
    merged: dict[UUID, int] = {}
    currencies: set[str] = set()
    for line in raw:
        if not isinstance(line, dict):
            raise _invalid("unknown_offering", CHECKOUT_MESSAGES["unknown_offering"])
        try:
            offering_id = (
                UUID(str(line["offering_id"])) if isinstance(line.get("offering_id"), str) else None
            )
        except ValueError:
            offering_id = None
        if offering_id is None:
            raise _invalid("unknown_offering", CHECKOUT_MESSAGES["unknown_offering"])
        qty = line.get("qty")
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
            raise _invalid("invalid_quantity", CHECKOUT_MESSAGES["invalid_quantity"])
        merged[offering_id] = merged.get(offering_id, 0) + qty
        if merged[offering_id] > MAX_QTY:
            raise _invalid("invalid_quantity", CHECKOUT_MESSAGES["invalid_quantity"])
        sent = line.get("currency")
        if sent is not None:
            currencies.add(str(sent).strip().upper()[:8])
    if len(currencies) > 1:
        raise _invalid("mixed_currency", CHECKOUT_MESSAGES["mixed_currency"])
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

    An id is a combination of an item's options or an item without options. Another tenant's, a
    missing, removed, archived or hidden one all answer `unknown_offering` (the same body), so the
    response says nothing about what exists elsewhere."""
    settings_row = db.execute(
        select(TenantOfferingsSettings).where(TenantOfferingsSettings.tenant_id == tenant_id)
    ).scalar_one_or_none()
    catalogue_hidden = settings_row is not None and not settings_row.enabled
    ids = [oid for oid, _, _ in lines]
    # One statement, so a combination and its item are read as they were at the same moment.
    variants = {
        variant.id: (variant, item)
        for variant, item in db.execute(
            select(OfferingVariant, Offering)
            .join(Offering, Offering.id == OfferingVariant.offering_id)
            .where(
                OfferingVariant.tenant_id == tenant_id,
                Offering.tenant_id == tenant_id,
                OfferingVariant.id.in_(ids),
            )
        )
    }
    found = {
        o.id: o
        for o in db.execute(
            select(Offering).where(
                Offering.tenant_id == tenant_id,
                Offering.id.in_([i for i in ids if i not in variants]),
            )
        ).scalars()
    }
    # every combination of the items involved: their texts are part of the brand check
    siblings = load_variants(
        db,
        tenant_id,
        [item.id for _, item in variants.values()]
        + [item.id for item in found.values() if item.option_names is not None],
    )
    default = catalogue_currency(db, tenant_id)
    items: list[dict[str, Any]] = []
    currencies: set[str] = set()
    total = 0
    for oid, qty, sent_currency in lines:
        variant, offering = variants.get(oid, (None, found.get(oid)))
        if (
            catalogue_hidden
            or offering is None
            or offering.status != OfferingStatus.ACTIVE
            or offering.archived_at is not None
            or (variant is not None and offering.option_names is None)
            or _poses_as_brand(offering, tenant_id, siblings.get(offering.id))
        ):
            raise _invalid("unknown_offering", CHECKOUT_MESSAGES["unknown_offering"])
        if offering.availability not in _BUYABLE:
            raise _invalid("offering_unavailable", offering_unavailable_message(offering.name))
        if variant is None:
            if offering.option_names is not None:
                raise _invalid("not_purchasable", choose_option_message(offering.name))
            if (
                offering.price_mode != OfferingPriceMode.FIXED
                or offering.price is None
                or offering.price <= 0
            ):
                raise _invalid("not_purchasable", not_purchasable_message(offering.name))
            name, price = offering.name[:160], offering.price
        else:
            name = variant_label(offering.name, values_of(offering, variant))
            price = variant.price
            if variant.stock is not None and qty > variant.stock:
                raise _invalid("out_of_stock", out_of_stock_message(name))
        currency = offering_currency(db, offering, default).upper()
        currencies.add(currency)
        if sent_currency is not None and sent_currency != currency:
            raise _invalid("mixed_currency", CHECKOUT_MESSAGES["mixed_currency"])
        unit = int(price) * MINOR_PER_MAJOR
        line_total = unit * qty
        total += line_total
        items.append(
            {
                "offering_id": str(offering.id),
                **({"variant_id": str(variant.id)} if variant is not None else {}),
                "name": name,
                "qty": qty,
                "unit_amount_minor": unit,
                "line_amount_minor": line_total,
            }
        )
    if len(currencies) != 1:
        raise _invalid("mixed_currency", CHECKOUT_MESSAGES["mixed_currency"])
    (currency,) = currencies
    if currency not in payments.SUPPORTED_CURRENCIES:
        raise _invalid("currency_not_supported", CHECKOUT_MESSAGES["currency_not_supported"])
    if total <= 0 or total > MAX_ORDER_MINOR:
        raise _invalid("order_too_large", CHECKOUT_MESSAGES["order_too_large"])
    return items, currency, total


def parse_expected(raw: dict[str, Any]) -> tuple[int | None, str | None]:
    """`(expected_total_minor, expected_currency)`: what the buyer's page showed, both optional. They
    are only ever compared with the server's own pricing, never used to set it."""
    total = raw.get("expected_total_minor")
    currency = raw.get("expected_currency")
    errors: dict[str, str] = {}
    if "expected_total_minor" in raw and (type(total) is not int or total < 0):
        errors["expected_total_minor"] = "invalid"  # `type`, because True is an int to isinstance
    if "expected_currency" in raw and not (
        isinstance(currency, str) and _CURRENCY_CODE.fullmatch(currency)
    ):
        errors["expected_currency"] = "invalid"
    if errors:
        raise PublicApiError(
            422,
            "validation_failed",
            "Please check the highlighted fields.",
            details={"fields": errors},
        )
    return total, currency.upper() if currency else None


# --- creating a checkout -------------------------------------------------------------------------------


def next_check_delay(attempts: int) -> timedelta:
    """How long to leave an order alone after its `attempts`-th look: 1, 2, 5, 15, 30 minutes, then hourly."""
    index = max(attempts - 1, 0)
    minutes = BACKOFF_MINUTES[index] if index < len(BACKOFF_MINUTES) else BACKOFF_STEADY_MINUTES
    return timedelta(minutes=minutes)


def _lock_visitor(db: Session, site: Site, visitor_hash: str) -> None:
    """Serialise one visitor's checkouts on one site until the transaction ends (Postgres advisory lock;
    re-taking it in the same transaction is free)."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"site-checkout:{site.id}:{visitor_hash}"},
        )


def _replay(
    db: Session,
    site: Site,
    visitor_hash: str,
    idempotency_hash: str,
    lines: list,
    delivery: str | None,
    code: str | None,
    expected_total: int | None,
    expected_currency: str | None,
) -> dict[str, str] | None:
    """The answer to give again when this visitor already used this Idempotency-Key on this site in the
    last SITE_CHECKOUT_IDEMPOTENCY_HOURS: the same order's `{authorization_url, reference}`. None when the
    key is new (or its earlier order failed to start, so a retry is a fresh attempt).

    "The same" is the same items, delivery choice and code as SENT, and, where the retry says what total
    or currency it showed, the earlier order's. It is answered before anything is
    priced or counted, so a zone removed since, or a last code use taken (by this very order), does not
    turn a double click into a refusal."""
    _lock_visitor(db, site, visitor_hash)  # a double click's second request waits for the first
    since = datetime.now(UTC) - timedelta(hours=settings.SITE_CHECKOUT_IDEMPOTENCY_HOURS)
    earlier = db.execute(
        select(SiteOrder)
        .where(
            SiteOrder.site_id == site.id,
            SiteOrder.visitor_hash == visitor_hash,
            SiteOrder.idempotency_hash == idempotency_hash,
            SiteOrder.status != OrderStatus.FAILED,
            SiteOrder.created_at >= since,
        )
        .order_by(SiteOrder.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if earlier is None:
        return None
    sent = {str(offering_id): qty for offering_id, qty, _ in lines}
    # what was sent for a line is its combination where it has one
    kept = {str(i.get("variant_id") or i.get("offering_id")): i.get("qty") for i in earlier.items}
    if earlier.delivery_id is not None:
        same_delivery = delivery == earlier.delivery_id
    else:  # the shop had no choices to make then, so what was sent was ignored
        same_delivery = delivery is None or not shop.has_delivery(db, site.tenant_id)
    # a total the earlier order is not for: the buyer's page shows something else than it would charge
    same_total = (expected_total is None or expected_total == earlier.amount_minor) and (
        expected_currency is None or expected_currency == earlier.currency
    )
    if sent != kept or not same_delivery or code != earlier.discount_code or not same_total:
        raise PublicApiError(
            422,
            "idempotency_key_reused",
            CHECKOUT_MESSAGES["idempotency_key_reused"],
        )
    if not earlier.authorization_url:
        # the first request is still talking to Paystack (the order is committed before it does)
        raise PublicApiError(
            409,
            "checkout_in_progress",
            CHECKOUT_MESSAGES["checkout_in_progress"],
            headers={"Retry-After": "2"},
        )
    return {"authorization_url": earlier.authorization_url, "reference": earlier.reference}


def _enforce_caps(db: Session, site: Site, visitor_hash: str) -> None:
    """Bound the unpaid orders junk can leave open. Counted in the database, never in Redis, so the bound
    holds while Redis is down (the rate limiters fail open). Two layers, neither of which closes the shop:

    * one visitor may hold SITE_CHECKOUT_MAX_PENDING_PER_VISITOR unpaid orders from the last hour;
    * past a high shop-wide backstop, only visitors already holding SITE_CHECKOUT_BACKSTOP_VISITOR_CAP
      are refused, so everyone else can still buy.

    Runs under an advisory lock on (site, visitor): two simultaneous checkouts from one visitor cannot
    both pass the count and then both insert.
    """
    _lock_visitor(db, site, visitor_hash)
    since = datetime.now(UTC) - CAP_WINDOW
    open_orders = (
        SiteOrder.site_id == site.id,
        SiteOrder.status == OrderStatus.PENDING,
        SiteOrder.created_at >= since,
    )
    mine = db.execute(
        select(func.count())
        .select_from(SiteOrder)
        .where(*open_orders, SiteOrder.visitor_hash == visitor_hash)
    ).scalar_one()
    refuse = mine >= settings.SITE_CHECKOUT_MAX_PENDING_PER_VISITOR
    if not refuse and mine >= settings.SITE_CHECKOUT_BACKSTOP_VISITOR_CAP:
        shop = db.execute(
            select(func.count()).select_from(SiteOrder).where(*open_orders)
        ).scalar_one()
        refuse = shop >= settings.SITE_CHECKOUT_BACKSTOP_PENDING_PER_HOUR
    if refuse:
        raise PublicApiError(
            429,
            "checkout_busy",
            CHECKOUT_MESSAGES["checkout_busy"],
            headers={"Retry-After": "600"},
        )


def _usable_code(
    db: Session,
    tenant_id: UUID,
    code: str,
    *,
    currency: str,
    visitor_hash: str,
    lock: bool = False,
) -> SiteDiscountCode:
    row = shop.usable_code(
        db, tenant_id, code, currency=currency, visitor_hash=visitor_hash, lock=lock
    )
    if row is None:
        raise _invalid("invalid_discount_code", CHECKOUT_MESSAGES["invalid_discount_code"])
    return row


def _chosen_delivery(
    db: Session, tenant_id: UUID, currency: str, sent: str | None
) -> shop.Delivery:
    """The delivery a new order is for. A shop with no zones and no pickup ignores what was sent; one
    whose only choices are priced in another currency takes no order."""
    choices = shop.delivery_choices(db, tenant_id, currency)
    if choices.unavailable:
        raise _invalid("delivery_unavailable", CHECKOUT_MESSAGES["delivery_unavailable"], 409)
    if not choices.zones and not choices.pickup_enabled:
        return shop.NO_DELIVERY
    if sent is None:
        raise _invalid("delivery_required", CHECKOUT_MESSAGES["delivery_required"])
    delivery = shop.find_delivery(choices, sent)
    if delivery is None:
        raise _invalid("unknown_delivery", CHECKOUT_MESSAGES["unknown_delivery"])
    return delivery


def _require_address(delivery: shop.Delivery, buyer: dict[str, str]) -> None:
    """Delivery to a zone needs somewhere to go; pickup, and a shop with no delivery choices, do not."""
    if delivery.id not in (None, shop.PICKUP) and not buyer.get("address"):
        raise PublicApiError(
            422,
            "validation_failed",
            "Please check the highlighted fields.",
            details={"fields": {"address": "required"}},
        )


def quote_checkout(
    db: Session, site: Site, raw: dict[str, Any], visitor_hash: str
) -> dict[str, Any]:
    """What a checkout of `raw` would charge this visitor, for the page to show. Stores nothing and holds no code
    use. A cart is refused as at checkout; a delivery choice or a code that does not apply is not an
    error here: the quote leaves it out (and says so for the code)."""
    lines = parse_cart(raw.get("items"))
    items, currency, items_minor = price_cart(db, site.tenant_id, lines)
    choices = shop.delivery_choices(db, site.tenant_id, currency)
    sent = shop.sent_delivery(raw.get("delivery"))
    found = shop.find_delivery(choices, sent) if sent else None
    delivery = found or shop.NO_DELIVERY
    typed = shop.sent_code(raw.get("discount_code"))
    code = None
    if typed is not None:
        code = shop.usable_code(
            db, site.tenant_id, typed, currency=currency, visitor_hash=visitor_hash
        )
    discount = shop.discount_for(code.kind, code.value, items_minor) if code else 0
    total = items_minor - discount + delivery.fee_minor
    if total > MAX_ORDER_MINOR:  # as at checkout: never show a total that Pay would refuse
        raise _invalid("order_too_large", CHECKOUT_MESSAGES["order_too_large"])
    return {
        "currency": currency,
        "items_minor": items_minor,
        "discount_minor": discount,
        "delivery_minor": delivery.fee_minor,
        "total_minor": total,
        "lines": [
            {k: i[k] for k in ("name", "qty", "unit_amount_minor", "line_amount_minor")}
            for i in items
        ],
        "delivery_options": choices.zones,
        "pickup_enabled": choices.pickup_enabled,
        "delivery_unavailable": choices.unavailable,  # checkout would answer 409
        "delivery": delivery.id,
        "discount": code.code if code else None,
        "discount_error": shop.BAD_CODE_MESSAGE if typed is not None and code is None else None,
    }


def create_checkout(
    db: Session,
    site: Site,
    host: str,
    raw: dict[str, Any],
    visitor_hash: str,
    idempotency_hash: str | None = None,
    account_email: str | None = None,
) -> tuple[dict[str, str], bool]:
    """Price the cart, store the order, start the Paystack payment. Returns what the buyer needs:
    `({authorization_url, reference}, replayed)`. Nothing is stored for a refused cart, delivery choice,
    missing address or code, nor (409
    `price_changed`) when a new order would not be for the total or currency the buyer was shown. With an
    `idempotency_hash` the same key from the same visitor returns the first order again (`replayed`). `host` is the (already
    verified) site host the buyer is on: Paystack sends them back to it. `account_email` is the address of
    a signed-in buyer (`buyer_signin.checkout_email`) and replaces whatever the body says."""
    keys = payments.get_settings(db, site.tenant_id)
    if keys is None:
        raise PublicApiError(
            409, "payments_not_configured", CHECKOUT_MESSAGES["payments_not_configured"]
        )
    if keys.mode == PaymentMode.TEST and settings.ENVIRONMENT == "production":
        # test keys on a published site in production would hand buyers a checkout that takes no money
        raise PublicApiError(409, "payments_test_mode", CHECKOUT_MESSAGES["payments_test_mode"])
    lines = parse_cart(raw.get("items"))
    sent_buyer = raw.get("buyer")
    if account_email is not None and isinstance(sent_buyer, dict):
        sent_buyer = {**sent_buyer, "email": account_email}
    buyer = clean_buyer(sent_buyer)
    expected_total, expected_currency = parse_expected(raw)
    delivery_sent = shop.sent_delivery(raw.get("delivery"))
    code_sent = shop.sent_code(raw.get("discount_code"))
    if idempotency_hash:
        replay = _replay(
            db,
            site,
            visitor_hash,
            idempotency_hash,
            lines,
            delivery_sent,
            code_sent,
            expected_total,
            expected_currency,
        )
        if replay is not None:
            return replay, True
    items, currency, items_minor = price_cart(db, site.tenant_id, lines)
    delivery = _chosen_delivery(db, site.tenant_id, currency, delivery_sent)
    _require_address(delivery, buyer)
    code = None
    if code_sent is not None:
        code = _usable_code(
            db, site.tenant_id, code_sent, currency=currency, visitor_hash=visitor_hash
        )
    discount_minor = shop.discount_for(code.kind, code.value, items_minor) if code else 0
    amount_minor = items_minor - discount_minor + delivery.fee_minor
    if amount_minor <= 0:
        raise _invalid("order_too_small", CHECKOUT_MESSAGES["order_too_small"])
    if amount_minor > MAX_ORDER_MINOR:
        raise _invalid("order_too_large", CHECKOUT_MESSAGES["order_too_large"])
    if (expected_total is not None and expected_total != amount_minor) or (
        expected_currency is not None and expected_currency != currency
    ):
        raise _invalid("price_changed", CHECKOUT_MESSAGES["price_changed"], 409)
    _enforce_caps(db, site, visitor_hash)
    if code is not None:
        # Looked at again under the code's row lock, which is kept until the order below (the new
        # hold) is committed: two buyers cannot take the last use. Taken after the visitor's lock, so
        # one visitor's two requests cannot wait on each other.
        code = _usable_code(
            db,
            site.tenant_id,
            code.code,
            currency=currency,
            visitor_hash=visitor_hash,
            lock=True,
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
        discount_code_id=code.id if code else None,
        discount_code=code.code if code else None,
        discount_minor=discount_minor,
        delivery_id=delivery.id,
        delivery_name=delivery.name,
        delivery_fee_minor=delivery.fee_minor,
        buyer=buyer,
        buyer_email_hash=buyer_keys.order_hash(site.id, buyer["email"]),
        items=items,
        visitor_hash=visitor_hash,
        key_fingerprint=payments.key_fingerprint(keys.secret_key),
        idempotency_hash=idempotency_hash,
        next_check_at=datetime.now(UTC) + next_check_delay(1),
    )
    db.add(order)
    db.commit()  # the order exists before Paystack hears of it, so a crash cannot lose a payment

    try:
        url = payments.initialize_transaction(
            keys.secret_key,
            reference=reference,
            amount_minor=amount_minor,
            currency=currency,
            email=buyer["email"],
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
                503, "payments_unavailable", CHECKOUT_MESSAGES["payments_unavailable"]
            ) from None
        # `refused`: Paystack understood the order and said no (a total under its minimum, a currency the
        # shop's account does not take): trying again cannot help. Anything else: it could not be reached.
        refused = exc.kind == "refused"
        raise PublicApiError(
            502,
            "payment_provider_error",
            CHECKOUT_MESSAGES[
                "payment_provider_refused" if refused else "payment_provider_unreachable"
            ],
            details={"reason": "refused" if refused else "unreachable"},
        ) from None
    if len(url) <= 500:
        order.authorization_url = url  # kept so an idempotent retry gets the same payment link back
        db.commit()
    return {"authorization_url": url, "reference": reference}, False


def checkout_config(db: Session, site: Site) -> dict[str, Any]:
    """What the renderer needs to decide whether to show a cart:
    `{enabled, currency, mode_ok, checkout_url}`.

    `enabled` = the tenant saved Paystack keys AND those keys may take payments here (live keys, or not
    production) AND the shop's currency is one checkout can charge. Nothing about the keys is returned,
    not even their mode: `mode_ok` equals `enabled`, so "no keys" and "test keys in production" look the
    same from outside."""
    keys = payments.get_settings(db, site.tenant_id)
    usable = keys is not None and not (
        keys.mode == PaymentMode.TEST and settings.ENVIRONMENT == "production"
    )
    currency = catalogue_currency(db, site.tenant_id) if usable else None
    if currency is not None and currency not in payments.SUPPORTED_CURRENCIES:
        usable, currency = False, None
    host = checkout_host(db, site) if usable else None
    return {
        "enabled": usable,
        "currency": currency,
        "mode_ok": usable,
        "checkout_url": f"https://{host}/_luran/checkout" if host else None,
    }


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
            description=("[TEST] " if order.mode == PaymentMode.TEST else "")
            + {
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
    once, a discount code's use is counted once and the owner hears about a payment once.
    """
    now = now or datetime.now(UTC)
    if order.status in (OrderStatus.PAID, OrderStatus.MISMATCH):
        return order  # settled: nothing a later call could add
    keys = db.get(SitePaymentSettings, order.tenant_id)
    # An order can only be checked with the key it was started with: if the tenant removed or swapped
    # their keys since, Paystack would answer "not found" and we would wrongly expire a real sale.
    stop: str | None = None
    if keys is None:
        stop = "keys_removed"
    elif (
        order.key_fingerprint and payments.key_fingerprint(keys.secret_key) != order.key_fingerprint
    ):
        stop = "key_changed"
    result: dict[str, Any] | None = None
    failed = False
    if stop is None:
        try:
            result = payments.verify_transaction(keys.secret_key, order.reference)
        except PaystackError as exc:
            if exc.kind != "not_found":  # not_found: the buyer has not reached Paystack yet
                failed = True
                logger.warning("site order {} verify did not complete ({})", order.id, exc.kind)

    locked = _locked(db, order)
    locked.last_checked_at = now
    locked.verify_attempts = (locked.verify_attempts or 0) + 1
    locked.check_failed = failed
    locked.next_check_at = now + next_check_delay(locked.verify_attempts)
    if stop is not None and locked.status == OrderStatus.PENDING:
        locked.status_note = stop  # the poller leaves it alone; the owner sees why
    transitioned: str | None = None
    details: dict[str, Any] = {}
    if result is not None and locked.status not in (OrderStatus.PAID, OrderStatus.MISMATCH):
        if result["status"] == "success":
            charged, requested = result["amount"], result.get("requested_amount")
            # `requested_amount` is the price when Paystack reports it (the charge then includes any fee
            # passed on to the customer); otherwise the charge itself must equal the price.
            price = requested if requested is not None else charged
            if result["currency"] != locked.currency:
                locked.status, locked.status_note = OrderStatus.MISMATCH, "currency_mismatch"
                transitioned, details = "mismatch", {"reason": "currency_mismatch"}
            elif price != locked.amount_minor or charged < locked.amount_minor:
                locked.status, locked.status_note = OrderStatus.MISMATCH, "amount_mismatch"
                transitioned = "mismatch"
                details = {"reason": "amount_mismatch", "received_amount_minor": charged}
            else:
                # Every column of the order in one update: a second update of the row in this
                # transaction would re-check its foreign key to `sites` and wait on a site delete.
                locked.oversold = option_stock.take(db, locked.tenant_id, locked.items)
                locked.status, locked.status_note = OrderStatus.PAID, None
                locked.stage, locked.stage_updated_at = OrderStage.RECEIVED, now
                if locked.paid_at is None:
                    locked.paid_at = now
                transitioned = "paid"
                order_emails.queue(db, locked, EmailKind.PAID_BUYER, EmailKind.PAID_OWNER)
                if locked.discount_code_id is not None:
                    # under the order's lock, in the same commit; a late payment counts too
                    shop.count_use(db, locked.discount_code_id)
                if charged != locked.amount_minor:
                    details = {"charged_amount_minor": charged}  # the customer also paid a fee
                if locked.oversold:
                    details = {**details, "oversold": True}
        elif result["status"] in ("failed", "reversed") and locked.status == OrderStatus.PENDING:
            locked.status, locked.status_note = OrderStatus.FAILED, result["status"]
    db.commit()
    if transitioned:
        _notify_owner(db, locked, transitioned, **details)
    return locked


def buyer_view(order: SiteOrder) -> dict[str, Any]:
    """What the buyer's return page may see: the order's state and what was bought. No buyer field at
    all: the reference is the only key, and it is printed in emails that get forwarded."""
    return {
        "reference": order.reference,
        "status": order.status.value,
        "currency": order.currency,
        "amount_minor": order.amount_minor,
        "discount_minor": order.discount_minor,
        "delivery_name": order.delivery_name,
        "delivery_fee_minor": order.delivery_fee_minor,
        "items": [
            {
                "name": i["name"],
                "qty": i["qty"],
                "unit_amount_minor": i["unit_amount_minor"],
                "line_amount_minor": i["line_amount_minor"],
            }
            for i in order.items
        ],
        "created_at": _aware(order.created_at).isoformat(),
        "paid_at": _aware(order.paid_at).isoformat() if order.paid_at else None,
    }


def tracking_view(order: SiteOrder) -> dict[str, Any]:
    """What the tracking page may see: where the order is and what was bought. No buyer field at all:
    an order email gets forwarded, and its link with it."""
    stage, since = stage_of(order)
    seen = buyer_view(order)
    del seen["created_at"]
    return {
        **seen,
        "stage": stage.value if stage else None,
        "stage_updated_at": since.isoformat() if since else None,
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
    db: Session,
    *,
    now: datetime | None = None,
    batch: int = POLL_BATCH,
    per_tenant: int = POLL_TENANT_QUOTA,
) -> dict[str, int]:
    """One poll: re-verify the pending orders that are due, then expire the ones past the TTL that are
    still unpaid. Bounded per run, and fair: no tenant gets more than `per_tenant` looks per run and the
    run takes one order per tenant before a second from any (so a noisy shop cannot starve the others).
    An order is looked at on a backoff (1, 2, 5, 15, 30 minutes, then hourly), so junk costs the tenant's
    Paystack account almost nothing. An order whose last look failed is never expired: an outage must not
    cost a seller a sale. Orders flagged `key_changed` / `keys_removed` are left alone."""
    now = now or datetime.now(UTC)
    ttl = timedelta(hours=settings.SITE_CHECKOUT_PENDING_TTL_HOURS)
    stats = {"checked": 0, "paid": 0, "expired": 0}

    due = (
        SiteOrder.status == OrderStatus.PENDING,
        or_(SiteOrder.status_note.is_(None), SiteOrder.status_note.notin_(STOP_NOTES)),
        or_(SiteOrder.next_check_at.is_(None), SiteOrder.next_check_at <= now),
    )
    ranked = (
        select(
            SiteOrder.id.label("id"),
            func.row_number()
            .over(
                partition_by=SiteOrder.tenant_id,
                order_by=(SiteOrder.next_check_at.asc().nullsfirst(), SiteOrder.created_at),
            )
            .label("rank"),
        )
        .where(*due)
        .subquery()
    )
    rows = (
        db.execute(
            select(SiteOrder)
            .join(ranked, ranked.c.id == SiteOrder.id)
            .where(ranked.c.rank <= per_tenant)
            .order_by(
                ranked.c.rank, SiteOrder.next_check_at.asc().nullsfirst(), SiteOrder.created_at
            )
            .limit(batch)
        )
        .scalars()
        .all()
    )
    for order in rows:
        stats["checked"] += 1
        settled = verify_order(db, order, now=now)  # a payment that arrived late still counts
        if settled.status == OrderStatus.PAID:
            stats["paid"] += 1
            continue
        if (
            settled.status == OrderStatus.PENDING
            and settled.status_note is None
            and not settled.check_failed
            and _aware(settled.created_at) <= now - ttl
        ):
            locked = _locked(db, settled)
            if locked.status == OrderStatus.PENDING:
                locked.status, locked.status_note = OrderStatus.EXPIRED, "unpaid_after_ttl"
                stats["expired"] += 1
            db.commit()
    return stats


# --- what a site delete would destroy ------------------------------------------------------------------


def holds_money(db: Session, site_id: UUID, *, now: datetime | None = None) -> bool:
    """Whether this site has a live order that took money or may still take it. Deleting the site
    would delete the order (the foreign key cascades), so the delete must be refused.

    Written as a list of the orders that are dead, so anything else (including a status or note added
    later) counts. Dead means: a test order (no money moves); `failed` because Paystack never started
    it (the buyer got no payment link); or quiet for UNPAID_ORDER_HOLD and either `expired`, declined,
    or `pending` with the poller no longer checking it (STOP_NOTES). `paid`, `mismatch`, `reversed`
    and a `pending` order still being checked never die.

    "Quiet" counts from the last look (`last_checked_at`, else `created_at`): the poller's final check,
    or the buyer coming back to the return page, is the latest sign that money could have moved.

    Locks the site's order rows until the caller's transaction ends, so a verify cannot turn a dead
    order into a paid one between this answer and the delete. The caller already holds the site row,
    which stops new orders. Nothing takes these two the other way round: a verify locks one order and
    never the site.
    """
    db.execute(
        select(SiteOrder.id)
        .where(SiteOrder.site_id == site_id)
        .order_by(SiteOrder.id)
        .with_for_update()
    ).all()
    now = now or datetime.now(UTC)
    quiet = (
        func.coalesce(SiteOrder.last_checked_at, SiteOrder.created_at) <= now - UNPAID_ORDER_HOLD
    )
    note = func.coalesce(SiteOrder.status_note, "")
    never_started = and_(SiteOrder.status == OrderStatus.FAILED, note.in_(NEVER_STARTED_NOTES))
    given_up = or_(
        SiteOrder.status == OrderStatus.EXPIRED,
        and_(SiteOrder.status == OrderStatus.FAILED, note == "failed"),
        and_(SiteOrder.status == OrderStatus.PENDING, note.in_(STOP_NOTES)),
    )
    dead = or_(never_started, and_(quiet, given_up))
    return db.execute(
        select(
            exists().where(SiteOrder.site_id == site_id, SiteOrder.mode == PaymentMode.LIVE, ~dead)
        )
    ).scalar_one()


# --- fulfilment ----------------------------------------------------------------------------------------

# Forward only; a stage may be skipped (pickup never ships). `cancelled` ends any stage before delivery.
_STAGE_RANK = {
    OrderStage.RECEIVED: 0,
    OrderStage.PACKED: 1,
    OrderStage.SHIPPED: 2,
    OrderStage.DELIVERED: 3,
    OrderStage.CANCELLED: 4,
}
_CLOSED = (OrderStage.DELIVERED, OrderStage.CANCELLED)


def stage_of(order: SiteOrder) -> tuple[OrderStage | None, datetime | None]:
    """`(stage, since)` of an order: `(None, None)` unless it is paid."""
    if order.status != OrderStatus.PAID:
        return None, None
    if order.stage is None:  # marked paid by a container that did not know about stages yet
        return OrderStage.RECEIVED, _aware(order.paid_at) if order.paid_at else None
    since = order.stage_updated_at
    return order.stage, _aware(since) if since else None


def set_stage(
    db: Session, tenant_id: UUID, order_id: UUID, stage: OrderStage
) -> tuple[SiteOrder, OrderStage | None]:
    """Move a paid order to `stage` and queue its email. Returns `(order, the stage it left)`, the
    second None when it was already there (nothing is queued). Decided under the order's row lock, so
    two people acting at once cannot both move it."""
    order = db.execute(
        select(SiteOrder)
        .where(SiteOrder.tenant_id == tenant_id, SiteOrder.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    refusal: tuple[int, str, str] | None = None
    current: OrderStage | None = None
    if order is None:
        refusal = (404, "order_not_found", "Order not found")
    elif order.status != OrderStatus.PAID:
        refusal = (409, "order_not_paid", "Only a paid order can be moved.")
    else:
        current, _ = stage_of(order)
        if stage != current and current in _CLOSED:
            refusal = (
                409,
                "order_closed",
                "This order is delivered or cancelled. It cannot change.",
            )
        elif _STAGE_RANK[stage] < _STAGE_RANK[current]:
            refusal = (409, "stage_not_forward", "An order can only move forward.")
    if refusal is not None or stage == current:
        db.commit()  # nothing changed: this only lets go of the row lock before answering
        if refusal is not None:
            raise SiteError(*refusal)
        return order, None
    order.stage, order.stage_updated_at = stage, datetime.now(UTC)
    order_emails.queue(db, order, EmailKind(stage.value))
    db.commit()
    return order, current


# --- the owner's view ---------------------------------------------------------------------------------


def order_dict(order: SiteOrder) -> dict[str, Any]:
    stage, since = stage_of(order)
    return {
        "id": str(order.id),
        "site_id": str(order.site_id),
        "reference": order.reference,
        "status": order.status.value,
        "status_note": order.status_note,
        "mode": order.mode.value,
        "currency": order.currency,
        "amount_minor": order.amount_minor,
        "discount_code": order.discount_code,
        "discount_minor": order.discount_minor,
        "delivery_name": order.delivery_name,
        "delivery_fee_minor": order.delivery_fee_minor,
        "buyer": order.buyer,
        "items": order.items,
        "oversold": order.oversold,
        "created_at": _aware(order.created_at).isoformat(),
        "paid_at": _aware(order.paid_at).isoformat() if order.paid_at else None,
        "stage": stage.value if stage else None,
        "stage_updated_at": since.isoformat() if since else None,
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
    "discount_code",
    "discount",
    "delivery_name",
    "delivery_fee",
    "stage",
    "oversold",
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
        stage, _ = stage_of(order)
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
        cells.append(_csv_cell(buyer.get("phone")))
        cells += [_csv_cell(buyer.get(k)) for k in ("email", "address", "note")]
        cells += [
            _csv_cell(v)
            for v in (
                order.discount_code,
                money(order.discount_minor),
                order.delivery_name,
                money(order.delivery_fee_minor),
                stage.value if stage else "",
                "yes" if order.oversold else "",
            )
        ]
        writer.writerow(cells)
        yield buffer.getvalue()
