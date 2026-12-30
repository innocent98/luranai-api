# FE integration guide: Site Builder core API (B1)

Backend branch `feature/site-builder-core`. Design: `docs/superpowers/specs/2026-12-18-site-builder-design.md`.
SOP: `docs/sop/site_builder_core.md`.

**Every request/response below was copied from a real call against the running app** (a throwaway Postgres migrated to head with `alembic upgrade head`, the API started with `python -m tests.fakes.live_stub api`, 58 captures in `docs/fe-integration-captures/site-builder-core/`, produced by `scripts/capture_site_builder.py`). Ids and timestamps are values from that throwaway database, not production data. Anything that could **not** be exercised live is marked **NOT LIVE** inline, with where its shape came from. The verification table at the end lists every claim.

**Added 2026-12-30:** the captures named `gaps-*.json` in `docs/fe-integration-captures/site-builder-core/` come from `tests/site_builder/capture_guide_gaps_a.py`: the real app (routing, auth, Postgres, Redis) driven in-process, with stand-ins only for the model, the QA worker and the job queue, and states marked **SEEDED** set straight in the database. One run shares a database transaction, so `created_at` and `updated_at` can be identical there. They also show fields added since the older captures: `plan_lapse` on the site object, `base_version_id` and `parts_hash` on a version.

## 1. What this is, in your terms

A tenant can own **websites** (the AI Site Builder). This guide covers the *container*: create a site, give it an address (slug), keep its **versions**, move the **draft** pointer, **restore** an older version, **publish** and **unpublish**, read the plan meter, and what a staff suspension looks like (section 4.11). Generating a site (B2), editing it (B3), domains, abuse reports and the content export have their own guides (section 9). A new site is empty (`draft_version_id: null`) until a generation or the chat builder writes a version.

The whole API ships **dark**: with `SITE_BUILDER_ENABLED=false` (the default) the routes here answer `503 site_builder_disabled`, even before authentication (section 7). The content export is the exception: it keeps working (content-export guide).

## 2. Conventions

* Base path `/api/v1/sites`. Auth: `Authorization: Bearer <tenant JWT>` (the same token as the rest of the dashboard).
* **Reads** (`GET`) work for any staff role (admin, support agent, viewer). **Writes** (`POST`, `PATCH`, `DELETE`) need a **tenant admin**.
* Success bodies are wrapped: `{"data": ...}` (lists add `"meta"` when paged). `DELETE` answers `204` with no body.
* **Two error shapes, handle both.**
  * Builder errors are flat: `{"code": "...", "message": "...", ...extra}`. Switch on `code`, never on `message`.
  * Framework errors keep the dashboard-wide shape `{"detail": ...}`: `401` (no/invalid token), `403` role errors, and `422` for malformed input (wrong type, unknown field, bad UUID).
* A site that belongs to **another tenant answers exactly like a missing one**: `404 site_not_found`. Never branch on "exists but not yours"; there is no such answer.
* Timestamps are ISO-8601 with an offset. **They are not all in the same offset** (`created_at` came back as `+01:00`, `resets_at` as `+00:00`): parse them as instants, do not string-compare.

## 3. The site object

Every site endpoint returns this object (inside `data`). Fields, as captured:

*Capture `25-get-site-with-draft.json`*

```
GET /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051

HTTP 200
{
  "data": {
    "id": "09d2686f-2b07-497d-b3c4-9b0788746051",
    "name": "Mama Nkechi's Kitchen",
    "slug": "mama-nkechis-kitchen",
    "status": "draft",
    "blueprint": "restaurant",
    "draft_version_id": "6675cde8-3ae2-4564-ad21-e860501b4896",
    "draft_version_no": 2,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-18T19:01:10.013782+01:00",
    "updated_at": "2026-12-18T19:01:10.197940+01:00"
  }
}
```

| Field | Meaning |
|---|---|
| `status` | `draft`, `published` or `suspended`. `suspended` is set by Luran staff (abuse) through the staff endpoints in section 4.11; a tenant cannot set or lift it. |
| `draft_version_id` / `draft_version_no` | The version the editor works on. `null` until a version exists. |
| `published_version_id` / `published_version_no` | The version visitors see. `null` unless `status` is `published`. |
| `has_unpublished_changes` | `true` only when the site is published **and** the draft differs from what is live. Use it for the "Publish changes" button. |
| `public_url` | `https://<slug>.<sites domain>` while published; `null` otherwise, **and `null` if the platform has no sites domain configured yet** (`SITES_BASE_DOMAIN`). The captures ran with `sites.example.test`. |
| `blueprint` | The industry template that generated the site; `null` if none chosen. |
| `plan_lapse` | `null`, except on a **published** site whose tenant lost the right to publish: `{since, offline_at, offline}`. Warn the owner that the site goes offline at `offline_at`. Older captures in this guide predate the field. |
| `suspended_at` / `suspended_reason` | Set while `status` is `suspended`, `null` otherwise. |

*Capture `gaps-37-current-site-plan-lapsed.json`. SEEDED: the plan was cancelled and the lapse dated two days ago in the database.*

```
GET /api/v1/sites/05dac342-585d-4c31-bba5-cbf5659af767

HTTP 200
{
  "data": {
    "id": "05dac342-585d-4c31-bba5-cbf5659af767",
    "name": "Shape Check Kitchen",
    "slug": "shape-check-kitchen",
    "status": "published",
    "blueprint": "restaurant",
    "draft_version_id": "3ef3941e-9b02-4e97-892d-cbabd846e4e9",
    "draft_version_no": 1,
    "published_version_id": "3ef3941e-9b02-4e97-892d-cbabd846e4e9",
    "published_version_no": 1,
    "has_unpublished_changes": false,
    "public_url": "https://shape-check-kitchen.sites.example.test",
    "published_at": "2026-12-30T12:47:12.929377+01:00",
    "plan_lapse": {
      "since": "2026-12-28T12:47:12.946962+01:00",
      "offline_at": "2027-01-11T12:47:12.946962+01:00",
      "offline": false
    },
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-30T12:47:12.426428+01:00",
    "updated_at": "2026-12-30T12:47:12.426428+01:00"
  }
}
```

Trap: `draft_version_*` and `published_version_*` are **flat on the site**, not nested objects. The version objects only appear under `/versions`.

## 4. Endpoints

### 4.1 Plan meter: `GET /sites/usage`

Use it to draw "1 of 3 sites", the generation counter, and to decide whether to show Publish or an upgrade prompt. **This is the only place the builder limits are reported.** The dashboard-wide `GET /tenant/entitlements` does **not** contain the site features (checked: it returns none of them), so do not look there.

*Capture `02-usage-professional.json`*

