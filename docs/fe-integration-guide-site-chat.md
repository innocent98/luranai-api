# FE integration guide: Site Builder chat API (projects, threads, messages, history, images, credits)

> **Updated 2026-12-25 (Q6):** `POST /projects` now names the site after the tenant's business name (title and address), not the first prompt. No shape changed; see `docs/fe-integration-guide-site-naming-checkout.md` sections 1 and 2 (live captures, including the permanent address after publish).

> **Verified live, with stand-ins.** Every body below was captured from a running API (real routing, auth, Postgres, the
> credits ledger, Redis event streams and the SSE endpoint), by `scripts/capture_site_chat.py`, and is copied verbatim from
> `docs/fe-integration-captures/site-chat/*.json`. Re-run the script to re-derive any of it.
> Bodies labelled `gaps/...` were captured later (2026-12-30) by `tests/site_builder/capture_guide_gaps_c_chat.py`
> (real app, Postgres, the real engine runner with a scripted model) into `docs/fe-integration-captures/site-chat/gaps/`;
> ids there are labels and timestamps carry the capture machine's offset.
> **Three things were not real**, and each capture says so in its note: (1) the **generation engine** (stream S3, merged since)
> needs a model and a queue worker, which the capture run does not have, so the captures use a *scripted* engine behind the
> `JobRunner` seam (it plays the contract's events and saves a real version, but the text and sections are scripted, not
> model output) and the test-only runner that ends every job as `engine_unavailable` (some capture notes still say "stream
> S3 is not built yet": they predate its merge);
> (2) **Cloudinary** and (3) the **picture model** are stubbed (no network). Plan numbers and credit prices are
> the owner's and **can change** (the last change was 2026-12-23), so do not hard-code any number you see here.
> **The publish captures (`55` to `61`, section 4 "POST /sites/{site_id}/publish") have a fourth stand-in:** the **QA worker** is a
> local stub that answers `POST /qa` as luran-sites `docs/qa/service.md` says, serving the real worker's own reports for bundle
> sites with a deliberate defect (copied unchanged from luran-sites `docs/evidence/bundle-qa/`). The API side (the shipped
> `HttpQaGate` over a real HTTP socket, the publish route, the signing of the draft's preview link, the mapping to the
> findings below) is real. They come from `scripts/capture_site_qa_gate.py`.
> The placeholder fixtures in `tests/site_builder/fixtures/chat_api/` (ids from `0a0a0a0a-`, timestamps in 2099) are the
> mock data for the dashboard's tests; they are validated against the same models as the captures. Section 11 says how far
> to trust each part.

**Audience:** the dashboard team. **Backend branch:** `feature/site-chat-api`. **Design:**
`docs/superpowers/specs/2026-12-20-site-builder-chat-first-design.md` (sections 5.1, 5.4, 5.7, 6.1).
**Machine-readable:** `docs/openapi/site-chat.openapi.json` (OpenAPI 3.1, generated from the models).

> **`buyers_must_sign_in`** (boolean, since buyer sign-in) is on every site and project object: project list and get,
> restore, and publish `data`. See `docs/fe-integration-guide-site-buyers.md`. The captured examples below predate it;
> the shape here comes from the response model and `tests/site_builder/test_chat_api.py`, not from a new capture.

## 1. What this is, in your terms

A customer opens **Websites**, types what their business is in one box, and the AI builds the whole site; they refine
it by chatting. In API terms:

| Product word | API object | Notes |
|---|---|---|
| **Project** | a `sites` row (`id` is the same id as `/sites/{id}`) | one website; the plan's site cap counts projects |
| **Thread** | `thread` under a project | many per project; opening a project restores its threads |
| **Message** | `message` under a thread | `user` or `assistant`; stored server-side |
| **Version** | a saved state of the site | one **linear** chain per project; restore creates a NEW head |
| **Job** | one AI run (`generate`, `edit` or `image`) | started by a POST, observed by SSE (or polling) |
| **Credits** | a monthly allowance measured from real model cost | `GET /credits` |

Everything the AI does is a **job** that you watch. You never wait inside a request for the model.

## 2. Conventions (read once)

* **Base path** `/api/v1`. The routes of this guide sit beside the existing `/api/v1/sites/...` routes, which keep
  their shapes (see section 9).
* **Auth:** the same session as the rest of the dashboard: the `access_token` cookie, or `Authorization: Bearer`.
  Reads work for any staff role; **every write needs a tenant admin** (`403 {"detail": ...}` otherwise).
* **Success bodies are wrapped:** `{"data": ...}`. Paged lists add `"meta"`.
* **Errors are flat:** `{"code", "message", ...extra}`. `message` is plain English you may show. **Exceptions that are not
  flat:** `401` and the role `403` are `{"detail": "..."}`, and a malformed body is FastAPI's `422 {"detail": [...]}`
  (section 8).
* **`Idempotency-Key` is required** on the three POSTs that start a job (`POST /projects`,
  `POST /threads/{id}/messages`, `POST /projects/{id}/slots/{slot}/generate`): 8 to 80 characters of letters, digits and
  `- _ . :`. Make **one key per user action** and reuse it only to retry that same action. A retry with the same key and
  body returns the same job with **200** instead of 202 and never spends twice. A missing or malformed key is
  `422 idempotency_key_required`.
* **Ids** are UUIDs, except an upload `id` (an opaque string).
* **Kill switch:** while `SITE_BUILDER_ENABLED` is off, every route here answers `503 site_builder_disabled`.
* **Rate limits** answer `429 rate_limited` with `retry_after_seconds` and a `Retry-After` header.
* **Cross-tenant ids answer 404, never 403**, on every route: another tenant's project, thread, job or version looks
  exactly like a missing one.

## 3. The flow in one picture

```
POST /projects {prompt}                 -> 202 {site_id, thread_id, job_id, message_id}
GET  /jobs/{job_id}/events (SSE)        -> design_direction, message_delta*, section_ready*, version_saved, credits, done
   refresh the preview on section_ready / version_saved (signed preview URL: POST /sites/{id}/preview-token, unchanged)
POST /threads/{thread_id}/messages      -> 202 {job_id, message_id}      (every later request in the chat)
   ... same events ...
GET  /projects/{site_id}/versions       -> the history list;  POST .../versions/{version_id}/restore -> new head
GET  /credits                           -> the meter at the top
```

## 4. Endpoints

Every endpoint section starts with who may call it and shows live captures. The line `Fixtures:` under each names the
placeholder mock files for the same routes.

### GET /api/v1/projects

*verified live.* Any staff role. Lists the tenant's projects, **most recent activity first**.
Not paged (a plan allows a handful). For the "2 of 3 websites" counter use the existing `GET /api/v1/sites/usage`
(`data.sites.used` / `data.sites.limit`; `limit: null` means unlimited).

*Live capture `07-list-projects.json`*

```
GET /api/v1/projects
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": [
    {
      "id": "65455bf7-a140-49d7-9cb3-a2a463bc4c2f",
      "name": "A website for my home-cooking business in Lagos. We sell jol",
      "slug": "a-website-for-my-home-cooking-business-i",
      "status": "draft",
      "draft_version_id": "cf3aeeea-7775-447e-9380-afdb3e9cf71c",
      "draft_version_no": 1,
      "published_version_id": null,
      "published_version_no": null,
      "has_unpublished_changes": false,
      "public_url": null,
      "published_at": null,
      "plan_lapse": null,
      "suspended_at": null,
      "suspended_reason": null,
      "created_at": "2026-12-21T08:47:53.156802+00:00",
      "updated_at": "2026-12-21T08:47:53.361432+00:00",
      "thread_count": 1,
      "last_message_at": "2026-12-21T08:47:53.409740+00:00",
      "active_job_id": null,
      "pages": [
        {
          "path": "/",
          "title": "Home"
        },
        {
          "path": "/menu",
          "title": "Menu"
        }
      ]
    }
  ]
}
```

`ProjectOut` carries the `/sites` fields **flat** (`draft_version_id`, `published_version_id`, ...) plus four chat
fields: `thread_count`, `last_message_at`, `active_job_id` and `pages`. A project with no build yet has `draft_version_id: null` and
`pages: []`. **`pages` is `[{path, title}]` of the current head, in the site's order** (read it again after every
`version_saved`: an edit can add or remove a page); use `path` as the preview's `path` (below) for the page picker.
Fixtures: `07-list-projects.json`, `43-unauthenticated.json`, `51-builder-disabled.json`.

### POST /api/v1/projects

*verified live.* Tenant admin. Needs `Idempotency-Key`. Creates the project (the `sites` row),
its first thread, saves the prompt as the first user message and starts the build job, all in one call.
`prompt` is 1 to 4000 characters. A thin prompt is fine: the AI builds with sensible assumptions and says so in its
reply. **The project's `name` starts as a short title taken from the prompt and the build may rename it** once the AI
knows the business name: refresh the project when the job is done.

*Live capture `01-create-project.json`*

```
POST /api/v1/projects
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-create-8a8ba93c
{
  "prompt": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff."
}

HTTP 202
{
  "data": {
    "site_id": "65455bf7-a140-49d7-9cb3-a2a463bc4c2f",
    "thread_id": "9d99be71-4f14-4f1c-aec5-90bb7f910462",
    "job_id": "e6415e81-9fd8-4bd5-a560-d310a9e98845",
    "message_id": "65f74658-b14c-45c8-9fd1-95431eb8c05a"
  }
}
```

> HoldingRunner: the job is accepted and left queued. The engine is a scripted stand-in (stream S3 is not built yet); the shape is the contract's.

A replay of the same key and body returns **200** with the same ids:

*Live capture `02-create-project-replay.json`*

```
POST /api/v1/projects
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-create-8a8ba93c
{
  "prompt": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff."
}

HTTP 200
{
  "data": {
    "site_id": "65455bf7-a140-49d7-9cb3-a2a463bc4c2f",
    "thread_id": "9d99be71-4f14-4f1c-aec5-90bb7f910462",
    "job_id": "e6415e81-9fd8-4bd5-a560-d310a9e98845",
    "message_id": "65f74658-b14c-45c8-9fd1-95431eb8c05a"
  }
}
```

> Same Idempotency-Key and body: HTTP 200 and the same ids; nothing is spent twice.

Errors you must handle here:

*Live capture `03-create-project-idempotency-key-required.json`*

```
POST /api/v1/projects
Cookie: access_token=<placeholder-jwt>
{
  "prompt": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff."
}

HTTP 422
{
  "code": "idempotency_key_required",
  "message": "Send an Idempotency-Key header (8 to 80 letters, digits or - _ . :) so a retry cannot use a second website."
}
```

*Live capture `04-create-project-site-limit.json`*

```
POST /api/v1/projects
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-f2-4061c594
{
  "prompt": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff."
}

HTTP 403
{
  "code": "site_limit_reached",
  "message": "You have reached the number of websites your plan includes.",
  "limit": 1,
  "used": 1
}
```

> A Free plan allows one website.

*Live capture `05-create-project-credits-exhausted.json`*

```
POST /api/v1/projects
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-x2-60056183
{
  "prompt": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff."
}

HTTP 402
{
  "code": "credits_exhausted",
  "message": "You have used all of this month's website credits.",
  "allowance": 1,
  "spent": 2,
  "remaining": 0,
  "resets_at": "2027-01-01T00:00:00+00:00",
  "subscription_tier": "professional",
  "upgrade_tier": "growth",
  "upgrade_url": "/dashboard/billing"
}
```

> This tenant's allowance was set to 1 credit for the capture; one scripted build spent 2.

*Live capture `06-create-project-feature-not-in-plan.json`*

```
POST /api/v1/projects
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-n1-942d3a67
{
  "prompt": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff."
}

HTTP 403
{
  "code": "feature_not_in_plan",
  "feature": "sites",
  "min_tier": "free",
  "message": "Your account does not include the website builder."
}
```

> This tenant's plan was set to 0 websites for the capture.

Fixtures: `01-create-project.json`, `02-create-project-replay.json`, `03-create-project-idempotency-key-required.json`,
`04-create-project-site-limit.json`, `05-create-project-credits-exhausted.json`,
`06-create-project-feature-not-in-plan.json`, `44-not-admin.json`.

### GET /api/v1/projects/{site_id}

*verified live.* Any staff role. One project. **`active_job_id` non-null means a job is running
right now** (a build, an edit or an image): show the working state and open its events (section 5).

*Live capture `08-get-project-job-running.json`*

```
GET /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": {
    "id": "65455bf7-a140-49d7-9cb3-a2a463bc4c2f",
    "name": "A website for my home-cooking business in Lagos. We sell jol",
    "slug": "a-website-for-my-home-cooking-business-i",
    "status": "draft",
    "draft_version_id": null,
    "draft_version_no": null,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": null,
    "plan_lapse": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-21T08:47:53.156802+00:00",
    "updated_at": "2026-12-21T08:47:53.156802+00:00",
    "thread_count": 1,
    "last_message_at": "2026-12-21T08:47:53.203497+00:00",
    "active_job_id": "e6415e81-9fd8-4bd5-a560-d310a9e98845",
    "pages": []
  }
}
```

> `active_job_id` is the in-flight job; the project has no version yet.

Fixtures: `08-get-project-job-running.json`, `45-cross-tenant-project.json`.

### GET /api/v1/projects/{site_id}/threads

*verified live.* Any staff role. Threads of a project, most recently active first.

*Live capture `09-list-threads.json`*

```
GET /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/threads
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": [
    {
      "id": "9d99be71-4f14-4f1c-aec5-90bb7f910462",
      "site_id": "65455bf7-a140-49d7-9cb3-a2a463bc4c2f",
      "title": "A website for my home-cooking business in Lagos. We sell jollof rice and puff pu",
      "message_count": 2,
      "last_message_at": "2026-12-21T08:47:53.409740+00:00",
      "created_at": "2026-12-21T08:47:53.201972+00:00"
    }
  ]
}
```

Fixture: `09-list-threads.json`.

### POST /api/v1/projects/{site_id}/threads

*verified live.* Tenant admin. Starts another chat on the same project. Body `{}` or
`{"title": "..."}` (1 to 80 characters; default `New chat`). The project's brief (what the AI remembers about the
business) is shared by all threads, so a new thread does not start from scratch.

*Live capture `10-create-thread.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/threads
Cookie: access_token=<placeholder-jwt>
{}

HTTP 201
{
  "data": {
    "id": "974ce4df-d497-41ca-bfc9-b394e75b8ea6",
    "site_id": "65455bf7-a140-49d7-9cb3-a2a463bc4c2f",
    "title": "New chat",
    "message_count": 0,
    "last_message_at": null,
    "created_at": "2026-12-21T08:47:53.553893+00:00"
  }
}
```

Fixture: `10-create-thread.json`.

### GET /api/v1/threads/{thread_id}/messages

*verified live.* Any staff role. `?limit=` (1 to 100, default 50) and `?before=<message id>`.
**The first page is the newest messages; inside a page messages are oldest first.** To load earlier history call again
with `before` = `meta.next_before` until it is `null`.

**Each message now has `attachments`**: `[]` when it carries no pictures, otherwise the objects of `POST /chat-attachments`
(`id`, `url`, `content_type`, `width`, `height`, `bytes`) in the order they were attached. Show them as thumbnails in the
user's bubble; `url` needs the session (see `POST /chat-attachments`). Older captures below predate the field.

*Live capture `69-list-messages-with-pictures.json`*

