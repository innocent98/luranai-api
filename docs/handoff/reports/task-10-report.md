# Task 10 report: USD cancel + end-of-period downgrade

Status: DONE (local branch `feature/dual-currency-billing-wt`, nothing pushed). Base 762496d.

## Commits (plain messages, no attribution lines; verified with `git log --format=%B | grep -ci`)
| SHA | Subject |
|---|---|
| 66f876d | fix(billing): Flutterwave webhook polish (items a-d) |
| 4b03864 | fix(billing): flag out-of-order renewals, floor their amount, exclude them from expectations and e-mail mapping (item e, coordinator message mid-task; kept as its own commit, amended once to include a log-arithmetic guard) |
| 5e8fc50 | fix(billing): log the bound subscription id, make the other-tenant guard shared, keep the 409 when the sibling check fails (carried Task 8 minors) |
| ccadb30 | feat(billing): USD cancel stops Flutterwave renewals; USD downgrade at period end |

## TDD evidence (failing first, then green)
| Step | Before | After |
|---|---|---|
| Webhook polish a-c (+ enterprise filter) | 5 new tests failed, 68 passed | 73 passed |
| Item e (flag, floor, exclusions) | 4 failed, 72 passed | 76 passed |
| Task 8 minors | 2 new tests failed, 85 passed | 87 passed |
| Task 10 `tests/billing/test_usd_cancel_downgrade.py` | 22 failed, 7 passed | 29 passed |

Baseline before any change: 303 passed (`tests/billing` + the two named files).

Final fast checks (scratch Postgres 55492):
`poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py tests/services/test_subscription_tier_sync_respects_manual_override.py --no-cov -q` -> **344 passed**.
`poetry run ruff check app/ tests/billing` clean; `poetry run black --check app/ tests/billing` clean (376 files).
No existing test exercised the cancel/downgrade endpoints, so NGN behaviour is pinned by the new `test_ngn_cancel_unchanged`, `test_ngn_cancel_immediate_unchanged`, `test_ngn_downgrade_unchanged`.

## What changed
Commit 1 (webhook, `app/services/billing/flutterwave_webhooks.py`):
- a. Out-of-order check now runs before the underpaid check (late legitimately-paid old-plan renewal = success row, period untouched).
- b. Enterprise expected amount filters `tier == "enterprise"` and the tenant's billing cycle; no match = fail closed.
- c. FAILED charge reached through the reused-tx_ref branch is reconcile-only (log ids + `skipped`, never `past_due`); that branch never applies to `flw_` rows.
- d. Overpaid test asserts `"is 100 above the plan price"` instead of a bare `"100"`.
- e. (coordinator) Out-of-order success rows carry `paystack_data = {"out_of_order": true}` (no new status value); `_expected_amount` and both `_tenants_for_email` queries exclude flagged rows (tests for both). An out-of-order charge below the Lite-monthly USD price (catalog, fail closed if unreadable) is stored `failed` with the existing underpaid error and returns `skipped`; the period never moves.

Commit 3 (`checkout.py`): `held_by_other_tenant` is public; `_swap_provider_subscription` logs the bound new id (`logger.info`, ids only); logging test renamed to `test_swap_failure_logs_the_old_id_and_no_emails` plus new `test_swap_logs_the_new_subscription_id_it_binds`; `_sibling_settled_since_credit` wrapped in try (rollback, fail closed = no auto-cancel, 409 kept; test); untrue comment about "stored e-mail" lookup corrected.

