"""An item's options ("Size", "Colour") and their combinations, each with a price, a stock count and
a photo.

Rules:

* With options, the item's own `price` is the lowest combination and its `price_mode` is `from`.
  Only this module writes them, so a reader that knows nothing of options never quotes a wrong price.
* A combination is matched by its values (ignoring case), so its id, which carts name, survives an
  edit. One that is no longer sent is deleted: a cart holding it is told the item is gone.
* Locks, in this order: the tenant's settings row (the per-tenant limit), the item, its combinations
  by id. The paid step of an order locks combinations the same way (`site_builder.option_stock`), so an
  owner saving while a payment lands waits for it, or it waits for the owner.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.offering import (
    MAX_PRICE,
    Offering,
    OfferingImage,
    OfferingPriceMode,
    OfferingVariant,
)
from app.schemas.offering import OptionsPut, VariantPut
from app.services.offering_service import (
    MAX_QUANTITY,
    OfferingError,
    OfferingService,
    clean_text,
    lock_variants,
    validate_candidate,
    validation_error,
)

MAX_VARIANTS_PER_ITEM = 60
MAX_VARIANTS_PER_TENANT = 1000
MAX_NAME_CHARS = 30
MAX_VALUE_CHARS = 40


def _key(values: list[str]) -> tuple[str, str]:
    first, second = (*values, "", "")[:2]
    return first.casefold(), second.casefold()


def _clean(text: str, limit: int, field: str, errors: list[dict[str, str]]) -> str:
    cleaned = clean_text(text) or ""
    if not cleaned:
        errors.append({"field": field, "code": "required"})
    elif len(cleaned) > limit:
        errors.append({"field": field, "code": "too_long"})
    return cleaned


def _validate(body: OptionsPut, image_ids: set[UUID]) -> tuple[list[str], list[list[str]]]:
    """Cleaned option names and each combination's cleaned values, or the module's 422."""
    errors: list[dict[str, str]] = []
    if not body.names:
        errors.append({"field": "names", "code": "required"})
    if not body.variants:
        errors.append({"field": "variants", "code": "required"})
    if len(body.variants) > MAX_VARIANTS_PER_ITEM:
        errors.append({"field": "variants", "code": "too_many_variants"})
    if errors:
        raise validation_error(errors)
    names = [_clean(n, MAX_NAME_CHARS, f"names.{i}", errors) for i, n in enumerate(body.names)]
    if len({n.casefold() for n in names}) != len(names):
        errors.append({"field": "names", "code": "duplicate"})
    values: list[list[str]] = []
    seen: set[tuple[str, str]] = set()
    for i, variant in enumerate(body.variants):
        where = f"variants.{i}"
        if len(variant.values) != len(names):
            errors.append({"field": f"{where}.values", "code": "wrong_number_of_values"})
            values.append([])
            continue
        cleaned = [_clean(v, MAX_VALUE_CHARS, f"{where}.values", errors) for v in variant.values]
        values.append(cleaned)
        if _key(cleaned) in seen:
            errors.append({"field": f"{where}.values", "code": "duplicate"})
        seen.add(_key(cleaned))
        if not 0 < variant.price <= MAX_PRICE:
            errors.append({"field": f"{where}.price", "code": "price_out_of_range"})
        if variant.stock is not None and not 0 <= variant.stock <= MAX_QUANTITY:
            errors.append({"field": f"{where}.stock", "code": "stock_invalid"})
        if variant.image_id is not None and variant.image_id not in image_ids:
            errors.append({"field": f"{where}.image_id", "code": "image_not_found"})
    if errors:
        raise validation_error(errors)
    return names, values


class OfferingOptionsService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.offerings = OfferingService(db)

    def replace(self, tenant_id: UUID, offering_id: UUID, body: OptionsPut) -> dict[str, Any]:
        self.offerings.require_write(tenant_id)
        self.offerings.lock_settings(tenant_id)
        item = self.offerings.get_row_locked(tenant_id, offering_id)
        if not body.names and not body.variants:
            self._remove(item, body)
        else:
            self._save(item, body)
        item.updated_at = datetime.now(UTC)
        self.db.flush()
        self.offerings.record_activity(tenant_id)
        self.db.commit()
        self.db.refresh(item)
        return self.offerings.serialize(item)

    def _remove(self, item: Offering, body: OptionsPut) -> None:
        """Back to a single price, which the caller has to give: the lowest is not assumed."""
        clean, errors = validate_candidate(
            {
                "kind": item.kind.value,
                "name": item.name,
                "price_mode": body.price_mode,
                "price": body.price,
                "availability": item.availability.value,
            }
        )
        errors = [e for e in errors if e["field"] in ("price", "price_mode")]
        if errors:
            raise validation_error(errors)
        for row in lock_variants(self.db, item.tenant_id, item.id):
            self.db.delete(row)
        item.option_names = None
        item.price_mode = OfferingPriceMode(clean["price_mode"])
        item.price = clean["price"]

    def _save(self, item: Offering, body: OptionsPut) -> None:
        image_ids = set(
            self.db.execute(
                select(OfferingImage.id).where(
                    OfferingImage.tenant_id == item.tenant_id,
                    OfferingImage.offering_id == item.id,
                )
            ).scalars()
        )
        names, values = _validate(body, image_ids)
        self._check_tenant_limit(item, len(body.variants))
        existing = {
            _key([row.value1, row.value2]): row
            for row in lock_variants(self.db, item.tenant_id, item.id)
        }
        for position, (sent, combination) in enumerate(zip(body.variants, values, strict=True)):
            row = existing.pop(_key(combination), None)
            if row is None:
                row = OfferingVariant(tenant_id=item.tenant_id, offering_id=item.id)
                self.db.add(row)
            self._apply(row, sent, combination, position)
        for row in existing.values():
            self.db.delete(row)
        item.option_names = names
        item.price_mode = OfferingPriceMode.FROM
        item.price = min(v.price for v in body.variants)

    @staticmethod
    def _apply(row: OfferingVariant, sent: VariantPut, values: list[str], position: int) -> None:
        row.value1, row.value2 = (*values, "")[:2]
        row.price = sent.price
        row.position = position
        # Left out = untouched: the count may have moved since the owner's page was loaded.
        if "stock" in sent.model_fields_set:
            row.stock = sent.stock
        if "image_id" in sent.model_fields_set:
            row.image_id = sent.image_id

    def _check_tenant_limit(self, item: Offering, adding: int) -> None:
        """The caller holds the settings row, so two saves cannot both take the last places."""
        others = int(
            self.db.execute(
                select(func.count())
                .select_from(OfferingVariant)
                .where(
                    OfferingVariant.tenant_id == item.tenant_id,
                    OfferingVariant.offering_id != item.id,
                )
            ).scalar_one()
        )
        if others + adding > MAX_VARIANTS_PER_TENANT:
            raise OfferingError(
                409,
                "offering_variant_limit",
                f"You can have {MAX_VARIANTS_PER_TENANT:,} option combinations across all items. "
                f"{others:,} are used by other items, so this item can have "
                f"{max(0, MAX_VARIANTS_PER_TENANT - others):,}.",
                limit=MAX_VARIANTS_PER_TENANT,
                used=others,
            )
