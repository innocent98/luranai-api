"""Emails about a site order: what is queued, and what one says.

The queue is our own table (`site_order_emails`), written in the same transaction as the change it
reports, with no address in it. `app.workers.site_order_emails` sends what is queued. `queue` reaches
neither the network nor Redis: it is called from inside the locked paid step.

What an email may say (Luran's mail server sends it, so it must be useless to a scammer):

* A shop controls two things in it, its name and its item names, both through `mail_text`. One that
  names a bank, payment service, government body or well-known app ANYWHERE, or names us, or poses as
  any other brand, becomes "Shop" or "Item": the sender is our own address.
* Nothing a buyer typed (name, address, phone, note): anyone can type a stranger's email at checkout.
* No delivery zone name and no discount code, only "Delivery", "Pickup" and "Discount".
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import Site
from app.db.models.site_commerce import EmailKind, PaymentMode, SiteOrder, SiteOrderEmail
from app.site_builder import brands
from app.site_builder.payments import MINOR_PER_MAJOR
from app.site_builder.shop import PICKUP

# Route in luran-dashboard: app/(en)/(dashboard)/dashboard/orders/page.tsx
_ORDERS_PATH = "/dashboard/orders"


def queue(db: Session, order: SiteOrder, *kinds: EmailKind) -> None:
    """Add one row per kind. The caller holds the order's row lock and commits them with its change,
    and calls this only on a transition, so a kind is queued at most once per order."""
    now = datetime.now(UTC)
    for kind in kinds:
        db.add(
            SiteOrderEmail(
                tenant_id=order.tenant_id,
                site_id=order.site_id,
                order_id=order.id,
                kind=kind,
                next_attempt_at=now,
                created_at=now,
            )
        )


# --- what a shop's words may carry into an email -------------------------------------------------------

# Characters that show as nothing but are not in a "C" category.
_INVISIBLE = frozenset(
    [0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0]
    + [*range(0x180B, 0x1810), *range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0)]
)
_ADDRESS = re.compile(
    r"://|@|www\."
    r"|(?:\d{1,3}\.){3}\d{1,3}"  # IPv4
    r"|(?:[0-9a-f]{0,4}:){2,}[0-9a-f]{0,4}",  # IPv6
    re.IGNORECASE,
)
# Seven or more digits with anything but letters between them: however a phone number is spaced out.
# (No cap on the separators, which padding would get past; the two classes cannot overlap.)
_DIGIT_RUN = re.compile(r"\+?\d(?:[\W_]*\d){6,}")
# Letters can be between them too ("0803x555x1234"): a name still holding this many is not printed.
_MAX_DIGITS = 9


def _is_number(char: str) -> bool:
    """Any character that means a number: "7", but also "❼" and "七"."""
    return unicodedata.numeric(char, None) is not None


def _without_digit_runs(text: str) -> str:
    mask = "".join("0" if _is_number(c) else c for c in text)  # one for one: the spans still fit
    kept, end = [], 0
    for run in _DIGIT_RUN.finditer(mask):
        kept.append(text[end : run.start()])
        end = run.end()
    kept.append(text[end:])
    return " ".join(kept)


def _has_domain(word: str) -> bool:
    """`name.tld` anywhere in `word`, in any alphabet."""
    labels = word.split(".")
    for before, after in zip(labels, labels[1:], strict=False):
        if not before:
            continue
        if after.lower().startswith("xn--") or (
            len(after) >= 2 and all(unicodedata.category(c)[0] in "LM" for c in after[:2])
        ):
            return True
    return False


# Scripts that cannot pass for Latin, by the first word of a character's Unicode name. A letter from any
# other script is refused unless it is a plain Latin one under its marks: no blocklist reads every
# look-alike spelling, so what is printed is listed instead.
_OTHER_SCRIPTS = frozenset(
    "ARABIC BENGALI CJK DEVANAGARI ETHIOPIC GUJARATI GURMUKHI HANGUL HEBREW HIRAGANA IDEOGRAPHIC "
    "KANNADA KATAKANA KATAKANA-HIRAGANA MALAYALAM TAMIL TELUGU THAI".split()
)
# The only non-ASCII symbols printed: others can stand in for letters ("\u00a3uran") and become spaces.
_SYMBOLS = frozenset("\u20a6\u00d7\u00b0")
# Hausa's hooked letters are real spelling: printed, and read as b d k y by the brand check. The
# apostrophes are the ones that check already ignores.
_HOOKED = str.maketrans("ɓɗƙƴƁƊƘƳ", "bdkyBDKY")
_ALLOWED = frozenset("ɓɗƙƴƁƊƘƳʻʼʹ")
# Where a kept sign is not being used as one, and so reads as a letter (N, x, o).
_STRAY_SIGN = re.compile(
    r"(?<=[^\W\d_])\u20a6|\u20a6(?!\s?\d)"  # the naira sign belongs in front of an amount
    r"|(?<=[^\W\d_])\u00d7|\u00d7(?=[^\W\d_])"  # times stands apart, or between numbers
    r"|(?<!\d)(?<!\d )\u00b0"  # degrees follow a number
)


def _mixes_scripts(word: str) -> bool:
    """One word with both a Latin letter and one of `_OTHER_SCRIPTS`: how a look-alike is slipped in."""
    other = {
        unicodedata.name(c, "").split(" ")[0] in _OTHER_SCRIPTS
        for c in word
        if unicodedata.category(c)[0] == "L"
    }
    return len(other) == 2


def _stray_symbol(char: str) -> bool:
    return not (char.isascii() or char in _SYMBOLS) and unicodedata.category(char)[0] == "S"


def _only_looks_latin(char: str) -> bool:
    """A letter that is not, under its accents and tone marks, a plain Latin one, but could pass."""
    if char.isascii() or char in _ALLOWED or not unicodedata.category(char).startswith("L"):
        return False
    if unicodedata.name(char, "").split(" ")[0] in _OTHER_SCRIPTS:
        return False
    parts = unicodedata.normalize("NFKD", char)
    return not "".join(c for c in parts if unicodedata.category(c)[0] != "M").isascii()


def mail_text(value: Any, limit: int, fallback: str) -> str:
    """`value` as it may appear in an email: one line, NFKC, no control or invisible character, no
    word a mail client could turn into a link or an address, no phone-length run of digits, no symbol
    that could stand in for a letter, at most
    `limit` characters; `fallback` when nothing is left, nine digits still are, or a letter only
    looks Latin."""
    if not isinstance(value, str):
        return fallback
    # NFKC folds the full-width forms; the ideographic full stop it leaves is a dot to a mail client
    folded = unicodedata.normalize("NFKC", value).replace("\u3002", ".")
    kept = "".join(
        " " if c.isspace() or _stray_symbol(c) else c
        for c in folded
        if c.isspace() or not (unicodedata.category(c)[0] == "C" or ord(c) in _INVISIBLE)
    )
    kept = _STRAY_SIGN.sub(" ", kept)
    words = [w for w in kept.split() if not (_ADDRESS.search(w) or _has_domain(w))]
    # digits go after the words: dropping a word can bring two halves of a number together
    shown = " ".join(_without_digit_runs(" ".join(words)).split())
    disguised = any(map(_only_looks_latin, shown)) or any(map(_mixes_scripts, shown.split()))
    if sum(map(_is_number, shown)) >= _MAX_DIGITS or disguised:
        return fallback
    shown = shown[:limit].rstrip()
    return shown if any(c.isalnum() for c in shown) else fallback


def _name(value: Any, tenant_id: UUID, limit: int, fallback: str) -> str:
    """A name a shop typed, as an email shows it: `mail_text`, and `fallback` when it names or poses as
    a brand, either as typed or as shown (dropping a word can join two halves of one). Staff-vetted
    tenants may name brands, never ours."""
    shown = mail_text(value, limit, fallback)
    typed = value.translate(_HOOKED) if isinstance(value, str) else ""
    read = shown.translate(_HOOKED)
    mentioned = brands.named_in(typed) | brands.named_in(read)
    if mentioned & brands.OURS or (mentioned and not brands.exempt(tenant_id)):
        return fallback
    named = {
        "name": typed,
        "name, read": brands.readable(typed),
        "name shown": read,
        "name shown, read": brands.readable(read),
    }
    return fallback if brands.check_fields(named, tenant_id, lead=set(named)) else shown


def shop_name(site: Site) -> str:
    """The shop's name as an email of ours may show it."""
    return _name(site.name, site.tenant_id, 60, "Shop")


