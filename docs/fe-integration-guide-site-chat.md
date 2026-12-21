# FE integration guide: Site Builder chat API (projects, threads, messages, history, images, credits)

> **CONTRACT DRAFT, real captures pending.** Every body below is a **placeholder** copied from
> `tests/site_builder/fixtures/chat_api/*.json`, a file validated against the Pydantic models in
> `app/schemas/site_chat.py` (so the *shape* is checked by a test) but **never returned by a running server**.
> Ids start `0a0a0a0a-`, `0b0b0b0b-` ... and timestamps are in 2099 on purpose: if you see one of those in a real
> response, something is wrong. The backend routes do not exist yet (stream S4 tasks T2 to T8); this document and the
> OpenAPI file `docs/openapi/site-chat.openapi.json` exist so the dashboard chat builder (stream S5) can be built and
> mocked now. When the routes ship, this guide is rewritten from real captures and each row of the verification
> table (section 11) flips from `DRAFT` to `LIVE`. Until then, build against the shapes, not against the exact
> copy of the `message` strings.

**Audience:** the dashboard team. **Backend branch:** `feature/site-chat-api`. **Design:**
`docs/superpowers/specs/2026-12-20-site-builder-chat-first-design.md` (sections 5.1, 5.4, 5.7, 6.1).
**Machine-readable:** `docs/openapi/site-chat.openapi.json` (OpenAPI 3.1, generated from the models).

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

Every endpoint section starts with who may call it and ends with the fixtures it is built from. Each says **contract
draft, real captures pending** because that is the honest state today.

### GET /api/v1/projects

*contract draft, real captures pending.* Any staff role. Lists the tenant's projects, **most recent activity first**.
Not paged (a plan allows a handful). For the "2 of 3 websites" counter use the existing `GET /api/v1/sites/usage`
(`data.sites.used` / `data.sites.limit`; `limit: null` means unlimited).

*Fixture `07-list-projects.json` (placeholder)*

```
GET /api/v1/projects

HTTP 200
{
  "data": [
    {
      "id": "0a0a0a0a-0000-4000-8000-000000000001",
      "name": "Placeholder Bakery",
      "slug": "placeholder-bakery",
      "status": "published",
      "draft_version_id": "0e0e0e0e-0000-4000-8000-000000000002",
      "draft_version_no": 2,
      "published_version_id": "0e0e0e0e-0000-4000-8000-000000000002",
      "published_version_no": 2,
      "has_unpublished_changes": false,
      "public_url": "https://placeholder-bakery.sites.example.test",
      "published_at": "2099-01-15T09:01:30+00:00",
      "plan_lapse": null,
      "suspended_at": null,
      "suspended_reason": null,
      "created_at": "2099-01-15T09:00:00+00:00",
      "updated_at": "2099-01-15T09:01:30+00:00",
      "thread_count": 1,
      "last_message_at": "2099-01-15T09:01:30+00:00",
      "active_job_id": null
    },
    {
      "id": "0a0a0a0a-0000-4000-8000-000000000002",
      "name": "Placeholder Portfolio",
      "slug": "placeholder-portfolio",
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
      "created_at": "2099-01-15T09:00:00+00:00",
      "updated_at": "2099-01-15T09:01:30+00:00",
      "thread_count": 0,
      "last_message_at": null,
      "active_job_id": null
    }
  ]
}
```

> Newest activity first. Not paged: a plan allows at most a few projects. For "2 of 3" use GET /api/v1/sites/usage (unchanged).

`ProjectOut` carries the `/sites` fields **flat** (`draft_version_id`, `published_version_id`, ...) plus three chat
fields: `thread_count`, `last_message_at`, `active_job_id`. A project with no build yet has `draft_version_id: null`.
Fixtures: `07-list-projects.json`, `43-unauthenticated.json`, `51-builder-disabled.json`.

### POST /api/v1/projects

*contract draft, real captures pending.* Tenant admin. Needs `Idempotency-Key`. Creates the project (the `sites` row),
its first thread, saves the prompt as the first user message and starts the build job, all in one call.
`prompt` is 1 to 4000 characters. A thin prompt is fine: the AI builds with sensible assumptions and says so in its
reply. **The project's `name` starts as a short title taken from the prompt and the build may rename it** once the AI
knows the business name: refresh the project when the job is done.

*Fixture `01-create-project.json` (placeholder)*

```
POST /api/v1/projects
Idempotency-Key: placeholder-key-0001
{
  "prompt": "I run a bakery in Lagos. Build me a store site."
}

HTTP 202
{
  "data": {
    "site_id": "0a0a0a0a-0000-4000-8000-000000000001",
    "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
    "job_id": "0d0d0d0d-0000-4000-8000-000000000001",
    "message_id": "0c0c0c0c-0000-4000-8000-000000000001"
  }
}
```

> First prompt. 202: the build runs as a job; open GET /jobs/{job_id}/events.

A replay of the same key and body returns **200** with the same ids:

*Fixture `02-create-project-replay.json` (placeholder)*

```
POST /api/v1/projects
Idempotency-Key: placeholder-key-0001
{
  "prompt": "I run a bakery in Lagos. Build me a store site."
}

HTTP 200
{
  "data": {
    "site_id": "0a0a0a0a-0000-4000-8000-000000000001",
    "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
    "job_id": "0d0d0d0d-0000-4000-8000-000000000001",
    "message_id": "0c0c0c0c-0000-4000-8000-000000000001"
  }
}
```

> Same Idempotency-Key and same body: 200 with the SAME ids, nothing is spent twice.

Errors you must handle here:

*Fixture `03-create-project-idempotency-key-required.json` (placeholder)*

