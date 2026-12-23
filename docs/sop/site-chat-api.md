# Site Builder chat API: projects, threads, messages, history, uploads, AI pictures, credits (stream S4)

**What shipped:** the backend of the chat-first builder, everything except the generation engine. Branch
`feature/site-chat-api`, base `develop`. PRs: #310 (T1 contract), #311 (`JobRunner` seam and the `engine_unavailable`
stub), and the PR(s) of T2 to T8 (see the checklist entry for the numbers). Design:
`docs/superpowers/specs/2026-12-20-site-builder-chat-first-design.md` (5.1, 5.4, 5.7, 6.1); plan section 7. FE guide:
`docs/fe-integration-guide-site-chat.md`, built from live captures in `docs/fe-integration-captures/site-chat/`.

> **The engine is a stub.** `JobRunner` (`app/site_builder/chat/runner.py`) defaults to `UnavailableRunner`: every build
> or edit job ends `failed` with `engine_unavailable` and costs nothing. Stream S3 must replace it
> (`set_runner`) before this is used in production. AI pictures do **not** go through that seam: they run in
> `app/site_builder/chat/images.py` (a thread runner of their own), because an image job needs no engine.

## Why
The pivot replaces the wizard and spec editor with a chat. The dashboard needs projects with saved threads, a linear
version history, picture upload, AI pictures and a credit meter, while S3 builds the model side in parallel.

