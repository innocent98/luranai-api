# FE integration guide: Explore B0, location data (2026-11-09)

Audience: the dashboard (tenant app) and the chat client (customer app, the Explore tab). Contract version
`explore-b0-v2`.

Every body, status code, error string and header below was copied from a real response of a locally running app
(throwaway Postgres at the B0 migration head, a real Redis, the API on `:8100`, LLM never called), captured by
`scripts/capture_explore_b0.py` into `docs/fe-integration-captures/explore-b0/`. **`[NN]` is the capture file number**
(`docs/fe-integration-captures/explore-b0/NN-*.json`; the index is `00-index.md`). Where `…` appears inside a JSON
snippet, a long or irrelevant part was elided; all keys and values that are shown are verbatim and in the real order.

Placeholders: bearer tokens are `<jwt-placeholder>`; every id, slug (`b0-a-612863`, `acme-a-located`), name and
timestamp comes from a scratch database and is a **placeholder**, never real data; emails are `*@example.com`.
Anything that could **not** be exercised live is marked **not verified live** inline and in section 7.

> **Update 2026-11-12, taxonomy `version` 2 (ETag `"geo-v2"`).** Regions now exist for 199 more countries and cities for
> 9 of them. Read section **2.2a** first. The geo captures `[01]` to `[10]` below were taken at `version` 1 (Nigeria
> only), so wherever they show `"version": 1`, `"geo-v1"`, `has_regions: true` only for `NG`, or `GB` with no regions,
> that is the **old** state; the shapes are unchanged. The `version` 2 captures are in
> `docs/fe-integration-captures/explore-b0-geo-expansion/` and are cited as **[G1] to [G10]** in 2.2a.

## 1. What B0 is, in the FE's terms

B0 ships **location data only**. Nothing is ranked or personalised yet.

* **Tenant location and reach (dashboard).** A business can store a country, a region (state), a city and a
  `service_reach` (`local`, `nationwide` or `worldwide`). They are four **flat** fields on the existing tenant
  object (`GET /api/v1/tenant`, `PUT /api/v1/tenant`), and the same four fields are added to the public directory items.
* **Customer location chip data (chat client).** A customer can store one coarse place, or choose "Anywhere".
  New endpoints `GET` and `PUT /api/v1/customer/explore/preferences` return the place **with display names**, plus a
  three-state `location_choice` (`unset`, `anywhere`, `place`) the client uses to decide whether to show the
  first-visit prompt.
* **The geo taxonomy (both apps).** Two read-only, cacheable, public endpoints list countries, regions and
  cities, so neither app hard-codes a place list.
* **The privacy switch is inert.** `personalisation_enabled` is stored and returned, and the customer can flip it, but
  **nothing reads it until B1**. See section 6: do not ship the switch UI in B0.

**Not in B0:** `DELETE /api/v1/customer/explore/activity` (it ships with B1, do not call it), any ranking or
boosting by location, and Explore events/reactions. A tenant's location changes nothing a customer sees in B0 except
the four extra fields on directory items.

## 2. Endpoints

### 2.0 Auth and base facts

| Surface | Auth | Notes |
|---|---|---|
| `GET /api/v1/geo/countries`, `GET /api/v1/geo/places` | none, public | cacheable, never rate limited |
| `GET /api/v1/tenant`, `PUT /api/v1/tenant` | tenant **admin** bearer token | a support agent gets `403` on both [37] [38]; no token gets `401` [39] [40] |
| `GET /api/v1/public/businesses` | none | the four location fields were added to each item |
| `GET /api/v1/customer/explore/personal-businesses` | customer | the four location fields were added to each item |
| `GET`/`PUT /api/v1/customer/explore/preferences` | customer | `Cache-Control: no-store` on every `200`; `PUT` limited to 10 per minute per customer (2.5) |

**How customer auth was exercised in these captures (read this).** The customer login
(`POST /api/v1/customer/auth/login`) returns **no token in the response body**; the session is the HttpOnly cookie
`customer_access_token` (documented in `docs/fe-integration-guide-customer-auth.md`). The capture script (a Python
HTTP client, not a browser) took the cookie value and **sent it back as an `Authorization: Bearer` header**, and the
server accepted it. That is why the customer requests in this guide show `Authorization: Bearer <jwt-placeholder>`.
**The chat client must keep doing whatever the customer-auth guide says** (cookies, `credentials: 'include'`, one
refresh then retry on `401`); do not copy the Bearer header from these captures. The browser cookie flow on the
`explore/preferences` endpoints themselves was **not exercised in these captures** (it is verified live for the
customer session in the customer-auth guide).

### 2.1 `GET /api/v1/geo/countries` (C1)

Request [01]: no headers, no body. Response `200`, headers [01]:

<!-- cap 01 headers -->
```http
content-type: application/json
cache-control: public, max-age=86400
etag: "geo-v1"
```

Body [01] (249 countries; first three and last item shown, the full list is in the capture file):

<!-- cap 01 response -->
```json
{
  "version": 1,
  "countries": [
    {"code": "NG", "name": "Nigeria", "has_regions": true},
    {"code": "AF", "name": "Afghanistan", "has_regions": false},
    {"code": "AX", "name": "Åland Islands", "has_regions": false},
    "…",
    {"code": "ZW", "name": "Zimbabwe", "has_regions": false}
  ]
}
```

* Nigeria is first; the rest follow in the order returned (sorted by name with diacritics folded: `Åland Islands` is
  third, between Afghanistan and Albania [01]). **Render the list in the order returned; do not re-sort.**
* `has_regions` is `true` only for `NG` in the **version 1** capture [01]; at `version` 2 it is `true` for 200
  countries (2.2a). `has_regions: false` means the region and city
  selects must not be shown for that country (see 2.2, `regions: []`).

### 2.2 `GET /api/v1/geo/places` (C1)

`country` is required. Lowercase is accepted and the body echoes it upper-cased [05].

**Regions of a country**, `GET /api/v1/geo/places?country=NG` [02]. Same three headers as 2.1 (`content-type`,
`cache-control: public, max-age=86400`, `etag: "geo-v1"`). Body (37 regions; first three shown):

