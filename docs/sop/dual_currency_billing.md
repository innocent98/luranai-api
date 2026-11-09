# SOP: Dual-currency billing, backend (2026-11-08/09)

## What shipped

Luran now sells subscriptions in two currencies. **Nigerians pay naira on Paystack** (₦15,000 / ₦40,000 / ₦80,000, today's flow); **everyone else pays USD on Flutterwave** ($15 / $40 / $70 per month, yearly = 10 × monthly). **Enterprise** is per team member (₦3,000 or $3 per member per month, yearly = 10×), paid by card through a custom provider plan an admin creates on demand. The provider for each currency is configuration (`BILLING_PROVIDER_NGN`, `BILLING_PROVIDER_USD`); Paystack code is never removed.

| Item | Reference |
|---|---|
| PR (`feature/dual-currency-billing` to `develop`) | filled in when opened (see PR list); never merged by the builder, the owner merges |
| Spec (binding) | `docs/superpowers/specs/2026-11-08-dual-currency-billing-design.md` (sections 13-16) |
| Plan | `docs/superpowers/plans/2026-11-08-dual-currency-billing.md` |
| FE contract | `docs/fe-integration-guide-billing.md`; captures `docs/fe-integration-captures/billing/` (`scripts/capture_billing.py`) |
| Build ledger and per-task reports | `docs/handoff/billing-be-ledger.md`, `docs/handoff/reports/` |
| Paired dashboard PRs | `luran-dashboard` #128 (phase 1 pricing) and #129 (phase 2 billing UI) |

## Why

Paystack only charges naira cards well; customers abroad could not subscribe. The owner chose a second currency (USD) on a second provider (Flutterwave), decided by location only, and a per-member enterprise price with card payment.

## How (decisions and tradeoffs)

| Area | Decision | Why / tradeoff |
|---|---|---|
| **State** | On `tenants`: `billing_currency`, `billing_currency_locked_at`, `billing_provider`, `provider_subscription_id`. `payment_transactions` gains `provider` and `provider_transaction_id` (unique per provider). Money is integer minor units (kobo/cents) everywhere | one source of truth per tenant; never sum currencies |
| **Currency by location only (spec 16)** | Signup sets an initial currency from `signup_country` (NG gives NGN, else USD; display only). Checkout re-derives it from `checkout_country` (the dashboard forwards `x-vercel-ip-country`) unless the tenant has an active paid subscription (**soft lock**, `has_active_paid_subscription`) | no pricing switch, no self-switch endpoint |
| **Default to USD (owner)** | No usable `checkout_country` and no active paid subscription gives USD/Flutterwave, **even for a legacy NGN tenant** | **Backend and dashboard PR #129 (which sends `checkout_country`) must deploy together.** Deploying the backend alone sends every legacy NGN tenant that lapses to USD |
| **Abuse guard** | Paystack international cards are off. The first **naira** charge from a non-NG card is recorded and flagged for admin review (`billing_review_flags`), never cancelled. Country inputs are hints; spoofing them is harmless because of that card rule | the automated scans raised "client-controlled country" and it was acknowledged as a design call |
| **Provider layer** | `BillingProvider` interface, `PaystackProvider` (wraps the existing service, which is untouched) and `FlutterwaveProvider` (httpx), chosen by `provider_for_currency` | additive; the Paystack webhook route and its handlers keep working |
| **Settlement** | One settlement core (`app/services/billing/settlement.py`) used by redirect verify and the Flutterwave webhook: atomic, replay-safe, provider/currency/amount guarded | webhook replay, redirect-vs-webhook races and tampered redirects must extend a period once |
| **Soft lock at settlement** | The currency lock is enforced when a charge settles, not only at initialize: a paid charge in the other currency while the tenant has an active paid plan is refused (Flutterwave: the NEW subscription is cancelled, guarded; Paystack: row failed) and a review flag is written | an abandoned USD link paid later must not flip the tenant's provider while the other provider's subscription stays live (silent double billing). Enterprise offer rows are exempt |
| **Failed redirect does not close a checkout** | A failed or foreign-reference redirect verify returns an error but leaves the pending row payable; only a reference-matching success with a wrong amount/currency/offer/credit closes it. A paid charge that reaches a closed row raises a review flag | a declined card then a paid retry under the same `tx_ref` must still settle |
| **One subscription per tenant** | When a new Flutterwave checkout settles, the tenant's previously recorded subscription id is cancelled (stored id only, never another tenant's); failure writes a flag | a late payer with a live provider plan could otherwise hold two |
| **Paystack settlement clears `subscription_ends_at`** | The Paystack `charge.success` hook sets it to NULL (Paystack tenants keep it NULL by design) | an ex-USD, cancelled or overridden tenant re-subscribing in naira was flipped to `canceled`/402 on the next request after paying |
| **USD plan changes** | Upgrade is immediate: a new checkout whose first charge credits the unused part of the old plan (minimum $1.00); the old Flutterwave subscription is cancelled after the new one verifies. Downgrade happens at the end of the period: renewals cancelled now, the tenant checks out on the smaller plan when the period ends. No refunds. NGN keeps today's behaviour | Flutterwave cannot change a plan in place |
| **Stale upgrade credit** | The credit is bound to the period (`credit_period_start`, `credit_old_subscription_id`, 1 h expiry judged at `charge.paid_at`) in the pending row; a stale credit refuses settlement (409 `payment_mismatch`) | a slow payer after the period changed is refused (manual refund) |
| **E-mail rule (security)** | Never find, cancel or bind a provider subscription through the PAYER-supplied e-mail. Initial-checkout lookups use the stored `customer_email`, user cancels use the authenticated user's e-mail, admin override uses the stored provider id; never an id another tenant holds. Not provable means skip, log ids only, tell the admin to stop renewals by hand | the payer types the e-mail on the provider's page |
| **Renewal webhook** | Only the provider-VERIFIED charge is used; mapping by verified e-mail needs exactly one tenant; underpaid renewals are stored `failed` and skipped; out-of-order renewals are flagged and never move the period; `past_due` only from `active` with exact amount and a recorded subscription id; unmapped disputes are logged and skipped | the endpoint is public |
| **Admin override** | Platform admins can switch a tenant's currency with audit; a subscription live in the other currency is cancelled at the end of the period (provider-derived for Paystack) | spec 13 |
| **Enterprise (spec 16)** | Admin creates an offer (`enterprise_offers`): members and cycle give the amount server-side; a provider plan is created on demand in the tenant's currency; the tenant checks out `tier: "enterprise"` through the normal endpoints. One open offer per tenant, expires after 14 days, pays once; settlement checks status, expiry at `paid_at`, tenant, amount and currency in EVERY path, including the Paystack webhook | per-member price, card payment, no invoices |
| **Referral reward** | Same ₦5,000 payout, also triggered from Flutterwave `charge.completed`, voided by a Flutterwave dispute | spec 13 |
| **Reporting** | Revenue, forecast, MRR (`mrr_by_currency`, integer minor units), `available_currencies` and billing e-mails are per currency; e-mail amounts go through `format_money` (this also fixes kobo printed as naira) | never sum currencies |

