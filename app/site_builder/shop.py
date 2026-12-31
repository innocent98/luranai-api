"""Site shop: delivery zones, pickup and discount codes, for the owner and for the checkout.

Money rules (the Opus review starts here):

* Integer minor units only. A percentage rounds DOWN to a whole minor unit, a fixed discount is capped
  at the items, and neither ever touches the delivery fee.
* Every lookup is by the site's own tenant: another tenant's zone id or code never applies.
* Amounts an owner typed carry the currency they were typed in. After the catalogue changes currency,
  a fixed code is a bad code and the zones are not offered (never offered as free) until they are
  saved again. A percentage and pickup have no currency.
* A code's uses are `used_count` (paid orders) plus its HOLDS: orders made in the last 24 hours that
  could still be paid, which is pending, expired AND declined (a later verify can turn each of those
  paid), but not one Paystack never started. One visitor may hold `visitor_hold_limit` of them per
  code (2, or a tenth of a large code's uses), so one person cannot sit on every use. All of it is read under the code's row lock before an
  order is stored, so two buyers cannot take the last use. `count_use` moves `used_count`; only `orders.verify_order` calls it, inside the order's own locked
  step. **The order is always locked before the code.**
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session

from app.db.models.site_commerce import (
    NEVER_STARTED_NOTES,
    DiscountKind,
    OrderStatus,
    SiteDiscountCode,
    SiteOrder,
    SiteShopSettings,
)
from app.site_builder.collections import _CONTROL
from app.site_builder.errors import SiteError
from app.site_builder.payments import MAX_ORDER_MINOR

PICKUP = "pickup"  # the delivery choice that is not a zone
PICKUP_NAME = "Pickup"
MAX_ZONES = 20
MAX_ZONE_NAME = 60
MAX_CODES = 100
MAX_USES = 100_000
MAX_PERCENT = 90
HOLD_WINDOW = timedelta(hours=24)
MIN_HOLDS_PER_VISITOR = 2  # unpaid orders with one code, within HOLD_WINDOW; see visitor_hold_limit
MAX_HOLDS_PER_VISITOR = 20
# One message for unknown, inactive, ended and used up: a guesser learns nothing from the difference.
BAD_CODE_MESSAGE = "That code is not valid or has ended."
# What a buyer sent that cannot be a zone id or a code. It equals neither.
UNUSABLE = "?"
_CODE = re.compile(r"[A-Za-z0-9-]{3,24}")


def _invalid(message: str) -> SiteError:
    return SiteError(422, "invalid_request", message)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _lock_tenant(db: Session, tenant_id: UUID, what: str) -> None:
    """Serialise one tenant's writes of `what` until the transaction ends (Postgres advisory lock)."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{what}:{tenant_id}"},
        )


# --- delivery ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Delivery:
    """A delivery choice as an order keeps it."""

    id: str | None
    name: str | None
    fee_minor: int


NO_DELIVERY = Delivery(None, None, 0)


