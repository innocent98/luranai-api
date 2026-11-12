"""Generate the static geo taxonomy data modules (run by hand; never at runtime).

    poetry run python -I scripts/generate_geo_taxonomy.py --geonames-dir <dir> [--out-dir app/core/geo]

Inputs
  * regions: ISO 3166-2 via the pinned dev dependency `pycountry` (top-level subdivisions).
  * cities:  GeoNames `cities15000.txt` + `admin1CodesASCII.txt` (CC BY 4.0), read from
             --geonames-dir. Download them into a scratch dir OUTSIDE the repo; they are
             never committed. The files are parsed as plain data and nothing in them is run.

Outputs (committed, black-formatted, deterministic)
  * app/core/geo/regions_world.py : WORLD_REGIONS  (every country except NG)
  * app/core/geo/cities_world.py  : WORLD_CITIES   (CITY_COUNTRIES except NG)

Nigeria keeps its hand-curated data in regions_ng.py and is never regenerated, so saved
tenant/customer NG locations cannot change slug.

The pure functions (`build_regions`, `build_cities`, `render_*`) take plain data so tests can
drive them with a small fixture. Only `main()` touches pycountry, the filesystem and black.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

CURATED_COUNTRY = "NG"
# Countries that get a city list generated from GeoNames (NG is curated, not generated).
CITY_COUNTRIES: tuple[str, ...] = ("GH", "KE", "ZA", "EG", "GB", "US", "CA", "RW", "CM")

# Countries where the top level of ISO 3166-2 is not what people call a state/province, so we
# use the level below it (a level-1 entry with no children is kept).
USE_SECOND_LEVEL: frozenset[str] = frozenset({"BE", "MW", "CV"})

# ISO type labels of top-level entries that are really separate countries in our country list
# (e.g. FR-PF French Polynesia, US-PR Puerto Rico).
_TERRITORY_TYPE_PREFIXES = ("Overseas", "Outlying", "Dependency")

# GeoNames admin1 name (as it appears in admin1CodesASCII) -> ISO 3166-2 code, for the names
# that do not match the ISO English name even after suffix stripping.
ADMIN1_ISO_OVERRIDES: dict[str, dict[str, str]] = {
    "KE": {"Nairobi County": "KE-30", "Elegeyo-Marakwet": "KE-05"},
    "RW": {"Kigali": "RW-01"},
    "EG": {
        "Dakahlia": "EG-DK",
        "Red Sea": "EG-BA",
        "Beheira": "EG-BH",
        "Faiyum": "EG-FYM",
        "Gharbia": "EG-GH",
        "Alexandria": "EG-ALX",
        "Ismailia": "EG-IS",
        "Giza": "EG-GZ",
        "Monufia": "EG-MNF",
        "Minya": "EG-MN",
        "Cairo": "EG-C",
        "Qalyubia": "EG-KB",
        "New Valley": "EG-WAD",
        "Sharqia": "EG-SHR",
        "Suez": "EG-SUZ",
        "Beni Suweif": "EG-BNS",
        "Port Said": "EG-PTS",
        "Damietta": "EG-DT",
        "Kafr el-Sheikh": "EG-KFS",
        "Qena": "EG-KN",
        "Sohag": "EG-SHG",
        "South Sinai": "EG-JS",
        "North Sinai": "EG-SIN",
        "Luxor": "EG-LX",
        "Matruh": "EG-MT",
        "Asyut": "EG-AST",
        "Aswan": "EG-ASN",
        # GeoNames leaves admin1 "00" (name "?") on one city, New Cairo, in Cairo governorate.
        "?": "EG-C",
    },
}

# GeoNames admin1 names that carry no usable region (their cities are dropped and counted).
ADMIN1_DROP: dict[str, frozenset[str]] = {}

# Countries whose ISO romanised names are replaced by the English GeoNames admin1 names
# (customers know "Giza", not "Al Jizah"). Applies only to regions that have a GeoNames match.
ENGLISH_NAMES_FROM_GEONAMES: frozenset[str] = frozenset({"EG"})

_GENERIC_SUFFIX = re.compile(r"\b(county|province|governorate|region|state|district)\b", re.I)

ATTRIBUTION = "Contains data from GeoNames (geonames.org), CC BY 4.0"


def fold(text: str) -> str:
    """Strip diacritics: NFKD, drop combining marks and non-ASCII leftovers' marks."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def slugify(text: str) -> str:
    ascii_text = fold(text).encode("ascii", "ignore").decode("ascii").lower()
    ascii_text = ascii_text.replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")