```
GET /api/v1/sites/usage

HTTP 200
{
  "data": {
    "tier": "professional",
    "sites": {
      "enabled": true,
      "limit": 3,
      "used": 0
    },
    "generations": {
      "enabled": true,
      "limit": 30,
      "used": 0
    },
    "edits": {
      "enabled": true,
      "limit": 1000,
      "used": 0
    },
    "can_publish": true,
    "can_use_custom_domain": true,
    "can_export": false,
    "resets_at": "2027-01-01T00:00:00+00:00"
  }
}
```

*Capture `03-usage-free.json`*

```
GET /api/v1/sites/usage

HTTP 200
{
  "data": {
    "tier": "free",
    "sites": {
      "enabled": true,
      "limit": 1,
      "used": 0
    },
    "generations": {
      "enabled": true,
      "limit": 3,
      "used": 0
    },
    "edits": {
      "enabled": true,
      "limit": 30,
      "used": 0
    },
    "can_publish": false,
    "can_use_custom_domain": false,
    "can_export": false,
    "resets_at": "2027-01-01T00:00:00+00:00"
  }
}
```

After one generation was recorded in the credits ledger (the script wrote it with the same functions the generator will use; the generator itself arrives in B2):

*Capture `47-usage-after-one-generation.json`*

```
HTTP 200
{
  "data": {
    "tier": "professional",
    "sites": {
      "enabled": true,
      "limit": 3,
      "used": 3
    },
    "generations": {
      "enabled": true,
      "limit": 30,
      "used": 1
    },
    "edits": {
      "enabled": true,
      "limit": 1000,
      "used": 0
    },
    "can_publish": true,
    "can_use_custom_domain": true,
    "can_export": false,
    "resets_at": "2027-01-01T00:00:00+00:00"
  }
}
```

* `limit: null` means **unlimited** (Enterprise). Never render it as 0.
* `used` for `generations`/`edits` counts jobs created this UTC month that are queued, running or succeeded; **failed and cancelled jobs are free**. `resets_at` is the start of next month (UTC).
* `can_publish`, `can_use_custom_domain`, `can_export` are plain booleans for gating buttons. `can_export` is `false` on every plan for now.

### 4.2 List and read

*Capture `04-list-empty.json`*

```
GET /api/v1/sites

HTTP 200
{
  "data": []
}
```

*Capture `21-list-sites.json`*

```
GET /api/v1/sites

HTTP 200
{
  "data": [
    {
      "id": "09d2686f-2b07-497d-b3c4-9b0788746051",
      "name": "Mama Nkechi's Kitchen",
      "slug": "mama-nkechis-kitchen",
      "status": "draft",
      "blueprint": "restaurant",
      "draft_version_id": null,
      "draft_version_no": null,
      "published_version_id": null,
      "published_version_no": null,
      "has_unpublished_changes": false,
      "public_url": null,
      "published_at": null,
      "suspended_at": null,
      "suspended_reason": null,
      "created_at": "2026-12-18T19:01:10.013782+01:00",
      "updated_at": "2026-12-18T19:01:10.013782+01:00"
    }
  ]
}
```

