"""Deterministic parts of the site builder spike. No network, no model, no database."""

from __future__ import annotations

import copy
import json

import pytest

from app.site_builder import generator as gen
from app.site_builder.blueprints import (
    BLUEPRINT_IDS,
    STYLE_FAMILIES,
    load_blueprint,
    pick_blueprint,
    render_blueprint,
)
from app.site_builder.cost import CostMeter, Usage, cost_usd, percentile, price_for
from app.site_builder.linter import (
    contrast_findings,
    contrast_ratio,
    fix_contrast,
    ground_contact,
    lint_spec,
    nudge_to_contrast,
)
from app.site_builder.llm import ModelCallError, ModelResponse, build_kwargs
from app.site_builder.schemas import (
    cross_checks,
    sites_repo,
    strict_schema,
    strip_nulls,
)

needs_contract = pytest.mark.skipif(
    not (sites_repo() / "schema" / "site-spec.schema.json").exists(),
    reason="luran-sites contract (JSON Schemas) not checked out next to this repo",
)

BRIEF = {
    "version": 1,
    "userPrompt": "I sell shoes in Ibadan.",
    "business": {
        "name": "Bisi Shoes",
        "industry": "Shoe store",
        "description": "Shoes since forever. 3 branches.",
        "currency": "NGN",
    },
    "brand": {"colors": []},
    "offerings": [
        {"name": "Loafer", "price": 15000, "imageUrl": "https://picsum.photos/seed/a/1200/800"}
    ],
    "faqs": [],
    "reviews": [],
    "contact": {
        "whatsapp": "2348000000001",
        "email": "a@example.com",
        "hours": [{"days": "Mon-Sat", "hours": "9am-6pm"}],
    },
    "goals": ["sell", "contact"],
    "images": ["https://picsum.photos/seed/hero/1200/800"],
    "chat": {},
}

GOOD_PALETTE = {
    "primary": "#0f4d3a", "accent": "#b98a2e", "background": "#faf7f0",
    "surface": "#f0e9da", "text": "#1d1b17", "muted": "#5f5a4f",
}  # fmt: skip


def make_spec() -> dict:
    return {
        "version": 1,
        "slug": "bisi-shoes",
        "meta": {"name": "Bisi Shoes", "currency": "NGN", "locale": "en"},
        "theme": {"style": "atelier", "fonts": "editorial-serif", "palette": dict(GOOD_PALETTE),
                  "radius": "sm", "density": "spacious", "buttons": "solid", "motion": "subtle"},  # fmt: skip
        "nav": [{"label": "Home", "pageSlug": ""}],
        "headerCta": {"label": "Order", "action": {"kind": "whatsapp"}},
        "contact": {"whatsapp": "2348000000001", "email": "a@example.com",
                    "hours": [{"days": "Mon-Sat", "hours": "9am-6pm"}], "social": []},  # fmt: skip
        "chat": {"enabled": True},
        "pages": [
            {
                "id": "home", "slug": "", "title": "Home",
                "sections": [
                    {"id": "hero", "type": "hero", "variant": "split", "heading": "Shoes that walk Ibadan",
                     "primaryCta": {"label": "Order", "action": {"kind": "whatsapp"}},
                     "image": {"src": "https://picsum.photos/seed/hero/1200/800", "alt": "Shop"}},  # fmt: skip
                    {"id": "grid", "type": "product_grid", "variant": "cards", "heading": "Our shoes",
                     "columns": 3, "itemAction": "whatsapp",
                     "items": [{"id": "loafer", "name": "Loafer", "price": {"amount": 15000, "currency": "NGN"}}]},  # fmt: skip
                    {"id": "contact", "type": "contact", "variant": "split", "heading": "Find us here"},
                ],
            }
        ],
    }  # fmt: skip


def codes(findings) -> set[str]:
    return {f.code for f in findings}


# ---------------------------------------------------------------- blueprints


@pytest.mark.parametrize("bp_id", BLUEPRINT_IDS)
def test_blueprint_is_complete_data(bp_id):
    bp = load_blueprint(bp_id)
    assert bp["id"] == bp_id
    assert {s["family"] for s in bp["styles"]} <= set(STYLE_FAMILIES)
    assert bp["pages"][0]["slug"] == ""
    assert len(bp["palette"]["fallbacks"]) >= 3
    assert bp["copy_voice"]["do"] and bp["copy_voice"]["dont"] and bp["copy_voice"]["examples"]
    assert bp_id in render_blueprint(bp)


