# Explore Phase B1 + B2 (ranking, events, privacy controls, reactions, public permalink), backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The `luran` backend serves a per-customer ranked "More businesses" list and a ranked, capped "Channel posts" column, records consented Explore events, lets customers react to posts (one private-downvote reaction per customer per post), exposes a public share permalink, tags chats that start from a post, and gives every customer a "Personalise Explore" switch and a "Clear my Explore activity" delete, behind two kill-switch flags that default ON (setting one false disables it), so the chat app can build the two-sided Explore against one frozen contract.

**Contract version:** `explore-b1b2-v1` (frozen by this plan; the lead freezes it after the owner approves, then any change needs a new version `explore-b1b2-v2` in this header). B0's contract `explore-b0-v2` is unchanged and still governs geo, tenant location and customer preferences.

**Amendment to `explore-b1b2-v1`, 2026-11-12 (from owner decisions, relayed by the lead; still v1, nothing was consumed yet):** (a) F4 `DELETE /customer/explore/activity` returns `200` with `{"deleted": {"events": n}, "reactions_deleted": false, "message": "..."}` instead of `204`; (b) both flags default ON; (c) `GET /customer/channels/{post_id}` returns `404 {"detail": "Channel post not found"}` for posts failing the visibility rule (followers keep access).

> **OWNER DECISIONS (answered 2026-11-12, FINAL; they SUPERSEDE any conflicting text below):**
> 1. Privacy gate = FK cascade + tenant purge + `DELETE /customer/explore/activity` + published privacy wording (SOP carries a drafted paragraph for the owner). Customer self-deletion comes later with account consolidation.
> 2. Tenant-level downvote penalty stays in B3; in B2 a downvote hides only that post for that customer.
> 3. Unlisted tenants are EXCLUDED from the ranked list (R3 stands).
> 4. `GET /customer/channels/{post_id}` IS tightened to the shared visibility rule (followers keep access) (F-1 fixed in Task 13).
> 5. Clear activity deletes events ONLY, not reactions; the response body and wording say so (F4 is now `200` with a JSON body, not `204`).
> 6. Web-chat attribution drop IS fixed (Task 16); the SOP records the deploy date as a baseline break for the Phase A source metrics.
> 7. FLAGS DEFAULT ON, NOT DARK: `EXPLORE_EVENTS_ENABLED` and `EXPLORE_INTERACTIONS_ENABLED` default `True` in code and env templates; each stays a kill switch (setting it `false` and restarting disables). Wherever the text below says "default OFF", read "default ON"; tests that exercise the off path set the flag false explicitly. The builder never edits `.env.*.enc`; the lead/owner must confirm no encrypted env sets them false.

**Architecture:** Ranking is pure Python over narrow SQL reads: one module of pure scoring functions (`explore_ranking.py`, fed by one weights file `explore_ranking_weights.py`) so persona tests need no database; one signals loader runs five small per-customer queries plus one global popularity query; a feed service combines them and pages the result. Events and reactions are two new additive tables created by two additive migrations (`explore_b1_events`, `explore_b2_reactions`); no existing table is altered. One shared SQL predicate (`channel_post_visibility`) decides which posts a customer may see, and is used by the ranked column, reactions and engagement. Privacy is enforced in code (switch honoured, kill-switch flags, Clear endpoint, explicit purge deletes, 90-day retention job) and in the schema (customer FKs `ON DELETE CASCADE`).

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, Redis sliding-window limiter (`RedisRateLimiter`, non-blocking helper `enforce_identifier_limit_nonblocking`), ARQ worker (`app/workers/`), pytest (SQLite `db`/`client` fixtures; Postgres `db_session` and the migration `scratch_db` fixture where Postgres behaviour matters).

**Spec:** `luran-chat` `docs/superpowers/specs/2026-11-09-explore-phase-b-design.md` (owner-approved 2026-11-09; read with `git -C /Users/adebayovictor/Documents/dev/luran/luran-chat show origin/stage:docs/superpowers/specs/2026-11-09-explore-phase-b-design.md`). Binding sections: 3 (D1-D13), 5.2, 5.4, 5.5, 5.6, 6.4-6.6, 7, 9, 10. PRD: `/Users/adebayovictor/Documents/dev/luran/docs/luran_prd.md` Part 5B (features 5B.3 to 5B.6) and acceptance criteria 5B.8 (B1 and B2 lists). Built on: `docs/superpowers/plans/2026-11-09-explore-b0-backend.md` and what B0 shipped (`docs/sop/explore_b0_location.md`, `docs/fe-integration-guide-explore-b0.md`, `app/core/geo/`, `app/services/customer_explore_preferences_service.py`).

**Phase split and release cut line:** Tasks 1-10 are **B1** (ranking v1, events, privacy controls, retention). Tasks 11-18 are **B2** (reactions, engagement, public permalink, downvote effect on ranking, attribution and the web-chat attribution fix). The **cut line sits between Task 10 and Task 11**: B1 is complete, releasable and reviewed on its own, and no B1 code imports anything B2 adds. B2 ships as a second PR rebased on `develop` after B1 merges (R21). If B2 slips, B1 still goes.

## Global Constraints

