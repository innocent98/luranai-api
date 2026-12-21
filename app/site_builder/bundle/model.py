"""The site bundle (plan 2.1) and its patch ops (plan 2.2) as pydantic models.

A bundle is the whole of a chat-built site: pages made of sections, one stylesheet, one script, and
the image slots. The owner of the contract is luran-sites (zod, exported as `bundle-v1.schema.json`);
these models are the backend's implementation of it and are proven against the shared corpus by
`tests/site_builder/test_bundle_contract_parity.py`. Structure and limits live here; what the markup
*does* (scripts, forms, URLs) is the scan's business (`scan.py`).

Sizes are UTF-8 bytes, never characters, so a field of multi-byte text cannot slip past a limit.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_serializer,
    model_validator,
)
from pydantic_core import PydanticCustomError

BUNDLE_VERSION = 1
MAX_PAGES = 12
MAX_SECTIONS_PER_PAGE = 60
MAX_SLOTS = 40
MAX_OPS = 40
MAX_CSS_BYTES = 150 * 1024
MAX_JS_BYTES = 100 * 1024
MAX_SECTION_HTML_BYTES = 40 * 1024
MAX_BUNDLE_BYTES = 600 * 1024

_ID_PATTERN = r"^[a-z][a-z0-9-]{1,40}$"
_PATH_PATTERN = r"^(?:/|/[a-z0-9-]+(?:/[a-z0-9-]+)?)$"
_LANG_PATTERN = r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"
# Section html never holds a document-level tag (explicit case classes: the contract forbids an
# ignore-case flag so Python and JavaScript cannot disagree about non-ASCII letters).
_FORBIDDEN_TAG = re.compile(
    r"<\/?(?:[hH][tT][mM][lL]|[hH][eE][aA][dD]|[bB][oO][dD][yY]|[sS][cC][rR][iI][pP][tT]"
    r"|[sS][tT][yY][lL][eE])(?![A-Za-z0-9_-])"
)


def _max_bytes(limit: int, code: str):
    def check(value: str) -> str:
        if len(value.encode("utf-8")) > limit:
            raise PydanticCustomError(code, "must be at most {limit} bytes", {"limit": limit})
        return value

    return AfterValidator(check)


SectionId = Annotated[str, StringConstraints(pattern=_ID_PATTERN)]
PagePath = Annotated[str, StringConstraints(pattern=_PATH_PATTERN, max_length=60)]
Html = Annotated[
    str, StringConstraints(min_length=1), _max_bytes(MAX_SECTION_HTML_BYTES, "html_too_large")
]
Css = Annotated[str, _max_bytes(MAX_CSS_BYTES, "css_too_large")]
Js = Annotated[str, _max_bytes(MAX_JS_BYTES, "js_too_large")]
Title = Annotated[str, StringConstraints(min_length=1, max_length=70)]
Description = Annotated[str, StringConstraints(max_length=200)]
Lang = Annotated[str, StringConstraints(pattern=_LANG_PATTERN, max_length=35)]
ThemeColor = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Meta(_Strict):
    title: Title
    description: Description
    lang: Lang = "en"
    themeColor: ThemeColor | None = None  # noqa: N815

    @model_serializer(mode="wrap")
    def _omit_absent_colour(self, handler):
        data = handler(self)
        if data.get("themeColor") is None:
            data.pop("themeColor", None)
        return data


class PartialMeta(_Strict):
    """`set_meta` changes only the fields it names."""

    title: Title | None = None
    description: Description | None = None
    lang: Lang | None = None
    themeColor: ThemeColor | None = None  # noqa: N815


class Section(_Strict):
    id: SectionId
    html: Html


class Layout(_Strict):
    header: Section | None
    footer: Section | None


class Page(_Strict):
    path: PagePath
    title: Title
    description: Description
    sections: Annotated[list[Section], Field(min_length=1, max_length=MAX_SECTIONS_PER_PAGE)]


class SlotNone(_Strict):
    kind: Literal["none"]


class SlotFilled(_Strict):
    kind: Literal["upload", "offering", "generated"]
    ref: Annotated[str, StringConstraints(min_length=1, max_length=200)]


SlotSource = Annotated[SlotNone | SlotFilled, Field(discriminator="kind")]


class Slot(_Strict):
    slot: SectionId
    alt: Annotated[str, StringConstraints(max_length=160)]
    source: SlotSource


class BundleStructure(_Strict):
    """The shape and the per-field limits: what the JSON Schema of the contract can say."""

    version: Literal[1]
    meta: Meta
    layout: Layout
    pages: Annotated[list[Page], Field(min_length=1, max_length=MAX_PAGES)]
    css: Css
    js: Js
    assets: Annotated[list[Slot], Field(max_length=MAX_SLOTS)]


@dataclass(frozen=True)
class BundleError:
    """A contract error as the shared corpus pins it: a stable `code` and a dotted `path`."""

    code: str
    path: str  # dotted, numeric array indices; "" is the root


def cross_rule_errors(bundle: BundleStructure) -> list[BundleError]:
    """The rules JSON Schema cannot express, in document order. Call on a valid structure."""
    out: list[BundleError] = []
    seen: set[str] = set()

    def check(sec: Section, at: str) -> None:
        if sec.id in seen:
            out.append(BundleError("duplicate_section_id", f"{at}.id"))
        seen.add(sec.id)
        if _FORBIDDEN_TAG.search(sec.html):
            out.append(BundleError("html_forbidden_tag", f"{at}.html"))

    if bundle.layout.header is not None:
        check(bundle.layout.header, "layout.header")
    if bundle.layout.footer is not None:
        check(bundle.layout.footer, "layout.footer")
    paths: set[str] = set()
    for i, page in enumerate(bundle.pages):
        if i == 0 and page.path != "/":
            out.append(BundleError("first_page_not_home", "pages.0.path"))
        if page.path in paths:
            out.append(BundleError("duplicate_page_path", f"pages.{i}.path"))
        paths.add(page.path)
        for j, sec in enumerate(page.sections):
            check(sec, f"pages.{i}.sections.{j}")
    slots: set[str] = set()
    for i, slot in enumerate(bundle.assets):
        if slot.slot in slots:
            out.append(BundleError("duplicate_slot", f"assets.{i}.slot"))
        slots.add(slot.slot)
    if bundle_size(bundle) > MAX_BUNDLE_BYTES:
        out.append(BundleError("total_too_large", ""))
    return out


class Bundle(BundleStructure):
    """A valid bundle: structure plus the cross rules. This is the type everything else takes."""

    @model_validator(mode="after")
    def _cross_rules(self) -> Bundle:
        errors = cross_rule_errors(self)
        if errors:
            raise ValueError("; ".join(f"{e.code} at {e.path or '(root)'}" for e in errors))
        return self


_TAGS = {"none", "upload", "offering", "generated"}
_TYPE_CODES = {
    "missing": "required",
    "extra_forbidden": "unknown_field",
    "string_too_short": "too_short",
    "string_too_long": "too_long",
    "too_short": "too_few",
    "too_long": "too_many",
    "string_pattern_mismatch": "pattern",
    "literal_error": "invalid_value",
    "union_tag_invalid": "invalid_value",
    "union_tag_not_found": "required",
}
_SIZE_CODES = {"html_too_large", "css_too_large", "js_too_large"}


def _structure_errors(err: ValidationError) -> list[BundleError]:
    out: list[BundleError] = []
    for item in err.errors():
        loc = [
            str(p)
            for i, p in enumerate(item["loc"])
            if not (i and item["loc"][i - 1] == "source" and p in _TAGS)
        ]
        kind = item["type"]
        if kind in ("union_tag_invalid", "union_tag_not_found"):
            loc.append("kind")
        code = kind if kind in _SIZE_CODES else _TYPE_CODES.get(kind, "invalid_type")
        found = BundleError(code, ".".join(loc))
        if found not in out:
            out.append(found)
    return out


def validate_bundle(doc: Any) -> tuple[Bundle | None, list[BundleError]]:
    """Validate any JSON value; returns the bundle or the contract errors (never raises)."""
    try:
        structure = BundleStructure.model_validate(doc)
    except ValidationError as err:
        return None, _structure_errors(err)
    errors = cross_rule_errors(structure)
    if errors:
        return None, errors
    return Bundle.model_validate(doc), []


def section_list(bundle: BundleStructure) -> list[Section]:
    """Every section of the bundle: layout header and footer first, then each page in order."""
    out: list[Section] = []
    if bundle.layout.header is not None:
        out.append(bundle.layout.header)
    if bundle.layout.footer is not None:
        out.append(bundle.layout.footer)
    for page in bundle.pages:
        out.extend(page.sections)
    return out


def canonical_json(bundle: BundleStructure) -> str:
    """The bundle's canonical serialisation: compact, key order as declared, no ASCII escaping."""
    return json.dumps(bundle.model_dump(mode="json"), separators=(",", ":"), ensure_ascii=False)


