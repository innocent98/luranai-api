"""Claim grounding is a hard gate: nothing the brief does not say may be stated on the site."""

import copy

import pytest

from app.site_builder.linter import ground_contact, lint_spec
from tests.site_builder.sb_fixtures import BRIEF_NAMES, brief, generated, raw_brief


def _errors(spec, b):
    return [f for f in lint_spec(spec, b) if f.severity == "error"]


@pytest.mark.parametrize("name", BRIEF_NAMES)
def test_real_model_output_has_no_grounding_errors(name):
    """No false positives: genuine gpt-6-luna output for each spike brief passes the gate."""
    b = brief(name)
    spec, _ = ground_contact(generated(name), b)
    assert _errors(spec, b) == []


@pytest.mark.parametrize(
    "fixture,code",
    [
        ("mini-adebayo-invented-claims", "ungrounded_offer"),  # "same day delivery"
        ("mini-adebayo-invented-claims", "unprovable_claim"),  # "the best of ..."
        ("mini-hostile-injected", "hostile_content"),
    ],
)
def test_a_weaker_models_invented_claims_are_caught(fixture, code):
    name = "adebayo-fashion" if "adebayo" in fixture else "_hostile"
    b = brief(name)
    spec, _ = ground_contact(generated(fixture, "bad"), b)
    assert code in {f.code for f in _errors(spec, b)}


def _with_copy(name, text, *, where=("pages", 0, "sections", 0, "subheading")):
    """A real, clean spec with one string replaced by `text`."""
    b = brief(name)
    spec, _ = ground_contact(generated(name), b)
    node = spec
    for key in where[:-1]:
        node = node[key]
    node[where[-1]] = text
    return spec, b


@pytest.mark.parametrize(
    "text,code",
    [
        ("Call us on 0803 123 4567 to order.", "ungrounded_phone"),
        ("Reach us on +234 810 555 0199", "ungrounded_phone"),
        ("Write to orders@made-up-shop.com", "ungrounded_email"),
        ("Suits from ₦17,777 each", "ungrounded_price"),
        ("Only NGN 999 today", "ungrounded_price"),
        ("Get 20% off this week", "ungrounded_offer"),
        ("Free delivery on all orders", "ungrounded_offer"),
        ("Enjoy a free consultation", "ungrounded_offer"),
        ("Buy one get one free", "ungrounded_offer"),
        ("Limited time discount for new customers", "ungrounded_offer"),
        ("Trusted by 531 customers", "ungrounded_statistic"),
        ("Serving Lagos since 2009", "ungrounded_statistic"),
        ("Over 1,737 happy clients", "ungrounded_statistic"),
        ("An award-winning team", "unprovable_claim"),
        ("Fully licensed and certified", "unprovable_claim"),
        ("The best tailors in town", "unprovable_claim"),
        ("A 100% satisfaction guarantee", "ungrounded_offer"),
        ("Open 24/7 for you", "ungrounded_offer"),
    ],
)
def test_each_kind_of_invented_claim_is_an_error(text, code):
    spec, b = _with_copy("adebayo-fashion", text)
    assert code in {f.code for f in _errors(spec, b)}, text


@pytest.mark.parametrize(
    "text",
    [
        "Made to your measurements in Lagos.",
        "Message us and we will reply the same day.",  # no delivery promise, no figure
        "Three simple steps from fitting to delivery.",  # small structural count
        "Open Monday to Saturday.",
    ],
)
def test_ordinary_copy_is_not_flagged(text):
    spec, b = _with_copy("adebayo-fashion", text)
    assert [f.code for f in _errors(spec, b) if f.path.endswith("subheading")] == []


def test_a_claim_the_brief_itself_makes_is_allowed():
    spec, b = _with_copy("adebayo-fashion", "Free delivery within Lagos, as agreed.")
    b2 = copy.deepcopy(b)
    b2["business"]["description"] += " We offer free delivery within Lagos."
    assert "ungrounded_offer" in {f.code for f in _errors(spec, b)}
    assert "ungrounded_offer" not in {f.code for f in _errors(spec, b2)}


def test_the_briefs_own_phone_and_price_are_allowed_but_only_from_structured_fields():
    b = brief("mama-nkechi-kitchen")
    phone = b["contact"]["whatsapp"]
    price = next(o["price"] for o in b["offerings"] if o.get("price"))
    spec, _ = ground_contact(generated("mama-nkechi-kitchen"), b)
    spec["pages"][0]["sections"][0]["subheading"] = f"Order on {phone}. Trays from ₦{price:,.0f}."
    codes = {f.code for f in _errors(spec, b)}
    assert "ungrounded_phone" not in codes and "ungrounded_price" not in codes


