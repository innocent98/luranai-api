"""Request bodies for the offerings API.

Business rules (price vs mode, lengths, ranges) are checked in the service so every violation
comes back in the module's flat `{code, message, errors[]}` body; the schemas only fix the types.
"""

from typing import Literal

from uuid import UUID

from pydantic import BaseModel, Field

Kind = Literal["product", "service"]
PriceMode = Literal["fixed", "from", "on_request"]
Availability = Literal["in_stock", "limited", "out_of_stock", "on_request"]
Status = Literal["active", "archived"]


class OfferingCreate(BaseModel):
    kind: Kind
    name: str
    description: str | None = None
    category: str | None = None
    keywords: str | None = None
    price_mode: PriceMode
    price: int | None = None
    price_note: str | None = None
    availability: Availability
    quantity: int | None = None
    negotiable: bool = False


class OfferingPatch(BaseModel):
    """Any subset of the create fields, plus `status`. Absent = unchanged; `null` clears."""

    kind: Kind | None = None
    name: str | None = None
    description: str | None = None
    category: str | None = None
    keywords: str | None = None
    price_mode: PriceMode | None = None
    price: int | None = None
    price_note: str | None = None
    availability: Availability | None = None
    quantity: int | None = None
    negotiable: bool | None = None
    status: Status | None = None


class VariantPut(BaseModel):
    """One combination. Send `id` for a row the item already has, so it survives a rename. `stock` left
    out keeps the count it has and `null` makes it unlimited (a new row added to an item that has
    options must send it); `image_id` left out keeps its photo and `null` removes it."""

    id: UUID | None = None
    values: list[str] = Field(max_length=2)
    price: int
    stock: int | None = None
    image_id: UUID | None = None


class OptionsPut(BaseModel):
    """The whole set of an item's options. Empty `names` and `variants` removes them, and then
    `price_mode` (with `price`, unless it is "on_request") says how the item is priced again."""

    names: list[str] = Field(max_length=2)
    # The service enforces the real limit with the module's own error body.
    variants: list[VariantPut] = Field(max_length=500)
    price: int | None = None
    price_mode: PriceMode | None = None


class ImageOrder(BaseModel):
    """The photo ids in their new order (first = cover)."""

    image_ids: list[UUID]


class ImportRequest(BaseModel):
    """Preview and apply share this body (`skip_errors` only matters to apply)."""

    format: Literal["csv", "lines"]
    # The service enforces the real 256 KB cap with its own message; this only stops an absurd body
    # from being scanned at all (a request over it gets the framework's 422 `detail` shape).
    content: str = Field(max_length=1_048_576)
    mode: Literal["add", "upsert"] = "add"
    skip_errors: bool = False


class SettingsPatch(BaseModel):
    """Any subset; an omitted or null field is left as it is. Ranges are checked in the service."""

    enabled: bool | None = None
    stale_after_days: int | None = None
    currency: str | None = None
