"""The text format the model writes, and the readers that turn it into a bundle or a patch.

Why not JSON: a site is mostly HTML, and HTML inside a JSON string costs output tokens in escapes, breaks
on one stray quote and cannot be used until the whole object has arrived. The model instead writes plain
text in which a line that starts with `@@` opens a block and everything up to the next such line is that
block's body:

    @@meta
    {"title": "Ada's Kitchen", "description": "Home cooking in Lagos.", "lang": "en"}
    @@header id=site-header
    <div class="bar">...</div>
    @@page path=/ title="Home" description="Home cooking in Lagos."
    @@section id=hero
    <div class="wrap">...</div>
    @@section id=menu
    ...
    @@css
    :root{--ink:#222}
    @@js
    (function(){...})();
    @@reply
    I built a three page site and left out opening hours because I do not know them.
    @@end

HTML, CSS and JavaScript never start a line with `@@` (CSS at-rules are `@media`, `@keyframes`), so the
marker is unambiguous. A block is handed over the moment the next one starts, so a section can be checked
and announced while the rest is still being written; text of the `reply` block is forwarded as it arrives.
`@@end` closes the answer: an answer without it was cut off.

The same reader serves edits (`replace`, `add_after`, `remove`, `reorder`, `add_page`, `remove_page`,
`header`, `footer`, `remove_header`, `remove_footer`, `css_append`, `css_replace`, `js_replace`,
`meta`, `slot`, `reply`), which `ops_from_blocks` turns into the patch ops of plan section 2.2.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.site_builder.bundle.model import Bundle, Patch, validate_bundle
from app.site_builder.bundle.video import expand_videos

# blocks whose body is page markup: a video marker in them gets its player here, before anything reads it
_MARKUP_KINDS = frozenset({"section", "header", "footer", "replace", "add_after"})
_DIRECTIVE = re.compile(r"^@@([a-z_]+)(?:[ \t]+(.*))?$")
_ATTR = re.compile(r'([a-z_]+)=(?:"((?:[^"\\]|\\.)*)"|(\S+))')
_DATA_SLOT = re.compile(
    r"<img\b[^>]*?\bdata-slot\s*=\s*[\"']([a-z][a-z0-9-]{1,40})[\"'][^>]*>", re.I
)
_ALT = re.compile(r"\balt\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.I)

BUILD_KINDS = frozenset(
    {"meta", "header", "footer", "page", "section", "css", "js", "slot", "reply", "end"}
)
EDIT_KINDS = frozenset(
    {
        "replace",
        "add_after",
        "remove",
        "reorder",
        "add_page",
        "remove_page",
        "header",
        "footer",
        "remove_header",
        "remove_footer",
        "section",
        "css_append",
        "css_replace",
        "js_replace",
        "meta",
        "slot",
        "plan",
        "reply",
        "end",
    }
)


@dataclass
class Block:
    kind: str
    attrs: dict[str, str]
    body: str
    line: int


@dataclass(frozen=True)
class Problem:
    """Something wrong with the model's answer, in words the model can act on in its repair turn."""

    code: str
    message: str
    page: str | None = None
    section_id: str | None = None