```
POST /api/v1/projects
{
  "prompt": "A portfolio for a software developer."
}

HTTP 422
{
  "code": "idempotency_key_required",
  "message": "Send an Idempotency-Key header (8 to 80 letters, digits or - _ . :) so a retry cannot use a second generation."
}
```

*Fixture `04-create-project-site-limit.json` (placeholder)*

```
POST /api/v1/projects
Idempotency-Key: placeholder-key-0001
{
  "prompt": "Another site."
}

HTTP 403
{
  "code": "site_limit_reached",
  "message": "You have reached the number of websites your plan includes.",
  "limit": 3,
  "used": 3
}
```

> `max_sites` counts projects. Same code and fields as POST /sites today.

*Fixture `05-create-project-credits-exhausted.json` (placeholder)*

```
POST /api/v1/projects
Idempotency-Key: placeholder-key-0001
{
  "prompt": "Another site."
}

HTTP 402
{
  "code": "credits_exhausted",
  "message": "You have used all of this month's website credits.",
  "allowance": 1000,
  "spent": 1000,
  "remaining": 0,
  "resets_at": "2099-02-01T00:00:00+00:00",
  "subscription_tier": "lite",
  "upgrade_tier": "professional",
  "upgrade_url": "/dashboard/billing"
}
```

*Fixture `06-create-project-feature-not-in-plan.json` (placeholder)*

```
POST /api/v1/projects
Idempotency-Key: placeholder-key-0001
{
  "prompt": "A site."
}

HTTP 403
{
  "code": "feature_not_in_plan",
  "feature": "sites",
  "min_tier": "free",
  "message": "Websites are not included in your current plan."
}
```

> Lapsed account or a plan with a 0 allowance. Placeholder copy: the real `message` is built by the entitlements module.

Fixtures: `01-create-project.json`, `02-create-project-replay.json`, `03-create-project-idempotency-key-required.json`,
`04-create-project-site-limit.json`, `05-create-project-credits-exhausted.json`,
`06-create-project-feature-not-in-plan.json`, `44-not-admin.json`.

### GET /api/v1/projects/{site_id}

*contract draft, real captures pending.* Any staff role. One project. **`active_job_id` non-null means a job is running
right now** (a build, an edit or an image): show the working state and open its events (section 5).

*Fixture `08-get-project-job-running.json` (placeholder)*

```
GET /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001

HTTP 200
{
  "data": {
    "id": "0a0a0a0a-0000-4000-8000-000000000001",
    "name": "Placeholder Bakery",
    "slug": "placeholder-bakery",
    "status": "draft",
    "draft_version_id": "0e0e0e0e-0000-4000-8000-000000000002",
    "draft_version_no": 2,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": null,
    "plan_lapse": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2099-01-15T09:00:00+00:00",
    "updated_at": "2099-01-15T09:01:30+00:00",
    "thread_count": 1,
    "last_message_at": "2099-01-15T09:01:30+00:00",
    "active_job_id": "0d0d0d0d-0000-4000-8000-000000000001"
  }
}
```

> `active_job_id` non-null means a job is running: show the working state and open its events.

Fixtures: `08-get-project-job-running.json`, `45-cross-tenant-project.json`.

### GET /api/v1/projects/{site_id}/threads

*contract draft, real captures pending.* Any staff role. Threads of a project, most recently active first.

*Fixture `09-list-threads.json` (placeholder)*

```
GET /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/threads

HTTP 200
{
  "data": [
    {
      "id": "0b0b0b0b-0000-4000-8000-000000000002",
      "site_id": "0a0a0a0a-0000-4000-8000-000000000001",
      "title": "Add a lookbook",
      "message_count": 4,
      "last_message_at": "2099-01-16T10:00:00+00:00",
      "created_at": "2099-01-16T10:00:00+00:00"
    },
    {
      "id": "0b0b0b0b-0000-4000-8000-000000000001",
      "site_id": "0a0a0a0a-0000-4000-8000-000000000001",
      "title": "Placeholder first chat",
      "message_count": 2,
      "last_message_at": "2099-01-15T09:01:30+00:00",
      "created_at": "2099-01-15T09:00:00+00:00"
    }
  ]
}
```

> Most recently active first.

Fixture: `09-list-threads.json`.

### POST /api/v1/projects/{site_id}/threads

*contract draft, real captures pending.* Tenant admin. Starts another chat on the same project. Body `{}` or
`{"title": "..."}` (1 to 80 characters; default `New chat`). The project's brief (what the AI remembers about the
business) is shared by all threads, so a new thread does not start from scratch.

*Fixture `10-create-thread.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/threads
{}

HTTP 201
{
  "data": {
    "id": "0b0b0b0b-0000-4000-8000-000000000003",
    "site_id": "0a0a0a0a-0000-4000-8000-000000000001",
    "title": "New chat",
    "message_count": 0,
    "last_message_at": null,
    "created_at": "2099-01-16T10:00:00+00:00"
  }
}
```

> `title` is optional; the default is `New chat`.

Fixture: `10-create-thread.json`.

### GET /api/v1/threads/{thread_id}/messages

*contract draft, real captures pending.* Any staff role. `?limit=` (1 to 100, default 50) and `?before=<message id>`.
**The first page is the newest messages; inside a page messages are oldest first.** To load earlier history call again
with `before` = `meta.next_before` until it is `null`.

*Fixture `11-list-messages.json` (placeholder)*