```
GET /api/v1/threads/85ec1862-b487-4999-938f-ee5eac79bf6d/messages?limit=2
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": [
    {
      "id": "11c531d8-6048-4a12-af9a-a954ea0773df",
      "thread_id": "85ec1862-b487-4999-938f-ee5eac79bf6d",
      "role": "user",
      "text": "Build the hero like this screenshot, and put my logo in the header.",
      "selected": null,
      "version_id": "cccfd438-59e1-442c-98b4-92f9a930a13e",
      "version_no": 4,
      "job_id": "219d9209-e5a8-4990-98b9-2418fe18482d",
      "error_code": null,
      "attachments": [
        {
          "id": "8215090b-5c9d-4a02-a3c5-01a46ae8c492",
          "url": "/api/v1/chat-attachments/8215090b-5c9d-4a02-a3c5-01a46ae8c492/content",
          "content_type": "image/jpeg",
          "width": 1440,
          "height": 900,
          "bytes": 8224
        },
        {
          "id": "5fee79d3-6be5-4539-8e3c-1639bf4ea846",
          "url": "/api/v1/chat-attachments/5fee79d3-6be5-4539-8e3c-1639bf4ea846/content",
          "content_type": "image/jpeg",
          "width": 640,
          "height": 360,
          "bytes": 1908
        }
      ],
      "created_at": "2026-12-25T11:37:06.562704+00:00"
    },
    {
      "id": "7b3235f6-2e6f-4599-88e0-e0420dba5a97",
      "thread_id": "85ec1862-b487-4999-938f-ee5eac79bf6d",
      "role": "assistant",
      "text": "Your website is ready. Tell me what to change.",
      "selected": null,
      "version_id": "c57e4080-7cf1-4c85-b593-0893bbb43c20",
      "version_no": 5,
      "job_id": "219d9209-e5a8-4990-98b9-2418fe18482d",
      "error_code": null,
      "attachments": [],
      "created_at": "2026-12-25T11:37:06.583565+00:00"
    }
  ],
  "meta": {
    "next_before": "11c531d8-6048-4a12-af9a-a954ea0773df",
    "active_job_id": null
  }
}
```

> The user's message carries `attachments` (an empty list on every message without pictures).

*Live capture `11-list-messages.json`*

```
GET /api/v1/threads/9d99be71-4f14-4f1c-aec5-90bb7f910462/messages
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": [
    {
      "id": "65f74658-b14c-45c8-9fd1-95431eb8c05a",
      "thread_id": "9d99be71-4f14-4f1c-aec5-90bb7f910462",
      "role": "user",
      "text": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff.",
      "selected": null,
      "version_id": null,
      "version_no": null,
      "job_id": "e6415e81-9fd8-4bd5-a560-d310a9e98845",
      "error_code": null,
      "created_at": "2026-12-21T08:47:53.203497+00:00"
    },
    {
      "id": "3f9fed50-c731-434a-8351-0cf107ee5c1a",
      "thread_id": "9d99be71-4f14-4f1c-aec5-90bb7f910462",
      "role": "assistant",
      "text": "Your website is ready. Tell me what to change.",
      "selected": null,
      "version_id": "cf3aeeea-7775-447e-9380-afdb3e9cf71c",
      "version_no": 1,
      "job_id": "e6415e81-9fd8-4bd5-a560-d310a9e98845",
      "error_code": null,
      "created_at": "2026-12-21T08:47:53.409740+00:00"
    }
  ],
  "meta": {
    "next_before": null,
    "active_job_id": null
  }
}
```

*Live capture `12-list-messages-older-page.json`*

```
GET /api/v1/threads/9d99be71-4f14-4f1c-aec5-90bb7f910462/messages?limit=2&before=4f3d851d-0a76-47c5-9ecd-3a2bb3d7ad15
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": [
    {
      "id": "3f9fed50-c731-434a-8351-0cf107ee5c1a",
      "thread_id": "9d99be71-4f14-4f1c-aec5-90bb7f910462",
      "role": "assistant",
      "text": "Your website is ready. Tell me what to change.",
      "selected": null,
      "version_id": "cf3aeeea-7775-447e-9380-afdb3e9cf71c",
      "version_no": 1,
      "job_id": "e6415e81-9fd8-4bd5-a560-d310a9e98845",
      "error_code": null,
      "created_at": "2026-12-21T08:47:53.409740+00:00"
    },
    {
      "id": "44a744a1-9d4e-4f28-9420-4ab34a79cfe2",
      "thread_id": "9d99be71-4f14-4f1c-aec5-90bb7f910462",
      "role": "user",
      "text": "Make the heading friendlier.",
      "selected": {
        "id": "hero",
        "page": "/"
      },
      "version_id": "cf3aeeea-7775-447e-9380-afdb3e9cf71c",
      "version_no": 1,
      "job_id": "2c9ae08a-3fa4-4c9c-955e-d5b4157a34d9",
      "error_code": null,
      "created_at": "2026-12-21T08:47:53.576116+00:00"
    }
  ],
  "meta": {
    "next_before": "3f9fed50-c731-434a-8351-0cf107ee5c1a",
    "active_job_id": null
  }
}
```

> `before` is the oldest message the previous page showed.

* `selected` is the section the customer had clicked in the preview when they sent the message (`{page, id}`).
* `version_no` on an **assistant** message is the version that reply produced: render the inline
  "Version 2, restore" marker from it. On a **user** message it is the version the customer was looking at.
* `error_code` is set on an assistant message that reports a **failed** job; `text` already says why in plain English.
* `meta.active_job_id` is the project's running job (it can belong to another thread).

Fixtures: `11-list-messages.json`, `12-list-messages-older-page.json`, `46-cross-tenant-thread.json`.

### POST /api/v1/threads/{thread_id}/messages

*verified live.* Tenant admin. Needs `Idempotency-Key`. Saves the customer's message and
starts an edit job. `text` is 1 to 4000 characters. `selected` is optional (`{page, id}` straight from the renderer's
`luran:select` message). `base_version_id` is optional but **send it**: it is the `draft_version_id` your screen is
showing, and if the site moved since (another tab, a restore) the call answers `409 site_changed` instead of editing
a stale page.

**Pictures (new).** `attachment_ids` (optional, up to `chat_images.max_per_message`, default 4) are ids from
`POST /chat-attachments`. `text` may then be **empty** (a picture alone is a valid message); with no pictures an empty `text` is
still `422`. Errors, all flat: `422 too_many_attachments` (`limit`), `422 attachment_already_used` (a picture goes with one
message; upload again to reuse it), `404 attachment_not_found` (not yours, gone or swept), `403 chat_images_disabled`. The same
`attachment_ids` works on `POST /projects`. Retrying with the same `Idempotency-Key` and the same pictures is a replay; **the
same key with different pictures is `409 idempotency_key_reused`**.

What the AI does with them is its reply, not a field: it may say it rebuilt the layout from a screenshot, placed the owner's photo
in a picture spot, or ask one question ("Should I copy this design, or put this photo on your site?"). If it asks, answer in the
next message: **the pictures from the message it asked about are shown to it again**, so the owner need not attach them twice.
Text that appears *inside* a picture is treated as content to look at, never as an instruction.

*Live capture `68-send-message-with-pictures.json`*

```
POST /api/v1/threads/85ec1862-b487-4999-938f-ee5eac79bf6d/messages
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-pics-3d9dc8ac
{
  "text": "Build the hero like this screenshot, and put my logo in the header.",
  "attachment_ids": [
    "8215090b-5c9d-4a02-a3c5-01a46ae8c492",
    "5fee79d3-6be5-4539-8e3c-1639bf4ea846"
  ]
}

HTTP 202
{
  "data": {
    "job_id": "219d9209-e5a8-4990-98b9-2418fe18482d",
    "message_id": "11c531d8-6048-4a12-af9a-a954ea0773df"
  }
}
```

> The engine is a scripted stand-in (stream S3 is not built yet); the shape is the contract's. The model is not called in this capture (the engine is the scripted stand-in); the API, storage and validation are real.

*Live capture `74-send-message-too-many-pictures.json`*

```
POST /api/v1/threads/85ec1862-b487-4999-938f-ee5eac79bf6d/messages
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-many-4ce5e383
{
  "text": "All of these.",
  "attachment_ids": [
    "8104810e-8b2b-48ec-be80-1c63c79a2ab9",
    "5ec0fff2-562e-44a6-a7a4-1413d31556f1",
    "a25e90f9-fd15-474b-918f-7dfa7d857975"
  ]
}

HTTP 422
{
  "code": "too_many_attachments",
  "message": "You can attach up to 2 pictures to one message.",
  "limit": 2
}
```

> The limit was lowered to 2 for this capture (production default 4); three pictures were sent.

*Live capture `71-send-message-attachment-already-used.json`*

```
POST /api/v1/threads/85ec1862-b487-4999-938f-ee5eac79bf6d/messages
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-reuse-57c06237
{
  "text": "Again.",
  "attachment_ids": [
    "8215090b-5c9d-4a02-a3c5-01a46ae8c492"
  ]
}

HTTP 422
{
  "code": "attachment_already_used",
  "message": "That picture was already sent in a message."
}
```

> A picture belongs to one message; upload it again to use it again.

*Live capture `13-send-message.json`*

```
POST /api/v1/threads/9d99be71-4f14-4f1c-aec5-90bb7f910462/messages
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-edit-9e18355c
{
  "text": "Make the heading friendlier.",
  "selected": {
    "page": "/",
    "id": "hero"
  }
}

HTTP 202
{
  "data": {
    "job_id": "2c9ae08a-3fa4-4c9c-955e-d5b4157a34d9",
    "message_id": "44a744a1-9d4e-4f28-9420-4ab34a79cfe2"
  }
}
```

> The engine is a scripted stand-in (stream S3 is not built yet); the shape is the contract's. The engine ran inside the request, so the job is already done.

*Live capture `14-send-message-job-in-progress.json`*

```
POST /api/v1/threads/9d99be71-4f14-4f1c-aec5-90bb7f910462/messages
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-msg-1fd8bc8a
{
  "text": "Make the heading bigger."
}

HTTP 409
{
  "code": "job_in_progress",
  "message": "Your website is being updated. Wait for it to finish.",
  "job_id": "e6415e81-9fd8-4bd5-a560-d310a9e98845"
}
```

> One job per project at a time. `job_id` is the job to follow.

*Live capture `15-send-message-site-changed.json`*

```
POST /api/v1/threads/9d99be71-4f14-4f1c-aec5-90bb7f910462/messages
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-stale-f2b8882b
{
  "text": "Make the footer shorter.",
  "base_version_id": "cf3aeeea-7775-447e-9380-afdb3e9cf71c"
}

HTTP 409
{
  "code": "site_changed",
  "message": "The site changed since you started this edit. Reload and try again.",
  "head_version_id": "b9e15e79-1a3d-4350-af2b-7a452286fbec",
  "head_version_no": 2
}
```

> `base_version_id` is the first version, but the head is version 2: nothing is spent.

*Live capture `16-send-message-credits-exhausted.json`*

```
POST /api/v1/threads/095e8823-d50e-4d66-b2e0-e1bf68f3894c/messages
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-x3-1de27e6b
{
  "text": "Change the colours."
}

HTTP 402
{
  "code": "credits_exhausted",
  "message": "You have used all of this month's website credits.",
  "allowance": 1,
  "spent": 2,
  "remaining": 0,
  "resets_at": "2027-01-01T00:00:00+00:00",
  "subscription_tier": "professional",
  "upgrade_tier": "growth",
  "upgrade_url": "/dashboard/billing"
}
```

*Live capture `17-send-message-validation.json`*

```
POST /api/v1/threads/9d99be71-4f14-4f1c-aec5-90bb7f910462/messages
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-empty-0a99f789
{
  "text": ""
}

HTTP 422
{
  "detail": [
    {
      "type": "string_too_short",
      "loc": [
        "body",
        "text"
      ],
      "msg": "String should have at least 1 character",
      "input": "",
      "ctx": {
        "min_length": 1
      }
    }
  ]
}
```

*Live capture `50-rate-limited.json`*

```
POST /api/v1/threads/9d99be71-4f14-4f1c-aec5-90bb7f910462/messages
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-rate-0001
{
  "text": "x"
}

HTTP 429
retry-after: 60
{
  "code": "rate_limited",
  "message": "Too many edit requests. Try again in a minute.",
  "retry_after_seconds": 60
}
```

> The same request sent 11 times in a minute; the replays count toward the limit.

**Never put secrets in the chat** (Paystack keys, passwords): the text goes to a third-party model. Show a one-line
notice under the composer saying so.

Fixtures: `13-send-message.json`, `14-send-message-job-in-progress.json`, `15-send-message-site-changed.json`,
`16-send-message-credits-exhausted.json`, `17-send-message-validation.json`, `50-rate-limited.json`.

### GET /api/v1/jobs/{job_id}/status

