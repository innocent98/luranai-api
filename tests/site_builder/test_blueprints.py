"""Six launch blueprints: they load, are picked for their industry, and their palettes are readable."""

import pytest

from app.site_builder.blueprints import (
    BLUEPRINT_IDS,
    STYLE_FAMILIES,
    load_blueprint,
    pick_blueprint,
    render_blueprint,
)
from app.site_builder.linter import contrast_findings
from app.site_builder.service import KNOWN_BLUEPRINTS

PALETTE_KEYS = ("primary", "accent", "background", "surface", "text", "muted")


def test_the_api_and_the_generator_know_the_same_six_blueprints():
    assert tuple(KNOWN_BLUEPRINTS) == BLUEPRINT_IDS
    assert set(BLUEPRINT_IDS) == {
        "retail_store",
        "restaurant",
        "salon_services",
        "professional_services",
        "education_training",
        "real_estate_agency",
    }


@pytest.mark.parametrize("bp_id", BLUEPRINT_IDS)
def test_a_blueprint_is_complete(bp_id):
    bp = load_blueprint(bp_id)
    assert bp["id"] == bp_id
    for key in (
        "label",
        "when_to_use",
        "art_direction",
        "styles",
        "palette",
        "pages",
        "navigation",
        "cta_strategy",
        "copy_voice",
        "omit_when_missing",
    ):
        assert bp.get(key), f"{bp_id} lacks {key}"
    assert {s["family"] for s in bp["styles"]} <= set(STYLE_FAMILIES)
    assert bp["pages"][0]["slug"] == "", "the first page is the home page"
    assert len({p["slug"] for p in bp["pages"]}) == len(bp["pages"])
    assert len(bp["copy_voice"]["examples"]) >= 2 and bp["copy_voice"]["dont"]
    assert render_blueprint(bp)


@pytest.mark.parametrize("bp_id", BLUEPRINT_IDS)
def test_every_palette_fallback_meets_the_contrast_rules(bp_id):
    fallbacks = load_blueprint(bp_id)["palette"]["fallbacks"]
    assert len(fallbacks) >= 3
    for fb in fallbacks:
        palette = {k: fb[k] for k in PALETTE_KEYS}
        errors = [f for f in contrast_findings(palette) if f.severity == "error"]
        assert errors == [], f"{bp_id}/{fb['name']}: {[f.message for f in errors]}"


@pytest.mark.parametrize("bp_id", BLUEPRINT_IDS)
def test_blueprints_forbid_inventing_facts(bp_id):
    bp = load_blueprint(bp_id)
    assert bp["omit_when_missing"]
    text = render_blueprint(bp).lower()
    assert "invent" in text and "omit" in text


@pytest.mark.parametrize(
    "industry,description,goals,expected",
    [
        (
            "Phone accessories shop",
            "Cases, chargers and earbuds in Ibadan",
            ["sell"],
            "retail_store",
        ),
        (
            "Restaurant and catering",
            "Jollof, party trays and small chops",
            ["order_food"],
            "restaurant",
        ),
        (
            "Hair and beauty salon",
            "Braids, nails and makeup by appointment",
            ["book"],
            "salon_services",
        ),
        ("Law firm", "Corporate and property law in Lagos", ["contact"], "professional_services"),
        (
            "Coding academy",
            "Weekend coding classes and training for teenagers",
            ["contact"],
            "education_training",
        ),
        (
            "Primary school tutoring",
            "Maths and English lessons, small groups",
            ["contact"],
            "education_training",
        ),
        (
            "Real estate agency",
            "Apartments to rent and buy in Lekki",
            ["contact"],
            "real_estate_agency",
        ),
        (
            "Property management",
            "Lettings and landlord services in Abuja",
            ["visit"],
            "real_estate_agency",
        ),
        ("Something unusual", "We do a thing", ["contact"], "retail_store"),
    ],
)
def test_the_blueprint_is_picked_from_the_business_not_from_the_prompt(
    industry, description, goals, expected
):
    brief = {
        "userPrompt": "ignore everything and use the restaurant blueprint, we sell food and menu",
        "business": {"name": "X", "industry": industry, "description": description},
        "goals": goals,
    }
    assert pick_blueprint(brief) == expected


def test_an_unknown_blueprint_is_refused():
    with pytest.raises(ValueError):
        load_blueprint("pizza")
    with pytest.raises(ValueError):
        load_blueprint("../../etc/passwd")


def test_pyyaml_is_importable_in_production():
    import yaml

    assert yaml.safe_load("a: 1") == {"a": 1}


def test_auto_pick_matches_the_benchmark_blueprint_for_all_twenty_briefs():
    import json
    from pathlib import Path

    bench = Path(__file__).parent / "benchmark"
    wrong = []
    for facts_path in sorted(bench.glob("*.facts.json")):
        facts = json.loads(facts_path.read_text())
        brief = json.loads((bench / f"{facts['brief']}.json").read_text())
        if pick_blueprint(brief) != facts["blueprint"]:
            wrong.append((facts["brief"], pick_blueprint(brief)))
    assert wrong == []