```
GET /api/v1/threads/0b0b0b0b-0000-4000-8000-000000000001/messages?limit=50

HTTP 200
{
  "data": [
    {
      "id": "0c0c0c0c-0000-4000-8000-000000000001",
      "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
      "role": "user",
      "text": "I run a bakery in Lagos. Build me a store site.",
      "selected": null,
      "version_id": "0e0e0e0e-0000-4000-8000-000000000001",
      "version_no": 1,
      "job_id": "0d0d0d0d-0000-4000-8000-000000000001",
      "error_code": null,
      "created_at": "2099-01-15T09:00:00+00:00"
    },
    {
      "id": "0c0c0c0c-0000-4000-8000-000000000002",
      "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
      "role": "assistant",
      "text": "Built 4 pages: Home, Menu, About and Contact. I assumed you take orders on WhatsApp. Add your opening hours and I will add that section.",
      "selected": null,
      "version_id": "0e0e0e0e-0000-4000-8000-000000000002",
      "version_no": 2,
      "job_id": "0d0d0d0d-0000-4000-8000-000000000001",
      "error_code": null,
      "created_at": "2099-01-15T09:01:30+00:00"
    },
    {
      "id": "0c0c0c0c-0000-4000-8000-000000000003",
      "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
      "role": "user",
      "text": "Make the hero darker.",
      "selected": {
        "page": "/",
        "id": "hero"
      },
      "version_id": "0e0e0e0e-0000-4000-8000-000000000002",
      "version_no": 2,
      "job_id": "0d0d0d0d-0000-4000-8000-000000000002",
      "error_code": null,
      "created_at": "2099-01-16T10:00:00+00:00"
    }
  ],
  "meta": {
    "next_before": null,
    "active_job_id": "0d0d0d0d-0000-4000-8000-000000000002"
  }
}
```

> Oldest first inside the page. `meta.active_job_id` is the project's in-flight job.

*Fixture `12-list-messages-older-page.json` (placeholder)*

```
GET /api/v1/threads/0b0b0b0b-0000-4000-8000-000000000001/messages?limit=2&before=0c0c0c0c-0000-4000-8000-000000000003

HTTP 200
{
  "data": [
    {
      "id": "0c0c0c0c-0000-4000-8000-000000000001",
      "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
      "role": "user",
      "text": "First message.",
      "selected": null,
      "version_id": null,
      "version_no": null,
      "job_id": null,
      "error_code": null,
      "created_at": "2099-01-15T09:00:00+00:00"
    },
    {
      "id": "0c0c0c0c-0000-4000-8000-000000000002",
      "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
      "role": "assistant",
      "text": "First reply.",
      "selected": null,
      "version_id": null,
      "version_no": null,
      "job_id": null,
      "error_code": null,
      "created_at": "2099-01-15T09:01:30+00:00"
    }
  ],
  "meta": {
    "next_before": "0c0c0c0c-0000-4000-8000-000000000001",
    "active_job_id": null
  }
}
```

> `next_before` is a message id, not a number (unlike GET /sites/{id}/versions). Null on the last page.

* `selected` is the section the customer had clicked in the preview when they sent the message (`{page, id}`).
* `version_no` on an **assistant** message is the version that reply produced: render the inline
  "Version 2, restore" marker from it. On a **user** message it is the version the customer was looking at.
* `error_code` is set on an assistant message that reports a **failed** job; `text` already says why in plain English.
* `meta.active_job_id` is the project's running job (it can belong to another thread).

Fixtures: `11-list-messages.json`, `12-list-messages-older-page.json`, `46-cross-tenant-thread.json`.

### POST /api/v1/threads/{thread_id}/messages

*contract draft, real captures pending.* Tenant admin. Needs `Idempotency-Key`. Saves the customer's message and
starts an edit job. `text` is 1 to 4000 characters. `selected` is optional (`{page, id}` straight from the renderer's
`luran:select` message). `base_version_id` is optional but **send it**: it is the `draft_version_id` your screen is
showing, and if the site moved since (another tab, a restore) the call answers `409 site_changed` instead of editing
a stale page.

*Fixture `13-send-message.json` (placeholder)*

```
POST /api/v1/threads/0b0b0b0b-0000-4000-8000-000000000001/messages
Idempotency-Key: placeholder-key-0001
{
  "text": "Make the hero darker.",
  "selected": {
    "page": "/",
    "id": "hero"
  },
  "base_version_id": "0e0e0e0e-0000-4000-8000-000000000002"
}

HTTP 202
{
  "data": {
    "job_id": "0d0d0d0d-0000-4000-8000-000000000002",
    "message_id": "0c0c0c0c-0000-4000-8000-000000000003"
  }
}
```

*Fixture `14-send-message-job-in-progress.json` (placeholder)*

```
POST /api/v1/threads/0b0b0b0b-0000-4000-8000-000000000001/messages
Idempotency-Key: placeholder-key-0001
{
  "text": "Another change."
}

HTTP 409
{
  "code": "job_in_progress",
  "message": "This website is already being changed. Wait for it to finish.",
  "job_id": "0d0d0d0d-0000-4000-8000-000000000001"
}
```

> One job per project, across all its threads. Open `job_id`'s events instead of sending.

*Fixture `15-send-message-site-changed.json` (placeholder)*

```
POST /api/v1/threads/0b0b0b0b-0000-4000-8000-000000000001/messages
Idempotency-Key: placeholder-key-0001
{
  "text": "Make it greener.",
  "base_version_id": "0e0e0e0e-0000-4000-8000-000000000002"
}

HTTP 409
{
  "code": "site_changed",
  "message": "The site changed since you last looked. Reload and try again.",
  "head_version_id": "0e0e0e0e-0000-4000-8000-000000000005",
  "head_version_no": 5
}
```

*Fixture `16-send-message-credits-exhausted.json` (placeholder)*

