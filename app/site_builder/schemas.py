"""Contract plumbing: load the JSON Schemas, validate specs, derive the OpenAI strict schema.

The JSON Schema for SiteSpec cannot express the zod `superRefine` rules (unique section ids,
a home page, nav pointing at real pages), so `validate_spec` re-implements them. The final
authority is still the zod validator (`npx tsx scripts/validate.ts` in luran-sites).
"""

from __future__ import annotations

import copy
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator

DEFAULT_SITES_REPO = Path(__file__).resolve().parents[3] / "luran-sites"
_FALLBACK_SITES_REPO = Path("/Users/adebayovictor/Documents/dev/luran/luran-sites")


def sites_repo() -> Path:
    """Where the contract lives: $LURAN_SITES_DIR, else the sibling checkout."""
    env = os.environ.get("LURAN_SITES_DIR")
    if env:
        return Path(env)
    for candidate in (DEFAULT_SITES_REPO, _FALLBACK_SITES_REPO):
        if (candidate / "schema" / "site-spec.schema.json").exists():
            return candidate
    return _FALLBACK_SITES_REPO


@lru_cache(maxsize=4)
def _load(name: str) -> dict[str, Any]:
    return json.loads((sites_repo() / "schema" / name).read_text())


def site_spec_schema() -> dict[str, Any]:
    return copy.deepcopy(_load("site-spec.schema.json"))


def brief_schema() -> dict[str, Any]:
    return copy.deepcopy(_load("brief.schema.json"))


def _fmt_path(error_path: Any) -> str:
    parts = [str(p) for p in error_path]
    return ".".join(parts) if parts else "(root)"


def _branch_errors(error: Any) -> list[Any]:
    """For a failed `oneOf`, the errors of the branch the instance was clearly aiming for.

    Sections are a discriminated union on `type`: the branch whose `type` const equals the
    instance's own `type` holds the real problem (e.g. a heading over its max length). If no
    branch matches, the type itself is wrong or missing.
    """
    instance = error.instance
    wanted = instance.get("type") if isinstance(instance, dict) else None
    for branch in error.validator_value:
        const = ((branch.get("properties") or {}).get("type") or {}).get("const")
        if const is not None and const == wanted:
            return sorted(
                Draft7Validator(branch).iter_errors(instance),
                key=lambda e: [str(p) for p in e.absolute_path],
            )
    return []


def schema_errors(instance: Any, schema: dict[str, Any], limit: int = 25) -> list[str]:
    """Human-readable, deterministic JSON Schema errors (union branches resolved by `type`)."""
    validator = Draft7Validator(schema)
    errors = sorted(
        validator.iter_errors(instance), key=lambda e: [str(p) for p in e.absolute_path]
    )
    out: list[str] = []

    def add(base_path: list[Any], err: Any) -> None:
        msg = err.message
        if len(msg) > 220:
            msg = msg[:217] + "..."
        path = base_path + list(err.absolute_path)
        out.append(f"{_fmt_path(path)}: {msg}")

    for err in errors:
        if err.validator == "oneOf":
            inner = _branch_errors(err)
            if inner:
                for sub in inner:
                    add(list(err.absolute_path), sub)
            else:
                wanted = err.instance.get("type") if isinstance(err.instance, dict) else None
                add(
                    [],
                    _Msg(
                        err.absolute_path,
                        f"'type' must be one of the section types (got {wanted!r})",
                    ),
                )
        else:
            add([], err)
        if len(out) >= limit:
            out = out[:limit] + ["... more errors omitted"]
            break
    return out


class _Msg:
    """Minimal stand-in for a jsonschema error carrying only a path and a message."""

    def __init__(self, path: Any, message: str):
        self.absolute_path = path
        self.message = message