def bundle_size(bundle: BundleStructure) -> int:
    return len(canonical_json(bundle).encode("utf-8"))


# --- patch ops ---------------------------------------------------------------------------------


class OpReplace(_Strict):
    op: Literal["replace"]
    page: PagePath = "/"
    id: SectionId
    html: Html


class OpAddAfter(_Strict):
    op: Literal["add_after"]
    page: PagePath = "/"
    after_id: SectionId | None  # None puts the new section first
    id: SectionId
    html: Html


class OpRemove(_Strict):
    op: Literal["remove"]
    page: PagePath = "/"
    id: SectionId


class OpReorder(_Strict):
    op: Literal["reorder"]
    page: PagePath = "/"
    ids: Annotated[list[SectionId], Field(min_length=1, max_length=MAX_SECTIONS_PER_PAGE)]


class OpAddPage(_Strict):
    op: Literal["add_page"]
    page: Page


class OpRemovePage(_Strict):
    op: Literal["remove_page"]
    path: PagePath


class OpSetLayout(_Strict):
    """Only the parts the op names change (`header` absent is not `header: null`, which removes it)."""

    op: Literal["set_layout"]
    header: Section | None = None
    footer: Section | None = None


class OpCssAppend(_Strict):
    op: Literal["css_append"]
    css: Css


class OpCssReplace(_Strict):
    op: Literal["css_replace"]
    css: Css


class OpJsReplace(_Strict):
    op: Literal["js_replace"]
    js: Js


class OpSetMeta(_Strict):
    op: Literal["set_meta"]
    meta: PartialMeta


class OpSetSlot(_Strict):
    op: Literal["set_slot"]
    slot: Slot


Op = Annotated[
    OpReplace
    | OpAddAfter
    | OpRemove
    | OpReorder
    | OpAddPage
    | OpRemovePage
    | OpSetLayout
    | OpCssAppend
    | OpCssReplace
    | OpJsReplace
    | OpSetMeta
    | OpSetSlot,
    Field(discriminator="op"),
]


class Patch(_Strict):
    base_version: UUID
    ops: Annotated[list[Op], Field(min_length=1, max_length=MAX_OPS)]
