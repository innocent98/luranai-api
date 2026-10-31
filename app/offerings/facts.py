"""A frozen snapshot of one catalog row, as the AI path sees it.

Everything the block, the price guard, `meta.offerings`, the cart and the code fallback reply say
about an item comes from one of these, built from a row read in the same turn. Money is whole
currency units; there is no float anywhere.
"""

import re
import unicodedata
from dataclasses import dataclass
from uuid import UUID

from app.db.models.offering import (
    Offering,
    OfferingAvailability,
    OfferingKind,
    OfferingPriceMode,
)
from app.offerings.markup import strip_brackets
from app.offerings.names import singular
from app.sales.pricing import _currency_symbol

NAME_MAX = 120
DESCRIPTION_MAX = 240
KEYWORDS_MAX = 200  # the column is String(200)
KEYWORDS_SHOWN = 70  # what the item line carries: a long list must not push items out of the block
_ANGLE = re.compile(r"[<>]")
_SPACE = re.compile(r"\s+")


def clean_text(value: str | None, limit: int) -> str:
    """Item text is data: no control characters, no angle brackets, one line, bounded."""
    if not value:
        return ""
    kept = "".join(
        " " if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") else ch for ch in value
    )
    kept = _SPACE.sub(" ", _ANGLE.sub("", kept)).strip()
    kept = strip_brackets(kept).strip()  # tenant text can never carry a price token
    return kept if len(kept) <= limit else kept[: limit - 1].rstrip() + "…"


# A percentage in a keyword would become something a reply may repeat (the guard reads the block for
# percentages). Amounts need no stripping: allowed amounts come from item prices, the KB, tiers and
# the customer's own figures, never from block text, and model numbers ("RTX 3060", "N95", "3310")
# are names. Fullwidth forms ("２０％") are folded first so they cannot hide a percentage.
_KW_PERCENT = re.compile(
    r"\d+(?:[.,]\d+)?\s?(?:%|percent\b|per\s?cent\b)|%|\bper\s?cent\b|\bpercent\b", re.IGNORECASE
)


def clean_keywords(value: str | None) -> str:
    """The owner's other names for an item, safe to show the model: item text rules, `|` and `:`
    (which would forge another "field: value" of the line) turned into a comma, percentages dropped,
    leftovers of removed brackets tidied."""
    raw = unicodedata.normalize("NFKC", value or "").replace("|", ",").replace(":", ",")
    text = _KW_PERCENT.sub(" ", clean_text(raw, KEYWORDS_MAX))
    text = re.sub(r"\s*,(?:\s*,)+", ",", text)  # ", ,"  ->  ","
    text = re.sub(r"\s+", " ", text).replace(" ,", ",").strip(" ,")
    return text


def keyword_phrases(value: str) -> list[str]:
    return [p.strip() for p in value.split(",") if p.strip()]


def matched_keywords_first(value: str, query_tokens: list[str]) -> str:
    """The phrases that contain a query word (prefix match, as the search does) come first, so the
    prompt's short list never hides the word the customer used."""
    if not value or not query_tokens:
        return value
    phrases = keyword_phrases(value)

    def hit(phrase: str) -> bool:
        words = re.findall(r"[a-z0-9]+", phrase.lower())
        return any(
            w.startswith(t) or singular(w).startswith(t) for w in words for t in query_tokens
        )

    ordered = [p for p in phrases if hit(p)] + [p for p in phrases if not hit(p)]
    return ", ".join(ordered)


def short_keywords(value: str, limit: int = KEYWORDS_SHOWN) -> str:
    """At most `limit` characters for the prompt, cut at a comma or a space so no word is split."""
    if len(value) <= limit:
        return value
    cut = value[:limit]
    boundary = max(cut.rfind(","), cut.rfind(" "))
    return (cut[:boundary] if boundary > 0 else cut).strip(" ,")


def format_amount(amount: int, currency: str = "NGN") -> str:
    return f"{_currency_symbol(currency)}{amount:,}"


_PRODUCT_AVAILABILITY = {
    OfferingAvailability.IN_STOCK: "in stock",
    OfferingAvailability.LIMITED: "limited stock",
    OfferingAvailability.OUT_OF_STOCK: "SOLD OUT — do not offer",
    OfferingAvailability.ON_REQUEST: "availability on request",
}
_SERVICE_AVAILABILITY = {
    OfferingAvailability.IN_STOCK: "available",
    OfferingAvailability.LIMITED: "limited slots",
    OfferingAvailability.OUT_OF_STOCK: "FULLY BOOKED — do not offer",
    OfferingAvailability.ON_REQUEST: "by request",
}


@dataclass(frozen=True)
class OfferingFacts:
    id: UUID
    seq: int
    name: str
    kind: OfferingKind
    category: str | None
    description: str
    price_mode: OfferingPriceMode
    price: int | None
    price_note: str | None
    availability: OfferingAvailability
    quantity: int | None
    negotiable: bool
    photo_count: int = 0
    cover_image_id: UUID | None = None
    cover_url: str | None = None
    keywords: str = (
        ""  # the owner's other names for the item ("trainers"); shown in its detail line
    )

    @property
    def ref(self) -> str:
        return f"#{self.seq}"

    @property
    def sold_out(self) -> bool:
        return self.availability == OfferingAvailability.OUT_OF_STOCK

    @property
    def fixed_price(self) -> int | None:
        """The price a customer can be charged for: only a `fixed` item has one."""
        return self.price if self.price_mode == OfferingPriceMode.FIXED else None

    def price_text(self, currency: str = "NGN") -> str:
        if self.price_mode == OfferingPriceMode.ON_REQUEST or self.price is None:
            return "price on request"
        text = format_amount(self.price, currency)
        if self.price_mode == OfferingPriceMode.FROM:
            text = f"from {text}"
        return f"{text} {self.price_note}" if self.price_note else text

    def availability_text(self, *, with_quantity: bool = False) -> str:
        table = (
            _SERVICE_AVAILABILITY if self.kind == OfferingKind.SERVICE else _PRODUCT_AVAILABILITY
        )
        text = table[self.availability]
        if (
            with_quantity
            and self.availability == OfferingAvailability.LIMITED
            and self.quantity is not None
        ):
            text += f" (about {self.quantity} left)"
        return text

    def with_photos(
        self, count: int, cover_image_id: UUID | None, cover_url: str | None
    ) -> "OfferingFacts":
        from dataclasses import replace

        return replace(self, photo_count=count, cover_image_id=cover_image_id, cover_url=cover_url)


def facts_from_row(row: Offering) -> OfferingFacts:
    return OfferingFacts(
        id=row.id,
        seq=row.seq,
        name=clean_text(row.name, NAME_MAX),
        kind=row.kind,
        category=clean_text(row.category, 60) or None,
        description=clean_text(row.description, DESCRIPTION_MAX),
        price_mode=row.price_mode,
        price=row.price,
        price_note=clean_text(row.price_note, 60) or None,
        availability=row.availability,
        quantity=row.quantity,
        negotiable=bool(row.negotiable),
        keywords=clean_keywords(row.keywords),
    )
