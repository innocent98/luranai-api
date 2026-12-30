# Site Builder: forms and the inbox (B5, collections) — frontend integration guide

> **Updated 2026-12-25 (Q6):** a form may draw a `<luran-form fields="...address...">` Delivery address box. It is an ordinary `textarea` field named `address` (`maxLength` 500). Live captures: `docs/fe-integration-guide-site-naming-checkout.md` section 3.

Every request and response below is copied from a REAL response captured against the running app
(`scripts/capture_site_collections.py`, files in `docs/fe-integration-captures/site-builder-collections/`).
The `gaps-*.json` files there (limits, refusals, spam, retry, roles) come from
`tests/site_builder/capture_guide_gaps_b_public.py`: the same app through its test client (real routing, auth,
Postgres and Redis limiters; states and dates set directly in the database). The first script empties the folder,
so run the second one after it.
Names, emails and phone numbers are obviously fake placeholders. Where something could not be exercised
live it is marked **NOT LIVE** and says where the shape came from. See the verification table at the end.

## 1. What this is

A site owner adds **forms** to their website (an enquiry, a quote or booking request, an order sheet).
Visitors fill them in on the published site; the **renderer** posts each submission to the API; the entry lands in
the owner's **inbox** in the dashboard, where they move it through a status workflow, add a private note,
export it, or delete it. Owners can also record an entry by hand (for example an order taken on WhatsApp).

Two audiences:

| Who | Calls | Auth |
|---|---|---|
| Dashboard (FE) | `/api/v1/sites/{siteId}/collections...` and `/entries...` | the owner's JWT, **tenant admin only** (entries are customers' personal data; agents and viewers get 403) |
| Renderer (server) | `POST /api/v1/public/sites/{siteId}/collections/{key}/entries` | `X-Renderer-Key`; the FE never calls it |

The tenant API answers with `{ "data": ... }`; its errors are flat `{ "code", "message", ... }`. The renderer endpoint
answers with the public envelope `{ "error": { "code", "message", "details"? } }` (luran-sites `docs/public-api.md` section 4).

> **Chat-built (bundle) sites:** their forms are created automatically when the site is published, one per `<luran-form name>`; see `fe-integration-guide-site-bundles.md`, section "Forms on a chat-built site". They appear in the lists below like any other form.

## 2. Forms (dashboard)

`GET /sites/{siteId}/collections/templates` lists ready-made forms (`enquiry`, `quote_request`, `booking_request`, `order`).
Creating from a template needs only `{"template": "enquiry"}`; you can override `key`, `title`, `submit_label`,
`success_message`, `fields` and `retention_days`, or send your own `fields` with no template.

*Capture `01-templates.json`. The ready-made forms to start from.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/templates
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": [
    {
      "template": "enquiry",
      "kind": "form",
      "title": "Send an enquiry",
      "submit_label": "Send",
      "success_message": "Thanks, we will reply soon.",
      "key": "enquiry",
      "fields": "4 fields"
    },
    {
      "template": "quote_request",
      "kind": "form",
      "title": "Request a quote",
      "submit_label": "Request a quote",
      "success_message": "Thanks, we will send you a quote soon.",
      "key": "quote",
      "fields": "5 fields"
    },
    {
      "template": "booking_request",
      "kind": "form",
      "title": "Request a booking",
      "submit_label": "Request a booking",
      "success_message": "Thanks, we will confirm your booking soon.",
      "key": "booking",
      "fields": "5 fields"
    },
    {
      "template": "order",
      "kind": "order",
      "title": "Place an order",
      "submit_label": "Place order",
      "success_message": "Thanks, we got your order and will confirm it on WhatsApp.",
      "key": "order",
      "fields": "4 fields"
    }
  ]
}
```

*Capture `02-create-form-from-template.json`. Creates the form `enquiry` with the template's fields.*

```
POST /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections
Authorization: <jwt-placeholder>
{"template": "enquiry"}

HTTP 201
content-type: application/json
{
  "data": {
    "id": "1192791a-2817-43ec-9d02-367c1c6b04dd",
    "site_id": "409821bb-2439-4289-8de2-0c47b5891e29",
    "key": "enquiry",
    "kind": "form",
    "title": "Send an enquiry",
    "submit_label": "Send",
    "success_message": "Thanks, we will reply soon.",
    "fields": [
      {
        "name": "name",
        "type": "text",
        "label": "Your name",
        "required": true,
        "maxLength": 80
      },
      {
        "name": "email",
        "type": "email",
        "label": "Email",
        "required": false,
        "maxLength": 254
      },
      {
        "name": "phone",
        "type": "phone",
        "label": "Phone or WhatsApp",
        "required": false,
        "maxLength": 30
      },
      {
        "name": "message",
        "type": "textarea",
        "label": "Your message",
        "required": true,
        "maxLength": 2000
      }
    ],
    "status": "active",
    "retention_days": 365,
    "entry_counts": {},
    "created_at": "2026-12-19T00:35:11.005379+00:00",
    "updated_at": "2026-12-19T00:35:11.005379+00:00"
  }
}
```

**Field definitions** (the same shape the renderer receives): `name` (lowercase letters, digits, `_`, starts with a letter, unique in the form),
`type` (`text | textarea | email | phone | select | checkbox | number | date | time`; `time` is `HH:MM`, added 2026-12-23 for chat-built sites), `label`, `required`, `maxLength` (text-like types;
defaults 200 / 2000 / 254 / 30, hard caps 1000 / 5000), `choices` (select only, 1-20 items of up to 80 characters). At most 20 fields per form
and 10 forms per site. `retention_days` is 7 to 3650 (default 365): entries older than that are deleted automatically. Shortening or lengthening it applies to entries already stored (their `expires_at` is recomputed from when they arrived), so shortening it can delete old entries at the next nightly job.

*Capture `03-create-form-duplicate-key.json`. A key is unique per site.*

```
POST /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections
Authorization: <jwt-placeholder>
{"template": "enquiry"}

