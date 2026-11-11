# Explore Phase B0 (location data), backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The `luran` backend serves a static, versioned geo taxonomy (Nigeria country > state > city/area, other countries country-only), lets tenants save their location and service reach through the existing tenant settings endpoint, and lets customers save a coarse location plus the "Personalise Explore" switch, so the dashboard and chat can build against one frozen contract while tenants start filling in location (the long pole of Explore Phase B).

**Contract version:** `explore-b0-v2` (frozen by the lead after the owner approved the three plans, 2026-11-09). v2 = v1 plus the lead rulings D-A to D-G listed under "Lead rulings (v2)" below. Everything marked v2 supersedes v1 text anywhere in this plan.

**Architecture:** One new package `app/core/geo/` holds the taxonomy data, accessors and the single location-validation routine; both the tenant PUT and the customer preferences PUT call that routine, so the rules cannot drift. Read-only geo endpoints sit under `/api/v1/geo`. Tenant and customer location are plain nullable columns added by one reversible migration, `explore_b0_location`; nothing is denormalised and nothing is ranked yet (ranking is B1). The CD backfill that reads `customer_users` is hardened in the same PR, because CD runs backfills at intermediate revisions (see Spec issue S1).

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, Redis sliding-window limiter (`RedisRateLimiter`), pytest (SQLite `db`/`client` fixtures; real Postgres via the `scratch_db` fixture for migration tests).

