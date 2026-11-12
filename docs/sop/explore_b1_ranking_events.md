# SOP: Explore Phase B1, ranking, consented events and privacy controls (backend) (2026-11-12)

## What shipped

The backend now serves a per-customer **ranked "More businesses" list** and a **ranked, capped "Channel posts" column** (reason chips, deterministic daily jitter, a 10% `default` holdout), records **consented Explore events**, honours the **Personalise Explore switch**, lets a customer **clear their Explore activity**, and deletes events automatically after **90 days**. Contract version `explore-b1b2-v1` (B2 reactions, engagement, the public permalink and attribution are a separate PR and a separate SOP). B0's contract `explore-b0-v2` is unchanged.

**The flag is ON by default (owner decision 7). B1 is NOT shipped dark.** `EXPLORE_EVENTS_ENABLED` defaults to `True`: once this code is deployed to production, it stores events of every customer whose Personalise switch is on (the default for every customer) from the moment of deploy. See "Privacy gate".

| Item | Reference |
|---|---|
| PR (`feature/explore-b1-backend` to `develop`) | PR #236 (https://github.com/innocent98/luranai-api/pull/236). Never merged by the builder; the owner says "merge #N" |
| Plan (binding, rulings R1-R29, owner decisions 1-7) | `docs/superpowers/plans/2026-11-12-explore-b1b2-backend.md` |
| Spec | `luran-chat` `docs/superpowers/specs/2026-11-09-explore-phase-b-design.md` (sections 5.2, 5.4-5.6, 6.4-6.6, 7) |
| FE contract | `docs/fe-integration-guide-explore-b1b2.md` (local captures; the owner skipped the staging capture runs) |
| Perf evidence | `docs/sop/evidence/explore_b1_perf.txt` |
| Build ledger and per-task reports | `.superpowers/sdd/2026-11-12-explore-b1b2-backend/` |

| Task | Commit(s) |
|---|---|
| Plan, owner-decision amendment | `d167bd81`, `af06a8e3`, `b6e3eefe` |
| 1 Migration `explore_b1_events`, model, flag, tenant purge | `55edf4d1` |
| 2 Weights file, pure ranking module, persona goldens | `cf999750` |
| 8 90-day retention job | `365319d8` |
| 3 Ranked More businesses | `09e63e3d` |
| 4 Visibility predicate and ranked posts | `c661fe43` |
| 6 Events endpoint | `d24d2fba`, fix round `1cde2eef`, F3 message `43e045e0` |
| 7 Clear-my-activity, customer cleanup function | `efd7a2c4` |
| 5 Perf evidence, then optimisation | `ad43bb1d`, `11185ee0`, `b375ba21`, review fix `f45aa01b` (visibility re-check after the candidate cache) |
| Review cleanups | `42ae93a6` |
| 9 SOP, checklist, metrics SQL | `1f578aee` |
| Review fix round (holdout posts limited in SQL, ratings semi-join, retention backlog warning, safer perf harness; `.env.example` flag) | `3d01893e`, `f1467766` |
| Local captures and draft FE guide | `51b3130c` |

## Why

Explore Phase B turns the logged-in Explore page into a place customers return to. B0 shipped the location data; B1 uses it. Ranking needs the customer's relationships (follows, chats, ratings), location and popularity; measuring whether it works needs events. Events are customer activity, so they ship with the controls a customer needs over them (switch, clear, 90-day expiry) and with deletion paths.

## Owner decisions (answered 2026-11-12) and what they changed

| # | Decision | What it changed versus the original spec/plan |
|---|---|---|
| 1 | **Privacy gate** = FK cascade + tenant purge + `DELETE /customer/explore/activity` + published privacy wording. Customer self-deletion comes later with account consolidation | The original gate demanded that "account deletion cascades"; no customer deletion exists (R5). The gate is now met by the four items; this SOP drafts the wording |
| 2 | **Tenant-level downvote penalty stays in B3** | B2 only: a downvote hides that one post for that customer. `interaction` and `seen_penalty` are not in the weights file (no dead constants) |
| 3 | **Unlisted tenants are EXCLUDED** from the ranked list | R3 stands: ranked businesses = listed AND `ACTIVE` AND slug present. Unlisted tenants stay in the public directory and search |
| 4 | `GET /customer/channels/{post_id}` tightened to the shared visibility rule (followers keep access) | B2 Task 13; no B1 code touches it |
| 5 | **Clear my activity deletes events ONLY, not reactions; the response says so** | F4 is `200` with a JSON body, **not `204`**: `{"deleted": {"events": n}, "reactions_deleted": false, "message": "..."}`. The FE must surface the "reactions are removed from the post itself" copy |
| 6 | Web-chat attribution drop is fixed (Task 16, B2) | Not in B1 (see Follow-ups) |
| 7 | **Flags default ON, not dark** | Original plan: both flags default OFF and prod stores nothing until the owner flips them. Now: `EXPLORE_EVENTS_ENABLED: bool = True` in `app/core/config.py` and in `.env.example`; each flag stays a **kill switch** |

