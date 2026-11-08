# Task 8 report: provider-routed checkout + USD upgrade credit

Status: DONE (see concerns). Tests: tests/billing + upgrade-direct-removed + webhook idempotency = all pass; ruff and black clean.

## Files
- New: app/services/billing/upgrade_credit.py, app/services/billing/checkout.py
- Changed: app/api/v1/endpoints/subscription.py, app/schemas/payment.py, app/services/billing/settlement.py (additive: `upgrade_credit_minor` in history metadata), carried fixes (flutterwave `_DIGITS`, `normalize_country`, test print removed)
- Tests: tests/billing/test_upgrade_credit.py, tests/billing/test_checkout_endpoints.py (+ "١٢" and "ß" cases)

## Decisions and deviations (please review)
1. `complete_checkout` returns `CheckoutOutcome(transaction, charge)`, not a bare PaymentTransaction: the Paystack path must still return the live provider status/paid_at/channel to keep the response identical.
2. Currency without a usable `checkout_country` and without an active paid sub: falls back to `tenant_currency(tenant)` (NULL -> NGN, signup-USD -> USD) instead of always USD. Reason: a legacy NGN trial tenant using today's dashboard (which does not send the field) would silently be moved to USD (Review Focus 5). New signups get USD at registration, so "no country -> USD" holds for them.
3. Upgrade credit is stored on the pending row in `paystack_data = {"upgrade_credit_minor": n}` (no migration) and `settle_successful_charge` copies it into the history `event_metadata` (so the future webhook path gets it too).
4. Settlement runs inside a SAVEPOINT (`begin_nested`) so a failure discards its partial writes without a full session rollback (which wipes the db_session test fixture). Same effect as a rollback in production. Non-ProviderError: error_message = fixed text, commit, 500 `settlement_failed` (generic). ProviderError: 502 provider_error. Row stays pending in both; a retry works (tested).
5. The old provider_subscription_id is read BEFORE settlement (settlement rewrites billing_provider) and is cancelled only if the tenant was on Flutterwave. A Paystack code is never sent to Flutterwave (tested). Cancel/lookup failures are logged and noted in history (`old_subscription_cancel` ok/failed); the upgrade stays.
6. A pending charge (status "pending") returns 200 `status:"pending"` and leaves the row pending (no failure mark). A `failed` charge or any mismatch marks the row failed and returns 409. A failed row can be retried with a correct charge.
7. Verify looks up the row and checks tenant ownership (404/403) BEFORE calling any provider. Paystack's old order called Paystack first. Generic exceptions now return "Failed to verify payment." (previously echoed `str(e)`). Paystack 5xx now surface as 502 provider_error via PaystackProvider (previously the raw HTTPException).
8. Non-digit / missing transaction_id for Flutterwave: 400 `invalid_transaction` before any lock or provider call (provider-level rejection is mapped too).
9. Tier rule: lower or equal tier -> 400 (same message) unless status in canceled/expired/past_due. Enterprise stays refused (endpoint tier whitelist).

## Real request/response pairs (captured from TestClient; placeholder ids)

### initialize_usd
```json
{
  "status_code": 200,
  "request": {
    "tier": "lite",
    "billing_cycle": "monthly",
    "checkout_country": "GB"
  },
  "response": {
    "authorization_url": "https://checkout.example/pay/abc",
    "access_code": null,
    "reference": "luran_usd_a680951a_f653c7e42d6c",
    "amount": 1500,
    "currency": "USD",
    "provider": "flutterwave"
  }
}
```

### initialize_503_checkout_unavailable
```json
{
  "status_code": 503,
  "request": {
    "tier": "lite",
    "billing_cycle": "monthly",
    "checkout_country": "GB"
  },
  "response": {
    "detail": {
      "code": "checkout_unavailable",
      "message": "Card checkout in this currency is not available yet. Please contact us."
    }
  }
}
```

### verify_flutterwave_success
```json
{
  "status_code": 200,
  "request": {
    "reference": "luran_usd_3b47050d36a0",
    "transaction_id": "7001"
  },
  "response": {
    "status": "success",
    "reference": "luran_usd_3b47050d36a0",
    "amount": 1500,
    "currency": "USD",
    "paid_at": "2026-11-08T12:00:00Z",
    "channel": "card",
    "customer_email": "owner@example.com",
    "subscription_code": null,
    "provider": "flutterwave",
    "tier": "lite",
    "billing_cycle": "monthly"
  }
}
```

### verify_409_payment_mismatch
```json
{
  "status_code": 409,
  "request": {
    "reference": "luran_usd_5d3748ce2208",
    "transaction_id": "7001"
  },
  "response": {
    "detail": {
      "code": "payment_mismatch",
      "message": "This payment does not match the checkout. You have not been upgraded; contact support if you were charged."
    }
  }
}
```

