# FE integration guide: Site Builder public API, preview tokens and cache purges (B4)

**Who this is for:** (1) the **renderer** (luran-sites), which reads published sites from the API; (2) the **dashboard**, which asks the API for a signed preview link to show a draft in the editor iframe, and shows a site's plan-lapse warning.
**Status:** shipped on `feature/site-builder-public-api` (PR to `develop`). Implements luran-sites `docs/public-api.md` (contract draft v1). Everything below that is quoted is **copied from `docs/fe-integration-captures/site-builder-public-api/`**, captured against the running API, worker and a stand-in renderer on a throwaway local database (script `scripts/capture_site_public_api.py`; re-run it to re-derive). Hosts like `*.sites.example.test`, ids and the local throwaway key are placeholders. The `gaps-*.json` files in the same folder come from `tests/site_builder/capture_guide_gaps_b_public.py`: the same app through its test client (real routing, auth, Postgres, Redis, arq worker; a local stub as the renderer; timers and account states set directly in the database). The first script empties the folder, so run the second one after it. What could **not** be exercised live is marked **NOT LIVE** with where its shape comes from. The last section is a verification table.

## 1. What changed for you, in one paragraph

The renderer can now ask `GET /api/v1/public/sites/by-host?host=...` and receive `state`, the published spec (with the chat widget credentials already inside it), live `bound` data (offerings today), an `etag`, and the right answer for unpublished, suspended and plan-lapsed sites. The API tells the renderer to drop its cache with `POST <renderer>/api/revalidate` whenever a publish, unpublish, address change, delete, plan change or offering change makes the cached copy wrong. The dashboard mints a short-lived signed link with `POST /api/v1/sites/{siteId}/preview-token` to show a draft in the iframe.

## 2. Conventions (renderer-facing routes)