### Flag semantics (kill switch)

To disable event storage: set `EXPLORE_EVENTS_ENABLED=false` in the environment **and restart the API** (settings are read at process start; a flip without a restart does nothing). The builder never edits `.env.*.enc`; the owner or devops does, and must confirm no encrypted env currently sets it to false.

| Path | Gated by `EXPLORE_EVENTS_ENABLED`? |
|---|---|
| `POST /customer/explore/events` | **Yes.** While false it answers `204` and stores nothing (`ExploreEventsService.record` returns 0 first) |
| `GET /customer/explore/businesses`, `GET /customer/explore/channel-posts` | **No.** They read existing data and store nothing |
| `DELETE /customer/explore/activity` | **No.** Erasing must work with collection off |
| 90-day retention job `purge_old_explore_events` | **No.** Rows written while the flag was on must still age out after it is turned off |
| Tenant purge delete, `delete_customer_explore_data`, FK cascade | **No** |
| Personalise switch (`PUT /customer/explore/preferences`) | **No** (separate, per-customer) |

`EXPLORE_INTERACTIONS_ENABLED` (reactions, permalink) is B2 and does not exist in this PR; see `docs/sop/explore_b2_reactions.md` (it defaults ON as well).

## Privacy gate (status, line by line)

| Item | Status | Where |
|---|---|---|
| FK `explore_events.customer_user_id` `ON DELETE CASCADE` (also `tenant_id`, `post_id`) | **Done**, proven by a Postgres test that hard-deletes a `CustomerUser` and sees its events go | `alembic/versions/explore_b1_events.py`, `app/db/models/explore.py`, `tests/migrations/test_explore_b1_events.py`, `tests/services/test_explore_data_cleanup.py` |
| `delete_customer_explore_data(db, customer_user_id)`: **the one call any customer purge must make** (returns `{"events": n}`; today events only, B2 adds reactions) | **Done** | `app/services/explore_data_cleanup.py` |
| Tenant purge deletes the tenant's events explicitly, plus the purge-completeness guard test seeds `explore_events` | **Done** (the tenant row is kept as a shell, so FK cascades never fire; an explicit delete is required) | `app/services/account_purge_service.py` (`purge_tenant`), `tests/services/test_account_purge_service.py` |
| `DELETE /api/v1/customer/explore/activity` (events only; `200`; 5 per minute; never flag-gated) | **Done** | `app/api/v1/endpoints/customer_explore.py`, `tests/api/v1/test_customer_explore_privacy.py` |
| 90-day retention job, daily 04:05 UTC, **not** flag-gated | **Done** (registered in both `functions` and `cron_jobs`; a test asserts it) | `app/workers/explore_events_retention.py`, `app/workers/document_processor.py` |
| Personalise Explore switch honoured: switch off means **nothing is stored** (read from the customer row on every batch) | **Done** | `app/services/explore_events_service.py` |
| Customer self-deletion itself | **Does not exist** (owner decision 1: later, with account consolidation). `AccountPurgeService` handles users and tenants only | n/a |
| Published privacy wording | **OWNER-PENDING** (gate G1). A draft is below | n/a |

**Because the flag defaults ON: once this is deployed to production it stores events for every customer whose Personalise switch is on, from deploy. The privacy wording is the owner's to publish at or before the production promotion (gate G1).** The chat app's own build flag (`NEXT_PUBLIC_EXPLORE_B`) decides whether the front end sends events at all; if the chat flag stays off, no events arrive. If the backend is promoted before the wording is published and the owner wants zero collection until then, set `EXPLORE_EVENTS_ENABLED=false` in the production env and restart before promoting.

### DRAFT privacy-policy wording (for the owner; legal review before publishing)

