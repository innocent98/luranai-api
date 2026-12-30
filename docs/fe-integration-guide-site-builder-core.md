# FE integration guide: Site Builder core API (B1)

Backend branch `feature/site-builder-core`. Design: `docs/superpowers/specs/2026-12-18-site-builder-design.md`.
SOP: `docs/sop/site_builder_core.md`.

**Every request/response below was copied from a real call against the running app** (a throwaway Postgres migrated to head with `alembic upgrade head`, the API started with `python -m tests.fakes.live_stub api`, 58 captures in `docs/fe-integration-captures/site-builder-core/`, produced by `scripts/capture_site_builder.py`). Ids and timestamps are values from that throwaway database, not production data. Anything that could **not** be exercised live is marked **NOT LIVE** inline, with where its shape came from. The verification table at the end lists every claim.

## 1. What this is, in your terms

A tenant can own **websites** (the AI Site Builder). In B1 the backend gives you the *container*: create a site, give it an address (slug), keep its **versions**, move the **draft** pointer, **restore** an older version, **publish** and **unpublish**, and read the plan meter. **Generating a site with AI (B2) and editing it (B3, see the generation and edit guides) are now in the API; domains, uploads and abuse reports are not yet** (B4 and B5); a site you create today stays empty (`draft_version_id: null`) until generation lands. Until then the only way a version appears is the backend writing it, so you cannot build the editor against real content yet; build the list, create flow, slug picker, versions panel, publish bar and plan meter.

The whole API ships **dark**: with `SITE_BUILDER_ENABLED=false` (the default) every route answers `503 site_builder_disabled`, even before authentication (section 7).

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
| `status` | `draft`, `published` or `suspended`. `suspended` is set by Luran staff (abuse); there is no tenant endpoint that sets it (**NOT LIVE**: no staff endpoint exists in B1, so it was only exercised in tests). |
| `draft_version_id` / `draft_version_no` | The version the editor works on. `null` until a version exists. |
| `published_version_id` / `published_version_no` | The version visitors see. `null` unless `status` is `published`. |
| `has_unpublished_changes` | `true` only when the site is published **and** the draft differs from what is live. Use it for the "Publish changes" button. |
| `public_url` | `https://<slug>.<sites domain>` while published; `null` otherwise, **and `null` if the platform has no sites domain configured yet** (`SITES_BASE_DOMAIN`). The captures ran with `sites.example.test`. |
| `blueprint` | The industry template that generated the site; `null` if none chosen. |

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

* `slug_invalid` carries `reason`: `too_short` (under 3), `too_long` (over 40) or `invalid_characters` (anything but lower-case letters, digits and single hyphens, no leading/trailing hyphen). A reserved word (system names, protected brand words) is NOT `slug_invalid`: it answers exactly like an address in use, `409 slug_taken` (see below), so the response never says which. **NOT LIVE** for `too_short`, `too_long`, `invalid_characters`; they are covered by `tests/site_builder/test_slugs.py`.
* `slug_taken` carries `suggestions`, up to three free alternatives. The answer reveals nothing about who holds the address. **Naming an address is rate limited** like the probe: a `POST` or `PATCH` that sends `slug` takes one slot of the same 30-a-minute per-user budget and gets `429` `rate_limited` (with `Retry-After`) when it is spent; a request without `slug` costs nothing.
* `site_limit_reached` carries `limit` and `used`; show the upgrade path. The same error is what a Free tenant gets for a second site (`39-free-create-second.json`).
* The allowed blueprints are in `blueprint_invalid.allowed`. **Do not hard-code the list**: read it from that error, or ask the backend team; it can grow.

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

