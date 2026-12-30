# FE integration guide: site bundles (chat-first Site Builder)

> **Captured from the running app** (2026-12-23 to 2026-12-30): real routing, auth and Postgres. No model, QA worker,
> Cloudinary or browser renderer unless a section says which stand-in it used. Captures are under
> `docs/fe-integration-captures/` (`site-bundle-errors/`, `site-bundle-forms/`, `site-bundle-live-data/`,
> `site-design-quality/`; files under a `gaps/` folder and `site-bundle-errors/` come from
> `tests/site_builder/capture_guide_gaps_c_bundles.py`). What could not be run is in the verification tables.

## What this is
The chat-first builder stores each site version as a *bundle* (pages of sections, one css file, one js file) instead of
the wizard's spec. The chat (`fe-integration-guide-site-chat.md`) creates those versions; this guide covers the errors
and facts that belong to the bundle itself: a stored version that no longer passes today's rules, stale writes, forms,
live business facts and sample content.

## Errors the FE must handle

All are **flat** `{code, message, ...}` bodies (no `error` wrapper). The captures below forced the state by writing a
version that breaks today's rules straight to the database: nothing in the API can store one. In real use you meet
them only when the rules become stricter after a version was saved. **A model writing unsafe content does not produce
these**: the chat job fails instead (`unsafe_output`, `invalid_output`; chat guide section 8).

### 409 stale writes: three different shapes
| Where | `code` | Extra fields | Capture |
|---|---|---|---|
| `POST /threads/{id}/messages` with an old `base_version_id` | `site_changed` | `head_version_id`, `head_version_no` | `site-chat/15-send-message-site-changed` |
| A running edit job that lost the race twice (HTTP 200 on the job; `error` event) | `site_changed` | none | `site-chat/gaps/gaps-11-edit-site-changed` |
| `POST /sites/{id}/undo` or `redo` | `stale_draft` | `current_version_id` | `site-bundle-errors/gaps-11-undo-stale-draft`, `gaps-13-redo-stale-draft` |

The chat route (verbatim from `site-chat/15`):

```json
{
  "code": "site_changed",
  "message": "The site changed since you started this edit. Reload and try again.",
  "head_version_id": "b9e15e79-1a3d-4350-af2b-7a452286fbec",
  "head_version_no": 2
}
```

Undo:

```json
{
  "code": "stale_draft",
  "message": "The site changed since you loaded it. Reload and try again.",
  "current_version_id": "<head version id>"
}
```

There is **no** `409 site_changed` with `current_version_id` over HTTP (an earlier draft of this guide showed one: it is
the internal error of the version store, which the chat routes and the engine turn into the rows above).

**UX:** do not show a raw error. Reload the site at its new head, tell the user the page changed under them, keep what
they typed and let them send it again.

### 422 `unsafe_bundle` and `invalid_bundle`: publish and preview
`POST /sites/{id}/publish` and `POST /sites/{id}/preview-token` answer these, with the same body on both, when the
stored draft no longer passes. Nothing is published and no preview link is made.

```json
{
  "code": "unsafe_bundle",
  "message": "The site content did not pass the safety check.",
  "findings": [
    {
      "rule": "event-handler-attr",
      "page": "/",
      "section_id": "hero",
      "message": "'onerror' attributes run script and are not allowed"
    },
    {
      "rule": "js-forbidden",
      "page": "js",
      "section_id": null,
      "message": "'eval' is not allowed in a site script (it can run or build code the scan cannot read)"
    }
  ]
}
```

```json
{
  "code": "invalid_bundle",
  "message": "The site content is not valid.",
  "errors": [
    {
      "code": "duplicate_section_id",
      "path": "pages.0.sections.1.id"
    }
  ]
}
```

At most 25 `findings` / `errors`. `errors[].code` are the contract's (`duplicate_section_id`, `total_too_large`, ...).
`findings[].page` is a page path, or `layout`, `css`, `js`, `bundle`; `section_id` is `null` for non-markup findings.
The rule names are in `docs/sop/site-bundles.md`.

**`PUT /projects/{id}/slots/{slot}` on such a draft answers a different `unsafe_bundle`**: no `findings` list, and a
technical `message` (show your own sentence, not this one):

```json
{
  "code": "unsafe_bundle",
  "message": "the result fails the safety scan (event-handler-attr): 'onerror' attributes run script and are not allowed"
}
```

(`GET /projects/{id}/slots` on a draft that breaks the *contract* (not just the scan) currently fails with a server
error instead of an answer: an open backend bug; treat a 500 there as "this draft cannot be edited".)

