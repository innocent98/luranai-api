# Site Builder chat API: projects, threads, messages, history, images, credits (stream S4)

**Status: T1 (contract) only.** The routes, tables and engine wiring are tasks T2 to T8 and this SOP is extended as
each lands. Branch `feature/site-chat-api`, base `develop`. Design:
`docs/superpowers/specs/2026-12-20-site-builder-chat-first-design.md` (5.1, 5.4, 5.7, 6.1); plan section 7.

## What shipped (T1)
The API contract the dashboard chat builder (stream S5) builds against, with no behaviour yet: Pydantic models,
placeholder fixtures, an OpenAPI 3.1 file, the FE guide skeleton and a test that keeps them in step. It is a docs and
test change; no route, table or migration.

## Why
S5 needs shapes to build and mock against while S3 (the engine) and S1 (bundle storage) are still being written.
Pinning the contract first stops the dashboard from guessing, and gives the backend routes (T3) a fixed target.

## How
| Decision | Why | Rejected |
|---|---|---|
| **Pydantic models are the source of truth** (`app/schemas/site_chat.py`); the OpenAPI components are generated from them (`scripts/gen_site_chat_openapi.py`) and fixtures are validated against them | three artefacts cannot disagree silently: a test fails on any drift, including the guide's copy of each fixture | hand-written OpenAPI plus hand-written fixtures (drift) |
| **Existing site API conventions**: `{"data": ...}` success, flat `{code, message, ...}` errors (`SiteError`), `Idempotency-Key` on job starts, cross-tenant 404, kill switch 503 | one error parser for the FE; the same behaviours the sites API has today | a new envelope |
| **Response models forbid unknown fields** | a fixture cannot quietly widen what the FE may rely on | permissive models |
| **SSE primary, polling fallback**: events are plan 2.5 verbatim; `GET /jobs/{id}/status` is the fallback | live text without polling cost; reload-safe because the stream replays from the start | WebSockets (no existing pattern for job streams), polling only |
| **`409 site_changed`** (head moved) and **`409 job_in_progress`** (one job per project) carry the head or job id | lets the FE recover without a second request | reusing the old `stale_draft` |
| **`402 credits_exhausted` is flat** with the plan-upgrade fields the conversation limit carries (`subscription_tier`, `upgrade_tier`, plus `upgrade_url`) | consistent with the site API; the nested `{"detail": {...}}` form is a trap noted in the guide | nesting under `detail` |

**Additions beyond plan section 2.6** (needed by S5, flagged to the lead): `GET /jobs/{id}/status` (polling fallback; NOT `GET /jobs/{id}`, which the platform's generic jobs API already owns),
`GET /projects/{id}/versions` (history list), `GET /projects/{id}/slots`, `POST /projects/{id}/uploads`, and extra
response fields (`message_id` on the two job-starting POSTs, `ai_images` on `GET /credits`).

## What's involved
| Path | Role |
|---|---|
| `app/schemas/site_chat.py` | request and response models, event union, registries `CONTRACT_MODELS` / `REQUEST_MODELS` |
| `tests/site_builder/fixtures/chat_api/*.json` | 51 placeholder bodies (ids `0a0a0a0a-...`, timestamps in 2099) |
| `docs/openapi/site-chat.openapi.json` | generated; regenerate with `poetry run python scripts/gen_site_chat_openapi.py` |
| `scripts/gen_site_chat_openapi.py` | the generator and the hand-written endpoint table |
| `docs/fe-integration-guide-site-chat.md` | the guide; every endpoint section is marked "contract draft, real captures pending" |
| `tests/site_builder/test_chat_api_contract.py` | the drift tests |

## Verification
`tests/site_builder/test_chat_api_contract.py` (270 cases): every fixture validates against its model; every request body
validates (or, for a 422 fixture, is refused) by its request model; SSE fixtures parse and follow the rules; every
operation has a success fixture and every error the task lists has a fixture; the committed OpenAPI equals a fresh
build; every `$ref` resolves; fixture values are obvious placeholders; the guide contains each fixture body verbatim.
Mutating a fixture or the guide made the suite fail (checked by hand). **Not live:** nothing here was run against a server.

## Operate / roll back
No runtime effect. Revert the PR. To change the contract: edit the model, the fixture (`tests/.../chat_api`) and the guide
together, regenerate the OpenAPI file, run the contract test.

## Follow-ups
* T2 to T8 (tables, routes, restore, uploads, AI images, credits, real captures). Real captures replace the placeholders and
  the guide's verification table flips from `DRAFT` to `LIVE`.
* The `JobRunner` stub that answers `engine_unavailable` must be replaced by stream S3 before any production use.
* Open: per-project upload cap, a way to clear a filled slot, chat markers for restores. None block S5.