```
POST /api/v1/threads/0b0b0b0b-0000-4000-8000-000000000001/messages
Idempotency-Key: placeholder-key-0001
{
  "text": "Make it greener."
}

HTTP 402
{
  "code": "credits_exhausted",
  "message": "You have used all of this month's website credits.",
  "allowance": 1000,
  "spent": 1000,
  "remaining": 0,
  "resets_at": "2099-02-01T00:00:00+00:00",
  "subscription_tier": "lite",
  "upgrade_tier": "professional",
  "upgrade_url": "/dashboard/billing"
}
```

*Fixture `17-send-message-validation.json` (placeholder)*

```
POST /api/v1/threads/0b0b0b0b-0000-4000-8000-000000000001/messages
Idempotency-Key: placeholder-key-0001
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

> Malformed bodies use FastAPI's `{detail:[...]}`, NOT the flat `{code,message}`.

*Fixture `50-rate-limited.json` (placeholder)*

```
POST /api/v1/threads/0b0b0b0b-0000-4000-8000-000000000001/messages
Idempotency-Key: placeholder-key-0001
{
  "text": "x"
}

HTTP 429
{
  "code": "rate_limited",
  "message": "Too many edit requests. Try again in a minute.",
  "retry_after_seconds": 60
}
```

> Also sends a `Retry-After: 60` response header.

**Never put secrets in the chat** (Paystack keys, passwords): the text goes to a third-party model. Show a one-line
notice under the composer saying so.

Fixtures: `13-send-message.json`, `14-send-message-job-in-progress.json`, `15-send-message-site-changed.json`,
`16-send-message-credits-exhausted.json`, `17-send-message-validation.json`, `50-rate-limited.json`.

### GET /api/v1/jobs/{job_id}/status

*contract draft, real captures pending.* Any staff role. The **polling fallback** for the event stream (section 5).
`status` is `queued`, `running`, `succeeded`, `failed` or `canceled` (one `l`, as in the existing site jobs). A failed
job is still **HTTP 200**: read `status` and `error`.

*Fixture `18-job-running.json` (placeholder)*

```
GET /api/v1/jobs/0d0d0d0d-0000-4000-8000-000000000001/status

HTTP 200
{
  "data": {
    "id": "0d0d0d0d-0000-4000-8000-000000000001",
    "kind": "generate",
    "status": "running",
    "site_id": "0a0a0a0a-0000-4000-8000-000000000001",
    "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
    "result_version_id": null,
    "result_version_no": null,
    "error": null,
    "duration_ms": null,
    "poll_after_ms": 2000,
    "created_at": "2099-01-15T09:00:00+00:00",
    "started_at": "2099-01-15T09:00:00+00:00",
    "finished_at": null
  }
}
```

> Polling fallback. Poll every `poll_after_ms`.

*Fixture `19-job-succeeded.json` (placeholder)*

```
GET /api/v1/jobs/0d0d0d0d-0000-4000-8000-000000000001/status

HTTP 200
{
  "data": {
    "id": "0d0d0d0d-0000-4000-8000-000000000001",
    "kind": "generate",
    "status": "succeeded",
    "site_id": "0a0a0a0a-0000-4000-8000-000000000001",
    "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
    "result_version_id": "0e0e0e0e-0000-4000-8000-000000000002",
    "result_version_no": 2,
    "error": null,
    "duration_ms": 84000,
    "poll_after_ms": null,
    "created_at": "2099-01-15T09:00:00+00:00",
    "started_at": "2099-01-15T09:00:00+00:00",
    "finished_at": "2099-01-15T09:01:30+00:00"
  }
}
```

*Fixture `20-job-failed-engine-unavailable.json` (placeholder)*

```
GET /api/v1/jobs/0d0d0d0d-0000-4000-8000-000000000001/status

HTTP 200
{
  "data": {
    "id": "0d0d0d0d-0000-4000-8000-000000000001",
    "kind": "generate",
    "status": "failed",
    "site_id": "0a0a0a0a-0000-4000-8000-000000000001",
    "thread_id": "0b0b0b0b-0000-4000-8000-000000000001",
    "result_version_id": null,
    "result_version_no": null,
    "error": {
      "code": "engine_unavailable",
      "message": "The website builder is not available yet."
    },
    "duration_ms": 40,
    "poll_after_ms": null,
    "created_at": "2099-01-15T09:00:00+00:00",
    "started_at": "2099-01-15T09:00:00+00:00",
    "finished_at": "2099-01-15T09:00:00+00:00"
  }
}
```

> A failed job is still HTTP 200: read `status` and `error`. `engine_unavailable` is what the stub engine answers until stream S3 lands.

Fixtures: `18-job-running.json`, `19-job-succeeded.json`, `20-job-failed-engine-unavailable.json`,
`47-cross-tenant-job.json`.

### GET /api/v1/jobs/{job_id}/events

*contract draft, real captures pending.* Any staff role. A **server-sent events** stream (`Content-Type:
text/event-stream`). Each event has an `id:` (a Redis stream id), an `event:` name equal to `data.type`, and a
one-line JSON `data:`. Details, reconnect and the event table are in section 5.

*Fixture `21-job-events-build.json` (placeholder)*

```
GET /api/v1/jobs/0d0d0d0d-0000-4000-8000-000000000001/events
Accept: text/event-stream

HTTP 200
Content-Type: text/event-stream

id: 1900000000001-0
event: design_direction
data: {"type":"design_direction","palette":["#1f3d2b","#f6efe3","#c8873a"],"fonts":["Playfair Display","Inter"],"pages":["/","/menu","/about","/contact"],"tone":"warm and local"}

id: 1900000000002-0
event: message_delta
data: {"type":"message_delta","text":"Building your bakery site"}

id: 1900000000003-0
event: message_delta
data: {"type":"message_delta","text":" with four pages. "}

id: 1900000000004-0
event: section_ready
data: {"type":"section_ready","page":"/","id":"hero"}

