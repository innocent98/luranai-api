# Task 13 report: revenue, MRR and billing e-mails per currency

Status: DONE_WITH_CONCERNS (concerns below are notes, none blocking).
Commit: see the final line of this file (filled after the commit).

## What changed

| File | Change |
|---|---|
| `app/services/billing/reporting.py` (new) | `tenant_in_currency(currency)` (SQL twin of `tenant_currency`: NULL/unknown = NGN), `success_payments_in(currency)`, `available_currencies(db)` (distinct success-payment currencies, fixed order NGN, USD), `tenant_row_currency(raw)` |
| `app/services/financial_reporting_service.py` | `currency` param on `get_revenue_breakdown`, `get_payment_analytics`, `get_subscription_forecast`, `get_financial_summary`; payments filtered by `PaymentTransaction.currency`; forecast tenants and both conversion-growth counts filtered by tenant currency, priced with `plan_price_minor(plan, currency, cycle)`; response `currency` echoes the param; `available_currencies` added (also top-level `currency` + `available_currencies` on the summary) |
| `app/api/v1/endpoints/platform/financials.py` | `currency: Currency = Query("NGN")` (the `Literal["NGN","USD"]` alias) on the four endpoints; bad value => 422 |
| `app/services/platform_analytics_service.py` | `get_revenue_metrics`: legacy `mrr`/`arr`/`mrr_growth_rate`/`revenue_by_tier`/`currency:"NGN"` now computed over NGN tenants only (legacy NULL included), plus additive `mrr_by_currency` (`{"NGN": int, "USD": int}`, both keys always, integer minor units, annual = `price*count // 12`) |
| `app/services/email_notification_service.py` | amounts via `format_money` through `_format_payment_amount(payment)`; `_get_plan_price_display(tenant, tier)` and `_get_plan_renewal_amount_display(tenant, tier, billing_cycle)` use `tenant_currency` + `plan_price_minor`; both callers updated |
| `app/templates/emails/subscription_confirmed.html`, `payment_failed.html` | `{{ currency }} {{ amount }}` -> `{{ amount }}` |
| `tests/billing/test_revenue_by_currency.py`, `tests/billing/test_email_amounts.py` (new) | 38 tests |

## Notes on the brief

- Route names: the brief lists `/subscription-forecast` and `/financial-summary`; the real routes are `/forecast` and `/summary` (unchanged, per ruling 1). The four endpoints are `revenue-breakdown`, `payment-analytics`, `forecast`, `summary` under `/api/v1/platform/financials`.
- Units: financial figures stay major-unit floats in the requested currency (naira / dollars), matching the pinned `docs/fe-integration-guide-billing.md` line about the financials endpoints. Only `mrr_by_currency` is integer minor units.
- Enterprise in forecast/MRR (ruling 3): today's code prices enterprise from the plan row (0 / 0), so enterprise tenants contribute 0 to MRR and forecast. I matched that and did not invent a latest-payment rule. Enterprise payments are in revenue/analytics in their own currency (tested). This means enterprise MRR is still not counted in either currency; flag for the lead if the owner wants it.
- Callers of the two display helpers: only `email_notification_service.py` (trial reminder, renewal reminder). No other service, test or script used them.
- Other e-mail templates with a naira symbol (`referral_payout.html`, `referral_conversion.html`) are the NGN referral reward (unchanged by the plan); no other template had a currency prefix.
- Legacy NULL-currency tenant renders `₦15,000` (byte-identical to before); `grep currency app/templates` is now empty.

## TDD evidence

RED (tests first, before any app change): `36 failed, 2 passed` for the two files. Causes were the expected ones: `'NGN' == 'USD'` echo, `200 == 422` for the bad currency, `KeyError: 'mrr_by_currency'`, `TypeError ... takes 2 positional arguments but 3 were given` for the display helpers, `$` not in the rendered e-mail.
GREEN after implementing: `38 passed`.

One test-harness note: the scratch Postgres runs in `Africa/Lagos` while the reports compare `created_at` with a naive `datetime.utcnow()`, so a payment created "now" fell outside the window. The tests insert payments one day back (`created_at` explicit). This is a pre-existing property of the reports, not changed here.

## Commands and counts (all from the worktree, `test.env` sourced)

