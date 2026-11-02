"""The `#12` handle is internal: the customer never reads it.

The model writes it (the WhatsApp list format puts it at the start of each line), and the guard,
the cards, the cart and the shown-items memory all key off it. Once the system has used it, the
final text is cleaned: `strip_refs` removes the handle of a real catalog item and nothing else, so
"#1 priority", an order number or "#5,000" stay as written.

Only a tenant with a catalog block ever gets here (`clean_customer_text` returns the text itself
for everyone else, before any scan), and a reply without a `#` is returned as the same object.
"""

import logging
import re
from uuid import UUID

from sqlalchemy.orm import Session

from app.offerings.facts import facts_from_row
from app.offerings.grounding import GroundingResult, _by_seqs

logger = logging.getLogger(__name__)

# the same shape the guard and the card writer read (`#12`, `# 12`), but not inside a URL or an
# entity (`/page#3`, `&#39;`), and not the start of an amount (`#5,000`, `#2.5`)
_REF = re.compile(r"(?<![\w/&#])#\s?(\d{1,9})\b(?![,.]\d)")
_LIST_HEAD = re.compile(r"^\s*(?:[-*•]\s+|\d{1,2}[.)]\s+)?$")
_SEPARATORS = re.compile(r"[\s.):\-–—]*")
_WRAP_OPEN = re.compile(r"\s*[(\[]\s*$")
_WRAP_CLOSE = re.compile(r"\s*[)\]]")


def ref_numbers(text: str) -> set[int]:
    return {int(n) for n in _REF.findall(text)}


def _starts_with_name(rest: str, name: str) -> bool:
    """What follows the handle opens with the item's own whole-word name."""
    return bool(re.match(rf"[\s.):\-–—]*{re.escape(name)}(?!\w)", rest, re.IGNORECASE))


def _ends_with_name(before: str, name: str) -> bool:
    """What precedes the handle closes with the item's own whole-word name."""
    return bool(re.search(rf"(?<!\w){re.escape(name)}[\s\-–—:(\[]*$", before, re.IGNORECASE))


def _says_name(remainder: str, name: str) -> bool:
    """One of the item's name words opens what follows (a shortened name such as "Watch")."""
    words = set(re.findall(r"[^\W\d_]{3,}", name.lower()))
    return any(
        w in words for w in re.findall(r"[^\W\d_]+", " ".join(remainder.split()[:3]).lower())
    )


def _strip_line(line: str, names: dict[int, str]) -> str:
    out: list[str] = []
    pos = 0
    for m in _REF.finditer(line):
        name = names.get(int(m.group(1)))
        if name is None or m.start() < pos:
            continue
        head, rest = line[pos : m.start()], line[m.end() :]
        before = line[: m.start()]
        opens, closes = _WRAP_OPEN.search(head), _WRAP_CLOSE.match(rest)
        if opens and closes:  # "Leather belt (#10)"
            out.append(head[: opens.start()])
            pos = m.end() + closes.end()
            continue
        if _LIST_HEAD.match(before):  # "#10 Leather belt - in stock": the list format's prefix
            used = _SEPARATORS.match(rest).end()
            remainder = rest[used:]
            fill = ""
            if not remainder:
                fill = name
            elif remainder[0].islower() and not _says_name(remainder, name):
                fill = f"{name} "  # "#10 is sold out" must still say what is sold out
            out.append(head + fill)
            pos = m.end() + used
        elif _starts_with_name(rest, name):  # "Try #10 Leather belt"
            out.append(head)
            pos = m.end() + _SEPARATORS.match(rest).end()
        elif _ends_with_name(before, name):  # "Leather belt #10", "Leather belt - #10"
            out.append(re.sub(r"[\s\-–—:(\[]+$", "", head))
            pos = m.end()
        else:  # a mention in prose: say what it points at
            out.append(head + name)
            pos = m.end()
    if not out:
        return line
    out.append(line[pos:])
    return "".join(out)


def strip_refs(text: str, names: dict[int, str]) -> str:
    """`text` without the `#N` handle of every item in `names` (seq -> name); anything else, a line
    with no such handle included, comes back as written."""
    if not names or "#" not in text:
        return text
    return "\n".join(_strip_line(line, names) for line in text.split("\n"))


def clean_customer_text(
    db: Session, tenant_id: UUID, result: GroundingResult | None, text: str
) -> str:
    """The reply the customer reads. A tenant without a catalog block (`result` None) gets its text
    back untouched, with no scan at all; so does any reply that holds no `#12`-shaped handle."""
    if result is None or not text or "#" not in text:
        return text
    wanted = ref_numbers(text)
    if not wanted:
        return text
    names = {i.seq: i.name for i in result.items if i.seq in wanted and i.name}
    outside = wanted - names.keys()
    if outside:  # an item the block did not carry this turn (still a real item of the tenant)
        try:
            for row in _by_seqs(db, tenant_id, outside):
                facts = facts_from_row(row)
                if facts.name:
                    names[facts.seq] = facts.name
        except Exception:  # noqa: BLE001 - the items of the block are still cleaned
            logger.exception("offerings ref lookup failed (non-fatal)")
            db.rollback()
    return strip_refs(text, names)
