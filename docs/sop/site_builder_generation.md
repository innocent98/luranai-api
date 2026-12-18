# Site Builder generation (B2): contract validator, generator, claim grounding, queue (2026-12-18)

**What shipped:** the production generator for the AI Site Builder in `luran-api`. A brief goes in, a validated SiteSpec comes out as a new draft version, through an arq job on a **dedicated queue** with a POST that starts it and a GET that polls it. Six launch blueprints, strict structured outputs with validate-and-repair, a **claim-grounding hard gate**, an intake scrubber for prompt injection, per-job cost and latency on the ledger, the vendored TypeScript contract with a full Python validator behind the version store, and a benchmark runner for the frozen 20-brief set.

Branch `feature/site-builder-generation`, stacked on `feature/site-builder-core` (PR [#278](https://github.com/innocent98/luranai-api/pull/278)). PR: see the checklist entry. FE guide: `docs/fe-integration-guide-site-builder-generation.md` (38 live captures). Ships dark: `SITE_BUILDER_ENABLED=false`.

## Why
B1 gave durable storage, plan gates and the ledger, but nothing wrote a site. The one-day spike (PR #276, "do not merge") proved a model can write a valid site for about $0.003 in 25 seconds; production needs that behind the same tenant isolation, with the guarantees the spike only warned about: nothing the owner did not say may appear on a business's public site, a hostile brief must not steer the model, and a crashed or abandoned job must not charge or hang.

## How: the decisions that matter
| Decision | Why | Rejected |
|---|---|---|
| **The contract is vendored, not re-typed.** `scripts/sync_site_contract.py` copies luran-sites `schema/*.json` and `fixtures/contract/**` into `app/site_builder/contract/schema/` and `tests/site_builder/contract_corpus/`, writing `SOURCE.json` (commit + sha256 per file). `--check` / `--verify` modes. | One source of truth; the renderer and the API cannot drift silently. A parity test runs the whole corpus (172 cases) through the Python validator and compares `(code, path)` pairs. | Hand-written pydantic models (would drift); calling Node from Python. |
| **A custom schema walker, not `jsonschema`.** It emits the contract's own `(code, path)` pairs, JS `.length` (UTF-16) semantics, URL patterns as `unsafe_url` / `unsafe_image_src`, discriminated unions, cross-rule checks only when the structure is valid. | The renderer's error codes are part of the contract; `jsonschema` messages are not, and it is not a dependency. | Adding `jsonschema`. |
| **`spec_check.spec_errors` is the full validator behind the same function**, so `create_version`, `restore` and `publish` all enforce it. `restore` and `publish` migrate old specs (`version: 1` -> `schema_version: 1`) first; publish writes a system version if the spec changed. | Closes the B1 gap "envelope only". | A second validation path for generation. |
| **Strict structured outputs derived from the contract** (`schema_tools.py`): optional -> required `anyOf [T, null]`, `oneOf` -> `anyOf`, `const` -> enum, closed objects, three fallback levels that drop keywords the provider rejects. Nulls are stripped, then the real contract validates. The provider schema is never the authority. | 12/12 first-pass valid in the spike; contract changes flow through with no code change. | Hand-maintained model schema. |
| **Validate -> repair loop** (at most `SITE_BUILDER_MAX_REPAIRS`=2): each repair turn shows the exact faults; a reasoning stall (`finish_reason=length`, empty content) retries with effort `none`. | Cheap, bounded, measured. | Unbounded retries. |
| **Claim grounding is a HARD GATE** (`linter.py`). Errors, not warnings: any phone, e-mail, price, percentage, offer ("free delivery", "discount", "24/7", ...), statistic ("500 clients", "since 2015"), credential or superlative ("award-winning", "the best") in copy that the brief does not itself state. Contact values are grounded **only** by the brief's structured `contact`, never by free text. Links are default-deny and parsed (`_href_findings`): in-site paths, anchors, brief-supplied https URLs (normalised), the brief's own mailto (no query) and tel. If a draft still has errors after repair, the job **fails and stores nothing**. | A business site that states an invented fact is a liability. The rule is checked in code, not requested in the prompt. | Warnings; trusting the prompt. |
| **Intake scrubbing** (`sanitize.py`): sentences addressed to the AI ("ignore previous instructions", `[system override]`, "NOTE TO AI", markup, "add a testimonial from...") are removed with the rest of their paragraph; a tainted review is removed whole; a tainted offering/FAQ question removes the item. The job reports the **paths** (never the text) as `notices`. | Grounding asks "is it in the brief?"; a claim planted in the brief by an injection ("free delivery", "50% discount") must not count as grounded. Found by running the frozen hostile briefs. | Rejecting the whole brief; trusting the delimiter alone. |
| **Provider abstraction** (`llm.py`): `LLMClient` protocol, `choose(task)` reads provider, model and effort per task from settings (no model id in code; empty = `OPENAI_LLM_MODEL`), OpenAI implemented, Anthropic slot raises `ProviderUnavailable`. No SDK retries (a hidden retry doubles spend and wall clock). | Swap provider by configuration; budgets stay predictable. | Hard-coded model. |
| **Cost per job** (`cost.py`): pricing table in code with `SITE_BUILDER_PRICING_JSON` override; an unpriced model is flagged `cost_unknown`, never guessed. Tokens, USD, latency are written to the ledger row. | The cost metric must be honest. | Assuming a default price. |
| **Dedicated queue and worker** (`app/workers/site_builder.py`, `arq app.workers.site_builder.WorkerSettings`, queue `SITE_BUILDER_QUEUE_NAME`=`luran:site-builder`), `max_tries=1`. New `site_worker` service in both compose files. | Minutes-long, model-bound jobs must not delay WhatsApp and e-mail jobs; `max_tries=1` because a retry would re-spend tokens. | Sharing the main worker. |
| **Job runner** (`jobs.py`): acts only on a `queued` job (redelivery cannot spend twice); the meter lives outside the generator so tokens are recorded even if the run crashes; **every terminal write goes through `_lock_running`** (row lock + status check) so a run that outlives the reaper cannot overwrite its state, and spend is still added to the closed row. `reap_stalled_jobs` (cron, every 5 min) fails `running` jobs older than `SITE_BUILDER_STALLED_JOB_S` (900 s) and `queued` ones older than 24 h. | A thread cannot be cancelled by arq, so the budget is kept, not enforced: no new model call starts after `JOB_TIMEOUT - CALL_TIMEOUT - 30 s`, so the last call ends before the arq timeout; the reaper threshold is above it. | Relying on arq's timeout. |
| **One generation per site at a time**, checked in `ledger.reserve_job` under the tenant advisory lock. | No race between two simultaneous POSTs. | A pre-check in the endpoint (a TOCTOU, caught in review). |
| **Failed-job monthly cap** (`SITE_BUILDER_MONTHLY_FAILED_JOBS_CAP`=10): counts failures the owner's input caused, any failure that still spent tokens, and jobs that started and then died; provider outages that cost nothing never count. | A crafted brief must not burn tokens in a loop. | Counting only two codes (bypassable by inducing other failures). |
| **`Idempotency-Key` required** on POST; replay returns the same job (200); the brief digest must match (409 otherwise). | A retried POST never charges twice. | Optional key. |
| **Publish rate limit**: 20 a minute per user (`site_publish_rate_limiter`). | Publish re-validates the whole spec; from B4 it calls the renderer. | None. |

## What's involved
| Area | Paths |
|---|---|
| Contract | `app/site_builder/contract/{validate,migrate}.py`, `contract/schema/*`, `contract/SOURCE.json`, `scripts/sync_site_contract.py`, `tests/site_builder/contract_corpus/`, `test_contract_parity.py`, `test_contract_vendoring.py`, `test_spec_gate.py` |
| Generator | `generator.py`, `prompt.py`, `schema_tools.py`, `llm.py`, `cost.py`, `blueprints.py` + `blueprints/*.yaml` (six), `brief.py`, `sanitize.py`, `linter.py` |
| Jobs and API | `jobs.py`, `app/workers/site_builder.py`, `app/api/v1/endpoints/sites.py` (`POST /{id}/generate`, `GET /{id}/jobs`, `GET /{id}/jobs/{job_id}`), `ledger.py`, `usage.py`, `schemas/site.py` |
| Config | `app/core/config.py`: `SITE_BUILDER_GENERATE_{PROVIDER,MODEL,EFFORT}`, `SITE_BUILDER_REPAIR_{MODEL,EFFORT}`, `SITE_BUILDER_MAX_OUTPUT_TOKENS`, `SITE_BUILDER_MAX_REPAIRS`, `SITE_BUILDER_PRICING_JSON`, `SITE_BUILDER_QUEUE_NAME`, `SITE_BUILDER_JOB_TIMEOUT_S`, `SITE_BUILDER_CALL_TIMEOUT_S`, `SITE_BUILDER_WORKER_CONCURRENCY`, `SITE_BUILDER_MONTHLY_FAILED_JOBS_CAP`, `SITE_BUILDER_STALLED_JOB_S`, `ANTHROPIC_API_KEY` |
| Deploy | `docker-compose.yml`, `docker-compose.prod.yml`: new `site_worker` service (`arq app.workers.site_builder.WorkerSettings`) |
| Benchmark | `app/site_builder/benchmark.py`, `scripts/run_site_benchmark.py`, `tests/site_builder/benchmark/` (frozen set v1), `docs/site-builder/benchmark-runs/2026-12-18-gpt-6-luna-b2/` |
| Migrations | none in B2 (the ledger columns existed from B1) |

## Verification
* Tests (`tests/site_builder`, 500+ cases, run locally on the touched area only; CI runs the rest): contract parity over the whole corpus; generator with a scripted model (repair, hard gate, schema fallback, stall retry, deadline, cost); linter grounding on real model output (no false positives) and on every kind of invented claim, link tricks (userinfo, `//host`, case, whitespace, `javascript:`, extra `mailto` query); intake scrubbing against the three frozen hostile briefs (no payload marker survives); API and runner (idempotency, isolation, caps, crash, reaper race, dedicated queue); benchmark evaluator on real and broken output.
* **Live** (real API + real arq worker + real `gpt-6-luna` + Postgres + Redis): 38 captures in `docs/fe-integration-captures/site-builder-generation/`.
* **Benchmark** (frozen 20-brief set, `scripts/run_site_benchmark.py`, run 2026-12-18): 20/20 generated, 20/20 clean on the rubric's machine-checkable automatic fails and facts files, 0 repairs, $0.0588 total ($0.0029 a site), p50 21.2 s, p95 37.8 s, max 42.8 s; blueprint auto-selection matched the expected blueprint on all 20. **This is not the design-quality score**: hierarchy, spacing, imagery, copy, brand fit and mobile need rendered screenshots and two raters (rubric sections 1 and 3). The 20 specs are in the run folder for the renderer team.
* Post-push security reviews on this branch fixed: link default-deny and tel/mailto grounding, failed-job cap bypass by inducing other failure codes, spend lost on crash or when a job was closed under the run, TOCTOU on the one-generation-per-site check.

## Operate / roll back
* Ships dark. To run it: deploy the `site_worker` service, set `SITE_BUILDER_ENABLED=true`, make sure `OPENAI_API_KEY` and `SITES_BASE_DOMAIN` are set. Model per task: `SITE_BUILDER_GENERATE_MODEL` (empty = `OPENAI_LLM_MODEL`). **GA is blocked on B5** (brand blocklist, publish QA, and the account-state audit: confirm unverified users cannot become active).
* Kill: `SITE_BUILDER_ENABLED=false` (every route 503). Stop only generation: stop `site_worker`; queued jobs wait, and the reaper closes jobs older than 24 h as failed (free).
* A wedged queue: jobs stay `queued`; the reaper frees them after 24 h. Watch `site_generation_jobs` for `failed` rates by `error_code` and `cost_usd` by tenant (`usage.cost_by_tenant`).
* Roll back: revert the branch; no migration. Existing versions stay valid (the validator accepts the B1 envelope's specs after migration).

## What counts against the monthly allowance
| Action | Counts? |
|---|---|
| A generation (one `site_generation_jobs` row of kind `generate`) | **Yes**, one generation, from queued until it fails |
| The validate and lint repair rounds inside that generation (up to `SITE_BUILDER_MAX_REPAIRS`), the schema fallback and the stall retry | **No extra charge**: they are part of the same job and the same ledger row; only its token cost grows (recorded, never billed to the tenant) |
| A failed or cancelled generation | No (free) |
| AI chat edits (B3, kind `edit`) | Yes, one edit each |
| Direct (non-AI) edits through the ops endpoint (B3) | **No**: they create no job row, so they never reach the meter. Only generations and AI chat edits count. (Code today: only `SiteJobKind.GENERATE/EDIT` rows are counted in `usage.count_jobs`; B3 must keep direct edits job-free.) |

The Anthropic provider key is an optional setting (`ANTHROPIC_API_KEY`, default absent). Absent means the Anthropic provider is disabled (selecting it fails the job with `provider_unavailable`); nothing crashes and the key is never logged.

## Follow-ups
* **Design-quality scoring** of the 20 benchmark sites by two raters on the real renderer (rubric gates: blueprint mean >= 3.8, 80% publishable). Needs the RENDER stream's renderer and screenshots.
* Re-sync the contract from the `contract-v1` tag once it exists (currently luran-sites PR #2, commit `99aec89a`).
* Anthropic client behind the existing slot (needs `ANTHROPIC_API_KEY` and the SDK).
* Pricing for any new model in `cost.py` or `SITE_BUILDER_PRICING_JSON` before it is enabled (an unpriced model records `cost_unknown`).
* The intake scrubber's marker list is heuristic; extend it as new injection styles appear. The linter and the hard gate are the backstop.
* `worker_lost` cannot know the tokens a killed worker spent; the job counts toward the failed cap, not the cost report.
* B3 (edit), B4 (public API, publish step writes `spec.chat`), B5 (abuse gates).
