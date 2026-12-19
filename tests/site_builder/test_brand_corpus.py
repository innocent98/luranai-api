"""The precision/recall gate for the brand check. `brand_corpus/honest.json` must all pass and
`brand_corpus/impersonation.json` must all be blocked, as [kind, text] pairs (kind: `name` = a site or
business name, `field` = a button, heading or tagline, `slug` = an address). A change to the matcher
that breaks either side fails here. A false positive blocks a paying customer: when unsure, add the
name to honest.json and make the matcher pass it."""

import json
from pathlib import Path

import pytest

from app.site_builder import brands, slugs

CORPUS = Path(__file__).parent / "brand_corpus"
HONEST = json.loads((CORPUS / "honest.json").read_text())
IMPERSONATION = json.loads((CORPUS / "impersonation.json").read_text())


def blocked(kind: str, text: str) -> bool:
    if kind == "slug":
        return slugs.validate_slug(text) == "reserved" or bool(brands.find(text, lead=True))
    where = "site name" if kind == "name" else "heading"
    return bool(
        brands.check_fields({where: text}, None, {"site name"} if kind == "name" else set())
    )


def test_the_corpus_is_big_enough():
    assert len(HONEST) >= 60 and len(IMPERSONATION) >= 40, (len(HONEST), len(IMPERSONATION))


@pytest.mark.parametrize(("kind", "text"), HONEST, ids=[f"{k}:{t}" for k, t in HONEST])
def test_honest_names_pass(kind, text):
    if kind == "slug":
        assert brands.find(text, lead=True) == [], (text, brands.find(text, lead=True))
    else:
        assert not blocked(kind, text), (kind, text)


@pytest.mark.parametrize(
    ("kind", "text"),
    IMPERSONATION,
    ids=[f"{k}:{t.encode('unicode_escape').decode()}" for k, t in IMPERSONATION],
)
def test_impersonation_is_blocked(kind, text):
    assert blocked(kind, text), (kind, text)


def test_across_fields_a_financial_brand_with_bvn_or_otp_is_one_hit():
    fields = {
        "site name": "Secure Portal",
        "header button": "Login",
        "tagline": "Pay with Paystack",
    }
    assert brands.check_fields(fields, None, {"site name"}) == []  # honest on its own
    fields["nav 2"] = "Enter your OTP"
    hits = brands.check_fields(fields, None, {"site name"})
    assert [h.where for h in hits] == ["site (combined)"]
    # a channel brand with those words is not a bank
    assert brands.check_fields({"a": "Order on WhatsApp", "b": "Enter OTP"}, None, set()) == []


def test_one_stray_bank_mention_with_a_sign_in_page_is_not_a_hit():
    assert brands.check_fields({"tagline": "Pay with Paystack", "nav": "Customer Login"}) == []


def test_bidi_controls_and_mixed_alphabets_are_refused_with_their_own_message():
    hits = brands.check_fields({"site name": "Tr\u202eust"}, None, {"site name"})
    assert hits and hits[0].brand == brands.UNUSUAL_CHARACTERS
    assert "hidden or mixed-alphabet" in brands.message_for(hits)
    assert brands.unsafe_text("p\u0430ypal") and not brands.unsafe_text("Caf\u00e9 \u00c0 la carte")
    assert not brands.unsafe_text("\u041a\u043e\u0444\u0435 \u0434\u043e\u043c")  # all Cyrillic


def test_ordinary_names_with_apostrophes_accents_and_emoji_pass():
    for text in (
        "Ngozi's B\u00e9b\u00e9 Store",
        "Family \U0001f468\u200d\U0001f469\u200d\U0001f467 Bakery",
    ):
        assert brands.check_fields({"site name": text}, None, {"site name"}) == [], text


def test_a_brand_far_down_a_long_text_is_still_found_and_nothing_is_cached_for_it():
    brands._read_cached.cache_clear()
    long_text = "x " * 2000 + "Official Paystack"
    assert brands.find(long_text) == ["paystack"]
    assert brands._read_cached.cache_info().currsize == 0
    assert brands.find("a" * 100_000) == []  # bounded
