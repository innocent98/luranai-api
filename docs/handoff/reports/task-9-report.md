# Task 9 report: Flutterwave webhook

Commit: `e125e3cd72b009d270bd619d5f9266c2680dc199` (on `feature/dual-currency-billing-wt`, base 8098767, not pushed). One commit; plain message, no trailers.

## Status
DONE. Opus review pending (money path).

## TDD evidence
- Baseline before any change: `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py --no-cov -q` = 235 passed.
- Red: tests written first; `tests/billing/test_flutterwave_webhook.py` = 45 failed, 2 passed (route did not exist; the 2 passes were `test_paystack_route_unchanged` and a pre-route case).
- Refactor step (extract `settle_pending_flutterwave_charge`): the 235 existing tests stayed green untouched.
- Green: webhook file 48 passed. Mutation check: changing the renewal ambiguity guard `!= 1` to `< 1` made `test_renewal_ambiguous_email_skipped` fail (restored).
- Final: same fast command as the baseline = **283 passed** (235 + 48). `ruff check app/ tests/billing` clean; `black --check app/ tests/billing` clean. `tests/referral/test_payout_webhook.py` (touches webhooks.py) 5 passed.

## What changed
| File | Change |
|---|---|
| `app/services/billing/checkout.py` | Extracted the settle half of `complete_checkout` into `settle_pending_flutterwave_charge(db, provider, transaction, charge, *, actor_name)`. Behaviour-preserving (mismatch refusal, tenant lock after the row lock, `credit_is_valid` at `paid_at`, stored e-mail read before settle, `void_other_credited_pending`, commit before swap, second commit, referral notice). `complete_checkout` calls it with `actor_name="Flutterwave checkout"`; the webhook with `"Flutterwave webhook"`. |
| `app/services/billing/flutterwave_webhooks.py` (new) | `FlutterwaveWebhookService(db, provider).handle(event, data)`. |
| `app/api/v1/endpoints/webhooks.py` | New `POST /flutterwave` route (`webhook_rate_limit`); Paystack route untouched. |
| `tests/billing/test_flutterwave_webhook.py` (new) | 48 tests on Postgres `pg_client`. |