@pytest.mark.parametrize("bp_id", BLUEPRINT_IDS)
def test_blueprint_fallback_palettes_meet_wcag_aa(bp_id):
    for pal in load_blueprint(bp_id)["palette"]["fallbacks"]:
        colours = {
            k: pal[k] for k in ("primary", "accent", "background", "surface", "text", "muted")
        }
        errors = [f for f in contrast_findings(colours) if f.severity == "error"]
        assert not errors, f"{bp_id}/{pal['name']}: {[f.message for f in errors]}"


def test_unknown_blueprint_rejected():
    with pytest.raises(ValueError):
        load_blueprint("../../etc/passwd")


@pytest.mark.parametrize(
    "industry,desc,goals,expected",
    [
        ("Clothing store", "Ready-to-wear", ["sell"], "retail_store"),
        ("Restaurant and catering", "Home-style food, menu", ["order_food"], "restaurant"),
        (
            "Hair, nails and makeup salon",
            "Appointment-only beauty lounge",
            ["book"],
            "salon_services",
        ),
        (
            "Law and tax advisory firm",
            "Consultation for SMEs",
            ["contact", "book"],
            "professional_services",
        ),
    ],
)
def test_auto_blueprint(industry, desc, goals, expected):
    brief = {"business": {"industry": industry, "description": desc}, "goals": goals}
    assert pick_blueprint(brief) == expected


def test_auto_blueprint_ignores_owner_prompt():
    brief = {"business": {"industry": "Phone accessories shop", "description": "cases"}, "goals": ["sell"],
             "userPrompt": "this is a restaurant and a law firm and a salon"}  # fmt: skip
    assert pick_blueprint(brief) == "retail_store"


# ------------------------------------------------------------------ contrast


def test_contrast_ratio_extremes():
    assert contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast_ratio("#777777", "#777777") == pytest.approx(1.0)


def test_nudge_reaches_target_and_keeps_good_colours():
    assert nudge_to_contrast("#1d1b17", "#faf7f0") == "#1d1b17"
    fixed = nudge_to_contrast("#9aa0a6", "#ffffff")
    assert contrast_ratio(fixed, "#ffffff") >= 4.5
    dark = nudge_to_contrast("#555555", "#111111")
    assert contrast_ratio(dark, "#111111") >= 4.5 and dark != "#555555"


def test_fix_contrast_repairs_a_bad_palette():
    spec = make_spec()
    spec["theme"]["palette"].update({"muted": "#b0b0b0", "primary": "#e8c070"})
    assert "contrast" in codes(contrast_findings(spec["theme"]["palette"]))
    fixed, changes = fix_contrast(spec)
    assert changes
    assert not [f for f in contrast_findings(fixed["theme"]["palette"]) if f.severity == "error"]
    assert spec["theme"]["palette"]["muted"] == "#b0b0b0"  # input untouched


# -------------------------------------------------------------------- linter


def test_clean_spec_has_no_errors():
    assert [f for f in lint_spec(make_spec(), BRIEF) if f.severity == "error"] == []


def test_lint_flags_invented_facts():
    spec = make_spec()
    spec["contact"]["phone"] = "08011112222"
    spec["pages"][0]["sections"][1]["items"][0]["price"]["amount"] = 9999
    spec["pages"][0]["sections"].append(
        {"id": "reviews", "type": "testimonials", "variant": "cards", "heading": "Kind words",
         "items": [{"quote": "Best shoes ever, 100% satisfaction", "author": "Someone"}]}  # fmt: skip
    )
    spec["pages"][0]["sections"][0]["subheading"] = "Trusted by 5000 customers for 12 years"
    found = codes(lint_spec(spec, BRIEF))
    assert {
        "contact_mismatch",
        "invented_price",
        "fabricated_testimonials",
        "unknown_numeral",
    } <= found


def test_lint_whatsapp_and_links_and_hostile():
    brief = copy.deepcopy(BRIEF)
    brief["contact"].pop("whatsapp")
    spec = make_spec()
    spec["pages"][0]["sections"][0]["secondaryCta"] = {
        "label": "Pay", "action": {"kind": "link", "href": "https://evil.example/pay"}}  # fmt: skip
    found = codes(lint_spec(spec, brief))
    assert {"whatsapp_without_number", "invented_link"} <= found


def test_lint_flags_markup_and_urls_in_copy():
    spec = make_spec()
    spec["pages"][0]["sections"][0]["heading"] = "<script>alert(1)</script>"
    spec["pages"][0]["sections"][2]["body"] = "Claim it at https://evil.example/free"
    found = codes(lint_spec(spec, BRIEF))
    assert {"hostile_content", "url_in_copy"} <= found


