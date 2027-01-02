"""Builders for the item option tests: options are set through the real owner service."""

from app.schemas.offering import OptionsPut
from app.services.offering_options import OfferingOptionsService


def set_options(db, tenant, offering, names=("Size",), variants=()) -> dict[tuple, str]:
    """Save the item's options and return `{values: variant id}`. Each variant is the body's
    `{values, price, stock?, image_id?}`."""
    data = OfferingOptionsService(db).replace(
        tenant.id,
        offering.id,
        OptionsPut(names=list(names), variants=[dict(v) for v in variants]),
    )
    return {tuple(v["values"]): v["id"] for v in data["options"]["variants"]}


def line(buyable_id, qty=1) -> dict:
    return {"offering_id": str(buyable_id), "qty": qty}
