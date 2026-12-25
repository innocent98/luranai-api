# payment_transactions.paystack_data: no more readable provider payload

**What shipped:** the app no longer stores the provider webhook payload (customer e-mail and code, card bin/last4/bank/signature, IP) as readable JSON in `payment_transactions.paystack_data`. Internal bookkeeping moves to a whitelisted `billing_meta` column, same-card fraud detection moves to a keyed hash in `card_fingerprint_hash`, and the provider payload is kept only as the stripped, encrypted `paystack_data_encrypted`. A one-off script moves the existing rows and clears the plaintext. Branch `fix/paystack-data-encryption`, PR to `develop` (PR 1 of 2; PR 2 drops the plaintext column once this has soaked in prod).

## Why

The 2026-12-18 prod run of `scripts/rotate_encryption_key.py --verify` passed for all 32 encrypted columns, but one gap stayed (listed as a follow-up in `docs/sop/cd_drop_oneoff_backfills.md`): `WebhookHandlerService.handle_charge_success` did `transaction.paystack_data = data`, so the whole charge.success payload sat in a plain `JSON` column. Prod had 3 such rows. The column was also internal bookkeeping (offer id, upgrade credit, out-of-order flag), so it could not just be nulled. `paystack_data_encrypted` existed but nothing wrote it; the one-off backfill had copied into it and never cleared the plaintext.

## Inventory (every key any code reads from or writes to `paystack_data`)

| Key(s) | Kind | Writer | Reader | Now lives in |
|---|---|---|---|---|
| `offer_id`, `provider_plan_id` | bookkeeping | `billing/checkout.py` (Enterprise checkout, `enterprise.checkout_metadata`) | `billing/enterprise.py` (`has_offer`, `pending_plan_id`, `_lock_offer`), `checkout.py` | `billing_meta` |
| `upgrade_credit_minor`, `credit_period_start`, `credit_old_subscription_id`, `credit_created_at` | bookkeeping | `billing/checkout.py` via `upgrade_credit.credit_metadata` | `billing/upgrade_credit.py`, `billing/settlement.py`, `checkout.py` | `billing_meta` |
| `out_of_order` | bookkeeping | `billing/flutterwave_webhooks.py` (late old-plan renewal) | same file, SQL filter `_not_out_of_order` | `billing_meta` |
| whole `charge.success` `data` (customer e-mail/code, `authorization.*`, `ip_address`, ...) | **PII / sensitive** | `webhook_handler_service.py` charge.success | only `referral/fraud.py` (`authorization.signature`) | stripped copy in `paystack_data_encrypted`; signature as `card_fingerprint_hash` |
| Paystack subscription object (`create_subscription` response, incl. customer and tokens) | **sensitive** | `subscription_service.py` downgrade | nothing | stripped copy in `paystack_data_encrypted` |
| `TransactionRecord.paystack_data` (`schemas/payment.py`) | schema field | none | none (no endpoint returns it) | replaced by `billing_meta` |

No API response exposes any of these columns, so no endpoint shape changed and no FE integration guide needs an update.

## How

