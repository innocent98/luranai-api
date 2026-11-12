import re
import unicodedata

from app.core.geo.countries import COUNTRIES
from app.core.geo.regions_ng import NG_CITIES, NG_REGIONS
from app.core.geo import taxonomy
from app.core.geo.taxonomy import (
    city_exists,
    city_name,
    country_exists,
    country_name,
    has_regions,
    list_cities,
    list_countries,
    list_regions,
    region_exists,
    region_name,
)


def _folded(name: str) -> tuple[str, str]:
    decomposed = unicodedata.normalize("NFKD", name)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.casefold(), name


SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def test_taxonomy_version_is_int():
    assert isinstance(taxonomy.TAXONOMY_VERSION, int)


def test_country_codes_are_upper_alpha2_and_unique():
    codes = [c for c, _ in COUNTRIES]
    assert all(re.fullmatch(r"[A-Z]{2}", c) for c in codes)
    assert len(codes) == len(set(codes))
    assert len(COUNTRIES) == 249


def test_country_spot_names():
    names = dict(COUNTRIES)
    assert names["NG"] == "Nigeria"
    assert names["GH"] == "Ghana"
    assert names["CI"] == "Côte d'Ivoire"
    assert names["GB"] == "United Kingdom"
    assert names["US"] == "United States"
    assert names["ZA"] == "South Africa"


def test_list_countries_ng_first_then_sorted_by_name():
    countries = list_countries()
    assert countries[0].code == "NG"
    rest = [c.name for c in countries[1:]]
    assert rest == sorted(rest, key=_folded)
    assert len(countries) == 249
    with_regions = {c.code for c in countries if c.has_regions}
    assert {"NG", "GH", "US", "GB"} <= with_regions
    assert "AW" not in with_regions


def test_list_countries_folds_diacritics():
    names = [c.name for c in list_countries()]

    def between(name: str, before: str, after: str) -> bool:
        return names.index(before) < names.index(name) < names.index(after)

    assert between("Åland Islands", "Afghanistan", "Albania")
    assert between("Côte d'Ivoire", "Costa Rica", "Croatia")
    assert between("Türkiye", "Tunisia", "Turkmenistan")


def test_ng_regions():
    slugs = [s for s, _ in NG_REGIONS]
    assert len(slugs) == 37
    assert len(set(slugs)) == 37
    assert "fct" in slugs and "lagos" in slugs
    assert all(SLUG.match(s) for s in slugs)


def test_ng_cities_integrity():
    region_slugs = {s for s, _ in NG_REGIONS}
    assert set(NG_CITIES) <= region_slugs
    assert all(NG_CITIES[r] for r in region_slugs)  # every region has a city
    city_slugs = [s for cities in NG_CITIES.values() for s, _ in cities]
    assert all(SLUG.match(s) for s in city_slugs)
    assert len(city_slugs) == len(set(city_slugs))  # unique country-wide
    assert 60 <= len(city_slugs) <= 100


def test_city_exists_is_region_scoped():
    assert city_exists("NG", "lagos", "lagos-island")
    assert not city_exists("NG", "ogun", "lagos-island")
    assert not city_exists("AW", "lagos", "lagos-island")


def test_regions_for_countries_without_regions():
    assert not has_regions("AW")
    assert has_regions("NG")
    assert list_regions("AW") == []
    assert not region_exists("AW", "lagos")
    assert region_exists("NG", "lagos")


def test_unknown_inputs_do_not_raise():
    assert not country_exists("ZZ")
    assert not has_regions("ZZ")
    assert list_regions("ZZ") == []
    assert list_cities("ZZ", "lagos") == []
    assert list_cities("NG", "nowhere") == []
    assert not region_exists("NG", "nowhere")
    assert not city_exists("NG", "nowhere", "ikeja")
    assert country_exists("NG")


def test_lists_are_sorted_and_fresh():
    regions = list_regions("NG")
    assert [r.name for r in regions] == sorted((r.name for r in regions), key=_folded)
    regions.clear()
    assert len(list_regions("NG")) == 37

    cities = list_cities("NG", "lagos")
    assert [c.name for c in cities] == sorted((c.name for c in cities), key=_folded)
    cities.pop()
    assert len(list_cities("NG", "lagos")) == 15

    countries = list_countries()
    countries.clear()
    assert len(list_countries()) == 249


def test_display_names():
    assert country_name("NG") == "Nigeria"
    assert region_name("NG", "lagos") == "Lagos"
    assert region_name("NG", "fct") == "FCT (Abuja)"
    assert city_name("NG", "lagos", "lagos-island") == "Lagos Island"
    assert city_name("NG", "bauchi", "bauchi-city") == "Bauchi"


def test_display_names_none_for_unknown():
    assert country_name("ZZ") is None
    assert region_name("ZZ", "lagos") is None
    assert region_name("NG", "nowhere") is None
    assert city_name("NG", "lagos", "nowhere") is None
    assert city_name("NG", "ogun", "lagos-island") is None  # wrong region
    assert city_name("ZZ", "lagos", "lagos-island") is None