| Item | Rule (verified live unless noted) |
|---|---|
| Base | `/api/v1/public/sites/...` |
| Auth | header `X-Renderer-Key: <secret>`. The API accepts up to **two** keys (`SITE_RENDERER_KEYS`, comma separated) so a key rotates by overlap. Missing, wrong, or no key configured: `401 unauthorized`. A key must be **at least 32 characters** (a shorter configured key is ignored, so everyone gets 401). Wrong or missing keys are counted per client address: after 20 a minute the answer becomes `429 rate_limited` (`Retry-After: 60`) instead of 401; correct keys are never counted there. **Rotating renderer note:** the limiter keys on the client address the API sees, so a renderer that is still sending an old key can get `429` instead of `401` after a burst; a correct key never gets it. Behind a proxy the API must see the real client address (`--proxy-headers` with the proxy trusted), otherwise all callers share one counter |
| Error envelope | every non-2xx: `{"error": {"code", "message", "details"?}}`. Switch on `code`. (The dashboard's tenant routes keep their flat `{"code", "message"}` body.) |
| Rate limit | per renderer key, `SITE_RENDERER_RATE_PER_MINUTE` (default **600**). Over it: `429 rate_limited` + `Retry-After: 60` |
| Always sent | `Vary: X-Renderer-Key` (a CORS layer may append `, Origin`), `Cache-Control: no-cache` on `by-host` (the renderer is the cache) |
| Not behind `SITE_BUILDER_ENABLED` | The kill switch stops building and publishing. Live sites keep being served; a takedown is a suspension |

### 2.1 No key / wrong key

*Capture `01-by-host-no-key.json`.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test

HTTP 401
vary: Origin
{
  "error": {
    "code": "unauthorized",
    "message": "Missing or invalid renderer key."
  }
}
```

*Capture `02-by-host-wrong-key.json`.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 401
vary: Origin
{
  "error": {
    "code": "unauthorized",
    "message": "Missing or invalid renderer key."
  }
}
```

## 3. `GET /public/sites/by-host?host=<host>`

### 3.1 Host rules

The host is normalised again by the API: case folded, one trailing dot dropped, IDN converted to punycode. A port, path, userinfo, IP address, IPv6 literal, whitespace, an empty label or a label over 63 characters is `400 invalid_host`. A well-formed host no site is mapped to is `404 site_not_found`. A site is reachable on `<slug>.<SITES_BASE_DOMAIN>` and on every **active** custom-domain row (pending or failed domains do not resolve).

*Capture `03-by-host-invalid-host.json`.*

```
GET /api/v1/public/sites/by-host?host=evil.com:8080/path
X-Renderer-Key: <renderer-key-placeholder>

HTTP 400
vary: Origin
{
  "error": {
    "code": "invalid_host",
    "message": "The host is missing or not a valid hostname."
  }
}
```

*Capture `04-by-host-unknown-host.json`.*

```
GET /api/v1/public/sites/by-host?host=nobody-here.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 404
vary: Origin
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

*Capture `12-by-host-uppercase-host.json`. The host is normalised: case and a trailing dot are accepted.*

```
GET /api/v1/public/sites/by-host?host=GLOW-BEAUTY-LOUNGE-D2E4.SITES.EXAMPLE.TEST.
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-8d01a58e-98e1981b3a4d"
cache-control: no-cache
vary: X-Renderer-Key, Origin
{
  "state": "published",
  "host": "glow-beauty-lounge-d2e4.sites.example.test",
  "primaryHost": "glow-beauty-lounge-d2e4.sites.example.test"
}
```

### 3.2 `unpublished`: the site exists, nothing is live

**200**, `spec: null`, `bound: null`. `versionId` and `schemaVersion` are still present (they are the draft's, never an empty string) so the keys are never missing.

*Capture `05-by-host-unpublished.json`. The site exists but was never published: 200, spec and bound are null.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-8d01a58e-0c22ee4d23b7"
cache-control: no-cache
vary: X-Renderer-Key, Origin
{
  "state": "unpublished",
  "siteId": "995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
  "versionId": "8d01a58e-7126-44ed-a8ff-e96ff6fd85b7",
  "etag": "\"v-8d01a58e-0c22ee4d23b7\"",
  "schemaVersion": 1,
  "host": "glow-beauty-lounge-d2e4.sites.example.test",
  "primaryHost": "glow-beauty-lounge-d2e4.sites.example.test",
  "publishedAt": null,
  "suspended": false,
  "suspension": null,
  "plan": {
    "poweredByRequired": true
  },
  "spec": null,
  "bound": null
}
```

### 3.3 `published`

*Capture `10-by-host-published.json`.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-8d01a58e-98e1981b3a4d"
cache-control: no-cache
vary: X-Renderer-Key, Origin
{
  "state": "published",
  "siteId": "995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
  "versionId": "8d01a58e-7126-44ed-a8ff-e96ff6fd85b7",
  "etag": "\"v-8d01a58e-98e1981b3a4d\"",
  "schemaVersion": 1,
  "host": "glow-beauty-lounge-d2e4.sites.example.test",
  "primaryHost": "glow-beauty-lounge-d2e4.sites.example.test",
  "publishedAt": "2026-12-18T22:07:00Z",
  "suspended": false,
  "suspension": null,
  "plan": {
    "poweredByRequired": true
  },
  "spec": {
    "schema_version": 1,
    "slug": "glow-beauty-lounge-d2e4",
    "chat": {
      "enabled": true,
      "greeting": "Hi there. What service or appointment question can we help with?",
      "tenantId": "4de0fec5-60db-4e01-905c-30a1116898d4",
      "publicKey": "pk_live_<throwaway-local-key>"
    },
    "...": "a complete SiteSpec: 3 page(s), 13 sections (trimmed here; the capture has all of it)"
  },
  "bound": {
    "offerings": [],
    "reviews": {
      "summary": null,
      "items": []
    },
    "hours": null,
    "contact": {
      "whatsapp": null,
      "phone": null,
      "email": null,
      "address": null,
      "geo": null,
      "social": []
    },
    "collections": []
  }
}
```

Field notes (all seen above):

* `spec.chat.tenantId` / `publicKey` are **stamped by the platform at serve time**, from the site's own tenant. Anything stored in the version's `chat` for those two keys is discarded. When `chat.enabled` is false both are removed. The renderer loads the widget only when `enabled` and both are present, as the contract says.
* `etag` covers the spec, the bound data, the state and the hosts; any change gives a new tag. It is a strong tag of the form `"v-<first 8 chars of versionId>-<12 hex>"`.
* `plan.poweredByRequired` is **always `false`** (changed 2026-12-24, `fix/remove-powered-by`): the "Powered by Luran" mark is removed for every site and the renderer ignores the key and `spec.footer.showPoweredBy`. The key stays so the contract does not change. Re-captured as `gaps-01-by-host-published-no-powered-by.json` (`"plan": {"poweredByRequired": false}`); the older example payloads in this guide still show `true`.
* `primaryHost` is the active primary custom domain if there is one, else the platform subdomain. If it differs from `host`, the renderer redirects (308), as the contract says. With a custom domain this is live-captured in `docs/fe-integration-guide-site-domains.md`, section 7 (captures 31-33 and 37 there).

### 3.4 Conditional requests

*Capture `11-by-host-304.json`.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>
If-None-Match: "v-8d01a58e-98e1981b3a4d"

HTTP 304
etag: "v-8d01a58e-98e1981b3a4d"
cache-control: no-cache
vary: X-Renderer-Key, Origin
```

`If-None-Match` accepts a list, weak (`W/`) or strong tags, or `*`. A `304` repeats the `ETag` and has an empty body.

### 3.5 `bound`: live data

Every key of `bound` is always present. **What has a source today:**

| Key | Source today | When there is none |
|---|---|---|
| `offerings` | the tenant's catalogue: active, non-archived offerings, ordered by their sort order, at most 200, cover photo, price in major units (NGN `25000` = ₦25,000), `available: false` for out-of-stock. `price: null` for "price on request". Empty when the tenant switched the catalogue off | `[]` |
| `reviews` | **no tenant-level store exists yet** (testimonials live curated in the spec) | `{"summary": null, "items": []}` |
| `hours` | **no structured hours store exists yet** | `null` (the renderer uses `spec.contact.hours`) |
| `contact` | **no tenant-level contact store exists yet** | every field `null`, `social: []` (the renderer falls back to `spec.contact`) |
| `collections` | the site's active forms (see `fe-integration-guide-site-builder-collections.md`) | `[]` |

*Capture `15-by-host-with-offerings.json`. Two offerings were inserted directly into the DB for this capture. The etag changed, so the If-None-Match above no longer matches: 200 with the new bound data.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>
If-None-Match: "v-8d01a58e-98e1981b3a4d"

HTTP 200
etag: "v-8d01a58e-935d56297a6a"
cache-control: no-cache
vary: X-Renderer-Key, Origin
{
  "etag": "\"v-8d01a58e-935d56297a6a\"",
  "bound": {
    "offerings": [
      {
        "id": "fb9bafaa-5e09-41a3-8497-932a72c1cd38",
        "name": "Signature braids",
        "description": "Knotless braids, medium length",
        "price": {
          "amount": 25000,
          "currency": "NGN"
        },
        "imageUrl": "https://res.cloudinary.com/demo/image/upload/v1/braids.jpg",
        "category": "Services",
        "available": true,
        "updatedAt": "2026-12-18T22:07:00Z"
      },
      {
        "id": "09682315-6f29-46c5-825b-77a05ec7ada3",
        "name": "Bridal makeup",
        "description": "Trial included on request",
        "price": null,
        "imageUrl": null,
        "category": "Services",
        "available": true,
        "updatedAt": "2026-12-18T22:07:00Z"
      }
    ],
    "reviews": {
      "summary": null,
      "items": []
    },
    "hours": null,
    "contact": {
      "whatsapp": null,
      "phone": null,
      "email": null,
      "address": null,
      "geo": null,
      "social": []
    },
    "collections": []
  }
}
```

Offerings are read for the site's own tenant only (`tenant_id` filter on every query); another tenant's catalogue never appears (tested).

### 3.6 `suspended`

Two reasons are sent today: `abuse` (a platform takedown) and `plan_lapsed` (section 7). **200**, `spec: null`, `bound: null`, `suspended: true`. The reason text an admin wrote is never sent. `owner_paused` is reserved and never sent yet.

*Capture `26-by-host-suspended-abuse.json`. Status set directly (the platform-admin takedown endpoint is a later milestone): reason abuse, content withheld.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-8d01a58e-ed4fbf25bf22"
cache-control: no-cache
vary: X-Renderer-Key, Origin
{
  "state": "suspended",
  "siteId": "995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
  "versionId": "8d01a58e-7126-44ed-a8ff-e96ff6fd85b7",
  "etag": "\"v-8d01a58e-ed4fbf25bf22\"",
  "schemaVersion": 1,
  "host": "glow-beauty-lounge-d2e4.sites.example.test",
  "primaryHost": "glow-beauty-lounge-d2e4.sites.example.test",
  "publishedAt": null,
  "suspended": true,
  "suspension": {
    "reason": "abuse",
    "since": "2026-12-17T08:00:00Z"
  },
  "plan": {
    "poweredByRequired": true
  },
  "spec": null,
  "bound": null
}
```

**Rule for the renderer: `state: "suspended"` always comes with `suspended: true` and a non-null `suspension: {reason, since}`** (and `suspension` is `null` in every other state). Every cause, tested in `tests/site_builder/test_public_review_fixes.py` for by-host and, where it applies, the version route:

| Cause | `suspension.reason` | `since` |
|---|---|---|
| Platform takedown of the site | `abuse` | `suspended_at` (the update time, then now, for an older row without one) |
| Tenant suspended or deactivated | `abuse` | the tenant's last update time |
| Plan lapsed, grace period over | `plan_lapsed` | the end of the grace period |
| Kill switch `SITE_BUILDER_ENABLED` off | none: the switch never suspends anything; a live site stays `published` | |

`owner_paused` is in the contract but never sent yet.

### 3.7 Also served as `suspended` (reason `abuse`): a tenant that is not active

When the platform suspends or deactivates a tenant (account takedown), **every one of its sites** answers `suspended` / `abuse` with no spec and no bound data, and the editor-preview route does the same. The state is read live, so it takes effect on the next uncached request; the API also purges the renderer's cache (`site:` and `bound:` tags for each of the tenant's sites) right after the tenant's status is committed. When the tenant is active again the sites are served again.

