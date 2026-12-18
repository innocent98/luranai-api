"""Model-facing views of the contract: the strict structured-output schema and the prompt digest.

Both are DERIVED from the vendored `site-spec.schema.json`, never restated, so a contract bump
changes them with no code change.

Strict structured outputs (OpenAI `response_format: json_schema, strict: true`) demand every
property in `required`, `additionalProperties: false` everywhere and only a subset of JSON Schema
keywords. We therefore derive a second schema: optional properties become required `anyOf [T, null]`
(the model writes null for "absent"), `oneOf` becomes `anyOf`, `const` a one-value `enum`, `default`
and `format` are dropped. `level` controls how many validation keywords survive the API's
keyword allow-list (0 keeps pattern and min/max; 1 drops patterns; 2 drops all size limits).
Nulls are removed again (`strip_nulls`) before the document is checked against the real contract,
which stays the only authority (URL patterns, cross rules and all).
"""

from __future__ import annotations

import json
from typing import Any

from app.site_builder.contract import site_spec_schema
from app.site_builder.contract.validate import _pattern_code

_DROP_ALWAYS = {
    "default",
    "format",
    "$schema",
    "title",
    "description",
    "$comment",
    "x-schema-version",
}
_LEVEL1_DROP = {"pattern"}
_LEVEL2_DROP = {
    "minLength", "maxLength", "minItems", "maxItems", "minimum", "maximum", "exclusiveMinimum",
    "exclusiveMaximum", "multipleOf",
}  # fmt: skip
MAX_STRICT_LEVEL = 2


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
        if key in drop or key in ("properties", "required"):
            continue
        if key == "oneOf":
            out["anyOf"] = _strictify(value, level)
        elif key == "const":
            out["enum"] = [value]
        else:
            out[key] = _strictify(value, level)
    if isinstance(node.get("properties"), dict):
        required = set(node.get("required") or [])
        props: dict[str, Any] = {}
        for name, sub in node["properties"].items():
            strict_sub = _strictify(sub, level)
            props[name] = (
                strict_sub if name in required else {"anyOf": [strict_sub, {"type": "null"}]}
            )
        out["properties"] = props
        out["required"] = list(props)
        out["additionalProperties"] = False
    return out


def strict_schema(level: int = 0) -> dict[str, Any]:
    schema = _strictify(site_spec_schema(), level)
    schema.pop("$schema", None)
    return schema


def strict_response_format(level: int = 0) -> dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {"name": "site_spec", "strict": True, "schema": strict_schema(level)},
    }


def strip_nulls(node: Any) -> Any:
    """Remove null-valued keys (strict mode's way of saying "absent"), recursively."""
    if isinstance(node, dict):
        return {k: strip_nulls(v) for k, v in node.items() if v is not None}
    if isinstance(node, list):
        return [strip_nulls(v) for v in node]
    return node


# --- the contract as the prompt shows it -------------------------------------------------------

_URL_NOTE = {
    "unsafe_url": "URL: https://..., /relative-path, #anchor, mailto:..., or tel:+...",
    "unsafe_image_src": "image URL: https://... or /relative-path",
}


def _type_str(node: dict[str, Any], indent: int) -> str:
    pad = "  " * indent
    branches = node.get("oneOf") or node.get("anyOf")
    if branches:
        return " | ".join(_type_str(b, indent) for b in branches)
    if "const" in node:
        return json.dumps(node["const"])
    if "enum" in node:
        return " | ".join(json.dumps(v) for v in node["enum"])
    kind = node.get("type")
    if kind == "string":
        bits = []
        pattern = node.get("pattern")
        if pattern:
            code = _pattern_code(pattern)
            bits.append(_URL_NOTE.get(code) or f"pattern {pattern}")
        if "minLength" in node:
            bits.append(f"min {node['minLength']}")
        if "maxLength" in node:
            bits.append(f"max {node['maxLength']} chars")
        return "string" + (f" ({', '.join(bits)})" if bits else "")
    if kind in ("number", "integer"):
        bits = []
        if "minimum" in node:
            bits.append(f">= {node['minimum']}")
        if "maximum" in node:
            bits.append(f"<= {node['maximum']}")
        return kind + (f" ({', '.join(bits)})" if bits else "")
    if kind == "boolean":
        return "boolean"
    if kind == "array":
        lo, hi = node.get("minItems"), node.get("maxItems")
        size = ""
        if lo is not None or hi is not None:
            size = f" /* {lo if lo is not None else 0}..{hi if hi is not None else 'n'} items */"
        return f"Array<{_type_str(node['items'], indent)}>{size}"
    if kind == "object":
        required = set(node.get("required", []))
        lines = ["{"]
        for name, sub in (node.get("properties") or {}).items():
            lines.append(
                f"{pad}  {name}{'' if name in required else '?'}: {_type_str(sub, indent + 1)};"
            )
        lines.append(pad + "}")
        return "\n".join(lines)
    return "any"


def describe_schema() -> str:
    """A compact TypeScript-style digest of the SiteSpec contract with every limit visible."""
    return _type_str(site_spec_schema(), 0)
