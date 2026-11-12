"""scripts/generate_geo_taxonomy.py: pure builders are deterministic and the committed
regions module is exactly what the pinned pycountry produces."""

import importlib.util
import sys
from pathlib import Path

import pytest

from app.core.geo.regions_world import WORLD_REGIONS

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "generate_geo_taxonomy.py"
spec = importlib.util.spec_from_file_location("generate_geo_taxonomy", SCRIPT)
gen = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = gen  # dataclasses resolves string annotations via sys.modules
spec.loader.exec_module(gen)


def test_slugify_and_unique_slug():
    assert gen.slugify("Provence-Alpes-Côte d’Azur") == "provence-alpes-cote-dazur"
    assert gen.slugify("São Paulo") == "sao-paulo"
    assert gen.slugify("N'Djamena") == "ndjamena"
    taken = set()
    assert gen.unique_slug("abuja", taken, ["fct"]) == "abuja"
    assert gen.unique_slug("abuja", taken, ["fct"]) == "abuja-fct"
    assert gen.unique_slug("abuja", taken, ["fct"]) == "abuja-2"


def _city(i, name, admin1, pop, country="GH"):
    return gen.GeoCity(i, name, name, country, admin1, pop)


def test_build_cities_is_deterministic_and_order_independent():
    rows = [
        _city(3, "Kumasi", "02", 100),
        _city(1, "Accra", "01", 500),
        _city(2, "Accra", "02", 50),  # same name, other region -> suffixed slug
        _city(4, "Nowhere", "99", 10),  # unmapped admin1 -> dropped
    ]
    mapping = {"GH": {"01": "greater-accra", "02": "ashanti"}}
    a, dropped = gen.build_cities(rows, mapping)
    b, _ = gen.build_cities(list(reversed(rows)), mapping)
    assert a == b
    assert dropped == {"GH": 1}
    assert a["GH"]["greater-accra"] == [("accra", "Accra")]
    assert a["GH"]["ashanti"] == [("accra-ashanti", "Accra"), ("kumasi", "Kumasi")]
    assert gen.render_cities(a) == gen.render_cities(b)


def test_parse_geonames_rows():
    line = "\t".join(
        ["7", "Tema", "Tema", "", "5.6", "0.0", "P", "PPL", "GH", "", "01"]
        + ["", "", "", "161612", "", "", "Africa/Accra", "2020-01-01"]
    )
    (city,) = gen.parse_cities([line], frozenset({"GH"}))
    assert (city.geonameid, city.admin1, city.population) == (7, "01", 161612)
    assert gen.parse_cities([line], frozenset({"KE"})) == []
    assert gen.parse_admin1(["GH.01\tGreater Accra\tGreater Accra\t2306104\n"]) == {
        "GH.01": ("Greater Accra", "Greater Accra")
    }


def test_unmapped_admin1_fails_loudly():
    with pytest.raises(SystemExit):
        gen.map_admin1("GH", {"GH.77": ("Atlantis", "Atlantis")}, ["77"], {}, {}, {})


pycountry = pytest.importorskip("pycountry")


def _regions():
    subs = [
        gen.Sub(s.code, s.name, s.type, s.country_code, s.parent_code)
        for s in pycountry.subdivisions
    ]
    names = {c.alpha_2: getattr(c, "common_name", None) or c.name for c in pycountry.countries}
    have = {s.country_code for s in subs}
    territories = frozenset(c for c in names if c not in have)
    english = {
        "EG": {iso: n for n, iso in gen.ADMIN1_ISO_OVERRIDES["EG"].items() if n != "?"},
    }
    regions, _ = gen.build_regions(subs, sorted(names), names, territories, english)
    return regions


def test_regions_generation_is_deterministic():
    assert _regions() == _regions()


def test_committed_regions_match_generator():
    regenerated = {
        c: tuple((slug, name) for slug, name, _iso in rows) for c, rows in _regions().items()
    }
    assert regenerated == WORLD_REGIONS, "rerun scripts/generate_geo_taxonomy.py and bump version"


def test_territory_duplicates_are_not_regions_of_the_parent_country():
    regions = _regions()
    assert "polynesie-francaise" not in {s for s, _ in WORLD_REGIONS["FR"]}
    assert "puerto-rico" not in {s for s, _ in WORLD_REGIONS["US"]}
    assert "NG" not in regions
