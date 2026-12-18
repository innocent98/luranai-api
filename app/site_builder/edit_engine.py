"""The edit engine: apply EditOps to a SiteSpec, and judge whether the result is safe.

A Python port of the renderer repo's `applyEditOps` (`src/edit/apply.ts`) and `evaluateEditSafety`
(`src/spec/safety.ts`), proven against the shared corpus (`tests/site_builder/contract_corpus/ops`,
`tests/site_builder/test_edit_engine_parity.py`): same `(code, opIndex, path)` errors, same result
spec (defaults included), same safety verdict.

Guarantees (the same as the TypeScript engine):
* Pure: the input spec is never mutated; a deep copy is edited.
* Atomic: any failure returns `ok=False` and the caller keeps the original.
* Addressed by id, never by array index. `id` and `type` of a section can never change.
* Strict: unknown property names are errors (not silently dropped), and the WHOLE result is
  re-validated against the contract, so an op can never store what the contract forbids.
* No op may leave a NEW dangling `anchor` action behind.

Conventions: in `props`, `meta`, `contact`, `footer`, `chat` a `null` value clears that optional
field; arrays are replaced whole, never merged.

Stable error codes (pinned by the corpus): `no_ops`, `malformed_op`, `unknown_field`,
`section_not_found`, `page_not_found`, `after_section_not_found`, `immutable_field`,
`invalid_section`, `last_section`, `self_move`, `home_page_protected`, `dangling_anchor`, plus every
contract code for whole-spec failures after the ops ran (`nav_target_missing`, `unsafe_url`, ...).
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

from app.site_builder.contract.validate import (
    ContractError,
    _walk,
    apply_defaults,
    edit_ops_schema,
    site_spec_schema,
    validate_site_spec,
)

MAX_OPS = 12  # the contract's own limit (edit-ops.schema.json)


@dataclass(frozen=True)
class ApplyError:
    code: str
    op_index: int | None  # None = a whole-spec failure after every op ran
    message: str
    path: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "code": self.code,
            "op_index": self.op_index,
            "message": self.message,
        }
        if self.path is not None:
            out["path"] = self.path
        return out


@dataclass
class ApplyResult:
    ok: bool
    spec: dict[str, Any] | None = None
    errors: list[ApplyError] = field(default_factory=list)


class _OpError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _fail(code: str, message: str) -> Exception:
    return _OpError(code, message)


# --- what the schema says, read once --------------------------------------------------------------


@lru_cache(maxsize=1)
def _section_branches() -> dict[str, dict[str, Any]]:
    """`type` -> the schema of that section type (its keys are what `update_section` may touch)."""
    branches = site_spec_schema()["properties"]["pages"]["items"]["properties"]["sections"][
        "items"
    ]["oneOf"]
    return {b["properties"]["type"]["const"]: b for b in branches}


@lru_cache(maxsize=1)
def _op_schema() -> dict[str, Any]:
    return edit_ops_schema()["properties"]["ops"]["items"]


def _keys_of(schema_path: tuple[str, ...]) -> frozenset[str]:
    node: Any = site_spec_schema()
    for part in schema_path:
        node = node["properties"][part]
    return frozenset(node["properties"])


# Derived from the schema so they can never drift (the TS engine does the same from zod).
def _theme_keys() -> frozenset[str]:
    return _keys_of(("theme",))


def _palette_keys() -> frozenset[str]:
    return _keys_of(("theme", "palette"))


def _meta_keys() -> frozenset[str]:
    return _keys_of(("meta",))


def _contact_keys() -> frozenset[str]:
    return _keys_of(("contact",))


def _footer_keys() -> frozenset[str]:
    return _keys_of(("footer",))


def _chat_keys() -> frozenset[str]:
    return _keys_of(("chat",))


def _assert_known(obj: dict[str, Any], allowed: frozenset[str], what: str) -> None:
    bad = [k for k in obj if k not in allowed]
    if bad:
        names = ", ".join(f'"{b}"' for b in bad)
        raise _fail(
            "unknown_field",
            f"{what}: unknown field(s) {names}. Allowed: {', '.join(sorted(allowed))}",
        )


def _merge_into(target: dict[str, Any], patch: dict[str, Any]) -> None:
    """Shallow-merge `patch` onto `target`; `None` (JSON null) deletes the key."""
    for key, value in patch.items():
        if value is None:
            target.pop(key, None)
        else:
            target[key] = value


# --- locating -------------------------------------------------------------------------------------


def _locate(draft: dict[str, Any], section_id: str) -> tuple[int, int]:
    for pi, page in enumerate(draft["pages"]):
        for si, section in enumerate(page["sections"]):
            if section["id"] == section_id:
                return pi, si
    raise _fail("section_not_found", f'no section with id "{section_id}"')


def _find_page(draft: dict[str, Any], page_id: str) -> dict[str, Any]:
    for page in draft["pages"]:
        if page["id"] == page_id:
            return page
    raise _fail("page_not_found", f'no page with id "{page_id}"')


def _insert_index(sections: list[dict[str, Any]], after: str | None) -> int:
    if after is None:
        return 0
    for i, section in enumerate(sections):
        if section["id"] == after:
            return i + 1
    raise _fail("after_section_not_found", f'afterSectionId "{after}" is not on that page')


def _issues(errors: list[ContractError]) -> str:
    return "; ".join(f"{e.path or '(root)'}: {e.code}" for e in errors)


# --- one op ---------------------------------------------------------------------------------------


def _apply_one(draft: dict[str, Any], op: dict[str, Any]) -> None:
    name = op["op"]
    if name == "update_section":
        pi, si = _locate(draft, op["sectionId"])
        section = draft["pages"][pi]["sections"][si]
        props = dict(op["props"])
        for key in ("id", "type"):
            if key in props:
                if props[key] != section[key]:
                    raise _fail(
                        "immutable_field",
                        f'"{key}" of a section can never be changed (section "{op["sectionId"]}")',
                    )
                del props[key]
        branch = _section_branches()[section["type"]]
        _assert_known(
            props,
            frozenset(branch["properties"]),
            f'section "{op["sectionId"]}" ({section["type"]})',
        )
        merged = copy.deepcopy(section)
        _merge_into(merged, props)
        problems: list[ContractError] = []
        _walk(merged, branch, "", problems)
        if problems:
            raise _fail(
                "invalid_section",
                f'section "{op["sectionId"]}" would be invalid: {_issues(problems)}',
            )
        draft["pages"][pi]["sections"][si] = apply_defaults(merged, branch)
    elif name == "add_section":
        page = _find_page(draft, op["pageId"])
        at = _insert_index(page["sections"], op["afterSectionId"])
        page["sections"].insert(at, copy.deepcopy(op["section"]))
    elif name == "remove_section":
        pi, si = _locate(draft, op["sectionId"])
        sections = draft["pages"][pi]["sections"]
        if len(sections) == 1:
            raise _fail(
                "last_section",
                f'cannot remove "{op["sectionId"]}": a page needs at least one section',
            )
        del sections[si]
    elif name == "move_section":
        from_pi, from_si = _locate(draft, op["sectionId"])
        if op["afterSectionId"] == op["sectionId"]:
            raise _fail("self_move", "a section cannot be moved after itself")
        from_sections = draft["pages"][from_pi]["sections"]
        section = from_sections.pop(from_si)
        if op["afterSectionId"] is None:
            from_sections.insert(0, section)
            return
        to_pi, _ = _locate(draft, op["afterSectionId"])
        to_sections = draft["pages"][to_pi]["sections"]
        idx = next(i for i, s in enumerate(to_sections) if s["id"] == op["afterSectionId"])
        to_sections.insert(idx + 1, section)
    elif name == "set_theme":
        raw = op["theme"]
        _assert_known(raw, _theme_keys(), "theme")
        theme = draft["theme"]
        for key, value in raw.items():
            if key != "palette":
                theme[key] = copy.deepcopy(value)
        if "palette" in raw:
            theme["palette"] = {**theme.get("palette", {}), **copy.deepcopy(raw["palette"])}
    elif name == "set_theme_palette":
        _assert_known(op["palette"], _palette_keys(), "palette")
        theme = draft["theme"]
        theme["palette"] = {**theme.get("palette", {}), **copy.deepcopy(op["palette"])}
    elif name == "update_meta":
        _assert_known(op["meta"], _meta_keys(), "meta")
        _merge_into(draft["meta"], copy.deepcopy(op["meta"]))
    elif name == "set_header_cta":
        if op["cta"] is None:
            draft.pop("headerCta", None)
        else:
            draft["headerCta"] = copy.deepcopy(op["cta"])
    elif name == "update_site":
        if op.get("contact"):
            _assert_known(op["contact"], _contact_keys(), "contact")
            _merge_into(draft["contact"], copy.deepcopy(op["contact"]))
        if op.get("footer"):
            _assert_known(op["footer"], _footer_keys(), "footer")
            _merge_into(draft["footer"], copy.deepcopy(op["footer"]))
        if op.get("chat"):
            _assert_known(op["chat"], _chat_keys(), "chat")
            _merge_into(draft["chat"], copy.deepcopy(op["chat"]))
        if op.get("nav"):
            draft["nav"] = copy.deepcopy(op["nav"])
    elif name == "add_page":
        draft["pages"].append(copy.deepcopy(op["page"]))
    elif name == "remove_page":
        pages = draft["pages"]
        i = next((i for i, p in enumerate(pages) if p["id"] == op["pageId"]), -1)
        if i < 0:
            raise _fail("page_not_found", f'no page with id "{op["pageId"]}"')
        if pages[i]["slug"] == "":
            raise _fail("home_page_protected", "the home page cannot be removed")
        removed = pages.pop(i)
        # Keep nav consistent: drop entries that pointed at the removed page.
        draft["nav"] = [n for n in draft["nav"] if n["pageSlug"] != removed["slug"]]


def _anchor_targets(value: Any, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(value, list):
        for item in value:
            _anchor_targets(item, out)
    elif isinstance(value, dict):
        if value.get("kind") == "anchor" and isinstance(value.get("sectionId"), str):
            out.add(value["sectionId"])
        for item in value.values():
            _anchor_targets(item, out)
    return out


def _section_ids(spec: dict[str, Any]) -> set[str]:
    return {s["id"] for p in spec["pages"] for s in p["sections"]}


def _precheck_theme_keys(op: dict[str, Any]) -> None:
    """Typos in theme keys are reported before the shape check (the schema would call them
    `malformed_op`; the engine's contract is `unknown_field`)."""
    if op.get("op") == "set_theme" and isinstance(op.get("theme"), dict):
        _assert_known(op["theme"], _theme_keys(), "theme")
        if isinstance(op["theme"].get("palette"), dict):
            _assert_known(op["theme"]["palette"], _palette_keys(), "palette")
    if op.get("op") == "set_theme_palette" and isinstance(op.get("palette"), dict):
        _assert_known(op["palette"], _palette_keys(), "palette")


def apply_edit_ops(spec: dict[str, Any], ops: list[Any]) -> ApplyResult:
    """Apply `ops` to a valid, parsed spec. Returns the new, fully validated spec or the errors."""
    if not isinstance(ops, list) or len(ops) == 0:
        return ApplyResult(False, errors=[ApplyError("no_ops", None, "no ops given")])
    draft = copy.deepcopy(spec)

    for i, raw in enumerate(ops):
        if isinstance(raw, dict):
            try:
                _precheck_theme_keys(raw)
            except _OpError as exc:
                return ApplyResult(
                    False, errors=[ApplyError(exc.code, i, f"{raw.get('op')}: {exc}")]
                )
        problems: list[ContractError] = []
        if not isinstance(raw, dict):
            problems.append(ContractError("invalid_type", "", "an op must be an object"))
        else:
            _walk(raw, _op_schema(), "", problems)
        if problems:
            name = raw.get("op") if isinstance(raw, dict) else "?"
            return ApplyResult(
                False,
                errors=[
                    ApplyError("malformed_op", i, f'malformed "{name}" op: {_issues(problems)}')
                ],
            )
        try:
            _apply_one(draft, raw)
        except _OpError as exc:
            return ApplyResult(False, errors=[ApplyError(exc.code, i, f"{raw['op']}: {exc}")])

    faults = validate_site_spec(draft)
    if faults:
        return ApplyResult(
            False, errors=[ApplyError(f.code, None, f.message or f.code, f.path) for f in faults]
        )
    result = apply_defaults(draft)

    # No op may introduce a NEW dangling anchor (pre-existing ones are not our problem).
    before = _anchor_targets(spec)
    ids_before = _section_ids(spec)
    ids_after = _section_ids(result)
    dangling = sorted(
        t
        for t in _anchor_targets(result)
        if t not in ids_after and (t not in before or t in ids_before)
    )
    if dangling:
        return ApplyResult(
            False,
            errors=[
                ApplyError(
                    "dangling_anchor",
                    None,
                    f"anchor action(s) would point at missing section(s): {', '.join(dangling)}",
                )
            ],
        )
    return ApplyResult(True, spec=result)


# --- safety verdict -------------------------------------------------------------------------------

# Text that must never appear in a site: markup, script URLs. Applies to strings NEW in the result.
_UNSAFE_TEXT = re.compile(
    r"<\s*/?\s*[a-z!][^>]*>|javascript:|data:text/html|\bon[a-z]+\s*=\s*[\"'a-z(]", re.IGNORECASE
)


def _collect_strings(value: Any, out: dict[str, None] | None = None) -> dict[str, None]:
    out = {} if out is None else out
    if isinstance(value, str):
        out[value] = None
    elif isinstance(value, list):
        for item in value:
            _collect_strings(item, out)
    elif isinstance(value, dict):
        for item in value.values():
            _collect_strings(item, out)
    return out


def new_unsafe_strings(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """The offending strings the edit introduced, if any."""
    old = _collect_strings(before)
    from app.site_builder.grounding import fold
    from app.site_builder.linter import _HOSTILE_RE

    # The renderer's own pattern (parity corpus) PLUS the generation lint's, applied to folded text
    # (it also catches `javascript :`, `data: text/html`, `alert(` and injection residue).
    return [
        s
        for s in _collect_strings(after)
        if s not in old and (_UNSAFE_TEXT.search(s) or _HOSTILE_RE.search(fold(s)))
    ]


def removed_section_count(before: dict[str, Any], after: dict[str, Any]) -> int:
    keep = _section_ids(after)
    return sum(1 for p in before["pages"] for s in p["sections"] if s["id"] not in keep)


def _https_host(value: str) -> str | None:
    """Normalised hostname of an absolute https URL (userinfo ignored, trailing dot stripped)."""
    if not re.match(r"^https://", value, re.IGNORECASE):
        return None
    try:
        host = urlsplit(value).hostname
    except ValueError:
        return None
    return host.lower().rstrip(".") if host else None


def _host_counts(value: Any, out: dict[str, int] | None = None) -> dict[str, int]:
    """Every https URL occurrence per host (50 identical links count as 50)."""
    out = {} if out is None else out
    if isinstance(value, str):
        host = _https_host(value)
        if host:
            out[host] = out.get(host, 0) + 1
    elif isinstance(value, list):
        for item in value:
            _host_counts(item, out)
    elif isinstance(value, dict):
        for item in value.values():
            _host_counts(item, out)
    return out


def bulk_link_rewrite_host(before: dict[str, Any], after: dict[str, Any]) -> str | None:
    """An edit that makes 2+ more URLs on a host the site did not use before (images count too)."""
    seen = _host_counts(before)
    for host, n in _host_counts(after).items():
        if host not in seen and n >= 2:
            return host
    return None


def evaluate_edit_safety(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """`{"verdict": "ok"}`, `needs_confirmation` (mass delete), or `refused` (bulk link rewrite,
    unsafe text). Priority when several apply: mass_delete, bulk_link_rewrite, unsafe_text."""
    gone = removed_section_count(before, after)
    total = sum(len(p["sections"]) for p in before["pages"])
    # All three are computed independently; `also` lists every OTHER one that applies, so a caller
    # that waives the mass-delete confirmation can still see (and refuse on) the rest.
    mass = gone >= 3 and gone * 2 >= total
    host = bulk_link_rewrite_host(before, after)
    unsafe = new_unsafe_strings(before, after)
    found: list[dict[str, Any]] = []
    if mass:
        found.append(
            {
                "verdict": "needs_confirmation",
                "code": "mass_delete",
                "removed": gone,
                "total": total,
            }
        )
    if host:
        found.append({"verdict": "refused", "code": "bulk_link_rewrite", "host": host})
    if unsafe:
        found.append({"verdict": "refused", "code": "unsafe_text", "strings": unsafe})
    if not found:
        return {"verdict": "ok"}
    primary = dict(found[0])
    primary["also"] = [f["code"] for f in found[1:]]
    return primary