### 422 `version_not_restorable`
Restoring (or undoing to) a version that no longer meets today's rules. `POST /projects/{id}/versions/{version}/restore`
and `POST /sites/{id}/restore` answer the same bodies: `findings` for a failed safety scan,

```json
{
  "code": "version_not_restorable",
  "message": "That version no longer meets the current site rules.",
  "findings": [
    {
      "rule": "event-handler-attr",
      "page": "/",
      "section_id": "hero",
      "message": "'onerror' attributes run script and are not allowed"
    },
    {
      "rule": "js-forbidden",
      "page": "js",
      "section_id": null,
      "message": "'eval' is not allowed in a site script (it can run or build code the scan cannot read)"
    }
  ]
}
```

or `errors` for a broken contract:

```json
{
  "code": "version_not_restorable",
  "message": "That version no longer meets the current site rules.",
  "errors": [
    {
      "code": "duplicate_section_id",
      "path": "pages.0.sections.1.id"
    }
  ]
}
```

**Trap:** `POST /sites/{id}/undo` puts scan findings under **`errors`**, not `findings`
(`site-bundle-errors/gaps-10-undo-not-restorable`):

```json
{
  "code": "version_not_restorable",
  "message": "That version no longer meets the current site rules.",
  "errors": [
    {
      "rule": "event-handler-attr",
      "page": "/",
      "section_id": "hero",
      "message": "'onerror' attributes run script and are not allowed"
    },
    {
      "rule": "js-forbidden",
      "page": "js",
      "section_id": null,
      "message": "'eval' is not allowed in a site script (it can run or build code the scan cannot read)"
    }
  ]
}
```

