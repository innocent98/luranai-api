"""Public, read-only geo taxonomy endpoints (countries, regions, cities)."""

from typing import Any

from fastapi import APIRouter, Query, Request, Response, status
from pydantic import BaseModel

from app.core.geo import taxonomy
from app.utils.geo_http import geo_unprocessable

router = APIRouter()

CACHE_CONTROL = "public, max-age=86400"


class CountryItem(BaseModel):
    code: str
    name: str
    has_regions: bool


class CountriesResponse(BaseModel):
    version: int
    countries: list[CountryItem]


class PlaceItem(BaseModel):
    slug: str
    name: str


class RegionsResponse(BaseModel):
    version: int
    country: str
    regions: list[PlaceItem]


class CitiesResponse(BaseModel):
    version: int
    country: str
    region: str
    cities: list[PlaceItem]


def _etag() -> str:
    return f'"geo-v{taxonomy.TAXONOMY_VERSION}"'


def _cache_headers() -> dict[str, str]:
    return {"Cache-Control": CACHE_CONTROL, "ETag": _etag()}


def _client_has_current_copy(request: Request) -> bool:
    """True when If-None-Match matches the taxonomy ETag (weak validators allowed)."""
    header = request.headers.get("if-none-match")
    if not header:
        return False
    candidates = [part.strip() for part in header.split(",")]
    if "*" in candidates:
        return True
    return any(c.removeprefix("W/") == _etag() for c in candidates)


def _not_modified() -> Response:
    return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=_cache_headers())


@router.get("/countries", response_model=CountriesResponse)
def list_countries(request: Request, response: Response) -> Any:
    """All countries: Nigeria first, then A-Z by name."""
    if _client_has_current_copy(request):
        return _not_modified()
    response.headers.update(_cache_headers())
    return {
        "version": taxonomy.TAXONOMY_VERSION,
        "countries": [
            {"code": c.code, "name": c.name, "has_regions": c.has_regions}
            for c in taxonomy.list_countries()
        ],
    }


@router.get("/places", response_model=RegionsResponse | CitiesResponse)
def list_places(
    request: Request,
    response: Response,
    country: str = Query(...),
    region: str | None = Query(None),
) -> Any:
    """Regions of a country, or the cities of one region when `region` is given."""
    code = country.strip().upper()
    if not taxonomy.country_exists(code):
        raise geo_unprocessable(["query", "country"], "Unknown country code")

    if region is not None:
        if not taxonomy.has_regions(code):
            raise geo_unprocessable(["query", "region"], "This country has no regions")
        if not taxonomy.region_exists(code, region):
            raise geo_unprocessable(["query", "region"], "Unknown region for this country")

    if _client_has_current_copy(request):
        return _not_modified()
    response.headers.update(_cache_headers())

    if region is None:
        return {
            "version": taxonomy.TAXONOMY_VERSION,
            "country": code,
            "regions": [{"slug": p.slug, "name": p.name} for p in taxonomy.list_regions(code)],
        }
    return {
        "version": taxonomy.TAXONOMY_VERSION,
        "country": code,
        "region": region,
        "cities": [{"slug": p.slug, "name": p.name} for p in taxonomy.list_cities(code, region)],
    }
