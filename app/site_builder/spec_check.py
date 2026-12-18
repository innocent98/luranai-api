"""Structural checks every stored spec must pass, whoever wrote it.

This is the *envelope* check the version store enforces itself: an object, the supported schema
version, at least one page, and a size cap. The full contract (every block, link safety, cross-field
rules) is validated by the vendored contract validator that the generation and edit services run
before they call `SiteService.create_version`; they are the only writers of AI output.
"""

import json
from typing import Any

SUPPORTED_SCHEMA_VERSIONS = (1,)
MAX_SPEC_BYTES = 512_000  # a generated site is 10 to 60 KB; this is a ceiling, not a target


def spec_errors(spec: Any) -> list[str]:
    """Human-readable problems with the spec envelope; empty when it is acceptable."""
    if not isinstance(spec, dict):
        return ["The site spec must be a JSON object."]
    errors: list[str] = []
    version = spec.get("schema_version")
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        errors.append(f"Unsupported schema_version {version!r}.")
    pages = spec.get("pages")
    if not isinstance(pages, list) or not pages:
        errors.append("The spec needs at least one page.")
    try:
        size = len(json.dumps(spec, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return [*errors, "The spec is not valid JSON."]
    if size > MAX_SPEC_BYTES:
        errors.append(f"The spec is too large ({size:,} bytes; the limit is {MAX_SPEC_BYTES:,}).")
    return errors


def spec_size(spec: dict) -> int:
    return len(json.dumps(spec, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