id: 1900000000005-0
event: section_ready
data: {"type":"section_ready","page":"/","id":"featured-products"}

id: 1900000000006-0
event: version_saved
data: {"type":"version_saved","version_id":"0e0e0e0e-0000-4000-8000-000000000002","number":2}

id: 1900000000007-0
event: credits
data: {"type":"credits","spent":38,"remaining":962}

id: 1900000000008-0
event: done
data: {"type":"done"}
```

> `id:` is the Redis stream id; `event:` equals `data.type`; the stream closes after `done` or `error`.

*Fixture `22-job-events-engine-unavailable.json` (placeholder)*

```
GET /api/v1/jobs/0d0d0d0d-0000-4000-8000-000000000001/events
Accept: text/event-stream

HTTP 200
Content-Type: text/event-stream

id: 1900000000001-0
event: error
data: {"type":"error","code":"engine_unavailable","message":"The website builder is not available yet."}
```

> What the stub engine emits until stream S3 replaces it. An `error` is terminal: no `done` follows.

*Fixture `23-job-events-reconnect.json` (placeholder)*

```
GET /api/v1/jobs/0d0d0d0d-0000-4000-8000-000000000001/events
Accept: text/event-stream
Last-Event-ID: 1900000000005-0

HTTP 200
Content-Type: text/event-stream

id: 1900000000006-0
event: version_saved
data: {"type":"version_saved","version_id":"0e0e0e0e-0000-4000-8000-000000000002","number":2}

id: 1900000000007-0
event: credits
data: {"type":"credits","spent":38,"remaining":962}

id: 1900000000008-0
event: done
data: {"type":"done"}
```

> Reconnect with the last `id` seen: only later events are sent. Without the header the stream replays from the start.

*Fixture `24-job-events-image.json` (placeholder)*

```
GET /api/v1/jobs/0d0d0d0d-0000-4000-8000-000000000003/events
Accept: text/event-stream

HTTP 200
Content-Type: text/event-stream

id: 1900000000001-0
event: version_saved
data: {"type":"version_saved","version_id":"0e0e0e0e-0000-4000-8000-000000000003","number":3}

id: 1900000000002-0
event: credits
data: {"type":"credits","spent":45,"remaining":955}

id: 1900000000003-0
event: done
data: {"type":"done"}
```

> An AI image job reuses the same event set: no `message_delta`, no `section_ready`.

Fixtures: `21-job-events-build.json`, `22-job-events-engine-unavailable.json`, `23-job-events-reconnect.json`,
`24-job-events-image.json`.

### GET /api/v1/projects/{site_id}/versions

*contract draft, real captures pending.* Any staff role. The linear history, **newest first**, paged by version
**number**: `?limit=` (1 to 100, default 30) and `?before=<version_no>`; `meta.next_before` is the next `before`.
`is_draft` marks the head; `is_published` marks what visitors see. `message_id` links a version to the chat message
that caused it. (This is the chat view of `GET /sites/{id}/versions`; it has no `spec`.)

*Fixture `25-list-versions.json` (placeholder)*

```
GET /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/versions?limit=20

HTTP 200
{
  "data": [
    {
      "id": "0e0e0e0e-0000-4000-8000-000000000003",
      "version_no": 3,
      "author_type": "ai",
      "source": "restore",
      "parent_version_id": "0e0e0e0e-0000-4000-8000-000000000002",
      "message_id": null,
      "note": "Restored version 1",
      "summary": null,
      "is_draft": true,
      "is_published": false,
      "created_at": "2099-01-15T09:00:00+00:00"
    },
    {
      "id": "0e0e0e0e-0000-4000-8000-000000000002",
      "version_no": 2,
      "author_type": "ai",
      "source": "edit",
      "parent_version_id": "0e0e0e0e-0000-4000-8000-000000000001",
      "message_id": "0c0c0c0c-0000-4000-8000-000000000002",
      "note": null,
      "summary": "Darker hero",
      "is_draft": false,
      "is_published": true,
      "created_at": "2099-01-15T09:00:00+00:00"
    },
    {
      "id": "0e0e0e0e-0000-4000-8000-000000000001",
      "version_no": 1,
      "author_type": "ai",
      "source": "generate",
      "parent_version_id": null,
      "message_id": "0c0c0c0c-0000-4000-8000-000000000001",
      "note": null,
      "summary": "First build",
      "is_draft": false,
      "is_published": false,
      "created_at": "2099-01-15T09:00:00+00:00"
    }
  ],
  "meta": {
    "next_before": null
  }
}
```

> Newest first. `meta.next_before` is a version NUMBER (like GET /sites/{id}/versions); on messages it is a message id.

Fixture: `25-list-versions.json`.

### POST /api/v1/projects/{site_id}/versions/{version_id}/restore

*contract draft, real captures pending.* Tenant admin. **History is never rewritten**: restoring version 1 when the head
is 2 creates version **3**, a copy of 1, and makes it the head. Nothing is published. No body. Refused while a job is
running (`409 job_in_progress`) and for the head itself (`409 already_current`).

*Fixture `26-restore.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/versions/0e0e0e0e-0000-4000-8000-000000000001/restore