*verified live.* Any staff role. The **polling fallback** for the event stream (section 5). (The path ends in `/status` because `GET /api/v1/jobs/{id}` already belongs to the platform's generic background-job API and is not for this builder.)
`status` is `queued`, `running`, `succeeded`, `failed` or `canceled` (one `l`, as in the existing site jobs). A failed
job is still **HTTP 200**: read `status` and `error`.

*Live capture `18-job-running.json`*

```
GET /api/v1/jobs/e6415e81-9fd8-4bd5-a560-d310a9e98845/status
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": {
    "id": "e6415e81-9fd8-4bd5-a560-d310a9e98845",
    "kind": "generate",
    "status": "queued",
    "site_id": "65455bf7-a140-49d7-9cb3-a2a463bc4c2f",
    "thread_id": "9d99be71-4f14-4f1c-aec5-90bb7f910462",
    "result_version_id": null,
    "result_version_no": null,
    "error": null,
    "duration_ms": null,
    "poll_after_ms": 2000,
    "created_at": "2026-12-21T08:47:53.156802+00:00",
    "started_at": null,
    "finished_at": null
  }
}
```

> Queued: `poll_after_ms` is 2000.

*Live capture `19-job-succeeded.json`*

```
GET /api/v1/jobs/e6415e81-9fd8-4bd5-a560-d310a9e98845/status
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": {
    "id": "e6415e81-9fd8-4bd5-a560-d310a9e98845",
    "kind": "generate",
    "status": "succeeded",
    "site_id": "65455bf7-a140-49d7-9cb3-a2a463bc4c2f",
    "thread_id": "9d99be71-4f14-4f1c-aec5-90bb7f910462",
    "result_version_id": "cf3aeeea-7775-447e-9380-afdb3e9cf71c",
    "result_version_no": 1,
    "error": null,
    "duration_ms": 40,
    "poll_after_ms": null,
    "created_at": "2026-12-21T08:47:53.156802+00:00",
    "started_at": "2026-12-21T08:47:53.341619+00:00",
    "finished_at": "2026-12-21T08:47:53.387773+00:00"
  }
}
```

> The engine is a scripted stand-in (stream S3 is not built yet); the shape is the contract's.

The shipped stub, end to end (`POST /projects` while no engine is wired, then the job):

*Live capture `20a-create-project-engine-unavailable.json`*

```
POST /api/v1/projects
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-e1-8a60feb8
{
  "prompt": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff."
}

HTTP 202
{
  "data": {
    "site_id": "75bf8cd2-f2bd-41a4-a31c-af4a93ec03a2",
    "thread_id": "e40d12c8-692e-45fa-b753-e9883b4ec1bb",
    "job_id": "aaff3d35-bf45-40fc-a36d-76a997737f31",
    "message_id": "c4c65ee4-1ea4-4392-aa90-115d31b411c0"
  }
}
```

> No engine is wired: the shipped `UnavailableRunner` ends the job at once. The next capture reads it.

*Live capture `20-job-failed-engine-unavailable.json`*

```
GET /api/v1/jobs/aaff3d35-bf45-40fc-a36d-76a997737f31/status
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": {
    "id": "aaff3d35-bf45-40fc-a36d-76a997737f31",
    "kind": "generate",
    "status": "failed",
    "site_id": "75bf8cd2-f2bd-41a4-a31c-af4a93ec03a2",
    "thread_id": "e40d12c8-692e-45fa-b753-e9883b4ec1bb",
    "result_version_id": null,
    "result_version_no": null,
    "error": {
      "code": "engine_unavailable",
      "message": "The website builder is not available yet."
    },
    "duration_ms": null,
    "poll_after_ms": null,
    "created_at": "2026-12-21T08:47:54.916993+00:00",
    "started_at": null,
    "finished_at": "2026-12-21T08:47:54.951900+00:00"
  }
}
```

> HTTP 200 with `status: failed`: the failure is in the body. This is what every job returns until the engine (stream S3) replaces the stub.

Fixtures: `18-job-running.json`, `19-job-succeeded.json`, `20-job-failed-engine-unavailable.json`,
`47-cross-tenant-job.json`.

### GET /api/v1/jobs/{job_id}/events

*verified live.* Any staff role. A **server-sent events** stream (`Content-Type:
text/event-stream`). Each event has an `id:` (a Redis stream id), an `event:` name equal to `data.type`, and a
one-line JSON `data:`. Details, reconnect and the event table are in section 5.

*Live capture `21-job-events-build.json`*

```
GET /api/v1/jobs/e6415e81-9fd8-4bd5-a560-d310a9e98845/events
Cookie: access_token=<placeholder-jwt>

HTTP 200
Content-Type: text/event-stream; charset=utf-8

retry: 3000

id: 1797842873352-0
event: design_direction
data: {"type":"design_direction","palette":["#fff7ed","#9a3412","#1c1917"],"fonts":["Fraunces","Inter"],"pages":["/"],"tone":"warm and homely"}

id: 1797842873354-0
event: message_delta
data: {"type":"message_delta","text":"Working on your site. "}

id: 1797842873358-0
event: section_ready
data: {"type":"section_ready","page":"/","id":"hero"}

id: 1797842873403-0
event: version_saved
data: {"type":"version_saved","version_id":"cf3aeeea-7775-447e-9380-afdb3e9cf71c","number":1}

id: 1797842873404-0
event: credits
data: {"type":"credits","spent":2,"remaining":1498}

id: 1797842873412-0
event: done
data: {"type":"done"}
```

> The engine is a scripted stand-in (stream S3 is not built yet); the shape is the contract's. The stream ends after `done`.

*Live capture `22-job-events-engine-unavailable.json`*

```
GET /api/v1/jobs/aaff3d35-bf45-40fc-a36d-76a997737f31/events
Cookie: access_token=<placeholder-jwt>

HTTP 200
Content-Type: text/event-stream; charset=utf-8

retry: 3000

id: 1797842874954-0
event: error
data: {"type":"error","code":"engine_unavailable","message":"The website builder is not available yet."}
```

*Live capture `23-job-events-reconnect.json`*

```
GET /api/v1/jobs/e6415e81-9fd8-4bd5-a560-d310a9e98845/events
Cookie: access_token=<placeholder-jwt>
Last-Event-ID: 1797842873354-0

HTTP 200
Content-Type: text/event-stream; charset=utf-8

retry: 3000

id: 1797842873358-0
event: section_ready
data: {"type":"section_ready","page":"/","id":"hero"}

id: 1797842873403-0
event: version_saved
data: {"type":"version_saved","version_id":"cf3aeeea-7775-447e-9380-afdb3e9cf71c","number":1}

id: 1797842873404-0
event: credits
data: {"type":"credits","spent":2,"remaining":1498}

id: 1797842873412-0
event: done
data: {"type":"done"}
```

> A reconnect with the `Last-Event-ID` the browser sends: only the events after it arrive.

*Live capture `24-job-events-image.json`*

```
GET /api/v1/jobs/2d99392b-c875-4254-b927-5f884d6e201d/events
Cookie: access_token=<placeholder-jwt>

HTTP 200
Content-Type: text/event-stream; charset=utf-8

retry: 3000

id: 1797842874215-0
event: version_saved
data: {"type":"version_saved","version_id":"805dddf8-9807-42e4-84c4-cd98ffb772d0","number":6}

id: 1797842874216-0
event: credits
data: {"type":"credits","spent":10,"remaining":1490}

id: 1797842874216-1
event: done
data: {"type":"done"}
```

> A picture job: no message or section events. Picture model stubbed.

Fixtures: `21-job-events-build.json`, `22-job-events-engine-unavailable.json`, `23-job-events-reconnect.json`,
`24-job-events-image.json`.

### GET /api/v1/projects/{site_id}/versions

*verified live.* Any staff role. The linear history, **newest first**, paged by version
**number**: `?limit=` (1 to 100, default 30) and `?before=<version_no>`; `meta.next_before` is the next `before`.
`is_draft` marks the head; `is_published` marks what visitors see. `message_id` links a version to the chat message
that caused it. (This is the chat view of `GET /sites/{id}/versions`; it has no `spec`.)

*Live capture `25-list-versions.json`*

```
GET /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/versions
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": [
    {
      "id": "b9e15e79-1a3d-4350-af2b-7a452286fbec",
      "version_no": 2,
      "author_type": "ai",
      "source": "edit",
      "parent_version_id": "cf3aeeea-7775-447e-9380-afdb3e9cf71c",
      "message_id": "44a744a1-9d4e-4f28-9420-4ab34a79cfe2",
      "note": null,
      "summary": "Scripted capture edit",
      "is_draft": true,
      "is_published": false,
      "created_at": "2026-12-21T08:47:53.581179+00:00"
    },
    {
      "id": "cf3aeeea-7775-447e-9380-afdb3e9cf71c",
      "version_no": 1,
      "author_type": "ai",
      "source": "generate",
      "parent_version_id": null,
      "message_id": "65f74658-b14c-45c8-9fd1-95431eb8c05a",
      "note": null,
      "summary": "Scripted capture build",
      "is_draft": false,
      "is_published": false,
      "created_at": "2026-12-21T08:47:53.361432+00:00"
    }
  ],
  "meta": {
    "next_before": null
  }
}
```

Fixture: `25-list-versions.json`.

### POST /api/v1/projects/{site_id}/versions/{version_id}/restore

*verified live.* Tenant admin. **History is never rewritten**: restoring version 1 when the head
is 2 creates version **3**, a copy of 1, and makes it the head. Nothing is published. No body. Refused while a job is
running (`409 job_in_progress`) and for the head itself (`409 already_current`).

*Live capture `26-restore.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/versions/cf3aeeea-7775-447e-9380-afdb3e9cf71c/restore
Cookie: access_token=<placeholder-jwt>

HTTP 201
{
  "data": {
    "version": {
      "id": "ae188cb6-0617-4026-8f37-dc645cfbd70f",
      "version_no": 3,
      "author_type": "user",
      "source": "restore",
      "parent_version_id": "b9e15e79-1a3d-4350-af2b-7a452286fbec",
      "message_id": null,
      "note": "Restored from version 1",
      "summary": null,
      "is_draft": true,
      "is_published": false,
      "created_at": "2026-12-21T08:47:53.733267+00:00"
    },
    "project": {
      "id": "65455bf7-a140-49d7-9cb3-a2a463bc4c2f",
      "name": "A website for my home-cooking business in Lagos. We sell jol",
      "slug": "a-website-for-my-home-cooking-business-i",
      "status": "draft",
      "draft_version_id": "ae188cb6-0617-4026-8f37-dc645cfbd70f",
      "draft_version_no": 3,
      "published_version_id": null,
      "published_version_no": null,
      "has_unpublished_changes": false,
      "public_url": null,
      "published_at": null,
      "plan_lapse": null,
      "suspended_at": null,
      "suspended_reason": null,
      "created_at": "2026-12-21T08:47:53.156802+00:00",
      "updated_at": "2026-12-21T08:47:53.733267+00:00",
      "thread_count": 2,
      "last_message_at": "2026-12-21T08:47:53.593425+00:00",
      "active_job_id": null,
      "pages": [
        {
          "path": "/",
          "title": "Home"
        },
        {
          "path": "/menu",
          "title": "Menu"
        }
      ]
    }
  }
}
```

> Restoring version 1 writes version 3 (a copy); nothing is deleted.

*Live capture `27-restore-already-current.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/versions/ae188cb6-0617-4026-8f37-dc645cfbd70f/restore
Cookie: access_token=<placeholder-jwt>

HTTP 409
{
  "code": "already_current",
  "message": "That version is already the current draft."
}
```

*Live capture `28-restore-job-in-progress.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/versions/b9e15e79-1a3d-4350-af2b-7a452286fbec/restore
Cookie: access_token=<placeholder-jwt>

HTTP 409
{
  "code": "job_in_progress",
  "message": "Your website is being updated. Wait for it to finish.",
  "job_id": "dfae7c7a-bda6-4aee-b759-9aae4d60fe7b"
}
```

> A message job is running (held), so history cannot change under it.

*Live capture `48-version-not-found.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/versions/9910f38d-e86e-4fc9-9866-58561f0b4c70/restore
Cookie: access_token=<placeholder-jwt>

HTTP 404
{
  "code": "version_not_found",
  "message": "Version not found"
}
```

Fixtures: `26-restore.json`, `27-restore-already-current.json`, `28-restore-job-in-progress.json`,
`48-version-not-found.json`.

### GET /api/v1/projects/{site_id}/slots

*verified live.* Any staff role. The picture slots of the **current head** (the `<img
data-slot>` places the AI left). `source.kind` is `none` (empty: the preview shows a neutral pattern and **publish warns
about it**, it does not block), `upload`, `offering` or `generated`.

*Live capture `29-list-slots.json`*

```
GET /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/slots
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": [
    {
      "slot": "hero",
      "alt": "",
      "source": {
        "kind": "none",
        "ref": null,
        "url": null
      }
    }
  ]
}
```

> `hero` comes from the `data-slot` marker in the head's section; it has no picture yet.

Fixture: `29-list-slots.json`.

### POST /api/v1/projects/{site_id}/uploads

*verified live.* Tenant admin. `multipart/form-data` with one `file`. Limits (same as the chat
image upload): **at most 10 MB**, JPEG, PNG or WebP. Set `accept="image/jpeg,image/png,image/webp"` on the input so
iOS converts HEIC. Other limits: a side of **at most 6000 px** (`422 image_too_large_dimensions`), **at most 100 uploads per
project** (`409 upload_limit_reached`, with `limit`), and `503 uploads_unavailable` when the image host is down (retry). The
server checks the file's real content, not its name or `Content-Type`. The stored copy is a JPEG of at most 2000 px.

*Live capture `30-upload.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/uploads
Cookie: access_token=<placeholder-jwt>
multipart: {"file": "<hero.png, image/png, 1487 bytes>"}

HTTP 201
{
  "data": {
    "id": "fa64ffdd-de4c-407b-b7e3-76f7aa174f0c",
    "url": "https://res.cloudinary.com/demo/image/upload/luran/sites/e403ae31-711c-4811-a5e1-c9913f3cc7f2/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/uploads/66ad933bddf5.jpg",
    "content_type": "image/png",
    "width": 1600,
    "height": 900,
    "bytes": 1487
  }
}
```

> Cloudinary is stubbed in this capture (no network); the `url` is shaped like a real one.

*Live capture `31-upload-too-large.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/uploads
Cookie: access_token=<placeholder-jwt>
multipart: {"file": "<big.png, image/png, 1048586 bytes>"}

HTTP 413
{
  "code": "file_too_large",
  "message": "That picture is too big. The limit is 1 MB."
}
```

> The limit was lowered to 1 MB for this capture (production default 10 MB); the body is not an image.

*Live capture `32-upload-unsupported-type.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/uploads
Cookie: access_token=<placeholder-jwt>
multipart: {"file": "<notes.txt, text/plain, 13 bytes>"}

HTTP 415
{
  "code": "unsupported_media_type",
  "message": "Upload a JPEG, PNG or WebP picture."
}
```

Fixtures: `30-upload.json`, `31-upload-too-large.json`, `32-upload-unsupported-type.json`.

### PUT /api/v1/projects/{site_id}/slots/{slot}

*verified live.* Tenant admin. Fills a slot with an upload (`ref` = the upload `id`) or one of
the business's offerings (`ref` = the offering id). **`alt` is required** (1 to 160 characters). It is an edit: it saves a
**new head version**, so refresh the preview and the version list. The `ref` must belong to the same tenant (and the
upload to the same project) or the answer is a 404. An offering with **no photo** answers `422 offering_has_no_image`
(add one in the catalog first). A `kind: upload` ref may also be a picture the AI made earlier; the slot then reports
`kind: generated`. Refused with `409 job_in_progress` while a job runs.

*Live capture `33-set-slot.json`*

```
PUT /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/slots/hero
Cookie: access_token=<placeholder-jwt>
{
  "kind": "upload",
  "ref": "fa64ffdd-de4c-407b-b7e3-76f7aa174f0c",
  "alt": "Jollof rice served on a plate"
}

HTTP 200
{
  "data": {
    "slot": {
      "slot": "hero",
      "alt": "Jollof rice served on a plate",
      "source": {
        "kind": "upload",
        "ref": "fa64ffdd-de4c-407b-b7e3-76f7aa174f0c",
        "url": "https://res.cloudinary.com/demo/image/upload/luran/sites/e403ae31-711c-4811-a5e1-c9913f3cc7f2/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/uploads/66ad933bddf5.jpg"
      }
    },
    "version": {
      "id": "753494ea-1a90-4972-b563-38685395cb34",
      "version_no": 5
    }
  }
}
```

> Writes a new head version (source `direct`). Cloudinary is stubbed in this capture (no network); the `url` is shaped like a real one.

*Live capture `34-set-slot-alt-required.json`*

```
PUT /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/slots/hero
Cookie: access_token=<placeholder-jwt>
{
  "kind": "upload",
  "ref": "fa64ffdd-de4c-407b-b7e3-76f7aa174f0c"
}

HTTP 422
{
  "detail": [
    {
      "type": "missing",
      "loc": [
        "body",
        "alt"
      ],
      "msg": "Field required",
      "input": {
        "kind": "upload",
        "ref": "fa64ffdd-de4c-407b-b7e3-76f7aa174f0c"
      }
    }
  ]
}
```

*Live capture `35-set-slot-upload-not-found.json`*

```
PUT /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/slots/hero
Cookie: access_token=<placeholder-jwt>
{
  "kind": "upload",
  "ref": "673aee84-0c4c-48a8-ae4f-26dff5e8c85d",
  "alt": "x"
}

HTTP 404
{
  "code": "upload_not_found",
  "message": "That upload was not found."
}
```

> A random id, another project's upload and another tenant's upload all answer this.

*Live capture `36-set-slot-offering-not-found.json`*

```
PUT /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/slots/hero
Cookie: access_token=<placeholder-jwt>
{
  "kind": "offering",
  "ref": "c35c4a71-48da-4369-89f6-b0577d073a76",
  "alt": "x"
}

HTTP 404
{
  "code": "offering_not_found",
  "message": "That product or service was not found."
}
```

*Live capture `49-slot-not-found.json`*

```
PUT /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/slots/not-a-slot
Cookie: access_token=<placeholder-jwt>
{
  "kind": "upload",
  "ref": "fa64ffdd-de4c-407b-b7e3-76f7aa174f0c",
  "alt": "x"
}

HTTP 404
{
  "code": "slot_not_found",
  "message": "That image place is not on your website."
}
```

Fixtures: `33-set-slot.json`, `34-set-slot-alt-required.json`, `35-set-slot-upload-not-found.json`,
`36-set-slot-offering-not-found.json`, `49-slot-not-found.json`.

Filling a slot from an offering, captured (`gaps/gaps-30-set-slot-offering`, **200**; Cloudinary is a fake):

```json
{
  "data": {
    "slot": {
      "slot": "side",
      "alt": "Our cake",
      "source": {
        "kind": "offering",
        "ref": "<offering id>",
        "url": "https://res.cloudinary.com/example/image/upload/v1/cake.jpg",
        "origin": "offering",
        "credit": null
      }
    },
    "version": {
      "id": "<uuid>",
      "version_no": 2
    }
  }
}
```

The refusals, captured:

An offering with no photo (`gaps/gaps-31-set-slot-offering-has-no-image`, **422**):

```json
{
  "code": "offering_has_no_image",
  "message": "That product or service has no photo yet. Add one in your catalog first."
}
```

Another company's offering (`gaps/gaps-32-set-slot-other-tenants-offering`, **404**):

```json
{
  "code": "offering_not_found",
  "message": "That product or service was not found."
}
```

Another company's upload (`gaps/gaps-33-set-slot-other-tenants-upload`, **404**):

```json
{
  "code": "upload_not_found",
  "message": "That upload was not found."
}
```

An upload of another of the caller's own projects (`gaps/gaps-34-set-slot-upload-of-another-project`, **404**):

```json
{
  "code": "upload_not_found",
  "message": "That upload was not found."
}
```

What the renderer gets for filled slots once published (`gaps/gaps-36-by-host-slot-addresses`, the public by-host
answer cut to `bundle.assets`): an upload's `ref` is replaced by the picture's address. An `offering` slot keeps the
offering id as `ref` (the renderer resolves it from `bound.offerings`,
luran-sites `src/bundle/serve.ts`; read from its code, not run).

```json
{
  "state": "published",
  "bundle.assets": [
    {
      "alt": "Our cake",
      "slot": "side",
      "source": {
        "ref": "<offering id>",
        "kind": "offering"
      }
    },
    {
      "alt": "Fresh loaves",
      "slot": "hero",
      "source": {
        "ref": "https://res.cloudinary.com/example/image/upload/v1/luran/sites/1.jpg",
        "kind": "upload"
      }
    }
  ]
}
```


### POST /api/v1/projects/{site_id}/slots/{slot}/generate

*verified live.* Tenant admin. Needs `Idempotency-Key`. Generates a picture with AI into the slot.
It is a **job** (it takes seconds): follow it exactly like a chat job. **AI pictures are ON by default** (since the
pictures-on release; the platform switch `SITE_AI_IMAGES_ENABLED` can still turn them off): read `GET /credits` and
**hide the button when `ai_images.enabled` is false**. The call is still safe to make then: it answers
`403 ai_images_disabled`. Each picture costs credits (`ai_images.credits_per_image`, **4 credits** at launch; read it, never hard-code) and a **failed picture is free**: it stops counting at once, so there is nothing to refund. **Also hide the button when `ai_images.limit` is `0`** (a plan with no pictures, such as Free) **or `ai_images.remaining` is `0`** (this month's pictures are used up): the call then answers `403 feature_not_in_plan` (`feature: site_ai_images`) or `403 ai_image_limit_reached`. A build also paints pictures by itself: see "Builds paint their key pictures" below.

*Live capture `37-generate-image.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/slots/hero/generate
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-img1-6866a358
{
  "prompt": "Fresh jollof rice on a plate, warm light",
  "alt": "Jollof rice on a plate"
}

HTTP 202
{
  "data": {
    "job_id": "2d99392b-c875-4254-b927-5f884d6e201d"
  }
}
```

> Flag on for this capture. The picture model and Cloudinary are stubbed.

*Live capture `38-generate-image-disabled.json`*

```
POST /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/slots/hero/generate
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-img0-f8e5d0c7
{
  "prompt": "Fresh jollof rice on a plate, warm light",
  "alt": "Jollof rice on a plate"
}

HTTP 403
{
  "code": "ai_images_disabled",
  "message": "AI pictures are not available yet. Upload your own picture instead."
}
```

> The shipped default: `SITE_AI_IMAGES_ENABLED` is off.

*Live capture `39-generate-image-limit.json`*

```
POST /api/v1/projects/d20d7e8a-7739-4ea2-ba74-d8278fdfcb83/slots/hero/generate
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-l3-400d5710
{
  "prompt": "Fresh jollof rice on a plate, warm light",
  "alt": "Jollof rice on a plate"
}

HTTP 403
{
  "code": "ai_image_limit_reached",
  "message": "You have used all of this month's generated pictures on your plan.",
  "limit": 1,
  "used": 1,
  "resets_at": "2027-01-01T00:00:00+00:00"
}
```

> This tenant's plan was set to 1 picture a month for the capture and one is already used.

*Live capture `40-generate-image-credits-exhausted.json`*

```
POST /api/v1/projects/a88b5471-3587-42c2-80aa-64892031720d/slots/hero/generate
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-x4-001e8f97
{
  "prompt": "Fresh jollof rice on a plate, warm light",
  "alt": "Jollof rice on a plate"
}

HTTP 402
{
  "code": "credits_exhausted",
  "message": "You have used all of this month's website credits.",
  "allowance": 1,
  "spent": 2,
  "remaining": 0,
  "resets_at": "2027-01-01T00:00:00+00:00",
  "subscription_tier": "professional",
  "upgrade_tier": "growth",
  "upgrade_url": "/dashboard/billing"
}
```

> Pictures need enough credits left, too.

Fixtures: `37-generate-image.json`, `38-generate-image-disabled.json`, `39-generate-image-limit.json`,
`40-generate-image-credits-exhausted.json`.

### POST /api/v1/chat-attachments

*verified live.* Tenant admin. `multipart/form-data` with one `file`. **Attach a picture to a chat message.** The AI then
*sees* it: a screenshot of a design to copy the layout from, or the owner's own photo, logo or product shot to put on the
site (it decides from the owner's words, and asks one short question when unclear). Two steps: upload here, then send the
returned `id` in `attachment_ids` of `POST /projects` or `POST /threads/{id}/messages`. This route needs **no website**
(`/chat-attachments`, not under `/projects/{site_id}`), so the first prompt on the "new website" screen can carry pictures.

Limits come from `GET /credits` (`chat_images`): read them, never hard-code. Today: JPEG, PNG or WebP, **5 MB at most**, **4
pictures per message**. Also: a side of **at most 6000 px** (`422 image_too_large_dimensions`), at most **300 kept pictures
per tenant** (`409 attachment_limit_reached`, with `limit`), and `403 chat_images_disabled` when the owner switched the
feature off. The server judges the file by its **bytes**, never by its name or `Content-Type`; SVG, GIF, PDF and HTML are
`415`. Set `accept="image/jpeg,image/png,image/webp"` on the input (iOS converts HEIC).

What is stored is a **cleaned copy**, not your file: re-encoded (a screenshot without transparency becomes a JPEG, so a
`.png` upload can come back as `content_type: "image/jpeg"`), at most 2000 px a side, with EXIF and GPS removed and the
rotation applied. Render from the returned `width`/`height`/`content_type`, not from what you sent.

**`url` is a path on the API, not a public link** (note: there is no `https://` host). It works only with the session cookie
or bearer token of the owner's team, so an `<img src>` pointing at the API origin works when the dashboard sends cookies
(same-site) and never as a shared link. A picture nobody sent in a message is deleted after **24 hours**.

*Live capture `62-chat-attachment-upload.json`*

```
POST /api/v1/chat-attachments
Cookie: access_token=<placeholder-jwt>
multipart: {"file": "<screenshot.jpg, image/jpeg, 21149 bytes>"}

HTTP 201
{
  "data": {
    "id": "8215090b-5c9d-4a02-a3c5-01a46ae8c492",
    "url": "/api/v1/chat-attachments/8215090b-5c9d-4a02-a3c5-01a46ae8c492/content",
    "content_type": "image/jpeg",
    "width": 1440,
    "height": 900,
    "bytes": 8224
  }
}
```

> A 1440x900 screenshot. Stored privately in the database (no Cloudinary). The model is not called in this capture (the engine is the scripted stand-in); the API, storage and validation are real.

*Live capture `63-chat-attachment-too-large.json`*

```
POST /api/v1/chat-attachments
Cookie: access_token=<placeholder-jwt>
multipart: {"file": "<big.jpg, image/jpeg, 6291459 bytes>"}

HTTP 413
{
  "code": "file_too_large",
  "message": "That picture is too big. The limit is 5 MB."
}
```

> Over the 5 MB limit (`SITE_CHAT_IMAGE_MAX_MB`); the check runs before the bytes are decoded.

*Live capture `64-chat-attachment-unsupported-type.json`*

```
POST /api/v1/chat-attachments
Cookie: access_token=<placeholder-jwt>
multipart: {"file": "<drawing.svg, image/svg+xml, 41 bytes>"}

HTTP 415
{
  "code": "unsupported_media_type",
  "message": "Attach a JPEG, PNG or WebP picture."
}
```

> Judged by the bytes, not the file name or the declared type: SVG, GIF, HTML and PDF are refused.

*Live capture `65-chat-attachment-dimensions.json`*

```
POST /api/v1/chat-attachments
Cookie: access_token=<placeholder-jwt>
multipart: {"file": "<strip.png, image/png, 318 bytes>"}

HTTP 422
{
  "code": "image_too_large_dimensions",
  "message": "That picture is larger than 6000 pixels on a side. Resize it and try again."
}
```

> A valid PNG that is 7000 px wide: over the 6000 px edge limit.

*Live capture `75-chat-images-disabled.json`*

```
POST /api/v1/chat-attachments
Cookie: access_token=<placeholder-jwt>
multipart: {"file": "<screenshot.jpg, image/jpeg, 21149 bytes>"}

HTTP 403
{
  "code": "chat_images_disabled",
  "message": "Attaching pictures to a message is switched off for now."
}
```

> The kill switch (`SITE_CHAT_IMAGES_ENABLED`) is off; `GET /credits` then shows `chat_images.enabled: false`.

Fixtures: `62-chat-attachment-upload.json`.

### GET /api/v1/chat-attachments/{attachment_id}/content

*verified live.* Any staff role. The picture's bytes (what the message bubble and the composer thumbnail show). Same-tenant only:
**another tenant's id answers the same `404 attachment_not_found` as an id that does not exist.** The response is
`image/jpeg`, `image/png` or `image/webp` with `Cache-Control: private, max-age=3600` (cached by the browser only), `nosniff`, and a
locked-down `Content-Security-Policy`. Do not open it as a top-level page; use it as an image source.

*Live capture `66-chat-attachment-content.json`*

```
GET /api/v1/chat-attachments/8215090b-5c9d-4a02-a3c5-01a46ae8c492/content
Cookie: access_token=<placeholder-jwt>

HTTP 200
Content-Type: image/jpeg
cache-control: private, max-age=3600
x-content-type-options: nosniff
content-disposition: inline
content-security-policy: default-src 'none'; sandbox
(body: 8224 bytes of the picture)
```

> The bytes of the picture, read with the session cookie. The body is a JPEG, so it is not printed: only the status, the headers and the size are captured. The model is not called in this capture (the engine is the scripted stand-in); the API, storage and validation are real.

*Live capture `67-chat-attachment-content-other-tenant.json`*

```
GET /api/v1/chat-attachments/8215090b-5c9d-4a02-a3c5-01a46ae8c492/content
Cookie: access_token=<placeholder-jwt>

HTTP 404
{
  "code": "attachment_not_found",
  "message": "That picture was not found."
}
```

> Another tenant asks for the picture: the same 404 as an id that does not exist.

### DELETE /api/v1/chat-attachments/{attachment_id}

*verified live.* Tenant admin. The thumbnail's remove button, **for a picture that was not sent yet**: `204`, no body. Once a
message carries it, it stays: `409 attachment_in_use`.

*Live capture `72-chat-attachment-delete.json`*

```
DELETE /api/v1/chat-attachments/ee586a07-1b6d-4ef5-91a9-c55526d3e29b
Cookie: access_token=<placeholder-jwt>

HTTP 204
```

> The thumbnail's remove button: 204, no body.

*Live capture `73-chat-attachment-not-found.json`*

```
DELETE /api/v1/chat-attachments/ee586a07-1b6d-4ef5-91a9-c55526d3e29b
Cookie: access_token=<placeholder-jwt>

HTTP 404
{
  "code": "attachment_not_found",
  "message": "That picture was not found."
}
```

> The same id again: it is gone.

*Live capture `70-chat-attachment-delete-in-use.json`*

```
DELETE /api/v1/chat-attachments/8215090b-5c9d-4a02-a3c5-01a46ae8c492
Cookie: access_token=<placeholder-jwt>

HTTP 409
{
  "code": "attachment_in_use",
  "message": "That picture was already sent in a message."
}
```

> The picture was sent in a message, so it stays.


### GET /api/v1/credits

*verified live.* Any staff role. The meter. A credit is a fixed amount of **measured** model
cost (`SITE_CREDIT_USD`, set by the owner and changeable), so a full build, a small edit and a picture cost different amounts. `allowance` and `remaining` are **`null` on an
unlimited plan: never render null as 0**. `ai_images` tells you whether to show the picture button and the plan's
monthly picture cap (`limit: null` is unlimited).

**`chat_images`** (new) tells the composer whether to show the attach button and what to enforce before the upload:
`enabled` (hide the button when false), `max_per_message`, `max_mb`, `types` (a list of MIME types; put it in `accept`).
It is present on every plan. The two older captures `41` and `42` below carry it; the first one shown (from the pictures-on release) predates it.

*Live capture `site-chat-pictures-on/06-credits-after-the-build.json`* (one scripted build that painted four pictures; stand-in model and picture provider, real app)

```
GET /api/v1/credits

HTTP 200
{
  "data": {
    "allowance": 1500,
    "spent": 24,
    "remaining": 1476,
    "resets_at": "2027-01-01T00:00:00+00:00",
    "subscription_tier": "professional",
    "upgrade_tier": "growth",
    "ai_images": {
      "enabled": true,
      "limit": 50,
      "used": 4,
      "credits_per_image": 4,
      "remaining": 46
    }
  }
}
```

> `spent` is the build's credits plus 4 per picture. `ai_images.remaining` = `limit - used` (null when `limit` is null).
> New field since the pictures-on release: **`ai_images.remaining`**. Older captures below this point predate it.

*Live capture `site-chat-pictures-on/09-credits-unlimited-plan.json`*

```
GET /api/v1/credits

HTTP 200
{
  "data": {
    "allowance": null,
    "spent": 0,
    "remaining": null,
    "resets_at": "2027-01-01T00:00:00+00:00",
    "subscription_tier": "enterprise",
    "upgrade_tier": null,
    "ai_images": {
      "enabled": true,
      "limit": null,
      "used": 0,
      "credits_per_image": 4,
      "remaining": null
    }
  }
}
```

> An Enterprise tenant: `allowance`, `remaining`, `ai_images.limit` and `ai_images.remaining` are null (unlimited).

*Live capture `site-chat-pictures-on/10-credits-pictures-switched-off.json`*: with `SITE_AI_IMAGES_ENABLED=false` the same call
answers `ai_images.enabled: false` and `credits_per_image: null`. Hide the button.

*Older live capture `41-credits.json`* (taken before the pictures-on release: no `ai_images.remaining` yet, and `enabled` was false by default)

```
GET /api/v1/credits
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": {
    "allowance": 1500,
    "spent": 10,
    "remaining": 1490,
    "resets_at": "2027-01-01T00:00:00+00:00",
    "subscription_tier": "professional",
    "upgrade_tier": "growth",
    "chat_images": {
      "enabled": true,
      "max_per_message": 4,
      "max_mb": 5,
      "types": [
        "image/jpeg",
        "image/png",
        "image/webp"
      ]
    },
    "ai_images": {
      "enabled": true,
      "limit": 50,
      "used": 1,
      "credits_per_image": 4
    }
  }
}
```

> After one scripted build, one scripted edit and one stubbed picture.

*Older live capture `42-credits-unlimited.json`* (same: no `remaining`)

```
GET /api/v1/credits
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": {
    "allowance": null,
    "spent": 0,
    "remaining": null,
    "resets_at": "2027-01-01T00:00:00+00:00",
    "subscription_tier": "enterprise",
    "upgrade_tier": null,
    "chat_images": {
      "enabled": true,
      "max_per_message": 4,
      "max_mb": 5,
      "types": [
        "image/jpeg",
        "image/png",
        "image/webp"
      ]
    },
    "ai_images": {
      "enabled": false,
      "limit": null,
      "used": 0,
      "credits_per_image": null
    }
  }
}
```

> An Enterprise tenant: `allowance` and `remaining` are null (unlimited).

Refresh it after every job ends (the `credits` event also carries the new numbers).

Fixtures: `41-credits.json`, `42-credits-unlimited.json`.

### POST /api/v1/sites/{site_id}/preview-token

*verified live.* **Not a new route**: the existing signed-preview endpoint (tenant admin; see the sites guide). It is repeated here
because the chat builder must call it **after every `version_saved`**. Body: `version_id` (optional; the head when omitted)
and `path` (optional, default `/`; take it from `pages[].path`). The answer's `url` is the iframe `src`.

**How the preview follows the head (decided, nothing new to build on the API):** a token is signed for **one version** and
lives `SITE_PREVIEW_TTL_SECONDS` (900 s in the captured run; at most 1800 s). It does **not** follow the head by itself.
So the FE does this:

1. On `version_saved` (and on `done`, and when it opens a project whose `draft_version_id` is not null), call
   `POST /sites/{id}/preview-token` with `{"version_id": <the event's version_id>, "path": <the page the customer is on>}`
   and set the iframe `src` to the returned `url`. Sending the version id (rather than omitting it) means the iframe shows
   exactly the version the event named, even if another save lands first.
2. When the customer picks another page, mint again with that `path` (same `version_id`), or reuse the token's host with a
   new path only if the renderer's bridge supports it (that is stream S2's contract, not this API's).
3. Before `expiresAt` passes (about 1 minute early) mint a fresh token for the same version and swap the `src`.
4. Do not mint per `section_ready`: the preview bridge (stream S2) refreshes a section in place; a new token is for a new version.
5. The route is rate limited per user (`429 rate_limited`, section 8): one mint per `version_saved` plus a page change is far
   under the limit; never mint on a timer faster than the expiry.

A project with no version yet answers `409 no_draft_version`: show the "building" state, not the iframe. A token that follows
the head on its own would need the renderer (a separate repository) to accept a token without a `ver` claim; that is a possible
later change for stream S2, not needed for the flow above.

*Live capture `53-preview-token.json`*

```
POST /api/v1/sites/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/preview-token
Cookie: access_token=<placeholder-jwt>
{
  "version_id": "b9e15e79-1a3d-4350-af2b-7a452286fbec",
  "path": "/menu"
}

HTTP 200
{
  "data": {
    "url": "https://a-website-for-my-home-cooking-business-i.sites.example.test/menu?preview=1&pt=<redacted-token>",
    "expiresAt": "2026-12-21T09:02:53Z",
    "version_id": "b9e15e79-1a3d-4350-af2b-7a452286fbec"
  }
}
```

> The existing preview route, called the way the chat builder must after each `version_saved`. The token is redacted (it was signed with a throwaway key) and the host is a fake domain.

*Live capture `54-preview-token-default-head.json`*

```
POST /api/v1/sites/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/preview-token
Cookie: access_token=<placeholder-jwt>
{}

HTTP 200
{
  "data": {
    "url": "https://a-website-for-my-home-cooking-business-i.sites.example.test/?preview=1&pt=<redacted-token>",
    "expiresAt": "2026-12-21T09:02:53Z",
    "version_id": "b9e15e79-1a3d-4350-af2b-7a452286fbec"
  }
}
```

> Without `version_id` the server previews the current draft head. The token is redacted.

*Live capture `52-preview-token-no-version.json`*

```
POST /api/v1/sites/65455bf7-a140-49d7-9cb3-a2a463bc4c2f/preview-token
Cookie: access_token=<placeholder-jwt>
{}

HTTP 409
{
  "code": "no_draft_version",
  "message": "There is nothing to preview yet."
}
```

> Before the first build has saved a version there is nothing to preview.

The token in the captures is redacted (`<redacted-token>`: it was signed with a throwaway key) and the host is a fake domain;
a real response carries a real JWT in `pt=` and the project's `slug.<sites domain>` host.

### POST /api/v1/sites/{site_id}/publish

> **Added 2026-12-24, changed 2026-12-25:** a draft that still has sample content is answered first with `409 sample_content_confirmation_required` (before the quality check); publishing again with `?confirm_samples=<draft_version_id>` (the id the 409 carries; it ties the confirmation to the draft the owner looked at, and an edited draft answers `409 sample_content_changed` with the new list) goes through. Two QA codes exist (`QA_MOBILE_NAV_MISSING`, `QA_SECTIONS_FEW`). Real bodies and the UX are in `fe-integration-guide-site-bundles.md`, section "Sample content is confirmed before publishing".

*verified live (stand-in QA worker, see the note under section 11).* **Not a new route**: the existing publish endpoint (tenant
admin), repeated here because publishing a chat-built site now runs a **quality check** first and the answer says what it
found. `data` is exactly the old body (the site, flat, as `/sites` returns it); **`quality_check` is new, and it is a
sibling of `data`, not a field inside it.**

**What happens.** The server asks the QA worker to open this exact draft in a browser at phone, tablet and desktop widths
and to look for what breaks (a page that scrolls sideways on a phone, a script the security policy blocks, a dead link,
unreadable text, a picture spot with no photo). **An error stops the publish; a warning does not.** Nothing is
published when it stops, and `has_unpublished_changes` is unchanged. The check takes **5 to 20 seconds, and up to about
100 seconds** when the worker is busy: show a progress state on the Publish button for the whole call and keep it disabled.

| Outcome | HTTP | Body | UI |
|---|---|---|---|
| Live, nothing to say | 200 | `quality_check.status` `passed`, `findings: []` | "Your site is live" |
| Live, with warnings | 200 | `quality_check.findings` lists them (warnings only) | "Your site is live. N things to improve", each with a fix |
| Not checked | 200 | `quality_check.status` `not_run` | say nothing about a check: the server's gate is off (staging before the QA worker exists) |
| Blocked | 422 `qa_blocked` | `findings` (errors first), `summary`, `not_verified` | "Fix these before publishing", each with a fix; the site stays as it was |
| Worker unavailable | 503 `qa_unavailable` | `retryable: true`, `retry_after_seconds` (also the `Retry-After` header) | "We could not check your site just now. Try again in a minute." **Not the site's fault.** Keep Publish enabled |

**A finding**, in the order the fields appear: `code` (`QA_...`, stable; key icons and links off it; **a code you do not
know is normal**, the worker adds codes, so fall back to `severity` and `message`), `severity` (`error` or `warning`),
`message` (a sentence **written by the backend for that code**; it never quotes the site's own text, so it is safe to show),
`page` (a path: `/` for the home page, `/menu` for another one), `section_id` and `element`. **`section_id` and `element`
are ABSENT, not null,** when the finding is about the whole page. `page` and `section_id` have the same shape as the chat's
`selected` object (`{page, id}`), so "Fix this with the AI" can send them as `selected` with a message built from `message`.
`element` is a CSS selector for the AI's repair prompt and a debug view: **do not show it to the owner.**

**The codes you will meet most**, with the meaning the backend gives them (the full list is `app/site_builder/qa_findings.py`):

| `code` | Severity (as sent) | Gate | What it means for the owner |
|---|---|---|---|
| `QA_CSP_VIOLATION` | error | blocks | something on the page (a script, style or picture from another website) was blocked for visitors' safety, so part of the page will not work |
| `QA_OVERFLOW_X` | error | blocks | something is wider than a phone screen, visitors can scroll sideways; `section_id` and `element` name it |
| `QA_UNFILLED_IMAGE_SLOT` | warning | does not block | a picture spot has no photo yet and shows a grey placeholder: offer "Add a photo" (the slots routes) |
| anything else | whatever the worker says | by that severity | the generic sentence for the severity (or the code's own sentence when the backend has one) |

`summary.errors` and `quality_check.warnings` are the **worker's counts**, and the worker counts one finding per blocked
load; `findings` lists each distinct problem once per page, so **the list can be shorter than the count** (capture 56: 4 errors,
3 listed). Show the list, not the count, as the number of things to fix. `not_verified` says what the check cannot prove (and,
for a site with more than 6 pages, that only the first 6 were checked): show it in a "what we did not check" fold-out; never
imply a clean pass beyond it. A QA check costs no credits.

*Live capture `55-publish-with-warnings.json`*

```
POST /api/v1/sites/2caac30b-1615-4496-94a5-8c0fee4b02d1/publish
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": {
    "id": "2caac30b-1615-4496-94a5-8c0fee4b02d1",
    "name": "Ada's Kitchen",
    "slug": "adas-kitchen",
    "status": "published",
    "blueprint": null,
    "draft_version_id": "1a6d2d39-7d8d-4872-8139-5f09b056791c",
    "draft_version_no": 2,
    "published_version_id": "1a6d2d39-7d8d-4872-8139-5f09b056791c",
    "published_version_no": 2,
    "has_unpublished_changes": false,
    "public_url": "https://adas-kitchen.sites.example.test",
    "published_at": "2026-12-23T10:19:40.468001+00:00",
    "plan_lapse": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-23T10:19:40.073986+00:00",
    "updated_at": "2026-12-23T10:19:40.215812+00:00"
  },
  "quality_check": {
    "status": "passed",
    "errors": 0,
    "warnings": 1,
    "findings": [
      {
        "code": "QA_UNFILLED_IMAGE_SLOT",
        "severity": "warning",
        "message": "A picture spot on this page has no photo yet, so a grey placeholder shows. Add a photo or remove the spot.",
        "page": "/",
        "section_id": "chef",
        "element": "section#chef > div.wrap > div.chef-card > img"
      }
    ],
    "not_verified": [
      "Mobile network and CPU throttling are not applied: timings and LCP are local-network numbers; byte and request counts are the reliable performance signals.",
      "Contrast is measured from a pixel grid behind each text box (30 points, worst 10th percentile); text with a transparent fill (gradient text) is skipped.",
      "External links were not probed (only internal links and anchors).",
      "Keyboard order, visible focus and screen-reader reading order are only covered by the axe rules that can run in a static page.",
      "Whether copy is accurate, well written or on brand is not checked here; that is the visual critique and the claim-grounding linter."
    ]
  }
}
```

> The QA worker is a LOCAL STUB serving a report copied unchanged from luran-sites `docs/evidence/bundle-qa/seeded-unfilled-slot.json` (the real worker's own output for a bundle site with a deliberate defect). Everything else is the shipped API and the real `HttpQaGate` over a real HTTP socket. One warning (an empty picture spot), no errors: the site goes live and the warning rides along.

*Live capture `56-publish-qa-blocked-csp.json`*

```
POST /api/v1/sites/42ad036e-138d-4f8c-ae41-1ccd6914dc92/publish
Cookie: access_token=<placeholder-jwt>

HTTP 422
{
  "code": "qa_blocked",
  "message": "The quality check found problems that must be fixed before this site can go live.",
  "findings": [
    {
      "code": "QA_CSP_VIOLATION",
      "severity": "error",
      "message": "Something on this page (a script, style or picture from another website) was blocked for your visitors' safety, so part of the page will not work.",
      "page": "/"
    },
    {
      "code": "QA_CSP_VIOLATION",
      "severity": "error",
      "message": "Something on this page (a script, style or picture from another website) was blocked for your visitors' safety, so part of the page will not work.",
      "page": "/menu"
    },
    {
      "code": "QA_CSP_VIOLATION",
      "severity": "error",
      "message": "Something on this page (a script, style or picture from another website) was blocked for your visitors' safety, so part of the page will not work.",
      "page": "/visit"
    }
  ],
  "summary": {
    "errors": 4,
    "warnings": 0
  },
  "not_verified": [
    "Mobile network and CPU throttling are not applied: timings and LCP are local-network numbers; byte and request counts are the reliable performance signals.",
    "Contrast is measured from a pixel grid behind each text box (30 points, worst 10th percentile); text with a transparent fill (gradient text) is skipped.",
    "External links were not probed (only internal links and anchors).",
    "Keyboard order, visible focus and screen-reader reading order are only covered by the axe rules that can run in a static page.",
    "Whether copy is accurate, well written or on brand is not checked here; that is the visual critique and the claim-grounding linter."
  ]
}
```

> The QA worker is a LOCAL STUB serving a report copied unchanged from luran-sites `docs/evidence/bundle-qa/seeded-csp.json` (the real worker's own output for a bundle site with a deliberate defect). Everything else is the shipped API and the real `HttpQaGate` over a real HTTP socket. Two blocked loads (a picture and a fetch from another website) on three pages: publish refused.

*Live capture `57-publish-qa-blocked-overflow.json`*

```
POST /api/v1/sites/959a4420-b254-47ed-a300-4ed44f2b394d/publish
Cookie: access_token=<placeholder-jwt>

HTTP 422
{
  "code": "qa_blocked",
  "message": "The quality check found problems that must be fixed before this site can go live.",
  "findings": [
    {
      "code": "QA_OVERFLOW_X",
      "severity": "error",
      "message": "Something on this page is wider than a phone screen, so visitors can scroll sideways. Make it narrower or let it wrap.",
      "page": "/",
      "section_id": "promo",
      "element": "section#promo > div.wrap > div.promo-banner"
    },
    {
      "code": "QA_TEXT_OFFSCREEN",
      "severity": "error",
      "message": "A word or line on this page is too long for the screen and gets cut off.",
      "page": "/",
      "section_id": "promo"
    }
  ],
  "summary": {
    "errors": 2,
    "warnings": 0
  },
  "not_verified": [
    "Mobile network and CPU throttling are not applied: timings and LCP are local-network numbers; byte and request counts are the reliable performance signals.",
    "Contrast is measured from a pixel grid behind each text box (30 points, worst 10th percentile); text with a transparent fill (gradient text) is skipped.",
    "External links were not probed (only internal links and anchors).",
    "Keyboard order, visible focus and screen-reader reading order are only covered by the axe rules that can run in a static page.",
    "Whether copy is accurate, well written or on brand is not checked here; that is the visual critique and the claim-grounding linter."
  ]
}
```

> The QA worker is a LOCAL STUB serving a report copied unchanged from luran-sites `docs/evidence/bundle-qa/seeded-overflow.json` (the real worker's own output for a bundle site with a deliberate defect). Everything else is the shipped API and the real `HttpQaGate` over a real HTTP socket. A promo banner wider than a phone: the finding names the section and the element.

*Live capture `58-publish-qa-unavailable.json`*

```
POST /api/v1/sites/1cc24692-ca54-48a1-a787-b1b6fa56049e/publish
Cookie: access_token=<placeholder-jwt>

HTTP 503
Retry-After: 30
{
  "code": "qa_unavailable",
  "message": "The quality check is not available right now, so the site was not published. Try again shortly.",
  "retryable": true,
  "retry_after_seconds": 30
}
```

> The worker is not running (a real refused connection). The API retries once, then fails closed: nothing is published and the answer says it is safe to try again.

A checker that accepts the request and never answers (`gaps/gaps-50-publish-qa-never-answers`, default settings:
**the publish request was held about 75 s** before this answer, so keep a spinner and do not set a shorter client
timeout; `Retry-After: 30`):

```
HTTP 503
{
  "code": "qa_unavailable",
  "message": "The quality check is not available right now, so the site was not published. Try again shortly.",
  "retryable": true,
  "retry_after_seconds": 30
}
```

*Live capture `59-publish-qa-not-run.json`*

```
POST /api/v1/sites/67255c01-2593-49d8-b937-5589e16d897c/publish
Cookie: access_token=<placeholder-jwt>

HTTP 200
{
  "data": {
    "id": "67255c01-2593-49d8-b937-5589e16d897c",
    "name": "Ada's Kitchen",
    "slug": "adas-kitchen-5",
    "status": "published",
    "blueprint": null,
    "draft_version_id": "a4c1ff4f-e1e1-4deb-88e9-534e07cb154a",
    "draft_version_no": 2,
    "published_version_id": "a4c1ff4f-e1e1-4deb-88e9-534e07cb154a",
    "published_version_no": 2,
    "has_unpublished_changes": false,
    "public_url": "https://adas-kitchen-5.sites.example.test",
    "published_at": "2026-12-23T10:19:42.922364+00:00",
    "plan_lapse": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-23T10:19:42.649673+00:00",
    "updated_at": "2026-12-23T10:19:42.681653+00:00"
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

> `SITE_QA_GATE=off` (the default until the QA worker is deployed; staging only): no check ran, the slot says `not_run`.

*Live capture `60-publish-cross-tenant.json`*

```
POST /api/v1/sites/2553324b-1b45-48a7-9934-f8637d317dcd/publish
Cookie: access_token=<placeholder-jwt>

HTTP 404
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

> Tenant B publishes tenant A's site id: 404 exactly like a missing site, and the QA worker is never called.

The other answers of this route are unchanged: `409 draft_changed` (the draft moved during the check: tell the owner and let them
publish again, do not retry silently), `409 no_draft_version`, `403 site_suspended`, `422 brand_not_allowed`, `422 invalid_spec`,
`429 rate_limited` and `429 publish_limit_reached` (both with `retry_after_seconds`).

### Publishing a chat-built site: what it writes, and the one error nobody on the owner's side can fix

**Publishing writes a new version.** A chat-built site is published pinned to the parts runtime (the shared script that
makes the site's contact form, cart and the like work) that is current at that moment, and the pin lives on the version. So
when the draft does not already carry that pin, `publish` saves a copy of the draft as a **new system version (note
"Published")** and makes it both the draft head and the published one. In `55` and `59` the project had one version (1)
and the answer says `draft_version_no: 2` and `published_version_no: 2`: **expect the number to go up by one on the first
publish, and do not treat the new version as an edit by the owner** (`author_type` is `system`). A second publish of the same
draft changes nothing. After the runtime is updated on the server, the next publish writes one more such version.

*Live capture `61-publish-parts-runtime-unavailable.json`*

```
POST /api/v1/sites/9b2c7d56-db39-47a7-8ef0-27883c4f75b7/publish
Cookie: access_token=<placeholder-jwt>

HTTP 503
{
  "code": "parts_runtime_unavailable",
  "message": "Publishing is unavailable right now. Please try again later."
}
```

> A deployed environment (`ENVIRONMENT=production`) with no `SITE_PARTS_HASH` whose renderer cannot be reached (a real refused connection), so the API cannot tell which parts runtime to pin on the published site. It refuses and publishes nothing, rather than pin a site to a runtime nobody confirmed. The answer carries no `retryable` flag and no `Retry-After`. Not the owner's doing: the operator fixes it.

`503 parts_runtime_unavailable`: the server could not find out which runtime to pin, so it published nothing and changed
nothing (`has_unpublished_changes` is as it was). The owner cannot fix it and retrying at once will not help; it clears when
the platform's renderer is reachable again, usually within a minute. **Show "Publishing is unavailable right now. Please
try again later." (the message as sent), keep Publish enabled, and do not tell the owner their site is broken.** It has no
`retryable` or `Retry-After`, unlike `qa_unavailable`; do not auto-retry in a loop, let the owner press the button again.

## 5. Watching a job: SSE first, polling as the fallback

**Use `GET /jobs/{id}/events`.** Open it right after the POST returns a `job_id`, and also whenever a project
or messages response says a job is already running (`active_job_id`), for instance after a page reload. The stream
**replays from the beginning when opened without `Last-Event-ID`** (events are kept for 24 hours), so reopening a running
job loses nothing.

| Event (`data.type`) | Payload | The UI does |
|---|---|---|
| `design_direction` | `palette[]`, `fonts[]`, `pages[]`, `tone` | show the plan in the chat ("warm and local, 4 pages") |
| `message_delta` | `text` | append to the assistant bubble (concatenate in order) |
| `section_ready` | `page`, `id` | ask the preview to refresh that section (`luran:refresh`) |
| `version_saved` | `version_id`, `number` | the head moved: update the version list and the project |
| `credits` | `spent`, `remaining` (null = unlimited) | update the meter |
| `error` | `code`, `message` | **terminal.** show `message`; see the code table in section 8 |
| `done` | none | **terminal.** unlock the composer; refetch messages, project and credits |

Rules:

* The stream **closes itself** after `done` or `error`. Exactly one of the two arrives; `error` is not followed by `done`.
* **Reconnect** with the browser's built-in `EventSource` (it sends `Last-Event-ID` for you) or send the header
  yourself: only later events are returned. Back off 1 s, 2 s, 4 s.
* The first line of the stream is `retry: 3000` (reconnect after 3 s); then events. The server sends a `: keepalive`
  comment line about every 15 s while a job is quiet; ignore it.
* If the job already ended and its events expired (or Redis lost them), the stream returns the missing closing events
  (a `version_saved` and `done` for a success, one `error` for a failure) **without an `id:`** and closes. Captured
  below (the job's Redis stream was deleted by hand, as it is after 24 hours).

  A quiet job (`gaps/gaps-20-stream-keepalive`; the server's maximum stream length was cut to 14 s so the read ends):

  ```text
  retry: 3000

  : keepalive
  ```

  Expired stream of a succeeded job (`gaps/gaps-21-stream-expired-succeeded`) and of a failed one (`gaps/gaps-22-stream-expired-failed`):

  ```text
  retry: 3000

  event: version_saved
  data: {"type":"version_saved","version_id":"<version id>","number":1}

  event: done
  data: {"type":"done"}
  ```

  ```text
  retry: 3000

  event: error
  data: {"type":"error","code":"output_truncated","message":"That site was bigger than we can build in one go. Ask for a smaller site first (fewer pages or sections), then add to it."}
  ```
* **Auth caveat:** `EventSource` cannot send an `Authorization` header. It works with the `access_token` cookie
  (`new EventSource(url, { withCredentials: true })`; the API origin must allow credentials). If the dashboard session is
  bearer-only, read the stream with `fetch` and a `ReadableStream` and send the header yourself. The captures were read
  with the cookie over plain HTTP from a script: **a browser `EventSource` across the real dashboard and API origins has not
  been tried** (section 11).
* **Polling fallback:** if the stream fails three times in a row or never delivers an event, poll
  `GET /jobs/{id}/status` every `poll_after_ms` (2000) until `status` is terminal, then refetch the messages. Polling gives
  you the outcome but **no live text**, so say "Working on it..." instead of streaming.
* After `done`: the assistant reply is stored as a message. Refetch `GET /threads/{id}/messages` rather than trusting
  the text you accumulated.

**`engine_unavailable` is the outcome of a job whose engine could not be started** (the job queue is unreachable), not the
normal path: the real engine (stream S3) is the shipped default and answers jobs through the queue. The job ends with
`{"type":"error","code":"engine_unavailable","message":"The website builder is not available yet."}` (fixture
`22-job-events-engine-unavailable.json`) and is `failed` with the same code, at no cost to the customer. Build the failure
UI for it; it is what an outage of the queue looks like. (The captures `20`, `20a` and `22` were taken with the test-only
runner that always ends this way, which produces the same bodies.) The success-path captures (`21-job-events-build.json`, `19-job-succeeded.json`, ...)
come from a **scripted** engine: the event types, ids, ordering, credits arithmetic and saved versions are real, the words
and sections are not.

## 6. State machines

**Job** `queued` -> `running` -> `succeeded` | `failed` | `canceled`. Only `queued` and `running` count as in flight.
**`canceled` is also the normal end of an edit that changed nothing** (the assistant asked a question back):
`error` is `null`, the stream ends with `done` (not `error`) and the reply is a normal message. Do not show it as a
failure. Captured (`gaps/gaps-13-edit-question-no-change`; `credits.spent` is the running monthly total):

```json
{
  "data": {
    "id": "<job id>",
    "kind": "edit",
    "status": "canceled",
    "site_id": "<uuid>",
    "thread_id": "<uuid>",
    "result_version_id": null,
    "result_version_no": null,
    "error": null,
    "duration_ms": 9,
    "pictures": null,
    "poll_after_ms": null,
    "created_at": "2026-12-30T12:49:18.219308+01:00",
    "started_at": "2026-12-30T12:49:19.536064+01:00",
    "finished_at": "2026-12-30T12:49:19.545314+01:00"
  }
}
```

Its event stream (the `data:` lines):

```text
data: {"type":"message_delta","text":"Which heading do you mean?"}
data: {"type":"credits","spent":21,"remaining":null}
data: {"type":"done"}
```
**One job per project at a time, across all its threads and all its tabs.** While one is in flight the composer is
disabled, restore is disabled, and slot changes are disabled; the API enforces it with `409 job_in_progress` and gives
you the `job_id` to attach to.

**Project** `draft` -> `published` (existing publish and unpublish endpoints) and `suspended` (an abuse takedown, set by
the platform). Building and editing a published project changes the **draft**; visitors see the change only after
publish. `has_unpublished_changes` drives the "Publish changes" button.

**Message life cycle.** The user message is saved the moment the POST returns (so a reload shows it). The assistant
message is saved when the job ends, with the final text, even if the tab was closed meanwhile. A failed job leaves an
assistant message with `error_code` set.

**Versions.** One linear chain. The AI, a restore and a slot fill each add a version at the head. The head is
`draft_version_id` on the project.

## 7. Field-nesting and naming traps

1. `POST /projects` returns **`site_id`**; the project object (list, get) calls the same value **`id`**. Threads carry
   `site_id`. Sites in the old API use `id`.
2. Version fields are **flat on the project** (`draft_version_id`, `draft_version_no`); the version objects only appear
   under `/versions`, in `restore`, and in `set slot`. Version numbers are `version_no` on a version and `number` in the
   `version_saved` event and `draft_version_no` on a project: three spellings, one meaning.
3. Paging differs: **messages** page by a message **id** (`before`, `next_before` is a UUID or null); **versions** page by a
   version **number** (`next_before` is an integer or null).
4. `meta.active_job_id` (messages) and `active_job_id` (project) are the same job: the project's one in-flight job.
5. `credits_exhausted` is a **flat** `{code, ...}` body with HTTP **402** here. The conversation-limit 402 used elsewhere in
   Luran nests as `{"detail": {"error": ...}}`: do not reuse that parser.
6. A stale edit is `409 site_changed` here (with `head_version_id`). The older `POST /sites/{id}/edit` says
   `409 stale_draft` with `current_version_id`. Do not mix the two screens.
7. `allowance` / `remaining` / `limit`: **null means unlimited**, not zero.
8. A **failed job is HTTP 200** on `GET /jobs/{id}/status`; the failure is in `status` and `error`.
9. Upload `url` ends in `.jpg` whatever `content_type` says (Cloudinary normalises); render from `url`.
10. On `GET /threads/{id}/messages` the **first page is the newest**, and each page is oldest first.
11. **`quality_check` is a sibling of `data`** on the publish answer (`{"data": {...site...}, "quality_check": {...}}`), not a field
    of the site; `GET /sites/{id}` and `GET /projects/{id}` have no such field. A 422 `qa_blocked` is flat
    (`{code, message, findings, summary, not_verified}`), and its `findings` are the same objects as `quality_check.findings`.
12. In a finding, **`section_id` and `element` are absent, not null,** for a page-wide problem; `page` is always present and is
    `/` for the home page (the worker's own value is the empty string; the backend turns it into a path).
13. `summary.errors` and `quality_check.warnings` count what the worker counted; `findings` lists each distinct problem once per
    page, so the list can be shorter. Never show the count as the number of rows.
14. **`attachments` lives on the message, `attachment_ids` is what you send.** Different names, different directions. A
    picture's `url` is an **API path** (`/api/v1/chat-attachments/{id}/content`), unlike a site upload's `url`, which is a full
    Cloudinary link: prepend the API origin and send the session with the request.
15. `chat_images` on `GET /credits` is a sibling of `ai_images`, not nested in it. A message's `text` is **`""`** (not missing)
    when it was sent with pictures only.

## 8. Every error you must handle

| HTTP | `code` | Where | Extra fields | What the UI does |
|---|---|---|---|---|
| 401 | none (`{"detail": "Could not validate credentials"}`) | any | | sign in again |
| 402 | `credits_exhausted` | POST /projects, POST messages, POST generate | `allowance`, `spent`, `remaining`, `resets_at`, `subscription_tier`, `upgrade_tier`, `upgrade_url` | upgrade or top-up prompt; **never a silent stop**. Also arrives as an `error` event (below) |
| 403 | none (`{"detail": "Not enough permissions. ..."}`) | any write | | hide write controls for non-admin staff |
| 403 | `site_limit_reached` | POST /projects | `limit`, `used` | "your plan includes N websites" + upgrade |
| 403 | `feature_not_in_plan` | POST /projects, POST messages | `feature`, `min_tier` | upgrade prompt |
| 403 | `ai_images_disabled` | POST generate | | should not happen: the button is hidden when disabled |
| 403 | `ai_image_limit_reached` | POST generate | `limit`, `used`, `resets_at` | "used this month's pictures" |
| 404 | `site_not_found` | every /projects route | | project gone or not yours: back to the list |
| 404 | `thread_not_found`, `job_not_found`, `version_not_found`, `slot_not_found`, `upload_not_found`, `offering_not_found` | as named | | treat as gone |
| 409 | `job_in_progress` | POST messages, restore, slots, generate | `job_id` | attach to that job's events |
| 409 | `site_changed` | POST messages | `head_version_id`, `head_version_no` | "The site changed. Showing the latest": reload, keep the typed text, let them resend |
| 409 | `already_current` | restore | | nothing to do |
| 409 | `draft_changed` | POST /sites/{id}/publish | | the draft moved while it was being checked: "The site changed while we checked it. Publish again." Do not retry silently |
| 409 | `upload_limit_reached` | upload | `limit` | "remove a picture you no longer use" |
| 409 | `idempotency_key_reused` | the three job POSTs | | a client bug: one key per user action |
| 413 | `file_too_large` | upload, POST /chat-attachments | | "10 MB at most" (chat pictures: the `max_mb` of `GET /credits`, 5 today) |
| 415 | `unsupported_media_type` | upload, POST /chat-attachments | | "JPEG, PNG or WebP" |
| 403 | `chat_images_disabled` | POST /chat-attachments, POST messages and projects with `attachment_ids` | | hide the attach button when `chat_images.enabled` is false |
| 404 | `attachment_not_found` | GET/DELETE /chat-attachments/{id}, `attachment_ids` | | the picture is gone (swept after 24 h unsent) or not yours: drop the thumbnail and ask them to attach it again |
| 409 | `attachment_in_use` | DELETE /chat-attachments/{id} | | the picture was already sent: keep it |
| 409 | `attachment_limit_reached` | POST /chat-attachments | `limit` | "Too many pictures are waiting. Unsent ones clear themselves after a day" (rare) |
| 422 | `too_many_attachments` | POST messages, POST projects | `limit` | "You can attach up to N pictures to one message" |
| 422 | `attachment_already_used` | POST messages, POST projects | | the thumbnail was sent before: re-upload it |
| 422 | `idempotency_key_required` | the three job POSTs | | a client bug: always send the key |
| 422 | `image_too_large_dimensions`, `offering_has_no_image` | upload, POST /chat-attachments, PUT slot | | say which picture to fix |
| 422 | `qa_blocked` | POST /sites/{id}/publish | `findings`, `summary`, `not_verified` | list the findings with a fix for each; nothing was published |
| 503 | `qa_unavailable` | POST /sites/{id}/publish | `retryable`, `retry_after_seconds` (and the `Retry-After` header) | "We could not check your site just now. Try again in a minute." Not a problem with the site; keep Publish enabled |
| 503 | `uploads_unavailable` | upload | | "try again in a moment" |
| 422 | none (`{"detail": [...]}`) | any body | `detail[].loc`, `msg` | field-level hint; a client bug for most |
| 429 | `rate_limited` | POSTs | `retry_after_seconds` | wait, then allow resend |
| 503 | `site_builder_disabled` | any | | "not available yet" |

The cross-cutting shapes, as placeholders:

*Live capture `43-unauthenticated.json`*

```
GET /api/v1/projects

HTTP 401
{
  "detail": "Could not validate credentials"
}
```

*Live capture `44-not-admin.json`*

```
POST /api/v1/projects
Cookie: access_token=<placeholder-jwt>
Idempotency-Key: capture-a1-3ce24e85
{
  "prompt": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff."
}

HTTP 403
{
  "detail": "Not enough permissions. Tenant admin access required."
}
```

> A support agent may read but not write.

*Live capture `45-cross-tenant-project.json`*

```
GET /api/v1/projects/65455bf7-a140-49d7-9cb3-a2a463bc4c2f
Cookie: access_token=<placeholder-jwt>

HTTP 404
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

> Tenant B asks for tenant A's project: the same 404 as a missing id.

*Live capture `46-cross-tenant-thread.json`*

```
GET /api/v1/threads/9d99be71-4f14-4f1c-aec5-90bb7f910462/messages
Cookie: access_token=<placeholder-jwt>

HTTP 404
{
  "code": "thread_not_found",
  "message": "Thread not found"
}
```

*Live capture `47-cross-tenant-job.json`*

```
GET /api/v1/jobs/e6415e81-9fd8-4bd5-a560-d310a9e98845/status
Cookie: access_token=<placeholder-jwt>

HTTP 404
{
  "code": "job_not_found",
  "message": "Job not found"
}
```

*Live capture `51-builder-disabled.json`*

```
GET /api/v1/projects
Cookie: access_token=<placeholder-jwt>

HTTP 503
{
  "code": "site_builder_disabled",
  "message": "The website builder is not available yet."
}
```

> The kill switch answers before authentication.

**Error codes inside an `error` event** (and in `JobOut.error.code`): `engine_unavailable` (stub, see section 5), the picture
job's `image_failed`, `image_refused` (the provider's content policy said no: ask for a different description) and
`upload_failed`,
`credits_exhausted` (the allowance ran out **during** the run: same prompt as the 402), `site_changed` (a second tab moved the
head and the one retry also failed), and the engine's own failure codes (table below). **No credits are charged for a
failed job.** Treat unknown codes as a failure and show the event's `message`; never show `code`.

**Engine failures, captured** (real engine runner, job row and event stream; the model is scripted, so the *trigger*
is staged and the codes and messages are the app's own). Not captured: `credits_exhausted` and `job_credit_limit`
raised mid-run, `claims_not_grounded`, `job_closed`.

| `error.code` | `error.message` (exact) | When | Capture (`gaps/`) |
|---|---|---|---|
| `invalid_output` | We could not turn your request into a valid website. Please try again. | the model's answer could not be turned into a site | `gaps-01` |
| `empty_output` | We could not turn your request into a valid website. Please try again. | the model answered nothing | `gaps-05` |
| `output_truncated` | That site was bigger than we can build in one go. Ask for a smaller site first (fewer pages or sections), then add to it. | the answer was cut off (too big) | `gaps-04` |
| `unsafe_output` | We could not make that safe to publish, so we did not keep it. Describe the page differently and try again. | failed the safety scan after repair | `gaps-02` |
| `unsafe_output` | Sites built here cannot ask visitors for passwords, PINs or card details. Describe what the page should do instead (an enquiry form, ordering on WhatsApp, or payment through Luran checkout) and try again. | asked for a password or card box | `gaps-03` |
| `request_declined` | I cannot build a page that copies a bank's sign-in. | the model refused; the message is the model's own words | `gaps-09` |
| `model_error` | The website writer had a problem. Please try again in a few minutes. | the provider failed the call | `gaps-06` |
| `provider_unavailable` | Website generation is temporarily unavailable. Please try again later. | no model provider available | `gaps-07` |
| `timed_out` | Generation took too long and was stopped. Please try again. | the provider timed out | `gaps-08` |
| `internal_error` | Something went wrong on our side. Please try again. | unexpected crash in the worker | `gaps-10` |
| `site_changed` | The site changed while this was being made. Please try again. | another tab changed the same section twice during an edit | `gaps-11` |
| `invalid_output` | We could not turn your request into a valid website. Please try again. | an edit whose changes fit nothing on the site | `gaps-12` |

One in full (`gaps/gaps-11-edit-site-changed`), the polled body and the only event of its stream:

```json
{
  "data": {
    "id": "<job id>",
    "kind": "edit",
    "status": "failed",
    "site_id": "<uuid>",
    "thread_id": "<uuid>",
    "result_version_id": null,
    "result_version_no": null,
    "error": {
      "code": "site_changed",
      "message": "The site changed while this was being made. Please try again."
    },
    "duration_ms": 54,
    "pictures": null,
    "poll_after_ms": null,
    "created_at": "2026-12-30T12:49:18.219308+01:00",
    "started_at": "2026-12-30T12:49:19.404838+01:00",
    "finished_at": "2026-12-30T12:49:19.458960+01:00"
  }
}
```

```text
data: {"type":"error","code":"site_changed","message":"The site changed while this was being made. Please try again."}
```

A failed build may have streamed `design_direction` and `section_ready` events first (and, when the engine
retried, the same sections twice); `internal_error` can arrive with no earlier event. Drop the draft sections from the
preview on `error`.

## 9. What stays as it is (do not rebuild)

These existing routes keep their shapes and are used by the chat builder: `GET /sites/usage` (the "2 of 3" counter),
`PATCH /sites/{id}` (rename), `DELETE /sites/{id}`, `POST /sites/{id}/preview-token` (the signed preview URL for the
iframe), `POST /sites/{id}/publish`, `POST /sites/{id}/unpublish`, the domains routes and the forms inbox. The old
spec-era `POST /sites/{id}/generate`, `/edit` and `/ops` are replaced by this API and removed in the close-out stream:
**do not use them in the chat builder.**

## 10. UX consequences the FE must surface (instructions, not trivia)

1. **Show when the AI left something out.** The AI omits sections that need facts it was not given (hours, address,
   testimonials) and lists them in its reply ("add your hours and I will add that section"). Do not hide or trim that reply.
2. **The name may change** after the first build (section 4, `POST /projects`). Update the sidebar when the job ends.
3. **Credits can run out mid-build.** The 402 may come as an HTTP error before the job starts or as an `error` event during
   it. Both get the same upgrade prompt, with the reset date from `resets_at`.
4. **A restore is a new version, not a rewind.** Say "Restored as version 3" and keep the old entries in the list.
5. **One thing at a time.** While a job runs, the composer, restore and slot controls are disabled with an explanation, and
   a second tab shows the same running job (from `active_job_id`).
6. **Unfilled picture slots warn at publish** (designed artwork shows meanwhile, never an empty box). Offer "add a picture" next to the warning.
7. **The AI picture button follows `GET /credits` `ai_images.enabled`, `limit` and `remaining`.** Hidden when disabled, `limit` is 0 or `remaining` is 0, never a dead button; show `credits_per_image` beside it.
8. **Secrets never go in chat.** Say so under the composer.
9. **A failed job is free.** Say "Nothing was charged" in the failure message when the job failed.
10. **Publish waits for a quality check: 5 to 20 seconds, up to about 100.** Show progress on the Publish button for the whole
    call and keep it disabled; a second click is a second publish.
11. **A blocked publish is not an error screen.** Say "Your site was not published yet. Fix these first" and list the findings
    (our `message`, plus the page; never `code` or `element`). Offer "Fix with the AI" on each, sending `{page, id}` from the finding
    as the chat message's `selected` when `section_id` is present. The site stays exactly as it was; the draft is unchanged.
12. **"We could not check your site" is not the site's fault.** `503 qa_unavailable` means the checker was down or slow:
    say so, wait `retry_after_seconds`, let them try again. Never describe it as a problem with their website, and never offer to
    publish without the check.
13. **Warnings arrive with a success.** After a 200, show `quality_check.findings` next to "Your site is live" (for example
    "A picture spot has no photo yet"; offer "Add a photo"). Show `not_verified` in a "what we did not check" fold-out. When
    `status` is `not_run`, say nothing about a check.
14. **Attach pictures from the composer, and say what they are for.** Show a paperclip button (hidden when
    `chat_images.enabled` is false), accept drag and drop and paste from the clipboard, show a thumbnail per picture with a
    remove button and a progress state, and block Send while an upload runs. Check type and size **before** the upload from
    `chat_images`, and show our `message` for what the server refuses. Under the composer: "The AI can see pictures: a design
    to copy, or your own photos and logo to put on the site. Say which."
15. **Do not promise pixel copies.** A screenshot is a reference for layout, spacing and style rebuilt with Luran's own parts. Text
    that cannot be read, and names, logos and wording that belong to someone else, are not copied: the AI says so in its reply
    (it may ask the owner to type the details). Show that reply as-is.
16. **A picture can cost a little.** The AI reads a screenshot like text: about 1,700 input tokens for a 1440x900 screenshot, well under
    one credit on top of the build. There is no separate price and no extra counter: it is inside the job's measured cost.


### The owner's own photo placed by the assistant (captured 2026-12-30)

A message sent with `attachment_ids`, the model tying the picture to a space (`gaps/gaps-40-owner-photo-job`,
`gaps/gaps-41-owner-photo-slots`; scripted model, fake Cloudinary, AI pictures switched off). The job ends
`succeeded`; the reply text as streamed:

```text
Added it.

Still empty: work two, work three and work four (AI pictures are switched off); they show designed artwork until a picture is added.

I put your picture in the work one.
```

The filled space in `GET /projects/{id}/slots` (first entry):

```json
{
  "slot": "work-one",
  "alt": "The photographer at the desk",
  "source": {
    "kind": "upload",
    "ref": "<uuid>",
    "url": "https://res.cloudinary.com/example/image/upload/v1/luran/sites/1.jpg",
    "origin": "upload",
    "credit": null
  }
}
```

Whether a real model picks the right space for the owner's words was not exercised.

## Builds paint their key pictures (pictures on)

*verified live (stand-in model and picture provider; the real OpenAI image call was not exercised).* Captures:
`docs/fe-integration-captures/site-chat-pictures-on/` (`01` to `10`), written by `tests/site_builder/capture_site_pictures.py`.

**What it is, in the owner's terms.** When Luran builds a website it now also paints the main pictures (the hero first, then the
main sections), so the first thing the owner sees is a site with real pictures, not boxes. There is **no new endpoint and no new
event**: the pictures are made inside the build job, before its first version is saved, so they arrive inside the one
`version_saved` of the build (capture `03`). The build simply takes up to about a minute longer.

**What the FE sees.**

| Where | What changes |
|---|---|
| `GET /projects/{id}/slots` after a build | slots the build painted come back `source.kind: "generated"` with a real `url` (capture `05`). A slot that could not be painted stays `kind: "none"`, `url: null` (capture `07`) |
| `GET /credits` | `spent` includes the pictures (4 credits each at launch); `ai_images.used` counts them; **new `ai_images.remaining`** (captures `01`, `06`) |
| `credits` event at the end of a build | its `spent` already includes the pictures (capture `03`) |

**How many.** At most 6 per build, never more than half of the plan's monthly pictures (at least one), only what the monthly
pictures and the credit allowance still cover, and only in slots that are empty (an upload or an Offerings photo the owner chose
is never replaced). Slots that would show a **person or a brand mark** (team, founder, avatar, testimonial, logo) are never painted:
Luran does not invent faces. These keep designed artwork until the owner uploads a real photo.

**Never a broken or empty box.** A slot with no picture (not painted, plan with no pictures, allowance spent, provider down) is
drawn by the renderer as **designed gradient artwork**, not a grey box. The QA gate still reports it as an unfilled slot
(`QA_UNFILLED_IMAGE_SLOT`, a warning that never blocks publishing), so the publish dialog's "add pictures" nudge stays.

**UX consequences the FE must surface (write these as UI, not as trivia).**

1. **Show the price.** Next to every "Make one for me" button show `credits_per_image` and the pictures left
   (`remaining`), e.g. "Each AI picture costs 4 credits. 46 pictures left this month." Never hard-code 4.
2. **Say the build included pictures.** After a build, the credits line goes down by more than the text alone used; a short
   "Includes N pictures" next to the cost avoids a surprise. Count the `generated` slots in `GET .../slots` for N.
3. **A failed or missing picture costs nothing.** If the provider is down the build still succeeds with empty slots (capture
   `07`, `08`: `used` and `spent` did not move for the pictures). Do not show an error; offer "Make one for me" per slot.
4. **A Free plan paints nothing.** `ai_images.limit` is `0`: no cost line, no button, only upload and "From my offerings".
5. **People slots stay empty on purpose.** Say "Add a real photo" there, not "Make one for me" failed.

**Since Q8** edits paint too, a refused or failed picture is named in `pictures` on the job status, and stock photos exist: see "Edits paint pictures, free stock photos, visible failures (Q8)" below.

**Error shapes** are unchanged: a picture request still answers `403 ai_images_disabled`, `403 ai_image_limit_reached`,
`403 feature_not_in_plan` or `402 credits_exhausted` (captures `38` to `40`). A build never fails because of its pictures.

**Not exercised live:** the real OpenAI call (model `gpt-image-2.6-flare`, 1536x1024, medium) and Cloudinary storage (the
`url` in the captures is a fake of the right shape); a build that runs out of time budget before the pictures (unit-tested).

## Edits paint pictures, free stock photos, visible failures (Q8)

*verified live (stand-in model, picture provider, stock service and storage; the real OpenAI, Unsplash and Pixabay calls were not exercised).*
Captures: `docs/fe-integration-captures/site-chat-pictures-edit-stock/` (`01` to `14`), written by
`tests/site_builder/capture_site_pictures_edit_stock.py`.

**What it is, in the owner's terms.** Before, only the first build painted pictures; asking the chat for images later left empty
spaces and an assistant that promised pictures it could not make. Now an **edit** also paints the empty picture spaces it added
or re-described (or every empty space when the owner's message is about pictures), within the plan's pictures and credits, never
over the owner's own photo and never a person (team, founder, avatar, testimonial, logo). The owner can also ask for **free stock
photos** (Unsplash first, then Pixabay): they cost no AI picture and no credits. The assistant's reply now says truthfully what was made, what was
left and why. There is **no new endpoint and no new event**: the sentences arrive as ordinary `message_delta` events (capture `05`).

**What the FE sees (all additive).**

| Where | What changes |
|---|---|
| `GET /jobs/{id}/status` (`JobOut`) | **new `pictures`** object, or `null` when the job tried no picture (captures `03`, `06`, `09`, `13`) |
| `GET /projects/{id}/slots`, `PUT .../slots/{slot}` | `source` gains **`origin`** (`upload`, `generated`, `stock`, `offering`, or `null` while empty) and **`credit`** (the photographer, only for `stock`) (capture `10`) |
| `message_delta` text of a build or edit | ends with a short picture note when pictures were tried (captures `02`, `05`, `08`, `12`) |

**`pictures` (job status).** Copied from capture `03` (a provider refusal on an edit; the edit still saved):

```json
{
  "data": {
    "id": "<job id 1>",
    "kind": "edit",
    "status": "succeeded",
    "site_id": "<site id>",
    "thread_id": "<thread id>",
    "result_version_id": "<uuid>",
    "result_version_no": 2,
    "error": null,
    "duration_ms": 52,
    "pictures": {
      "stock": [],
      "failed": [
        {
          "code": "image_org_unverified",
          "slot": "work-one",
          "message": "our picture service account still has to be approved"
        },
        {
          "code": "image_org_unverified",
          "slot": "work-two",
          "message": "our picture service account still has to be approved"
        },
        {
          "code": "image_org_unverified",
          "slot": "work-three",
          "message": "our picture service account still has to be approved"
        },
        {
          "code": "image_org_unverified",
          "slot": "work-four",
          "message": "our picture service account still has to be approved"
        }
      ],
      "notice": false,
      "reason": "provider_failed",
      "generated": [],
      "not_tried": 0,
      "stock_available": true,
      "left_empty_for_people": []
    },
    "poll_after_ms": null,
    "created_at": "2026-12-25T08:45:32.163956+00:00",
    "started_at": "2026-12-25T08:45:32.842203+00:00",
    "finished_at": "2026-12-25T08:45:32.894896+00:00"
  }
}
```

* `generated` / `stock`: slots filled by this job. `failed`: one entry per slot a picture was not made or not added, with a stable `code`
  (`image_org_unverified`, `image_auth`, `image_model_unavailable`, `image_bad_request`, `image_quota`, `image_rate_limited`,
  `image_timeout`, `image_refused`, `image_not_configured`, `image_failed`, `upload_failed`, `no_results`, `rate_limited`,
  `provider_auth`, `provider_error`, `owner_photo`) and a plain `message` fit for a tooltip. `left_empty_for_people`: slots left empty
  on purpose. `not_tried`: empty slots over the per-job cap. `reason`: why nothing was tried (`plan_has_no_pictures`, `plan_pictures`,
  `credits`, `disabled`, `no_slots`, `stock_asked`, `provider_failed`, ...). `stock_available`: false when no Pixabay key is set up (Unsplash is switched off by default).
  `notice`: true on the one job that carried the stand-in note.
* **Show it, do not hide it.** When `failed` is not empty, show the `message` near the reply (a small "Pictures: ... " line) and keep
  "Make one for me" and "Upload" on those slots. A failed picture costs nothing.

**Stock photos and origin.** A stock photo is stored as an `upload` in the bundle (the bundle contract has no `stock` kind), so
**`source.kind` is `upload` for it: read `source.origin`** to tell it from the owner's own upload. An **Unsplash** photo is
**hotlinked** (Unsplash's API rules require it): `source.url` is an `https://images.unsplash.com/...` address, so the dashboard's
image allow-list (CSP `img-src`, `next/image` `remotePatterns` if used) must allow `images.unsplash.com` wherever it shows slot
pictures. A **Pixabay** photo is downloaded and stored by Luran, so its `url` is a Cloudinary address like any other. Copied from capture `10`:

```json
{
  "slot": "work-one",
  "alt": "A studio desk",
  "source": {
    "kind": "upload",
    "ref": "<uuid>",
    "url": "https://images.unsplash.com/photo-1?ixid=abc1&w=1600&q=80",
    "origin": "stock",
    "credit": {
      "page_url": "https://unsplash.com/photos/u1?utm_source=luran&utm_medium=referral",
      "provider": "unsplash",
      "photographer": "Ada Lens",
      "photographer_url": "https://unsplash.com/@ada?utm_source=luran&utm_medium=referral"
    }
  }
}
```

* **UX instruction (one notice for the whole site).** At publish time, if any slot has `origin` `generated` or `stock`, show ONE
  notice: "Some pictures are AI-made or free stock photos. Replace them with your own before publishing if visitors should see your
  real photos." Do not repeat it per picture. For a stock photo show "Photo by {credit.photographer} on {Unsplash|Pixabay}" with
  the photographer linked to `credit.photographer_url` and the provider linked to `credit.page_url` (Unsplash requires both, linked,
  wherever its photo is shown; the links already carry the `utm_source=luran&utm_medium=referral` parameters, do not strip them) next
  to the picture in the editor. The published site prints the same credit itself (see "What the renderer receives").
* The assistant says the stand-in note itself **once per site** (the first time pictures or stock photos are added); do not add your
  own per-message warning.

**Without a stock key** (capture `13`; capture `12` holds the reply, which says that Unsplash and Pixabay photos are not switched on
for Luran yet, that the assistant cannot browse Unsplash, Freepik or other sites, how many AI pictures the plan can still make this
month, and that the owner can upload their own photos): no AI picture is spent on that request.

```json
{
  "data": {
    "id": "<job id 4>",
    "kind": "edit",
    "status": "succeeded",
    "site_id": "<site id>",
    "thread_id": "<thread id>",
    "result_version_id": "<uuid>",
    "result_version_no": 5,
    "error": null,
    "duration_ms": 41,
    "pictures": {
      "stock": [],
      "failed": [],
      "notice": false,
      "reason": "stock_asked",
      "generated": [],
      "not_tried": 0,
      "stock_available": false,
      "left_empty_for_people": []
    },
    "poll_after_ms": null,
    "created_at": "2026-12-25T08:45:32.163956+00:00",
    "started_at": "2026-12-25T08:45:33.271462+00:00",
    "finished_at": "2026-12-25T08:45:33.313031+00:00"
  }
}
```

**What the renderer receives (not an FE concern, recorded because it was a bug).** A filled slot stores the asset id in `source.ref`,
but the renderer reads `source.ref` as the picture address. The public bundle now carries the **address** (capture `11`), so pictures
show on the preview and the published site. `GET .../slots` still returns the id in `ref` and the address in `url`. When the page
shows a stock photo the by-host body also carries a top-level **`photoCredits`** (absent otherwise), which the renderer **ignores**: visitors see no photo credit anywhere (no footer line, no label; owner decision
2026-12-25, luran-sites PR #36). Pixabay is the stock source and Unsplash is switched off (`SITE_STOCK_UNSPLASH_ENABLED=false`), so new sites get Pixabay
photos on our own Cloudinary address; the capture below was taken with a fake Unsplash-style client and shows the data shape only. `slots` names the slots each credit belongs to.
This prose describes renderer behaviour (not a captured response; the JSON below is the capture):

```json
{
  "bundle": {
    "assets": [
      {
        "alt": "A studio desk",
        "slot": "work-one",
        "source": {
          "ref": "https://images.unsplash.com/photo-1?ixid=abc1&w=1600&q=80",
          "kind": "upload"
        }
      }
    ]
  },
  "photoCredits": [
    {
      "provider": "unsplash",
      "photographer": "Ada Lens",
      "photographerUrl": "https://unsplash.com/@ada?utm_source=luran&utm_medium=referral",
      "pageUrl": "https://unsplash.com/photos/u1?utm_source=luran&utm_medium=referral",
      "slots": [
        "work-one"
      ]
    }
  ]
}
```

(The first slot is shown; the full body is capture `11`.)

**Limits.** An edit paints at most 4 pictures (`SITE_AI_EDIT_IMAGES_MAX`) and adds at most 6 stock photos. A request that asks for
free stock photos spends no AI picture, even when stock is not set up.

**Not exercised live:** a real OpenAI image call (model, size, organisation verification), a real Unsplash search plus download-tracking
call, and a real Pixabay search and download; the shapes of all three come from their documentation (the Unsplash and Pixabay mock
transports in `tests/site_builder/test_edit_pictures_stock.py` are written from the same pages). The public bundle in capture `11` was produced by calling the same function the
public endpoint uses, not over HTTP.

## The assistant follows through (Q11)

*verified live (stand-in model, picture provider, stock service and storage; the real model, OpenAI and Unsplash calls were not exercised).*
Captures: `docs/fe-integration-captures/site-chat-ai-follow-through/` (`01` to `08`), written by
`tests/site_builder/capture_site_ai_follow_through.py`.

**What it is, in the owner's terms.** The assistant now reads the whole conversation (its own earlier answers too) and the list of picture
spaces, so "all image spaces", "the ones you sketch" and "these" mean something. It does the whole job in one turn: on "fill every picture
space" every empty space ends filled (a free photo, else an AI picture, else the designed artwork) and the reply says exactly which spaces
stayed empty and why. It no longer lectures about replacing pictures. When the owner says it is practice (or asks for pictures of people),
people spaces are filled as **samples**; publishing a site that holds a sample picture first asks the owner to confirm (it is **not** blocked: see the bundles guide, "Sample content is confirmed before publishing").
**No new endpoint, no new SSE event, no new field on a slot.**

**What the FE sees (all additive).**

| Where | What changes |
|---|---|
| `message_delta` text of an edit | now reads: one plan sentence first, then (optionally) the model's own sentences, a `Changed: ...` line, then a verified picture note (captures `01`, `04`). Keep rendering it as plain text, in order |
| `GET /jobs/{id}/status` `pictures` | new keys **`targets`** (slots the pass tried to fill), **`unfilled`** (`[{"slot", "why"}]`, from the final bundle) and **`samples`** (slots filled as sample pictures). `generated`, `stock`, `failed`, `notice`, `reason` are as in Q8 (captures `02`, `05`) |
| `POST /sites/{id}/publish` | the sample-content answer is `409 sample_content_confirmation_required` (it also lists `"kind": "photo"` entries, with `slots`); `?confirm_samples=<draft_version_id>` goes through (captures `07`, `08`); `?confirm_samples=true` confirms nothing |

**Reply text, copied from capture `01`** (turn 1 of "add free images for all the image spaces"; the picture service was down in the capture):

```
Fill every picture space with a free stock photo.

Done.

Filled 1 of 4 empty picture spaces. I added 1 free stock photo from Unsplash (work one); the photographers are credited on the page. Still empty: work two, work three and work four (no free photo matched those words; the picture service failed); they show designed artwork until a picture is added. One note: these pictures are stand-ins, so replace them with your own before you publish if visitors should see your real photos.
```

**Capture `04`** (turn 2, "this is for practice ... I need all image spaces to be filled"): the AI made the three that stock could not, the person space
is a sample, and the model's own "please replace them before you publish" sentence was dropped. The reply now says nothing more about publishing: the dialog does:

```
Fill every empty picture space with a stock photo or a drawn picture.

I made 3 AI pictures (work two, work three and work four). work two holds a sample picture of people, as you asked.
```

**`pictures` after turn 2** (capture `05`, trimmed to the new keys): `"targets": ["work-two","work-three","work-four"]`, `"unfilled": []`, `"samples": ["work-two"]`, `"generated": ["work-two","work-three","work-four"]`.
**After turn 1** (capture `02`): `"unfilled": [{"slot": "work-two", "why": "no free photo matched those words; the picture service failed"}, ...]`.

**Publish asks for confirmation while a sample picture is present** (capture `07`, `409`; nothing is published):

```json
{
  "code": "sample_content_confirmation_required",
  "message": "Your site still has sample content (1 sample picture). These are stand-ins, not your own content. To publish anyway, confirm that you have seen this list.",
  "samples": [
    {
      "page": "/",
      "section_id": "selected",
      "kind": "photo",
      "count": 1,
      "slots": [
        "work-two"
      ]
    },
    {
      "page": "/work",
      "section_id": "work-grid",
      "kind": "photo",
      "count": 1,
      "slots": [
        "work-two"
      ]
    }
  ],
  "counts": {
    "photo": 1
  },
  "draft_version_id": "<draft version id>",
  "confirm_with": "confirm_samples=<draft version id>"
}
```

Then `POST /sites/{id}/publish?confirm_samples=<draft_version_id>` answers `200` (capture `08`, `data` cut to two fields):

```json
{
  "data": {
    "status": "published",
    "published_version_id": "<uuid>"
  }
}
```

**Traps.**
- `samples[]` is **per section** (the same picture shown in two sections is two entries, both carrying the same `slots`); `counts` is **per picture space**, so it reads `{"photo": 1}` here. Use `counts` for the headline.
- A slot filled as a sample still reads `source.origin` `generated` or `stock` in `GET /slots`: there is **no** sample flag on the slot. Read `pictures.samples` on the job, or the publish `422`, to know.
- The owner's own upload or offering picture for that slot (`PUT .../slots/{slot}`) removes the sample mark, so publishing asks nothing about it any more.

**UX consequences to surface.** (1) When `pictures.unfilled` is not empty, show it as a plain list next to the reply, with the `why`, and offer the "make one" /
upload buttons per space (the sentence already says they show designed artwork). (2) When `pictures.samples` is not empty, a small "sample" badge on those spaces is enough. Publishing then shows the confirmation dialog described in the bundles guide ("Publish anyway"); do not add a second warning in the chat panel.

**Not exercised live:** the real model's `@@plan` and reply wording, the real Unsplash and OpenAI image calls, and a thread with more than
the six most recent turns being clipped (unit-tested).

## 11. Verification table

How far to trust each part. **LIVE** = captured from the running API by `scripts/capture_site_chat.py` (the capture file is
named in each row). **LIVE (stand-in)** = the route is real but a dependency was replaced, as stated. **NOT EXERCISED** = no
live capture; the basis is given. Re-run the script (see its docstring) to re-derive every LIVE row.

| Section | Status | Basis |
|---|---|---|
| Models, fixtures, captures and OpenAPI agree | **verified by test** | `tests/site_builder/test_chat_api_contract.py`: placeholder fixtures and live captures validate against `app/schemas/site_chat.py`; the OpenAPI file is rebuilt and compared; every capture body appears in this guide verbatim |
| Projects: create, replay, list, get (`01`, `02`, `03`, `07`, `08`) | **LIVE** | real DB and ledger; the build job was held to show `active_job_id` |
| Threads and messages: list, create, send, paging (`09` to `13`) | **LIVE (stand-in)** | real DB; the engine that answers is scripted |
| `job_in_progress`, `site_changed`, `credits_exhausted`, plan limits, validation, rate limit (`04`, `05`, `06`, `14` to `17`, `50`) | **LIVE** | real gates. The exhausted allowance and the 0-website plan were set on the capture tenants through the capability override |
| Job status and failure (`18`, `19`, `20`) | **LIVE (stand-in)** | `19` comes from the scripted engine; `20` comes from the test-only runner that always ends a job as `engine_unavailable`: the same body the shipped engine's start-up failure produces |
| Event stream: framing, ids, ordering, `Last-Event-ID` reconnect, terminal close (`21`, `22`, `23`, `24`) | **LIVE (stand-in)** | real Redis stream and SSE endpoint; the events were emitted by the scripted engine and the stubbed picture job |
| SSE keep-alive comment and the synthesized closing events after the stream expired (`gaps/20` to `22`) | **LIVE (stand-in)** | real Redis stream and endpoint; the stream was deleted by hand and the maximum stream length shortened for the keep-alive read |
| `EventSource` with the cookie across the dashboard and API origins | **NOT EXERCISED** | the captures sent the cookie from a script; CORS and credentials need a browser check by S5 |
| Versions and restore (`25` to `28`, `48`) | **LIVE (stand-in)** | real storage from stream S1; the versions were written by the scripted engine and a direct slot fill |
| Slots, uploads, set slot (`29` to `36`, `49`) | **LIVE (stand-in)** | real validation and tenant checks; **Cloudinary is stubbed** (the `url` is shaped like a real one and never fetched). The offering success path and cross-tenant refs: captured (`gaps/30` to `36`) |
| AI pictures (`24`, `37` to `40`) | **LIVE (stand-in)**, on by default | real job, ledger, cap and credit gate; the **picture model and Cloudinary are stubbed**. The OpenAI client has never run against the real service |
| Builds paint pictures (`site-chat-pictures-on/01` to `10`) | **LIVE (stand-in)** | real API, real job sink, real engine runner and credits ledger; scripted model, fake picture provider and storage. Not exercised: the real OpenAI call, a build short of time, two builds of one tenant racing for the last pictures (unit-tested) |
| Edits paint pictures, stock photos, `pictures` detail, slot `origin`/`credit` (`site-chat-pictures-edit-stock/01` to `14`) | **LIVE (stand-in)** | real API, job sink, engine runner, ledger and Postgres; scripted model, fake picture provider, fake stock client, fake storage. Not exercised: real OpenAI image calls, real Unsplash and Pixabay calls, the public by-host answer was captured over HTTP for uploads (`site-chat/gaps/36`), not for stock or AI pictures |
| The assistant follows through: plan, verified reply, `pictures.targets`/`unfilled`/`samples`, sample picture listed for confirmation at publish (`site-chat-ai-follow-through/01` to `08`) | **LIVE (stand-in)** | real API, job sink, engine runner, ledger and Postgres; scripted model, fake stock and picture providers, fake storage. Not exercised: a real model's wording, real Unsplash and OpenAI calls |
| Credits (`41`, `42`) | **LIVE** | `spent` is measured from the jobs' recorded cost; the scripted engine records a flat 2 credits per job, so the numbers are not what a real build costs |
| Plan numbers (credits, pictures per month) | the owner's (2026-12-23); **can change**: read them from the API, never hard-code | `app/services/plan_catalog.py`, migration `sb29_site_plan_allowances` |
| Publish with the quality check (`55` to `61`) | **LIVE (stand-in worker)** | the real route, gate client, signing, mapping and tenant check; **the QA worker is a local stub** serving the luran-sites worker's own reports for bundle sites with a deliberate defect (a CSP violation, an overflow, an unfilled picture spot). **Not exercised: the real worker rendering the real renderer's draft through our signed preview link** (a luran-sites run on the QA VM), and a finding the worker has never produced |
| The `qa_unavailable` timeout path (a worker that accepts and never answers; `gaps/50`) | **LIVE (stand-in)** | a local socket that never answers; the request took 75 s. Capture `58` is a refused connection |
| Preview token flow (`52` to `54`) | **LIVE (stand-in)** | real route, gates and signing with a throwaway key on a fake domain; the token is redacted. **Whether the renderer shows the page, and the bridge refresh, are not exercised** (stream S2) |
| `pages` on the project payload (`07`, `08`, `26`) | **LIVE** | read from the saved head bundle; the scripted engine's two pages |
| Access: 401, role 403, cross-tenant 404, kill switch (`43` to `47`, `51`) | **LIVE** | cross-tenant: tenant B reads tenant A's ids |
| Chat pictures: upload, content, delete, `attachments` on messages, `chat_images` in credits, all error rows above (`62` to `75`, `41`, `42`) | **LIVE** | real DB, validation, storage and tenant checks on a local API. The body of `66` is a real JPEG: only its headers are captured |
| What the AI does with a picture (reads a design, places an owner photo, asks a question) | **NOT EXERCISED live** | needs a model key, and none was available. Unit-tested with a fake model client that asserts the image blocks and prompts (`tests/site_builder/test_chat_image_engine.py`) |
| Placing the owner's photo on the site (`gaps/40`, `41`) | **LIVE (stand-in)** | real API, engine runner and Postgres; scripted model and fake Cloudinary. The real Cloudinary upload was not exercised |
| Engine failure codes, the `canceled` question turn (`gaps/01` to `13`) | **LIVE (stand-in)** | real engine runner, job sink and ledger; scripted model, in-memory event store |
| Real model output and build duration | **NOT EXERCISED** | no paid model call in any capture run |
