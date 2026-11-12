# SOP: Explore Phase B2, post reactions, engagement, public permalink and chat attribution (backend) (2026-11-12)

## What shipped

Customers can **react to channel posts** (`upvote`, `celebrate`, `love`, `neutral`, `downvote`; a downvote is private), every channel post the API returns carries an **`engagement` object** (positive counts, the caller's own reaction, a `share_url`), a logged-out visitor can open a **public permalink** for a shared post, **ranking learns from reactions**, and **web chats now carry their attribution** (`source` / `source_meta`, including the new `explore_channel_post`). Contract version `explore-b1b2-v1`, the same version as B1 (additive). B1 (ranking, events, Clear activity, retention) is a separate PR and a separate SOP: `docs/sop/explore_b1_ranking_events.md`.

**Both flags are ON by default (owner decision 7). B2 is NOT shipped dark.** `EXPLORE_INTERACTIONS_ENABLED` defaults to `True`: once deployed, reactions and the permalink are live on the backend from the moment of deploy. The chat app's own build flag (`NEXT_PUBLIC_EXPLORE_B_INTERACTIONS`) decides whether any UI uses them.

| Item | Reference |
|---|---|
| PR (`feature/explore-b2-backend` to `develop`) | PR: <to be filled when opened>. Stacked on B1 PR #236 until B1 merges, then rebased on `develop` (R21). Never merged by the builder; the owner says "merge #N" |
| Plan (binding, rulings R1-R29, owner decisions 1-7) | `docs/superpowers/plans/2026-11-12-explore-b1b2-backend.md` |
| Spec | `luran-chat` `docs/superpowers/specs/2026-11-09-explore-phase-b-design.md` (sections 5.2, 5.4, 5.5, 6.5, 6.6, 7) |
| FE contract | `docs/fe-integration-guide-explore-b1b2.md` (live captures; Task 18 adds the B2 sections after staging) |
| Perf evidence | `docs/sop/evidence/explore_b1_perf.txt`, section "AFTER REACTIONS (Task 14)" |
| Build ledger and per-task reports | `.superpowers/sdd/2026-11-12-explore-b1b2-backend/` |

| Task | Commit(s) |
|---|---|
| 11 Migration `explore_b2_reactions`, `ChannelPostReaction`, interactions flag, purge and cleanup | `5e9958bd` |
| 12 Reactions: service, endpoints, limiter, flag | `134bbdd3`, fix round (DELETE always works, FK race) `500b0514` |
| 13 `engagement` on the channels feed, detail and the Explore column; detail endpoint tightened | `eb64c178` |
| 14 Ranking learns reactions, one `explore_ranked` log line per call | `5859bd5e`, perf seed and evidence `fcbd3165` |
| 15 Public permalink | `6d149981` |
| 16 Attribution `explore_channel_post` and the web chat path (F-4) | `88ae7931`, fix round (never fail a chat message) `f3883017` |

## Why

B1 made Explore rank and measure. B2 adds the part customers act on: reacting to a post, sharing it, and messaging the business from it, plus the signal those actions give the ranking. Two problems in the existing code had to be fixed on the way: the post detail endpoint was looser than the feed (F-1, any published post resolved for any customer), and the web chat **never stored** `source` / `source_meta` at all (F-4, High): only WhatsApp wrote a source, so Phase A's "% of conversations from `explore_*`" never counted a web chat, and the B2 acceptance "the post id survives into the conversation" could not hold.

## Owner decisions (answered 2026-11-12) and what they changed in B2

| # | Decision | What it changed in B2 |
|---|---|---|
| 2 | **Tenant-level downvote penalty stays in B3** | A downvote hides **only that post** for **that customer**. No `interaction` or `seen_penalty` term and no constants for them (R11). The UI line "we'll show you less like this" is only partly true until B3 |
| 4 | `GET /customer/channels/{post_id}` tightened to the shared visibility rule (followers keep access) | Task 13: a deep link to a post that belongs to a non-ACTIVE tenant, or to an unlisted tenant the customer does not follow (or that has no `published_at`), now answers `404 {"detail": "Channel post not found"}` instead of resolving. **Behaviour change for old deep links** (see "Detail endpoint") |
| 5 | **Clear my activity deletes events ONLY, not reactions** | The Clear endpoint (B1) calls `delete_customer_explore_events`, not the all-data function; a test asserts a reaction survives Clear. Reactions are removed from the post itself (DELETE), by tenant purge, or by the FK cascade |
| 6 | **Web-chat attribution drop is fixed** | Task 16 (F-4). Creates a **baseline break** for the Phase A source metrics: see "Attribution" |
| 7 | **Flags default ON, not dark** | `EXPLORE_INTERACTIONS_ENABLED: bool = True` in `app/core/config.py` and `.env.example`. The plan's older text "both flags default OFF; production promoted with both flags OFF (unset)" no longer applies; each flag is a kill switch |

(Decisions 1 and 3 are B1 items; see the B1 SOP.)

## Flags and the dark route

`EXPLORE_INTERACTIONS_ENABLED` (default `True`; `app/utils/explore_flags.py`). To disable: set it `false` in the environment **and restart the API** (settings are read at process start; a flip without a restart does nothing). The builder never edits `.env.*.enc`; the owner or devops does, and must confirm no encrypted env currently sets it to false. `EXPLORE_EVENTS_ENABLED` is the B1 flag (events storage).

| Path | Gated by `EXPLORE_INTERACTIONS_ENABLED`? |
|---|---|
| `PUT /customer/channels/{post_id}/reaction` | **Yes.** While false: `404 {"detail": "Not Found"}` (a plain route 404, **before** authentication and before any rate-limit budget is spent, so a dark route needs no token and spends nothing). **Accepted minor from review:** a malformed JSON body on a dark PUT answers the native `422`, not `404` (FastAPI validates the body before the route's dependencies finish); the FE guide notes it |
| `DELETE /customer/channels/{post_id}/reaction` | **Yes**, same `404 Not Found` while false. This is deliberate and narrow: with the flag off the route does not exist, but **no data-removal path is gated** (next rows) |
| `GET /public/channels/{post_id}` (permalink) | **Yes.** While false: `404 {"detail": "Not Found"}` (note the different body from the live miss `Channel post not found`), no `Cache-Control`, no limiter budget spent |
| `engagement.share_url` | While false it is `null` (`build_share_url` returns `None`). The `engagement` object itself is still present with real `counts` and `my_reaction` |
| `engagement` on feed, detail and Explore column | **No.** Always present, reads real rows |
| Ranking terms that read reactions (downvote exclusion, quality, affinity, popularity arm) | **No.** They read existing rows and store nothing; with the flag off no new reactions can arrive, but old ones keep acting |
| Clear my activity (`DELETE /customer/explore/activity`) | **No.** Never gated |
| Tenant purge (reactions deleted explicitly), FK cascade, `delete_customer_explore_data` / `delete_customer_explore_reactions` | **No.** Never gated |
| 90-day events retention job | **No.** (Reactions have **no retention clock**: they persist until the customer removes them, the post/tenant/customer is deleted, or a purge) |

So: **reactions removal, Clear, purge and retention are never gated by any flag.** Rolling the flag off hides the feature but cannot trap data.

## Privacy gate for reactions (status, line by line)

Reactions are explicit customer actions, not consented tracking: nothing here reads the Personalise switch for writing (R10), and reaction types are never logged per customer.

| Item | Status | Where |
|---|---|---|
| FK `channel_post_reactions.customer_user_id` `ON DELETE CASCADE` (also `post_id`, `tenant_id`, all NOT NULL) | **Done**, proven by a Postgres test that hard-deletes a `CustomerUser` and a post and sees the reactions go | `alembic/versions/explore_b2_reactions.py`, `app/db/models/explore.py`, `tests/migrations/test_explore_b2_reactions.py`, `tests/services/test_explore_data_cleanup.py` |
| `delete_customer_explore_data(db, customer_user_id)`: the one call any future customer purge must make; **now returns `{"events": n, "reactions": n}`** (new `delete_customer_explore_reactions`) | **Done**. It has **no app caller yet** (customer self-deletion does not exist, owner decision 1: later, with account consolidation). The FK cascade is the backstop | `app/services/explore_data_cleanup.py` |
| Tenant purge deletes the tenant's reactions explicitly (the tenant row is kept as a shell, so FK cascades never fire), before `tenant_channel_posts`; the purge-completeness guard test seeds `channel_post_reactions` | **Done** | `app/services/account_purge_service.py` (`purge_tenant`), `tests/services/test_account_purge_service.py` (`-k completeness_guard`) |
| A customer can **always remove their own reaction**, even if the post later became invisible (unlisted, tenant suspended, unfollowed, unpublished) | **Done** (fix round `500b0514`). `clear_reaction` deletes the caller's row **first, with no visibility check**, then answers `404 Channel post not found` if the post is no longer visible. The row is gone either way; the status code is a 404 in that case, which the FE must read as "removed, no longer available". An id that never existed deletes nothing | `app/services/channel_reaction_service.py`, `tests/services/test_channel_reaction_service.py`, `tests/api/v1/test_channel_reactions.py` |
| **Clear my Explore activity leaves reactions** (decision 5) | **Done**; the F4 response says `"reactions_deleted": false` and tells the customer to remove a reaction from the post itself | `app/api/v1/endpoints/customer_explore.py`, `tests/api/v1/test_customer_explore_privacy.py` |
| Downvote is private: never serialised to anyone but its owner; never counted | **Done**: `counts` only ever has `upvote`, `celebrate`, `love` (always all three keys, zeros included); `neutral` / `downvote` counts exist nowhere in any response; `my_reaction` (any of the five, or `null`) is returned only to its owner; the public permalink returns `counts` only | `app/schemas/channel_engagement.py`, `app/services/channel_reaction_service.py` |
| Reactions on a post the customer may not see are impossible; the 404 body is identical for "does not exist" and "not visible" | **Done** (one shared visibility predicate, R4) | `app/services/channel_post_visibility.py` |
| Published privacy wording | **OWNER-PENDING** (gate G1). The draft below extends the B1 draft | n/a |

**Reactions are stored from deploy.** Because the flag defaults ON, a production deploy accepts reactions as soon as the chat app sends them. The chat build flag decides whether it does; if it stays off nothing arrives. To hold reactions until the wording is published, set `EXPLORE_INTERACTIONS_ENABLED=false` in the production env and restart before promoting.

### DRAFT privacy-policy wording, extended with reactions (for the owner; legal review before publishing)

This replaces the B1 draft ("Explore activity / Your control / How long we keep it" in `explore_b1_ranking_events.md`). The B1 sentence "reactions will be available in a later update" is now obsolete.

> **DRAFT for the owner: legal review before publishing.**
>
> **Explore activity.** When you use Explore on Luran, we record which businesses and posts you see and which ones you tap, share, hide, or choose "Message" on. Each record has the time and the business or post it relates to. We use this to order Explore so you see businesses and posts more relevant to you, and to measure which parts of Explore work. We do not record your precise location, and we do not record the contents of your chats.
>
> **Your reactions.** You can react to a business's posts (upvote, celebrate, love, neutral, or downvote). We store one reaction per post for as long as you keep it. **Everyone who can see a post sees how many upvotes, celebrates and loves it has; they do not see who reacted.** The business sees the same counts. **A downvote or a neutral reaction is private: it is never shown to anyone else, including the business, and it is not counted in what others see.** We use your reactions to improve your own Explore: a post you downvote is hidden from you, and posts and businesses like the ones you react positively to may rank higher (only while Personalise Explore is on). Reactions from all customers also feed a general measure of which posts are popular.
>
> **Your control.** Turn off **Personalise Explore** and we stop recording your Explore activity and stop using your reactions to personalise what you see (a post you downvoted stays hidden from you). Choose **Clear my Explore activity** and we delete the activity history we hold; **this does not remove your reactions**. To remove a reaction, open the post and remove it there (this always works, even if the business has since hidden or unlisted the post). Choosing Share creates a public link to the post that anyone can open without an account; the page shows the post, the business and the reaction counts, never who reacted.
>
> **How long we keep it.** Explore activity is deleted automatically after 90 days. Reactions are kept until you remove them, and are deleted if the business or your account is deleted.

## How (decisions and tradeoffs)

| Area | Decision | Why / tradeoff |
|---|---|---|
| **One visibility predicate (R4)** | `app/services/channel_post_visibility.py` (B1): post `PUBLISHED` with `published_at`, tenant `ACTIVE`, and (tenant listed OR customer follows it). Used by the Explore column, reactions (PUT), engagement and the detail endpoint | Too strict: a deep-link customer could not react. Too loose: reactions on posts the customer should not see (that was F-1) |
| **Reactions write path** | `ChannelReactionService.set_reaction`: visibility check, read the post's `tenant_id`, then a dialect `INSERT ... ON CONFLICT (post_id, customer_user_id) DO UPDATE SET reaction_type, updated_at = now()`. Idempotent and race-free: repeating a PUT changes nothing, `created_at` is kept, `updated_at` bumped. An `IntegrityError` (post or customer deleted between check and insert) rolls back and answers the same 404 | No counter-increment path exists, so toggling cannot inflate counts. `updated_at` must be set explicitly because the column default does not fire on conflict-update |
| **`engagement_for`** | Three queries however many posts (positive counts grouped, the caller's own reactions, listed-and-active flags); zero queries for an empty list; callers must pass already-visible ids | Avoids N+1 on the feed and Explore column |
| **`engagement` shape (R17)** | `{"counts": {"upvote","celebrate","love"}, "my_reaction", "share_url"}` as a **sibling** of the post fields, not inside `meta`; the PUT/DELETE response **is** that object (not wrapped). `share_url` = `CUSTOMER_FRONTEND_URL` + `/c/{post_id}`, **never** falling back to `FRONTEND_URL` (the dashboard host); `null` when that is unset, when the interactions flag is off, or when the post's tenant is not listed and ACTIVE (a dead link is never offered) | Followed unlisted tenants' posts and suspended tenants' posts still appear in the full channels feed, so a reaction there can 404 while Share is null: the FE treats a reaction 404 as "no longer available" |
| **Detail endpoint (decision 4, F-1)** | `get_customer_post` now uses `is_post_visible`. `404 {"detail": "Channel post not found"}` for anything invisible; followers keep access to unlisted tenants' posts; `engagement` is attached | **Behaviour change** for deep links to unlisted/unfollowed or suspended-tenant posts: they used to resolve (the old check was only "published") and now 404 |
| **Public permalink (R18)** | `GET /public/channels/{post_id}`, no auth. 404 unless the post is `PUBLISHED`, has `published_at`, and the tenant is listed AND `ACTIVE`. Returns an allow-list only: `id`, `title`, `excerpt`, `cover_image_url`, `business_name`, `business_slug`, `business_logo_url`, `published_at`, `counts`. Never `content`, `tenant_id`, `my_reaction`. `Cache-Control: public, max-age=60` on the 200 only | Reveals less than the spec lists. A malformed uuid is the native `422`. Every miss is the same 404 (no existence leak) |
| **Ranking: downvote (R10, R11, R15)** | The customer's own downvote hides **that one post** from their column via `NOT EXISTS` in the candidate SQL, in **both** variants (`v1` and the `default` holdout) and **regardless of the Personalise switch**. Other posts of the same tenant stay. Another customer's downvote never affects you. `neutral` has no ranking effect. Undo (DELETE) restores the post | A downvote is an explicit action, like a follow. Alternative rejected: also demote the tenant (that is the B3 `interaction` term, decision 2) |
| **Ranking: reaction affinity (R10, R13)** | Tenants whose posts the customer positively reacted to in the last 90 days join the category-affinity set **only when the customer is personalised**; with Personalise off the same reactions are ignored for affinity | The switch governs inferred personalisation, not explicit hides |
| **Ranking: quality (R12)** | `rate = positive_reactions / max(follower_count, 25)` (the floor is the smoothing), `quality = 10 x min(1, rate / 0.20)`; no positives scores exactly 0; at most 10 points. Inputs come from two grouped queries over the post window, customer-independent, cached 60 s per process and reset with the other Explore caches | Followers are the denominator because impressions are consented and sparse. Alternative rejected: candidate-id `IN` lists (10k UUIDs cost about 190 ms to build) |
| **Ranking: popularity third arm (R13)** | The 7-day popularity map (distinct authenticated customers with a follow, a chat start, **or a positive reaction** on the tenant) gets a third `UNION` arm, so one person counts once per tenant across all three | Authenticated customers only: anonymous visitors can be minted by a script |
| **Attribution (F8, R20, R29)** | See the next section | |
| **Rate limits (R19)** | Non-blocking `enforce_identifier_limit_nonblocking`; see the table below | The shared blocking limiter sleeps and holds a DB connection |
| **Latency log** | `explore_feed_service` logs one `explore_ranked` line per ranked call (endpoint, candidate count, size, variant, elapsed_ms; no ids) | Lead decision 2026-11-12: prod p95 is read from logs. Used by the perf threshold in the B1 SOP |

### Attribution (F-4, owner decision 6)

**What changed.** `MessageRequest` and `SessionCreateRequest` accept top-level `source` and `source_meta`; they are forwarded to the new session on **all three web entry points**: `POST /api/v1/chat/message`, `POST /api/v1/chat/sessions`, and the signed-in `POST /api/v1/customer/conversations/message` (which rebuilds a fresh `MessageRequest` and would otherwise have dropped them again). `ConversationSource` gains `explore_channel_post`; `SourceMeta` gains `post_id`, `ranked`, `reason`.

**Rules (all lenient: an analytics field never fails a chat message, never a 422 or 500).**

| Input | Behaviour |
|---|---|
| `source` not a string, longer than 64 chars | dropped (becomes no value) |
| `source` unknown string | stored as `unknown` (existing `coerce_source`, so older/newer clients keep working) |
| `source` = `whatsapp` from a client | **ignored**: WhatsApp is server-owned (the WhatsApp worker sets it through a context var); a client cannot claim it |
| `source_meta` not an object | dropped |
| `source_meta.post_id` | must be a UUID-shaped string, normalised to lower-case; anything else becomes `null` (typed `str`, not `UUID`, because the dict goes into a JSONB column) |
| `source_meta.reason` | kept only if one of the known reason codes (`REASON_ORDER`); else `null` |
| `source_meta.provider`, `channel_connection_id` | kept only if a string of at most 64 chars |
| `source_meta.page`, `position` | kept only if an integer 0..10000 (booleans rejected) |
| Unknown keys | dropped |
| Reused session | untouched: attribution applies to the **new-session branch only**; a reused session keeps its original source |
| Both request and WhatsApp context var present | applied **per field**: the request's value first, else the context var's |

**BASELINE BREAK for Phase A metrics.** Before this deploy, **web chats carried no `source` at all** (only WhatsApp wrote one), so "% of conversations from `explore_*`" (Phase A) has **never counted a web chat**. From the deploy of this change, web chats from clients that send a source are attributed. The metric therefore has a break on the deploy date, and a rise after it is **instrumentation, not growth**.

> **Deploy date: <fill at promotion>**
>
> Analysts: treat every web conversation created **before** this date as **unattributed** (not as "not from Explore"). Compare periods only after the deploy date, and only for clients that have already shipped the sending code (the chat app's rollout is a second, later date).

**Deploy ordering rule.** The backend ships to production **before** the chat app sends the new value. An older backend coerces the unknown `explore_channel_post` source to `unknown` and silently drops the new `source_meta` keys, with no error, so attribution is lost without a trace. Attribution is live from the promotion and is **not** flag-gated (it only stores a source string).

### Rate limits

| Endpoint | Limit | Key prefix | Notes |
|---|---|---|---|
| `PUT` and `DELETE /customer/channels/{post_id}/reaction` | **60 / 60 s / customer**, one **shared bucket** for both verbs | `http_explore_reactions` | order: flag (dark = plain 404, no budget), then auth (401 spends nothing), then limiter |
| `GET /public/channels/{post_id}` | **120 / 60 s / IP** | `http_public_channel` | flag first. Keyed on `request.client.host`, see the ops note |

`429` body is `{"detail": {"error": "Rate limit exceeded", "limit": n, "window_seconds": 60, "retry_after_seconds": 60}}` with `Retry-After: 60`. Both fail open if Redis is down (`RATE_LIMIT_FAIL_OPEN`). Both are listed in `docs/RATE_LIMITERS.md` (verified, with the two B1 limiters: events 30/min and Clear activity 5/min).

### Operational notes and accepted risks

- **Permalink CDN edge.** `Cache-Control: public, max-age=60` means a CDN or browser can keep serving a post for up to 60 s after it was unpublished or its tenant unlisted. Accepted (R18); counts on the page can lag a minute too.
- **Excerpt is raw tenant text.** The FE must HTML-escape `excerpt` and `title` when it writes OG/meta tags (the API does not encode it).
- **Permalink limiter keys on the connecting address.** `request.client.host`, the same source every other IP limiter in the repo uses. Behind a reverse proxy **without** `uvicorn --proxy-headers` (and a trusted-proxy setting) every visitor shares the proxy's address and therefore **one 120/min budget**, so a busy shared link could 429 everyone. **Ops to confirm** how the production API is launched; no trusted-proxy helper exists in `app/utils` and none was invented.
- **`list_customer_feed` ACTIVE tenant filter: done** (`fix(explore): customer channels list hides non-active tenants`). Both modes (`following_only` true and false) now require `Tenant.status == ACTIVE`, so list and detail agree on suspended tenants; the cursor and `has_more` are unchanged. Captures [96] and [137] re-captured.
- **Share is `null` for followed unlisted tenants' posts** even for followers (the permalink would 404).
- **Multi-account gaming of popularity** (spec 5.5) is not mitigated; counts are distinct customers per account.
- **Redis fail-open:** during an outage the 60/min and 120/min bounds are best-effort.
- **No per-customer daily cap** on reaction writes beyond 60/min; the unique row means repeated toggling cannot inflate counts.

## What's involved

| Path | Change |
|---|---|
| `alembic/versions/explore_b2_reactions.py` | the migration (new table `channel_post_reactions`, three indexes, check constraint, idempotent, reversible) |
| `app/db/models/explore.py`, `app/db/models/__init__.py` | `ChannelPostReaction` |
| `app/core/config.py`, `.env.example` | `EXPLORE_INTERACTIONS_ENABLED: bool = True` (the only config added; `CUSTOMER_FRONTEND_URL` already existed; nothing secret, no new dependency) |
| `app/utils/explore_flags.py` | `interactions_enabled`, `require_interactions_enabled` (dark route = plain 404) |
| `app/schemas/channel_engagement.py`, `app/schemas/customer_engagement.py` | `ReactionType`, `ReactionIn`, `EngagementCounts`, `PostEngagement`, `PublicChannelPost`; `engagement` field on feed/detail items |
| `app/services/channel_reaction_service.py` | `set_reaction`, `clear_reaction`, `engagement_for`, `build_share_url`, `PostNotVisible` |
| `app/services/channel_permalink_service.py`, `app/api/v1/endpoints/public_channels.py`, `app/api/v1/api.py` | public permalink and its router |
| `app/api/v1/endpoints/customer_engagement.py` | `PUT`/`DELETE .../reaction`, `engagement` on `GET /customer/channels` and the detail endpoint |
| `app/services/customer_engagement_service.py` | `get_customer_post` gated by `is_post_visible` (decision 4); `list_customer_feed` requires an ACTIVE tenant in both modes |
| `app/services/explore_signals.py`, `app/services/explore_feed_service.py` | reaction affinity, downvote `NOT EXISTS`, quality inputs, popularity third arm, `explore_ranked` log line |
| `app/services/explore_data_cleanup.py`, `app/services/account_purge_service.py`, `app/api/v1/endpoints/customer_explore.py` | reactions in the cleanup function and tenant purge; Clear activity switched to the events-only function |
| `app/schemas/explore.py`, `app/schemas/conversation.py`, `app/utils/attribution.py`, `app/api/v1/endpoints/chat.py`, `app/api/v1/endpoints/customer_conversations.py`, `app/services/conversation_service.py` (comment only) | attribution (F-4) |
| `app/utils/http_rate_limiter.py`, `docs/RATE_LIMITERS.md` | `explore_reactions_rate_limiter`, `public_channel_rate_limiter` |
| `tests/` | `tests/services/test_channel_reaction_service.py`, `test_channel_reaction_postgres.py`, `test_explore_ranking_reactions.py`, `test_explore_data_cleanup.py`; `tests/api/v1/test_channel_reactions.py`, `test_customer_channels_engagement.py`, `test_public_channel_permalink.py`, `test_conversation_attribution.py`, `test_chat_message_attribution.py`, `test_customer_message_attribution.py`; `tests/unit/test_explore_schemas.py`, `tests/utils/test_attribution.py`, `tests/test_config_explore_flags.py`, `tests/migrations/test_explore_b2_reactions.py`, `tests/perf/test_explore_ranking_perf.py` (reaction seed), additions in `tests/services/test_account_purge_service.py` |

### Migration notes (`explore_b2_reactions`)

- `down_revision = explore_b1_events`. Exactly one head; if the head moves before merge, the single-head test fails and the fix is one `down_revision` line. **B2 cannot be deployed without B1's migration** (it is stacked on it).
- **Additive: creates one table and its indexes; no existing table is altered**, so the CD backfills that `select()` a whole model at an intermediate revision (B0's `UndefinedColumn` hazard) cannot recur.
- Idempotent (every create is guarded; databases built by `create_all` drift), no data steps, no `app` imports.
- `SET LOCAL lock_timeout = '5s'` first; it lasts for the whole alembic transaction, so a later migration in the same deploy inherits it. The three FKs (`customer_users`, `tenants`, `tenant_channel_posts`) take SHARE ROW EXCLUSIVE for milliseconds on an empty new table: deploy off-peak. A blocked FK rolls the migration back cleanly instead of stalling reads.
- Constraints and indexes: `uq_channel_post_reactions_post_customer` UNIQUE (post_id, customer_user_id) is the upsert target; `ck_channel_post_reactions_type` CHECK limits `reaction_type` to the five values; `ix_channel_post_reactions_post_type (post_id, reaction_type)`, `ix_channel_post_reactions_customer_updated (customer_user_id, updated_at)`, `ix_channel_post_reactions_id` (UUIDMixin convention). **No partial popularity index** was added: measured 14.2 ms with vs 16.3 ms without on the seed.
- **Downgrade is LOSSY:** it drops every recorded reaction. Take a `pg_dump` of `channel_post_reactions` first if the data matters.

## Verification

| Area | Evidence |
|---|---|
| Reactions | `tests/services/test_channel_reaction_service.py` (upsert idempotency, counts positive-only, downvote private, visibility, unlist/suspend/unfollow then DELETE, FK-race and missing-tenant monkeypatch, three-query bound for 1 and 40 posts), `tests/services/test_channel_reaction_postgres.py` (real Postgres upsert: one row, `created_at` kept, `updated_at` bumped, `tenant_id` carried), `tests/api/v1/test_channel_reactions.py` (dark `404 Not Found`, 401, 404 body, 422, 429 body) |
| Engagement and detail | `tests/api/v1/test_customer_channels_engagement.py` (10 tests: feed, detail, Explore column, invisible detail 404, followers resolve) |
| Permalink | `tests/api/v1/test_public_channel_permalink.py` (14 tests: allow-list keys, no tenant_id/content/my_reaction, unlisted/suspended/draft/no-timestamp 404, flag-off `Not Found`, Cache-Control on 200 only, 422, limiter) |
| Ranking | `tests/services/test_explore_ranking_reactions.py` (downvote hides only that post for that customer, survives Personalise off, undo restores, neutral no effect, affinity only when personalised, quality capped, popularity counts a person once, holdout also excludes downvoted), `tests/services/test_explore_ranking_personas.py` goldens unchanged |
| Attribution | `tests/unit/test_explore_schemas.py`, `tests/utils/test_attribution.py`, `tests/api/v1/test_chat_message_attribution.py`, `test_customer_message_attribution.py`, `test_conversation_attribution.py` (all three entry points; lenient parsing; `whatsapp` from a client ignored; size bounds; reused session untouched) |
| Privacy | `tests/api/v1/test_customer_explore_privacy.py` (reaction survives Clear), `tests/services/test_explore_data_cleanup.py` (reaction cascade), purge completeness guard in `tests/services/test_account_purge_service.py` |
| Migration | `tests/migrations/test_explore_b2_reactions.py` (single head, up/down/up, constraints, cascade) on scratch Postgres; Task 11 also ran a manual alembic up/down/up on a throwaway database |
| Flags | `tests/test_config_explore_flags.py` (default on, unset env on, explicit false off) |
| Reviews | Task 11 migration: `database-ops-engineer` review APPROVE. Task 12: **Opus** review, no Critical; the Important finding (DELETE must still remove the caller's row when the post became invisible) fixed in `500b0514`. Task 13: review APPROVE. Task 15: **Opus** review APPROVE. Task 16: fix round `f3883017`, scoped re-review folded into the whole-phase review. Whole-phase Opus review (Task 17 step 4) is recorded on the PR, not here |
| Lint | `poetry run ruff check app/` and `poetry run black --check app/` |
| Local runs | Per the hard rule, only **named files** were run locally, per task, as each task landed (for example Task 11: 60 passed incl. B1 migration/flag/cleanup/privacy/purge; Task 12: 40; Task 13: 53; Task 14: 144 in the listed areas; Task 16: 70). **No full suite, no e2e, no coverage run locally**: CI is the authority. Task 17's consolidated named-file run on scratch Postgres (step 3), the whole-phase review (step 4) and the push/PR (step 5) were not yet done when this SOP was written; update this row with the CI result when the PR is open |
| Live captures and FE guide | Task 18 (staging) SKIPPED by the owner 2026-11-12; local captures only, staging verified by the owner clicking through. Staging has `CUSTOMER_FRONTEND_URL` set so `share_url` is populated there. Local draft captures exist for the guide (`docs/captures/**`), written by a separate agent |
| **Not exercised live** | Production proxy behaviour of the permalink IP limiter; the Redis fail-open path; the CDN 60 s edge behaviour; the `explore_b2_reactions` migration under production lock contention; the web-chat attribution on the production widget/chat build (only after the chat app ships the sending code) |

### Performance after reactions (the p95 < 150 ms budget is NOT met; decision in the B1 SOP)

Evidence: `docs/sop/evidence/explore_b1_perf.txt`, section "AFTER REACTIONS (Task 14)". Seed: B1's (10,000 listed tenants, 10,001 customers, about 100,000 follows, 500,000 sessions, about 13,000 visible posts) plus **200,000 reactions** (70% positive, 10% neutral, 10% downvote, over 30,000 posts, about 6.7 per post: far denser than production), one call per customer for 50 customers, laptop with Docker Postgres and other sessions running.

| Run | Businesses p50 / p95 / max | Posts p50 / p95 / max |
|---|---|---|
| A: positives query uncached | 58 / 219 / 303 ms | 458 / 678 / 814 ms |
| B: 60 s cache of the quality inputs added (machine visibly slower during this run) | 174 / 376 / 953 ms | 334 / 1,167 / 1,677 ms |

Honest caveats. The two runs are noisy and **not comparable to each other** (the `conversation_sessions` scan alone varied 49-83 ms between runs); read the shape, not the digits. Run B is the committed code and was slower only because the machine was; **no clean run on an idle machine exists**. Both runs are above the budget and above the B1 post-optimisation numbers (businesses p95 167, posts p95 405), so the reaction terms cost real time on the posts column at this seed. EXPLAINed afterwards on the same seed: popularity reaction arm about 16 ms (seq scan, 23% of the table); quality positives per post about 89 ms cold (customer-independent, hence the 60 s cache); followers of tenants with positives about 18 ms; reaction affinity for one customer 0.08 ms (uses `ix_channel_post_reactions_customer_updated`); the `NOT EXISTS` downvote check about 21 ms in the post candidates. Cold cost per 60 s per process is popularity about 130-170 ms plus quality about 110 ms; warm calls skip both. The lead accepted the budget miss for B1 (2026-11-12); the same acceptance and the action threshold apply here (see the B1 SOP, "Performance"). The quality query reads the whole post window rather than candidate ids on purpose; a deviation recorded in the Task 14 report.

## Operate / roll back

**Order.** B2 is stacked on B1: merge B1 PR #236 first, rebase B2 on `develop`, open/merge B2. After merge, staging CD runs `explore_b2_reactions` (read the CD log: migration applied, `alembic heads` single head, API healthy). Then Task 18 staging captures. Production is one promotion `develop` to `main` carrying B1 and B2 (or B1 alone if B2 slips; nothing in B1 imports B2). After promotion verify: health, `alembic heads` single head, `PUT .../reaction` on a visible post answers `200` with the engagement object, `GET /api/v1/public/channels/{id}` answers `200` for a listed post and `404` for an unlisted one.

**Production caveat (decision 7).** Reactions and the permalink are live from deploy. Privacy wording (gate G1) is the owner's and must be published at or before promotion; to hold reactions until then set `EXPLORE_INTERACTIONS_ENABLED=false` and restart before promoting. Attribution is not gated: the backend must be live **before** the chat app sends `explore_channel_post`.

**Rollback ladder (cheapest first):**
1. Chat build flags off (`NEXT_PUBLIC_EXPLORE_B_INTERACTIONS`, `NEXT_PUBLIC_EXPLORE_B`): the chat falls back to the Phase A endpoints; no backend change.
2. `EXPLORE_INTERACTIONS_ENABLED=false` + restart: reaction PUT/DELETE and the permalink answer `404 Not Found`, `share_url` becomes `null`; **all rows stay**; ranking keeps reading existing reactions; Clear, retention, purge and cascade keep working. (Setting `EXPLORE_EVENTS_ENABLED=false` is the separate B1 switch.)
3. Revert the code: safe on its own (the table is additive and unused by old code). Note the detail endpoint then loosens again (F-1) and web chat attribution stops being stored.
4. `alembic downgrade -1` (B2 only): **destroys every reaction**; only if the migration itself is faulty, after a `pg_dump` of `channel_post_reactions`. Downgrading further drops `explore_events` too (the B1 SOP).
If a privacy concern arises: flip both flags off and restart, then decide with the owner whether to truncate `channel_post_reactions` / `explore_events` (a manual, owner-approved step).

**Config/env:** one boolean, `EXPLORE_INTERACTIONS_ENABLED` (default `True`), plus the existing `CUSTOMER_FRONTEND_URL` (must be set for `share_url` to be non-null). Nothing secret, no new dependency.

## Follow-ups

- **Owner:** publish the privacy wording (gate G1, draft above); confirm no encrypted env sets either flag false unintentionally; record the attribution **deploy date** in the line above at promotion; flip staging/production as decided.
- **Ops:** confirm how the production API is launched (`uvicorn --proxy-headers` / trusted proxies) so the permalink limiter's key is the visitor and not the proxy.
- **FE guide:** B2 sections are from local captures (Task 18 staging run skipped by the owner; the staging-mode script `scripts/capture_explore_staging.py` stays committed for later). The FE must escape `excerpt`/`title` in OG tags, treat a reaction 404 as "no longer available", hide Share when `share_url` is `null`, never show neutral/downvote counts, and say in copy that Clear does not remove reactions.
- The F-2 `ACTIVE` filter on `personal-businesses` and the public profile.
- **Query-count test guard** for `engagement_for` (assert the counter is greater than zero) and the Task 13 minors in the ledger.
- **B3:** tenant-level `interaction` (downvote) penalty (decision 2), `seen_penalty`, `quality` from impressions, tenant post stats. `tenant_popularity_daily` only if the cache is not enough.
- **Perf:** production p95 monitoring from the `explore_ranked` log line; planned SQL pre-score fix and index if the threshold fires (B1 SOP).
- **Customer account deletion project** (with account consolidation): the future purge must call `delete_customer_explore_data` (events and reactions); the FK cascade is the backstop.
- **Daily per-customer event cap** (B1 accepted risk) still open.
