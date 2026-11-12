"""HTTP mapping for geo validation errors (kept out of app/core/geo, which is HTTP-free)."""

from collections.abc import Sequence

from fastapi import HTTPException, status

from app.core.geo.validation import GeoValidationError


def geo_unprocessable(loc: Sequence[str], message: str) -> HTTPException:
    """A 422 shaped like FastAPI's own request-validation errors."""
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail=[{"type": "value_error", "loc": list(loc), "msg": message}],
    )


def from_geo_error(err: GeoValidationError, *, loc_prefix: Sequence[str]) -> HTTPException:
    return geo_unprocessable([*loc_prefix, err.field], err.message)
