# Task 11 report: admin billing-currency override, review flags, pinned admin shapes

Base 0c5db49, head 64f8777 (one commit, local branch feature/dual-currency-billing-wt, not pushed).
Commit: `64f8777 feat(billing): admin billing-currency override with audit; non-NG card review flags` (no trailers).

## TDD evidence

- Red: `tests/billing/test_admin_currency.py` written first; first run `45 failed, 5 passed` (the 5 passes are the
  auth checks of already-existing endpoints; every new route returned 404, the new fields were missing).
- Green after implementation: `50 passed`.
- Mutation checks on the new tests (restored afterwards): removing the snapshot comparison fails both 409 tests;
  removing `FOR UPDATE` fails `test_override_takes_the_tenant_row_lock_and_releases_it`.

## Verification (exact commands)

```
set -a; . .superpowers/sdd/2026-11-08-dual-currency-billing/test.env; set +a   # scratch Postgres localhost:55492
poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py \
  tests/services/test_webhook_charge_success_idempotent.py \
  tests/services/test_subscription_tier_sync_respects_manual_override.py \
  tests/services/test_capability_override_bypass_clears_flags.py tests/entitlements/test_tier_sync.py --no-cov -q
  -> 429 passed   (baseline before the change, brief's 4 targets: 360 passed)
poetry run pytest tests/entitlements/test_whatsapp_limit.py tests/entitlements/test_plan_parity.py \
  tests/api/v1/test_tenant_update_category.py tests/services/test_tenant_capabilities_override_flags.py \
  tests/services/test_capability_override_bypass_clears_flags.py --no-cov -q   -> 40 passed (TenantResponse users)
poetry run ruff check app/ tests/billing    -> All checks passed
poetry run black --check app/ tests/billing -> 377 files unchanged
```
Not run: tests/referral (Redis), tests/whatsapp/test_connections_api.py, the full suite. No mypy in CI.

## What changed

| File | Change |
|---|---|
| `app/services/billing/currency.py` | `override_billing_currency` (+ helpers, `TenantNotFoundError`, `CurrencyUnchangedError`) |
| `app/api/v1/endpoints/platform/subscriptions.py` | `POST /{tenant_id}/billing-currency`, `GET /billing-flags` (declared BEFORE `/{tenant_id}`), `POST /billing-flags/{flag_id}/resolve` |
| `app/services/platform_subscription_service.py` | `list_billing_flags`, `resolve_billing_flag`; details: `revenue_by_currency` + billing fields; payments rows `provider` |
| `app/schemas/platform_subscription.py` | request/response models; detail gains `billing_currency`, `billing_provider`, `billing_currency_locked`, `revenue_by_currency`; payment row gains `provider` |
| `app/schemas/tenant.py` | `TenantResponse` and `TenantListResponse` gain `billing_currency` (validator: NULL/unknown -> NGN, never null) and `billing_provider` |
| `tests/billing/test_admin_currency.py` | 50 tests |

## Behaviour and decisions

- Authorization: all three new routes use `get_current_super_admin` + `platform_admin_rate_limit`, same as the
  neighbours. `test_override_requires_super_admin` is parametrised over the 3 new routes AND the 4 existing ones
  the brief touched (payments/all, subscription detail, tenants list, tenant detail): no token 401, tenant token
  401/403, platform role `ADMIN` 403. `test_override_denied_changes_nothing` proves a denied call writes nothing;
  `test_new_routes_declare_the_rate_limit` checks the dependency on the routes.
- Lock/commit pattern (as Task 10): read snapshot, provider call with no lock, lock the tenant (FOR UPDATE,
  populate_existing), re-check `(provider_subscription_id, resolved code, subscription_starts_at, billing_currency,
  live)`, 409 `subscription_changed` on a change (lock released with a commit, nothing written), write, commit.
  History row, audit row and tenant change are ONE commit (`EnhancedAuditService.log_action` commits the session).
- Provider cancel uses the STORED reference only. Flutterwave: `provider_subscription_id`. Paystack: it never writes
  that column, so the code is `provider_subscription_id` if set, else the tenant's own latest successful Paystack
  payment row `subscription_code` (set by the `subscription.create` webhook). Then `get_subscription(code)` ->
  `email_token` -> `cancel(code, email_token=...)`. Never an e-mail lookup (`find_subscription_id` is asserted unused).
  Never an id held by another tenant (`held_by_other_tenant`).
