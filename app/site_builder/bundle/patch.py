"""Apply a patch (plan 2.2) to a bundle: pure and atomic.

`apply_patch(bundle, patch)` never touches its input. It works on a plain copy, applies the ops in
order (a later op sees the effect of an earlier one), then re-validates the result as a `Bundle` and
re-scans it. Any failure, in any op or in the final checks, raises `PatchError` and nothing else
happens: there is no partially applied state to clean up. The caller (the store) decides what a
`PatchError` means for the user.

Error codes: `missing_section`, `missing_page`, `duplicate_id`, `duplicate_page`, `bad_reorder`,
`last_page`, `last_section`, `too_many_ops`, `empty_patch`, `invalid_bundle` (the result breaks the
contract, for example too many pages or a field over its size cap) and `unsafe_bundle` (the result
fails the safety scan; `findings` lists why).
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.site_builder.bundle.model import MAX_OPS, Bundle, Patch
from app.site_builder.bundle.scan import Finding, scan_bundle


class PatchError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        op_index: int | None = None,
        findings: list[Finding] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.op_index = op_index
        self.findings = findings or []


def _page(doc: dict[str, Any], path: str) -> dict[str, Any]:
    for page in doc["pages"]:
        if page["path"] == path:
            return page
    raise PatchError("missing_page", f"there is no page '{path}'")


def _section_index(page: dict[str, Any], section_id: str) -> int:
    for index, section in enumerate(page["sections"]):
        if section["id"] == section_id:
            return index
    raise PatchError("missing_section", f"page '{page['path']}' has no section '{section_id}'")


def _ids(doc: dict[str, Any], *, skip_layout: str | None = None) -> list[str]:
    out: list[str] = []
    for key in ("header", "footer"):
        part = doc["layout"][key]
        if part is not None and key != skip_layout:
            out.append(part["id"])
    for page in doc["pages"]:
        out.extend(s["id"] for s in page["sections"])
    return out


def _require_free(
    doc: dict[str, Any], new_ids: list[str], *, skip_layout: str | None = None
) -> None:
    taken = set(_ids(doc, skip_layout=skip_layout))
    for new_id in new_ids:
        if new_id in taken:
            raise PatchError("duplicate_id", f"a section with id '{new_id}' already exists")
        taken.add(new_id)


def _apply_op(doc: dict[str, Any], op: Any) -> None:
    kind = op.op
    if kind == "replace":
        page = _page(doc, op.page)
        page["sections"][_section_index(page, op.id)]["html"] = op.html
    elif kind == "add_after":
        page = _page(doc, op.page)
        at = 0 if op.after_id is None else _section_index(page, op.after_id) + 1
        _require_free(doc, [op.id])
        page["sections"].insert(at, {"id": op.id, "html": op.html})
    elif kind == "remove":
        page = _page(doc, op.page)
        index = _section_index(page, op.id)
        if len(page["sections"]) == 1:
            raise PatchError(
                "last_section",
                f"page '{op.page}' would be left with no sections; remove the page or add another first",
            )
        del page["sections"][index]
    elif kind == "reorder":
        page = _page(doc, op.page)
        current = sorted(s["id"] for s in page["sections"])
        if sorted(op.ids) != current:
            raise PatchError(
                "bad_reorder",
                f"reorder must list every section of '{op.page}' exactly once: {current}",
            )
        by_id = {s["id"]: s for s in page["sections"]}
        page["sections"] = [by_id[i] for i in op.ids]
    elif kind == "add_page":
        new = op.page.model_dump(mode="json")
        if any(p["path"] == new["path"] for p in doc["pages"]):
            raise PatchError("duplicate_page", f"page '{new['path']}' already exists")
        _require_free(doc, [s["id"] for s in new["sections"]])
        doc["pages"].append(new)
    elif kind == "remove_page":
        if op.path == "/" or len(doc["pages"]) == 1:
            raise PatchError("last_page", "the home page '/' cannot be removed")
        page = _page(doc, op.path)
        doc["pages"].remove(page)
    elif kind == "set_layout":
        for key in ("header", "footer"):
            if key not in op.model_fields_set:
                continue
            part = getattr(op, key)
            if part is not None:
                _require_free(doc, [part.id], skip_layout=key)
            doc["layout"][key] = None if part is None else part.model_dump(mode="json")
    elif kind == "css_append":
        doc["css"] = f"{doc['css']}\n{op.css}" if doc["css"] else op.css
    elif kind == "css_replace":
        doc["css"] = op.css
    elif kind == "js_replace":
        doc["js"] = op.js
    elif kind == "set_meta":
        for key in op.meta.model_fields_set:
            value = getattr(op.meta, key)
            if value is not None:
                doc["meta"][key] = value
    elif kind == "set_slot":
        slot = op.slot.model_dump(mode="json")
        for index, existing in enumerate(doc["assets"]):
            if existing["slot"] == slot["slot"]:
                doc["assets"][index] = slot
                break
        else:
            doc["assets"].append(slot)
    else:  # pragma: no cover - the discriminated union makes this unreachable
        raise PatchError("invalid_bundle", f"unknown op '{kind}'")


def _summarise(error: ValidationError) -> str:
    parts = []
    for item in error.errors()[:5]:
        where = ".".join(str(p) for p in item["loc"])
        parts.append(f"{where}: {item['msg']}" if where else item["msg"])
    return "; ".join(parts)


def apply_patch(bundle: Bundle, patch: Patch) -> Bundle:
    if not patch.ops:
        raise PatchError("empty_patch", "a patch needs at least one op")
    if len(patch.ops) > MAX_OPS:
        raise PatchError("too_many_ops", f"a patch may hold at most {MAX_OPS} ops")
    doc = bundle.model_dump(mode="json")  # a deep copy: the input is never touched
    for index, op in enumerate(patch.ops):
        try:
            _apply_op(doc, op)
        except PatchError as err:
            err.op_index = index
            err.message = f"op {index + 1} ({op.op}): {err.message}"
            err.args = (err.message,)
            raise
    try:
        result = Bundle.model_validate(doc)
    except ValidationError as err:
        raise PatchError(
            "invalid_bundle", f"the result is not a valid site: {_summarise(err)}"
        ) from err
    findings = scan_bundle(result)
    if findings:
        rules = ", ".join(sorted({f.rule for f in findings}))
        raise PatchError(
            "unsafe_bundle",
            f"the result fails the safety scan ({rules}): {findings[0].message}",
            findings=findings,
        )
    return result