## What's involved

| Path | Change |
|---|---|
| `alembic/versions/dc10_dual_currency_billing.py` | migration (down_revision `of10offerings`): USD plan prices, tenant currency/provider, payment provider columns, `billing_review_flags`, `enterprise_offers`; reversible, guarded |
| `app/services/billing/` | `money.py`, `currency.py` (lock, override, Paystack cancel helpers), `registry.py`, `providers/{base,paystack,flutterwave}.py`, `settlement.py`, `checkout.py`, `upgrade_credit.py`, `flutterwave_webhooks.py`, `provider_status.py`, `enterprise.py`, `reporting.py` |
| `app/api/v1/endpoints/` | `subscription.py` (plans, my-subscription, initialize/verify, cancel, downgrade), `webhooks.py` (`POST /api/v1/webhooks/flutterwave`; the Paystack route gained one `run_deferred()` line), `platform/subscriptions.py` (override, flags, enterprise offers), `platform/pricing.py` (enterprise quote), `platform/financials.py` (`currency` param) |
| `app/services/webhook_handler_service.py` | additive Paystack hooks (provider guard, first-naira flag, enterprise offer check, `subscription.create` handling) |
| `app/services/account_purge_service.py` | the 30-day account purge now also deletes the tenant's `billing_review_flags` and `enterprise_offers`; the purge completeness guard test (`tests/services/test_account_purge_service.py`) seeds both. Found by the full-tree run, not by the fast set |
| `scripts/create_flutterwave_plans.py` | creates the six USD plans (dry-run by default) |
| Config | `BILLING_PROVIDER_NGN` (default `paystack`), `BILLING_PROVIDER_USD` (unset disables USD checkout: 503 `checkout_unavailable`), `FLUTTERWAVE_*` (all optional), six `FLUTTERWAVE_PLAN_*` ids |

