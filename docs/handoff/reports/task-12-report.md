# Task 12 report: Enterprise by member count, on-demand custom plan, card checkout

Status: DONE_WITH_CONCERNS (see Concerns). Money path: an Opus review is expected.

## Commits (branch unchanged, nothing pushed, no AI attribution)

| SHA | Subject |
|---|---|
| b5f4e28 | feat(billing): provider layer for custom plans (create_plan, plan_id checkout) |
| d11366c | feat(billing): Enterprise offers by member count (quote, on-demand custom plan, admin endpoints) |
| 66aa93c | feat(billing): enterprise by member count in both currencies, on-demand custom plan, card checkout |
| 09e55f8 | docs(billing): enterprise offer create returns 200 (FE guide said 201) |

## TDD evidence

- Provider tests written first: `pytest tests/billing/test_enterprise.py -x` failed on `PaystackProvider(None, transport=...)` / `create_plan` before the provider layer; 67 passed after (enterprise + paystack + flutterwave provider files).
- Quote/offer/endpoint/my-subscription tests written first: the module failed at import (`cannot import name 'enterprise'`); after implementation 96/98 passed, the 2 failures were test-side (AuditLog column is `changes`; the rollback fixture) and were fixed (98 passed).
- Checkout and settlement tests written first: 35 failed / 106 passed before the checkout/settlement/webhook change; 141 passed after (3 test-helper fixes: pending-row selection, a missing FW plan setting, and one real ordering bug in the Paystack webhook, where `paystack_data` was replaced before the offer id was read; fixed by marking the offer paid before the overwrite).

## Test run

`poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py tests/services/test_subscription_tier_sync_respects_manual_override.py tests/migrations/test_dc10_dual_currency_billing.py --no-cov -q` -> 616 passed. `tests/billing/test_enterprise.py` alone: 141 passed. Also `tests/services/test_webhook_handler_service_promo_conversion.py` + subscription tests: 7 passed. `ruff check app/ tests/billing` and `black --check app/ tests/billing` clean. Test DB: scratch Postgres 55492 via test.env. No Redis tests run.

Migration: added `enterprise_offers` to `dc10_dual_currency_billing` (guarded by `has_table`, dropped first on downgrade, frozen literals). Upgrade + re-run + downgrade + upgrade verified on a throwaway database (`dc10_rt_scratch`, created and dropped) with a stub `tenants` table: columns, `BIGINT amount_minor`, and the 3 indexes were as modelled; `alembic heads` shows one head. 2 static tests added to `tests/migrations/test_dc10_dual_currency_billing.py`.

## What changed

