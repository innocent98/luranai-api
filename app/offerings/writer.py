"""Which items a reply is about, and the `meta.offerings.items` cards (frozen contract, spec 11).

Cards are built from rows read this turn (the injected facts, plus photos re-read here), never from
model text: the name, price and availability on a card cannot differ from the database.
"""

import re

from app.offerings.fallback import shown_in_fallback
from app.offerings.facts import OfferingFacts
from app.offerings.grounding import GroundingResult
from app.offerings.signals import MAX_REFS, parse_catalog_signals
from app.services.offering_media import thumb_url


def _ref_beside_name(item: OfferingFacts, reply: str) -> int | None:
    """A names-only item is presented by its `#ref` written right beside its own whole-word name
    ("Leather belt #10", "#10 - Leather belt", "Leather belt (#10)"), the way the WhatsApp list format
    writes it. A `#3` in prose ("our #3 bestseller", "item #3 of your order") is not a presentation.
    """
    if not item.name:
        return None
    name, ref = re.escape(item.name), rf"#\s?{item.seq}\b"
    for pattern in (
        rf"(?<!\w){name}(?!\w)[^\w#]{{0,3}}{ref}",
        rf"{ref}[^\w#]{{0,3}}(?<!\w){name}(?!\w)",
    ):
        m = re.search(pattern, reply, re.IGNORECASE)
        if m:
            return m.start()
    return None


def _mentions(item: OfferingFacts, reply: str, *, names_only: bool = False) -> int | None:
    """Position of the first mention (`#12` or the full name) in the reply, else None. An item that
    was only listed by name for the model (a photo turn) is presented by its `#ref` alone: a bare
    name is an ordinary word of a question ("Is it rice or beans?") and makes no card."""
    if names_only:
        return _ref_beside_name(item, reply)
    lowered = reply.lower()
    positions = []
    ref = re.search(rf"#\s?{item.seq}\b", reply)
    if ref:
        positions.append(ref.start())
    if item.name:
        at = lowered.find(item.name.lower())
        if at >= 0:
            positions.append(at)
    return min(positions) if positions else None


def shown_items(
    grounding: GroundingResult,
    reply: str,
    *,
    sales_signals: dict | None,
    fell_back: bool = False,
    token_seqs: list[int] | None = None,
) -> list[OfferingFacts]:
    if not grounding.items:
        return []
    if fell_back:
        return shown_in_fallback(grounding)[:MAX_REFS]
    by_seq = {i.seq: i for i in grounding.items}
    chosen: list[OfferingFacts] = []
    if sales_signals is not None:
        chosen = [
            by_seq[s] for s in parse_catalog_signals(sales_signals).catalog_seqs if s in by_seq
        ]
    if not chosen and token_seqs:  # items the reply priced by token
        chosen = [by_seq[q] for q in dict.fromkeys(token_seqs) if q in by_seq]
    # an item that was only listed by name (a photo turn) gets a card only when the reply presents
    # it by its price token or its #ref, never by a bare word that happens to be its name
    token_set = set(token_seqs or [])
    chosen = [
        i
        for i in chosen
        if i.seq not in grounding.names_only_seqs
        or i.seq in token_set
        or _mentions(i, reply, names_only=True) is not None
    ]
    if not chosen:
        found = [
            (pos, i)
            for i in grounding.items
            if (pos := _mentions(i, reply, names_only=i.seq in grounding.names_only_seqs))
            is not None
        ]
        chosen = [i for _, i in sorted(found, key=lambda p: p[0])]
    return chosen[:MAX_REFS]


def card(item: OfferingFacts, currency: str) -> dict:
    return {
        "ref": item.ref,
        "offering_id": str(item.id),
        "name": item.name,
        "price_text": item.price_text(currency),
        "availability": item.availability.value,
        "cover_image_id": str(item.cover_image_id) if item.cover_image_id else None,
        "cover_url": thumb_url(item.cover_url) if item.cover_url else None,
        "photo_count": item.photo_count,
    }
