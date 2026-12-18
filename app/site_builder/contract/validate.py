"""Python implementation of the SiteSpec contract: structure (from the JSON Schema) and cross rules.

Why not `jsonschema`: the contract pins a closed list of error CODES and the dotted PATH of each
fault (`pages.0.sections.2.heading`), identical in the TypeScript renderer and here. The generic
library reports schema-shaped messages and unions as one opaque failure, so this walker follows the
vendored schema itself and emits the contract's `(code, path)` pairs. It is proven against the
shared corpus (`tests/site_builder/test_contract_parity.py`); anything it accepts the renderer accepts.

Layering (same as the TS engine): cross rules (duplicate ids, missing home page, nav targets) are
reported only when the structure is valid.
"""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.site_builder.contract.migrate import migrate_to_latest

SCHEMA_DIR = Path(__file__).parent / "schema"
MAX_ERRORS = 50


@dataclass(frozen=True)
class ContractError:
    code: str
    path: str
    message: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "path": self.path, "message": self.message}

    def __str__(self) -> str:
        return f"{self.path or '(root)'}: {self.code}" + (
            f" ({self.message})" if self.message else ""
        )


@lru_cache(maxsize=8)
def _load(name: str) -> dict[str, Any]:
    return json.loads((SCHEMA_DIR / name).read_text())


def site_spec_schema() -> dict[str, Any]:
    """A private copy (callers may derive from it)."""
    return copy.deepcopy(_load("site-spec.schema.json"))


def brief_schema() -> dict[str, Any]:
    return copy.deepcopy(_load("brief.schema.json"))


def edit_ops_schema() -> dict[str, Any]:
    return copy.deepcopy(_load("edit-ops.schema.json"))


def _utf16_len(value: str) -> int:
    """JavaScript `.length`: the contract's lengths count UTF-16 code units, not code points."""
    return len(value.encode("utf-16-le")) // 2


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and not (isinstance(value, float) and not math.isfinite(value))
    )


_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "number": _is_number,
    "integer": lambda v: _is_number(v) and (isinstance(v, int) or float(v).is_integer()),
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
    "null": lambda v: v is None,
}


def _join(path: str, key: Any) -> str:
    return f"{path}.{key}" if path else str(key)


def _pattern_code(pattern: str) -> str:
    """URL rules get their own codes; every other pattern is a plain `pattern` fault."""
    if "[Mm][Aa][Ii][Ll][Tt][Oo]" in pattern:
        return "unsafe_url"
    if "[Hh][Tt][Tt][Pp][Ss]" in pattern:  # https or a relative path, no mailto/tel/anchor
        return "unsafe_image_src"
    return "pattern"


def _discriminator(branches: list[dict[str, Any]]) -> str | None:
    """The property every branch pins with a `const` (`kind`, `type`), if the union has one."""
    common: set[str] | None = None
    for branch in branches:
        pinned = {k for k, v in (branch.get("properties") or {}).items() if "const" in v}
        common = pinned if common is None else common & pinned
    return next(iter(sorted(common))) if common else None


