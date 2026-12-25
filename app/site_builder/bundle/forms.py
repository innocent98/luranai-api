"""The forms a bundle draws: every `<luran-form>` in its pages, read the way the renderer reads it.

A visitor's entry goes to a collection (`site_collections`) whose key is the form's `name`. Nothing
else creates that collection for a chat-built site, so publishing reads the bundle with this module and
`app.site_builder.form_provision` creates what it finds. This module is pure (no database): it must
agree with the renderer's `parseFields` / `safeFormName` (luran-sites `src/parts/logic.ts`), because
what the visitor is shown has to be exactly what the API accepts.

Renderer rules mirrored here:
* `fields` is a comma list; blank or absent means `name,phone,message`.
* a token's head is lowercased; a secret-like head (password, card, otp, ...) draws no form at all;
* `select:a|b|c` is ONE field named `choice` (a second `select` is dropped), choices are clipped to 80
  characters, empty ones dropped, at most 20;
* the other known tokens carry no `:`; unknown tokens are dropped; a repeated name is kept once;
* at most 12 fields; no field left means no form.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from app.site_builder.errors import SiteError

DEFAULT_FIELDS = "name,phone,message"
MAX_FIELDS = 12
MAX_CHOICES = 20
MAX_CHOICE_LEN = 80
MAX_SUBMIT = 40
MAX_SUCCESS = 160
ADDRESS_MAX = 500

# The collection key (and the renderer's route) is `[a-z][a-z0-9-]{0,39}`: a name that starts with a
# digit or a hyphen can never be posted to, so it is never given a collection.
FORM_KEY = re.compile(r"^[a-z][a-z0-9-]{0,39}$")

_SECRET_WORDS = frozenset(
    {"password", "passcode", "pass", "pin", "cvv", "cvc", "card", "otp", "bvn", "ssn", "secret"}
    | {"token"}
)

# token -> (collection field type, label): the renderer's KNOWN table.
KNOWN: dict[str, tuple[str, str]] = {
    "name": ("text", "Name"),
    "email": ("email", "Email"),
    "phone": ("phone", "Phone"),
    "message": ("textarea", "Message"),
    "date": ("date", "Date"),
    "time": ("time", "Time"),
    "number": ("number", "Number"),
    # A delivery address for an order or enquiry form: free text. A `textarea` field limited to ADDRESS_MAX
    # characters (what the renderer's box allows); the CSV export's formula guard applies as to any text.
    "address": ("textarea", "Delivery address"),
}


@dataclass(frozen=True)
class FormUse:
    """One `<luran-form>` as the renderer draws it."""

    key: str
    fields: tuple[dict[str, Any], ...]  # collection field definitions, in the order drawn
    submit: str
    success: str
    where: str  # "/", "/contact", "the header", "the footer": what the owner is told

    def shape(self) -> frozenset[tuple[str, str, tuple[str, ...]]]:
        """What two uses of one name must agree on (order and wording of the page are free)."""
        return frozenset((f["name"], f["type"], tuple(f.get("choices") or ())) for f in self.fields)


def _secret_like(name: str) -> bool:
    return any(w in _SECRET_WORDS for w in re.split(r"[-_]", name.lower()))


def parse_fields(attr: str | None) -> list[dict[str, Any]] | None:
    """The field definitions the renderer would draw for a `fields` attribute, or None when it draws
    no form (a secret-like token anywhere, or nothing valid left)."""
    raw = DEFAULT_FIELDS if attr is None or not attr.strip() else attr
    out: list[dict[str, Any]] = []
    for token in (t.strip() for t in raw.split(",")):
        if not token:
            continue
        head, _, rest = token.partition(":")
        key = head.strip().lower()
        if _secret_like(key):
            return None
        name = "choice" if key == "select" else key
        if any(f["name"] == name for f in out):
            continue
        if key == "select":
            choices: list[str] = []
            for piece in rest.split("|"):
                choice = piece.strip()[:MAX_CHOICE_LEN]
                if choice and choice not in choices:
                    choices.append(choice)
            choices = choices[:MAX_CHOICES]
            if choices:
                out.append(
                    {
                        "name": "choice",
                        "type": "select",
                        "label": "Choose one",
                        "required": False,
                        "choices": choices,
                    }
                )
        elif key in KNOWN and not rest and ":" not in token:
            ftype, label = KNOWN[key]
            field: dict[str, Any] = {"name": key, "type": ftype, "label": label, "required": False}
            if key == "address":
                field["maxLength"] = ADDRESS_MAX  # the length of the box the renderer draws
            out.append(field)
        if len(out) >= MAX_FIELDS:
            break
    return out or None


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "luran-form":
            return
        first: dict[str, str | None] = {}
        for name, value in attrs:
            first.setdefault(name, value)  # the first one wins, as getAttribute reads it
        self.found.append(first)

    handle_startendtag = handle_starttag  # type: ignore[assignment]


def _sections(bundle: dict[str, Any]) -> list[tuple[str, str]]:
    """(where, html) for every section: the header and footer, then each page's."""
    out: list[tuple[str, str]] = []
    layout = bundle.get("layout") or {}
    for part, label in (("header", "the header"), ("footer", "the footer")):
        section = layout.get(part)
        if isinstance(section, dict) and isinstance(section.get("html"), str):
            out.append((label, section["html"]))
    for page in bundle.get("pages") or []:
        for section in page.get("sections") or []:
            if isinstance(section.get("html"), str):
                out.append((str(page.get("path") or "/"), section["html"]))
    return out


def forms_in_bundle(bundle: dict[str, Any]) -> list[FormUse]:
    """Every form the bundle draws, in document order, one entry per use. A form the renderer would
    refuse to draw (secret-like field, no valid field, a name that is not a collection key) is not
    listed: it can never be submitted, so it needs no collection."""
    uses: list[FormUse] = []
    for where, html in _sections(bundle):
        collector = _Collector()
        collector.feed(html)
        collector.close()
        for attrs in collector.found:
            key = (attrs.get("name") or "").strip()
            fields = parse_fields(attrs.get("fields"))
            if not FORM_KEY.match(key) or fields is None:
                continue
            uses.append(
                FormUse(
                    key=key,
                    fields=tuple(fields),
                    submit=(attrs.get("submit") or "").strip()[:MAX_SUBMIT],
                    success=(attrs.get("success") or "").strip()[:MAX_SUCCESS],
                    where=where,
                )
            )
    return uses


def distinct_forms(bundle: dict[str, Any]) -> list[FormUse]:
    """One use per form name (the first, in document order). Two uses of a name must draw the same
    fields: a collection holds one field list, and the union would accept fields one of the two forms
    never shows. Otherwise a 422 `form_fields_conflict` that names the form and where it differs."""
    first: dict[str, FormUse] = {}
    for use in forms_in_bundle(bundle):
        seen = first.setdefault(use.key, use)
        if seen is not use and seen.shape() != use.shape():
            raise SiteError(
                422,
                "form_fields_conflict",
                f"Two forms on this site are both named '{use.key}' but ask for different "
                f"fields ({_place(seen.where)} and {_place(use.where)}). Give each form its own "
                "name, or ask for the same fields in both.",
                form=use.key,
                where=[seen.where, use.where],
            )
    return list(first.values())


def _place(where: str) -> str:
    return where if where.startswith("the ") else f"on the page {where}"