### 503 `parts_runtime_unavailable`
Publishing a chat-built site while the server cannot tell which parts-runtime build to pin (outside dev and test: no `SITE_PARTS_HASH` and the renderer's manifest cannot be read). Nothing was published. Real response (captured live, `docs/fe-integration-captures/site-chat/61-publish-parts-runtime-unavailable.json`; the full guide section is "Publishing a chat-built site" in `fe-integration-guide-site-chat.md`):
```
HTTP 503
{
  "code": "parts_runtime_unavailable",
  "message": "Publishing is unavailable right now. Please try again later."
}
```
**UX:** show the message as it is, as a temporary problem on the platform's side; keep Publish enabled; do not auto-retry in a loop and do not tell the owner their site is broken. No `retryable` flag, no `Retry-After`.

## Field-nesting traps (captured)
- A publish adds a **system version** (`note: "Published"`) on top of the draft. `GET /sites/{id}/versions` carries
  `base_version_id` and `parts_hash` (null until published); **`GET /projects/{id}/versions` carries neither** and has
  `message_id` instead. First entry of each (`site-bundle-live-data/gaps/gaps-03` and `gaps-04`):

```json
{
  "id": "<uuid>",
  "version_no": 2,
  "author_type": "system",
  "author_user_id": null,
  "source": "direct",
  "parent_version_id": "<uuid>",
  "note": "Published",
  "summary": null,
  "schema_version": 1,
  "spec_bytes": 441,
  "base_version_id": "<uuid>",
  "parts_hash": "abc123def456",
  "is_draft": true,
  "is_published": true,
  "created_at": "2026-12-30T12:47:20.505292+01:00"
}
```

```json
{
  "id": "<uuid>",
  "version_no": 2,
  "author_type": "system",
  "source": "direct",
  "parent_version_id": "<uuid>",
  "message_id": null,
  "note": "Published",
  "summary": null,
  "is_draft": true,
  "is_published": true,
  "created_at": "2026-12-30T12:47:20.505292+01:00"
}
```

- The public by-host payload always has the `spec`, `bundle` and `partsHash` keys: a chat-built site has `spec: null`,
  a wizard site has `bundle: null` and `partsHash: null`. Cut to the telling keys (`gaps-01`, `gaps-02`; documents replaced
  by a marker, `partsHash` is a placeholder value set for the capture):

```json
{
  "state": "published",
  "spec": null,
  "bundle": "<the bundle document: assets, css, js, layout, meta, pages, version>",
  "partsHash": "abc123def456"
}
```

```json
{
  "state": "published",
  "spec": "<the spec document: chat, commerce, contact, footer, headerCta, meta, nav, pages, schema_version, slug, theme>",
  "bundle": null,
  "partsHash": null
}
```

## Forms on a chat-built site (`<luran-form>`): added 2026-12-23

> **Verified live** against the running API on a scratch Postgres (no mocks): captures in `docs/fe-integration-captures/site-bundle-forms/`
> (`tests/site_builder/capture_bundle_form_intake.py` regenerates them).
> Not verified: the real renderer posting to this API from a browser (the renderer repo's route was read, not run, for this change).

**What it is.** A page can hold `<luran-form name="enquiry" fields="name,phone,message">`. Visitors' entries land in the same
**forms inbox** as a wizard site's forms (guide: `fe-integration-guide-site-builder-collections.md`, sections 2 and 5). Nothing
for the FE to call differently: **the form's collection is created when the site is published**, one per distinct form `name`, key = the
name. **A form that is only in the draft takes no entries** (the preview draws it but does not send), and a form added after the last publish
starts working at the next publish.

What a publish now does for the forms on the pages (header and footer count too):

| Case | Result |
|---|---|
| New form name | a collection is created: title = the name with a capital (`enquiry` is `Enquiry`), `submit_label` = the form's `submit` (default `Send`), `success_message` = its `success` (default `Thank you. We will be in touch.`), `retention_days` 365, nothing required |
| Publishing again (even the same version) | nothing is duplicated; a missing row is recreated (heals a site that went live before this change) |
| A later version adds a field to the form | the field is added; the owner's label, `required` and length on fields still on the page are kept |
| A later version drops a field | removed from the collection if the form has no entries; **kept (optional) if it has entries**, so the inbox and the CSV keep that column |
| A form leaves the pages | its collection and entries stay (it is just no longer on the site) |
| The owner archived a form that is still on the page | publishing makes it **active** again |
| `submit` / `success` on the page | override the collection's `submit_label` / `success_message` at each publish when the page gives them; blank on the page keeps what the owner set in the forms list |

The collection's fields are exactly what the page draws, with the renderer's labels: `name` (text), `email`, `phone`, `message`
(textarea), `date`, `time` (**new field type `time`**, `HH:MM` 24-hour), `number`, and `select:a|b|c` is one field named `choice` (type
`select`). `fields` absent or blank means `name,phone,message`.

### The forms list now shows them (`GET /api/v1/sites/{site_id}/collections`, 200; first form, other keys trimmed)

```json
{
  "key": "enquiry",
  "kind": "form",
  "title": "Enquiry",
  "submit_label": "Send enquiry",
  "success_message": "Thanks, we will call you.",
  "status": "active",
  "retention_days": 365,
  "entry_counts": {},
  "fields": [
    {
      "name": "name",
      "type": "text",
      "label": "Name",
      "required": false,
      "maxLength": 200
    },
    {
      "name": "phone",
      "type": "phone",
      "label": "Phone",
      "required": false,
      "maxLength": 30
    },
    {
      "name": "email",
      "type": "email",
      "label": "Email",
      "required": false,
      "maxLength": 254
    },
    {
      "name": "date",
      "type": "date",
      "label": "Date",
      "required": false
    },
    {
      "name": "choice",
      "type": "select",
      "label": "Choose one",
      "choices": [
        "Cake",
        "Bread",
        "Other"
      ],
      "required": false
    },
    {
      "name": "message",
      "type": "textarea",
      "label": "Message",
      "required": false,
      "maxLength": 2000
    }
  ]
}
```

(Real response also carries `id`, `site_id`, `created_at`, `updated_at`.)

### What the renderer sends and gets (public, renderer only; the FE never calls it)

`POST /api/v1/public/sites/{site_id}/collections/enquiry/entries` with the renderer's headers. Request body as captured:

```json
{
  "fields": {
    "name": "Ada Placeholder",
    "phone": "+2348000000000",
    "email": "ada@example.com",
    "date": "2027-01-15",
    "choice": "Cake",
    "message": "A two tier cake please."
  },
  "hp": "",
  "startedAt": "2026-01-01T00:00:00Z",
  "page": "/enquiry"
}
```

Accepted, **202**:

```json
{
  "status": "received",
  "message": "Thanks, we will call you."
}
```

The `message` is the form's `success_message`, so the visitor sees the owner's `success` text. A rejected entry, **422**
(the fields are the **names that failed** and a code; values are never echoed):

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Please check the highlighted fields.",
    "details": {
      "fields": {
        "colour": "unknown_field",
        "email": "invalid_email",
        "choice": "invalid_choice"
      }
    }
  }
}
```

A form name that has no collection (for example one added to the draft and not yet published), **404**:

```json
{
  "error": {
    "code": "collection_not_found",
    "message": "That form does not exist on this site."
  }
}
```

New code `invalid_time` for a `time` field that is not `HH:MM`. (The renderer's error table shows its generic "Please check this."
for a code it does not know.)

### The owner's inbox (`GET /api/v1/sites/{site_id}/entries`, 200)

```json
{
  "data": [
    {
      "id": "0ba34e57-f826-4d40-96ce-ad71ea9f18e8",
      "collection_key": "enquiry",
      "collection_title": "Enquiry",
      "status": "new",
      "source": "form",
      "page": "/enquiry",
      "note": null,
      "is_test": false,
      "fields": {
        "name": "Ada Placeholder",
        "phone": "+2348000000000",
        "email": "ada@example.com",
        "date": "2027-01-15",
        "choice": "Cake",
        "message": "A two tier cake please."
      },
      "created_at": "2026-12-23T10:00:59.852868+00:00",
      "status_changed_at": null,
      "expires_at": "2027-12-23T10:00:59.846509+00:00"
    }
  ],
  "next_cursor": null
}
```

The CSV export (`GET .../collections/enquiry/export`, `text/csv`) header and first row as captured (a phone starting with `+` is written
with a leading `'`: the existing spreadsheet-formula guard):