(The capture's list is cut to its first row here; the live response lists every site of the tenant, oldest first.)

`GET /sites?status=draft|published|suspended` filters; anything else is a `422` in the framework shape:

*Capture `22-list-filtered.json`*

```
GET /api/v1/sites?status=published

HTTP 200
{
  "data": []
}
```

Single site: `GET /sites/{site_id}` returns the site object (section 3). A malformed id is the framework 422, an unknown or foreign id is the flat 404:

*Capture `49-get-deleted.json`*

```
GET /api/v1/sites/35f4b021-d399-4d42-8d50-4b8653dd12b7

HTTP 404
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

*Capture `46-malformed-id.json`*

```
HTTP 422
{
  "detail": [
    {
      "type": "uuid_parsing",
      "loc": [
        "path",
        "site_id"
      ],
      "msg": "Input should be a valid UUID, invalid character: found `n` at 0",
      "input": "not-a-uuid",
      "ctx": {
        "error": "invalid character: found `n` at 0"
      }
    }
  ]
}
```


### 4.3 Create: `POST /sites` (tenant admin)

Body: `name` (1 to 120 characters, required), optional `slug`, optional `blueprint`. **Unknown fields are rejected** (`422`, framework shape), so do not send `tenant_id` or extra keys.

Without a `slug` one is derived from the name:

*Capture `08-create-derived-slug.json`*

```
POST /api/v1/sites
{"name": "Mama Nkechi's Kitchen", "blueprint": "restaurant"}

HTTP 201
{
  "data": {
    "id": "09d2686f-2b07-497d-b3c4-9b0788746051",
    "name": "Mama Nkechi's Kitchen",
    "slug": "mama-nkechis-kitchen",
    "status": "draft",
    "blueprint": "restaurant",
    "draft_version_id": null,
    "draft_version_no": null,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-18T19:01:10.013782+01:00",
    "updated_at": "2026-12-18T19:01:10.013782+01:00"
  }
}
```

With a wanted address:

*Capture `10-create-wanted-slug.json`*

```
POST /api/v1/sites
{"name": "Fresh Cuts", "slug": "fresh-cuts"}

HTTP 201
{
  "data": {
    "id": "35f4b021-d399-4d42-8d50-4b8653dd12b7",
    "name": "Fresh Cuts",
    "slug": "fresh-cuts",
    "status": "draft",
    "blueprint": null,
    "draft_version_id": null,
    "draft_version_no": null,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-18T19:01:10.038623+01:00",
    "updated_at": "2026-12-18T19:01:10.038623+01:00"
  }
}
```

Errors:

*Capture `11-create-slug-reserved.json`*

```
POST /api/v1/sites
{"name": "x", "slug": "admin"}

HTTP 409
{
  "code": "slug_taken",
  "message": "That address is not available.",
  "suggestions": [
    "admin-site",
    "admin-site-2",
    "admin-site-3"
  ]
}
```

*Capture `12-create-slug-taken.json`*

```
POST /api/v1/sites
{"name": "x", "slug": "fresh-cuts"}

HTTP 409
{
  "code": "slug_taken",
  "message": "That address is not available.",
  "suggestions": [
    "fresh-cuts-2",
    "fresh-cuts-3",
    "fresh-cuts-4"
  ]
}
```

*Capture `13-create-unknown-blueprint.json`*

```
POST /api/v1/sites
{"name": "x", "blueprint": "pizza"}

HTTP 422
{
  "code": "blueprint_invalid",
  "message": "Unknown blueprint.",
  "allowed": [
    "retail_store",
    "restaurant",
    "salon_services",
    "professional_services",
    "education_training",
    "real_estate_agency"
  ]
}
```

*Capture `14-create-empty-name.json`*

```
POST /api/v1/sites
{"name": " "}

HTTP 422
{
  "code": "name_invalid",
  "message": "A site name must be 1 to 120 characters."
}
```

*Capture `15-create-extra-field.json`*

```
POST /api/v1/sites
{"name": "x", "tenant_id": "ace481c5-4b16-4008-8bdc-e428c3ded7a6"}

HTTP 422
{
  "detail": [
    {
      "type": "extra_forbidden",
      "loc": [
        "body",
        "tenant_id"
      ],
      "msg": "Extra inputs are not permitted",
      "input": "ace481c5-4b16-4008-8bdc-e428c3ded7a6"
    }
  ]
}
```

*Capture `17-create-over-limit.json`*

```
POST /api/v1/sites
{"name": "Fourth Site"}

HTTP 403
{
  "code": "site_limit_reached",
  "message": "You have reached the number of websites your plan includes.",
  "limit": 3,
  "used": 3
}
```

* `slug_invalid` (`422`) carries `reason`: `too_short` (under 3), `too_long` (over 40) or `invalid_characters` (anything but lower-case letters, digits and single hyphens, no leading/trailing hyphen). A reserved word (system names, protected brand words) is NOT `slug_invalid`: it answers `409 slug_taken` (a brand word adds `brand_word` and `message`, see the abuse-gates guide). Captures `gaps-01` to `gaps-05`.
* `slug_taken` carries `suggestions`, up to three free alternatives. The answer reveals nothing about who holds the address. **Naming an address is rate limited** like the probe: a `POST` or `PATCH` that sends `slug` takes one slot of the same 30-a-minute per-user budget and gets `429` `rate_limited` (with `Retry-After`) when it is spent; a request without `slug` costs nothing.
* `site_limit_reached` carries `limit` and `used`; show the upgrade path. The same error is what a Free tenant gets for a second site (`39-free-create-second.json`).
* The allowed blueprints are in `blueprint_invalid.allowed`. **Do not hard-code the list**: read it from that error, or ask the backend team; it can grow.

*Capture `gaps-01-create-slug-too-short.json`.*

```
POST /api/v1/sites
{"name": "x", "slug": "ab"}

HTTP 422
{
  "code": "slug_invalid",
  "message": "A site address needs at least 3 characters.",
  "reason": "too_short"
}
```

*Capture `gaps-02-create-slug-too-long.json`.*

```
POST /api/v1/sites
{"name": "x", "slug": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}

HTTP 422
{
  "code": "slug_invalid",
  "message": "A site address can have at most 40 characters.",
  "reason": "too_long"
}
```

*Capture `gaps-03-create-slug-invalid-characters.json`.*

```
POST /api/v1/sites
{"name": "x", "slug": "Bad_Slug!"}

HTTP 422
{
  "code": "slug_invalid",
  "message": "Use lower-case letters, numbers and single hyphens only, starting and ending with a letter or number.",
  "reason": "invalid_characters"
}
```

### 4.4 Slug check: `GET /sites/slug-check?slug=...`

For the live "is this address free?" field. The input is trimmed and lower-cased, and the normalised value is echoed back.

*Capture `05-slug-check-available.json`*

```
GET /api/v1/sites/slug-check?slug=Fresh-Cuts

HTTP 200
{
  "data": {
    "slug": "fresh-cuts",
    "available": true,
    "reason": null
  }
}
```

*Capture `06-slug-check-reserved.json`*

```
GET /api/v1/sites/slug-check?slug=admin

HTTP 200
{
  "data": {
    "slug": "admin",
    "available": false,
    "reason": "unavailable",
    "suggestions": [
      "admin-site",
      "admin-site-2",
      "admin-site-3"
    ]
  }
}
```

*Capture `09-slug-check-taken.json`*

```
GET /api/v1/sites/slug-check?slug=mama-nkechis-kitchen

HTTP 200
{
  "data": {
    "slug": "mama-nkechis-kitchen",
    "available": false,
    "reason": "unavailable",
    "suggestions": [
      "mama-nkechis-kitchen-2",
      "mama-nkechis-kitchen-3",
      "mama-nkechis-kitchen-4"
    ]
  }
}
```

*Capture `07-slug-check-invalid.json`*

```
GET /api/v1/sites/slug-check?slug=-bad--slug

HTTP 200
{
  "data": {
    "slug": "-bad--slug",
    "available": false,
    "reason": "invalid_characters",
    "suggestions": [
      "bad-slug",
      "bad-slug-2",
      "bad-slug-3"
    ]
  }
}
```

`reason` is `null`, `unavailable`, `too_short`, `too_long` or `invalid_characters` (`too_short`: capture `gaps-04`, `too_long`: `gaps-05`; both still answer `200` with `suggestions`). **`unavailable` deliberately covers three cases the FE must not try to tell apart**: the address is in use by a site (yours or anyone's, draft or published), it is a reserved or blocked word, or it is held back after a deleted site. The probe never reveals which, or who holds it. `suggestions` is only present when `available` is `false`. **Debounce it (300 ms) and expect a rate limit**: 30 checks per minute per user; the 31st gets `429` `rate_limited` with a `Retry-After` header (capture below). Keep the last answer on screen and stop probing until `retry_after_seconds` has passed.

*Capture `54-slug-check-rate-limited.json`*

```
GET /api/v1/sites/slug-check?slug=probe-31

HTTP 429
{
  "code": "rate_limited",
  "message": "Too many address checks. Try again in a minute.",
  "retry_after_seconds": 60
}
```


### 4.5 Rename or change the address: `PATCH /sites/{site_id}` (tenant admin)

Body: `name` and/or `slug`. The answer today is the site object **plus an `address` object** (`slug`, `url`, `live`, `aliases`, `alias_days`, `changes_per_day`, `changes_used_24h`; see the address-rename guide); capture `23` predates it.

*Capture `23-patch-name-and-slug.json`*

```
PATCH /api/v1/sites/35f4b021-d399-4d42-8d50-4b8653dd12b7
{"name": "Fresh Cuts Barbers", "slug": "fresh-cuts-barbers"}

HTTP 200
{
  "data": {
    "id": "35f4b021-d399-4d42-8d50-4b8653dd12b7",
    "name": "Fresh Cuts Barbers",
    "slug": "fresh-cuts-barbers",
    "status": "draft",
    "blueprint": null,
    "draft_version_id": null,
    "draft_version_no": null,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-18T19:01:10.038623+01:00",
    "updated_at": "2026-12-18T19:01:10.170330+01:00"
  }
}
```

**SUPERSEDED 2026-12-25: a published address can now be changed and `slug_locked` is gone; see `fe-integration-guide-site-address-rename.md`.** Before that change, once a site had been published even once its address was locked (links, search results and QR codes depend on it), even after unpublishing:

*Capture `34-patch-slug-locked.json`*

```
PATCH /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051
{"slug": "other-name"}

HTTP 409
{
  "code": "slug_locked",
  "message": "The address of a site that has been published cannot change."
}
```

(Superseded: show the address field editable at all times.)

### 4.6 Versions

Each site keeps an immutable history. A version is never edited; new work creates a new one. The list is **newest first** and **omits `spec`** to stay light; only the single-version read returns the spec.

*Capture `26-versions-page.json`*

```
GET /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051/versions?limit=1

HTTP 200
{
  "data": [
    {
      "id": "6675cde8-3ae2-4564-ad21-e860501b4896",
      "version_no": 2,
      "author_type": "ai",
      "author_user_id": null,
      "source": "generate",
      "parent_version_id": "1670bf88-4a26-4bc0-a530-89ac1dc19f47",
      "note": null,
      "summary": "Generated Kitchen v2",
      "schema_version": 1,
      "spec_bytes": 173,
      "is_draft": true,
      "is_published": false,
      "created_at": "2026-12-18T19:01:10.197940+01:00"
    }
  ],
  "meta": {
    "next_before": 2
  }
}
```

Paging uses `before` (a `version_no`); the next page is the response's `meta.next_before`, which is `null` on the last page:

*Capture `27-versions-page-2.json`*

```
GET /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051/versions?limit=1&before=2

HTTP 200
{
  "data": [
    {
      "id": "1670bf88-4a26-4bc0-a530-89ac1dc19f47",
      "version_no": 1,
      "author_type": "ai",
      "author_user_id": null,
      "source": "generate",
      "parent_version_id": null,
      "note": null,
      "summary": "Generated Kitchen v1",
      "schema_version": 1,
      "spec_bytes": 173,
      "is_draft": false,
      "is_published": false,
      "created_at": "2026-12-18T19:01:10.191664+01:00"
    }
  ],
  "meta": {
    "next_before": null
  }
}
```

Single version, with the spec (the platform stamps `spec.slug` with the site's address, whatever the writer sent):

*Capture `28-version-full.json`*

```
GET /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051/versions/1670bf88-4a26-4bc0-a530-89ac1dc19f47

HTTP 200
{
  "data": {
    "id": "1670bf88-4a26-4bc0-a530-89ac1dc19f47",
    "version_no": 1,
    "author_type": "ai",
    "author_user_id": null,
    "source": "generate",
    "parent_version_id": null,
    "note": null,
    "summary": "Generated Kitchen v1",
    "schema_version": 1,
    "spec_bytes": 173,
    "is_draft": false,
    "is_published": false,
    "created_at": "2026-12-18T19:01:10.191664+01:00",
    "spec": {
      "meta": {
        "name": "Kitchen v1",
        "locale": "en",
        "currency": "NGN"
      },
      "slug": "mama-nkechis-kitchen",
      "pages": [
        {
          "id": "home",
          "slug": "",
          "title": "Home",
          "sections": []
        }
      ],
      "schema_version": 1
    }
  }
}
```

* `author_type`: `ai`, `user` or `system`. `source`: `generate`, `edit`, `direct`, `restore` or `import`. `generate` (B2), `edit` and `direct` (B3) and `restore` occur today; `system` / `direct` is also what publish writes when the address changed (section 4.8); `import` has no writer yet (**NOT LIVE**, value from the database CHECK constraint). A version object today also carries `base_version_id` and `parts_hash`, and the single-version read carries `bundle` beside `spec` (all `null` for the sites in this guide; used by chat-built sites, see the site-chat guide).
* `note` is a short human note ("Restored from version 1"); `summary` is what the AI or editor says it changed.
* `is_draft` / `is_published` mark the heads in the list.
* **Retention:** a site keeps its newest **100** versions; older ones are deleted, except the current draft and the published one. A deleted version answers `404 version_not_found`, so do not promise an unlimited history and drop a stale entry from the list. Captured with the cap lowered from 100 to 3:

*Capture `gaps-30-version-pruned.json`. Version 1 after five versions were written with the cap at 3 (`gaps-29` lists what remains).*

```
GET /api/v1/sites/2c51284d-2357-4bf8-aae9-0ada8c046d73/versions/5d6d20d7-38c4-4430-bb66-eddc3d82a1ea

HTTP 404
{
  "code": "version_not_found",
  "message": "Version not found"
}
```

* Another tenant's version is `404 site_not_found` (the site is checked first); a version id from another site of your own tenant is `404 version_not_found`.

### 4.7 Restore: `POST /sites/{site_id}/restore` (tenant admin)

Body `{"version_id": "<uuid>"}`. Restoring does **not** rewind history: it writes a **new** version that copies the old spec and makes it the draft. The published site is untouched until the next publish.

*Capture `29-restore-v1.json`*

```
POST /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051/restore
{"version_id": "1670bf88-4a26-4bc0-a530-89ac1dc19f47"}

HTTP 201
{
  "data": {
    "version": {
      "id": "ecdae143-0404-490a-8a7f-4795cc514441",
      "version_no": 3,
      "author_type": "user",
      "author_user_id": "c5337ca3-4f31-416f-8b75-ccd6b0963b4e",
      "source": "restore",
      "parent_version_id": "6675cde8-3ae2-4564-ad21-e860501b4896",
      "note": "Restored from version 1",
      "summary": null,
      "schema_version": 1,
      "spec_bytes": 173,
      "is_draft": true,
      "is_published": false,
      "created_at": "2026-12-18T19:01:10.246018+01:00"
    },
    "site": {
      "id": "09d2686f-2b07-497d-b3c4-9b0788746051",
      "name": "Mama Nkechi's Kitchen",
      "slug": "mama-nkechis-kitchen",
      "status": "draft",
      "blueprint": "restaurant",
      "draft_version_id": "ecdae143-0404-490a-8a7f-4795cc514441",
      "draft_version_no": 3,
      "published_version_id": null,
      "published_version_no": null,
      "has_unpublished_changes": false,
      "public_url": null,
      "published_at": null,
      "suspended_at": null,
      "suspended_reason": null,
      "created_at": "2026-12-18T19:01:10.013782+01:00",
      "updated_at": "2026-12-18T19:01:10.246018+01:00"
    }
  }
}
```

Restoring the version that already is the draft is refused:

*Capture `30-restore-current.json`*

```
POST /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051/restore
{"version_id": "ecdae143-0404-490a-8a7f-4795cc514441"}

HTTP 409
{
  "code": "already_current",
  "message": "That version is already the current draft."
}
```


### 4.8 Publish and unpublish (tenant admin)

`POST /sites/{site_id}/publish` points the live site at the current draft. It is atomic and idempotent (publishing the same draft twice is a harmless `200`).

**Added in B2 (live capture in `docs/fe-integration-captures/site-builder-generation/33-publish-rate-limited.json`, see the generation guide section 5):** publishing is limited to 20 requests a minute per user. The 21st answers `429 {"code": "rate_limited", "message": "Too many publish requests. Try again in a minute.", "retry_after_seconds": 60}` with a `Retry-After` header. Publish also re-validates the spec against the current contract and answers `422 invalid_spec` with an `errors` list if it no longer passes.

*Capture `gaps-25-publish-invalid-spec.json`. SEEDED: a draft that does not pass today's rules was written straight to the database.*

```
POST /api/v1/sites/90c4689a-33ca-4e2e-a207-95b6cd6eaf99/publish

HTTP 422
{
  "code": "invalid_spec",
  "message": "The site content is not valid.",
  "errors": [
    {
      "code": "invalid_email",
      "path": "contact.email",
      "message": "not a valid email address"
    }
  ]
}
```

The publish answer also has a `quality_check` object **beside** `data` (see the site-chat and abuse-gates guides); captures `31` and `32` predate it:

*Capture `gaps-34-current-publish.json`. Today's publish answer with the quality check off.*

```
POST /api/v1/sites/05dac342-585d-4c31-bba5-cbf5659af767/publish

HTTP 200
{
  "data": {
    "id": "05dac342-585d-4c31-bba5-cbf5659af767",
    "name": "Shape Check Kitchen",
    "slug": "shape-check-kitchen",
    "status": "published",
    "blueprint": "restaurant",
    "draft_version_id": "3ef3941e-9b02-4e97-892d-cbabd846e4e9",
    "draft_version_no": 1,
    "published_version_id": "3ef3941e-9b02-4e97-892d-cbabd846e4e9",
    "published_version_no": 1,
    "has_unpublished_changes": false,
    "public_url": "https://shape-check-kitchen.sites.example.test",
    "published_at": "2026-12-30T12:47:12.929377+01:00",
    "plan_lapse": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-30T12:47:12.426428+01:00",
    "updated_at": "2026-12-30T12:47:12.426428+01:00"
  },
  "quality_check": {
    "status": "not_run",
    "errors": 0,
    "warnings": 0,
    "findings": [],
    "not_verified": []
  }
}
```

*Capture `31-publish-ok.json`*

```
POST /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051/publish

HTTP 200
{
  "data": {
    "id": "09d2686f-2b07-497d-b3c4-9b0788746051",
    "name": "Mama Nkechi's Kitchen",
    "slug": "mama-nkechis-kitchen",
    "status": "published",
    "blueprint": "restaurant",
    "draft_version_id": "ecdae143-0404-490a-8a7f-4795cc514441",
    "draft_version_no": 3,
    "published_version_id": "ecdae143-0404-490a-8a7f-4795cc514441",
    "published_version_no": 3,
    "has_unpublished_changes": false,
    "public_url": "https://mama-nkechis-kitchen.sites.example.test",
    "published_at": "2026-12-18T19:01:10.270013+01:00",
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-18T19:01:10.013782+01:00",
    "updated_at": "2026-12-18T19:01:10.266823+01:00"
  }
}
```

*Capture `32-publish-again.json`*

```
HTTP 200
{
  "data": {
    "id": "09d2686f-2b07-497d-b3c4-9b0788746051",
    "name": "Mama Nkechi's Kitchen",
    "slug": "mama-nkechis-kitchen",
    "status": "published",
    "blueprint": "restaurant",
    "draft_version_id": "ecdae143-0404-490a-8a7f-4795cc514441",
    "draft_version_no": 3,
    "published_version_id": "ecdae143-0404-490a-8a7f-4795cc514441",
    "published_version_no": 3,
    "has_unpublished_changes": false,
    "public_url": "https://mama-nkechis-kitchen.sites.example.test",
    "published_at": "2026-12-18T19:01:10.270013+01:00",
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-18T19:01:10.013782+01:00",
    "updated_at": "2026-12-18T19:01:10.266823+01:00"
  }
}
```

After a further draft version is written, the site is still published but flagged:

*Capture `33-get-published-with-changes.json`*

```
GET /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051

HTTP 200
{
  "data": {
    "id": "09d2686f-2b07-497d-b3c4-9b0788746051",
    "name": "Mama Nkechi's Kitchen",
    "slug": "mama-nkechis-kitchen",
    "status": "published",
    "blueprint": "restaurant",
    "draft_version_id": "aee1b2d0-e30f-4c64-bcea-fcca5bf58b67",
    "draft_version_no": 4,
    "published_version_id": "ecdae143-0404-490a-8a7f-4795cc514441",
    "published_version_no": 3,
    "has_unpublished_changes": true,
    "public_url": "https://mama-nkechis-kitchen.sites.example.test",
    "published_at": "2026-12-18T19:01:10.270013+01:00",
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-18T19:01:10.013782+01:00",
    "updated_at": "2026-12-18T19:01:10.282997+01:00"
  }
}
```

Refusals:

*Capture `24-publish-no-draft.json`*

```
POST /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051/publish

HTTP 409
{
  "code": "no_draft_version",
  "message": "There is nothing to publish yet."
}
```

*Capture `40-free-publish.json`*

```
POST /api/v1/sites/7d302778-5f33-4d9a-9d17-fe9b9d9ce01a/publish

HTTP 403
{
  "code": "feature_not_in_plan",
  "feature": "site_publish",
  "min_tier": "lite",
  "message": "Your plan does not include publishing a website. Upgrade to Lite to use it."
}
```

* `feature_not_in_plan` is the **dashboard-wide** gate body (same as every other plan gate): flat, with `feature`, `min_tier` and `message`. Free and Trial can build and preview one draft but **cannot publish**; send them to the upgrade page for `min_tier`.
* A suspended site cannot be published:

*Capture `gaps-15-suspended-publish.json`. The owner, after staff suspended the site (section 4.11).*

```
POST /api/v1/sites/7543e443-573a-407c-ae81-6ece21085a14/publish

HTTP 403
{
  "code": "site_suspended",
  "message": "This site is suspended and cannot be published."
}
```

* If the address was changed after the draft was written, publish first writes one extra **system** version carrying the new address and publishes that (so the version number can jump by one; the original stays in history):

*Capture `gaps-28-versions-after-address-change.json`. Version 1 was written, the address changed, then the site was published.*

```
GET /api/v1/sites/8efe2f4b-3243-4d60-9c73-aef41497a931/versions

HTTP 200
{
  "data": [
    {
      "id": "cfa308a6-3415-4b4e-ad8d-3f645138085c",
      "version_no": 2,
      "author_type": "system",
      "author_user_id": null,
      "source": "direct",
      "parent_version_id": "a0f473c0-f21f-467b-a8e9-15e26d5b53c4",
      "note": "Address updated before publishing",
      "summary": null,
      "schema_version": 1,
      "spec_bytes": 2635,
      "base_version_id": null,
      "parts_hash": null,
      "is_draft": true,
      "is_published": true,
      "created_at": "2026-12-30T12:47:10.525414+01:00"
    },
    {
      "id": "a0f473c0-f21f-467b-a8e9-15e26d5b53c4",
      "version_no": 1,
      "author_type": "ai",
      "author_user_id": null,
      "source": "generate",
      "parent_version_id": null,
      "note": null,
      "summary": null,
      "schema_version": 1,
      "spec_bytes": 2627,
      "base_version_id": null,
      "parts_hash": null,
      "is_draft": false,
      "is_published": false,
      "created_at": "2026-12-30T12:47:10.525414+01:00"
    }
  ],
  "meta": {
    "next_before": null
  }
}
```


`POST /sites/{site_id}/unpublish` takes the site down (`status` back to `draft`, `published_version_id` `null`, the draft is kept):

*Capture `36-unpublish.json`*

```
POST /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051/unpublish

HTTP 200
{
  "data": {
    "id": "09d2686f-2b07-497d-b3c4-9b0788746051",
    "name": "Mama Nkechi's Kitchen",
    "slug": "mama-nkechis-kitchen",
    "status": "draft",
    "blueprint": "restaurant",
    "draft_version_id": "aee1b2d0-e30f-4c64-bcea-fcca5bf58b67",
    "draft_version_no": 4,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": "2026-12-18T19:01:10.270013+01:00",
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-18T19:01:10.013782+01:00",
    "updated_at": "2026-12-18T19:01:10.315248+01:00"
  }
}
```

*Capture `37-unpublish-again.json`*

```
POST /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051/unpublish

HTTP 409
{
  "code": "not_published",
  "message": "This site is not published."
}
```


### 4.9 Delete: `DELETE /sites/{site_id}` (tenant admin)

`204` with no body when it works. Three states are refused with `409`: a published site (unpublish it first), a suspended site, and a site with an order that holds money (below).

**A site with orders: `site_has_orders`.** Deleting a site would delete its orders, so the delete is refused while any **live-mode** order holds money or may still do so:

| Order | Blocks the delete |
|---|---|
| `paid`, `mismatch`, or `failed` with `status_note` `reversed` | always |
| `pending`, still being checked | until it settles |
| `expired`; `failed` with `status_note` `failed` (declined); `pending` with `status_note` `key_changed` or `keys_removed` | for 7 days after it was last checked |
| `failed` with `status_note` `init_failed` or `key_rejected`; any test-mode order | never |

Nothing on the site object or the response says which case applies, so handle the code. **Do not tell the owner to try again:** a paid order blocks for good. An abandoned or declined checkout does stop blocking, about a week later (the 7 days restart if the buyer comes back to the return page).

*Capture `../site-delete-orders/01-delete-with-paid-order.json`*

```
DELETE /api/v1/sites/d33e841e-45d2-48c6-9f32-5ffe6e3dee7d

HTTP 409
{
  "code": "site_has_orders",
  "message": "This site has orders with a payment made, in progress or recently attempted, so it cannot be deleted. You can keep it unpublished."
}
```

*Capture `../site-delete-orders/04-delete-with-recent-expired-order.json` (the only order expired unpaid 2 days ago)*

```
DELETE /api/v1/sites/07826aca-0c48-4145-9daf-7f075d655396

HTTP 409
{
  "code": "site_has_orders",
  "message": "This site has orders with a payment made, in progress or recently attempted, so it cannot be deleted. You can keep it unpublished."
}
```

After a delete the versions are removed and the site no longer counts against the plan limit. **The address is retired, not freed.** A site that was ever published keeps its address reserved **permanently** (old links and QR codes outlive the site); one that was never published keeps it for **30 days**. In both cases only the tenant that held it can claim it again; everyone else gets `slug_taken` on create and `unavailable` on the probe, and it is left out of `suggestions` (live captures below, including the 30-day expiry and the permanent hold, with dates set back in the database). An address that had abuse reports is held even from its former owner (abuse-gates guide). Uploaded images are removed from storage after the delete commits; a storage failure never fails the delete (it is queued and retried). Deleting is permanent: confirm in the UI.

*Capture `50-delete-published-then-unpublished.json`*

```
DELETE /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051

HTTP 204
null
```

*Capture `51-slug-check-held-other-tenant.json`*

```
GET /api/v1/sites/slug-check?slug=mama-nkechis-kitchen

HTTP 200
{
  "data": {
    "slug": "mama-nkechis-kitchen",
    "available": false,
    "reason": "unavailable",
    "suggestions": [
      "mama-nkechis-kitchen-2",
      "mama-nkechis-kitchen-3",
      "mama-nkechis-kitchen-4"
    ]
  }
}
```

*Capture `52-create-slug-held-other-tenant.json`*

```
POST /api/v1/sites
{"name": "Squatter", "slug": "mama-nkechis-kitchen"}

HTTP 409
{
  "code": "slug_taken",
  "message": "That address is not available.",
  "suggestions": [
    "mama-nkechis-kitchen-2",
    "mama-nkechis-kitchen-3",
    "mama-nkechis-kitchen-4"
  ]
}
```

*Capture `53-slug-check-held-former-tenant.json`*

```
GET /api/v1/sites/slug-check?slug=mama-nkechis-kitchen

HTTP 200
{
  "data": {
    "slug": "mama-nkechis-kitchen",
    "available": true,
    "reason": null
  }
}
```


*Capture `gaps-31-never-published-held.json`. Another tenant, inside the 30 days of a never-published address.*

```
GET /api/v1/sites/slug-check?slug=never-live-shop

HTTP 200
{
  "data": {
    "slug": "never-live-shop",
    "available": false,
    "reason": "unavailable",
    "suggestions": [
      "never-live-shop-2",
      "never-live-shop-3",
      "never-live-shop-4"
    ]
  }
}
```

*Capture `gaps-32-never-published-free-after-30-days.json`. The same check once the hold has expired (expiry set back in the database).*

```
GET /api/v1/sites/slug-check?slug=never-live-shop

HTTP 200
{
  "data": {
    "slug": "never-live-shop",
    "available": true,
    "reason": null
  }
}
```

*Capture `gaps-33-published-address-held-after-ten-years.json`. An address that was once published, ten years after deletion (date set back in the database).*

```
GET /api/v1/sites/slug-check?slug=once-live-shop

HTTP 200
{
  "data": {
    "slug": "once-live-shop",
    "available": false,
    "reason": "unavailable",
    "suggestions": [
      "once-live-shop-2",
      "once-live-shop-3",
      "once-live-shop-4"
    ]
  }
}
```

### 4.10 Platform staff only: `GET /platform/site-builder/costs`

For the admin dashboard, not tenants. Model spend per tenant for the current UTC month, biggest first; failed jobs are included (they still cost us). A tenant token is refused:

*Capture `55-platform-costs-tenant-token.json`*

```
GET /api/v1/platform/site-builder/costs

HTTP 401
{
  "detail": "Could not validate credentials"
}
```

*Capture `56-platform-costs.json`*

```
GET /api/v1/platform/site-builder/costs

HTTP 200
{
  "data": [
    {
      "tenant_id": "b215337c-f343-4b96-af18-a5c7c301bee4",
      "cost_usd": 0.0034,
      "jobs": 1,
      "failed_jobs": 0
    }
  ],
  "meta": {
    "month": "2026-12",
    "total_usd": 0.0034,
    "window": [
      "2026-12-01T00:00:00+00:00",
      "2027-01-01T00:00:00+00:00"
    ]
  }
}
```

(The one row comes from a ledger job the capture script wrote; there is no generator in B1.)

### 4.11 Staff suspension: `POST /platform/site-builder/sites/{site_id}/suspend` and `/unsuspend`

For the admin dashboard; **super admin only**. Body `{"reason": "<3 to 240 characters>"}` (written to the audit log; the owner sees it as `suspended_reason`). Unsuspending puts a site that was published straight back to `published`.

*Capture `gaps-11-suspend-ok.json`. Super admin.*

```
POST /api/v1/platform/site-builder/sites/7543e443-573a-407c-ae81-6ece21085a14/suspend
{"reason": "Phishing page reported"}

HTTP 200
{
  "data": {
    "id": "7543e443-573a-407c-ae81-6ece21085a14",
    "tenant_id": "023d2b6f-8eb5-4fa6-8c4f-101ac15bee23",
    "slug": "mama-nkechi-kitchen",
    "status": "suspended",
    "suspended_at": "2026-12-30T12:47:10.392958+01:00",
    "suspended_reason": "Phishing page reported"
  }
}
```

*Capture `gaps-12-suspend-again.json`.*

```
POST /api/v1/platform/site-builder/sites/7543e443-573a-407c-ae81-6ece21085a14/suspend
{"reason": "Phishing page reported"}

HTTP 409
{
  "code": "already_suspended",
  "message": "This site is already suspended."
}
```

*Capture `gaps-23-unsuspend-ok.json`.*

```
POST /api/v1/platform/site-builder/sites/7543e443-573a-407c-ae81-6ece21085a14/unsuspend
{"reason": "Cleared on review"}

HTTP 200
{
  "data": {
    "id": "7543e443-573a-407c-ae81-6ece21085a14",
    "tenant_id": "023d2b6f-8eb5-4fa6-8c4f-101ac15bee23",
    "slug": "mama-nkechi-kitchen",
    "status": "published",
    "suspended_at": null,
    "suspended_reason": null
  }
}
```

*Capture `gaps-24-unsuspend-again.json`.*

```
POST /api/v1/platform/site-builder/sites/7543e443-573a-407c-ae81-6ece21085a14/unsuspend
{"reason": "Cleared on review"}

HTTP 409
{
  "code": "not_suspended",
  "message": "This site is not suspended."
}
```

Refusals:

| Capture | Status | Body |
|---|---|---|
| `gaps-06` | **403** | `{"detail": "Not enough permissions. Super admin access required."}` |
| `gaps-07` | **401** | `{"detail": "Could not validate credentials"}` |
| `gaps-08` | **422** | `{"code": "reason_invalid", "message": "Give a reason of 3 to 240 characters for the audit log."}` |
| `gaps-09` | **422** | `{"detail": [{"type": "string_too_short", "loc": ["body", "reason"], "msg": "String should have at least 3 characters", "input": "x", "ctx": {"min_length": 3}}]}` |
| `gaps-10` | **404** | `{"code": "site_not_found", "message": "Site not found"}` |

Note the two shapes for a bad `reason`: under 3 characters is FastAPI's `{"detail": [...]}`, blank text of 3 or more characters is our flat `reason_invalid`.

**What the owner sees while suspended** (`public_url` is `null`, `has_unpublished_changes` is `false`):

*Capture `gaps-13-suspended-get-site.json`.*

```
GET /api/v1/sites/7543e443-573a-407c-ae81-6ece21085a14

HTTP 200
{
  "data": {
    "id": "7543e443-573a-407c-ae81-6ece21085a14",
    "name": "Mama Nkechi Kitchen",
    "slug": "mama-nkechi-kitchen",
    "status": "suspended",
    "draft_version_no": 2,
    "published_version_id": "c70a0fbe-e425-4273-8749-162b940bd5ca",
    "published_version_no": 1,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": "2026-12-30T12:47:10.322012+01:00",
    "plan_lapse": null,
    "suspended_at": "2026-12-30T12:47:10.392958+01:00",
    "suspended_reason": "Phishing page reported",
    "...": "the other fields of the site object"
  }
}
```

| What the owner tries | Capture | Answer |
|---|---|---|
| Publish | `gaps-15` | **403** `{"code": "site_suspended", "message": "This site is suspended and cannot be published."}` |
| Unpublish | `gaps-16` | **409** `{"code": "not_published", "message": "This site is not published."}` |
| Delete | `gaps-17` | **409** `{"code": "site_suspended", "message": "A suspended site cannot be deleted."}` |
| Change the address | `gaps-18` | **409** `{"code": "site_suspended", "message": "This site is suspended."}` |
| Preview link | `gaps-22` | **403** `{"code": "site_suspended", "message": "This site is suspended."}` |
| Change the name | `gaps-19` | **200** **accepted** |
| Restore a version | `gaps-20` | **201** **accepted** |
| Direct edit (`/ops`) | `gaps-21` | **200** **accepted** |

**Trap:** the API does **not** make a suspended site read-only. Renaming, restoring and direct edits are still accepted and move the draft (nothing is served to visitors meanwhile). The dashboard should disable those controls itself and show `suspended_reason`. (AI edits and generation were not exercised on a suspended site.)

## 5. Roles and tenants (verified)

*Capture `18-create-as-viewer.json`*

```
POST /api/v1/sites
{"name": "x"}

HTTP 403
{
  "detail": "Not enough permissions. Tenant admin access required."
}
```

*Capture `19-list-as-viewer.json`*

```
GET /api/v1/sites

HTTP 200
{
  "data": [
    {
      "id": "09d2686f-2b07-497d-b3c4-9b0788746051",
      "name": "Mama Nkechi's Kitchen",
      "slug": "mama-nkechis-kitchen",
      "status": "draft",
      "blueprint": "restaurant",
      "draft_version_id": null,
      "draft_version_no": null,
      "published_version_id": null,
      "published_version_no": null,
      "has_unpublished_changes": false,
      "public_url": null,
      "published_at": null,
      "suspended_at": null,
      "suspended_reason": null,
      "created_at": "2026-12-18T19:01:10.013782+01:00",
      "updated_at": "2026-12-18T19:01:10.013782+01:00"
    }
  ]
}
```

No token: `401 {"detail": "Could not validate credentials"}`.

*Capture `01-list-unauthenticated.json`*

```
GET /api/v1/sites

HTTP 401
{
  "detail": "Could not validate credentials"
}
```

Another tenant's site, on every verb:

*Capture `41-other-get.json`*

```
GET /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051

HTTP 404
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

*Capture `42-other-version.json`*

```
HTTP 404
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

*Capture `43-other-publish.json`*

```
HTTP 404
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

*Capture `44-other-delete.json`*

```
HTTP 404
{
  "code": "site_not_found",
  "message": "Site not found"
}
```


## 6. State machine and what the UI does in each state

| `status` | Draft | What the user can do |
|---|---|---|
| `draft`, `draft_version_id: null` | none | Edit slug/name, delete. Nothing to preview or publish; wait for generation (B2). |
| `draft`, has a draft | yes | Preview (later), restore, **Publish** (if `can_publish`), delete (can answer `site_has_orders`, 4.9). |
| `published`, `has_unpublished_changes: false` | = live | **Unpublish**. The address can be changed (address-rename guide). Cannot delete until unpublished. |
| `published`, `has_unpublished_changes: true` | ahead of live | **Publish changes**, restore, unpublish. |
| `draft` after an unpublish | kept | Same as a draft (`published_at` is kept). |
| `suspended` | any | Show `suspended_reason` and disable editing. The API refuses publish, delete, address change and preview, but still accepts rename, restore and direct edits (section 4.11). |

There is no polling in B1: every action in this API is synchronous. (B2 adds generation jobs; the guide for it will cover job polling.)

## 7. The kill switch

With `SITE_BUILDER_ENABLED=false` (default) **every** route answers 503 before authentication, so a signed-out probe also sees it:

*Capture `57-kill-switch-off-list.json`*

```
GET /api/v1/sites

HTTP 503
{
  "code": "site_builder_disabled",
  "message": "The website builder is not available yet."
}
```

*Capture `58-kill-switch-off-create.json`*

```
HTTP 503
{
  "code": "site_builder_disabled",
  "message": "The website builder is not available yet."
}
```

Treat `site_builder_disabled` as "hide the Website entry in the navigation", not as an error toast.

## 8. UX consequences you must surface (not optional)

1. **Free and Trial cannot publish.** Free: one draft, 3 generations and 30 edits a month; Trial: 1 site, preview-only. Show the upgrade prompt on Publish with the tier from `min_tier`. Do not hide the button: a disabled button with the reason converts better than a missing one.
2. **Changing the address of a site that has been published has consequences** (old links redirect for a limited time, a daily change limit): see the address-rename guide.
3. **Restore creates a new version** and does not change the live site. Label the action "Restore as new draft", and tell the user to publish to make it live.
4. **Plan limits.** `site_limit_reached` on create; `generation_limit_reached` and `edit_limit_reached` are live from B2/B3 (real captures in the generation guide, section on limits, and in the edit guide, capture `edit-limit-reached` (SEEDED ledger); shape `{"code", "message", "limit", "used", "resets_at"}`, 403).
5. **History is capped at 100 versions per site.** Do not call it "unlimited history".
6. **`public_url: null` while published** means the platform has no sites domain configured yet; show "Published" without a link rather than an empty link.
7. **Deleting is irreversible.** The address of a site that was ever published stays reserved permanently (a never-published one for 30 days), and only its former owner can claim it again: tell users that deleting does not hand the address to anyone else.

## 9. Covered elsewhere

Added after B1: generation (`fe-integration-guide-site-builder-generation.md`), editing (`-edit.md`), custom domains (`-site-domains.md`), address changes (`-site-address-rename.md`), abuse reports and publish gates (`-abuse-gates.md`), content export (`-content-export.md`), the public read API used by the renderer (`-public-api.md`), the chat-first builder and preview links (`-site-chat.md`). Staff suspend/unsuspend is section 4.11. There is no separate verified-e-mail gate (every signed-in user has already verified their e-mail, since login requires it).

## 10. Verification table

| Behaviour | Status |
|---|---|
| Auth: 401 without token; viewer reads, cannot write | verified live (captures 01, 18, 19) |
| Create with derived / wanted slug; reserved, taken (with suggestions), unknown blueprint, empty name, extra field | verified live (08, 10 to 15) |
| Site cap: Professional 3, Free 1 | verified live (16, 17, 38, 39) |
| Slug check: available, reserved and taken (both `unavailable`), invalid; rate limit 429 | verified live (05 to 07, 09, 54) |
| `slug_invalid` (`too_short`, `too_long`, `invalid_characters`) and the same reasons on slug-check | verified live (`gaps-01` to `gaps-05`) |
| Patch name and address | verified live (23, `gaps-26`); the address lock in capture 34 is superseded |
| Versions list, paging, full read with `spec` | verified live (26 to 28); versions were written through `SiteService.create_version`, not an HTTP call |
| Restore, restore-current refusal | verified live (29, 30) |
| Publish, idempotent publish, publish with no draft, Free cannot publish | verified live (24, 31, 32, 40) |
| `has_unpublished_changes` after a newer draft; unpublish, double unpublish | verified live (33, 36, 37) |
| Delete: published refused; success 204; then 404 | verified live (35, 48, 49) |
| Delete refused with `site_has_orders` for a paid order (site unchanged) and for a 2-day-old expired one; an 8-day-old expired order does not block | verified live (`site-delete-orders/01` to `04`); the order rows were written to the database, no Paystack payment |
| Delete with a pending, mismatch, reversed or declined order, orders flagged `key_changed` / `keys_removed`, test orders, never-started orders | NOT LIVE; `tests/site_builder/test_site_delete_orders.py` |
| Cross-tenant 404 on get, version, publish, delete (and, in tests, patch/versions list/restore/unpublish) | verified live (41 to 44) and tests |
| Unknown id 404, malformed id 422 | verified live (45, 46) |
| Usage meter for Professional, Free, after a ledger job | verified live (02, 03, 47) |
| Platform cost view (tenant token refused, admin sees a row) | verified live (55, 56) |
| Kill switch 503 | verified live (57, 58) |
| Staff suspend/unsuspend and their refusals; what a suspended site allows and refuses | verified live (`gaps-06` to `gaps-24`) |
| `invalid_spec` at publish | verified live (`gaps-25`), the draft was **seeded** |
| `plan_lapse` on a published site | verified live (`gaps-37`), the lapse was **seeded** |
| Address stamped on a new system version at publish | verified live (`gaps-26` to `gaps-28`) |
| Version retention: pruned version is `404 version_not_found` | verified live (`gaps-29`, `gaps-30`) with the cap lowered to 3 |
| `generation_limit_reached` / `edit_limit_reached` / idempotent replay | endpoint answers verified live in the generation guide (captures 10, 29) and edit guide (06, 37); limit ledgers **seeded** |
| Address held after delete: other tenant blocked on probe and create, former tenant can reclaim | verified live (50 to 53) |
| 30-day expiry of a never-published address; a permanent hold never expiring | verified live (`gaps-31` to `gaps-33`), dates set back in the database |
| Cloudinary clean-up after delete (queued, retried) | **NOT LIVE** (needs real Cloudinary; no FE-visible shape); unit tests with a fake destroyer |