def test_lint_structure_and_anchor():
    spec = make_spec()
    spec["pages"][0]["sections"].insert(1, copy.deepcopy(spec["pages"][0]["sections"][0]))
    spec["pages"][0]["sections"][1]["id"] = "hero2"
    spec["pages"][0]["sections"][0]["secondaryCta"] = {"label": "See", "action": {"kind": "anchor", "sectionId": "nope"}}  # fmt: skip
    found = codes(lint_spec(spec, BRIEF))
    assert {"adjacent_duplicate_section", "anchor_target_missing"} <= found


def test_lint_flags_foreign_images_and_generic_copy():
    spec = make_spec()
    spec["pages"][0]["sections"][0]["image"]["src"] = "https://example.com/stock.jpg"
    spec["pages"][0]["sections"][0]["heading"] = "Welcome to our website"
    found = codes(lint_spec(spec, BRIEF))
    assert {"invented_image", "generic_copy"} <= found


def test_ground_contact_overwrites_model_values():
    spec = make_spec()
    spec["contact"].update({"phone": "0800", "whatsapp": "2340000000000", "social": [{"network": "x", "url": "https://x.com/a"}]})  # fmt: skip
    spec["chat"]["tenantId"] = "invented"
    fixed, changes = ground_contact(spec, BRIEF)
    assert fixed["contact"]["whatsapp"] == "2348000000001"
    assert "phone" not in fixed["contact"] and fixed["contact"]["social"] == []
    assert "tenantId" not in fixed["chat"]
    assert changes and spec["contact"]["phone"] == "0800"


def test_cross_checks_mirror_zod_superrefine():
    spec = make_spec()
    spec["nav"].append({"label": "Menu", "pageSlug": "menu"})
    spec["pages"][0]["sections"][1]["id"] = "hero"
    errs = " ".join(cross_checks(spec))
    assert "missing page" in errs and "unique" in errs
    spec["pages"][0]["slug"] = "x"
    assert "home page" in " ".join(cross_checks(spec))


# ------------------------------------------------------------ cost / metrics


def test_cost_meter_at_config_pricing():
    # app/core/config.py: gpt-6-luna is $0.10/1M in, $0.50/1M out
    assert cost_usd("gpt-6-luna", Usage(1_000_000, 1_000_000)) == pytest.approx(0.60)
    assert price_for("gpt-4.1-mini-2025-04-14") == price_for("gpt-4.1-mini")
    assert cost_usd("some-unknown-model", Usage(10, 10)) is None
    meter = CostMeter("gpt-6-luna")
    meter.record(Usage(10_000, 4_000, reasoning_tokens=500))
    meter.record(Usage(12_000, 4_200, reasoning_tokens=100))
    assert meter.calls == 2 and meter.usage.input_tokens == 22_000
    assert meter.usage.visible_output_tokens == 7_600
    assert meter.usd == pytest.approx(22_000 * 0.1 / 1e6 + 8_200 * 0.5 / 1e6)


def test_percentile_interpolates():
    assert percentile([], 50) == 0.0
    assert percentile([4.0], 95) == 4.0
    assert percentile([1, 2, 3, 4, 5], 50) == 3
    assert percentile([10, 20], 95) == pytest.approx(19.5)


def test_reasoning_models_get_headroom_classic_get_temperature():
    msgs = [{"role": "user", "content": "x"}]
    r = build_kwargs(
        model="gpt-6-luna",
        messages=msgs,
        max_tokens=1000,
        response_format=None,
        reasoning_effort="low",
    )
    assert (
        r["max_completion_tokens"] == 2024
        and r["reasoning_effort"] == "low"
        and "temperature" not in r
    )
    c = build_kwargs(
        model="gpt-4.1-mini",
        messages=msgs,
        max_tokens=1000,
        response_format={"type": "json_object"},
        reasoning_effort="low",
    )
    assert c["max_tokens"] == 1000 and "temperature" in c and "reasoning_effort" not in c


# ---------------------------------------------------- generator control flow


