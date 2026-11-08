# Handoff: dual-currency billing, backend (luran / `innocent98/luranai-api`)

> Start here: "Read `docs/handoff/billing-be-handoff.md` on branch `feature/dual-currency-billing` and continue."
> Written 2026-11-08 ~20:50 WAT by the backend builder session, paused at the owner's request (the build
> moves to another account). The file is self-contained; nothing else from the previous session is needed.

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
| 8 | Checkout initialize/verify via provider + USD upgrade credit | 🟡 **implemented, NOT yet reviewed**: needs an Opus task review (see §5) | `cc00835` |
| 9 | Flutterwave webhook `/api/v1/webhooks/flutterwave` | ⬜ not started |  |
| 10 | USD cancel + end-of-period downgrade | ⬜ not started |  |
| 11 | Admin currency override, review flags, admin billing fields (pinned shapes) | ⬜ not started |  |
| 12 | Enterprise by member count, on-demand custom plan, card checkout | ⬜ not started (plan rewritten for the owner decision) |  |
| 13 | Revenue / MRR / emails per currency | ⬜ not started |  |
| 14 | `scripts/create_flutterwave_plans.py` | ⬜ not started |  |
| 15 | Live captures, FE guide, SOP, checklist, final Opus review, PR | ⬜ not started |  |

Docs commits along the way: `64e1ff8` (plan), `219d6a3` (draft FE contract), `344034b` (spec §16), `00f1f42` (owner decisions in plan, spec and guide), `392c4cf` (`checkout_country` name), `1f8ddf0` (pinned admin shapes).

## 5. Task 8 resume point

**State:**
- Task 8 is fully implemented and committed in `cc00835`:
  - `app/services/billing/upgrade_credit.py`
  - `app/services/billing/checkout.py`
  - `/upgrade/initialize` and `/upgrade/verify`
  - the schema changes
  - every test named in the plan, plus the carried fixes below
- The implementer reported that `tests/billing` and the related webhook and route tests pass (148 + 7), and that ruff and black are clean.
- Its report, with four real TestClient request/response pairs for the FE guide, is `docs/handoff/reports/task-8-report.md`.

**Resume here:** run the **Opus task review of Task 8**:
- Diff: `git diff c134177 cc00835`.
- Brief: plan "Task 8" plus the rulings below.
- Report: the file above.
- Fix any findings in rounds, then go on to Task 9.

Implementer concerns the review must judge:
1. `complete_checkout` returns `CheckoutOutcome(transaction, charge)`, not a bare `PaymentTransaction`, because the Paystack response needs the live charge.
2. **Deviation from spec §16, for a ruling or a question to the owner.**
   - With no usable `checkout_country` and no active paid subscription, checkout falls back to the tenant's stored currency (NULL counts as NGN), not to USD.
   - The reason: today's dashboard doesn't send `checkout_country` yet, and legacy NGN tenants would otherwise flip to USD.
   - §16 says "unknown → USD".
   - Recommended: keep the fallback until the dashboard ships `checkout_country`, record it in the SOP and the FE guide, and confirm with the owner.
   - **OWNER RULING 2026-11-08 ~20:57 WAT: "Default to USD".** Change task 8 so that with no usable `checkout_country` and no active paid subscription, checkout goes to **USD/Flutterwave**, as spec §16 says. Remove the stored-currency fallback, update the tests, and record it in the SOP and the FE guide. Consequence to handle at release: tenants with no active paid subscription who check out from a dashboard that does not yet send `checkout_country` would get USD, so the backend and dashboard PR #129 (which sends `checkout_country`) must deploy together. Tenants with an active paid subscription are unaffected because of the soft lock. Note this in the PR body.
3. The upgrade credit is stored in the pending row's `paystack_data` JSON, and settlement copies it into the history metadata.
4. Settlement runs inside a SAVEPOINT, so a failure leaves the row pending.
5. Paystack errors from initialize/verify now surface as 502 `provider_error` instead of the raw HTTPException. This is a change to the NGN error shape; check it against the "byte-identical" rule.
6. **Automated security scan, for the Task 8 review: stale upgrade credit (medium).**
   - The credit is computed when checkout starts, and settlement checks only `charge.amount == transaction.amount`.
   - A tenant could open a credited USD checkout, let the old period roll over or start another checkout, then pay the old pending link and still get the credit.
   - Suggested fix: bind the credit to the period it was computed for (`subscription_starts_at` / `provider_subscription_id` stored with the pending row), and refuse or flag settlement if that period changed.
   - Also void other pending credited checkouts when one settles, and expire pending checkouts after a short window (for example 1 hour).

Task 8's carried minor fixes, each to be done with a test:
- `_DIGITS` in `providers/flutterwave.py` must be ASCII-only (`[0-9]{1,20}`).
- `normalize_country` must run the `isascii()` check before `upper()` (`"ß"` → None).
- Remove the leftover `print(` in `tests/billing/test_signup_currency.py`.

Controller rulings for Task 8 (already given to the implementer):
- NGN/Paystack responses stay byte-identical for legacy tenants, apart from the additive `provider` field and a nullable `access_code`.
- When `complete_checkout` (Flutterwave) calls settle:
  - a `ProviderError` rolls back and returns 502 `provider_error`, leaving the row pending;
  - any other exception rolls back, sets a fixed `error_message` in a fresh commit, and returns 500 with a generic message.
- A non-digit `transaction_id` returns 400 `{"code":"invalid_transaction","message":"Invalid transaction reference"}`.
- USD reference: `f"luran_usd_{tenant_id.hex[:8]}_{uuid4().hex[:12]}"`.

**Review:** when Task 8 is finished, it needs an **Opus** task review (money path), as do tasks 9, 11 and 12.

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
