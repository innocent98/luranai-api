# SOP: Geo taxonomy expansion, states for every country and cities for ten (2026-11-12)

## What shipped

The static location taxonomy (served by `GET /api/v1/geo/countries` and `/geo/places`) now has **regions (states, provinces, counties) for 199 more countries** on top of Nigeria, and **cities for nine more countries** (`GH KE ZA EG GB US CA RW CM`). Tenants (dashboard Company settings) and customers (Explore location picker) can now pick a place outside Nigeria. `TAXONOMY_VERSION` 1 -> 2 (ETag `"geo-v2"`). Contract version `explore-b0-v2` is unchanged: same endpoints, same shapes.

| Item | Reference |
|---|---|
| PR (`feature/geo-states-worldwide` -> `develop`) | on the PR itself; never merged by the builder |
| Parent feature | `docs/sop/explore_b0_location.md` |
| FE contract (updated, section 2.2a) | `docs/fe-integration-guide-explore-b0.md`; live captures in `docs/fe-integration-captures/explore-b0-geo-expansion/` |

Data attribution: **Contains data from GeoNames (geonames.org), CC BY 4.0** (cities). Regions come from ISO 3166-2 via the `pycountry` package.

## Why

Explore B0 seeded Nigeria only, by choice. Only `NG` had `has_regions: true`, so a Ghanaian or British tenant could choose a country and nothing else. The owner (2026-11-12) wanted other countries usable now, without a runtime dependency or runtime download.

## How

* **Generate once, commit the result.** `scripts/generate_geo_taxonomy.py` reads `pycountry` (new **dev-only** dependency, `poetry.lock` updated) and the GeoNames files, and writes two black-formatted static modules. Nothing is fetched or imported at runtime.
  * `app/core/geo/regions_world.py` : `WORLD_REGIONS` (199 countries, 3,575 regions).
  * `app/core/geo/cities_world.py` : `WORLD_CITIES` (9 countries, 5,698 cities).
* `app/core/geo/taxonomy.py` merges the generated data with the hand-curated Nigeria data; `Country.has_regions`, `validation.py` and the endpoints needed **no change** (they read the merged tables). NG stays first in country ordering.
* **Nigeria is never regenerated.** `regions_ng.py` is untouched (same 37 regions and 75 cities, same slugs), so saved NG locations cannot break. A golden hash test pins it.
* **Slugs**: lowercase ASCII, diacritics folded, apostrophes dropped, other runs of non-alphanumerics become `-`. Unique per country for regions and **unique country-wide for cities**. On a clash the larger city keeps the plain slug and the other gets `-<region-slug>` (then `-<geonameid>`). Slugs are frozen once committed: a later data refresh must keep existing slugs (the committed module is the source of truth, not the generator).
* **Cities -> region**: each GeoNames city carries an admin1 code, mapped to the ISO 3166-2 region by matching the GeoNames admin1 name to the ISO name (generic words like "County", "Province" stripped, diacritics folded), with explicit overrides for the few that differ (all 27 Egyptian governorates, Nairobi, Elgeyo-Marakwet, Kigali). The generator **fails loudly** on an unmapped admin1 code, so a refresh can never silently drop a region.
* **Payload sanity**: cities stay served per region, as before. Largest uncompressed responses: countries 13.4 KB, England cities 30.2 KB, California cities 18.9 KB, US regions 2.0 KB. No all-cities-at-once payload exists.

### Region level chosen per country

Rule: ISO 3166-2 **top-level** subdivisions (no parent), so parent/child duplicates never appear. Exceptions and exclusions:

| Country | Choice | Why |
|---|---|---|
| US | 50 states + District of Columbia (51) | The six "Outlying area" entries (PR, GU, ...) are separate countries in our list and are dropped. |
| GB | 4 nations: England, Scotland, Wales, Northern Ireland | ISO top level is the nations; counties/districts are 200+ mixed-type entries. Matches the GeoNames admin1 level, so cities map cleanly. |
| CA | 10 provinces + 3 territories (13) | |
| BE, MW, CV | Level 2 (BE: 10 provinces + Brussels; MW: 28 districts; CV: 22 municipalities) | The ISO top level is 3 / 3 / 2 umbrella regions people do not use. |
| BA | 3 entities (Federation, Republika Srpska, Brcko) | Cantons sit under one entity; kept top level. Revisit if asked. |
| FR | 13: 12 metropolitan regions + Corse | Every "Overseas ..." / "Outlying area" / "Dependency" entry (Guadeloupe, French Polynesia, Clipperton, US Puerto Rico, ...) is dropped: they are separate countries in our list or not places people live. Same rule for NL (Aruba, Curacao, Sint Maarten dropped; Bonaire/Saba/Sint Eustatius kept) and CN (Hong Kong, Macao dropped). |
| EG | English GeoNames names ("Giza", "Cairo") instead of ISO romanisation ("Al Jizah") | Customers do not know the romanised forms. Other transliterated countries (Saudi Arabia, Iraq, ...) still show ISO romanisation. |
| NG | Existing curated list, unchanged | Slug stability. |