# --- one message ---------------------------------------------------------------------------------------

_HEADINGS = {
    EmailKind.PAID_BUYER: ("Order received", "{shop} has received your payment."),
    EmailKind.PAID_OWNER: ("New paid order", "A customer paid for an order on {shop}."),
    EmailKind.PACKED: ("Your order is packed", "{shop} has packed your order."),
    EmailKind.SHIPPED: ("Your order has shipped", "{shop} has sent your order."),
    EmailKind.DELIVERED: (
        "Your order was delivered",
        "{shop} has marked your order as delivered.",
    ),
    EmailKind.CANCELLED: ("Your order was cancelled", "{shop} has cancelled your order."),
}
_NOTES = {EmailKind.CANCELLED: "This email does not refund you. The shop handles refunds."}
_OVERSOLD_NOTE = (
    "This order is for more than you had in stock, or for an option that is no longer listed. Check "
    "your stock, and refund the buyer for anything you cannot send."
)


@dataclass(frozen=True)
class Message:
    subject: str
    from_name: str
    context: dict[str, Any]
    text: str


def _money(currency: str, amount_minor: int) -> str:
    whole, minor = divmod(amount_minor, MINOR_PER_MAJOR)
    return f"{currency} {whole:,}.{minor:02d}"


def compose(kind: EmailKind, order: SiteOrder, site: Site, link: str | None) -> Message:
    """The email of `kind` about `order`. `link` is the buyer's private tracking link; the owner's
    email gets the dashboard instead and nothing about the buyer."""
    shop = shop_name(site)
    heading, intro = _HEADINGS[kind]
    intro = intro.format(shop=shop)
    items = [
        {
            # a line with options is longer, and its values at the end must not be cut off
            "name": _name(i["name"], order.tenant_id, 250 if i.get("variant_id") else 80, "Item"),
            "qty": i["qty"],
            "amount": _money(order.currency, i["line_amount_minor"]),
        }
        for i in order.items
    ]
    lines: list[tuple[str, str]] = []
    if order.discount_minor:
        lines.append(("Discount", "-" + _money(order.currency, order.discount_minor)))
    if order.delivery_id is not None or order.delivery_fee_minor:
        label = "Pickup" if order.delivery_id == PICKUP else "Delivery"
        lines.append((label, _money(order.currency, order.delivery_fee_minor)))
    total = _money(order.currency, order.amount_minor)
    link_label = "See your order"
    if kind == EmailKind.PAID_OWNER:
        base = (settings.FRONTEND_URL or "").strip().rstrip("/")
        link, link_label = (f"{base}{_ORDERS_PATH}" if base else None), "Open your orders"
    note = _NOTES.get(kind)
    if kind == EmailKind.PAID_OWNER and order.oversold:
        note = _OVERSOLD_NOTE

    text = [heading, "", intro, f"Reference: {order.reference}", ""]
    text += [f"{i['qty']} x {i['name']}: {i['amount']}" for i in items]
    text += [f"{label}: {amount}" for label, amount in lines]
    text.append(f"Total: {total}")
    if link:
        text += ["", f"{link_label}: {link}"]
    if note:
        text += ["", note]
    text += ["", f"Sent by Luran for {shop}."]

    test = "[TEST] " if order.mode == PaymentMode.TEST else ""
    return Message(
        subject=f"{test}{shop}: {heading}",
        from_name=f"{shop} via Luran",
        context={
            "shop": shop,
            "heading": heading,
            "intro": intro,
            "reference": order.reference,
            "items": items,
            "lines": lines,
            "total": total,
            "link": link,
            "link_label": link_label,
            "note": note,
        },
        text="\n".join(text),
    )