- No stored id (either provider), id held by another tenant, or no known provider: nothing cancelled, override and
  period end still applied, `cancelled_subscription: false`, history `event_metadata.provider_cancel` is
  `not_found` / `held_by_other_tenant` / `no_provider`, `logger.error` with tenant id and the reason code only.
  `billing_provider` stays (billing_provider=None only once a cancel succeeded).
- Retry safety: Paystack status already `cancelled`/`non-renewing`/`completed` skips the cancel call; a Flutterwave
  cancel failure followed by `get_subscription` reporting a non-active status counts as stopped (same rule as Task 10).
  Any other provider failure (including `HTTPException` from the Paystack service, a missing `email_token`, or a
  non-`ProviderError` exception) -> `ProviderError` -> 502 `provider_error`, nothing changed.
- Period end: an end already scheduled in the future is kept; else `starts + period_length(cycle)`; with no period
  left (open-ended row, period long over) access ends now and status becomes `canceled` (mirrors the USD cancel; the
  brief's "status stays active" applies whenever a period remains).
- No live subscription: only `billing_currency`, `billing_currency_locked_at`; `billing_provider` cleared only when
  it equals the OLD currency's configured provider.
- Admin identity in history/audit is the admin's `full_name`, not the e-mail (ruling 5; the neighbouring override
  endpoints store the e-mail). Metadata holds ids, currencies, the admin reason and booleans only. Test asserts no
  `@` and no token in history/audit.
- Response `subscription_ends_at` is the end this override scheduled; `null` when there was no live subscription.
- Extras beyond the brief: `resolve` writes an audit row (`billing_flag_resolved`, flag id + reason code);
  404 bodies `tenant_not_found` / `flag_not_found`; `currency` accepts any case; `reason`/`resolution` are trimmed
  before the 3-500 check (whitespace-only is 422).
- `revenue_by_currency` sums only `status == "success"` per currency (integers); `total_revenue_naira` = NGN/100;
  `total_payments` counts success payments of all currencies (a count, not money).

## Real request/response pairs (TestClient, CAPTURE_DIR; ids are test-run UUIDs, no real data)

Raw files: `.superpowers/sdd/2026-11-08-dual-currency-billing/captures-task-11/*.json`. Error bodies are
`{"detail": {"code", "message"}}` (same envelope as the Task 8/10 endpoints).

### POST /api/v1/platform/subscriptions/{tenant_id}/billing-currency  - 200, live Paystack subscription cancelled at period end

Status 200. Request body: `{"currency": "USD", "reason": "Customer moved abroad"}`

```json
{
  "tenant_id": "6a323af8-16d5-4c14-bbda-641481f5ad0d",
  "billing_currency": "USD",
  "billing_currency_locked_at": "2026-11-08T23:05:20.524526+01:00",
  "cancelled_subscription": true,
  "subscription_ends_at": "2026-11-28T22:05:17Z"
}
```

### POST .../billing-currency - 200, no live subscription (cancelled_subscription false, no period end)

Status 200. Request body: `{"currency": "USD", "reason": "Customer moved abroad"}`

```json
{
  "tenant_id": "6324022f-e831-42ed-8c61-669db9e70fd8",
  "billing_currency": "USD",
  "billing_currency_locked_at": "2026-11-08T23:05:22.459959+01:00",
  "cancelled_subscription": false,
  "subscription_ends_at": null
}
```

### POST .../billing-currency - 400 currency_unchanged

Status 400. Request body: `{"currency": "NGN", "reason": "Customer moved abroad"}`

```json
{
  "detail": {
    "code": "currency_unchanged",
    "message": "The tenant already bills in this currency."
  }
}
```

### POST .../billing-currency - 502 provider_error (nothing changed)

Status 502. Request body: `{"currency": "USD", "reason": "Customer moved abroad"}`

```json
{
  "detail": {
    "code": "provider_error",
    "message": "Payment provider error"
  }
}
```

### POST .../billing-currency - 409 subscription_changed (a checkout settled during the provider call)

Status 409. Request body: `{"currency": "NGN", "reason": "Customer moved abroad"}`

```json
{
  "detail": {
    "code": "subscription_changed",
    "message": "The subscription changed while this request was processed. Review the tenant and try again."
  }
}
```