## How
| Decision | Why | Rejected |
|---|---|---|
| **Project = the existing `sites` row**; threads, messages and the brief hang off it | plan caps, domains, publish and purge keep working; `/projects/{id}` and `/sites/{id}` are the same id | a second table |
| **Everything the AI does is a job** (`site_generation_jobs`, kinds generate/edit/qa/**image**); progress is a Redis stream `site-job:<id>` read over SSE, with a polling view | the existing ledger already meters, caps and reaps jobs; reload-safe | request/response waits; WebSockets |
| **Credits are derived, not stored**: `ceil(cost_usd / SITE_CREDIT_USD)` summed over this month's SUCCEEDED non-QA jobs (`usage.credits_spent`) | a failed job stops counting, so "refund" is automatic and cannot drift; no second counter | a credits balance column |
| **Allowances per plan** (`max_site_credits_per_month`, `max_site_ai_images_per_month` on `subscription_plans` and `tenant_capabilities`, entitlement features `site_credits`, `site_ai_images`) | same override mechanism as every other limit; NULL = unlimited, 0 = not in plan | hard-coded numbers |
| **One in-flight job per project** (`409 job_in_progress`, checked under the tenant lock); the project's `site_changed` guard (`base_version_id`) | two writers can never race on the head | queueing |
| **Idempotency-Key on the three job POSTs**; a replay returns 200 with the same job | safe retries; nothing is spent twice | client-side dedupe |
| **Cross-tenant ids answer 404** on every route, including slot refs (an upload or offering of another tenant looks missing) | no existence oracle | 403 |
| **Restore is a new head** (S1 `restore`), refused while a job runs or for the head itself | linear history, nothing deleted | rewinding |
| **Uploads**: sniffed JPEG/PNG/WEBP (not the filename), 10 MB, 6000 px, 100 per project, stored in Cloudinary `luran/sites/<tenant>/<site>`; a Content-Length above the limit is refused before the body is parsed (`_CappedBody`), the quota is taken under a per-site lock | the review found both holes | trusting `Content-Type` |
| **AI pictures off by default** (`SITE_AI_IMAGES_ENABLED=false`); a monthly cap per plan (a Free plan has 0), a credit cost, `image_failed` / `image_refused` are free | the owner picks provider and cap | on by default |
| **`pages: [{path, title}]` on the project payload**, read from the head bundle (empty before the first version); **the preview follows the head by the FE minting a token per `version_saved`** (existing `POST /sites/{id}/preview-token`, documented in the guide) | the token is verified by the renderer in another repository, which expects a `ver` claim, so a self-following token is a stream-S2 change, not needed for the flow | a head-following token minted here |
| **Polling view is `GET /jobs/{id}/status`**, not `/jobs/{id}` | `GET/DELETE /jobs/{id}` already belong to the platform's generic jobs API and are registered first | reusing the path |

**Allowances (the owner's numbers, 2026-12-23):** `plan_catalog.py` holds credits / pictures per month at free 50/0, trial
100/2, lite 500/8, professional 1500/50, growth 3000/80, enterprise unlimited; sites free 1, trial 1, lite 1,
professional 3, growth 8, enterprise unlimited; `SITE_CREDIT_USD=0.01`, `SITE_AI_IMAGE_COST_USD=0.04`. Migration `sb27`
first wrote provisional numbers (free 100/0, trial 200/2, lite 500/10, professional 2000/40, growth 6000/150) into plan rows and
capabilities (respecting `override_flags`); `sb29_site_plan_allowances` replaced them, only where a value still held the
provisional number. See `docs/sop/site-plan-allowances.md` (including why lowering Growth's site cap deletes nothing).

## What's involved
| Path | Role |
|---|---|
| `alembic/versions/sb27_site_chat.py` | `site_threads`, `site_messages`, `site_briefs`; FK `site_versions.message_id`; job kind `image` and asset source `generated`; the two allowance columns on plans and capabilities |
| `app/db/models/site_chat.py` | `SiteThread`, `SiteMessage`, `SiteBrief` |
| `app/site_builder/chat/runner.py`, `events.py` | `JobRunner` seam, `UnavailableRunner`, the Redis-stream event store |
| `app/site_builder/chat/sink.py` | `ChatJobSink`: emits events, closes the ledger row, writes the assistant message |
| `app/site_builder/chat/service.py` | `ChatService`: projects, threads, messages, history, credits and the gates |
| `app/site_builder/chat/slots.py`, `images.py` | uploads and slot fills; the AI picture job and its provider client |
| `app/api/v1/endpoints/site_chat.py` | the routes (SSE included); mounted in `app/api/v1/api.py` |
| `app/schemas/site_chat.py`, `docs/openapi/site-chat.openapi.json` | models (source of truth) and the generated OpenAPI |
| `app/utils/cloudinary_client.py` | `upload_site_image` |
| `app/services/account_purge_service.py` | deletes threads, messages, briefs, and the Cloudinary copies of uploads and generated pictures |
| `app/core/config.py` | `SITE_CREDIT_USD`, `SITE_AI_IMAGES_ENABLED`, `SITE_AI_IMAGE_*`, `SITE_UPLOAD_*`, `CLOUDINARY_SITES_FOLDER` |
| `scripts/capture_site_chat.py` | produces `docs/fe-integration-captures/site-chat/*.json` against a running app |

## Verification
* `tests/site_builder/test_chat_api.py` (59): create/replay/limits/credits, cross-tenant 404 on every route, threads,
  message paging, one-job-in-flight, `site_changed`, SSE order and reconnect, closing events synthesized from the DB,
  restore linearity, slots and uploads with tenant-checked refs, AI pictures (cap, plan without pictures, credit gate,
  failures free, replay), kill switch, roles. `test_chat_runner.py` (15). `test_chat_api_contract.py` (376): placeholders,
  captures, OpenAPI and guide agree, and the guide shows each live capture verbatim.
* Migration: upgrade, downgrade, upgrade round trip on a scratch Postgres; one head.
* **Live:** `scripts/capture_site_chat.py` drove the real API over HTTP (real Postgres, ledger, Redis streams, SSE) and wrote
  55 captures. **Stand-ins, labelled in each capture:** the generation engine (a scripted runner that saves a real version),
  Cloudinary, and the picture model. **Not exercised:** a real model, the OpenAI picture client, real Cloudinary, a
  browser `EventSource` across origins, the SSE keep-alive after 15 s. The guide's section 11 lists each.

## Operate / roll back
* Kill switch: `SITE_BUILDER_ENABLED=false` answers 503 on every route. AI pictures: `SITE_AI_IMAGES_ENABLED` (default false).
* Needs Redis (event streams) and Cloudinary credentials (uploads); without Cloudinary uploads answer `503 uploads_unavailable`.
* To re-capture: see the docstring of `scripts/capture_site_chat.py` (scratch Postgres with the schema and plans, local Redis).
* Roll back: revert the PRs; `alembic downgrade sb28_site_commerce` drops the new tables and columns (lossy: threads and
  messages are deleted, the image and generated rows are removed to satisfy the restored checks).

## Follow-ups
* **S3:** replace the `UnavailableRunner`; maintain `site_briefs` (the table exists, nothing writes it yet); decide whether the
  per-plan `site_edits` / `site_generations` caps still apply now that credits are authoritative.
* **S2 (renderer):** the public bundle payload does not resolve slot refs (`upload`, `offering`, `generated`) to URLs.
* **Owner:** credit and picture allowances per plan, `SITE_CREDIT_USD`, picture provider and cap.
* **Reaper:** an image job stuck `queued` between commit and thread start blocks its project for up to 24 h; consider a
  shorter queued cut-off for that kind.
* Chunked uploads without a Content-Length rely on the reverse proxy's body limit. A project with no head returns null
  head ids in `site_changed`. Clearing a filled slot and chat markers for restores are not built.