Commit 4 (Task 10):
- `SubscriptionService.cancel_usd_subscription(tenant, reason, user_id, user_email, *, action, extra_metadata)` in `app/services/subscription_service.py`. Order: validate, read/lookup, provider cancel, then lock the tenant `FOR UPDATE` + `populate_existing`, re-check status, write, commit (lock never spans a provider call; a changed status releases the lock with a commit and returns 400).
- Id resolution: recorded `provider_subscription_id`, else `find_subscription_id(authenticated user e-mail, plan_id)`; never an id another tenant holds (`checkout.held_by_other_tenant`, imported lazily because `checkout` -> `webhook_handler_service` -> `subscription_service` is circular). Nothing found: no 502, end-of-period still recorded, history `provider_cancel="not_found"`, `logger.error` with tenant id only, response `provider_cancel: "not_found"` and a message telling the customer to contact support if still charged. Lookup/cancel provider failure: `ProviderError` -> 502 `provider_error`, nothing changed.
- `subscription_ends_at = starts + period_length(cycle)`, status and tier kept, id cleared, history `event_metadata` = provider, provider_cancel, immediate=false, ends_at, billing_cycle, period_start. If the paid period is already over: status `canceled`, ends now.
- Repeat cancel for the same period is a no-op (history pins `period_start`; a prior `not_found` retries the lookup).
- Downgrade: after the shared tier/direction/data-limit validation, `_downgrade_usd` calls `cancel_usd_subscription(action="downgrade_scheduled", extra_metadata.target_tier...)`; tier stays; target must be lite/professional/growth (trial rejected 400 for USD only). Response adds `effective_at`, `checkout_required`, `next_billing_amount` (cents), `next_billing_currency`; `next_billing_amount_kobo` is `None` for USD.
- Schemas: `SubscriptionCancelResponse.provider_cancel` (null for NGN); `SubscriptionDowngradeResponse` new additive fields; for NGN a validator copies kobo into `next_billing_amount` and the currency defaults to `"NGN"` (NGN service code untouched, NGN values unchanged, only new fields appear).
- Endpoints: cancel branches on `tenant.billing_provider == "flutterwave"` before the untouched NGN block; both endpoints map `ProviderError` to 502 (the generic `except Exception` would have made it a 500).

## Real request/response pairs (TestClient, placeholder values; files in `captures-task-10/`)
USD cancel 200 (`usd_cancel_200.json`):
```json
{"request": {"reason": "Too expensive", "immediate": false},
 "status_code": 200,
 "response": {"message": "Subscription will be canceled on 2026-11-28", "status": "active",
  "ends_at": "2026-11-28T21:46:41Z", "refund_eligible": false,
  "can_reactivate_until": "2026-11-28T21:46:41Z", "provider_cancel": "ok"}}
```
USD cancel not found (`usd_cancel_not_found.json`):
```json
{"request": {"reason": "closing"}, "status_code": 200,
 "response": {"message": "Subscription will be canceled on 2026-11-28. We could not find your subscription with our payment provider. If you are still being charged, please contact support so renewals can be stopped.",
  "status": "active", "ends_at": "2026-11-28T21:46:41Z", "refund_eligible": false,
  "can_reactivate_until": "2026-11-28T21:46:41Z", "provider_cancel": "not_found"}}
```
USD cancel 502 (`usd_cancel_502.json`):
```json
{"request": {"reason": "x"}, "status_code": 502,
 "response": {"detail": {"code": "provider_error", "message": "Payment provider error"}}}
```
USD downgrade 200 (`usd_downgrade_200.json`):
```json
{"request": {"tier": "lite", "reason": "Reducing costs"}, "status_code": 200,
 "response": {"success": true,
  "message": "Your plan will change to lite when your current period ends on 2026-11-28. Until then you keep professional.",
  "previous_tier": "professional", "new_tier": "lite",
  "next_billing_date": "2026-11-28T21:46:41Z", "next_billing_amount_kobo": null,
  "next_billing_amount": 1500, "next_billing_currency": "USD",
  "effective_at": "2026-11-28T21:46:41Z", "checkout_required": true, "warnings": []}}
```
NGN cancel unchanged (`ngn_cancel_200.json`): same shape as before plus `"provider_cancel": null`; `ends_at` serialises with the DB's local offset (`+01:00`) exactly as before. NGN downgrade (`ngn_downgrade_200.json`): immediate tier change, `next_billing_amount_kobo` int, `next_billing_amount` equal, `next_billing_currency` "NGN", `checkout_required` false, `effective_at` null.
Shapes are real for the app; the Flutterwave side is a fake (no sandbox): the real `PUT /subscriptions/{id}/cancel` response/idempotency and `find_subscription_id` behaviour are UNVERIFIED live.