| Command | Result |
|---|---|
| `poetry run pytest tests/billing/test_revenue_by_currency.py tests/billing/test_email_amounts.py --no-cov -q` | 38 passed |
| `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py tests/services/test_subscription_tier_sync_respects_manual_override.py --no-cov -q` | 700 passed |
| `poetry run pytest tests -q --no-cov --ignore=tests/referral -k "financial or email_notification or analytics or email_amounts or revenue"` | 85 passed, 7 skipped, 5321 deselected |
| `poetry run ruff check app/ tests/billing` | All checks passed |
| `poetry run black --check app/ tests/billing` | 384 files unchanged (after one `black` pass on my 3 files) |

## Test list (what each proves)

Revenue/analytics (`test_revenue_by_currency.py`): default = NGN with 15000.0 and `available_currencies == ["NGN","USD"]`; `?currency=NGN` has the identical key set as the default; `?currency=USD` = 15.0 only; failed/pending payments excluded; enterprise success payment counted in its own currency only; empty USD = 0.0 not an error; `available_currencies` NGN before USD regardless of insert order and success-only; invalid values (`EUR`, `usd`, empty) => 422 on all four endpoints; payment analytics counts only that currency's attempts and failures; forecast uses the USD price column for USD tenants only, legacy NULL counted as NGN, enterprise adds 0, growth counts filtered per currency; summary carries the currency through every section; `mrr_by_currency` both keys, integer minor units (`{"NGN": 1500000, "USD": 5250}` with annual 15000/12 = 1250), NGN legacy fields exclude USD tenants, analytics endpoint exposes it.

E-mails (`test_email_amounts.py`): USD 1500 confirmation contains `$15`, no `₦`, no `USD $15`; NGN 1_500_000 contains `₦15,000` and not `1,500,000`; `$75.50` keeps cents; payment-failed USD/NGN likewise; templates no longer contain `{{ currency }}`; plan-price display legacy NULL => `₦15,000`/`₦40,000`, USD => `$15`/`$40`, unknown plan => `N/A`; renewal display monthly/annual/None cycle in both currencies, free tier => `Contact Sales`; trial and renewal reminders render dollars for a USD tenant and naira for a legacy tenant.

## Real TestClient captures (Postgres scratch DB; ids are throwaway test rows, treat as placeholders; long arrays trimmed)

Captured through the tests' `CAPTURE_DIR` hook (`_capture`), super-admin bearer token, no query other than `currency`.

### GET /api/v1/platform/financials/revenue-breakdown?currency=NGN  -> 200
```json
{"period":{"start":"2026-10-09T23:40:58.721234","end":"2026-11-08T23:40:58.721234","days":30},
 "total_revenue":15000.0,"total_payments":1,"average_revenue_per_payment":15000.0,
 "revenue_by_tier":{"professional":15000.0},"payment_counts_by_tier":{"professional":1},
 "revenue_by_billing_cycle":{"monthly":15000.0,"annual":0.0},"payment_counts_by_cycle":{"monthly":1},
 "daily_revenue":"<trimmed: 31 daily keys>","currency":"NGN","available_currencies":["NGN","USD"]}
```

### GET /api/v1/platform/financials/revenue-breakdown?currency=USD  -> 200
```json
{"period":{"start":"2026-10-09T23:40:58.980882","end":"2026-11-08T23:40:58.980882","days":30},
 "total_revenue":15.0,"total_payments":1,"average_revenue_per_payment":15.0,
 "revenue_by_tier":{"professional":15.0},"payment_counts_by_tier":{"professional":1},
 "revenue_by_billing_cycle":{"monthly":15.0,"annual":0.0},"payment_counts_by_cycle":{"monthly":1},
 "daily_revenue":"<trimmed: 31 daily keys>","currency":"USD","available_currencies":["NGN","USD"]}
```