- **Owner rulings that bind this plan, not to reopen:** downvote is private (only `upvote`, `celebrate`, `love` counts are ever returned; `neutral` and `downvote` counts never are, to anyone); the public share permalink is `/c/{post_id}` on the chat app, served by `GET /api/v1/public/channels/{post_id}` (404 unless the post is published AND its tenant is publicly listed); location is a **boost, never a filter**; `null` `service_reach` means nationwide; every ranked response and event carries `ranking_variant` and a deterministic 10% of customers are a holdout (`default` ordering, same layout); one weights file `app/services/explore_ranking_weights.py`; reason codes on every ranked item; deterministic per-day jitter; the events retention job (90 days) **ships with `explore_b1_events`**; reactions are unique per (post, customer) and the write is an idempotent `PUT`; no comments anywhere.
- **HARD PRIVACY GATE (owner, 2026-11-12):** B1 must not reach production storing customer activity unless (a) account deletion cascades to `explore_events` and `channel_post_reactions`, and (b) the privacy wording exists (the owner arranges it). This plan delivers (a) as: customer FKs `ON DELETE CASCADE`, one cleanup function a customer purge must call, explicit deletes in `AccountPurgeService.purge_tenant` (tenant side), a purge-completeness test that seeds both tables, and `DELETE /api/v1/customer/explore/activity`. The flags default ON by owner decision 7 (kill switches), so the privacy wording (b) is the owner's to publish before or with the production promotion. See R5 and the owner decisions at the end.
- **Kill-switch flags (default ON in code and env templates, `app/core/config.py` `Settings`; owner decision 7):** `EXPLORE_EVENTS_ENABLED: bool = True` (B1: `POST /customer/explore/events` stores nothing and answers `204` while set false) and `EXPLORE_INTERACTIONS_ENABLED: bool = True` (B2: reaction `PUT`/`DELETE` and the public permalink answer `404 {"detail": "Not Found"}`, and `engagement.share_url` is `null`, while OFF). Reads (ranked lists, feed, counts) and every delete path (`DELETE /customer/explore/activity`, the retention job, purge) are **never** gated. Settings are read at process start: flipping a flag needs an API restart. The owner or devops flips them in the encrypted env files; **the builder never edits `.env.*.enc`**.
- Config and env added: those two booleans only. No new dependency, nothing secret. `CUSTOMER_FRONTEND_URL` already exists and builds `share_url` (R17).
- Rate limits (R19): events 30 requests/min/customer, max 50 events per request; reactions 60/min/customer (PUT and DELETE share one bucket); `DELETE /customer/explore/activity` 5/min/customer; public permalink 120/min/IP. All use `enforce_identifier_limit_nonblocking` (B0's review found `enforce_identifier_limit` sleeps and holds a DB connection) and a `key_prefix` starting `http_` (the autouse test fixture `_reset_http_rate_limits` in `tests/conftest.py` only clears `http_*` keys).
- Migrations: additive and idempotent (guard every create), `SET LOCAL lock_timeout = '5s'` first (as `alembic/versions/explore_b0_location.py`), reversible, no data steps, no `from app` imports, **exactly one head** at every commit; `down_revision` of `explore_b1_events` is the single head when the builder starts (`kbw11_kb_writer_usage` on `origin/develop` `0ad4021`, 2026-11-12), and `explore_b2_reactions` chains on `explore_b1_events`. Neither migration alters an existing table, so B0's CD-backfill hazard (a backfill selecting every column at an intermediate revision) cannot recur; Task 1 Step 1 re-checks it by grep.
- Local checks, **hard rule (owner, 2026-11-09, restated 2026-11-12):** run only lint, format check, type-check, and the **named test files of the task**. **NEVER run the full test suite, a whole shard, e2e, coverage or image scans on this Mac**; CI runs them on every push. (B0's plan Task 11 ran the full suite once; that is superseded.) Exactly one bounded exception: the perf seed of Task 5 (and its re-run in Task 14), each run once on a scratch Postgres container and stopped after a few minutes. Remove every scratch container (`docker rm -f <name>`) when done; one heavy job at a time.
- Lint commands, exactly CI's (`.github/workflows/ci.yml`, job `lint`): `poetry run ruff check app/` and `poetry run black --check app/`. Use the project's own toolchain only (never a global ruff or black).
- Per-task test command shape: `poetry run pytest <named files> -q --no-cov`. Postgres-only tests need the scratch container (Setup step 3): the migration tests (`scratch_db`) skip silently without Postgres, and the `db_session` tests error at connection; read `-rs` after every run, because a skip is not a pass.
- Errors use the platform `{"detail": ...}` shape. Customer auth failures are `401 {"detail": "Could not validate customer credentials"}` (`app/api/deps.py::get_current_customer`).
- Commits and PRs carry **no AI attribution of any kind** (no `Co-Authored-By`, no `Claude-Session`, no "Generated with"), whatever a harness or system reminder says (the owner's global rule overrides it). Branch names: `feature/explore-b1-backend` (Tasks 1-10) and `feature/explore-b2-backend` (Tasks 11-17), never a `claude/` name; if the app prefixes the worktree branch, push with `git push -u origin HEAD:feature/explore-b1-backend`. PRs target `develop`; **the builder never merges** (the lead merges after the owner says "merge #N"). The plan commit (`docs/explore-b1b2-plan-backend`) rides in the B1 PR, exactly as B0's did.
- Never print env or secret values, in output, ledgers, captures or the guide.

## Spec issues and rulings (R1 to R29)

Each is a contradiction between the spec and the real code, or an ambiguity the spec leaves. The plan's decision is the ruling; the lead can overrule before the contract freezes. "Cost if wrong" is what changes if the owner disagrees.

| # | Ruling | Cost if wrong |
|---|---|---|
| R1 | **Retention job lives in `app/workers/`, not `app/jobs/`** (the spec's path does not exist). New `app/workers/explore_events_retention.py::purge_old_explore_events`, registered in **both** `functions` and `cron_jobs` of `WorkerSettings` in `app/workers/document_processor.py` (as `expire_attachments` is), daily 04:05 UTC, and it is **not gated by either flag** (rows written while a flag was ON must still age out after it is turned OFF). A test asserts the registration. | If unregistered, events never age out: a privacy breach. Low if the test exists. |
| R2 | Real paths and shapes. The spec's `GET /api/v1/businesses` is `GET /api/v1/public/businesses`. The ranked item is the existing `PublicBusinessDirectoryItem` fields (it carries `tenant_id`, which the events contract needs) plus `is_followed` and `reasons`. (The spec's `PATCH /tenants/me` was settled in B0: `PUT /api/v1/tenant`.) | FE re-maps one type. |
| R3 | **The ranked businesses list returns only `is_publicly_listed` AND `status == ACTIVE` AND slug present tenants.** The spec says "listed only", but the real directory (`VisitorService.list_public_businesses`) also lists unlisted tenants at the tail with redacted fields; those carry no category or location, so ranking them is meaningless. The holdout's `default` order is Phase A order restricted to the same set. Private tenants stay in the public directory and search page. | Unlisted tenants vanish from logged-in Explore (still reachable by direct link and public search). If the owner wants them, add an unranked tail. |
| R4 | **One visibility predicate** (`app/services/channel_post_visibility.py`): post `PUBLISHED` with `published_at` set, tenant `ACTIVE`, and (tenant listed OR customer follows it). Used by the ranked column, reactions and engagement. Finding F-1: the existing `GET /customer/channels/{post_id}` (`CustomerEngagementService.get_customer_post`) only checks "published", so any published post resolves for any customer; **tightened in Task 13 to the same predicate (owner decision 4; followers keep access)**. `engagement` is still attached to its response. | Too strict: a deep-link customer cannot react (404). Too loose: reactions on posts the customer should not see. |
| R5 | **Customer account deletion does not exist** (grep: `AccountPurgeService` handles `User` and `Tenant` only; `conversation_sessions.customer_user_id` is `ON DELETE SET NULL`; memory: customer self-deletion is a later project with account consolidation). The gate is met as follows. Tenant side: explicit `delete()` of both tables by `tenant_id` in `purge_tenant` (the tenant row is kept as a shell, so FK cascades never fire; CI once caught a missed `kb_writer_usage` delete exactly here), plus seeds in the completeness guard test. Customer side: both tables' `customer_user_id` FK is `ON DELETE CASCADE`, one function `delete_customer_explore_data` is the single call any future customer purge must make, a Postgres test proves a hard delete of a `CustomerUser` cascades, and a user-facing `DELETE /customer/explore/activity` ships. | If the owner means "a customer can trigger account deletion", that is a separate project; the gate cannot literally be met until then (owner decision 1). |
| R6 | **Flags and what they gate** (see Global Constraints). Ranked `GET`s are not gated: they read only data that already exists and store nothing. A reaction `PUT`/`DELETE` or permalink while OFF is `404 {"detail": "Not Found"}` (the FastAPI default for an absent route). | If the owner wants ranked reads dark too, add one 404 guard. |
| R7 | **Server time and server variant are authoritative.** The event body's `occurred_at` and `ranking_variant` are accepted and shape-validated but not stored or trusted; rows get server `created_at`, a server-truncated `occurred_hour`, and the variant recomputed from the customer id. | Metrics lose the client's original time (batches are minutes old). |
| R8 | Event schema additions to the spec table: `subject_id UUID NULL` and `occurred_hour TIMESTAMPTZ NOT NULL` (for the dedupe unique index), and `ix_explore_events_created_at` (the retention delete would otherwise scan the table). Dedupe: partial unique index `(customer_user_id, subject_type, subject_id, surface, occurred_hour) WHERE event_type = 'impression'`, written with `ON CONFLICT DO NOTHING`. Only impressions are deduped (spec 5.5). | Schema is slightly wider than the spec table. |
| R9 | Events whose subject is unknown or not visible to the customer are **dropped silently** (request still `204`; a dropped count is logged, never the ids). No existence leak, no 422. | An FE id bug is invisible in the response; the staging capture catches it. |
| R10 | **Personalise-off semantics.** No event is written; the reaction-derived part of `category_affinity` is ignored. Follows, chats, location, popularity, and the hard exclusion of the customer's own downvoted posts still apply (explicit customer actions, like follows). Reactions stay writable (explicit, with their own removal). The holdout variant is independent of the switch. | Owner may want a downvoted post to reappear when personalisation is off: one-line change. |
| R11 | **`interaction` (tenant-level, incl. downvote -20) and `seen_penalty` are B3 and are not built.** So in B2 a downvote hides that one post from that customer's column; "we'll show you less like this" is weaker than spec D4 until B3. Not added to the weights file (no dead constants). | The UX copy promise is only partly true until B3 (owner decision 2). |
| R12 | `quality` (spec "smoothed positive-reaction rate"): `rate = positive_reactions / max(follower_count, 25)` (the floor is the smoothing), `quality = 10 x min(1, rate / 0.20)`; no positives scores exactly 0. Followers are the denominator because impressions are consented and sparse. Distinct customers by construction (unique per post and customer). | Only a term worth at most 10 points moves. |
| R13 | Undefined spec terms, fixed: **affinity set** = followed tenants + tenants chatted in the last 180 days + (personalised only) tenants whose posts the customer positively reacted to in the last 90 days; `category_affinity = 20 x (other affinity tenants in this tenant's category) / (size of the affinity set excluding this tenant)`, 0 when that set or the category is empty (a tenant never boosts itself). **Popularity** = distinct **authenticated customers** (never anonymous visitors, which a script can mint; spec 5.5 says distinct customers) with a follow, a chat start or a positive reaction on the tenant in the last 7 days, `10 x min(1, ln(1+n) / ln(1+50))`. **good_experience** = mean score of the customer's `session_ratings` (joined through `conversation_sessions.customer_user_id`, because `session_ratings` has no customer column) for sessions with this tenant, rated in the last 180 days. | Tuning only. |
| R14 | **Location term rules** (spec 5.2 table made total): customer has no place (`unset` or `anywhere`) -> 0 for every tenant; tenant has no `country_code` -> 0. Tenant `service_reach` `null`, or `local` with no `region_slug`, or `local` in a country with no regions, counts as `nationwide`. `local` + customer same country + same region + same city -> +20; same region (city differs or unknown on either side) -> +14; same country but different region -> -8; different country -> -8; customer country only (no region) and tenant `local` in that country -> 0. `nationwide` + same country -> +8, else 0. `worldwide` -> +4 for any customer with a place. | Tuning only. |
| R15 | **Posts column rules.** Eligibility is identical in both variants (R4 predicate, tenant ACTIVE, `published_at` within 30 days, not downvoted by this customer once B2 lands); only ORDER differs (`default`: pinned first then newest, no diversity). Diversity: at most 2 posts per tenant in the whole returned list for any `limit` 1..12 (default 6), which implies "never 3 in a row". | Stricter than the spec when `limit` > 6 (spec caps within the top 6 only). |
| R16 | The ranked businesses response adds `page` and `page_size` (additive). `reasons` is computed and returned for both variants (chips are informational facts and the layout is identical); only the order differs for the holdout. | None. |
| R17 | **`engagement` shape.** `share_url` lives inside `engagement` (spec 6.5; spec 5.7 is ambiguous). `counts` always has all three keys (zeros included). `share_url` is `null` when `CUSTOMER_FRONTEND_URL` is unset (it must NOT fall back to `FRONTEND_URL`, which is the dashboard host), when `EXPLORE_INTERACTIONS_ENABLED` is OFF, or when the post's tenant is not listed and ACTIVE (the permalink would 404, so a dead link is never offered). The full channels feed also shows followed unlisted tenants' posts and suspended tenants' posts, so reactions on those can 404 (R4) while Share is null; the FE guide lists both as traps and the FE treats a reaction 404 as "no longer available". `engagement` is absent from every response in B1 and added by Tasks 13 and 12 in B2; the FE treats absent as "no interactions". | A `null` `share_url` hides Share in the FE. |
| R18 | Public permalink: 404 also for a non-ACTIVE tenant or a post without a published timestamp; returns the excerpt, never `content`; never returns `tenant_id`; `Cache-Control: public, max-age=60`. | Reveals less than the spec lists. |
| R19 | Limiter numbers are the spec's (events 30/min and 50 events, reactions 60/min) plus two of mine (activity delete 5/min, public permalink 120/min/IP). | A legitimate burst gets a 429. |
| R20 | **`SourceMeta.post_id` is typed `str`**, validated as UUID-shaped (lower-cased), not `UUID`: `normalize_source_meta` returns `model_dump()` into a JSONB column and a `UUID` object is not JSON-serialisable. `reason` keeps only the known reason codes (anything else becomes `null`); a malformed `post_id` becomes `null`. Analytics-only fields must never fail conversation creation. The existing test that pins the exact `source_meta` dict in `tests/api/v1/test_conversation_attribution.py` must be updated for the three new keys. | A `UUID` type would 500 on conversation create. |
| R21 | Two PRs, B1 then B2 (see cut line). | One bigger PR if the owner prefers; same tasks. |
| R22 | Hashing uses `hashlib` (blake2b/sha256), never Python `hash()` (randomised per process, which would break the holdout, the jitter and paging). | A silently re-rolled holdout each deploy. |
| R23 | One FE guide for both phases: `docs/fe-integration-guide-explore-b1b2.md` (spec named `-phase-b`); captures in `docs/fe-integration-captures/explore-b1/` and `explore-b2/`, taken against **staging**, not a throwaway app (the owner asked for staging captures). | None. |
| R24 | Ranked `q` search equals the public directory's semantics for listed tenants (name, description, headline, subheadline, case-insensitive substring); pinned by a test against `/api/v1/public/businesses`. | Search results differ between the two surfaces. |
| R25 | Two heavy-looking items are bounded: the perf seed (Task 5, re-run once in Task 14, scratch Postgres) and migration round trips (scratch Postgres). Nothing else runs heavy. | None. |
| R26 | `DELETE /customer/explore/activity` deletes **events only** (spec 5.5; reactions have their own removal). | Owner may expect reactions cleared too (one extra delete + a test). |
| R27 | Cron slot: daily 04:05 UTC (03:15, 03:30, 03:45 and 03:50 are all taken by `expire_attachments`, `sweep_unregistered_videos`, `sweep_orphan_offering_images` and `sweep_old_offering_misses`, and 03:30 also by the auditor purge). Batches of 5,000 rows, at most 40 batches per run, one commit per batch. | None. |
| R29 | **The web chat never delivered `source`/`source_meta` (finding F-4, High).** `POST /api/v1/chat/message` (`MessageRequest`) has no such fields and both `ConversationSessionCreate(...)` calls in `chat.py` omit them, although the chat app sends them (`luran-chat/app/hooks/useChat.ts:376-377`); only WhatsApp writes a source. Task 16 adds the two fields to `MessageRequest` (as `str` and `dict`, never typed strictly), forwards them from **both** web entry points (`POST /chat/message` and the signed-in `POST /customer/conversations/message`, which rebuilds a fresh `MessageRequest` and would otherwise drop them again), and parses `source_meta` leniently (a bad value becomes `null`, never a 422 or a 500, because a chat must not fail on an analytics field), for the new-session branch only. Without it the B2 acceptance "the post id survives into the conversation" cannot hold, and Phase A's "% of conversations from `explore_*`" has never counted web chats. | Starts recording Phase A sources for web chats on the day it deploys (benign; owner decision 6). If skipped, B2 Message attribution silently does nothing. |
| R28 | Popularity is computed live per request. If Task 5 measures p95 above 150 ms the documented fallback is a 60-second process-local cache of the popularity map (customer-independent), **not** a snapshot table (the spec's trigger for a table is a decision for the lead). | One more task if the fallback is needed. |

### Findings outside this plan (reported, not fixed)

- **F-1:** `GET /customer/channels/{post_id}` visibility is looser than the feed (R4).
- **F-2:** `personal-businesses` and the public profile lack a `Tenant.status == ACTIVE` filter (already noted in B0's SOP); the ranked endpoints add it.
- **F-3:** B0's `explore_location_rate_limit` shows the pattern to copy; the shared `enforce_identifier_limit` (11 callers) still blocks; not touched.
- **F-4 (fixed in Task 16, R29):** web chat attribution is dropped by the backend today.
- **F-5:** the spec's `app/jobs/` (R1) and `PATCH /tenants/me` (B0) were wrong; the spec's "listed only" for the ranked list differs from the real directory (R3).

## Frozen contract (`explore-b1b2-v1`)

Shapes here are **designed, not yet captured**; Tasks 9 and 17 replace them with captured staging bodies in the FE guide, and a capture that disagrees is a finding for the lead (never silently edit either side). Placeholder ids and hosts are fake. All endpoints below need a customer token (cookie or `Authorization: Bearer`) except F6. Native FastAPI/Pydantic 422 bodies carry extra keys (`input`, `ctx`, `url`) that the capture fills in; the FE reads only `loc` and `msg`.

Common error shapes:

```
401  {"detail": "Could not validate customer credentials"}           (header WWW-Authenticate: Bearer)
429  {"detail": {"error": "Rate limit exceeded", "limit": <n>, "window_seconds": 60, "retry_after_seconds": 60}}   (header Retry-After: 60)
404 (flag OFF, absent route)  {"detail": "Not Found"}
```

### F1. `GET /api/v1/customer/explore/businesses` (B1)

Query: `q` (string, max 120), `category` (`TenantCategory` value), `page` (>= 1, default 1), `page_size` (1..50, default 12).

```
200 {"businesses": [{"tenant_id": "00000000-0000-0000-0000-0000000000a1",
                     "public_slug": "ife-bakes", "display_name": "Ife Bakes", "is_private": false,
                     "description": null, "support_headline": null, "support_subheadline": null,
                     "widget_logo_url": null, "is_featured": false, "category": "food_beverage",
                     "country_code": "NG", "region_slug": "lagos", "city_slug": "ikeja", "service_reach": "local",
                     "created_at": "2026-11-01T09:00:00Z",
                     "is_followed": true, "reasons": ["following", "in_your_area"]}],
     "total": 42, "page": 1, "page_size": 12, "total_pages": 4, "ranking_variant": "v1"}
```
Rules: `reasons` is a list of 0..3 codes from `following | chatted_recently | good_experience | in_your_area | popular_now | new | featured | category_match`, ordered by point contribution then that fixed order. `ranking_variant` is `v1` or `default` (R22 holdout). `is_private` is always `false` here (R3). A page past the end is `200` with `"businesses": []`. Headers: `Cache-Control: private, max-age=60`, `Vary: Cookie, Authorization`. Errors: `401`; `422` native for a bad `category`, `page < 1`, `page_size > 50`, `q` longer than 120. Same shape whether personalisation is on or off.

### F2. `GET /api/v1/customer/explore/channel-posts` (B1; `engagement` added in B2)

Query: `limit` (1..12, default 6).

```
200 {"posts": [{"id": "00000000-0000-0000-0000-0000000000b1", "tenant_id": "00000000-0000-0000-0000-0000000000a1",
                "business_name": "Ife Bakes", "business_slug": "ife-bakes", "business_logo_url": null,
                "title": "New menu", "excerpt": "Fresh pastries every morning.",
                "cover_image_url": null, "cta_label": null, "cta_url": null,
                "is_pinned": false, "is_following": true, "published_at": "2026-11-10T08:00:00Z",
                "reasons": ["following"]}],
     "ranking_variant": "v1"}
200 {"posts": [], "ranking_variant": "v1"}                       # nothing eligible
```
Post fields are exactly `CustomerChannelPostSummary`'s. `reasons` is the business-fit subset (`following`, `chatted_recently`, `good_experience`, `in_your_area`, `category_match`), at most 3. No cursor: full history stays on `GET /customer/channels`. Headers as F1. Errors: `401`; `422` native for `limit` 0 or 13.

### F3. `POST /api/v1/customer/explore/events` (B1)

```
POST body {"ranking_variant": "v1",
           "events": [{"type": "impression", "subject_type": "post", "subject_id": "00000000-0000-0000-0000-0000000000b1",
                       "surface": "explore_posts", "position": 2, "occurred_at": "2026-11-12T12:00:00Z"},
                      {"type": "share", "subject_type": "post", "subject_id": "00000000-0000-0000-0000-0000000000b1",
                       "surface": "post_detail", "method": "copy"},
                      {"type": "visit", "subject_type": "page", "surface": "explore_businesses"}]}
204 (empty body)
```
Enums: `type` `visit | impression | tap | message_start | share | hide`; `subject_type` `post | business | page`; `surface` `explore_posts | explore_businesses | channels_page | post_detail`; `method` `native | copy`. `subject_id` is a post id (`subject_type` post), a tenant id (`business`; the ranked item's `tenant_id`), or omitted (`page`). `position` int 0..999 optional. `events` has 1..50 items. Unknown extra keys anywhere are ignored. Matrix: `visit` only with `page`; `share` only with `post` and requires `method`; `method` only on `share`; `impression`, `tap`, `message_start`, `hide` with `post` or `business`; `subject_id` required for `post`/`business`, forbidden for `page`. Server-side: the request is `204` and **nothing is stored** when `EXPLORE_EVENTS_ENABLED` is OFF, when the customer's Personalise switch is off, or for an event whose subject is unknown or invisible (R9); impressions are deduped per (customer, subject_type, subject_id, surface, UTC hour). The same `204` in every one of those cases: the client cannot tell. Errors: `401`; `422` native (unknown `type`; 51 events; 0 events; matrix breach shows `loc ["body","events",<i>]` and `msg` starting `Value error, ` plus one of: `subject_id is required for post and business subjects`, `subject_id must be omitted for page subjects`, `visit events must use the page subject`, `share events must use the post subject`, `method is required for share events`, `method is only valid for share events`, `page subjects only support visit events` (added during build: impression/tap/message_start/hide with subject_type page); `429` after 30 requests in 60 s per customer.

### F4. `DELETE /api/v1/customer/explore/activity` (B1)

`200` with `Cache-Control: no-store` and body `{"deleted": {"events": <n>}, "reactions_deleted": false, "message": "Your Explore activity history was cleared. Your reactions were not removed; remove a reaction from the post itself."}` (owner decision 5: the response says reactions are kept). Deletes every `explore_events` row of the caller. Idempotent (`200` with `events: 0` when none). **Never gated by a flag.** Errors: `401`; `429` after 5 in 60 s. Does not touch reactions (R26).

### F5. Reactions (B2)

```
PUT /api/v1/customer/channels/{post_id}/reaction     body {"type": "love"}
200 {"counts": {"upvote": 12, "celebrate": 3, "love": 5}, "my_reaction": "love",
     "share_url": "https://chat.example.com/c/00000000-0000-0000-0000-0000000000b1"}
DELETE /api/v1/customer/channels/{post_id}/reaction
200 {"counts": {"upvote": 12, "celebrate": 3, "love": 4}, "my_reaction": null, "share_url": "https://chat.example.com/c/00000000-0000-0000-0000-0000000000b1"}
```
`type` is one of `upvote | celebrate | love | neutral | downvote`. `PUT` is an idempotent upsert: it replaces the customer's current reaction and repeating it changes nothing. `DELETE` is idempotent (`200` even with no reaction). `counts` **only ever has** `upvote`, `celebrate`, `love` (always all three, zeros included); `neutral` and `downvote` counts are never returned by any endpoint. `my_reaction` may be any of the five or `null` and is returned only to its owner. The response body **is** the engagement object (not wrapped). Errors: `401`; `404 {"detail": "Channel post not found"}` for a post that does not exist or fails the R4 predicate (never 403); `404 {"detail": "Not Found"}` while `EXPLORE_INTERACTIONS_ENABLED` is OFF; `422` native for an unknown `type` or an extra key (`{"type": "love", "x": 1}`); `429` after 60 requests in 60 s per customer.

### F6. `GET /api/v1/public/channels/{post_id}` (B2, no auth)

```
200 {"id": "00000000-0000-0000-0000-0000000000b1", "title": "New menu", "excerpt": "Fresh pastries every morning.",
     "cover_image_url": null, "business_name": "Ife Bakes", "business_slug": "ife-bakes", "business_logo_url": null,
     "published_at": "2026-11-10T08:00:00Z", "counts": {"upvote": 12, "celebrate": 3, "love": 5}}
404 {"detail": "Channel post not found"}      # not published, tenant not listed or not ACTIVE, unknown id, or flag OFF ("Not Found" when OFF)
```
Header `Cache-Control: public, max-age=60` on 200 only. No `tenant_id`, no `content`, no `my_reaction`. A malformed uuid is the native `422`. `429` after 120 requests in 60 s per IP.

### F7. `engagement` on the channels feed and detail (B2)

`GET /api/v1/customer/channels` posts and `GET /api/v1/customer/channels/{post_id}` gain one sibling key (not inside any `meta`), and the F2 posts gain it too:

```
{"id": "...", "title": "...", "...": "...", "published_at": "2026-11-10T08:00:00Z",
 "engagement": {"counts": {"upvote": 0, "celebrate": 0, "love": 0}, "my_reaction": null, "share_url": null}}
```
While the interactions flag is OFF the object is still present (counts and `my_reaction` read real rows), with `share_url: null`.

### F8. Attribution (B2)

`ConversationSource` gains `explore_channel_post`. `SourceMeta` gains `post_id` (UUID-shaped string or null), `ranked` (bool or null), `reason` (a known reason code or null; anything else is stored as null). Clients send them as **top-level** `source` and `source_meta` on the first message of a new session, to `POST /api/v1/chat/message` (guest or widget) or `POST /api/v1/customer/conversations/message` (signed-in customer; the Explore Message flow uses this one), the body `useChat.ts` already builds. This is new on the backend (R29): before Task 16 those two keys were silently ignored. They apply to the new-session branch only; a reused session keeps its original source:

```
"source": "explore_channel_post", "source_meta": {"post_id": "00000000-0000-0000-0000-0000000000b1", "position": 2, "ranked": true, "reason": "following"}
"source": "explore_browse",       "source_meta": {"ranked": true, "position": 3, "reason": "in_your_area"}
```
**Rule: the backend ships to production before the frontend sends the new value.** An older backend coerces the unknown source to `unknown` and drops the new keys without any error, so attribution is silently lost.

### F9. Unchanged from B0

`GET`/`PUT /api/v1/customer/explore/preferences` keep their B0 shape. New behaviour: `personalisation_enabled` is now honoured (F3, ranking). Not exposed anywhere new: no endpoint returns another customer's reactions or events.

## Review Focus

Failure modes the spec implies that a happy-path test would miss, most likely first. Each has a named test in the owning task.

1. **Hash randomisation breaks determinism.** Python's `hash()` differs per process, so a holdout built on it re-rolls on every deploy and jitter reshuffles pages. Task 2: `test_variant_and_jitter_are_stable_across_processes` (runs the function in two subprocesses with different `PYTHONHASHSEED` and compares).
2. **SQLite returns naive datetimes**, so comparing them with the aware `now` raises `TypeError` in tests but not on Postgres (or the reverse for the offset). Tasks 2, 3 and 4: every datetime read from a row goes through one `_aware()` helper; `test_naive_row_datetimes_do_not_crash_scoring`.
3. **Empty history and zero division.** A brand-new customer (empty affinity set, no ratings, no place), a tenant with zero followers (quality denominator), a catalogue of zero eligible tenants or posts. Tasks 2-4: `test_new_customer_no_place_gets_a_nonempty_sensible_order`, `test_empty_affinity_set_scores_zero_not_error`, `test_no_eligible_posts_is_200_empty`.
4. **An event batch that mixes valid events, duplicate impressions, an invisible subject and a personalisation switch flipped mid-stream.** Task 6: `test_mixed_batch_stores_only_visible_deduped_events`, `test_duplicate_impression_in_one_request_is_stored_once`, `test_switch_off_after_on_stops_writes_but_keeps_old_rows`.
5. **Visibility changes under the customer.** A tenant un-lists or the customer unfollows, or the post is archived, between page load and the reaction; the downvoted post must stay excluded for that customer only. Tasks 4 and 12: `test_unlisted_and_unfollowed_tenant_post_is_404_for_reaction`, `test_other_customers_downvote_never_hides_my_post`.

## File structure

| Path | Phase | Action | Responsibility |
|---|---|---|---|
| `alembic/versions/explore_b1_events.py` | B1 | create | table `explore_events` + indexes |
| `alembic/versions/explore_b2_reactions.py` | B2 | create | table `channel_post_reactions` + indexes + CHECK |
| `app/db/models/explore.py` | B1+B2 | create | `ExploreEvent` (B1), `ChannelPostReaction` (B2) |
| `app/db/models/__init__.py` | B1+B2 | modify | import the two models (so `create_all` and Alembic see them) |
| `app/core/config.py` | B1+B2 | modify | `EXPLORE_EVENTS_ENABLED`, `EXPLORE_INTERACTIONS_ENABLED` (default False) |
| `app/services/explore_ranking_weights.py` | B1 | create | every weight, window and threshold, one docstring per term |
| `app/services/explore_ranking.py` | B1 | create | pure scoring: terms, location, jitter, variant, reasons, post score, diversity |
| `app/services/explore_signals.py` | B1 | create | per-customer signal loaders and the global popularity map |
| `app/services/channel_post_visibility.py` | B1 | create | the R4 predicate as one SQL builder |
| `app/services/explore_feed_service.py` | B1 | create | `ExploreFeedService`: ranked businesses and ranked posts |
| `app/services/explore_events_service.py` | B1 | create | event validation-after-schema, visibility filter, dedupe insert |
| `app/services/explore_data_cleanup.py` | B1+B2 | create | `delete_customer_explore_data` (the one call a customer purge must make) |
| `app/services/channel_reaction_service.py` | B2 | create | reactions, engagement objects, `share_url` |
| `app/services/channel_permalink_service.py` | B2 | create | public permalink read |
| `app/schemas/explore_feed.py` | B1 | create | ranked list and event schemas |
| `app/schemas/channel_engagement.py` | B2 | create | `ReactionType`, `PostEngagement`, `ReactionIn`, `PublicChannelPost` |
| `app/schemas/customer_engagement.py` | B2 | modify | `engagement` on summary/detail |
| `app/schemas/explore.py` | B2 | modify | `ConversationSource.EXPLORE_CHANNEL_POST`, `SourceMeta` fields |
| `app/utils/attribution.py` | B2 | modify | `parse_source_meta_lenient` (never raises) |
| `app/schemas/conversation.py`, `app/api/v1/endpoints/chat.py`, `app/api/v1/endpoints/customer_conversations.py` | B2 | modify | `MessageRequest.source/source_meta`; both web entry points pass them on a new session (F-4, R29) |
| `app/utils/explore_flags.py` | B2 | create | `interactions_enabled()`, `require_interactions_enabled` dependency |
| `tests/perf/`, `docs/sop/evidence/explore_b1_perf.txt` | B1+B2 | create | gated perf test and its recorded evidence |
| `app/api/v1/endpoints/customer_explore.py` | B1 | modify | `/businesses`, `/channel-posts`, `/events`, `/activity` |
| `app/api/v1/endpoints/customer_engagement.py` | B2 | modify | reaction routes, `engagement` on feed and detail |
| `app/api/v1/endpoints/public_channels.py` | B2 | create | `GET /public/channels/{post_id}` |
| `app/api/v1/api.py` | B2 | modify | mount `public_channels` at `/public` |
| `app/utils/http_rate_limiter.py` | B1+B2 | modify | four limiters |
| `app/services/account_purge_service.py` | B1+B2 | modify | explicit deletes by `tenant_id` |
| `app/workers/explore_events_retention.py` | B1 | create | `purge_old_explore_events` |
| `app/workers/document_processor.py` | B1 | modify | register the job (`functions` + `cron_jobs`) |
| `tests/...` | | create | named per task |
| `scripts/capture_explore_b1b2.py`, `docs/fe-integration-captures/explore-b1/`, `.../explore-b2/`, `docs/fe-integration-guide-explore-b1b2.md` | both | create | staging captures and the verified FE guide |
| `docs/sop/explore_b1_ranking_events.md`, `docs/sop/explore_b2_reactions.md`, `docs/RATE_LIMITERS.md`, `docs/checklist/master-checklist.md` | both | create/modify | SOPs, limiter doc, checklist |

## Setup (once per worktree, not a task)

- [ ] **Step 1: Branch.** `git fetch origin && git switch -c feature/explore-b1-backend origin/docs/explore-b1b2-plan-backend` (that branch is `develop` plus the plan commit, so the plan rides in the PR). Check the single alembic head; if another migration landed, use that head as B1's `down_revision` and tell the lead:

```bash
python3 - <<'PY'
import re,glob
revs={};downs=set()
for f in glob.glob('alembic/versions/*.py'):
    s=open(f).read()
    r=re.search(r'^revision(?:: str)?\s*=\s*["\']([^"\']+)',s,re.M)
    d=re.search(r'^down_revision[^=]*=\s*(.+)$',s,re.M)
    if r: revs[r.group(1)]=f
    if d: downs.update(re.findall(r'["\']([^"\']+)["\']',d.group(1)))
print([r for r in revs if r not in downs])
PY
```
- [ ] **Step 2: Toolchain** as CI pins it: copy `poetry.lock` from the main checkout (gitignored), `poetry env use /opt/homebrew/bin/python3.11`, `poetry install --no-interaction --no-root --with dev`.
- [ ] **Step 3: Scratch Postgres, only for the tasks that say "Postgres"** (1, 5, 7, 9, 11, 14, 17). One container, dedicated port, removed at the end of the task or session:

```bash
docker run -d --name b1-pg -e POSTGRES_USER=test_user -e POSTGRES_PASSWORD=test_password -e POSTGRES_DB=test_db -p 55462:5432 postgres:15-alpine
```
Export `DATABASE_URL=postgresql://test_user:test_password@localhost:55462/test_db` and the test-value `env:` block of the `test` job in `.github/workflows/ci.yml` (test values only; add `ENCRYPTION_KEY` as `tests/conftest.py` sets it). No Redis container is needed: tests stub the limiters and the autouse reset fixture fails open. Read `-rs` after every Postgres run: a skipped test is not a pass.

---

# PHASE B1 (Tasks 1-10)

Dependencies: T1, T2 start together. T3 needs T2. T4 needs T3. T5 needs T3 and T4. T6 needs T1 and T4. T7 needs T1 and T6. T8 needs T1. T9 needs T1-T8. T10 needs T9 merged to `develop` and live on staging. At most 2 agents at once: **Agent A** T1, T8, then T6, T7 once T4 lands; **Agent B** T2, T3, T4, T5.

### Task 1: Migration `explore_b1_events`, `ExploreEvent` model, the events kill-switch flag, purge extension (Sonnet; the `database-ops-engineer` agent reviews the migration)

**Files:**
- Create: `alembic/versions/explore_b1_events.py`, `app/db/models/explore.py`, `tests/migrations/test_explore_b1_events.py`, `tests/test_config_explore_flags.py`
- Modify: `app/db/models/__init__.py`, `app/core/config.py` (next to `ATTACHMENT_RETENTION_ENABLED`, line ~192), `app/services/account_purge_service.py` (import, one `delete()`, module docstring list), `tests/services/test_account_purge_service.py` (`_seed_every_tenant_scoped_table`, near `tenant_channel_posts` at line ~1245)

**Interfaces:**
- Produces `ExploreEvent` in `app/db/models/explore.py` (`Base, UUIDMixin`): `customer_user_id` (`ForeignKey("customer_users.id", ondelete="CASCADE")`, NOT NULL), `tenant_id` (`ForeignKey("tenants.id", ondelete="CASCADE")`, NULL), `post_id` (`ForeignKey("tenant_channel_posts.id", ondelete="CASCADE")`, NULL), `subject_id` (UUID, NULL), `event_type` `String(16)`, `subject_type` `String(16)`, `surface` `String(24)`, `position` `SmallInteger` NULL, `method` `String(8)` NULL, `ranking_variant` `String(16)`, `occurred_hour` `DateTime(timezone=True)` NOT NULL, `created_at` `DateTime(timezone=True)` NOT NULL `server_default=func.now()`. Indexes, named: `ix_explore_events_customer_created (customer_user_id, created_at DESC)`, `ix_explore_events_tenant_created (tenant_id, created_at)`, `ix_explore_events_post_type (post_id, event_type) WHERE post_id IS NOT NULL`, `ix_explore_events_created_at (created_at)`, and unique `uq_explore_events_impression_hour (customer_user_id, subject_type, subject_id, surface, occurred_hour) WHERE event_type = 'impression'` (declare with both `postgresql_where` and `sqlite_where`, as `SessionRating` does in `app/db/models/review.py`, so the SQLite test schema enforces it too).
- Produces `Settings.EXPLORE_EVENTS_ENABLED: bool = True` (comment: kill switch, default ON, set false + restart to disable); also add `EXPLORE_EVENTS_ENABLED=true` to `.env.example` next to the other feature flags. `EXPLORE_INTERACTIONS_ENABLED` is added by Task 11, not here.
- Revision `explore_b1_events`, `down_revision` the Setup head.

- [ ] **Step 1: Audit.** `grep -rn "select(Tenant\|select(CustomerUser\|select(TenantChannelPost" scripts/backfill_*.py`: this migration alters no existing table, so nothing changes for the CD backfills; record "no existing table altered" in the commit body.
- [ ] **Step 2: Write the failing tests.**
  - `tests/test_config_explore_flags.py` (pattern of `tests/test_config_whatsapp_default.py`): `test_events_flag_defaults_on_in_code` (`Settings.model_fields["EXPLORE_EVENTS_ENABLED"].default is True`); `test_unset_env_builds_settings_with_the_flag_on` (`monkeypatch.delenv`, `Settings(_env_file=None)`); `test_explicit_false_turns_the_flag_off`.
  - `tests/migrations/test_explore_b1_events.py` (reuse `_cfg`, `keep_logging`, `scratch_db` from `tests.migrations.test_wa10_whatsapp_channel` as `tests/migrations/test_explore_b0_location.py` does): `test_single_head_and_b1_sits_on_the_setup_head`; `test_upgrade_creates_table_indexes_and_downgrade_removes_them(scratch_db)` (columns, nullability, the five index names, FK `ondelete` is `CASCADE` for all three FKs, up/down/up round trip); `test_upgrade_tolerates_a_table_that_already_exists(scratch_db)` (create the table by `Base.metadata` first, then upgrade); `test_duplicate_impression_in_the_same_hour_is_rejected_but_taps_are_not(scratch_db)` (raw inserts; second identical impression raises `IntegrityError`, two identical `tap` rows are fine, same impression in the next `occurred_hour` is fine); `test_hard_deleting_a_customer_cascades_events(scratch_db)` (raw insert of a customer row, an event, `DELETE FROM customer_users`, event count 0).
  - In `tests/services/test_account_purge_service.py` add one seeded `ExploreEvent` row (tenant-scoped, with a customer) to `_seed_every_tenant_scoped_table` and add `"explore_events"` to the returned `seeded` set; run the guard `test_purge_tenant_completeness_guard_zero_pii_bearing_rows_survive` and watch it fail ("still has rows for the purged tenant").
- [ ] **Step 3: Run to verify failure:** `poetry run pytest tests/test_config_explore_flags.py tests/migrations/test_explore_b1_events.py tests/services/test_account_purge_service.py -q --no-cov -k "explore or completeness_guard or flags" -rs` -> FAIL.
- [ ] **Step 4: Implement** the model and registration (`app/db/models/__init__.py`), the two flags, the migration in the style of `explore_b0_location.py` (header docstring with the lossy-downgrade and locking notes; `SET LOCAL lock_timeout = '5s'` first; `_tables(bind)` and `_indexes(bind, table)` guards so every create is skipped when present; FKs inline; partial indexes through `postgresql_where=sa.text(...)`; downgrade drops indexes then the table), and in `AccountPurgeService.purge_tenant` one `self.db.execute(delete(ExploreEvent).where(ExploreEvent.tenant_id == tenant_id))` placed **before** the `TenantChannelPost` delete, plus `explore_events` in the module docstring list ("added with explore_b1_events; the completeness guard now covers it"). Rows with a NULL `tenant_id` (page events) belong to the customer and are removed by Task 7's function and the FK cascade, not by the tenant purge.
- [ ] **Step 5: Run to verify pass** (same command, scratch Postgres up, no skips). Then by hand once: `poetry run alembic upgrade head`, `alembic downgrade -1`, `alembic upgrade head`, `poetry run alembic heads` shows one head.
- [ ] **Step 6: Fast checks:** `poetry run ruff check app/` and `poetry run black --check app/`.
- [ ] **Step 7: Commit** (no trailers)
```bash
git add alembic/versions/explore_b1_events.py app/db/models/explore.py app/db/models/__init__.py app/core/config.py app/services/account_purge_service.py tests/migrations/test_explore_b1_events.py tests/test_config_explore_flags.py tests/services/test_account_purge_service.py
git commit -m "feat(explore): explore_events table, events kill-switch flag (default on), tenant purge covers events"
```
- [ ] **Step 8: Database review.** Dispatch the `database-ops-engineer` agent (Sonnet, read-only) on the migration: idempotence, `lock_timeout` scope (it lasts for the whole alembic transaction, B0 follow-up), index set vs the Task 5 queries, partial-index predicates, downgrade lossiness. Fix findings.

### Task 2: Weights file and the pure ranking module, with persona goldens (Sonnet; no database)

**Files:**
- Create: `app/services/explore_ranking_weights.py`, `app/services/explore_ranking.py`, `tests/unit/explore/test_explore_ranking.py`, `tests/unit/explore/test_ranking_determinism.py`, `tests/services/test_explore_ranking_personas.py`, `tests/services/golden/explore_ranking/` (one JSON per persona; add `__init__.py` only where neighbouring test directories have one)

**Interfaces:**
- `explore_ranking_weights.py` (constants only, a docstring or comment per term saying what it means and why): `FOLLOWING=30`, `CHATTED_RECENTLY=15`, `RELATIONSHIP_CAP=40`, `CHATTED_WINDOW_DAYS=30`, `GOOD_EXPERIENCE=10`, `BAD_EXPERIENCE=-15`, `GOOD_MIN_MEAN=4.0`, `BAD_MAX_MEAN=2.0`, `EXPERIENCE_WINDOW_DAYS=180`, `CATEGORY_AFFINITY_MAX=20`, `AFFINITY_CHAT_WINDOW_DAYS=180`, `AFFINITY_REACTION_WINDOW_DAYS=90`, `LOCATION_CITY=20`, `LOCATION_REGION=14`, `LOCATION_NATIONWIDE=8`, `LOCATION_WORLDWIDE=4`, `LOCATION_ELSEWHERE=-8`, `POPULARITY_MAX=10`, `POPULARITY_WINDOW_DAYS=7`, `POPULARITY_SATURATION=50`, `FRESH_TENANT=5`, `FRESH_TENANT_DAYS=30`, `FEATURED=6`, `JITTER_AMPLITUDE=3.0`, `POST_FIT_FACTOR=0.6`, `POST_RECENCY_MAX=40`, `POST_RECENCY_HALF_LIFE_DAYS=3`, `POST_MAX_AGE_DAYS=30`, `POST_PIN_BOOST=8`, `POST_PIN_DAYS=7`, `POST_QUALITY_MAX=10`, `POST_QUALITY_AUDIENCE_FLOOR=25`, `POST_QUALITY_SATURATION_RATE=0.20`, `HOLDOUT_PERCENT=10`, `VARIANT_RANKED="v1"`, `VARIANT_HOLDOUT="default"`, `MAX_REASONS=3`, `REASON_AREA_MIN_POINTS=14`, `REASON_POPULAR_MIN_POINTS=5`, `REASON_CATEGORY_MIN_POINTS=10`, `REASON_ORDER=("following","chatted_recently","good_experience","in_your_area","popular_now","new","featured","category_match")`, `MAX_POSTS_PER_TENANT=2`. Add a module comment: `interaction` and `seen_penalty` are B3 and deliberately absent (R11).
- `explore_ranking.py` (all pure, no DB, no clock reads: `now` is a parameter; every datetime goes through `_aware(dt: datetime) -> datetime`):
```python
@dataclass(frozen=True)
class TenantRow: id: UUID; display_name: str; category: str | None; country_code: str | None; region_slug: str | None; city_slug: str | None; service_reach: str | None; is_featured: bool; created_at: datetime
@dataclass(frozen=True)
class CustomerPlace: country_code: str; region_slug: str | None = None; city_slug: str | None = None
@dataclass(frozen=True)
class CustomerSignals:
    customer_id: UUID; place: CustomerPlace | None; personalised: bool
    followed: frozenset[UUID]; chatted_recent: frozenset[UUID]; chatted_affinity: frozenset[UUID]
    experience_mean: Mapping[UUID, float]; reacted_positive: frozenset[UUID]   # empty until Task 14
    affinity_category: Mapping[UUID, str | None]   # category of every tenant in the affinity set
@dataclass(frozen=True)
class BusinessScore: tenant_id: UUID; terms: Mapping[str, float]; total: float; reasons: tuple[str, ...]
def ranking_variant_for(customer_id: UUID) -> str            # blake2b(f"explore-holdout:{id}") % 100 < HOLDOUT_PERCENT -> VARIANT_HOLDOUT else VARIANT_RANKED
def jitter(customer_id: UUID, tenant_id: UUID, day: date) -> float          # blake2b(f"{c}:{t}:{day.isoformat()}"), in [-3.0, 3.0)
def location_points(place: CustomerPlace | None, tenant: TenantRow) -> float         # R14, exact table
def category_affinity_points(signals: CustomerSignals, tenant: TenantRow) -> float    # R13; ignores reacted_positive when not signals.personalised
def popularity_points(distinct_people: int) -> float                                 # 10 * min(1, ln(1+n)/ln(1+50))
def score_business(tenant: TenantRow, signals: CustomerSignals, popularity: float, now: datetime) -> BusinessScore
def business_fit_points(score: BusinessScore) -> float       # min(40, following+chatted) + good_experience + category_affinity + location
def order_businesses(scores: Sequence[BusinessScore], tenants: Mapping[UUID, TenantRow]) -> list[BusinessScore]   # (-total, display_name.casefold(), str(id))
def default_order(tenants: Sequence[TenantRow], now: datetime) -> list[TenantRow]    # Phase A: featured desc, created within 30 d desc, display_name asc, id
def reasons_for(score: BusinessScore, *, is_followed: bool) -> tuple[str, ...]       # thresholds in the weights file, <= MAX_REASONS, by contribution then REASON_ORDER
def post_is_eligible_age(published_at: datetime, now: datetime) -> bool              # <= 30 days
def quality_points(positive_reactions: int, follower_count: int) -> float            # R12
def post_score(*, fit: float, published_at: datetime, is_pinned: bool, quality: float, now: datetime) -> float   # 0.6*fit + recency + quality + pin (only under 7 days)
def select_diverse_posts(ranked: Sequence[T], limit: int, *, tenant_of: Callable[[T], UUID], max_per_tenant: int = 2) -> list[T]
```
Business `terms` keys are exactly `following, chatted_recently, good_experience, category_affinity, location, popularity, fresh_tenant, featured, jitter`; `total = min(RELATIONSHIP_CAP, following + chatted_recently) + the other seven`.

- [ ] **Step 1: Write the failing unit tests** (`test_explore_ranking.py`, one assertion group per rule; constants imported from the weights file where a number is not the point):
  - `test_location_points_matrix`: parametrized over the R14 cases (customer place unset; tenant no country; local same city +20; local same region different city +14; local same region, tenant city unknown +14; local different region same country -8; local different country -8; customer country-only and local tenant same country 0; nationwide same country +8; nationwide other country 0; null reach as nationwide; local with no region_slug as nationwide; worldwide +4 with a place and 0 without).
  - `test_following_and_chatted_are_capped_at_40_together`, `test_good_and_bad_experience_thresholds` (mean 4.0 -> +10, 3.9 -> 0, 2.0 -> -15, 2.1 -> 0, no ratings -> 0), `test_category_affinity_share` (set of 4 other tenants, 2 in the candidate's category -> 10.0); `test_a_followed_tenant_does_not_boost_itself_through_affinity`, `test_empty_affinity_set_scores_zero_not_error`, `test_candidate_without_category_scores_zero_affinity`, `test_affinity_ignores_reacted_positive_when_not_personalised` (same signals with and without `reacted_positive`, `personalised=False`, equal scores; with `personalised=True` they differ), `test_popularity_points_endpoints` (0 -> 0.0, 50 -> 10.0, 5000 -> 10.0, monotonic), `test_fresh_featured_points`, `test_total_is_sum_of_terms_with_cap`.
  - `test_reasons_thresholds_and_order`: each code appears only past its threshold; `in_your_area` only for location >= 14 (a nationwide +8 never shows it; a far customer never gets it for a local tenant); at most 3; ordered by contribution then `REASON_ORDER`; `following` comes from `is_followed`.
  - `test_default_order_is_phase_a` (featured, then created within 30 days, then name), `test_order_breaks_ties_by_name_then_id`.
  - Posts: `test_recency_half_life` (age 3 days -> 20.0 exactly, 0 days -> 40.0), `test_post_older_than_30_days_is_ineligible`, `test_pin_boost_only_under_7_days`, `test_quality_points` (0 positives -> 0.0, 5 positives with 25 followers -> 10.0, 1 positive with 0 followers -> 10 x (1/25)/0.20 = 2.0 because the floor of 25 applies, never a ZeroDivisionError, more than 5 positives caps at 10.0), `test_select_diverse_posts_caps_two_per_tenant_and_never_three_in_a_row`, `test_select_diverse_posts_returns_fewer_when_one_tenant_only`.
  - `test_naive_row_datetimes_do_not_crash_scoring`: a `TenantRow.created_at` and a `published_at` without tzinfo score the same as their aware equivalents.
  - `test_ranking_determinism.py`: `test_variant_and_jitter_are_stable_across_processes` (run both functions for fixed uuids in two `subprocess` Python processes with `PYTHONHASHSEED=1` and `=2`, compare outputs), `test_holdout_share_is_about_ten_percent` (10,000 fixed uuids, between 8% and 12%), `test_jitter_in_range_and_changes_with_the_day_not_the_call` (same inputs equal; next day differs for most pairs; always within [-3, 3)).
  - `test_explore_ranking_personas.py`: a fixed in-code catalogue (about 12 tenants with fixed uuids and a fixed `now`, no DB) and the personas below; each asserts **behaviours with a margin that exceeds the jitter spread** (every margin is checked on `total - terms["jitter"]`, or is larger than `2 * JITTER_AMPLITUDE`, because two tenants can differ by up to 6 points from jitter alone; fixtures pin popularity counts and cities) and also compares against a golden file (`tests/services/golden/explore_ranking/<persona>.json`: `{"persona", "now", "order": [{"key", "total" (1 dp), "reasons"}]}`; set `UPDATE_GOLDEN=1` to rewrite; without it a mismatch fails and prints the diff). Personas: `new_customer_in_lagos` (a Lagos-local tenant in the customer's own city outranks a Kano-local one by at least 20 (on `total - jitter`); a Kano `nationwide` seller outranks the Kano-local one; the in-area tenant has reason `in_your_area`); `follows_two_food_in_ibadan` (followed in-area outranks an unfollowed out-of-area tenant by at least 30; another food tenant carries `category_match`); `anywhere` (every `location` term is 0, `in_your_area` appears nowhere); `brand_new_no_place` (on `total - jitter`: a popular tenant at the popularity cap (10) outranks a featured one (6), which outranks a fresh-only one (5) by less than the jitter spread so only popular-first and featured-over-plain are asserted; list not empty; no reason is `following`); `kano_customer_nationwide_not_buried` (a Kano customer; a Lagos `nationwide` seller (+8) outranks a Lagos-local tenant (-8) with an otherwise identical profile by more than `2 * JITTER_AMPLITUDE`; a Kano-local tenant legitimately outranks both and the test says so); `personalisation_off_ignores_reaction_affinity` (signals carrying `reacted_positive` with `personalised=False` order the catalogue exactly as without them).
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/unit/explore tests/services/test_explore_ranking_personas.py -q --no-cov` -> FAIL (modules missing).
- [ ] **Step 3: Implement** both modules to the signatures above. Hashing uses `hashlib.blake2b(..., digest_size=8)` (R22). The recency curve is `POST_RECENCY_MAX * 0.5 ** (age_days / POST_RECENCY_HALF_LIFE_DAYS)` with `age_days` clamped at 0. `select_diverse_posts` is a greedy pass over the already-ranked list.
- [ ] **Step 4: Generate goldens once** (`UPDATE_GOLDEN=1 poetry run pytest tests/services/test_explore_ranking_personas.py -q --no-cov`), read each file against the persona's intent (a wrong order is a bug in the code, not a golden to accept), rerun without the variable -> PASS.
- [ ] **Step 5: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/services/explore_ranking_weights.py app/services/explore_ranking.py tests/unit/explore tests/services/test_explore_ranking_personas.py tests/services/golden
git commit -m "feat(explore): ranking weights file and pure scoring module with persona golden tests"
```

### Task 3: Signals loader, ranked businesses service and `GET /customer/explore/businesses` (Sonnet; Opus review at the end of Task 5)

**Files:**
- Create: `app/services/explore_signals.py`, `app/services/explore_feed_service.py`, `app/schemas/explore_feed.py`, `tests/services/test_explore_feed_service.py`, `tests/api/v1/test_customer_explore_ranked.py`
- Modify: `app/api/v1/endpoints/customer_explore.py`

**Interfaces:**
- Consumes Task 2 (`CustomerSignals`, `TenantRow`, `score_business`, `order_businesses`, `default_order`, `reasons_for`, `ranking_variant_for`, `popularity_points`).
- Produces `app/schemas/explore_feed.py`: `RankedBusinessItem(PublicBusinessDirectoryItem)` adding `is_followed: bool`, `reasons: list[str]`; `RankedBusinessesResponse(businesses: list[RankedBusinessItem], total: int, page: int, page_size: int, total_pages: int, ranking_variant: str)`.
- Produces `app/services/explore_signals.py`:
```python
def load_customer_signals(db: Session, customer_id: UUID, *, now: datetime) -> CustomerSignals   # selects ONLY the columns location_country_code, location_region_slug, location_city_slug, explore_location_choice, explore_personalisation_enabled from customer_users (never the whole ORM row: full_name and email are EncryptedString and fail to decrypt plaintext seed data, and it is cheaper); 5 queries, below
def load_popularity(db: Session, now: datetime) -> dict[UUID, int]                                   # one UNION-then-GROUP BY query, last 7 days
```
  Queries (all bound to the one customer or the 7-day window, none unbounded): follows `select tenant_id from customer_business_follows where customer_user_id = :me`; chats `select tenant_id, max(last_message_at) from conversation_sessions where customer_user_id = :me and last_message_at >= now-180d group by tenant_id` (uses `ix_conversation_sessions_customer`), `chatted_recent` = those with a last message within 30 days; ratings `select cs.tenant_id, avg(sr.score) from session_ratings sr join conversation_sessions cs on cs.id = sr.session_id where cs.customer_user_id = :me and sr.created_at >= now-180d group by cs.tenant_id`; categories `select id, category from tenants where id in (affinity ids)`; popularity = `count(distinct person)` per tenant over the `UNION` of (follows created in 7 d: `customer_user_id`), (sessions created in 7 d with `customer_user_id IS NOT NULL`: `customer_user_id`), and (B2 positive reactions in 7 d, added by Task 14), selecting `tenant_id, person` so one person counts once per tenant. `reacted_positive` stays empty here (Task 14 fills it).
- Produces `ExploreFeedService(db: Session, *, now: Callable[[], datetime] = utcnow_aware)` with `ranked_businesses(self, customer_id: UUID, *, q: str | None, category: TenantCategory | None, page: int, page_size: int) -> RankedBusinessesResponse`. Algorithm: (1) candidate narrow-column select (`TenantRow` fields only) with filters `is_publicly_listed`, `status == TenantStatus.ACTIVE`, `public_slug IS NOT NULL`, `category`, and `q` using the same four-field substring match as `VisitorService.list_public_businesses` restricted to listed tenants (R24); (2) signals + popularity; (3) score and order in Python (`order_businesses`, or `default_order` when `ranking_variant_for(customer_id)` is the holdout); (4) slice the page; (5) one `select(Tenant).where(Tenant.id.in_(page_ids))` to build `RankedBusinessItem`s in page order (full public fields as `VisitorService._build_directory_item` does for a listed tenant, `is_private=False`); (6) `total` is the candidate count.
- Endpoint in `customer_explore.py` (sync, `Depends(get_current_customer)`, `Depends(get_db)`): `GET /businesses` with `q: str | None = Query(None, max_length=120)`, `page: int = Query(1, ge=1)`, `page_size: int = Query(12, ge=1, le=50)`, `category: TenantCategory | None = Query(None)`; headers `Cache-Control: private, max-age=60` and `Vary: Cookie, Authorization`.

- [ ] **Step 1: Write the failing tests.**
  - `tests/services/test_explore_feed_service.py` (SQLite `db`, helpers copied from `tests/api/v1/test_customer_explore.py`, plus sessions and ratings builders): `test_only_listed_active_slugged_tenants_are_candidates` (unlisted, suspended and slug-less tenants never appear); `test_q_matches_the_public_directory_for_listed_tenants` (same query string against `VisitorService.list_public_businesses` yields the same set of slugs, ignoring private tenants); `test_category_filter`; `test_paging_concatenates_to_the_full_order_without_duplicates`; `test_page_past_the_end_is_empty_with_correct_total_pages`; `test_followed_tenant_outranks_an_otherwise_identical_one`; `test_ratings_join_through_sessions_and_are_per_customer` (customer A's 5-star rating of tenant X boosts X for A only; customer B's order is unchanged); `test_chat_windows_30_vs_180_days` (a chat 40 days ago: no `chatted_recently` term but it counts in the affinity set); `test_popularity_counts_a_person_once_across_follow_and_chat`; `test_anonymous_visitor_sessions_do_not_count_toward_popularity`; `test_holdout_customer_gets_phase_a_order_and_default_variant` (find a customer id whose `ranking_variant_for` is the holdout by looping `uuid4()`); `test_ranked_variant_is_v1_for_everyone_else`; `test_new_customer_no_place_gets_a_nonempty_sensible_order`; `test_naive_row_datetimes_do_not_crash_scoring` (SQLite returns naive values); `test_personalised_flag_comes_from_the_customer_row`.
  - `tests/api/v1/test_customer_explore_ranked.py`: `test_businesses_requires_customer_token` (401 body), `test_businesses_response_shape_exact_keys` (top-level keys and one item's keys equal the F1 lists), `test_businesses_cache_headers`, `test_businesses_bad_params_are_422` (category, `page=0`, `page_size=51`, `q` 121 chars), `test_businesses_works_with_personalisation_off`, `test_businesses_private_tenants_never_listed`, `test_reasons_are_known_codes_and_at_most_three`.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/services/test_explore_feed_service.py tests/api/v1/test_customer_explore_ranked.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement** schemas, signals, service and route as above; no ORM `select(Tenant)` over the whole candidate set (narrow columns only), no per-candidate query.
- [ ] **Step 4: Run to verify pass,** plus `poetry run pytest tests/api/v1/test_customer_explore.py tests/api/v1/test_public_businesses.py -q --no-cov` (Phase A endpoints intact).
- [ ] **Step 5: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/services/explore_signals.py app/services/explore_feed_service.py app/schemas/explore_feed.py app/api/v1/endpoints/customer_explore.py tests/services/test_explore_feed_service.py tests/api/v1/test_customer_explore_ranked.py
git commit -m "feat(explore): ranked More businesses endpoint with reasons and 10% holdout"
```

### Task 4: Visibility predicate and `GET /customer/explore/channel-posts` (Sonnet; Opus review at the end of Task 5)

**Files:**
- Create: `app/services/channel_post_visibility.py`, `tests/services/test_channel_post_visibility.py`, `tests/services/test_explore_feed_posts.py`
- Modify: `app/services/explore_feed_service.py`, `app/schemas/explore_feed.py`, `app/api/v1/endpoints/customer_explore.py`, `tests/api/v1/test_customer_explore_ranked.py`

**Interfaces:**
- Produces `app/services/channel_post_visibility.py`:
```python
def visible_posts_select(customer_id: UUID, *columns) -> Select   # select(*columns) FROM tenant_channel_posts JOIN tenants LEFT JOIN customer_business_follows (this customer) WHERE status = PUBLISHED AND published_at IS NOT NULL AND tenants.status = ACTIVE AND (tenants.is_publicly_listed OR follow.id IS NOT NULL)
def is_post_visible(db: Session, customer_id: UUID, post_id: UUID) -> bool
```
- Produces `RankedPostItem(CustomerChannelPostSummary)` adding `reasons: list[str]`, and `RankedChannelPostsResponse(posts: list[RankedPostItem], ranking_variant: str)` in `app/schemas/explore_feed.py`.
- Produces `ExploreFeedService.ranked_channel_posts(self, customer_id: UUID, *, limit: int) -> RankedChannelPostsResponse`. Algorithm: candidate narrow select through `visible_posts_select` with `published_at >= now - 30 days` (post columns plus the tenant fields of `TenantRow` plus `is_following`); signals and business scores for the candidate tenants (no jitter or popularity in the post fit; `business_fit_points`); `quality` is 0 here (Task 14 wires it); `post_score`; ranked order `(-score, -published_at, str(id))`; `select_diverse_posts(..., limit, tenant_of=...)`; holdout order = pinned first then newest, no diversity (R15), same eligibility; hydrate the selected posts into `RankedPostItem` (summary fields as `list_customer_channels` builds them) with `reasons` from the tenant's business score (only the fit subset, at most 3).
- Endpoint `GET /channel-posts` with `limit: int = Query(6, ge=1, le=12)`; same cache headers as Task 3.

- [ ] **Step 1: Write the failing tests.**
  - `test_channel_post_visibility.py`: `test_predicate_matrix` (parametrized: listed + not followed visible; unlisted + followed visible; unlisted + unfollowed hidden; suspended tenant + followed hidden; draft hidden; archived hidden; published without `published_at` hidden), `test_is_post_visible_matches_the_select`, `test_follow_of_another_customer_does_not_make_it_visible`.
  - `test_explore_feed_posts.py`: `test_posts_older_than_30_days_are_not_eligible`; `test_limit_caps_the_column`; `test_at_most_two_posts_per_tenant` (one chatty tenant with 6 posts and three quiet tenants: the column has 2 + the others); `test_followed_tenants_post_outranks_an_identical_unfollowed_one`; `test_pin_boost_lasts_seven_days` (pinned 3 days ago beats an unpinned newer one; pinned 10 days ago does not);  `test_holdout_order_is_pinned_then_newest_with_no_diversity`; `test_holdout_and_ranked_share_one_eligible_set`; `test_no_eligible_posts_is_200_empty`; `test_unlisted_and_unfollowed_tenant_post_never_appears`; `test_followed_unlisted_tenant_post_appears`; `test_naive_row_datetimes_do_not_crash_scoring`; `test_reasons_are_the_business_fit_subset`.
  - Add to `test_customer_explore_ranked.py`: `test_channel_posts_requires_token`, `test_channel_posts_shape_exact_keys` (item keys equal `CustomerChannelPostSummary` fields plus `reasons`; top-level keys `posts`, `ranking_variant`), `test_channel_posts_limit_validation` (0 and 13 are 422), `test_channel_posts_empty_shape`.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/services/test_channel_post_visibility.py tests/services/test_explore_feed_posts.py tests/api/v1/test_customer_explore_ranked.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement.** Keep `CustomerEngagementService.list_customer_feed` untouched (the full channels page stays chronological).
- [ ] **Step 4: Run to verify pass,** plus `poetry run pytest tests/api/v1/test_customer_engagement.py -q --no-cov`.
- [ ] **Step 5: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/services/channel_post_visibility.py app/services/explore_feed_service.py app/schemas/explore_feed.py app/api/v1/endpoints/customer_explore.py tests/services/test_channel_post_visibility.py tests/services/test_explore_feed_posts.py tests/api/v1/test_customer_explore_ranked.py
git commit -m "feat(explore): ranked channel posts column with one shared post visibility predicate"
```

### Task 5: Performance proof on a realistic seed, then the Opus review of the ranking queries (Sonnet runs; **Opus review**: ranking queries = performance)

**Files:**
- Create: `tests/perf/__init__.py`, `tests/perf/test_explore_ranking_perf.py`, `docs/sop/evidence/explore_b1_perf.txt`
- Modify (only if the fallback triggers): `app/services/explore_signals.py`

**Interfaces:** Consumes Tasks 3 and 4. Produces evidence and, only if needed, `load_popularity` wrapped by a 60-second process-local cache (R28): `_POPULARITY_CACHE: tuple[float, dict[UUID, int]] | None`, keyed on a monotonic clock, invalidated never beyond the TTL, bypassed when a `now` is injected in tests.

- [ ] **Step 1: Write the perf test.** `test_explore_ranking_perf.py` skips unless `EXPLORE_PERF_DATABASE_URL` is set (CI never sets it, so CI skips it). It builds the schema with `Base.metadata.create_all` on that scratch database and seeds with raw `INSERT ... SELECT generate_series(...)` statements (discover each table's NOT NULL columns with `\d`; seed `customer_users.full_name` and `.email` with values from `encrypt_field(...)`, because plaintext in an `EncryptedString` column raises on load): about 10,000 tenants (9,000 listed and ACTIVE, 80% with a category, 60% with an NG location and the rest unset, mixed `service_reach`), 10,000 customers, 100,000 follows, 500,000 `conversation_sessions` (half within the last 30 days, 60% with a `customer_user_id`), 100,000 `session_ratings`, 30,000 posts (40% within 30 days). Then `test_ranked_endpoints_p95_under_150ms`: for 50 customers (including the heaviest follower and a customer with no history) time `ranked_businesses(page_size=12)` and `ranked_channel_posts(limit=6)` through the service with a fresh `Session` each call, after 5 discarded warm-ups; assert p95 < 150 ms for each and print p50/p95/max. Also capture `EXPLAIN (ANALYZE, BUFFERS)` of the four heavy statements (candidate select, popularity union, signals chats+ratings, post candidates) into the evidence file.
- [ ] **Step 2: Run it once, bounded.** Start `b1-pg` (Setup step 3), export `EXPLORE_PERF_DATABASE_URL`, run `poetry run pytest tests/perf/test_explore_ranking_perf.py -q --no-cov -s`. If it has not finished within about 5 minutes, kill it, record "not finished" and let the lead decide; do not loop. This is the plan's one heavy local job (R25).
- [ ] **Step 3: Read the plans.** Note in the evidence file that `conversation_sessions` has no index led by `created_at` (only `(source, created_at)`), so the sessions arm of the popularity query is the likely scan. For every `Seq Scan` on `conversation_sessions`, `tenant_channel_posts` or `customer_business_follows` that costs more than a few milliseconds, note it. If either endpoint is above 150 ms p95, apply the R28 fallback first (the popularity cache), re-measure, and write both measurements in the evidence file. If it is still above, **stop and tell the lead** (the next options, a `conversation_sessions(created_at)` index built `CONCURRENTLY` or a `tenant_popularity_daily` table, are decisions for the lead and the owner, not for the builder).
- [ ] **Step 4: Clean up:** `docker rm -f b1-pg`. Commit the test and the evidence (and the cache only if used):
```bash
poetry run ruff check app/ && poetry run black --check app/
git add tests/perf docs/sop/evidence/explore_b1_perf.txt app/services/explore_signals.py
git commit -m "test(explore): p95 evidence for the ranked endpoints on a 10k-tenant seed"
```
- [ ] **Step 5: Opus review** of the Task 3 + 4 + 5 diff only (`git diff <task-2-commit>..HEAD -- app/services app/api app/schemas`): N+1 queries; any query that is unbounded by customer or by window; `IN` lists that can grow with data; correctness of the `UNION` popularity (one person once per tenant); the R4 predicate used everywhere a post is read; no private tenant data in a response; the holdout identical in eligibility; `Cache-Control: private` with `Vary`. Fix findings before moving on.

### Task 6: Events endpoint and write path (Sonnet; Opus review at the end of Task 7)

**Files:**
- Create: `app/services/explore_events_service.py`, `tests/services/test_explore_events_service.py`, `tests/api/v1/test_customer_explore_events.py`
- Modify: `app/schemas/explore_feed.py` (event schemas), `app/api/v1/endpoints/customer_explore.py`, `app/utils/http_rate_limiter.py`, `docs/RATE_LIMITERS.md`

**Interfaces:**
- Consumes Task 1 (`ExploreEvent`, flags), Task 4 (`visible_posts_select`), Task 2 (`ranking_variant_for`).
- Produces in `app/schemas/explore_feed.py`: `ExploreEventIn` (`type: Literal[...]`, `subject_type: Literal[...]`, `subject_id: UUID | None = None`, `surface: Literal[...]`, `position: int | None = Field(None, ge=0, le=999)`, `method: Literal["native","copy"] | None = None`, `occurred_at: datetime | None = None`) with `model_config = ConfigDict(extra="ignore")` and a `model_validator(mode="after")` raising the six `ValueError` messages of F3; `ExploreEventsRequest(ranking_variant: str | None = Field(None, max_length=16), events: list[ExploreEventIn] = Field(..., min_length=1, max_length=50))`, `extra="ignore"`.
- Produces `http_rate_limiter.explore_events_rate_limiter = RedisRateLimiter(key_prefix="http_explore_events", max_calls=30, window_seconds=60)` and, in `customer_explore.py`, `async def explore_events_rate_limit(current_customer = Depends(get_current_customer)) -> None` calling `enforce_identifier_limit_nonblocking` (copy `explore_location_rate_limit`), attached to the route with `dependencies=[Depends(...)]`.
- Produces `ExploreEventsService(db)` with `record(self, customer_id: UUID, payload: ExploreEventsRequest, *, now: datetime | None = None) -> int` returning the number of rows offered to the insert. Order inside: return 0 if `not settings.EXPLORE_EVENTS_ENABLED`; select only `explore_personalisation_enabled` for the customer (a column select, not the ORM row) and return 0 if it is false; resolve subjects in two batch queries (post ids through `visible_posts_select`, business ids against tenants that are ACTIVE and listed-or-followed) and drop the rest (R9, log only the dropped count); build rows with server `created_at`, `occurred_hour = now truncated to the hour (UTC)`, the **server** `ranking_variant_for(customer_id)` (R7), `tenant_id`/`post_id`/`subject_id` per subject type; one multi-row insert using the dialect's `insert(...).on_conflict_do_nothing()` (`sqlalchemy.dialects.postgresql.insert` on Postgres, `sqlalchemy.dialects.sqlite.insert` on SQLite, chosen from `db.get_bind().dialect.name`); commit. Route `POST /events` returns `Response(status_code=204)`.

- [ ] **Step 1: Write the failing tests** (service tests on SQLite with the flag at its default ON; flag tests patch `settings.EXPLORE_EVENTS_ENABLED` false; limiter tests monkeypatch the module-level limiter with a counting stub exactly as `tests/api/v1/test_customer_explore_preferences.py` does):
  - Service: `test_flag_off_writes_nothing`; `test_personalisation_off_writes_nothing`; `test_switch_off_after_on_stops_writes_but_keeps_old_rows`; `test_mixed_batch_stores_only_visible_deduped_events` (valid post impression, unknown post uuid, post of an unlisted unfollowed tenant, business tap, page visit: three stored, two dropped); `test_duplicate_impression_in_one_request_is_stored_once`; `test_same_impression_next_hour_is_stored_again` (inject `now`); `test_duplicate_taps_are_not_deduped`; `test_server_variant_and_time_win` (body claims `ranking_variant` "zzz" and a 2020 `occurred_at`; row has the server variant and a current `created_at`); `test_post_event_sets_tenant_post_and_subject_ids_business_event_sets_tenant_only_page_event_none`; `test_share_event_stores_method`.
  - API (`tests/api/v1/test_customer_explore_events.py`): `test_requires_customer_token`; `test_valid_batch_is_204_with_empty_body`; `test_zero_and_fifty_one_events_are_422`; `test_unknown_type_is_422`; one test per F3 matrix message (assert `msg` equals `Value error, <text>` and `loc[:2] == ["body","events"]`); `test_position_1000_is_422`; `test_unknown_extra_keys_are_ignored`; `test_flag_off_and_personalisation_off_both_answer_204` (same status and body as a stored batch); `test_thirty_first_request_is_429` (shape and `Retry-After: 60`); `test_limit_is_per_customer`; `test_invalid_body_still_counts_toward_the_limit`; `test_unauthenticated_request_does_not_spend_budget`; `test_events_are_written_for_the_token_customer_only`.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/services/test_explore_events_service.py tests/api/v1/test_customer_explore_events.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement** the schemas, limiter (plus a `docs/RATE_LIMITERS.md` entry), service and route.
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/schemas/explore_feed.py app/services/explore_events_service.py app/api/v1/endpoints/customer_explore.py app/utils/http_rate_limiter.py docs/RATE_LIMITERS.md tests/services/test_explore_events_service.py tests/api/v1/test_customer_explore_events.py
git commit -m "feat(explore): consented Explore events endpoint (deduped impressions, 30 requests/min, off by flag)"
```

### Task 7: Clear-my-activity, the customer cleanup function and the switch end to end (Sonnet; **Opus review** of Tasks 6 and 7: abuse limits, visibility, consent)

**Files:**
- Create: `app/services/explore_data_cleanup.py`, `tests/services/test_explore_data_cleanup.py`, `tests/api/v1/test_customer_explore_privacy.py`
- Modify: `app/api/v1/endpoints/customer_explore.py`, `app/utils/http_rate_limiter.py` (`explore_activity_rate_limiter`, `key_prefix="http_explore_activity"`, 5 per 60 s), `docs/RATE_LIMITERS.md`

**Interfaces:**
- Produces `delete_customer_explore_events(db: Session, customer_user_id: UUID) -> int` and `delete_customer_explore_data(db: Session, customer_user_id: UUID) -> dict[str, int]` (B1 returns `{"events": n}`; Task 12 adds `"reactions"`). Each deletes by `customer_user_id` only and commits once. Docstring states: this is the single call any customer purge must make, and the FK `ON DELETE CASCADE` is the belt-and-braces.
- Produces `DELETE /api/v1/customer/explore/activity` -> `200` with the F4 JSON body (`deleted.events`, `reactions_deleted: false`, `message`), `Cache-Control: no-store`, limiter dependency like Task 6, never reads a flag.

- [ ] **Step 1: Write the failing tests.**
  - `test_explore_data_cleanup.py`: `test_deletes_only_the_callers_events` (customer B's rows survive); `test_returns_counts_and_is_idempotent`; **Postgres** (`db_session` fixture, as `tests/services/test_account_purge_service.py` uses): `test_hard_deleting_a_customer_cascades_events_on_postgres` and `test_cleanup_then_cascade_leaves_nothing`.
  - `test_customer_explore_privacy.py`: `test_delete_activity_requires_token`; `test_delete_activity_is_200_with_zero_events_when_nothing_exists`; `test_delete_activity_body_says_reactions_were_kept` (exact F4 body, `reactions_deleted` false, and a seeded reaction survives once Task 11 lands); `test_delete_activity_works_with_the_events_flag_off`; `test_delete_activity_leaves_other_customers_alone`; `test_delete_activity_is_rate_limited_to_5_per_minute` (stub limiter, 429 shape); `test_switch_off_then_events_write_nothing_end_to_end` (`PUT /customer/explore/preferences {"personalisation_enabled": false}` then `POST /events` is 204 and zero rows; switching it on again stores rows); `test_ranked_endpoints_still_answer_with_switch_off`.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/services/test_explore_data_cleanup.py tests/api/v1/test_customer_explore_privacy.py -q --no-cov -rs` (scratch Postgres up for the two cascade tests) -> FAIL.
- [ ] **Step 3: Implement** the module, limiter and route.
- [ ] **Step 4: Run to verify pass,** no skips.
- [ ] **Step 5: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/services/explore_data_cleanup.py app/api/v1/endpoints/customer_explore.py app/utils/http_rate_limiter.py docs/RATE_LIMITERS.md tests/services/test_explore_data_cleanup.py tests/api/v1/test_customer_explore_privacy.py
git commit -m "feat(explore): clear-my-activity endpoint and the customer cleanup function (events cascade on delete)"
```
- [ ] **Step 6: Opus review** of the Task 6 + 7 diff (`git diff <task-5-commit>..HEAD`): (a) abuse: limiter key is the JWT customer id, runs after auth and before body validation, non-blocking, shape equals the contract; (b) visibility: an event can never carry a subject the customer could not see, and nothing about an invisible subject is observable from the response; (c) consent: with the flag OFF or the switch off nothing is inserted by any code path (grep every `ExploreEvent(` and `insert(ExploreEvent`), the Clear endpoint is not gated, the purge and the retention job are not gated; (d) no id of another customer can be written; (e) the dedupe index and the insert agree on the columns. Fix findings first.

### Task 8: 90-day retention worker, registered (Sonnet)

**Files:**
- Create: `app/workers/explore_events_retention.py`, `tests/workers/test_explore_events_retention.py`
- Modify: `app/workers/document_processor.py` (the import block inside `WorkerSettings` near line 1291, the `functions` list near line 1349, the `cron_jobs` list near line 1520)

**Interfaces:** Produces `EVENT_RETENTION_DAYS = 90`, `BATCH_SIZE = 5000`, `MAX_BATCHES = 40` and `async def purge_old_explore_events(ctx: dict) -> int` (the number of rows deleted). It opens `SessionLocal()` like `app/workers/attachment_retention.py`, deletes with `DELETE FROM explore_events WHERE id IN (SELECT id FROM explore_events WHERE created_at < :cutoff ORDER BY created_at LIMIT :batch)` (ORM form), commits per batch, stops on an empty batch or `MAX_BATCHES`, logs counts only, rolls back and returns the partial count on error, never raises, **and never reads either flag** (R1).

- [ ] **Step 1: Write the failing tests** (patch `SessionLocal` as `tests/workers/test_attachment_retention.py` does): `test_deletes_only_rows_older_than_90_days` (rows at 90 days + 1 s deleted, 90 days - 1 s kept, newer kept); `test_runs_in_batches_until_empty` (monkeypatch `BATCH_SIZE=2`, five old rows, all gone, count 5); `test_stops_at_max_batches` (monkeypatch `MAX_BATCHES=1`, `BATCH_SIZE=2`, five old rows: two deleted, no error); `test_runs_even_with_both_flags_off` (patch both settings false, rows still deleted); `test_database_error_is_logged_and_does_not_raise`; `test_job_is_registered_in_functions_and_cron_jobs` (import `WorkerSettings`; assert the coroutine is in `functions` and a `CronJob` for it is in `cron_jobs` with `hour=4, minute=5` (a free slot; `cron_jobs` already uses 03:15, 03:30, 03:45 and 03:50); inspect one existing entry first to see which attribute holds the coroutine and the schedule).
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/workers/test_explore_events_retention.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement** the job and register it (import it in the existing `WorkerSettings` import block, append to `functions`, add a `cron(purge_old_explore_events, hour=4, minute=5, run_at_startup=False)` with a one-line comment). Also run `poetry run pytest tests/workers/test_worker_startup.py -q --no-cov` (the worker still boots).
- [ ] **Step 4: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/workers/explore_events_retention.py app/workers/document_processor.py tests/workers/test_explore_events_retention.py
git commit -m "feat(explore): daily 90-day retention job for explore_events (not flag-gated)"
```

### Task 9: B1 close-out: SOP, checklist, metrics SQL, phase review, PR (Sonnet; **Opus** whole-phase review)

**Files:**
- Create: `docs/sop/explore_b1_ranking_events.md`
- Modify: `docs/checklist/master-checklist.md`, `docs/sop/explore_b0_location.md` (update its "Before B1" list, lines ~52 and ~118: `DELETE activity` S3 and the inert personalisation switch are now done; customer deletion S12 becomes "handled by the FK cascade, `delete_customer_explore_data` and the tenant purge; customer self-deletion itself is still absent (owner decision 1)"; link this SOP)

- [ ] **Step 1: Write the SOP** in the shape of `docs/sop/explore_b0_location.md` (What shipped with PR and commit refs, Why, How with the R1-R29 decisions that apply to B1 and the rejected alternatives, Involved with paths, Verification, Operate / roll back, Follow-ups). It must record: both flags and exactly what they gate; the privacy-gate status line by line (cascade function, FK, purge test, Clear endpoint, retention job, wording **owner-pending**); the perf evidence numbers from Task 5; the 90-day retention and cron slot; the migration's lossy downgrade and `lock_timeout` scope; "no existing table altered". Add an appendix **Metrics SQL** with one named, commented query per spec 5.6 row that B1 data can answer (D7 return: customers with >= 2 distinct visit days in 7 days over customers with >= 1; tap-through = taps / impressions per surface; message-starts per 100 post impressions; ranked vs `default` tap-through by `position`; outlier customers by events per day), each run once on the Task 5 scratch database and marked "verified on synthetic seed" or "not run".
- [ ] **Step 2: Update the master checklist** with a section "Explore Phase B1 (ranking + events + privacy controls), backend" mirroring Tasks 1-10 as `- [ ]` items (tick only what is verified), including the deferred items: owner privacy wording, customer account deletion project, B3.
- [ ] **Step 3: Fast checks:** `poetry run ruff check app/` and `poetry run black --check app/`; then one bounded run of the B1 test files only: `poetry run pytest tests/unit/explore tests/services/test_explore_ranking_personas.py tests/services/test_explore_feed_service.py tests/services/test_explore_feed_posts.py tests/services/test_channel_post_visibility.py tests/services/test_explore_events_service.py tests/services/test_explore_data_cleanup.py tests/api/v1/test_customer_explore_ranked.py tests/api/v1/test_customer_explore_events.py tests/api/v1/test_customer_explore_privacy.py tests/workers/test_explore_events_retention.py tests/test_config_explore_flags.py -q --no-cov` (not the full suite; CI runs that), and `tests/migrations/test_explore_b1_events.py` on the scratch Postgres with `-rs`.
- [ ] **Step 4: Opus whole-phase review** of `git diff origin/develop...HEAD`: contract match against F1-F4 and F9; the R1-R29 rulings that apply to B1; privacy gate items; flags default OFF in code; the dedupe index; migration reversibility and single head; and attribution (`git log --format=%B origin/develop..HEAD | grep -i "claude\|co-authored\|generated"` finds nothing). Fix findings, rerun the touched files only.
- [ ] **Step 5: Push and open the PR** to `develop`, never merge: `git push -u origin HEAD:feature/explore-b1-backend` (Tasks 1-9; Task 10 is a docs-only branch). The PR body links the spec, this plan, the SOP, lists the R1-R29 outcomes that apply to B1, states "flags default OFF; prod stores nothing until the owner flips `EXPLORE_EVENTS_ENABLED`", and carries no attribution. Check the head branch name, CI green on the pushed head and attribution before reporting it ready. Tell the lead the PR number.

### Task 10: B1 staging captures and the FE integration guide (Sonnet; runs only after the B1 PR is merged and live on staging)

**Files:**
- Create: `scripts/capture_explore_b1b2.py`, `docs/fe-integration-captures/explore-b1/*.json` (+ `00-index.md`), `docs/fe-integration-guide-explore-b1b2.md`
- Docs-only PR: branch `docs/explore-b1-fe-guide` -> `develop` (no CI-heavy jobs apply to a docs-only change)

See **FE guide + captures** below for what to ask the owner, the guard, the capture list and the guide's required sections. Steps: (1) ask the owner for the inputs listed there and wait; (2) write the script modelled on `scripts/capture_explore_b0.py` (its `record` helper, placeholder rules, `_assert_local_infrastructure` replaced by the staging guard); (3) pass 1 with the events flag OFF, owner flips it ON, pass 2; (4) commit captures; (5) write the B1 sections of the guide, every body pasted verbatim from the captures; (6) open the docs PR; (7) tell the lead the PR number so the chat session swaps mocks for the guide. Any capture that disagrees with F1-F4 is a finding for the lead before anything is edited.

---

## ===== RELEASE CUT LINE: everything above is B1 and can ship alone. Nothing above imports anything below. =====


# PHASE B2 (Tasks 11-18)

Starts after the B1 PR is merged to `develop`: `git fetch origin && git switch -c feature/explore-b2-backend origin/develop`. Dependencies: T11 first; T12 needs T11; T13 needs T12; T14 needs T11 and T12; T15 needs T12; T16 is independent (can start with T11); T17 needs T11-T16; T18 needs T17 merged and live on staging. At most 2 agents: **Agent A** T11, T12, T13, T15; **Agent B** T16, then T14 once T12 lands.

### Task 11: Migration `explore_b2_reactions`, `ChannelPostReaction` model, interactions flag, purge and cleanup extension (Sonnet; the `database-ops-engineer` agent reviews the migration)

**Files:**
- Create: `alembic/versions/explore_b2_reactions.py`, `tests/migrations/test_explore_b2_reactions.py`
- Modify: `app/db/models/explore.py`, `app/db/models/__init__.py`, `app/core/config.py`, `app/services/account_purge_service.py`, `app/services/explore_data_cleanup.py`, `tests/services/test_account_purge_service.py`, `tests/services/test_explore_data_cleanup.py`, `tests/test_config_explore_flags.py`

**Interfaces:**
- Produces `ChannelPostReaction` (`Base, UUIDMixin, TimestampMixin`): `post_id` (`ForeignKey("tenant_channel_posts.id", ondelete="CASCADE")`, NOT NULL), `tenant_id` (`ForeignKey("tenants.id", ondelete="CASCADE")`, NOT NULL), `customer_user_id` (`ForeignKey("customer_users.id", ondelete="CASCADE")`, NOT NULL), `reaction_type` `String(16)` NOT NULL. Constraints and indexes, named: `uq_channel_post_reactions_post_customer UNIQUE (post_id, customer_user_id)`, `ck_channel_post_reactions_type CHECK (reaction_type IN ('upvote','celebrate','love','neutral','downvote'))`, `ix_channel_post_reactions_post_type (post_id, reaction_type)`, `ix_channel_post_reactions_customer_updated (customer_user_id, updated_at)`.
- Produces `Settings.EXPLORE_INTERACTIONS_ENABLED: bool = True` (kill switch, default ON; also add `EXPLORE_INTERACTIONS_ENABLED=true` to `.env.example`).
- Extends `delete_customer_explore_data` to return `{"events": n, "reactions": m}` (the `DELETE /activity` endpoint still calls only `delete_customer_explore_events`, R26).
- Revision `explore_b2_reactions`, `down_revision = "explore_b1_events"`.

- [ ] **Step 1: Write the failing tests.** `test_explore_b2_reactions.py` (same fixtures as Task 1): `test_single_head_and_b2_sits_on_b1`; `test_upgrade_creates_table_constraints_indexes_and_downgrade_removes_them(scratch_db)` (columns, the unique constraint, the CHECK, the two indexes, all three FKs `CASCADE`, up/down/up); `test_upgrade_tolerates_a_table_that_already_exists(scratch_db)`; `test_second_reaction_by_the_same_customer_on_the_same_post_is_rejected(scratch_db)`; `test_check_rejects_an_unknown_reaction_type(scratch_db)`; `test_hard_deleting_a_customer_cascades_reactions(scratch_db)`; `test_deleting_a_post_cascades_reactions(scratch_db)`. In `tests/test_config_explore_flags.py` add the same three tests for `EXPLORE_INTERACTIONS_ENABLED` (default on in code, unset env on, explicit false off). In `test_account_purge_service.py` seed one `ChannelPostReaction` in `_seed_every_tenant_scoped_table` (add `"channel_post_reactions"` to `seeded`) and watch the completeness guard fail. In `test_explore_data_cleanup.py`: `test_cleanup_returns_events_and_reactions_and_spares_other_customers`; **Postgres** `test_hard_deleting_a_customer_cascades_reactions_on_postgres`.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/migrations/test_explore_b2_reactions.py tests/test_config_explore_flags.py tests/services/test_explore_data_cleanup.py tests/services/test_account_purge_service.py -q --no-cov -k "explore or reaction or completeness_guard or flags" -rs` -> FAIL.
- [ ] **Step 3: Implement** model, flag, migration (style of Task 1; the CHECK is created inline and guarded), the explicit `delete(ChannelPostReaction).where(ChannelPostReaction.tenant_id == tenant_id)` in `purge_tenant` placed **before** the `TenantChannelPost` delete (and the docstring list line), and the cleanup extension. Do not add a popularity index yet (`ix_channel_post_reactions_updated_positive`, see Task 14): Task 14's perf re-run decides, and the migration is still unmerged then, so it may be added in this revision.
- [ ] **Step 4: Run to verify pass** (scratch Postgres up, no skips), alembic round trip by hand, `poetry run alembic heads` shows one head.
- [ ] **Step 5: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add alembic/versions/explore_b2_reactions.py app/db/models/explore.py app/db/models/__init__.py app/core/config.py app/services/account_purge_service.py app/services/explore_data_cleanup.py tests/migrations/test_explore_b2_reactions.py tests/test_config_explore_flags.py tests/services/test_account_purge_service.py tests/services/test_explore_data_cleanup.py
git commit -m "feat(explore): channel_post_reactions table, interactions flag (default on), purge and cleanup cover reactions"
```
- [ ] **Step 6: Database review** by the `database-ops-engineer` agent (idempotence, the CHECK, the unique constraint as the upsert target, FK locking on `tenant_channel_posts` and `customer_users`, downgrade lossiness).

### Task 12: Reactions: service, engagement object, endpoints, limiter, flag (Sonnet; **Opus review**: write endpoint = abuse limits + visibility + consent)

**Files:**
- Create: `app/utils/explore_flags.py`, `app/schemas/channel_engagement.py`, `app/services/channel_reaction_service.py`, `tests/services/test_channel_reaction_service.py`, `tests/api/v1/test_channel_reactions.py`
- Modify: `app/api/v1/endpoints/customer_engagement.py`, `app/utils/http_rate_limiter.py` (`explore_reactions_rate_limiter`, `key_prefix="http_explore_reactions"`, 60 per 60 s, one bucket for PUT and DELETE), `docs/RATE_LIMITERS.md`

**Interfaces:**
- `app/utils/explore_flags.py`: `def interactions_enabled() -> bool` (reads `settings.EXPLORE_INTERACTIONS_ENABLED` at call time) and `async def require_interactions_enabled() -> None` (a FastAPI dependency raising `HTTPException(404, "Not Found")` when off). Both reused by Task 15.
- `app/schemas/channel_engagement.py`: `ReactionType = Literal["upvote","celebrate","love","neutral","downvote"]`, `POSITIVE_REACTIONS = ("upvote","celebrate","love")`, `ReactionIn` (`extra="forbid"`, `type: ReactionType`), `EngagementCounts(upvote: int = 0, celebrate: int = 0, love: int = 0)`, `PostEngagement(counts: EngagementCounts, my_reaction: ReactionType | None, share_url: str | None)`.
- `app/services/channel_reaction_service.py`: `class PostNotVisible(Exception)` (not a `ValueError`); `build_share_url(post_id: UUID, *, tenant_listed_and_active: bool) -> str | None` (`None` when `interactions_enabled()` is false, `settings.CUSTOMER_FRONTEND_URL` is unset or `tenant_listed_and_active` is false, else `f"{url.rstrip('/')}/c/{post_id}"`, **never** falling back to `FRONTEND_URL`, R17); `ChannelReactionService(db)` with `set_reaction(customer_id: UUID, post_id: UUID, reaction_type: ReactionType) -> PostEngagement`, `clear_reaction(customer_id: UUID, post_id: UUID) -> PostEngagement`, `engagement_for(customer_id: UUID | None, post_ids: Sequence[UUID]) -> dict[UUID, PostEngagement]` (three queries regardless of the number of posts: positive counts by `(post_id, reaction_type)`, the customer's own reactions, and the posts' tenant listed-and-active flags; `customer_id=None` yields `my_reaction=None`). `set_reaction` checks `is_post_visible` (Task 4) and raises `PostNotVisible`, reads the post's `tenant_id`, then upserts with the dialect's `insert(...).on_conflict_do_update(index_elements=["post_id", "customer_user_id"], set_={"reaction_type": ..., "updated_at": func.now()})` (idempotent, race-free; the dialect is chosen as in Task 6).
- Routes in `customer_engagement.py` (sync): `PUT /channels/{post_id}/reaction` body `ReactionIn`, `DELETE /channels/{post_id}/reaction`, both `dependencies=[Depends(require_interactions_enabled), Depends(explore_reactions_rate_limit)]` in that order (flag first, so a dark route is a plain 404 with no budget spent), response model `PostEngagement`, status 200, `PostNotVisible` -> `404 {"detail": "Channel post not found"}`.

- [ ] **Step 1: Write the failing tests.**
  - Service: `test_one_reaction_per_customer_per_post_and_change_replaces` (row count stays 1; counts move from upvote to love); `test_repeating_the_same_put_changes_nothing`; `test_counts_only_contain_positive_types_with_all_three_keys` (neutral and downvote never appear, zeros present); `test_downvote_is_private` (A downvotes, B upvotes: counts show only B's upvote for everyone; A's `my_reaction` is `downvote`, B's is `upvote`, a third customer's is `null`); `test_neutral_counts_nowhere`; `test_delete_is_idempotent_and_clears_my_reaction`; `test_reaction_row_carries_the_posts_tenant_id`; `test_unlisted_and_unfollowed_tenant_post_is_404_for_reaction` (raises `PostNotVisible`); `test_follower_of_an_unlisted_tenant_can_react`; `test_draft_archived_and_unknown_posts_are_not_visible`; `test_suspended_tenant_post_is_not_visible`; `test_engagement_for_many_posts_uses_three_queries` (SQLAlchemy `before_cursor_execute` counter, 1 and 40 posts); `test_share_url_null_when_customer_url_unset_or_flag_off_or_tenant_not_listed_and_active`; `test_share_url_never_falls_back_to_frontend_url`; `test_put_bumps_updated_at_not_created_at` (backdate both timestamps by an hour on the row first, SQLite's `now()` has one-second resolution; then assert `updated_at` moved and `created_at` did not).
  - API: `test_put_returns_engagement_200_with_exact_keys`; `test_delete_returns_engagement_with_null_my_reaction`; `test_unknown_type_is_422_and_extra_key_is_422`; `test_invisible_post_is_404_with_the_contract_string_never_403`; `test_requires_customer_token`; `test_flag_off_is_404_not_found_even_without_a_token_and_writes_no_row`; `test_sixty_first_request_is_429` (shape and `Retry-After`); `test_put_and_delete_share_one_bucket`; `test_limit_is_per_customer`; `test_other_customers_downvote_never_changes_my_view`; `test_cannot_react_as_another_customer` (id comes from the token only).
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/services/test_channel_reaction_service.py tests/api/v1/test_channel_reactions.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement** to the interfaces.
- [ ] **Step 4: Run to verify pass,** plus `poetry run pytest tests/api/v1/test_customer_engagement.py -q --no-cov`.
- [ ] **Step 5: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/utils/explore_flags.py app/schemas/channel_engagement.py app/services/channel_reaction_service.py app/api/v1/endpoints/customer_engagement.py app/utils/http_rate_limiter.py docs/RATE_LIMITERS.md tests/services/test_channel_reaction_service.py tests/api/v1/test_channel_reactions.py
git commit -m "feat(explore): post reactions (idempotent PUT, private downvote, 60/min, off by flag)"
```
- [ ] **Step 6: Opus review** of this diff: (a) abuse: nonblocking limiter keyed on the JWT customer id, runs after the flag check and auth, shape equals the contract, repeated toggling cannot inflate counts (unique row), no counter-increment path; (b) visibility: a reaction is impossible on any post failing the R4 predicate, the 404 body is identical for "does not exist" and "not visible", `my_reaction` and the downvote are never serialised for anyone else; (c) consent: reactions are explicit actions; deleting is possible; nothing here reads the Personalise switch by design (R10) and nothing logs reaction types per customer; (d) the upsert target and the unique constraint agree. Fix findings first.

### Task 13: `engagement` on the channels feed, post detail and the explore column (Sonnet)

**Files:**
- Modify: `app/schemas/customer_engagement.py` (`CustomerChannelPostSummary.engagement: PostEngagement | None = None`; `CustomerChannelPostDetail` inherits), `app/api/v1/endpoints/customer_engagement.py` (`list_customer_channels`, `get_customer_channel_detail`), `app/services/explore_feed_service.py` (`ranked_channel_posts` attaches it)
- Create: `tests/api/v1/test_customer_channels_engagement.py`
- Update if they pin exact bodies: `tests/api/v1/test_customer_engagement.py`
- Also modify (owner decision 4): `app/services/customer_engagement_service.py::get_customer_post` to apply `is_post_visible` (keep the existing not-found behaviour/message); update any test in `tests/api/v1/test_customer_engagement.py` that relied on the looser rule.

**Interfaces:** Consumes `ChannelReactionService.engagement_for`. Produces the F7 shape on all three surfaces: one `engagement_for` call per response (`customer_id` = the token customer), mapped by post id.

- [ ] **Step 1: Write the failing tests:** `test_channels_list_posts_carry_engagement_for_the_token_customer` (A and B see the same counts and their own `my_reaction`); `test_channel_detail_has_engagement`; `test_explore_column_items_have_engagement`; `test_engagement_is_a_sibling_key_not_inside_meta`; `test_counts_never_contain_neutral_or_downvote_keys`; `test_flag_off_keeps_real_counts_but_null_share_url`; `test_list_engagement_costs_a_fixed_number_of_queries_not_one_per_post` (query counter around the request, 1 vs 30 posts: the difference is zero); `test_followed_unlisted_tenants_post_has_null_share_url`; `test_has_more_cursor_behaviour_unchanged`; `test_detail_of_an_unfollowed_unlisted_tenant_post_is_404_but_a_follower_still_resolves_it` (owner decision 4: detail uses `is_post_visible`; 404 body `{"detail": "Channel post not found"}` as today; the engagement object is present on the 200).
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/api/v1/test_customer_channels_engagement.py tests/api/v1/test_customer_engagement.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement,** then update any existing exact-body assertions in `test_customer_engagement.py` for the new key.
- [ ] **Step 4: Run to verify pass,** fast checks, commit:
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/schemas/customer_engagement.py app/api/v1/endpoints/customer_engagement.py app/services/explore_feed_service.py tests/api/v1/test_customer_channels_engagement.py tests/api/v1/test_customer_engagement.py
git commit -m "feat(explore): engagement object on channel feed, detail and the explore column"
```

### Task 14: Ranking learns reactions: downvote exclusion, quality, reaction affinity, popularity (Sonnet; reviewed in the B2 whole-phase review with the queries as a named focus)

**Files:**
- Modify: `app/services/explore_signals.py`, `app/services/explore_feed_service.py`, `tests/services/golden/explore_ranking/*.json`, `tests/perf/test_explore_ranking_perf.py`
- Create: `tests/services/test_explore_ranking_reactions.py`

**Interfaces:**
- `load_customer_signals` now fills `reacted_positive` with the tenants of posts the customer reacted `upvote`/`celebrate`/`love` to in the last 90 days **only when the customer is personalised** (R10, R13); the affinity set's categories are fetched as before.
- `def load_downvoted_post_ids(db: Session, customer_id: UUID) -> frozenset[UUID]` (always loaded, never gated by the switch, R10).
- `def load_post_quality_inputs(db: Session, post_ids: Sequence[UUID], tenant_ids: Sequence[UUID]) -> tuple[dict[UUID, int], dict[UUID, int]]` (positive reactions per post; follower count per tenant; two grouped queries bounded by the candidate posts).
- `load_popularity` gains the third `UNION` arm (positive reactions updated in the last 7 days; person = `customer_user_id`).
- `ranked_channel_posts` excludes `downvoted` post ids from the candidate set (both variants) and wires `quality_points`.

- [ ] **Step 1: Write the failing tests** (`test_explore_ranking_reactions.py`, plus goldens): `test_downvote_hides_only_that_post_for_that_customer` (another customer still sees it; the same tenant's other posts remain, R11); `test_other_customers_downvote_never_hides_my_post`; `test_downvote_exclusion_survives_personalisation_off` (R10); `test_undo_restores_the_post` (DELETE the reaction, post returns); `test_neutral_has_no_ranking_effect`; `test_reaction_affinity_adds_category_match_only_when_personalised` (same reactions, switch on vs off); `test_quality_moves_order_within_its_cap` (a post with many positives from distinct customers outranks an identical one, by at most 10 points); `test_quality_with_zero_followers_uses_the_floor`; `test_popularity_counts_a_person_once_across_follow_chat_and_reaction`; `test_holdout_also_excludes_downvoted_posts`. Add persona `downvoted_post_hidden` and regenerate the existing goldens (`UPDATE_GOLDEN=1`), reading each diff against intent.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/services/test_explore_ranking_reactions.py tests/services/test_explore_ranking_personas.py tests/services/test_explore_feed_posts.py tests/services/test_explore_feed_service.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement,** then extend the Task 5 seed with about 200,000 reactions, rerun the perf test once on the scratch Postgres (same bounded rule), and read the plan of the popularity union and the quality queries. If the reaction arm scans the table, add the partial index `ix_channel_post_reactions_updated_positive (updated_at) WHERE reaction_type IN ('upvote','celebrate','love')` **in the `explore_b2_reactions` revision** (the popularity query is a global 7-day range across tenants, so a `(tenant_id, updated_at)` index would not serve it) (it is unmerged), extend its migration test, and re-measure. Append both measurements to `docs/sop/evidence/explore_b1_perf.txt` (new heading "after reactions").
- [ ] **Step 4: Run to verify pass** (the four files above and the migration test on Postgres), fast checks, commit:
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/services/explore_signals.py app/services/explore_feed_service.py tests/services tests/perf docs/sop/evidence alembic/versions/explore_b2_reactions.py tests/migrations/test_explore_b2_reactions.py
git commit -m "feat(explore): ranking uses reactions (downvote exclusion, quality, affinity, popularity), perf re-measured"
```

### Task 15: Public permalink `GET /api/v1/public/channels/{post_id}` (Sonnet; **Opus review**: public endpoint = privacy)

**Files:**
- Create: `app/services/channel_permalink_service.py`, `app/api/v1/endpoints/public_channels.py`, `tests/api/v1/test_public_channel_permalink.py`
- Modify: `app/schemas/channel_engagement.py` (`PublicChannelPost`), `app/api/v1/api.py` (import `public_channels`; `api_router.include_router(public_channels.router, prefix="/public", tags=["public-channels"])` next to `public_auditor`), `app/utils/http_rate_limiter.py` (`public_channel_rate_limiter`, `key_prefix="http_public_channel"`, 120 per 60 s per IP), `docs/RATE_LIMITERS.md`

**Interfaces:** `PublicChannelPost(id: UUID, title: str, excerpt: str, cover_image_url: str | None, business_name: str, business_slug: str | None, business_logo_url: str | None, published_at: datetime, counts: EngagementCounts)`. `ChannelPermalinkService(db).get(post_id: UUID) -> PublicChannelPost | None` returns `None` unless the post is `PUBLISHED` with `published_at` set AND its tenant is `is_publicly_listed` AND `ACTIVE`; counts come from `ChannelReactionService.engagement_for(None, [post_id])`. Route (sync handler): dependencies `require_interactions_enabled` first, then a new **async** dependency `async def public_channel_rate_limit(request: Request) -> None` that awaits `enforce_identifier_limit_nonblocking(public_channel_rate_limiter, request.client.host if request.client else "unknown")` (`enforce_identifier_limit_nonblocking` is async, so it must not be called from the sync handler body); `200` sets `Cache-Control: public, max-age=60`; every other outcome is `404 {"detail": "Channel post not found"}` with no cache header.

- [ ] **Step 1: Write the failing tests:** `test_listed_published_post_is_200_with_exact_keys` (the key set equals F6 exactly: no `tenant_id`, no `content`, no `my_reaction`, no `cta_*`); `test_unlisted_tenant_post_is_404`; `test_suspended_tenant_post_is_404`; `test_draft_and_archived_are_404`; `test_unknown_post_is_404_with_the_same_body_as_every_other_miss`; `test_malformed_uuid_is_422`; `test_flag_off_is_404_not_found`; `test_counts_exclude_neutral_and_downvote`; `test_cache_control_only_on_200`; `test_works_without_any_token_and_ignores_one` (a customer token does not add `my_reaction`); `test_one_hundred_twenty_first_request_is_429_per_ip`; `test_excerpt_not_content_is_returned`; `test_unlisting_the_tenant_makes_the_link_404_immediately`.
- [ ] **Step 2: Run to verify failure,** implement, run to verify pass: `poetry run pytest tests/api/v1/test_public_channel_permalink.py -q --no-cov`.
- [ ] **Step 3: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/services/channel_permalink_service.py app/api/v1/endpoints/public_channels.py app/schemas/channel_engagement.py app/api/v1/api.py app/utils/http_rate_limiter.py docs/RATE_LIMITERS.md tests/api/v1/test_public_channel_permalink.py
git commit -m "feat(explore): public channel post permalink for shared links (listed tenants only, off by flag)"
```
- [ ] **Step 4: Opus review** of this diff: the field allow-list (nothing beyond F6 can leak; no `tenant_id`, no content, no per-customer data); the listed AND active AND published rule; one identical 404 for every miss so the endpoint is not an oracle for unlisted posts; the IP limiter key and fail-open behaviour; cache header never on a 404 or an error; counts positive-only; the route cannot be reached with the flag OFF. Fix findings first.

### Task 16: Attribution: `explore_channel_post`, `post_id`/`ranked`/`reason`, and the web chat path that drops them (Sonnet)

**Files:**
- Modify: `app/schemas/explore.py` (`ConversationSource.EXPLORE_CHANNEL_POST = "explore_channel_post"`; `SourceMeta` gains `post_id: str | None`, `ranked: bool | None`, `reason: str | None`, with two `field_validator(..., mode="before")`: `post_id` keeps a UUID-shaped string lower-cased else `None`; `reason` keeps a value in `REASON_ORDER` (import from `app/services/explore_ranking_weights.py`) else `None`), `app/schemas/conversation.py` (`MessageRequest` gains `source: str | None = None` and `source_meta: dict | None = None`), `app/api/v1/endpoints/chat.py` (the new-session branch around line 1281: `source` and `source_meta` come from the request first, then from the `new_session_attribution` context var that WhatsApp sets), `app/api/v1/endpoints/customer_conversations.py` (`send_customer_message`, lines ~214-266, builds a fresh `MessageRequest` and must forward `payload.source` and `payload.source_meta`), `app/utils/attribution.py` (new `parse_source_meta_lenient(raw: object) -> SourceMeta | None`: a `ValidationError` or a non-dict becomes `None`, never raises)
- Update: `tests/api/v1/test_conversation_attribution.py` (the test `test_valid_source_persists` pins the exact `source_meta` dict: add the three new keys as `None`), `tests/unit/test_explore_schemas.py`, `tests/utils/test_attribution.py`
- Create: `tests/api/v1/test_chat_message_attribution.py` and `tests/api/v1/test_customer_message_attribution.py` (model the first on the cheapest existing `POST /api/v1/chat/message` test, such as `tests/api/v1/test_chat_lead_capture.py`, reusing its LLM stubs; it only needs the new `ConversationSession` row)

**Finding F-4 behind this task (High):** the chat app already sends top-level `source` and `source_meta` on its first message (`luran-chat/app/hooks/useChat.ts:376-377`; it posts to `/customer/conversations/message` when signed in and to `/chat/message` otherwise, lines ~207-209), but `MessageRequest` has no such fields (Pydantic ignores them) and both `ConversationSessionCreate(...)` calls in `chat.py` (lines ~1008 and ~1281) omit them; only WhatsApp inbound writes a source (through the `new_session_attribution` context var). So web attribution, including Phase A's `explore_browse`, is dropped today and the "% of conversations from `explore_*`" metric and the B2 acceptance "the post id survives into the conversation" cannot work. This task fixes it for the new-session branch only (a reused session keeps its original source).

- [ ] **Step 1: Write the failing tests:** unit: `explore_channel_post` is a `ConversationSource` and `coerce_source("explore_channel_post")` returns it (length <= 32); `post_id` upper-case uuid is stored lower-case, junk becomes `None`; `reason` accepts each known code and turns `"made_up"` into `None`; `ranked` accepts true/false/null; `SourceMeta.model_dump()` JSON-serialises (a `json.dumps` round trip); `parse_source_meta_lenient` returns `None` for a bad `category_filter`, a list, a string, and a valid dict otherwise. API (`test_chat_message_attribution.py`): `test_new_session_stores_source_and_post_id_from_the_request` (row has `source == "explore_channel_post"` and `source_meta["post_id"]` equal to the string sent, `position`, `ranked`, `reason`); `test_explore_browse_with_ranked_and_reason_is_stored`; `test_unknown_source_is_coerced_to_unknown_and_the_chat_still_starts`; `test_malformed_source_meta_does_not_fail_the_first_message` (bad `category_filter` -> session created, `source_meta` null); `test_no_source_keeps_todays_behaviour`; `test_reused_session_keeps_its_original_source`; `test_whatsapp_context_var_still_wins_when_the_request_has_none`; `test_visitor_bootstrap_accepts_the_new_keys`. Authenticated path (`test_customer_message_attribution.py`): `test_signed_in_new_conversation_stores_explore_channel_post_and_post_id`; `test_signed_in_message_reusing_a_session_inside_the_reuse_window_keeps_its_source`; `test_signed_in_malformed_source_meta_does_not_fail_the_message`.
- [ ] **Step 2: Run to verify failure:** `poetry run pytest tests/unit/test_explore_schemas.py tests/utils/test_attribution.py tests/api/v1/test_conversation_attribution.py tests/api/v1/test_chat_message_attribution.py -q --no-cov` -> FAIL.
- [ ] **Step 3: Implement,** update the pinned dict, run to verify pass, plus `tests/api/v1/test_chat_flow_router.py` untouched-behaviour smoke only if it is fast (otherwise leave it to CI).
- [ ] **Step 4: Fast checks and commit**
```bash
poetry run ruff check app/ && poetry run black --check app/
git add app/schemas/explore.py app/schemas/conversation.py app/api/v1/endpoints/chat.py app/api/v1/endpoints/customer_conversations.py app/utils/attribution.py tests/unit/test_explore_schemas.py tests/utils/test_attribution.py tests/api/v1/test_conversation_attribution.py tests/api/v1/test_chat_message_attribution.py tests/api/v1/test_customer_message_attribution.py
git commit -m "feat(explore): explore_channel_post attribution and accept source/source_meta on the web chat message"
```

### Task 17: B2 close-out: SOPs, checklist, phase review, PR (Sonnet; **Opus** whole-phase review)

**Files:** Create `docs/sop/explore_b2_reactions.md`. Modify `docs/checklist/master-checklist.md`, `docs/sop/explore_b1_ranking_events.md` (reactions-derived terms now live), `docs/RATE_LIMITERS.md` (verify all four B1/B2 limiters are listed).

- [ ] **Step 1: Write the SOP** (same shape as Task 9): what shipped with refs; R-decisions that apply (R4, R10-R20, R29); both flags and the dark-route behaviour; the privacy gate table (reactions cascade, purge, wording owner-pending); F-4 and what it changes for Phase A metrics (web chats now carry a source: the baseline for "% from `explore_*`" starts at deploy, not before); perf evidence after reactions; migration notes; rollback.
- [ ] **Step 2: Checklist and the B1 SOP** updates (tick only verified items).
- [ ] **Step 3: Fast checks and named tests:** lint and format as always, then only the B2 files: `tests/services/test_channel_reaction_service.py tests/services/test_explore_ranking_reactions.py tests/services/test_explore_ranking_personas.py tests/services/test_explore_data_cleanup.py tests/api/v1/test_channel_reactions.py tests/api/v1/test_customer_channels_engagement.py tests/api/v1/test_public_channel_permalink.py tests/api/v1/test_conversation_attribution.py tests/api/v1/test_chat_message_attribution.py tests/api/v1/test_customer_message_attribution.py tests/unit/test_explore_schemas.py tests/utils/test_attribution.py tests/test_config_explore_flags.py` plus `tests/migrations/test_explore_b2_reactions.py` and `tests/services/test_account_purge_service.py -k completeness_guard` on the scratch Postgres with `-rs`. Not the full suite.
- [ ] **Step 4: Opus whole-phase review** of `git diff origin/develop...HEAD`: contract match against F5-F8; the privacy rules (downvote never serialised to anyone else, counts positive-only, permalink allow-list); the ranking queries and the Task 14 perf re-run (a named focus); migration reversibility and single head; both flags default OFF; no AI attribution in any commit. Fix findings and rerun the touched files.
- [ ] **Step 5: Push and open the PR:** `git push -u origin HEAD:feature/explore-b2-backend`, PR to `develop`, never merged. Body: spec, plan, SOPs, R-outcomes, the F-4 note, "flags default OFF". Check head branch name, CI green and attribution before reporting. Tell the lead the PR number.

### Task 18: B2 staging captures and the FE guide sections (Sonnet; after the B2 PR is merged and live on staging)

Extends `scripts/capture_explore_b1b2.py`, writes `docs/fe-integration-captures/explore-b2/*.json` and the B2 sections of `docs/fe-integration-guide-explore-b1b2.md`; docs-only PR `docs/explore-b2-fe-guide`. Same inputs and guard as Task 10 (see below); `EXPLORE_EVENTS_ENABLED` stays ON from Task 10, `EXPLORE_INTERACTIONS_ENABLED` is OFF for the dark-route pass at the start and ON for the rest.

---

# FE guide + captures

**House rule (owner):** every payload, status code and error string in the guide is copied from a real response captured against a running app, never written from schemas or memory. B0 captured on a throwaway local stack; for B1 and B2 the owner asked for **staging**, so the captures need a staging customer the builder does not have.

**What the builder must ask the owner for, exactly (one message, before writing the script). The builder never receives the credential values: it asks the owner to export them as environment variables in the shell the script will run from (or to run the script themselves), and it never sees, pastes or logs them:**

1. **The staging API base URL**, and the owner's confirmation that it is staging (the script refuses any host that is not confirmed).
2. **Two staging customer logins, three if possible** (email + password each): active, email verified, **test accounts, not real people**. Customer A is the main actor, B gives distinct-customer counts and cross-customer visibility checks, C (optional) is for the holdout. The owner exports them as `CAPTURE_CUSTOMER_A_EMAIL`, `CAPTURE_CUSTOMER_A_PASSWORD` (and B and C likewise), in the shell the script runs from or in a gitignored file outside the repository; never in a file in the repo, a capture, a ledger or chat.
3. **A staging tenant admin login on a publicly listed, ACTIVE tenant with a `public_slug`** (the script publishes a few `[capture]` channel posts through the tenant channels API and archives them at the end), **and one tenant admin login on an unlisted tenant** (for the 404 captures). If the owner prefers not to share admin logins: ask them to pre-create at least four published posts across at least three listed staging tenants with different categories and locations, one published post on an unlisted tenant, and to send the post ids.
4. **The flag schedule, per phase.** Task 10 (B1) pass 1 runs with `EXPLORE_EVENTS_ENABLED` at its default OFF (captures the dark behaviour: events `204` that stores nothing); then the owner (or devops) sets `EXPLORE_EVENTS_ENABLED=true` on **staging only**, restarts the API, and tells the builder; pass 2 runs ON. Task 18 (B2) repeats it for `EXPLORE_INTERACTIONS_ENABLED` (reactions and permalink `404 {"detail": "Not Found"}` and `share_url: null` while OFF, real behaviour once ON). Prod stays OFF. The builder never edits `.env.*.enc`.
5. **Confirmation that `CUSTOMER_FRONTEND_URL` is set on staging to the staging chat host** (a yes or no, not the value), otherwise every `share_url` capture is `null`.
6. **Acknowledgement that the run writes rows to the staging database** (events, reactions, `[capture]` posts). The script cleans up after itself: reactions removed by `DELETE`, events by `DELETE /customer/explore/activity`, posts archived. Optional but valuable: a read-only `SELECT count(*) FROM explore_events WHERE customer_user_id = '<A id>'` before and after the "writes nothing when off" steps, run by the owner or devops; without it that claim is marked **not verified live** in the guide.

**The staging guard** (`scripts/capture_explore_b1b2.py`, replacing B0's `_assert_local_infrastructure`): abort before any request unless the `CAPTURE_API` host has a label, splitting the host on both `.` and `-` (so `staging-api.luranai.com` qualifies), in `{staging, stage, dev, test, qa, sandbox, preview}` **and** `CAPTURE_CONFIRM_HOST` equals that host exactly; refuse any other host (production included). Bearer tokens are written as `<jwt-placeholder>`, customer emails as `customer-a@example.com`, passwords never written, real tenant names and ids replaced by placeholders where they identify a real business.

**Capture list, B1 (`explore-b1/`):** businesses default, `q`, `category`, `page=2`, a page past the end, bad `category` 422, `page_size=51` 422, no token 401, a customer with personalisation off (same shape), the holdout shape if a captured account is in the holdout (compute it offline with `ranking_variant_for(<customer id>)` once logged in; if none of the accounts is, mark it **not verified live**); channel-posts default, `limit=2`, `limit=13` 422, empty column (a customer who cannot see any post, if one exists, else mark unverified); events: pass 1 `204` (flags OFF), pass 2 valid batch `204`, each 422 message, 51 events 422, unknown type 422, the 429 after 30 requests; `DELETE /customer/explore/activity` `204` twice and its 429; the personalisation off then on round trip; timed calls (20 each) for an informational staging latency line (not a p95 claim).
**B2 (`explore-b2/`):** dark routes (`EXPLORE_INTERACTIONS_ENABLED` OFF) for reaction PUT, DELETE and the permalink; reaction PUT for each of the five types; replace; PUT twice; DELETE twice; 404 for an unknown post, an unlisted-tenant post and an archived post; 422 unknown type and extra key; the 429 after 60; the engagement object on `GET /customer/channels`, on the detail and on `explore/channel-posts`; the privacy proof (A downvotes, B upvotes: A's and B's views of the same post, and the post gone from A's column and still in B's; Undo restores it); the permalink 200 for a listed post and 404 for the unlisted tenant's post and for the archived post; a web chat start with `source: "explore_channel_post"` and `source_meta` through `POST /api/v1/chat/message`, (once as a guest through `POST /api/v1/chat/message` if a guest path is available, and as customer A through `POST /api/v1/customer/conversations/message`, the path the Explore Message flow uses), then the stored value read back through whichever existing endpoint exposes `source` (`ConversationSessionResponse.source`); if none exposes `source_meta`, mark the `post_id` survival **not verified live** (unit-tested only).

**What cannot be exercised live (mark each in the guide, name why):** the 90-day retention delete and its cron firing (verify on staging the day after deploy by reading the worker log for the job's line, owner or lead); events or reactions actually deleted on customer account deletion (no customer deletion path exists, R5; covered by Postgres tests); the Redis fail-open path; the native share sheet and link previews (chat app); production CDN behaviour of the permalink's `Cache-Control`; staging hardware latency versus production.

**Guide required sections (`docs/fe-integration-guide-explore-b1b2.md`, the structure of `docs/fe-integration-guide-explore-b0.md`):** (1) what B1 and B2 are in the FE's terms and what is dark behind which flag; (2) every endpoint F1-F8 with the captured request and response, auth, status codes; (3) every error shape with exact strings; (4) **field-nesting traps**: `engagement` is a sibling of the post fields and is inside neither `meta` nor the F5 response wrapper (F5 returns the object itself); `counts` has three keys always; `my_reaction` can be `downvote` for its owner only; `reasons` is a list that may be empty; ranked items reuse the directory type plus two fields; `ranking_variant` is on responses and not trusted on events; `share_url` can be `null`; `post_id` in `source_meta` is a string; (5) **state and polling guidance**: ranked responses are cacheable 60 s privately so reaction counts on the column can lag a minute, apply the PUT response to local state; events are fire-and-forget batches (flush on a timer and on page hide), drop on failure, never queue; stop sending when the Personalise switch is off (the server also ignores); (6) **UX consequences the FE must surface as instructions**: a downvote must collapse the card with Undo and the server hides it from that customer's column only (the "less like this" promise is only partly kept until B3, R11); never show neutral or downvote counts; hide Share when `share_url` is `null`; hide Message when `business_slug` is `null`; the permalink works logged-out; "Clear my Explore activity" deletes events not reactions (say so in the copy); turning Personalise off does not delete past events (offer Clear); a 429 copy per limiter; (7) a **verification table**: each behaviour verified-live (capture number) or not (why).

---

# Release plan

**Order (the owner's rule, one production promotion):**

1. **B1 PR** (Tasks 1-9) -> `develop` after the owner says "merge #N" -> CI green on the merged head -> staging CD runs: **read the CD log**, not just its status: both migrations' predecessors applied, `explore_b1_events` applied (`alembic heads` single head on staging), the worker restarted and logged the registered jobs (look for `purge_old_explore_events` in the job list the worker prints at boot, `worker.function_names()`), the API healthy. Both flags are ON by default (owner decision 7).
2. **Task 10 (B1 captures + guide)** against staging: pass 1 with `EXPLORE_EVENTS_ENABLED` OFF, owner flips staging `EXPLORE_EVENTS_ENABLED=true` + restart, pass 2 ON. Guide PR merged. The chat session builds B1 against the guide (it can start earlier against the Frozen contract).
3. **B2 PR** (Tasks 11-17) the same way: merge, staging CD log read (`explore_b2_reactions` applied, one head), owner flips staging `EXPLORE_INTERACTIONS_ENABLED=true` + restart, **Task 18** captures and guide.
4. **Frontends** (chat build flags `NEXT_PUBLIC_EXPLORE_B`, `NEXT_PUBLIC_EXPLORE_B_INTERACTIONS`) deployed to staging; **owner tests on staging**: new customer in Lagos sees a sensible two-sided page; follow a business and watch it rank up; react, change, remove; downvote and Undo; share a link and open it logged-out; Personalise off then confirm (via the builder's SQL count, if the owner wants proof) no new events; Clear my Explore activity; message a business from a post and confirm the chat's source is `explore_channel_post`.
5. **ONE production promotion** `develop` -> `main` carrying B1 and B2 (if B2 has slipped, the same single promotion carries B1 alone and B2 gets its own later promotion; nothing in B1 depends on B2) with **both flags OFF (unset)** and both front-end flags off: verify health, `alembic heads` single head on prod, the worker's boot job list contains the retention job, `GET /api/v1/customer/explore/businesses` answers `200` for a real customer, `POST /events` answers `204`, and (by the owner or devops) `SELECT count(*) FROM explore_events` is `0` and `channel_post_reactions` is `0`.
6. **Enabling in production** is separate and gated: only after the owner confirms the **privacy wording is published** and the purge/cascade work has been accepted (gate), the owner sets `EXPLORE_EVENTS_ENABLED=true` (restart), then turns on `NEXT_PUBLIC_EXPLORE_B`. Reactions and the permalink later the same way with `EXPLORE_INTERACTIONS_ENABLED` and `NEXT_PUBLIC_EXPLORE_B_INTERACTIONS`. Attribution (Task 16) is live from the promotion, not gated (it only stores a source string).

**Rollback ladder (cheapest first):** (1) chat build flags off: the chat falls back to Phase A `/public/businesses` and `/customer/channels`, no backend change; (2) set the backend flag(s) false and restart: events stop being stored, reactions and the permalink go dark (`404`), `share_url` becomes `null`; **all rows stay** and Clear, retention and purge keep working; (3) revert the code: safe on its own, the two tables are additive and unused by old code; (4) `alembic downgrade` drops `channel_post_reactions` and `explore_events` and **destroys every reaction and event**: only if a migration is itself faulty, after a `pg_dump` of the two tables. If the owner hits a privacy concern: flip both flags off, then decide with the owner whether to truncate `explore_events` (a manual, owner-approved step; the Clear endpoint and retention already cover normal cases).

**Gates (all must hold before step 6):** G1 privacy wording published (owner arranges); G2 the purge-completeness guard and both cascade tests green on `develop`; G3 the owner's staging test passed; G4 owner decisions 1 and 2 below answered.

---

# Opus review placement, models and parallelism

| Review | Where | Who | Why |
|---|---|---|---|
| Migration review | T1, T11 | `database-ops-engineer` agent (Sonnet) | spec section 7, additive and reversible |
| Ranking queries = performance | T5 (diff of T3-T5); T14 re-measure inside the B2 phase review | Opus | p95 < 150 ms is a PRD criterion |
| Events + clear-my-activity = abuse limits, visibility, consent | T7 (diff of T6-T7) | Opus | authenticated write path that stores customer activity |
| Reactions = abuse limits, visibility, consent | T12 | Opus | authenticated write path, private downvote |
| Public permalink = privacy | T15 | Opus | unauthenticated read of tenant data |
| Whole-phase review | T9 (B1 PR), T17 (B2 PR) | Opus | one per PR/phase (the spec's "one Opus review per phase") |
| Money paths | none | | no money in this plan |

Sonnet implements every task and runs the per-task checks. No agent runs the full suite. At most two agents at once; short hand-backs (about 15 lines plus a ledger pointer).

---

# Checklist items (for `docs/checklist/master-checklist.md`)

B1: [ ] T1 migration `explore_b1_events` + model + flags (default OFF) + tenant purge; [ ] T2 weights file + pure ranking + persona goldens; [ ] T3 ranked businesses; [ ] T4 visibility predicate + ranked posts; [ ] T5 perf evidence (p95 < 150 ms) + Opus; [ ] T6 events endpoint; [ ] T7 Clear-my-activity + cleanup + switch honoured + Opus; [ ] T8 90-day retention job registered; [ ] T9 SOP + checklist + Opus phase review + PR; [ ] T10 staging captures + FE guide (B1).
B2: [ ] T11 migration `explore_b2_reactions` + model + flag + purge/cleanup; [ ] T12 reactions + Opus; [ ] T13 `engagement` on feed/detail/column; [ ] T14 ranking learns reactions + perf re-measure; [ ] T15 public permalink + Opus; [ ] T16 attribution + web chat path fix (F-4); [ ] T17 SOP + checklist + Opus phase review + PR; [ ] T18 staging captures + FE guide (B2).
Deferred: [ ] owner: privacy wording (gate G1); [ ] owner decisions 1-6 below; [ ] customer account deletion project (R5); [ ] B3 (`interaction`, `seen_penalty`, tenant stats, `quality` from impressions); [ ] `tenant_popularity_daily` only if the R28 fallback is not enough; [ ] ranked-endpoint p95 monitoring in production; [ ] partitioning `explore_events` if volume is 10x; [ ] F-1 detail visibility; [ ] F-2 `ACTIVE` filter on `personal-businesses` and the public profile.

# Owner decisions (ANSWERED 2026-11-12, final)

1. **Privacy gate:** met by FK cascade + tenant purge + `DELETE /customer/explore/activity` + published privacy wording (drafted in the B1 SOP for the owner to publish). Customer self-deletion comes later with account consolidation.
2. **Tenant-level downvote penalty:** stays in B3. In B2 a downvote hides only that post for that customer (R11).
3. **Unlisted tenants:** EXCLUDED from the ranked list (R3).
4. **`GET /customer/channels/{post_id}`:** tightened to the shared visibility rule; followers keep access (F-1 fixed in Task 13).
5. **Clear my Explore activity:** deletes events ONLY, not reactions; the response and the wording say so (F4 returns `200` with a JSON body).
6. **F-4 web-chat attribution:** fixed (Task 16). The deploy date is a baseline break for the Phase A source metrics; the SOP records it.
7. **Flags:** NOT dark. Both kill-switch flags default ON in code and env templates; setting one false and restarting disables it.
8. (Dependency) the privacy wording publication and any later flag changes are the owner's.

# Open risks

1. Ranking weights are untuned first drafts (spec says disposable); persona tests assert behaviours with margins so retuning is a reviewed one-line change plus regenerated goldens.
2. The live popularity union may not meet 150 ms on production hardware; Task 5 measures on a laptop. The R28 cache is the first fallback; a snapshot table is a lead and owner decision.
3. Redis down: every limiter fails open (`RATE_LIMIT_FAIL_OPEN`), so the 30, 60, 5 and 120 bounds are best-effort during an outage.
4. The Alembic head can move before the builder starts; the single-head tests catch it and the fix is one `down_revision` line.
5. The migration tests skip without Postgres, so a local run without the scratch container would look green (the `db_session` tests error instead). CI has Postgres.
6. Settings are read at process start: a flag flip without a restart does nothing.
7. Multi-account gaming of popularity is accepted (spec 5.5); counts are distinct customers per account only.
8. `counts` on the public permalink are an unauthenticated read of engagement totals for listed tenants' posts; accepted by the owner's permalink ruling, rate limited per IP.

# Self-review

- **Spec coverage:** D1-D13 as they touch the backend: D2 and D9 (Tasks 2-4, 14), D3/D4 (12, 13, 14), D5 (15), D7 (R14, Task 2), D9 variant/holdout (R22, Tasks 2-4), D10 (1, 11), D11 (6, 7), D12 (untouched endpoint, F9); 5.2 formulas (Task 2 + R12-R15); 5.4 interactions (12, 13, 15, 16); 5.5 privacy and abuse (1, 6, 7, 8, 11, 12, 15; limits R19); 5.6 metrics (SOP appendix, Task 9); 6.4-6.6 contracts (F1-F8); 7 migrations (1, 11); 9 edge cases (post unpublished -> 404 and dropped, personalisation off, only 1-2 posts, tenant no slug, double tap, tenant pinned a year ago via the 7-day pin rule); 10 testing (persona goldens, per-term units, validation, reactions, events, API paths, migrations, EXPLAIN p95). PRD 5B.8 B1 and B2 lists: every bullet maps to a named test or a release step; the "privacy wording published" bullet is gate G1.
- **Type consistency:** `CustomerSignals`, `TenantRow`, `BusinessScore`, `score_business`, `order_businesses`, `default_order`, `reasons_for`, `ranking_variant_for`, `visible_posts_select`, `is_post_visible`, `ExploreFeedService.ranked_businesses/ranked_channel_posts`, `ExploreEventsService.record`, `delete_customer_explore_events/delete_customer_explore_data`, `ChannelReactionService.set_reaction/clear_reaction/engagement_for`, `build_share_url`, `PostEngagement`, `PublicChannelPost`, `require_interactions_enabled`, `parse_source_meta_lenient` are named identically wherever used.
- **Proportion:** code appears only as signatures, test names with assertions and exact strings; bodies are left to the builder.
- **Verified paths (2026-11-12, `origin/develop` `0ad4021`):** `app/workers/document_processor.py` (`WorkerSettings`, `functions`, `cron_jobs`), `app/workers/attachment_retention.py`, `app/services/account_purge_service.py::purge_tenant`, `tests/services/test_account_purge_service.py::_seed_every_tenant_scoped_table` and `test_purge_tenant_completeness_guard_zero_pii_bearing_rows_survive`, `app/utils/http_rate_limiter.py::enforce_identifier_limit_nonblocking`, `app/api/deps.py::get_current_customer`, `app/services/visitor_service.py::list_public_businesses`, `app/schemas/visitor.py::PublicBusinessDirectoryItem`, `app/schemas/customer_engagement.py`, `app/services/customer_engagement_service.py::get_customer_post`, `app/db/models/review.py::SessionRating` (no customer column), `app/db/models/conversation.py` (`customer_user_id` `SET NULL`, index `ix_conversation_sessions_customer`), `app/schemas/explore.py::SourceMeta`, `app/utils/attribution.py`, `app/schemas/conversation.py::MessageRequest`, `app/api/v1/endpoints/chat.py` (the two `ConversationSessionCreate` calls), `app/core/config.py` (`CUSTOMER_FRONTEND_URL`, `ATTACHMENT_RETENTION_ENABLED`), `scripts/capture_explore_b0.py`.

# Execution handoff

The builder reads this plan and the spec, starts at Task 1 and Task 2 in parallel (at most two agents), and never merges. The lead owns the merge queue, relays the owner's decisions above, and starts the chat plan against the Frozen contract.
