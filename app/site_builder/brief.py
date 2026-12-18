"""Brief loading and validation (against luran-sites `schema/brief.schema.json`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.site_builder.schemas import validate_brief


class BriefError(ValueError):
    pass


def load_brief(path: str | Path) -> dict[str, Any]:
    try:
        brief = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise BriefError(f"cannot read brief {path}: {exc}") from exc
    errors = validate_brief(brief)
    if errors:
        raise BriefError(f"brief {path} is invalid:\n  " + "\n  ".join(errors))
    return brief


def slugify(name: str) -> str:
    """Subdomain-safe slug: lowercase letters, digits and single dashes, 3..40 chars."""
    import re

    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:40].strip("-")
    return s if len(s) >= 3 else (s + "-site").strip("-")