## Behaviour
- Endpoint: `verif-hash` checked via `provider.verify_webhook(raw_body, headers)` before parsing (401 `{"error":"Invalid signature"}`; unset hash rejects all). Bad JSON 400 `{"error":"Invalid JSON"}`; non-object body or missing/over-long `event` 400 `{"error":"Missing event type"}`; unknown event 200 `{"status":"ignored"}`; any exception -> `db.rollback()` + 500 `{"status":"error","message":"Event processing failed; retry"}` (only the exception type name is logged).
- Responses are constant dicts: `processed`, `already_processed`, `skipped`, `ignored`. No payload data is ever echoed (test).
- `charge.completed`: payload `id` must be 1-20 digits (else skipped, no provider call); `provider.verify(id)` ALWAYS runs first; then only the verified charge is used. Existing (flutterwave, provider_transaction_id) row of any status -> `already_processed`.
  - Row found by `reference == charge.reference` (initial checkout): row locked FIRST (`refresh(with_for_update)`), then `settle_pending_flutterwave_charge`. `CheckoutMismatch` (amount/currency/ref/status mismatch, stale credit, cancel-of-new-subscription via stored e-mail only, other-tenant-id guard) -> 200 `skipped`. `CheckoutSettleError`/`ProviderError` propagate -> 500 (row left pending, retryable). Row not pending (already settled by another charge / earlier refused) with a paid charge -> `logger.error` ids + skipped. Verified `pending`/`failed` charge on a pending row -> row stays pending (customer may retry under the same tx_ref), skipped.
  - No row for that reference -> renewal: non-USD / pending / no e-mail -> skipped + error; candidate tenants = `billing_provider == "flutterwave"` whose LATEST successful flutterwave payment e-mail equals the verified charge e-mail case-insensitively; not exactly one -> skipped + `logger.error` (ids/counts only). One -> tenant row locked, existing id re-checked under the lock, new row `flw_<id>` (tier/cycle = tenant's current, amount/currency from the verified charge) inserted inside a savepoint (the unique index is the backstop; IntegrityError -> `already_processed`), amount != plan price -> `logger.error` then settle anyway, `settle_successful_charge` + `void_other_credited_pending` in one savepoint, commit, referral notice. Failed renewal: row stored as `failed` ("Renewal charge failed"), tenant `past_due` (only from `active`), commit, then `send_payment_failure_notification` in try/except.
- `subscription.cancelled`: tenant by recorded `provider_subscription_id == data.id` (exactly one) else by the e-mail mapping (exactly one); `data.customer.email` (falls back to `customer_email`). Under the tenant lock: replay (id NULL and `subscription_ends_at` set) -> skipped; payload id differs from the tenant's recorded id (an older plan we replaced on upgrade) -> skipped; else `subscription_ends_at = starts_at + period_length(cycle)` if future else now, status unchanged, id cleared, history `action="cancellation"`, `changed_by_type="webhook"`, `changed_by_name="Flutterwave Webhook"`.
- `chargeback*` / `charge.dispute*`: payment found by `transaction_id`, then `tx_ref` (also inside a nested `transaction` object), last resort `data.id`; `referral_rewards.record_dispute(db, tenant_id)` + commit; unknown payment -> skipped + error.

## Real request/response pairs (TestClient, placeholder ids; files in `captures-task-9/`)
```
401 bad hash       POST /api/v1/webhooks/flutterwave  header verif-hash: wrong
  {"event":"charge.completed","data":{"id":7001}}                  -> 401 {"error":"Invalid signature"}
200 processed      {"event":"charge.completed","data":{"id":7001}}  -> 200 {"status":"processed"}
200 replay         {"event":"charge.completed","data":{"id":7001}}  -> 200 {"status":"already_processed"}
200 skipped        {"event":"charge.completed","data":{"id":7100}}  -> 200 {"status":"skipped"}   (renewal e-mail matches two tenants)
200 cancelled      {"event":"subscription.cancelled","data":{"id":4242,"customer":{"email":"owner@example.com"}}}
                                                                    -> 200 {"status":"processed"}
500 (tests only)   settle raising / provider verify failing         -> 500 {"status":"error","message":"Event processing failed; retry"}
```
Captured with `CAPTURE_DIR=.superpowers/sdd/2026-11-08-dual-currency-billing/captures-task-9` (the `webhook_*.json` files).

## Not live-verifiable (sandbox) / assumptions to mark in the FE guide and SOP
- The `subscription.cancelled` payload shape (`data.id` = subscription id, `data.customer.email`) and the chargeback/dispute event names and fields are from the brief, not a live capture. Both `customer.email` and `customer.customer_email` are accepted.
- The renewal `charge.completed` tx_ref/e-mail shape and `status` values were not seen live.
- `chargeback*` / `charge.dispute*` cannot be triggered in the sandbox.
- Ends of period set by cancellation exclude the 3-day USD grace that settlement adds (brief: starts + period).

## Operate / roll back
Set `FLUTTERWAVE_WEBHOOK_HASH` and register `{BASE_URL}/api/v1/webhooks/flutterwave` with the same "secret hash" in the Flutterwave dashboard. Unset hash = every call 401. Rollback: revert the commit (no migration, no config added). The extraction in `checkout.py` is covered by all 235 pre-existing tests.

## Concerns / follow-ups
1. Failed renewal sets `past_due` only when the tenant is `active` (brief said unconditional); avoids resurrecting canceled/expired tenants. Reviewer may overrule.
2. Cancellation by e-mail is only a DB end-of-period write (never a provider cancel), and stale-id events are ignored; when the swap lookup never recorded an id (NULL) a cancellation event is treated as a replay and ignored (known gap carried to Task 10 cancel-time lookup).
3. Out-of-order renewals (an older charge delivered after a newer one) would move `subscription_starts_at` backwards; not guarded (unlikely, 30+ days apart).
4. Renewal mapping keys on the payer e-mail by design (ruling 6); an ambiguous or missing match is skipped + logged for manual reconcile.
5. Dispute fallback to `data.id` may be the dispute id, not the transaction id; worst case holds a reward conservatively (admin releases).

---

## Fix round 1

Commit: see `git log` (fix(billing): Flutterwave webhook rejects underpaid and unprovable renewals ...), on top of e125e3c. Files: `app/services/billing/flutterwave_webhooks.py`, `tests/billing/test_flutterwave_webhook.py`. No push.

| # | Fix | Where / test |
|---|---|---|
| 1 | Underpaid renewal (overrides the brief): expected = plan price for tier/cycle in USD (enterprise: tenant's latest successful Flutterwave payment amount). `amount < expected` -> row stored `failed` ("Renewal amount below plan price"), committed, `logger.error` (tenant id + transaction id), 200 `skipped`, period/tier untouched. `amount > expected` -> settles, logs the difference. Expected unknown -> skipped + error (fail closed). | `_expected_amount`, `_renewal_charge`; tests `test_renewal_underpaid_*`, `test_renewal_overpaid_*`, `test_renewal_enterprise_*`, `test_renewal_with_an_unknown_expected_price_fails_closed`; equal amount is covered by the existing renewal tests. |
| 2 | Reused tx_ref: the row matched by reference is `success` with a different `provider_transaction_id` -> renewal for `row.tenant_id` (no e-mail mapping, same amount and past_due rules). | `_initial_charge`; `test_reused_tx_ref_*`. |
| 3 | After the row lock, `row.provider_transaction_id == charge.transaction_id` -> `already_processed`, no error log. | `test_initial_charge_settled_under_the_lock_by_this_same_charge_is_already_processed` (pre-check patched to simulate the interleaving). |
| 4 | Failed verified charge -> `past_due` only if amount == expected, tenant has a recorded `provider_subscription_id`, status `active`, and, when `charge.raw` carries a plan id (`plan`/`payment_plan`, top level or under `data`, int/str/object with `id`), it equals `provider.plan_id(tier, cycle)`. Otherwise skipped with an error log (ids and a constant reason only; no row, no notice). | `_failed_renewal`, `_failed_charge_rejection`, `_payment_plan_id`; tests for each condition (amount, no_subscription_id, past_due, canceled, plan, nested_plan) and for absent/null/matching plan ids. |
| 5 | Out-of-order renewal: `charge.paid_at` earlier than the tenant's `subscription_starts_at` -> row recorded `success`, history `action="renewal_out_of_order"` (payment_reference = row reference), period NOT moved, no referral/void step. | `_record_out_of_order`; `test_out_of_order_renewal_is_recorded_without_moving_the_period`. |
| 6 | subscription.cancelled: tenant has a recorded `provider_subscription_id` and the payload carries no id (or a different one) -> ignored with a warning (ids only). A matching id behaves as before. | `test_subscription_cancelled_without_an_id_is_ignored_when_the_tenant_has_one`; two existing cancel tests now send `id` 4242; the ambiguity test now asserts the "matched N tenants" log. |
| 7 | Disputes: the fallback to `data.id` is dropped; only `transaction_id` and `tx_ref` (also under a nested `transaction`) map. Unmapped -> `logger.error("... unmapped dispute ...")` and 200 `skipped`. `flw_ref` is not mapped because we store no Flutterwave reference to match it against. | `test_dispute_event_never_maps_by_the_events_own_id`. |

TDD: 15 of the 20 new/changed tests failed first (red run: 15 failed, 53 passed); then 68 passed in the webhook file.

Command: `poetry run pytest tests/billing tests/api/v1/test_subscription_upgrade_direct_removed.py tests/services/test_webhook_charge_success_idempotent.py tests/referral/test_payout_webhook.py --no-cov -q` = **308 passed** (283 before + 20 new + 5 referral payout webhook; webhook file 68). `ruff check app/ tests/billing` and `black --check app/ tests/billing` clean.

New real request/response pairs (TestClient, placeholder ids; `captures-task-9/`):
```
200 skipped, underpaid renewal   {"event":"charge.completed","data":{"id":7100}}  -> 200 {"status":"skipped"}
   (verified $15 charge for a Professional tenant; row flw_7100 stored failed "Renewal amount below plan price"; period unchanged)
200 skipped, cancel without id   {"event":"subscription.cancelled","data":{"customer":{"email":"owner@example.com"}}}
                                                                                  -> 200 {"status":"skipped"}
   (tenant has a recorded provider_subscription_id; nothing changes)
```
Other new skips (failed charge not provably the tenant's renewal, unmapped dispute) return the same constant `{"status":"skipped"}` body.

Concerns:
1. A failed-charge skip stores no row, so a replay re-verifies each time (cheap, idempotent, but not deduplicated by `already_processed`).
2. Enterprise expected amount = latest successful Flutterwave payment; if that payment was a credited first charge the next renewal would be judged against it.
3. Dispute events whose only identifier is `flw_ref` or the dispute's own `id` are now skipped and need a manual reward hold (the error log says so).
