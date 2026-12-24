**What shipped.** A running site job is no longer stopped because it cost more than its small credit hold or because the allowance is running low. It finishes and is charged its **actual** cost; a small overdraft below zero is allowed and the **next** request is refused before it starts (existing message and 402, unchanged). The only mid-job stop left is a very high runaway backstop (`SITE_CREDIT_RUNAWAY_USD`, default 2.00), with its own honest message and code `job_credit_limit`. Branch `fix/site-credit-reserve`, PR [#323](https://github.com/innocent98/luranai-api/pull/323) into `develop` (not merged). No migration, no route, no response shape changed.

**Design change 2026-12-24 (Adebayo: "we shouldn't make this a hard rule, it is a disadvantage to us").** The first version of this PR limited a job to the tenant's remaining allowance and added a per-job cap (build 2.00 / edit 1.00 USD). Both are gone: a job is never cut off for costing more than its reservation. All engine tasks are moving to a bigger model (Sonnet 5.6, high effort), so builds cost more than today's and any tight per-job cap would cut real work.

## Why
Found on staging 2026-12-24: a tenant with 1,419 credits left asked for "add pictures to the homepage too..." (thread `67c16a10-d8e6-4314-8426-f8f320a9c402`) and the chat answered "You have used all of this month's website credits." The browser showed no failed request, because it is not the 402: it arrives as the job's terminal `error` event.

Root cause, in `app/site_builder/engine/credits.py`: a job holds `SITE_CREDIT_RESERVE_EDIT_USD` (0.15 = 15 credits; a build holds 0.25 = 25) when it is accepted, and `spend_guard` raised `CreditsRanOut` before the next model call as soon as the job's cost so far reached **that hold**. The hold is "about 2x the measured mean", not a limit, so any request that costs more than the mean was cut off mid-run. The runner then reported it with the allowance-exhausted text and code `credits_exhausted`, which is false while the allowance has room. It also hit **unlimited** plans (they hold 15 or 25 too).

## How
| Decision | Why / alternative rejected |
|---|---|
| **The hold is not a limit and neither is the allowance.** `spend_guard(job, usd_so_far)` only raises `RunawayJob` when the cost so far reaches `runaway_limit()` (`SITE_CREDIT_RUNAWAY_USD`) | The owner's rule: never cut a job for costing more than reserved. Rejected (v1 of this PR): limit = remaining headroom plus a per-job cap, which still stops real work and needs tuning for every model change |
| **Overdraft, then a pre-start refusal.** The job settles at its actual cost (`ceil(usd / unit)`), `snapshot().remaining` clamps at 0, and the next request is refused: `reserve_credits` raises `CreditsExhausted` when `remaining <= 0` and the accept-time `require_credits` returns the 402 | The existing gates already do this; nothing new. The exhausted message ("You have used all of this month's website credits.") is now only ever shown before a job starts, where it is true |
| **The hold stays small** (`reserve_amount`, build 25 / edit 15, capped at what is left) | It drives the live meter and the accept-time gate; settle returns it |
| **A runaway backstop**, one setting, default 2.00 USD (200 credits), every plan including unlimited. Code `job_credit_limit`, message "This request needed far more work than a single request may use, so it was stopped and you were not charged. Try a smaller change, or ask for it in steps." The job is released, so it is free; the provider cost stays on the row | A stuck loop (repair loop, a stream that never ends) must not burn money without bound. About 15x a build today (0.10 to 0.12). Raise it in the env if a build on a bigger model gets near it. The FE guide already says to show the event's `message` for unknown codes, so the new code is contract-safe |
| **Settlement unchanged**: success settles the actual cost, a stopped or failed job is released (`reserved` 0, `spent` 0) | No double charge, the unused hold is returned |

## What's involved
| Path | Change |
|---|---|
| `app/site_builder/engine/credits.py` | `spend_guard` now only checks the backstop; `runaway_limit`, `RunawayJob` (replaces `CreditsRanOut`), `JOB_LIMIT_MESSAGE`; module docstring describes the guard |
| `app/site_builder/engine/runner.py` | maps `RunawayJob` to `job_credit_limit` + its message |
| `app/site_builder/engine/types.py` | `JOB_CREDIT_LIMIT = "job_credit_limit"` |
| `app/core/config.py` | `SITE_CREDIT_RUNAWAY_USD` |
| `tests/site_builder/test_engine_runner.py`, `tests/site_builder/test_engine_support.py` | regression tests (below) |

Unchanged on purpose: `chat/service.py: require_credits` (the accept-time 402), `ledger.py` per-plan job caps, `GET /credits`, the SSE event shapes.

## Verification
Unit and database tests (scripted model, Postgres; only the touched files were run locally, CI runs the suite):

| Test | Proves |
|---|---|
| `test_a_job_that_costs_more_than_its_hold_finishes_while_the_allowance_has_room` | hold forced to 1 credit, 1500 allowance with 66 spent: the build finishes (3 model calls, a version saved), settles at its actual cost (more than the hold), `reserved` back to 0, `remaining = 1500 - spent` |
| `test_an_unlimited_plan_job_is_not_cut_at_its_hold` | same on an unlimited plan |
| `test_a_job_that_outgrows_the_last_of_the_allowance_finishes_and_the_next_request_is_refused` | 1 credit left: the build still finishes and is charged its actual cost (overdraft, meter clamps at 0), then the next request is refused before any model call, free, with `credits_exhausted` and the existing message |
| `test_a_job_started_with_no_credits_left_fails_free_and_calls_no_model` (existing) | real exhaustion before start still refuses |
| `test_a_job_that_trips_the_runaway_backstop_says_so_and_never_blames_the_allowance` | code `job_credit_limit`, the new message (no "month"; says "not charged"), `error` event carries it, `spent` 0, `reserved` 0, provider cost recorded |
| three guard unit tests in `test_engine_support.py` | neither hold nor low allowance stops a job, the backstop does and follows its setting, no hold means no guard |

Not exercised live: a real staging build (needs the worker and a model key). After the next staging deploy, re-send the "add pictures" request on the thread above.

## Operate / roll back
* Tune: `SITE_CREDIT_RUNAWAY_USD` in the env. `SITE_CREDIT_RESERVE_*_USD` only sizes the hold.
* Roll back: revert the PR; nothing is stored differently (`request["credits"]` keeps `reserved`, `spent`, `unit_usd`). A job that is mid-run during a deploy keeps working.
* Cost of the rule: several jobs of one tenant running together, or one big job near the end of the month, can take the tenant past its allowance by up to about one job's cost (capped by the backstop). That is the accepted overdraft; the next request gets the 402.

## Follow-ups
* Dashboard: show `job_credit_limit` as a plain failure (no upgrade prompt); no change needed if unknown codes already show the event's `message`.
* After the model change (Sonnet 5.6, high effort) re-measure a build and confirm 2.00 USD is still far above it.
* The two copies of the exhausted text (`credits.MESSAGE`, `chat/service.py`) could share one constant.