def _attrs(raw: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _ATTR.finditer(raw or ""):
        value = m.group(2) if m.group(2) is not None else m.group(3)
        out[m.group(1)] = value.replace('\\"', '"').replace("\\\\", "\\")
    return out


class DirectiveParser:
    """Incremental reader: `feed` text as it streams, `finish` at the end.

    `on_block(block)` runs when a block is complete; `on_reply(text)` receives the body of `reply`
    blocks as it arrives (a line that might still turn out to be a directive is held back until the
    line is complete)."""

    def __init__(
        self,
        on_block: Callable[[Block], None] | None = None,
        on_reply: Callable[[str], None] | None = None,
    ) -> None:
        self._on_block = on_block
        self._on_reply = on_reply
        self._buf = ""
        self._sent = ""  # the part of the current line already forwarded as reply text
        self._cur: Block | None = None
        self._lines: list[str] = []
        self._line_no = 0
        self.blocks: list[Block] = []
        self.preamble = ""  # text before the first directive (a model that chats first)
        self.ended = False

    def feed(self, text: str) -> None:
        if self.ended or not text:
            return
        self._buf += text
        while not self.ended:
            nl = self._buf.find("\n")
            if nl < 0:
                break
            line, self._buf = self._buf[:nl], self._buf[nl + 1 :]
            self._line(line.rstrip("\r"))
        if not self.ended:
            self._forward_partial()

    def finish(self) -> None:
        if self._buf and not self.ended:
            rest, self._buf = self._buf, ""
            self._line(rest.rstrip("\r"))
        self._close()

    # -- internals ---------------------------------------------------------------------------

    def _line(self, rest: str) -> None:
        self._line_no += 1
        sent, self._sent = self._sent, ""
        if not sent:
            found = _DIRECTIVE.match(rest.rstrip())
            if found:
                self._open(found.group(1), found.group(2))
                return
        text = sent + rest
        if self._cur is None:
            self.preamble += text + "\n"
            return
        self._lines.append(text)
        if self._cur.kind == "reply" and self._on_reply is not None:
            self._on_reply(rest + "\n")

    def _forward_partial(self) -> None:
        if (
            self._cur is not None
            and self._cur.kind == "reply"
            and self._on_reply is not None
            and self._buf
            and (self._sent or not self._buf.startswith("@"))
        ):
            self._on_reply(self._buf)
            self._sent += self._buf
            self._buf = ""

    def _open(self, kind: str, rest: str | None) -> None:
        self._close()
        self._cur = Block(kind=kind, attrs=_attrs(rest), body="", line=self._line_no)
        self._lines = []
        if kind == "end":
            self._close()
            self.ended = True

    def _close(self) -> None:
        block, self._cur = self._cur, None
        if block is None:
            return
        block.body = "\n".join(self._lines).strip("\n").strip()
        if block.kind in _MARKUP_KINDS:
            block.body = expand_videos(block.body)
        self._lines = []
        self.blocks.append(block)
        if self._on_block is not None:
            self._on_block(block)


def parse_directives(text: str) -> DirectiveParser:
    parser = DirectiveParser()
    parser.feed(text)
    parser.finish()
    return parser


def reply_text(blocks: list[Block]) -> str:
    return "\n\n".join(b.body for b in blocks if b.kind == "reply" and b.body).strip()


def plan_text(blocks: list[Block]) -> str:
    """The one-line `@@plan` of an edit answer (what it is about to change), on one line, at most 200
    characters ("" when the answer has none)."""
    body = next((b.body for b in blocks if b.kind == "plan" and b.body.strip()), "")
    return " ".join(body.split())[:200]


# -- building a bundle ---------------------------------------------------------------------------


def slots_in(html: str) -> list[tuple[str, str]]:
    """(slot, alt) for each `<img data-slot>` in `html`."""
    out: list[tuple[str, str]] = []
    for m in _DATA_SLOT.finditer(html):
        alt = _ALT.search(m.group(0))
        out.append((m.group(1), ((alt.group(1) or alt.group(2) or "") if alt else "")[:160]))
    return out


def _json_body(block: Block, problems: list[Problem]) -> dict[str, Any] | None:
    try:
        value = json.loads(block.body)
    except ValueError as exc:
        problems.append(
            Problem("bad_json", f"the body of @@{block.kind} must be one JSON object ({exc})")
        )
        return None
    if not isinstance(value, dict):
        problems.append(Problem("bad_json", f"the body of @@{block.kind} must be a JSON object"))
        return None
    return value


def assemble_bundle(blocks: list[Block]) -> tuple[dict[str, Any], list[Problem]]:
    """The bundle document the blocks describe, and everything wrong with how it was written.

    Never raises. `validate_bundle` (the contract) runs on the result by the caller: this only maps
    blocks to fields and reports what it could not map."""
    problems: list[Problem] = []
    meta: dict[str, Any] | None = None
    header: dict[str, str] | None = None
    footer: dict[str, str] | None = None
    pages: list[dict[str, Any]] = []
    css: list[str] = []
    js: list[str] = []
    declared: dict[str, str] = {}
    for block in blocks:
        kind = block.kind
        if kind == "meta":
            if meta is not None:
                problems.append(Problem("duplicate_block", "there is more than one @@meta block"))
            meta = _json_body(block, problems)
        elif kind in ("header", "footer"):
            section = {"id": block.attrs.get("id") or f"site-{kind}", "html": block.body}
            if kind == "header":
                header = section
            else:
                footer = section
        elif kind == "page":
            pages.append(
                {
                    "path": block.attrs.get("path", ""),
                    "title": block.attrs.get("title", ""),
                    "description": block.attrs.get("description", ""),
                    "sections": [],
                }
            )
        elif kind == "section":
            if not pages:
                problems.append(
                    Problem(
                        "section_outside_page",
                        f"section '{block.attrs.get('id', '?')}' comes before any @@page line",
                        section_id=block.attrs.get("id"),
                    )
                )
                continue
            pages[-1]["sections"].append({"id": block.attrs.get("id", ""), "html": block.body})
        elif kind == "css":
            css.append(block.body)
        elif kind == "js":
            js.append(block.body)
        elif kind == "slot":
            slot_id = block.attrs.get("id", "")
            if slot_id:
                declared[slot_id] = block.attrs.get("alt", "")[:160]
        elif kind in ("reply", "end", "plan"):
            continue
        else:
            problems.append(Problem("unknown_block", f"unknown block @@{kind} (line {block.line})"))

    if meta is None:
        problems.append(Problem("missing_meta", "there is no @@meta block with the site title"))
    if not pages:
        problems.append(Problem("missing_pages", "there is no @@page block"))

    assets: list[dict[str, Any]] = []
    seen: set[str] = set()
    every = [s for p in pages for s in p["sections"]] + [s for s in (header, footer) if s]
    for section in every:
        for slot_id, alt in slots_in(section["html"]):
            if slot_id not in seen:
                seen.add(slot_id)
                assets.append(
                    {
                        "slot": slot_id,
                        "alt": declared.get(slot_id) or alt,
                        "source": {"kind": "none"},
                    }
                )
    doc = {
        "version": 1,
        "meta": meta if meta is not None else {},
        "layout": {"header": header, "footer": footer},
        "pages": pages,
        "css": "\n".join(css),
        "js": "\n".join(js),
        "assets": assets,
    }
    return doc, problems


def contract_problems(doc: dict[str, Any]) -> tuple[Bundle | None, list[Problem]]:
    """Run the contract on an assembled document; every error becomes a Problem naming its place."""
    bundle, errors = validate_bundle(doc)
    return bundle, [
        Problem("contract", f"{e.code} at {e.path or '(whole bundle)'}") for e in errors
    ]


# -- editing a bundle ----------------------------------------------------------------------------


def _attr_ids(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def ops_from_blocks(blocks: list[Block]) -> tuple[list[dict[str, Any]], list[Problem]]:
    """Patch ops (plan 2.2) from edit blocks, in order. Slots used by new markup are added too."""
    ops: list[dict[str, Any]] = []
    problems: list[Problem] = []
    new_page: dict[str, Any] | None = None

    def need(block: Block, *names: str) -> bool:
        missing = [n for n in names if not block.attrs.get(n)]
        if missing:
            problems.append(
                Problem("missing_attribute", f"@@{block.kind} needs {', '.join(missing)}")
            )
        return not missing

    def remember_slots(html: str) -> None:
        for slot_id, alt in slots_in(html):
            ops.append(
                {
                    "op": "set_slot",
                    "slot": {"slot": slot_id, "alt": alt, "source": {"kind": "none"}},
                    "_if_new": True,
                }
            )

    for block in blocks:
        kind, a = block.kind, block.attrs
        if kind != "section":
            new_page = None if kind not in ("reply", "end", "plan") else new_page
        if kind == "replace":
            if need(block, "id"):
                ops.append(
                    {"op": "replace", "page": a.get("page", "/"), "id": a["id"], "html": block.body}
                )
                remember_slots(block.body)
        elif kind == "add_after":
            if need(block, "id"):
                after = a.get("after")
                ops.append(
                    {
                        "op": "add_after",
                        "page": a.get("page", "/"),
                        "after_id": None if after in (None, "", "none", "null") else after,
                        "id": a["id"],
                        "html": block.body,
                    }
                )
                remember_slots(block.body)
        elif kind == "remove":
            if need(block, "id"):
                ops.append({"op": "remove", "page": a.get("page", "/"), "id": a["id"]})
        elif kind == "reorder":
            if need(block, "ids"):
                ops.append(
                    {"op": "reorder", "page": a.get("page", "/"), "ids": _attr_ids(a["ids"])}
                )
        elif kind == "add_page":
            if need(block, "path"):
                new_page = {
                    "path": a["path"],
                    "title": a.get("title", ""),
                    "description": a.get("description", ""),
                    "sections": [],
                }
                ops.append({"op": "add_page", "page": new_page})
        elif kind == "section":
            if new_page is None:
                problems.append(
                    Problem("section_outside_page", "a @@section must follow an @@add_page line")
                )
            elif need(block, "id"):
                new_page["sections"].append({"id": a["id"], "html": block.body})
                remember_slots(block.body)
        elif kind == "remove_page":
            if need(block, "path"):
                ops.append({"op": "remove_page", "path": a["path"]})
        elif kind in ("header", "footer"):
            ops.append(
                {
                    "op": "set_layout",
                    kind: {"id": a.get("id") or f"site-{kind}", "html": block.body},
                }
            )
            remember_slots(block.body)
        elif kind in ("remove_header", "remove_footer"):
            ops.append({"op": "set_layout", kind.split("_", 1)[1]: None})
        elif kind == "css_append":
            ops.append({"op": "css_append", "css": block.body})
        elif kind == "css_replace":
            ops.append({"op": "css_replace", "css": block.body})
        elif kind == "js_replace":
            ops.append({"op": "js_replace", "js": block.body})
        elif kind == "meta":
            value = _json_body(block, problems)
            if value is not None:
                ops.append({"op": "set_meta", "meta": value})
        elif kind == "slot":
            if need(block, "id"):
                ops.append(
                    {
                        "op": "set_slot",
                        "slot": {
                            "slot": a["id"],
                            "alt": a.get("alt", "")[:160],
                            "source": {"kind": "none"},
                        },
                    }
                )
        elif kind in ("reply", "end", "plan"):
            continue
        else:
            problems.append(Problem("unknown_block", f"unknown block @@{kind} (line {block.line})"))
    return ops, problems


def stock_requests(blocks: list[Block]) -> dict[str, str]:
    """`@@slot id=hero-photo alt="..." stock="search words"`: the free stock photos the model asked for, by
    slot id (the last request for a slot wins). The words are trimmed to what a photo search takes.
    """
    out: dict[str, str] = {}
    for block in blocks:
        if block.kind != "slot":
            continue
        slot_id = block.attrs.get("id", "")
        query = " ".join(block.attrs.get("stock", "").split())[:100]
        if slot_id and query:
            out[slot_id] = query
    return out


def owner_image_requests(blocks: list[Block]) -> dict[str, int]:
    """`@@slot id=hero-photo alt="..." use=image-2`: which attached picture the model tied to which picture
    space, as slot id -> picture number (the last request for a space wins; anything that is not a picture
    number is ignored)."""
    out: dict[str, int] = {}
    for block in blocks:
        if block.kind != "slot":
            continue
        slot_id = block.attrs.get("id", "")
        number = _use_number(block.attrs.get("use", ""))
        if slot_id and number:
            out[slot_id] = number
    return out


_USE_NUMBER = re.compile(r"^(?:image[-_ ]?)?(\d{1,2})$", re.I)


def _use_number(raw: str) -> int | None:
    found = _USE_NUMBER.match((raw or "").strip())
    return int(found.group(1)) if found else None


def keep_filled_slots(
    ops: list[dict[str, Any]], filled: dict[str, dict[str, str]]
) -> list[dict[str, Any]]:
    """A `@@slot` block describes a picture (its alt text); it must never empty a slot that already holds a
    picture (an upload, an Offerings photo, an AI picture). The new description is kept, the picture too.
    `filled` maps slot id -> its current source."""
    out: list[dict[str, Any]] = []
    for op in ops:
        if op.get("op") == "set_slot" and op["slot"].get("source", {}).get("kind") == "none":
            current = filled.get(op["slot"]["slot"])
            if current is not None:
                op = {**op, "slot": {**op["slot"], "source": dict(current)}}
        out.append(op)
    return out


def drop_known_slots(ops: list[dict[str, Any]], known: set[str]) -> list[dict[str, Any]]:
    """Remove the `_if_new` slot ops for slots the bundle already has (an upload must not be reset to
    an empty slot by an edit that merely mentions the image), and de-duplicate the rest."""
    out: list[dict[str, Any]] = []
    seen = set(known)
    for op in ops:
        if op.get("_if_new"):
            slot_id = op["slot"]["slot"]
            if slot_id in seen:
                continue
            seen.add(slot_id)
            op = {k: v for k, v in op.items() if k != "_if_new"}
        elif op["op"] == "set_slot":
            seen.add(op["slot"]["slot"])
        out.append(op)
    return out


def build_patch(
    ops: list[dict[str, Any]], base_version: UUID | None = None
) -> tuple[Patch | None, list[Problem]]:
    """Validate ops as a `Patch`; a failure lists each broken op in words."""
    doc = {"base_version": str(base_version or uuid4()), "ops": ops}
    try:
        return Patch.model_validate(doc), []
    except ValidationError as err:
        problems: list[Problem] = []
        for item in err.errors():
            loc = [str(p) for p in item["loc"]]
            where = ""
            if len(loc) >= 2 and loc[0] == "ops" and loc[1].isdigit():
                index = int(loc[1])
                where = f"op {index + 1} ({ops[index].get('op', '?')})" if index < len(ops) else ""
            field_name = loc[-1] if loc else ""
            problems.append(
                Problem("bad_op", f"{where or 'patch'}: {field_name} {item['msg']}".strip())
            )
        deduped = list(dict.fromkeys(problems))
        return None, deduped[:12]


@dataclass
class ParsedAnswer:
    """What a finished model answer contained."""

    blocks: list[Block] = field(default_factory=list)
    reply: str = ""
    complete: bool = False  # it reached @@end
    preamble: str = ""