### GET /api/v1/platform/subscriptions/billing-flags (default status=open)

Status 200. Request body: `null`

```json
[
  {
    "id": "276eb6d4-3c95-439c-8a26-66c68d73f694",
    "tenant_id": "33c75685-6422-4970-82a2-2ed2fc2e35e1",
    "tenant_name": "t-9ee055ba",
    "reason": "non_ng_card_on_naira",
    "card_country": "US",
    "status": "open",
    "payment_reference": "ref_0447a81db3cc",
    "created_at": "2026-11-07T23:05:17+01:00",
    "reviewed_by": null,
    "reviewed_at": null,
    "resolution": null
  },
  {
    "id": "8cae6f48-665c-4f37-9a84-7d04bc8498cc",
    "tenant_id": "a12408bd-0693-43d4-8df5-135c65292556",
    "tenant_name": "t-b0d7167e",
    "reason": "non_ng_card_on_naira",
    "card_country": "GB",
    "status": "open",
    "payment_reference": null,
    "created_at": "2026-11-06T23:05:17+01:00",
    "reviewed_by": null,
    "reviewed_at": null,
    "resolution": null
  }
]
```

### POST /api/v1/platform/subscriptions/billing-flags/{flag_id}/resolve - 200

Status 200. Request body: `{"resolution": "Checked: genuine customer abroad"}`

```json
{
  "id": "276eb6d4-3c95-439c-8a26-66c68d73f694",
  "tenant_id": "33c75685-6422-4970-82a2-2ed2fc2e35e1",
  "tenant_name": "t-9ee055ba",
  "reason": "non_ng_card_on_naira",
  "card_country": "US",
  "status": "resolved",
  "payment_reference": "ref_0447a81db3cc",
  "created_at": "2026-11-07T23:05:17+01:00",
  "reviewed_by": "a52a3aeb-c106-4c86-bb41-074cc69a63aa",
  "reviewed_at": "2026-11-08T23:05:28.703959+01:00",
  "resolution": "Checked: genuine customer abroad"
}
```

### POST .../billing-flags/{flag_id}/resolve - 409 already_resolved

Status 409. Request body: `{"resolution": "second note"}`

```json
{
  "detail": {
    "code": "already_resolved",
    "message": "This billing flag has already been resolved."
  }
}
```

### GET /api/v1/platform/subscriptions/{tenant_id}

Status 200. Request body: `null`

```json
{
  "tenant_id": "a467e795-11ec-4ee7-aba5-6b5e593ace64",
  "tenant_name": "t-aec76868",
  "subscription_tier": "professional",
  "subscription_status": "active",
  "billing_cycle": "monthly",
  "trial_ends_at": null,
  "subscription_starts_at": "2026-10-29T23:05:17+01:00",
  "has_overrides": false,
  "override_fields": [],
  "billing_currency": "USD",
  "billing_provider": "flutterwave",
  "billing_currency_locked": true,
  "recent_changes": [],
  "total_payments": 3,
  "total_revenue_naira": 45000.0,
  "revenue_by_currency": {
    "USD": 1500,
    "NGN": 4500000
  }
}
```

### GET /api/v1/platform/tenants - one row

Status 200. Request body: `null`

```json
{
  "name": "t-acf5fff9",
  "display_name": "Admin Currency Test",
  "description": null,
  "long_description": null,
  "support_headline": null,
  "support_subheadline": null,
  "support_hours": null,
  "support_response_time": null,
  "support_footer_note": null,
  "is_publicly_listed": false,
  "is_featured": false,
  "status": "active",
  "id": "0703c10a-f07f-4387-84d3-4771aad3726c",
  "public_slug": null,
  "subscription_tier": "professional",
  "subscription_status": "active",
  "billing_cycle": "monthly",
  "trial_ends_at": null,
  "billing_currency": "USD",
  "billing_provider": "flutterwave",
  "created_at": "2026-11-08T23:05:30.611286+01:00",
  "updated_at": "2026-11-08T23:05:30.611286+01:00",
  "category": null
}
```

## Concerns / for the Opus review

