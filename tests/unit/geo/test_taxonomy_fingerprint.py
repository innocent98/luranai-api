import hashlib
import json

from app.core.geo.countries import COUNTRIES
from app.core.geo.cities_world import WORLD_CITIES
from app.core.geo.regions_ng import NG_CITIES, NG_REGIONS
from app.core.geo.regions_world import WORLD_REGIONS

EXPECTED = "f3c07b7874e3fcb7947dd4fd25ff9872c3b9a48f547f9877d7fa709a35904523"


def _fingerprint() -> str:
    payload = json.dumps(
        {
            "countries": COUNTRIES,
            "regions": NG_REGIONS,
            "cities": NG_CITIES,
            "world_regions": WORLD_REGIONS,
            "world_cities": WORLD_CITIES,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def test_taxonomy_fingerprint_matches():
    assert (
        _fingerprint() == EXPECTED
    ), "taxonomy changed: bump TAXONOMY_VERSION and update EXPECTED in the same commit"