*Capture `gaps-02-by-host-tenant-suspended.json`. Account status set to suspended in the database. Other fields trimmed here; the file has them.*

```
GET /api/v1/public/sites/by-host?host=glow-salon.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-111219d7-ffd5e9ffd149"
cache-control: no-cache
content-type: application/json
{
  "state": "suspended",
  "suspended": true,
  "suspension": {
    "reason": "abuse",
    "since": "2026-12-30T11:48:43Z"
  },
  "spec": null,
  "bound": null
}
```

*Capture `gaps-03-version-of-suspended-tenant.json`. The editor-preview route, same account. Other fields trimmed here; the file has them.*

```
GET /api/v1/public/sites/d4d87159-07dc-4bb6-aca6-a0ebe2c6177e/versions/111219d7-a878-4c35-97e7-1457c12fda63
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "state": "suspended",
  "suspended": true,
  "suspension": {
    "reason": "abuse",
    "since": "2026-12-30T11:48:43Z"
  },
  "spec": null,
  "bound": null
}
```

### 3.8 Platform takedown of one site (staff only)

`POST /api/v1/platform/site-builder/sites/{siteId}/suspend` and `/unsuspend`, SUPER_ADMIN platform token (a plain ADMIN gets 403, same gate as deactivating a tenant), body `{"reason": "<3 to 240 characters>"}` (required; kept in the audit log, never sent to the renderer). Suspend sets the site `suspended` (the published pointer is kept), switches the site's chat key off, writes an audit entry (`site_suspended`) in the same transaction and purges the renderer right after the commit. Unsuspend restores `published` (or `draft` if it was never live), switches the chat key back on and audits `site_unsuspended`. Errors (tenant-API flat shape): `404 site_not_found`, `409 already_suspended`, `409 not_suspended`, `422` for a missing or too short reason (FastAPI's `{"detail": [...]}` shape); a plain platform admin gets 403 and a tenant user's token 401. Response: `{"data": {"id", "tenant_id", "slug", "status", "suspended_at", "suspended_reason"}}`. This is a staff tool, not something the dashboard calls. The owner of a suspended site sees `status: "suspended"` and gets `403 site_suspended` on publish. **The owner's own site payload also carries `suspended_at` and `suspended_reason` (the text staff typed, `gaps-07`)**: the dashboard decides whether to show it, and staff should write it expecting the owner to read it.

*Capture `gaps-04-takedown-suspend.json`.*

```
POST /api/v1/platform/site-builder/sites/6db18f6c-2fb6-4442-bad7-cb5aa17de38c/suspend
Authorization: <jwt-placeholder>
{"reason": "Phishing page reported"}

HTTP 200
content-type: application/json
{
  "data": {
    "id": "6db18f6c-2fb6-4442-bad7-cb5aa17de38c",
    "tenant_id": "b5fd451e-c1d4-4da4-930b-c044e9663ef1",
    "slug": "glow-salon",
    "status": "suspended",
    "suspended_at": "2026-12-30T11:48:45.592299+00:00",
    "suspended_reason": "Phishing page reported"
  }
}
```