def _match_key(text: str) -> str:
    text = re.sub(r"\[.*?\]", "", text)
    text = _GENERIC_SUFFIX.sub("", text)
    return "".join(ch for ch in fold(text).casefold() if ch.isalnum())


def clean_name(name: str) -> str:
    """ISO names sometimes carry a bracketed alias, e.g. 'Wales [Cymru GB-CYM]'."""
    return re.sub(r"\s*\[.*?\]", "", name).strip()


def unique_slug(base: str, taken: set[str], fallbacks: Sequence[str]) -> str:
    """base, else base-<fallback>..., else base-2, base-3... (always unique within `taken`)."""
    candidates = [base] + [f"{base}-{fb}" for fb in fallbacks if fb]
    for cand in candidates:
        if cand and cand not in taken:
            taken.add(cand)
            return cand
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    slug = f"{base}-{n}"
    taken.add(slug)
    return slug


@dataclass(frozen=True)
class Sub:
    """The slice of a pycountry Subdivision the generator needs."""

    code: str  # e.g. "US-CA"
    name: str
    type: str
    country_code: str
    parent_code: str | None


def _is_territory_dup(
    sub: Sub, country_names: Mapping[str, str], territories: frozenset[str]
) -> bool:
    """True for a top-level entry that is really another country in our list."""
    suffix = sub.code.split("-", 1)[1]
    if sub.type.startswith(_TERRITORY_TYPE_PREFIXES):
        return True  # FR-971 Guadeloupe, FR-CP Clipperton, US-PR ...: separate countries or none
    if suffix == sub.country_code:
        return False
    if suffix not in territories:
        return False
    other = country_names[suffix]
    a, b = _match_key(sub.name), _match_key(other)
    return bool(a) and bool(b) and (a in b or b in a)


def select_regions(
    country: str,
    subs: Iterable[Sub],
    country_names: Mapping[str, str],
    territories: frozenset[str],
) -> list[Sub]:
    """The subdivisions of `country` that become its regions."""
    all_subs = [s for s in subs if s.country_code == country]
    top = [s for s in all_subs if s.parent_code is None]
    top = [s for s in top if not _is_territory_dup(s, country_names, territories)]
    if country not in USE_SECOND_LEVEL:
        return top
    top_codes = {s.code for s in top}
    with_children = {s.parent_code for s in all_subs if s.parent_code in top_codes}
    second = [s for s in all_subs if s.parent_code in top_codes]
    return [s for s in top if s.code not in with_children] + second


def build_regions(
    subs: Sequence[Sub],
    countries: Iterable[str],
    country_names: Mapping[str, str],
    territories: frozenset[str],
    english_names: Mapping[str, Mapping[str, str]] | None = None,
) -> tuple[dict[str, list[tuple[str, str, str]]], dict[str, dict[str, str]]]:
    """-> ({country: [(slug, name, iso_code)]}, {country: {iso_code: slug}}).

    Countries are processed A-Z; regions sorted by (name, code) so output is deterministic.
    The third tuple element (ISO code) is for city mapping only and is not written out.
    """
    english_names = english_names or {}
    regions: dict[str, list[tuple[str, str, str]]] = {}
    iso_to_slug: dict[str, dict[str, str]] = {}
    for country in sorted(countries):
        if country == CURATED_COUNTRY:
            continue
        chosen = select_regions(country, subs, country_names, territories)
        if not chosen:
            continue
        taken: set[str] = set()
        rows: list[tuple[str, str, str]] = []
        override = english_names.get(country, {})
        ordered = sorted(
            chosen,
            key=lambda s: (fold(override.get(s.code, clean_name(s.name))).casefold(), s.code),
        )
        for sub in ordered:
            name = override.get(sub.code, clean_name(sub.name))
            base = slugify(name) or sub.code.split("-", 1)[1].lower()
            slug = unique_slug(base, taken, [sub.code.split("-", 1)[1].lower()])
            rows.append((slug, name, sub.code))
        regions[country] = rows
        iso_to_slug[country] = {iso: slug for slug, _name, iso in rows}
    return regions, iso_to_slug


@dataclass(frozen=True)
class GeoCity:
    geonameid: int
    name: str
    asciiname: str
    country: str
    admin1: str
    population: int


