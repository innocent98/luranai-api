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
