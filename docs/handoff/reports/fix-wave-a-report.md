# Fix wave A report (billing backend)

Status: DONE_WITH_CONCERNS. Nothing pushed; no attribution in any commit message (checked).

## Commits (on top of c5edf80)
| Group | SHA | Files |
|---|---|---|
| 1 previous-Paystack-subscription cancel fails closed | 9ddffb3 | `app/services/billing/currency.py`, `app/services/webhook_handler_service.py`, `tests/billing/test_enterprise.py` |
| 2 Task 12 hygiene | cecdc2d | `app/services/billing/checkout.py`, `docs/fe-integration-guide-billing.md` |
| 3 Task 13 minors | cd379b3 | `app/services/billing/reporting.py`, `app/services/financial_reporting_service.py`, `tests/billing/test_revenue_by_currency.py` |
| 4 Task 14 hardening | 47607ed | `scripts/create_flutterwave_plans.py`, `app/services/billing/providers/flutterwave.py`, `tests/billing/test_create_flutterwave_plans.py` |

## Group 1
- `_stored_subscription_code(provider="paystack")`: tenant `provider_subscription_id` and payment-row codes count only if they fullmatch `SUB_[A-Za-z0-9]+` (module regex `_PAYSTACK_SUBSCRIPTION_CODE`). A non-matching tenant value is ignored and falls through to payment rows (first matching row, newest first), else `not_found`. Flutterwave path unchanged.
- `_cancel_at_provider`: Paystack code format re-checked before any call (ProviderError). New `require_customer` (default False): refuses before any provider call when our row has no customer code, and after `get_subscription` when the response has no customer or a different one. `forbidden_plan` now refuses unless the response plan code is present and different. Only `cancel_previous_paystack_subscription` passes `require_customer=True`; the Task 11 override keeps the lenient rule (its tests pass unchanged). The failure log prints `?` instead of a malformed Paystack code (log-injection guard).
- m3: `WebhookHandlerService` tracks `upgraded` (set right after `upgrade_subscription` returns). Offer-backed + upgraded => deferred cancel as before. Offer-backed + not upgraded => no cancel queued; a `enterprise_previous_subscription_not_cancelled` flag is written (payment id, ids-only log), guarded so it never turns the paid webhook into a 5xx.
- Existing tests adjusted (they encoded the lenient rule): the default `get_subscription` double now returns `customer: CUS_old`; `test_stored_provider_subscription_id_wins_over_payment_rows` gets our own row for `SUB_stored` carrying the customer; the misattached-plan and no-token tests got a customer so they still test their own refusal reason.
- Tests added (all `tests/billing/test_enterprise.py`; 15 failed before the change, the different-customer one already passed and pins behaviour): `test_a_stale_flutterwave_id_on_the_tenant_is_never_sent_to_paystack`, `test_a_stale_flutterwave_id_without_a_payment_row_code_is_not_found`, `test_a_malformed_paystack_code_is_ignored_wherever_it_is_stored[7 values]`, `test_a_malformed_code_is_refused_before_any_paystack_call`, `test_a_payment_row_with_a_bad_code_falls_back_to_an_older_good_one`, `test_our_own_row_without_a_customer_code_is_refused_and_flagged`, `test_a_provider_response_without_a_customer_is_refused_and_flagged`, `test_a_provider_response_with_a_different_customer_is_refused_and_flagged`, `test_a_provider_response_without_a_plan_code_is_refused_when_a_plan_is_forbidden`, `test_an_upgrade_that_raised_queues_no_cancel_and_writes_the_flag`. Happy path (`..._cancels_the_previous_paystack_subscription_once`) still green.

## Group 2
- m6: `from app.services.billing import enterprise, registry, settlement` (duplicate import removed; ruff/isort clean).
- m7: FE guide 8.5 new paragraph: after a Paystack enterprise verify says success, `my-subscription.subscription_tier == "enterprise"` (and `enterprise_offer == null`) is the authority; confirming state, suggested 3 s poll up to ~30 s (my suggestion, not a captured behaviour); labelled inferred from the code path, not live-exercised.

