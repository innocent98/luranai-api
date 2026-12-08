# SOP: Explore Phase B0, location data (backend) (2026-11-09)

## What shipped

The backend now serves a static, versioned geo taxonomy (all ISO countries; Nigeria also has 37 states/FCT and 75 cities/areas; **expanded to states for 199 more countries and cities for nine in `docs/sop/geo_taxonomy_expansion.md`, 2026-11-12**), lets a **tenant** save its location and service reach on the existing tenant settings endpoint, and lets a **customer** save a coarse location plus the "Personalise Explore" switch. Nothing is ranked yet (ranking is B1). Contract version `explore-b0-v2`.

| Item | Reference |
|---|---|
| PR (`feature/explore-b0-location-backend` to `develop`) | open PR on this branch (its number is on the PR itself); never merged by the builder, the owner says "merge #N" |
| Plan (binding, v2 rulings D-A..D-G) | `docs/superpowers/plans/2026-11-09-explore-b0-backend.md` |
| Spec | `luran-chat` `docs/superpowers/specs/2026-11-09-explore-phase-b-design.md` (PR luran-chat#45) |
| FE contract | `docs/fe-integration-guide-explore-b0.md` (live captures in `docs/fe-integration-captures/explore-b0/`, `scripts/capture_explore_b0.py`) |
| Build ledger and per-task reports | `.superpowers/sdd/2026-11-09-explore-b0-backend/` |

| Task | Commit(s) |
|---|---|
| Plan | `32ef735` |
| 3 Taxonomy data and accessors | `788d919` |
| 4 Shared validation and 422 helper | `7de7768` |
| 5 Read-only geo API | `169ccbf` |
| 1 Migration `explore_b0_location` and model columns | `f714e81`, fixes `e074d84` (column widths), `d025239` (db-ops review) |
| 2 CD pii backfill hardening | `060984a` |
| 6 Tenant location on `PUT /api/v1/tenant` | `4693ec2` |
| 7 Location on directory and personal-businesses | `23c1730` |
| 8 Customer preferences and the limiter | `5f85b45`, fix `a26d9ef` (strict boolean) |
| 9 Live captures + FE guide | captures `4846c47` (79 captures + index, re-run after the geo sort fix), guide `a8b22f4` |

## Why

Explore Phase B ranks businesses for a customer. Location is its first signal, and tenants need weeks to fill it in, so the data and the endpoints ship first (the "long pole"). Owner decisions that bound the design: tenants enter their own location in dashboard settings; location is a ranking **boost** with an "Anywhere" option, **never a filter**; **no IP-based detection** (the browser time-zone hint is client-side only); coarse only, no coordinates are stored or requested; the Phase A personal-businesses endpoint keeps its behaviour and only gains four additive fields.

## How (decisions and tradeoffs)

| Area | Decision | Why / tradeoff |
|---|---|---|
| **Taxonomy (static code)** | Python module in `app/core/geo/`, not a DB table. Country list generated once from `pycountry` and pasted as a literal (`pycountry` is **not** a dependency). Only Nigeria has regions; every other country is country-only | no new table or dependency; ranking needs only slugs. A bad entry is a one-line fix |
| **Fingerprint rule** | `tests/unit/geo/test_taxonomy_fingerprint.py` hashes the whole taxonomy. **Any taxonomy edit must bump `TAXONOMY_VERSION` and update `EXPECTED` in the same commit**; the version is the geo `ETag` (`"geo-v1"`), so an edit without a bump would leave stale caches | keeps the 24 h cache honest |
| **Columns, no enum, no CHECK (spec 5.1)** | `VARCHAR` plus API-boundary validation. Slug widths are `region_slug` 40 and `city_slug` 60 (tenant and customer), `service_reach` 16 (`local \| nationwide \| worldwide`) | no `ALTER TYPE`; a taxonomy change never needs a migration |
| **Over-length slugs** | Slugs over 40/60 characters fail Pydantic's own `string_too_long` (the native error shape: `type`, `loc`, `msg`, `input`, `ctx`, no `url`; see captures 29 and 30), not the custom `value_error` shape | the schema already caps the width; the FE reads only `loc` and `msg` |
| **Migration** | One revision `explore_b0_location` (down `dc10_dual_currency_billing`): 4 tenant + 7 customer columns, partial index `ix_tenants_listed_region (country_code, region_slug) WHERE is_publicly_listed = true`, `SET LOCAL lock_timeout = '5s'`, guarded adds, no data steps, reversible | additive; the index is unused until B1 ranking (spec 7 lists it, near-zero cost on about 10K tenants) |
| **S1 CD safety** | CD runs the backfills at intermediate revisions, and `backfill_encrypt_pii.py` did a bare `select(CustomerUser)`, which would crash with `UndefinedColumn` once the migration adds columns (the PR #219 failure for payments). The select now uses `load_only(email, full_name, email_hash)`, in the **same PR** as the migration | Alternative rejected: reordering `alembic upgrade head` before the backfills (changes the multi-phase contract for every environment). See `docs/sop/cd_backfill_load_only.md`. **Update 2026-12-08:** CD no longer runs the backfills (`docs/sop/cd_drop_oneoff_backfills.md`), so this now matters only for the manual restore runbook |
| **S2 real paths** | The spec's `PATCH /tenants/me` is `PUT /api/v1/tenant` (already partial); the directory is `GET /api/v1/public/businesses` | a `PATCH` alias rejected (YAGNI, the dashboard uses `PUT`) |
| **S3 delete-activity not in B0** | `DELETE /api/v1/customer/explore/activity` deletes `explore_events`, a B1 table. It ships with `explore_b1_events` | a 204 that deletes nothing would be a silent lie |
| **S4 / D-A unset vs Anywhere** | Column `customer_users.explore_location_choice` (NULL = `unset`, else `anywhere` or `place`); `location_choice` is always present on GET and PUT. `PUT {"location": null}` = Anywhere (stored place cleared); a location object = `place` | the spec's `location: null` meant both "never chose" and "Anywhere", so the first-visit prompt would reappear on other devices |
| **S5-S6 / D-C** | `source` (`user` default, `hint`) is accepted but the chat client sends none and never persists the country hint. PUT returns the full GET body | |
| **S7 / D-D tenant cascade** | If an ancestor changes in the request and a dependent is not sent, the dependent is cleared (country change clears region and city; region change clears city). An explicit dependent invalid under the new ancestor is `422`. A place field is validated against the taxonomy **only when its value changed**, so an unchanged stale slug is accepted and unrelated saves never `422` (the dashboard resends the whole form). The two `requires` rules are structural and always run | **Clarification of D-D (accepted, Task 4):** a level also counts as changed when an **ancestor's resulting value changed**. With the literal "own value differs" reading, `NG/lagos` + `{country: GB, region: lagos}` would skip region validation and persist `GB/lagos`. Costs nothing against the contract tests; extra test `test_resent_region_under_changed_country_is_revalidated` |
| **S7 customer** | The customer PUT sends the whole `location` object: it replaces wholesale, needs no cascade, and is always fully validated (called with `current = Location()`) | |
| **S8 countries without regions** | `GET /geo/places?country=GB` is `200` with `regions: []`; adding `region` is `422` (`This country has no regions`); `country` is required, lowercase accepted | |
| **S9 private tenants** | Directory items with `is_private: true` return the four location fields as `null`, by omission in the private branch (same as `category`). Personal-businesses cannot return a private tenant (filtered to `is_publicly_listed`) | privacy on a public endpoint; Opus-reviewed |
| **S10 error shape** | Location rule violations are `{"detail": [{"type": "value_error", "loc": ["body", "<field>"], "msg": "..."}]}`; `country_code` is upper-cased server-side, slugs must already be lowercase, empty strings are `422`. `GeoValidationError` is **not** a `ValueError` (the tenant endpoint maps `ValueError` to 404) | an invalid location must never answer "Tenant not found" |
| **S11 / D-F `service_reach`** | Independent of the place fields; clearing the country does not clear it (the dashboard sends `service_reach: null` explicitly). B1 ranking: `null` counts as `nationwide`, and `local` in a country with no regions behaves like `nationwide` | |
| **S12 customer deletion** | Nothing built. The data is columns on the row. `explore_personalisation_enabled` is stored and returned but **inert until B1** (B1 now honours it; see `docs/sop/explore_b1_ranking_events.md`) | see Follow-ups |
| **S13 / limiter** | **10 location writes per minute per customer** (`explore_location_rate_limiter`, key = JWT customer id, non-blocking and atomic: `RedisRateLimiter.try_acquire`, so concurrent writes beyond the 10th get `429` immediately instead of queueing), on **every** `PUT /customer/explore/preferences` including personalisation-only and failing writes, counted after auth and before body validation. `GET` and the public geo reads are not limited | spec 5.5. Auth first: a 401 never spends budget. Malformed (unparseable) JSON is rejected before dependencies and does not count |
| **S14, S15** | FE guide named `fe-integration-guide-explore-b0.md`. `TenantListResponse` (admin lists) is not extended; `TenantResponse` is | |
| **S16 / D-E CORS** | Geo routes inherit the API-wide credentialed CORS (`BACKEND_CORS_ORIGINS`, exact origin echoed, never `*`). No `allow_origin_regex` was added | a `*.vercel.app` regex would loosen CORS for the whole API |
| **D-B display names** | The preferences `location` carries `country_name`, `region_name`, `city_name` (response only, resolved from the taxonomy; `null` when unset or the slug has left the taxonomy). A request containing them is `422` `extra_forbidden` | the chip renders names, not slugs |
| **Strict boolean (consent)** | `personalisation_enabled` is `StrictBool`: JSON `true`/`false` only. `"false"`, `"yes"`, `0`, `1` and `null` are `422` and change nothing; an absent key means unchanged | Opus finding: pydantic's lax bool would flip a consent flag from `"false"`/`1` |
| **Tenant response** | The four fields are plain `str \| None` on `TenantResponse` (a later taxonomy change can never 500 a read). Reads are never re-validated; the next write is | |
| **Rejected / not in B0** | `PATCH /tenants/me`; denormalised or ranked location; coordinates; DB table for the taxonomy; CHECK constraints; `DELETE /customer/explore/activity` (B1); a CORS regex | |

## What's involved

| Path | Change |
|---|---|
| `alembic/versions/explore_b0_location.py` | the migration (idempotent, reversible, lossy downgrade documented in its docstring) |
| `app/db/models/tenant.py`, `app/db/models/customer_user.py` | 4 and 7 new columns (no index on the model; Postgres-only DDL lives in the migration) |
| `app/core/geo/{countries,regions_ng,taxonomy,validation}.py` | taxonomy data, accessors (`TAXONOMY_VERSION`), `resolve_location`, `GeoValidationError` (no HTTP imports here) |
| `app/utils/geo_http.py` | `geo_unprocessable`, `from_geo_error` (the 422 shape) |
| `app/api/v1/endpoints/geo.py`, `app/api/v1/api.py` | `GET /api/v1/geo/countries`, `GET /api/v1/geo/places`; `Cache-Control: public, max-age=86400`, `ETag: "geo-v1"`, `304` on `If-None-Match` |
| `app/schemas/tenant.py`, `app/services/tenant_service.py`, `app/api/v1/endpoints/tenant.py` | `TenantUpdate`/`TenantResponse` fields, `update_tenant` resolves location, `GeoValidationError` mapped to 422 before the `ValueError` to 404 branch |
| `app/api/v1/endpoints/tenants_deprecated.py` | same except clause on the unmounted deprecated `PUT /tenants/{id}` (it calls the same `update_tenant`) |
| `app/schemas/visitor.py`, `app/services/visitor_service.py`, `app/schemas/explore.py`, `app/services/customer_explore_service.py` | four additive flat fields on directory and personal-businesses items; private redaction by omission; `ServiceReach` enum |
| `app/services/customer_explore_preferences_service.py`, `app/api/v1/endpoints/customer_explore.py`, `app/schemas/explore.py` | `GET`/`PUT /api/v1/customer/explore/preferences` (`Cache-Control: no-store`), limiter dependency |
| `app/utils/rate_limiter.py`, `app/utils/http_rate_limiter.py`, `docs/RATE_LIMITERS.md` | `RedisRateLimiter.try_acquire` (atomic, non-blocking) and `explore_location_rate_limiter` (10 / 60 s, key prefix `http_explore_location`, not relaxed in staging) using it |
| `scripts/backfill_encrypt_pii.py` | `load_only` on the `CustomerUser` select |
| `tests/unit/geo/`, `tests/api/v1/{test_geo_api,test_tenant_location,test_customer_explore_preferences}.py`, `tests/migrations/{test_explore_b0_location,test_backfill_pii_columns}.py`, additions in `test_public_businesses.py` and `test_customer_explore.py` | tests |
| `tests/migrations/test_of10_offerings.py` | head assertion loosened (it pinned dc10 as the only head, which fails whenever a new migration lands) |

Config and env: **none added**, no new dependency, nothing secret.

## Verification

| Area | Tests (all green at the time of each task's commit) |
|---|---|
| Taxonomy | `tests/unit/geo/test_taxonomy.py` + fingerprint: 13 (249 countries, 37 regions, 75 cities, name accessors, fresh lists) |
| Validation | `tests/unit/geo/test_location_validation.py`: 23+ (one per rule and message, cascade, D-D stale-slug cases, ancestor-changed extension, 422 shape, not a `ValueError`) |
| Geo API | `tests/api/v1/test_geo_api.py`: 21 (bodies, headers, 304, four 422 bodies in full, three `test_cors_*`) |
| Tenant | `tests/api/v1/test_tenant_location.py`: 33 (cascades, every message, stale stored slug, support agent 403, cross-tenant isolation, unknown key) |
| Directory | `test_public_businesses.py` (listed shows location; private is `is_private` with all four `null`), `test_customer_explore.py` (location fields; a private followed tenant is not returned) |
| Customer | `tests/api/v1/test_customer_explore_preferences.py`: 35+ (unset/anywhere/place, names, wholesale replace, switch never changes the choice, 429 shape and per-customer bucket, invalid writes count, one real-Redis limiter test, a real-Redis concurrency test (concurrent writes beyond 10/60 s get `429`, no hang), strict boolean) |
| Migration | `tests/migrations/test_explore_b0_location.py` (single head, up/down/up with column widths, existing rows get NULLs and `personalisation true`, tolerates pre-existing columns and index); whole `tests/migrations` 139 passed, 0 skipped, on scratch Postgres |
| Backfill | `tests/migrations/test_backfill_pii_columns.py`: fails on the bare select (compiled statement listed the new columns), passes with `load_only` |

Manual and review evidence:

- **Migration round trip on a scratch Postgres:** `upgrade head`, `downgrade -1` (back to `dc10_dual_currency_billing`), `upgrade head`; `alembic heads` shows one head `explore_b0_location`; `information_schema` shows widths 40/60 and `explore_personalisation_enabled` NOT NULL default `true`.
- **CD sequence on a throwaway DB** (`.github/workflows/cd.yml` order): `upgrade 145bebe88ecb`, secrets, payments, messages, pii backfills, `upgrade 3d8e2fa91c07`, user_admin backfill, `upgrade head`: reaches `explore_b0_location (head)`, exit 0. The **pre-fix** pii script on a DB at `145bebe88ecb` crashed with `psycopg2.errors.UndefinedColumn: column customer_users.location_country_code does not exist`; the fixed script ran clean. A second run seeded with real rows (2 customers, 1 tenant, 1 visitor, 1 tenant user) also exited 0 with hashes and encryption correct and a clean idempotent re-run.
- **Reviews:** `database-ops-engineer` reviewed the migration (approved after two fix rounds: widths, comments, lossy-downgrade and lock note, index-drift test). **Opus** reviewed Task 7 (privacy of the public directory, approved, no Critical/Important) and Task 8 (abuse limit and consent data, approved; findings: strict boolean, fixed in `a26d9ef`; concurrent-request hang, fixed in B0 for the customer location limiter by `fix(explore): customer location writes use a non-blocking atomic limiter...`, see Follow-ups). Per-task spec and quality reviews were clean.
- **Lint:** `poetry run ruff check app/` and `poetry run black --check app/` clean (ruff 0.8.6, black 24.10.0).
- **FE guide and live captures:** `docs/fe-integration-guide-explore-b0.md` holds every real request and response; its verification table says what was and was not exercised.
- **Whole-phase checks (full unit suite, CI, Opus phase review)** are Task 11 and are recorded on the PR, not here.

## Operate / roll back

**Order:** backend PR to `develop` and onto staging first (at the time, CD ran the five backfills and three upgrades, so the hardened pii backfill went in the same PR as the migration; since 2026-12-08 CD runs only `alembic upgrade head`, see `docs/sop/cd_drop_oneoff_backfills.md`), then the dashboard (location fields and nudge banner), then the chat location chip. No feature flag is needed (additive columns and endpoints). Deploy the migration off-peak: it takes ACCESS EXCLUSIVE on `tenants` for milliseconds (about 10K rows, the partial index starts empty); `lock_timeout = 5s` rolls the whole migration back cleanly if the lock is not granted.

**CORS:** `BACKEND_CORS_ORIGINS` on each environment decides which dashboard and Vercel preview origins can call the geo routes with credentials. An origin must be listed there; there is no regex. Confirm the lists per environment (ops config, not code).

**Roll back:** reverting the code is safe on its own; the columns are nullable or defaulted and old code ignores them. Leave the columns in place by default. `alembic downgrade -1` (drops the index and the 11 columns) is **lossy**: it destroys every saved tenant and customer location and every personalisation choice. Use it only if the migration itself is faulty, and take `pg_dump` of those columns first. The taxonomy is code: a bad entry is a one-line fix plus a `TAXONOMY_VERSION` bump (the fingerprint test enforces it); tenants who saved a slug that was later removed keep it stored and still read fine.

**Redis down:** the limiter fails open (`RATE_LIMIT_FAIL_OPEN`, the platform default), so the 10/min bound is best-effort during an outage.

**Config/env:** none added. No new setting, secret or dependency.

## Follow-ups

**Before B1**
- **Customer deletion (S12):** handled for Explore data by the FK `ON DELETE CASCADE`, `delete_customer_explore_data` (the one call a customer purge must make) and the tenant purge delete (see `docs/sop/explore_b1_ranking_events.md`, Privacy gate). Customer self-deletion itself is **still absent** (owner decision 1, 2026-11-12: later, with account consolidation).
- **Consent legal review (Q6):** default-on personalisation pending the owner's review. The switch is **no longer inert**: B1 honours it (nothing is stored while it is off; done, see the B1 SOP). The owner-pending part is the published privacy wording (drafted in the B1 SOP, gate G1).
- **`DELETE /api/v1/customer/explore/activity`:** done in B1 with `explore_b1_events` (S3); `200` with a JSON body, events only (`docs/sop/explore_b1_ranking_events.md`).
- After B1 ranking ships (B1 SOP: `docs/sop/explore_b1_ranking_events.md`): `ANALYZE tenants`, then check `idx_scan` on `ix_tenants_listed_region` (the index is unused until then).

**Known gaps (not fixed in B0)**
- **Shared blocking limiter (pre-existing, found by the Task 8 Opus review):** `enforce_identifier_limit` calls `RedisRateLimiter.acquire`, which blocks and sleeps instead of rejecting, so concurrent requests from one identifier hang instead of answering 429. **Fixed in B0 for the customer location writes only** (`fix(explore): customer location writes use a non-blocking atomic limiter...`, `RedisRateLimiter.try_acquire`; verified by a real-Redis concurrency test, not by a live capture). The shared `acquire` / `enforce_identifier_limit` behaviour remains for the other 11 callers (tenant, admin, internal): follow-up for the lead/owner.
- **Country and region sort (resolved in B0):** the live capture showed a code-point sort put "Åland" last and "Côte d'Ivoire" after Cyprus; fixed in `2969a07` with a diacritic-folding, case-insensitive key (`taxonomy._sort_key`). The data modules and the fingerprint did not change. Names are still pycountry's verbatim (e.g. "Congo, The Democratic Republic of the", "Virgin Islands, British"): owner may want friendlier labels, which is a taxonomy edit (bump `TAXONOMY_VERSION` and `EXPECTED`).
- **`personal-businesses` and the public profile lack a `Tenant.status == ACTIVE` filter (pre-existing):** a suspended listed tenant stays visible, and B0 now exposes its location to followers too.
- **`tenants_deprecated.py` is unmounted** (dead code); it gained a harmless except clause only.
- **Rate limiter fails open** when Redis is down (see Operate / roll back).
- **Seed data quality:** Nigerian and ISO names are user-visible text; a typo ships until the next release (fix plus version bump).
- **CD row-level coverage (done):** the sequence was re-run on a throwaway DB with seeded rows (2 customers, 1 tenant, 1 visitor, 1 tenant user at `145bebe88ecb`): exit 0, head `explore_b0_location`, rows survived and encrypted, new columns NULL and `explore_personalisation_enabled` true, second run idempotent.
- Confirm `BACKEND_CORS_ORIGINS` per environment (S16).
- **`Vary: Origin` on geo responses:** it should be sent on every `200`/`304`; today it is sent only when an allowed `Origin` is present, so a shared cache (CDN or proxy) could serve the dashboard a CORS-less copy for 24 h. Check whether any CDN fronts the API before fixing.
- **Migration `lock_timeout` scope:** `SET LOCAL lock_timeout = '5s'` lasts for the whole alembic transaction, so any later migration in the same deploy inherits it, and the "milliseconds" lock note in Operate only holds while this revision is the last one applied.
- **Capture script guard:** `scripts/capture_explore_b0.py` now aborts (exit 1, before touching Redis, the database or the capture folder) unless `DATABASE_URL`, `REDIS_URL` and `CAPTURE_API` hosts are localhost, 127.0.0.1 or [::1].
- **Naming drift from the plan:** the plan named the branch `feature/explore-b0-backend` and the SOP `explore_b0_location_backend.md`; they shipped as `feature/explore-b0-location-backend` and `explore_b0_location.md` (the lead's instruction).

**Review minors (deferred)**
- Task 4: dead `or country is None` in `validation.py` (around line 64); add a docstring note that callers normalise case.
- Task 5: no tests for `If-None-Match` `W/` or `*` list forms and none asserting a 422 lacks cache headers; `region=` (empty string) answers 422 "Unknown region" (C1 silent).
- Task 2: backfill test substring assertions are weak (`customer_users.email` is a prefix of `customer_users.email_hash`).
- Task 6: no raw-DB assertion that `service_reach` is stored as `local`; no API-level test for the ancestor-changed extension (covered at unit level).
- Task 8: error responses (401/422/429) carry no `no-store` (only 200s do); `_load` raises `LookupError` (500) if the row is hard-deleted between auth and write (not reachable in normal flow); `source: hint` is not expected from the chat client (D-C).
