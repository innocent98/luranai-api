import pytest

from app.core.geo.validation import (
    LOCATION_FIELDS,
    GeoValidationError,
    Location,
    resolve_location,
)
from app.utils.geo_http import from_geo_error, geo_unprocessable

NG_LAGOS_IKEJA = Location("NG", "lagos", "ikeja")


def _fails(current: Location, patch: dict, field: str, message: str) -> None:
    with pytest.raises(GeoValidationError) as exc:
        resolve_location(current, patch)
    assert exc.value.field == field
    assert exc.value.message == message


def test_location_fields_constant():
    assert LOCATION_FIELDS == ("country_code", "region_slug", "city_slug")


def test_full_valid_location():
    patch = {"country_code": "NG", "region_slug": "lagos", "city_slug": "ikeja"}
    assert resolve_location(Location(), patch) == NG_LAGOS_IKEJA


def test_country_only():
    assert resolve_location(Location(), {"country_code": "GH"}) == Location("GH", None, None)


def test_unknown_country():
    _fails(Location(), {"country_code": "XX"}, "country_code", "Unknown country code")


def test_region_without_country():
    _fails(
        Location(),
        {"region_slug": "lagos"},
        "region_slug",
        "region_slug requires country_code",
    )


def test_region_for_country_without_regions():
    _fails(
        Location(),
        {"country_code": "AW", "region_slug": "lagos"},
        "region_slug",
        "This country has no regions",
    )


def test_unknown_region_for_country():
    _fails(
        Location(),
        {"country_code": "NG", "region_slug": "atlantis"},
        "region_slug",
        "Unknown region for this country",
    )


def test_city_without_region():
    _fails(
        Location(),
        {"country_code": "NG", "city_slug": "ikeja"},
        "city_slug",
        "city_slug requires region_slug",
    )


def test_city_under_wrong_region():
    _fails(
        Location(),
        {"country_code": "NG", "region_slug": "ogun", "city_slug": "lagos-island"},
        "city_slug",
        "Unknown city for this region",
    )


def test_country_change_clears_region_and_city():
    assert resolve_location(NG_LAGOS_IKEJA, {"country_code": "GH"}) == Location("GH", None, None)


def test_country_none_clears_everything():
    assert resolve_location(NG_LAGOS_IKEJA, {"country_code": None}) == Location()


def test_region_change_clears_city():
    assert resolve_location(NG_LAGOS_IKEJA, {"region_slug": "ogun"}) == Location("NG", "ogun", None)


def test_explicit_conflict_country_none_with_region():
    _fails(
        NG_LAGOS_IKEJA,
        {"country_code": None, "region_slug": "lagos"},
        "region_slug",
        "region_slug requires country_code",
    )


def test_explicit_city_kept_when_region_also_in_patch():
    result = resolve_location(NG_LAGOS_IKEJA, {"region_slug": "ogun", "city_slug": "abeokuta"})
    assert result == Location("NG", "ogun", "abeokuta")


def test_noop_patch_returns_equal_location():
    assert resolve_location(NG_LAGOS_IKEJA, {}) == NG_LAGOS_IKEJA


def test_unchanged_stale_slug_is_accepted():
    stale = Location("NG", "gone-state", "gone-city")
    patch = {"country_code": "NG", "region_slug": "gone-state", "city_slug": "gone-city"}
    assert resolve_location(stale, patch) == stale


def test_stale_country_resent_unchanged_is_accepted():
    stale = Location("XX", None, None)
    assert resolve_location(stale, {"country_code": "XX"}) == stale


def test_changed_child_under_stale_parent_fails():
    _fails(
        Location("NG", "gone-state", None),
        {"city_slug": "ikeja"},
        "city_slug",
        "Unknown city for this region",
    )


def test_structural_rule_still_fires_for_unchanged_region():
    _fails(
        Location("NG", "lagos", None),
        {"country_code": None, "region_slug": "lagos"},
        "region_slug",
        "region_slug requires country_code",
    )


def test_resent_region_under_changed_country_is_revalidated():
    # The region value is unchanged, but its country changed, so it must be checked again.
    _fails(
        NG_LAGOS_IKEJA,
        {"country_code": "AW", "region_slug": "lagos"},
        "region_slug",
        "This country has no regions",
    )


def test_from_geo_error_builds_422():
    exc = from_geo_error(
        GeoValidationError("region_slug", "region_slug requires country_code"),
        loc_prefix=["body"],
    )
    assert exc.status_code == 422
    assert exc.detail == [
        {
            "type": "value_error",
            "loc": ["body", "region_slug"],
            "msg": "region_slug requires country_code",
        }
    ]


def test_geo_unprocessable_shape():
    exc = geo_unprocessable(("query", "country"), "bad")
    assert exc.status_code == 422
    assert exc.detail == [{"type": "value_error", "loc": ["query", "country"], "msg": "bad"}]


def test_geo_validation_error_is_not_a_value_error():
    assert not issubclass(GeoValidationError, ValueError)
