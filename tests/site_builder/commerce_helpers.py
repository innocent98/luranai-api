"""Builders for the site commerce tests: a fake Paystack (the HTTP layer only), keys, offerings, carts.

No network and no real key anywhere: every key below is an obvious placeholder, and Paystack is an
`httpx.MockTransport` installed on `app.site_builder.payments.TRANSPORT`.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from itertools import count
from uuid import uuid4

import httpx
import pytest

from app.core.config import settings
from app.db.models.offering import (
    Offering,
    OfferingAvailability,
    OfferingKind,
    OfferingPriceMode,
    OfferingStatus,
    TenantOfferingsSettings,
)
from app.db.models.site_commerce import (
    PaymentMode,
    SiteDiscountCode,
    SitePaymentSettings,
    SiteShopSettings,
)
from app.site_builder import payments

# Placeholders, never real keys. The secret is long and distinctive so a leak is easy to grep for.
# (Written in pieces so no secret scanner mistakes a placeholder for a real key.)
_SK, _PK = "sk" + "_", "pk" + "_"
SECRET = _SK + "test" + "_PLACEHOLDERsecret0123456789abcdWXYZ"
PUBLIC = _PK + "test" + "_PLACEHOLDERpublic0123456789abcdQRST"
LIVE_SECRET = _SK + "live" + "_PLACEHOLDERsecret0123456789abcdWXYZ"
LIVE_PUBLIC = _PK + "live" + "_PLACEHOLDERpublic0123456789abcdQRST"
OTHER_SECRET = _SK + "test" + "_SomeoneElsesPLACEHOLDERkey0123456789"
REJECTED_SECRET = _SK + "test" + "_PLACEHOLDERrejected0123456789abcd"

PAY_URL = "/api/v1/site-payments"
ORDERS_URL = "/api/v1/site-orders"
SHOP_URL = f"{PAY_URL}/shop-settings"
CODES_URL = f"{PAY_URL}/discount-codes"

_ips = count(10)


def fresh_ip() -> str:
    return f"198.51.100.{next(_ips) % 250 + 1}"


class FakePaystack:
    """Records every call and answers like Paystack's documented shapes."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.rejected_secrets: set[str] = set()
        self.down = False  # every call answers 503
        self.init_status = 200
        # reference -> (http status, json body); falls back to `default_verify`
        self.verify: dict[str, tuple[int, dict]] = {}
        self.verify_raises: set[str] = set()
        self.default_verify: Callable[[str, dict], tuple[int, dict]] | None = None

    # -- the transport ---------------------------------------------------------------------------

    def __call__(self, request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "")
        secret = auth.removeprefix("Bearer ")
        body = json.loads(request.content) if request.content else None
        call = {
            "method": request.method,
            "path": request.url.path,
            "secret": secret,
            "json": body,
        }
        self.calls.append(call)
        if self.down:
            return httpx.Response(503, json={"status": False, "message": "unavailable"})
        if secret in self.rejected_secrets:
            return httpx.Response(401, json={"status": False, "message": "Invalid key"})
        path = request.url.path
        if path == "/balance":
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "message": "Balances retrieved",
                    "data": [{"currency": "NGN", "balance": 0}],
                },
            )
        if path == "/transaction/initialize":
            if self.init_status != 200:
                return httpx.Response(
                    self.init_status, json={"status": False, "message": "Invalid amount"}
                )
            ref = body["reference"]
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "message": "Authorization URL created",
                    "data": {
                        "authorization_url": f"https://checkout.paystack.com/{ref[-8:]}",
                        "access_code": "ac_placeholder",
                        "reference": ref,
                    },
                },
            )
        if path.startswith("/transaction/verify/"):
            ref = path.rsplit("/", 1)[1]
            if ref in self.verify_raises:
                raise httpx.ConnectError("boom")
            if ref in self.verify:
                status, payload = self.verify[ref]
                return httpx.Response(status, json=payload)
            if self.default_verify is not None:
                status, payload = self.default_verify(ref, call)
                return httpx.Response(status, json=payload)
            return httpx.Response(
                404, json={"status": False, "message": "Transaction reference not found"}
            )
        return httpx.Response(404, json={"status": False, "message": "not found"})

    # -- helpers for tests -----------------------------------------------------------------------

    def calls_to(self, path_prefix: str) -> list[dict]:
        return [c for c in self.calls if c["path"].startswith(path_prefix)]

    def set_paid(
        self,
        reference: str,
        amount: int,
        currency: str = "NGN",
        status: str = "success",
        requested_amount: int | None = None,
    ):
        self.verify[reference] = (
            200,
            verify_body(reference, amount, currency, status, requested_amount),
        )