def parse_admin1(lines: Iterable[str]) -> dict[str, tuple[str, str]]:
    """admin1CodesASCII.txt -> {'GH.01': (name, asciiname)}."""
    out: dict[str, tuple[str, str]] = {}
    for line in lines:
        parts = line.rstrip("\n").split("\t")
        if len(parts) >= 3:
            out[parts[0]] = (parts[1], parts[2])
    return out


def parse_cities(lines: Iterable[str], countries: frozenset[str]) -> list[GeoCity]:
    """cities15000.txt (tab separated, 19 columns) -> rows for `countries` only."""
    out: list[GeoCity] = []
    for line in lines:
        f = line.rstrip("\n").split("\t")
        if len(f) < 15 or f[8] not in countries:
            continue
        out.append(
            GeoCity(
                geonameid=int(f[0]),
                name=f[1],
                asciiname=f[2],
                country=f[8],
                admin1=f[10],
                population=int(f[14] or 0),
            )
        )
    return out


def map_admin1(
    country: str,
    admin1_names: Mapping[str, tuple[str, str]],
    admin1_codes: Iterable[str],
    iso_to_slug: Mapping[str, str],
    region_names: Mapping[str, str],
    subs_by_iso: Mapping[str, Sub],
) -> tuple[dict[str, str], dict[str, str]]:
    """-> ({admin1 code: region slug}, {admin1 code: english name}). Raises on an unmapped code
    that is not explicitly dropped, so a data update can never silently lose a region."""
    by_key: dict[str, str] = {}
    for iso, slug in iso_to_slug.items():
        by_key[_match_key(region_names[slug])] = iso
        by_key.setdefault(_match_key(subs_by_iso[iso].name), iso)
    overrides = ADMIN1_ISO_OVERRIDES.get(country, {})
    drops = ADMIN1_DROP.get(country, frozenset())
    mapping: dict[str, str] = {}
    english: dict[str, str] = {}
    for code in sorted(set(admin1_codes)):
        name, ascii_name = admin1_names.get(f"{country}.{code}", ("?", "?"))
        if name in drops:
            continue
        iso = (
            overrides.get(name)
            or by_key.get(_match_key(name))
            or by_key.get(_match_key(ascii_name))
        )
        if iso is None or iso not in iso_to_slug:
            raise SystemExit(f"unmapped GeoNames admin1 {country}.{code} {name!r}: add an override")
        mapping[code] = iso_to_slug[iso]
        english[code] = name
    return mapping, english


def build_cities(
    cities: Sequence[GeoCity],
    admin1_to_slug: Mapping[str, Mapping[str, str]],
) -> tuple[dict[str, dict[str, list[tuple[str, str]]]], dict[str, int]]:
    """-> ({country: {region_slug: [(slug, name)]}}, {country: dropped_count}).

    City slugs are unique country-wide (largest city keeps the plain slug). Within a region
    cities are sorted by (name, slug).
    """
    result: dict[str, dict[str, list[tuple[str, str]]]] = {}
    dropped: dict[str, int] = defaultdict(int)
    for country in sorted({c.country for c in cities}):
        taken: set[str] = set()
        per_region: dict[str, list[tuple[str, str]]] = defaultdict(list)
        mine = [c for c in cities if c.country == country]
        for c in sorted(mine, key=lambda c: (-c.population, c.geonameid)):
            region = admin1_to_slug.get(country, {}).get(c.admin1)
            if region is None:
                dropped[country] += 1
                continue
            base = slugify(c.asciiname) or slugify(c.name) or f"city-{c.geonameid}"
            slug = unique_slug(base, taken, [region, str(c.geonameid)])
            per_region[region].append((slug, c.name))
        result[country] = {
            region: sorted(rows, key=lambda r: (fold(r[1]).casefold(), r[1], r[0]))
            for region, rows in sorted(per_region.items())
        }
    return result, dict(dropped)


def render_regions(regions: Mapping[str, Sequence[tuple[str, str, str]]], iso_version: str) -> str:
    out = [
        '"""World regions (states / provinces / counties) for every country except Nigeria.',
        "",
        "GENERATED by scripts/generate_geo_taxonomy.py - do not edit by hand.",
        f"Source: ISO 3166-2 via pycountry {iso_version} (top-level subdivisions; see",
        "docs/sop/geo_taxonomy_expansion.md for per-country level choices). Nigeria's curated",
        "list lives in regions_ng.py and is never regenerated. Any edit changes the taxonomy",
        "fingerprint: bump TAXONOMY_VERSION and update EXPECTED in the same commit.",
        '"""',
        "",
        "# country code -> ((region slug, name), ...) in name order",
        "WORLD_REGIONS: dict[str, tuple[tuple[str, str], ...]] = {",
    ]
    for country in sorted(regions):
        out.append(f'    "{country}": (')
        for slug, name, _iso in regions[country]:
            out.append(f"        ({slug!r}, {name!r}),")
        out.append("    ),")
    out.append("}")
    return "\n".join(out) + "\n"