def _walk(value: Any, schema: dict[str, Any], path: str, out: list[ContractError]) -> None:
    if len(out) >= MAX_ERRORS:
        return

    def fail(code: str, message: str = "", at: str | None = None) -> None:
        out.append(ContractError(code, path if at is None else at, message))

    if "oneOf" in schema:
        branches = schema["oneOf"]
        disc = _discriminator(branches)
        if not isinstance(value, dict):
            return fail("invalid_type", "expected an object")
        if disc is None:
            return fail("invalid_value", "no branch matches")
        if disc not in value:
            return fail("required", f"missing `{disc}`", _join(path, disc))
        for branch in branches:
            if branch["properties"][disc]["const"] == value[disc]:
                return _walk(value, branch, path, out)
        return fail("invalid_value", f"unknown `{disc}`", _join(path, disc))

    if "anyOf" in schema:
        branches = schema["anyOf"]
        if all("const" in b for b in branches):  # number literals (`columns`: 2 | 3 | 4)
            allowed = [b["const"] for b in branches]
            if value not in allowed or isinstance(value, bool):
                return fail("invalid_value", f"must be one of {allowed}")
            return
        # Nullable values in the edit ops (`afterSectionId`: id | null): valid when ANY branch is.
        for branch in branches:
            attempt: list[ContractError] = []
            _walk(value, branch, path, attempt)
            if not attempt:
                return
        return fail("invalid_value", "matches none of the allowed forms")

    if "const" in schema:
        if value != schema["const"] or type(value) is not type(schema["const"]):
            return fail("invalid_value", f"must be {schema['const']!r}")
        return
    if "enum" in schema:
        if not any(value == e and type(value) is type(e) for e in schema["enum"]):
            return fail("invalid_value", f"must be one of {schema['enum']}")
        return

    expected = schema.get("type")
    if expected is not None and not _TYPE_CHECKS[expected](value):
        return fail("invalid_type", f"expected {expected}")

    if expected == "string":
        length = _utf16_len(value)
        if "minLength" in schema and length < schema["minLength"]:
            fail("too_short", f"at least {schema['minLength']} characters")
        if "maxLength" in schema and length > schema["maxLength"]:
            fail("too_long", f"at most {schema['maxLength']} characters")
        pattern = schema.get("pattern")
        # `$` in a Python pattern also matches before a trailing newline: refuse that explicitly.
        if pattern is not None and (not re.search(pattern, value) or value.endswith("\n")):
            if schema.get("format") == "email":
                fail("invalid_email", "not a valid email address")
            else:
                fail(_pattern_code(pattern), "does not match the required pattern")
    elif expected in ("number", "integer"):
        if "minimum" in schema and value < schema["minimum"]:
            fail("too_small", f"at least {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            fail("too_large", f"at most {schema['maximum']}")
    elif expected == "array":
        if "minItems" in schema and len(value) < schema["minItems"]:
            fail("too_few", f"at least {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            fail("too_many", f"at most {schema['maxItems']} items")
        item_schema = schema.get("items")
        if item_schema is not None:
            for i, item in enumerate(value):
                _walk(item, item_schema, _join(path, i), out)
    elif expected == "object":
        props = schema.get("properties") or {}
        for name in schema.get("required") or []:
            if name not in value:
                fail("required", f"missing `{name}`", _join(path, name))
        for name, sub in props.items():
            if name in value:
                _walk(value[name], sub, _join(path, name), out)
        if schema.get("additionalProperties") is False:
            for name in value:
                if name not in props:
                    fail(
                        "unknown_field", f"`{name}` is not part of the contract", _join(path, name)
                    )


def _cross_rules(spec: dict[str, Any]) -> list[ContractError]:
    """What JSON Schema cannot say. The SECOND and later occurrence of a duplicate is reported."""
    out: list[ContractError] = []
    page_ids: set[str] = set()
    slugs: set[str] = set()
    for i, page in enumerate(spec["pages"]):
        if page["id"] in page_ids:
            out.append(ContractError("duplicate_page_id", f"pages.{i}.id", "duplicate page id"))
        page_ids.add(page["id"])
        if page["slug"] in slugs:
            out.append(
                ContractError("duplicate_page_slug", f"pages.{i}.slug", "duplicate page slug")
            )
        slugs.add(page["slug"])
    if "" not in slugs:
        out.append(ContractError("missing_home_page", "pages", 'a home page (slug "") is required'))
    for i, nav in enumerate(spec["nav"]):
        if nav["pageSlug"] not in slugs:
            out.append(
                ContractError(
                    "nav_target_missing", f"nav.{i}.pageSlug", "nav points to a missing page"
                )
            )
    seen: set[str] = set()
    for pi, page in enumerate(spec["pages"]):
        for si, section in enumerate(page["sections"]):
            if section["id"] in seen:
                out.append(
                    ContractError(
                        "duplicate_section_id",
                        f"pages.{pi}.sections.{si}.id",
                        "section ids must be unique across the site",
                    )
                )
            seen.add(section["id"])
    return out


def validate_site_spec(doc: Any) -> list[ContractError]:
    """Every contract fault of an already-latest document (no migration); empty = valid."""
    if not isinstance(doc, dict):
        return [ContractError("not_an_object", "", "a site spec must be a JSON object")]
    out: list[ContractError] = []
    _walk(doc, _load("site-spec.schema.json"), "", out)
    return out or _cross_rules(doc)


def validate_brief(doc: Any) -> list[ContractError]:
    if not isinstance(doc, dict):
        return [ContractError("not_an_object", "", "a brief must be a JSON object")]
    out: list[ContractError] = []
    _walk(doc, _load("brief.schema.json"), "", out)
    return out


def apply_defaults(doc: Any, schema: dict[str, Any] | None = None) -> Any:
    """Fill the schema's `default`s into a VALID document (what zod's parse does), in place.

    A section's own fields come from the union branch its `type` selects.
    """
    schema = schema if schema is not None else _load("site-spec.schema.json")
    if "oneOf" in schema and isinstance(doc, dict):
        disc = _discriminator(schema["oneOf"])
        for branch in schema["oneOf"]:
            if disc and branch["properties"][disc]["const"] == doc.get(disc):
                return apply_defaults(doc, branch)
        return doc
    if isinstance(doc, dict) and schema.get("type") == "object":
        for name, sub in (schema.get("properties") or {}).items():
            if name not in doc and "default" in sub:
                doc[name] = copy.deepcopy(sub["default"])
            if name in doc:
                apply_defaults(doc[name], sub)
    elif isinstance(doc, list) and schema.get("type") == "array" and "items" in schema:
        for item in doc:
            apply_defaults(item, schema["items"])
    return doc


def parse_site_spec(raw: Any) -> tuple[dict[str, Any] | None, list[ContractError]]:
    """THE entry point for a stored or received spec: migrate to the latest version, then validate.

    Returns `(spec, [])` or `(None, errors)`; the spec is a migrated copy with the contract's defaults
    filled in (the same document the renderer's `parseSiteSpec` yields), `raw` is untouched.
    """
    doc, _from, error = migrate_to_latest(raw)
    if error is not None:
        return None, [ContractError(error["code"], error["path"], error["message"])]
    errors = validate_site_spec(doc)
    return (None, errors) if errors else (apply_defaults(doc), [])