*Capture `gaps-05-takedown-already-suspended-409.json`.*

```
POST /api/v1/platform/site-builder/sites/6db18f6c-2fb6-4442-bad7-cb5aa17de38c/suspend
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "code": "already_suspended",
  "message": "This site is already suspended."
}
```

*Capture `gaps-07-owner-site-suspended.json`. The owner's view. Other fields trimmed here; the file has them.*

```
GET /api/v1/sites/6db18f6c-2fb6-4442-bad7-cb5aa17de38c
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "suspended",
    "public_url": null,
    "suspended_at": "2026-12-30T11:48:45.592299+00:00",
    "suspended_reason": "Phishing page reported"
  }
}
```

*Capture `gaps-08-owner-publish-suspended-403.json`.*

```
POST /api/v1/sites/6db18f6c-2fb6-4442-bad7-cb5aa17de38c/publish
Authorization: <jwt-placeholder>

HTTP 403
content-type: application/json
{
  "code": "site_suspended",
  "message": "This site is suspended and cannot be published."
}
```

*Capture `gaps-09-takedown-unsuspend.json`.*

```
POST /api/v1/platform/site-builder/sites/6db18f6c-2fb6-4442-bad7-cb5aa17de38c/unsuspend
Authorization: <jwt-placeholder>
{"reason": "Phishing page reported"}

HTTP 200
content-type: application/json
{
  "data": {
    "id": "6db18f6c-2fb6-4442-bad7-cb5aa17de38c",
    "tenant_id": "b5fd451e-c1d4-4da4-930b-c044e9663ef1",
    "slug": "glow-salon",
    "status": "published",
    "suspended_at": null,
    "suspended_reason": null
  }
}
```

*Capture `gaps-10-takedown-not-suspended-409.json`.*

```
POST /api/v1/platform/site-builder/sites/6db18f6c-2fb6-4442-bad7-cb5aa17de38c/unsuspend
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "code": "not_suspended",
  "message": "This site is not suspended."
}
```

*Capture `gaps-11-takedown-short-reason-422.json`.*

```
POST /api/v1/platform/site-builder/sites/6db18f6c-2fb6-4442-bad7-cb5aa17de38c/suspend
Authorization: <jwt-placeholder>
{"reason": "no"}

HTTP 422
content-type: application/json
{
  "detail": [
    {
      "type": "string_too_short",
      "loc": [
        "body",
        "reason"
      ],
      "msg": "String should have at least 3 characters",
      "input": "no",
      "ctx": {
        "min_length": 3
      }
    }
  ]
}
```

*Capture `gaps-12-takedown-unknown-site-404.json`.*

```
POST /api/v1/platform/site-builder/sites/56a037a5-4128-4750-807d-4bfd3d399fe5/suspend
Authorization: <jwt-placeholder>

HTTP 404
content-type: application/json
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

*Capture `gaps-13-takedown-plain-admin-403.json`.*

```
POST /api/v1/platform/site-builder/sites/6db18f6c-2fb6-4442-bad7-cb5aa17de38c/suspend
Authorization: <jwt-placeholder>

HTTP 403
content-type: application/json
{
  "detail": "Not enough permissions. Super admin access required."
}
```

*Capture `gaps-14-takedown-tenant-owner-refused.json`.*

```
POST /api/v1/platform/site-builder/sites/6db18f6c-2fb6-4442-bad7-cb5aa17de38c/suspend
Authorization: <jwt-placeholder>

HTTP 401
content-type: application/json
{
  "detail": "Could not validate credentials"
}
```

### 3.9 The site's chat key (dashboard note)

Publishing creates one chat key per site (`Website chat (<slug>)` in `GET /api-keys`). It is managed with the site: unpublish, delete and suspension switch it off, publish and unsuspend switch it on (even if the owner had turned it off by hand; a deactivated or suspended **account** never gets a key switched on). **`PATCH` and `DELETE /api/v1/api-keys/{id}` on that key answer `409` `{"detail": "This key belongs to a website and is managed with it."}`** (FastAPI's own flat shape): the dashboard should hide or disable rename, switch and delete for a key named `Website chat (...)`. The chat widget API also refuses the key unless its site is published and its account active.

*Capture `gaps-15-api-keys-list-with-website-key.json`.*

```
GET /api/v1/api-keys
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
[
  {
    "id": "c29d2369-5b11-4c14-833c-6be2a9a6826e",
    "name": "Website chat (glow-salon)",
    "key_type": "public",
    "key_prefix": "pk_live_<throwaway-local-key>...",
    "is_active": true,
    "last_used_at": null,
    "expires_at": null,
    "created_at": "2026-12-30T11:48:45.681292Z"
  }
]
```

*Capture `gaps-16-patch-website-key-409.json`.*

```
PATCH /api/v1/api-keys/c29d2369-5b11-4c14-833c-6be2a9a6826e
Authorization: <jwt-placeholder>
{"name": "mine"}

HTTP 409
content-type: application/json
{
  "detail": "This key belongs to a website and is managed with it."
}
```

*Capture `gaps-17-delete-website-key-409.json`.*

```
DELETE /api/v1/api-keys/c29d2369-5b11-4c14-833c-6be2a9a6826e
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "detail": "This key belongs to a website and is managed with it."
}
```

*Capture `gaps-19-widget-config-unpublished-401.json`. Unpublished, with the key then forced active in the database (`gaps-18` is the same call answering 200 while published).*

```
GET /api/v1/widget/public/config/5e3d6624-e911-4f51-bfff-7f9e974fb4ea
X-API-Key: pk_live_<throwaway-local-key>

