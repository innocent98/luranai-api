import hashlib
import json

from app.core.geo.countries import COUNTRIES
from app.core.geo.regions_ng import NG_CITIES, NG_REGIONS

EXPECTED = "c2baa8f01c8a8305c548335cbb4e76cad0753887665133217b7e2283f77217f6"


def _fingerprint() -> str:
    payload = json.dumps(
        {"countries": COUNTRIES, "regions": NG_REGIONS, "cities": NG_CITIES},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def test_taxonomy_fingerprint_matches():
    assert (
        _fingerprint() == EXPECTED
    ), "taxonomy changed: bump TAXONOMY_VERSION and update EXPECTED in the same commit"