## Verification

| Check | Result |
|---|---|
| Task-by-task review | every money task was reviewed by an Opus reviewer (tasks 4, 7-12, three fix waves, plus two parallel final whole-branch Opus reviews and a scoped re-review of their fixes), the rest by Sonnet; each review round and ruling is in the ledger |
| Tests | fast set (`tests/billing`, the legacy subscription/webhook tests, the migration test) green at the pushed head: see the PR for the CI run; the full suite runs on CI only |
| Migration | `alembic upgrade head` from empty, `downgrade of10offerings`, `upgrade head`; single head `dc10_dual_currency_billing` (scratch Postgres, 2026-11-09) |
| FE guide | captured over HTTP against a locally running app with fake provider servers; the verification table in the guide lists what was and was not exercised |
| **Owner-observed on staging (2026-11-09, no payload captures)** | USD Lite checkout from outside Nigeria worked (checkout, active subscription, e-mail); USD Lite to Professional upgrade charged $25 (= $40 minus the $15 credit); NGN Lite to Professional on Paystack worked. See the guide's section 9 for what this does and does not prove |
| **Not exercised on a real provider** | Flutterwave renewal, USD cancel, USD downgrade at period end, disputes, custom Enterprise first charge, and the guide's 'unverified on a real sandbox' list. When run, save the bodies and correct the guide |

## Operate / roll back

**Release order (owner):** merge #216 (merged) then this backend PR, then dashboard #128, then the dashboard phase-2 PR, then ONE prod promotion. **Backend and dashboard #129 deploy together.**