## Concerns / follow-ups
1. Row-e-mail lookup NOT implemented: user e-mails are encrypted at rest (hash lookup only) and a payment row e-mail is the payer's after settlement, so I could not prove a row e-mail is the tenant's own. Only the authenticated user's e-mail is used (ruling 1 allows this).
2. If the provider cancel succeeds but our commit then fails, a retry calls cancel on an already-cancelled subscription; whether Flutterwave errors on that is unverified (would be a 502 loop until the `subscription.cancelled` webhook records the end).
3. Pre-existing, untouched: the downgrade endpoint's own `HTTPException` (404/402) raised inside its `try` is swallowed by `except Exception` and becomes a 500. Not NGN-safe to change inside this task; worth a separate fix.
4. `cancel_usd_subscription` for an `enterprise` USD tenant with no recorded id cannot compute a provider plan id (`plan_id` raises) and reports `not_found`.
5. Docs not written by me (SOP, checklist, FE guide, spec updates are the lead's Task 15); FE notes: `provider_cancel`, `checkout_required`/`effective_at`, USD cancel ignores `immediate`, `next_billing_amount_kobo` null for USD.
6. Commit 4b03864 was amended once (HEAD at that time, unpushed) to include a `max(..., 0)` guard on the logged difference.

## Fix round 1 (Opus review of ccadb30)
Commits: 83eb483 (item 3, webhook log only), 0c5db49 (items 1, 2, 4, 5). No attribution lines, nothing pushed.

TDD: 10 new tests failed before the code (7 in `test_usd_cancel_downgrade.py` + the item-5 test, 2 in `test_flutterwave_webhook.py`); after: `test_usd_cancel_downgrade.py` + webhook file 121 passed. Several negative tests (Paystack unchanged, cancel error + still active/unreadable => 502, flag-not-raised) passed from the start by design.
Final command: `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py tests/services/test_subscription_tier_sync_respects_manual_override.py --no-cov -q` -> **360 passed**; ruff and black --check clean.

| # | Change | Where |
|---|---|---|
| 1 | `_check_tier_rule(tenant, tier, provider, now)`: on the Flutterwave path lapsed = status in {canceled, expired, past_due} OR `subscription_ends_at <= now`; Paystack branch byte-identical. `has_active_paid_subscription` already treats an ended period as inactive (currency re-derives from country; confirmed, no change). Tests: scheduled-downgrade target buyable after `effective_at` (400 before); cancelled tenant can re-buy the same tier after the period; Paystack active tenant with ended period still refused. | `checkout.py` |
| 2 | On `provider.cancel` failure, `get_subscription(id)`: positive non-"active" status => treated as `ok` and recorded; still active, missing status, or the check raising => 502 nothing changed. `_usd_cancel_already_scheduled` also accepts a webhook `cancellation` row written after the period start (no second provider call, no second history row). Tests for all four cases plus an older-period webhook row not counting. | `subscription_service.py` |
| 3 | `_log_renewal_after_cancel`: `logger.error` (tenant id + provider tx id) when a renewal settles for a tenant with NULL `provider_subscription_id` whose latest history action is `cancellation`/`downgrade_scheduled`; settlement unchanged. Tests assert the log, settlement, and no log without a prior cancel. | `flutterwave_webhooks.py` |
| 4 | Snapshot of `(provider_subscription_id, subscription_starts_at)` before the provider call, compared under the lock; a change => `SubscriptionChangedError`, lock released, nothing written, endpoints answer 409 `{"code": "subscription_changed", "message": "Your subscription changed while we processed this request. Please review it and try again."}` (cancel and downgrade). Tests: id change, period change, downgrade. | service + endpoint |
| 5 | `_downgrade_usd` prices the target before calling cancel; test makes the quote fail and asserts no provider call and no history. | `subscription_service.py` |

Concerns: (a) the "inactive" test assumes Flutterwave reports a status string such as `"cancelled"` on the subscription object; the real value is unverified without a sandbox, and any unexpected/missing status safely keeps the 502. (b) The webhook-row idempotency uses `created_at >= subscription_starts_at` because the webhook's history metadata has no period marker; adding one to the webhook row would make it exact but touches the webhook again.
