# Handoff: dual-currency billing, backend (luran / `innocent98/luranai-api`)

> Start here: "Read `docs/handoff/billing-be-handoff.md` on branch `feature/dual-currency-billing` and continue."
> First written 2026-11-08 ~20:50 WAT (build moved to another account); UPDATED ~23:40 WAT by the continuation
> session after Task 11 (head `1e083c4`, pushed). Self-contained; the ledger (`billing-be-ledger.md`) holds every
> ruling, review round and deferred minor.

## 0. FINAL STATUS (2026-11-09): backend COMPLETE, PR opened to `develop` (never merged by the builder)

Tasks 1-15 are done. After Task 11 the controller session ran Tasks 12-14, three fix waves from the reviews (Tasks 12-14 minors and a security scan; two parallel whole-branch Opus reviews; their fixes and scoped re-reviews), the migration round trip, the live HTTP captures (`scripts/capture_billing.py`, `docs/fe-integration-captures/billing/`, 127 files) and the verified FE guide, the SOP (`docs/sop/dual_currency_billing.md`) and the master-checklist subsection. Everything below this block is the earlier handoff, kept for history. **Current truth: `billing-be-ledger.md` (every ruling, review round, deferred minor) and the SOP follow-ups.** Reports: `docs/handoff/reports/`.

Remaining work is the owner's: merge order (#216 merged -> this PR -> dashboard #128 -> dashboard phase-2 PR -> one prod promotion; **backend and dashboard #129 deploy together**), live Flutterwave keys + webhook hash + `BILLING_PROVIDER_USD=flutterwave` + the six plans via `scripts/create_flutterwave_plans.py` (dry run first), a Paystack and Flutterwave sandbox/staging round trip (the captures use simulated providers), and the follow-ups in the SOP.

---

## 1. Goal

Sell Luran in two currencies:
- **Nigerians** pay **naira on Paystack**: ₦15k / ₦40k / ₦80k, today's flow, untouched.
- **Everyone else** pays **USD on Flutterwave**: $15 / $40 / $70 per month (yearly = 10 × monthly).
- **Enterprise** is per member: ₦3,000 or $3 per member per month.

The provider for each currency is configuration (`BILLING_PROVIDER_NGN` / `BILLING_PROVIDER_USD`). Paystack code is never removed. Backend only; the dashboard (`luran-dashboard`) is built by another stream.

**Done** = PR from `feature/dual-currency-billing` → `develop`, CI green on the pushed head, no AI attribution, correct branch name. Open the PR; **never merge** (the owner merges).

## 2. Documents (all on this branch)