`reason` is `null`, `unavailable`, `too_short`, `too_long` or `invalid_characters`. **`unavailable` deliberately covers three cases the FE must not try to tell apart**: the address is in use by a site (yours or anyone's, draft or published), it is a reserved or blocked word, or it is held back after a deleted site. The probe never reveals which, or who holds it. `suggestions` is only present when `available` is `false`. **Debounce it (300 ms) and expect a rate limit**: 30 checks per minute per user; the 31st gets `429` `rate_limited` with a `Retry-After` header (capture below). Keep the last answer on screen and stop probing until `retry_after_seconds` has passed.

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

Body: `name` and/or `slug`.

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

* `author_type`: `ai`, `user` or `system`. `source`: `generate`, `edit`, `direct`, `restore` or `import`. `generate` (B2), `edit` and `direct` (B3) and `restore` occur today; `import` has no writer yet (**NOT LIVE**, value from the database CHECK constraint).
* `note` is a short human note ("Restored from version 1"); `summary` is what the AI or editor says it changed.
* `is_draft` / `is_published` mark the heads in the list.
* **Retention:** a site keeps its newest **100** versions; older ones are deleted, except the current draft and the published one. **NOT LIVE** (unit-tested with a lowered cap): do not promise an unlimited history in the UI.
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

**Added in B2 (live capture in `docs/fe-integration-captures/site-builder-generation/33-publish-rate-limited.json`, see the generation guide section 5):** publishing is limited to 20 requests a minute per user. The 21st answers `429 {"code": "rate_limited", "message": "Too many publish requests. Try again in a minute.", "retry_after_seconds": 60}` with a `Retry-After` header. Publish also re-validates the spec against the current contract and answers `422 invalid_spec` with an `errors` list if it no longer passes (**NOT LIVE**: asserted in `tests/site_builder/test_spec_gate.py`).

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
* **NOT LIVE**: `site_suspended` (`403`, "This site is suspended and cannot be published.") is unit-tested only; no endpoint can suspend a site in B1.
* If the address was changed after the draft was written, publish first writes one extra **system** version carrying the new address and publishes that (so the version number can jump by one; the original stays in history). **NOT LIVE** here (unit-tested in `test_changing_the_address_before_publishing_stamps_it_on_a_new_version`).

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

**A site with orders: `site_has_orders`.** Deleting a site would delete its orders, so the delete is refused while any **live-mode** order is `paid`, `mismatch`, `pending`, `failed` with `status_note` `reversed`, or `failed` with `status_note` `failed` and younger than 24 hours. It does not count test orders, `expired` orders, or `failed` orders that never reached Paystack (`init_failed`, `key_rejected`). Nothing on the site object says this in advance, so handle the code on the response. **Do not tell the owner to try again:** a paid order blocks for good. (A recent `pending` or declined order stops blocking on its own, normally within about 24 hours; one flagged `key_changed` or `keys_removed` does not.)

*Capture `../site-delete-orders/01-delete-with-paid-order.json`*

```
DELETE /api/v1/sites/f2222652-0d26-4f88-a837-16b95b4063f6

HTTP 409
{
  "code": "site_has_orders",
  "message": "This site has orders with a payment made or still in progress, so it cannot be deleted. You can keep it unpublished."
}
```

*Capture `35-delete-published.json`*

```
DELETE /api/v1/sites/09d2686f-2b07-497d-b3c4-9b0788746051

HTTP 409
{
  "code": "site_published",
  "message": "Unpublish the site before deleting it."
}
```

After a delete the versions are removed and the site no longer counts against the plan limit. **The address is retired, not freed.** A site that was ever published keeps its address reserved **permanently** (old links and QR codes outlive the site); one that was never published keeps it for **30 days**. In both cases only the tenant that held it can claim it again; everyone else gets `slug_taken` on create and `unavailable` on the probe, and it is left out of `suggestions` (live captures below; the 30-day expiry and the permanent hold's non-expiry are unit-tested only, `tests/site_builder/test_slug_hold.py`). Uploaded images are removed from storage after the delete commits; a storage failure never fails the delete (it is queued and retried). Deleting is permanent: confirm in the UI.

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
| `published`, `has_unpublished_changes: false` | = live | **Unpublish**. Address read-only. Cannot delete until unpublished. |
| `published`, `has_unpublished_changes: true` | ahead of live | **Publish changes**, restore, unpublish. |
| `draft` after an unpublish | kept | Same as a draft, address stays locked (`published_at` is kept). |
| `suspended` (**NOT LIVE**) | any | Read-only. Show `suspended_reason`; no publish, delete or address change. |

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
2. **The address is permanent after the first publish.** Say so before the first publish ("This becomes your address"), and show it read-only afterwards.
3. **Restore creates a new version** and does not change the live site. Label the action "Restore as new draft", and tell the user to publish to make it live.
4. **Plan limits.** `site_limit_reached` on create; `generation_limit_reached` and `edit_limit_reached` are live from B2/B3 (real captures in the generation guide, section on limits, and in the edit guide, capture `edit-limit-reached` (SEEDED ledger); shape `{"code", "message", "limit", "used", "resets_at"}`, 403).
5. **History is capped at 100 versions per site.** Do not call it "unlimited history".
6. **`public_url: null` while published** means the platform has no sites domain configured yet; show "Published" without a link rather than an empty link.
7. **Deleting is irreversible.** The address of a site that was ever published stays reserved permanently (a never-published one for 30 days), and only its former owner can claim it again: tell users that deleting does not hand the address to anyone else.

## 9. Not available in B1 (do not build against)

AI edit endpoints (generation is available since B2: see `docs/fe-integration-guide-site-builder-generation.md`), preview links, custom domains, image upload, abuse reporting, the public read API used by the renderer, suspend/restore by staff, a separate verified-e-mail gate (not needed: every signed-in user has already verified their e-mail, since login requires it).

## 10. Verification table

| Behaviour | Status |
|---|---|
| Auth: 401 without token; viewer reads, cannot write | verified live (captures 01, 18, 19) |
| Create with derived / wanted slug; reserved, taken (with suggestions), unknown blueprint, empty name, extra field | verified live (08, 10 to 15) |
| Site cap: Professional 3, Free 1 | verified live (16, 17, 38, 39) |
| Slug check: available, reserved and taken (both `unavailable`), invalid; rate limit 429 | verified live (05 to 07, 09, 54) |
| `too_short`, `too_long` reasons of `slug_invalid` | not live; unit tests |
| Patch name and address; address locked after first publish | verified live (23, 34) |
| Versions list, paging, full read with `spec` | verified live (26 to 28); versions were written through `SiteService.create_version`, not an HTTP call |
| Restore, restore-current refusal | verified live (29, 30) |
| Publish, idempotent publish, publish with no draft, Free cannot publish | verified live (24, 31, 32, 40) |
| `has_unpublished_changes` after a newer draft; unpublish, double unpublish | verified live (33, 36, 37) |
| Delete: published refused; success 204; then 404 | verified live (35, 48, 49) |
| Delete refused with `site_has_orders` for a paid order; the site is unchanged; an expired order does not block | verified live (`site-delete-orders/01` to `03`); the order rows were written to the database, no Paystack payment |
| Delete with a pending, mismatch, reversed or recently declined order, test orders, never-started orders | NOT LIVE; `tests/site_builder/test_site_delete_orders.py` |
| Cross-tenant 404 on get, version, publish, delete (and, in tests, patch/versions list/restore/unpublish) | verified live (41 to 44) and tests |
| Unknown id 404, malformed id 422 | verified live (45, 46) |
| Usage meter for Professional, Free, after a ledger job | verified live (02, 03, 47) |
| Platform cost view (tenant token refused, admin sees a row) | verified live (55, 56) |
| Kill switch 503 | verified live (57, 58) |
| Suspended-site behaviour | NOT LIVE; unit tests |
| Address stamped on a new system version at publish | NOT LIVE; unit test |
| 100-version retention | NOT LIVE; unit test with a lowered cap |
| `generation_limit_reached` / `edit_limit_reached` / idempotent job reservation | NOT LIVE (no endpoint yet); unit tests |
| Address held after delete: other tenant blocked on probe and create, former tenant can reclaim | verified live (50 to 53) |
| 30-day expiry of a never-published address; a permanent hold never expiring | NOT LIVE; unit tests |
| Cloudinary clean-up after delete (queued, retried) | NOT LIVE (no uploads exist in B1); unit tests with a fake destroyer |