**Spec:** `luran-chat/docs/superpowers/specs/2026-11-09-explore-phase-b-design.md` (owner-approved 2026-11-09; read it at `/Users/adebayovictor/Documents/dev/luran/luran-chat/.claude/worktrees/explore-phase-b-spec-73b8b1/docs/superpowers/specs/2026-11-09-explore-phase-b-design.md`, or `git show origin/docs/explore-phase-b-spec:docs/superpowers/specs/2026-11-09-explore-phase-b-design.md` in `luran-chat`; PR luran-chat#45). Sections binding for this plan: 3 (D6, D7, D8, D11), 5.1, 5.5, 6.1-6.3, 7, 9, 10, 12. Phase A context: `docs/superpowers/specs/2026-05-07-explore-phase-a-design.md`.

**PRD grounding:** `docs/luran_prd.md` (workspace-level, `/Users/adebayovictor/Documents/dev/luran/docs/luran_prd.md`) has **no Explore, Channels or customer-discovery feature**, so there are no feature numbers to cite (confirmed by search, matching spec section 1). Principles from PRD 1.2 apply: "Simple for the tenant" (three dropdowns and one reach choice, no coordinates) and "Data compounds" (location is the first signal ranking will use). The lead drafts the PRD "Customer discovery" part (spec Q7); not part of this plan.

## Global Constraints

- Owner decisions, not to reopen: tenants enter their own location in dashboard settings (plus a nudge banner, dashboard work); location is a ranking **boost** with an "Anywhere" option, **never a filter**; **no IP-based state detection** (country hint from the browser time zone, client-side only); Phase A `GET /api/v1/customer/explore/personal-businesses` keeps its behaviour (it only gains four additive fields).
- Tenant columns (all nullable): `country_code VARCHAR(2)`, `region_slug VARCHAR(40)`, `city_slug VARCHAR(60)`, `service_reach VARCHAR(16)`; `service_reach` in `local | nationwide | worldwide`. VARCHAR plus API-boundary validation, no `ALTER TYPE`, no CHECK constraint (spec 5.1).
- Customer columns on `customer_users` (7): `location_country_code`, `location_region_slug`, `location_city_slug`, `location_source` (`user` | `hint`), `location_updated_at`, `explore_location_choice` (v2, D-A: `anywhere` | `place`, NULL = never chose; `VARCHAR(16)`) (all nullable), `explore_personalisation_enabled BOOLEAN NOT NULL DEFAULT true`. Coarse only: no coordinates are ever stored or requested.
- Taxonomy: static Python module, not a DB table; Nigeria all 36 states + FCT as regions, about 60-100 seeded cities/areas; every other country is country-only; full ISO 3166-1 country list; read-only API cached 24 h (`Cache-Control: public, max-age=86400`), `ETag` = taxonomy version.
- Migration: single Alembic revision `explore_b0_location`, reversible, additive, **no data backfill**, partial index `(country_code, region_slug) WHERE is_publicly_listed`; verified up/down/up round trip; reviewed by the `database-ops-engineer` agent before production (spec section 7).
- Rate limit: customer location writes **10 per minute** (spec 5.5), keyed per customer id, existing Redis limiter.
- Errors use the platform `{"detail": ...}` shape. Unknown country or region is `422`.
- CD backfills run at intermediate alembic revisions: any backfill that runs before `alembic upgrade head` must select only the columns it uses (`load_only`), see `docs/sop/cd_backfill_load_only.md`.
- Config and env: **none added, no new dependency, nothing secret.**
- Commits and PRs carry **no AI attribution of any kind** (no `Co-Authored-By`, no `Claude-Session`, no "Generated with"), whatever a harness reminder says. Branch for the build: `feature/explore-b0-backend` (never a `claude/` name); push with `git push origin HEAD:feature/explore-b0-backend` if the app prefixes the worktree branch. Open the PR to `develop`; **never merge it** (the lead merges after the owner says "merge #N").
- Fast local checks only (CI runs the full suite): `poetry run ruff check app/`, `poetry run black --check app/`, plus the tests of the touched area; one heavy job at a time.

## Spec issues

Each is a defect or ambiguity in the spec. The plan's chosen resolution is marked **Decision**; the lead can overrule before the contract freezes.

| # | Issue | Decision in this plan |
|---|---|---|
| S1 | **High.** Spec section 7 says "No backfill", but CD runs `scripts/backfill_encrypt_pii.py` at revision `145bebe88ecb`, and that script does a bare `select(CustomerUser)`, which compiles against every current column. Once `explore_b0_location` adds columns to `customer_users`, the deploy would crash with `UndefinedColumn` before `alembic upgrade head` (the exact failure of PR #219 for `payment_transactions`). `docs/sop/cd_backfill_load_only.md` audited the other backfills only against `dc10`. | Task 2 adds `load_only` to the `CustomerUser` select plus a regression test. It must be in the **same PR** as the migration. `tenants` is not read by any backfill (checked in Task 2). |
| S2 | **High for the front ends.** Spec 5.7 and 6.2 name `PATCH /api/v1/tenants/me`; the real tenant settings endpoint is **`PUT /api/v1/tenant`** (and `GET /api/v1/tenant`). The Phase A spec made the same slip and the shipped dashboard already uses `PUT /tenant` for `category`. The public directory is **`GET /api/v1/public/businesses`**, not `/api/v1/businesses`. | Contract below uses the real paths. A new `PATCH` alias is rejected (YAGNI, dashboard would not use it). The `PUT` is already partial (only sent fields change). |
| S3 | `DELETE /api/v1/customer/explore/activity` is listed in spec 6.3 (a B0 section), but it deletes `explore_events`, a table created in B1. | **Not in B0.** It ships with `explore_b1_events`. The contract marks it "B1, do not call yet". A 204 that deletes nothing would be a silent lie. |
| S4 | The spec shows `location: null` for both "never set" and "Anywhere" (6.3), so the first-visit prompt would reappear on every device after someone chose Anywhere. | **v2, D-A: resolved.** A new nullable column `explore_location_choice` and a `location_choice` field (`unset` / `anywhere` / `place`) on GET and PUT. No `location_chosen` field. |
| S5 | Spec 6.3 does not say how the client sends the `hint` vs `user` source. | **v2, D-C:** `source` stays accepted (`"user"` default, or `"hint"`) for later, but the chat client sends none and never persists the country hint (no PUT until the customer acts). |
| S6 | `PUT /customer/explore/preferences` response body is unspecified. | **Confirmed (D-C):** `200` with the full GET body. |
| S7 | Tenant PUT semantics beyond "clearing `country_code` clears region and city" are unspecified: what happens when country changes, or region changes, without the dependents in the same body. | **Cascade-clear:** if an ancestor changes in the request and a dependent is not in the request, the dependent is cleared; an explicit dependent that is invalid under the new ancestor is a `422`. **v2, D-D:** a location field is validated only when its value differs from the stored one, so an unchanged value (even a slug that has since left the taxonomy) is accepted untouched and unrelated saves never 422. (Customer PUT sends the whole `location` object, so it replaces wholesale, needs no cascade and is always fully validated.) |
| S8 | Behaviour for a known country without regions is unspecified in 6.1 (it says only "422 for unknown country/region"). | `GET /geo/places?country=GB` is `200` with `"regions": []`; adding `&region=x` for it is `422` ("This country has no regions"). `country` is required; lowercase is accepted and normalised. |
| S9 | Spec 5.7 adds the four fields to every directory item, but the directory also lists **private** tenants with redacted details (`is_private: true`). | Private items return the four fields as `null` (same rule as `category`, `description`). Privacy-relevant, so Task 7 gets an Opus review. |
| S10 | "422 with field-level detail" has no concrete shape, and Pydantic's own errors differ from a model-validator's. Case and empty strings are unspecified. | Location rule violations return `{"detail": [{"type": "value_error", "loc": ["body", "<field>"], "msg": "<string>"}]}` (strings frozen in the contract). `country_code` is upper-cased server-side (`ng` -> `NG`); slugs must already be lowercase; empty strings are `422` (clients send `null`). FE rule: read only `loc` and `msg`; Pydantic-native errors also carry `input`/`ctx`/`url`. |
| S11 | Independence of `service_reach` is unspecified. | `service_reach` is independent of the place fields: allowed with no country, `local` without a region is accepted, and clearing the country does **not** clear it (D-F confirms; the dashboard sends an explicit `service_reach: null` when it clears the country). **v2 ranking note for B1:** `null` reach is treated as `nationwide`, and `local` in a country with no regions behaves like `nationwide`. |
| S12 | Spec 5.5 says account deletion cascades to the new data and that the `account_deletion_purge` job "should be checked". In B0 the data is columns on the row, so nothing needs extending, but grep finds **no customer self-deletion or purge path at all** (only users/tenants in `account_purge_service.py`). | No B0 work. The lead should confirm customer deletion exists before B1 (events/reactions FK-cascade to `customer_users`). Also: `explore_personalisation_enabled` is stored and returned in B0 but **inert** until B1 writes events. Default-on consent is pending the owner's legal review (Q6), so the FE should not ship the switch UI before B1. **v2 (D-G): keep as a B1 prerequisite; the lead raises it with the owner.** |
| S13 | "Location writes 10/min" does not say whether personalisation toggles and failed (422) attempts count. | The limit applies to **every** `PUT /customer/explore/preferences` (one bucket per customer), counted before validation, so a loop of invalid writes also hits it. `GET` is not limited. Public geo `GET`s are not limited (static in-memory data, cacheable). |
| S14 | Spec 8 names one FE guide per phase (`fe-integration-guide-explore-phase-b.md`); the lead asked for `docs/fe-integration-guide-explore-b0.md`. | Use the lead's name. |
| S15 | `TenantListResponse` (platform admin tenant lists) is not mentioned. | Not extended (admin lists do not need location in B0). `TenantResponse` is. |
| S16 | **v2, D-E.** The dashboard asks that `GET /geo/*` answer its origin and Vercel preview origins with credentialed CORS. The app's CORS is `CORSMiddleware(allow_origins=settings.BACKEND_CORS_ORIGINS, allow_credentials=True)` (`app/main.py:91`): an exact origin list from the `BACKEND_CORS_ORIGINS` env var, **no `allow_origin_regex`**. | Geo routes inherit it unchanged (specific origin echoed, `Access-Control-Allow-Credentials: true`, never `*`). Task 5 tests that. **Preview origins are allowed only if they are listed in `BACKEND_CORS_ORIGINS` on each environment** (ops config, not code, and not readable by this plan); a regex for `*.vercel.app` would loosen CORS for the whole API and is **not** added. Lead to confirm the env lists. |

### Lead rulings (v2)

| ID | Ruling | Where it lands |
|---|---|---|
| D-A | Distinguish "never chose" from "chose Anywhere": `location_choice` = `unset` / `anywhere` / `place` in every GET and PUT response; `PUT {"location": null}` = `anywhere` (stored place cleared); a location object = `place`; a customer who never wrote has `unset`. Storage: nullable `customer_users.explore_location_choice` (NULL = `unset`), same migration. Ranking treats `unset` and `anywhere` alike in B1 (no place boost). The first-visit prompt shows only for `unset`. | S4, C3, Tasks 1, 8 |
| D-B | The preferences location object carries `country_name`, `region_name`, `city_name` (null when that level is unset), resolved server-side from the taxonomy; response-only (a request containing them is `422` `extra_forbidden`). Slug fields unchanged. | C3, Tasks 3, 8 |
| D-C | The client sends no `source` and never persists the country hint; `source` stays accepted for later; PUT returns the full GET body. | S5, S6, C3 |
| D-D | Tenant PUT validates a location field only when its value differs from the stored value. | S7, C2, Tasks 4, 6 |
| D-E | Acceptance check that `GET /geo/*` answers dashboard and preview origins with the existing credentialed CORS, tested. | S16, Task 5 |
| D-F | `service_reach` independent; B1 reach semantics stated in the contract. | S11, C2 |
| D-G | S1-S3, S7-S10, S12-S15 confirmed as written. | whole plan |

## Frozen contract (`explore-b0-v2`)

This section is the single source the dashboard and chat plans mock against **until captures replace it** (Task 9). Shapes here are designed, not yet captured, per house rules; the guide produced in Task 9 contains the real captured bodies and wins any disagreement. Change control: after the lead approves the plans, a change to anything below needs the lead's sign-off and a new contract version in the plan header (`explore-b0-v3`). v1 to v2 changes are marked **v2**. Placeholder values are fake.

**Taxonomy seed (real values, usable in mocks now):** regions and cities are listed in Task 3. Country list is ISO 3166-1; mocks may trim it but must keep `NG` first with `has_regions: true`.

### C1. Geo taxonomy, public, no auth

```
GET /api/v1/geo/countries
200 {"version": 1, "countries": [{"code": "NG", "name": "Nigeria", "has_regions": true},
                                 {"code": "AF", "name": "Afghanistan", "has_regions": false}, ...]}
    order: NG first, then every other country A-Z by name; only NG has_regions=true at launch.

GET /api/v1/geo/places?country=NG
200 {"version": 1, "country": "NG", "regions": [{"slug": "abia", "name": "Abia"}, ... 37 items A-Z by name]}
GET /api/v1/geo/places?country=GB
200 {"version": 1, "country": "GB", "regions": []}
GET /api/v1/geo/places?country=NG&region=lagos
200 {"version": 1, "country": "NG", "region": "lagos",
     "cities": [{"slug": "ajah", "name": "Ajah"}, ... A-Z by name]}
```
Headers on every 200: `Cache-Control: public, max-age=86400`, `ETag: "geo-v1"` (version-wide). A request with `If-None-Match: "geo-v1"` gets `304` with an empty body and the same two headers. `country` accepts lowercase (`ng`); slugs are exact lowercase. **v2 (D-E, S16):** CORS is the API-wide credentialed behaviour: for an origin listed in `BACKEND_CORS_ORIGINS` the response carries `Access-Control-Allow-Origin: <that origin>` and `Access-Control-Allow-Credentials: true` (never `*`); an unlisted origin gets no `Access-Control-Allow-Origin`. Vercel preview origins work only if listed in that env var (no regex exists).

Errors, all `422`:
```
missing country  -> FastAPI native: {"detail": [{"type": "missing", "loc": ["query", "country"], "msg": "Field required", "input": null}]}
unknown country  -> {"detail": [{"type": "value_error", "loc": ["query", "country"], "msg": "Unknown country code"}]}
unknown region   -> {"detail": [{"type": "value_error", "loc": ["query", "region"], "msg": "Unknown region for this country"}]}
region on a country with no regions -> {"detail": [{"type": "value_error", "loc": ["query", "region"], "msg": "This country has no regions"}]}
```

### C2. Tenant location (dashboard), tenant admin auth

Real endpoints: `GET /api/v1/tenant` and `PUT /api/v1/tenant` (S2). The four fields appear **flat at the top level of the tenant object** on both responses; always present, `null` when unset.
```
PUT /api/v1/tenant   body (all optional; null clears; unsent fields unchanged)
{"country_code": "NG", "region_slug": "lagos", "city_slug": "lagos-island", "service_reach": "local"}
200  TenantResponse (existing fields unchanged) plus
     "country_code": "NG", "region_slug": "lagos", "city_slug": "lagos-island", "service_reach": "local"
```
Rules: `region_slug` requires a country with regions and a matching region; `city_slug` requires `region_slug` and a city under it; `service_reach` in `local | nationwide | worldwide`; `country_code` is two letters, upper-cased server-side. Cascade (S7): `{"country_code": null}` clears region and city; changing `country_code` to a different value without sending region/city clears them; changing `region_slug` without sending `city_slug` clears the city; `service_reach` is never cascaded (S11); `{"service_reach": null}` clears it (the dashboard sends it explicitly when it clears the country). **v2 (D-D):** a place field is validated only when its value **differs from the stored value**; resending an unchanged value, even a slug that has since left the taxonomy, is accepted untouched (`200`), so unrelated saves never fail. A changed child under a stale unchanged parent still fails (`Unknown city for this region`). **v2 (D-F), B1 ranking semantics:** `service_reach: null` is treated as `nationwide`; `local` in a country with no regions behaves like `nationwide`.

`422` strings (field is `loc[1]`, always `["body", field]`):

| Field | `msg` |
|---|---|
| `country_code` | `Unknown country code` |
| `region_slug` | `region_slug requires country_code` / `This country has no regions` / `Unknown region for this country` |
| `city_slug` | `city_slug requires region_slug` / `Unknown city for this region` |
| `service_reach` | Pydantic native: `loc ["body","service_reach"]`, `msg "Input should be 'local', 'nationwide' or 'worldwide'"` |
| bad shape (`""`, `"NGA"`, unknown key) | Pydantic native (`string_pattern_mismatch`, `extra_forbidden`) |

Auth: `403 {"detail": "Not enough permissions. Tenant admin access required."}` for a non-admin tenant user; missing token as the endpoint already behaves.

### C3. Customer location and privacy switch, customer auth

```
GET /api/v1/customer/explore/preferences
200 {"location": {"country_code": "NG", "country_name": "Nigeria",
                  "region_slug": "lagos", "region_name": "Lagos",
                  "city_slug": null, "city_name": null,
                  "source": "user"},
     "location_choice": "place",
     "personalisation_enabled": true}
200 {"location": null, "location_choice": "anywhere", "personalisation_enabled": true}   # chose Anywhere
200 {"location": null, "location_choice": "unset",    "personalisation_enabled": true}   # never chose

PUT /api/v1/customer/explore/preferences   body: every key optional
{"location": {"country_code": "NG", "region_slug": "lagos", "city_slug": null, "source": "user"},
 "personalisation_enabled": false}
200 the full GET body above (D-C)
```
**v2 (D-A):** `location_choice` is **always present** in GET and PUT responses and is one of `unset | anywhere | place`. `location` is non-null only when `location_choice` is `place`. The first-visit "Pick your state" prompt shows only for `unset`. For B1 ranking, `unset` and `anywhere` behave the same (no place boost).
**v2 (D-B):** `country_name`, `region_name`, `city_name` are response-only, resolved server-side from the taxonomy; each is `null` when that level is unset (or its slug is no longer in the taxonomy). A request containing any of them is `422` (`extra_forbidden`, `loc ["body","location","country_name"]` etc.).
**v2 (D-C):** the chat client sends no `source` and never saves the browser country hint; `source` is still accepted (`"user"` default, `"hint"`).

Semantics: `location` absent = unchanged; **`location: null` = Anywhere**: the stored place (country, region, city, source) is cleared and `location_choice` becomes `anywhere`; a `location` object **replaces** the stored place wholesale and sets `location_choice: "place"` (`country_code` required in it, `region_slug`/`city_slug` default null, `source` is `"user"` or `"hint"`, default `"user"`); a customer who never wrote has `unset`. `personalisation_enabled` absent = unchanged, `null` is a `422`; changing only the switch never changes `location_choice`; `{}` is a `200` no-op. Unknown top-level or location keys are `422` (`extra_forbidden`). A location object is always fully validated (no unchanged-value exemption: it replaces wholesale), with the same strings as C2 and `loc` `["body","location","<field>"]`. Responses carry `Cache-Control: no-store`. The location is a **nested object with names and `source`**, unlike the flat tenant fields (trap).

`401` `{"detail": "Could not validate customer credentials"}` without a customer token. `429` after 10 PUTs in 60 s per customer:
```
429 {"detail": {"error": "Rate limit exceeded", "limit": 10, "window_seconds": 60, "retry_after_seconds": 60}}
    header Retry-After: 60
```
Not in B0: `DELETE /api/v1/customer/explore/activity` (S3, ships with B1).

### C4. Additive fields on Phase A responses

`GET /api/v1/public/businesses` items and `GET /api/v1/customer/explore/personal-businesses` items gain four **flat** fields: `"country_code": "NG", "region_slug": "lagos", "city_slug": "ikeja", "service_reach": "local"` (each `null` when unset). Directory items with `"is_private": true` always return all four as `null` (S9).

## Review Focus

Failure modes the spec implies but a happy-path test would miss, most likely first (items 7-8 added in v2). Each has a named test in the owning task.

1. **CD deploy crashes at the intermediate revision** because a backfill still selects every `customer_users` column (S1). Task 2: `test_pii_backfill_selects_only_the_columns_it_needs`.
2. **A tenant changes country and keeps a region of the old country**, or clears the country and keeps a region (a Lagos business in Ghana). Task 6: `test_changing_country_clears_region_and_city`, `test_explicit_region_without_country_is_422`.
3. **A location write raises `ValueError` and the endpoint answers 404 "Tenant not found"** because `update_my_tenant` maps `ValueError` to 404. Task 6: the geo error is not a `ValueError` subclass; `test_invalid_location_is_422_not_404`.
4. **A private (unlisted-detail) tenant's location leaks through the public directory.** Task 7: `test_private_directory_item_hides_location`.
5. **A customer spamming location writes, or one customer's burst throttling another.** Task 8: `test_eleventh_write_is_429`, `test_limit_is_per_customer`; and a customer cannot write another customer's row (id comes from the JWT only).
6. **"Anywhere" leaves a stale place, or is confused with "never chose"**, so a later GET shows a ghost location or the first-visit prompt returns on a new device. Task 8: `test_location_null_is_anywhere_and_clears_the_place`, `test_unset_vs_anywhere_vs_place`.
7. **An unrelated tenant save 422s** because the stored region slug later left the taxonomy and the dashboard resends the whole form. Tasks 4 and 6: `test_unchanged_stale_slug_is_accepted`, `test_unrelated_save_with_stale_stored_location_is_200`.
8. **A new origin is wrongly allowed, or credentials are paired with `*`**, on the public geo routes. Task 5: `test_cors_*`.

## File structure

| Path | Action | Responsibility |
|---|---|---|
| `alembic/versions/explore_b0_location.py` | create | the one migration (idempotent, reversible) |
| `app/db/models/tenant.py` | modify | 4 columns |
| `app/db/models/customer_user.py` | modify | 7 columns |
| `scripts/backfill_encrypt_pii.py` | modify | `load_only` on the `CustomerUser` select |
| `app/core/geo/__init__.py` | create | package marker |
| `app/core/geo/countries.py` | create | `COUNTRIES` ISO list (data only) |
| `app/core/geo/regions_ng.py` | create | `NG_REGIONS`, `NG_CITIES` (data only) |
| `app/core/geo/taxonomy.py` | create | `TAXONOMY_VERSION`, accessors |
| `app/core/geo/validation.py` | create | `Location`, `GeoValidationError`, `resolve_location` |
| `app/utils/geo_http.py` | create | maps `GeoValidationError` / a loc+message to the 422 `HTTPException` |
| `app/api/v1/endpoints/geo.py` | create | `GET /geo/countries`, `GET /geo/places` |
| `app/api/v1/api.py` | modify | include the geo router at prefix `/geo` |
| `app/schemas/explore.py` | modify | `ServiceReach`, customer preferences schemas |
| `app/schemas/tenant.py` | modify | `TenantUpdate`, `TenantResponse` fields |
| `app/services/tenant_service.py` | modify | `update_tenant` resolves location |
| `app/api/v1/endpoints/tenant.py` | modify | `update_my_tenant` maps `GeoValidationError` to 422 |
| `app/schemas/visitor.py`, `app/services/visitor_service.py` | modify | directory item fields, private redaction |
| `app/services/customer_explore_service.py` | modify | personal-businesses item fields |
| `app/services/customer_explore_preferences_service.py` | create | get/update preferences |
| `app/api/v1/endpoints/customer_explore.py` | modify | `GET`/`PUT /preferences`, rate-limit dependency |
| `app/utils/http_rate_limiter.py` | modify | `explore_location_rate_limiter` |
| `docs/RATE_LIMITERS.md` | modify | document the new limiter |
| `tests/unit/geo/`, `tests/api/v1/test_geo_api.py`, `tests/api/v1/test_tenant_location.py`, `tests/api/v1/test_customer_explore_preferences.py`, `tests/migrations/test_explore_b0_location.py`, `tests/migrations/test_backfill_pii_columns.py` | create | tests |
| `scripts/capture_explore_b0.py`, `docs/fe-integration-captures/explore-b0/`, `docs/fe-integration-guide-explore-b0.md` | create | live captures + FE guide |
| `docs/sop/explore_b0_location_backend.md`, `docs/checklist/master-checklist.md`, `docs/sop/cd_backfill_load_only.md` | create/modify | SOP, checklist, backfill rule note |

## Setup (once per worktree, not a task)

- [ ] **Step 1: Create the branch** `git switch -c feature/explore-b0-backend origin/develop` (or the lead's chosen base). Confirm the alembic head is still `dc10_dual_currency_billing`: run the head finder below. If another migration landed on `develop`, use that head as `down_revision` in Task 1 and tell the lead.

```bash
python3 - <<'EOF'
import re,glob
revs={};downs=set()
for f in glob.glob('alembic/versions/*.py'):
    s=open(f).read()
    r=re.search(r'^revision(?:: str)?\s*=\s*["\']([^"\']+)',s,re.M)
    d=re.search(r'^down_revision[^=]*=\s*(.+)$',s,re.M)
    if r: revs[r.group(1)]=f
    if d: downs.update(re.findall(r'["\']([^"\']+)["\']',d.group(1)))
print([r for r in revs if r not in downs])
EOF
```

- [ ] **Step 2: Toolchain** as CI pins it: copy `poetry.lock` from the main checkout (it is gitignored), `poetry env use /opt/homebrew/bin/python3.11`, `poetry lock`, `poetry install --no-interaction --no-root --with dev` (ruff 0.8.6, black 24.10.0).
- [ ] **Step 3: Test env.** Export the `env:` block of the `test` job in `.github/workflows/ci.yml` (test values only) and add `ENCRYPTION_KEY` as `tests/conftest.py` sets it for tests. Start throwaway containers on non-default ports so other sessions are not hit, and point `DATABASE_URL` / `REDIS_URL` at them (migration tests skip silently without Postgres, so they must really run):

```bash
docker run -d --name b0-pg -e POSTGRES_USER=test_user -e POSTGRES_PASSWORD=test_password -e POSTGRES_DB=test_db -p 55432:5432 postgres:15-alpine
docker run -d --name b0-redis -p 56379:6379 redis:7-alpine
```
`DATABASE_URL=postgresql://test_user:test_password@localhost:55432/test_db`, `REDIS_URL=redis://localhost:56379/0`. Test command shape used below: `poetry run pytest <paths> -q --no-cov`.

---

## Tasks

### Task 1: Migration `explore_b0_location` and model columns (Sonnet; `database-ops-engineer` agent reviews the migration)

**Files:**
- Create: `alembic/versions/explore_b0_location.py`, `tests/migrations/test_explore_b0_location.py`
- Modify: `app/db/models/tenant.py` (next to `category`, line ~97), `app/db/models/customer_user.py`

**Interfaces:**
- Produces: `Tenant.country_code/region_slug/city_slug/service_reach` (`Mapped[str | None]`), `CustomerUser.location_country_code/location_region_slug/location_city_slug/location_source/explore_location_choice` (`Mapped[str | None]`; v2: the choice column is `String(16)`, NULL = never chose, else `anywhere` or `place`), `CustomerUser.location_updated_at` (`Mapped[datetime | None]`), `CustomerUser.explore_personalisation_enabled` (`Mapped[bool]`, `default=True`, `server_default=sa.true()`, `nullable=False`). Revision `explore_b0_location`, `down_revision` the head from Setup (`dc10_dual_currency_billing`).

- [ ] **Step 1: Write the failing tests** in `tests/migrations/test_explore_b0_location.py`, reusing `_cfg`, `keep_logging`, `scratch_db` from `tests.migrations.test_wa10_whatsapp_channel` exactly as `test_wa40_contact_exclusion.py` does:
  - `test_single_head_and_b0_sits_on_dc10`: one head; `get_revision("explore_b0_location").down_revision == "dc10_dual_currency_billing"`.
  - `test_upgrade_adds_columns_index_and_downgrade_reverses(scratch_db)`: upgrade head; the 4 tenant columns and 7 customer columns exist and match the model's nullability (`explore_personalisation_enabled` is `nullable False`); index `ix_tenants_listed_region` exists on `tenants`; `command.downgrade(cfg, "dc10_dual_currency_billing")` removes every one of them and the index and leaves `category` and `chat_user_key` in place; `command.upgrade(cfg, "head")` works again (the up/down/up round trip).
  - `test_existing_rows_get_nulls_and_personalisation_true(scratch_db)`: upgrade to `dc10_dual_currency_billing`; insert one tenant and one customer with raw SQL (discover the NOT NULL columns with `\d tenants` / `\d customer_users`; the encrypted columns accept plain text for this purpose); upgrade head; the tenant's 4 fields and the customer's 6 nullable columns (5 location + `explore_location_choice`) are NULL and `explore_personalisation_enabled` is `true` (an existing customer therefore reads as `unset`).
  - `test_upgrade_tolerates_a_column_that_already_exists(scratch_db)`: upgrade to `dc10_dual_currency_billing`, `ALTER TABLE tenants ADD COLUMN country_code VARCHAR(2)`, then upgrade head without error (databases built by `create_all` drift).
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/migrations/test_explore_b0_location.py -q --no-cov` -> FAIL (revision missing).
- [ ] **Step 3: Add the model columns** as listed under Interfaces (types per Global Constraints; `location_source` is `String(16)`; `location_updated_at` is `DateTime(timezone=True)`). Do **not** declare the partial index on the model (Phase A precedent: Postgres-only DDL lives in the migration, and the suite builds every model on SQLite).
- [ ] **Step 4: Write the migration** in the style of `dc10_dual_currency_billing.py`: header docstring, `revision: str = "explore_b0_location"`, `SET LOCAL lock_timeout = '5s'` first (as `act10_onboarding.py`), a `_columns(bind, table)` helper so each `add_column` is guarded, `explore_personalisation_enabled` added with `server_default=sa.true()` and `nullable=False` (constant default: metadata-only on Postgres 11+), partial index `ix_tenants_listed_region` on `["country_code", "region_slug"]` with `postgresql_where=sa.text("is_publicly_listed = true")` (guarded by an index-name check). Downgrade drops the index first, then the columns in reverse order. No `from app` imports (frozen literals) and **no data steps**.
- [ ] **Step 5: Run to verify pass:** the same pytest command -> PASS (4 tests; none skipped: if `needs Postgres` shows as skipped, the scratch Postgres is not wired, fix Setup step 3).
- [ ] **Step 6: Round trip by hand once** against a scratch DB: `poetry run alembic upgrade head`, `poetry run alembic downgrade -1`, `poetry run alembic upgrade head`, then `poetry run alembic heads` shows one head. Note the output in the build ledger.
- [ ] **Step 7: Commit**
```bash
git add alembic/versions/explore_b0_location.py app/db/models/tenant.py app/db/models/customer_user.py tests/migrations/test_explore_b0_location.py
git commit -m "feat(explore): add location columns and personalisation flag (migration explore_b0_location)"
```

### Task 2: Harden the CD pii backfill against the new columns (Sonnet)

**Files:**
- Modify: `scripts/backfill_encrypt_pii.py:29` (the `select(CustomerUser)`)
- Create: `tests/migrations/test_backfill_pii_columns.py`

**Interfaces:** Consumes the `CustomerUser` columns from Task 1. Produces nothing for later tasks; it is what keeps the Task 1 migration deployable.

- [ ] **Step 1: Audit.** `grep -n "select(" scripts/backfill_encrypt_*.py` and confirm no backfill reads `Tenant`; the only one that reads `CustomerUser` is `backfill_encrypt_pii.py` (secrets: `ActionSecret`; messages and user_admin already use `load_only`; payments fixed by #219). If another reader of `Tenant` or `CustomerUser` exists, give it `load_only` too and say so in the commit.
- [ ] **Step 2: Write the failing test** `test_pii_backfill_selects_only_the_columns_it_needs`, modelled on `tests/migrations/test_backfill_payments_columns.py` (fake session, import the script with `importlib`, run `main()`, compile the **first** captured statement with the postgresql dialect). Assert `customer_users.location_country_code`, `customer_users.explore_location_choice`, `customer_users.explore_personalisation_enabled` and `customer_users.avatar_url` are **absent** and `customer_users.email`, `customer_users.full_name`, `customer_users.email_hash` are **present**. The fake `execute` result must also tolerate the later `Visitor`/`VisitorSession` queries (return empty lists).
- [ ] **Step 3: Run to verify failure:** `poetry run pytest tests/migrations/test_backfill_pii_columns.py -q --no-cov` -> FAIL (bare select lists every column).
- [ ] **Step 4: Fix** with `select(CustomerUser).options(load_only(CustomerUser.email, CustomerUser.full_name, CustomerUser.email_hash))` and import `load_only` from `sqlalchemy.orm`, copying the explanatory comment style of `backfill_encrypt_user_admin.py:34-42`. The loop body (hash, `flag_modified`) is unchanged.
- [ ] **Step 5: Run to verify pass,** then run the real script once against the scratch DB at the intermediate revision to prove the CD order works: `alembic upgrade 145bebe88ecb`, `python scripts/backfill_encrypt_secrets.py`, `..._payments.py`, `..._messages.py`, `..._pii.py`, `alembic upgrade 3d8e2fa91c07`, `..._user_admin.py`, `alembic upgrade head` (the sequence in `.github/workflows/cd.yml`); expect it to reach `explore_b0_location (head)`.
- [ ] **Step 6: Commit**
```bash
git add scripts/backfill_encrypt_pii.py tests/migrations/test_backfill_pii_columns.py
git commit -m "fix(cd): pii backfill selects only the customer columns it uses so it runs before alembic upgrade head"
```

### Task 3: Geo taxonomy data and accessors (Sonnet)

**Files:**
- Create: `app/core/geo/__init__.py`, `app/core/geo/countries.py`, `app/core/geo/regions_ng.py`, `app/core/geo/taxonomy.py`, `tests/unit/geo/test_taxonomy.py`, `tests/unit/geo/test_taxonomy_fingerprint.py` (add `__init__.py` files only if the neighbouring test directories have them)

**Interfaces:**
- Produces (`app.core.geo.taxonomy`):
```python
TAXONOMY_VERSION: int = 1
@dataclass(frozen=True)
class Country: code: str; name: str; has_regions: bool
@dataclass(frozen=True)
class Place: slug: str; name: str
def list_countries() -> list[Country]           # NG first, then A-Z by name
def country_exists(code: str) -> bool            # code already upper-case
def has_regions(code: str) -> bool
def list_regions(code: str) -> list[Place]       # [] when none; A-Z by name
def region_exists(code: str, region_slug: str) -> bool
def list_cities(code: str, region_slug: str) -> list[Place]   # A-Z by name; [] if unknown
def city_exists(code: str, region_slug: str, city_slug: str) -> bool
# v2 (D-B): display names for the preferences response; None when the code/slug is not in the taxonomy
def country_name(code: str) -> str | None
def region_name(code: str, region_slug: str) -> str | None
def city_name(code: str, region_slug: str, city_slug: str) -> str | None
```
Data modules: `COUNTRIES: tuple[tuple[str, str], ...]` (code, name); `NG_REGIONS: tuple[tuple[str, str], ...]` (slug, name); `NG_CITIES: dict[str, tuple[tuple[str, str], ...]]` (region slug -> (city slug, name)). Accessors must never mutate the data (return fresh lists).

- [ ] **Step 1: Write the failing tests** (`test_taxonomy.py`): codes match `^[A-Z]{2}$` and are unique; `len(COUNTRIES) == 249`; spot names (`NG` "Nigeria", `GH` "Ghana", `CI` "Côte d'Ivoire", `GB`, `US`, `ZA`); `list_countries()[0].code == "NG"` and the rest are sorted by name; only `NG` has `has_regions`; exactly 37 NG regions including `fct` and `lagos`; slugs match `^[a-z0-9]+(-[a-z0-9]+)*$`; region slugs unique; every city slug unique **country-wide**, every region has at least one city, every `NG_CITIES` key is a real region, total cities between 60 and 100; `city_exists("NG","lagos","lagos-island")` true and `city_exists("NG","ogun","lagos-island")` false; `list_regions("GB") == []`; `region_exists("GB","lagos")` false; unknown country returns empty/False without raising; accessor results are fresh lists (mutating one does not change the next call); `country_name("NG") == "Nigeria"`, `region_name("NG","lagos") == "Lagos"`, `region_name("NG","fct") == "FCT (Abuja)"`, `city_name("NG","lagos","lagos-island") == "Lagos Island"`, and each returns `None` for an unknown code or slug (including a city under the wrong region).
- [ ] **Step 2: Write the fingerprint test** (`test_taxonomy_fingerprint.py`): sha256 of `json.dumps({"countries": ..., "regions": ..., "cities": ...}, sort_keys=True, ensure_ascii=False)` equals a constant `EXPECTED` and the test message says: "taxonomy changed: bump TAXONOMY_VERSION and update EXPECTED in the same commit" (this is what keeps the ETag honest). The builder sets `EXPECTED` after Step 4.
- [ ] **Step 3: Run to verify failure:** `poetry run pytest tests/unit/geo -q --no-cov` -> FAIL (modules missing).
- [ ] **Step 4: Write the data.**
  - `countries.py`: the 249 ISO 3166-1 alpha-2 entries. Generate **once** in a throwaway venv in the scratchpad (`pip install pycountry`, using `getattr(c, "common_name", c.name)`), paste as a literal tuple, and **do not add `pycountry` to `pyproject.toml`**.
  - `regions_ng.py`, exact seed (slug = kebab-case of the name; this list is what the front-end mocks assume):

| Region slug (name) | Cities/areas (slug: name when it differs from the title-cased slug) |
|---|---|
| abia (Abia) | umuahia, aba |
| adamawa (Adamawa) | yola |
| akwa-ibom (Akwa Ibom) | uyo |
| anambra (Anambra) | awka, onitsha, nnewi |
| bauchi (Bauchi) | bauchi-city: Bauchi |
| bayelsa (Bayelsa) | yenagoa |
| benue (Benue) | makurdi |
| borno (Borno) | maiduguri |
| cross-river (Cross River) | calabar |
| delta (Delta) | asaba, warri |
| ebonyi (Ebonyi) | abakaliki |
| edo (Edo) | benin-city |
| ekiti (Ekiti) | ado-ekiti |
| enugu (Enugu) | enugu-city: Enugu |
| fct (FCT (Abuja)) | abuja, wuse, garki, maitama, asokoro, gwarinpa, kubwa, lugbe, jabi, utako |
| gombe (Gombe) | gombe-city: Gombe |
| imo (Imo) | owerri |
| jigawa (Jigawa) | dutse |
| kaduna (Kaduna) | kaduna-city: Kaduna, zaria |
| kano (Kano) | kano-city: Kano |
| katsina (Katsina) | katsina-city: Katsina |
| kebbi (Kebbi) | birnin-kebbi |
| kogi (Kogi) | lokoja |
| kwara (Kwara) | ilorin |
| lagos (Lagos) | ikeja, lagos-island, lagos-mainland, lekki, victoria-island, ikoyi, surulere, yaba, ajah, apapa, ikorodu, badagry, epe, festac-town, ojo |
| nasarawa (Nasarawa) | lafia |
| niger (Niger) | minna |
| ogun (Ogun) | abeokuta, ijebu-ode, sagamu, ota |
| ondo (Ondo) | akure, ondo-town: Ondo, owo |
| osun (Osun) | osogbo, ile-ife, ilesa |
| oyo (Oyo) | ibadan, ogbomoso |
| plateau (Plateau) | jos |
| rivers (Rivers) | port-harcourt, obio-akpor, bonny |
| sokoto (Sokoto) | sokoto-city: Sokoto |
| taraba (Taraba) | jalingo |
| yobe (Yobe) | damaturu |
| zamfara (Zamfara) | gusau |

  (75 cities. Hyphenated slugs get hyphen-to-space title-case names, e.g. `lagos-island` -> "Lagos Island".)
  - `taxonomy.py`: build indexed lookups once at import (dict of code -> name, region slug sets, city sets); sort for the listing functions; `TAXONOMY_VERSION = 1`.
- [ ] **Step 5: Run to verify pass,** set `EXPECTED` in the fingerprint test from the computed hash, rerun -> PASS.
- [ ] **Step 6: Commit**
```bash
git add app/core/geo tests/unit/geo
git commit -m "feat(explore): static geo taxonomy (ISO countries, Nigeria states and cities) with version fingerprint"
```

### Task 4: Location validation and the 422 helper (Sonnet)

**Files:**
- Create: `app/core/geo/validation.py`, `app/utils/geo_http.py`, `tests/unit/geo/test_location_validation.py`

**Interfaces:**
- Consumes: Task 3 accessors.
- Produces:
```python
# app/core/geo/validation.py
LOCATION_FIELDS: tuple[str, ...] = ("country_code", "region_slug", "city_slug")
@dataclass(frozen=True)
class Location: country_code: str | None = None; region_slug: str | None = None; city_slug: str | None = None
class GeoValidationError(Exception):      # NOT a ValueError subclass (endpoints map ValueError to 404)
    field: str; message: str
def resolve_location(current: Location, patch: Mapping[str, str | None]) -> Location
# app/utils/geo_http.py
def geo_unprocessable(loc: Sequence[str], message: str) -> HTTPException   # 422, detail=[{"type":"value_error","loc":list(loc),"msg":message}]
def from_geo_error(err: GeoValidationError, *, loc_prefix: Sequence[str]) -> HTTPException   # loc = [*loc_prefix, err.field]
```
`patch` holds only the keys the request set (values may be `None`). Rules, in this order: apply the patch over `current`; **cascade-clear** (a dependent not in the patch is cleared when its ancestor changed value: country change clears region and city, region change clears city); then validate the **resulting** state, raising `GeoValidationError(field, message)` with these exact strings. **v2 (D-D):** the two `requires` rules below are structural and always checked; every other rule is a taxonomy-membership check and runs **only for a level whose resulting value differs from `current`**, so an unchanged value, even a stale slug that left the taxonomy, passes untouched (customers call it with `current = Location()`, so everything counts as changed and is fully validated). Strings: country set but unknown -> (`country_code`, `Unknown country code`); region set and country None -> (`region_slug`, `region_slug requires country_code`); region set and country has no regions -> (`region_slug`, `This country has no regions`); region unknown for the country -> (`region_slug`, `Unknown region for this country`); city set and region None -> (`city_slug`, `city_slug requires region_slug`); city not under the region -> (`city_slug`, `Unknown city for this region`). `country_code` is compared upper-case (callers normalise).

- [ ] **Step 1: Write the failing tests** (one per rule, each asserting field and message): full valid NG/lagos/ikeja; country only; unknown `XX`; region without country (`Location()` + `{"region_slug": "lagos"}`); `GB` + `lagos` -> no regions; `NG` + `atlantis`; city without region; `ogun` + `lagos-island` -> wrong region; cascade `NG/lagos/ikeja` + `{"country_code": "GH"}` -> `Location("GH", None, None)`; `{"country_code": None}` -> all None; `{"region_slug": "ogun"}` from `NG/lagos/ikeja` -> `NG/ogun/None`; explicit conflict `{"country_code": None, "region_slug": "lagos"}` -> `region_slug requires country_code`; explicit city kept when region also set in the patch (`{"region_slug": "ogun", "city_slug": "abeokuta"}` valid); no-op patch returns an equal `Location`. **v2 (D-D):** `test_unchanged_stale_slug_is_accepted` (`current = Location("NG", "gone-state", "gone-city")` and a patch resending those same three values returns the same `Location`, no error); `test_stale_country_resent_unchanged_is_accepted` (`Location("XX", None, None)` + `{"country_code": "XX"}`); `test_changed_child_under_stale_parent_fails` (`Location("NG", "gone-state", None)` + `{"city_slug": "ikeja"}` -> `city_slug`, `Unknown city for this region`); `test_structural_rule_still_fires_for_unchanged_region` (`Location("NG","lagos",None)` + `{"country_code": None, "region_slug": "lagos"}` -> `region_slug requires country_code`). Plus `from_geo_error` returns `status_code == 422` and `detail == [{"type": "value_error", "loc": ["body", "region_slug"], "msg": "region_slug requires country_code"}]`; and `not issubclass(GeoValidationError, ValueError)`.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/unit/geo/test_location_validation.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement** `resolve_location`, `GeoValidationError`, `Location` and the two helpers as specified (one function holds all the rules; no HTTP imports in `app/core/geo`).
- [ ] **Step 4: Run to verify pass,** then commit:
```bash
git add app/core/geo/validation.py app/utils/geo_http.py tests/unit/geo/test_location_validation.py
git commit -m "feat(explore): shared location validation with cascade-clear and 422 mapping"
```

### Task 5: Read-only geo API (Sonnet)

**Files:**
- Create: `app/api/v1/endpoints/geo.py`, `tests/api/v1/test_geo_api.py`
- Modify: `app/api/v1/api.py` (add `geo` to the endpoint imports and `api_router.include_router(geo.router, prefix="/geo", tags=["geo"])`, near the customer explore router at line ~125)

**Interfaces:**
- Consumes: Task 3 accessors, Task 4 `geo_unprocessable`.
- Produces: `GET /api/v1/geo/countries`, `GET /api/v1/geo/places` exactly as contract C1.

- [ ] **Step 1: Write the failing tests** (client fixture, no auth): countries body keys are exactly `{"version", "countries"}`, first item equals `{"code": "NG", "name": "Nigeria", "has_regions": True}`, 249 items, each item has exactly the keys `code`, `name`, `has_regions`; headers `cache-control == "public, max-age=86400"` and `etag == '"geo-v1"'`; `GET /geo/places?country=NG` has 37 regions, items have exactly `slug`, `name`, body keys exactly `{"version","country","regions"}`; `country=ng` works and echoes `"NG"`; `country=GB` is `{"version": 1, "country": "GB", "regions": []}`; `country=NG&region=lagos` has `cities` including `lagos-island` and body keys exactly `{"version","country","region","cities"}`; `If-None-Match: "geo-v1"` returns `304` with empty body and both headers; the four 422 cases from C1 compare **the full `detail`** (missing `country` is FastAPI-native, compare `type`, `loc`, `msg`); endpoints work with no `Authorization` header.
  **v2 (D-E, S16) CORS acceptance tests** (`test_cors_*`, same file): (a) `test_cors_config_is_credentialed_with_no_wildcard`: find the `CORSMiddleware` entry in `app.user_middleware` and assert `kwargs["allow_credentials"] is True` and `"*" not in kwargs["allow_origins"]`; (b) `test_cors_echoes_a_listed_origin_with_credentials`: wrap the **real** `app` in `CORSMiddleware(app, **{**kwargs, "allow_origins": ["https://dashboard.example.com", "https://luran-dashboard-git-branch-team.vercel.app"]})` inside a `TestClient`, send `GET /api/v1/geo/countries` and a preflight `OPTIONS` with `Origin` and `Access-Control-Request-Method: GET` for **each** of the two origins, and assert `access-control-allow-origin` equals that exact origin (never `*`) and `access-control-allow-credentials == "true"`; (c) `test_cors_ignores_an_unlisted_origin`: an origin outside the list gets no `access-control-allow-origin`. (The app's list comes from the `BACKEND_CORS_ORIGINS` env var and is empty in CI, hence the wrapper; the live check with the real env var is in Task 9.) Do **not** add `allow_origin_regex` or touch `app/main.py` CORS.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/api/v1/test_geo_api.py -q --no-cov` -> FAIL (404).
- [ ] **Step 3: Implement** the two routes (sync handlers, `Response` parameter to set headers; a small helper applies the two headers and the 304 check so both routes share it; `country` as `str = Query(...)`, stripped and upper-cased before lookup; `region` as optional `str`). Order of checks for `places`: country exists, then region given -> country has regions, then region exists.
- [ ] **Step 4: Run to verify pass,** then commit:
```bash
git add app/api/v1/endpoints/geo.py app/api/v1/api.py tests/api/v1/test_geo_api.py
git commit -m "feat(explore): public read-only geo taxonomy endpoints with ETag and 24h cache"
```

### Task 6: Tenant location through the tenant settings PUT (Sonnet)

**Files:**
- Modify: `app/schemas/explore.py` (add `class ServiceReach(str, Enum)`: `LOCAL="local"`, `NATIONWIDE="nationwide"`, `WORLDWIDE="worldwide"`), `app/schemas/tenant.py:225-241` and `:334-354`, `app/services/tenant_service.py:266-299`, `app/api/v1/endpoints/tenant.py:91-126`
- Create: `tests/api/v1/test_tenant_location.py` (copy the four helpers `_create_tenant`, `_create_tenant_admin`, `_tenant_headers` and the `authed_tenant_operator` fixture from `tests/api/v1/test_tenant_update_category.py`; also a support-agent user helper with `UserRole.SUPPORT_AGENT`)

**Interfaces:**
- Consumes: Task 1 columns, Task 4 `resolve_location`, `Location`, `GeoValidationError`, `from_geo_error`.
- Produces: `TenantUpdate` gains `country_code: str | None = Field(None, pattern=r"^[A-Za-z]{2}$")` (a `mode="before"` validator strips and upper-cases a string), `region_slug: str | None = Field(None, max_length=40, pattern=SLUG)`, `city_slug: str | None = Field(None, max_length=60, pattern=SLUG)`, `service_reach: ServiceReach | None = None` (SLUG = `^[a-z0-9]+(-[a-z0-9]+)*$`); `TenantResponse` gains the same four as `str | None = None` (plain strings so a later taxonomy change can never 500 a read). `TenantService.update_tenant` resolves the location before the setattr loop and raises `GeoValidationError`.

- [ ] **Step 1: Write the failing tests** in `tests/api/v1/test_tenant_location.py` (all via `PUT /api/v1/tenant`, bodies and 422 `detail` compared in full, `loc` first element `"body"`):
  - `test_get_tenant_has_four_location_keys_null_by_default`: `GET /api/v1/tenant` has all four keys with `None`.
  - `test_put_sets_full_location_and_get_returns_it`: NG / lagos / lagos-island / local.
  - `test_service_reach_only_leaves_place_untouched`.
  - `test_changing_country_clears_region_and_city` (NG/lagos/ikeja then `{"country_code": "GH"}`), `test_clearing_country_clears_region_and_city_but_keeps_reach`, `test_changing_region_clears_city`.
  - `test_explicit_region_without_country_is_422` (`{"country_code": null, "region_slug": "lagos"}` on a located tenant, and `{"region_slug": "lagos"}` on a fresh tenant): msg `region_slug requires country_code`.
  - one test per remaining message: `Unknown country code` (`XX`), `This country has no regions` (`GB` + `lagos`), `Unknown region for this country`, `city_slug requires region_slug`, `Unknown city for this region` (`ogun` + `lagos-island`).
  - `test_invalid_location_is_422_not_404`: any of the above has `status_code == 422`, never 404.
  - **v2 (D-D, D-F):** `test_unrelated_save_with_stale_stored_location_is_200` (write `region_slug="gone-state"`, `city_slug="gone-city"` straight onto the tenant row, then `PUT` the full four-field body resending those same values plus a changed `display_name`: `200`, stored slugs untouched); `test_changed_value_is_still_validated_when_siblings_are_stale` (same stored row, `PUT {"city_slug": "ikeja"}` -> `422` `Unknown city for this region`); `test_service_reach_null_clears_it` (`{"service_reach": null}` -> `null`, place fields untouched); `test_dashboard_clear_country_body` (`{"country_code": null, "region_slug": null, "city_slug": null, "service_reach": null}` -> all four `null`).
  - `test_bad_service_reach_is_422` (`loc == ["body", "service_reach"]`), `test_empty_string_and_three_letter_country_are_422`, `test_lowercase_country_is_stored_upper_case`, `test_unknown_key_is_still_forbidden` (`{"lat": 1}` -> 422 `extra_forbidden`).
  - `test_support_agent_cannot_set_location` -> `403` with `{"detail": "Not enough permissions. Tenant admin access required."}`; `test_missing_token_matches_existing_behaviour` (assert the same status the existing tenant PUT already returns for no token; do not change auth).
  - `test_location_write_does_not_touch_another_tenant`.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/api/v1/test_tenant_location.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement** the schema fields (as under Interfaces); in `update_tenant`, when any of the three place keys is in `update_data` build `current = Location(tenant.country_code, tenant.region_slug, tenant.city_slug)`, call `resolve_location(current, {k: update_data[k] for k in LOCATION_FIELDS if k in update_data})` and write all three back from the result; `service_reach` goes through the normal loop (store the enum's `.value`). In `update_my_tenant`, add `except GeoValidationError as e: raise from_geo_error(e, loc_prefix=["body"]) from e` **before** the existing `except ValueError` (that branch maps to 404; see Review Focus 3).
- [ ] **Step 4: Run to verify pass;** also run `poetry run pytest tests/api/v1/test_tenant_update_category.py tests/api/v1/test_public_businesses.py -q --no-cov` (existing tenant behaviour intact).
- [ ] **Step 5: Commit**
```bash
git add app/schemas/explore.py app/schemas/tenant.py app/services/tenant_service.py app/api/v1/endpoints/tenant.py tests/api/v1/test_tenant_location.py
git commit -m "feat(explore): tenant location and service reach on the tenant settings endpoint"
```

### Task 7: Location fields on the public directory and personal-businesses (Sonnet; **Opus review**: privacy of private-tenant data on a public endpoint)

**Files:**
- Modify: `app/schemas/visitor.py:46-65` (`PublicBusinessDirectoryItem`), `app/services/visitor_service.py:_build_directory_item`, `app/schemas/explore.py` (`PersonalBusinessItem`), `app/services/customer_explore_service.py:~138` (item construction)
- Test: `tests/api/v1/test_public_businesses.py` (add), `tests/api/v1/test_customer_explore.py` (add)

**Interfaces:** Consumes Task 1 columns. Produces four flat optional fields on both item types, per contract C4: `country_code: str | None = None`, `region_slug: str | None = None`, `city_slug: str | None = None`, `service_reach: str | None = None`.

- [ ] **Step 1: Write the failing tests:** `test_directory_items_include_location_fields` (a listed tenant with NG/lagos/ikeja/local shows those values via `GET /api/v1/public/businesses`; a listed tenant with none shows all four keys as `None`); `test_private_directory_item_hides_location` (a tenant with `is_publicly_listed=False` that **has** stored location returns `is_private: True` and all four `None`); `test_personal_businesses_items_include_location_fields` (a followed listed tenant); existing assertions in both files still pass (e.g. the empty `{"businesses": []}` equality).
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/api/v1/test_public_businesses.py tests/api/v1/test_customer_explore.py -q --no-cov` -> new tests FAIL.
- [ ] **Step 3: Implement:** add the four fields to both schemas; populate them in `_build_directory_item` **only in the listed-tenant branch** (the private branch keeps omitting them, so redaction is by omission, the same way `category` is) and in the personal-businesses item construction. No query change.
- [ ] **Step 4: Run to verify pass,** then commit:
```bash
git add app/schemas/visitor.py app/services/visitor_service.py app/schemas/explore.py app/services/customer_explore_service.py tests/api/v1/test_public_businesses.py tests/api/v1/test_customer_explore.py
git commit -m "feat(explore): expose tenant location on the public directory and personal businesses (private tenants redacted)"
```
- [ ] **Step 5: Opus review** of this diff alone (the redaction rule, no new query path, no private-tenant field in any serializer). Fix findings before moving on.

### Task 8: Customer preferences endpoints and the location-write rate limit (Sonnet; **Opus review**: abuse limit and privacy/consent data)

**Files:**
- Modify: `app/schemas/explore.py`, `app/api/v1/endpoints/customer_explore.py`, `app/utils/http_rate_limiter.py`, `docs/RATE_LIMITERS.md`
- Create: `app/services/customer_explore_preferences_service.py`, `tests/api/v1/test_customer_explore_preferences.py` (helpers `_create_customer`, `_customer_headers` copied from `tests/api/v1/test_customer_explore.py`)

**Interfaces:**
- Consumes: Task 1 columns, Task 4 `resolve_location`/`Location`/`GeoValidationError`/`from_geo_error`, existing `get_current_customer` and `enforce_identifier_limit` (`app/utils/http_rate_limiter.py:395`).
- Produces (`app/schemas/explore.py`): `CustomerLocationIn(country_code: str (pattern ^[A-Za-z]{2}$, upper-cased), region_slug: str | None = None, city_slug: str | None = None, source: Literal["user","hint"] = "user")` with `extra="forbid"`; `ExplorePreferencesUpdate(location: CustomerLocationIn | None = None, personalisation_enabled: bool = True)` with `extra="forbid"`, applied only for keys in `model_fields_set`; `CustomerLocationOut(country_code, country_name, region_slug, region_name, city_slug, city_name, source)` (names are `str | None`, response-only; `CustomerLocationIn` has no name fields, so a request containing one is `extra_forbidden`); `ExplorePreferencesResponse(location: CustomerLocationOut | None, location_choice: Literal["unset","anywhere","place"], personalisation_enabled: bool)` (key order `location`, `location_choice`, `personalisation_enabled`).
  `CustomerExplorePreferencesService(db)`: `get_preferences(customer_user_id: UUID) -> ExplorePreferencesResponse` (`location_choice` is `unset` when `explore_location_choice` is NULL, else the stored value; `location` is non-null only for `place` and its names come from `country_name`/`region_name`/`city_name` in Task 3); `update_preferences(customer_user_id: UUID, payload: ExplorePreferencesUpdate) -> ExplorePreferencesResponse` (raises `GeoValidationError`).
  `http_rate_limiter.explore_location_rate_limiter = RedisRateLimiter(key_prefix="http_explore_location", max_calls=10, window_seconds=60)` (not relaxed in staging; spec number). In `customer_explore.py`: `async def explore_location_rate_limit(current_customer = Depends(get_current_customer)) -> None` calling `await enforce_identifier_limit(explore_location_rate_limiter, str(current_customer.id))`, attached to the PUT route with `dependencies=[Depends(explore_location_rate_limit)]` (authentication therefore runs first: a 401 never spends budget; the sync handler stays sync).

- [ ] **Step 1: Write the failing tests** (`test_customer_explore_preferences.py`; bodies compared in full):
  - Auth: `test_get_and_put_without_token_are_401` (`{"detail": "Could not validate customer credentials"}`); `test_tenant_admin_token_is_rejected` (assert the status the existing customer dependency gives a non-customer token and pin it).
  - Read: `test_default_preferences` -> exactly `{"location": None, "location_choice": "unset", "personalisation_enabled": True}`; header `cache-control == "no-store"`.
  - Write: `test_put_location_round_trip` (NG/lagos/null, `source` omitted -> response `{"location": {"country_code": "NG", "country_name": "Nigeria", "region_slug": "lagos", "region_name": "Lagos", "city_slug": None, "city_name": None, "source": "user"}, "location_choice": "place", "personalisation_enabled": True}`; a follow-up GET equals it; the DB row has `location_source == "user"`, `explore_location_choice == "place"` and `location_updated_at` not None); `test_country_only_hint` (`GB`, `source: "hint"`, stored `hint`; `region_name` and `city_name` are `None`, `country_name` is the GB name); `test_full_place_has_all_three_names` (`NG`/`lagos`/`ikeja` gives `"Nigeria"`, `"Lagos"`, `"Ikeja"`); `test_location_object_replaces_wholesale` (NG/lagos/ikeja then `{"location": {"country_code": "NG"}}` -> region and city None); `test_location_null_is_anywhere_and_clears_the_place` (after a `place`, `PUT {"location": null}` -> `{"location": None, "location_choice": "anywhere", "personalisation_enabled": True}`; DB: country, region, city, source all None, `explore_location_choice == "anywhere"`, `location_updated_at` set to the choice time; a follow-up GET equals the response); `test_unset_vs_anywhere_vs_place` (fresh customer `unset`; `PUT {"location": null}` -> `anywhere`; `PUT` a place -> `place`; `PUT null` again -> `anywhere`; `location_choice` is present in every response); `test_personalisation_only_never_changes_the_choice` (on `unset` and on `place`); `test_request_with_display_names_is_422` (`country_name`, `region_name`, `city_name` inside `location` each give `extra_forbidden` with `loc ["body","location","<name>"]`); `test_stale_stored_slug_renders_null_name` (write `location_region_slug="gone-state"` straight to the row with choice `place`: GET still `200`, `region_name` is `None`, the slug is returned as stored); `test_personalisation_only_keeps_location` (`{"personalisation_enabled": False}`); `test_empty_body_is_a_noop_200`; `test_personalisation_null_is_422`; `test_unknown_top_level_and_location_keys_are_422`.
  - Validation (full `detail`, `loc` `["body", "location", <field>]`): `Unknown country code`, `This country has no regions` (`GB` + `lagos`), `Unknown region for this country`, `Unknown city for this region`, `city_slug requires region_slug` (`NG`, no region, city `ikeja`); `source: "gps"` -> Pydantic 422; missing `country_code` inside `location` -> 422 `missing`.
  - Abuse: monkeypatch the module-level `explore_location_rate_limiter` in `app.api.v1.endpoints.customer_explore`'s dependency to a tiny stub class with `async get_current_usage(identifier)` and `async acquire(identifier)` and attributes `max_calls=10`, `window_seconds=60`, counting calls per identifier (no Redis needed): `test_eleventh_write_is_429` -> `429`, `detail == {"error": "Rate limit exceeded", "limit": 10, "window_seconds": 60, "retry_after_seconds": 60}`, `headers["retry-after"] == "60"`; `test_limit_is_per_customer` (customer B is unaffected after A is limited); `test_get_is_not_rate_limited`; `test_invalid_write_still_counts` (11 invalid PUTs, the 11th is 429).
  - Isolation and scope: `test_put_cannot_touch_another_customer` (A writes; B's GET still default); `test_customer_auth_me_has_no_location_keys` (`GET /api/v1/customer/auth/me` is unchanged, pinning where the FE must read it).
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/api/v1/test_customer_explore_preferences.py -q --no-cov` -> FAIL (404/422).
- [ ] **Step 3: Implement** the schemas, the service (load the `CustomerUser` row by the JWT's customer id only; for `location` in `model_fields_set`: `None` clears country, region, city and source, sets `explore_location_choice="anywhere"` and `location_updated_at=datetime.now(UTC)`; an object runs `resolve_location(Location(), {all three keys from the object})` then sets the three codes, `location_source`, `explore_location_choice="place"` and `location_updated_at=datetime.now(UTC)`; set `explore_personalisation_enabled` only when in `model_fields_set`; commit once, refresh), the two routes (`GET` and `PUT` on `/preferences`, `Cache-Control: no-store` on both, `except GeoValidationError as e: raise from_geo_error(e, loc_prefix=["body", "location"]) from e`), and the limiter plus its `docs/RATE_LIMITERS.md` entry.
- [ ] **Step 4: Run to verify pass,** plus `poetry run pytest tests/api/v1/test_customer_explore.py tests/api/v1/test_customer_auth.py -q --no-cov`.
- [ ] **Step 5: Commit**
```bash
git add app/schemas/explore.py app/services/customer_explore_preferences_service.py app/api/v1/endpoints/customer_explore.py app/utils/http_rate_limiter.py docs/RATE_LIMITERS.md tests/api/v1/test_customer_explore_preferences.py
git commit -m "feat(explore): customer location preferences and personalisation switch, location writes limited to 10/min"
```
- [ ] **Step 6: Opus review** of this task's diff: auth before limit; the limiter key is the JWT customer id; no way to write another customer's row; 429 shape matches the contract; `location_source` cleared and `explore_location_choice` set together with the place (no ghost location, `unset` vs `anywhere` correct); the personalisation flag is stored but nothing reads it yet (S12). Fix findings first.

### Task 9: Live capture and the FE integration guide (Sonnet)

**Files:**
- Create: `scripts/capture_explore_b0.py`, `docs/fe-integration-captures/explore-b0/*.json`, `docs/fe-integration-guide-explore-b0.md`

**Interfaces:** Consumes everything above running as a real app. Produces the verified contract the front ends swap their mocks for.

- [ ] **Step 1: Start the real stack** (throwaway only, never staging or prod): scratch Postgres at head (`alembic upgrade head`), Redis, and the API (`uvicorn app.main:app --port 8100`), with the Setup env. The LLM is never called.
- [ ] **Step 2: Write `scripts/capture_explore_b0.py`** modelled on `scripts/capture_whatsapp_default_on.py` (its `record(...)` helper, placeholder rules: bearer tokens written as `<jwt-placeholder>`, throwaway passwords never written, emails `*@example.com`). Seed through the app's own endpoints where they exist (company registration and login for a tenant admin; for the customer, insert an active `CustomerUser` through the app's models with a hashed throwaway password and log in through `POST /api/v1/customer/auth/login`). Capture, one numbered file each, with request and response (status, body, and for the geo and 429 cases the `Cache-Control`, `ETag`, `Retry-After` headers):
  - geo: countries (store the first 3 and last item in the guide, keep the full body in the capture); NG regions; NG/lagos cities; GB (empty regions); unknown country; unknown region; region on GB; missing `country`; `If-None-Match` -> 304; **v2 (D-E)** CORS: start the API with `BACKEND_CORS_ORIGINS` set to one dashboard origin and one preview-style origin (throwaway local values), then capture `GET /geo/countries` and a preflight `OPTIONS` for each listed origin (record `access-control-allow-origin` and `access-control-allow-credentials`) and for one unlisted origin (no `access-control-allow-origin`).
  - tenant: GET before (all null); PUT full location; PUT `service_reach` only; PUT country change (cascade); PUT `country_code: null`; region without country; city in the wrong region; bad `service_reach`; empty string; lowercase `ng`; support agent 403; no token; **v2:** `{"service_reach": null}`; the dashboard's clear-country body (all four `null`); and the **stale-slug case** (set `region_slug`/`city_slug` to values outside the taxonomy by a direct SQL update on the throwaway DB, then `PUT` the full four-field body unchanged plus a changed `display_name` -> `200`, and `PUT {"city_slug": "ikeja"}` -> the 422).
  - directory: `GET /api/v1/public/businesses` showing a located listed tenant and a private tenant with null location; `GET /api/v1/customer/explore/personal-businesses` with the located tenant followed.
  - customer: GET default (`unset`); PUT NG/lagos (`place`, with names); PUT NG/lagos/ikeja (three names); PUT country-only; PUT country-only with `source: "hint"`; PUT Anywhere (`null`, `anywhere`) and the GET after it; PUT a place after Anywhere; PUT personalisation off on `unset` (choice stays `unset`) and on `place` (location kept); PUT a request containing `country_name` (`extra_forbidden`); a stored stale region slug rendered with `region_name: null`; PUT invalid (each message); no token 401; then 11 PUTs in a row so the 11th is the captured 429 (real Redis).
- [ ] **Step 3: Run it,** commit the captures. A capture that does not match a Frozen-contract shape is a **finding**: tell the lead before changing the contract (do not silently edit either side).
- [ ] **Step 4: Write `docs/fe-integration-guide-explore-b0.md`** in the structure of `docs/fe-integration-guide-whatsapp-default-on.md`: every payload, status and error string pasted verbatim from the captures (trim long arrays, never invent or tidy a field), referencing the capture file numbers. Required sections:
  1. What B0 is in FE terms (tenant location + reach, customer location chip data, the inert privacy switch) and what is **not** in B0 (S3 delete-activity, ranking, events).
  2. Every endpoint (C1-C4) with real request/response, auth, status codes; the real paths (S2).
  3. Every error shape with exact `msg` strings; the 422 list shape, the pydantic-native vs custom difference, the 429 object.
  4. **Field-nesting traps:** tenant fields flat at top level vs customer `location` nested object with `source`; DB names are `location_*` but the API names are not; always-present `null` vs absent; `location: null` is **both** `unset` and `anywhere`, so read `location_choice` to tell them apart (D-A); names are response-only (D-B); private directory items return null location; geo `regions: []` for countries without regions.
  5. **State and caching guidance:** fetch taxonomy once, cache by `ETag` (`"geo-v1"`), never hardcode lists; dependent selects reset on change; PUT cascade means **render from the response, not from local form state**.
  6. **UX consequences the FE must surface:** changing a tenant's country silently clears region and city, so the dashboard must reset those selects and show it; `service_reach` is independent so a tenant can be `nationwide` with only a country; the banner rule "no region and no country" disappears once a country alone is saved; Anywhere removes the boost with no other effect; the customer 10/min limit (copy: "You are changing location too quickly, try again in a minute"); the first-visit prompt shows only when `location_choice` is `unset` (never for `anywhere` or `place`, on any device); render the chip from `country_name`/`region_name`/`city_name`, not from slugs; the chat client never saves the browser country hint, so `source: "hint"` is not expected from it (D-C); a stale stored slug is tolerated on unrelated tenant saves (D-D) and renders with a `null` name on the customer side; for B1 ranking a `null` reach counts as `nationwide` and `local` in a country without regions counts as `nationwide` (D-F), so the dashboard may show that wording; preview-origin CORS depends on the environment's `BACKEND_CORS_ORIGINS` list (S16); **do not ship the Personalise Explore switch UI in B0**, because nothing reads it until B1 (S12).
  7. **Verification table:** each behaviour marked verified-live (capture number) or **not** (what could not be exercised: e.g. production CDN caching of the geo response, the Redis fail-open path, the `hint` source coming from a real browser time zone).
- [ ] **Step 5: Commit**
```bash
git add scripts/capture_explore_b0.py docs/fe-integration-captures/explore-b0 docs/fe-integration-guide-explore-b0.md
git commit -m "docs(explore): FE integration guide and live captures for the B0 location contract"
```

### Task 10: SOP, checklist and rule notes (Sonnet)

**Files:**
- Create: `docs/sop/explore_b0_location_backend.md`
- Modify: `docs/checklist/master-checklist.md`, `docs/sop/cd_backfill_load_only.md`

- [ ] **Step 1: Write the SOP** in the shape of `docs/sop/dual_currency_billing.md` (What shipped with PR/commit refs, Why, How with decisions and rejected alternatives, Involved with paths, Verification, Operate / roll back, Follow-ups). It must record S1-S15 outcomes, the 10/min limiter, the fingerprint rule for taxonomy edits, and the rollback guidance below.
- [ ] **Step 2: Update `docs/sop/cd_backfill_load_only.md`:** add under Follow-ups that `explore_b0_location` changed `customer_users` and the pii backfill was hardened (link the new SOP); the audit statement "tables dc10 does not change" is now extended.
- [ ] **Step 3: Update `docs/checklist/master-checklist.md`** with a new section "Explore Phase B0 (location data), backend" using the exact items in "Checklist items" below (tick only what is verified at the time).
- [ ] **Step 4: Commit**
```bash
git add docs/sop/explore_b0_location_backend.md docs/sop/cd_backfill_load_only.md docs/checklist/master-checklist.md
git commit -m "docs(explore): SOP and checklist for Explore B0 location backend"
```

### Task 11: Whole-phase checks, Opus phase review, PR (Sonnet runs checks; **Opus** does the single phase review)

- [ ] **Step 1: Fast checks, exactly CI's:** `poetry run ruff check app/` and `poetry run black --check app/` (clean).
- [ ] **Step 2: Tests.** This phase adds columns to `Tenant` and `CustomerUser` and edits shared schemas and the shared limiter module, which the global rule treats as shared code, so run the **full unit suite once**: `poetry run pytest tests/ -q --no-cov` (about 3 minutes; one heavy job at a time). Also confirm the migration tests were not skipped: `poetry run pytest tests/migrations/test_explore_b0_location.py tests/migrations/test_backfill_pii_columns.py -q --no-cov -rs` shows no skip.
- [ ] **Step 3: Opus phase review** of the whole branch diff (`git diff origin/develop...HEAD`): contract match against C1-C4, the cascade rules, the limiter, privacy of the public directory, migration reversibility, and that no AI attribution appears in any commit (`git log --format=%B origin/develop..HEAD | grep -i "claude\|co-authored\|generated"` finds nothing). Fix findings, re-run Step 1-2 for touched files.
- [ ] **Step 4: Push and open the PR** to `develop` (never merge): `git push origin HEAD:feature/explore-b0-backend`; the PR body links the spec, this plan, the guide and the SOP, lists S1-S15 outcomes, and carries no attribution. Check the head branch name, CI green on the pushed head and attribution before reporting it ready.
- [ ] **Step 5: Tell the lead** the PR number so the dashboard and chat sessions can swap mocks for the guide's captures.

---

## Checklist items (for `docs/checklist/master-checklist.md`; the lead mirrors the titles into the workspace checklist)

- [ ] Task 1: migration `explore_b0_location` + model columns (4 tenant + 7 customer incl. `explore_location_choice`; up/down/up verified on scratch Postgres)
- [ ] Task 2: CD pii backfill hardened with `load_only` (regression test; full CD sequence reaches head)
- [ ] Task 3: geo taxonomy data (249 countries, 37 NG states, 75 cities), name accessors, version fingerprint test
- [ ] Task 4: shared location validation (`resolve_location`, unchanged-value exemption) and 422 mapping
- [ ] Task 5: `GET /api/v1/geo/countries` and `/geo/places` (ETag, 24 h cache, credentialed-CORS tests)
- [ ] Task 6: tenant location + `service_reach` on `PUT /api/v1/tenant`
- [ ] Task 7: location fields on public directory and personal-businesses (private redacted) + Opus review
- [ ] Task 8: customer preferences GET/PUT (`location_choice`, display names), personalisation switch, 10/min limiter + Opus review
- [ ] Task 9: live captures + `docs/fe-integration-guide-explore-b0.md`
- [ ] Task 10: SOP + checklist + backfill SOP note
- [ ] Task 11: ruff/black, full suite, Opus phase review, PR open (not merged)
- [ ] Deferred: `DELETE /customer/explore/activity` (B1, S3); customer deletion path check (B1 prerequisite, S12); confirm `BACKEND_CORS_ORIGINS` lists the dashboard and preview origins per environment (S16)

## Rollout and rollback

**Order:** backend PR merged to `develop` and run on staging first (CD runs the five backfills and three upgrades; the hardened pii backfill must be in the same PR as the migration), then the dashboard (location fields and `LocationNudgeBanner`, opening the weeks-long fill-in), then the chat location chip and modal. The two front ends build against the frozen contract in parallel with this work and swap mocks for the guide's captures once the PR is live on staging. No feature flag is needed (additive endpoints and columns).

**Roll back:** reverting the code is safe on its own: the columns are nullable or defaulted, and old code ignores them. Leave the columns in place by default. `alembic downgrade -1` (drops the index and the 11 columns) **destroys saved tenant and customer locations and every personalisation choice**, so use it only if the migration itself is faulty, and take `pg_dump` of those columns first. The taxonomy is code: a bad entry is a one-line fix plus a `TAXONOMY_VERSION` bump (the fingerprint test enforces it); tenants who saved a slug later removed keep it stored and still read fine (reads are not re-validated; the next write is).

**Config/env:** none. No new setting, secret or dependency.

## Open risks

1. **Seed data quality:** Nigerian names and the ISO country names (pycountry `common_name`) are display text visible to users; a typo ships until the next release. Cheap to fix, and the version bump tells caches.
2. **Rate limiter fails open** when Redis is down (existing platform default `RATE_LIMIT_FAIL_OPEN`), so the 10/min bound is best-effort during a Redis outage.
3. **Contract drift:** front ends build on designed shapes until Task 9 captures exist; any capture that disagrees with C1-C4 must go to the lead first.
4. **Migration head can move** if another PR lands a migration first; the single-head test catches it, the fix is a one-line `down_revision` change.
5. **Postgres-only tests skip without Postgres** (migration tests); a local run without the scratch DB would look green. CI has Postgres.
6. **Customer deletion (S12)** has no code path today; the B1 FK cascades assume one.
7. **Partial index** `ix_tenants_listed_region` is unused until B1 ranking; it costs almost nothing on about 10K tenants, kept because spec section 7 lists it.

## Parallelisation

At most 2 agents at once. **Stream A:** Task 1 then Task 2 (database and CD safety). **Stream B:** Task 3, then Task 4, then Task 5 (taxonomy, validation, geo API; none touches the database). They join at Task 6, which needs Task 1 (columns) and Task 4. After that: Task 7 and Task 8 are independent of each other (both need Task 1; Task 8 also needs Task 4) and can run in parallel; Task 9 needs 5-8; Tasks 10 and 11 are last. The dashboard and chat plans do not wait for any of it: they mock the contract above.

## Self-review

- **Spec coverage:** taxonomy and read API (5.1, 6.1) = Tasks 3-5; tenant fields (5.1, 6.2) = Task 6; customer location and switch (5.1, 6.3) = Task 8; additive Phase A fields (5.7) = Task 7; privacy and abuse (5.5: location writes 10/min, coarse only) = Task 8; migration and revision (7) = Task 1; edge cases (9: Anywhere, outside Nigeria, tenant changes location, no tenant location) = Tasks 4, 6, 8 tests; testing (10: validation matrix, taxonomy, migration up/down, API 422/401/403) = every task; FE guide, SOP, checklist (house rules) = Tasks 9-10. Gaps recorded rather than silently filled: S3 (delete-activity), S12 (customer deletion).
- **v2 coverage:** D-A (`location_choice`, column, Tasks 1 and 8), D-B (names, Tasks 3 and 8), D-C (Task 8, no `source` needed by the client), D-D (Tasks 4 and 6), D-E (Task 5 and the Task 9 live check), D-F (contract C2 and Task 6 tests), D-G (unchanged).
- **Type consistency:** `Location`, `resolve_location`, `GeoValidationError`, `from_geo_error`, `geo_unprocessable`, `list_countries`, `region_exists`, `city_exists`, `CustomerLocationIn`, `ExplorePreferencesUpdate`, `ExplorePreferencesResponse`, `CustomerLocationOut`, `country_name`, `region_name`, `city_name`, `CustomerExplorePreferencesService`, `explore_location_rate_limiter` are named identically in every task that uses them.
- **Proportion:** code appears only as signatures, test names with assertions and the seed data the spec leaves open; bodies are left to the builder.

## Model per task

Sonnet implements and runs the per-task checks on every task. Opus reviews only: Task 7 (privacy on a public endpoint), Task 8 (abuse limit and privacy/consent data), and the single whole-phase review in Task 11. The migration in Task 1 is additionally reviewed by the `database-ops-engineer` agent (spec section 7), on Sonnet.