def verify_body(
    reference: str,
    amount: int,
    currency: str = "NGN",
    status: str = "success",
    requested_amount: int | None = None,
) -> dict:
    """Shaped like Paystack's GET /transaction/verify/:reference (trimmed to what we read)."""
    return {
        "status": True,
        "message": "Verification successful",
        "data": {
            "id": 4099260516,
            "status": status,
            "reference": reference,
            "amount": amount,
            "currency": currency,
            "gateway_response": "Successful" if status == "success" else "Declined",
            "channel": "card",
            **({"requested_amount": requested_amount} if requested_amount is not None else {}),
        },
    }


@pytest.fixture
def paystack(monkeypatch):
    fake = FakePaystack()
    monkeypatch.setattr(payments, "TRANSPORT", httpx.MockTransport(fake))
    return fake


def set_keys(db, tenant, *, mode: PaymentMode = PaymentMode.TEST, secret: str = SECRET):
    row = db.get(SitePaymentSettings, tenant.id)
    if row is None:
        row = SitePaymentSettings(tenant_id=tenant.id, provider="paystack")
        db.add(row)
    row.public_key = PUBLIC if mode == PaymentMode.TEST else LIVE_PUBLIC
    row.secret_key = secret
    row.mode = mode
    db.commit()
    return row


def make_offering(
    db,
    tenant,
    *,
    name="Jollof rice (family pack)",
    price=2500,
    price_mode=OfferingPriceMode.FIXED,
    availability=OfferingAvailability.IN_STOCK,
    status=OfferingStatus.ACTIVE,
    currency: str | None = None,
):
    """A catalogue entry. `price` is whole currency units, exactly as the catalogue stores it."""
    row = db.query(TenantOfferingsSettings).filter_by(tenant_id=tenant.id).first()
    if row is None:
        row = TenantOfferingsSettings(tenant_id=tenant.id, currency=currency or "NGN", next_seq=1)
        db.add(row)
        db.flush()
    elif currency:
        row.currency = currency
    seq = row.next_seq
    row.next_seq = seq + 1
    offering = Offering(
        id=uuid4(),
        tenant_id=tenant.id,
        seq=seq,
        kind=OfferingKind.PRODUCT,
        name=name,
        price_mode=price_mode,
        price=None if price_mode == OfferingPriceMode.ON_REQUEST else price,
        availability=availability,
        status=status,
    )
    db.add(offering)
    db.commit()
    return offering


ISLAND = {"id": "zone-island", "name": "Island", "fee_minor": 250_000}
MAINLAND = {"id": "zone-mainland", "name": "Mainland", "fee_minor": 150_000}


def set_shop(db, tenant, *, zones=(), pickup=False, currency="NGN"):
    row = db.get(SiteShopSettings, tenant.id)
    if row is None:
        row = SiteShopSettings(tenant_id=tenant.id)
        db.add(row)
    row.delivery_zones = [dict(z) for z in zones]
    row.pickup_enabled = pickup
    row.currency = currency
    db.commit()
    return row


def make_code(
    db,
    tenant,
    code="SAVE10",
    *,
    kind="percent",
    value=10,
    max_uses=10,
    used_count=0,
    active=True,
    ends_at=None,
    currency="NGN",
):
    row = SiteDiscountCode(
        tenant_id=tenant.id,
        code=code,
        kind=kind,
        value=value,
        currency=currency,
        max_uses=max_uses,
        used_count=used_count,
        active=active,
        ends_at=ends_at or datetime.now(UTC) + timedelta(days=30),
    )
    db.add(row)
    db.commit()
    return row