<!-- cap 02 response -->
```json
{
  "version": 1,
  "country": "NG",
  "regions": [
    {"slug": "abia", "name": "Abia"},
    {"slug": "adamawa", "name": "Adamawa"},
    {"slug": "akwa-ibom", "name": "Akwa Ibom"},
    "…"
  ]
}
```

**Cities of a region**, `GET /api/v1/geo/places?country=NG&region=lagos` [03] (15 cities, shown in full):

<!-- cap 03 response -->
```json
{
  "version": 1,
  "country": "NG",
  "region": "lagos",
  "cities": [
    {"slug": "ajah", "name": "Ajah"},
    {"slug": "apapa", "name": "Apapa"},
    {"slug": "badagry", "name": "Badagry"},
    {"slug": "epe", "name": "Epe"},
    {"slug": "festac-town", "name": "Festac Town"},
    {"slug": "ikeja", "name": "Ikeja"},
    {"slug": "ikorodu", "name": "Ikorodu"},
    {"slug": "ikoyi", "name": "Ikoyi"},
    {"slug": "lagos-island", "name": "Lagos Island"},
    {"slug": "lagos-mainland", "name": "Lagos Mainland"},
    {"slug": "lekki", "name": "Lekki"},
    {"slug": "ojo", "name": "Ojo"},
    {"slug": "surulere", "name": "Surulere"},
    {"slug": "victoria-island", "name": "Victoria Island"},
    {"slug": "yaba", "name": "Yaba"}
  ]
}
```

**A country without regions** answers `200` with an empty list, not an error. `[04]` was captured with `GB` at
`version` 1; `GB` now has regions, so use a territory such as `AW` (2.2a, [G7]) to see this. The `version` 1 body:

<!-- cap 04 response -->
```json
{
  "version": 1,
  "country": "GB",
  "regions": []
}
```

Errors (all `422`, header `content-type: application/json` only, no cache headers): unknown country [06], unknown
region [07], a region on a country without regions [08], missing `country` [09]. Exact bodies are in section 3.

**Conditional request** [10]: sending `If-None-Match: "geo-v1"` on `GET /api/v1/geo/countries` returns `304`, an empty
body, and the same two cache headers (no `content-type`):

<!-- cap 10 request-headers -->
```http
If-None-Match: "geo-v1"
```

<!-- cap 10 headers -->
```http
cache-control: public, max-age=86400
etag: "geo-v1"
```

The ETag is **the same for every geo response** (countries [01], regions [02], cities [03], GB [04] all carry
`"geo-v1"`, now `"geo-v2"`): it versions the whole taxonomy, not one list. Caching guidance is in section 5.

### 2.2a Taxonomy `version` 2: states for every country, cities for ten (2026-11-12)

Same two endpoints, same response shapes. Nothing in the frontend has to change: both pickers already show the region
and city selects when, and only when, the countries list says `has_regions: true`. What changed is the data.

Bodies below are copied from a locally running app (`uvicorn`, no database call; the geo endpoints are static data),
files in `docs/fe-integration-captures/explore-b0-geo-expansion/`.

| Fact | Evidence |
|---|---|
| `version` is `2`, ETag is `"geo-v2"` on every geo response | [G1] `countries.json` + `countries.headers.txt` |
| 249 countries, Nigeria first, **200 with `has_regions: true`** (199 new + `NG`); the other 49 are territories (Aruba, Puerto Rico, Hong Kong, ...) with no ISO subdivisions and stay `false` | [G1] |
| Cities exist for `NG` (curated, unchanged) and `GH` `KE` `ZA` `EG` `GB` `US` `CA` `RW` `CM` only | [G4] [G5] [G6]; other countries answer `cities: []` for a valid region |
| Response sizes, uncompressed: countries 13,383 B; US regions 2,046 B; GH regions 644 B; Greater Accra cities 768 B; California cities 18,944 B (452 cities); England cities (the largest list, 747 cities) 30,249 B | [G1] [G3] [G2] [G4] [G5] [G6] |

Capture legend (files in `explore-b0-geo-expansion/`): G1 `countries`, G2 `places-gh-regions`, G3 `places-us-regions`, G4
`places-gh-greater-accra-cities`, G5 `places-us-california-cities`, G6 `places-gb-england-cities`, G7 `places-aw-no-regions`, G8
`places-aw-region-422`, G9 `places-gh-unknown-region-422`, G10 `countries-stale-v1-etag` and `countries-current-etag`.

Request `GET /api/v1/geo/places?country=GH` [G2], headers `cache-control: public, max-age=86400`, `etag: "geo-v2"`
(16 regions; first three shown, full list in the capture):

```json
{"version":2,"country":"GH","regions":[{"slug":"ahafo","name":"Ahafo"},{"slug":"ashanti","name":"Ashanti"},{"slug":"bono","name":"Bono"},"…"]}
```

`GET /api/v1/geo/places?country=US` [G3] returns 51 regions (50 states plus `district-of-columbia`), e.g.
`{"slug":"alabama","name":"Alabama"}`, `{"slug":"alaska","name":"Alaska"}`.

`GET /api/v1/geo/places?country=GH&region=greater-accra` [G4] (19 cities; first three shown):

```json
{"version":2,"country":"GH","region":"greater-accra","cities":[{"slug":"accra","name":"Accra"},{"slug":"adenta","name":"Adenta"},"…"]}
```

A country with no regions: `GET /api/v1/geo/places?country=AW` [G7] answers `200`
`{"version":2,"country":"AW","regions":[]}`; adding a `region` is `422` [G8]
`{"detail":[{"type":"value_error","loc":["query","region"],"msg":"This country has no regions"}]}`.
A Nigerian slug under another country is `422` [G9] (`GH` + `region=lagos`):
`{"detail":[{"type":"value_error","loc":["query","region"],"msg":"Unknown region for this country"}]}`.

Conditional requests [G10]: `If-None-Match: "geo-v1"` (a copy cached before this release) returns **`200` with the full
body** and `etag: "geo-v2"`; `If-None-Match: "geo-v2"` returns `304` with the same two cache headers.

Traps and UX consequences:

1. **Stale `has_regions: false` for up to 24 h.** The countries list is `max-age=86400`, so a browser that cached `v1`
   may keep showing "State and city options are not available for Ghana yet" for up to a day after release. Do not add
   workarounds; it self-heals. Do not persist the countries list in `localStorage` beyond the HTTP cache.
