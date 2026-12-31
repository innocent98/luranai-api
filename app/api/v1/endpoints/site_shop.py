"""Site shop (tenant API), beside the payment keys: `/api/v1/site-payments/shop-settings` and
`/api/v1/site-payments/discount-codes`.

The same gates as the keys: tenant admin for everything; writing also needs a plan that can publish a
site and the Site Builder switched on. Codes are never deleted, only switched off.
"""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_db
from app.api.v1.endpoints.site_payments import _audit, _NoEchoRoute
from app.api.v1.endpoints.sites import require_site_builder_enabled
from app.schemas.site_commerce import DiscountCodeCreate, DiscountCodePatch, ShopSettingsPut
from app.schemas.user import UserResponse
from app.services.entitlements import require_feature
from app.site_builder import orders, shop
from app.site_builder.errors import SiteError


class _ShopRoute(_NoEchoRoute):
    message = "Some of what you sent is missing or not valid. Check it and try again."


router = APIRouter(route_class=_ShopRoute)
_WRITE = [Depends(require_site_builder_enabled)]


def _require_plan(db: Session, user: UserResponse) -> None:
    require_feature(db, user.tenant_id, "site_publish")


def _shown_currency(db: Session, tenant_id: UUID, shown: str) -> str:
    """The catalogue's currency, refused when the owner's form showed another: the amounts sent were
    typed in that one."""
    currency = orders.catalogue_currency(db, tenant_id)
    if shown.upper() != currency:
        raise SiteError(
            409,
            "currency_changed",
            "Your shop's currency changed. Reload the page and check the amounts.",
        )
    return currency


def _settings_body(db: Session, tenant_id: UUID) -> dict:
    return {"data": shop.shop_dict(db, tenant_id, orders.catalogue_currency(db, tenant_id))}


@router.get("/shop-settings")
def get_shop_settings(
    db: Session = Depends(get_db), user: UserResponse = Depends(get_current_tenant_admin)
):
    return _settings_body(db, user.tenant_id)


@router.put("/shop-settings", dependencies=_WRITE)
def put_shop_settings(
    body: ShopSettingsPut,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    _require_plan(db, user)
    row = shop.save_shop(
        db,
        user.tenant_id,
        [z.model_dump() for z in body.delivery_zones],
        body.pickup_enabled,
        currency=_shown_currency(db, user.tenant_id, body.currency),
    )
    zones = len(row.delivery_zones)
    db.commit()
    _audit(
        db,
        user,
        "site_shop_settings_saved",
        "Delivery settings saved",
        target_type="site_shop_settings",
        zones=zones,
        pickup_enabled=body.pickup_enabled,
    )
    return _settings_body(db, user.tenant_id)


@router.get("/discount-codes")
def list_discount_codes(
    db: Session = Depends(get_db), user: UserResponse = Depends(get_current_tenant_admin)
):
    return {"data": [shop.code_dict(r) for r in shop.list_codes(db, user.tenant_id)]}


@router.post("/discount-codes", status_code=201, dependencies=_WRITE)
def create_discount_code(
    body: DiscountCodeCreate,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    _require_plan(db, user)
    row = shop.create_code(
        db,
        user.tenant_id,
        currency=_shown_currency(db, user.tenant_id, body.currency),
        **body.model_dump(exclude={"currency"}),
    )
    db.commit()
    _audit(
        db,
        user,
        "site_discount_code_created",
        "Discount code created",
        target_type="site_discount_code",
        target_id=row.id,
        code=row.code,
    )
    return {"data": shop.code_dict(row)}


@router.patch("/discount-codes/{code_id}", dependencies=_WRITE)
def update_discount_code(
    code_id: UUID,
    body: DiscountCodePatch,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    _require_plan(db, user)
    changes = body.model_dump(exclude_unset=True)
    row = shop.update_code(db, user.tenant_id, code_id, changes)
    db.commit()
    if changes:
        _audit(
            db,
            user,
            "site_discount_code_updated",
            "Discount code changed",
            target_type="site_discount_code",
            target_id=row.id,
            code=row.code,
            changed=sorted(changes),
        )
    return {"data": shop.code_dict(row)}