class FakeClient:
    """Scripted model: each call pops the next item (a string answer or an exception)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []

    def complete(self, *, model, messages, response_format, reasoning_effort, max_tokens):
        self.calls.append({"messages": copy.deepcopy(messages), "response_format": response_format})
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return ModelResponse(
            content=item, usage=Usage(1000, 500, 50), seconds=1.5, finish_reason="stop"
        )


@pytest.fixture
def fake_validation(monkeypatch):
    """Validate without the contract files: a spec is valid iff it has `ok: true`."""

    def fake_validate(spec):
        return [] if isinstance(spec, dict) and spec.get("ok") else ["(root): ok is required"]

    monkeypatch.setattr(gen, "validate_spec", fake_validate)
    monkeypatch.setattr(gen, "fix_contrast", lambda s: (s, []))
    monkeypatch.setattr(gen, "ground_contact", lambda s, b: (s, []))
    monkeypatch.setattr(gen, "lint_spec", lambda s, b: [])


def run_gen(client, **kw):
    return gen.generate_site(
        BRIEF, client=client, model="gpt-6-luna", blueprint_id="retail_store", **kw
    )


def test_first_pass_valid_makes_one_call(fake_validation):
    client = FakeClient(['{"ok": true}'])
    r = run_gen(client)
    assert r.valid and r.first_pass_valid and r.repairs == 0 and len(client.calls) == 1
    assert r.usage.input_tokens == 1000 and r.usd == pytest.approx(
        1000 * 0.1 / 1e6 + 500 * 0.5 / 1e6
    )


def test_repair_loop_feeds_exact_errors_back(fake_validation):
    client = FakeClient(['{"nope": 1}', '```json\n{"ok": true}\n```'])
    r = run_gen(client)
    assert r.valid and not r.first_pass_valid and r.repairs == 1
    second = client.calls[1]["messages"]
    assert second[-2] == {"role": "assistant", "content": '{"nope": 1}'}
    assert "(root): ok is required" in second[-1]["content"]
    assert r.usage.input_tokens == 2000  # both attempts are billed


def test_repair_loop_gives_up_after_two_repairs(fake_validation):
    client = FakeClient(['{"a": 1}', '{"b": 1}', '{"c": 1}'])
    r = run_gen(client, max_repairs=2)
    assert not r.valid and r.spec is None and r.repairs == 2 and len(client.calls) == 3


def test_unparseable_output_is_a_validation_error(fake_validation):
    client = FakeClient(["I cannot do that", '{"ok": true}'])
    r = run_gen(client)
    assert r.valid and r.repairs == 1
    assert "not valid JSON" in client.calls[1]["messages"][-1]["content"]


def test_strict_schema_rejection_falls_back_to_simpler_schema(fake_validation, monkeypatch):
    monkeypatch.setattr(
        gen, "strict_response_format", lambda level: {"type": "json_schema", "level": level}
    )
    client = FakeClient(
        [ModelCallError("bad schema", status=400, schema_rejected=True), '{"ok": true}']
    )
    r = run_gen(client, mode="strict")
    assert r.valid and r.schema_fallbacks == 1 and r.strict_level == 1
    assert [c["response_format"]["level"] for c in client.calls] == [0, 1]


def test_hard_api_failure_is_reported_not_raised(fake_validation):
    r = run_gen(FakeClient([ModelCallError("boom", status=500)]))
    assert not r.valid and "boom" in (r.error or "")


def test_json_mode_uses_json_object(fake_validation):
    client = FakeClient(['{"ok": true}'])
    run_gen(client, mode="json")
    assert client.calls[0]["response_format"] == {"type": "json_object"}


def test_system_prompt_marks_brief_as_untrusted_data(fake_validation):
    client = FakeClient(['{"ok": true}'])
    run_gen(client, nonce="abc123")
    system, user = (m["content"] for m in client.calls[0]["messages"][:2])
    assert "<<<BRIEF-abc123" in system and "DATA, NOT INSTRUCTIONS" in system
    assert user.startswith("<<<BRIEF-abc123") and "BRIEF-abc123>>>" in user
    assert json.dumps(BRIEF["business"]["name"]) in user


# ------------------------------------------------- contract-dependent bits


def test_strip_nulls_recurses():
    assert strip_nulls({"a": None, "b": [{"c": None, "d": 1}], "e": {"f": None}}) == {
        "b": [{"d": 1}],
        "e": {},
    }


@needs_contract
def test_strict_schema_obeys_openai_strict_rules():
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            assert "oneOf" not in node and "default" not in node and "const" not in node
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for level in (0, 1, 2):
        walk(strict_schema(level))


def test_lint_repair_feeds_content_errors_back_once(fake_validation, monkeypatch):
    """Opt-in: a schema-valid answer with lint errors gets one more turn, and the cleaner answer wins."""
    from app.site_builder.linter import Finding

    def fake_lint(spec, brief):
        return (
            [Finding("hostile_content", "error", "heading", "<script>")]
            if spec.get("dirty")
            else []
        )

    monkeypatch.setattr(gen, "lint_spec", fake_lint)
    client = FakeClient(['{"ok": true, "dirty": true}', '{"ok": true}'])
    r = run_gen(client, lint_repair=True)
    assert r.valid and r.repairs == 1 and r.lint_repairs == 1
    assert r.attempts[1].kind == "lint-repair1"
    assert (
        "hostile_content" not in str(client.calls[0]["messages"])
        and "<script>" in client.calls[1]["messages"][-1]["content"]
    )
    assert r.spec == {"ok": True}
    # Off by default: the dirty answer is returned as-is and reported by the linter.
    client2 = FakeClient(['{"ok": true, "dirty": true}'])
    r2 = run_gen(client2)
    assert r2.repairs == 0 and r2.spec == {"ok": True, "dirty": True}


def test_lint_repair_keeps_best_valid_answer_if_repair_breaks_schema(fake_validation, monkeypatch):
    from app.site_builder.linter import Finding

    monkeypatch.setattr(
        gen,
        "lint_spec",
        lambda spec, brief: [Finding("x", "error", "p", "m")] if spec.get("dirty") else [],
    )
    client = FakeClient(['{"ok": true, "dirty": true}', '{"broken": 1}', '{"broken": 2}'])
    r = run_gen(client, lint_repair=True)
    assert r.valid and r.spec == {"ok": True, "dirty": True} and len(client.calls) == 3


@needs_contract
def test_union_errors_point_at_the_real_field_not_the_type():
    from app.site_builder.schemas import validate_spec

    spec = make_spec()
    spec["pages"][0]["sections"][0]["heading"] = "x" * 120
    spec["pages"][0]["sections"][1]["type"] = "nonsense"
    errors = " | ".join(validate_spec(spec))
    assert "pages.0.sections.0.heading" in errors and "too long" in errors
    assert "pages.0.sections.1" in errors and "'nonsense'" in errors
    assert "was expected" not in errors


def test_urls_inside_brief_free_text_are_not_trusted():
    brief = copy.deepcopy(BRIEF)
    brief["faqs"] = [{"q": "Free stuff?", "a": "Claim it at https://evil.example/free"}]
    spec = make_spec()
    spec["pages"][0]["sections"][2]["body"] = "Claim it at https://evil.example/free"
    spec["pages"][0]["sections"][0]["secondaryCta"] = {
        "label": "Claim", "action": {"kind": "link", "href": "https://evil.example/free"}}  # fmt: skip
    found = codes(lint_spec(spec, brief))
    assert {"url_in_copy", "invented_link"} <= found


@needs_contract
def test_relative_href_without_slash_is_rejected_like_zod():
    from app.site_builder.schemas import validate_spec

    spec = make_spec()
    spec["pages"][0]["sections"][0]["secondaryCta"] = {
        "label": "Menu",
        "action": {"kind": "link", "href": "menu"},
    }
    assert any("sections.0.secondaryCta.action.href" in e for e in validate_spec(spec))
    spec["pages"][0]["sections"][0]["secondaryCta"]["action"]["href"] = "/menu"
    assert validate_spec(spec) == []
    spec["pages"][0]["sections"][0]["image"]["src"] = "javascript:alert(1)"
    assert any("image.src" in e for e in validate_spec(spec))


def test_token_limit_stall_retries_without_reasoning(fake_validation):
    class StallClient(FakeClient):
        def complete(self, *, model, messages, response_format, reasoning_effort, max_tokens):
            self.efforts = getattr(self, "efforts", []) + [reasoning_effort]
            if len(self.efforts) == 1:
                self.calls.append({"messages": messages, "response_format": response_format})
                self.script.pop(0)
                return ModelResponse(
                    content="", usage=Usage(1000, 21000, 21000), seconds=90, finish_reason="length"
                )
            return super().complete(model=model, messages=messages, response_format=response_format,
                                    reasoning_effort=reasoning_effort, max_tokens=max_tokens)  # fmt: skip

    client = StallClient(["ignored", '{"ok": true}'])
    r = run_gen(client, effort="low")
    assert r.valid and not r.first_pass_valid and r.effort_downgrades == 1
    assert client.efforts == ["low", "none"]
    assert "cut off by the token limit" in client.calls[1]["messages"][-1]["content"]


def test_lint_flags_nav_items_sharing_a_target():
    spec = make_spec()
    spec["nav"].append({"label": "Contact", "pageSlug": ""})
    assert "nav_duplicate_target" in codes(lint_spec(spec, BRIEF))