```json
{
  "content_type": "text/csv; charset=utf-8",
  "first_lines": [
    "id,created_at,status,source,page,note,name,phone,email,date,choice,message",
    "0ba34e57-f826-4d40-96ce-ad71ea9f18e8,2026-12-23T10:00:59.852868+00:00,new,form,/enquiry,,Ada Placeholder,'+2348000000000,ada@example.com,2027-01-15,Cake,A two tier cake please."
  ]
}
```

### Two new ways a publish can be refused (both before anything is published)

**422 `form_fields_conflict`**: two forms with the same `name` that ask for different fields. A collection holds one field list, and the union
would accept fields one of the two forms never shows. `where` lists the pages (`the header` / `the footer` for the layout).

```json
{
  "code": "form_fields_conflict",
  "message": "Two forms on this site are both named 'enquiry' but ask for different fields (on the page /enquiry and on the page /p1). Give each form its own name, or ask for the same fields in both.",
  "form": "enquiry",
  "where": [
    "/enquiry",
    "/p1"
  ]
}
```

**UX:** show `message` as is, and offer to ask the chat to rename one form or make the fields the same. The same name with the **same** fields
on several pages is fine (one collection).

**409 `collection_limit`**: more forms than the site may have (10, counting forms the owner made in the forms list and forms removed from the
pages that still hold entries).

```json
{
  "code": "collection_limit",
  "message": "A site can have at most 10 forms, and this one would have 11. Remove a form from the pages, or delete a form you no longer use from the forms list."
}
```

**UX:** show `message`; link to the forms list so the owner can delete a form they no longer need (deleting a form deletes its entries: say so).

### Safety scan: a form name must start with a letter

A `<luran-form name>` is 1 to 40 characters of `a-z`, `0-9`, `-`, **starting with a letter** (the renderer's route and the collection key
need it). A name such as `2024` or `-x` is refused when the chat saves the version: 422 `unsafe_bundle`, finding rule `luran-part-attr`,
message "`<luran-form> needs a name of 1 to 40 characters from a-z, 0-9 and '-', starting with a letter`". When a chat job
writes one, the job fails; the body below is what publishing an already stored one answers
(`site-bundle-errors/gaps-05-publish-form-name-starts-with-digit`, forced state):

```json
{
  "code": "unsafe_bundle",
  "message": "The site content did not pass the safety check.",
  "findings": [
    {
      "rule": "luran-part-attr",
      "page": "/",
      "section_id": "hero",
      "message": "<luran-form> needs a name of 1 to 40 characters from a-z, 0-9 and '-', starting with a letter"
    }
  ]
}
```

### What republishing did (captured, `site-bundle-forms/gaps/`; list cut to key, status, field names, counts)

| Step | `GET .../collections` afterwards |
|---|---|
| Published twice (`gaps-01`) | `[{"key": "enquiry", "status": "active", "fields": ["name", "phone"], "entry_counts": {}}]` |
| The form's row deleted by hand, then published again (`gaps-02`) | `[{"key": "enquiry", "status": "active", "fields": ["name", "phone"], "entry_counts": {}}]` |
| A later version adds `email` (`gaps-03`) | `[{"key": "enquiry", "status": "active", "fields": ["name", "phone", "email"], "entry_counts": {}}]` |
| `email` dropped while the form has no entries (`gaps-04`) | `[{"key": "enquiry", "status": "active", "fields": ["name", "phone"], "entry_counts": {}}]` |
| `email` dropped after an entry used it (`gaps-05`) | `[{"key": "enquiry", "status": "active", "fields": ["name", "phone", "email"], "entry_counts": {"new": 1}}]` |
| Archived, then published with the form still on the page (`gaps-07`) | `[{"key": "enquiry", "status": "active", "fields": ["name", "phone", "email"], "entry_counts": {"new": 1}}]` |
| The form left the pages (`gaps-08`) | `[{"key": "enquiry", "status": "active", "fields": ["name", "phone", "email"], "entry_counts": {"new": 1}}]` |