def cross_checks(spec: dict[str, Any]) -> list[str]:
    """The zod superRefine rules the JSON Schema cannot express."""
    errors: list[str] = []
    pages = spec.get("pages") if isinstance(spec, dict) else None
    if not isinstance(pages, list):
        return errors
    slugs: set[str] = set()
    for i, page in enumerate(pages):
        slug = page.get("slug") if isinstance(page, dict) else None
        if slug in slugs:
            errors.append(f"pages.{i}.slug: duplicate page slug")
        slugs.add(slug)
    if "" not in slugs:
        errors.append('pages: a home page (slug "") is required')
    for i, nav in enumerate(spec.get("nav") or []):
        if isinstance(nav, dict) and nav.get("pageSlug") not in slugs:
            errors.append(f"nav.{i}.pageSlug: nav points to a missing page")
    seen: set[str] = set()
    for pi, page in enumerate(pages):
        for si, section in enumerate((page or {}).get("sections") or []):
            sid = section.get("id") if isinstance(section, dict) else None
            if sid in seen:
                errors.append(
                    f"pages.{pi}.sections.{si}.id: section ids must be unique across the site ('{sid}')"
                )
            seen.add(sid)
    return errors


# The zod contract refines URL strings (`SafeUrl`, `SafeImageSrc` in luran-sites src/spec/schema.ts);
# `zod-to-json-schema` cannot express a `.refine`, so the exported JSON Schema only says maxLength.
# These regexes mirror those refinements. Found live: `href: "menu"` passed JSON Schema, failed zod.
_SAFE_URL = (
    re.compile(r"^https://\S+$", re.IGNORECASE),
    re.compile(r"^/(?!/)\S*$"),
    re.compile(r"^#[a-z0-9_-]+$", re.IGNORECASE),
    re.compile(r"^mailto:\S+$", re.IGNORECASE),
    re.compile(r"^tel:\+?[0-9 ()-]{5,24}$"),
)
_SAFE_IMAGE = (re.compile(r"^https://\S+$", re.IGNORECASE), re.compile(r"^/(?!/)\S*$"))
_URL_MSG = "must be an https URL, a /relative path, an #anchor, mailto: or tel:"
_IMG_MSG = "must be an https URL or a /relative path"


def refinement_checks(spec: Any) -> list[str]:
    """SafeUrl / SafeImageSrc refinements that the JSON Schema cannot carry."""
    errors: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                sub = f"{path}.{key}" if path else key
                if key in ("href", "url") and isinstance(value, str):
                    if not any(r.match(value) for r in _SAFE_URL):
                        errors.append(f"{sub}: '{value[:60]}' {_URL_MSG}")
                elif key == "src" and isinstance(value, str):
                    if not any(r.match(value) for r in _SAFE_IMAGE):
                        errors.append(f"{sub}: '{value[:60]}' {_IMG_MSG}")
                else:
                    walk(value, sub)
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{path}.{i}")

    walk(spec, "")
    return errors


def validate_spec(spec: Any) -> list[str]:
    """All schema + cross-field errors for a SiteSpec (empty list = valid)."""
    errors = schema_errors(spec, site_spec_schema())
    if not errors:
        errors = refinement_checks(spec) + cross_checks(spec)
    return errors


def validate_brief(brief: Any) -> list[str]:
    return schema_errors(brief, brief_schema())


# ---------------------------------------------------------------------------------------------
# OpenAI strict structured outputs
# ---------------------------------------------------------------------------------------------
# Strict mode demands: every property listed in `required`, `additionalProperties: false`, and
# only a subset of JSON Schema keywords. We derive a model-facing schema from the contract:
#   * optional properties become required `anyOf [T, null]` (the model writes null for "absent"),
#   * `oneOf` -> `anyOf`, `const` -> single-value `enum`, `default`/`format` dropped,
#   * `level` controls how many validation keywords survive (the API rejects unsupported ones):
#       0 keep pattern + min/max (strings, arrays, numbers); 1 drop pattern; 2 drop all of those.
# Nulls are removed again (`strip_nulls`) before validating against the full contract.

_DROP_ALWAYS = {"default", "format", "$schema", "title", "description"}
_LEVEL1_DROP = {"pattern"}
_LEVEL2_DROP = {
    "minLength", "maxLength", "minItems", "maxItems", "minimum", "maximum", "exclusiveMinimum",
    "exclusiveMaximum", "multipleOf",
}  # fmt: skip