| What | Path |
|---|---|
| Spec (binding) | `docs/superpowers/specs/2026-11-08-dual-currency-billing-design.md`. Read §13–§16 carefully. |
| Implementation plan (15 tasks, exact names/tests) | `docs/superpowers/plans/2026-11-08-dual-currency-billing.md` |
| FE integration guide (**draft contract**, not live-captured yet) | `docs/fe-integration-guide-billing.md` |
| Execution ledger (every task, review, ruling, deferred minor) | `docs/handoff/billing-be-ledger.md` (copy of the previous session's git-ignored ledger) |
| Per-task implementer reports (TDD evidence, resume notes) | `docs/handoff/reports/task-N-report.md` |

## 3. Decisions summary (spec §13–§16)

- **State lives on `tenants`.** The table has `billing_currency`, `billing_currency_locked_at`, `billing_provider` and `provider_subscription_id`. `payment_transactions` gains `provider` and `provider_transaction_id`, unique per provider.
- **`GET /subscription/plans` with no `currency` returns NGN** (back-compat). New clients always pass `?currency=`.
- **Currency by location only (§16, owner).** There is no pricing switch, no `pricing_currency` field and no tenant self-switch.
  - Signup sets an initial currency from `signup_country`: NG → NGN, otherwise USD. It is for display only.
  - **Soft lock:** while `has_active_paid_subscription(tenant)` is true, the currency and provider are fixed. This includes a cancelled plan whose paid period has not ended.
  - Otherwise checkout re-derives the currency from `checkout_country` (forwarded by the dashboard from `x-vercel-ip-country`): NG → NGN/Paystack, anything else or unknown → USD/Flutterwave.
  - Each successful charge confirms the currency (`confirm_billing_currency`).
- **Abuse guard.** Paystack international cards are off. The first **naira** charge from a non-NG card is recorded and flagged for admin review (`billing_review_flags`), never cancelled.
  - Country inputs are hints. Spoofing them is harmless because of the card rule above. The security scan raised this and it was acknowledged as a design call.
- **USD plan changes (§14).**
  - Upgrade is immediate: a new checkout where the unused part of the old plan is credited on the first charge (Flutterwave custom first amount, minimum $1.00). The old Flutterwave subscription is cancelled after the new one verifies.
  - Downgrade happens at the end of the period: renewals are cancelled now, and the tenant checks out on the smaller plan when the period ends. No refunds.
  - NGN keeps today's behaviour.
- **USD cancel** stops Flutterwave renewals; access continues to the end of the period. Refunds are manual in the Flutterwave dashboard.
- **Admin currency override** with audit. If a subscription is live in the other currency, it is cancelled at the end of the period.
- **Referral reward:** the same ₦5,000 NGN payout, also triggered from Flutterwave `charge.completed`, and voided by a Flutterwave dispute.
- **Enterprise (owner, §16).**
  - Pricing: ₦3,000 / $3 per member per month; yearly = 10×. The conversation-based NGN calculator is retired from `/enterprise/calculate`.
  - Payment is by card through a **custom provider plan the admin creates on demand** in the tenant's currency.
- Money is integer minor units everywhere (kobo / cents). Emails and revenue are grouped by currency and never summed across currencies.

## 4. Task status (plan tasks 1–15)

Reviews: Sonnet for ordinary tasks, **Opus for money paths** (tasks 4, 7, 8, 9, 11, 12). Every listed SHA is on `origin/feature/dual-currency-billing`.

| # | Task | Status | Commits |
|---|---|---|---|
| 1 | Config, money helpers | ✅ done, reviewed | `624d80d` |
| 2 | Models + migration `dc10_dual_currency_billing` (+ catalog USD prices) | ✅ done, reviewed; PG round trip up/down/up OK, single head | `0dd13db` |
| 3 | `BillingProvider` interface, `PaystackProvider`, registry | ✅ done, reviewed (1 fix round) | `8151c5a`, `7af5964` |
| 4 | `FlutterwaveProvider` (httpx) | ✅ done, Opus-reviewed (1 fix round: id path-injection) | `f602755`, `cb2960d` |
| 5 | Plans by currency + my-subscription fields (+ `has_active_paid_subscription`) | ✅ done, reviewed | `59c91fb` |
| 6 | Signup currency from `signup_country` | ✅ done, reviewed | `a3cd936` |
| 7 | Settlement core + Paystack hooks (atomic settle, first-naira flag, provider guard) | ✅ done, Opus-reviewed (1 fix round) | `b4cf1b7`, `c134177` |
| 8 | Checkout initialize/verify via provider + USD upgrade credit | ✅ done: Opus review, 2 fix rounds, security fix, all re-reviewed | `cc00835`, `ba5f854`, `ebb3431`, `92d6bd1`, `8098767` |
| 9 | Flutterwave webhook `/api/v1/webhooks/flutterwave` | ✅ done: Opus review + fix round, re-reviewed | `e125e3c`, `762496d` |
| 10 | USD cancel + end-of-period downgrade (+ webhook polish, Task 8 minors) | ✅ done: Opus review + fix round, re-reviewed | `66f876d`, `4b03864`, `5e8fc50`, `ccadb30`, `83eb483`, `0c5db49` |
| 11 | Admin currency override, review flags, admin billing fields (pinned shapes) | ✅ done: Opus review + 2 fix rounds, re-reviewed | `64f8777`, `6234480`, `1e083c4` |
| 12 | Enterprise by member count, on-demand custom plan, card checkout | ⬜ not started (plan rewritten for the owner decision) |  |
| 13 | Revenue / MRR / emails per currency | ⬜ not started |  |
| 14 | `scripts/create_flutterwave_plans.py` | ⬜ not started |  |
| 15 | Live captures, FE guide, SOP, checklist, final Opus review, PR | ⬜ not started |  |

Docs commits along the way: `64e1ff8` (plan), `219d6a3` (draft FE contract), `344034b` (spec §16), `00f1f42` (owner decisions in plan, spec and guide), `392c4cf` (`checkout_country` name), `1f8ddf0` (pinned admin shapes).

## 5. Resume point (after Task 11)

**Next: Task 12** (enterprise by member count, on-demand custom plan, card checkout; Opus review: money path). Then 13, 14, 15. Pull the brief with the SDD skill's `task-brief` script (plan `docs/superpowers/plans/2026-11-08-dual-currency-billing.md`, Tasks 12-15), write a short `task-N-context.md` with the carried rulings below, dispatch ONE Sonnet implementer, then the reviews. The working loop used so far (and it caught real defects on every money task): implementer (TDD, fast checks) -> controller re-runs the fast checks and greps commits for attribution -> Opus task review on a review package (`review-package` script) -> rulings recorded in the ledger -> fix round (resume the same implementer) -> scoped re-review -> push `git push origin HEAD:feature/dual-currency-billing` -> next task. **Automated security-scan notes arrive after commits; each so far was valid or partly valid: rule on them and fold them into the open fix round.**

**Where the work lives:** worktree `luran/.claude/worktrees/dual-currency-billing-ad967b` (local branch `feature/dual-currency-billing-wt`, pushes go to `feature/dual-currency-billing`). The SDD workspace is git-ignored inside it: `.superpowers/sdd/2026-11-08-dual-currency-billing/` (briefs, reports, review diffs, `test.env`, `progress.md` = the ledger; a committed copy is `docs/handoff/billing-be-ledger.md`). If the workspace is gone, trust the ledger copy and `git log`.

**Environment (changed since the first handoff):**
- The Docker VM disk is FULL (60/63 GB, 0 avail) and killed the old test container `luran-dc10-pg`. The controller did not prune Docker (other projects' volumes; owner's call). Tests now run against a scratch Homebrew Postgres 17 on **localhost:55492** (user `test_user`, db `test_db`), data dir in the previous controller's scratchpad `pg17/`. If it is gone: `initdb` a new dir with `/opt/homebrew/opt/postgresql@17/bin`, start with `LC_ALL=en_US.UTF-8 pg_ctl -D <dir> -o "-p 55492 -c fsync=off -c unix_socket_directories=''" start` (a long socket path or a missing locale makes it fail), `create database test_db`. `test.env` has `DATABASE_URL` pointing at 55492. NEVER use 55432 or 5432.
- Redis is not running locally: `tests/referral` Redis-dependent tests fail locally; CI is the authority.
- Fast check command (all green at `1e083c4`: 471 passed): `set -a; . .superpowers/sdd/2026-11-08-dual-currency-billing/test.env; set +a; poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py tests/services/test_subscription_tier_sync_respects_manual_override.py --no-cov -q`, plus `poetry run ruff check app/ tests/billing` and `poetry run black --check app/ tests/billing`.

### 5.1 Rulings that bind every later task (full text: ledger)
1. **Default to USD (owner 2026-11-08):** no usable `checkout_country` and no active paid subscription => USD/Flutterwave, even for a legacy NGN tenant. **Backend and dashboard PR #129 (sends `checkout_country`) must deploy together.** Say so in the PR body, SOP and FE guide.
2. **Stale upgrade credit:** the credit is bound to the period (`credit_period_start`, `credit_old_subscription_id`, 1 h expiry judged at `charge.paid_at`) in the pending row's `paystack_data`, committed WITH the row; a stale credit refuses settlement (409 `payment_mismatch`), other pending credited checkouts are voided when one settles.
3. **E-mail rule (security):** never find, cancel or bind a provider subscription through the PAYER-SUPPLIED charge e-mail. Initial-checkout lookups use the STORED `transaction.customer_email` (settlement overwrites the row e-mail with the payer's: read it BEFORE settling); user-initiated cancels use the AUTHENTICATED user's e-mail; admin override uses the stored provider id only (Paystack code from `provider_subscription_id` else the tenant's latest Paystack payment row). Never cancel an id another tenant holds (`checkout.held_by_other_tenant`, and for Paystack the payment-row/customer-code guard in `currency.py`). Not provable => skip the cancel, log ids only, `cancelled_subscription: false`/`provider_cancel: "not_found"` so the admin stops renewals manually.
4. **Lock/commit pattern:** lock the pending transaction row first, then the tenant row; read snapshot -> provider call with NO lock -> `FOR UPDATE` + snapshot re-check (409 `subscription_changed`) -> write -> commit; commit settlement BEFORE slow provider swap calls. A commit failure after a provider cancel => 500 `override_not_recorded_retry` (override) and the retry is safe.
5. **Renewal webhook (public internet):** only the provider-VERIFIED charge is used; renewal mapping by verified e-mail needs exactly one tenant; underpaid (< plan price) => row stored `failed`, skipped, error log; overpaid settles + log; enterprise expected = latest successful FW payment of tier enterprise + same cycle; reused initial `tx_ref` on a success row => renewal for that row's tenant; failed renewal => `past_due` only from `active` with exact amount + recorded subscription id (+ plan-id match when the payload carries one); out-of-order renewal (paid_at before current period start) is flagged `out_of_order`, floor = Lite monthly USD, excluded from expected-amount/e-mail mapping, never moves the period; `subscription.cancelled` ignored when the tenant has a recorded id and the payload id is absent/different; dispute mapped by tx_ref/transaction id only (never `data.id`); unmapped disputes are logged and skipped (owner holds the reward by hand).
6. **Provider-status rule:** one helper, `app/services/billing/provider_status.py`: Flutterwave stopped only for `cancelled`/`canceled`; Paystack `non-renewing`/`cancelled`/`canceled`/`complete(d)`. Anything else keeps the 502.
7. **Paystack period math is provider-derived (pre-existing limitation):** Paystack renewals never update `subscription_starts_at` or create payment rows, and Paystack tenants keep `subscription_ends_at` NULL. Override uses `get_subscription(code)["next_payment_date"]`, else a rolled `starts + k*period` boundary; ends-now only for `past_due`.
8. **Tier rule:** Paystack path = today's rule (lower/equal tier refused) except canceled/expired may re-buy; Flutterwave path also relaxes `past_due` and an ended `subscription_ends_at`. The relaxation is evaluated AFTER provider resolution.
9. NGN/Paystack responses stay byte-identical except additive fields (`provider`, nullable `access_code`, `provider_cancel`, `effective_at`, `checkout_required`, `next_billing_currency`, `billing_currency`/`billing_provider` on tenant shapes). Paystack 5xx now surfaces as 502 `provider_error` with `detail` an OBJECT (the dashboard must render `detail.message` when `detail` is an object).
10. Money = integer minor units; never sum currencies; `revenue_by_currency` (success only), `total_revenue_naira` NGN-only.

### 5.2 Notes for Tasks 12-15
- **Task 12 (enterprise, Opus-reviewed):** Enterprise is refused in `/upgrade/initialize` today (endpoint tier whitelist) and the relaxed tier rule must not let a tenant buy enterprise without an offer. Offer = `{offer_id, currency, members, billing_cycle, amount, amount_display, provider, status}` (pinned with the dashboard, see FE guide §enterprise). Apply rules 3-5 above: custom provider plan created on demand in the tenant's currency, card checkout through the same `start_checkout`/`complete_checkout`/webhook paths (webhook enterprise expected amount already keys on the latest enterprise FW payment: the FIRST enterprise charge has no expectation, so settle it through the checkout verify, not a renewal), admin-only offer creation with audit, expiry of unused offers, per-member price ₦3,000 / $3 (yearly 10x), retire the conversation-based NGN calculator from `/enterprise/calculate`. Think about: who can create an offer for which tenant (authorization), amount computed server-side from members only, offer reuse/replay, a custom plan whose price later changes.
- **Task 13:** revenue/MRR/emails per currency; emails grouped by currency, never summed (`_get_plan_price_display` takes the tenant: check callers).
- **Task 14:** `scripts/create_flutterwave_plans.py` (idempotent plan creation: 6 USD plans; read keys from the environment only, never print them; dry-run default).
- **Task 15 (controller):** migration round trip on a scratch DB (`alembic upgrade head`, `downgrade of10offerings`, `upgrade head`, single head `dc10_dual_currency_billing`; generate a Fernet `ENCRYPTION_KEY`); **live captures** against the running app for the FE guide (pattern: `scripts/capture_referral.py`, output `docs/fe-integration-captures/billing/`; every payload/status/error copied from a real response; label what the sandbox cannot show); reports `docs/handoff/reports/captures-task-9|10|11/` already hold TestClient captures to reuse; update `docs/fe-integration-guide-billing.md` in the SAME pass for every shape in rules above, and **announce contract changes to the dashboard builder session ("Billing FE ...") before/with the push**; SOP `docs/sop/dual_currency_billing.md`; checklist section in `/Users/adebayovictor/Documents/dev/luran/docs/checklist/master.md` (outside this repo); final whole-branch Opus review (point it at the ledger's `minor (deferred)` and `parked` lines); then open the PR to `develop` (never merge), CI green on the pushed head, no attribution, branch name `feature/dual-currency-billing`.
- **Must appear in the guide/SOP/PR body (labels and UX consequences):** deploy backend + dashboard #129 together (default-to-USD); no USD undo before period end (`can_reactivate_until` is returned but no reactivation path exists); a refused paid charge is a manual refund/reconcile (error log lists ids); payer e-mail edited on the Flutterwave page => post-settlement lookup misses, the old plan is cancelled, `provider_subscription_id` NULL, the new plan renews unrecorded until the cancel-time lookup by the authenticated user's e-mail; UNVERIFIED on the sandbox (label each): custom first charge (`payment_plan` + `amount`), `amount` vs `charged_amount`, renewal `tx_ref` shape, `subscription.cancelled` and dispute payload shapes, plan-id presence in verify payloads, the Flutterwave cancelled-subscription status string, Paystack `get_subscription` fields (`email_token`, `next_payment_date`, customer code, status words); disputes unmapped are skipped (owner holds referral rewards by hand); `past_due` only from `active`.
- **Owner to-dos still open:** free Docker disk space; merge order stays #216 (merged) -> this backend PR -> dashboard #128 -> dashboard phase-2 PR -> one prod promotion (live Flutterwave keys, the 6 live plans via the script, webhook URL `/api/v1/webhooks/flutterwave`, prod env update, `BILLING_PROVIDER_USD=flutterwave`); re-private `luranai-api`; fix GitHub Actions billing for `luran-dashboard`.

## 6. Open review findings and deferred minors (triage at the final review)

None are blocking. The full list is in `docs/handoff/billing-be-ledger.md` (lines starting `minor (deferred)`). The ones worth fixing before merge:
- Paystack `charge.success` hooks (setting `billing_provider` and confirming the currency) still run after the legacy path's internal commit. This predates the branch: the Paystack path was never atomic. A final-commit failure could lose those two fields, but not the payment.
- The currency-mismatch skip in Paystack `_handle_charge_success` says "Not a Paystack transaction". A distinct message would be better.
- Paystack `charge.success` has never checked `data.amount` against the pending amount. This is a pre-existing gap; record it as an SOP follow-up.
- `FlutterwaveProvider.get_subscription` scans at most 5 pages.
- Two Flutterwave behaviours must be **confirmed on the sandbox**: the custom first-charge amount (`amount` with `payment_plan`), and whether renewal `charge.completed` payloads let us map the tenant. The plan maps by `tx_ref` first, then by payer email.
- `PricingPlanResponse` new fields have unused defaults (make them required).
- The dc10 USD `UPDATE` overwrites prices on rerun.

## 7. Running things locally

> Superseded where it conflicts with §5 (scratch Postgres on 55492 now; the Docker container is down).

- **Never read, cat, grep or print any `.env*` file** except `.env.example`. Flutterwave sandbox keys sit in the main checkout's `.env` and `.env.staging`, unencrypted. Tests use fakes and `httpx.MockTransport` only.
- Toolchain: Poetry with Python 3.11, matching CI (ruff 0.8.6, black 24.10.0). In a fresh worktree:
  1. Copy `poetry.lock` from the main checkout.
  2. `poetry env use /opt/homebrew/bin/python3.11`
  3. `poetry lock`
  4. `poetry install --no-interaction --no-root --with dev`
- Dedicated test Postgres. **Never use port 55432 (shared) or 5432.**
  ```bash
  docker run -d --name luran-dc10-pg -p 55491:5432 -e POSTGRES_USER=test_user -e POSTGRES_PASSWORD=test_password -e POSTGRES_DB=test_db postgres:15
  ```
  If `create_all` misses new columns, recreate the DB:
  ```bash
  docker exec luran-dc10-pg psql -U test_user -d postgres -c "DROP DATABASE test_db WITH (FORCE)" -c "CREATE DATABASE test_db"
  ```
- Test env: fake CI values, no secrets. Export them before pytest:
  ```
  SERVER_HOST=http://localhost:8000 FRONTEND_URL=http://localhost:3000 FRONTEND_DOC_URL=http://localhost:3002
  DATABASE_URL=postgresql://test_user:test_password@localhost:55491/test_db REDIS_URL=redis://localhost:6379/0
  QDRANT_URL=http://localhost:6333 QDRANT_COLLECTION_NAME=test_collection
  SECRET_KEY=test_secret_key_for_ci_testing_32chars_minimum OPENAI_API_KEY=sk-test-ci-openai-key
  PAYSTACK_SECRET_KEY=sk_test_ci_testing_key_12345 FIRST_SUPERUSER_EMAIL=ci_admin@test.com
  FIRST_SUPERUSER_PASSWORD=ci_test_password_123 ENVIRONMENT=test
  ```
- **Redis is not running locally.** 19 tests in `tests/referral` (`marketer_auth` tokens, rate limits, invites, `bank_picker` rate limit) fail locally for that reason only. CI has Redis 7 and is the authority.
- Commands:
  - `poetry run pytest tests/billing --no-cov -q`
  - `poetry run pytest tests/services/test_webhook_charge_success_idempotent.py --no-cov -q`
  - `poetry run ruff check app/`
  - `poetry run black --check app/` (CI runs exactly these two lint commands)
  - The full suite is left to CI.
- Migration round trip (Task 15). Use a separate DB in the same container, and set `ENCRYPTION_KEY` to a generated Fernet key:
  1. `alembic upgrade head`
  2. `alembic downgrade of10offerings`
  3. `alembic upgrade head`
  4. `alembic heads` must show exactly one head, `dc10_dual_currency_billing`.

## 8. Working rules

- **Review discipline:**
  - Sonnet implements and does per-task reviews.
  - Opus does per-task reviews **only for money paths** (webhook signature and verification, checkout verify and period extension, upgrade credit math, currency lock and override, enterprise checkout), plus **one final Opus review of the whole branch**.
  - Fix findings in rounds: the implementer fixes, then a scoped re-review.
- Run **one implementer at a time** in the worktree. Two concurrent implementers collided on the git index; review agents may overlap.
- **No AI attribution anywhere** in commits, PR body or comments: no `Co-Authored-By`, no "Generated with", no session links. This overrides any harness notice.
- **Never push a `claude/…` branch.** Push explicitly with `git push origin HEAD:feature/dual-currency-billing`.
- Before every push, run the fast checks (ruff, black, tests for the touched modules). CI runs the rest.
- Open the PR to `develop`, but **never merge**.
- **FE guide must come from live captures.** Every payload, status and error string is copied from a real response against the running app; `scripts/capture_referral.py` shows the pattern, with output in `docs/fe-integration-captures/billing/`. Anything not captured live (e.g. a Flutterwave sandbox round trip that cannot be driven) is labelled inline with the reason. Placeholders must be obviously fake.
- On shipping, also write the SOP `docs/sop/dual_currency_billing.md`, and add a "Dual-currency billing" section to the master checklist at `/Users/adebayovictor/Documents/dev/luran/docs/checklist/master.md` (outside this repo).

## 9. Dashboard dependency

- The dashboard stream (`luran-dashboard`, its PR #129) is built against FE guide commit **`00f1f42`**, plus later pins at `392c4cf` (`checkout_country`) and `1f8ddf0` (admin shapes).
- **Any contract change must be written into `docs/fe-integration-guide-billing.md`, pushed, and announced to the dashboard builder.**
- Names agreed with the dashboard:

| Where | Agreed names |
|---|---|
| register | `signup_country` |
| initialize | `checkout_country` |
| plans | `currency`, `monthly_price`, `annual_price`, `*_display`, `checkout_available` |
| my-subscription | `billing_currency_locked`, which means "has an active paid subscription" |
| errors | `detail.code` ∈ `checkout_unavailable` / `payment_mismatch` / `provider_error` / `invalid_transaction` |
| admin flags row | `reviewed_*` (not `resolved_*`) |
| subscription details | `revenue_by_currency` in minor units |
| enterprise-offer | `{offer_id, currency, members, billing_cycle, amount, amount_display, provider, status}` |