2. **A region can have no cities.** Outside the ten city countries, and for a few small regions inside them,
   `cities` is `[]`. Treat the city select as optional: show it empty/disabled or hide it, never block saving on it.
   A region with no cities is still a valid location (country + region).
3. **Region names are ISO English/romanised names.** Most are what people say ("Greater Accra", "California"). Some
   countries show ISO romanisation or an administrative suffix (China: "Yunnan Sheng"; Belgium: "Bruxelles-Capitale,
   Région de"; Saudi Arabia: "Ar Riyāḑ"). Render `name` as given.
4. **Locations saved before this release stay valid.** Nigerian slugs are frozen. A tenant or customer saved with a
   country only is unaffected.
5. **Long lists**: Slovenia has 212 regions and England 747 cities. Use a searchable select, not a plain `<select>`, if
   you are not already.

### 2.3 CORS on the geo endpoints

The geo endpoints use the API-wide credentialed CORS. The captures were taken with `BACKEND_CORS_ORIGINS` set to two
**throwaway** origins: `https://dashboard.example.com` and `https://luran-dashboard-git-branch-team.vercel.app`
(a Vercel-preview-style value). The unlisted origin was `https://evil.example.org`.

**Listed origin, GET** [11] (dashboard origin) and [13] (preview-style origin): `200`, the cache headers plus the
echoed origin (never `*`):

<!-- cap 11 headers -->
```http
content-type: application/json
cache-control: public, max-age=86400
etag: "geo-v1"
access-control-allow-credentials: true
access-control-allow-origin: https://dashboard.example.com
vary: Origin
```

**Listed origin, preflight** [12] (`OPTIONS` with `Origin` and `Access-Control-Request-Method: GET`): `200`, the body is
the plain text `"OK"` (not JSON), headers:

<!-- cap 12 headers -->
```http
vary: Origin
access-control-allow-methods: DELETE, GET, HEAD, OPTIONS, PATCH, POST, PUT
access-control-max-age: 600
access-control-allow-credentials: true
access-control-allow-origin: https://dashboard.example.com
content-type: text/plain; charset=utf-8
```

The preview-style origin gets the same preflight answer with its own origin echoed [14]. No
`access-control-allow-headers` appears because the capture requested none (a preflight asking for the
`Authorization` or `Content-Type` headers of a `PUT` was **not captured**).

**Unlisted origin, GET** [15]: still `200`, **no `access-control-allow-origin`**, but
**`access-control-allow-credentials: true` is still present**:

<!-- cap 15 headers -->
```http
content-type: application/json
cache-control: public, max-age=86400
etag: "geo-v1"
access-control-allow-credentials: true
```

**Unlisted origin, preflight** [16]: `400`, plain-text body `"Disallowed CORS origin"`, and again
`access-control-allow-credentials: true` with no `access-control-allow-origin`:

<!-- cap 16 headers -->
```http
vary: Origin
access-control-allow-methods: DELETE, GET, HEAD, OPTIONS, PATCH, POST, PUT
access-control-max-age: 600
access-control-allow-credentials: true
content-type: text/plain; charset=utf-8
```

A browser still blocks an unlisted origin (the response has no `access-control-allow-origin`), so the stray
credentials header and the `200` on the plain GET do not mean access. **Preview origins work only if the environment's
`BACKEND_CORS_ORIGINS` lists them** (by design no `*.vercel.app` pattern is configured; that is a code fact, not a capture). The values above are throwaway; the real
staging and production lists were **not checked** (ops config). If a preview deployment gets a CORS error, ask ops to add
its exact origin.

### 2.4 Tenant: `GET` and `PUT /api/v1/tenant` (C2)

Auth: tenant admin bearer token. These are the existing tenant endpoints (not a new path). The four location fields are
**flat, top-level keys of the tenant object, always present, `null` when unset**, and they are the **last** keys of
the object (after `capabilities` and `category`).

`GET /api/v1/tenant` before any location is saved [17], `200` (the large `ai_config` and `capabilities` objects, which
are unchanged by B0, are elided):

<!-- cap 17 response -->
```json
{
  "name": "b0_a_612863",
  "display_name": "Acme a Co",
  "…": "…",
  "ai_config": "…",
  "capabilities": "…",
  "category": null,
  "country_code": null,
  "region_slug": null,
  "city_slug": null,
  "service_reach": null
}
```

(`"ai_config": "…"` and `"capabilities": "…"` stand for the real nested objects in the capture.)

Fields and rules (all from the captured behaviour below):

| Field | Values | Notes |
|---|---|---|
| `country_code` | two letters, or `null` | `ng` is upper-cased to `NG` [34]; `""` and `"NGA"` are `422` [31] [32] |
| `region_slug` | a slug under the country, or `null` | needs a country that has regions [23] [26] |
| `city_slug` | a slug under the region, or `null` | needs a region [27] |
| `service_reach` | `"local"`, `"nationwide"`, `"worldwide"`, or `null` | independent of the place fields (section 6) [19] [35] |

`PUT` is partial: only the keys you send change. Captured requests and the location part of each `200` response
(the rest of the tenant object is the same shape as [17] and is elided):

**Full place** [18]:

<!-- cap 18 request -->
```json
{"country_code": "NG", "region_slug": "lagos", "city_slug": "lagos-island", "service_reach": "local"}
```

<!-- cap 18 response -->
```json
{
  "…": "…",
  "category": null,
  "country_code": "NG",
  "region_slug": "lagos",
  "city_slug": "lagos-island",
  "service_reach": "local"
}
```

**Reach only** [19]: the place fields are untouched.

<!-- cap 19 request -->
```json
{"service_reach": "nationwide"}
```

<!-- cap 19 response -->
```json
{
  "…": "…",
  "category": null,
  "country_code": "NG",
  "region_slug": "lagos",
  "city_slug": "lagos-island",
  "service_reach": "nationwide"
}
```

**Country change cascades** [20]: only `country_code` is sent; the server clears region and city. `service_reach`
is **not** cascaded.

<!-- cap 20 request -->
```json
{"country_code": "GH"}
```

<!-- cap 20 response -->
```json
{
  "…": "…",
  "category": null,
  "country_code": "GH",
  "region_slug": null,
  "city_slug": null,
  "service_reach": "nationwide"
}
```

**Clearing only the country** [22]: region and city are cleared with it; `service_reach` stays.

<!-- cap 22 request -->
```json
{"country_code": null}
```

<!-- cap 22 response -->
```json
{
  "…": "…",
  "category": null,
  "country_code": null,
  "region_slug": null,
  "city_slug": null,
  "service_reach": "nationwide"
}
```

**Lowercase country** [34]: `{"country_code": "ng"}` returns `"country_code": "NG"`.

**Clearing reach** [35]: `{"service_reach": null}` returns `"service_reach": null` and leaves the place fields.

**The dashboard's "clear country" body** [36], all four keys `null`:

<!-- cap 36 request -->
```json
{"country_code": null, "region_slug": null, "city_slug": null, "service_reach": null}
```

<!-- cap 36 response -->
```json
{
  "…": "…",
  "category": null,
  "country_code": null,
  "region_slug": null,
  "city_slug": null,
  "service_reach": null
}
```

**Stale stored slugs (D-D).** A tenant row can hold a region or city slug that is no longer in the taxonomy
(captures set `region_slug: "old-region"` and `city_slug: "old-city"` by direct SQL on the scratch database). `GET`
returns them untouched [41]:

<!-- cap 41 response -->
```json
{
  "…": "…",
  "category": null,
  "country_code": "NG",
  "region_slug": "old-region",
  "city_slug": "old-city",
  "service_reach": "local"
}
```

Sending the whole four-field body unchanged together with a changed `display_name` is **`200`** [42], and the stale
values are kept:

<!-- cap 42 request -->
```json
{"country_code": "NG", "region_slug": "old-region", "city_slug": "old-city", "service_reach": "local", "display_name": "Acme a Co (renamed)"}
```

<!-- cap 42 response -->
```json
{
  "…": "…",
  "category": null,
  "country_code": "NG",
  "region_slug": "old-region",
  "city_slug": "old-city",
  "service_reach": "local"
}
```

A **changed** child under a stale parent still fails [43]: `PUT {"city_slug": "ikeja"}` is `422`
`Unknown city for this region` (exact body in section 3). Moving to a valid place heals the stale values [44]:

<!-- cap 44 request -->
```json
{"region_slug": "lagos", "city_slug": "ikeja", "service_reach": "local"}
```

<!-- cap 44 response -->
```json
{
  "…": "…",
  "category": null,
  "country_code": "NG",
  "region_slug": "lagos",
  "city_slug": "ikeja",
  "service_reach": "local"
}
```

Consequence: the settings form can safely send its whole location block on every save; an unrelated save never fails
because of an old stored slug.

### 2.5 Customer: `GET` and `PUT /api/v1/customer/explore/preferences` (C3)

Auth: customer session (see 2.0). Every `200` carries `cache-control: no-store`. The response shape is **identical for
`GET` and `PUT`** (`PUT` returns the full body). Key order is `location`, `location_choice`,
`personalisation_enabled`; **`location_choice` is always present.**

**Default for a customer who never touched anything** [48]:

<!-- cap 48 response -->
```json
{"location": null, "location_choice": "unset", "personalisation_enabled": true}
```

**A place** [50] (request `{"location": {"country_code": "NG", "region_slug": "lagos"}}`). The `location` object
carries both the slugs and the display names, and the `source`:

<!-- cap 50 request -->
```json
{"location": {"country_code": "NG", "region_slug": "lagos"}}
```

<!-- cap 50 response -->
```json
{
  "location": {
    "country_code": "NG",
    "country_name": "Nigeria",
    "region_slug": "lagos",
    "region_name": "Lagos",
    "city_slug": null,
    "city_name": null,
    "source": "user"
  },
  "location_choice": "place",
  "personalisation_enabled": false
}
```

(`personalisation_enabled` is `false` here only because that capture customer had already switched it off in [49].)

**Region and city** [51]:

<!-- cap 51 request -->
```json
{"location": {"country_code": "NG", "region_slug": "lagos", "city_slug": "ikeja"}}
```

<!-- cap 51 response -->
```json
{
  "location": {
    "country_code": "NG",
    "country_name": "Nigeria",
    "region_slug": "lagos",
    "region_name": "Lagos",
    "city_slug": "ikeja",
    "city_name": "Ikeja",
    "source": "user"
  },
  "location_choice": "place",
  "personalisation_enabled": false
}
```

**Country only** [52]: a `PUT` replaces the whole `location`, so the previous region and city are gone (no merge):

<!-- cap 52 request -->
```json
{"location": {"country_code": "GB"}}
```

<!-- cap 52 response -->
```json
{
  "location": {
    "country_code": "GB",
    "country_name": "United Kingdom",
    "region_slug": null,
    "region_name": null,
    "city_slug": null,
    "city_name": null,
    "source": "user"
  },
  "location_choice": "place",
  "personalisation_enabled": false
}
```

**`source`** [53]: the field is optional in the request, defaults to `"user"` [50], and may be `"hint"`:

<!-- cap 53 request -->
```json
{"location": {"country_code": "GB", "source": "hint"}}
```

The response has `"source": "hint"` [53]. **The chat client must not send `source`** (section 6). A hint
derived from a real browser time zone was **not verified live**; the capture sent `"hint"` by hand.

**Anywhere** [54]: `location: null` stores "Anywhere" and clears the stored place:

<!-- cap 54 request -->
```json
{"location": null}
```

<!-- cap 54 response -->
```json
{"location": null, "location_choice": "anywhere", "personalisation_enabled": false}
```

A later `GET` returns the same [55]:

<!-- cap 55 response -->
```json
{"location": null, "location_choice": "anywhere", "personalisation_enabled": false}
```

**A place after Anywhere** [56] returns `"location_choice": "place"` with the place (request and response shape as
[50]).

**The personalisation switch only.** A request with only `personalisation_enabled` leaves the location and
`location_choice` alone. On a customer who has not chosen [49]: `location_choice` stays `unset`:

<!-- cap 49 request -->
```json
{"personalisation_enabled": false}
```

<!-- cap 49 response -->
```json
{"location": null, "location_choice": "unset", "personalisation_enabled": false}
```

On a customer with a place, switching on [57] and off [58] keeps the place and `"location_choice": "place"`.

**`location_choice` semantics:**

| `location_choice` | `location` | Meaning | Seen in |
|---|---|---|---|
| `"unset"` | `null` | the customer has never chosen | [48] [49] [70] |
| `"anywhere"` | `null` | the customer chose Anywhere (no place) | [54] [55] |
| `"place"` | object | the customer chose a place | [50] [51] [52] [56] |

`location: null` appears in **both** `unset` and `anywhere`. Only `location_choice` tells them apart.

**Empty body** [70]: `{}` is `200` and changes nothing (the capture customer was fresh):

<!-- cap 70 request -->
```json
{}
```

<!-- cap 70 response -->
```json
{"location": null, "location_choice": "unset", "personalisation_enabled": true}
```

**Lowercase** [72]: `"country_code": "ng"` is stored and returned as `"NG"`.

**Stale stored region** [73] (setup by SQL: `region_slug` outside the taxonomy). `GET` returns the slug and a **`null`
name**; the country name still resolves:

<!-- cap 73 response -->
```json
{
  "location": {
    "country_code": "NG",
    "country_name": "Nigeria",
    "region_slug": "old-region",
    "region_name": null,
    "city_slug": null,
    "city_name": null,
    "source": "user"
  },
  "location_choice": "place",
  "personalisation_enabled": true
}
```

**Names are response-only** [59]: sending `country_name` (or `region_name`, `city_name`) is a `422`
`extra_forbidden` (body in section 3). Send slugs and codes only.

**Rate limit: 10 `PUT`s per minute per customer** [78]. A fresh customer's first 10 `PUT`s were all `200`; the 11th is `429`:

<!-- cap 78 headers -->
```http
retry-after: 60
content-type: application/json
```

<!-- cap 78 response -->
```json
{"detail": {"error": "Rate limit exceeded", "limit": 10, "window_seconds": 60, "retry_after_seconds": 60}}
```

`GET` is **not** limited: reads still return `200` while writes are throttled [79]. Whether a `422` also counts toward
the 10 is not covered by a dedicated capture (the capture script had to spread its invalid bodies over several
customers to avoid hitting the limit, and the contract says every `PUT` counts, counted before validation):
**treat every `PUT`, valid or not, as one of the 10.**

**Concurrency (not captured live).** From the code fix and a real-Redis concurrency test, not from a capture: the
10-per-minute limit also holds for **concurrent** writes from one customer; writes beyond the 10th get the same `429`
immediately, with no queueing and no hanging request. The FE should still **serialise location `PUT`s** (send the
next one after the previous response) and disable the control while a write is in flight, for a clearer UX and so
rapid edits do not spend the budget; this is advice, not something the server needs to avoid a hang.

### 2.6 Directory items: four new flat fields (C4)

`GET /api/v1/public/businesses` [45] (public, no auth). Each item gained `country_code`, `region_slug`, `city_slug`,
`service_reach`, flat, between `category` and `created_at`. The captured response has a listed tenant with a stored
place and a **private** tenant (`is_private: true`) that has the same kind of stored place in the database, which must
not leak (see the note on capture [45]); the private item returns all four as `null`:

<!-- cap 45 response -->
```json
{
  "businesses": [
    {
      "tenant_id": "dcfceae6-64b4-43fd-b933-a930b8e42d8a",
      "public_slug": "acme-a-located",
      "display_name": "Acme a Co (renamed)",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": null,
      "country_code": "NG",
      "region_slug": "lagos",
      "city_slug": "ikeja",
      "service_reach": "local",
      "created_at": "2026-11-09T16:40:48.719265Z"
    },
    {
      "tenant_id": "f14b2622-2d4d-4003-bdec-f2ad945c1c43",
      "public_slug": "acme-b-private",
      "display_name": "Acme b Co",
      "is_private": true,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": null,
      "country_code": null,
      "region_slug": null,
      "city_slug": null,
      "service_reach": null,
      "created_at": "2026-11-09T16:40:49.311443Z"
    }
  ],
  "total": 2,
  "query": null,
  "page": 1,
  "page_size": 24,
  "total_pages": 1
}
```

(`description` is `null` in the capture for both; the real values for a real listed tenant were not captured.)

`GET /api/v1/customer/explore/personal-businesses` [47] (customer, the customer follows the located tenant,
`POST /api/v1/customer/follows/{tenant_id}` returned `201` in [46]). Response `200` with
`cache-control: private, max-age=120, stale-while-revalidate=300`; items carry the same four flat fields and **no
`tenant_id`**:

<!-- cap 47 headers -->
```http
content-type: application/json
cache-control: private, max-age=120, stale-while-revalidate=300
```

<!-- cap 47 response -->
```json
{
  "businesses": [
    {
      "public_slug": "acme-a-located",
      "display_name": "Acme a Co (renamed)",
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": null,
      "country_code": "NG",
      "region_slug": "lagos",
      "city_slug": "ikeja",
      "service_reach": "local",
      "created_at": "2026-11-09T16:40:48.719265Z",
      "relationship": {
        "is_followed": true,
        "followed_at": "2026-11-09T16:40:51.993165Z",
        "last_chat_at": null,
        "last_activity_at": "2026-11-09T16:40:51.993165Z"
      }
    }
  ]
}
```

Directory items carry **slugs and codes only, no display names**. Resolve names from the cached geo taxonomy
(section 5).

## 3. Every error shape

Three different `detail` shapes exist. Branch on the HTTP status first.

| Status | `detail` is | Where |
|---|---|---|
| `401`, `403` | a **string** | auth failures (3.1) |
| `422` | a **list** of items | validation (3.2) |
| `429` | an **object** | customer location rate limit (3.3) |

### 3.1 `401` and `403`

Tenant, no token [39] (`PUT`) and [40] (`GET`), `401`, header `www-authenticate: Bearer`:

<!-- cap 39 response -->
```json
{"detail": "Could not validate credentials"}
```

Customer, no token [76] (`GET`) and [77] (`PUT`), `401`, header `www-authenticate: Bearer`:

<!-- cap 76 response -->
```json
{"detail": "Could not validate customer credentials"}
```

A **tenant-admin** bearer token sent to the customer `GET` endpoint is also `401` with the customer string [75]. The two
strings differ on purpose: do not match on the text, route by which API you called.

Tenant support agent (not an admin), on `PUT` [37] and on `GET` [38], `403`:

<!-- cap 37 response -->
```json
{"detail": "Not enough permissions. Tenant admin access required."}
```

### 3.2 `422` validation errors

Body shape: `{"detail": [ {item}, … ]}`. **Read only `loc` and `msg`.** Use the last element of `loc` as the field to
highlight. Items from the app's own location rules ("custom") carry exactly `type`, `loc`, `msg`. Items produced by
Pydantic itself ("native") also carry `input` and sometimes `ctx`, with a different `type`. Do not depend on `type`,
`input` or `ctx`.

**Custom location errors** (`type` is always `value_error`, no `input`). Geo endpoints:

| Case | Capture | `loc` | `msg` |
|---|---|---|---|
| unknown country | [06] | `["query", "country"]` | `Unknown country code` |
| unknown region | [07] | `["query", "region"]` | `Unknown region for this country` |
| region on a country without regions | [08] | `["query", "region"]` | `This country has no regions` |

<!-- cap 06 response -->
```json
{"detail": [{"type": "value_error", "loc": ["query", "country"], "msg": "Unknown country code"}]}
```

Tenant `PUT` ([23] to [28], [43]):

| Case | Capture | `loc` | `msg` |
|---|---|---|---|
| region without a country | [23] | `["body", "region_slug"]` | `region_slug requires country_code` |
| unknown country | [24] | `["body", "country_code"]` | `Unknown country code` |
| unknown region | [25] | `["body", "region_slug"]` | `Unknown region for this country` |
| region on a country without regions | [26] | `["body", "region_slug"]` | `This country has no regions` |
| city without a region | [27] | `["body", "city_slug"]` | `city_slug requires region_slug` |
| city not in that region | [28], [43] | `["body", "city_slug"]` | `Unknown city for this region` |

<!-- cap 23 response -->
```json
{"detail": [{"type": "value_error", "loc": ["body", "region_slug"], "msg": "region_slug requires country_code"}]}
```

Customer `PUT` ([60] to [65]): the same strings, with `loc` nested one level deeper under `location`:

| Case | Capture | `loc` | `msg` |
|---|---|---|---|
| unknown country | [60] | `["body", "location", "country_code"]` | `Unknown country code` |
| unknown region | [61] | `["body", "location", "region_slug"]` | `Unknown region for this country` |
| region on a country without regions | [63] | `["body", "location", "region_slug"]` | `This country has no regions` |
| city without a region | [64] | `["body", "location", "city_slug"]` | `city_slug requires region_slug` |
| city not in that region | [65] | `["body", "location", "city_slug"]` | `Unknown city for this region` |

<!-- cap 65 response -->
```json
{"detail": [{"type": "value_error", "loc": ["body", "location", "city_slug"], "msg": "Unknown city for this region"}]}
```

**Native Pydantic errors** (extra keys `input` and sometimes `ctx`):

Missing `country` on the geo endpoint [09] (`input` is `null`):

<!-- cap 09 response -->
```json
{"detail": [{"type": "missing", "loc": ["query", "country"], "msg": "Field required", "input": null}]}
```

A customer `location` without `country_code` [62] (`input` is the whole location object you sent; the message is
`Field required`, not one of the custom strings):

<!-- cap 62 response -->
```json
{"detail": [{"type": "missing", "loc": ["body", "location", "country_code"], "msg": "Field required", "input": {"region_slug": "lagos"}}]}
```

Bad `service_reach` on the tenant `PUT` [30]:

<!-- cap 30 response -->
```json
{"detail": [{"type": "enum", "loc": ["body", "service_reach"], "msg": "Input should be 'local', 'nationwide' or 'worldwide'", "input": "galaxy", "ctx": {"expected": "'local', 'nationwide' or 'worldwide'"}}]}
```

Empty string [31] and three letters [32] for `country_code` on the tenant `PUT` (the customer version with
`NGA` is [66], `loc` `["body", "location", "country_code"]`):

<!-- cap 31 response -->
```json
{"detail": [{"type": "string_pattern_mismatch", "loc": ["body", "country_code"], "msg": "String should match pattern '^[A-Za-z]{2}$'", "input": "", "ctx": {"pattern": "^[A-Za-z]{2}$"}}]}
```

**Over-length slug** (41 characters), tenant [29] and customer [74]. A 41-character `region_slug` returns the native
`string_too_long`, **not** one of the custom messages:

<!-- cap 29 response -->
```json
{"detail": [{"type": "string_too_long", "loc": ["body", "region_slug"], "msg": "String should have at most 40 characters", "input": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "ctx": {"max_length": 40}}]}
```

Customer [74] has `loc` `["body", "location", "region_slug"]`.

**Unknown keys are rejected** (`extra_forbidden`): tenant `PUT` with `country` [33], customer `PUT` with `country` at
the top level [71], and customer `PUT` with a `country_name` inside `location` [59]:

<!-- cap 59 response -->
```json
{"detail": [{"type": "extra_forbidden", "loc": ["body", "location", "country_name"], "msg": "Extra inputs are not permitted", "input": "Nigeria"}]}
```

Only the key `country` was captured for the tenant `PUT` [33]; send only the documented fields.

**Bad `source`** [67]:

<!-- cap 67 response -->
```json
{"detail": [{"type": "literal_error", "loc": ["body", "location", "source"], "msg": "Input should be 'user' or 'hint'", "input": "gps", "ctx": {"expected": "'user' or 'hint'"}}]}
```

**The personalisation switch is strict.** Only a real JSON boolean is accepted. `null` [68] and the string `"yes"`
[69] are both `422` `bool_type`, with the same message:

<!-- cap 69 response -->
```json
{"detail": [{"type": "bool_type", "loc": ["body", "personalisation_enabled"], "msg": "Input should be a valid boolean", "input": "yes"}]}
```

Send `true` or `false`, never a string, a number or `null`. (Only `null` and `"yes"` were captured; other loose
values were not.)

### 3.3 `429` (customer location writes)

Header `retry-after: 60` and body [78]:

<!-- cap 78 response -->
```json
{"detail": {"error": "Rate limit exceeded", "limit": 10, "window_seconds": 60, "retry_after_seconds": 60}}
```

`detail` is an object here, not a list and not a string. Read `Retry-After` (seconds) or
`detail.retry_after_seconds`. Show the copy from section 6, disable the control, re-enable after the wait. Do not
retry in a loop. The behaviour of the limiter when Redis is down (fail-open) was **not exercised**.

## 4. Field-nesting traps

1. **Tenant location is flat; customer location is a nested object.** Tenant `GET`/`PUT`: `country_code`, `region_slug`,
   `city_slug`, `service_reach` are top-level keys of the tenant [17] [18]. Customer: they live under `location`,
   next to names and `source` [50]. Directory items: flat [45] [47].
2. **The tenant fields are the last keys of a very large object** (after `ai_config`, `capabilities`, `category`)
   [17]. Read them by name; never by position or by "the first keys".
3. **API names are not the database names.** By the design (not visible in any response) the database columns are
   prefixed `location_*`. The API never exposes those names. Use only the field names in this guide.
4. **Always present, `null` when unset; not absent.** The four tenant fields are present as `null` [17]; in a customer
   `location` object every level key is present, `null` when unset [50]; `location_choice` and
   `personalisation_enabled` are always present [48].
5. **`location: null` is both `unset` and `anywhere`.** Read `location_choice` [48] [54] [55]. Never treat
   `location === null` as "ask the customer".
6. **Names are response-only.** `country_name`, `region_name`, `city_name` come back in the customer response; sending
   them is `422` [59]. Directory items and tenant objects have **no** names, only codes and slugs.
7. **`region_name` / `city_name` can be `null` while the slug is set** (a stale slug no longer in the taxonomy) [73].
8. **Private directory items return all four fields as `null`** [45], even if the tenant has a stored place.
9. **`regions: []` for a country without regions** (200, not an error) [04]; the same country with a `region` query is
   `422` [08]. Use `has_regions` from the countries list [01] to decide whether to show the region select.
10. **Customer `PUT` replaces the whole `location`**; there is no merge and no cascade [51] [52]. **Tenant `PUT` is
    partial** and cascades (country change clears region and city) [20].
11. **Three `detail` shapes** (string, list, object): section 3.
12. **Two different `401` strings** on the two APIs (`Could not validate credentials` vs
    `Could not validate customer credentials`) [39] [76].
13. **Native vs custom `422` items** differ in extra keys; read only `loc` and `msg` (section 3.2).
14. **A 41-character slug gets the native `string_too_long`**, not a custom message [29] [74].
15. **CORS: an unlisted origin still sees `access-control-allow-credentials: true`** and a preflight gets `400`
    `Disallowed CORS origin`; the browser blocks it anyway because there is no `access-control-allow-origin`
    [15] [16].
16. **`has_regions` is `true` for 200 countries at `version` 2** (it was Nigeria only at `version` 1 [01]). Countries
    without regions (49 territories) must still be selectable as a country-only place [52] [20].

## 5. State and caching guidance

* **Fetch the taxonomy once and cache it; never hard-code a place list.** `GET /geo/countries` is `Cache-Control:
  public, max-age=86400` with `ETag: "geo-v1"` [01]. Let the browser HTTP cache do the work: the same URL revalidates
  with `If-None-Match: "geo-v1"` and gets an empty `304` [10]. If you keep your own in-memory cache, key it by the
  ETag and by the `version` field (`1` in the original captures, `2` now). A changed ETag is verified live: an old
  `If-None-Match: "geo-v1"` gets a full `200` with `"geo-v2"` [G10]. Treat any different `etag` as "refetch everything".
* **Load regions and cities lazily**, only when the user picks a country that has regions
  (`GET /geo/places?country=NG` [02]) and then a region (`&region=lagos` [03]). The ETag is the same for all of them.
* **Dependent selects reset on change.** When the country changes, clear the region and city selects; when the region
  changes, clear the city select. The server does the same for the tenant [20].
* **Render from the response, not from local form state.** After every `PUT`, replace your state with the response
  body. The tenant `PUT` cascades (a country change returns `region_slug: null` and `city_slug: null` even though you
  did not send them [20]), and the customer `PUT` replaces the place and may drop levels you thought were kept [52].
* **Do not cache the customer preferences.** They are `no-store` on every `200` [48] [50]. Refetch on screen open;
  do not trust a value from another device or tab.
* **Production CDN caching of the geo response was not verified** (only the origin's headers and a `304` were
  captured, [01] [10]).
* **Serialise customer location writes** (2.5): one in flight at a time.

## 6. UX consequences the FE must surface

**Dashboard (tenant)**
* **Changing the country silently clears region and city** [20]. Reset the region and city selects in the form and
  tell the owner ("Region and city were cleared because you changed the country"). Render the saved state from the
  response.
* **`service_reach` is independent of the place.** A tenant can be `nationwide` with only a country [20], and clearing
  the country does not clear it [22]. When the dashboard clears the country it should send the explicit
  four-`null` body [36] if it also wants reach cleared.
* **The "no region and no country" banner rule stops matching as soon as a country alone is saved** [20] [34]
  (region and city are `null` for a country-only tenant). Decide the "set your location" banner on what is actually
  missing, and do not treat a country-only tenant as "no location".
* **A stale stored slug does not block an unrelated save** [42]; sending the whole location block unchanged is safe. A
  *changed* city under a stale region is `422` [43]; offer the owner a fresh region to pick.
* **B1 ranking semantics (wording only; ranking does not exist in B0, so this is not verified live):** for ranking, a
  `null` `service_reach` counts as `nationwide`, and `local` in a country without regions counts as `nationwide`. The
  dashboard may use that wording in help text.
* **Only a tenant admin can read or write the location** (a support agent gets `403`, even on `GET`) [37] [38].
* Send only documented fields on the tenant `PUT`; an unknown key is a `422` [33].

**Chat client (customer)**
* **First-visit prompt.** Show the "pick your location" prompt **only when `location_choice` is `"unset"`**, never for
  `"anywhere"` or `"place"`, on any device [48] [55]. A customer who chose Anywhere on one device must not be
  prompted on another.
* **Anywhere removes the place boost and has no other effect.** In [54] the only fields that change are `location` and
  `location_choice`; `personalisation_enabled` is returned unchanged (in B0 nothing is boosted yet).
* **Render the location chip from `country_name`, `region_name`, `city_name`, not from slugs** [51] [50]. Join the
  non-null names (for example `Ikeja, Lagos, Nigeria`). If a name is `null` while its slug is set [73], skip that
  level; never show the raw slug.
* **The chat client never saves the browser country hint.** It sends no `source`, and it does not `PUT` until the
  customer acts. `source: "hint"` is accepted by the API [53] but is not expected from this client.
* **Rate limit copy.** On `429` show: "You are changing location too quickly, try again in a minute" [78]. Do not
  auto-retry.
* **Do not fire parallel location `PUT`s**; serialise them and disable the control while a write is in flight
  (UX advice; concurrent writes beyond the 10th get `429` immediately, 2.5; **not captured live**).
* **Do not ship the Personalise Explore switch UI in B0.** `personalisation_enabled` is stored and returned [49]
  [57] [58], but nothing reads it until B1, so a visible switch would do nothing. (The plan also notes that the default-on consent wording is pending the owner's legal review; that is a plan note, not
  something a capture shows.)
* **A customer location `PUT` response is the new truth** [50]: replace the chip from the response.

## 7. Verification table

| Behaviour | Status |
|---|---|
| Taxonomy `version` 2: ETag `"geo-v2"`, 200 `has_regions: true`, GH/US regions, GH cities, AW empty regions, `422`s, v1-ETag refresh, 304 on v2 ETag, payload sizes | **verified live** [G1] to [G10] (`explore-b0-geo-expansion/`) |
| Geo countries (version 1 capture): shape, 249 items, Nigeria first, `Åland Islands` third, `has_regions` only for `NG`, cache headers, ETag | **verified live** [01] |
| Geo regions (NG, 37), cities (NG/lagos, 15), GB empty `regions`, lowercase country echoed upper-case | **verified live** [02] [03] [04] [05] |
| Geo `422`s (unknown country, unknown region, region on GB, missing country) | **verified live** [06] [07] [08] [09] |
| `If-None-Match` gives `304`, empty body, same cache headers | **verified live** [10] |
| ETag is the same for every geo response | **verified live** [01] [02] [03] [04] |
| CORS listed origins: GET and preflight (dashboard origin, preview-style origin), credentials true, origin echoed | **verified live** [11] [12] [13] [14] |
| CORS unlisted origin: no `access-control-allow-origin`, credentials header still present, preflight `400` | **verified live** [15] [16] |
| CORS preflight asking for `Authorization`/`Content-Type` headers (a `PUT`) | **not verified live** (no such preflight captured) |
| Real staging/production `BACKEND_CORS_ORIGINS` list contains the dashboard and preview origins | **not verified** (ops config; the captures used a throwaway list) |
| Production CDN caching of the geo response, and what a changed ETag or `version` looks like | **not verified** |
| Tenant `GET` before: four flat fields, all `null`, last keys of the object | **verified live** [17] |
| Tenant `PUT` full place, reach only, country change cascade, country `null`, lowercase, reach `null`, four-`null` body | **verified live** [18] [19] [20] [22] [34] [35] [36] |
| Tenant `PUT` where only `region_slug` changes clears the city | **not verified live** (no capture; unit tests only) |
| Tenant `422`s (region without country, unknown country/region, region on GB, city without region, city in wrong region, bad reach, `""`, `NGA`, unknown key, 41-char slug) | **verified live** [23] to [33] |
| Tenant `403` for a support agent (`PUT` and `GET`) and `401` with no token | **verified live** [37] [38] [39] [40] |
| Stale stored slugs: `GET`, unrelated save `200`, changed child `422`, heal | **verified live** [41] [42] [43] [44] |
| Directory: located listed tenant, private tenant with null location | **verified live** [45] |
| Personal businesses with the four flat fields | **verified live** [46] [47] |
| Customer `GET` default (`unset`) | **verified live** [48] |
| Customer places (region, region and city, country only replaces), `source` default `user` and `hint` | **verified live** [50] [51] [52] [53] |
| Customer Anywhere, `GET` after, place after Anywhere | **verified live** [54] [55] [56] |
| Switch only, on `unset` and on `place`; empty body no-op; lowercase | **verified live** [49] [57] [58] [70] [72] |
| Switch strictness (`null` and `"yes"` are `422` `bool_type`) | **verified live** [68] [69] (other loose values **not captured**) |
| Customer `422`s (extra `country_name`, unknown country/region, no country, region on GB, city issues, `NGA`, bad source, unknown top-level key, 41-char slug) | **verified live** [59] to [67] [71] [74] |
| Stale customer region: slug kept, `region_name: null` | **verified live** [73] |
| Customer `401`: no token on `GET` [76] and `PUT` [77]; tenant-admin token on `GET` only [75] | **verified live** [75] [76] [77] (a tenant-admin token on `PUT` was **not captured**) |
| Rate limit: first 10 `PUT`s `200`, 11th `429` with `Retry-After: 60` and the object body; `GET` still `200` | **verified live** [78] [79] (real Redis) |
| A `422` counts toward the 10 | **not verified live** (no dedicated capture; stated by the contract) |
| Concurrent `PUT`s beyond the 10th get `429` immediately (no queueing, no hang) | **not captured live**: from the code fix (`RedisRateLimiter.try_acquire`) and a real-Redis concurrency test only |
| Limiter fail-open when Redis is down | **not verified live** (Redis was healthy) |
| Customer cookie auth (`credentials: 'include'`) on `explore/preferences` from a browser | **not verified live** here; the script sent the cookie value as a Bearer header [48] to [79]; cookie auth is documented in `fe-integration-guide-customer-auth.md` |
| `source: "hint"` derived from a real browser time zone | **not verified live** (sent by hand, [53]) |
| Real company self-registration (email-verified password flow) | **not exercised** (tenant admin and support agent were seeded through the app's services; logins were the real `POST /api/v1/auth/login`) |
| B1 ranking semantics for a `null` reach / `local` in a country without regions | **not verified** (B1 does not exist yet) |
