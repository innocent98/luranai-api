"""Expanded (generated) taxonomy: per-country counts, NG golden, validation on a new country."""

import hashlib
import json
import re

import pytest

from app.core.geo import taxonomy
from app.core.geo.cities_world import WORLD_CITIES
from app.core.geo.regions_ng import NG_CITIES, NG_REGIONS
from app.core.geo.regions_world import WORLD_REGIONS
from app.core.geo.validation import GeoValidationError, Location, resolve_location

SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

# Nigeria is hand-curated and must never change: saved tenant/customer locations use its slugs.
NG_GOLDEN = "8fa93413057652bf24370d7ef7d8d927956686fc12339dd022089978c5fd6b26"

CITY_COUNTRIES = ("GH", "KE", "ZA", "EG", "GB", "US", "CA", "RW", "CM")

# (regions, cities) pinned per country; a data refresh that moves these is a deliberate change.
EXPECTED_COUNTS = {
    "GH": (16, 102),
    "KE": (47, 123),
    "ZA": (9, 307),
    "EG": (27, 242),
    "GB": (4, 866),
    "US": (51, 3409),
    "CA": (13, 517),
    "RW": (5, 45),
    "CM": (10, 87),
}


def test_ng_data_is_unchanged_golden():
    payload = json.dumps(
        {"regions": NG_REGIONS, "cities": NG_CITIES}, sort_keys=True, ensure_ascii=False
    )
    assert hashlib.sha256(payload.encode("utf-8")).hexdigest() == NG_GOLDEN
    assert "NG" not in WORLD_REGIONS and "NG" not in WORLD_CITIES  # never regenerated


def test_ng_still_served_with_same_shape():
    assert len(taxonomy.list_regions("NG")) == 37
    assert taxonomy.city_exists("NG", "lagos", "lagos-island")
    assert taxonomy.list_countries()[0].code == "NG"


def test_most_countries_have_regions():
    with_regions = [c for c in taxonomy.list_countries() if c.has_regions]
    assert len(with_regions) == 200  # 199 generated + NG
    # the 49 left out are territories with no ISO 3166-2 subdivisions
    assert not taxonomy.has_regions("AW") and not taxonomy.has_regions("PR")


@pytest.mark.parametrize("country", CITY_COUNTRIES)
def test_per_country_counts(country):
    regions, cities = EXPECTED_COUNTS[country]
    assert len(taxonomy.list_regions(country)) == regions
    assert sum(len(v) for v in WORLD_CITIES[country].values()) == cities


def test_us_has_states_and_dc_only():
    names = {p.name for p in taxonomy.list_regions("US")}
    assert len(names) == 51 and "District of Columbia" in names and "Puerto Rico" not in names


def test_gb_uses_the_four_nations():
    assert [p.slug for p in taxonomy.list_regions("GB")] == [
        "england",
        "northern-ireland",
        "scotland",
        "wales",
    ]


def test_small_city_lists_are_still_usable():
    for country in ("RW", "CM"):
        assert sum(len(v) for v in WORLD_CITIES[country].values()) >= 10


def test_slugs_are_valid_and_unique():
    for country, regions in WORLD_REGIONS.items():
        slugs = [s for s, _ in regions]
        assert all(SLUG.match(s) for s in slugs), country
        assert len(slugs) == len(set(slugs)), country
    for country, by_region in WORLD_CITIES.items():
        assert set(by_region) <= {s for s, _ in WORLD_REGIONS[country]}
        slugs = [s for rows in by_region.values() for s, _ in rows]
        assert all(SLUG.match(s) for s in slugs), country
        assert len(slugs) == len(set(slugs)), country  # unique country-wide


def test_every_generated_country_code_exists():
    for code in list(WORLD_REGIONS) + list(WORLD_CITIES):
        assert taxonomy.country_exists(code)


def test_city_is_scoped_to_its_region():
    assert taxonomy.city_exists("GH", "greater-accra", "accra")
    assert not taxonomy.city_exists("GH", "ashanti", "accra")
    assert taxonomy.region_name("KE", "nairobi-city") == "Nairobi City"


# --- validation on a newly enabled country -------------------------------------------


def test_gh_region_and_city_validate():
    loc = resolve_location(
        Location(),
        {"country_code": "GH", "region_slug": "greater-accra", "city_slug": "accra"},
    )
    assert loc == Location("GH", "greater-accra", "accra")


def test_gh_city_requires_region():
    with pytest.raises(GeoValidationError) as exc:
        resolve_location(Location(), {"country_code": "GH", "city_slug": "accra"})
    assert exc.value.field == "city_slug"
    assert exc.value.message == "city_slug requires region_slug"


def test_gh_city_must_belong_to_region():
    with pytest.raises(GeoValidationError) as exc:
        resolve_location(
            Location(),
            {"country_code": "GH", "region_slug": "ashanti", "city_slug": "accra"},
        )
    assert exc.value.message == "Unknown city for this region"


def test_ng_region_not_valid_under_gh():
    with pytest.raises(GeoValidationError) as exc:
        resolve_location(Location(), {"country_code": "GH", "region_slug": "lagos"})
    assert exc.value.message == "Unknown region for this country"


def test_region_without_cities_is_valid_with_no_city():
    # a region with no city in the dataset still validates when no city is chosen
    empty = (
        next(s for s, _ in WORLD_REGIONS["GH"] if s not in WORLD_CITIES["GH"])
        if any(s not in WORLD_CITIES["GH"] for s, _ in WORLD_REGIONS["GH"])
        else "greater-accra"
    )
    assert resolve_location(Location(), {"country_code": "GH", "region_slug": empty}).region_slug


def test_overseas_entries_are_not_regions_of_the_parent():
    assert len(taxonomy.list_regions("FR")) == 13
    assert not taxonomy.region_exists("FR", "guadeloupe")
    assert not taxonomy.region_exists("US", "puerto-rico")