1. Paystack code source: the brief says "stored provider_subscription_id" but Paystack tenants never have it set in
   this codebase; I read the tenant's own latest success `payment_transactions.subscription_code`. If a tenant
   re-subscribed and the newest success row has no code yet, the older code is used (the override then cancels an old,
   probably already-disabled subscription and `not_found` is not reported). Confirm this is acceptable.
2. `TenantResponse` / `TenantListResponse` are shared with tenant-facing endpoints (`GET/PUT /tenant`,
   deprecated `/tenants`), so those now also show `billing_currency` and `billing_provider` (additive).
3. `EnhancedAuditService.log_action` commits internally, so the audit failure case is "nothing written" but a provider
   cancel already happened (inherent to any provider-then-DB order).
4. Unverified live: Paystack `get_subscription` returning `email_token` and `status` values `cancelled`/`non-renewing`
   (shape from Paystack docs and the existing service, no sandbox call made); Flutterwave non-active status words as in Task 10.
5. Race test is single-session (hook mutates the tenant mid-provider-call), not a two-connection concurrency test.


## Fix round 1 (commit 6234480, on top of 64f8777; not pushed, no trailers)

Red first: after adding the new tests, `43 failed, 66 passed` (the passes are cases the old behaviour already
satisfied). Green after the fix: `tests/billing/test_admin_currency.py` 109 passed.

1. Critical, Paystack override is now END OF PERIOD (`currency.py` `_scheduled_end`). Order: an end already scheduled in
   the future stays; `past_due` ends now/`canceled`; else the Paystack `next_payment_date` from the `get_subscription`
   we already fetch (parsed defensively: None, "", garbage, a number or a past date all fall through); else the first
   `starts + k*period` boundary after now (k>=1). "Ends now/canceled" also when the provider says the subscription was
   ALREADY stopped and the tenant's last successful Paystack payment (`paid_at`, else row creation) is older than one
   period. The next-payment/roll rules apply to Paystack tenants whether or not a cancel call happened (no stored code,
   ambiguous, held). Flutterwave/USD keeps the old rule (its renewals move `subscription_starts_at`).
   Tests: starts 95 days ago + ends NULL + active -> stays `active`, end in the future (next_payment_date used; 5
   unusable values fall back to `start + 120d`; annual 400 days -> `start + 730d`; no stored code); past_due -> ends now;
   stopped + old payment -> ends now; stopped + recent payment -> rolled boundary.
   Existing tests whose expectation I had to correct: NONE. `test_override_open_ended_overdue_period_ends_now` is a
   USD/Flutterwave tenant and still expects "ends now / canceled".
2. Critical, Paystack cross-tenant guard before any provider call (`_paystack_conflict`): (a) another tenant's payment row
   (any status) with the same `subscription_code` -> `provider_cancel = held_by_other_tenant`; (b) this tenant's source
   row `customer_code` also on another tenant's SUCCESS payment -> `ambiguous_customer`. Both: nothing cancelled,
   `cancelled_subscription: false`, `logger.error` with tenant id only (no customer code), override still applied.
   (c) after `get_subscription`, a response customer code (object `customer.customer_code` or a string) that differs
   from the row's -> `ProviderError` -> 502, nothing changed, no cancel call; absent/empty customer in the response, or
   no customer code on our row -> check skipped. The conflict result is part of the lock snapshot (re-evaluated under
   the row lock).
   Tests: shared code, one payer funding two tenants, the other tenant's FAILED payment does not block, mismatch 502,
   matching object / matching string / absent / empty object proceed. The Flutterwave held-by-other test is unchanged.
