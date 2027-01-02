# Luran backend — master build checklist

Legend: `[x]` done and verified, `[ ]` not done. Status per module: DONE / IN PROGRESS / PLANNED.
**Scope note:** this file was created on 2026-10-27 by the WhatsApp spike. It currently maps the WhatsApp, Activation, Plan entitlements and Referral program modules. Earlier modules (chat, flows, voice, tickets, billing, etc.) are tracked in `docs/sop/` and `docs/superpowers/plans/` and are **not yet reconciled here**; do that in a dedicated pass rather than guessing status.

Snapshot (Free tier, 2026-12-08): **LIVE IN PROD.** Backend [#270](https://github.com/innocent98/luranai-api/pull/270) merged to `develop`, promoted in [#272](https://github.com/innocent98/luranai-api/pull/272) (`main` = `80ba195a`); prod CD run `48091380489` green, `fr10_free_tier` ran and moved **14** `trial_expired` tenants to Free (staging: 1), no fr10 WARNING; prod `GET /api/v1/subscription/plans` lists Free first with the agreed caps (50 conversations/month, 450 tokens, 2 sources / 10 MB, 1 WhatsApp number). Dashboard [luran-dashboard#172](https://github.com/innocent98/luran-dashboard/pull/172) → staging, promoted in [luran-dashboard#173](https://github.com/innocent98/luran-dashboard/pull/173) (`main` = `0016001e`), Vercel prod green, www.luranai.com/pricing shows the Free card. Remaining: widget/chat 402 copy polish and the deferred follow-ups below.

Snapshot (Dependency bumps, 2026-12-08): the safe part of Dependabot #269 (20 of 24 bumps; openai 3.60, fastapi 0.165, black 26 + an 18-file reformat), PR [#271](https://github.com/innocent98/luranai-api/pull/271) merged to `develop` and in prod with #272 (2026-12-08); #269 closed as superseded; held back: bcrypt 5 + passlib 1.9 (password-hashing migration), ruff 0.17 (UP042 on 62 `(str, Enum)`), sqlalchemy 2.1 (test-harness breaks); see `docs/sop/dependency_bumps_2026_12.md`.

Snapshot (CD cleanup, 2026-12-08): staging and prod deploys run only `alembic upgrade head`; the five one-off encryption backfills are no longer re-run on every deploy (scripts kept for a pre-encryption restore runbook); branch `chore/cd-drop-oneoff-backfills`, PR to `develop` open, NOT merged; see `docs/sop/cd_drop_oneoff_backfills.md`. Prod untouched.

Snapshot (Dependency vulnerabilities, Trivy on the tracked lock): branch `chore/dependency-security-updates` (2026-11-12), PR to `develop`, NOT merged; pillow 13, starlette 1.10 / fastapi 0.133, python-multipart 0.0.33, cryptography 50, PyPDF2 replaced by pypdf; 78 of 80 alerts cleared (local Trivy on the new lock); `python-jose` (critical, no fix) and `ecdsa` (no fix) remain, proven unreachable, owner decision open (dismiss or PyJWT migration); see `docs/sop/dependency_vulnerability_triage_2026_11.md`. Prod untouched.

Snapshot (Activation module): backend (#158) and dashboard (#89) merged to develop/staging and running on staging 2026-10-28; prod NOT promoted.

Snapshot (Plan entitlements): backend #159 + dashboard #90 merged and running on staging; Lite Paystack plans edited to 15,000 / 150,000 in staging AND prod by Adebayo (codes unchanged); test-mode Lite checkout on staging and the Growth-override read-only prod check still owed before promotion.

Snapshot (Explore B1 + B2 backend, 2026-11-12): B1 (ranking, events, Clear activity, retention) PR #236 open to `develop`, not merged, Tasks 1-9 done; B2 (reactions, engagement, permalink, attribution fix) built on `feature/explore-b2-backend`, Tasks 11-16 done and reviewed, Task 17 in progress, Task 18 pending; both flags default ON (kill switches); contract `explore-b1b2-v1`; migrations `explore_b1_events`, `explore_b2_reactions`; prod untouched.

Snapshot (Explore B0, location data backend): built on `feature/explore-b0-location-backend` (2026-11-09), contract `explore-b0-v2`; Tasks 1-10 done and reviewed (db-ops on the migration, Opus on Tasks 7 and 8; live captures 79 + index at `4846c47` and FE guide at `a8b22f4` against the running app; row-level CD run passed); whole-phase checks + PR (Task 11) NOT done; PR not yet opened, nothing merged; migration `explore_b0_location`; prod untouched.

Snapshot (Sidecar on staging): deployed and healthy on staging since 2026-10-28 (CD gate + smoke PASS); prod has NO sidecar yet (the production wiring is built on branch `feature/sidecar-production-deploy`, PR to `develop`, 2026-10-29, nothing run on the VPS; see the "Sidecar on production" section); see `docs/deployment/prod-release-plan-2026-10.md`.

Snapshot (Referral program): backend Tasks 1-10 built and tested on branch `feature/referral-backend` (2026-10-29); PR to `develop` NOT yet opened, whole-branch CI parity still owed (the final Opus review ran and its findings are fixed, 2026-10-29); payouts default to the `manual` provider; dashboard stream, `luran_ref` cookie script, login-page fallback, privacy-policy text and a Paystack test-mode transfer run are NOT done. Counts for this module (2026-10-29): 26 ticked, 23 open (see its section). Prod untouched.

Snapshot (WhatsApp contact exclusion, T15): backend built on `feature/whatsapp-contact-exclusion` (2026-10-29), PR to `develop` open, NOT merged; migration `wa40contactexclusion`; per-connection list of ignored contacts (webhook + worker + sender checks), live-verified against the running app with the fake sidecar; dashboard UI is a separate PR; gate for the public `WHATSAPP_ENABLED` flip. Production untouched.

Snapshot (Offerings catalog, S1 backend core): built on `feature/offerings-backend-core` (2026-10-31), draft PR #195 to `develop`, NOT merged; migration `of10offerings` (tables + plan limits, frozen at T1); REST API, photos, import, confirm/settings/Not-found, lead `interests`; live-run against the real app with a stand-in Cloudinary and moderation; the AI path (S2) is built on `feature/offerings-ai-grounding` (draft PR #197, stacked, not merged, Opus reviews of the guard and the cart/quote still to come); dashboard (S3), item cards (S4a) and WhatsApp photos (S4b) are NOT built. Prod untouched.

Snapshot (Sales quote email to the visitor): built on `feature/sales-quote-visitor-email` (2026-10-31), PR to `develop` open, NOT merged; migration `qv10quotevisitoremail`; rep alert now shows email/phone/channel/total/items; the quote PDF is emailed to the visitor (auto-send, capped per address/tenant/conversation/IP) and the AI can no longer promise an email; live-run against the real app with Mailpit; Offerings (S2) quotes not wired yet. Prod untouched.

Snapshot (Conversation limit numbers): built on `feature/conversation-limit-numbers` (2026-10-29), PR to `develop` open, NOT merged; migration `cl10conversationlimits`; two owner decisions open (Growth prod tenant, the 10,001-24,999 gap); prod untouched.

Snapshot (Conversation counting): built on `feature/conversation-counting-window` (2026-10-29), PR to `develop` open, NOT merged; 6-hour same-conversation window + one shared limit check; no plan numbers changed, no migration; `luran-chat` must adopt a changed `session_id`. Prod untouched.

Snapshot (WhatsApp enabled by default in code): `WHATSAPP_ENABLED` now defaults to true (owner decision 2026-11-09; WhatsApp is live in production since 2026-10-30); unset + no sidecar configured stays off, explicit `false` is still the kill switch; PR to `develop`, NOT merged; SOP `docs/sop/whatsapp_enabled_default_on.md`.

Snapshot (WhatsApp default-on): backend built on `feature/whatsapp-default-on` (2026-10-29), PR to `develop` open, NOT merged; owner reversed the per-tenant grant (WhatsApp is now plan-driven for all tenants, `WHATSAPP_ENABLED` stays the prod kill switch, default false); capacity alert emails `PLATFORM_ALERT_EMAILS`. Dashboard work, production sidecar, `PLATFORM_ALERT_EMAILS` value and the pre-deploy override count are open. Prod untouched.

Snapshot (WhatsApp module): spike, build, sidecar, dashboard, media and rating ALL merged to develop/staging; deployed on STAGING and live-tested with real phones 2026-10-28 (text, images both ways, escalation + agent app, join line, rating reply, resolve notice). Production NOT touched: see `docs/deployment/prod-release-plan-2026-10.md`.

Snapshot (WhatsApp media + rating): backend #168 (`c9cc846`) and sidecar #167 (`93154b6`) merged and deployed on staging 2026-10-28; live-proven on real phones the same day (image with and without caption to the AI, customer image to the agent app, agent image to WhatsApp, rating request + `5` recorded, resolve notice). Voice notes, video, documents, stickers still unsupported.

## Activation (signup -> first value) — IN PROGRESS (backend built, PR open to `develop`, not merged; dashboard track in flight)
Why: 2026-10-27 prod aggregates: 13 tenants, 0 payments, 0 of 12 trials ever uploaded a KB, 6 of 10 expired trials never had a conversation. Docs: SOP `docs/sop/activation_onboarding_backend.md`; FE guide `docs/fe-integration-guide-onboarding.md`; captures `docs/fe-integration-captures/activation/`. Branch `feature/activation-onboarding-backend`.

### A. Knowledge upload traps (each reproduced with a failing test first)
- [x] Text upload wrote rows but no vectors: root causes found and fixed (invalid `<uuid>_<n>` point ids, collection never ensured, swallowed `upsert_vector` failure); text path and worker now share `embed_and_store_chunk`
- [x] Short documents work (any text >= 20 chars becomes a chunk; the old chunker dropped the only/final chunk under 60 tokens); below 20 chars -> 422 `document_too_short` before any source exists
- [x] Chunking quality: per-topic chunks (paragraph / Q&A / heading), tiny pieces merged, nothing dropped; threshold 0.35 unchanged. Eval (`scripts/kb_retrieval_eval.py`, real embeddings): 3/8 -> 8/8 and 7/8 -> 8/8 questions answered. Existing KBs untouched (re-index = delete + re-upload)
- [x] Qdrant collection ensured idempotently (race-tolerant) before every ingestion
- [x] FAILED/INACTIVE sources never count toward the cap (pinned by tests); worker crash no longer leaves a PROCESSING source holding a slot
- [x] `failure_reason {code,message}` on sources and job status; `no_text_extracted`, `embedding_failed` (502), `vector_store_unavailable` (503)
- [x] Re-uploading identical content no longer crashes (found by the live run) and replaces the older copy on both paths

### B. Onboarding status and widget-seen
- [x] `GET /api/v1/tenant/onboarding` (knowledge verified against the vector store, widget, test conversation, `ai.blocker` precedence)
- [x] Widget-seen tracking on the public config fetch (hostname only, 10-minute throttle, ignore list `WIDGET_SEEN_IGNORED_HOSTS`)
- [x] Migration `act10onboarding` (single head, `lock_timeout`, up/down proven on scratch Postgres)
- [x] Tenant isolation tests + live proof (tenant B sees zeros; B cannot upload into A)
- [x] Opus security review of the new endpoint and what widget-seen stores (see SOP): no isolation break; text-upload guards added after it (cap, subscription, rate limit, 10 MB)

### C. Consent copy
- [x] Approved copy + `CONSENT_VERSION` `2026-10-28-draft2`; tests updated

### Delivery
- [x] FE integration guide with live captures (36) and an honest verification table
- [x] Local CI parity (ruff 0.8.6, black 24.10.0, full pytest, SQLite regression job)
- [ ] PR merged to `develop` (lead, after review)
- [ ] Dashboard activation UI against this contract (separate session)
- [ ] Verified on staging (nothing here has run on staging or prod)

### Deferred follow-ups (Activation)
- [ ] Repair legacy sources (ACTIVE, rows but no vectors) by re-embedding from `knowledge_chunks.content`, if any exist in prod
- [ ] Text upload now has the cap/subscription/rate-limit guards but no storage-MB check; a hard per-source chunk cap or separate query-embedding limiter would remove the remaining shared-limiter risk
- [ ] Reaper for sources stuck in PROCESSING after a hard-killed worker
- [ ] Route the text upload through the job queue (it embeds inside the request)
- [ ] Align `KnowledgeChunk.vector_id` model nullability with the database
- [ ] Widget-seen: add any dashboard/preview hostnames to `WIDGET_SEEN_IGNORED_HOSTS` in each environment

## WhatsApp channel (quick connect) — IN PROGRESS (spike + plan merged; backend demo slice built, awaiting merge; sidecar + dashboard in flight)
Docs: spike `docs/sop/whatsapp_pairing_spike.md`; plan `docs/superpowers/plans/2026-10-27-whatsapp-channel-backend.md`; option B memo `docs/whatsapp-option-b-decision-memo.md`.

### Spike and research (2026-10-27)
- [x] Pairing code proven live with Baileys 7.0.0-rc14 on a dedicated test number (code in 23 ms, linked, restart-survival 3.0-3.8 s, unlink detected ~0.3 s)
- [x] Signed (HMAC) webhook, inbound text + image bytes, reply delivered to phone, encrypted-at-rest creds
- [x] Evolution API and WAHA checked: pairing code present in source/docs (not run live)
- [x] Supply-chain vetting of Baileys and new deps
- [x] RAM per session measured for ONE session (~128-152 MB)
- [ ] RAM for N sessions in one process, 24 h stability (plan task T12)
- [x] Option B research, official NGN rate card, cost scenarios (memo)

### Backend demo slice (branch `feature/whatsapp-channel-backend`, text only, fake sidecar) — built 2026-10-27, PR open
- [x] T1 Channel abstraction (`app/channels/`: types, registry, `linked_device` sidecar client, `cloud_api` stub slot)
- [x] T2 Migration `wa10whatsapp` + models + enums + capability columns (single head; upgrade/downgrade proven on scratch Postgres)
- [x] T4 Connection endpoints + consent (versioned DRAFT text) + gating (`can_use_whatsapp`, `max_whatsapp_numbers`, `WHATSAPP_ENABLED`) + capacity guard (`WHATSAPP_MAX_CONNECTIONS`) + pairing code never stored/logged
- [x] T5 Signed inbound webhook + dedupe + arq bridge into `send_message` + session rotation + 402 path + `source='whatsapp'` actually persisted
- [x] T7 (text only) Outbound sender (hard stop, reply-only, retry/backoff) + single `fanout_event` hook
- [x] T9 (status only) `session.status` handling, kill switch, per-connection `ai_enabled`
- [x] Owner-types-from-phone pause (amendment a) and capacity guard (amendment b)
- [x] Account purge deletes WhatsApp rows; sidecar sessions logged out (best effort) before a tenant purge
- [x] Fake sidecar (`tests/fakes/fake_sidecar.py`) + live capture harness; FE guide with live captures; SOP
- [x] Live end-to-end against the REAL sidecar and a real phone, run locally 2026-10-27 (SOP `docs/sop/whatsapp_live_e2e.md`); NOT yet on staging (sidecar not deployed there)
- [x] Opus security review of the backend slice done; HIGH/MEDIUM findings fixed (see SOP); LOW leftovers listed as follow-ups
- [x] Lead merge (luranai-api #153, `31ce21b`, 2026-10-27)
- [x] Consent wording replaced 2026-10-28 with the copy Adebayo specified (`CONSENT_VERSION` `2026-10-28-draft2`; no "unofficial"/fear wording; old version rejected). The version string still says `draft2`; bump it whenever the text changes (activation track, PR open)

### Media + rating, backend half (branch `feature/whatsapp-media-rating-backend`) — built 2026-10-28, merged as #168, live-proven on staging 2026-10-28
Docs: SOP `docs/sop/whatsapp_media_and_rating.md`; FE guide `docs/fe-integration-guide-whatsapp-channel.md` section 8; captures `docs/fe-integration-captures/whatsapp-media-rating/`; contract `docs/specs/2026-10-28-whatsapp-media-rating-contract.md` (outside the repo).
- [x] Inbound image: sidecar media fetch (streamed, capped, size + sha256 + mime check) -> shared image pipeline (`screen_image_bytes` / `store_screened_image`, fail-closed moderation, Cloudinary, 30-day retention) -> AI with vision
  - [x] Store-only (no AI) when owner-paused, AI off, escalated or an agent is assigned; fanned out to agents
  - [x] Moderation block: nothing stored, one fixed sentence, never the reason; unreadable / oversize / sha mismatch / expired media: placeholder + polite reply
  - [x] Plan/subscription + conversation-cap guard before any fetch, moderation or upload; redelivery is a no-op
- [x] Fallback fix: the "text only" reply fires only for `kind:"other"` and only when no human owns the chat
- [x] Outbound agent images via sidecar `send {image}` from our own stored Cloudinary URL (id-only jobs, host allowlist, 400/413/415 permanent)
- [x] Rating request forwarded to WhatsApp (`rating_requested` frame), remembered on the chat (migration `wa20ratingreply`), `1`-`5` reply recorded through `ReviewService` (same attribution as the widget), single thank-you, replay/expiry/foreign-request safe
- [x] Fake sidecar media endpoint + image send; stubs for moderation/Cloudinary; live capture rig
- [x] Join line on takeover (`You're now chatting with <first name>.`, once per agent, skipped while owner-paused) — Adebayo's decision 2026-10-28
- [x] Opus security review: NO BLOCKERS; findings 1, 2, 4, 6, 7, 9 fixed; 3, 5, 8, 10, 11 listed in the SOP as follow-ups
- [x] Live staging run with the real sidecar and a real number: image both ways, caption to the AI, rating reply, join line, resolve notice (Adebayo, 2026-10-28)
- [ ] Live: a voice note / sticker while a human owns the chat (placeholder shown to agents, no reply) — not yet exercised

### Sidecar demo slice (branch `feature/whatsapp-sidecar`, text only) — built 2026-10-27
- [ ] T3 Sidecar (multi-session, PG encrypted store, lease, restore, signed events, compose, CI job) — **built, PR open `feature/whatsapp-sidecar`; fake-socket + real Postgres/Redis tests green; NOT yet proven live** (SOP `docs/sop/whatsapp_sidecar.md`)
  - [x] Multi-session manager, one Baileys socket per `session_key`, exact pin 7.0.0-rc14, `npm ci --ignore-scripts`
  - [x] AES-256-GCM auth store in Postgres (`whatsapp_sidecar` schema), per-session HKDF key, AAD-bound rows, batched write-behind, wipe on logout
  - [x] Redis single-writer lease (token, heartbeat, fail closed, no wipe without a confirmed 401 under lease)
  - [x] Staggered, capped boot restore; graceful SIGTERM (flush, close, release)
  - [x] Reply-only sends (24 h window, persisted), read receipt + composing + jittered delay, token bucket + daily cap, serialised
  - [x] Owner detection: `message.outbound_external` for fromMe messages not sent via `/send`
  - [x] Signed webhooks (ordered, retried, idempotent delivery id), no text/phone/code in logs
  - [x] Capacity guard (`MAX_SESSIONS`, `RSS_REFUSE_MB`) + `GET /health`
  - [x] Dockerfile (node 22.23.4 slim, non-root), `docker-compose.whatsapp.yml` (512m, no published port), CI job `whatsapp-sidecar`
  - [x] Opus security review of store, lease, webhook signing, API auth
  - [x] Live pairing through the new multi-session code (2026-10-27, local, one session; pair, KB answer, photo fallback, owner pause, unlink all proven)
  - [ ] N-session RAM soak — **tooling + runbook built 2026-10-28 (`test/whatsapp-sidecar-soak`, SOP `docs/sop/whatsapp_sidecar_soak.md`); the real run is NOT done** (needs 6 dedicated test numbers + a person with the phones)

### Sidecar on staging (branch `feature/sidecar-staging-deploy`, PR to `develop`) — built 2026-10-28
Docs: plan `docs/superpowers/plans/2026-10-28-sidecar-staging-deploy.md` (evidence, budget, owner runbook); SOP `docs/sop/whatsapp_sidecar_staging_deploy.md`. Production untouched.
- [x] Read-only investigation of the real host (limits, usage, networks, redis/db flags, project labels, env names) — 2026-10-28
- [x] Decisions: sidecar bypasses pgbouncer; dedicated least-privilege Postgres role; Redis logical DB 1; sidecar-only secrets kept out of the api env; staging api floor 768 MiB
- [x] Sidecar compose service hardened (384m, no swap, 0.5 CPU, read-only, caps dropped, no ports, log cap) + one-shot DB role init
- [x] `scripts/prepare_staging_whatsapp_env.sh` (gate, split, api floor), `smoke_whatsapp_sidecar.sh`, `generate_whatsapp_staging_secrets.sh`, `whatsapp_sidecar_db_init.sql`
- [x] `cd.yml` staging-deploy steps (skip when names are missing; `continue-on-error`); `docker.yml` GHCR image job; `ci.yml` image build check
- [x] Local validation: actionlint, yaml, shellcheck, `docker compose config`, production-job byte identity, 5 env fixtures, full local rehearsal (7/7 smoke PASS)
- [ ] PR reviewed and merged by the lead (merging deploys staging; safe before secrets: skip path)
- [ ] Owner: generate and back up secrets; add names to `.env.staging.enc` (after the PR is merged); PR + merge
- [x] First real CD run with the sidecar enabled: health + smoke PASS on the VPS (manual dispatch 2026-10-28; again after #167/#168, run 40713708796)
- [ ] Owner: `can_use_whatsapp` + `max_whatsapp_numbers` for ONE staging tenant; confirm `AGENT_ALERT_ENABLED` + Firebase project; install the staging-API Android build
- [x] Live test: pair test number on staging, escalation rings the agent app, agent reply reaches WhatsApp (2026-10-28)
- [ ] Record `rss_mb` at 0/1/2 sessions (one session: ~111 MB of the 300 MB refuse limit on the last smoke)

### Remaining build tasks (plan section 11)
- [ ] T6 Structured-message text renderer
- [ ] T7 (rest) Outbound pacing is sidecar-side; image send (sidecar side built 2026-10-28, not proven live, see T8)
- [ ] T8 Media in/out — **sidecar half built 2026-10-28** (branch `feature/whatsapp-media-sidecar`, PR to `develop`, tests green, NOT proven on a real phone): inbound image download + bounded in-memory store + `GET /sessions/{key}/media/{id}`, outbound `image:{url,caption}` with SSRF-guarded fetch; backend half is a parallel track (SOP `docs/sop/whatsapp_sidecar.md` "Images")
  - [x] Sidecar: inbound jpeg/png/webp/gif download (10 MB cap on received bytes), `media_too_large` / `media_unavailable` skips
  - [x] Sidecar: media store (10 min TTL, 8/session, `MEDIA_STORE_MAX_MB`, per-session isolation, cleared on logout)
  - [x] Sidecar: outbound image send (allowlist, pinned DNS, no redirects, 10 s, 10 MB, type + magic bytes), same pacing/caps as text
  - [x] Compose: `/tmp` tmpfs 32m, `MEDIA_*` env passthrough
  - [x] Live: real-phone image in and out (2026-10-28)
  - [ ] Live: >8 MB image on the 32m tmpfs, `rss_mb` with images
  - [x] Backend half (fetch from sidecar, vision pipeline, forward agent images) — #168, live-proven 2026-10-28
- [ ] T9 (rest) Disconnect/plan-limit email alerts, first-responder override per connection
- [ ] T10 Dashboard Channels -> WhatsApp (luran-dashboard repo; dashboard track)
- [ ] T11 FE integration guide re-capture against the real sidecar
- [ ] T12 Soak and deploy-restore drill
  - [x] Soak harness: collector (`/health` + container cgroup memory + step marker to CSV), analysis with recommended limits, image generator, fake-socket dry run; 27 unit tests on synthetic CSV fixtures; probe verified inside `node:22.23.4-slim` under cgroup v2 — 2026-10-28, SOP `docs/sop/whatsapp_sidecar_soak.md`
  - [x] Runbook with exact commands (baseline, 1/2/4/6, text load, image burst, 24 h hold, restart storm)
  - [ ] RUN on staging: baseline at 0 sessions
  - [ ] RUN: marginal RSS at 1 / 2 / 4 / 6 paired test numbers
  - [ ] RUN: image burst at the highest N (inbound photos; outbound 9.5 MiB if the product allows)
  - [ ] RUN: idle hold, 1 h and 24 h marks
  - [ ] RUN: reconnect storm (restart), time to all sessions restored + peak RSS
  - [ ] Attach the report to the memory snapshot SOP; then size the production sidecar (limit, `MAX_SESSIONS`)
  - [ ] Deploy-restore drill (separate from the RAM soak)
- [ ] T13 Opus security review of the sidecar + beta fixes (backend demo review is done, see SOP)
- [ ] T14 Option B Cloud API adapter (blocked on Meta Tech Provider approval)
- [x] T15 Per-connection contact exclusion list (AI never answers personal contacts): backend built 2026-10-29 on `feature/whatsapp-contact-exclusion`, PR to `develop` open, NOT merged. SOP `docs/sop/whatsapp_contact_exclusion.md`, FE guide `docs/fe-integration-guide-whatsapp-exclusion.md` (live captures). Gate for the public `WHATSAPP_ENABLED` flip.
  - [x] Model + migration `wa40contactexclusion` (additive, reversible, single head)
  - [x] Peppered-HMAC entries (phone + learned LID), encrypted mask/label, no full number stored
  - [x] CRUD: add / bulk (partial success) / list (paged) / remove; plan-gated add; tenant-scoped
  - [x] Drop before any side effect: webhook, worker (`dropped_excluded`), sender (queued replies, agent takeover)
  - [x] Tests: SQLite + real Postgres + migration round trip; live-verified webhook and worker drops
  - [ ] Dashboard UI (luran-dashboard, separate PR; needs listed in FE guide section 8)
  - [ ] Known gap: first message from an excluded contact whose LID has no resolvable number (see SOP follow-ups)

### Option B (Meta) track — owner actions
- [ ] Meta Business portfolio + Business Verification (Adebayo)
- [ ] Meta app (Business type, WhatsApp use case) + App Review videos + privacy/ToS URLs
- [ ] Separate +234 test number and USD card; Coexistence test on +234
- [ ] Legal read on Terms 4.1(c) and 4.7

## Plan entitlements (pricing and gates) — IN PROGRESS (backend built, PR open to `develop`, not merged; dashboard track in flight; prod untouched)
Why: plans differed only by volume plus five flags; the sales agent, Slack/CRM, recording, ratings export and WhatsApp numbers were not tied to plans, and limits lived in two tables that had drifted. Matrix approved 2026-10-28 (Lite 15,000 naira). Docs: SOP `docs/sop/plan_entitlements.md` (includes the Paystack owner-action list); FE guide `docs/fe-integration-guide-entitlements.md`; captures `docs/fe-integration-captures/entitlements/`; spec `docs/superpowers/specs/2026-10-27-pricing-and-entitlements-design.md`. Branch `feature/plan-entitlements-backend`.

- [x] One definition of the plan rows: `app/services/plan_catalog.py` (seed and migration agree; `features` strings generated from the capabilities)
- [x] New gate columns on `subscription_plans` AND `tenant_capabilities` (`can_use_sales_close`, `can_use_crm_notifications`, `can_export_ratings`; plan-driven `can_use_screen_recording`, `max_whatsapp_numbers`)
- [x] Parity test: plan columns vs capability columns vs pricing/tenant schemas
- [x] ONE resolver `get_entitlements(tenant)` (plan, then `override_flags`, then promo grant tier) used by every gate and the endpoint
- [x] Alembic `ent10entitlements`: idempotent, reversible, tenant backfill, Growth override tenant ends with everything on (proved on a scratch Postgres, upgrade / downgrade / upgrade)
- [x] Gate: meeting booking + quotes (config save, public meeting endpoints, chat offer/quote branch, sales prompt)
- [x] Gate: Slack + CRM (config save, dispatch, queued worker jobs)
- [x] Gate: screen recording (sign, register, send, widget configs) now plan-driven
- [x] Gate: ratings breakdown (admin list, analytics agent table) + new CSV export `GET /reviews/session/export`; agent self-view and rating collection stay open
- [x] AI actions limit and lookup chains read the resolver; WhatsApp numbers plan-driven (grant stays platform-only)
- [x] Downgrade conflicts for sales options, Slack/CRM and WhatsApp numbers
- [x] `GET /api/v1/tenant/entitlements` (any tenant user, own tenant only)
- [x] Lite price 1,500,000 kobo (annual 15,000,000); docs that state prices updated
- [x] FE guide with live captures; SOP
- [ ] Paystack: create the Lite 15,000 monthly/annual plans and point the env at them BEFORE the new price reaches prod (owner action, see SOP)
- [ ] Chat sales branch and the queued-worker paths verified with a real LLM / real Slack (unit/integration tests only)
  - 2026-10-30: re-run end to end locally on the real code with a stand-in LLM, local Slack/CRM receivers and a mail stub: 69/69 live checks + 396 tests pass (SOP `docs/sop/sales_agent_smoke_2026-10-30.md`). Still open: real model, real Slack/CRM/inbox, staging/prod. Defects from it: quote PDF naira box, lead score not sticky and rep-email CTA `#` are fixed in PR #194 (pending merge, SOP `docs/sop/sales_quote_pdf_score_link_fixes.md`); still open: WhatsApp does not carry the quote card/picker (catalog plan). 2026-10-31: the missing visitor email for quotes is built in `feature/sales-quote-visitor-email` (see its section).
- [ ] Dashboard: lock badges, upgrade prompts, 403 `feature_not_in_plan` handling (separate track)
- [ ] Docs site and public pricing page copy (after prod promotion)
- [ ] Prod promotion (migration + seed review) — lead / Adebayo

## Sales quote email to the visitor — IN PROGRESS (built 2026-10-31, PR open to `develop`, not merged; prod untouched)
Why: owner's prod test: the AI asked "should I email it to you?", the visitor said yes, nothing arrived (no code path emailed a visitor), and the rep alert showed only a name. Docs: SOP `docs/sop/sales_quote_visitor_email.md`; FE guide `docs/fe-integration-guide-sales-quote-email.md`; captures `docs/fe-integration-captures/sales-quote-email/`. Branch `feature/sales-quote-visitor-email`.
- [x] A. Rep alert (email, Slack, in-app) carries visitor email, phone, name, company, channel, total with currency symbol, quote lines, dashboard link; everything escaped; email still sent when the PDF fails
- [x] B. `send_visitor_quote_email` ARQ job: body + PDF, tenant name in subject/From, Reply-To the rep address, plain (no links/images/tracking); log event `quote_emailed_visitor`; idempotent (one per quote, ARQ job id, row lock)
- [x] B. Consent/abuse design: auto-send (not an explicit-yes field), kill switch, per-quote, per-tenant 50/day, per-address 3/24 h across tenants (`+tag` folded), per-conversation 3/24 h, per-IP 10/24 h; masked address in the reply (code-written)
- [x] C. Guard: prompt rule 12 + code filter removes model "I'll email it" sentences on every reply path; test that no reply path promises an email when none will be sent
- [x] `EmailService` optional `reply_to` / `from_name` with header-injection guard; migration one head, round trip on scratch Postgres
- [x] Live run (real API, worker, Postgres, Redis, Mailpit; model stood in) with captures
- [x] Follow-up from the owner's staging test (2026-10-31, branch `fix/sales-quote-email-followup` + `luran-chat` `fix/quote-card-emailed-state`): card keeps the email prompt after the send -> additive `meta.quote.emailed/emailed_to/email_offer` + `meta.quote_emailed_to`, card shows `Sent to <masked>`; second "Yes, email me" echoed the full address -> addresses scrubbed from every model reply, code-written `already` sentence; SOP section "Follow-up", FE guide section 8, live captures `followup/`
- [ ] Follow-up PRs merged and deployed (lead); owner re-test on staging (real model, mobile)
- [ ] Real model on staging: confirm the strip filter covers its real phrasings; real inbox/SMTP check
- [ ] Offerings (S2) quote path: call `email_quote_to_visitor` after `issue_quote` and keep the reply guard (lines in the SOP)
- [ ] Prod promotion — lead / Adebayo

## Referral program (marketer recruits) — IN PROGRESS (backend built 2026-10-29, PR not yet opened; dashboard stream and owner actions open; prod untouched)
Why: Luran wants marketers and influencers to bring businesses, paid a one-time 5,000 naira only after the referred tenant's first successful payment (zero up-front cost; prod has 13 tenants, 0 payments, ~1.6 signups a month). Docs: SOP `docs/sop/referral_program_backend.md`; FE guide `docs/fe-integration-guide-referral.md`; captures `docs/fe-integration-captures/referral/` (78, from `scripts/capture_referral.py`); spec `docs/superpowers/specs/2026-10-28-referral-program-design.md`; plan `docs/superpowers/plans/2026-10-28-referral-program-backend.md`. Branch `feature/referral-backend` (migration `ref10referral`, down_revision `wa20ratingreply`). PR: [innocent98/luranai-api#174](https://github.com/innocent98/luranai-api/pull/174).

### Task 1 prerequisite: idempotent `charge.success` (money path the reward hangs on)
- [x] `_handle_charge_success` returns `already_processed` for a settled reference under a row lock (no second upgrade, history row or `paid_at` overwrite) — `fix/charge-success-idempotent`, PR #173 (CI green 2026-10-29); also cherry-picked into the feature branch as `0101ae0`
- [ ] #173 merged to `develop` (lead); then drop the duplicate commit on rebase

### Task 2: schema and settings
- [x] Models: `Marketer`, `ReferralAttribution`, `ReferralReward`, `PayoutBatch`, `PayoutItem`, `SignupOrigin`, `ReferralConfig`; native enums; all `*_kobo` columns BigInteger
- [x] Migration `ref10referral` (additive, `lock_timeout`, existence-checked, reversible; up/down/up proven on scratch Postgres; single head)
- [x] Settings `REFERRAL_REWARD_KOBO`, `REFERRAL_HOLD_DAYS`, `REFERRAL_COMMISSION_WINDOW_DAYS`, `REFERRAL_COOKIE_DAYS`, `REFERRAL_PAYOUT_PROVIDER` (default `manual`), `REFERRAL_LINK_BASE_URL`; admin overrides in `referral_config`
- [x] Account purge anonymises/detaches referral rows; a reward survives a tenant purge

### Task 3: marketer onboarding (super admin)
- [x] Create / list / get / bank update / suspend / reactivate under `/api/v1/platform/referrals/`; code rules (3-32, lowercase, reserved words, immutable); bank details encrypted and write-only (`bank_last4` only)
- [x] One-time invite token (7 days) and invite email; suspend holds unpaid rewards; reactivate does not release them
- [x] Writes require SUPER_ADMIN, reads any platform admin (security-review finding, fixed)
- [x] Create / bank update / suspend / reactivate commit atomically with their audit entry (an audit failure rolls the change back with a fixed 500; final review M2)

### Task 4: marketer identity and auth
- [x] Separate identity: `admin_type="marketer"`, own cookies, `get_current_marketer` (cookie only); login / refresh / logout / set-password / forgot-password; identical 401 for unknown email, wrong password and no password; 403 `account_suspended`
- [x] Isolation proven in both directions (every cross-identity combination is exactly 401); invite/reset token retirement; forgot-password cannot kill an invite (Opus + security-review findings, fixed)

### Task 5: attribution
- [x] `referral_code` / `referral_source` on `register-company`; unknown or malformed code silently ignored (identical 201); first link wins; self-referral recorded and hidden; salted-hash signup origin

### Task 6: fraud flags
- [x] Registrable-domain matching (`tldextract` 5.3.1 offline, snapshot 2025-04-07); `shared_domain`, `shared_card`, `shared_origin`, `self_referral`, `marketer_burst`; social domains ignored; evidence source recorded per match
- [ ] `authorization.signature` confirmed in a real Paystack payload (never seen live)

### Task 7: reward lifecycle
- [x] Reward on the first successful payment inside the commission window (savepoint in the webhook, daily reconcile); `pending` to `payable` after the hold; release / void with a mandatory note and atomic audit; dispute hold (`charge.dispute.create`)
- [ ] A real `charge.dispute.create` payload checked against what the handler reads

### Task 8: payouts
- [x] Payout batches (cron on the 1st and 15th, 04:00 UTC), items, approve / retry / mark-paid, manual and Paystack Transfers providers, `transfer.*` webhook events
- [x] Double-pay defences (claim-then-call, verify-first retry, amounts recomputed from batched rewards, `reward_in_flight`, `amount_mismatch`); the Opus-found double-pay defect fixed and re-reviewed
- [x] Final-review fix wave (2026-10-29): `awaiting_manual` is treated like `processing`/`failed` for a dispute hold (the reward keeps its batch link; `release`/`void` refuse) and `mark-paid` accepts the claimed or the current amount (closes a double-pay path in the manual flow)
- [x] Paystack-era `failed`/`processing` items are verified with Paystack after the provider is switched back to `manual`
- [x] `POST /api/v1/platform/referrals/batches/prepare` (super admin, audited, idempotent) and a 3-retry deadlock policy for the `referral_prepare_batch` cron
- [ ] Paystack Transfers exercised in test mode (not-found / failed / reversed shapes, OTP handling) — owner action

### Task 9: marketer API and admin queue
- [x] `/api/v1/marketer/me|referrals|earnings` (allow-list responses, masked email, rate limited, bounded); admin reward queue with shared-domain evidence; config GET/PATCH with bounds

### Task 10: notifications, captures, docs
- [x] Emails: invite, reset, conversion notice, payout notice (once per transition, after commit, never raised)
- [x] 78 live captures against a local app on scratch Postgres/Redis; FE guide built only from them and checked block by block
- [x] SOP and this checklist entry (2026-10-29)
- [ ] Local CI parity on the whole branch (ruff 0.8.6, black 24.10.0, full pytest, SQLite regression job)
- [x] Opus whole-branch review (`e4ee8db..0d4b38f`: no Critical, 1 Important, minors) and the fix wave (2026-10-29)
- [x] Marketer page follows R44: a `void` reward shows `not_converted`; capture 69's `signed_up` is explained by a failed upgrade in the scratch run (FE guide 6.2, SOP)
- [x] Unmatched dispute logs an ERROR with Paystack's dispute id; SMTP socket timeout raised to 30 s; exception text no longer logged in the new referral code
- [ ] PR opened to `develop`, reviewed and merged (lead)

### Bank picker on the marketer forms (2026-10-30)
- [x] Backend: `GET /platform/referrals/banks` (any platform admin, cached 24 h, `{name, code}` only, stale copy up to 7 days) and `POST /platform/referrals/banks/resolve` (super admin, per-admin 10/min, holder name only); errors `bank_provider_unavailable` / `account_not_resolved`; tests with a fake Paystack; 23 live captures against a FAKE Paystack; FE guide section 15; SOP `docs/sop/referral_bank_picker_backend.md` (PR `feature/referral-bank-picker-backend` to `develop`)
- [ ] Dashboard: searchable bank select + Verify step on `MarketerForm` and `MarketerBankForm` (PR `feature/referral-bank-picker-dashboard` to `staging`)
- [ ] Owner: one real call of both endpoints with the live Paystack key to confirm the real shapes (never exercised; no key was available)

### Not done: frontend and owner items
- [ ] Dashboard: marketer page `/marketer`, admin screens (marketers, review queue, payout batches, settings) against `docs/fe-integration-guide-referral.md`
- [ ] `luran_ref` cookie script on `luranai.com` (30 days, first link wins) and the optional "Referral code" field on the signup form
- [ ] Login page falls back from the tenant login to `POST /api/v1/auth/marketer/login`
- [ ] Privacy-policy text for the `luran_ref` cookie and the commission programme
- [ ] Owner: decide Paystack API transfer OTP handling (or disable it for API transfers); keep the balance funded
- [ ] Owner: run one small Paystack test-mode transfer and capture the real shapes
- [ ] Owner: confirm container `TZ=UTC` and `FORWARDED_ALLOW_IPS` covers the real proxy
- [ ] Owner: set `REFERRAL_PAYOUT_PROVIDER=paystack` (only after the items above)
- [ ] First live payout batch approved and reconciled
- [ ] Prod promotion (migration `ref10referral`) — lead / Adebayo

### Deferred follow-ups (Referral)
See the grouped list in `docs/sop/referral_program_backend.md` ("Known gaps / Follow-ups"). Headlines:
- [ ] Test fixture `db_session` (`tests/conftest.py`): replace the SAVEPOINT-restart listener with `join_transaction_mode="create_savepoint"` (review M4; today an app-level `rollback()` wipes the whole test)
- [ ] Dispute webhook: look the transaction up by its numeric id when Paystack sends no reference (today it only logs an ERROR with the dispute id)
- [ ] `CHECK (amount_kobo > 0)` constraints on reward and payout amounts
- [ ] Approve/retry run provider calls inside the request (background worker for larger batches)
- [ ] No single kill switch for the whole programme; batch days hardcoded to the 1st/15th
- [ ] Refresh-reuse detection and a `password_changed_at` check for marketer tokens
- [ ] SQL prefilter for the shared-domain sweep when the tenant count grows; periodic `tldextract` bump

## WhatsApp enabled by default in code — BUILT 2026-11-09, PR to `develop`, not merged
- [x] `WHATSAPP_ENABLED` default flipped to `True` in `app/core/config.py` (kill switch preserved: explicit `false` wins)
- [x] Guard: variable unset AND no `WHATSAPP_SIDECAR_URL` + `WHATSAPP_SIDECAR_TOKEN` stays off (local dev / CI identical to before)
- [x] `tests/test_config_whatsapp_default.py` (7 tests); `.env.example` and the docs that stated the old default updated
- [ ] Owner/lead: check `scripts/prepare_production_whatsapp_env.sh` mode detection (an absent `WHATSAPP_ENABLED` reads as `disabled` there) if the production env line is ever removed

## WhatsApp default-on (plan-driven access + capacity alert) — BUILT 2026-10-29, PR open to `develop`, not merged; dashboard and prod rollout open
Docs: SOP `docs/sop/whatsapp_default_on.md`; FE guide `docs/fe-integration-guide-whatsapp-default-on.md`; captures `docs/fe-integration-captures/whatsapp-default-on/`; plan `docs/superpowers/plans/2026-10-29-whatsapp-default-on.md`. Decision change by Adebayo 2026-10-29 (reverses the 2026-10-28 platform grant).
- [x] `subscription_plans.can_use_whatsapp` (true on all tiers) + catalog + feature string; `can_use_whatsapp` leaves the tenant-only list
- [x] Migration `wa30whatsappdefaulton` (backfill skips `override_flags`; up/down/up proven on scratch Postgres and by hand on a live local DB)
- [x] Resolver: `whatsapp.enabled` follows plan/override; additive `platform_available` (kill switch); inbound gate via resolver; downgrade-conflict on the flag
- [x] Admin revoke (`false` override) survives plan changes, downgrade, promotional grants and tier override (Opus review finding, fixed)
- [x] Capacity alert: `PLATFORM_ALERT_EMAILS`, cron every 5 minutes, Redis dedupe 6 h per condition, post-create hook, SMTP failure never raised
- [x] Stable tenant-facing 503 `capacity_exceeded` text
- [x] Tests (override respected, backfill idempotent, new-tenant default, revoke survives migration, entitlements payload, alert thresholds and dedupe, email failure does not break create) + live captures + FE guide + SOP
- [ ] Owner, before deploying anywhere real: count tenants that will stay dark (`override_flags` has `can_use_whatsapp` and stored false) - query in the SOP
- [x] Owner: `WHATSAPP_MAX_CONNECTIONS` set to 10 in the encrypted prod env (2026-10-30, with the matching sidecar caps; PR #187); `PLATFORM_ALERT_EMAILS` not re-checked here
- [ ] Dashboard: hide the WhatsApp section unless `platform_available && enabled`; remove the "ask Luran to enable" state; relabel the admin "WhatsApp grant" as access/revoke; new capacity wording (separate task)
- [ ] Admin cannot see or clear a `can_use_whatsapp` override (`override_flags` not in the platform response)
- [ ] Contact exclusion list (T15) and the Terms wording (separate follow-ups)

## Conversation counting (6-hour window, one shared limit check) — BUILT 2026-10-29, PR open to `develop`, not merged; no plan numbers changed
Docs: SOP `docs/sop/conversation_counting.md`; FE guide `docs/fe-integration-guide-conversation-counting.md`; captures `docs/fe-integration-captures/conversation-counting/`. Branch `feature/conversation-counting-window`. Step 1 before the conversation-limit numbers change.
- [x] One module `app/services/conversation_counting.py`; the five count copies replaced; dead `verify_conversation_limit` deleted
- [x] `CONVERSATION_REUSE_WINDOW_HOURS` (default 6): anonymous + authed + WhatsApp continue an abandoned/resolved session inside the window (reopened in place, not recounted); beyond it a new counted session
- [x] Getters made safe (latest by `last_message_at`, `LIMIT 1`)
- [x] Gaps closed: `POST /chat/sessions` gated, voice mint gated, reactivation past the window counts as new
- [x] Tests (boundary, anonymous/authed/WhatsApp, 402 shape, ungated paths, month rollover, multi-row getters) + live captures + FE guide + SOP
- [ ] `luran-chat`: adopt a changed `session_id` from any response (server tolerates the old id meanwhile)
- [ ] Re-baseline the proposed plan limits (Lite 1,000 / Pro 5,000 / Growth 10,000 / trial 100) on post-fix counts, then change them in a separate PR
- [ ] Dashboard usage-meter wording

## Conversation limit numbers (Trial 100 / Lite 1,000 / Professional 5,000 / Growth 10,000) — BUILT 2026-10-29, PR open to `develop`, not merged; prod untouched
Owner decision 2026-10-29 (step 2 after the counting meter). Docs: SOP `docs/sop/conversation_limit_numbers.md`; FE guide `docs/fe-integration-guide-entitlements.md` ("Monthly conversation limits"); captures `docs/fe-integration-captures/conversation-limits/`; prod usage query `docs/handoff/prod-conversation-usage-readonly.sql`. Branch `feature/conversation-limit-numbers`.
- [x] Plan catalog numbers + generated feature strings (`app/services/plan_catalog.py`); Enterprise stays unlimited
- [x] Alembic `cl10conversationlimits` (parent `wa30whatsappdefaulton`, single head): plan rows, one feature string each, tenants on the old plan number and without an override; idempotent; reversible; WARNING per over-limit tenant; proved on a scratch Postgres (upgrade / downgrade / upgrade, 43 tests)
- [x] Parity test repointed (ent10 + wa30 + cl10); pricing helper (Growth cap 10,000, `custom` answer for 10,001-24,999)
- [x] Email template, staging seed, dev script, plan docs, knowledge base, superseded banners
- [x] Live captures + FE guide section (public plans, tenant numbers, admin override and what clears it, pricing compare)
- [x] Read-only prod usage SQL for the owner
- [ ] **Owner decision:** the one active Growth tenant on prod moves 25,000 -> 10,000 unless an override is set
- [ ] **Owner decision:** what covers 10,001-24,999 conversations/month (Enterprise copy still says 25K+)
- [ ] Owner runs the read-only SQL on prod before the promotion; act on every row with `over_new_limit_by > 0`
- [ ] Dashboard follow-up (separate repo, not changed here): `app/components/luran/pricing/plans.ts` static fallback (200/2000/10000/25000), platform-admin calculator copy (25,000), `luran-docs` pricing page/API doc
- [ ] In-app notice at 80% / 100% of the monthly limit (none today; the widget only gets the 402)

## Offerings catalog (products + services) — DESIGN APPROVED 2026-10-30 (owner); S1 backend core BUILT 2026-10-31 (PR #195, draft); S2 AI path BUILT 2026-10-31 (PR #197, draft); S3-S4 not started
Idea (owner): businesses keep a live list of what they sell (name, description, photos, price, availability); the AI answers from it on every channel and closes with lead + quote handed to a human. Docs: spec `docs/superpowers/specs/2026-10-30-offerings-catalog-design.md`; plan `docs/superpowers/plans/2026-10-30-offerings-catalog-build-plan.md`. Real-model gate (prod HOLD): the staging run on develop `9fc93df` left img-06 (WhatsApp photo hedge, prompt fix) and cart-05 (case fixed, cart-06 added) failing; re-run `img-01,img-03,img-05,img-06,img-07,cart-05,cart-06 --repeat 3` after merge and deploy, then the full run; typo-01 stays advisory (SOP `offerings_ai_grounding.md`, "Fourth real-model run (staging 9fc93df)"). Owner decisions: products + services together; v1 closes with lead + quote; **never below the listed price** (negotiable items: offer recorded, human takes over); every plan incl. Trial gets it, caps 25 / 100 / 500 / 2,000 / unlimited (launch values, review after the first pilot week); photo limits 4 (Trial, Lite) / 8; quotes stay behind `sales_close`.
- [x] Recon of the AI path, quote/lead path, entitlements, images/WhatsApp, dashboard, chat, agent app (findings in spec section 4)
- [x] Spec written (data model, grounding contract and guard, API, dashboard UX, channels, limits, privacy, failure modes, pilot measures, v1/v2) and builder-checked
- [x] Build plan written (streams S1-S4, order, sizes, review policy)
- [x] Owner approved the spec and plan 2026-10-30; no pilot uses a Flow AI node (Flows stay out of v1)
- [ ] PRD addendum (Feature 3.11, spec section 5) applied to the workspace PRD
- [ ] Owner pre-checks: Cloudinary plan limits; three pilot price lists
- [ ] **S1 Backend core** `feature/offerings-backend-core` (PR #195, draft, not merged; SOP `docs/sop/offerings_backend_core.md`; FE guide part 1 `docs/fe-integration-guide-offerings.md`; captures `docs/fe-integration-captures/offerings/`). Ticks below are the plan's T1-T8; the stream box stays open until the PR is merged:
  - [x] T1 models (`Offering`, `OfferingImage`, `OfferingActivityDay`, `TenantOfferingsSettings`, `LeadOfferingInterest`, `OfferingMiss`) + migration `of10offerings` (single head, idempotent, reversible, lock timeout; up/down/up on Postgres 15 via test and CLI; migrated tables equal the models) + `NotifEvent.OFFERING_REQUEST` (2026-10-30, `bd1ddc6`)
  - [x] T2 plan limits `max_offerings` / `max_offering_images` (Trial 25/4, Lite 100/4, Professional 500/8, Growth 2,000/8, Enterprise unlimited/8), generated feature line, `FeatureDef("offerings")` + usage meter, tenant backfill, parity tests updated, `GET /tenant/entitlements` entry, downgrade guard for items and photos per item (`3786c4b`)
  - [x] T3 `OfferingError` + flat handler, CRUD, `#seq` and cap under a row lock (10-thread test, mutation-checked), validation codes, lapsed-tenant write gate (`5c658e7`)
  - [x] T4 photos: JPEG/PNG/WEBP 5 MB, fail-closed moderation, optimise-on-ingest, per-item cap re-checked under lock, order, delete, asset destruction, orphan sweep, tenant purge extended (`385eb2d`)
  - [x] T5 import: CSV and lines, preview (no writes), atomic apply, `skip_errors`, upsert rules decided and documented (`53a7111`)
  - [x] T6 `POST /offerings/confirm`, settings GET/PATCH, Not-found list/dismiss, 90-day sweep job (`4f8bbef`)
  - [x] T7 lead detail `interests[]` (additive; verified on detail, patch and score) (`55b0d13`)
  - [x] T8 live run (API + arq worker + Postgres + Redis; 76 captures, no 5xx), FE guide part 1 with verification table, SOP, this checklist
  - [x] Review hardening 2026-10-31 (independent review of #195): linear lines parser + line cap, null/overflow 422s, clean-before-compare import, formula guard on CRUD, archived-upload refusal, row ceiling, per-tenant upload limiter, upload off the event loop, sweep page budget (tests only, not re-captured live; EXIF stripping still unverified on real Cloudinary)
  - [ ] Not exercised: real Cloudinary optimisation/EXIF on real photos, real moderation, upload limiter 429, `image_storage_unavailable` live; Not-found and lead-interest rows were inserted by SQL (writer is S2)
  - [ ] PR #195 CI green, reviewed (single Opus pass at the end of the phase), merged by the lead
- [ ] **S2 Backend AI path** `feature/offerings-ai-grounding` (draft PR #197, stacked on #195, not merged; SOP `docs/sop/offerings_ai_grounding.md`; FE guide part 2 `docs/fe-integration-guide-offerings-part2.md`; captures `docs/fe-integration-captures/offerings-ai/`; eval `scripts/offerings_eval.py`). Ticks are the plan's T1-T8; the stream box stays open until merged:
  - [x] T1 lookup, block (1,000-token hard cap, 5,000-item test), freshness, stub and fail-closed blocks, tenant isolation (`c5e04a5`)
  - [x] T2 injection in `send_message` for every channel; a catalog hit counts as grounded; byte-identical prompt pinned by a golden for tenants without active items (`1e2327e`)
  - [x] T3 `SALES_RESPONSE_SCHEMA_OFFERINGS` + signal parsing; existing schema untouched; no consumer broke (`971cdd2`)
  - [x] T4 price guard, now **structural (price tokens `[[price:#N]]` resolved by code after the guard; any literal amount outside a token is a violation; 274 reply strings, 100 extraction strings)**, one regeneration, code fallback, `meta.offerings.guard`; **4th to 7th review pass (Opus) fixes DONE; real-model staging eval is the final gate** (`d9f561b`, fixes `cd97bf9`, `9463ddd`, pass 3 `e71cdd6`, `3038194`, `70ddba0`)
  - [x] T5 `meta.offerings` cards (400 px cover), shown-items session memory, not-found log (`b86ec20`)
  - [x] T6 cart to interests, catalog quote (all-`fixed` carts, code totals), `offered_price` + handover, `OFFERING_REQUEST` alert, lead `source` by channel, fired-only score rows, `render_quote_text`; pass 3: bargaining turns are code-only, quote derived from stored rows under the lead lock; **lead's 4th review pass: NOT done** (`0a13530`)
  - [x] T7 `scripts/offerings_eval.py`, 63 adversarial cases incl. token and bargaining cases; stand-in run 63/63. **Real-model run on staging (develop b35ea47): 63 cases, 6 failed, all checker brittleness, none a guard action; matchers fixed in #203; second real run still failed miss-02/03/04 on varying wording, so `fix/offerings-not-listed-wording` changes the no-match stub text (runtime) + judges says_not_listed structurally + `--repeat N` (SOP "Eval matchers"); Two Opus reviews of #204 fixed on the same branch: per-clause matcher + fail-closed eval model judge (reply quoted as data), stub overrides the clarify action, defers to the KB and to a plainly meant listed item, crash-safe eval writes, kb-ans-01..03 + typo-01/02 (68 cases). The handover arming was REMOVED (develop's `chat.py`); 'yes' after a not-listed team offer is a dead end that fails safe, fixed in PR `fix/offerings-notlisted-handover` (strict whole-message consent bound to the offering message, armed only on a real unlisted ask or guard fallback + team offer; first Opus pass fixed in the second commit set, second pass owed; real WhatsApp/voice end-to-end untested); third staging run (develop 6700ac5): all not-listed / kb-ans cases 3/3; adv-01 refusal matcher fixed and typo-01/02 made ADVISORY (fuzzy token match is a backlog item needing an Opus pass), typo-03 (keyword present) gating; full run owed; third staging run (develop 6700ac5): not-listed and kb-ans cases 3/3, adv-01 refusal matcher fixed, typo-01/02 made ADVISORY (quality; fuzzy token match in grounding is a backlog item needing an Opus pass), typo-03 (keyword present) gating**; the script is now in the API image; owner's phone test on WhatsApp (develop 7cfe999): PR `fix/offerings-photo-and-offer-noise` item 1 (photo turns list the catalog and never assert 'not listed'; gates prod; real-model run of img-01 owed); the PR carries item 1, item 4 (no repeated WhatsApp photo; memory = photos actually sent) and item 2 (photo-attached prompt note, real-model `ph-01` not yet run); two independent reviews fixed (text no-match turns back to base, names-only items carded by token/#ref only, base card matching for ordinary items, honest photo fallback, rule-1 override on photo turns, judge-backed img-01 with NOT CHECKED under --no-judge); names-only cards need the price token or an adjacent `#ref`; real-model gate cases img-01/02/03 (24, 64 and 20 items) + ph-01 owed (`--cases img-01,img-02,img-03,ph-01 --repeat 3`); items 3 (description-only noise) and 5 (team-tail rule) deferred for their own review; revert of the photo note is by hand, not `git revert`; **2026-11-02: #209 merged (develop eb5c8f8); the owner's real-model run showed img-01/02/03 passing 3/3 VACUOUSLY (the eval photo URL 404ed, every model call errored, the generic error reply is not a denial); PR `fix/offerings-eval-photo-reachable` (eval/tests/docs only) fails any case whose model call errored, attaches a real inline belt photo (tenants `photo`/`mid` now have a Leather belt) and adds `img-04` (guitar photo on 64 items: no false 'we have it') and `img-05` (steel watch photo, the listed watch is a different one: no 'that is it', one hedged card allowed, judge-backed); **PR `fix/offerings-photo-closest-wording` (owner decision 2026-11-02, before prod promotion): the two photo-turn notes now say cannot-match + ask/offer team + any same-kind item only as 'the closest we have' (never first), while a clear match is still confirmed; img-05 requires it (judge-backed), img-01/03 require the belt confirmed (price, card or the word belt, then a judge), img-06/07 are the WhatsApp twins of img-05/img-01; Opus review fix: the notes are no longer than develop's partial note (133 vs 134 tokens) so no catalog item is dropped on web or WhatsApp, fresh or stale, pinned against develop's item counts; SOP `docs/sop/offerings_photo_closest_wording.md`; real-model run owed**; SOP `docs/sop/offerings_eval_photo_reachable.md`; gate command `--cases img-01,img-02,img-03,img-04,img-05,img-06,img-07,ph-01 --repeat 3`; **#212 merged (develop 48c9ddb) and the owner's real-model gate: img-01/02/03/04/07/ph-01 3/3, img-05 and img-06 FAILED 3/3 (the model sees only a NAME, so a steel watch against the generic 'Wrist watch' looks like a clear match and was confirmed); PR `fix/offerings-photo-hedge-generic` (owner chose a hedge round): the notes confirm only when the item's own name or description pins it down, else 'cannot confirm it is the same one' (at most 'looks like') + ask if it is the one meant or offer the team; img-05/06 require the explicit hedge plus an ask/offer, six real replies pinned as fixtures; SOP `docs/sop/offerings_photo_hedge_generic.md`; the real-model result of this wording is UNPROVEN until the owner's gate run; real catalog-image comparison stays post-pilot**
  - [x] T8 live run (29 captures re-run for the token regime, stand-in model, fake sidecar), FE guide part 2, SOP; full unit suite 4,711 passed / 33 skipped
  - [x] **Strip the internal `#N` from customer text** (owner decision 2026-11-02 13:53 WAT; branch `fix/offerings-strip-ref-from-customer-text`, PR to `develop`, NOT merged; SOP `docs/sop/offerings_strip_ref_from_customer_text.md`): after the guard, price tokens and cards, `clean_customer_text` removes the handle of a real item of the tenant from the stored reply (list prefix, `(#10)`, `Belt #10`, prose mention becomes the item's name) and the WhatsApp photo caption no longer prints it; no catalog, or no `#`, is byte-identical (same object, no scan); `meta.offerings` and card `ref` unchanged; eval check `no_ref_in_customer_text` (fails when refs are put back: 7 of 77 cases); stand-in eval 77/77 twice; 2026-11-12: PR #214 brought up to date with develop, multi-turn cart tests + eval case `cart-05`, independent Opus review done and its findings fixed (name kept after the handle, adjacent handles, bounded scan); stand-in eval 81/81; **real-model behaviour (and 'the second one' resolving without refs in history) UNPROVEN until the owner's gate run on staging after the merge**
  - [ ] Not exercised: the real model's behaviour, voice, strict (fail-closed) mode live, real sidecar, SMTP; WhatsApp photos and quote text message are S4b; the real-model eval on staging and how often the real model writes tokens correctly (lead, pilot gate)
- [ ] **S3 Dashboard** `luran-dashboard` `feature/offerings-dashboard`: Today list, add/edit sheet with photos, import wizard, plan meter, Not-found tab, lead "Wanted items"
- [ ] **S4a** `luran-chat` `feature/offerings-item-cards`: `meta.offerings` mapping + `ItemCard`
- [ ] **S4b WhatsApp photos + quote text** `feature/offerings-whatsapp-photos` (draft PR stacked on #197, not merged; SOP `docs/sop/offerings_whatsapp_photos.md`; captures `docs/fe-integration-captures/offerings-whatsapp/`). Ticks are the plan's T1-T4; the stream box stays open until merged:
  - [x] T1 job `send_whatsapp_offering_image` + `enqueue_send_offering_image`: row re-read at send time (same tenant, item active and not sold out, https host on the allowlist), 1,280 px rendition, caption from the live row (at most 1,024 chars), sidecar errors mapped as `send_image`; registered in the worker
  - [x] T2 selection after the text is enqueued: 1-3 shown items, 3 photos per reply, 6 per chat per hour (Redis sliding window, atomic, fail-closed for photos only); text never waits; follow-ups never raise into the inbound pipeline
  - [x] T3 `render_quote_text` queued as a second plain-text message after the reply (text and image-message paths)
  - [x] T4 60 tests (red first), live run with the fake sidecar (9 captures), SOP, checklist
  - [x] Opus review round (money and tenant isolation sound): per-connection photo budget + headroom, drop-never-retry with a claim per job and a 60 s image timeout, chained follow-ups released by the reply's success, quote text for catalog quotes only (`-₦5,000` for negatives), `c_limit,h_1280` rendition, `enabled` + plan re-checked at send, quote recovery after a retried event
  - [ ] Not exercised: real sidecar (size limit, real 429s, pacing, send order), real Cloudinary renditions, a real phone, plan-tier quote live; transcript marker line for human agents not built (decision for the lead)
- [ ] Integration: eval gate on the real model (0 violations), real-phone test, owner dry-run, prod promotion, pilot #1
- P1 (first pilot week): stale-list nudge, activity counter reads, owner alert email shows items. v1.5: semantic recall (Qdrant, ids only), categories. v2: variants, order-driven stock, Paystack payment links, update by WhatsApp message, photo-to-item match, Flows AI node, agent-app item context
- Deferred / unknown: availability wording not machine-checked; Cloudinary plan limits unknown; Meta policy on regulated products unresearched; Lite quotes (pricing decision); voice reading of currency untested

## Tenant knowledge docs (`luran-knowledge-docs/`) — REFRESHED 2026-11-09, PR to `develop` open, not merged
Docs: SOP `docs/sop/knowledge_docs_refresh_2026-11-09.md` (how the files are consumed, per-claim source table, owner decisions). Docs only; guard test `tests/conversation_counting/test_definition_copy.py` green.
- [x] Consumption checked: nothing reads the folder at runtime; it is source material uploaded by a person (upload workspace not recorded)
- [x] 10 existing files audited and rewritten from live plans, code, SOPs and the dashboard source
- [x] New topical files: WhatsApp, Offerings, Luran Agent App, Sales Agent and leads, billing (NGN), customer chat features, account deletion
- [x] USD and per-member Enterprise pricing split into `docs/hold/usd-knowledge-docs/usd_pricing_and_international_billing.txt` (outside the folder; move it in with the dual-currency promotion)
- [ ] Owner: confirm WhatsApp is enabled in prod (`WHATSAPP_ENABLED`), attachment retention flag, agent rating and presence live in prod
- [ ] Owner: decide the "beta" strings (plan feature string and dashboard WhatsApp pill), the Trial flow node limit of 0, the downgrade timing wording
- [ ] After merge: upload the changed files to the knowledge base (the USD file is not in the folder); move the USD file into the folder and upload it with the dual-currency promotion
- [ ] Re-run the refresh after the dual-currency promotion and after any plan change

## Explore Phase B0 (location data), backend — BUILT 2026-11-09 (Tasks 1-10); whole-phase checks and PR (Task 11) open; PR not yet opened, not merged
Why: Explore Phase B ranks businesses by location, and tenants need weeks to fill it in, so the data and endpoints ship first (ranking is B1). Docs: SOP `docs/sop/explore_b0_location.md`; plan `docs/superpowers/plans/2026-11-09-explore-b0-backend.md` (contract `explore-b0-v2`); FE guide `docs/fe-integration-guide-explore-b0.md` and captures `docs/fe-integration-captures/explore-b0/` (Task 9, landed: captures `4846c47`, guide `a8b22f4`). Branch `feature/explore-b0-location-backend`.
- [x] Task 1: migration `explore_b0_location` + model columns (4 tenant + 7 customer incl. `explore_location_choice`; up/down/up verified on scratch Postgres; db-ops review approved) (`f714e81`, `e074d84`, `d025239`)
- [x] Task 2: CD pii backfill hardened with `load_only` (regression test; full CD sequence reaches head on a throwaway DB; pre-fix script crashed with `UndefinedColumn`) (`060984a`; the row-level CD run with seeded rows also PASSED: 2 customers, 1 tenant, 1 visitor, 1 tenant user seeded at `145bebe88ecb`, sequence exit 0, head `explore_b0_location`, second run idempotent)
- [x] Task 3: geo taxonomy data (249 countries, 37 NG states, 75 cities), name accessors, version fingerprint test (`788d919`)
- [x] Task 4: shared location validation (`resolve_location`, unchanged-value exemption, ancestor-changed extension of D-D) and 422 mapping (`7de7768`)
- [x] Task 5: `GET /api/v1/geo/countries` and `/geo/places` (ETag, 24 h cache, credentialed-CORS tests) (`169ccbf`)
- [x] Task 6: tenant location + `service_reach` on `PUT /api/v1/tenant` (`4693ec2`)
- [x] Task 7: location fields on public directory and personal-businesses (private redacted) + Opus review approved (`23c1730`)
- [x] Task 8: customer preferences GET/PUT (`location_choice`, display names), personalisation switch (strict boolean), 10/min limiter + Opus review approved (`5f85b45`, `a26d9ef`)
- [x] Task 9: live captures (79 + index, re-run after the geo sort fix, `4846c47`; `scripts/capture_explore_b0.py` now refuses non-local infrastructure) + `docs/fe-integration-guide-explore-b0.md` (`a8b22f4`); verified against the live app, row-level CD verified
- [x] Task 10: SOP + checklist + backfill SOP note
- [ ] Task 11: ruff/black, full suite, Opus phase review, PR open (not merged), CI green on the pushed head (the row-level CD run is done, see Task 2)
- [ ] Deferred: `DELETE /customer/explore/activity` (B1, S3); customer deletion path check (B1 prerequisite, S12); owner legal review of default-on personalisation (Q6, before B1; the switch is inert until B1 and the FE must not ship its UI in B0); confirm `BACKEND_CORS_ORIGINS` lists the dashboard and preview origins per environment (S16)
- [x] Customer location writes use a non-blocking atomic limiter (`RedisRateLimiter.try_acquire`; concurrent writes beyond 10/60 s get 429, covered by a real-Redis concurrency test, not a live capture)
- [ ] Deferred (known gaps, see SOP Follow-ups): the shared blocking `RedisRateLimiter.acquire` / `enforce_identifier_limit` still hangs concurrent requests for the other 11 callers (tenant/admin/internal; follow-up for the lead/owner); `personal-businesses` and public profile lack a `Tenant.status == ACTIVE` filter; `ANALYZE tenants` and `idx_scan` check on `ix_tenants_listed_region` after B1 ranking ships
- [ ] Deferred (B0 follow-ups): geo responses should send `Vary: Origin` on every 200/304 (today only when an allowed Origin is present, so a shared cache could serve the dashboard a CORS-less copy for 24 h; check whether any CDN fronts the API before fixing); the migration's `SET LOCAL lock_timeout = '5s'` lasts for the whole alembic transaction, so a later migration in the same deploy inherits it and the 'milliseconds' lock note only holds while `explore_b0_location` is the last applied revision; the plan named the branch `feature/explore-b0-backend` and the SOP `explore_b0_location_backend.md`, but it shipped as `feature/explore-b0-location-backend` and `explore_b0_location.md` (the lead's instruction)

## Explore Phase B1 (ranking + events + privacy controls), backend — BUILT 2026-11-12 (Tasks 1-9 done); PR #236 open (https://github.com/innocent98/luranai-api/pull/236), NOT merged; Task 10 (staging captures + FE guide) pending
Why: B0 shipped the location data; B1 ranks the Explore lists and records consented events, with the customer controls over that data. Contract `explore-b1b2-v1`. Flag `EXPLORE_EVENTS_ENABLED` defaults ON by owner decision 7 (kill switch, not dark): **production stores events from deploy, so the privacy wording (gate G1) must be published at or before promotion**. Docs: SOP `docs/sop/explore_b1_ranking_events.md` (owner decisions 1-7, privacy gate, drafted privacy wording, perf, metrics SQL); plan `docs/superpowers/plans/2026-11-12-explore-b1b2-backend.md`; perf evidence `docs/sop/evidence/explore_b1_perf.txt`. PR: #236.
- [x] Task 1: migration `explore_b1_events` (additive, lossy downgrade, one head on `kbw11_kb_writer_usage`) + model + `EXPLORE_EVENTS_ENABLED` (default on) + tenant purge delete and completeness guard (`55edf4d1`; db-ops review clean)
- [x] Task 2: weights file + pure ranking module + persona goldens (`cf999750`)
- [x] Task 3: `GET /customer/explore/businesses` ranked, reasons, 10% holdout (`09e63e3d`)
- [x] Task 4: shared post visibility predicate + `GET /customer/explore/channel-posts` (`c661fe43`)
- [x] Task 5: perf seed and evidence, then optimisation and caches (`ad43bb1d`, `11185ee0`, `b375ba21`, `f45aa01b`) — **open perf item:** at the 10,000-listed-tenant stress seed businesses p95 167 ms and posts p95 405 ms, above the 150 ms budget; accepted by the lead for B1 (seed is more than 10x production scale)
  - Lead decision 2026-11-12: budget unmet on the 10k seed, ACCEPTED for B1; act at about 1,000 listed tenants or prod p95 > 300 ms (read from the `explore_ranked` log line); planned fix = SQL pre-score with a top-500 candidate cap + `conversation_sessions(created_at)` index created CONCURRENTLY; no migration now (B1 SOP, "Decision, threshold to act, planned fix")
  - [ ] production p95 monitoring of both ranked endpoints from the `explore_ranked` log line; measure real listed-tenant and post counts
- [x] Task 6: `POST /customer/explore/events` (consent, visibility, hourly impression dedupe, 30/min, 50 per request) (`d24d2fba`, fixes `1cde2eef`; Opus review)
- [x] Task 7: `DELETE /customer/explore/activity` (200 body, events only) + `delete_customer_explore_data` + Personalise switch honoured (`efd7a2c4`; Opus review)
- [x] Task 8: 90-day retention job, daily 04:05 UTC, not flag-gated (`365319d8`)
- [x] Task 9: SOP, checklist, metrics SQL (verified on synthetic data) (`1f578aee`), Opus whole-phase review (no Critical; fix round `3d01893e`), PR #236 opened to `develop` (2026-11-12)
- [x] Task 10: FE guide `docs/fe-integration-guide-explore-b1b2.md` from LOCAL captures; staging capture run SKIPPED by the owner (2026-11-12), staging verified by click-through; staging-mode script committed (`417faf6d`) for later
- [ ] Deferred: owner publishes the privacy wording (gate G1, draft in the SOP); owner confirms no encrypted env sets `EXPLORE_EVENTS_ENABLED=false`; customer account deletion project (with account consolidation; the future purge must call `delete_customer_explore_data`); B3 (`interaction`, `seen_penalty`, tenant stats, `quality` from impressions); per-customer daily event cap (accepted risk); partition `explore_events` if volume grows 10x; web-chat attribution fix is B2 Task 16 (deploy date recorded as a Phase A baseline break in the B2 SOP); `ANALYZE tenants` and check `ix_tenants_listed_region` `idx_scan` after ranking ships

## Explore Phase B2 (reactions + engagement + permalink + attribution), backend — BUILT on `feature/explore-b2-backend` 2026-11-12 (Tasks 11-16 done and reviewed); Task 17 close-out in progress; Task 18 pending; PR <to be filled when opened>, stacked on B1 #236, NOT merged
Why: B1 ranked and measured Explore; B2 lets customers react to posts, share them, and message a business from one, feeds those reactions back into ranking, and fixes web-chat attribution (found F-4: the backend never stored `source` for web chats). Contract `explore-b1b2-v1` (additive). Flag `EXPLORE_INTERACTIONS_ENABLED` defaults ON by owner decision 7 (kill switch, not dark): **production accepts reactions and serves permalinks from deploy; privacy wording (gate G1) at or before promotion**. Attribution is not flag-gated and creates a Phase A baseline break at its deploy date. Docs: SOP `docs/sop/explore_b2_reactions.md`; plan `docs/superpowers/plans/2026-11-12-explore-b1b2-backend.md`; perf evidence `docs/sop/evidence/explore_b1_perf.txt` ("AFTER REACTIONS"). Migration `explore_b2_reactions` on `explore_b1_events`.
- [x] Task 11: migration `explore_b2_reactions` (additive, lossy downgrade, one head) + `ChannelPostReaction` + `EXPLORE_INTERACTIONS_ENABLED` (default on) + tenant purge and cleanup function cover reactions; Clear activity stays events-only (`5e9958bd`; db-ops review APPROVE)
- [x] Task 12: `PUT`/`DELETE /customer/channels/{post_id}/reaction` (idempotent upsert, private downvote, 60/min shared bucket, dark route = 404 `Not Found`) (`134bbdd3`; Opus review; fix round `500b0514`: DELETE always removes the caller's row, FK race handled)
- [x] Task 13: `engagement` object on the channels feed, detail and the Explore column; detail endpoint tightened to the shared visibility rule (decision 4) (`eb64c178`; review APPROVE)
- [x] Task 14: ranking learns reactions (own-downvote exclusion in both variants, quality, reaction affinity when personalised, popularity third arm) + `explore_ranked` latency log line (`5859bd5e`, perf evidence `fcbd3165`) — perf budget unmet, accepted (see B1 decision)
- [x] `GET /customer/channels` list hides non-active tenants (ACTIVE filter in both modes; list and detail agree; captures [96] [137] re-captured)
- [x] Task 15: `GET /public/channels/{post_id}` permalink (listed and ACTIVE tenants only, allow-list body, 120/min/IP) (`6d149981`; Opus review APPROVE)
- [x] Task 16: attribution `explore_channel_post` + `post_id`/`ranked`/`reason`; web chat now stores `source`/`source_meta` on all three entry points (F-4) (`88ae7931`, fix round `f3883017`)
- [~] Task 17: SOP + checklist (written) — then fast checks and the named B2 test files, Opus whole-phase review, push and PR to `develop`
- [x] Task 18: FE guide B2 sections from LOCAL captures; staging capture run SKIPPED by the owner (2026-11-12)
- [ ] Deferred: owner publishes the privacy wording (gate G1; extended draft in the B2 SOP); owner confirms no encrypted env sets either flag false; **record the attribution deploy date in the B2 SOP at promotion (Phase A baseline break; earlier web conversations are unattributed)**; deploy backend before the chat app sends `explore_channel_post`; ops confirms `uvicorn --proxy-headers` so the permalink IP limiter keys on the visitor; customer account deletion project (future purge must call `delete_customer_explore_data`); B3 (`interaction` downvote penalty, `seen_penalty`, `quality` from impressions, tenant post stats); production p95 monitoring and the threshold-triggered perf fix; per-customer daily event cap

## Reply in the customer's language (English, Pidgin, Yoruba, Hausa, Igbo) — BUILT 2026-11-18 on `feature/reply-in-customer-language`, PR to `develop` open, not merged (Search visibility stream S2)
Idea (owner): the AI answers in the language the customer writes in, so the site may claim Pidgin/Yoruba/Hausa/Igbo. SOP `docs/sop/reply_in_customer_language.md`; captures `docs/evals/language/real-2026-11-18/`.
- [x] `Language:` section in `RAGService.RUNTIME_SYSTEM_MESSAGE` (reaches chat/widget, authed chat, WhatsApp, voice, Offerings turns, flow AI node, automation orchestrator); golden prompts regenerated
- [x] Reply paths traced; hard-coded English replies listed (SOP)
- [x] `scripts/language_eval.py` (real model, 28 cases x 5 runs, English/Pidgin/Yoruba/Hausa/Igbo + price, handoff, stock, unlisted, mixed, tenant-override): after the handoff fix 151/160 passed, 1 code-written English gap, 8 failed (first run 130/140); baseline without the rule 60/84
- [x] Offerings price-promise regression (`hag`, `lang`, `ord`, `tok`, `sum`; 35 cases x 2): 0 failed
- [x] Unit tests for prompt assembly (`tests/offerings_ai/test_reply_language.py`)
- [ ] Native review of Yoruba, Hausa and Igbo prompts and replies
- [ ] Staging confirmation run (`python scripts/language_eval.py --model real` inside the API image after the develop deploy)
- [x] Human-handoff phrases in Pidgin/Yoruba/Hausa/Igbo (`app/services/human_request_lexicon.py`; was 0/15, now 25/25 in the real-model eval, 0/135 false escalations); confirmation line translated for those four
- [ ] Native review of the handoff phrase table and confirmation lines
- [ ] Follow-up: contact-capture prompt before escalation stays English
- [ ] Follow-up: translate the code-written replies (escalation lines, Offerings fallback/offer turns, quote text, WhatsApp/voice errors) and the non-English consent after a "not listed" offer

### International languages (S2, branch `feature/international-reply-languages`)
- [x] Language rule covers Spanish, French, Portuguese (BR + PT), Chinese, Arabic, Swahili, German (two prompt sentences added; SOP section "International languages")
- [x] Handoff phrase table + confirmation lines for the seven languages (60/60 escalated, 0/285 false escalations)
- [x] Price format decision: Latin digits and `₦12,000` in every language; eval fails reformatted digits
- [x] Real-model eval 70 cases x 5: >=90% language pass for Spanish, French, Portuguese, Arabic, German; Chinese 85%, Swahili 80% (price answers naming an English item)
- [x] Hindi (+Hinglish), Indonesian, Russian, Japanese, Turkish added: Japanese 90%, Turkish 100% verified; Hindi 87%, Russian 85%, Indonesian 75% not claimable
- [x] Owner decision 2026-11-19 (supersedes the next line): `medium` is the code default; all 17 languages 100% at the default (485 runs, handoff 5/5, 0 false escalations); `KB_WRITER_REASONING_EFFORT` stays `low`
- [ ] OWNER: set `OPENAI_REASONING_EFFORT=medium` (or remove the line) in `.env.staging.enc` and `.env.production.enc` (pinned `low` since a69d31f), and check the VPS server-side `.env`
- [x] (superseded) Owner decision: ship at `low`; claimable at `low` = English, Pidgin, Yoruba, Hausa, Spanish, French, Portuguese, Arabic, Turkish, German (10); Japanese and Igbo (82%/81% at low) join Chinese, Hindi, Russian, Indonesian, Swahili in the needs-`medium` group; medium costs ~+27% per call (+0.5 s median latency)
- [x] Chinese, Hindi, Russian, Indonesian, Swahili price answers: root cause = reasoning effort `low`; with `OPENAI_REASONING_EFFORT=medium` all reach 97-100% over 10 runs (setting change needed on staging/prod; owner decision)
- [ ] Cross-language catalog lookup (local item wording -> English item names)
- [ ] Native review of the new phrases and lines

## Free tier (permanent ₦0 plan; trial end drops to Free) — DONE, live in prod 2026-12-08 (backend #270 → #272 `80ba195a`; dashboard #172 → #173 `0016001e`)
Docs: spec `docs/superpowers/specs/2026-12-07-free-tier-design.md`; plan `docs/superpowers/plans/2026-12-07-free-tier.md`; SOP `docs/sop/free_tier.md`; FE guide `docs/fe-integration-guide-free-tier.md`; captures `docs/fe-integration-captures/free-tier/` (`scripts/capture_free_tier.py`); ledger `.superpowers/sdd/2026-12-07-free-tier/progress.md`.

### Task 1: Free plan row + resolver name (`c9a682ff`)
- [x] `_CAPABILITIES/_IDENTITY/_EXTRAS["free"]` in `plan_catalog.py` (spec §1 verbatim; `max_team_members` 1, `sort_order` -1 by ruling); `TIER_ORDER` starts with `free`; generated feature strings
- [x] `_TIER_NAMES["free"]`; `min_tier` for whatsapp/offerings is now `"free"`

### Task 2: entitlements resolve Free (`18f80fe8`)
- [x] Free resolves to its plan, non-lapsed; gated features show their real `min_tier`
- [x] Gate copy at the floor: "Your account does not include {label}." (no "Upgrade to Free")
- [x] `free` added to the flow tier maps and the platform override schema

### Task 3: expired trial drops to Free (`4e0993f7`, fix round `8639389a`)
- [x] `move_tenant_to_free` / `settle_ended_trial` (status `active`, `subscription_ends_at` cleared, `trial_ends_at` kept, caps synced with downgrade semantics, `trial_to_free` history)
- [x] Wired at `verify_subscription_active`, chat, websocket, WhatsApp inbound and the daily sweep (per-tenant savepoint, `partial` on failure); no 402 for an ended trial
- [x] Stored `trial_expired` self-heals to Free on access; `canceled`/`past_due` still 402
- [x] Day-0 reminder email + template copy ("you'll move to the Free plan")

### Task 3b: Free is a no-paid-subscription tier in billing (`9810427c`)
- [x] `TIER_RANK` + `NO_PAID_SUBSCRIPTION_TIERS`; no currency soft lock, full-price checkout with no credit/provider cancel, `can_cancel` false / `can_upgrade` true, cancel 400
- [x] Excluded from renewal reminders, forecast MRR, revenue by tier, paying-customer audiences; admin override to Free needs no billing cycle
- [x] Self-service downgrade into Free/Trial rejected 400; downgrade endpoint's own 402/404 no longer surface as 500

### Task 4: migration `fr10_free_tier` (`683c2c23`, test scope fix `14884bea`)
- [x] Inserts the Free row (frozen copy, parity-tested), backfills `trial_expired` → Free with history; idempotent; downgrade removes the row only
- [x] Round trip on scratch Postgres (one head; upgrade/downgrade/upgrade)

### Task 5: behaviour gates + 402 copy fields (`fad75445`, `ffa94999`)
- [x] 402 `conversation_limit_reached` gains `subscription_tier` / `upgrade_tier` (additive; `message` unchanged)
- [x] Tests: KB answer with automation off, 51st conversation 402, `sales_close` 403, WhatsApp shares the 50

### Task 6: shipping docs (`e9853d54` + docs commit)
- [x] Live captures (33) against the running app; FE guide; entitlements + conversation-counting guides updated (plus dated notes in the WhatsApp connect-gate and Knowledge Writer guides); SOP; this section

### Task 6b: fixes from the live capture (`68a02624` + docs commit, 2026-12-07)
- [x] `GET /tenant/entitlements` and `GET /subscription/my-subscription` settle an ended trial (trialing past end, or stored `trial_expired`) before reading → Free / active on the dashboard's first call
- [x] `min_tier` never names Trial: a no-paid tier above the floor reports the next purchasable tier (`ai_actions` → `lite`); floor copy unchanged
- [x] `build_feature_strings` omits `0` count lines (Free loses `0 flows` / `0 automation actions` / `0 automation executions/month`; other tiers byte-identical); fr10 frozen copy updated
- [x] Re-captured live (32 files, entitlements/my-subscription as FIRST call after trial end); FE guide workarounds removed; SOP + other guides updated

### Final review fix wave (`57ec5fae` + docs commit, 2026-12-07)
- [x] Real-commit sweep test scoped to its own tenants (no longer sweeps every expired trial in `DATABASE_URL`); `try/finally` before setup; chained `is` split
- [x] FE guide: a trial ending while the dashboard is open (403 `min_tier "free"` → re-fetch entitlements once, retry once, §4.7); Free's cap biting right after the move (§7 item 5)
- [x] SOP: cap-at-move consequence + open owner decision; admin extend-trial 400 on ex-trial tenants; WhatsApp settle-after-dedupe note

### Delivery
- [x] PR opened to `develop` (branch `feature/free-tier`): draft [#270](https://github.com/innocent98/luranai-api/pull/270)
- [x] CI green on the pushed head
- [x] Merged to `develop` (#270), with the safe deps bumps (#271)
- [x] Dashboard FE stream: pricing Free column + "you're on Free now" screen ([luran-dashboard#172](https://github.com/innocent98/luran-dashboard/pull/172) → staging, 2026-12-08)
- [ ] Widget/chat (`luran-widget`/`luran-chat`): 402 upgrade-copy polish for visitors (small follow-up)
- [x] Staging deploy (`develop` `07576b50`): fr10 moved 1 `trial_expired` tenant, smoke green (2026-12-08)
- [x] Prod deploy: backend [#272](https://github.com/innocent98/luranai-api/pull/272) (`main` `80ba195a`, CD run `48091380489` green, API healthy; fr10 moved 14 `trial_expired` tenants, no WARNING line); dashboard [luran-dashboard#173](https://github.com/innocent98/luran-dashboard/pull/173) (`main` `0016001e`, Vercel prod green) — 2026-12-08
- [x] Post-deploy check: prod `GET /api/v1/subscription/plans` (NGN + USD) lists `free` first, ₦0/$0, caps per spec D4; www.luranai.com/pricing shows the Free card (2026-12-08)

### Deferred follow-ups (Free tier)
- [ ] Spec follow-ups: ticket fallback at the cap; paid cancellation lands on Free; "start Free, skip trial" signup; Free abuse limits if needed
- [x] ~~Entitlements / my-subscription do not run the trial→Free move~~ fixed in 6b (`68a02624`)
- [x] ~~`ai_actions.min_tier` is `"trial"` on Free~~ fixed in 6b (`lite`)
- [x] ~~Free feature strings include `0 …` lines~~ fixed in 6b
- [ ] Routes without the subscription check (e.g. `POST /offerings`) still read an unsettled ended trial as lapsed (403 floor copy): on the very first request, or when the trial ends while the dashboard is open; FE re-fetches entitlements once and retries (guide §4.7)
- [ ] OWNER decision: reset or grace the monthly conversation count at the Trial → Free move? (a trial ending mid-month with 51-100 counted is at Free's 50 at once; documented for the FE, guide §7 item 5); confirm the dashboard has a used-count source on Free
- [ ] Admin "extend trial" returns 400 for an ex-trial tenant (tier `free`); workaround: override to `trial` first
- [ ] WhatsApp inbound: settle runs after the dedupe row is committed; on a lasting misconfig every arq retry fails and the message is lost once retries stop (the retry is not dropped as a duplicate: `_forget_message_id`)
- [ ] `promotional_grant_service` revert still writes `trial_expired` (self-heals on next access)
- [ ] Analytics + email audiences keyed on `trial_expired` / `active` drift (use `trial_to_free` history; Free counted as active/converted)
- [ ] Admin override paid → Free does not stop provider renewals; currency override and `subscription.create` backstop edge cases
- [ ] Missing caps row → 500 on staff/chat (was 402); `settle_ended_trial` re-raises without rollback on misconfig
- [ ] chat.py stale `tenant_response` tier on first post-move request; `trial_expiring.html` title/button copy
- [x] ~~Sweep test can leak committed rows if its setup fails; split chained `is` in `test_plan_parity.py`~~ fixed in the final fix wave (`57ec5fae`)
- [ ] 402 `subscription_tier` is the stored tier, not `effective_tier()`; `conversation_limit()` duplicates the new join's cap query
- [ ] Pre-existing: chat.py creates and counts a session before the 402 subscription check; `days_until_expiry` rounding (-2 one day after)

## Dependency updates (Dependabot, monthly) — safe Dec-2026 subset BUILT 2026-12-08, PR to `develop` open, not merged; prod untouched
SOP: `docs/sop/dependency_bumps_2026_12.md` (routine process: `docs/sop/dependency_lock_and_updates.md`).

- [x] Safe subset of #269: 20 bumps at #269's exact versions; lock differs from #269 only in bcrypt, passlib, ruff, sqlalchemy
- [x] `black` 26 reformat of `app/` (18 files, formatting only)
- [x] FastAPI 0.165 nests included routers in `app.routes`: 3 route-introspection tests moved to `fastapi.routing.iter_route_contexts` (CI run 48066146616 had exactly these 3 failures)
- [x] `bcrypt` capped `<4.1` and `sqlalchemy` kept `<2.1` in `pyproject.toml`, with comments pointing at the SOP
- [x] Local: ruff + black clean; bounded Postgres tests (auth/security, DB/migrations, OpenAI SDK users) 319 passed, SQLite flow job 14 passed
- [ ] CI green on the PR head, then merge (owner)

### Deferred follow-ups (Dependencies)
- [ ] Password hashing off passlib 1.7.4 → bcrypt ≥ 5 (passlib 1.9.x from its new maintainer, or `pwdlib`/direct `bcrypt`); auth, needs a security-critical review; stored bcrypt hashes stay valid; bcrypt 5 raises on passwords > 72 bytes
- [ ] ruff 0.17: migrate the 62 `(str, Enum)` classes to `StrEnum` (check `str()`/f-string output) or ignore `UP042`
- [ ] SQLAlchemy 2.1: normalise the raw `DATABASE_URL` in `tests/conftest.py` (psycopg v3 default) and fix `create_type=False` on `platform_admin_role` for the test `create_all`; then the full suite
- [ ] Optional: Dependabot `ignore` entries for these until they land, so the monthly PR is not red for known reasons

## CD cleanup: drop the one-off encryption backfills from deploys — BUILT 2026-12-08, PR to `develop` open, not merged
SOP: `docs/sop/cd_drop_oneoff_backfills.md`.

- [x] Proved every environment is past `4f2a9b6c5d13` (one head `fr10_free_tier`; prod run 48091380489 intermediate upgrades were no-ops) and that the app encrypts and hashes every covered column on write
- [x] `cd.yml` staging + prod blocks: 7-command multi-phase block replaced by `alembic upgrade head` (same shape in both)
- [x] Scratch Postgres 15: empty DB reaches head; pre-encryption row aborts at `2c7f9a1b4d8e` and rolls back; the manual runbook then reaches head with ciphertext + hash
- [x] Docs: pre-deploy guide, workflows README, `cd_backfill_load_only.md`, `explore_b0_location.md`
- [x] Independent Opus review of the `cd.yml` diff: no blocker; guard-scope wording fixed
- [x] Key rotation (lead hold on #274): `scripts/rotate_encryption_key.py` discovers all 32 encrypted columns / 17 tables from `Base.metadata`, keyset batches, raw-token compare-and-swap, `--dry-run` / `--verify`; Dockerfile COPY; runbook + gotcha 5 fixed (the backfills are not a rotation tool); `tests/scripts/test_rotate_encryption_key.py`
- [x] Independent Opus review of the rotation script + tests: no data-loss path, no discovery gap; runbook (recreate all containers, drain the Redis queue, keep the old key with backups), progress output, exit codes and tests fixed; 11 passed
- [ ] CI green on the PR head, then merge (lead, after Adebayo's "merge")
- [ ] First staging and prod deploys after merge show no `Backfilled …` lines and reach head

### Deferred follow-ups (CD cleanup)
- [x] ~~`payment_transactions.paystack_data` plaintext JSON~~ and ~~`paystack_data_encrypted` written by nothing~~: see the "paystack_data off plaintext" module below
- [ ] Align `ENCRYPTION_MIGRATION_MODE` defaults (`config.py` True vs `encryption.py` env default false)
- [ ] `load_only` on the `ActionSecret`, `Visitor`, `VisitorSession` selects in the backfills (restore runbook robustness)

## Site Builder (AI website builder, hosted on a separate sites domain) — ON STAGING (API `800d4a7a`, renderer `sha-2a9af73`, 2026-12-30; first live 2026-12-20); NOTHING in production, `SITE_BUILDER_ENABLED=false` in production
Reconciled 2026-12-30 against `gh pr view` and `git log` in `luranai-api`, `luran-dashboard` and `luran-sites`: every Site Builder PR referenced below is merged. "Merged" is not "checked live": boxes that need a live look stay open. Owner report, 2026-12-30: deployed to staging, pictures and a full site build work (which picture source was not stated).
Design: `docs/superpowers/specs/2026-12-18-site-builder-design.md`. Plan: `docs/superpowers/plans/2026-12-18-site-builder.md` (gates G0 to G7, decisions O1 to O11).
Spike evidence (local repo, not yet on GitHub, see O3): renderer (11 blocks, 4 style families, 3 showcase sites), generator (12/12 valid, about $0.0034 per site on `gpt-6-luna`), edit loop (12/12 held-out, about $0.0005 per edit).
- [x] One-day spike: renderer, generator, edit loop (2026-12-18)
- [x] Backend merged to `develop` 2026-12-19: core, generation, edit, public API (#283), collections + inbox + content export (#285), abuse gates (#286). Fixes from the end-of-phase Opus review (reports survive site delete, preview-token gates, per-visitor form share) merged as #288, migration sb24
- [x] `luran-sites` merged 2026-12-19, extended 2026-12-20 (#12-#16): renderer, QA harness, form submit, signed `startedAt` client, preview hardening, QA worker draft fix. Deployed to staging 2026-12-20 on `sha-3920084`; smoke 22/22 passed
- [x] Dashboard Websites wave 1 (#174) and wave 2 (#175-#182) merged to `staging`; wave 2 live test passed on staging 2026-12-20 (Professional plan: generate, preview, chat edit, publish, form submit to inbox, CSV); #182 fixed forms never being on a page; 16 real captures committed
- [x] Backend follow-ups merged 2026-12-19/20: #293-#302 (staging builder flag, preview keys, backup cron per stack, form block contract, QA client with gate off, signed `startedAt` in monitor mode, custom domains backend with migration sb25, staging QA-gate start-up exemption). Staging deploy of c9d284fb green, sb25 applied
- [ ] **Next: QA service VM and `SITE_QA_GATE=enforce` (needs a captured real draft round trip); dashboard Domains UI; edge TLS for custom domains; live checks not yet run (unpublish, address change, undo/redo, limit and lapse paths, form edit/delete, content-export buttons); production promotion (needs Adebayo's word), then production Paystack data move and #281**
- [ ] Phase 0 foundations: billing fixed, `luran-sites` on GitHub, contract v1 and schema parity, hosting spike (D13), sites domain, model eval harness, benchmark set
- [ ] Phase 1 platform core (backend): BUILT and merged to `develop` (tables, versions, entitlements, generation, edit, preview tokens, public read API, abuse gates, collections); proven on staging by the chat-first live test of 2026-12-23/24; custom-domain endpoints (#300) and the real QA client (#298) are merged, the QA service itself is not deployed
- [ ] Phase 2 renderer to production grade: host routing and ISR, data-bound blocks, 20 fonts, more variants and blocks, SEO, accessibility, widget `open({prompt})` and real-tenant proof
- [ ] Phase 3 quality loop: Chromium QA worker, render checks, vision critique, publish smoke checks, resource measurement
- [ ] Phase 4 editor and wizard (dashboard): wizard, editor, theme and fonts, assets, versions, publish, domains, inbox, analytics
- [ ] Phase 5 collections and commerce v1: forms to encrypted entries, inbox, content export BUILT and merged (#285); owner notifications, WhatsApp/chat order requests, bookings, Turnstile, per-plan limits not built
- [ ] Phase 6 hosting and domains: staging renderer live; custom domains backend MERGED (#300, TXT proof, SSRF-safe DNS, retirement hold, TLS ask endpoint); edge TLS and dashboard Domains UI not built; production renderer, atomic publish, rollback, takedown and restore drills, monitoring not done
- [ ] Phase 7 hardening and design-partner beta, then GA
- [ ] Release 2: code export, Paystack checkout via subaccounts, automations, blog/CMS, more blueprints
- **2026-12-20 PIVOT:** the spec-and-wizard product shape above is being replaced by the chat-first builder in the next section. Phases 2 (spec renderer blocks, fonts), 4 (wizard, editor, theme panel) and the Release 2 items "Paystack via subaccounts" and "more blueprints" are **superseded**; hosting, publish, domains, forms and inbox, QA service, abuse gates and plan gating are kept.

## Site Builder, chat-first rebuild (prompt-to-website, AI writes the page) — DESIGN APPROVED 2026-12-20 (Adebayo: "Approve"); plan written; S0 to S7 MERGED (2026-12-20 to 12-25) and on staging; S8 removal open
Design: `docs/superpowers/specs/2026-12-20-site-builder-chat-first-design.md` (supersedes decisions D1, D6, D12 of the 12-18 design). Plan with pinned interfaces and per-stream tasks: `docs/superpowers/plans/2026-12-20-site-builder-chat-first.md`. Waves: W1 S2 renderer+contract and S1 scan+storage; W2 S3 engine, S4 chat API, S6a payments backend; W3 S5 chat UI, S6b checkout part+orders UI, S7 QA; W4 S8 removal and live test. Launch store scope (approved with the design): cart by quantity, buyer name/phone/email and free-text delivery note, one currency, no variants or stock; "order on chat" opens the widget with the cart (existing lead/quote alert, no orders-table write).
Decisions 2026-12-20 (Adebayo): chat can change anything, so the AI writes HTML, CSS and light JS (approach C: Luran supplies real parts as custom elements); launch includes enquiry, WhatsApp and chat ordering AND real Paystack checkout, all added by prompting; checkout uses the tenant's OWN Paystack keys (encrypted, entered in Settings, never in chat); image upload and AI image generation, capped by credits; projects with saved chat history and versions; UI uses Luran's dashboard design system; model comparison capped at USD 6.
- [ ] **S0 Model comparison and `AnthropicClient`** (session `model-compare`, branch `feature/anthropic-client`): client implemented and tested; 4 prompts x gpt-6-luna / Haiku 5.5 / Sonnet 5.5 / Opus 5.5 plus one edit round; REPORT.md + side-by-side viewer in the shared notes folder; spend vs the USD 6 cap (client merged, #305; the comparison report is not in the repo, so left open)
- [x] **S1 Bundle contract, static safety scan, version storage** (backend, plus the shared schema in luran-sites): bundle schema and size caps; scan rules (credential and card inputs, secret-like field names, outside scripts/iframes/form actions, `javascript:`/`data:` URLs, eval, cookie access); hostile-page tests; migration for bundle storage (merged: #306, #307, #308, luran-sites#17)
- [x] **S2 Renderer serves bundles** (luran-sites): static bundle route, tenant CSP, same-origin `js`/`css`, parts runtime (`luran-form`, `luran-products`, `luran-whatsapp`, `luran-chat`, `luran-reviews`, `luran-hours`, `luran-map`), `/_luran/*` data proxy, preview and click-to-select bridge; widget `Luran.open({prompt})` (merged: luran-sites#18 to #22; the chat widget on a published bundle was not exercised in the live test)
- [x] **S3 Generation and edit engine** (backend) `feature/bundle-engine` (2026-12-21, `docs/sop/site-bundle-engine.md`): BUILT and run for real against Anthropic; #313 merged 2026-12-23; end to end through S4's real `sink_for` (2026-12-22)
  - [x] Brief assembly, design direction step (Haiku 5.5, fonts from the renderer allow-list)
  - [x] Build: one streamed Sonnet 5.5 call (not parallel sections), block output format, `section_ready` progress events
  - [x] Claim grounding (phones, e-mails, prices, addresses, statistics, badges, testimonials, links) and one repair turn; second failure is a free failed job with plain-English message
  - [x] Edit as patch ops through S1 `apply_patch` / `save_bundle_version`; whole bundle under 25k tokens with prompt caching, outline otherwise; stale head retried once; "go back" restores with no model call
  - [x] Project brief memory (at most 1,500 tokens, flat over 60 messages), stored in `site_briefs` and written with the job that closes
  - [x] Streaming (`llm.stream` on both providers) and Redis stream `site-job:<id>` (24 h)
  - [x] Credits metering on the job ledger (reserve / settle / release, 402 `credits_exhausted`); allowance from the plan's `max_site_credits_per_month` (JSON by tier as a fallback), no migration
  - [x] Real run, USD 1.48 total: a site costs about USD 0.10 to 0.12 (10 to 13 credits) and takes 65 to 73 s; an edit USD 0.03 to 0.07 and 7 to 33 s; no 390 px overflow in any of 12 saved sites; hostile "bank login form" refused free in 4 s (evidence in `docs/evidence/bundle-engine/`)
  - [x] Wired as the chat API's `JobRunner` (`EngineJobRunner` queues on the Site Builder arq queue; worker `run_site_chat_job`); it is the default runner (`UnavailableRunner` only when a test installs it); tested end to end with the real `sink_for` (`tests/site_builder/test_engine_e2e.py`)
  - [x] Allowances per plan set to Adebayo's numbers (2026-12-23, branch `chore/site-plan-allowances`, migration `sb29_site_plan_allowances`, `docs/sop/site-plan-allowances.md`; Growth sites 10 -> 8 removes nothing, the cap is create-time only)
  - [ ] Engine-side contrast pass for gold accents (2 of 4 sites still have one QA contrast error)
- [~] **Q3 Design quality** (merged: #325, luran-sites#27 and #30) (2026-12-24; backend `feature/site-design-quality`, renderer [luran-sites#27](https://github.com/innocent98/luran-sites/pull/27); SOP `docs/sop/site-builder-design-quality.md`; FE guide `docs/fe-integration-guide-site-bundles.md` section "Sample content blocks publishing"; merged 2026-12-24/25)
  - [x] Root causes found: the guide told the model to drop any section it could not prove (3-section pages), and `AnthropicClient` ignored `reasoning_effort` (the old hard-coded `"low"` was a no-op)
  - [x] Site-type playbooks (restaurant, ecommerce, portfolio, agency, organisation, event, landing, general) chosen by the art director; at least 6 home sections; premium type and spacing scale; creative layout ideas; sample-testimonial policy
  - [x] `<luran-nav>` part (hamburger drawer, Escape, focus return) in luran-sites, allowed by the backend scan, used by default in the guide's header shell; three-column mobile-friendly footer pattern
  - [x] Structural check plus one soft improvement call (home sections, nav part); never fails a build; off switch `SITE_ENGINE_IMPROVE_PASS`
  - [x] Thinking effort per task from settings, sent as `output_config.effort` (build `high`, edit/repair/direction/memory `medium`, never `low`); **Sonnet 5.6 for every engine task** (owner decision 2026-12-24), price added, output-token and timeout limits raised for always-on thinking, forced tool choice avoided; **no billed comparison was possible (no key in the environment): high vs xhigh still to run**
  - [x] Artwork: the model draws inline SVG (hero, icons, dividers, patterns) from a new guide section, per-site-type ideas and a structural check (3 drawings on the home page); photographs stay with the picture stream
  - [x] QA: `QA_MOBILE_NAV_MISSING` (error) and `QA_SECTIONS_FEW` (warning) in the worker; owner sentences in the backend
  - [x] Sample-testimonial gate: marked samples exempt from grounding, shown with a "Sample" tag in the preview, publishing asks for confirmation with 409 `sample_content_confirmation_required` (was a 422 refusal until 2026-12-25) (captured; FE guide updated)
  - [x] Motion system (2026-12-24): guide section with a tested CSS/JS/markup vocabulary (staggered reveal, hero entrance, drifting gradient, marquee, count-up for real figures, SVG line-draw, floating shapes, hover/press, blurring header), per-site-type `MOTION` lines, "more premium/creative" read as layout + type + colour + art + motion together, static checks (reduced-motion block, hidden starts gated by the `js` class, transform/opacity only) in the single improvement call, worker codes `QA_MOTION_IGNORES_REDUCED` / `QA_MOTION_HIDES_CONTENT`; no GIFs
  - [ ] Video from a pasted link (owner decision 2026-12-30; SOP `docs/sop/site-video-embeds.md`): YouTube and Vimeo play on the page, any other video link is a "Watch video" button. Built on `feature/site-video` (this repo, luran-sites#37, luran-dashboard#195); not merged, renderer not deployed, not tried on staging or with the real model
  - [ ] Later (parked, not dropped): AI-generated video loops with plan credits. Needs somewhere to store and serve the files, and there is no budget for that now
  - Not doing (owner decision 2026-12-30): video uploads by users, direct `.mp4` playback, background video
  - [x] Merged; renderer image deployed (`sha-2a9af73` contains #27 and #30); corpus re-vendored (`SOURCE.json` at luran-sites `baaeec9b`)
  - [ ] Staging build with the new prompt: section count, `<luran-nav>`, sample markers, real cost per build and edit; revisit the credit reserve (with Q1) and `medium` edit effort
  - [x] Dashboard: publish dialog lists the samples with "Publish anyway" (luran-dashboard#189 and #192, merged to `staging` 2026-12-25; supersedes the old remove/use-my-reviews dialog)
- [~] **S4 Projects, threads, messages, history API** (backend): projects as sites, threads, messages tied to versions, restore, uploads, AI image generation with per-plan caps, credits API
  - [x] T1 Contract first (branch `feature/site-chat-api`, 2026-12-21): `app/schemas/site_chat.py` models, 51 placeholder fixtures in `tests/site_builder/fixtures/chat_api/`, OpenAPI `docs/openapi/site-chat.openapi.json`, guide skeleton `docs/fe-integration-guide-site-chat.md`, contract test. **Contract draft: no routes exist yet; S5 builds against this.**
  - [x] T1b `JobRunner` seam, job event stream, `engine_unavailable` stub (PR #311). **The stub must be replaced by S3 before production.**
  - [x] T2 tables and migration `sb27_site_chat` (threads, messages, briefs, image kind, generated source, plan allowances); round trip on a scratch Postgres
  - [x] T3 endpoints (projects, threads, messages, jobs, SSE) with cross-tenant 404 tests
  - [x] T4 history and restore (`GET /projects/{id}/versions`, restore as a new head)
  - [x] T5 uploads and slots (tenant-checked refs); T6 AI images (`SITE_AI_IMAGES_ENABLED=false` by default, plan cap, credits, failures free); T7 `GET /credits`
  - [x] T8 SOP `docs/sop/site-chat-api.md`; FE guide `docs/fe-integration-guide-site-chat.md` from 55 live captures (`docs/fe-integration-captures/site-chat/`, engine/Cloudinary/picture model stubbed and labelled)
  - [ ] Merged to `develop` (#310, #311, #314), engine (S3) wired (#313) and plan numbers decided (#317): DONE. Still open: real Cloudinary and picture provider confirmed separately (owner reported on 2026-12-30 that pictures work on staging, source not stated)
- [x] **S5 Chat builder UI** (dashboard): projects sidebar, chat, live preview, click-to-select, versions, publish, credits meter, empty-state prompt box; Luran design system; replaces wizard and editor (luran-dashboard#183 merged to `staging`; used in the 2026-12-23/24 live test; removing the wizard code is S8)
- [~] **S6 Commerce** (backend + luran-sites + dashboard): Settings > Payments (encrypted keys, validated), `luran-checkout`, server-side cart pricing, Paystack webhook, orders view and CSV, WhatsApp cart order; Opus review; Paystack test-mode proof
  - **S6a backend** (branch `feature/site-payments-backend`, migration `sb28_site_commerce`, SOP `docs/sop/site-payments.md`, FE guide `docs/fe-integration-guide-site-payments.md`): #309 merged 2026-12-21 after the Opus money-path review and its fixes
    - [x] T1 payment settings: `PUT/GET/DELETE /site-payments` (encrypted secret, read-only Paystack check on save, mode from key prefix, masked reads, plan gate `site_publish` on save, 10 saves per hour, audit); secret absent from responses and logs (test)
    - [x] T2 orders: `site_orders`, `GET /site-orders` (status and site filters, cursor paging), CSV export with formula guard (also TAB, CR and whitespace-then-formula, branch `fix/orders-csv-formula-guard`, 2026-12-23), owner notice (audit log) on paid and mismatch
    - [x] T3 checkout: `POST /public/sites/{host}/checkout` (catalogue pricing only, qty 1..50, 40 lines, one currency, refusals pinned by tests, per-visitor and per-site limits, pending-flood cap)
    - [x] T4 verification: `verify_order` (success AND amount AND currency; idempotent; mismatch terminal; errors leave pending), buyer return endpoint, arq poller every 2 min for 24 h then `expired`, optional signed webhook that only triggers a verify
    - [ ] T5 docs done (SOP, FE guide with captures, this list); Opus review done (#309). A test-mode checkout to a Paid order passed on staging (live test 2026-12-23/24), but no response capture was committed, so the FE guide still labels the Paystack shapes as mocked
    - [x] S6b: `<luran-checkout>` part, return page, Settings > Payments and Orders UI (luran-sites#25, luran-dashboard#184, #315; live-tested on staging)
- [x] **Forms on bundle sites accept enquiries** (bug found on staging 2026-12-23; #319 merged 2026-12-24; SOP `docs/sop/site-bundle-form-intake.md`)
  - [x] Root cause: nothing created a `site_collections` row for a `<luran-form>` (the wizard did it for SiteSpec sites), so the renderer's POST got 404 `form_not_found`
  - [x] Publish creates one active collection per distinct form name (header, footer and pages), before the "already live" return so a re-publish heals a live site; same name with different fields is 422 `form_fields_conflict`; more than 10 forms 409 `collection_limit`
  - [x] Idempotent and additive (owner tuning kept, fields added, dropped fields kept while entries exist, nothing deleted, archived form reactivated); new field type `time`; form names must start with a letter (safety scan)
  - [x] End to end test: publish, renderer-style POST 202, owner inbox and CSV, 422 `validation_failed`, no duplicate on second publish, draft takes nothing; live capture `docs/fe-integration-captures/site-bundle-forms/`; FE guide section added
  - [x] After deploy: republish the staging site (heals it) and submit `/enquiry` from the real renderer (2026-12-24: browser submit 202, message in the owner inbox; `docs/sop/site-builder-staging-live-test-2026-12-24.md`)
  - [x] Found and fixed in the next item: the other parts read `bound` fields hard-coded empty for bundle sites and the by-host `widget` was never set (SOP, "Other parts")
- [x] **Staging live test of the chat-first builder** (2026-12-23 and 2026-12-24, `docs/sop/site-builder-staging-live-test-2026-12-24.md`): build, three edit kinds, two refusals, restore, publish, enquiry form, WhatsApp, hours and map, business address field, Paystack TEST checkout to a Paid order, all passed on staging. Open: site title from business name, publish dialog refresh, build cost, form delivery-address field, chat widget live check, photo upload and decline/webhook paths, test data cleanup
- [~] **Builder UX pass (Q4)** (luran-dashboard#187 into `staging` and luran-sites#31, both merged 2026-12-24; SOP `docs/sop/site-builder-builder-ux.md`; no backend change)
  - [x] Menu folds on the builder routes with a re-open control, remembered; draggable, keyboard-accessible chat/preview divider, width remembered
  - [x] Page tabs from the project's own `pages`; Select/Browse switch so preview links navigate; tab follows the page
  - [x] Real device frame (phone 375, tablet 768) so the site's hamburger shows
  - [x] Publish dialog and "Live" badge refresh after publish and take-offline (builder cache, not only the old sites cache)
  - [x] Click-to-select resolves the section from the pointer position (renderer bridge); header-only picks reproduced in a browser test, **not** on the real staging site
  - [ ] Both PRs merged and the renderer deployed (`sha-2a9af73`). Still open, re-walk on staging: three different section picks, Browse across pages, phone hamburger, publish then reopen the dialog
- [~] **Builder layout, page selector and full screen (Q9)** (dashboard PR [#188](https://github.com/innocent98/luran-dashboard/pull/188) `feature/builder-layout-fullscreen` into `staging`, merged 2026-12-25; SOP `docs/sop/site-builder-builder-layout.md`; no backend or renderer change)
  - [x] One top-bar Menu button folds the dashboard menu **and** the websites list together (one remembered choice); the list returns as an overlay drawer from the page header, with focus handling and Esc
  - [x] Row of page tabs replaced by one compact page selector in the preview toolbar (keyboard native; follows links followed in Browse)
  - [x] Full screen preview: the site alone, edge to edge; browser Fullscreen API with a CSS fallback; Esc and a floating Exit control; links navigate
  - [x] Select/Browse hint shortened; divider width memory, device frames 375 / 768 and publish refresh re-checked (tests and dev-mock screenshots)
  - [ ] Merged. Still open: look at it on staging with a real site and a real phone; check the browser's native full screen in a real browser
- [x] **Fix: false "You have used all of this month's website credits" mid-job** (staging 2026-12-24, thread `67c16a10`, 1,419 credits left; #323 merged 2026-12-24; SOP `docs/sop/site-builder-credit-reserve-fix.md`)
  - [x] Cause: `spend_guard` stopped a job when its cost reached its small hold (15 credits edit / 25 build) and the runner reported it as allowance exhausted
  - [x] A running job is never cut off for costing more than its hold or for a low allowance (Adebayo, 2026-12-24: no hard cap): it settles its actual cost, a small overdraft is allowed, the next request is refused before it starts; only a high runaway backstop (`SITE_CREDIT_RUNAWAY_USD` 2.00) stops a job, with its own message and code `job_credit_limit`; settle and release unchanged
  - [x] Regression tests: pricey job with allowance settles actual cost, overdraft then pre-start refusal, exhaustion before start still refuses, backstop gets the honest message
  - [ ] After deploy: re-send "add pictures to the homepage too" on the staging portfolio thread; dashboard shows `job_credit_limit` as a plain failure
- [~] **Bundle parts draw real data** (staging audit 2026-12-23; #321 merged 2026-12-24; SOP `docs/sop/site-bundle-live-data.md`; FE guide section "Live data for the parts")
  - [x] `bound.contact.whatsapp`: the tenant's connected WhatsApp number (first linked, 8 to 15 digits), only when a page places `luran-whatsapp` or `luran-chat`
  - [x] `bound.hours` (company profile `support_hours`, display text only, no "open now" guess) and `bound.contact.address` (new `tenants.business_address`, migration `sb30_tenant_business_address`, set via `PUT /tenant`), only when a page places `luran-hours` / `luran-map`
  - [x] `bound.reviews` stays empty on purpose: the only review data is the private support-chat rating (no name, no consent to publish); decision recorded in the SOP
  - [x] By-host `widget {tenantId, publicKey}` for a published bundle that places `<luran-chat>` (active key only; never in a draft preview); `ensure_chat_key` moved before the "already live" return so a republish heals
  - [x] The generator is told which facts exist (`whatsapp_linked`, `address_on_file`, `hours`, `reviews`) and to ask the owner for the missing one instead of placing a dead part; test with a scripted model
  - [x] 26 tests (each source, publish then by-host payload, draft preview, legacy site untouched) and a live capture `docs/fe-integration-captures/site-bundle-live-data/`
  - [x] **luran-sites:** load the widget only on pages that place `<luran-chat>` (luran-sites#26, merged 2026-12-24)
  - [x] **Dashboard:** a `business_address` field in the company profile form (luran-dashboard#185, merged 2026-12-24; saved and read back on staging)
  - [ ] After deploy: republish the staging site, link a WhatsApp number, set hours and address, then check the four parts in a browser (WhatsApp, hours and map passed 2026-12-24; the chat widget was not placed, so it is still unchecked)
  - [ ] Deferred: an owner-approved testimonial store for `luran-reviews`; structured hours for "open now"; saving an address or hours the owner types in the chat
- [~] **S7 QA and abuse adaptation**: render QA checks on bundles, lookalike text scan, takedown unchanged
  - [x] T1 QA worker renders bundles (luran-sites `feature/bundle-qa`: `QA_CSP_VIOLATION`, `QA_UNFILLED_IMAGE_SLOT`, element-naming overflow; SOP `bundle-qa.md` there)
  - [~] T2 backend gate for bundles: #316 merged 2026-12-23: error blocks with a 422 listing code, page, section, element and our own sentence (no worker text echoed), warnings return as `quality_check` beside `data` on `POST /sites/{id}/publish`, unknown codes follow the worker's severity, worker down is a retryable 503; 29 tests, live capture 55 to 60 against a STUB worker; SOP `docs/sop/site-bundle-qa-gate.md`. **Open:** a real worker round trip on a bundle draft (needs the QA VM), page cap 6 vs 12-page bundles
  - [ ] T3 runbook update and QA VM (Adebayo's item); the gate stays `off` on staging until then

- [ ] 2026-12-30 First-generation setup wizard removed (luran-dashboard#193) and spec generator + `POST /sites/{id}/generate` removed (luranai-api#340): both PRs open, not merged. Open: unrouted first-gen screens, `POST /sites`, brief intake, linter, SiteSpec (with S8).
- [ ] **S8 Removal and close-out**: delete `SiteSpec`, linter, blueprints, 16 section renderers, wizard and style panel; delete the staging test site; docs, SOPs, FE integration guide from real captures; live staging test of three edit kinds, a test-mode payment, close and reopen a project
- [ ] Credit allowances and top-up prices per plan (after S0 numbers; Adebayo decides)
- [ ] Owner items: sites domain to the Public Suffix List after O1; ~~image-generation provider and monthly cap~~ (decided 2026-12-24: OpenAI `gpt-image-2.6-flare`; caps are the plan allowances, see the AI pictures section); whether Free keeps one draft

## payment_transactions.paystack_data off plaintext — PR 1 MERGED as #280 (2026-12-19), STAGING data move run and verified 2026-12-19; prod data move after the next promotion; PR 2 (#281, drop the column, draft) must NOT merge before prod has run it

SOP: `docs/sop/paystack_data_encryption.md`. Found by the 2026-12-18 prod encryption verification (32 columns clean, this one a known gap; prod had 3 rows).

- [x] Inventory of every key read from or written to `paystack_data` (bookkeeping vs PII), in the SOP
- [x] Migration `pay01_billing_meta_card_fp` (`billing_meta`, `card_fingerprint_hash` + index); one head; upgrade / downgrade / upgrade round trip on a scratch Postgres
- [x] `billing_meta` whitelist enforced by the model (`BILLING_META_KEYS`), all five bookkeeping write paths moved
- [x] charge.success and the Paystack downgrade store only the stripped encrypted copy; allowed keys unchanged
- [x] Same-card fraud check uses `card_fingerprint_hash` (HMAC, optional `CARD_FINGERPRINT_KEY`); parity tests (same card flagged, different not, legacy + new storage)
- [x] `scripts/migrate_paystack_data.py` (`--dry-run`, `--verify`, batched, resumable, per-row round-trip check, no payload values in output); 16 tests; rehearsed on a scratch DB
- [x] `rotate_encryption_key.py` covers the encrypted columns (auto-discovered); test pins it
- [x] Opus review round 1 fixed: bookkeeping dual-written into `paystack_data` (non-PII mirror) so rollback and mixed-version deploys are safe; `CARD_FINGERPRINT_KEY` required outside dev/test; script recount + default batch 100; `id` and `gateway_response` added to the encrypted copy's allowed keys
- [x] Deploy prerequisite: `CARD_FINGERPRINT_KEY` added to the staging and prod encrypted env files (#284, merged 2026-12-19); staging deployed and healthy
- [x] CI green on the PR head; merged as #280 (2026-12-19)
- [x] Staging data move run by Adebayo 2026-12-19: dry-run, run, `--verify` (5 rows, 0 plaintext left, 0 bad) and `rotate_encryption_key.py --verify` (32 columns, 0 old/invalid). Still open: a test-mode payment check on staging
- [ ] Prod: deploy, then `migrate_paystack_data.py` dry-run, run, `--verify` (commands in the SOP); `rotate_encryption_key.py --verify` still exit 0
- [ ] PR 2: drop `paystack_data`, the mirror and the read fallbacks (stacked, after soak; needs every container on the PR 1 image)
- [ ] Follow-ups: `payment_transactions.customer_email` / `customer_code` are plaintext PII columns; `logger.error(f"... {e}")` in `webhooks.py` and `webhook_handler_service.py` may log payload text

## Site Builder, AI pictures ON (stream Q2) — MERGED 2026-12-24 (#324, luran-sites#28, luran-dashboard#186) and on staging; owner reported pictures work on 2026-12-30, the GPT Image call is not separately confirmed

SOP: `docs/sop/site-builder-pictures-on.md`. FE guide: `docs/fe-integration-guide-site-chat.md` ("Builds paint their key pictures"); captures `docs/fe-integration-captures/site-chat-pictures-on/`.

- [x] Image provider verified against OpenAI's docs: `gpt-image-2.6-flare`, 1536x1024, medium, about USD 0.034 a picture (recorded as USD 0.04 = 4 credits); `gpt-image-1` was shut down 2026-10-23
- [x] `SITE_AI_IMAGES_ENABLED` defaults to true; model, size, quality, per-build settings in `app/core/config.py`
- [x] A build paints its key pictures (hero first, then main sections) before the first save: empty slots only, at most 6, at most half the plan's monthly pictures, never people or logos, only what the plan and credit allowance cover (checked again under a tenant lock)
- [x] Each delivered picture settles as an `image` job row (counts against the plan cap and credits); undelivered ones are free failed rows with their cost; a failed build keeps their cost; none of it counts toward the failed-job cap
- [x] Slot cap raised from 8 to 16 in the engine design guide; alt text is the picture brief
- [x] `GET /credits` `ai_images.remaining`; dashboard shows the per-picture credit cost and pictures left
- [x] Renderer draws designed fallback art for an empty slot (no grey "no photo" box)
- [x] 26 backend tests, renderer and dashboard tests, live captures with a scripted model and a fake provider
- [x] CI green on the three heads, then merged by the lead
- [ ] **First real generation on staging (Adebayo): confirm the OpenAI key and organisation can use GPT Image models; one new site shows its pictures** (owner 2026-12-30: pictures work; AI versus stock not stated)
- [ ] Follow-ups: brand-seeded fallback art; real cost from the provider response; art-direction line from the design step; manual-vs-build race on the last monthly picture (at most one over)

## Site Builder, edits paint pictures, free stock photos, visible failures (stream Q8) — MERGED 2026-12-25 (#331, luran-sites#34; then #338, luran-sites#36, #339) and on staging; no real-provider run recorded by the build streams

SOP: `docs/sop/site-builder-pictures-edit-stock.md`. FE guide: `docs/fe-integration-guide-site-chat.md` ("Edits paint pictures, free stock photos, visible failures (Q8)"); captures `docs/fe-integration-captures/site-chat-pictures-edit-stock/`.

- [x] Edits paint the empty slots they add or re-describe (every empty slot when the message is about pictures), hero first, within `SITE_AI_EDIT_IMAGES_MAX` (4), the plan's pictures and the credit allowance; never an owner upload, never a person or brand slot; a failure never fails the edit
- [x] The reply says truthfully what was made, skipped and why; additive `pictures` detail on the job status; no new SSE event
- [x] Provider failures are visible: classified OpenAI errors (org not verified, model not found, bad parameter, out of balance, key refused), every undelivered try is a free failed `image` row with `error_code` and `request.detail`
- [x] Free stock photos behind `StockClient`: **Unsplash** first (hotlinked, download-tracking ping, credit links with UTM) then **Pixabay** (downloaded and stored, 24 h search cache); `SITE_STOCK_PHOTOS_ENABLED` (default true, inert without `UNSPLASH_ACCESS_KEY` / `PIXABAY_API_KEY`); `AssetSource.STOCK` + `site_assets.credit` (migration `sb31_site_stock_photos`, idempotent); no AI picture, no credits; honest reply when no key (says what Luran can do instead and how many AI pictures are left)
- [x] Visible failures: one INFO log line per picture pass (`... pictures: ai=... failed=... skipped=...`) in the `site_worker` container (`luran_staging_site_worker`), including the skip paths that logged nothing before
- [x] Renderer (luran-sites #34): hotlinked `images.unsplash.com` slot address and CSP `img-src`, `photoCredits` credit line on pages that show a stock photo
- [x] Direction change (2026-12-25, owner: no photo credit shown to visitors): luran-sites #36 removes the footer line and renders no credit UI; Pixabay is the first and default stock source (downloaded to Cloudinary, size cap + deadline, soft failure), Unsplash is off behind `SITE_STOCK_UNSPLASH_ENABLED=false` (code and tests kept; turning it on needs a visible credit); SOP `docs/sop/site-builder-pictures-edit-stock.md`
- [ ] VPS: add `PIXABAY_API_KEY` to the `.env` (Adebayo), restart API and `site_worker`, then check a stock photo end to end (the key is in the encrypted env files since #339; the VPS `.env` and a stock photo are not confirmed)
- [ ] Decide what to do with existing sites that hotlink Unsplash photos (now uncredited)
- [x] Tone: the stand-in note once per site (portfolio wording for photography/portfolio sites); `source.origin` and `source.credit` on slots for one publish-time notice
- [x] Bug fixed: the served bundle now carries picture addresses (the renderer could not draw an asset id), so pictures show on preview and published sites
- [x] `@@slot` no longer empties a filled slot
- [x] 38 new tests (+ 4 renderer files), migration test, live captures with a scripted model and fake providers
- [x] CI green on the pushed head, then merged by the lead
- [ ] **Superseded while Unsplash is off (#338, `SITE_STOCK_UNSPLASH_ENABLED=false`); only needed if it is turned on again.** **Adebayo: get an Unsplash Access Key (unsplash.com/developers, new app, name without "Unsplash"), add the three lines `UNSPLASH_ACCESS_KEY`, `UNSPLASH_SECRET_KEY`, `UNSPLASH_APP_ID` (already in the encrypted env files; only the access key is used) to the staging `.env` on the VPS (and optionally `PIXABAY_API_KEY`), recreate `api worker site_worker` (SOP "Get the keys"); confirm the OpenAI organisation can use GPT Image models; re-test the photographer site; apply for Unsplash production (demo is 50 requests an hour)**
- [ ] Follow-ups: stock photos in a build, per-tenant limit on stock lookups, dashboard credit line + `images.unsplash.com` image allow-list + publish notice, re-pick a photo Unsplash removes, Cloudinary clean-up of AI and Pixabay assets on site delete

## Site Builder, site name and address from the business name, form delivery address, plain checkout messages (stream Q6) — MERGED 2026-12-25 (#328, luran-sites#32) and on staging; no dashboard change needed

SOP: `docs/sop/site-builder-naming-checkout.md`. FE guide: `docs/fe-integration-guide-site-naming-checkout.md`; captures `docs/fe-integration-captures/site-naming-checkout/`.

- [x] A new project's title and web address come from the tenant's business name (`app/site_builder/naming.py`), the first message only as the fallback; the engine's brief now states the real business name
- [x] Slug rules: accents folded, emoji dropped, cut at a word at 40 characters, fallback to the message then `site-xxxxxx`, numbered when taken, reserved/brand words adjusted; tests for spaces, accents, emoji, very long, duplicate, empty
- [x] ~~Address permanent once published (409 `slug_locked`)~~ SUPERSEDED 2026-12-25 by Q12 below: the address is editable at any time. Still true: the address is not re-derived from a later business-name change; title rename allowed
- [x] Form part: `address` token = optional "Delivery address" textarea (500 characters, autofill hint); backend form intake, the bundle safety scan allowlist and the model's design guide accept it; CSV formula guard covers it (tested)
- [x] Checkout: every refusal code keeps its code and status and has a plain what-happened-and-what-to-do message (`orders.CHECKOUT_MESSAGES`, renderer `CHECKOUT_COPY`); `payment_provider_error` gains `details.reason` (`refused` / `unreachable`); code to message table in the SOP
- [x] Vendored renderer contract refreshed with `scripts/sync_site_contract.py` (the stale copy still held the removed "Built with Luran" footer)
- [x] Real captures from the running app (project creation, address lock, 17 checkout refusals, delivery-address form, inbox, CSV)
- [x] CI green on both heads, then merged by the lead; renderer deployed to staging (`sha-2a9af73` contains #32)
- [ ] Not exercised: a real Paystack refusal (MockTransport only), the model choosing `address` in a generated form, the renderer's delivery-address form checked in a browser against the deployed API
- [ ] Follow-ups: (CSV phone numbers fixed, see the Q7 section below); `order_too_small` once Paystack's per-currency minimum is known

## Site Builder, change the web address at any time, old address redirects (stream Q12) — MERGED 2026-12-25 (#336, luran-sites#35, luran-dashboard#191; #337 followed) and on staging

SOP: `docs/sop/site-builder-address-rename.md`. FE guide: `docs/fe-integration-guide-site-address-rename.md`; captures `docs/fe-integration-captures/site-address-rename/`. Migration `sb32_site_address_alias`.

- [x] `slug_locked` removed: a draft or published site can change its address (same validation as a new site), ledger row per change (`site_address_changes`)
- [x] Old address of a published site kept as a redirect alias (`site_slug_aliases`, unique across tenants) for `SITE_ADDRESS_ALIAS_DAYS` (90); nobody else (not even another site of the same tenant) can take it; the same site can take it back; the owner can release it early; at most 5 per site; expired aliases ignored at once
- [x] Rate limit 3 changes per 24 h per published site (`429 slug_change_rate_limited`); drafts unlimited
- [x] By-host answers an old host with `host` = old, `primaryHost` = new (renderer's existing `308`); purge of old and new host on rename, release and later publishes; served spec carries the current slug
- [x] Delete and account purge turn live aliases into bounded holds; completeness guard seeds both tables
- [x] Renderer: `308` carries `Cache-Control: public, max-age=60` (luran-sites#35)
- [x] Security review fixes: a reported or suspended site never frees an address (one predicate `slugs.address_locked`: rename, release, cap eviction, expired aliases, delete); a live rename passes the publish brand gate
- [x] Dashboard: editor always editable, confirm for a public site, new address with Copy/Open, old-address list with Stop forwarding, exact errors (SOP `docs/sop/site_address_edit.md` in the dashboard repo)
- [x] Tests (50+ new), migration test (upgrade, downgrade, idempotent over a model-built DB), live run against the real API and renderer, real captures
- [x] CI green on all three heads, merged by the lead; renderer deployed to staging (`sha-2a9af73` contains #35)
- [ ] Not exercised live: the new cache header, the Redis purge queue, expiry after 90 days
- [ ] Follow-ups: redirect an unpublished site's old address; cron to delete expired alias rows; email the owner on an address change; admin view of the ledger

## Site Builder, the AI sees pictures the owner attaches in chat (stream Q10) — MERGED 2026-12-25 (#335, luran-dashboard#190) and on staging; real-model check of attached pictures not recorded

SOP: `docs/sop/site-builder-chat-image-input.md`. FE guide: `docs/fe-integration-guide-site-chat.md` (`POST /chat-attachments`, `attachments`, `chat_images`); captures `docs/fe-integration-captures/site-chat/62` to `75`.
- [x] Private store and validation (magic bytes, pixel caps, EXIF/GPS dropped, tenant isolation, orphan sweep, purge), migration `sb33`, three routes, `attachment_ids` on projects and messages, `chat_images` in `GET /credits`
- [x] Engine: image blocks on direction, build and edit; reference-vs-content guide (only when pictures are present); `use=image-N` placement of owner photos; carry-over after a clarifying question
- [x] Safety: text in pictures is never an instruction and never a grounded fact (adversarial test)
- [x] Tests (53 new) and real local captures; credit cost of a 1440x900 screenshot: 1,716 tokens, about $0.0034 a pass, under 1 credit on top of the build
- [x] Dashboard composer: attach button, drag and drop, paste, thumbnails, errors, pictures in the bubble (luran-dashboard#190, merged to `staging`)
- [ ] **Real-model run on staging** (no Anthropic key was available to this stream): Figma screenshot, UI screenshot, owner logo and hero photo; record measured credits
- [ ] Deferred: transparency lost on placed logos (`upload_site_image` flattens to JPEG); vision QA of the result against the reference; pictures carried across more than one turn

## Site Builder, deleting a website keeps its paid orders — BUILT 2026-12-30, PR to `develop` open, not merged

SOP: `docs/sop/site-builder-delete-keeps-orders.md`. FE guide: `docs/fe-integration-guide-site-builder-core.md` 4.9.

- [x] `DELETE /sites/{id}` refuses with 409 `site_has_orders` while a live order took money or may still take it (`orders.holds_money`)
- [x] 7-day hold (owner, 2026-12-30): expired, declined and no-longer-checked pending orders stop blocking 7 days after their last check; paid, mismatch, reversed and still-checked pending never do
- [ ] Dashboard: the delete dialog ([luran-dashboard#194](https://github.com/innocent98/luran-dashboard/pull/194)) must handle `site_has_orders` (today it says "Please try again")
- [ ] Follow-ups: account purge still deletes orders (owner decision); Inbox entries, including recorded WhatsApp orders, still go with the site

## Backlog / upcoming
- [ ] Reconcile all earlier modules into this checklist
- [ ] Referral program: dashboard stream (marketer page + admin screens) is next, against `docs/fe-integration-guide-referral.md`

## Production release (activation + entitlements + WhatsApp dark) — PLANNED, not started
Plan: `docs/deployment/prod-release-plan-2026-10.md` (DRAFT 2026-10-28). Merging `develop` -> `main` deploys prod automatically; WhatsApp ships off by default.
- [ ] Read-only prod checks: tenants per tier, Lite/other tenants using gated features, Growth override flags, paying Lite subscribers, `alembic current` = `pf10planfeatures`
- [ ] Per-tenant decision (cut / grandfather via `override_flags` / hold) for anyone the gates would take features from
- [ ] Owner: test-mode Lite checkout on staging (15,000 / 150,000); fix GitHub Actions spending limit; re-private `luranai-api`
- [ ] Manual DB dump + `docker stats` baseline, then PR `develop` -> `main`; verify health, migrations at `wa20ratingreply`, pricing, entitlements, worker functions
- [ ] Dashboard `staging` -> `main` (15 commits) right after the backend; `luran-chat` `stage` -> `main` (3 commits)
- [ ] Production sidecar job: **(Redis now isolated, see "Sidecar Redis isolation")** wiring built 2026-10-29 (branch `feature/sidecar-production-deploy`, PR to `develop`, SOP `docs/sop/whatsapp_sidecar_production_deploy.md`)**; still open: secrets in `.env.production.enc`, first deploy + smoke, consent/ToS wording, flipping `WHATSAPP_ENABLED`, per-tenant grant (see "Sidecar on production")

## Sidecar on production (dark) — BUILT, PR open to `develop`, nothing run on the VPS (2026-10-29)
Docs: SOP `docs/sop/whatsapp_sidecar_production_deploy.md` (owner actions in order, memory budget, rollback, rulings). Branch `feature/sidecar-production-deploy`. Mirrors the staging job; `WHATSAPP_ENABLED` is never turned on by it.
- [x] `scripts/prepare_production_whatsapp_env.sh`: production guard (project `luran`, `ENVIRONMENT` production), gate on names + format, sidecar-only secrets stripped from the api env, **byte-identical no-op when no sidecar names exist**
- [x] `docker-compose.whatsapp.production.yml` (container `luran_whatsapp_sidecar`, 384m / RSS 216 / 3 sessions); staging effective config proven unchanged
- [x] `cd.yml` `production-deploy`: gate (fail-closed), GHCR image promotion, copy, deploy with server-side `luran_api` project/working-dir guards, health, smoke, status; diff is pure insertion, existing steps byte-identical
- [x] `scripts/generate_whatsapp_production_secrets.sh` (writes `WHATSAPP_ENABLED=false`); smoke `SMOKE_BACKEND=disabled` mode + CREATE-privilege check
- [x] `scripts/whatsapp_sidecar_snapshot.sh` + cron instructions + tests; 55 pytest tests in `tests/deploy/`
- [x] Local rehearsal: the real ssh script from `cd.yml` run against throwaway Postgres/Redis + the real image (smoke 7 PASS + 1 SKIP disabled, 8 PASS enabled; guards refuse; idempotent)
- [ ] PR merged to `develop` (lead), then promoted to `main` (no secrets yet: skip path)
- [x] Owner: secrets generated, `WHATSAPP_AUTH_MASTER_KEY` backed up, names added with `WHATSAPP_ENABLED=false`, promoted (#181 / #183; prod sidecar up and healthy, dark)
- [ ] First sidecar deploy in a quiet window (not near 02:00); smoke 7 PASS + 1 SKIP; install snapshot cron
- [x] (live in production 2026-10-30; code default also on since 2026-11-09, see "WhatsApp enabled by default in code") Flip `WHATSAPP_ENABLED=true`: encrypted env PR #187 (also ceiling 10 + sidecar Redis password); consent/ToS wording approved; WhatsApp is plan-driven default-on, so there is no per-tenant grant: invite pilots on the normal trial and watch the snapshot log; strict smoke after the promotion that carries #186 + #187
- [ ] Not proven anywhere: the new CD steps on a real runner/VPS, live prod Redis/Postgres settings, more than 2 sessions

## WhatsApp connect requires an active subscription — BUILT 2026-10-30, PR open to `develop`, not merged
Docs: SOP `docs/sop/whatsapp_connect_requires_active_subscription.md`; FE guide `docs/fe-integration-guide-whatsapp-connect-subscription-gate.md`. Branch `fix/whatsapp-connect-requires-active-subscription`.
- [x] Reproduced with failing tests: an expired-trial / canceled / past_due tenant could link a number and take a launch slot (10 of 13 prod tenants are `trial_expired`)
- [x] `verify_subscription_active` on `POST /whatsapp/connections` and `POST /whatsapp/connections/{id}/pairing-code` (402; list/patch/delete stay open); active, trialing and promo-granted still connect
- [x] Inbound of an already-linked lapsed number: already stops answering (`_plan_blocks_conversation`), message stored, no reply — no change
- [ ] PR merged to `develop` (lead), then promoted
- [ ] Dashboard: map 402 `error` values (`subscription_inactive`, `trial_expired`, `subscription_expired`) on the connect page; hide the form when entitlements say `enabled: false`
- [ ] Lapsed tenants' already-linked numbers still count toward `WHATSAPP_MAX_CONNECTIONS` and hold a sidecar session; no cleanup job (decide)
- [ ] `_plan_blocks_conversation` ignores `subscription_ends_at` for `active` tenants (use `entitlements.is_lapsed`)

## Sidecar Redis isolation (production) — BUILT, PR open to `develop`, nothing run on the VPS (2026-10-30)
Docs: plan `docs/superpowers/plans/2026-10-30-sidecar-redis-isolation.md`; SOP `docs/sop/whatsapp_sidecar_redis_isolation.md` (owner steps in order, rollback, what is not verified). Branch `feature/sidecar-redis-isolation`. Resolves the "decide before `WHATSAPP_ENABLED` is flipped" ruling of the production sidecar SOP. No production container restarts; `docker-compose.prod.yml` untouched.
- [x] Findings from the code: the sidecar's Redis holds only `wa:lease:*` (30 s) and `wa:daily:*` (26 h); the backend never reads them, so only the sidecar needs the new Redis
- [x] Own Redis `luran_whatsapp_redis`: ACL user limited to `wa:*` keys, password only in `.env.sidecar`, `noeviction`, `maxmemory 8mb`, 32m, `save 60 1` on a named volume (daily send counter), on an internal-only network
- [x] Sidecar off `luran_default`; shares `luran_wa_backend` only with `luran_api`, `luran_worker`, `luran_db` (runtime `docker network connect`, nothing restarted)
- [x] New sidecar-only name `WHATSAPP_SIDECAR_REDIS_PASSWORD`: gate fail-closed (old names without it skip, names only), stripped from the api/worker env, generator `--redis-only`
- [x] `cd.yml` (inside `production-deploy` only): network steps after every API deploy, Redis started and awaited before the sidecar, isolation smoke (21 PASS + 1 SKIP after the smoke fix)
- [x] 117 pytest tests in `tests/deploy/` (was 55); local rehearsal with the real ssh scripts: sidecar healthy, cannot reach prod Redis/Qdrant/pgbouncer (DNS and by IP), Redis requires the password, api/worker hold no sidecar secrets, rerun no-op, counter persists
- [x] Deployed to prod 2026-10-30 (run 41133145320, `main` `3d33ca5`): Redis and sidecar healthy, isolation confirmed; **smoke printed 6 false FAILs** (`dns=EAI_AGAIN` on Linux, my check only knew Docker Desktop's `ENOTFOUND`)
- [ ] Smoke fix PR `fix/smoke-isolation-eai-again` (EAI_AGAIN accepted + IP-level TCP no-route check; `tests/deploy/test_smoke_isolation.py`): open, not merged; the next prod deploy is its first real run (expect 21 PASS + 1 SKIP)
- [ ] PR merged to `develop` (lead), then promoted
- [ ] Owner: `scripts/generate_whatsapp_production_secrets.sh --redis-only`, add `WHATSAPP_SIDECAR_REDIS_PASSWORD` to `.env.production.enc` (after the PR is on `develop`), PR + promote; read the deploy log (21 PASS + 1 SKIP after the smoke fix)
- [ ] Not proven anywhere: the new CD steps on a real runner/VPS, Linux bridge isolation on the VPS, a live WhatsApp session through the new Redis, memory at 3 or 10 sessions
- [ ] Follow-ups: declare `luran_wa_backend` on api/worker in the prod compose (never db); auth for the shared prod Redis + Qdrant key; sidecar egress filtering; pin images by digest

## Memory and capacity — OPEN (snapshot `docs/sop/memory_and_capacity_snapshot_2026-10-28.md`)
- [ ] Split prod/staging API memory (anon vs cache vs slab) now and after 24 h
- [ ] Explain the prod API's 1.94 GB of block reads; test the 30 s Python healthcheck as a cause
- [ ] Decide worker count / `--preload` from measurements (prod stays at 2 workers, 1.172 GiB until then)
- [ ] Sidecar soak at 1/2/4/6 sessions with load, then size the prod sidecar limit and `MAX_SESSIONS` — tooling + runbook built (`docs/sop/whatsapp_sidecar_soak.md`), **run pending**
- [x] Interim prod sizing from the 21 h / 2-session staging measurement (peak RSS 144 MB, container peak 97.3 MiB): RSS refuse 216, limit 384m, `MAX_SESSIONS` 3, API cap 3; the third session is extrapolated (SOP `whatsapp_sidecar_production_deploy.md`). Raising it still needs the soak
- [x] Shared-host budget table with the prod sidecar added (about 2.25 GiB expected of 7.8 GiB; limits sum 9.1 GiB)

## Deferred follow-ups (WhatsApp)
- [ ] Sidecar: purge long-dormant `logged_out` session rows; persist the daily send counter beyond Redis; second Baileys-version re-vet on every bump
- [ ] WhatsApp images: both halves merged and PROVEN LIVE on staging 2026-10-28; audio, video, documents and stickers still unsupported; no outbound thumbnail (needs sharp/jimp)
- [ ] Background sweeper for stale `awaiting_pair` rows (today they are expired lazily on the next create); 7-day purge of `whatsapp_inbound_messages`
- [ ] Plan-limit / disconnect emails (currently logged only)
- [ ] Pause/AI-off paths skip the monthly conversation-limit check
- [x] Confirm with the real sidecar that `to_ref` (owner message) and `from_ref` (customer) are the same id for a chat (confirmed live 2026-10-27, one chat)
- [ ] Run Evolution or WAHA once live for the fallback record
- [ ] Decide LID <-> phone identity model before schema freeze
- [x] Tier-driven `max_whatsapp_numbers` on `subscription_plans` (done in Plan entitlements; the `can_use_whatsapp` grant stays platform-only)
- [ ] Connect page: warn when the tenant's 'Who answers first' is human (0-KB default) or the KB is empty; the AI stays silent otherwise and nothing says why. Per-connection first-responder override is still unbuilt
- [ ] KB: `POST /knowledge/upload` (text) stores rows but never writes vectors; short documents fail in the chunker ("No chunks could be created") with no tenant-facing message; one long multi-topic chunk scores under the 0.35 retrieval cutoff
- [ ] WhatsApp: the fixed 'please type' fallback reply is sent but not stored in the transcript
- [ ] WhatsApp: no alert to the Luran team while the AI is owner-paused; conversation list has no WhatsApp badge and shows the sender's WhatsApp name as 'Anonymous visitor'
- [x] Deploy the sidecar to staging: deployed and smoke-tested 2026-10-28 via a manual dispatch (PR #165 fixed the env-permission bug the first real run exposed); live test passed the same day (SOP `docs/sop/whatsapp_staging_live_test.md`).
- [ ] Investigate why the api containers sit at 83-90% of their limits (prod api 994 MiB / 1.17 GiB on 2026-10-28)
- [x] Production sidecar story: GHCR promotion (`:develop` image, no rebuild), prod DB role, limits review (built 2026-10-29, PR open); dedicated Redis / network isolation deliberately NOT done, see below
- [x] (done 2026-10-30, #186; deploys with the flip promotion) Before `WHATSAPP_ENABLED` is flipped in prod: dedicated Redis on a private network + ACLs and a Qdrant API key (the sidecar currently shares the default network and Redis DB 1 with unauthenticated services; staging review caveat)
- [ ] Re-private `luranai-api` after CI/CD runs (made public 2026-10-27 so Actions could run)
- [ ] WhatsApp: the rating request ("How was your chat with <agent>?") is sent as plain text on resolve, but a digit reply is not parsed, so the customer cannot answer it; implement 1-5 reply handling (plan T6) or suppress the request on WhatsApp until then
- [ ] WhatsApp media: customer photos reach agents only as a placeholder; the "I can only read text" fallback is also sent while a human agent owns the conversation (plan T8, about 1-1.5 agent-days)
- [ ] Agent app: the live takeover screen shows no earlier Luran-AI turns (by design: the WebSocket replay carries only customer and human-agent turns); give agents the AI context (Flutter release)
- [ ] Re-confirm the staging API memory floor (768m) after `cd.yml` reaches `main`: automatic deploys use main's workflow file, so the floor only applied to the manual dispatch run


## Site Builder, core backend (B1) — BUILT 2026-12-18, MERGED to `develop` 2026-12-19 (#277, #278)
Docs: SOP `docs/sop/site_builder_core.md`; FE guide `docs/fe-integration-guide-site-builder-core.md` (58 live captures). Branch `feature/site-builder-core`. Ships dark: `SITE_BUILDER_ENABLED=false`.
- [x] Migrations `sb10` (eight tables, immutability trigger, `site_retired_slugs` tombstone: permanent for published addresses, 30 days otherwise; `site_pending_asset_deletions`) and `sb20` (six capability columns, backfill respecting overrides); single head; real up/down/up on a scratch Postgres
- [x] Immutable version store, draft and published pointers, restore-as-new-version, publish/unpublish, retention of 100 versions
- [x] Plan entitlements (Free preview-only via `can_publish_site`, Lite 1 / Professional 3 / Growth 10 sites (8 since 2026-12-23, sb29), monthly generation and edit allowances), plan catalog, parity tests
- [x] Credits ledger (`site_generation_jobs`): idempotency key, failed jobs free, advisory-locked limit check, per-tenant cost metric and platform cost view
- [x] Slug allocation: reserved words, brand tokens, platform-wide unique, locked after first publish, suggestions
- [x] Tenant API `/api/v1/sites` with cross-tenant 404 tests on every endpoint; kill switch
- [x] Account purge covers the new tables (completeness guard extended)
- [x] Opus security review of PR #278 fixed on the branch (tombstone, unlimited fallback, slug-check limit and leak, unique-violation match, Cloudinary after commit)
- [x] PR merged to `develop` (lead), 2026-12-19
- [ ] Confirm the assumed monthly numbers (Trial preview-only, 3 / 30 generations and edits on Free, 10 / 30 / 100 on paid tiers)
- [x] **B5 audit** (done 2026-12-19, see `docs/sop/site_builder_abuse_gates.md`): Account-state audit (B5, no new verification flow): login already requires a verified e-mail (`is_active` is the verified flag; company registration creates the admin inactive and `auth_service.authenticate_user` refuses login until verified). Confirm no path creates an active user without verification (team invites, platform-admin-created users, e-mail change, social or other signup) and that a deactivated user cannot publish and their sites stop being served; report any gap to the lead with file:line
- [ ] Endpoints for domains and assets (B4/Phase 6); reports and staff queue done in B5-2; custom-domain hostnames get the same retirement hold as slugs
- [x] (B2) `publish()`, `create_version` and `restore` run the full vendored contract validator (publish and restore migrate older specs first)
- [x] (B2) publish rate limit (20/min per user); failed jobs count toward a monthly cap (10) so induced failures cannot burn tokens
- [x] **B4** (2026-12-19): a site whose tenant lost `can_publish_site` is suspended (`plan_lapsed`) after `SITE_PLAN_GRACE_DAYS` (default 14; Adebayo decides the final value), reversible on re-upgrade. See the B4 section
- [x] 2026-12-30 **Publish QA gate is optional** (owner: no budget for a QA server): production may run `SITE_QA_GATE=off`, so the gate part of the GA blocker below no longer applies. SOP `docs/sop/site_builder_qa_optional.md`.
- [ ] **GA BLOCKER, hard gate before `SITE_BUILDER_ENABLED` can be true (B5)**: fuzzy brand blocklist (done, B5-2 PR), publish QA gate (seam, fail-closed policy and the real HTTP client done on `feature/site-qa-service`; **the QA service itself is not deployed yet**: runbook `docs/runbook/qa-service.md`, then `SITE_QA_GATE=enforce` + `SITE_QA_URL` + `SITE_QA_TOKEN` on staging and production; production now also refuses to start with the builder on and no https QA URL or a token under 32 characters), account-state audit (done)
- [ ] Extend `GET /tenant/entitlements` with the builder features when the dashboard needs them


## Site Builder, generation (B2) — BUILT 2026-12-18, MERGED to `develop` 2026-12-19 (#279)
Docs: SOP `docs/sop/site_builder_generation.md`; FE guide `docs/fe-integration-guide-site-builder-generation.md` (38 live captures against the real API, worker and model); benchmark run `docs/site-builder/benchmark-runs/2026-12-18-gpt-6-luna-b2/`. Ships dark.
- [x] Contract v1 vendored (luran-sites PR #2, commit `99aec89a`) with a sync script, `SOURCE.json` hashes and a parity test over the whole corpus (172 cases); full Python validator behind `spec_errors`
- [x] `LLMClient` abstraction (OpenAI now, Anthropic slot), model/effort per task from config, cost per job (`cost_unknown` instead of a guessed price)
- [x] Generator: strict structured outputs derived from the contract, validate-and-repair (max 2), stall retry, mechanical fixes (contrast, contact)
- [x] Claim grounding as a HARD GATE in the linter (phone, e-mail, price, offer, statistic, credential, link default-deny); a draft that cannot be grounded fails and stores nothing
- [x] Intake scrubbing of injected instructions; the job reports the touched fields (`notices`)
- [x] Six blueprints (`retail_store`, `restaurant`, `salon_services`, `professional_services`, `education_training`, `real_estate_agency`); auto-selection matches the benchmark on 20/20
- [x] arq job on the dedicated queue `luran:site-builder` (own worker module, `site_worker` compose service), `POST /sites/{id}/generate` (Idempotency-Key required), `GET /sites/{id}/jobs`, `GET /sites/{id}/jobs/{job_id}`; crash-safe terminal writes, reaper cron, one generation per site, failed-job cap
- [x] Frozen 20-brief benchmark: 20/20 generated, 20/20 clean on the machine-checkable automatic fails, $0.0029 a site, p50 21 s, p95 38 s
- [ ] **Design-quality scoring** of the 20 benchmark sites (two raters, real renderer, rubric thresholds: blueprint mean >= 3.8, 80% publishable) — needs RENDER stream screenshots
- [x] Signed `startedAt` for public form posts (2026-12-19, branch `feature/form-signed-started-at`, with the renderer half in luran-sites): renderer-minted HMAC, `SITE_FORM_STARTED_AT_MODE` `monitor` (default) then `enforce`; live captures in both modes; SOP `docs/sop/site_builder_form_signed_started_at.md`, FE guide section 4a. **To do on deploy:** API first, then renderer, then set `enforce`
- [x] Contract re-synced 2026-12-18 from luran-sites `origin/main` `561c2a8` (renderer M2: 20 fonts, `team`, `process_steps`, `logo_strip`, `location`, `testimonials.liveReviews`). **Note:** tag `contract-v1` (`130d02b9`) is the v1 contract WITHOUT M2 (identical files to the earlier vendoring), so M2 was taken from main; re-tag or re-sync again when the renderer tags M2. All 581 `tests/site_builder` pass, the prompt learns the new blocks from the schema, the linter refuses `team`/`logo_strip`/location guesses/`liveReviews` set by the writer (no brief field can ground them), and one real `gpt-6-luna` call confirmed the larger strict schema is accepted (strict level 1, one fallback, $0.0037).
- [x] Contract re-synced again 2026-12-19 from luran-sites `main` `ca6e63f` (adds the `form` section type; PR `fix/site-contract-form-section`, `docs/sop/site_builder_form_contract.md`): a spec with a form is accepted, a malformed one refused; the writer may not add a form (`form_not_allowed`), the editor may edit but not add one
- [ ] **B4 inputs from the renderer** (luran-sites PR #5): machine-readable public-API schemas `schema/public-api-*.schema.json` and the executable mock `src/api/mock-server.ts` are the reference for statuses, error codes and ETag/304; `GET /public/sites/{siteId}/hosts` is required (the renderer's revalidate maps `site:`/`bound:` tags to hosts); preview JWT EdDSA, header `typ: luran-preview`, claims iss/aud/sub/ver/iat/exp(<=30 min)/jti; a published-but-invalid spec makes the renderer answer 503, so published specs must pass `parseSiteSpec`; additive contract field `testimonials.liveReviews?` (re-sync the contract)
- [ ] **VPS capacity:** `site_worker` starts in prod when `develop` is promoted (idle until `SITE_BUILDER_ENABLED`, `mem_limit` 400m default); idle RSS about 65 MB measured on a Mac only (unmeasured in the Linux container). Deploy `site_worker` before `SITE_BUILDER_ENABLED` is ever true; confirm `OPENAI_API_KEY` is in its environment
- [ ] Anthropic client behind the slot (needs the SDK; `ANTHROPIC_API_KEY` is already an optional setting, absent = provider disabled, never logged)

## Site Builder, editing (B3) — BUILT 2026-12-18, MERGED to `develop` 2026-12-19 (#282)
Docs: SOP `docs/sop/site_builder_edit.md`; FE guide `docs/fe-integration-guide-site-builder-edit.md` (41 live captures against the real API and model); eval run `docs/site-builder/edit-evals/2026-12-18-gpt-6-luna-b3/`.
- [x] Opus review of #282 fixed 2026-12-19 (1 High, 3 Medium, 3 Low): action walk is generic (`price_list.itemCta` link bypass, also fixed in the generation lint), mass-delete confirmation waives only itself, model text capped and sanitised, per-tenant and global in-flight limit for AI edits, hostile-text pattern shared, phone runs matched singly, blind array replacement and big item drops handled. See `docs/sop/site_builder_edit.md`
- [x] Python port of `applyEditOps` (`edit_engine.py`), proven by all 70 shared `fixtures/contract/ops` files (result, error set, safety label); validator learned `anyOf` and `null`
- [x] Safety verdicts (mass delete needs confirmation, bulk link rewrite and unsafe text refused), platform fields (`chat.tenantId` / `publicKey`) uneditable, AI additions grounded in the site or the owner's message
- [x] `POST /sites/{id}/edit` (AI chat edit, synchronous, `Idempotency-Key` + `base_version_id` required, one repair), outcomes applied / unsupported / clarify / noop / rejected, `changes` derived from the specs
- [x] Charging: only applied edits count; free outcomes capped (30 failed, 200 declined a month); rate limits 20 AI edits and 120 direct ops a minute
- [x] `POST /sites/{id}/ops` (direct, free, never on the meter, `confirm_mass_delete`), `POST /undo` and `/redo` (draft-pointer moves, no new version)
- [x] Tenant isolation, role and plan-limit tests; commit-on-every-write regression test (found by the live run)
- [x] Live captures (41), edit evaluation (21 requests): p50 2.4 s, p95 5.2 s, $0.0009 an edit
- [ ] Edit p95 gate (<= 5 s) is 0.2 s over on 21 samples: re-measure on a bigger sample or try `SITE_BUILDER_EDIT_EFFORT=none`
- [ ] Design-quality scoring of AI edits (needs renderer screenshots and raters)
- [ ] Opus review of the edit guard, prompt, caps and endpoints (lead)

## Site Builder, collections and inbox (B5-1) — BUILT 2026-12-19, MERGED to `develop` (#285)
Docs: SOP `docs/sop/site_builder_collections.md`; FE guide `docs/fe-integration-guide-site-builder-collections.md` (32 live captures).
- [x] Migration `sb22_site_collections` (`site_collections`, `site_entries`), round trip tested
- [x] Forms per site (templates: enquiry, quote, booking, order; custom fields; 8 field types), renderer gets them in `bound.collections`
- [x] Public submit endpoint exactly per `public-api.md` s4: honeypot, too-fast, 16 KiB cap, host check, 5/min + 30/day per visitor + 200/day per form, idempotency, encrypted payload, hashed IP, no PII in logs
- [x] Owner inbox (tenant admin): list with cursor pagination and filters, status workflow, private note, record WhatsApp/manual entries, CSV/JSON export, delete entry/form
- [x] Retention: per-form `retention_days` (7..3650), daily purge cron
- [x] Owner content export `GET /sites/{id}/export` (zip/json: text, offerings, photo list; plan active or inside the 14-day grace; no rendered copy) — SOP `docs/sop/site_builder_content_export.md`, FE guide `docs/fe-integration-guide-site-builder-content-export.md`
- [x] **Opus review** of collections / PII / public submit (lead): done, fixed (see next line)
- [x] Opus review of #285 fixed on the branch (2026-12-19): form cap charged only for stored entries, IPv6 /64 visitors, fail-closed form limiter and owner notice, spam out of the cap and purged at 30 days, retention change rewrites expiry, 422 for nested JSON, export grace clock, dedupe time bucket, export rate limit and streaming, derived IP-hash key, form delete ungated
- [ ] Owner notification when an entry arrives (e-mail / WhatsApp); Turnstile; per-plan limits on forms and entries (follow-ups, not built)
- [ ] AI configures forms from the brief (Phase 5 later item)

## Site Builder, public API (B4) — BUILT 2026-12-19, MERGED to `develop` (#283)
Docs: SOP `docs/sop/site_builder_public_api.md`; FE guide `docs/fe-integration-guide-site-builder-public-api.md` (30 live captures against the real API, worker and a stand-in renderer). No model calls. Ships dark with the rest of the builder.
- [x] Renderer routes (`X-Renderer-Key`, two keys, public error envelope, 600/min per key): `GET /public/sites/by-host` (published / unpublished / suspended, ETag + 304, host normalisation), `GET /public/sites/{id}/hosts`, `GET /public/sites/{id}/versions/{vid}`
- [x] `bound` data per tenant: offerings (price, cover, availability); reviews / hours / contact returned empty because no tenant-level source exists (contract fall-back to spec)
- [x] `spec.chat` stamped by the platform (tenant id and a `pk_live_` key minted at first publish), never from tenant input
- [x] Signed expiring preview tokens (EdDSA, 15 min default, 30 max) via `POST /sites/{id}/preview-token`, tenant-scoped, path-validated
- [x] Purges to the renderer (publish, unpublish, address change, delete, offering change, lapse transitions) with Bearer secret and ~5 min retry, via the Site Builder worker
- [x] Plan lapse: 14-day grace then `suspended`/`plan_lapsed`, reversible on re-upgrade, `plan_lapse` on the tenant site payload; 10-minute sweep
- [x] Migration `sb21_site_public_api` (4 nullable columns), round trip tested
- [x] Contract: public-api schemas vendored and every response validated against them
- [x] **Opus review** of preview tokens, the publish path and the public read path (lead): done 2026-12-19, fixed (see the #283 line below)
- [x] PR merged to `develop` (lead), 2026-12-19
- [ ] Form entries endpoint (`/collections/{key}/entries`): not built, no collections tables yet (Phase 5)
- [ ] Reviews / hours / contact sources for `bound`; custom-domain management endpoints
- [ ] Config to set on staging/prod: `SITE_RENDERER_KEYS`, `SITE_RENDERER_REVALIDATE_URL` + `_SECRET`, `SITE_PREVIEW_PRIVATE_KEY` + `SITE_PREVIEW_KEY_ID`, `SITES_BASE_DOMAIN`; `site_worker` must be running
- [x] Platform takedown (suspend/unsuspend a site, audited, purges) shipped with B4 (review fix 2026-12-19); B5 adds the report workflow and an admin list
- [x] Opus review of #283 fixed 2026-12-19 (lapse sweep paging + lazy clock, suspended tenants not served, takedown, custom-domain validator, purge dispatcher, URL+secret, key length and failed-attempt limit, chat key off on unpublish/delete); L10 (hide unpublished) declined, see SOP

## Site Builder, abuse gates (B5-2) — BUILT 2026-12-19, MERGED to `develop` (#286); end-of-phase Opus review done, fixes merged (#288)
Docs: SOP `docs/sop/site_builder_abuse_gates.md`; FE guide `docs/fe-integration-guide-site-builder-abuse-gates.md` (18 live captures; review-fix behaviours are tests only). Migration `sb23_site_report_overflow` (on `sb22_site_collections` since #285 merged; one head). Ships dark with the rest of the builder.
- [x] Fuzzy brand / impersonation check (look-alike letters, digits, other alphabets, separators, one-letter typos; whole-word for short names; ordinary words only beside a trust word) at generation (business name), publish (name, address, nav, page titles, tagline, opening heading) and the address check
- [x] Staff exemption for a vetted tenant (`SITE_BRAND_EXEMPT_TENANTS`)
- [x] Account-state audit: no path creates an active, unverified publisher; publish additionally requires an active tenant and an active user not in deletion (`account_not_active`)
- [x] Publish-time QA gate seam (`app/site_builder/qa.py`): `off` / `enforce`, blocked -> `qa_blocked`, unavailable -> `qa_unavailable` (fail closed), fake in tests
- [x] Real QA client (`qa.HttpQaGate`, 2026-12-19, branch `feature/site-qa-service`): `POST /qa` to the luran-sites worker with a Bearer secret over https only, the draft rendered through a 15-minute signed preview URL, 100 s total budget, retries only where safe (429 with back-off, one retry on 5xx or a refused connection, none on a timeout), circuit breaker, every failure -> `qa_unavailable`, contradictions -> `qa_blocked`. 62 unit tests, no database or network
- [ ] **QA service deployed** (own 2 vCPU / 4 GB VM, egress deny, TLS front): files in `deploy/qa-service/`, runbook `docs/runbook/qa-service.md`; **owner steps outstanding**: the VM, DNS, certificate, secret, cloud firewall rules, then the lead adds `SITE_QA_URL` / `SITE_QA_TOKEN` and sets `SITE_QA_GATE=enforce` on staging; not run on any Linux host yet
- [ ] **DO NOT set `SITE_QA_GATE=enforce` against a live worker until (1) the luran-sites worker draft fix lands (the worker drops `?preview=1&pt=`, so the draft is never rendered; luran-sites #14 also blocks document loads; branch `fix/qa-worker-draft`) and (2) a real DRAFT round trip is captured (a defect only in the draft is reported as `qa_blocked`)**
- [ ] Worker draft fix merged (luran-sites#16) and deployed (not deployed: there is no QA VM yet)
- [ ] Real draft round trip captured on staging (runbook sections 8 and 9) and the FE guide `qa_blocked` capture replaced with it
- [ ] luran-sites follow-ups for QA: CI job publishing the QA image by digest; two-secret rotation; multi-page crawl of an unpublished draft with the preview token; no `pt=` in worker logs/reports
- [x] Daily publish cap per tenant (`SITE_PUBLISH_PER_DAY`, default 40) on top of 20/min per user
- [x] Public report endpoint `POST /public/site-reports` (honeypot, per-visitor and per-site caps, no site-existence leak, dedupe) and staff queue (`GET /platform/site-builder/reports`, `POST .../reports/{id}/resolve`)
- [x] **Opus review** of the gates (lead): H1 joined brands, H2 report overflow and /64, M3 fields, M4 offerings, M5 look-alikes, M6 QA mode + production validator, M7 draft pinned and offline re-check, L8-L12 fixed in the second commit; round 2 (Opus re-check: matcher too aggressive; channel brands pass, TR39 confusables, tests/site_builder/test_brand_corpus.py precision gate, QA pin always, slot refund) done; waiting on CI and merge
- [x] PR merged to `develop` (lead), 2026-12-19
- [x] #286 merged to `develop` (559bb7e0)
- [x] **End-of-phase Opus review fixes** (PR #288, merged 2026-12-19; migration `sb24_site_report_keeps_site`): HIGH reports survive site deletion (`site_id` SET NULL + `site_slug`, address `abuse_hold`); MEDIUM preview token meets the publish gates (active account, `site_publish`, brand check, also when served); MEDIUM per-visitor share of a form's daily allowance
- [x] Renderer follow-ups (luran-sites#14, #15): single-use preview `jti` (optional, `PREVIEW_SINGLE_USE`, off by default), `Sec-Fetch-Dest: iframe` + CSP `frame-ancestors` + `noindex` on previews, signed `startedAt` for forms
- [ ] Forms: hold or mark new entries when a collection is full instead of refusing everyone
- [ ] Low review findings 4-9 (own-allowance prefill, concurrent duplicate reports, cache purge via ORM hook only, un-suspend does not re-check, lapse clock commit in a GET, report timing): in the SOP, no code
- [ ] Re-scan already-published sites against the brand list when the list changes (a sweep job): not built
- [ ] Report page on the Luran site (FE) and the renderer's "Report this site" link target; e-mail notification to staff on new reports; an auto-flag after N distinct reporters

## Site Builder, renderer on STAGING (compose, deploy script, smoke seed) — MERGED 2026-12-19 (#289); deployed to staging 2026-12-20, now `sha-2a9af73`; the builder is on in staging only
Docs: SOP `docs/sop/renderer_staging_compose.md`; renderer side and owner runbook in `luran-sites` (`docs/runbook/renderer-staging.md`). No migration. (Written before the first deploy; see the header for the current state.)
- [x] `docker-compose.renderer.yml` (sidecar pattern, loopback port, 512 MB, read-only, caps dropped, own network shared with the API only)
- [x] `scripts/deploy_renderer_staging.sh` (guards, derived `.env.renderer`, health wait, auto-rollback, `--rollback`/`--stop`/`--status`) with 49 stub-docker tests
- [x] `scripts/seed_staging_renderer_smoke.py` (published + suspended smoke sites, `ENVIRONMENT=staging` allowlist)
- [x] `scripts/check_smoke_client_ip.py`: the API stored the caller's address, not the edge's (smoke check F); deploy script accepts only `sha-` tags or `@sha256:` digests of our repository, pins `-p luran_staging`, keeps the rollback image (Opus review fixes, 2026-12-19)
- [x] `cd.yml` (on `develop`): staging copies the four files to `/opt/luran-staging` and re-attaches the API to the renderer network after each deploy (does not deploy the renderer). **Not live until `develop` is promoted to `main`**: `CD - Staging Gate and Deploy` is a `workflow_run` workflow, which runs main's copy of the file (found live 2026-12-19: CD copied only the old list)
- [ ] Until that promotion: owner copies the four files by hand (`scp`, SOP Operate section) and runs `bash scripts/deploy_renderer_staging.sh --attach-if-exists` in `/opt/luran-staging` after every staging deploy
- [x] PR #289 merged to `develop`
- [x] Env PR #290 merged to `develop`: `SITES_BASE_DOMAIN`, `SITE_RENDERER_KEYS`, `SITE_RENDERER_REVALIDATE_SECRET`, `SITE_RENDERER_REVALIDATE_URL` (the owner generates nothing)
- [x] Owner: DNS, wildcard certificate, nginx files, GHCR login, first deploy, seed, smoke (runbook; smoke 22/22 passed 2026-12-20)
- [x] Editor preview env on the renderer: `deploy_renderer_staging.sh` derives `PREVIEW_PUBLIC_KEY` / `PREVIEW_FRAME_ANCESTORS` from new API names `SITE_PREVIEW_PUBLIC_KEY` / `SITE_PREVIEW_FRAME_ANCESTORS` (both or neither, key pair checked against the running API) + `scripts/gen_site_preview_keypair.py` (`feature/renderer-preview-env`, 2026-12-19)
- [x] Lead (env added by #295, luran-sites#13 merged; previews work on staging): generate the pair, add `SITE_PREVIEW_PRIVATE_KEY`, `SITE_PREVIEW_PUBLIC_KEY`, `SITE_PREVIEW_FRAME_ANCESTORS` (and `SITE_PREVIEW_KEY_ID` if not `k1`) to the staging env; merge luran-sites `fix/preview-single-key-any-kid` first; copy the new script by hand (cd.yml not on main yet) and redeploy the renderer
- [x] Sync the vendored contract so the `form` section type is accepted (`scripts/sync_site_contract.py`, #297)
- [ ] Production variant (own sites domain, TLS, deploy path)

### Staging deploy automation: three manual steps removed — MERGED 2026-12-24 (#320)
Docs: SOP `docs/sop/staging-deploy-automation.md`. No migration, no luran-sites change.
- [x] No hand-set `SITE_PARTS_HASH`: the API reads the deployed renderer's `/parts/manifest.json` at publish time (before the row lock, cached 60 s); `SITE_PARTS_HASH` stays as a winning override; production fails closed (503 `parts_runtime_unavailable`); pins on published versions untouched; 35 + 9 tests, a real HTTP stand-in for the renderer
- [x] `app/core/config.py`: malformed `SITE_PARTS_HASH` / `SITE_RENDERER_PARTS_MANIFEST_URL` stop the start; a missing source is logged, not fatal
- [x] The renderer link is declared on the `api` service in `docker-compose.prod.yml` (`<project>_renderer_link`, compose-owned): any recreate of the API keeps it; only the api and the renderer are on it (checked live with a stand-in project and by `tests/deploy/test_compose_renderer_link.py`)
- [x] `deploy_renderer_staging.sh`: never creates the network by hand, `--attach-if-exists` is a repair, new wiring check "API to the renderer's parts manifest" (FAIL on none or on disagreement, WARN on a stale `SITE_PARTS_HASH`); 59 stub-docker tests
- [x] `scripts/capture_site_chat.py` / `capture_site_qa_gate.py`: isolated from the sourced environment (`scripts/_capture_local.py`), `UnavailableRunner` for the engine_unavailable captures (the run no longer hangs at 22); full runs write all captures; publish captures 55 to 61 regenerated from a real run and the FE guide re-derived (a publish now shows version 2; new capture 61)
- [ ] Owner, once, until `develop` reaches `main`: `scp` the two renderer files, let CD deploy, then `bash scripts/deploy_renderer_staging.sh --attach-if-exists` (SOP Operate section); optional: drop `SITE_PARTS_HASH` from the staging env
- [x] `site_worker` on the link, so renderer cache purges (`deliver_site_revalidation`) resolve `renderer` (fixed in Q7-B below)
- [ ] luran-sites: a test that pins `/parts/manifest.json` on the renderer host (the runbook's network name and re-attach steps were fixed in luran-sites#33)


## Site Builder, own web address (stage 1) — BUILT 2026-12-31, not yet installed or tried on staging; not merged

SOP: `docs/sop/site_builder_custom_domains.md` (stage 1 section). FE guide: `docs/fe-integration-guide-site-domains.md`.

- [x] API: `records.secure` CNAME on every domain, 422 `domain_secure_reserved`, certificate list for the edge (branch `feature/site-own-address`)
- [x] Edge: nginx catch-all + `deploy/cert-sync.sh` (`luran-sites` branch `feature/custom-domain-edge`; script tested with stubs, the nginx rehearsal runs in CI only)
- [x] Dashboard: Domains panel (`luran-dashboard` branch `feature/site-own-address`)
- [x] 2026-12-31: faster automatic checks of a new address (branch `fix/site-domain-faster-checks`; tests only, **not yet merged or deployed**)
- [ ] Review, merge, deploy to staging
- [ ] Owner: install on the server (`luran-sites` `docs/runbook/custom-domains-edge.md`), set the four `SITE_DOMAIN_*` settings and the target DNS record, try a real domain
- [ ] Stage 2: serve `secure.<domain>` (checkout: see the next section; sign-in is slice D)

## Site Builder, shop slice A: checkout on a secure address — MERGED 2026-12-31 (#349) to develop
SOP: `docs/sop/site_secure_checkout.md`. FE guide: `docs/fe-integration-guide-site-payments.md` (2a, 7a, 7b). Branch `feature/site-secure-checkout` in `luran` and `luran-sites`.
- [x] A1 API: which host is a site's secure host, `checkout_url`, checkout only there, certificate names
- [x] A2-A4 renderer: secure pages (no JavaScript), checkout and return, the cart hands over
- [x] Security review and fixes (price check `price_changed`, rename, `www.` ownership, refused look-alike names)
- [x] A5 captures from the running app (Paystack, DNS, TLS faked), FE guide, SOP
- [ ] Edge rehearsal check for the secure host: written, runs first in CI
- [x] Review and merge (#349)
- [ ] Deploy API and renderer together, republish staging sites
- [ ] Real edge certificate and Paystack TEST-mode payment through the secure pages
- [ ] Before real shops: "from"/on-request items must not show as payable
- [ ] Slices C (order stages, emails), D (buyer sign-in), E (options, stock), F (product pages); slice B is the next section

## Site Builder, shop slice B: delivery, pickup and discount codes — BUILT 2026-12-31, not merged, not deployed
SOP: `docs/sop/site-shop-delivery-discounts.md`. FE guide: `docs/fe-integration-guide-site-payments.md` (3a, 3b, 4b, 4c, 5a). Branch `feature/site-shop-delivery` in `luran`, `luran-sites` and `luran-dashboard`.
- [x] B1 API: tables (`sb34_site_shop_delivery`), owner endpoints for delivery settings and discount codes
- [x] B2 API: quote endpoint, delivery and code at checkout, use holds, order views and CSV, email required
- [x] Money review and fixes (holds, currency of fees and codes, replay with another total, quote limits and ceiling)
- [x] Second review: saves name the currency the form showed, else 409 `currency_changed`
- [x] Captures from the running app (Paystack faked), FE guide, SOP
- [x] Renderer (`luran-sites`) and dashboard (`luran-dashboard`) built on their branches against mocks
- [ ] Renderer and dashboard tried against this API
- [ ] PRs, CI, merge; deploy API (migration first), then renderer, then dashboard
- [ ] Paystack TEST-mode payment with a zone and a code
- [ ] Follow-up: `checkout/config` says `enabled: true` while checkout answers 409 `delivery_unavailable`
- [ ] Follow-up: a shop can only ever create 100 codes (no delete; ended ones count)
- [ ] Follow-up: many addresses can still hold a code's uses for 24 h; the use limit is soft for late payments

## Site Builder, shop slice C: order stages, emails, tracking link — API BUILT 2026-12-31, not merged, not deployed
SOP: `docs/sop/site_order_stages.md`. FE guide: `docs/fe-integration-guide-site-payments.md` (5, 6a, 6b). Branch `feature/site-order-stages` in `luran`, migration `sb35_site_order_stages`.
- [x] C1 API: stages (`POST /site-orders/{id}/stage`), queue rows from the paid step, backfill
- [x] C2 API: private tracking link and `orders/track`
- [x] C3 API: order emails on the main worker, behind `SITE_ORDER_EMAILS_ENABLED` (off)
- [x] Return page no longer returns `buyer_name`; email name filtering hardened (phone spacing, brand names)
- [x] Captures from the running app (Paystack and SMTP faked), FE guide, SOP
- [ ] Renderer tracking page and dashboard stage buttons tried against this API
- [ ] PR, CI, review, merge; deploy (migration, API and main worker, flag off), renderer, then flag on, dashboard
- [ ] SMTP click tracking off; a real email received and its link opened
- [ ] Owner decisions: buyer replies, link lifetime (90 days), owner "new paid order" email

## Site Builder, shop slice D: buyer sign-in, account, customer list — API BUILT 2027-01-02, not merged, not deployed
SOP: `docs/sop/site_buyer_sign_in.md`. FE guide: `docs/fe-integration-guide-site-buyers.md`. Branch `feature/site-buyer-sign-in` in `luran` (stacked on slice C), migration `sb36_site_buyer_accounts`.
- [x] D1 API: tables, address and mailbox hashes
- [x] D2 API: ask for a link, limits, sender on the main worker
- [x] D3 API: peek, consume, session, account, sign out, delete
- [x] D4 API: checkout under a session, owner's "buyers must sign in" switch, hash fill for older orders
- [x] D5 API: customer list and CSV export
- [x] Review fixes: limits cannot reveal accounts or be used to lock buyers out; ceilings on mail sent; refused recipients
- [x] Independent review fixes: domains kept as `xn--`, higher visitor limits for shared mobile addresses, an unreadable row cannot stop sign-in mail, index for the platform count, `available` is per site
- [x] Captures from the running app (Paystack and SMTP faked), FE guide, SOP
- [ ] Renderer pages and dashboard screens tried against this API
- [ ] PR, CI, review, merge; deploy (pepper first, migration, API and main worker, flag off), renderer, then flag on, dashboard
- [ ] SMTP click tracking off; a real sign-in email received and its link used
- [ ] Follow-up: per-shop view of skipped or failed sign-in mail; `site_order_emails` still retries refused recipients

## Site Builder, shop slice E: product options and stock — API BUILT 2027-01-02, not merged, not deployed

- [x] E2 API: combinations (data, owner `PUT /offerings/{id}/options`), buying by combination id, stock taken on payment with an `oversold` flag, public data behind `X-Renderer-Features: options`, export, import, purge (`feature/site-product-options`, `sb37_site_offering_options`; SOP `docs/sop/site_product_options.md`, FE guide and captures)
- [ ] E1 renderer (`luran-sites`, its own branch): option pickers, "From X", sold out, variant id in the cart
- [ ] E3 dashboard: options editor, "Sold more than you had" badge
- [ ] E4 chat, WhatsApp and price guard know the combinations (separate API PR with the real-model check)
- [ ] PR, CI, review, deploy API and workers together

## Site Builder, shop slice F: product pages and search — BUILT 2027-01-02, not merged, not deployed

- [x] API: `X-Renderer-Features: gallery` adds `images` (every photo, cover first) to public catalogue items (`feature/site-shop-pages`; SOP `docs/sop/site_product_options.md`, FE guide and capture 31)
- [x] Renderer: `/_luran/shop` and item pages (`luran-sites` `feature/site-shop-pages`, SOP `docs/sop/site_shop_pages.md` there)
- [ ] PR, CI, review, deploy; check on staging

## Site Builder, custom domains (Release 1 backend) — MERGED 2026-12-19 (#300), migration `sb25` applied on staging; edge TLS NOT built
Docs: SOP `docs/sop/site_builder_custom_domains.md`; TLS decision `docs/sop/site-custom-domains-tls.md` (recommends Caddy on-demand TLS behind the nginx edge for R1, Cloudflare for SaaS later); FE guide `docs/fe-integration-guide-site-domains.md` (59 live captures against a fake DNS zone and fake TLS probe). Migration `sb25_site_custom_domains`. Ships dark with the builder. No renderer change needed.
- [x] Owner API: add, list, get, re-check, make primary, remove (`/sites/{id}/domains...`), Professional-and-up gate, cap 10, hourly limits, 10 s cooldown
- [x] Ownership proof: per-claim TXT token, SSRF-safe public-resolver DNS check, routing check (CNAME chain or strict-subset addresses, apex A/ALIAS)
- [x] State machine `pending_dns` → `verified` → `pending_tls` → `active`, `failed`, `removed`, with timestamps; claim expiry 7 d; proof-lost grace 7 d
- [x] Race-safe uniqueness (partial unique index on proven names; real two-thread race test), refusals (wildcard, URL, public suffix, internal, reserved/own/base, brand lookalike, IDN homograph)
- [x] Retirement hold (permanent by default, abuse hold, former owner can reclaim); site delete and account purge retire domains
- [x] Takedown, deactivation and lapse stop serving (by-host) and stop certificates (ask); audit log entries
- [x] Edge `ask` endpoint (`/internal/site-domains/ask`, edge keys, rate limited) and background sweep
- [x] Tests (policy 62, api about 40, security 42, migration 3); migration round trip on scratch Postgres; live captures
- [x] Review and merge the PR; run `alembic upgrade` on staging
- [ ] Infra: edge TLS for custom names (built as nginx + certbot, see "own web address" above; not installed), stable edge IP, `SITE_DOMAIN_CNAME_TARGET`, `SITE_DOMAIN_EDGE_IPS`, `SITE_DOMAIN_ASK_KEYS`, `SITE_DOMAIN_TLS_PROBE_ADDRESS`; real-DNS and real-certificate live check
- [ ] Dashboard: Domains UI from the FE guide (built, not merged: see "own web address" above)
- [ ] Owner decisions: hold lifetime, who handles `domain_in_use` / `domain_unavailable` disputes (no staff UI yet)
- [x] Opus re-review fixes (2026-12-19): abuse hold only from an actioned report (a bare suspension no longer), a timed-out check backs off, next look follows the new state, `FOR NO KEY UPDATE` cap lock, hostname CHECK added NOT VALID then validated with a pre-flight tidy-up, deterministic stale-row race test
- [x] Opus review fixes (2026-12-19): sweep cannot be starved (`next_check_at`, refused claims become `failed`), abuse hold only for suspended or actioned (not open reports), finite hold default (60 days; lapsed-proof holds end), DNS/TLS lookups outside the row lock with an 8 s budget and a per-tenant in-flight cap, IDNA 2008, hostname CHECK, ON CONFLICT retirements, tenant-locked cap, READ COMMITTED guard
- [x] Post-commit security review fixes: hold on a lapsed proof, hold re-checked during bind, entitlement re-checked on check/sweep/ask for unfinished claims
- [ ] Follow-ups: disable already-active domains when a tenant loses the `custom_domain` entitlement; owner email when a domain fails or the proof goes missing; staff UI to lift a hold

## Site Builder, remove the "Powered by Luran" mark (Q5) — MERGED 2026-12-24 (#326, luran-sites#29); renderer deployed to staging

SOP: `docs/sop/site-builder-remove-powered-by.md`.

- [x] Renderer: wizard footer link, bundle page badge, `withPlan` override and the mark's CSS removed; no dead UI
- [x] Backend: `plan.poweredByRequired` is always `false` (key kept, the contract requires it); edit prompt no longer offers `showPoweredBy`
- [x] Tests: new wizard-site render test (flag true and false, published and preview), bundle assemble test, public API test
- [x] CI green on both PRs; merged
- [ ] Renderer deployed to staging (`sha-2a9af73` contains #29). Still open: a published site and a preview checked live for the mark
- [ ] Drop `has_white_label` ("Remove Powered by Luran") from `docs/SUBSCRIPTION_PRICING_MODEL.md` if the product agrees

## Ops: database backups per stack (2026-12-19)
- [x] `scripts/backup_cron.sh` derives its stack from its own location (was hard-coded `/opt/luran`, so the staging cron dumped production and staging was never backed up); staging files prefixed `luran_staging_backup_` (SOP `docs/sop/backup_cron_per_stack.md`, PR `fix/backup-cron-deploy-dir`)
- [ ] After the next staging deploy: confirm `/opt/luran-staging/backups` fills (owner glance, 1 command)
- [ ] Decide whether staging uploads its dumps to cloud at all

## Ops, `site_worker` on the renderer link (Q7-B) — MERGED 2026-12-25 (#330); the VPS step below is not confirmed

SOP: `docs/sop/site-worker-renderer-link.md`.

- [x] `docker-compose.prod.yml`: `site_worker` on `default` + the compose-owned `renderer_net` (`<project>_renderer_link`), so every recreate keeps it; link members are exactly `api`, `site_worker`, `renderer` (compose test); rendered config checked with `docker compose config`
- [x] `scripts/deploy_renderer_staging.sh`: allows, attaches (`--attach-if-exists`) and probes (`--status`, deploy, rollback) the `site_worker -> renderer` path; shellcheck clean; 72 stub-docker and compose tests pass
- [x] CI green on the PR (#330, Run Tests included, 2026-12-25)
- [ ] Owner, once, on the VPS: copy `docker-compose.prod.yml` and `scripts/deploy_renderer_staging.sh` together, then `--attach-if-exists` and `--status` (SOP Operate section); expect `ok    site_worker -> renderer ... 200`
- [x] luran-sites docs PR: the runbook names the new link and keeps the old name only as a repair case (luran-sites#33)

## Site Builder, CSV export keeps phone numbers intact (Q7-A) — MERGED 2026-12-25 (#329) and on staging

SOP: `docs/sop/site-builder-csv-phone-numbers.md`.

- [x] `_csv_cell` exports a plain `+` phone number (`+234 801 234 5678`) and a plain negative number (`-5`) as typed; `=`, `@`, TAB/CR and `+`/`-` with a formula-like body (`+1+1`, `-2+3`, `+cmd|...`) stay defused; one guard for form and orders exports
- [x] Table-driven tests: hostile, clean (incl. Unicode look-alikes) and plain-number samples, csv round trip; 65 pure tests run locally
- [x] CI green on the PR (DB-backed export tests run there only)

## Site Builder, the AI follows through (stream Q11) — MERGED 2026-12-25 (#334, hardening #337, luran-dashboard#189 and #192) and on staging; no real-model replay of the staging thread recorded

SOP: `docs/sop/site-builder-ai-follow-through.md`. FE guide: `docs/fe-integration-guide-site-chat.md` ("The assistant follows through (Q11)"); captures `docs/fe-integration-captures/site-chat-ai-follow-through/`.

- [x] Root causes found and written down (7: no conversation in the edit call, stock early return, people always excluded, caps, no-op answers skipped the picture step, reply written before the pictures, contradictory prompt)
- [x] "Fill all image spaces" ends complete: stock (broader retries) then AI then designed fallback; the reply names every space that stayed empty and why (verified from the final bundle)
- [x] People spaces filled as samples when the owner says practice or asks; no new slot kind
- [x] The edit call reads the last turns and the picture-space list (references resolve); `@@plan` first; `Changed:` line counted from the site diff
- [x] No replace-before-publish lecture; no refusal of what the engine can do
- [x] Edit prompt trimmed of build-only and contradictory sections (-4.5% system, -1.8% total input; per-edit cost about flat)
- [x] Tests: 26 new (scripted replay of Adebayo's exchange, unit tests, prompt contract); 289 across the touched files pass locally
- [x] CI green on the PR (Run Tests)
- [ ] A real model run on staging with the staging thread (`UNSPLASH_*` no longer needed: Unsplash is off, #338)
- [x] Sample content no longer hard-blocks publishing (2026-12-25, Adebayo): `409 sample_content_confirmation_required` lists the samples, publishing again with `?confirm_samples=<draft id>` goes through (draft-bound since the hardening below); firmer wording for testimonials; `counts` per picture space
- [x] Sample confirmation hardened (2026-12-25, review of #334; `fix/sample-confirm-hardening`): the retry after a moved head keeps the sample marks, the sample set is derived from what the pass wrote, and `confirm_samples` carries the draft id the 409 returned (`409 sample_content_changed` if the draft moved). Backend merges first, dashboard `fix/publish-sample-confirm-draft` right after.
- [x] Dashboard publish dialog ([luran-dashboard#189](https://github.com/innocent98/luran-dashboard/pull/189), then #192 for the draft id, merged to `staging` 2026-12-25): list + "Publish anyway"