Prod promotion checklist (owner):
1. Live Flutterwave keys and webhook hash in the encrypted prod env; webhook URL `/api/v1/webhooks/flutterwave` (header `verif-hash`).
2. Create the six live plans: `poetry run python scripts/create_flutterwave_plans.py` (dry run), review, then `--apply`; put the printed `FLUTTERWAVE_PLAN_*=id` lines into the prod env. Check the first dry run lists any existing plans (field names unverified; the safe failure is "would create").
3. `BILLING_PROVIDER_USD=flutterwave` (until then USD checkout answers 503 and the pricing page still works).
4. Run the migration (additive; the USD price `UPDATE` in `dc10` overwrites USD prices on a rerun).
5. Smoke on staging with the Flutterwave sandbox first: custom first charge, renewal, cancel, dispute payloads (see the guide's unverified list).

**Roll back:** set `BILLING_PROVIDER_USD` back to unset (USD checkout off, NGN unaffected). The migration is reversible (`alembic downgrade of10offerings`) but drops the USD columns and enterprise offers; do that only if no USD payment exists.

**Manual operations that remain:**
- **Refunds** are manual in the provider dashboards (a refused paid charge writes an error log with ids and, for enterprise, a review flag).
- **No USD undo before the period ends:** `can_reactivate_until` is returned but there is no reactivation path.
- **Disputes unmapped** to a payment are logged and skipped; the owner holds referral rewards by hand.
- **Payer e-mail edited on the Flutterwave page:** the post-settlement lookup misses, the old plan is cancelled, `provider_subscription_id` stays NULL and the new plan renews unrecorded until the cancel-time lookup by the authenticated user's e-mail.
- **Admin override** with an unprovable subscription id cancels nothing and reports `cancelled_subscription: false`: stop renewals in the provider dashboard.

## Follow-ups

- Paystack `charge.success` has never checked `data.amount` against the pending amount for ordinary tiers (pre-existing); enterprise offer rows are checked.
- **Paystack period math is provider-derived (pre-existing):** Paystack renewals never update `subscription_starts_at` or create payment rows, and Paystack tenants keep `subscription_ends_at` NULL.
- **Annual NGN enterprise caps at 666 members** (and USD annual at 666,666) because `payment_transactions.amount` is a 32-bit integer; widen the column to lift it.
- **Seats are not tied to the offer:** `max_team_members` is not set from `offer.members` (the enterprise plan is unlimited). Owner decision.
- Enterprise tenants add 0 to MRR and the forecast (their plan row is priced 0/0); per-member MRR needs a rule.
- Legacy `mrr`/`arr`/`revenue_by_tier` and the dashboard summary are NGN-only now.
- Reports compare `created_at` with a naive `utcnow()` (pre-existing): confirm the prod DB timezone is UTC.
- A previous Paystack subscription whose code was never recorded keeps charging after an NGN enterprise purchase (unflagged); a crash between the enterprise settlement commit and the previous-subscription cancel is not retried.
- **Pre-existing, owner decision:** the NGN end-of-period cancel computes `ends_at` from a `starts_at` that Paystack renewals never move, so a long-standing NGN tenant can be locked out right after cancelling. Same root as the period-math limitation above.
- **`my-subscription` cannot show a scheduled USD cancel or downgrade:** status stays `active` and only `subscription_ends_at` moves (to `next_billing_date`). A `cancel_at_period_end` field and a scheduled target tier would fix it (additive; needs an FE + owner decision). The guide tells the FE to infer it.
- **Pre-prod sandbox/staging checks (not code):** the Paystack `get_subscription` answer must carry `customer.customer_code` (the fail-closed previous-subscription cancel refuses otherwise and writes a flag); the Paystack disable answer is documented as having no `data` (handled); the Flutterwave custom first charge, `amount` vs `charged_amount`, renewal `tx_ref` shape, `subscription.cancelled` and dispute payloads, list-plans field names.
- **A USD tenant inside the 3-day grace can settle a naira charge while its Flutterwave subscription is still retrying:** Paystack settlement never cancels a recorded Flutterwave id, so two subscriptions can run (the Flutterwave side cancels the old id at settlement; the Paystack side does not). Owner decision.
- **A credit-superseded checkout row that is paid later** (needs two credited checkouts, both paid): the redirect verify answers 409 with no log, no flag and no cancel; the webhook backstop flags `paid_charge_on_closed_checkout` but does not cancel the second recurring subscription. An operator must cancel it by hand until that branch routes through the refusal path.
- A verify with a transaction id the provider does not know answers 502 "retry" rather than 400 `invalid_transaction` (accepted).
- An admin replacing an enterprise offer while the customer is paying it voids it: the paid charge is then refused and refunded by hand (documented in the guide; no guard).
- `billing_currency_locked` is false for a paid Enterprise tenant and stays true after an override (documented traps).
- Legacy `/platform/pricing/enterprise/tiers` and `/compare` still serve the old per-conversation schedule; they are not used by the new dashboard (documented in the guide).
- Two Flutterwave behaviours need sandbox confirmation before live: the custom first-charge amount (`payment_plan` + `amount`) and whether renewal `charge.completed` payloads map to the tenant (the plan maps by `tx_ref`, then by payer e-mail).
- Other deferred minors from the reviews are listed in `docs/handoff/billing-be-ledger.md` (lines starting `minor (deferred)`).