- `app/services/billing/enterprise.py` (new): quote, offer create/get, views, TTL (`ENTERPRISE_OFFER_TTL_DAYS = 14`, lazy by `created_at`), `MAX_AMOUNT_MINOR = 2_000_000_000`, and the settlement helpers `has_offer` / `offer_refusal` (locks the offer FOR UPDATE; refuses missing offer, other tenant, not open, expired at paid_at, amount/currency mismatch, row/offer mismatch) / `mark_offer_paid`.
- `app/db/models/enterprise_offer.py` (new): `BigInteger amount_minor`, index `(tenant_id, status)`, plus a partial UNIQUE index `ux_enterprise_offers_one_open (tenant_id) WHERE status = 'open'` (DB-level one-open-offer invariant; beyond the brief).
- Providers: `BillingProvider.create_plan(name, amount_minor, interval, currency)` abstract and `initialize_subscription(..., plan_id=None)`. Paystack: new httpx calls `POST /plan` (monthly/annually, NGN only) and direct `POST /transaction/initialize` with `plan` and reference `luran_ent_<tenant8>_<token>`; `PaystackService` untouched; `PaystackProvider(db, transport=None)` for test injection. Flutterwave: `create_plan(..., currency="USD")` (NGN refused, annual -> yearly), `plan_id` must be digits and an explicit amount is required.
- Admin endpoints `POST/GET /platform/subscriptions/{tenant_id}/enterprise-offer` (same `get_current_super_admin` + `platform_admin_rate_limit` as Task 11). `POST /platform/pricing/enterprise/calculate` now `{members, billing_cycle, currency}` -> `EnterpriseQuoteResponse` (`extra="forbid"`, so the `conversations` body is 422); legacy calculator, `/enterprise/tiers`, `/enterprise/compare` untouched (no existing tests exercised the old calculate endpoint; nothing to update or remove).
- Checkout (`checkout.py`): `tier="enterprise"` goes only through `_start_enterprise_checkout` (open unexpired offer for the AUTHENTICATED tenant else 400; offer billing cycle must match the request (400); tenant currency must still equal the offer currency (400); `provider_for_currency(offer.currency).name` must equal `offer.provider` else 503; no tier rule, no credit). Pending row: amount/currency from the offer, `paystack_data = {offer_id, provider_plan_id}`. The offer's plan id is also used for the new-subscription lookup, swap and refused-charge cancel (a tier plan id does not exist for enterprise).
- Settlement: `settle_pending_flutterwave_charge` checks the offer (after the tenant lock) and refuses through `_refuse_charge` (409 payment_mismatch, row failed, error log with ids, best-effort cancel of the NEW subscription by the offer's plan id, never an id another tenant holds). `settle_successful_charge` re-checks defensively and marks the offer `paid` with `paid_reference` in the same transaction as the tier write. Paystack `charge.success` handler: offer rows only, checks amount AND currency (strict: absent is refused) and expiry at `data.paid_at` (fallback now), marks the offer paid before `upgrade_subscription` commits; refusal = row failed, error log with ids, returns `skipped` (200). Non-offer rows are untouched (test proves a non-offer Paystack row with no `amount` still settles).
- `my-subscription` adds `enterprise_offer` (null or the 6-field summary). `/upgrade/initialize` tier whitelist now includes `enterprise` (offer check does the gating).

## Real request/response pairs (TestClient, placeholder ids)

Captured by the tests into `.superpowers/sdd/2026-11-08-dual-currency-billing/captures-task-12/` (run with `CAPTURE_DIR` set). Provider calls are `httpx.MockTransport` doubles, so `authorization_url` hosts are fake. All other fields are real handler output.

### Quote NGN (25 members, monthly)

Capture file: `captures-task-12/quote_ngn_monthly.json` (status 200)

Request:
```json
{
  "members": 25,
  "billing_cycle": "monthly",
  "currency": "NGN"
}
```
Response:
```json
{
  "currency": "NGN",
  "members": 25,
  "billing_cycle": "monthly",
  "per_member_monthly": 300000,
  "monthly_total": 7500000,
  "total": 7500000,
  "total_display": "₦75,000"
}
```

### Quote USD (25 members, annual)

Capture file: `captures-task-12/quote_usd_annual.json` (status 200)

Request:
```json
{
  "members": 25,
  "billing_cycle": "annual",
  "currency": "USD"
}
```
Response:
```json
{
  "currency": "USD",
  "members": 25,
  "billing_cycle": "annual",
  "per_member_monthly": 300,
  "monthly_total": 7500,
  "total": 75000,
  "total_display": "$750"
}
```

### Offer create 200, USD tenant (Flutterwave)

Capture file: `captures-task-12/offer_create_usd_200.json` (status 200)

Request:
```json
{
  "members": 25,
  "billing_cycle": "monthly",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "offer_id": "57d3bb80-c7d0-4ef1-a0c8-2526090b1b28",
  "currency": "USD",
  "members": 25,
  "billing_cycle": "monthly",
  "amount": 7500,
  "amount_display": "$75",
  "provider": "flutterwave",
  "status": "open"
}
```

### Offer create 200, NGN tenant (Paystack)

Capture file: `captures-task-12/offer_create_ngn_200.json` (status 200)

Request:
```json
{
  "members": 25,
  "billing_cycle": "monthly",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "offer_id": "b18d45f4-e2cd-42ea-a3cf-aaa91a3c1924",
  "currency": "NGN",
  "members": 25,
  "billing_cycle": "monthly",
  "amount": 7500000,
  "amount_display": "₦75,000",
  "provider": "paystack",
  "status": "open"
}
```

### Second offer (previous one voided; GET then returns the new one)

Capture file: `captures-task-12/offer_create_second_voids_first.json` (status 200)

Request:
```json
{
  "members": 40,
  "billing_cycle": "annual",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "offer_id": "009f8c20-9afe-4445-9796-62b9f058c288",
  "currency": "USD",
  "members": 40,
  "billing_cycle": "annual",
  "amount": 120000,
  "amount_display": "$1,200",
  "provider": "flutterwave",
  "status": "open"
}
```

### GET open offer

Capture file: `captures-task-12/offer_get_200.json` (status 200)

Request:
```json
null
```
Response:
```json
{
  "offer_id": "16ef8896-6688-4eca-ab8d-bda5a5008561",
  "currency": "USD",
  "members": 25,
  "billing_cycle": "monthly",
  "amount": 7500,
  "amount_display": "$75",
  "provider": "flutterwave",
  "status": "open"
}
```

### GET with no open offer

Capture file: `captures-task-12/offer_get_404.json` (status 404)

Request:
```json
null
```
Response:
```json
{
  "detail": {
    "code": "offer_not_found",
    "message": "No open Enterprise offer"
  }
}
```

### Create with a tenant token (401: rejected before the role check)

Capture file: `captures-task-12/offer_create_403_tenant_token.json` (status 401)

Request:
```json
{
  "members": 5,
  "billing_cycle": "monthly",
  "reason": "five seats"
}
```
Response:
```json
{
  "detail": "Could not validate credentials"
}
```

### 503 checkout_unavailable (no provider for the currency)

Capture file: `captures-task-12/offer_create_503_checkout_unavailable.json` (status 503)

Request:
```json
{
  "members": 25,
  "billing_cycle": "monthly",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "detail": {
    "code": "checkout_unavailable",
    "message": "No card provider is configured for this tenant's currency."
  }
}
```

### 422 members_too_large (NGN annual, 667 members)

Capture file: `captures-task-12/offer_create_422_members_too_large.json` (status 422)

Request:
```json
{
  "members": 667,
  "billing_cycle": "annual",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "detail": {
    "code": "members_too_large",
    "message": "That team size is above the largest Enterprise price that can be charged online."
  }
}
```

### my-subscription with enterprise_offer

Capture file: `captures-task-12/my_subscription_with_offer.json` (status 200)

Request:
```json
null
```
Response:
```json
{
  "tenant_id": "f0b061b8-a907-4a8e-94a9-e575083af757",
  "tenant_name": "t-282450fb",
  "subscription_tier": "trial",
  "subscription_status": "trial_expired",
  "billing_cycle": null,
  "trial_ends_at": null,
  "subscription_starts_at": null,
  "subscription_ends_at": null,
  "next_billing_date": null,
  "can_upgrade": true,
  "can_cancel": false,
  "is_trial": true,
  "days_until_expiry": null,
  "billing_currency": "USD",
  "billing_provider": null,
  "billing_currency_locked": false,
  "checkout_available": true,
  "current_plan_price": null,
  "enterprise_offer": {
    "offer_id": "a8f9f338-e451-4a78-8403-b44324f3596b",
    "currency": "USD",
    "members": 25,
    "billing_cycle": "annual",
    "amount": 75000,
    "amount_display": "$750"
  }
}
```

### /upgrade/initialize tier=enterprise without an offer (400)

Capture file: `captures-task-12/initialize_enterprise_400_no_offer.json` (status 400)

Request:
```json
{
  "tier": "enterprise",
  "billing_cycle": "monthly"
}
```
Response:
```json
{
  "detail": "Enterprise needs an offer from our team first. Contact sales to get your Enterprise offer."
}
```

### /upgrade/initialize tier=enterprise with an offer (USD, 200)

Capture file: `captures-task-12/initialize_enterprise_200_usd.json` (status 200)

Request:
```json
{
  "tier": "enterprise",
  "billing_cycle": "annual"
}
```
Response:
```json
{
  "authorization_url": "https://checkout.example/ent",
  "access_code": null,
  "reference": "luran_usd_9fc4d7a2_82365e41af16",
  "amount": 75000,
  "currency": "USD",
  "provider": "flutterwave"
}
```

### /upgrade/initialize tier=enterprise with an offer (NGN, 200)

Capture file: `captures-task-12/initialize_enterprise_200_ngn.json` (status 200)

Request:
```json
{
  "tier": "enterprise",
  "billing_cycle": "monthly"
}
```
Response:
```json
{
  "authorization_url": "https://checkout.paystack.example/ent",
  "access_code": "AC_placeholder",
  "reference": "luran_ent_fa1b880e_5057654325b8",
  "amount": 7500000,
  "currency": "NGN",
  "provider": "paystack"
}
```

### /upgrade/initialize 503 when the provider config changed since the offer

Capture file: `captures-task-12/initialize_enterprise_503_unset.json` (status 503)

Request:
```json
{
  "tier": "enterprise",
  "billing_cycle": "monthly"
}
```
Response:
```json
{
  "detail": {
    "code": "checkout_unavailable",
    "message": "Card checkout in this currency is not available yet. Please contact us."
  }
}
```

### /upgrade/verify settling the offer (200; tier enterprise, offer paid)

Capture file: `captures-task-12/verify_enterprise_200_settled.json` (status 200)

Request:
```json
{
  "reference": "luran_usd_30a2d2db_8e33f38234ef",
  "transaction_id": "7001"
}
```
Response:
```json
{
  "status": "success",
  "reference": "luran_usd_30a2d2db_8e33f38234ef",
  "amount": 75000,
  "currency": "USD",
  "paid_at": "2026-11-09T00:03:05.027388+01:00",
  "channel": "card",
  "customer_email": "owner@example.com",
  "subscription_code": null,
  "provider": "flutterwave",
  "tier": "enterprise",
  "billing_cycle": "annual"
}
```

### /upgrade/verify refusal (409 payment_mismatch; expired offer at payment time)

Capture file: `captures-task-12/verify_enterprise_409_payment_mismatch.json` (status 409)

Request:
```json
{
  "reference": "luran_usd_8a421a24_ff44d2ba8e44"
}
```
Response:
```json
{
  "detail": {
    "code": "payment_mismatch",
    "message": "This payment does not match the checkout. You have not been upgraded; contact support if you were charged."
  }
}
```


Other captured files in the same directory: `quote_ngn_annual`, `quote_usd_monthly`, `initialize_enterprise_503_wrong_provider`.

## Concerns, notes and follow-ups

1. Annual NGN caps at 666 members (667 x 3,000,000 kobo = 2,001,000,000 > 2,000,000,000); NGN monthly at 6,666; USD annual at 666,666; USD monthly 6,666,666. For the SOP follow-ups: widen `payment_transactions.amount` to BigInteger if larger deals are wanted. The quote endpoint does not apply the cap (it only quotes); creating the offer does (422 members_too_large, before any provider call).
2. Context ruling 7 says the Paystack webhook uses `settle_successful_charge`; it does not (it has its own flow in `WebhookHandlerService._handle_charge_success`). I added the same offer check there as an additive, offer-rows-only hook. The "Paystack charge.success never checks the amount" gap is closed for ENTERPRISE rows only; it remains for ordinary paid tiers by instruction.
3. A refused PAID Paystack enterprise charge cannot auto-cancel the Paystack subscription it may have created (no e-mail token at that point); the log line says to refund and stop the subscription by hand. The Flutterwave refusal does cancel the new subscription.
4. Brief example "USD annual amount 7500 / yearly" is inconsistent with annual = 10x; the implemented and tested values are USD 25 members monthly 7,500 cents (plan interval monthly) and annual 75,000 cents (plan interval yearly, "750.00").
5. Paystack plan creation: "4xx passthrough" implemented as a generic `ProviderError(status_code=4xx)` (never the raw body); the endpoint answers 502 `provider_error` for both 4xx and 5xx.
6. Orphan provider plan if the commit fails after plan creation (500 `offer_not_recorded`, ids logged: tenant id, plan id, provider); also if the tenant currency changes during the provider call (409 `subscription_changed`). A plan with no subscribers costs nothing.
7. `create_offer` leaves its first read transaction open during the provider call (no row locks held); same as the Task 11 override pattern.
8. Extra strictness not in the brief: request billing_cycle must equal the offer's; tenant currency must still equal the offer currency at checkout; partial unique index for one open offer per tenant. All tested.
9. Not done (out of scope): the enterprise plan capabilities (`max_team_members`) are not set from `offer.members`; the FE guide's verification table is still "draft"; SOP and checklist are for the lead. The tenant-token create attempt returns 401 (the tenant token fails the platform-admin token check before the role check); staff (role ADMIN) gets 403.
10. Concurrency (two simultaneous settlements of one offer) is protected by the offer row `FOR UPDATE` and the lock order payment row -> tenant -> offer (creation: tenant -> offer) but is not covered by a threaded test in this fixture.

## Fix round 1

Commits (nothing pushed, no attribution): 0f659be (minors 3 + 6), 4d47e99 (I-3), bc39110 (I-1 + minor 2), af3b4ba (I-2), b92ea9c (minors 1 + 4), 052f570 (FE guide section 8 + one extra test).

Command: `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py tests/services/test_subscription_tier_sync_respects_manual_override.py tests/services/test_webhook_handler_service_promo_conversion.py tests/migrations/test_dc10_dual_currency_billing.py --no-cov -q` -> **669 passed**. `tests/billing/test_enterprise.py` alone: 191 passed (was 141). `ruff check app/ tests/billing` and `black --check` clean. Every group below was run failing first (11 + 11 + 8 + 4 + 2 failures before each implementation).

Tests added (all in `tests/billing/test_enterprise.py`):
- Minor 3 / 6: `test_flutterwave_create_plan_validates_the_returned_plan_id[*]`, `test_offer_with_an_invalid_flutterwave_plan_id_is_502_and_nothing_stored`, `test_provider_timestamp_parser_is_shared_and_lenient` (`parse_iso_datetime` now lives in `app/utils/datetime.py`).
- I-3: `test_override_cancels_a_live_enterprise_subscription_like_a_paid_tier[active|past_due|expiring]`, `..._open_ended_active_enterprise_tenant_as_live`, `test_override_does_not_cancel_a_lapsed_enterprise_tenant[*]`, `test_override_for_a_paid_tier_is_unchanged`, `test_the_locked_flag_and_the_soft_lock_rule_are_unchanged_for_enterprise`.
- I-1: `test_refused_paystack_enterprise_charge_raises_a_review_flag_with_ids_only` (also lists the flag through the admin endpoint: payment reference, no e-mail), `test_a_second_refusal_for_the_same_tenant_does_not_break_the_webhook`, `test_a_non_offer_paystack_row_raises_no_flag`, `test_subscription_create_of_a_void_offers_plan_is_disabled_with_the_events_own_token`, `test_subscription_create_of_a_live_offers_plan_is_attached_not_disabled[open|paid|expired]`, `test_subscription_create_of_an_unrelated_plan_is_untouched`, `test_void_offer_disable_failure_is_flagged_logged_and_never_raised[provider_error|no_token]`, `test_the_paystack_route_runs_the_deferred_disable_and_answers_200`.
- Minor 2: `test_paystack_settlement_locks_payment_then_tenant_then_offer` (spies on the `FOR UPDATE` statements).
- I-2: `test_enterprise_settlement_cancels_the_previous_paystack_subscription_once` (incl. redelivery), `test_stored_provider_subscription_id_wins_over_payment_rows`, `test_the_just_settled_row_and_its_new_subscription_are_never_the_old_one`, `test_a_previous_subscription_that_is_really_the_offers_plan_is_not_cancelled`, `test_no_previous_subscription_means_no_call_and_no_flag`, `test_a_code_another_tenant_holds_is_not_cancelled_and_is_flagged`, `test_a_code_stored_on_another_tenants_row_is_not_cancelled_and_is_flagged`, `test_an_ambiguous_customer_is_not_cancelled_and_is_flagged`, `test_a_failed_previous_cancel_is_flagged_and_the_settlement_stands[cancel|get_subscription|no_token]`, `test_a_non_enterprise_ngn_upgrade_does_not_cancel_anything`, `test_the_paystack_route_cancels_the_previous_subscription_after_settlement`.
- Minors 1 / 4: `test_flutterwave_offer_already_paid_by_another_reference_cancels_nothing_and_flags`, `test_flutterwave_other_refusals_still_cancel_the_new_subscription[expired|void]`, `test_verify_reports_a_refused_paystack_offer_row_as_failed_not_live_success`, `test_verify_still_shows_paystack_live_status_for_other_rows`, `test_my_subscription_after_settlement_is_enterprise_with_no_open_offer`.

Design notes for the reviewer:
- Paystack sync handler + async provider calls: `WebhookHandlerService` gained `_deferred` and `async run_deferred()`; handlers queue provider calls AFTER their commit, the Paystack route awaits `run_deferred()` (additive line; route path, signature check and response unchanged). It never raises, so every failure is a 200 plus log plus flag.
- Flags: `settlement.raise_review_flag` (no commit; one flag per tenant+reason because of the unique key: an open flag stays, a RESOLVED flag is reopened and pointed at the new payment with the old resolution prefixed). New reasons: `enterprise_charge_refused`, `enterprise_subscription_not_disabled`, `enterprise_previous_subscription_not_cancelled`.
- I-2 reuses `currency.py` helpers (`_stored_subscription_code` gained `exclude_transaction_id`, `_paystack_conflict`, `_paystack_source_customer`, `_cancel_at_provider` gained `forbidden_plan`), via the new `cancel_previous_paystack_subscription`. Added guard beyond the brief: a previous subscription whose provider plan equals the OFFER's plan is refused (subscription.create can arrive before charge.success and be attached to the old row, which would make us cancel the NEW subscription); also refused if the stored id equals the code already on the just-settled row.
- I-1 void-offer disable matches only when EVERY offer with that Paystack plan code is void.
- FE guide: new section 8 (Enterprise) from the real captures with a per-behaviour verification table; old verification table is now section 9.

Open points: (1) "not_found" (no previous subscription) is deliberately not flagged: it is the normal first-purchase case, so a tenant whose old code was never recorded (subscription.create never delivered) keeps its old Paystack subscription unflagged. (2) I-2 runs only on the first delivery; a crash between the settlement commit and the deferred cancel is not retried on redelivery (`already_processed`).