**49 countries have no ISO 3166-2 subdivisions** (territories: Aruba, Puerto Rico, Hong Kong, Guam, ...), so they cannot get regions and stay `has_regions: false` (the dashboard shows "State and city options are not available ... yet. Your country is enough."). The owner's "all 249" is therefore 200 countries with regions (199 + NG).

### Counts

| Country | Regions | Cities (GeoNames, pop. > 15,000) |
|---|---:|---:|
| NG (curated, unchanged) | 37 | 75 |
| GH | 16 | 102 |
| KE | 47 | 123 |
| ZA | 9 | 307 |
| EG | 27 | 242 |
| GB | 4 | 866 |
| US | 51 | 3,409 |
| CA | 13 | 517 |
| RW | 5 | 45 |
| CM | 10 | 87 |
| 190 other countries with regions | 3,393 | 0 |

RW (45) and CM (87) are both above the 10-city floor. Zero cities were dropped in any country. One Egyptian city (New Cairo) has an empty GeoNames admin1 and is mapped to Cairo by an explicit override. `CA` has one region and `KE` one region with no city (valid; a location is country + region).

## What's involved

| Path | Change |
|---|---|
| `scripts/generate_geo_taxonomy.py` | new: generator (pure builders + `main()`) |
| `app/core/geo/regions_world.py`, `app/core/geo/cities_world.py` | new: generated data |
| `app/core/geo/taxonomy.py` | merges generated data with NG; `TAXONOMY_VERSION = 2` |
| `pyproject.toml`, `poetry.lock` | `pycountry` in the **dev** group only |
| `tests/unit/geo/test_world_taxonomy.py` | counts per country, NG golden, slug rules, validation on GH |
| `tests/unit/geo/test_generate_geo_taxonomy.py` | generator determinism, committed regions == generator output |
| `tests/unit/geo/test_taxonomy_fingerprint.py` | fingerprint now includes generated data |
| `tests/api/v1/test_geo_api.py`, `test_taxonomy.py`, `test_location_validation.py` | `GB` was the "country without regions" fixture and now has regions; switched to `AW`; ETag-follows-version tests |
| `docs/fe-integration-guide-explore-b0.md` | section 2.2a + stale statements corrected |

No migration, no config, no frontend change. Both front ends were read: `luran-dashboard` `LocationFields.tsx` shows the region/city selects when `has_regions` is true and fetches cities per region; `luran-chat` `explore-geo.ts` / `LocationModal.tsx` do the same, with an in-memory cache per page load and no hard-coded `NG`. (Their old mock fixtures still show only NG with regions; that is test data, not behaviour.)

## Verification

* Fast local checks only (CI runs the rest): `ruff check app/`, `black --check app/`, the geo test files above (all green).
* Captured live from a locally running `uvicorn`: countries, regions for GH and US, cities for GH/greater-accra, US/california and GB/england, AW (no regions), the three 422/ETag cases (see the FE guide verification table).
* Generator re-run produces byte-identical modules (committed modules are its output; `test_committed_regions_match_generator` enforces regions, the fingerprint test enforces all data).

## Operate / roll back

* **Refresh the data** (only deliberately, never needed routinely): download `cities15000.zip` and `admin1CodesASCII.txt` from `https://download.geonames.org/export/dump/` into a scratch dir **outside the repo**, unzip, then from the repo root `poetry run python -I scripts/generate_geo_taxonomy.py --geonames-dir <dir>`. The raw files are untrusted data and are never committed or executed. Then bump `TAXONOMY_VERSION`, update `EXPECTED` in `test_taxonomy_fingerprint.py` and the counts in `test_world_taxonomy.py`. Check that no existing slug changed.
* **Deploy**: ordinary backend deploy; static data only. Browsers that cached the v1 countries list (`max-age=86400`) may show "not available yet" for up to 24 h.
* **Roll back**: revert the PR. Locations saved under the new data (e.g. `GH` + `greater-accra`) would then fail validation only when that field is next *changed*; unchanged stale values pass untouched (existing validation rule), so reads keep working.

## Follow-ups

* Region display names for non-Latin-script countries are ISO romanisation (Saudi Arabia, Iraq, Iran, ...); consider English overrides like Egypt's.
* Cities > 15,000 population only: small towns are absent (Rwanda has 45). Switching to `cities5000` or adding free-text areas needs an owner decision.
* The two front ends' mock fixtures still model a Nigeria-only world; refresh them when convenient.
* `BA` (3 entities) and countries whose ISO top level is an umbrella may deserve the level-2 treatment if users ask.