3. Important, `OverrideNotRecordedError`: when anything in the write/commit/audit phase fails AFTER a successful provider
   cancel, `db.rollback()`, `logger.error` (tenant id and exception class only; "retry the override"), HTTP 500
   `{"code":"override_not_recorded_retry","message":"..."}` (fixed text). Without a cancel the original exception
   propagates (generic 500). Test forces `EnhancedAuditService.log_action` to raise, checks nothing was written and the
   provider was called once, then retries: 200, still ONE provider cancel (the provider now reports `non-renewing`),
   history + audit rows written. Test-infra note: in this fixture `db_session.rollback()` rolls back the OUTER
   transaction (it would delete the test's own rows), so these two tests use a `savepoint_rollback` fixture that makes
   rollback undo only the work after arming; production behaviour is unaffected.
4. Minor, `app/services/billing/provider_status.py` (`is_subscription_stopped(provider, subscription)`): Flutterwave only
   `cancelled`/`canceled`; Paystack `non-renewing`, `cancelled`, `canceled`, `complete` (+ `completed`, which Paystack's
   docs use; a superset of the brief); case/whitespace-insensitive; missing/unreadable/unknown provider -> False. Used by
   the override (Paystack pre-cancel check and the Flutterwave failed-cancel fallback) and by
   `SubscriptionService._usd_subscription_is_inactive` (Task 10), which previously treated ANY non-"active" status as
   cancelled. Behaviour change to note for Task 10: `inactive`/`expired`/`paused` now mean "not proven cancelled" (502),
   not "stopped". Existing Task 10 tests (`cancelled` -> ok, `active` -> 502, `None` -> 502) pass unchanged. New tests:
   helper table (19 cases + unreadable payloads), override fallback with 6 statuses, the Task 10 method with 6 statuses
   and an unreadable provider.

Command (scratch Postgres 55492): `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py
tests/services/test_webhook_charge_success_idempotent.py tests/services/test_subscription_tier_sync_respects_manual_override.py
tests/services/test_capability_override_bypass_clears_flags.py tests/entitlements/test_tier_sync.py --no-cov -q`
-> 488 passed. `ruff check app/ tests/billing` clean; `black --check app/ tests/billing` clean. Mutation checks
(restored): disabling the conflict guard fails the two guard tests; disabling `next_payment_date` fails the
next-payment test.

Real response (new), override 500 not recorded, request `{"currency": "USD", "reason": "Customer moved abroad"}`
(`captures-task-11/override_500_not_recorded.json`):

```json
{
  "detail": {
    "code": "override_not_recorded_retry",
    "message": "The payment provider subscription was cancelled but the change could not be saved. Retry the override."
  }
}
```

Concerns: (1) the "genuinely over" test uses our own last-payment time, since Paystack's post-disable
`next_payment_date` shape is unverified on the sandbox (labelled). (2) `held_by_other_tenant` on a Paystack code now
also fires on any other tenant's payment row with the same code, whatever its status.

## Fix round 2 (commit below, on top of 6234480; not pushed, no trailers)

Red first: `2 failed` (old-only-payment-row retry with `non-renewing`; response must not reload the tenant after the commit).
Green: `tests/billing/test_admin_currency.py` 111 passed; fast suite (same command as round 1) 490 passed; ruff and black clean.

1. Important, removed the "last payment older than one period" rule (`_latest_paid_at` and `_ProviderOutcome.already_stopped`
   deleted). Paystack renewals create no payment rows, so it could cut off a paying tenant. `_scheduled_end` for Paystack is now:
   future scheduled end kept; `past_due` -> ends now/`canceled`; else `next_payment_date` if after now; else the rolled
   `starts + k*period` boundary after now; status unchanged even when the provider reports the subscription stopped.
   A tenant already `canceled` by the `subscription.disable` webhook keeps the end that webhook scheduled (first rule; a canceled
   tenant with no future end is not "live", so the override never reaches this code for it).
   Tests: the round-1 test `test_override_paystack_stopped_and_period_genuinely_over_ends_now` encoded the removed rule and was
   REPLACED (the only existing test whose expectation changed) by `test_override_paystack_old_only_payment_row_does_not_end_access`
   (parametrised `non-renewing` and `expiring`; the only payment row is 95 days old, no usable date: status stays `active`,
   `ends_at` = rolled future boundary, no second provider cancel for `non-renewing`).
2. Minor, `test_override_failure_without_a_provider_cancel_is_the_generic_500` now actually arms `savepoint_rollback()` (round 1 left
   it unarmed because my edit did not match) and asserts the tenant, `billing_currency_locked_at` and history are untouched.
3. Minor, the return dict no longer reads `locked.*` after the commit: `billing_currency_locked_at` is the `now` that was written.
   Test `test_override_response_does_not_reload_the_tenant_after_the_commit` makes `log_action` commit and then delete the row and
   expire the session; before the fix the override answered 500 (ObjectDeletedError), now 200.

Concern: `EnhancedAuditService.log_action` itself refreshes the audit row after its commit; a failure there is still reported as
`override_not_recorded_retry` (when a provider cancel happened) although the data was committed. A retry is safe (idempotent).
