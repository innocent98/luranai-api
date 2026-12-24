# SOP: the chat builder no longer says "you have used all of this month's website credits" while credits are left (bug fix)

**What shipped.** A running site job is now stopped for credits only when it has really used the tenant's remaining allowance (message unchanged), or when it hits a per-job safety ceiling (new, honest message, new error code `job_credit_limit`). The small "hold" a job takes at its start is no longer a spending limit. Branch `fix/site-credit-reserve`, PR into `develop` (not merged). No migration, no route, no response shape changed.

## Why
Found on staging 2026-12-24: a tenant with 1,419 credits left asked for "add pictures to the homepage too..." (thread `67c16a10-d8e6-4314-8426-f8f320a9c402`) and the chat answered "You have used all of this month's website credits." The browser showed no failed request, because it is not the 402: it arrives as the job's terminal `error` event.

Root cause, in `app/site_builder/engine/credits.py`: a job holds `SITE_CREDIT_RESERVE_EDIT_USD` (0.15 = 15 credits; a build holds 0.25 = 25) when it is accepted, and `spend_guard` raised `CreditsRanOut` before the next model call as soon as the job's cost so far reached **that hold**. The hold is "about 2x the measured mean", not a limit, so any request that costs more than the mean (a creative edit that touches several pages, a bigger build, a repair, and later the more expensive models) was cut off mid-run. The runner then reported it with the allowance-exhausted text and code `credits_exhausted`, which is false while the allowance has room. It also hit **unlimited** plans (they hold 15 or 25 too).

## How
| Decision | Why / alternative rejected |
|---|---|
| **The limit is the tenant's real headroom, not the hold.** `spend_guard(job, usd_so_far, snap)` stops a job when its cost so far reaches `snap.remaining + the job's own hold` (`remaining` already subtracts the hold). Computed at run start from the snapshot `reserve_credits` returns | "Reserve against real headroom": the job may use whatever the tenant has left. Rejected: holding the whole headroom as the reservation. It would show the tenant as having 0 credits left while one job runs and would block a second request, a worse UX than a small hold |
| **The hold stays small** (`reserve_amount`, build 25 / edit 15, capped at what is left) | It still drives the live meter and the 402 on accept, and the 402 `credits_exhausted` body is untouched |
| **A per-job ceiling** `SITE_CREDIT_JOB_CAP_BUILD_USD=2.00` (200 credits) / `SITE_CREDIT_JOB_CAP_EDIT_USD=1.00` (100 credits) applies to every plan, including unlimited ones | A runaway guard (a repair loop, a model that streams forever) with no allowance to bound it. About 10x the measured cost of a build (0.10 to 0.12) and 15x an edit (0.03 to 0.07). Settings, so ops can change them without a deploy of code |
| **Two stop reasons, two messages.** `CreditsRanOut.reason` is `allowance` (the job used the last of the allowance: `credits_exhausted`, the existing text, the next request gets the 402) or `job_limit` (code **`job_credit_limit`**, "This request needed more work than a single request may use, so it was stopped and you were not charged. Try a smaller change, or ask for it in steps.") | Genuine exhaustion keeps its message and code, so the dashboard's upgrade prompt still fires only when true. The new message never mentions the month or the allowance. The FE guide already says "treat unknown codes as a failure and show the event's `message`; never show `code`", so a new code is contract-safe |
| **Settlement is unchanged**: success settles `spent = ceil(actual USD / unit)`, a cut-short job is released (`reserved` 0, `spent` 0, the provider cost stays on the job row) | No double charge, the unused hold is returned, a failed job is free. A job can finish slightly past the headroom (one model call is not interruptible); it settles at its actual cost and `remaining` clamps at 0 |

## What's involved
| Path | Change |
|---|---|
| `app/site_builder/engine/credits.py` | `job_ceiling`, `spend_guard(..., snap)`, `CreditsRanOut(held, limit, reason)`, `JOB_LIMIT_MESSAGE`, `STOPPED_BY_*`; module docstring describes the guard |
| `app/site_builder/engine/runner.py` | keeps the snapshot from `reserve_credits`, passes it to the guard, maps `job_limit` to `job_credit_limit` + its message |
| `app/site_builder/engine/types.py` | `JOB_CREDIT_LIMIT = "job_credit_limit"` |
| `app/core/config.py` | `SITE_CREDIT_JOB_CAP_BUILD_USD`, `SITE_CREDIT_JOB_CAP_EDIT_USD` |
| `tests/site_builder/test_engine_runner.py`, `tests/site_builder/test_engine_support.py` | regression tests (below) |

Unchanged on purpose: `chat/service.py: require_credits` (the accept-time 402 still says the allowance is used when `allowance - spent < 1`, which is true there), `ledger.py` per-plan job caps, `GET /credits`, the SSE event shapes.

## Verification
Unit and database tests (scripted model, Postgres; run only the two touched files locally, CI runs the suite):

| Test | Proves |
|---|---|
| `test_a_job_that_costs_more_than_its_hold_finishes_while_the_allowance_has_room` | hold forced to 1 credit, 1500 allowance with 66 spent: the build finishes (3 model calls, a version saved), settles at its actual cost (more than the hold), `reserved` back to 0, meter `remaining = 1500 - spent` |
| `test_an_unlimited_plan_job_is_not_cut_at_its_hold` | same on an unlimited plan |
| `test_a_job_that_uses_up_the_whole_allowance_mid_run_stops_before_the_next_call` | genuine exhaustion still stops after one call, code `credits_exhausted`, the existing message, free |
| `test_a_job_stopped_by_its_per_job_limit_says_so_and_never_blames_the_allowance` | the ceiling stops the job, code `job_credit_limit`, the new message (no "month", says "not charged"), `error` event carries it, `spent` 0, `reserved` 0, provider cost recorded, tenant's remaining untouched |
| four guard unit tests in `test_engine_support.py` | limit is headroom (1,419 left: runs to 1,419, reason `allowance`), exhaustion reason, ceiling reason, unlimited plan and no-hold behaviour |

Not exercised live: a real staging build against the thread above (the fix is in the engine, which needs a model key and the worker; it ships with the next staging deploy, then re-send the "add pictures" request).

## Operate / roll back
* Tune: `SITE_CREDIT_JOB_CAP_*_USD` in the env (a bigger model for builds in the design-quality work may need the build ceiling raised; keep it far above the expected cost). `SITE_CREDIT_RESERVE_*_USD` now only sizes the hold.
* Roll back: revert the PR; nothing is stored differently (the job row's `request["credits"]` keeps `reserved`, `spent`, `unit_usd`). A job that is mid-run during a deploy keeps working.
* Concurrency: two jobs of one tenant running at once each see the other's small hold, not its future cost, so together they can overshoot the allowance by about one job's cost. The next request is then refused with the 402. Accepted: the alternative blocks the second request.

## Follow-ups
* Dashboard: show the `job_credit_limit` message as a plain failure (no upgrade prompt). It needs no change if unknown codes already fall back to the event's `message`; worth one look.
* After the design-quality work changes models, re-measure a build and re-check the ceilings.
* The two copies of the exhausted text (`credits.MESSAGE`, `chat/service.py`) could share one constant.