HTTP 409
content-type: application/json
{
  "code": "collection_exists",
  "message": "This site already has a form with that key."
}
```

*Capture `04-create-form-bad-field.json`. Field names are lowercase identifiers.*

```
POST /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections
Authorization: <jwt-placeholder>
{"key": "bad", "fields": [{"name": "Name", "type": "text", "label": "x"}]}

HTTP 422
content-type: application/json
{
  "code": "validation_failed",
  "message": "fields: 'Name' is not a valid field name (lowercase letters, digits, _)",
  "field": "fields"
}
```

`GET /sites/{siteId}/collections` lists the forms with `entry_counts` per status; `PATCH /sites/{siteId}/collections/{key}` changes
`title`, `submit_label`, `success_message`, `fields`, `retention_days` or `status` (`active | archived`; an archived form leaves the site
and stops taking entries, old entries stay readable). The `key` never changes. Changing a form purges the renderer's cache.

*Capture `26-collections-with-counts.json`.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": [
    {
      "id": "1192791a-2817-43ec-9d02-367c1c6b04dd",
      "site_id": "409821bb-2439-4289-8de2-0c47b5891e29",
      "key": "enquiry",
      "kind": "form",
      "title": "Send an enquiry",
      "submit_label": "Send",
      "success_message": "Thanks, we will reply soon.",
      "status": "active",
      "retention_days": 365,
      "entry_counts": {
        "in_progress": 1,
        "new": 5
      },
      "created_at": "2026-12-19T00:35:11.005379+00:00",
      "updated_at": "2026-12-19T00:35:11.005379+00:00"
    },
    {
      "id": "d854fd03-8a85-4b3a-9262-87bb4b7e20b3",
      "site_id": "409821bb-2439-4289-8de2-0c47b5891e29",
      "key": "order",
      "kind": "order",
      "title": "Place an order",
      "submit_label": "Place order",
      "success_message": "Thanks, we got your order and will confirm it on WhatsApp.",
      "status": "active",
      "retention_days": 90,
      "entry_counts": {
        "new": 1
      },
      "created_at": "2026-12-19T00:35:11.115961+00:00",
      "updated_at": "2026-12-19T00:35:11.115961+00:00"
    }
  ]
}
```

*Capture `31-form-update.json`.*

```
PATCH /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry
Authorization: <jwt-placeholder>
{"title": "Ask us anything", "retention_days": 30}

HTTP 200
content-type: application/json
{
  "data": {
    "id": "1192791a-2817-43ec-9d02-367c1c6b04dd",
    "site_id": "409821bb-2439-4289-8de2-0c47b5891e29",
    "key": "enquiry",
    "kind": "form",
    "title": "Ask us anything",
    "submit_label": "Send",
    "success_message": "Thanks, we will reply soon.",
    "status": "active",
    "retention_days": 30,
    "entry_counts": {},
    "created_at": "2026-12-19T00:35:11.005379+00:00",
    "updated_at": "2026-12-19T00:35:11.437217+00:00"
  }
}
```

*Capture `32-form-delete-with-entries.json`. Deletes the form and every entry sent to it.*

```
DELETE /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/order
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "deleted": true,
    "entries_deleted": 1
  }
}
```


**UX consequence (instruct the user before deleting):** deleting a form deletes **every entry ever sent to it**, immediately, with no undo.
Show the count (`entry_counts`) in the confirmation. Deleting a single entry (`DELETE /entries/{id}`) is just as final.

## 3. What the renderer receives

`GET /public/sites/by-host` now carries the site's active forms in `bound.collections` (before this release it was always `[]`):

*Capture `06-by-host-serves-the-forms.json`. `bound.collections` is what the renderer builds the form blocks from.*

```
GET /api/v1/public/sites/by-host?host=glow-salon-4.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
cache-control: no-cache
content-type: application/json
{
  "bound": {
    "collections": [
      {
        "key": "enquiry",
        "title": "Send an enquiry",
        "submitLabel": "Send",
        "successMessage": "Thanks, we will reply soon.",
        "fields": [
          {
            "name": "name",
            "type": "text",
            "label": "Your name",
            "required": true,
            "maxLength": 80
          },
          {
            "name": "email",
            "type": "email",
            "label": "Email",
            "required": false,
            "maxLength": 254
          },
          {
            "name": "phone",
            "type": "phone",
            "label": "Phone or WhatsApp",
            "required": false,
            "maxLength": 30
          },
          {
            "name": "message",
            "type": "textarea",
            "label": "Your message",
            "required": true,
            "maxLength": 2000
          }
        ]
      },
      {
        "key": "order",
        "title": "Place an order",
        "submitLabel": "Place order",
        "successMessage": "Thanks, we got your order and will confirm it on WhatsApp.",
        "fields": [
          {
            "name": "name",
            "type": "text",
            "label": "Your name",
            "required": true,
            "maxLength": 80
          },
          {
            "name": "phone",
            "type": "phone",
            "label": "WhatsApp number",
            "required": true,
            "maxLength": 30
          },
          {
            "name": "items",
            "type": "textarea",
            "label": "What would you like?",
            "required": true,
            "maxLength": 2000
          },
          {
            "name": "address",
            "type": "text",
            "label": "Delivery address",
            "required": false,
            "maxLength": 300
          }
        ]
      }
    ]
  },
  "...": "the rest of the by-host body is unchanged"
}
```

