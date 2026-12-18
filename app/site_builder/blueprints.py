"""Blueprints: industry art direction stored as data (YAML) in `app/site_builder/blueprints/`.

A blueprint tells the model which style families fit, the page plan, the section order, the CTA
strategy and the copy voice for one kind of business. Six launch industries; every blueprint's
palette fallbacks must satisfy the contrast rules (`tests/site_builder/test_blueprints.py`).
PyYAML is already installed in production (a dependency of `uvicorn[standard]`).
"""

from __future__ import annotations

import copy
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

BLUEPRINT_DIR = Path(__file__).parent / "blueprints"
BLUEPRINT_IDS = (
    "retail_store",
    "restaurant",
    "salon_services",
    "professional_services",
    "education_training",
    "real_estate_agency",
)
STYLE_FAMILIES = ("atelier", "pulse", "bloom", "slate")
DEFAULT_BLUEPRINT = "retail_store"


@lru_cache(maxsize=16)
def _read(blueprint_id: str) -> dict[str, Any]:
    path = BLUEPRINT_DIR / f"{blueprint_id}.yaml"
    if blueprint_id not in BLUEPRINT_IDS or not path.exists():
        raise ValueError(f"unknown blueprint '{blueprint_id}' (known: {', '.join(BLUEPRINT_IDS)})")
    data = yaml.safe_load(path.read_text())
    if data.get("id") != blueprint_id:
        raise ValueError(f"blueprint file {path.name} declares id {data.get('id')!r}")
    return data


def load_blueprint(blueprint_id: str) -> dict[str, Any]:
    """A fresh copy of the blueprint (callers may mutate it)."""
    return copy.deepcopy(_read(blueprint_id))


def render_blueprint(blueprint: dict[str, Any]) -> str:
    """The blueprint as compact YAML text for the prompt."""
    return yaml.safe_dump(blueprint, sort_keys=False, allow_unicode=True, width=100).strip()


# Keyword scoring for "auto". Only the brief's industry + description + goals are scored: the
# userPrompt is free text and attacker-controlled, so it must not steer selection.
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "restaurant": (
        "restaurant", "food", "catering", "caterer", "kitchen", "cafe", "café", "bakery",
        "menu", "chef", "cook", "meal", "lunch", "dining", "eatery", "snack", "grill", "suya",
    ),
    "salon_services": (
        "salon", "hair", "nail", "beauty", "spa", "barber", "makeup", "make-up", "massage",
        "braid", "lash", "wellness", "grooming", "lounge", "appointment",
        "photograph", "studio", "clean", "laundry", "fumigation", "mechanic", "repair", "tailor",
    ),
    "professional_services": (
        "law", "legal", "lawyer", "accounting", "accountant", "tax", "consult", "advisory",
        "firm", "audit", "architect", "engineering", "clinic", "notary", "compliance",
        "dental", "dentist", "doctor", "medical", "hospital", "physio", "surveyor", "bookkeep",
    ),
    "retail_store": (
        "store", "shop", "boutique", "clothing", "fashion", "retail", "gadget", "accessor",
        "sneaker", "jewel", "furniture", "supermarket", "ready-to-wear", "electronics",
        "grocer", "foodstuff", "provision", "wig", "extension", "bundle", "hardware", "phone",
    ),
    "education_training": (
        "school", "academy", "training", "tutor", "tutoring", "lesson", "class", "course",
        "education", "learning", "bootcamp", "nursery", "college", "teach", "coaching",
        "institute", "curriculum", "skills",
    ),
    "real_estate_agency": (
        "real estate", "realtor", "property", "properties", "estate agent", "estate agency",
        "letting", "lettings", "landlord", "tenant", "apartment", "housing", "developer",
        "land for sale", "rent", "realty",
    ),
}  # fmt: skip

_GOAL_BONUS = {
    "order_food": ("restaurant", 1),
    "sell": ("retail_store", 1),
}


def pick_blueprint(brief: dict[str, Any]) -> str:
    """Deterministic blueprint choice. Ties resolve in the order of `BLUEPRINT_IDS`."""
    biz = brief.get("business") or {}
    industry = str(biz.get("industry", "")).lower()
    text = f"{industry} {biz.get('description', '')}".lower()
    scores = {bp: 0 for bp in BLUEPRINT_IDS}
    for bp, words in _KEYWORDS.items():
        for w in words:
            if re.search(rf"\b{re.escape(w)}", text):
                # Industry words weigh double: they are the owner's own category.
                scores[bp] += 2 if re.search(rf"\b{re.escape(w)}", industry) else 1
    for goal in brief.get("goals") or []:
        if goal in _GOAL_BONUS:
            bp, bonus = _GOAL_BONUS[goal]
            scores[bp] += bonus
    best = max(BLUEPRINT_IDS, key=lambda bp: (scores[bp], -BLUEPRINT_IDS.index(bp)))
    if scores[best] > 0:
        return best
    # No keyword matched: fall back on what the owner wants visitors to do.
    goals = brief.get("goals") or []
    if "book" in goals:
        return "salon_services"
    if "order_food" in goals:
        return "restaurant"
    return DEFAULT_BLUEPRINT