HTTP 401
content-type: application/json
{
  "detail": "Invalid API key"
}
```

## 4. `GET /public/sites/{siteId}/hosts`

*Capture `13-site-hosts.json`.*

```
GET /api/v1/public/sites/995b3ed3-ce57-41b6-aba5-07f94dbf80c0/hosts
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
cache-control: no-store
vary: X-Renderer-Key, Origin
{
  "siteId": "995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
  "hosts": [
    "glow-beauty-lounge-d2e4.sites.example.test"
  ],
  "primaryHost": "glow-beauty-lounge-d2e4.sites.example.test"
}
```

*Capture `14-site-hosts-unknown.json`.*

```
GET /api/v1/public/sites/a1a49a55-69ff-4fc1-9b0e-5492e3e51424/hosts
X-Renderer-Key: <renderer-key-placeholder>

HTTP 404
vary: Origin
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

A malformed id is also `404 site_not_found`. A suspended site's hosts are still listed (the renderer needs them to purge).

## 5. `GET /public/sites/{siteId}/versions/{versionId}` (editor preview)

Called by the renderer only after it has verified a preview token for exactly this site and version. Same body as by-host with `state: "draft"` and `Cache-Control: no-store`; the version must belong to that site, else `404 version_not_found` (also for an unknown site, so nothing leaks). A suspended site answers `state: "suspended"` with no spec.

*Capture `16-version-draft.json`.*

```
GET /api/v1/public/sites/995b3ed3-ce57-41b6-aba5-07f94dbf80c0/versions/8d01a58e-7126-44ed-a8ff-e96ff6fd85b7
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
cache-control: no-store
vary: X-Renderer-Key, Origin
{
  "state": "draft",
  "siteId": "995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
  "versionId": "8d01a58e-7126-44ed-a8ff-e96ff6fd85b7",
  "etag": "\"v-8d01a58e-b91e487cbf67\"",
  "schemaVersion": 1,
  "host": "glow-beauty-lounge-d2e4.sites.example.test",
  "primaryHost": "glow-beauty-lounge-d2e4.sites.example.test",
  "publishedAt": null,
  "suspended": false,
  "suspension": null,
  "plan": {
    "poweredByRequired": true
  },
  "spec": {
    "schema_version": 1,
    "slug": "glow-beauty-lounge-d2e4",
    "chat": {
      "enabled": true,
      "greeting": "Hi there. What service or appointment question can we help with?",
      "tenantId": "4de0fec5-60db-4e01-905c-30a1116898d4",
      "publicKey": "pk_live_<throwaway-local-key>"
    },
    "...": "a complete SiteSpec: 3 page(s), 13 sections (trimmed here; the capture has all of it)"
  },
  "bound": {
    "offerings": [
      {
        "id": "fb9bafaa-5e09-41a3-8497-932a72c1cd38",
        "name": "Signature braids",
        "description": "Knotless braids, medium length",
        "price": {
          "amount": 25000,
          "currency": "NGN"
        },
        "imageUrl": "https://res.cloudinary.com/demo/image/upload/v1/braids.jpg",
        "category": "Services",
        "available": true,
        "updatedAt": "2026-12-18T22:07:00Z"
      },
      {
        "id": "09682315-6f29-46c5-825b-77a05ec7ada3",
        "name": "Bridal makeup",
        "description": "Trial included on request",
        "price": null,
        "imageUrl": null,
        "category": "Services",
        "available": true,
        "updatedAt": "2026-12-18T22:07:00Z"
      }
    ],
    "reviews": {
      "summary": null,
      "items": []
    },
    "hours": null,
    "contact": {
      "whatsapp": null,
      "phone": null,
      "email": null,
      "address": null,
      "geo": null,
      "social": []
    },
    "collections": []
  }
}
```

*Capture `17-version-not-found.json`.*

```
GET /api/v1/public/sites/995b3ed3-ce57-41b6-aba5-07f94dbf80c0/versions/d945eddf-9067-46ca-9b76-663da13e1465
X-Renderer-Key: <renderer-key-placeholder>

HTTP 404
vary: Origin
{
  "error": {
    "code": "version_not_found",
    "message": "That version does not exist for this site."
  }
}
```

*Capture `27-version-of-suspended-site.json`.*

```
GET /api/v1/public/sites/995b3ed3-ce57-41b6-aba5-07f94dbf80c0/versions/8d01a58e-7126-44ed-a8ff-e96ff6fd85b7
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
cache-control: no-store
vary: X-Renderer-Key, Origin
{
  "state": "suspended",
  "siteId": "995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
  "versionId": "8d01a58e-7126-44ed-a8ff-e96ff6fd85b7",
  "etag": "\"v-8d01a58e-ed4fbf25bf22\"",
  "schemaVersion": 1,
  "host": "glow-beauty-lounge-d2e4.sites.example.test",
  "primaryHost": "glow-beauty-lounge-d2e4.sites.example.test",
  "publishedAt": null,
  "suspended": true,
  "suspension": {
    "reason": "abuse",
    "since": "2026-12-17T08:00:00Z"
  },
  "plan": {
    "poweredByRequired": true
  },
  "spec": null,
  "bound": null
}
```

**Security note for the renderer team:** this route returns any version of any site to a holder of the renderer key. The renderer key is therefore a high-privilege secret: keep it server-side only, never in a browser bundle.

## 6. Preview tokens (dashboard)

`POST /api/v1/sites/{siteId}/preview-token`, tenant admin JWT, rate limit 30 a minute per user. Body: `{"version_id"?: uuid, "path"?: "/about"}` (both optional; default = the current draft, path `/`). Unknown body fields are 422.

