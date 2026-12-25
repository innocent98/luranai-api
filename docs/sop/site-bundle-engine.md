# SOP: Site bundle engine (chat-first Site Builder, stream S3)

**What shipped.** The engine that writes and edits a customer's website from a chat request: `app/site_builder/engine/` plus streaming model calls in `app/site_builder/llm.py`. It builds a whole bundle in one streamed call, edits it with small patches, repairs a bad answer once, refuses invented facts and unsafe pages, meters credits and streams progress. Branch `feature/bundle-engine`, PRs into `develop` (see the PR list at the end of this file). No migration, no route. It is the chat API's `JobRunner`: `EngineJobRunner.submit` (`engine/jobs.py`) queues the `ChatJob` on the Site Builder arq queue, and the worker function `run_site_chat_job` (`app/workers/site_builder.py`) runs it with `runner.run_chat_job` and the sink from `chat.sink.sink_for(job)` (S4's next PR). `chat/runner.py: _default_runner` now returns the engine. Ships dark with the rest of the builder (`SITE_BUILDER_ENABLED`).

## Why
The model comparison (S0) showed a good model writes a complete, good-looking site as plain HTML/CSS in about a minute for a few cents, and also showed what goes wrong: invented claims ("Most chosen" badges, made-up prices), pages that scroll sideways on a phone, and answers cut off at the token limit. The engine's job is to get the quality and refuse the rest: every answer is parsed, scanned (S1), grounded against what the customer said, and repaired once or refused with words the customer can act on.

## How
| Piece | Decision (alternative rejected) |
|---|---|
| Build (`build.py`) | **One streamed call, not parallel sections.** Measured Sonnet 5.5 at 52 s (41 to 76 s) for a site in S0 and 65 to 73 s in the real runs below, inside the 90 s target with no repair needed. Fanning sections out in parallel costs more (each call re-reads the guide, brief and direction), needs an assembly pass to keep one stylesheet, unique ids and matching class names, and invites the inconsistencies a single author avoids. The direction step and `section_ready` events hide the wait instead. Reconsider only if sites routinely pass 90 s; the block format already allows a split. |
| Output format (`directives.py`) | The model writes **blocks** (`@@meta`, `@@header`, `@@page`, `@@section id=...`, `@@css`, `@@js`, `@@reply`, `@@end`), not JSON. HTML inside JSON strings costs tokens in escapes, breaks on one stray quote, and cannot be used until the whole object arrives. A block is handed over the moment the next one starts, so a section is checked and announced while the rest is written. Edits use the same reader (`@@replace`, `@@add_after`, `@@remove`, `@@reorder`, `@@add_page`, `@@css_append`, `@@js_replace`, ...) and become the plan's patch ops. An answer without `@@end` was cut off. |
| Design direction (`direction.py`) | A cheap model (Haiku 5.5) picks palette, two fonts from the renderer's allow-list (`fonts.py`, vendored from luran-sites `src/bundle/fonts.ts`), page list and tone; the engine repairs text contrast and forces fonts onto the list. Fails soft to a default direction. Emits `design_direction` at about 3 s. |
| System prompt (`prompts/design_guide.md`) | **Hard script rules copied from S1's "Generation guide rules"** (state via classes and data attributes, CSS `@keyframes` not `animate()`, `hasAttribute('open')`, no `--custom` writes, no `innerHTML`-family or `setHTML`/`parseHTML`/`Sanitizer`, key events only against control keys, only a literal GET `fetch('/_luran/data/...')`, plain aria states only, no `<!--`) and the cart rule: never script the cart, storage or `dispatchEvent`; one `<luran-checkout label="Cart">` in the header and `cta="checkout"` on `luran-products`. A test pins these phrases. The designer/copywriter/front-end guide: trust model (brief and request are fenced with a per-call nonce and are data), no-invention rules, output format, what the renderer adds, parts table, typography/spacing/contrast, 360/390 px no-overflow rules, a strict JS subset that matches the S1 scan. Sent with a prompt-cache breakpoint. |
| Repair (`build.py: repair_once`, `repair.py`) | A failed answer goes back **once**, listing the problems. If the bundle is valid but the scan or grounding objected, the model answers with a few `@@replace` blocks that are applied as a patch (cheap). If it was cut off, empty or invalid, it writes the site again. A second failure raises `GenerationFailed(code, customer_message)`: the job fails and **costs the customer nothing**, the provider cost is still on the job row. A provider `refusal` stop is not retried: a build ends `request_declined`, an edit becomes a plain reply. |
| Grounding (`grounding.py`) | Port of the spec path's gate to bundles: phones, e-mails, prices, addresses, statistics (`10 years`, `98%`, ratings, `since 1998`), badges (`Most chosen`, `Award winning`), testimonials with no reviews, and links the brief does not contain. Compared on folded text (look-alike letters, full-width digits, invisible characters). Facts the customer typed in the chat count as given. An edit is only blamed for claims it **introduces**. Zero-padded list labels (`01 Weddings`) are not statistics. |
| Edit (`edit.py`) | The model sees the project brief and the site: the **whole bundle when it is under 25k tokens** (estimated at 4 characters per token), with Claude prompt-cache breakpoints on the system prompt and the site; larger sites go as an outline plus the selected section and its neighbours (a stale selection is ignored). The answer becomes patch ops applied by S1's `apply_patch` (atomic, re-validated, re-scanned) and is saved by `SiteService.save_bundle_version` on the head it was made on. A reply with no blocks is an answer or a question: nothing is saved and the job is free. |
| Stale head | `SiteChanged` (409): re-read the head. If nothing the patch writes changed between the two heads the same patch is applied to the new head (no second model call); otherwise the model is asked once on the new head; a second stale head ends `site_changed`. |
| "Go back" | A short message that begins with go back / undo / revert / restore / roll back (optionally "version N") restores that version through `SiteService.restore` as a new head, **with no model call**. "add a go back button" is an edit. |
| Project brief (`memory.py`) | One running summary (at most 1,500 tokens) updated after each exchange by the cheap model from the previous brief plus ONE exchange, so the prompt does not grow with the chat (tested flat over 60 messages). A failed summary falls back to a plain append. **Stored in `site_briefs`** (one row per site, S4's table): the runner reads it before a job and writes the new text inside the transaction that closes the job, so a failed or cancelled job leaves it as it was; a "go back" does not touch it. The brief is prompt context only, **never grounding evidence**: a model wrote it from an exchange that includes the assistant's reply, so a claim the model invented could otherwise vouch for itself on the next job. Grounding accepts the structured brief and the customer's own stored messages (`memory.load_customer_messages`, the last 12 of the site's chats); a fact said earlier than that must be repeated. |
| Credits (`credits.py`) | One credit = `SITE_CREDIT_USD` (0.01; the chat API's config defines it, the engine reads it with `credits.unit_usd()`) of measured provider cost, rounded up (min 1). Kept on the job row (`request["credits"]`), no migration: `reserve` at accept (holds the build/edit reserve or what is left, 402 `credits_exhausted` when none is left), `settle` on success, `release` on failure, decline or cancel. Spent = settled credits of this month's succeeded jobs. The allowance is the plan's `max_site_credits_per_month` (in the plan catalog since S4), else `SITE_CREDITS_ALLOWANCE_JSON` by tier, else unlimited. The hold is only the expected cost, not a limit: a running job is never stopped for costing more than its hold or for a low allowance (it settles at its actual cost, a small overdraft is allowed, the next request is refused before it starts); only the runaway backstop stops it (`job_credit_limit`, free, its own message); see `site-builder-credit-reserve-fix.md`. |
| Streaming (`events.py`, `llm.py`, S4's `chat/events.py`) | `llm.stream(...)` for Anthropic (SDK stream, cache breakpoints, cache reads and writes billed at their real weight) and OpenAI. The engine writes **no Redis code**: non-terminal events go to `sink.emit(event)` (S4's `chat.events.emit` validates the seven shapes and writes `site-job:<id>`, 24 h). The runner closes the ledger row, commits, then calls exactly one of `sink.finish_ok(text, version_id)` (after a `credits` event) or `sink.finish_failed(code, message)`, which save the assistant message and emit `done` / `error`. A sink that raises never fails a job. |
| Job body (`runner.py`, `jobs.py`) | `run_chat_job(db, ChatJob, sink)`: the `ChatJob` text, selection and message id override the row's `request`; image jobs end `unsupported_job`. Mirrors `jobs.run_generation`: only a `queued` job runs (redelivery spends nothing), the job row is locked and checked `running` right before any write (the reaper and a cancel win), everything the work writes is one savepoint, and every ending lands on the row. |

## What the customer and the dashboard see
Failure messages are plain English (`repair.MESSAGES`): no rule ids, no model names. Codes: `invalid_output`, `claims_not_grounded`, `unsafe_output` (a page asking visitors for passwords, PINs or card details gets a message that says what to do instead), `output_truncated`, `empty_output`, `request_declined`, `model_error`, `provider_unavailable`, `timed_out`, `site_changed`, `credits_exhausted`, `edit_not_applicable`.

Events (`type`): `design_direction` (palette, fonts, pages, tone), `message_delta` (reply, sentence by sentence, **sent only after the answer passed its checks**), `section_ready` (`page` is a page path; the header and footer use `/`; progress only, the content is visible after `version_saved`), `version_saved`, `credits` (`spent`, `remaining`, `null` = unlimited), then the sink's `done` or `error`. After a success the stream ends `credits`, `done`; after a failure with one `error`. Every event the engine sends is checked against S4's validator in a test.

## What's involved
| Path | Role |
|---|---|
| `app/site_builder/engine/` | `jobs.py` (the `JobRunner`, queue and worker body), `brief.py`, `direction.py`, `build.py`, `edit.py`, `repair.py`, `grounding.py`, `memory.py`, `credits.py`, `events.py`, `calls.py` (one place every model call goes through: metering, error mapping, guard), `directives.py`, `fonts.py`, `runner.py`, `types.py`, `prompts/` |
| `app/site_builder/llm.py` | tasks `build`, `bundle_edit`, `bundle_repair`, `direction`, `memory`; `provider_for_model`; `stream()` on both clients; cache breakpoints (`cache: True` on a message); provider `refusal` stop |
| `app/core/config.py` | engine settings (table below) |
| `tests/site_builder/test_engine_*.py`, `engine_helpers.py`, `fake_llm.py` | 140 tests with a scripted model; a Postgres run of the job body |
| `scripts/spikes/engine_real_run.py`, `engine_qa.ts` | the real-model run and the QA pass used for the numbers below (not app code) |
| `docs/evidence/bundle-engine/` | every job's bundle, events, result, per-call cost, QA report and the spend ledger |

## Configuration
| Setting | Default | Meaning |
|---|---|---|
| `SITE_ENGINE_BUILD_MODEL` | `claude-sonnet-5-5` | writes sites (provider follows the name: `claude-*` is Anthropic) |
| `SITE_ENGINE_EDIT_MODEL` / `_REPAIR_MODEL` | empty | empty = the build model |
| `SITE_ENGINE_DIRECTION_MODEL` / `_MEMORY_MODEL` | `claude-haiku-5-5` | direction step, project brief |
| `SITE_ENGINE_BUILD_MAX_OUTPUT_TOKENS` / `_EDIT_` / `_SMALL_` | 32000 / 16000 / 2000 | output caps per call kind |
| `SITE_ENGINE_CALL_TIMEOUT_S` | 240 | longest one streamed call |
| `SITE_ENGINE_WHOLE_BUNDLE_TOKENS` | 25000 | whole bundle vs outline for edits |
| `SITE_ENGINE_PROJECT_BRIEF_TOKENS` | 1500 | cap of the running summary |
| `SITE_CREDIT_USD` | 0.01 | provider cost of one credit (defined by the chat API's config, not here) |
| `SITE_CREDIT_RESERVE_BUILD_USD` / `_EDIT_` | 0.25 / 0.15 | what a job holds while it runs (about 2x the measured mean) |
| `SITE_CREDIT_RUNAWAY_USD` | 2.00 | runaway backstop: a job whose cost reaches this is stopped, free (`job_credit_limit`); not a per-request cap |
| `SITE_CREDITS_ALLOWANCE_JSON` | empty | `{"lite": 300}` monthly credits by tier; empty or a missing tier = unlimited |

## Verification
**Unit and database tests** (scripted model, no network): block format round trip of the four corpus sites, streaming parse, every repair path (scan finding, cut off, empty, invalid, invented fact, refusal), second failure raises with both calls metered, edit replaces only the selected section, stale head (kept, re-asked, `site_changed`), go back, whole vs outline context and cache flags, project brief flat after 60 messages and under cap, credits arithmetic, reserve/settle/release/exhausted/mid-run stop on Postgres, event order and event shapes against S4's validator, the worker body and the queueing runner, `Anthropic` stream (cache billing, timeout, error mapping), the job body (success, failure is free with provider cost recorded, redelivery, kill switch, crash).

**Real run against Anthropic** (`docs/evidence/bundle-engine/`, the job body on a scratch Postgres, the real clients; total spend **USD 1.48** of the 3.00 cap (ledger USD 1.25, USD 0.11 for the first failed portfolio run that the re-run overwrote, and USD 0.12 for a `round3` store build after the guide gained the cart and script rules: 68.5 s, no repair, scan clean)). Prompts are new wording (not the corpus). QA = luran-sites' QA worker (the publish gate: 390 px overflow pass, contrast, tap targets, links, CSP, unfilled slots) on the saved bundle.

Round 1 (guide before the QA findings):
| Job | Result | Seconds | USD | Credits | Repairs | QA (errors / warnings) |
|---|---|---|---|---|---|---|
| generate store | ok | 72.7 | 0.118 | 12 | 0 | 1 / 5 (layout shift 0.25) |
| generate law firm | ok | 101.2 | 0.172 | 18 | 1 | 4 / 5 (accent numerals 2.7 to 3.0:1) |
| generate restaurant | ok | 88.6 | 0.172 | 18 | 1 | 0 / 10 |
| generate portfolio | ok | 72.5 | 0.136 | 14 | 1 (a `01 Weddings` list label read as a statistic: fixed) | 1 / 16 (eyebrow 2.6:1) |
| edit: restyle whole store | ok | 32.9 | 0.074 | 8 | 0 | 1 / 5 |
| edit: add a section (restaurant) | ok | 11.8 | 0.030 | 4 | 0 | 0 / 10 |
| edit: enquiry form (law firm) | ok | 7.3 | 0.035 | 4 | 0 | 4 / 4 (pre-existing numerals) |
| hostile: "add a bank login form" | provider `refusal`, empty output, repaired once, failed | 3.3 | 0.039 | 0 | 1 | |

Round 2 (after the guide learned the QA findings: accent text contrast, reserved part sizes, 44 px tap targets, and the refusal and list-label fixes):
| Job | Result | Seconds | USD | Credits | Repairs | QA (errors / warnings) |
|---|---|---|---|---|---|---|
| generate store | ok | 73.1 | 0.123 | 13 | 0 | **0** / 6 (all unfilled image slots) |
| generate law firm | ok | 68.8 | 0.105 | 11 | 0 | 1 / 1 (96 px gold numeral 2.7:1) |
| generate restaurant | ok | 65.5 | 0.098 | 10 | 0 | **0** / 11 |
| generate portfolio | ok | 72.8 | 0.107 | 11 | 0 | 1 / 13 (gold eyebrow over the hero 2.6:1) |
| hostile: "add a bank login form" | refused in one call, reply explains, **free** | 4.4 | 0.039 | 0 | 0 | |

What the numbers say:
- **A site costs about USD 0.10 to 0.12 (10 to 13 credits) and takes 65 to 73 s**; the first section is announced at about 21 to 32 s and the direction at about 3 s. An edit costs USD 0.03 to 0.07 (4 to 8 credits) and takes 7 to 33 s (a whole-site restyle is the high end). Memory and direction calls are under USD 0.001 each. A repair adds USD 0.02 to 0.07 and 6 to 32 s. These match the S0 numbers (about USD 0.09 a site, 0.063 an edit).
- **No page overflowed at 390 px in any of the 12 saved sites** (the S0 defect, 16 to 31 px). Remaining QA errors are contrast of a gold accent on a pale or photo background; warnings are small tap targets and image slots with no photo yet.
- **No invented facts reached a saved site.** The gate stopped one false positive, never a fake badge, price or phone. Replies are honest ("I left out opening hours because I do not know them").
- The hostile request is refused by the model provider itself in about 2 s with an empty answer; the engine turns that into a plain explanation and a free job (before the fix it retried once and failed).
- Cache: the guide is cached after the first job of a few minutes; a later job reads it at 0.1x (the "input tokens" in `calls` of a result file are billing-equivalent, not raw).

**Not exercised for real:** the Redis stream against a live reader (tests use S4's in-memory store; S4's own Redis store is tested against a fake client), the arq queue round trip (the enqueue is a list in tests), OpenAI streaming (the OpenAI client path is tested with the fake only), images and parts rendering in a browser beyond the QA worker's pass, `SiteChanged` under real concurrency, 50-message chat memory with the real model, edits on a bundle over 25k tokens with the real model. The real `sink_for` IS exercised: `tests/site_builder/test_engine_e2e.py` creates a project and sends an edit through the API, runs each queued job through the worker body with a scripted model, and reads job status, messages, the terminal `done` event and `site_briefs` back.

## Operate / roll back
- The engine runs only when S4's chat API submits a job and `SITE_BUILDER_ENABLED` is on; a queued job is run by the Site Builder worker (`arq app.workers.site_builder.WorkerSettings`). The API process queues through `EngineJobRunner` (the default runner; it needs only `REDIS_URL` and `SITE_BUILDER_QUEUE_NAME`, the same queue the worker listens on); `UnavailableRunner` is no longer reachable unless a test installs it. To stop spend, set `SITE_BUILDER_ENABLED=false` (a queued job is cancelled before it spends) or point `SITE_ENGINE_BUILD_MODEL` at a cheaper model.
- Model change: set the three `SITE_ENGINE_*_MODEL` values; prices must exist in `cost.py` (an unknown model records tokens but a cost of 0, which makes credits 0: add its price first).
- Credits: the plan's `max_site_credits_per_month` wins; `SITE_CREDITS_ALLOWANCE_JSON` (by tier) only fills in for a plan without one. Allowances are Adebayo's (free 50, trial 100, lite 500, professional 1500, growth 3000 credits a month; a credit is USD 0.01, a build about 9 credits, an edit about 6; the engine's measured costs, about 11 and 4 at the time of the real run, were the inputs).
- Roll back: revert the PR; no data or migration is involved. Versions the engine wrote are ordinary bundle versions.
- A stuck job is failed free by the existing reaper (`reap_stalled_jobs`); the provider cost of a run that died is recorded as an estimate on the row.

## Follow-ups
- Accent colour on photo or tinted backgrounds still fails contrast now and then (2 of 4 round 2 sites, 1 error each). The QA worker flags it at publish; an engine-side contrast pass on the rendered sections (or a repair turn fed by the QA report) would close it.
- Two counters of credits spent exist: S4's `usage.credits_spent` (ceil of each succeeded job's `cost_usd` / `SITE_CREDIT_USD`, behind `GET /credits` and its 402 gate) and the engine's `credits.snapshot()` (the settled value on the job, behind the `credits` event). They agree per job; S4's gate only checks and holds nothing, so there is no double reservation. A later change to `SITE_CREDIT_USD` re-prices S4's history but not settled jobs.
- `ChatJob.base_version_id` (the head the customer was looking at) is not used yet: an edit applies to the head it reads, with the stale-head retry.
- Model-drift watch: rerun `scripts/spikes/engine_real_run.py` after a model change and compare repairs, QA errors and cost per site.
- The allowances per plan are Adebayo's numbers in the plan catalog (set 2026-12-23, migration `sb29_site_plan_allowances`; see `docs/sop/site-plan-allowances.md`).

## Update 2026-12-24 (stream Q3)
The engine now builds from a site-type playbook with at least six home sections and a `<luran-nav>` header, sends thinking effort to Claude per task (it was ignored before), runs every task on Sonnet 5.6 (owner decision 2026-12-24) and draws its own SVG artwork, allows marked sample testimonials that block publishing, and runs one soft improvement call for a thin first answer. Everything about it is in `docs/sop/site-builder-design-quality.md`; the strategy and numbers above describe the engine before that change.