A form that is only in the draft (`gaps-09`, **404**), then an unpublished and a never-published site (`gaps-10`, `gaps-11`,
**404**):

```json
{
  "error": {
    "code": "collection_not_found",
    "message": "That form does not exist on this site."
  }
}
```

```json
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

### Verification (forms)

| Claim | Status |
|---|---|
| Publish creates the form; renderer-style POST 202; owner inbox and CSV show it | verified live (captures 01 to 07) |
| 422 `validation_failed` with field codes; 404 for an unknown form | verified live (04, 05) |
| 422 `form_fields_conflict`; 409 `collection_limit` | verified live (08, 09) |
| Publishing twice does not duplicate; a missing row is healed; field add / drop rules; archived form reactivated; draft and unpublished sites take nothing | verified live (`site-bundle-forms/gaps/01` to `11`; the row deletion was forced by hand) |
| The renderer's browser form posting to a real API | **NOT verified** here (renderer route read, not run) |

## Live data for the parts (`bound`, `widget`): added 2026-12-24

The renderer's parts `<luran-whatsapp>`, `<luran-hours>`, `<luran-map>`, `<luran-chat>` draw what the by-host payload gives them. Bodies below are copied from `docs/fe-integration-captures/site-bundle-live-data/` (the real API on Postgres, `tests/site_builder/capture_bundle_live_data.py`); the `bundle` document is replaced by a marker, the site address, renderer key, tenant id and chat key are placeholders, and the WhatsApp number is a placeholder.

### Where each fact comes from (the owner's UI must offer these)
| Part | Fact | Where the owner sets it |
|---|---|---|
| `luran-whatsapp`, and the WhatsApp fallback of `luran-chat` | `bound.contact.whatsapp` | link a number under WhatsApp (already exists); the first connected number is used |
| `luran-hours` | `bound.hours` | company profile `support_hours` (existing field, one line, 120 characters) |
| `luran-map` | `bound.contact.address` | company profile `business_address` (**new**, `PUT /api/v1/tenant`, 255 characters, one line). **The dashboard form has no field for it yet** |
| `luran-chat` | `widget` | automatic: the site's own chat key, minted at publish |
| `luran-reviews` | `bound.reviews` | **nothing yet**: always empty. The part draws nothing, and the generator never places it |

A fact is served **only when a page of the site places the part that reads it**. A site with no `<luran-whatsapp>` or `<luran-chat>` carries `contact.whatsapp: null` even if the owner linked a number.

### The owner sets the address and hours (`PUT /api/v1/tenant`, 200; answer cut to the two fields changed)
```json
{ "business_address": "12 Allen Avenue, Ikeja, Lagos", "support_hours": "Mon to Sat, 9am to 6pm" }
```
The full `TenantResponse` also returns `business_address` (null when unset). Over 255 characters is **422**
(`site-bundle-live-data/gaps/gaps-05-tenant-address-too-long`; `input` replaced by a marker):

```json
{
  "detail": [
    {
      "type": "string_too_long",
      "loc": [
        "body",
        "business_address"
      ],
      "msg": "String should have at most 255 characters",
      "input": "<256 characters>",
      "ctx": {
        "max_length": 255
      }
    }
  ]
}
```

### By-host payload before the owner gave anything (`GET /public/sites/by-host`, 200; `widget` and `bound` only)
```json
{
  "state": "published",
  "widget": { "tenantId": "<tenant id>", "publicKey": "pk_live_<placeholder>" },
  "bound": {
    "offerings": [],
    "reviews": { "summary": null, "items": [] },
    "hours": null,
    "contact": { "whatsapp": null, "phone": null, "email": null, "address": null, "geo": null, "social": [] },
    "collections": []
  }
}
```

### After the owner linked WhatsApp and set the profile (same request; no republish was needed)
```json
{
  "state": "published",
  "widget": { "tenantId": "<tenant id>", "publicKey": "pk_live_<placeholder>" },
  "bound": {
    "offerings": [],
    "reviews": { "summary": null, "items": [] },
    "hours": { "timezone": "UTC", "weekly": [], "display": [ { "days": "Opening hours", "hours": "Mon to Sat, 9am to 6pm" } ] },
    "contact": { "whatsapp": "2348100000001", "phone": null, "email": null, "address": "12 Allen Avenue, Ikeja, Lagos", "geo": null, "social": [] },
    "collections": []
  }
}
```
A site that places none of these parts gets the first body's `bound` and `"widget": null`, even when the owner has all the facts (capture 04). A draft preview (`GET /public/sites/{id}/versions/{version}`) carries the same `bound` facts as live and `"widget": null` (capture 05). After an unpublish: `"state": "unpublished"`, `"widget": null`, `"bound": null` (capture 06).

### Field traps and what the FE must do
* **Hours are text, never a schedule.** `hours.weekly` is always `[]`, so there is no "open now" line, and `timezone: "UTC"` is a placeholder the part ignores. Do not show it as the business's timezone.
* **Do not preview-test the chat widget.** `widget` is `null` in every draft preview (the renderer loads no widget there); it works only on the published site.
* **Telling the owner what is missing.** The AI's reply asks the owner for a missing WhatsApp number, hours or address. The dashboard should link those words to the WhatsApp page and the company profile. `business_address` needs a dashboard field before the address advice is actionable.
* **A fact the owner clears disappears from the live site within the renderer's cache time** (the by-host `etag` changes); no republish.
* The chat widget key is public by design; never log it as a secret, and never send it to a tenant-editable field.

### Verification (live data)
| Claim | Status |
|---|---|
| By-host bodies before and after the owner's facts; site with no parts; draft preview; after unpublish | verified live (captures 01, 03, 04, 05, 06) |
| `PUT /tenant` sets `business_address` and `support_hours` | verified live (capture 02) |
| Republish heals a lost chat key (`widget: null` before, the key back after); another tenant's WhatsApp line and address never reach this site | verified live (`site-bundle-live-data/gaps/06` to `08`; the key link was removed by hand) |
| A switched-off (not lost) key is healed by a republish; the contract schema accepts every body | tests only (`tests/site_builder/test_bundle_live_data.py`), not captured |
| A real WhatsApp pairing (the capture writes the connection row the way a completed pairing does) | **NOT verified** here |
| The renderer drawing the button, hours, map and chat from these bodies in a browser | **NOT verified** here (parts read, not run) |

## Sample content is confirmed before publishing, and two new quality findings: added 2026-12-24 (stream Q3), changed 2026-12-25 (Q11)

**What it is.** A site the chat builds can carry *sample* content so the owner sees a finished layout: up to three sample
testimonials (an element marked `data-luran-sample="testimonial"`), and, since Q11, *sample pictures* (an `<img data-slot>` marked
`data-luran-sample="photo"`: a stand-in picture of a person the assistant filled because the owner said "practice" or asked for every
space). The preview (the signed editor preview, never the live site) draws a dashed outline and a "Sample: replace before publishing"
tag on a sample testimonial. **Samples do not block publishing any more** (the 2026-12-24 hard refusal `422 sample_content_present` is gone):
publishing is a **two-step flow**, so the owner always sees what is sample content and decides.

### `POST /api/v1/sites/{site_id}/publish` with a sample on the draft: step 1, `409`

No new route and no body. Captured from the running app (real FastAPI app and Postgres, no model, no QA worker; ids are labels):
`docs/fe-integration-captures/site-design-quality/01-publish-confirmation-required-sample-content.json`.

```json
{
  "code": "sample_content_confirmation_required",
  "message": "Your site still has sample content (3 sample testimonials). Sample testimonials are invented quotes, not things customers said. Publishing them as if they were real can breach advertising and consumer-protection rules, and you are responsible for everything that goes live. Replace them with real quotes or remove them. To publish anyway, confirm that you have seen this list.",
  "samples": [
    {
      "page": "/",
      "section_id": "home-proof",
      "kind": "testimonial",
      "count": 3
    }
  ],
  "counts": {
    "testimonial": 3
  },
  "draft_version_id": "<draft version id 1>",
  "confirm_with": "confirm_samples=<draft version id 1>"
}
```

* `code` is `sample_content_confirmation_required`, status **409**. It is answered **before** the quality check runs, so it is fast.
  **Nothing is published**, `has_unpublished_changes` is unchanged, and the daily publish allowance is given back.
* `samples[]` says where: `page` is a page path, or `layout` for the header and footer; `section_id` is the section's id (usable as a
  chat `selected`); `kind` is `testimonial` or `photo` (any other word a model writes comes back as written; a marker with no value is
  `content`); `count` is how many marked elements are in that section. A `photo` entry also has `slots` (the picture spaces).
  The same field appears at the **top level** of the body, like `errors` on other errors: there is no `details` wrapper.
* `counts` is the total per `kind` (`{"testimonial": 3}`): a picture shown in two sections is **one** `photo`, so use `counts`, not the sum of `count`, for headlines.
* `message` already says what to do. When a `testimonial` is among the samples it is firmer (invented quotes can breach advertising and
  consumer-protection rules; the owner is responsible for what goes live); for pictures only it is plain. Show it as is.
* `draft_version_id` is the draft this list was made from, and `confirm_with` is the query string that confirms it
  (`confirm_samples=<that id>`). **The confirmation is for that draft only** (see step 2). It is a top-level field, like `samples`.

### Step 2: the same call with `?confirm_samples=<draft_version_id>`

`POST /api/v1/sites/{site_id}/publish?confirm_samples=<draft_version_id>` (capture `02-publish-confirmed-with-samples.json`; the gate was off in this harness, so `quality_check.status` is `not_run`).
**Send back the `draft_version_id` the 409 gave you, not `true`.** The value is the id of the draft the owner looked at; `?confirm_samples=true` (or any value that is not a draft id)
confirms nothing and gets the step-1 `409` again, with the id to send. In this capture the owner had edited once after the first answer, so the id used is the second one:

```json
{
  "data": {
    "status": "published",
    "published_version_id": "<draft version id 2>"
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

### Step 2, when the draft changed after the owner looked: `409 sample_content_changed`

If the draft is not the one the confirmation names (a chat edit, an undo, a restore, a picture swap happened in between) **nothing is published**, and the answer is the new list for the new draft
(capture `05-publish-confirmation-stale-draft.json`; here the edit added a fourth testimonial):

```json
{
  "code": "sample_content_changed",
  "message": "The site changed after you looked at its sample content. Your site still has sample content (4 sample testimonials). Sample testimonials are invented quotes, not things customers said. Publishing them as if they were real can breach advertising and consumer-protection rules, and you are responsible for everything that goes live. Replace them with real quotes or remove them. Look at this list again, then confirm to publish anyway.",
  "samples": [
    {
      "page": "/",
      "section_id": "home-proof",
      "kind": "testimonial",
      "count": 4
    }
  ],
  "counts": {
    "testimonial": 4
  },
  "draft_version_id": "<draft version id 2>",
  "confirm_with": "confirm_samples=<draft version id 2>"
}
```

Same body shape as step 1 (same fields, same nesting); only `code` and the first sentence of `message` differ. If the new draft has **no** samples left, the old confirmation is simply ignored and the publish goes through.

The marks **stay in the site's data** after publishing (the next publish asks again until the owner replaces or removes the samples).
Every other check still applies after the confirmation (the quality check, the identity check, the plan): `confirm_samples` only waives this one question, for this one draft.
After the owner removes or replaces the samples (a new draft version) the plain publish call goes through with no question
(capture `03-publish-ok-after-samples-removed.json`):

```json
{
  "data": {
    "status": "published",
    "published_version_id": "<id>"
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

**UX the FE must show (an instruction, not trivia).** When publish answers `409 sample_content_confirmation_required` **or `409 sample_content_changed`**, open a dialog
titled with the `message`, list one row per `samples[]` item ("Home page, section proof: 3 sample testimonials"; for a `photo`, name the
`slots`), and offer two buttons: **"Publish anyway"** (repeats the call with `?confirm_samples=<the draft_version_id of THIS answer>`) and **"Go back"**. On `sample_content_changed` show the new list and keep the dialog open: the owner must look at it again, and "Publish anyway" now carries the new id. Do not auto-confirm,
do not remember the answer for later publishes, and do not hide the list. For testimonials the dialog must keep the message's warning
visible (it is the owner's legal exposure, not decoration).

### Four new quality findings (`quality_check.findings[]` and the 422 `qa_blocked` body)

Same finding shape as every other code (see the publish section of `fe-integration-guide-site-chat.md`). Presented through the real
`qa_findings.present` from worker-shaped records (**the QA worker itself was not run for these codes through the backend**: its report for them is
unverified until the renderer image with the new checks is deployed; capture `04-qa-findings-new-codes-presented.json`):

```json
[
  {
    "code": "QA_MOBILE_NAV_MISSING",
    "severity": "error",
    "message": "This page has many menu links and no menu button on a phone, so the links crowd the top of the screen. Put the navigation in a menu that opens from a button.",
    "page": "/"
  },
  {
    "code": "QA_SECTIONS_FEW",
    "severity": "warning",
    "message": "The home page has only a few sections. A fuller page (what you offer, how it works, questions, a closing call to action) looks more trustworthy.",
    "page": "/"
  },
  {
    "code": "QA_MOTION_IGNORES_REDUCED",
    "severity": "warning",
    "message": "Some animations keep moving for visitors who asked their phone for less motion. They should stand still for those visitors.",
    "page": "/"
  },
  {
    "code": "QA_MOTION_HIDES_CONTENT",
    "severity": "error",
    "message": "Some text or pictures never appear because an entrance animation hides them. Visitors who prefer less motion, or whose browser blocks scripts, see an empty gap.",
    "page": "/"
  }
]
```

(The capture's severities are the worker's: `QA_MOTION_HIDES_CONTENT` is an error when three or more blocks of text stay invisible and a **warning** for one or two, so the FE must read `severity` and not infer it from the code.)

* `QA_MOBILE_NAV_MISSING` is an **error** (blocks publishing): on a phone the header shows six or more internal links in the open and
  has no menu button. Offer "Fix the menu" (prefill the chat).
* `QA_SECTIONS_FEW` is a **warning**: the home page has fewer than five sections. Show it among the warnings.
* `QA_MOTION_IGNORES_REDUCED` is a **warning**: an animation keeps running although the visitor asked for less motion. Offer "Calm the animations" (prefill the chat).
* `QA_MOTION_HIDES_CONTENT` is a **warning** (one or two blocks) or an **error** (three or more; blocks publishing): text that an entrance animation never reveals. Offer "Fix the hidden content" (prefill the chat).
* The FE needs no change to render them (unknown codes already fall back to `message`).

### Other shape changes of this release

* The `design_direction` event is **unchanged** (the chosen site type is internal to the build and not sent).
* A chat-built site's header now contains a `<luran-nav>` element; nothing for the FE to do. The engine's home pages are longer
  (six or more sections), so a build costs more credits than before: a full build is an estimated 15 to 30 credits (see the SOP
  `docs/sop/site-builder-design-quality.md`); `GET /credits` and the 402 `credits_exhausted` body are unchanged.

### Verification (sample content and findings)

| Claim | Status |
|---|---|
| 409 `sample_content_confirmation_required` body (shape, `samples[]`, `counts`, `draft_version_id`), the confirmed publish (`?confirm_samples=<draft id>`), `409 sample_content_changed` when the draft moved, and the same site publishing once the samples are removed | verified against the running app (harness captures 01, 02, 05, 03; no model, no QA worker) |
| The refusal comes before the quality check (check on, worker unreachable: still the sample `409`, and `503 qa_unavailable` only after confirming); `?confirm_samples=true` (not a draft id) gets the step-1 `409` again with the id to send | verified live (`site-design-quality/gaps/01` to `03`; the bodies are the step-1 `409` above and the `503` in the chat guide) |
| The "Sample" tag and dashed outline in the editor preview | **NOT verified live** (browser-tested in luran-sites, not on staging) |
| The four new finding sentences | verified through `qa_findings.present` (capture 03); the worker's own report for these codes is **NOT verified** through the backend (the renderer's browser test sees the two motion codes on a seeded site, see the renderer SOP) |
| A model-built site really carries sample markers and `<luran-nav>` | **NOT verified live** (no Anthropic key was available in this stream; scripted-model tests only) |

## Verification table
| Claim | Status |
|---|---|
| Stale writes: `site_changed` (chat route and job), `stale_draft` (undo) | **verified live** (`site-chat/15`, `site-chat/gaps/11`, `site-bundle-errors/11`, `13` for redo); the job case uses a scripted model |
| 422 `invalid_bundle` / `unsafe_bundle` on publish, preview token and set slot | **verified live** (`site-bundle-errors/01` to `05`, `12`; stored state forced by hand) |
| 422 `version_not_restorable` (both restore routes, undo) | **verified live** (`site-bundle-errors/06` to `10`; stored state forced by hand) |
| 503 `parts_runtime_unavailable` body | **verified live** (`site-chat/61`; `ENVIRONMENT=production` with a renderer that refused the connection) |
| Public payload keys `spec`, `bundle`, `partsHash`; version dicts after a publish | **verified live** (`site-bundle-live-data/gaps/01` to `04`) |