HTTP 201
{
  "data": {
    "version": {
      "id": "0e0e0e0e-0000-4000-8000-000000000003",
      "version_no": 3,
      "author_type": "ai",
      "source": "restore",
      "parent_version_id": "0e0e0e0e-0000-4000-8000-000000000002",
      "message_id": null,
      "note": "Restored version 1",
      "summary": null,
      "is_draft": true,
      "is_published": false,
      "created_at": "2099-01-15T09:00:00+00:00"
    },
    "project": {
      "id": "0a0a0a0a-0000-4000-8000-000000000001",
      "name": "Placeholder Bakery",
      "slug": "placeholder-bakery",
      "status": "draft",
      "draft_version_id": "0e0e0e0e-0000-4000-8000-000000000003",
      "draft_version_no": 3,
      "published_version_id": null,
      "published_version_no": null,
      "has_unpublished_changes": false,
      "public_url": null,
      "published_at": null,
      "plan_lapse": null,
      "suspended_at": null,
      "suspended_reason": null,
      "created_at": "2099-01-15T09:00:00+00:00",
      "updated_at": "2099-01-15T09:01:30+00:00",
      "thread_count": 1,
      "last_message_at": "2099-01-15T09:01:30+00:00",
      "active_job_id": null
    }
  }
}
```

> History is never rewritten: restoring version 1 creates version 3 as the new head.

*Fixture `27-restore-already-current.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/versions/0e0e0e0e-0000-4000-8000-000000000003/restore

HTTP 409
{
  "code": "already_current",
  "message": "That version is already the current draft."
}
```

*Fixture `28-restore-job-in-progress.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/versions/0e0e0e0e-0000-4000-8000-000000000001/restore

HTTP 409
{
  "code": "job_in_progress",
  "message": "This website is already being changed. Wait for it to finish.",
  "job_id": "0d0d0d0d-0000-4000-8000-000000000001"
}
```

*Fixture `48-version-not-found.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/versions/0e0e0e0e-0000-4000-8000-000000000099/restore

HTTP 404
{
  "code": "version_not_found",
  "message": "Version not found"
}
```

Fixtures: `26-restore.json`, `27-restore-already-current.json`, `28-restore-job-in-progress.json`,
`48-version-not-found.json`.

### GET /api/v1/projects/{site_id}/slots

*contract draft, real captures pending.* Any staff role. The picture slots of the **current head** (the `<img
data-slot>` places the AI left). `source.kind` is `none` (empty: the preview shows a neutral pattern and **publish warns
about it**, it does not block), `upload`, `offering` or `generated`.

*Fixture `29-list-slots.json` (placeholder)*

```
GET /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots

HTTP 200
{
  "data": [
    {
      "slot": "hero",
      "alt": "Fresh loaves on a wooden counter",
      "source": {
        "kind": "upload",
        "ref": "placeholder-upload-0001",
        "url": "https://res.cloudinary.com/example-placeholder/image/upload/placeholder/hero.jpg"
      }
    },
    {
      "slot": "about-team",
      "alt": "The bakery team",
      "source": {
        "kind": "none",
        "ref": null,
        "url": null
      }
    }
  ]
}
```

> Slots of the current head. `kind: none` renders a neutral pattern and warns at publish.

Fixture: `29-list-slots.json`.

### POST /api/v1/projects/{site_id}/uploads

*contract draft, real captures pending.* Tenant admin. `multipart/form-data` with one `file`. Limits (same as the chat
image upload): **at most 10 MB**, JPEG, PNG or WebP. Set `accept="image/jpeg,image/png,image/webp"` on the input so
iOS converts HEIC.

*Fixture `30-upload.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/uploads
multipart: {"file": "<binary image/jpeg|png|webp, at most 10 MB>"}

HTTP 201
{
  "data": {
    "id": "placeholder-upload-0001",
    "url": "https://res.cloudinary.com/example-placeholder/image/upload/placeholder/hero.jpg",
    "content_type": "image/png",
    "width": 1600,
    "height": 900,
    "bytes": 245760
  }
}
```

> Same limits as the chat image upload. `url` is Cloudinary and may end in .jpg whatever `content_type` says: render from `url`.

*Fixture `31-upload-too-large.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/uploads
multipart: {"file": "<binary, over 10 MB>"}

HTTP 413
{
  "code": "file_too_large",
  "message": "That image is larger than 10 MB."
}
```

*Fixture `32-upload-unsupported-type.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/uploads
multipart: {"file": "<binary application/pdf>"}

HTTP 415
{
  "code": "unsupported_media_type",
  "message": "Upload a JPEG, PNG or WebP image."
}
```

Fixtures: `30-upload.json`, `31-upload-too-large.json`, `32-upload-unsupported-type.json`.

### PUT /api/v1/projects/{site_id}/slots/{slot}

*contract draft, real captures pending.* Tenant admin. Fills a slot with an upload (`ref` = the upload `id`) or one of
the business's offerings (`ref` = the offering id). **`alt` is required** (1 to 160 characters). It is an edit: it saves a
**new head version**, so refresh the preview and the version list. The `ref` must belong to the same tenant (and the
upload to the same project) or the answer is a 404.

*Fixture `33-set-slot.json` (placeholder)*

```
PUT /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots/hero
{
  "kind": "upload",
  "ref": "placeholder-upload-0001",
  "alt": "Fresh loaves on a wooden counter"
}

HTTP 200
{
  "data": {
    "slot": {
      "slot": "hero",
      "alt": "Fresh loaves on a wooden counter",
      "source": {
        "kind": "upload",
        "ref": "placeholder-upload-0001",
        "url": "https://res.cloudinary.com/example-placeholder/image/upload/placeholder/hero.jpg"
      }
    },
    "version": {
      "id": "0e0e0e0e-0000-4000-8000-000000000004",
      "version_no": 4
    }
  }
}
```

> Filling a slot is an edit: it saves a new head version, so the preview must refresh.

*Fixture `34-set-slot-alt-required.json` (placeholder)*

```
PUT /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots/hero
{
  "kind": "upload",
  "ref": "placeholder-upload-0001"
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
        "ref": "placeholder-upload-0001"
      }
    }
  ]
}
```

*Fixture `35-set-slot-upload-not-found.json` (placeholder)*

```
PUT /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots/hero
{
  "kind": "upload",
  "ref": "someone-elses-upload",
  "alt": "x"
}