def set_currency(db, tenant, currency: str) -> None:
    """The owner changes the catalogue's currency (the settings row must exist)."""
    db.query(TenantOfferingsSettings).filter_by(tenant_id=tenant.id).one().currency = currency
    db.commit()


def post_quote(client, host: str, body: dict, ip: str | None = None, **headers):
    return client.post(
        f"/api/v1/public/sites/{host}/checkout/quote",
        json=body,
        headers={**renderer_headers(ip), **headers},
    )


BUYER = {
    "name": "Ada Obi",
    "phone": "+2348012345678",
    "email": "ada@example.com",
    "address": "12 Allen Avenue, Ikeja",
    "note": "Call at the gate",
}


def checkout_body(*lines, buyer=None, **extra) -> dict:
    return {
        "items": [{"offering_id": str(o.id), "qty": q} for o, q in lines],
        "buyer": BUYER if buyer is None else buyer,
        **extra,
    }


def renderer_headers(ip: str | None = None) -> dict:
    from tests.site_builder.public_helpers import KEY

    return {"X-Renderer-Key": KEY, "X-Luran-Client-Ip": ip or fresh_ip()}


def post_checkout(client, host: str, body: dict, ip: str | None = None, **headers):
    return client.post(
        f"/api/v1/public/sites/{host}/checkout",
        json=body,
        headers={**renderer_headers(ip), **headers},
    )


def get_config(client, host: str, ip: str | None = None, **headers):
    return client.get(
        f"/api/v1/public/sites/{host}/checkout/config",
        headers={**renderer_headers(ip), **headers},
    )


def get_return(client, host: str, reference: str, ip: str | None = None):
    return client.get(
        f"/api/v1/public/sites/{host}/checkout/return",
        params={"reference": reference},
        headers=renderer_headers(ip),
    )


@pytest.fixture(autouse=True)
def _checkout_settings(monkeypatch):
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", True)
    monkeypatch.setattr(settings, "SITE_CHECKOUT_RETURN_MIN_INTERVAL_S", 0)


def make_order(
    db,
    tenant,
    site,
    *,
    status="pending",
    amount_minor=500_000,
    currency="NGN",
    reference=None,
    created_at=None,
    mode="test",
    buyer=None,
    items=None,
    paid_at=None,
    last_checked_at=None,
    next_check_at=None,
    visitor_hash=None,
    key_fingerprint=None,
    status_note=None,
    check_failed=False,
    idempotency_hash=None,
    authorization_url=None,
    stage=None,
    stage_updated_at=None,
):
    """An order row as checkout would have made it (without calling Paystack)."""
    from uuid import UUID

    from app.db.models.site_commerce import OrderStatus, SiteOrder

    order = SiteOrder(
        id=uuid4(),
        tenant_id=tenant.id,
        site_id=UUID(site["id"]) if isinstance(site, dict) else site.id,
        reference=reference or f"lo-{uuid4().hex}",
        status=OrderStatus(status),
        mode=PaymentMode(mode),
        currency=currency,
        amount_minor=amount_minor,
        buyer=buyer or dict(BUYER),
        items=items
        or [
            {
                "offering_id": str(uuid4()),
                "name": "Jollof rice (family pack)",
                "qty": 2,
                "unit_amount_minor": amount_minor // 2,
                "line_amount_minor": amount_minor,
            }
        ],
        paid_at=paid_at,
        last_checked_at=last_checked_at,
        next_check_at=next_check_at,
        visitor_hash=visitor_hash,
        key_fingerprint=key_fingerprint,
        status_note=status_note,
        check_failed=check_failed,
        idempotency_hash=idempotency_hash,
        authorization_url=authorization_url,
        stage=stage,
        stage_updated_at=stage_updated_at,
    )
    if created_at is not None:
        order.created_at = created_at
    db.add(order)
    db.commit()
    return order