## 4. The public submit endpoint (renderer only; the FE documents it so the form block and the dashboard agree)

`POST /public/sites/{siteId}/collections/{key}/entries` with headers `X-Renderer-Key`, `X-Luran-Client-Ip` (the visitor's IP, required, must be a valid IPv4/IPv6),
`X-Luran-Host` (required: one of the site's hosts) and optional `Idempotency-Key`. Body: `{fields, hp?, startedAt?, page?, turnstileToken?}`;
unknown top-level keys are 422. Limits: body 16 KiB; **5 a minute and 30 a day per visitor per site** (a visitor is an IPv4 address or an IPv6 /64), **200 stored entries a day per form**: the form's limit is charged only for an entry that will really be stored, so honeypot hits, too-fast and invalid submissions never use it up. When it is reached the answer is the same `429 rate_limited` (retry 300 s), the owner's audit log gets one `site_form_capped` notice a day (no visitor data), and a Redis outage on that limiter also answers 429 (retry 60 s) rather than lifting the cap. A form holding 20,000 entries answers 429 with retry 3600 s; spam entries do not count toward that, and are deleted after 30 days. **One visitor may also use only 10% of a form's day (`SITE_FORM_VISITOR_SHARE_PERCENT`): 20 entries per form per day, then `429`** (`gaps-16`). All these 429s have the same body; only `retryAfterSeconds` differs (captures in section 4b).

*Capture `07-submit-accepted.json`. The only success shape. The entry is stored encrypted.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.50
X-Luran-Host: glow-salon-4.sites.example.test
{"fields": {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"}, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact"}

HTTP 202
cache-control: no-store
content-type: application/json
{
  "status": "received",
  "message": "Thanks, we will reply soon."
}
```

The **only** success is `202` with that body (`message` is the form's `success_message`). A honeypot hit (`hp` not empty) and a submission within
2 seconds of `startedAt` (a renderer-signed time, see 4a) get exactly the same `202` and are **not stored**, so a bot learns nothing:

*Capture `09-submit-honeypot-looks-accepted.json`. Same 202 and body as a real submission; nothing is stored.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.50
X-Luran-Host: glow-salon-4.sites.example.test
{"fields": {"name": "Bot", "message": "hi"}, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact", "hp": "http://spam.example"}

HTTP 202
cache-control: no-store
content-type: application/json
{
  "status": "received",
  "message": "Thanks, we will reply soon."
}
```

*Capture `08-submit-validation-failed.json`. Codes per field; submitted values are never echoed back.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.50
X-Luran-Host: glow-salon-4.sites.example.test
{"fields": {"name": "", "email": "nope", "extra": "x"}, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact"}

HTTP 422
content-type: application/json
{
  "error": {
    "code": "validation_failed",
    "message": "Please check the highlighted fields.",
    "details": {
      "fields": {
        "extra": "unknown_field",
        "name": "required",
        "email": "invalid_email",
        "message": "required"
      }
    }
  }
}
```

Field codes: `required`, `too_long`, `too_short`, `invalid_email`, `invalid_phone`, `invalid_choice`, `invalid_number`, `invalid_date`, `invalid_time`, `unknown_field`.
`too_short` and `captcha_failed` are never produced yet. Submitted values are never echoed back.

*Capture `10-submit-unknown-field-at-top-level.json`. Unknown request keys are 422.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.50
X-Luran-Host: glow-salon-4.sites.example.test
{"fields": {"name": "A", "message": "m"}, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact", "surprise": 1}

HTTP 422
content-type: application/json
{
  "error": {
    "code": "validation_failed",
    "message": "Please check the highlighted fields.",
    "details": {
      "fields": {
        "surprise": "unknown_field"
      }
    }
  }
}
```

*Capture `11-submit-wrong-host.json`. The host must be one of the site's hosts.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.50
X-Luran-Host: evil.example.com
{"fields": {"name": "A", "message": "m"}, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact"}

HTTP 404
content-type: application/json
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

*Capture `12-submit-missing-host.json`. X-Luran-Host is required.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.50
{"fields": {"name": "A", "message": "m"}, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact"}

HTTP 400
content-type: application/json
{
  "error": {
    "code": "invalid_request",
    "message": "X-Luran-Host must be the site's host."
  }
}
```

*Capture `13-submit-bad-renderer-key.json`.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.50
X-Luran-Host: glow-salon-4.sites.example.test
{"fields": {"name": "A", "message": "m"}, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact"}

HTTP 401
content-type: application/json
{
  "error": {
    "code": "unauthorized",
    "message": "Missing or invalid renderer key."
  }
}
```

*Capture `14-submit-unknown-form.json`.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/missing/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.50
X-Luran-Host: glow-salon-4.sites.example.test
{"fields": {"name": "A"}}

HTTP 404
content-type: application/json
{
  "error": {
    "code": "collection_not_found",
    "message": "That form does not exist on this site."
  }
}
```

*Capture `15-submit-too-large.json`. The body limit is 16 KiB.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.50
X-Luran-Host: glow-salon-4.sites.example.test
{"fields": {"name": "A", "message": "<20000 characters>"}, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact"}

HTTP 413
content-type: application/json
{
  "error": {
    "code": "payload_too_large",
    "message": "The submission is too large."
  }
}
```

*Capture `16-submit-wrong-media-type.json`. Must be application/json.*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
Content-Type: application/x-www-form-urlencoded

HTTP 415
{
  "error": {
    "code": "unsupported_media_type",
    "message": "Send application/json."
  }
}
```

*Capture `17-submit-rate-limited.json`. The 6th submission in a minute from one visitor (limit 5 a minute).*

```
POST /api/v1/public/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.99
X-Luran-Host: glow-salon-4.sites.example.test
{"fields": {"name": "Visitor 6", "message": "hello there"}, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact"}

HTTP 429
retry-after: 300
content-type: application/json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many submissions. Try again in a few minutes.",
    "details": {
      "retryAfterSeconds": 300
    }
  }
}
```

A site that is unpublished, suspended, whose account is suspended, or whose plan lapsed past the grace period answers `404 site_not_found` (no leak): `gaps-01` to `gaps-04`, all with this body.

*Capture `gaps-04-submit-unpublished-404.json`. Site unpublished.*

```
POST /api/v1/public/sites/0cfaf04d-e241-4ce5-b5c6-0d8ab2521b10/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 198.51.0.5
X-Luran-Host: glow-salon.sites.example.test
{"fields": {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"}, "startedAt": "2026-01-01T00:00:00Z", "page": "/contact"}

HTTP 404
content-type: application/json
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

A retried submission is stored once (same visitor and content, with the same page load or the same `Idempotency-Key`, inside a 5-minute window; a key never matches another visitor or other content; a later identical entry is stored as a new one) and answers the same `202`.

*Capture `gaps-06-submit-retried-same-202.json`. The second send of the same submit; `gaps-05` is the first, identical.*

```
POST /api/v1/public/sites/00a5f0bc-61be-4aba-b888-449da76c0356/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.60
X-Luran-Host: glow-salon.sites.example.test
Idempotency-Key: capture-retry-key-1
{"fields": {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"}, "startedAt": "2026-01-01T00:00:00Z", "page": "/contact"}

HTTP 202
cache-control: no-store
content-type: application/json
{
  "status": "received",
  "message": "Thanks, we will reply soon."
}
```

*Capture `gaps-07-inbox-after-retry.json`. One entry.*

```
GET /api/v1/sites/00a5f0bc-61be-4aba-b888-449da76c0356/entries
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": [
    {
      "id": "1a97dd09-f2b8-4590-a75d-a81c625b6409",
      "collection_key": "enquiry",
      "collection_title": "Send an enquiry",
      "status": "new",
      "source": "form",
      "page": "/contact",
      "note": null,
      "is_test": false,
      "fields": {
        "name": "Ada Example",
        "email": "ada@example.com",
        "message": "Do you do weddings?"
      },
      "created_at": "2026-12-30T11:49:02.385925+00:00",
      "status_changed_at": null,
      "expires_at": "2027-12-30T11:49:02.381824+00:00"
    }
  ],
  "next_cursor": null
}
```

Entries with three or more links in their text are stored with status `spam` (the visitor still gets `202`; the owner can read them).

*Capture `gaps-09-inbox-spam-filter.json`.*

```
GET /api/v1/sites/00a5f0bc-61be-4aba-b888-449da76c0356/entries?status=spam
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": [
    {
      "id": "985e4db4-720a-4838-af86-b3334fc5d8d3",
      "collection_key": "enquiry",
      "collection_title": "Send an enquiry",
      "status": "spam",
      "source": "form",
      "page": "/contact",
      "note": null,
      "is_test": false,
      "fields": {
        "name": "Seo Example",
        "email": "seo@example.com",
        "message": "See http://one.example http://two.example http://three.example"
      },
      "created_at": "2026-12-30T11:49:02.440228+00:00",
      "status_changed_at": null,
      "expires_at": "2027-12-30T11:49:02.439482+00:00"
    }
  ],
  "next_cursor": null
}
```

The daily retention job removes spam after 30 days: `gaps-10` shows the inbox after it, with only the real entry left.

### 4b. The other limits, as the renderer sees them

*Capture `gaps-11-submit-form-daily-cap-429.json`. Entry 201 of the day for one form, each from a different visitor.*

```
POST /api/v1/public/sites/a568c6e1-2967-4530-8229-cc2d7acce19e/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 198.51.0.207
X-Luran-Host: glow-salon.sites.example.test
{"fields": {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"}, "startedAt": "2026-01-01T00:00:00Z", "page": "/contact"}

HTTP 429
retry-after: 300
content-type: application/json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many submissions. Try again in a few minutes.",
    "details": {
      "retryAfterSeconds": 300
    }
  }
}
```

*Capture `gaps-13-submit-limiter-down-429.json`. The form's limiter forced to fail (stands in for a Redis outage).*

```
POST /api/v1/public/sites/0ecd4780-500f-43ac-bc32-e24daa2e5f2e/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 198.51.0.209
X-Luran-Host: glow-salon.sites.example.test
{"fields": {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"}, "startedAt": "2026-01-01T00:00:00Z", "page": "/contact"}

HTTP 429
retry-after: 60
content-type: application/json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many submissions. Try again in a few minutes.",
    "details": {
      "retryAfterSeconds": 60
    }
  }
}
```

*Capture `gaps-14-submit-form-full-429.json`. Stored-entry cap lowered from 20,000 to 1 for the capture.*

```
POST /api/v1/public/sites/0ecd4780-500f-43ac-bc32-e24daa2e5f2e/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 198.51.0.211
X-Luran-Host: glow-salon.sites.example.test
{"fields": {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"}, "startedAt": "2026-01-01T00:00:00Z", "page": "/contact"}

HTTP 429
retry-after: 3600
content-type: application/json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many submissions. Try again in a few minutes.",
    "details": {
      "retryAfterSeconds": 3600
    }
  }
}
```

*Capture `gaps-15-submit-same-ipv6-64-429.json`. 6th in a minute, each from a different address inside one IPv6 /64.*

```
POST /api/v1/public/sites/0e0520a9-8c94-4f4e-99b4-2640b29a0f99/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 2001:db8:1:2:ffff::9
X-Luran-Host: glow-salon.sites.example.test
{"fields": {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"}, "startedAt": "2026-01-01T00:00:00Z", "page": "/contact"}

HTTP 429
retry-after: 300
content-type: application/json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many submissions. Try again in a few minutes.",
    "details": {
      "retryAfterSeconds": 300
    }
  }
}
```

*Capture `gaps-16-submit-visitor-share-of-one-form-429.json`. Entry 21 of the day from one visitor to one form.*

```
POST /api/v1/public/sites/0e0520a9-8c94-4f4e-99b4-2640b29a0f99/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.70
X-Luran-Host: glow-salon.sites.example.test
{"fields": {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"}, "startedAt": "2026-01-01T00:00:00Z", "page": "/contact"}

HTTP 429
retry-after: 300
content-type: application/json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many submissions. Try again in a few minutes.",
    "details": {
      "retryAfterSeconds": 300
    }
  }
}
```

*Capture `gaps-17-submit-visitor-day-limit-429.json`. Request 31 of the day from one visitor to one site, across two forms.*

```
POST /api/v1/public/sites/0e0520a9-8c94-4f4e-99b4-2640b29a0f99/collections/order/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.70
X-Luran-Host: glow-salon.sites.example.test
{"fields": {"name": "Ada Example", "phone": "+2348000000000", "order": "Two boxes"}, "startedAt": "2026-01-01T00:00:00Z", "page": "/contact"}

HTTP 429
retry-after: 300
content-type: application/json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many submissions. Try again in a few minutes.",
    "details": {
      "retryAfterSeconds": 300
    }
  }
}
```

The owner's audit log gets one notice however many submissions are refused (`gaps-12`, read from the database after two refusals):

```
[
  {
    "action": "site_form_capped",
    "resource_type": "site_collection",
    "changes": {
      "description": "The form 'enquiry' reached its daily limit of submissions",
      "severity": "medium",
      "performed_by_type": "system",
      "performed_by_id": null,
      "performed_by_name": "Site Builder",
      "metadata": {
        "site_id": "a568c6e1-2967-4530-8229-cc2d7acce19e",
        "collection_key": "enquiry",
        "daily_limit": 200
      }
    }
  }
]
```


### 4a. `startedAt` is signed by the renderer (2026-12-19)

**What it is, in the FE's terms.** The form on a published site must not send a time it made up. When the form appears, the site's own page calls `GET /_luran/forms/<key>/start` on the site's host; the renderer answers `{"startedAt": "<epoch>.<22 characters>"}`. The form waits at least 2.5 seconds after that, then sends the value unchanged as `startedAt` in the submit. **This is renderer code, not dashboard code**: the dashboard never sends it. The dashboard FE only needs the consequences below. The value is bound to the site and the form key, expires after 2 hours, and it can be reused by any client until then (it is a speed bump, not a one-use token), and cannot be edited (any change gives `invalid`).

**Wire format.** `startedAt` is still one string field (max 40 characters). New: `"1797687302.pyS3OyUdr0N0VVpNdCRubF"`. Old (still read): an ISO time such as `"2026-12-18T10:14:12Z"`. A missing or old-format value is **not** an error: the answer is the same `202`. What differs is whether the entry is stored:

| API mode (`SITE_FORM_STARTED_AT_MODE`) | valid signed time, 2 s or more old | signed but under 2 s | old ISO time or none | tampered, wrong form, expired, from the future |
|---|---|---|---|---|
| `monitor` (default) | stored | not stored | stored (old advisory rule applies to an ISO time) | stored, a warning is logged |
| `enforce` | stored | not stored | **not stored** | **not stored** |

**UX consequences the FE must surface.**
* A visitor who submits in under about 3 seconds, or whose page was open for more than 2 hours without a reload, sees the normal success message but **nothing is saved** in `enforce` mode. This is by design (a bot must learn nothing). The renderer waits out 3 s before sending and fetches a fresh time after 1 hour, so a real person is not caught.
* If the `start` call fails, the form shows a generic error and sends nothing. It never sends an unsigned submit.
* Do not use "the visitor saw a 202" as proof an entry exists. In the dashboard, the inbox is the only truth. A site owner who tests their own form by submitting instantly will see nothing arrive: tell them to wait a few seconds.

**Field-nesting trap.** `startedAt` is a top-level field of the submit body (next to `fields`, `page`, `hp`), never inside `fields`. The signed value is **not** a timestamp the FE can read or compare: treat it as opaque.

*Capture `enforce-09-renderer-start.json`. The renderer's own call, made by the form when it appears (real renderer, real API).*

```
GET /_luran/forms/enquiry/start
Host: glow-salon.localhost
Sec-Fetch-Site: same-origin

HTTP 200
cache-control: no-store
content-type: application/json
x-robots-tag: noindex
{
  "startedAt": "1797687312.k35KQEmFcfMqyppPnKpqSE"
}
```
*Capture `enforce-01-signed-accepted.json`. A signed time 10 seconds old: stored (`entries_stored_by_this_request` is 1 in the capture).*

```
POST /api/v1/public/sites/f4352f6b-18db-4b66-9161-7c725b4e3e30/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.11
X-Luran-Host: glow-salon.localhost
{"fields": {"name": "Visitor 11", "message": "hello there"}, "page": "/contact", "startedAt": "1797687302.pyS3OyUdr0N0VVpNdCRubF"}

HTTP 202
cache-control: no-store
content-type: application/json
{
  "status": "received",
  "message": "Thanks, we will reply soon."
}
```
*Capture `enforce-02-signed-too-fast.json`. Signed just now: the same `202`, not stored (`entries_stored_by_this_request` is 0).*

```
POST /api/v1/public/sites/f4352f6b-18db-4b66-9161-7c725b4e3e30/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.12
X-Luran-Host: glow-salon.localhost
{"fields": {"name": "Visitor 12", "message": "hello there"}, "page": "/contact", "startedAt": "1797687312.k35KQEmFcfMqyppPnKpqSE"}

HTTP 202
cache-control: no-store
content-type: application/json
{
  "status": "received",
  "message": "Thanks, we will reply soon."
}
```
*Capture `enforce-05-tampered-backdated.json`. A bot backdated the time by an hour and kept the mac: the same `202`; in `enforce` not stored, in `monitor` stored with a warning in the API log (`monitor-05-tampered-backdated.json`).*

```
POST /api/v1/public/sites/f4352f6b-18db-4b66-9161-7c725b4e3e30/collections/enquiry/entries
X-Renderer-Key: <renderer-key-placeholder>
X-Luran-Client-Ip: 203.0.113.15
X-Luran-Host: glow-salon.localhost
{"fields": {"name": "Visitor 15", "message": "hello there"}, "page": "/contact", "startedAt": "1797683612.uLfrJ2w7yWZF8rh4PU9mm1"}

HTTP 202
cache-control: no-store
content-type: application/json
{
  "status": "received",
  "message": "Thanks, we will reply soon."
}
```
*Captures `enforce-10` and `enforce-11`. Through the real renderer: the same signed time sent at once is dropped, and 3 seconds later it is stored. This proves the renderer's JavaScript signature is accepted by the API's Python check.*

```
POST /_luran/forms/enquiry
Host: glow-salon.localhost
<the form's fields, startedAt from the capture above, page>

HTTP 202
cache-control: no-store
content-type: application/json
{
  "status": "received",
  "message": "Thanks, we will reply soon."
}
```
```
POST /_luran/forms/enquiry
Host: glow-salon.localhost
<the form's fields, startedAt from the capture above, page>

HTTP 202
cache-control: no-store
content-type: application/json
{
  "status": "received",
  "message": "Thanks, we will reply soon."
}
```

*Note: the captures were taken when the age limit was 24 hours; it is now 2 hours (`SITE_FORM_STARTED_AT_MAX_AGE_S`). The "signed 2 days ago" case is refused under either limit, and the form now waits 3 s (the captures slept 3 s too). The 2-hour value itself is covered by tests, not re-captured.*

**What each case did, read from the owner's inbox after each request (captures `monitor-NN-*.json` and `enforce-NN-*.json`):**

| Case | HTTP | Stored in `monitor` | Stored in `enforce` |
|---|---|---|---|
| `signed-accepted` | 202 | 1 | 1 |
| `signed-too-fast` | 202 | 0 | 0 |
| `legacy-iso-time` | 202 | 1 | 0 |
| `no-started-at` | 202 | 1 | 0 |
| `tampered-backdated` | 202 | 1 | 0 |
| `signed-for-another-form` | 202 | 1 | 0 |
| `signed-too-old` | 202 | 1 | 0 |
| `signed-from-the-future` | 202 | 1 | 0 |
| `renderer-submit-too-fast` | 202 | 0 | 0 |
| `renderer-submit-after-3s` | 202 | 1 | 1 |

## 5. The inbox (dashboard)

Entry fields: `id`, `collection_key`, `collection_title`, `status` (`new | read | in_progress | done | spam | archived`), `source` (`form | whatsapp | manual`),
`page` (the path the visitor was on), `note` (the owner's private note, max 2000), `is_test`, `fields` (what the visitor sent, keyed by field name),
`created_at`, `status_changed_at` (null until the status first changes), `expires_at` (when retention deletes it). All times are UTC.

`GET /sites/{siteId}/entries?collection=<key>&status=<status>&limit=<1-100, default 25>&cursor=<next_cursor>`: newest first.
Pagination is **cursor-based**: send back the `next_cursor` of the previous page; it is `null` on the last page. An unknown form key is 404, a bad cursor or status is 422.

*Capture `18-inbox-list.json`. Newest first.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/entries
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": [
    {
      "id": "e7807ab0-d889-45e8-996d-54e38dfe3bf5",
      "collection_key": "enquiry",
      "collection_title": "Send an enquiry",
      "status": "new",
      "source": "form",
      "page": "/contact",
      "note": null,
      "is_test": false,
      "fields": {
        "name": "Visitor 4",
        "message": "hello there"
      },
      "created_at": "2026-12-19T00:35:11.270934+00:00",
      "status_changed_at": null,
      "expires_at": "2027-12-19T00:35:11.270557+00:00"
    }
  ],
  "next_cursor": null,
  "note": "(trimmed: the list has more entries)"
}
```

*Capture `19-inbox-page-1.json`. limit=2.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/entries?limit=2
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": "2 entries",
  "next_cursor": "MjAyNi0xMi0xOVQwMDozNToxMS4yNTgzNjMrMDA6MDB8NWRjNzA2NWQtNDZiYy00MmY0LWE4ZjItZjc2YzA5ZWE0YzVj"
}
```

*Capture `20-inbox-page-2.json`. The cursor from page 1.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/entries?limit=2&cursor=MjAyNi0xMi0xOVQwMDozNToxMS4yNTgzNjMrMDA6MDB8NWRjNzA2NWQtNDZiYy00MmY0LWE4ZjItZjc2YzA5ZWE0YzVj
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": "2 entries",
  "next_cursor": "MjAyNi0xMi0xOVQwMDozNToxMS4yMzQ2ODUrMDA6MDB8OTZjM2Y2NTctYjQzNS00MWYxLWIxOGEtMTRiY2ViYjcwZmU4"
}
```

*Capture `21-inbox-get-entry.json`.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/entries/81ffcbd6-2425-4243-888a-5b3582e365a0
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "81ffcbd6-2425-4243-888a-5b3582e365a0",
    "collection_key": "enquiry",
    "collection_title": "Send an enquiry",
    "status": "new",
    "source": "form",
    "page": "/contact",
    "note": null,
    "is_test": false,
    "fields": {
      "name": "Ada Example",
      "email": "ada@example.com",
      "message": "Do you do weddings?"
    },
    "created_at": "2026-12-19T00:35:11.156229+00:00",
    "status_changed_at": null,
    "expires_at": "2027-12-19T00:35:11.155001+00:00"
  }
}
```

*Capture `22-inbox-update-status.json`.*

```
PATCH /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/entries/81ffcbd6-2425-4243-888a-5b3582e365a0
Authorization: <jwt-placeholder>
{"status": "in_progress", "note": "Called her, quote sent"}

HTTP 200
content-type: application/json
{
  "data": {
    "id": "81ffcbd6-2425-4243-888a-5b3582e365a0",
    "collection_key": "enquiry",
    "collection_title": "Send an enquiry",
    "status": "in_progress",
    "source": "form",
    "page": "/contact",
    "note": "Called her, quote sent",
    "is_test": false,
    "fields": {
      "name": "Ada Example",
      "email": "ada@example.com",
      "message": "Do you do weddings?"
    },
    "created_at": "2026-12-19T00:35:11.156229+00:00",
    "status_changed_at": "2026-12-19T00:35:11.351183+00:00",
    "expires_at": "2027-12-19T00:35:11.155001+00:00"
  }
}
```

*Capture `23-inbox-filter-by-status.json`.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/entries?status=in_progress
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": "1 entries",
  "next_cursor": null
}
```

Any status may be set from any other (it is a workflow, not a state machine). `spam` and `archived` are how the owner clears the inbox without deleting.

### Recording an entry by hand (a WhatsApp order, a phone enquiry)

`POST /sites/{siteId}/collections/{key}/entries` with `{"fields": {...}, "source": "whatsapp" | "manual", "note"?}`: validated against the form like a
visitor's, stored with status `new`. `source: "form"` is refused (422).

*Capture `24-inbox-record-whatsapp-order.json`. An order the owner took on WhatsApp.*

```
POST /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/order/entries
Authorization: <jwt-placeholder>
{"fields": {"name": "Tunde Example", "phone": "+234 800 000 0000", "items": "2 trays of puff-puff"}, "source": "whatsapp", "note": "Paid by transfer"}

HTTP 201
content-type: application/json
{
  "data": {
    "id": "182e8a18-5fb8-4d7a-bc97-5e025f8cca13",
    "collection_key": "order",
    "collection_title": "Place an order",
    "status": "new",
    "source": "whatsapp",
    "page": null,
    "note": "Paid by transfer",
    "is_test": false,
    "fields": {
      "name": "Tunde Example",
      "phone": "+234 800 000 0000",
      "items": "2 trays of puff-puff"
    },
    "created_at": "2026-12-19T00:35:11.372126+00:00",
    "status_changed_at": null,
    "expires_at": "2027-03-19T00:35:11.372123+00:00"
  }
}
```

*Capture `25-inbox-record-order-invalid.json`.*

```
POST /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/order/entries
Authorization: <jwt-placeholder>
{"fields": {"name": "T"}}

HTTP 422
content-type: application/json
{
  "code": "validation_failed",
  "message": "Please check the fields.",
  "fields": {
    "phone": "required",
    "items": "required"
  }
}
```

### Export and delete

`GET /sites/{siteId}/collections/{key}/export?format=csv|json` returns the owner's own entries for that form, oldest first, at most 10,000. CSV opens in a
spreadsheet safely (a cell starting with `=`, `+`, `-` or `@` is prefixed with `'`).

*Capture `27-export-csv.json`. Spreadsheet-safe CSV.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/export

HTTP 200
cache-control: no-store
content-disposition: attachment; filename="enquiry-entries.csv"
content-type: text/csv; charset=utf-8
id,created_at,status,source,page,note,name,email,phone,message
81ffcbd6-2425-4243-888a-5b3582e365a0,2026-12-19T00:35:11.156229+00:00,in_progress,form,/contact,"Called her, quote sent",Ada Example,ada@example.com,,Do you do weddings?
6b962bbf-833b-4053-a59a-6cfcf111492e,2026-12-19T00:35:11.221527+00:00,new,form,/contact,,Visitor 0,,,hello there
...
```

*Capture `28-export-json.json`.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/collections/enquiry/export?format=json
Authorization: <jwt-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "data": [
    {
      "id": "81ffcbd6-2425-4243-888a-5b3582e365a0",
      "collection_key": "enquiry",
      "collection_title": "Send an enquiry",
      "status": "in_progress",
      "source": "form",
      "page": "/contact",
      "note": "Called her, quote sent",
      "is_test": false,
      "fields": {
        "name": "Ada Example",
        "email": "ada@example.com",
        "message": "Do you do weddings?"
      },
      "created_at": "2026-12-19T00:35:11.156229+00:00",
      "status_changed_at": "2026-12-19T00:35:11.351183+00:00",
      "expires_at": "2027-12-19T00:35:11.155001+00:00"
    }
  ],
  "note": "(trimmed: the list has more entries)"
}
```

*Capture `30-inbox-delete-entry.json`.*

```
DELETE /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/entries/81ffcbd6-2425-4243-888a-5b3582e365a0
Authorization: <jwt-placeholder>

HTTP 204
content-type: application/json
```

*Capture `29-other-tenant-cannot-read.json`. Another tenant's site is 404, as if it did not exist.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/entries
Authorization: <jwt-placeholder>

HTTP 404
content-type: application/json
{
  "code": "site_not_found",
  "message": "Site not found"
}
```


*Capture `gaps-19-inbox-support-agent-403.json`. A support agent (a viewer gets the same, `gaps-18`).*

```
GET /api/v1/sites/63df0695-cc20-4343-8f02-d1d279aabffc/entries
Authorization: <jwt-placeholder>

HTTP 403
content-type: application/json
{
  "detail": "Not enough permissions. Tenant admin access required."
}
```

*Capture `gaps-20-create-form-switched-off-503.json`. Builder switched off.*

```
POST /api/v1/sites/63df0695-cc20-4343-8f02-d1d279aabffc/collections
Authorization: <jwt-placeholder>
{"template": "order"}

HTTP 503
content-type: application/json
{
  "code": "site_builder_disabled",
  "message": "The website builder is not available yet."
}
```

*Capture `gaps-23-delete-form-switched-off-200.json`. Deleting still works while it is off.*

```
DELETE /api/v1/sites/63df0695-cc20-4343-8f02-d1d279aabffc/collections/enquiry
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "deleted": true,
    "entries_deleted": 1
  }
}
```

## 6. Things the FE must handle or say

| Situation | What to do |
|---|---|
| Entry contains personal data | Treat it like customer data: no analytics events or console logs with `fields`; show it only to the signed-in admin |
| Deleting a form or an entry | Say it is permanent; for a form, show how many entries go with it |
| Retention | Show each form's `retention_days` and an entry's `expires_at`; say entries are deleted automatically after that |
| `spam` status | Entries are filed as spam automatically (many links); let the owner un-spam by setting `new` |
| Builder switched off (`503 site_builder_disabled`) | Creating and changing **forms** answers 503, but the inbox, export and **deleting entries or a form** keep working: the owner can always erase (`gaps-20` to `gaps-23`) |
| Plan lapse | A site past the 14-day grace period stops taking submissions (visitors see the renderer's offline page); the owner still reads and exports their entries |
| Not an admin | `403` on every route here: hide the inbox from agents and viewers (`gaps-18`, `gaps-19`) |

## 7. Verification table

| Behaviour | Status |
|---|---|
| Template list, create (template and custom), duplicate key 409, bad field 422 | verified live (captures 01-05) |
| `bound.collections` in by-host | verified live (06) |
| Public submit: 202, 422 codes, honeypot, unknown key, wrong host, missing host, bad key, unknown form, 413, 415, 429 | verified live (07-17) |
| Inbox list, cursor pages, get, status+note update, status filter | verified live (18-23) |
| Record a WhatsApp order, validation error | verified live (24-25) |
| Counts, CSV and JSON export, other tenant 404, delete entry, update and delete form | verified live (26-32) |
| Signed `startedAt` (4a): renderer `start` route, accepted, too fast, tampered, wrong form, expired, from the future, old ISO time, none, in both modes, and the real renderer's JavaScript signature accepted by the API | verified live (`site-builder-form-started-at/` captures, 11 scenarios in each mode; stored counts read from the inbox) |
| Signed `startedAt` with the second renderer key (rotation), API side | verified live (`gaps-24`, `gaps-25`; signed by the API's own helper in place of the renderer) |
| Signed `startedAt`: a real browser running the form, staging, the 12-hour refresh | **NOT LIVE**: unit tests only |
| Too-fast submit | verified live in the `startedAt` captures (section 4a) |
| Idempotent retry, spam filing, spam purge, daily and visitor limits, IPv6 /64, audit notice, suspended/unpublished/lapsed site 404, role 403, switched-off behaviour | verified live (`gaps-01` to `gaps-23`) |
| Stored-entry cap, limiter outage | verified live with the cap lowered to 1 / the limiter forced to fail (`gaps-13`, `gaps-14`) |
| Spam not counting toward the caps, rejected submissions not using up the form's day, no personal data in logs, encrypted at rest, expiry by retention period | tests only (`tests/site_builder/test_collections.py`), **NOT LIVE** |
| E-mail / WhatsApp notification to the owner when an entry arrives | **not built** (follow-up) |
| Turnstile (captcha) | **not built**: `turnstileToken` is accepted and ignored, `captcha_failed` is never returned |
