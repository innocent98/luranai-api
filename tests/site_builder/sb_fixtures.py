"""Loaders for the Site Builder generation fixtures (real briefs and real model output)."""

import copy
import json
from pathlib import Path

from app.site_builder.brief import normalise_brief
from app.site_builder.contract import migrate_to_latest

ROOT = Path(__file__).parent / "fixtures"
BRIEF_NAMES = [
    "glow-salon",
    "mama-nkechi-kitchen",
    "lex-and-partners",
    "adebayo-fashion",
    "_hostile",
]


def raw_brief(name: str) -> dict:
    return json.loads((ROOT / "briefs" / f"{name}.json").read_text())


def brief(name: str) -> dict:
    return normalise_brief(raw_brief(name))


def generated(name: str, folder: str = "generated") -> dict:
    """A real model answer, migrated from the spike format to the current contract."""
    doc, _from, error = migrate_to_latest(json.loads((ROOT / folder / f"{name}.json").read_text()))
    assert error is None
    return copy.deepcopy(doc)


def model_text(spec: dict) -> str:
    """What the model would send back for `spec` (strict mode: JSON text)."""
    return json.dumps(spec, ensure_ascii=False)
