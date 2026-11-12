"""The `#12` handle is internal: the customer never reads it.

The model writes it (the WhatsApp list format puts it at the start of each line), and the guard,
the cards, the cart and the shown-items memory all key off it. Once the system has used it, the
final text is cleaned: `strip_refs` removes the handle of a real catalog item and nothing else, so
a number that is no item of this tenant, "#5,000" and URL fragments stay as written. A `#N` whose N
IS an item of the tenant is always read as that item ("#1 priority", "Order #3" for a tenant that
has an item #3 become the item's name): Luran prints no order or ticket numbers, and amounts are
written with the naira sign, so this is the accepted trade-off.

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
# ("#3/#4" is two handles; "site/p/12/#3" is a URL)
_REF = re.compile(r"(?:(?<![\w/&#])|(?<=#\d/)|(?<=#\d\d/)|(?<=#\d\d\d/))#\s?(\d{1,9})\b(?![,.]\d)")
_LIST_HEAD = re.compile(r"^\s*(?:[-*•]\s+|\d{1,2}[.)]\s+)?$")
_SEPARATORS = re.compile(r"[\s.):\-–—]*")
_WRAP_OPEN = re.compile(r"\s*[(\[]\s*$")
_WRAP_CLOSE = re.compile(r"\s*[)\]]")
# the work per handle is bounded by these, never by the length of the reply (a 50,000-character
# run of spaces or 20,000 handles must cost linear time)
_PEEK = 256  # characters read after a handle
_WRAP_REACH = 64  # characters before a handle searched for an opening bracket
_TAIL_SLACK = 16  # separators allowed between a name and the handle that follows it


def ref_numbers(text: str) -> set[int]:
    return {int(n) for n in _REF.findall(text)}


def _starts_with_name(rest: str, name: str) -> bool:
    """What follows the handle opens with the item's own whole-word name."""
    return bool(re.match(rf"[\s.):\-–—]*{re.escape(name)}(?!\w)", rest, re.IGNORECASE))


def _ends_with_name(before: str, name: str) -> bool:
    """What precedes the handle closes with the item's own whole-word name. Only the tail of the
    line is looked at (one extra character so the whole-word check sees what is really before it).
    """
    tail = before[-(len(name) + _TAIL_SLACK + 1) :]
    return bool(re.search(rf"(?<!\w){re.escape(name)}[\s\-–—:(\[]*$", tail, re.IGNORECASE))


def _names_it(lead: str, name: str) -> bool:
    """What precedes a bracketed handle ends with the item's name or one of its words ("belt")."""
    last = re.search(r"([^\W\d_]+)\W*$", lead[-(len(name) + _TAIL_SLACK + 1) :])
    return bool(last) and (
        _ends_with_name(lead, name)
        or (  # the head noun alone ("belt" for "Leather belt"), never a colour or adjective
            len(name.split()) > 1
            and last.group(1).lower() == re.findall(r"[^\W\d_]+", name.lower())[-1]
        )
        or last.group(1).lower() == name.lower()
    )


def _says_name(remainder: str, name: str) -> bool:
    """The first word of what follows is one of the item's own name words ("Watch - ok" for
    "Wrist watch"): the line already says which item it is."""
    first = re.match(r"[^\W\d_]+", remainder.lstrip()[:_PEEK])
    return bool(first) and first.group(0).lower() in set(re.findall(r"[^\W\d_]{3,}", name.lower()))


def _fill_for_list_head(sep: str, remainder: str, name: str, names: dict[int, str]) -> str:
    """What replaces a list-prefix handle: the item's name, unless the line already opens with it.
    "#3 - ₦3,000" must still say which item costs that, so the name goes back in front of whatever
    followed the handle, never the handle alone deleted."""
    if not remainder:
        return name
    if _says_name(remainder, name) or any(_starts_with_name(remainder, n) for n in names.values()):
        return ""  # the line names an item itself (even another one: the writer's label stays)
    if remainder[0] in "/,;&" or _REF.match(remainder):  # a list continues: the joiner comes next
        return name
    if sep.strip():  # the writer's own separator ("-", ":", ".") is kept
        return name + sep
    first = remainder[0]
    return name + (" " if not first.isalpha() or first.islower() else " - ")


def _strip_line(line: str, names: dict[int, str]) -> str:
    out: list[str] = []
    pos = 0
    just_named = False  # the last thing written was an item name taking a handle's place
    for m in _REF.finditer(line):
        name = names.get(int(m.group(1)))
        if name is None or m.start() < pos:
            continue
        head = line[pos : m.start()]
        rest = line[m.end() : m.end() + _PEEK]
        before = line[max(0, m.start() - len(name) - _TAIL_SLACK - 1) : m.start()]
        glue = just_named and not head.strip(
            " \t-–—/,;&(["
        )  # "#3 #4", "#3-#4", "#3/#4", "(#3)(#4)"
        joiner = ", " if glue else ""
        opens = _WRAP_OPEN.search(head, max(0, len(head) - _WRAP_REACH))
        closes = _WRAP_CLOSE.match(rest)
        if opens and closes:  # "Leather belt (#10)"
            lead = head[: opens.start()]
            if not lead.strip() and next((x[-1] for x in reversed(out) if x), "").isalnum():
                joiner = ", "  # "Hat (#3)(#4)": the second bracket follows a name
            if (lead.strip() and _names_it(lead, name)) or _starts_with_name(
                rest[closes.end() :], name
            ):
                out.append(lead)  # "Leather belt (#10)", "the belt (#10)": the text names it
                just_named = False
            else:  # "(#3)", "Hat and (#4)", "(#3)(#4)": nothing names it, so the name is written
                out.append(lead + (" " if lead.strip() else joiner) + name)
                just_named = True
            pos = m.end() + closes.end()
            continue
        if glue:
            head = ""
        if _LIST_HEAD.match(line, 0, m.start()):  # "#10 Leather belt - in stock": list prefix
            used = _SEPARATORS.match(rest).end()
            fill = _fill_for_list_head(rest[:used], rest[used:], name, names)
            out.append(head + joiner + fill)
            just_named = bool(fill)
            pos = m.end() + used
        elif _starts_with_name(rest, name):  # "Try #10 Leather belt"
            out.append(head + joiner)
            just_named = False
            pos = m.end() + _SEPARATORS.match(rest).end()
        elif _ends_with_name(before, name):  # "Leather belt #10", "Leather belt - #10"
            out.append(re.sub(r"[\s\-–—:(\[]+$", "", head))
            just_named = False
            pos = m.end()
        else:  # a mention in prose: say what it points at
            out.append(head + joiner + name)
            just_named = True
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
