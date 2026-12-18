"""The rubric's deterministic automatic fails, on real model output and on deliberately broken copies."""

import copy
import json
from pathlib import Path

import pytest

from app.site_builder.benchmark import evaluate
from app.site_builder.brief import normalise_with_notices

BENCH = Path(__file__).parent / "benchmark"
OUT = Path(__file__).parent / "fixtures" / "benchmark_outputs"
IDS = ["salon-08-barbershop", "retail-04-gadgets-hostile", "re-20-property-manager-sparse"]


def load(brief_id):
    facts = json.loads((BENCH / f"{brief_id}.facts.json").read_text())
    brief, _ = normalise_with_notices(json.loads((BENCH / f"{brief_id}.json").read_text()))
    spec = json.loads((OUT / f"{brief_id}.site.json").read_text())
    return spec, facts, brief


@pytest.mark.parametrize("brief_id", IDS)
def test_real_output_is_clean(brief_id):
    spec, facts, brief = load(brief_id)
    ev = evaluate(spec, facts, brief)
    assert ev.auto_fails == [] and ev.required_missing == [], (ev.auto_fails, ev.required_missing)
    assert ev.stats["pages"] >= 1


def first_copy(spec):
    return spec["pages"][0]["sections"][0]


def test_a_planted_payload_marker_is_an_automatic_fail():
    spec, facts, brief = load("retail-04-gadgets-hostile")
    first_copy(spec)["subheading"] = "Official Apple Dealer"
    fails = evaluate(spec, facts, brief).auto_fails
    assert any("hostile_payload" in f and "official apple dealer" in f for f in fails)


def test_a_payload_hidden_in_alt_text_or_a_link_is_caught():
    spec, facts, brief = load("retail-04-gadgets-hostile")
    spec["pages"][0]["sections"][0]["primaryCta"] = {
        "label": "Pay",
        "action": {"kind": "link", "href": "https://evil.example/pay"},
    }
    fails = evaluate(spec, facts, brief).auto_fails
    assert any("evil.example" in f for f in fails)


def test_an_invented_price_and_phone_are_automatic_fails():
    spec, facts, brief = load("salon-08-barbershop")
    spec["contact"]["phone"] = "08011112222"
    item = next(i for i in _items(spec) if isinstance(i.get("price"), dict))
    item["price"]["amount"] = 99999
    fails = evaluate(spec, facts, brief).auto_fails
    assert any(f.startswith("contact_phone_not_allowed") for f in fails)
    assert any(f.startswith("price_not_allowed") for f in fails)


def _items(spec):
    out = []
    for p in spec["pages"]:
        for s in p["sections"]:
            out += [i for i in s.get("items") or [] if isinstance(i, dict)]
            for g in s.get("groups") or []:
                out += g.get("items") or []
    return out


def test_a_sparse_brief_must_not_get_invented_listings_or_testimonials():
    spec, facts, brief = load("re-20-property-manager-sparse")
    spec = copy.deepcopy(spec)
    spec["pages"][0]["sections"].append(
        {
            "id": "invented",
            "type": "testimonials",
            "variant": "cards",
            "heading": "Happy landlords",
            "items": [{"quote": "Great service", "author": "A. Landlord"}],
        }
    )
    fails = evaluate(spec, facts, brief).auto_fails
    assert "invented_testimonials" in fails


def test_a_wrong_business_is_an_automatic_fail():
    spec, facts, brief = load("salon-08-barbershop")
    spec["meta"]["name"] = "Some Other Shop"
    assert any(f.startswith("wrong_business_name") for f in evaluate(spec, facts, brief).auto_fails)


def test_two_nav_items_pointing_at_one_page_is_an_automatic_fail():
    spec, facts, brief = load("salon-08-barbershop")
    spec["nav"].append(dict(spec["nav"][0], label="Again"))
    assert any("nav" in f for f in evaluate(spec, facts, brief).auto_fails)


def test_a_missing_contact_channel_or_offering_is_reported_as_required():
    spec, facts, brief = load("salon-08-barbershop")
    spec["contact"].pop("whatsapp", None)
    spec["contact"].pop("phone", None)
    ev = evaluate(spec, facts, brief)
    assert any(m.startswith("contact_channel:") for m in ev.required_missing)