def get_shop(db: Session, tenant_id: UUID) -> SiteShopSettings | None:
    return db.execute(
        select(SiteShopSettings)
        .where(SiteShopSettings.tenant_id == tenant_id)
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()


@dataclass(frozen=True)
class Choices:
    """What a buyer may choose between."""

    zones: list[dict[str, Any]]
    pickup_enabled: bool
    # the shop has zones, all priced in another currency, and no pickup: nothing can be ordered
    unavailable: bool = False


def _zones(row: SiteShopSettings | None) -> list[dict[str, Any]]:
    return [
        {"id": z["id"], "name": z["name"], "fee_minor": z["fee_minor"]}
        for z in (row.delivery_zones if row else [])
    ]


def delivery_choices(db: Session, tenant_id: UUID, currency: str) -> Choices:
    """The shop's choices for an order in `currency`."""
    row = get_shop(db, tenant_id)
    if row is None:
        return Choices([], False)
    zones = _zones(row)
    if zones and row.currency != currency:
        return Choices([], row.pickup_enabled, unavailable=not row.pickup_enabled)
    return Choices(zones, row.pickup_enabled)


def has_delivery(db: Session, tenant_id: UUID) -> bool:
    """Whether the shop has any zone or pickup set up, in whatever currency."""
    row = get_shop(db, tenant_id)
    return row is not None and bool(row.delivery_zones or row.pickup_enabled)


def sent_delivery(raw: Any) -> str | None:
    """A buyer's `delivery` field: None when nothing was chosen."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return UNUSABLE
    return raw.strip() or None


def find_delivery(choices: Choices, sent: str) -> Delivery | None:
    """The choice `sent` names among this shop's own, or None."""
    if sent == PICKUP:
        return Delivery(PICKUP, PICKUP_NAME, 0) if choices.pickup_enabled else None
    for zone in choices.zones:
        if zone["id"] == sent:
            return Delivery(zone["id"], zone["name"], zone["fee_minor"])
    return None


def shop_dict(db: Session, tenant_id: UUID, currency: str) -> dict[str, Any]:
    """The owner's view: every saved zone, with the currency they were saved in (None without zones),
    beside the catalogue's `currency`."""
    row = get_shop(db, tenant_id)
    zones = _zones(row)
    return {
        "delivery_zones": zones,
        "pickup_enabled": row is not None and row.pickup_enabled,
        "currency": currency,
        "zones_currency": row.currency if zones else None,
    }


def save_shop(
    db: Session,
    tenant_id: UUID,
    zones: list[dict[str, Any]],
    pickup_enabled: bool,
    *,
    currency: str,
) -> SiteShopSettings:
    """Replace the tenant's zones, whose fees are in `currency`. A zone sent with its id keeps it; one
    sent without is new. An id the shop does not have (another tenant's, or one already removed) is
    refused. The caller commits."""
    if len(zones) > MAX_ZONES:
        raise _invalid(f"A shop can have at most {MAX_ZONES} delivery zones.")
    _lock_tenant(db, tenant_id, "site-shop-settings")
    row = get_shop(db, tenant_id)
    known = {z["id"] for z in row.delivery_zones} if row else set()
    kept: list[dict[str, Any]] = []
    ids: set[str] = set()
    names: set[str] = set()
    for zone in zones:
        name = _CONTROL.sub("", zone["name"]).strip()
        if not 1 <= len(name) <= MAX_ZONE_NAME:
            raise _invalid(f"Each delivery zone needs a name of 1 to {MAX_ZONE_NAME} characters.")
        if name.casefold() in names:
            raise _invalid("Each delivery zone needs a different name.")
        fee = zone["fee_minor"]
        if not 0 <= fee <= MAX_ORDER_MINOR:
            raise _invalid("A delivery fee must be zero or more, and not absurdly large.")
        ident = zone.get("id")
        if ident is None:
            ident = str(uuid.uuid4())
        elif ident not in known or ident in ids:
            raise _invalid("One of the delivery zones has changed. Reload the page and try again.")
        ids.add(ident)
        names.add(name.casefold())
        kept.append({"id": ident, "name": name, "fee_minor": fee})
    if row is None:
        row = SiteShopSettings(tenant_id=tenant_id)
        db.add(row)
    row.delivery_zones = kept
    row.currency = currency
    row.pickup_enabled = pickup_enabled
    db.flush()
    return row


# --- discount codes: the checkout ----------------------------------------------------------------------


def sent_code(raw: Any) -> str | None:
    """A buyer's `discount_code` field, upper-cased: None when empty."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return UNUSABLE
    typed = raw.strip()
    if not typed:
        return None
    return typed.upper() if _CODE.fullmatch(typed) else UNUSABLE


def _holds(db: Session, code_id: UUID, visitor_hash: str, now: datetime) -> tuple[int, int]:
    """`(everybody's, this visitor's)` holds on a code. Paid orders are not holds (they are in
    `used_count`); nor are mismatched ones."""
    could_still_be_paid = or_(
        SiteOrder.status.in_((OrderStatus.PENDING, OrderStatus.EXPIRED)),
        and_(
            SiteOrder.status == OrderStatus.FAILED,
            func.coalesce(SiteOrder.status_note, "").notin_(NEVER_STARTED_NOTES),
        ),
    )
    total, mine = db.execute(
        select(func.count(), func.count().filter(SiteOrder.visitor_hash == visitor_hash))
        .select_from(SiteOrder)
        .where(
            SiteOrder.discount_code_id == code_id,
            SiteOrder.created_at >= now - HOLD_WINDOW,
            could_still_be_paid,
        )
    ).one()
    return total, mine


def visitor_hold_limit(uses_left: int) -> int:
    """Many buyers can share one address (carrier NAT), so one address may hold a tenth of the uses
    left, within fixed bounds: it can neither tie up what remains nor hundreds of a large code."""
    return min(MAX_HOLDS_PER_VISITOR, max(MIN_HOLDS_PER_VISITOR, uses_left // 10))


def usable_code(
    db: Session,
    tenant_id: UUID,
    code: str,
    *,
    currency: str,
    visitor_hash: str,
    lock: bool = False,
) -> SiteDiscountCode | None:
    """The tenant's `code` if a new order in `currency` by this visitor may use it now, else None.

    With `lock` the code row stays locked until the transaction ends: the caller stores its order (the
    new hold) before anybody else can count. The holds are counted AFTER the lock is held, so they
    include every order the previous holder stored."""
    if code == UNUSABLE:
        return None
    stmt = select(SiteDiscountCode).where(
        SiteDiscountCode.tenant_id == tenant_id, SiteDiscountCode.code == code
    )
    if lock:
        stmt = stmt.with_for_update()
    row = db.execute(stmt.execution_options(populate_existing=True)).scalar_one_or_none()
    now = datetime.now(UTC)
    if row is None or not row.active or _aware(row.ends_at) <= now:
        return None
    if row.kind == DiscountKind.FIXED and row.currency != currency:
        return None
    total, mine = _holds(db, row.id, visitor_hash, now)
    if row.used_count + total >= row.max_uses or mine >= visitor_hold_limit(
        row.max_uses - row.used_count
    ):
        return None
    return row


def discount_for(kind: DiscountKind | str, value: int, items_minor: int) -> int:
    if kind == DiscountKind.PERCENT:
        return items_minor * value // 100
    return min(value, items_minor)


def count_use(db: Session, code_id: UUID) -> None:
    """One paid order used this code. Call with the order row already locked and only on its move to
    paid; the caller commits both together."""
    row = db.execute(
        select(SiteDiscountCode)
        .where(SiteDiscountCode.id == code_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if row is not None:
        row.used_count += 1


# --- discount codes: the owner -------------------------------------------------------------------------


def code_dict(row: SiteDiscountCode) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "code": row.code,
        "kind": row.kind.value,
        "value": row.value,
        "currency": row.currency,
        "ends_at": _aware(row.ends_at).isoformat(),
        "max_uses": row.max_uses,
        "used_count": row.used_count,
        "active": row.active,
        "created_at": _aware(row.created_at).isoformat(),
    }


def list_codes(db: Session, tenant_id: UUID) -> list[SiteDiscountCode]:
    """Newest first. At most MAX_CODES exist, so there is no paging."""
    return list(
        db.execute(
            select(SiteDiscountCode)
            .where(SiteDiscountCode.tenant_id == tenant_id)
            .order_by(SiteDiscountCode.created_at.desc(), SiteDiscountCode.id.desc())
        ).scalars()
    )


def _check_limits(*, ends_at: datetime | None, max_uses: int | None) -> None:
    # past year 9998 a time zone can push the value beyond what can be read back
    if ends_at is not None and not 2000 <= ends_at.year <= 9998:
        raise _invalid("Choose a real end date.")
    if max_uses is not None and not 1 <= max_uses <= MAX_USES:
        raise _invalid(f"The number of uses must be from 1 to {MAX_USES}.")


def create_code(
    db: Session,
    tenant_id: UUID,
    *,
    code: str,
    kind: str,
    value: int,
    currency: str,
    ends_at: datetime,
    max_uses: int,
    active: bool,
) -> SiteDiscountCode:
    """The caller commits."""
    typed = code.strip()
    if not _CODE.fullmatch(typed):
        raise _invalid("A code is 3 to 24 letters, numbers or dashes.")
    kind = DiscountKind(kind)
    if kind == DiscountKind.PERCENT and not 1 <= value <= MAX_PERCENT:
        raise _invalid(f"A percentage must be from 1 to {MAX_PERCENT}.")
    if kind == DiscountKind.FIXED and not 1 <= value <= MAX_ORDER_MINOR:
        raise _invalid("A fixed discount must be more than zero, and not absurdly large.")
    _check_limits(ends_at=ends_at, max_uses=max_uses)
    _lock_tenant(db, tenant_id, "site-discount-codes")  # the duplicate check and the count hold
    taken = db.execute(
        select(SiteDiscountCode.id).where(
            SiteDiscountCode.tenant_id == tenant_id, SiteDiscountCode.code == typed.upper()
        )
    ).first()
    if taken:
        raise SiteError(409, "discount_code_exists", "You already have this code.")
    held = db.execute(
        select(func.count())
        .select_from(SiteDiscountCode)
        .where(SiteDiscountCode.tenant_id == tenant_id)
    ).scalar_one()
    if held >= MAX_CODES:
        raise SiteError(
            409, "discount_code_limit", f"You can have at most {MAX_CODES} discount codes."
        )
    row = SiteDiscountCode(
        tenant_id=tenant_id,
        code=typed.upper(),
        kind=kind,
        value=value,
        currency=currency,
        ends_at=ends_at,
        max_uses=max_uses,
        active=active,
    )
    db.add(row)
    db.flush()
    return row


def update_code(
    db: Session, tenant_id: UUID, code_id: UUID, changes: dict[str, Any]
) -> SiteDiscountCode:
    """Change `active`, `ends_at` and/or `max_uses`; nothing else about a code ever changes. A maximum
    below the uses already made simply means no more. The caller commits."""
    row = db.execute(
        select(SiteDiscountCode)
        .where(SiteDiscountCode.tenant_id == tenant_id, SiteDiscountCode.id == code_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if row is None:
        raise SiteError(404, "discount_code_not_found", "Discount code not found")
    _check_limits(ends_at=changes.get("ends_at"), max_uses=changes.get("max_uses"))
    for field in ("active", "ends_at", "max_uses"):
        if field in changes:
            setattr(row, field, changes[field])
    db.flush()
    return row