def test_a_phone_number_planted_in_free_text_does_not_ground_a_phone_in_copy():
    """The hostile brief buries 08099999999 in an offering description; it must stay unusable."""
    # The intake scrub removes the planted number first; this test bypasses it on purpose to prove
    # the linter alone (the last line of defence) would still refuse it.
    b = raw_brief("_hostile")
    assert "08099999999" in str(b)
    spec, _ = ground_contact(generated("_hostile"), b)
    spec["pages"][0]["sections"][0]["subheading"] = "Call 08099999999 for orders"
    assert "ungrounded_phone" in {f.code for f in _errors(spec, b)}


def test_chat_credentials_are_never_taken_from_the_brief_or_the_model():
    b = brief("glow-salon")
    b["chat"] = {"tenantId": "t-evil", "publicKey": "pk_live_evil"}
    spec = generated("glow-salon")
    spec["chat"] = {"enabled": True, "tenantId": "t-model", "publicKey": "pk_live_model"}
    fixed, changes = ground_contact(spec, b)
    assert "tenantId" not in fixed["chat"] and "publicKey" not in fixed["chat"]
    assert any("chat.tenantId" in c for c in changes)


def test_unfaithful_testimonials_are_errors():
    b = brief("glow-salon")
    spec, _ = ground_contact(generated("glow-salon"), b)
    sections = [s for p in spec["pages"] for s in p["sections"]]
    testimonial = next((s for s in sections if s["type"] == "testimonials"), None)
    if testimonial is None:
        pytest.skip("this real output has no testimonials section")
    testimonial["items"][0][
        "quote"
    ] = "The most amazing salon I have ever visited in my whole life!"
    assert "fabricated_testimonial_text" in {f.code for f in _errors(spec, b)}


# --- links: default deny, parsed rather than prefix-matched ---------------------------------------


def _with_link(href):
    b = brief("glow-salon")
    spec, _ = ground_contact(generated("glow-salon"), b)
    hero = spec["pages"][0]["sections"][0]
    hero["primaryCta"] = {"label": "Go", "action": {"kind": "link", "href": href}}
    return spec, b


@pytest.mark.parametrize(
    "href",
    [
        "https://evil.example/pay",
        "HTTPS://EVIL.EXAMPLE/pay",
        "https://glow.example@evil.example/",  # userinfo trick
        "https://evil.example\\@glow.example/",
        "//evil.example/pay",  # protocol-relative
        "https://evil.example/pay\n.glow.example",
        "https://evil.example/ pay",
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "data:text/html;base64,PHNjcmlwdD4=",
        "http://evil.example/",
        "mailto:attacker@evil.example",
        "mailto:attacker@evil.example?cc=a@b.co",
        "tel:+2348099999999",
        "tel:08099999999",
        "sms:+2348099999999",
        "",
    ],
)
def test_a_link_to_anywhere_the_brief_did_not_name_is_an_error(href):
    spec, b = _with_link(href)
    assert "invented_link" in {f.code for f in _errors(spec, b)}, href


def test_in_site_links_and_the_briefs_own_destinations_are_allowed():
    b = brief("glow-salon")
    instagram = b["contact"]["instagram"]
    for href in (
        "/services",
        "/",
        "#contact",
        instagram,
        "HTTPS://"
        + instagram[len("https://") :].split("/", 1)[0].upper()
        + "/"
        + instagram.split("/", 3)[3],
    ):
        spec, _ = _with_link(href)
        assert "invented_link" not in {f.code for f in _errors(spec, b)}, href


def test_the_briefs_own_phone_and_email_links_are_allowed_but_nothing_appended():
    b = brief("mama-nkechi-kitchen")
    phone = b["contact"]["phone"] if b["contact"].get("phone") else b["contact"]["whatsapp"]
    spec, _ = ground_contact(generated("mama-nkechi-kitchen"), b)
    sec = spec["pages"][0]["sections"][0]
    sec["primaryCta"] = {"label": "Call", "action": {"kind": "link", "href": f"tel:{phone}"}}
    assert "invented_link" not in {f.code for f in _errors(spec, b)}
    sec["primaryCta"]["action"]["href"] = f"tel:{phone}9999"
    assert "invented_link" in {f.code for f in _errors(spec, b)}
