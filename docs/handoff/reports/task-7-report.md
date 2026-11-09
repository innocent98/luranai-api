# Task 7 report
Files: billing/settlement.py (new), billing/currency.py (+confirm_billing_currency), webhook_handler_service.py (additive hooks, create_transaction currency/provider kwargs, _create_referral_reward delegates), tests/billing/test_settlement.py (13 tests).
Paystack hooks sit at the end of the upgrade try-block in their own try/except (provider, NGN confirm, card-country flag); flow/idempotency/history/referral untouched.
settle_successful_charge: upgrade failure PROPAGATES (caller must rollback; tx stays pending) unlike Paystack which swallows. No commit inside.
Flag: earliest success by paid_at then created_at, excludes self, SAVEPOINT, IntegrityError -> None; country normalised via normalize_country (invalid/empty -> no flag).
Tests: settlement + idempotent 17 pass. tests/referral+billing: 664 pass, 19 fail; sampled failure (marketer_auth rate limit) is due to no Redis on localhost:6379 (env), not verified for all 19.
Implementation was written before tests (not strict RED-first).

## Fix round 1
- subscription_service: keyword-only `commit: bool = True` on `upgrade_subscription` and `_update_capabilities_for_tier` (False => flush, no refresh); defaults unchanged. Settlement uses `commit=False`; docstring corrected (atomic, propagates, caller decides; deterministic failures recorded + 200).
- Flag earliest-success query now restricted to NGN rows (first Naira charge). Test: USD first, then NGN GB card => flagged.
- Paystack handler: after lock + replay check, skips `{"status":"skipped","message":"Not a Paystack transaction"}` (logger.error, ids only, commit to release lock) when provider != paystack or data.currency present and != transaction.currency; confirm_billing_currency uses transaction.currency.
- customer_email: `charge.customer_email or transaction.customer_email`.
- New tests: atomic rollback (savepoint unit rolled back => pending, trial, no history), same-unit status+ends_at, upgrade failure propagates, both skip cases + matching currency, raising flag helper keeps history (settle and Paystack).
- Ran: pytest settlement + idempotent + 4 upgrade_subscription-calling test files: 47 passed; ruff and black clean.
