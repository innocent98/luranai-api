"""The brief: what the owner tells the generator, validated before any model is called.

A brief is attacker-influenced text (the owner's words, scraped offerings, reviews). Intake checks
it against the vendored contract (`schema/brief.schema.json`), caps its size, makes sure the one
URL the generator copies out of it (the Instagram link) is a safe URL, and ignores `chat`
credentials (those are written by the publish step, never taken from tenant input).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from app.site_builder.contract import brief_schema, site_spec_schema, validate_brief
from app.site_builder.contract.validate import ContractError, apply_defaults
from app.site_builder.sanitize import scrub_brief

MAX_BRIEF_BYTES = 60_000


def _safe_url_pattern() -> str:
    props = site_spec_schema()["properties"]["contact"]["properties"]["social"]["items"][
        "properties"
    ]
    return props["url"]["pattern"]


def check_brief(brief: Any) -> list[ContractError]:
    """Every reason this brief cannot be generated from; empty = acceptable."""
    if not isinstance(brief, dict):
        return [ContractError("not_an_object", "", "A brief must be a JSON object.")]
    try:
        size = len(json.dumps(brief, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return [ContractError("invalid_type", "", "The brief is not valid JSON.")]
    if size > MAX_BRIEF_BYTES:
        return [ContractError("too_large", "", f"The brief is too large ({size:,} bytes).")]
    errors = validate_brief(brief)
    if errors:
        return errors
    instagram = ((brief.get("contact") or {}).get("instagram")) or None
    if instagram and not re.search(_safe_url_pattern(), instagram):
        errors.append(
            ContractError(
                "unsafe_url",
                "contact.instagram",
                "Use a full https:// link to the profile.",
            )
        )
    return errors


def normalise_brief(brief: dict[str, Any]) -> dict[str, Any]:
    """The brief the generator and the linter work from: defaults filled, tenant-supplied chat
    credentials dropped, and anything addressed to the AI removed (see `sanitize`)."""
    return normalise_with_notices(brief)[0]


def normalise_with_notices(brief: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    out = apply_defaults(copy.deepcopy(brief), brief_schema())
    out.pop("chat", None)
    return scrub_brief(out)


def brief_digest(brief: dict[str, Any]) -> str:
    """Stable fingerprint of a brief (for the job record and for idempotency diagnostics)."""
    canonical = json.dumps(brief, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