*Capture `06-mint-preview-token.json`. Tenant API (the dashboard). The token in `url` (`pt=`) is a real EdDSA JWT from a throwaway key, replaced here by a placeholder; its decoded header and claims are in the next capture.*

```
POST /api/v1/sites/995b3ed3-ce57-41b6-aba5-07f94dbf80c0/preview-token
Authorization: <jwt-placeholder>
{"path": "/"}

HTTP 200
vary: Origin
{
  "data": {
    "url": "https://glow-beauty-lounge-d2e4.sites.example.test/?preview=1&pt=<signed-jwt>",
    "expiresAt": "2026-12-18T22:21:59Z",
    "version_id": "8d01a58e-7126-44ed-a8ff-e96ff6fd85b7"
  }
}
```

The `pt=` value is a signed JWT (replaced by a placeholder in the capture). Its decoded header and claims, from the same run:

*Capture `07-preview-token-decoded.json`. The token above, base64-decoded (signature not shown). `exp - iat` is the lifetime in seconds.*

```
{
  "scenario": "preview-token-decoded",
  "note": "The token above, base64-decoded (signature not shown). `exp - iat` is the lifetime in seconds.",
  "header": {
    "alg": "EdDSA",
    "kid": "k-live-1",
    "typ": "luran-preview"
  },
  "claims": {
    "iss": "luran-api",
    "aud": "luran-renderer-preview",
    "sub": "995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
    "ver": "8d01a58e-7126-44ed-a8ff-e96ff6fd85b7",
    "iat": 1797631619,
    "exp": 1797632519,
    "jti": "eae8543f4ee94b68a0c7e61d5d5e9ab3"
  },
  "lifetime_seconds": 900
}
```

* Algorithm **EdDSA (Ed25519)**, header `typ: luran-preview`, `kid` from `SITE_PREVIEW_KEY_ID` (rotate by publishing a new public key under a new `kid`). Claims `iss: luran-api`, `aud: luran-renderer-preview`, `sub` = site id, `ver` = version id, `iat`, `exp`, `jti`. Lifetime defaults to **15 minutes**, never more than **30** (the setting is clamped).
* The `url` is `https://<slug>.<sites domain>/<path>?preview=1&pt=<token>`: always the platform subdomain, never a custom domain.
* Only a tenant admin of the site's own tenant can mint; another tenant's site or version is `404` exactly like a missing one. A suspended site gets `403 site_suspended`.
* `path` must start with a single `/`, be at most 200 plain ASCII characters, and contain no `?`, `#`, `\`, `..`, spaces or a leading `//`. Anything else is `422 invalid_path`.
* If the API has no signing key or no sites domain configured: `503 preview_not_configured`.

*Capture `gaps-20-preview-not-configured-503.json`. No preview signing key configured.*

```
POST /api/v1/sites/d40f7dae-f8df-4423-9675-a12c1a9c9f73/preview-token
Authorization: <jwt-placeholder>
{}

HTTP 503
content-type: application/json
{
  "code": "preview_not_configured",
  "message": "Previews are not available yet."
}
```

*Capture `18-mint-preview-token-bad-path.json`.*

```
POST /api/v1/sites/995b3ed3-ce57-41b6-aba5-07f94dbf80c0/preview-token
Authorization: <jwt-placeholder>
{"path": "//evil.example"}

HTTP 422
vary: Origin
{
  "code": "invalid_path",
  "message": "The preview path must be a path on the site, like /about."
}
```

*Capture `19-mint-preview-token-other-tenant.json`.*

```
POST /api/v1/sites/995b3ed3-ce57-41b6-aba5-07f94dbf80c0/preview-token
Authorization: <jwt-placeholder>
{}

HTTP 404
vary: Origin
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

*Capture `28-mint-preview-token-suspended.json`.*

```
POST /api/v1/sites/995b3ed3-ce57-41b6-aba5-07f94dbf80c0/preview-token
Authorization: <jwt-placeholder>
{}

HTTP 403
vary: Origin
{
  "code": "site_suspended",
  "message": "This site is suspended."
}
```

**Renderer requirements for preview responses.** The token travels in the URL (`?pt=`), so the renderer **must** answer every response that carries or follows from a preview URL with `Referrer-Policy: no-referrer` and `Cache-Control: no-store`, must not log the query string, and should drop the token from the address bar after verifying it. The API clamps the lifetime (default 15 min, never over 30) but cannot control what the renderer does with the URL. (This belongs in luran-sites `docs/public-api.md`; the renderer team owns that file.)

**UX consequence (dashboard):** the link expires. Mint a fresh token when the iframe is (re)loaded or when the editor has been open longer than the lifetime; do not store or share a preview URL. A token for version A shows version A even after the draft moves on, so mint again after every edit you want visible.

## 7. Plan lapse: 14 days of grace, reversible

When a tenant loses the right to publish (plan downgrade, cancelled, past due, trial ended) its **published sites stay online for 14 days** (`SITE_PLAN_GRACE_DAYS`). After that, `by-host` returns `suspended` with reason `plan_lapsed` and `since` = the end of the grace period; the renderer shows its "temporarily unavailable" page (503). Nothing is deleted: when the plan comes back, the site is live again on the very next request.

How it is decided: `by-host` asks the entitlement resolver live (so an upgrade restores the site at once) and uses the grace clock `sites.plan_lapsed_at`, which a worker sweep (every 10 minutes) stamps the first time it sees a published site without the right, clears when the right returns, and purges the renderer's cache when a site goes offline or comes back. A missed sweep delays the clock; it never takes a site offline early. The sweep walks **every** published site in pages, and a read of `by-host` also starts the clock for a lapsed site the sweep has not reached yet, so no site can stay online past the grace period. Publishing again requires the right, as before.

**UX consequence (dashboard): tell the owner.** The tenant's site payload (`GET /api/v1/sites/{id}` and the list) now has `plan_lapse`: `null` normally; during a lapse `{"since", "offline_at", "offline"}`. Show a banner such as "Your plan no longer includes publishing. Your site goes offline on {offline_at} unless you upgrade", and "Your site is offline" when `offline` is true.

*Capture `22-tenant-site-while-lapsed.json`. Plan lapsed 5 days ago (status set directly in the DB; the sweep normally stamps plan_lapsed_at): the tenant is told when the site goes offline.*

```
GET /api/v1/sites/995b3ed3-ce57-41b6-aba5-07f94dbf80c0
Authorization: <jwt-placeholder>

