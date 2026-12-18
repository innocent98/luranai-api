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
import posixpath
import re
from typing import Any
from urllib.parse import urlsplit

from app.core.config import settings

from app.site_builder.contract import brief_schema, site_spec_schema, validate_brief
from app.site_builder.contract.validate import ContractError, apply_defaults
from app.site_builder.sanitize import scrub_brief

MAX_BRIEF_BYTES = 60_000


def _safe_url_pattern() -> str:
    props = site_spec_schema()["properties"]["contact"]["properties"]["social"]["items"][
        "properties"
    ]
    return props["url"]["pattern"]


def _image_allowed(url: str) -> bool:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() != "https" or not host or port not in (None, 443):
        return False
    if parts.username or parts.password:
        return False
    extra = {h.strip().lower() for h in settings.SITE_BUILDER_IMAGE_HOSTS.split(",") if h.strip()}
    if host in extra:
        return True
    cloud = (settings.CLOUDINARY_CLOUD_NAME or "").strip()
    # Our own Cloudinary account only, and only stored uploads: `/<cloud>/image/upload/...`. Not
    # `/image/fetch/` (a proxy that fetches any URL), not `..` or encoded tricks that walk out of
    # our account's path, not anyone else's cloud.
    path = parts.path
    if not cloud or host != "res.cloudinary.com" or not path.startswith(f"/{cloud}/image/upload/"):
        return False
    if "\\" in path or "%" in path or any(seg in (".", "..") for seg in path.split("/")):
        return False
    return posixpath.normpath(path) == path.rstrip("/")


def image_host_errors(brief: dict[str, Any]) -> list[ContractError]:
    """Brief images (photos, logo, offering pictures) must be on our own asset hosts."""
    candidates: list[tuple[str, Any]] = [
        (f"images[{i}]", u) for i, u in enumerate(brief.get("images") or [])
    ]
    candidates.append(("brand.logoUrl", (brief.get("brand") or {}).get("logoUrl")))
    candidates += [
        (f"offerings[{i}].imageUrl", (o or {}).get("imageUrl"))
        for i, o in enumerate(brief.get("offerings") or [])
        if isinstance(o, dict)
    ]
    return [
        ContractError(
            "image_host_not_allowed",
            path,
            "Upload the image to your Luran media library instead of linking to another website.",
        )
        for path, url in candidates
        if isinstance(url, str) and url and not _image_allowed(url)
    ]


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
    errors += image_host_errors(brief)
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