def render_cities(cities: Mapping[str, Mapping[str, Sequence[tuple[str, str]]]]) -> str:
    out = [
        f'"""{ATTRIBUTION}.',
        "",
        "World cities for the countries listed below (Nigeria's curated list is in regions_ng.py).",
        "GENERATED by scripts/generate_geo_taxonomy.py from GeoNames cities15000 (places with",
        "population > 15000) - do not edit by hand. Each city is mapped to its region through the",
        "GeoNames admin1 code. Any edit changes the taxonomy fingerprint: bump TAXONOMY_VERSION and",
        "update EXPECTED in the same commit.",
        '"""',
        "",
        "# country code -> region slug -> ((city slug, name), ...). City slugs are unique",
        "# country-wide.",
        "WORLD_CITIES: dict[str, dict[str, tuple[tuple[str, str], ...]]] = {",
    ]
    for country in sorted(cities):
        out.append(f'    "{country}": {{')
        for region, rows in cities[country].items():
            out.append(f"        {region!r}: (")
            for slug, name in rows:
                out.append(f"            ({slug!r}, {name!r}),")
            out.append("        ),")
        out.append("    },")
    out.append("}")
    return "\n".join(out) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--geonames-dir", required=True, type=Path)
    parser.add_argument("--out-dir", type=Path, default=Path("app/core/geo"))
    args = parser.parse_args(argv)

    import black  # dev dependency
    import pycountry  # dev dependency

    def fmt(src: str) -> str:
        return black.format_str(
            src, mode=black.Mode(line_length=100, target_versions={black.TargetVersion.PY311})
        )

    subs = [
        Sub(s.code, s.name, s.type, s.country_code, s.parent_code) for s in pycountry.subdivisions
    ]
    all_countries = sorted(c.alpha_2 for c in pycountry.countries)
    have_subs = {s.country_code for s in subs}
    country_names = {
        c.alpha_2: (getattr(c, "common_name", None) or c.name) for c in pycountry.countries
    }
    # Countries with no ISO 3166-2 subdivisions of their own (territories): a top-level entry
    # of another country that duplicates one of these is dropped.
    territories = frozenset(c for c in country_names if c not in have_subs)

    admin1 = parse_admin1(
        (args.geonames_dir / "admin1CodesASCII.txt").read_text(encoding="utf-8").splitlines(True)
    )
    geo_cities = parse_cities(
        (args.geonames_dir / "cities15000.txt").read_text(encoding="utf-8").splitlines(True),
        frozenset(CITY_COUNTRIES),
    )

    # English names first (EG), so slugs derive from them.
    english: dict[str, dict[str, str]] = {
        country: {iso: name for name, iso in ADMIN1_ISO_OVERRIDES[country].items() if name != "?"}
        for country in ENGLISH_NAMES_FROM_GEONAMES
    }
    regions, iso_to_slug = build_regions(subs, all_countries, country_names, territories, english)

    subs_by_iso = {s.code: s for s in subs}
    admin1_to_slug: dict[str, dict[str, str]] = {}
    for country in CITY_COUNTRIES:
        names = {slug: name for slug, name, _ in regions[country]}
        codes = [c.admin1 for c in geo_cities if c.country == country]
        mapping, _eng = map_admin1(country, admin1, codes, iso_to_slug[country], names, subs_by_iso)
        admin1_to_slug[country] = mapping
    cities, dropped = build_cities(geo_cities, admin1_to_slug)

    out_dir: Path = args.out_dir
    (out_dir / "regions_world.py").write_text(
        fmt(render_regions(regions, version("pycountry"))), encoding="utf-8"
    )
    (out_dir / "cities_world.py").write_text(fmt(render_cities(cities)), encoding="utf-8")

    print(f"regions: {sum(len(v) for v in regions.values())} across {len(regions)} countries")
    for country in CITY_COUNTRIES:
        if country in cities:
            n = sum(len(v) for v in cities[country].values())
            print(
                f"  {country}: {len(regions[country])} regions, {n} cities, dropped {dropped.get(country, 0)}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