## Group 3
- m1: new `payment_in_currency(currency)` = `upper(trim(payment_transactions.currency)) == currency`, used by `success_payments_in` (revenue breakdown, forecast paths) and both payment-analytics queries.
- NOTE: `payment_transactions.currency` is `VARCHAR(3)`, so a padded `" USD"` cannot be stored; the brief's "padded rows" case is impossible and the test covers lowercase/mixed case (`usd`, `Usd`, `uSD`, and the NGN equivalents). The trim is kept for parity with `available_currencies`.
- Tests: `test_currency_filters_match_the_available_currencies_normalisation[3 spellings]` (failed first), `test_usd_annual_mrr_for_three_tenants_is_the_group_total_over_twelve` (3 x USD lite annual => 3750), `test_annual_mrr_rounding_keeps_the_remainder_out_and_stays_an_integer` (plan prices set to 15001 cents / 1_000_001 kobo inside the rolled-back test transaction: 3 tenants => USD 3750, NGN 250_000, i.e. sum then floor once), `test_a_single_annual_tenant_whose_price_does_not_divide_by_twelve_floors` (83_333). The rounding tests passed immediately (they pin existing behaviour; m2 was a missing test, not a bug). The brief's own example (45000 // 12 = 3750) has no remainder, hence the extra remainder cases.

## Group 4
- m1: `ensure_plans(..., on_resolved=callback)`; `main` passes a printer that does `print("KEY=id", flush=True)` the moment a plan is created or reused (stdout still only KEY=id lines). Failure message: "Plans created earlier in this run may already exist at Flutterwave (their KEY=id lines are above): check the Flutterwave dashboard, or run the dry run, before applying again" (exit 2, no provider body/key).
- m2: `ensure_plans(provider, *, apply: bool)` keyword-only, no default; `main` passes it. Existing tests updated to `apply=True`.
- m3: `FlutterwaveProvider.list_plans` raises `ProviderError` when a non-empty page has no readable integer `meta.page_info.total_pages` (string, None, bool, missing meta, missing page_info). An EMPTY page without meta still ends the loop. `tests/billing/test_flutterwave_provider.py` unchanged (its fixture already supplies `total_pages`).
- m5/m6: tests for main with page cap (exit 2, no `FLUTTERWAVE_PLAN_` in stdout, no key anywhere), mixed apply via main (2 reused, 4 created => six lines in settings order, exactly 4 POSTs), `_run` lost its `monkeypatch` argument, a matching plan without an `id` (and None, "", "abc", True, "12 3") => ProviderError / exit 2 with "no usable id", nothing created (no duplicate over an existing plan).
- Tests added: `test_ensure_plans_requires_an_explicit_apply_choice`, `test_partial_failure_prints_every_created_id_before_failing`, `test_reused_plans_are_printed_as_they_are_resolved_even_if_a_later_one_fails`, `test_each_key_line_is_flushed_to_stdout_immediately`, `test_main_page_cap_exits_2_with_no_key_in_the_output`, `test_main_mixed_apply_reuses_two_and_creates_four`, `test_a_matching_plan_without_an_id_is_a_clear_exit_not_a_keyerror`, `test_a_matching_plan_with_an_unusable_id_raises_provider_error[5]`, `test_list_plans_with_a_non_empty_page_and_no_total_pages_is_loud[4]`, `test_list_plans_empty_page_without_meta_is_just_an_empty_list`, `test_a_missing_total_pages_blocks_the_script_before_any_create`.

## Verification (final head 47607ed)
- `set -a; . .superpowers/sdd/2026-11-08-dual-currency-billing/test.env; set +a` (scratch Postgres 55492)
- `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py tests/services/test_subscription_tier_sync_respects_manual_override.py tests/migrations/test_dc10_dual_currency_billing.py --no-cov -q` -> **761 passed** (was 732 after group 1; baseline before the wave 669 + other files differ in scope).
- `poetry run ruff check app/ tests/billing scripts/create_flutterwave_plans.py` -> All checks passed. `poetry run black --check ...` -> 386 files unchanged.
- Each group was run failing first (G1 15 failed; G3 3 failed; G4 14 failed).

## Concerns / follow-ups
1. Paystack `get_subscription` customer field shape is still unverified on the live sandbox: with fail-closed, if the real response nests or omits `customer.customer_code`, EVERY previous-subscription cancel will refuse and flag (safe, but manual). Worth one live sandbox check before the prod promotion.
2. A tenant whose stored/row code is malformed or non-`SUB_` now yields `not_found` (no flag), same as a first purchase; the old subscription (if any) stays unflagged. Same weakness the Task 12 report already listed for "no code recorded".
3. Group 1 also tightens the override's code lookup (shared `_stored_subscription_code`): a stale non-`SUB_` id on a Paystack override tenant is now ignored (falls to payment rows / `not_found`), without changing the override's lenient customer rule.
4. `platform_subscription_service.py` ~265-275 groups tenant revenue by raw `PaymentTransaction.currency`; not in scope, still raw (a lowercase row would show under its own key). MRR also groups by raw `Tenant.billing_currency`, so `usd` and `USD` tenants floor separately.
5. `docs/sop/dual_currency_billing.md` is untracked and was left alone (not mine; SOP update for these items is the lead's).
