"""The name a new site starts with: the business name, the first message only as a fallback."""

from types import SimpleNamespace

import pytest

from app.site_builder import naming


def tenant(display_name):
    return SimpleNamespace(display_name=display_name)


@pytest.mark.parametrize(
    "display_name,expected",
    [
        ("Mama Nkechi's Kitchen", "Mama Nkechi's Kitchen"),
        ("  Glow \n Salon\t ", "Glow Salon"),
        (
            "Café Brûlée 🍰",
            "Café Brûlée 🍰",
        ),  # the name keeps its accents and emoji; only the address folds
        ("Zero\u200bWidth\x00Name", "Zero Width Name"),
        ("", None),
        ("   ", None),
        ("🍕🍕", None),
        ("---", None),
        (None, None),
    ],
)
def test_business_name(display_name, expected):
    assert naming.business_name(tenant(display_name)) == expected


def test_business_name_of_no_tenant():
    assert naming.business_name(None) is None


def test_a_very_long_business_name_is_cut_at_a_word():
    name = naming.business_name(tenant("Word " * 60))
    assert name is not None and len(name) <= naming.SITE_NAME_MAX and name.endswith("Word")


def test_initial_name_prefers_the_business_name():
    assert naming.initial_site_name(tenant("Glow Salon"), "A bakery in Lagos") == "Glow Salon"


def test_initial_name_falls_back_to_the_request_then_a_default():
    assert naming.initial_site_name(tenant(""), "A bakery in Lagos") == "A bakery in Lagos"
    long = "A bakery in Lagos that sells puff puff and also does weddings across the whole city"
    out = naming.initial_site_name(None, long)
    assert 0 < len(out) <= naming.PROMPT_NAME_MAX and long.startswith(out)
    assert naming.initial_site_name(None, "  \n ") == "My website"