## Resume point
Task 8 is fully implemented and committed (cc00835): all brief steps 1-5 done, every named test exists and passes (tests/billing + upgrade-direct-removed: 148 pass, 0 fail). Nothing left except Opus review of the money path and the concerns above (decisions 1-3 deviate from the brief wording). No known failing tests.

## Fix round 1

Commits: `ba5f854` (A, default to USD), `ebb3431` (B stale credit + C carried minors). Both are TDD: tests written first and seen red, then the fix.

### A. Default to USD (owner ruling 2026-11-08; decision 2 above is OVERRIDDEN)
`checkout.checkout_currency` is now: active paid subscription -> `tenant_currency(tenant)`; otherwise `currency_for_country(checkout_country)` (None / empty / invalid -> USD). The stored-currency fallback and the `normalize_country` import are gone; module docstring updated.
Tests (`tests/billing/test_checkout_endpoints.py`): `test_initialize_trial_ngn_currency_no_country_uses_usd`, `test_initialize_legacy_null_currency_no_usable_country_defaults_to_usd` (None, "", "  ", "N", "NGA", "12", "ß", "N1" -> USD/Flutterwave), `test_initialize_active_ngn_tenant_no_country_stays_ngn`, existing `test_initialize_trial_no_country_uses_usd`. `test_initialize_ngn_unchanged` now sends `checkout_country="NG"` (docstring says why).

### B. Stale upgrade credit
- `upgrade_credit.py`: `CREDIT_VALIDITY` (1 h), `credit_metadata(credit, tenant, now)`, `credit_is_valid(transaction, tenant, now)` (pure; fails closed on malformed fields / missing tenant), `void_other_credited_pending(db, tenant_id, settled_id)`, constants `CREDIT_INVALID_ERROR`, `CREDIT_SUPERSEDED_ERROR`.
- Pending row `paystack_data` now holds `upgrade_credit_minor`, `credit_period_start`, `credit_old_subscription_id`, `credit_created_at`.
- `complete_checkout` (Flutterwave): after the charge matches and before settling, the tenant row is locked (`FOR UPDATE`, `populate_existing`, taken after the transaction row; the Task 9 webhook must keep this order). If the credit is invalid: row failed with `CREDIT_INVALID_ERROR`, `CheckoutMismatch` (409 `payment_mismatch`, same body), log has ids only.
- After settlement, inside the same savepoint and commit, other pending credited Flutterwave rows of the tenant are set to failed ("Superseded by a settled checkout"). Rows locked by a concurrent verify are skipped (`skip_locked`) to avoid a lock-order deadlock; that verify rejects itself on the tenant lock because the period moved. A failed settlement voids nothing (tested).
- Tests: `tests/billing/test_upgrade_credit_validity.py` (30 unit tests: naive/aware/offset datetimes, 1 h boundary, null old id, status/provider, malformed fields) and in `test_checkout_endpoints.py`: period moved, old subscription changed, tenant no longer active, >1 h, valid at 59 min (credit in history metadata), voids only credited rows + later verify of voided row is 409 with tier unchanged, failed settlement voids nothing. `_pending(credit=)` helper now builds the full metadata.
- Not changed: Paystack/NGN path.

### C. Carried minors
`_DIGITS` is `[0-9]{1,20}` (tests with "١٢" in test_flutterwave_provider and test_checkout_endpoints); `normalize_country` runs `isascii()` first ("ß" -> None, test_signup_currency). Two leftover `print(` calls in `tests/billing/test_plans_endpoint.py` (Task 5) removed, plus the now-unused `import json`; `grep -rn "print(" tests/billing` is empty.

### Verification
Command (env from test.env): `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py --no-cov -q` -> 198 passed, 0 failed (baseline before the round: 152 passed). `poetry run ruff check app/ tests/billing` clean; `poetry run black --check app/ tests/billing` clean.

### Notes for later
- FE guide: initialize now returns USD when `checkout_country` is missing/invalid and the tenant has no active paid subscription; dashboards must send `checkout_country` for Nigerian users.
- Task 9 webhook must call `credit_is_valid` before settling and `void_other_credited_pending` after, and lock transaction then tenant.
- A voided/stale credited checkout that the customer actually paid is a 409 "contact support" case (refund handled manually).

## Fix round 2

Commit: see `git log` head after `ebb3431` (single commit "fix(billing): judge upgrade credit at payment time ..."). TDD: new tests written first, seen red, then fixed.

