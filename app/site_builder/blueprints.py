"""Blueprints: industry art direction, stored as data (YAML) in `app/site_builder/blueprints/`."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

BLUEPRINT_DIR = Path(__file__).parent / "blueprints"
BLUEPRINT_IDS = ("retail_store", "restaurant", "salon_services", "professional_services")
STYLE_FAMILIES = ("atelier", "pulse", "bloom", "slate")


@lru_cache(maxsize=8)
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
    import copy

    return copy.deepcopy(_read(blueprint_id))


def render_blueprint(blueprint: dict[str, Any]) -> str:
    """Blueprint as compact YAML text for the prompt."""
    return yaml.safe_dump(blueprint, sort_keys=False, allow_unicode=True, width=100).strip()


# Keyword scoring for `--blueprint auto`. Only the brief's industry + description + goals are
# scored (the userPrompt is free text and attacker-controlled; it must not steer selection).
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "restaurant": (
        "restaurant", "food", "catering", "caterer", "kitchen", "cafe", "café", "bakery",
        "menu", "chef", "cook", "meal", "lunch", "dining", "eatery", "snack", "grill", "suya",
    ),
    "salon_services": (
        "salon", "hair", "nail", "beauty", "spa", "barber", "makeup", "make-up", "massage",
        "braid", "lash", "wellness", "grooming", "lounge", "appointment",
    ),
    "professional_services": (
        "law", "legal", "lawyer", "accounting", "accountant", "tax", "consult", "advisory",
        "firm", "agency", "audit", "architect", "engineering", "clinic", "notary", "compliance",
    ),
    "retail_store": (
        "store", "shop", "boutique", "clothing", "fashion", "retail", "gadget", "accessor",
        "sneaker", "jewel", "furniture", "supermarket", "ready-to-wear", "electronics",
    ),
}  # fmt: skip

_GOAL_BONUS = {
    "order_food": ("restaurant", 3),
    "book": ("salon_services", 1),
    "sell": ("retail_store", 1),
}


def pick_blueprint(brief: dict[str, Any]) -> str:
    """Deterministic blueprint choice. Ties resolve in the order retail, restaurant, salon, professional."""
    biz = brief.get("business") or {}
    text = f"{biz.get('industry', '')} {biz.get('description', '')}".lower()
    scores = {bp: 0 for bp in BLUEPRINT_IDS}
    for bp, words in _KEYWORDS.items():
        for w in words:
            if re.search(rf"\b{re.escape(w)}", text):
                # Industry words weigh double: they are the owner's own category.
                scores[bp] += (
                    2
                    if re.search(rf"\b{re.escape(w)}", str(biz.get("industry", "")).lower())
                    else 1
                )
    for goal in brief.get("goals") or []:
        if goal in _GOAL_BONUS:
            bp, bonus = _GOAL_BONUS[goal]
            scores[bp] += bonus
    best = max(BLUEPRINT_IDS, key=lambda bp: (scores[bp], -BLUEPRINT_IDS.index(bp)))
    return best if scores[best] > 0 else "retail_store"