### GET /api/v1/platform/financials/summary?currency=USD  -> 200
(fixture: one NGN 1_500_000 payment, one USD 1500 payment, two active USD professional monthly tenants; `refunds` has no currency by design)
```json
{"revenue":{"total_revenue":15.0,"total_payments":1,"average_revenue_per_payment":15.0,
  "revenue_by_tier":{"professional":15.0},"revenue_by_billing_cycle":{"monthly":15.0,"annual":0.0},
  "daily_revenue":"<trimmed>","currency":"USD","available_currencies":["NGN","USD"],"period":{"days":30}},
 "payments":{"period_days":30,"total_attempts":1,"status_counts":{"success":1,"failed":0,"pending":0},
  "success_rate":100.0,"successful_revenue":15.0,"potential_lost_revenue":0.0,
  "payment_methods":{"unknown":{"count":1.0,"success":1.0,"failed":0.0,"success_rate":100.0}},
  "recent_failures":[],"currency":"USD","available_currencies":["NGN","USD"]},
 "forecast":{"current_mrr":80.0,"current_arr":960.0,"monthly_growth_rate":0.0,"forecast_months":6,
  "forecast":[{"month":1,"date":"2026-12","projected_mrr":80.0,"projected_arr":960.0},"<trimmed>"],
  "total_projected_revenue":480.0,"currency":"USD","available_currencies":["NGN","USD"],
  "disclaimer":"Limited historical conversion data; growth assumed at 0% for this forecast window."},
 "refunds":{"total_refunds":0,"refunds_by_tier":{},"refunds_by_reason":{},"recent_refunds":[]},
 "currency":"USD","available_currencies":["NGN","USD"],"generated_at":"2026-11-08T23:41:03.865034"}
```

### GET /api/v1/platform/financials/forecast?currency=USD  -> 200
(fixture: one USD professional monthly tenant 4000 cents, one USD lite annual 15000/12, one NGN tenant that must not count; no payments so `available_currencies` is empty)
```json
{"current_mrr":52.5,"current_arr":630.0,"monthly_growth_rate":0.0,"forecast_months":6,
 "forecast":[{"month":1,"date":"2026-12","projected_mrr":52.5,"projected_arr":630.0},
             {"month":2,"date":"2027-01","projected_mrr":52.5,"projected_arr":630.0},"<trimmed>"],
 "total_projected_revenue":315.0,"currency":"USD","available_currencies":[],
 "disclaimer":"Limited historical conversion data; growth assumed at 0% for this forecast window."}
```

### GET /api/v1/platform/financials/payment-analytics?currency=USD  -> 200
```json
{"period_days":30,"total_attempts":2,"status_counts":{"success":1,"failed":1,"pending":0},
 "success_rate":50.0,"successful_revenue":15.0,"potential_lost_revenue":40.0,
 "payment_methods":{"unknown":{"count":1.0,"success":1.0,"failed":0.0,"success_rate":100.0},
                    "card":{"count":1.0,"success":0.0,"failed":1.0,"success_rate":0.0}},
 "recent_failures":[{"payment_reference":"ref_beac5bce3f19","amount":40.0,
   "tenant_id":"41d0885b-df96-4693-a51b-7d3e46a0df90","created_at":"2026-11-08T00:41:01.594084+01:00"}],
 "currency":"USD","available_currencies":["NGN","USD"]}
```
(`tenant_id` and `payment_reference` above are throwaway test-DB values, placeholders.)

### Invalid currency  -> 422 on all four endpoints (`EUR`, `usd`, empty); not captured as a body (FastAPI's standard validation error).

### Rendered e-mail amount text (credential-value boxes of the real rendered HTML)
- Confirmation, USD payment of 1500 cents: `Professional | $15 | Monthly | December 08, 2026 | ref_7c66d3ba464c`
- Payment failed, USD payment of 4000 cents: `Professional | $40 | November 09, 2026 at 12:41 AM | Payment declined by your bank | November 15, 2026`
- Confirmation, NGN 1_500_000 kobo renders `₦15,000` (asserted in `test_confirmation_ngn_kobo_renders_naira_not_kobo`).

## Concerns (non-blocking)

1. Enterprise tenants still add 0 to MRR/forecast in both currencies (matches today's behaviour; plan row is 0/0). Revenue totals do include enterprise payments.
2. The reports compare `created_at` to a naive `datetime.utcnow()`; on a non-UTC DB session timezone (the scratch DB is Africa/Lagos) payments made in the last hour are missed. Pre-existing, not touched; prod DB timezone should be UTC.
3. `get_payment_analytics` still counts every status per currency (as before); only `successful_revenue` is success-only.
4. SOP, master checklist and FE guide updates were not part of this task's brief; the FE guide already pins the financials units and `currency` echo. `mrr_by_currency` and `available_currencies` are new fields it does not list yet.

Commit: d3c2cb4 feat(billing): revenue, MRR and billing emails per currency
