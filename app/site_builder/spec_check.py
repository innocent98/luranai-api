"""The one gate every stored spec passes, whoever wrote it.

`spec_errors` runs the vendored contract validator (`app/site_builder/contract`): every block,
every enum, the URL allow-list (https, relative paths, anchors, mailto and tel only, no scripts or
data URLs, expressed as patterns in the contract) and the cross rules (unique ids, a home page,
nav targets). Callers: `SiteService.create_version` (the only writer of versions: generation,
edits, direct edits and restores all go through it) and `publish`, which re-checks the draft
against the CURRENT rules so a version stored under older rules can never go live unchecked.
A document over the size cap is refused before the validator walks it.
"""

import json
from typing import Any

from app.site_builder.contract import LATEST_SCHEMA_VERSION, parse_site_spec, validate_site_spec
from app.site_builder.contract.validate import ContractError

MAX_SPEC_BYTES = 512_000  # a generated site is 10 to 60 KB; this is a ceiling, not a target


def spec_size(spec: dict) -> int:
    return len(json.dumps(spec, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _envelope(spec: Any) -> list[ContractError]:
    if not isinstance(spec, dict):
        return [ContractError("not_an_object", "", "The site spec must be a JSON object.")]
    try:
        size = spec_size(spec)
    except (TypeError, ValueError):
        return [ContractError("invalid_type", "", "The spec is not valid JSON.")]
    if size > MAX_SPEC_BYTES:
        return [
            ContractError(
                "too_large",
                "",
                f"The spec is too large ({size:,} bytes; the limit is {MAX_SPEC_BYTES:,}).",
            )
        ]
    return []


def spec_errors(spec: Any) -> list[dict[str, str]]:
    """Contract faults of a spec written in the LATEST schema version, as `{code, path, message}`.

    Empty means it may be stored. Specs of older versions are not accepted here: run them through
    `migrated_spec` first (restore and publish do).
    """
    errors = _envelope(spec) or validate_site_spec(spec)
    return [e.as_dict() for e in errors]


def migrated_spec(spec: Any) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    """A stored spec of any supported version, upgraded to the latest and checked against today's
    rules: `(spec, [])` or `(None, errors)`. Defaults are NOT filled in (the stored form stays as written).
    """
    early = _envelope(spec)
    if early:
        return None, [e.as_dict() for e in early]
    parsed, errors = parse_site_spec(spec)
    if errors:
        return None, [e.as_dict() for e in errors]
    if isinstance(spec, dict) and spec.get("schema_version") == LATEST_SCHEMA_VERSION:
        return spec, []
    return parsed, []