> **DRAFT for the owner: legal review before publishing.** *(B2 update 2026-11-12: this draft is superseded by the extended version in `docs/sop/explore_b2_reactions.md`, which adds what is stored for reactions, who sees counts, that a downvote is private, and how to remove a reaction. Publish the B2 version if reactions ship with B1.)*
>
> **Explore activity.** When you use Explore on Luran, we record which businesses and posts you see and which ones you tap, share, hide, or choose "Message" on. Each record has the time and the business or post it relates to. We use this to order Explore so you see businesses and posts more relevant to you, and to measure which parts of Explore work. We do not record your precise location, and we do not record the contents of your chats.
>
> **Your control.** Turn off **Personalise Explore** and we stop recording your Explore activity. Choose **Clear my Explore activity** and we delete the history we hold. Clearing your activity does not remove your reactions to posts (reactions will be available in a later update): remove a reaction from the post itself. If you downvote a post, that downvote is private and is never shown to anyone else, including the business.
>
> **How long we keep it.** Explore activity is deleted automatically after 90 days. It is also deleted if the business or your account is deleted.

## How (decisions and tradeoffs)

| Area | Decision | Why / tradeoff |
|---|---|---|
| **Ranking shape (spec 5.2)** | Pure Python scoring over narrow SQL reads. `app/services/explore_ranking.py` is pure (no DB; persona tests need none); `explore_signals.py` loads the customer's signals and a global popularity map; `explore_feed_service.py` combines and pages. All numbers live in **one weights file** `app/services/explore_ranking_weights.py` (untuned first drafts; retuning is a reviewed one-line change plus regenerated goldens) | persona tests assert behaviours with margins plus golden files |
| **Business score terms** | `following` 30, `chatted_recently` 15 (relationship capped at 40), `good_experience` +10 / bad -15 (mean rating of the customer's sessions with the tenant, 180 days), `category_affinity` up to 20 (R13), location (R14: city +20, region +14, nationwide +8, worldwide +4, elsewhere -8, no customer place -> 0), `popular_now` up to 10, `new` 5 (30 days), `featured` 6, jitter amplitude 3 | location is a boost, never a filter |
| **Determinism (R22)** | Holdout, jitter and paging use `hashlib` (blake2b), never Python `hash()`. Jitter uses the UTC day, so it reshuffles daily but not per request or per deploy | `hash()` is randomised per process and would re-roll the holdout on each deploy; a test runs two subprocesses with different `PYTHONHASHSEED` |
| **Holdout (R16)** | 10% of customers (by customer id) get `ranking_variant: default` (Phase A order restricted to the same eligible set). Same layout, same `reasons`; only the order differs. Independent of the Personalise switch | enables a fair v1-vs-default comparison |
| **Ranked businesses (R3)** | Listed AND `ACTIVE` AND slug present only. `q` search has the directory's semantics (R24). Response adds `page`, `page_size` (R16) | unlisted tenants carry no category or location, so ranking them is meaningless. Alternative rejected: an unranked tail of unlisted tenants |
| **Ranked posts (R15)** | Eligibility is identical in both variants; `published_at` within 30 days; at most 2 posts per tenant in the whole returned list (`limit` 1..12, default 6); pin boost only for 7 days. One shared SQL predicate `app/services/channel_post_visibility.py` (published, tenant `ACTIVE`, tenant listed OR customer follows it). `quality` is 0 in B1 (reactions arrive in B2; **the reactions-derived terms are now live on the B2 branch**: own-downvote exclusion, `quality`, reaction affinity (personalised only) and the popularity reaction arm, see `docs/sop/explore_b2_reactions.md`) | the predicate is reused by the events service so a client cannot record events on posts it may not see |
| **Events write path (R7-R9)** | The server clock and server-computed variant are authoritative: client `occurred_at` and `ranking_variant` are shape-validated but never stored. Unknown or invisible subjects are **dropped silently**; the request is still `204` so the client cannot tell stored from dropped, and no existence is leaked. Impressions are deduped per (customer, subject type, subject, surface, UTC hour) by a partial unique index and `ON CONFLICT DO NOTHING`; taps and other events are unrestricted | in-request identical events collapse to one (caps tap/hide/share spam); a seventh F3 validation message `page subjects only support visit events` was added (matrix gap found by the builder, accepted by the lead, F3 amended in `43e045e0`) |
| **Personalise off (R10)** | No event is written. Follows, chats, location and popularity still rank (they are explicit actions or global) | one-line change if the owner wants otherwise |
| **Clear activity (R26, decision 5)** | Deletes events only; `200` with `Cache-Control: no-store` and the body above; idempotent (`events: 0` when none) | reactions have their own removal on the post (B2) |
| **Retention (R1, R27)** | `app/workers/explore_events_retention.py::purge_old_explore_events`, daily 04:05 UTC (the 03:15-03:50 slots are taken), batches of 5,000 rows, at most 40 batches per run (200,000 rows a day), one commit per batch, logs counts only | lives in `app/workers/` because the spec's `app/jobs/` does not exist. A backlog above 200,000 old rows clears over several days |
| **Rate limits (R19)** | Non-blocking `enforce_identifier_limit_nonblocking` (see table below) | B0's review found the shared blocking limiter sleeps and holds a DB connection |
| **Caches (perf)** | 60 s process-local cache for the popularity map and for the customer-independent candidate list (real clock only, never for free-text `q`). Visibility is re-checked after the candidate cache (`f45aa01b`) so a suspended or de-listed tenant never appears for up to a minute | each API process has its own cache; a deploy clears it |

### Rate limits

| Endpoint | Limit | Key prefix | Notes |
|---|---|---|---|
| `POST /customer/explore/events` | **30 requests / 60 s / customer**, **max 50 events per request** (51 is a `422`) | `http_explore_events` | auth first (401 spends nothing); 422s still count |
| `DELETE /customer/explore/activity` | **5 / 60 s / customer** | `http_explore_activity` | never flag-gated |
| `PUT /customer/explore/preferences` (B0) | 10 / 60 s / customer | `http_explore_location` | unchanged |

`429` body is `{"detail": {"error": "Rate limit exceeded", "limit": n, "window_seconds": 60, "retry_after_seconds": 60}}` with `Retry-After: 60`. All limiters fail open if Redis is down (`RATE_LIMIT_FAIL_OPEN`). Documented in `docs/RATE_LIMITERS.md` (Customer Explore).

### Accepted risks

- **No per-customer daily event cap.** 30 requests/min x 50 events is up to about 2 million rows per account per day if a client abuses it; in-request collapse only (identical events inside one request), not across requests. 90-day retention bounds storage; the outlier query (Appendix, Q5) is the detection. Cost if wrong: one account skews tap counts. Add a Redis daily counter or anomaly job later.
- **Redis fail-open limiter:** during a Redis outage the 30/5/10 bounds are best-effort.
- **Consent-check TOCTOU:** the switch is read once per batch; a switch flipped off during an in-flight request can still store that one batch.
- **Multi-account gaming of popularity** (spec 5.5): popularity counts distinct authenticated customers per account; not mitigated.
- A client `ranking_variant` longer than 16 characters is a `422` (harmless).

## What's involved

| Path | Change |
|---|---|
| `alembic/versions/explore_b1_events.py` | the migration (new table `explore_events`, six indexes, idempotent, reversible) |
| `app/db/models/explore.py`, `app/db/models/__init__.py` | `ExploreEvent` |
| `app/core/config.py`, `.env.example` | `EXPLORE_EVENTS_ENABLED: bool = True` (the only config added; no new dependency, nothing secret) |
| `app/services/explore_ranking_weights.py`, `app/services/explore_ranking.py` | weights; pure scoring, ordering, reasons, `ranking_variant_for`, post selection with diversity |
| `app/services/explore_signals.py` | per-customer signals loader, popularity query and 60 s cache |
| `app/services/explore_feed_service.py`, `app/schemas/explore_feed.py` | `ExploreFeedService.ranked_businesses/ranked_channel_posts`, request/response schemas |
| `app/services/channel_post_visibility.py` | `visible_posts_select`, `is_post_visible` |
| `app/services/explore_events_service.py` | `ExploreEventsService.record` |
| `app/services/explore_data_cleanup.py` | `delete_customer_explore_events`, `delete_customer_explore_data` |
| `app/api/v1/endpoints/customer_explore.py` | `GET /businesses`, `GET /channel-posts`, `POST /events`, `DELETE /activity` under `/api/v1/customer/explore` |
| `app/utils/http_rate_limiter.py`, `docs/RATE_LIMITERS.md` | `explore_events_rate_limiter`, `explore_activity_rate_limiter` |
| `app/workers/explore_events_retention.py`, `app/workers/document_processor.py` | retention job and its registration (functions + cron) |
| `app/services/account_purge_service.py` | explicit `ExploreEvent` delete by `tenant_id` in `purge_tenant` (before channel posts, which events reference) |
| `tests/` | `tests/unit/explore/`, `tests/services/test_explore_{ranking_personas,feed_service,feed_posts,events_service,data_cleanup,popularity_cache}.py` + 6 goldens in `tests/services/golden/explore_ranking/`, `tests/services/test_channel_post_visibility.py`, `tests/api/v1/test_customer_explore_{ranked,events,privacy}.py`, `tests/workers/test_explore_events_retention.py`, `tests/migrations/test_explore_b1_events.py`, `tests/test_config_explore_flags.py`, `tests/perf/test_explore_ranking_perf.py`, additions in `tests/services/test_account_purge_service.py` and `tests/conftest.py` (popularity cache reset) |

### Migration notes (`explore_b1_events`)

- `down_revision = kbw11_kb_writer_usage` (the single head on `origin/develop` when the build started). Exactly one head at this commit; if the head moves before merge, the single-head test fails and the fix is one `down_revision` line.
- **Additive: creates one table and its indexes; no existing table is altered**, so the CD backfills that `select()` a whole model at an intermediate revision (B0's `UndefinedColumn` hazard) cannot recur.
- Idempotent (every create is guarded; databases built by `create_all` drift) and no data steps, no `app` imports.
- `SET LOCAL lock_timeout = '5s'` first. It lasts for the whole alembic transaction, so any later migration in the same deploy inherits it. The FKs take SHARE ROW EXCLUSIVE on `customer_users`, `tenants` and `tenant_channel_posts` for milliseconds on an empty new table; deploy off-peak.
- **Downgrade is LOSSY:** it drops every recorded Explore event. Take a `pg_dump` of `explore_events` first if the data matters.
- Indexes: `ix_explore_events_customer_created (customer_user_id, created_at DESC)`, `ix_explore_events_tenant_created`, partial `ix_explore_events_post_type (post_id, event_type) WHERE post_id IS NOT NULL`, `ix_explore_events_created_at` (so the retention delete does not scan), partial unique `uq_explore_events_impression_hour`, and `ix_explore_events_id` (UUIDMixin convention; redundant with the primary key, kept to match kbw11).
- The table has `subject_id` and `occurred_hour` beyond the spec table (R8): the dedupe needs them.

## Verification

| Area | Evidence |
|---|---|
| Ranking | `tests/unit/explore/` (per-term units, determinism across two processes with different `PYTHONHASHSEED`, lean-path equals `score_business`), 6 persona goldens (`tests/services/test_explore_ranking_personas.py`) |
| Ranked endpoints | `tests/services/test_explore_feed_service.py`, `test_explore_feed_posts.py`, `tests/api/v1/test_customer_explore_ranked.py`, `tests/services/test_channel_post_visibility.py` |
| Events | `tests/services/test_explore_events_service.py` (includes one Postgres test proving the partial-index `ON CONFLICT` target; removing `index_where` makes it fail), `tests/api/v1/test_customer_explore_events.py` |
| Privacy | `tests/api/v1/test_customer_explore_privacy.py` (clear, flag-off clear, other customers untouched, 5/min, switch-off writes nothing end to end), `tests/services/test_explore_data_cleanup.py` (two Postgres cascade tests), purge completeness guard in `tests/services/test_account_purge_service.py` |
| Retention | `tests/workers/test_explore_events_retention.py` (boundary, batches, flag-off still purges, registration in functions and cron) |
| Migration | `tests/migrations/test_explore_b1_events.py` (single head, up/down/up, indexes, cascade) on scratch Postgres |
| Reviews | Task 1 migration: `database-ops-engineer` review clean. Tasks 2, 3, 4, 8: reviews clean. Tasks 6 and 7: **Opus** review, no consent, visibility or identity hole; fix round `1cde2eef`. Whole-phase Opus review (Task 9 Step 4) is recorded on the PR, not here |
| Lint | `poetry run ruff check app/` and `poetry run black --check app/` |
| Local runs | Per the hard rule only the named B1 test files were run locally; the full suite is CI's. Real-Redis tests in `test_customer_explore_preferences.py` fail locally without Redis on 6379 (CI has it) |
| Live captures and FE guide | Local captures only (owner skipped Task 10 staging runs, 2026-11-12); staging behaviour is verified by the owner clicking through the app |
| **Not exercised live** | The 90-day delete and the 04:05 cron firing (verify on staging the day after deploy by reading the worker log for `Explore events retention: N rows deleted`); deletion on customer account deletion (no such path exists; covered by Postgres tests); the Redis fail-open path |

### Performance (the p95 < 150 ms budget is NOT met on the stress seed)

Seed (laptop, Docker Postgres, noisy): 10,000 listed tenants, 10,001 customers, about 100,000 follows, 500,000 conversation sessions, 100,000 ratings, about 13,000 visible posts, 50 customers timed, one call each. Raw evidence: `docs/sop/evidence/explore_b1_perf.txt` (`tests/perf/test_explore_ranking_perf.py`).

| Run | Businesses p50 / p95 / max | Posts p50 / p95 / max |
|---|---|---|
| 1, before any optimisation | 460 / **838** / 3,041 ms | 406 / **725** / 2,033 ms |
| 2, with the popularity cache only | 297 / 940 / 3,834 ms | 571 / 1,065 / 3,537 ms |
| After optimisation (`11185ee0`) | 52 / **167** / 301 ms | 139 / **405** / 1,923 ms |

Root cause was Python, not SQL: scoring about 9,000 candidates and materialising wide post rows (the candidate select was 4 ms; popularity union 95 ms; chats 1.7 ms; ratings 16 ms; posts 13 ms in SQL). Fixes applied: lean numeric totals for all candidates with full terms and reasons for the page only, per-customer category-affinity counts precomputed, narrow post columns with text ids and a second small query for the returned posts, business fit computed once per tenant, and the 60 s popularity and candidate caches (R28 fallback). Ordering unchanged (goldens and personas pass). Cold calls (first after each 60 s expiry) dominate the max.

**Lead decision (2026-11-12): the budget is UNMET on the 10k seed and ACCEPTED for B1; PR #236 is not blocked.** The decision, the threshold and the planned fix are in "Decision, threshold to act, planned fix" below. The original open item, for the record: businesses p95 is marginally above 150 ms (167) and posts about 2.7x over (405) at 10,000 listed tenants. The lead ruled B1 proceeds: the seed is more than 10x production scale (production listed tenants number in the tens to hundreds). Options not applied, each a lead/owner decision: SQL-side pre-limit of candidate posts using a score upper bound (cannot be proven order-safe without one), an index `conversation_sessions(created_at)` (about 50 ms of the cold popularity query), or a `tenant_popularity_daily` snapshot table. Follow-ups: **monitor production p95 of both ranked endpoints** and **measure the real listed-tenant and visible-post counts** before the optimisation options are weighed. Whole-phase Opus query review of the ranking queries is part of the PR review.

#### Decision, threshold to act, planned fix (lead, 2026-11-12)

| | |
|---|---|
| **Decision** | The p95 < 150 ms budget is **not met** on the 10,000-listed-tenant stress seed (businesses p95 167 ms, posts p95 405 ms) and that is **accepted for B1**. Reason: the seed is more than 10x production scale (production listed tenants are in the tens to hundreds). B2's reaction terms add cost on top (see the B2 SOP, "Performance after reactions"; same acceptance) |
| **Threshold to act** | Act when **either** the production count of listed tenants reaches about **1,000**, **or** the production p95 of a ranked endpoint exceeds **300 ms**. Read it from the `explore_ranked` structured log line, one per ranked call: `explore_ranked endpoint=<businesses\|channel-posts> candidates=<n> size=<n> variant=<v1\|default> elapsed_ms=<ms>` (counts and timings only, no ids; added in `5859bd5e`). The candidate count in that line is also the live measure of tenant scale |
| **Planned fix (not built)** | (1) **SQL pre-score with a candidate cap** (for example the top 500) before the Python scoring, so only a bounded set is scored in Python; the cap must compose with the B2 own-downvote `NOT EXISTS`; (2) an index **led by `created_at`** on `conversation_sessions`, created **`CONCURRENTLY`** (outside the alembic transaction; about 50 ms of the cold popularity query). `tenant_popularity_daily` stays a last resort |
| **Migration now** | **None.** No index or table is added for performance in B1 or B2 |
| **Done already** | The post candidate select was already narrowed (text ids, narrow columns, a second small query for the returned posts): commit `11185ee0`, verified in Task 14. The holdout posts query is limited in SQL (`3d01893e`). The ranking-latency log line is added (`5859bd5e`) |

## Operate / roll back

**Order:** merge to `develop`, staging CD runs `explore_b1_events` (read the CD log: migration applied, `alembic heads` single head, worker restarted and its boot job list includes `purge_old_explore_events`). Then Task 10 staging captures. Production is one promotion `develop` -> `main` (with B2 if ready). After promotion verify: health, `alembic heads` single head, the worker's job list has the retention job, `GET /api/v1/customer/explore/businesses` answers `200` for a real customer, `POST /events` answers `204`.

**Production caveat (decision 7):** the flag is ON by default, so the promotion starts storing events (for customers with the switch on, once the chat app sends them). The privacy wording (gate G1) must be published at or before that promotion. To hold collection until then, set `EXPLORE_EVENTS_ENABLED=false` in the production env and restart before promoting; flip it back when the owner confirms the wording.

**Rollback ladder (cheapest first):**
1. Chat build flag `NEXT_PUBLIC_EXPLORE_B` off: the chat falls back to Phase A endpoints; no backend change.
2. `EXPLORE_EVENTS_ENABLED=false` + restart: events stop being stored; **all rows stay**; clear, retention and purge keep working. Ranked reads keep working (they store nothing).
3. Revert the code: safe on its own (the table is additive and unused by old code).
4. `alembic downgrade -1`: **destroys every recorded event**; only if the migration itself is faulty, after a `pg_dump` of `explore_events`.
If a privacy concern arises: flip the flag off, then decide with the owner whether to truncate `explore_events` (a manual, owner-approved step).

**Config/env:** one boolean, `EXPLORE_EVENTS_ENABLED` (default `True`). Nothing secret, no new dependency.

## Follow-ups

- **Owner:** publish the privacy wording (gate G1); confirm no encrypted env sets the flag false unintentionally; flip staging/production as decided.
- **Customer account deletion project** (with account consolidation, owner decision 1): the future purge must call `delete_customer_explore_data`; the FK cascade is the backstop.
- **Perf:** read production p95 of both ranked endpoints from the `explore_ranked` log line and measure real tenant/post counts; apply the planned fix above when the threshold (about 1,000 listed tenants or p95 > 300 ms) is crossed.
- **B3:** `interaction` (tenant-level downvote penalty, owner decision 2), `seen_penalty`, `quality` from impressions, tenant stats. `tenant_popularity_daily` only if the cache is not enough. Partition `explore_events` if volume grows 10x.
- **Daily per-customer event cap or anomaly job** (accepted risk above).
- **Phase A baseline note (B2):** the web-chat attribution fix lands in B2 (Task 16, owner decision 6). The deploy date of that fix is a baseline break for the Phase A source metrics ("% conversations from `explore_*`"); it is recorded in `docs/sop/explore_b2_reactions.md` ("Deploy date: <fill at promotion>").
- **FE guide** `docs/fe-integration-guide-explore-b1b2.md` is based on local captures; staging-mode capture script `scripts/capture_explore_staging.py` (417faf6d) is committed for a later run if wanted (needs owner-exported test logins, see its header).
- **Deferred minors:** the post candidate select has no SQL cap (revisit if volume grows); `reasons <= 3` cap not directly tested; a page-fetch race can drop an item between pages; F-2 (`personal-businesses` and public profile lack an `ACTIVE` filter) remains.
- Also from B0: after ranking ships, `ANALYZE tenants` and check `idx_scan` on `ix_tenants_listed_region`.

## Appendix: Metrics SQL (spec 5.6 rows that B1 data can answer)

All queries run over `explore_events`. Times are UTC. Two facts to keep in mind when reading results: **impressions are deduped per hour but taps are not**, so a tap-through can exceed 100% for a spammy account (exclude outliers found by Q5 before quoting a rate); and `position` is optional on events, so Q4 only counts events that carry it. Rows from customers who switched Personalise off do not exist, so every rate is over consenting customers only.

Status: each query was run once on a scratch Postgres database (`explore_sop_check`, created and dropped, one `explore_events` table without FKs, 4 synthetic customers) and is marked "verified on synthetic data" (it executes and returns the expected shape and arithmetic; it is not a statement about real behaviour). Not-yet-answerable rows from 5.6 (reactions per 100 impressions, shares by reactions, `% conversations with source explore_*` which is over `conversation_sessions.source`, location set-rate, p95 latency, 429 rate) are B2, Phase A or monitoring and are not here.

### Q1 `d7_return`: do people come back? (verified on synthetic data)

```sql
-- Customers with >= 2 distinct UTC visit days in the last 7 days, over customers with >= 1.
-- A "visit" is the page-level event (subject_type = 'page'); how often the chat app sends it is
-- the chat contract's business, so confirm it before reading this as "visit days".
SELECT count(*) FILTER (WHERE visit_days >= 2) AS returned,
       count(*) AS visited_at_least_once,
       round(100.0 * count(*) FILTER (WHERE visit_days >= 2) / nullif(count(*), 0), 1) AS d7_return_pct
FROM (
  SELECT customer_user_id, count(DISTINCT (created_at AT TIME ZONE 'UTC')::date) AS visit_days
  FROM explore_events
  WHERE event_type = 'visit' AND created_at >= now() - interval '7 days'
  GROUP BY customer_user_id
) v;
```

### Q2 `tap_through_by_surface`: are posts and businesses worth opening? (verified on synthetic data)

```sql
-- Tap-through = taps / impressions, per surface and subject type, last 7 days.
-- Taps are not deduped (impressions are, per hour): treat > 100% as a data-quality flag (see Q5).
SELECT surface, subject_type,
       count(*) FILTER (WHERE event_type = 'impression') AS impressions,
       count(*) FILTER (WHERE event_type = 'tap') AS taps,
       round(100.0 * count(*) FILTER (WHERE event_type = 'tap')
             / nullif(count(*) FILTER (WHERE event_type = 'impression'), 0), 1) AS tap_through_pct
FROM explore_events
WHERE event_type IN ('impression', 'tap') AND created_at >= now() - interval '7 days'
GROUP BY surface, subject_type
ORDER BY surface, subject_type;
```

### Q3 `message_starts_per_100_post_impressions` (verified on synthetic data)

```sql
-- Message-starts per 100 post impressions, last 7 days.
SELECT count(*) FILTER (WHERE event_type = 'message_start') AS message_starts,
       count(*) FILTER (WHERE event_type = 'impression') AS post_impressions,
       round(100.0 * count(*) FILTER (WHERE event_type = 'message_start')
             / nullif(count(*) FILTER (WHERE event_type = 'impression'), 0), 2)
         AS message_starts_per_100_impressions
FROM explore_events
WHERE subject_type = 'post' AND event_type IN ('impression', 'message_start')
  AND created_at >= now() - interval '7 days';
```

### Q4 `ranked_vs_default_by_position`: does ranking help? (verified on synthetic data)

```sql
-- Tap-through by surface, position and ranking_variant (v1 = ranked, default = 10% holdout).
-- ranking_variant is the SERVER's value, recomputed from the customer id (never the client's).
-- Compare v1 and default at the same position; low-count cells are noise, so read counts too.
SELECT surface, position, ranking_variant,
       count(*) FILTER (WHERE event_type = 'impression') AS impressions,
       count(*) FILTER (WHERE event_type = 'tap') AS taps,
       round(100.0 * count(*) FILTER (WHERE event_type = 'tap')
             / nullif(count(*) FILTER (WHERE event_type = 'impression'), 0), 1) AS tap_through_pct
FROM explore_events
WHERE event_type IN ('impression', 'tap') AND position IS NOT NULL
  AND created_at >= now() - interval '7 days'
GROUP BY surface, position, ranking_variant
ORDER BY surface, position, ranking_variant;
```

### Q5 `outlier_customers_by_events_per_day`: is it healthy? (verified on synthetic data)

```sql
-- Customers with more than 500 events on one UTC day in the last 7 days (threshold is a starting
-- point: tune from the real distribution). Also the detector for the accepted "no daily cap" risk.
SELECT customer_user_id, (created_at AT TIME ZONE 'UTC')::date AS day, count(*) AS events
FROM explore_events
WHERE created_at >= now() - interval '7 days'
GROUP BY customer_user_id, day
HAVING count(*) > 500
ORDER BY events DESC
LIMIT 50;
```

Synthetic-run output, for reference only: Q1 returned 2 of 3 customers (66.7%); Q3 returned 1 message start over 12 post impressions (8.33); Q5 returned the one seeded 600-event customer; Q2 on the same data showed 5033.3% on posts because of that outlier's non-deduped taps, which is exactly the artefact described above.