HTTP 404
{
  "code": "upload_not_found",
  "message": "Upload not found"
}
```

> Also the answer for an upload that belongs to another tenant or project.

*Fixture `36-set-slot-offering-not-found.json` (placeholder)*

```
PUT /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots/hero
{
  "kind": "offering",
  "ref": "0f0f0f0f-0000-4000-8000-000000000009",
  "alt": "x"
}

HTTP 404
{
  "code": "offering_not_found",
  "message": "Offering not found"
}
```

> Also the answer for an offering that belongs to another tenant.

*Fixture `49-slot-not-found.json` (placeholder)*

```
PUT /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots/not-a-slot
{
  "kind": "upload",
  "ref": "placeholder-upload-0001",
  "alt": "x"
}

HTTP 404
{
  "code": "slot_not_found",
  "message": "That picture slot does not exist on the current site."
}
```

Fixtures: `33-set-slot.json`, `34-set-slot-alt-required.json`, `35-set-slot-upload-not-found.json`,
`36-set-slot-offering-not-found.json`, `49-slot-not-found.json`.

### POST /api/v1/projects/{site_id}/slots/{slot}/generate

*contract draft, real captures pending.* Tenant admin. Needs `Idempotency-Key`. Generates a picture with AI into the slot.
It is a **job** (it takes seconds): follow it exactly like a chat job. **AI pictures are OFF by default**
(`SITE_AI_IMAGES_ENABLED=false` until the owner chooses a provider and a monthly cap): read `GET /credits` and
**hide the button when `ai_images.enabled` is false**. The call is still safe to make then: it answers
`403 ai_images_disabled`. Each picture costs credits, and a failed picture is refunded.

*Fixture `37-generate-image.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots/hero/generate
Idempotency-Key: placeholder-key-0001
{
  "prompt": "Golden loaves on a rustic wooden table, soft morning light",
  "alt": "Golden loaves on a wooden table"
}

HTTP 202
{
  "data": {
    "job_id": "0d0d0d0d-0000-4000-8000-000000000003"
  }
}
```

> Only when GET /credits says `ai_images.enabled`. Follow the job like any other.

*Fixture `38-generate-image-disabled.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots/hero/generate
Idempotency-Key: placeholder-key-0001
{
  "prompt": "x",
  "alt": "x"
}

HTTP 403
{
  "code": "ai_images_disabled",
  "message": "Picture generation is not available yet."
}
```

> The default until the owner enables a provider. The FE hides the button when `ai_images.enabled` is false.

*Fixture `39-generate-image-limit.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots/hero/generate
Idempotency-Key: placeholder-key-0001
{
  "prompt": "x",
  "alt": "x"
}

HTTP 403
{
  "code": "ai_image_limit_reached",
  "message": "You have used all of this month's generated pictures on your plan.",
  "limit": 10,
  "used": 10,
  "resets_at": "2099-02-01T00:00:00+00:00"
}
```

*Fixture `40-generate-image-credits-exhausted.json` (placeholder)*

```
POST /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000001/slots/hero/generate
Idempotency-Key: placeholder-key-0001
{
  "prompt": "x",
  "alt": "x"
}

HTTP 402
{
  "code": "credits_exhausted",
  "message": "You have used all of this month's website credits.",
  "allowance": 1000,
  "spent": 1000,
  "remaining": 0,
  "resets_at": "2099-02-01T00:00:00+00:00",
  "subscription_tier": "lite",
  "upgrade_tier": "professional",
  "upgrade_url": "/dashboard/billing"
}
```

Fixtures: `37-generate-image.json`, `38-generate-image-disabled.json`, `39-generate-image-limit.json`,
`40-generate-image-credits-exhausted.json`.

### GET /api/v1/credits

*contract draft, real captures pending.* Any staff role. The meter. A credit is a fixed amount of **measured** model
cost, so a full build, a small edit and a picture cost different amounts. `allowance` and `remaining` are **`null` on an
unlimited plan: never render null as 0**. `ai_images` tells you whether to show the picture button and the plan's
monthly picture cap (`limit: null` is unlimited).

*Fixture `41-credits.json` (placeholder)*

```
GET /api/v1/credits

HTTP 200
{
  "data": {
    "allowance": 1000,
    "spent": 38,
    "remaining": 962,
    "resets_at": "2099-02-01T00:00:00+00:00",
    "subscription_tier": "lite",
    "upgrade_tier": "professional",
    "ai_images": {
      "enabled": false,
      "limit": 10,
      "used": 0,
      "credits_per_image": null
    }
  }
}
```

> `ai_images.enabled` false is the shipped default.

*Fixture `42-credits-unlimited.json` (placeholder)*

```
GET /api/v1/credits