| # | Change | Covering tests (tests/billing/test_checkout_endpoints.py unless noted) |
|---|--------|------------------------------------------------------------------------|
| 1 | `credit_is_valid(transaction, tenant, at)`; `complete_checkout` passes `charge.paid_at or now` | `test_credit_expiry_is_judged_at_payment_time_not_verify_time` (paid 59, verified 61 -> settles), `test_verify_rejects_credit_paid_after_one_hour`, `test_credit_without_paid_at_is_judged_at_verify_time` |
| 2 | `_refuse_charge`: row failed + commit, `logger.error` (tenant, transaction, provider transaction id), then best-effort cancel of `find_subscription_id` result unless it equals the tenant's or the credit's old id; never raises | `test_refused_paid_charge_cancels_the_new_subscription_not_the_old`, `test_refusal_never_cancels_the_tenants_current_subscription`, `..._subscription_recorded_in_the_credit`, `test_amount_mismatch_on_a_paid_charge_cancels_...`, `test_failed_charge_cancels_nothing`, `test_pending_charge_cancels_nothing`, `test_refusal_cleanup_failure_is_swallowed[cancel/find]`, `test_refusal_logs_ids_only` |
| 3 | `WebhookHandlerService.create_transaction(..., paystack_data=None)`; start_checkout passes the credit marker (one commit) | `test_credited_checkout_row_is_created_with_its_marker`, `test_uncredited_checkout_row_has_no_marker`, tests/billing/test_settlement.py `test_create_transaction_paystack_data_is_written_with_the_row` |
| 4 | Tier rule after provider resolution: Paystack relaxes canceled/expired only, Flutterwave also past_due | `test_past_due_paystack_tenant_same_tier_still_refused`, `test_lapsed_paystack_tenant_may_buy_a_lower_tier[canceled/expired]`, `test_past_due_flutterwave_tenant_may_buy_again` |
| 5 | Settlement `db.commit()` before `_swap_provider_subscription`; swap + id in a second commit; swap errors logged, never undo | `test_settlement_is_committed_before_the_provider_swap` (verified to fail without the commit), `test_settlement_survives_a_raising_swap[cancel/find]` |
| m-a | `InvalidReferenceError(ProviderError)` in providers/base.py, raised by Flutterwave, caught by type in subscription.py | `test_provider_invalid_reference_error_is_400`, `test_provider_error_with_the_same_text_is_not_matched_by_string` |
| m-b | Provider whose currency differs from the checkout currency -> `CheckoutUnavailable` (503) | `test_provider_currency_mismatch_is_503_checkout_unavailable[2 cases]` |
| m-c | Soft-lock and two-credited-checkouts tests | `test_canceled_but_paid_through_ngn_tenant_abroad_stays_ngn`, `test_two_credited_checkouts_settle_exactly_one[void on/off]` |

Adjusted existing tests: refusal assertions now expect the new subscription ("9001") to be cancelled and never "4242"; the 59-minute / over-an-hour credit tests set `paid_at`.

Deviation: a reference-mismatch refusal (charge carries another tx_ref) logs for reconciliation but does NOT cancel anything (`test_reference_mismatch_never_cancels_anything`): the charge is not ours, and looking up by its customer e-mail could cancel someone else's subscription.

Command: `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py --no-cov -q` (test.env) -> 227 passed, 0 failed (198 before this round). `ruff check app/ tests/billing` and `black --check app/ tests/billing` clean.

## Fix round 3

Commit: head after `92d6bd1` ("fix(billing): never act on a subscription found via the payer-supplied e-mail"). TDD (8 new tests red first).

1. Security (medium): both `_swap_provider_subscription` and `_cancel_refused_subscription` now use shared `_lookup_new_subscription`: lookup key is the STORED `transaction.customer_email` only; empty -> no lookup; an id that another tenant row references (`_held_by_other_tenant`) is neither bound nor cancelled (error log with tenant + transaction id only; the refusal log stays the reconciliation record). Settlement overwrites the row's e-mail with the charge's e-mail, so `complete_checkout` reads `stored_email` BEFORE settling and passes it to the swap.
   Tests: `test_swap_looks_up_by_the_stored_email_not_the_charge_email`, `test_refusal_looks_up_by_the_stored_email_not_the_charge_email`, `test_swap_never_binds_a_subscription_another_tenant_holds`, `test_refusal_never_cancels_a_subscription_another_tenant_holds`, `test_swap_with_no_stored_email_does_no_lookup`, `test_refusal_with_no_stored_email_does_no_lookup_and_no_cancel`.
2. Race: stale-credit refusals skip the auto-cancel (logged) when the tenant has a successful `PaymentTransaction` with `updated_at` after the row's `credit_created_at` (fails closed on an unreadable timestamp). Test: `test_stale_credit_refusal_skips_cancel_when_a_sibling_settled`.
3. Logging: swap/lookup/cancel failure logs now carry the previous (and, where known, new) subscription ids and tenant/transaction ids, no e-mails (`test_swap_failure_logs_old_and_new_ids_only`); the comment now says a missing id is resolved at cancel time by a stored-e-mail lookup (Task 10) and until then renewals can only be stopped manually.

Command: `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py --no-cov -q` (test.env) -> 235 passed, 0 failed (227 before). `ruff check app/ tests/billing` and `black --check app/ tests/billing` clean.

Note for Task 9: the webhook must also resolve the new subscription id from the stored checkout e-mail only (never the charge e-mail) and skip ids held by another tenant.
