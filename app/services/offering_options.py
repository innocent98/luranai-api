"""An item's options ("Size", "Colour") and their combinations, each with a price, a stock count and
a photo.

Rules:

* With options, the item's own `price` is the lowest combination and its `price_mode` is `from`.
  Only this module writes them, so a reader that knows nothing of options never quotes a wrong price.
* A combination is matched by the `id` sent with it, and without one by its values (ignoring case), so
  its id, which carts name, and its stock survive an edit. One that is matched by neither is deleted:
  a cart holding it is told the item is gone.
* Once an item has combinations, a new one has to say what its stock is: a rename sent without the id
  would otherwise come out as a new, unlimited row.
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


def _spell_alike(values: list[list[str]]) -> list[list[str]]:
    """Each option's values written as they first were, so "Red" and "red" are one choice."""
    first: dict[tuple[int, str], str] = {}
    return [
        [first.setdefault((n, value.casefold()), value) for n, value in enumerate(row)]
        for row in values
    ]


def _match(
    rows: list[OfferingVariant], body: OptionsPut, values: list[list[str]]
) -> list[OfferingVariant | None]:
    """The row each sent combination keeps (None: a new one). `rows` are this item's own, so an id of
    another item or tenant is unknown here. By id first; what is left is matched by values."""
    errors: list[dict[str, str]] = []
    by_id = {row.id: row for row in rows}
    matched: list[OfferingVariant | None] = [None] * len(values)
    claimed: set[UUID] = set()
    for i, sent in enumerate(body.variants):
        if sent.id is None:
            continue
        if sent.id not in by_id:
            errors.append({"field": f"variants.{i}.id", "code": "variant_not_found"})
        elif sent.id in claimed:
            errors.append({"field": f"variants.{i}.id", "code": "duplicate"})
        else:
            matched[i] = by_id[sent.id]
            claimed.add(sent.id)
    by_values = {_key([r.value1, r.value2]): r for r in rows if r.id not in claimed}
    for i, (sent, combination) in enumerate(zip(body.variants, values, strict=True)):
        if sent.id is not None:
            continue
        matched[i] = by_values.pop(_key(combination), None)
        if matched[i] is None and rows and "stock" not in sent.model_fields_set:
            errors.append({"field": f"variants.{i}.stock", "code": "stock_required"})
    if errors:
        raise validation_error(errors)
    return matched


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
    return names, _spell_alike(values)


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
        rows = lock_variants(self.db, item.tenant_id, item.id)
        matched = _match(rows, body, values)
        self._free_values(rows, matched, values)
        for position, (sent, row) in enumerate(zip(body.variants, matched, strict=True)):
            if row is None:
                row = OfferingVariant(tenant_id=item.tenant_id, offering_id=item.id)
                self.db.add(row)
            self._apply(row, sent, values[position], position)
        item.option_names = names
        item.price_mode = OfferingPriceMode.FROM
        item.price = min(v.price for v in body.variants)

    def _free_values(
        self,
        rows: list[OfferingVariant],
        matched: list[OfferingVariant | None],
        values: list[list[str]],
    ) -> None:
        """An item's values are unique row by row as each is written, so before rows are renamed the
        deleted ones go and the renamed ones step aside: two rows can then swap, or one take another's.
        """
        kept = {row.id for row in matched if row is not None}
        for row in rows:
            if row.id not in kept:
                self.db.delete(row)
        self.db.flush()
        for row, combination in zip(matched, values, strict=True):
            if row is not None and [row.value1, row.value2] != [*combination, ""][:2]:
                row.value1 = row.id.hex  # unique, and replaced in the same transaction
        self.db.flush()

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