HTTP 200
vary: Origin
{
  "data": {
    "id": "995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
    "slug": "glow-beauty-lounge-d2e4",
    "status": "published",
    "published_version_id": "8d01a58e-7126-44ed-a8ff-e96ff6fd85b7",
    "has_unpublished_changes": false,
    "public_url": "https://glow-beauty-lounge-d2e4.sites.example.test",
    "plan_lapse": {
      "since": "2026-12-13T23:07:01.187600+01:00",
      "offline_at": "2026-12-27T23:07:01.187600+01:00",
      "offline": false
    }
  }
}
```

*Capture `23-by-host-lapsed-in-grace.json`. Inside the 14-day grace period the site is still published.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-8d01a58e-8426146f69c0"
cache-control: no-cache
vary: X-Renderer-Key, Origin
{
  "state": "published",
  "suspended": false,
  "suspension": null
}
```

*Capture `24-by-host-lapsed-offline.json`. Past the grace period: suspended with reason plan_lapsed, no spec, no bound.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-8d01a58e-c5a963522a6f"
cache-control: no-cache
vary: X-Renderer-Key, Origin
{
  "state": "suspended",
  "siteId": "995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
  "versionId": "8d01a58e-7126-44ed-a8ff-e96ff6fd85b7",
  "etag": "\"v-8d01a58e-c5a963522a6f\"",
  "schemaVersion": 1,
  "host": "glow-beauty-lounge-d2e4.sites.example.test",
  "primaryHost": "glow-beauty-lounge-d2e4.sites.example.test",
  "publishedAt": null,
  "suspended": true,
  "suspension": {
    "reason": "plan_lapsed",
    "since": "2026-12-17T22:07:01Z"
  },
  "plan": {
    "poweredByRequired": true
  },
  "spec": null,
  "bound": null
}
```

*Capture `25-by-host-reupgraded.json`. After the owner re-subscribes the site is live again on the next request.*

```
GET /api/v1/public/sites/by-host?host=glow-beauty-lounge-d2e4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-8d01a58e-8426146f69c0"
cache-control: no-cache
vary: X-Renderer-Key, Origin
{
  "state": "published",
  "suspended": false,
  "suspension": null
}
```

*Capture `gaps-25-site-after-lapse-sweep.json`. Subscription cancelled in the database, then the sweep job called directly (it reported `started: 1`). Other fields trimmed here; the file has them.*

```
GET /api/v1/sites/f7193ead-3cea-4983-9c6d-3dc0b751ddf3
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "published",
    "plan_lapse": {
      "since": "2026-12-30T11:48:47.841865+00:00",
      "offline_at": "2027-01-13T11:48:47.841865+00:00",
      "offline": false
    }
  }
}
```

## 8. Cache purges (API to renderer)

After the commit of: publish, unpublish, an address change (both the old and the new `host:` tag), delete (the old hosts), a committed change to any of the tenant's offerings (`bound:` for each of its published sites), and a site going offline or back from a plan lapse (`site:`), the API queues a job on the Site Builder queue. The worker sends `POST <SITE_RENDERER_REVALIDATE_URL>` with `Authorization: Bearer <SITE_RENDERER_REVALIDATE_SECRET>` and `{"tags": [...]}` (at most 50, each matching the contract's pattern). Non-2xx or a connection error: retried after 5, 15, 45, 90 and 150 seconds (about 5 minutes), then logged as a failure; the renderer's 60 s cache self-heals.

What a stand-in renderer received from the real worker during the capture run (publish, unpublish, republish):

*Capture `30-renderer-received-all-purges.json`. Every purge the worker delivered to the stand-in renderer during this run, in order (publish, unpublish, republish). An offering change purges `bound:<siteId>` only when it is committed by the API process, and these offerings were seeded from this script, so that path is NOT LIVE (covered by tests).* (Since captured: `gaps-26` below.)

```
[
  {
    "path": "/api/revalidate",
    "authorization": "Bearer <revalidate-secret-placeholder>",
    "content_type": "application/json",
    "body": {
      "tags": [
        "site:995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
        "bound:995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
        "host:glow-beauty-lounge-d2e4.sites.example.test"
      ]
    }
  },
  {
    "path": "/api/revalidate",
    "authorization": "Bearer <revalidate-secret-placeholder>",
    "content_type": "application/json",
    "body": {
      "tags": [
        "site:995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
        "bound:995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
        "host:glow-beauty-lounge-d2e4.sites.example.test"
      ]
    }
  },
  {
    "path": "/api/revalidate",
    "authorization": "Bearer <revalidate-secret-placeholder>",
    "content_type": "application/json",
    "body": {
      "tags": [
        "site:995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
        "bound:995b3ed3-ce57-41b6-aba5-07f94dbf80c0",
        "host:glow-beauty-lounge-d2e4.sites.example.test"
      ]
    }
  }
]
```

Purging never fails or slows the request that caused it: a queue error is logged and swallowed. An offering change that is committed by the API process purges `bound:<siteId>`. Below: what the renderer stub received from the real worker (`gaps-26` to `gaps-29`).

*Capture `gaps-26-purge-after-offering-change.json`. An offering's price changed through the API.*

```
[
  {
    "path": "/api/revalidate",
    "authorization": "Bearer <revalidate-secret-placeholder>",
    "answered": 200,
    "body": {
      "tags": [
        "bound:dd9b1453-82df-482c-b092-742e7a04e1be"
      ]
    }
  }
]
```

*Capture `gaps-27-purge-after-address-change.json`. Address changed: both the old and the new `host:` tag.*

```
[
  {
    "path": "/api/revalidate",
    "authorization": "Bearer <revalidate-secret-placeholder>",
    "answered": 200,
    "body": {
      "tags": [
        "site:dd9b1453-82df-482c-b092-742e7a04e1be",
        "bound:dd9b1453-82df-482c-b092-742e7a04e1be",
        "host:glow-salon.sites.example.test",
        "host:glow-salon-lekki.sites.example.test"
      ]
    }
  }
]
```

*Capture `gaps-28-purge-retried-after-500.json`. The stub answered 500 once; the same job came again 6 s later.*

```
[
  {
    "path": "/api/revalidate",
    "authorization": "Bearer <revalidate-secret-placeholder>",
    "answered": 500,
    "body": {
      "tags": [
        "site:dd9b1453-82df-482c-b092-742e7a04e1be",
        "bound:dd9b1453-82df-482c-b092-742e7a04e1be",
        "host:glow-salon-lekki.sites.example.test",
        "host:glow-salon.sites.example.test"
      ]
    }
  },
  {
    "path": "/api/revalidate",
    "authorization": "Bearer <revalidate-secret-placeholder>",
    "answered": 200,
    "body": {
      "tags": [
        "site:dd9b1453-82df-482c-b092-742e7a04e1be",
        "bound:dd9b1453-82df-482c-b092-742e7a04e1be",
        "host:glow-salon-lekki.sites.example.test",
        "host:glow-salon.sites.example.test"
      ]
    }
  }
]
```

*Capture `gaps-29-purge-after-delete.json`. Site deleted.*

```
[
  {
    "path": "/api/revalidate",
    "authorization": "Bearer <revalidate-secret-placeholder>",
    "answered": 200,
    "body": {
      "tags": [
        "site:dd9b1453-82df-482c-b092-742e7a04e1be",
        "bound:dd9b1453-82df-482c-b092-742e7a04e1be",
        "host:glow-salon-lekki.sites.example.test",
        "host:glow-salon.sites.example.test"
      ]
    }
  }
]
```

## 9. Rate limiting

*Capture `29-rate-limited.json`. The API ran with SITE_RENDERER_RATE_PER_MINUTE=25 for this capture (production default 600). Statuses until the limit: 25 x 200 then 429.*

```
HTTP 429
retry-after: 60
{
  "error": {
    "code": "rate_limited",
    "message": "Too many requests from this renderer key."
  }
}
```

Wrong renderer keys are limited separately (20 a minute per client address):

*Capture `gaps-23-by-host-wrong-key-rate-limited-429.json`. The 21st wrong key within a minute.*

```
GET /api/v1/public/sites/by-host?host=glow-salon.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 429
retry-after: 60
content-type: application/json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many failed attempts."
  }
}
```

## 10. Differences from the contract draft, and open points

| Point | What the API does |
|---|---|
| `bound.reviews`, `bound.hours`, `bound.contact` | Returned empty/null (no tenant-level source exists). The contract defines these as fall-back-to-spec, so nothing breaks, but live reviews and live hours are not available until their sources exist |
| Form entries `POST /public/sites/{siteId}/collections/{key}/entries` | Built after this milestone: see `fe-integration-guide-site-builder-collections.md` |
| `plan.poweredByRequired` | always `false` (the mark is removed for every site; the key is kept for the contract) |
| `suspension.reason` `owner_paused` | never sent yet |
| Chat credentials | stamped when the spec is **served** (the stored, immutable version is untouched). Same result as "written at publish": the renderer never sees a spec without the platform's credentials, and a rotated key reaches already-published sites |
| Preview token endpoint response | `{"data": {"url", "expiresAt", "version_id"}}` (the tenant API wraps in `data`); the contract draft showed it unwrapped |

## 11. Verification

| Claim | Status |
|---|---|
| 401 with no/wrong key, `invalid_host`, `site_not_found`, unpublished, published, 304, host normalisation, hosts, versions, version not found, suspended (abuse) | **verified live** (captures above) |
| Offerings bound with price, cover image, `price: null`, etag change | **verified live** (offerings seeded straight into the DB by the capture script) |
| Preview token: claims, header, lifetime, bad path, other tenant, suspended | **verified live** |
| Plan lapse in grace, offline, re-upgrade; `plan_lapse` on the tenant payload; the sweep stamping the clock | **verified live** (status set directly in the DB; the sweep job called directly, `gaps-25`) |
| Purge delivery (publish, unpublish, republish) with Bearer secret and tag list | **verified live** against a stand-in renderer |
| 429 with `Retry-After` (renderer key over its limit; repeated wrong keys) | **verified live** (limit lowered to 25 for capture 29; `gaps-23`) |
| Purge after an offering change, address change, delete; retry after a failing renderer | **verified live** against a stand-in renderer (`gaps-26` to `gaps-29`) |
| Custom-domain resolution and primary host | **verified live** in the custom-domains guide (fake DNS and TLS probe) |
| Account suspended: by-host and versions; platform takedown and its errors; the website chat key's 409s and widget refusal | **verified live** (`gaps-02` to `gaps-19`) |
| `503 preview_not_configured`, second renderer key, too-short key, kill switch not blocking live sites | **verified live** (`gaps-20` to `gaps-22`, `gaps-24`) |
| Tenant isolation of offerings, versions and preview tokens (beyond captures 17 and 19); the full back-off schedule and give-up | **automated tests only** |