def _strictify(node: Any, level: int) -> Any:
    if isinstance(node, list):
        return [_strictify(n, level) for n in node]
    if not isinstance(node, dict):
        return node
    drop = set(_DROP_ALWAYS)
    if level >= 1:
        drop |= _LEVEL1_DROP
    if level >= 2:
        drop |= _LEVEL2_DROP
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in drop and key != "description":
            continue
        if key == "oneOf":
            out["anyOf"] = _strictify(value, level)
        elif key == "const":
            out["enum"] = [value]
        elif key == "properties":
            continue  # handled below
        elif key == "required":
            continue
        else:
            out[key] = _strictify(value, level)
    if "properties" in node and isinstance(node["properties"], dict):
        required = set(node.get("required") or [])
        props: dict[str, Any] = {}
        for name, sub in node["properties"].items():
            strict_sub = _strictify(sub, level)
            props[name] = (
                strict_sub if name in required else {"anyOf": [strict_sub, {"type": "null"}]}
            )
        out["properties"] = props
        out["required"] = list(props.keys())
        out["additionalProperties"] = False
    return out


def strict_schema(level: int = 0) -> dict[str, Any]:
    """Model-facing schema for `response_format: json_schema, strict: true`."""
    schema = _strictify(site_spec_schema(), level)
    schema.pop("$schema", None)
    return schema


def strict_response_format(level: int = 0) -> dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {"name": "site_spec", "strict": True, "schema": strict_schema(level)},
    }


def strip_nulls(node: Any) -> Any:
    """Remove null-valued keys (strict mode's way of saying 'absent'), recursively."""
    if isinstance(node, dict):
        return {k: strip_nulls(v) for k, v in node.items() if v is not None}
    if isinstance(node, list):
        return [strip_nulls(v) for v in node]
    return node


# ---------------------------------------------------------------------------------------------
# Compact schema description for the prompt (a TypeScript-ish digest of the contract)
# ---------------------------------------------------------------------------------------------


def _type_str(node: dict[str, Any], indent: int) -> str:
    pad = "  " * indent
    if "oneOf" in node or "anyOf" in node:
        branches = node.get("oneOf") or node.get("anyOf")
        return " | ".join(_type_str(b, indent) for b in branches)
    if "const" in node:
        return json.dumps(node["const"])
    if "enum" in node:
        return " | ".join(json.dumps(v) for v in node["enum"])
    t = node.get("type")
    if t == "string":
        bits = []
        if "pattern" in node:
            bits.append(f"pattern {node['pattern']}")
        if "minLength" in node:
            bits.append(f"min {node['minLength']}")
        if "maxLength" in node:
            bits.append(f"max {node['maxLength']} chars")
        return "string" + (f" ({', '.join(bits)})" if bits else "")
    if t in ("number", "integer"):
        bits = []
        if "minimum" in node:
            bits.append(f">= {node['minimum']}")
        if "maximum" in node:
            bits.append(f"<= {node['maximum']}")
        return t + (f" ({', '.join(bits)})" if bits else "")
    if t == "boolean":
        return "boolean"
    if t == "array":
        lo, hi = node.get("minItems"), node.get("maxItems")
        size = ""
        if lo is not None or hi is not None:
            size = f" /* {lo if lo is not None else 0}..{hi if hi is not None else 'n'} items */"
        return f"Array<{_type_str(node['items'], indent)}>{size}"
    if t == "object":
        props = node.get("properties", {})
        required = set(node.get("required", []))
        lines = ["{"]
        for name, sub in props.items():
            opt = "" if name in required else "?"
            lines.append(f"{pad}  {name}{opt}: {_type_str(sub, indent + 1)};")
        lines.append(pad + "}")
        return "\n".join(lines)
    return "any"


def describe_schema() -> str:
    """Compact description of the SiteSpec contract, with every length/size limit visible."""
    return _type_str(site_spec_schema(), 0)
