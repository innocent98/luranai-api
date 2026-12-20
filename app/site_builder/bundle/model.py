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
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_serializer,
    model_validator,
)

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
_LANG_PATTERN = r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"


def _max_bytes(limit: int):
    def check(value: str) -> str:
        if len(value.encode("utf-8")) > limit:
            raise ValueError(f"must be at most {limit} bytes")
        return value

    return AfterValidator(check)


SectionId = Annotated[str, StringConstraints(pattern=_ID_PATTERN)]
PagePath = Annotated[str, StringConstraints(pattern=_PATH_PATTERN, max_length=60)]
Html = Annotated[str, _max_bytes(MAX_SECTION_HTML_BYTES)]
Css = Annotated[str, _max_bytes(MAX_CSS_BYTES)]
Js = Annotated[str, _max_bytes(MAX_JS_BYTES)]
Title = Annotated[str, StringConstraints(max_length=70)]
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
    ref: Annotated[str, StringConstraints(min_length=1, max_length=500)]


SlotSource = Annotated[SlotNone | SlotFilled, Field(discriminator="kind")]


class Slot(_Strict):
    slot: SectionId
    alt: Annotated[str, StringConstraints(max_length=160)]
    source: SlotSource


class Bundle(_Strict):
    version: Literal[1]
    meta: Meta
    layout: Layout
    pages: Annotated[list[Page], Field(min_length=1, max_length=MAX_PAGES)]
    css: Css
    js: Js
    assets: Annotated[list[Slot], Field(max_length=MAX_SLOTS)]

    @model_validator(mode="after")
    def _cross_rules(self) -> Bundle:
        if self.pages[0].path != "/":
            raise ValueError("first page must be the home page at path '/'")
        paths = [p.path for p in self.pages]
        if len(set(paths)) != len(paths):
            raise ValueError("duplicate page path")
        ids = [s.id for s in section_list(self)]
        seen: set[str] = set()
        for sid in ids:
            if sid in seen:
                raise ValueError(f"duplicate section id '{sid}'")
            seen.add(sid)
        slots = [a.slot for a in self.assets]
        if len(set(slots)) != len(slots):
            raise ValueError("duplicate slot")
        if bundle_size(self) > MAX_BUNDLE_BYTES:
            raise ValueError(f"total size exceeds {MAX_BUNDLE_BYTES} bytes")
        return self


def section_list(bundle: Bundle) -> list[Section]:
    """Every section of the bundle: layout header and footer first, then each page in order."""
    out: list[Section] = []
    if bundle.layout.header is not None:
        out.append(bundle.layout.header)
    if bundle.layout.footer is not None:
        out.append(bundle.layout.footer)
    for page in bundle.pages:
        out.extend(page.sections)
    return out


def canonical_json(bundle: Bundle) -> str:
    """The bundle's canonical serialisation: compact, key order as declared, no ASCII escaping."""
    return json.dumps(bundle.model_dump(mode="json"), separators=(",", ":"), ensure_ascii=False)


def bundle_size(bundle: Bundle) -> int:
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