| Piece | Decision |
|---|---|
| `billing_meta` (JSON, `none_as_null`) | Closed whitelist `BILLING_META_KEYS` in `app/db/models/payment.py`. A `@validates("billing_meta")` hook on the model rejects any other key (`ValueError` naming the keys, never values), so a provider payload cannot be parked there on any write path, not only through the helper. |
| `card_fingerprint_hash` (`VARCHAR(64)`, indexed) | HMAC-SHA256 of `authorization.signature` (`app/services/billing/payment_data.py`). Key: **`CARD_FINGERPRINT_KEY`, REQUIRED** (>= 32 chars) whenever `ENVIRONMENT` is not one of test/testing/ci/dev/development/local: `Settings` fails at startup with a clear message when it is blank or short (`app/core/config.py`). Only local dev and tests derive a key from `SECRET_KEY`. Deriving it in prod was rejected after review: rotating `SECRET_KEY` would silently blind the fraud check. Also rejected: unkeyed SHA-256 (a leaked table could be brute-forced against known signatures) and keying with `ENCRYPTION_KEY` (the rotation tool changes that key). The card signature is not stored, so fingerprints cannot be recomputed: **rotating `CARD_FINGERPRINT_KEY` means same-card flags only see cards paid afterwards.** No key id is stored next to the hash (not cheap enough to be worth it: it would need a second column and a dual-key lookup). |
| `paystack_data_encrypted` | Written by `record_provider_payload` with `strip_paystack_data`. Allowed keys: `reference, amount, currency, status, plan_code, paid_at, channel, transaction_date` plus, after review, **`id`** (Paystack's transaction id: what support quotes to Paystack in a dispute) and **`gateway_response`** (the short gateway/issuer outcome text, e.g. "Successful" or "Declined": what support needs to explain a failed payment). `fees` stays out (the amount is on the row). Nothing reads this copy for logic. If nothing allowed is present, the column stays NULL. |
| `paystack_data` (expand/contract) | **A provider payload is never written to it again.** It does hold a mirror of `billing_meta` (the non-PII flags only), written by the same model validator that whitelists `billing_meta`, so an older api/worker container or a rolled-back release still finds the flags on pending rows (without it, old code would settle a credited checkout with no credit check, skip the Enterprise offer checks, and count out-of-order rows as the latest payment). The mirror is cleared when a Paystack charge settles (what the old event-replace did). The stacked PR 2 removes the mirror together with the column. `none_as_null=True` so clearing stores SQL NULL, not JSON `null` (older code stored JSON `null`; the script normalises those). |
| Reads (transition) | `get_billing_meta(tx)` returns `billing_meta`, else the whitelisted keys found in legacy `paystack_data`. The fraud check uses the stored hash, else derives it from a legacy plaintext payload. The out-of-order SQL filter coalesces both columns. Readers prefer `billing_meta`; writers write both. So the code is correct before, during and after the migration script runs, and with old and new containers side by side. |
| Settlement | `record_provider_payload` carries any legacy bookkeeping into `billing_meta` before it clears `paystack_data`. One behaviour difference: a Paystack row used to lose its bookkeeping keys at settlement (the event replaced them); now `billing_meta` stays as an audit trail. Nothing reads it for a settled row (replays return at `status == "success"`); the mirror is cleared at that moment. |
| Migration script | `scripts/migrate_paystack_data.py`, see below. |

Alternatives rejected: encrypting `paystack_data` in place (it is queried with `->>` in SQL, and the bookkeeping is not secret); storing the raw signature encrypted (a deterministic lookup needs a hash anyway); a Fernet-encrypted bookkeeping column (the keys are not PII and `_not_out_of_order` must filter in SQL).

## What's involved

| Path | Change |
|---|---|
| `alembic/versions/pay01_billing_meta_card_fp.py` | adds `billing_meta`, `card_fingerprint_hash` + index; downgrade drops them. Schema only. |
| `app/db/models/payment.py` | `BILLING_META_KEYS`, `validate_billing_meta`, two columns, validator, `paystack_data` marked deprecated |
| `app/services/billing/payment_data.py` (new) | fingerprint, `record_provider_payload`, `get_billing_meta`, `set_billing_meta`, legacy fallback |
| `app/services/webhook_handler_service.py` | charge.success uses `record_provider_payload`; `create_transaction(billing_meta=...)` (was `paystack_data=`) |
| `app/services/billing/{checkout,enterprise,upgrade_credit,settlement,flutterwave_webhooks}.py` | write `billing_meta`; read through `get_billing_meta`; SQL flag reads both columns |
| `app/services/subscription_service.py` | downgrade stores the Paystack subscription as the stripped encrypted copy |
| `app/services/referral/fraud.py` | `_shares_card` compares `card_fingerprint_hash` (legacy fallback), `_card_signature` removed |
| `app/core/config.py`, `.env.example` | `CARD_FINGERPRINT_KEY`: required (>= 32 chars) outside dev/test, derived from `SECRET_KEY` only in dev/test |
| `scripts/migrate_paystack_data.py`, `Dockerfile` | the data move; `COPY` line so it is in the image |
| `scripts/rotate_encryption_key.py` | **unchanged**: it discovers columns from the models. `paystack_data_encrypted` and `authorization_code` are already covered; a test now pins that, and states the two new plaintext columns are deliberately outside it (no PII). |

## Verification

| Check | Result |
|---|---|
| Fast checks | `ruff check app/` and `black --check app/` on the pinned 0.8.6 / 24.10.0: clean |
| `tests/billing/test_payment_data.py` (new, 30) | whitelist accepts every key and rejects others (constructor, assignment, helper); fingerprint is keyed, whitespace-insensitive, pepper-dependent; record stores only allowed keys, no PII, hash set, plaintext NULL; legacy bookkeeping carried over; readers work on legacy and new rows; downgrade write path; `test_rollback_compat_*`: a row written by this release, seen through the previous release's reader semantics, still has its credit guard, offer checks and out-of-order flag; the mirror holds only whitelisted keys and is cleared at settlement |
| `tests/test_config_card_fingerprint_key.py` (new) | blank or short key fails at startup for production, staging and unknown environments; dev/test may derive |
| `tests/services/test_webhook_charge_success_idempotent.py` | raw SQL after charge.success: `paystack_data` NULL, encrypted token has no e-mail/IP/last4/signature, decrypted copy = allowed keys only, hash = HMAC of the signature; legacy bookkeeping carried over; replay unchanged |
| `tests/referral/test_fraud_flags.py` (28) | same-card pair flagged, different-card pair not, mixed legacy/new storage flagged, hash used without any payload, key change documented, odd payloads skipped in both storages |
| Write paths | `test_checkout_endpoints` (credit marker), `test_enterprise` (offer id), `test_flutterwave_webhook` (out-of-order), `test_settlement` (`create_transaction` + unknown-key refusal): each asserts `billing_meta` set and `paystack_data IS NULL`. 423 + 201 related billing/referral tests pass |
| `tests/scripts/test_migrate_paystack_data.py` (18, Postgres) | every row kind migrated; encrypted copy is a Fernet token; `updated_at` kept; second run writes nothing; dry-run writes nothing; verify fails then passes (a bookkeeping-only mirror counts as clean); a plaintext row written behind the cursor is caught by the recount (exit 3); unreadable / foreign-key / non-object rows keep plaintext and exit 3; a row that does not round-trip is rolled back; a row the app changed meanwhile is not clobbered; DB errors and crashes print the class only; no payload value in any output; tiny batches |
| Migration | one head `pay01_billing_meta_card_fp`; scratch Postgres 15: empty → `upgrade head`, `downgrade -1`, `upgrade head` all exit 0; `alembic check` reports no diff for the new columns |
| Rehearsal on the migrated scratch DB | 4 rows (2 same-card, 1 credit, 1 JSON null): `--verify` exit 3 (3 plaintext), `--dry-run` exit 0, run exit 0, second run 0 rows, `--verify` exit 0; both same-card rows got the same fingerprint |

Not verified here: the real Paystack/Flutterwave round trip (CI and the staging webhook test cover charge.success; `PaystackService.create_subscription`'s real response was not captured, the test uses a placeholder with the documented fields), and prod data.

## Operate

Order matters. Everything below is for Adebayo to run; nothing was run against staging or prod.

0. **Prerequisite, before this deploys to staging or prod: add `CARD_FINGERPRINT_KEY` to that environment's env file** (`.env` / the encrypted `.env.<env>.enc` for api and worker). Format: 64 hex characters from `openssl rand -hex 32` (any string of 32+ characters is accepted). Use a different value per environment, store it with the other secrets, and **never change it afterwards**. Without it the api and worker refuse to start (a clear `CARD_FINGERPRINT_KEY must be set` error), so the deploy would fail its health check.

1. **Merge to `develop`; staging deploys** (CD runs `alembic upgrade head`, adding the two columns; old and new containers can run side by side).
2. **Staging:** make a test-mode Paystack payment, then confirm the row: `paystack_data` NULL (after settlement), `paystack_data_encrypted` starts `gAAAA`, `card_fingerprint_hash` set. Then rehearse the script (same three commands as prod below).
3. **Promote to `main`; prod deploys the same way.** Wait until every `api` and `worker` container runs the new image (`docker compose -f docker-compose.prod.yml ps`, check start times): an old container would keep writing plaintext.
4. **Prod, from the VPS:**

```bash
R="docker compose -f docker-compose.prod.yml run --rm api"
$R python /app/scripts/migrate_paystack_data.py --dry-run
$R python /app/scripts/migrate_paystack_data.py
$R python /app/scripts/migrate_paystack_data.py --verify
```

   **All three steps are required; do not skip `--verify`.** Expected on prod today (3 rows): dry-run "rows with a plaintext paystack_data: 3 ... failed: 0", run "clear plaintext" equal to the dry-run count and "plaintext payloads still left after the pass (recount): 0", `--verify` exit 0 with "plaintext payloads left: 0". The run walks rows by id, so a row written behind its cursor is missed; the recount at the end of the run catches it (exit 3), and `--verify` is the independent check. Exit 3 lists row ids (never values): investigate those rows, the plaintext was kept. Exit 3 with "changed by the app meanwhile" or a non-zero recount means something still wrote plaintext: find the old container and re-run (idempotent, resumable). Rows holding only bookkeeping keys (pending credited or offer checkouts) are left in place on purpose (no PII: they are the rollback mirror) and are reported as "kept as non-PII mirror".
   **What the checks prove.** `--verify` proves no readable provider payload remains (it does not prove the data moved). It checks "no provider payload left in `paystack_data`, `billing_meta` keys are whitelisted, encrypted copies decrypt and hold only allowed keys". The per-row read-back in the run is what proves movement: each row is written, read back and compared before its plaintext is cleared, and the printed counts (billing_meta / encrypted copy / fingerprint written, plaintext cleared) are the record: save that output in the deploy notes.
5. Re-run `scripts/rotate_encryption_key.py --verify` (still exit 0; it is unchanged).
6. Let it soak, then merge PR 2 (drops the plaintext column).

**Roll back (what is and is not reversible).**
- *Code revert (or an old container running next to new ones):* safe for the flags. New pending rows carry their bookkeeping in both `billing_meta` and the `paystack_data` mirror, and old code reads `paystack_data`, so credit guards, Enterprise offer checks and the out-of-order filter keep working (tests: `test_rollback_compat_*` in `tests/billing/test_payment_data.py`).
- *Not reversible:* the card signature and the rest of the provider payload are gone from every row this release settled and every row the script cleared; old code cannot see them. After a revert the same-card fraud check (old code reads the signature from `paystack_data`) is blind for those rows; it does not block payments. Payload copies survive only in the stripped encrypted column.
- *Do not run the pay01 downgrade* after the script has run: it drops `card_fingerprint_hash` (derived from signatures that no longer exist, so it cannot be rebuilt) and `billing_meta`. Revert the code only and leave the columns.
- *`CARD_FINGERPRINT_KEY`:* set once, never change (see above); rotating it blinds same-card flags for earlier payments.
- *PR 2 is the point of no return for the mirror:* it needs every api and worker container already on this release's image.

## PR 2 (stacked on PR 1): drop the plaintext column

**Do not merge before PR 1 is in prod on every container, `migrate_paystack_data.py --verify` has exited 0 there, and it has soaked** (suggested: at least one full billing cycle of webhooks with no plaintext written; re-run `--verify` right before merging).

| Piece | Change |
|---|---|
| `alembic/versions/pay02_drop_paystack_data.py` | drops `payment_transactions.paystack_data`. **Guard:** refuses (RuntimeError, row count only, nothing dropped) if any row still holds a provider payload (a payload with any key outside the bookkeeping whitelist, or a non-object), so a skipped data move cannot lose data. Bookkeeping-only mirrors are not payloads and do not block it. Downgrade re-adds the column empty. |
| Model and readers | `paystack_data` and the model's mirror write removed; `get_billing_meta`, the fraud check and `_not_out_of_order` read only the new columns (fallbacks and `legacy_billing_meta` removed). **Needs every api and worker container already on PR 1's image**: an older container would write and read the removed column and fail. After this, rollback to the previous release is no longer possible for pending credited/offer rows. |
| `scripts/migrate_paystack_data.py` + its tests + Dockerfile `COPY` | removed (they need the column). The tool lives in PR 1's release. |
| `scripts/backfill_encrypt_payments.py` | no longer copies `paystack_data` into `paystack_data_encrypted` (restore tooling; keeps re-saving `authorization_code`) |

Tested: bounded 896-test run over billing, referral fraud, charge.success, the backfill regression and rotation tests; scratch Postgres 15: `upgrade head` refuses with 1 plaintext row (stays at `pay01`), succeeds after it is cleared, `downgrade -1` and `upgrade head` round trip, `alembic check` shows no `paystack_data` diff.

**Restoring a pre-encryption or pre-PR-1 dump** onto this release: its rows may still hold plaintext payloads, so `upgrade head` stops at `pay02` with the guard error. Either run the migrate script from the PR 1 release against the restored DB first (preferred, keeps the stripped copy and fingerprints), or, if the payloads are not needed, `UPDATE payment_transactions SET paystack_data = NULL` before `upgrade head`.

**Roll back PR 2:** revert the PR and `alembic downgrade pay01_billing_meta_card_fp` (column comes back empty); nothing in PR 1's data depends on it.

## Follow-ups

- Merge PR 2 after the soak (above).
- `payment_transactions.customer_email` and `customer_code` are still plaintext columns (PII, used in lookups): needs its own change.
- `logger.error(f"... {e}")` in `app/api/v1/endpoints/webhooks.py` and `webhook_handler_service.py` can log text taken from the payload: review and redact.
- The `PaystackService.create_subscription` response shape should be captured live once and added to the downgrade test.
