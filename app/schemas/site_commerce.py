"""Request bodies for site payments, shop settings, discount codes and checkout.

Only types and hard size caps live here; business rules (key shape, quantities, prices) are checked
in the service so every violation comes back in the module's own error body.
"""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt


class PaymentKeysPut(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=400)

    public_key: str
    secret_key: str


# Money and counts are Strict*: a float, a string or `true` is refused, never rounded or coerced.

# The currency the owner's form showed beside the amounts typed, so a stale page cannot have its
# numbers stored under another currency.
ShownCurrency = Annotated[str, Field(pattern=r"^[A-Za-z]{3}$")]


class DeliveryZoneIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=400)

    id: str | None = None  # absent: a new zone
    name: str
    fee_minor: StrictInt


class ShopSettingsPut(BaseModel):
    """Replaces the whole list, so every field is required."""

    model_config = ConfigDict(extra="forbid")

    delivery_zones: list[DeliveryZoneIn] = Field(max_length=100)
    pickup_enabled: StrictBool
    currency: ShownCurrency


class DiscountCodeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=400)

    code: str
    kind: Literal["percent", "fixed"]
    value: StrictInt
    ends_at: AwareDatetime
    max_uses: StrictInt
    active: StrictBool = True
    currency: ShownCurrency


class DiscountCodePatch(BaseModel):
    """Only these three may change. A field may be left out, but never sent as null."""

    model_config = ConfigDict(extra="forbid")

    active: StrictBool = None
    ends_at: AwareDatetime = None
    max_uses: StrictInt = None


class OrderStagePut(BaseModel):
    """`received` is not here: only the paid step sets it."""

    model_config = ConfigDict(extra="forbid")

    stage: Literal["packed", "shipped", "delivered", "cancelled"]
