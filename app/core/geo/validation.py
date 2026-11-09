"""Shared location validation: patch resolution, cascade-clear and taxonomy checks.

Framework-free on purpose (no HTTP imports); the 422 mapping lives in app/utils/geo_http.py.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from app.core.geo import taxonomy

LOCATION_FIELDS: tuple[str, ...] = ("country_code", "region_slug", "city_slug")


@dataclass(frozen=True)
class Location:
    country_code: str | None = None
    region_slug: str | None = None
    city_slug: str | None = None


class GeoValidationError(Exception):
    """A location value failed validation.

    Deliberately NOT a ValueError subclass: endpoints map ValueError to 404.
    """

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


def resolve_location(current: Location, patch: Mapping[str, str | None]) -> Location:
    """Apply `patch` over `current`, cascade-clear dependents, and validate the result.

    `patch` holds only the keys the request set (values may be None). A dependent level
    not in the patch is cleared when its ancestor's value changed.

    Structural rules ("X requires Y") are always checked. Taxonomy-membership rules run
    only for a level that changed: its own value differs from `current`, or an ancestor
    changed (so re-sending an old slug under a new country is still validated). An
    unchanged value, even a stale slug that has left the taxonomy, passes untouched.
    """
    country = patch["country_code"] if "country_code" in patch else current.country_code
    country_changed = country != current.country_code

    if "region_slug" in patch:
        region = patch["region_slug"]
    else:
        region = None if country_changed else current.region_slug
    region_changed = country_changed or region != current.region_slug

    if "city_slug" in patch:
        city = patch["city_slug"]
    else:
        city = None if region_changed else current.city_slug
    city_changed = region_changed or city != current.city_slug

    if country is not None and country_changed and not taxonomy.country_exists(country):
        raise GeoValidationError("country_code", "Unknown country code")

    if region is not None:
        if country is None:
            raise GeoValidationError("region_slug", "region_slug requires country_code")
        if region_changed:
            if not taxonomy.has_regions(country):
                raise GeoValidationError("region_slug", "This country has no regions")
            if not taxonomy.region_exists(country, region):
                raise GeoValidationError("region_slug", "Unknown region for this country")

    if city is not None:
        if region is None or country is None:
            raise GeoValidationError("city_slug", "city_slug requires region_slug")
        if city_changed and not taxonomy.city_exists(country, region, city):
            raise GeoValidationError("city_slug", "Unknown city for this region")

    return Location(country_code=country, region_slug=region, city_slug=city)
