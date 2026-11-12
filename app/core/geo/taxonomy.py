"""Read-only accessors over the static geo taxonomy.

Lookups are indexed once at import. Listing functions return fresh lists so callers can
never mutate the underlying data. Country codes are expected already upper-case.
"""

import unicodedata
from dataclasses import dataclass

from app.core.geo.countries import COUNTRIES
from app.core.geo.cities_world import WORLD_CITIES
from app.core.geo.regions_ng import NG_CITIES, NG_REGIONS
from app.core.geo.regions_world import WORLD_REGIONS

# Bump whenever countries/regions/cities change (the fingerprint test enforces this);
# it feeds the ETag of the taxonomy endpoints.
TAXONOMY_VERSION: int = 2

_PRIORITY_COUNTRY = "NG"


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    has_regions: bool


@dataclass(frozen=True)
class Place:
    slug: str
    name: str


def _sort_key(name: str) -> tuple[str, str]:
    """A-Z key: diacritics folded, case-insensitive, original name as tie-break."""
    decomposed = unicodedata.normalize("NFKD", name)
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return folded.casefold(), name


_COUNTRY_NAMES: dict[str, str] = dict(COUNTRIES)

# country code -> region slug -> name (insertion order is the data order)
# (Nigeria is hand-curated in regions_ng; every other country is generated, see regions_world.)
_REGION_NAMES: dict[str, dict[str, str]] = {
    **{code: dict(regions) for code, regions in WORLD_REGIONS.items()},
    "NG": dict(NG_REGIONS),
}

# country code -> region slug -> city slug -> name
_CITY_NAMES: dict[str, dict[str, dict[str, str]]] = {
    **{
        code: {region: dict(cities) for region, cities in by_region.items()}
        for code, by_region in WORLD_CITIES.items()
    },
    "NG": {region: dict(cities) for region, cities in NG_CITIES.items()},
}

_COUNTRIES_SORTED: tuple[Country, ...] = tuple(
    Country(code=code, name=name, has_regions=code in _REGION_NAMES)
    for code, name in sorted(
        COUNTRIES, key=lambda item: (item[0] != _PRIORITY_COUNTRY, _sort_key(item[1]))
    )
)


def _sorted_places(names: dict[str, str]) -> list[Place]:
    return [
        Place(slug=slug, name=name)
        for slug, name in sorted(names.items(), key=lambda item: _sort_key(item[1]))
    ]


def list_countries() -> list[Country]:
    return list(_COUNTRIES_SORTED)


def country_exists(code: str) -> bool:
    return code in _COUNTRY_NAMES


def has_regions(code: str) -> bool:
    return code in _REGION_NAMES


def list_regions(code: str) -> list[Place]:
    return _sorted_places(_REGION_NAMES.get(code, {}))


def region_exists(code: str, region_slug: str) -> bool:
    return region_slug in _REGION_NAMES.get(code, {})


def list_cities(code: str, region_slug: str) -> list[Place]:
    return _sorted_places(_CITY_NAMES.get(code, {}).get(region_slug, {}))


def city_exists(code: str, region_slug: str, city_slug: str) -> bool:
    return city_slug in _CITY_NAMES.get(code, {}).get(region_slug, {})


def country_name(code: str) -> str | None:
    return _COUNTRY_NAMES.get(code)


def region_name(code: str, region_slug: str) -> str | None:
    return _REGION_NAMES.get(code, {}).get(region_slug)


def city_name(code: str, region_slug: str, city_slug: str) -> str | None:
    return _CITY_NAMES.get(code, {}).get(region_slug, {}).get(city_slug)