HTTP 200
{
  "data": {
    "allowance": null,
    "spent": 4200,
    "remaining": null,
    "resets_at": "2099-02-01T00:00:00+00:00",
    "subscription_tier": "enterprise",
    "upgrade_tier": null,
    "ai_images": {
      "enabled": true,
      "limit": null,
      "used": 3,
      "credits_per_image": 8
    }
  }
}
```

> Unlimited plan: `allowance` and `remaining` are null. Never render null as 0.

Refresh it after every job ends (the `credits` event also carries the new numbers).

Fixtures: `41-credits.json`, `42-credits-unlimited.json`.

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
* The server sends a `: keepalive` comment line about every 15 s; ignore it.
* If the job already ended and its events expired, the stream returns one synthesized terminal event and closes.
* **Auth caveat:** `EventSource` cannot send an `Authorization` header. It works with the `access_token` cookie
  (`new EventSource(url, { withCredentials: true })`; the API origin must allow credentials). If the dashboard session is
  bearer-only, read the stream with `fetch` and a `ReadableStream` and send the header yourself. **This has not been
  tried across the real dashboard and API origins** (section 11).
* **Polling fallback:** if the stream fails three times in a row or never delivers an event, poll
  `GET /jobs/{id}/status` every `poll_after_ms` (2000) until `status` is terminal, then refetch the messages. Polling gives
  you the outcome but **no live text**, so say "Working on it..." instead of streaming.
* After `done`: the assistant reply is stored as a message. Refetch `GET /threads/{id}/messages` rather than trusting
  the text you accumulated.

**The engine is a stub until stream S3 lands.** Until then every job ends with
`{"type":"error","code":"engine_unavailable","message":"The website builder is not available yet."}` (fixture
`22-job-events-engine-unavailable.json`) and the job is `failed` with the same code. Build the failure UI for it now; it
is also what a real outage looks like.

## 6. State machines

**Job** `queued` -> `running` -> `succeeded` | `failed` | `canceled`. Only `queued` and `running` count as in flight.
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
| 413 | `file_too_large` | upload | | "10 MB at most" |
| 415 | `unsupported_media_type` | upload | | "JPEG, PNG or WebP" |
| 422 | `idempotency_key_required` | the three job POSTs | | a client bug: always send the key |
| 422 | none (`{"detail": [...]}`) | any body | `detail[].loc`, `msg` | field-level hint; a client bug for most |
| 429 | `rate_limited` | POSTs | `retry_after_seconds` | wait, then allow resend |
| 503 | `site_builder_disabled` | any | | "not available yet" |

The cross-cutting shapes, as placeholders:

*Fixture `43-unauthenticated.json` (placeholder)*

```
GET /api/v1/projects

HTTP 401
{
  "detail": "Could not validate credentials"
}
```

*Fixture `44-not-admin.json` (placeholder)*

```
POST /api/v1/projects
Idempotency-Key: placeholder-key-0001
{
  "prompt": "x"
}

HTTP 403
{
  "detail": "Not enough permissions. Tenant admin access required."
}
```

> Reads work for any staff role; every write needs a tenant admin. No `code` on this one.

*Fixture `45-cross-tenant-project.json` (placeholder)*

```
GET /api/v1/projects/0a0a0a0a-0000-4000-8000-000000000099

HTTP 404
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

> Another tenant's project answers 404, exactly like a missing one. Never 403. Same for every /projects/{id}/... route.

*Fixture `46-cross-tenant-thread.json` (placeholder)*

```
GET /api/v1/threads/0b0b0b0b-0000-4000-8000-000000000099/messages

HTTP 404
{
  "code": "thread_not_found",
  "message": "Thread not found"
}
```

*Fixture `47-cross-tenant-job.json` (placeholder)*

```
GET /api/v1/jobs/0d0d0d0d-0000-4000-8000-000000000099/status

HTTP 404
{
  "code": "job_not_found",
  "message": "Job not found"
}
```

> Also the answer for GET /jobs/{id}/events.

*Fixture `51-builder-disabled.json` (placeholder)*

```
GET /api/v1/projects

HTTP 503
{
  "code": "site_builder_disabled",
  "message": "The website builder is not available yet."
}
```

> The kill switch (`SITE_BUILDER_ENABLED=false`): every route in this contract answers it, including /credits.

**Error codes inside an `error` event** (and in `JobOut.error.code`): `engine_unavailable` (stub, see section 5),
`credits_exhausted` (the allowance ran out **during** the run: same prompt as the 402), `site_changed` (a second tab moved the
head and the one retry also failed), and the engine's own failure codes (stream S3 pins them, for example a build that
could not be made safe after one repair: **no credits are charged for a failed job**). Treat unknown codes as a failure and
show the event's `message`; never show `code`.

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
6. **Unfilled picture slots warn at publish** (a neutral pattern shows meanwhile). Offer "add a picture" next to the warning.
7. **The AI picture button follows `GET /credits` `ai_images.enabled`.** Hidden when false, never a dead button.
8. **Secrets never go in chat.** Say so under the composer.
9. **A failed job is free.** Say "Nothing was charged" in the failure message when the job failed.

## 11. Verification table

Nothing in this guide has been exercised against a running server yet.

| Section | Status | Basis |
|---|---|---|
| Models, fixtures and OpenAPI agree | **verified by test** (not live) | `tests/site_builder/test_chat_api_contract.py` validates all fixtures against `app/schemas/site_chat.py`, rebuilds the OpenAPI file and compares |
| Every route and status in section 4 | `DRAFT` | placeholder bodies; no route exists yet |
| Error codes shared with the existing site API (`site_limit_reached`, `feature_not_in_plan`, `already_current`, `site_not_found`, `job_not_found`, `version_not_found`, `rate_limited`, `idempotency_key_required`, `site_builder_disabled`, 401, role 403) | `DRAFT`, shape copied from `app/site_builder/errors.py` and the existing site guides | not re-captured for the new routes |
| New codes (`credits_exhausted` here, `site_changed`, `job_in_progress`, `thread_not_found`, `slot_not_found`, `upload_not_found`, `offering_not_found`, `file_too_large`, `unsupported_media_type`, `ai_images_disabled`, `ai_image_limit_reached`) | `DRAFT` | invented by this contract |
| SSE framing, reconnect, keep-alive | `DRAFT` | designed, not run; the cookie-auth `EventSource` path across origins is untested |
| Credits arithmetic and `resets_at` | `DRAFT` | S3 owns the metering |
| AI pictures | `DRAFT`, **off by default** | needs a provider and a cap from the owner |
| Engine events | `DRAFT` | the stub emits only `engine_unavailable` until S3 |
