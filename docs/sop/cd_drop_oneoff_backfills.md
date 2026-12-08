# CD no longer re-runs the one-off encryption backfills

**What shipped:** the staging and production deploy jobs in `.github/workflows/cd.yml` now run one `alembic upgrade head` instead of the old multi-phase block (`upgrade 145bebe88ecb` → 4 backfills → `upgrade 3d8e2fa91c07` → 1 backfill → `upgrade head`). The five `scripts/backfill_encrypt_*.py` scripts, their Dockerfile `COPY` lines and their tests stay, as manual tooling for the pre-encryption restore runbook below. Key rotation gets its own tool, `scripts/rotate_encryption_key.py`, which covers every encrypted column (32 in 17 tables, found from the models), with its own runbook below. Branch `chore/cd-drop-oneoff-backfills`, PR to `develop` (link in the checklist entry "CD cleanup").

## Why

The backfills were written for a single event: the April 2026 encryption-at-rest rollout. CD kept running them on every deploy. None of them filter rows, so each deploy re-encrypted every row of the tables they cover. The prod deploy log of run 48091380489 (2026-12-08, `explore_b2_reactions -> fr10_free_tier`) showed it:

```
Backfilled 0 action secret(s).
Migrated 0 payment transaction(s).
Backfilled 423 message(s).
Backfilled 3 customer user(s).
Backfilled 111 visitor(s).
Backfilled 137 visitor session(s).
Backfilled 23 tenant user(s).
Backfilled 1 platform admin(s).
```

These counts are the full table sizes, not "rows that needed work". At this size the cost is seconds, but every deploy rewrites `messages` in full (with a new Fernet token per row, so every row is dead-tupled). That grows with the data. The backfills also run against an intermediate schema, which crashed a staging deploy once when a later migration added a column to a table a backfill reads (`docs/sop/cd_backfill_load_only.md`), and nearly did again with Explore B0 (`docs/sop/explore_b0_location.md` "S1 CD safety"). Every future migration that touches `messages`, `visitors`, `visitor_sessions`, `action_secrets`, `customer_users`, `users`, `platform_admins` or `payment_transactions` carried that trap.

## Safety checks done before removing them

**1. Every environment is past the encryption migrations, and the app encrypts on write.**

- The chain has one head, `fr10_free_tier`, with 107 revisions. `145bebe88ecb`, `2c7f9a1b4d8e`, `3d8e2fa91c07` and `4f2a9b6c5d13` are all ancestors of it, so 54 revisions sit after `4f2a9b6c5d13` (parsed from `alembic/versions/*.py`).
- Prod is at `fr10_free_tier` (run 48091380489 applied `explore_b2_reactions -> fr10_free_tier`). The two intermediate `alembic upgrade` calls printed no "Running upgrade" line, so they were no-ops: prod was already past them. Staging deploys the same `develop` chain first, so it is at or past the same point.
- That run had just executed every backfill, and it succeeded. A backfill either re-encrypts plaintext (with `ENCRYPTION_MIGRATION_MODE=true`) or crashes on it (strict mode), so prod's covered columns were all ciphertext after that deploy.
- New rows cannot be plaintext. Every covered column is mapped with `EncryptedString` / `EncryptedJSON` (`app/core/encryption.py:86,119`), and `process_bind_param` always encrypts on write, whatever the migration mode. This holds for ORM and Core statements on the mapped table. The covered columns are `messages.content`/`meta`, `action_secrets.secret_value`, `payment_transactions.authorization_code`, and the name/email/phone/IP/user-agent columns of `customer_users`, `visitors`, `visitor_sessions`, `users` and `platform_admins`. No raw-SQL `INSERT`/`UPDATE` into these tables exists in `app/`.
- Lookup hashes do not depend on the backfill. `before_insert`/`before_update` listeners fill them: `app/db/models/customer_user.py:119`, `user.py:139`, `platform_admin.py:76`, `visitor.py:242` (email/phone) and `visitor.py:256` (IP). No Core `update(Model)` on those models bypasses the listeners.
- **Payments, one behaviour change (no new plaintext):** `backfill_encrypt_payments.py` also copied a *stripped* `paystack_data` into `paystack_data_encrypted` for any row that lacked it. App code never writes or reads `paystack_data_encrypted` (only the model, this script and a unit test mention it). New payment rows now leave it `NULL`, as they always did until the next deploy. Prod had 0 such rows ("Migrated 0"). The plaintext `paystack_data` JSON column is written by the app (webhooks, checkout, Flutterwave) and read by billing and referral fraud code. The backfill never cleared it, so this change neither adds nor removes plaintext there. See Follow-ups.

**2. A fresh `alembic upgrade head` works without the backfills; an old pre-encryption dump fails loudly.**

- Empty Postgres 15 (scratch container, CI env vars and a throwaway `ENCRYPTION_KEY`): `alembic upgrade head` ran all 107 revisions, exit 0, `fr10_free_tier (head)`. The NOT NULL guards in `2c7f9a1b4d8e` and `4f2a9b6c5d13` count NULL `email_hash` rows, and 0 rows pass.
- A DB at `b3f1a2c4d5e6` (pre-encryption) with one plaintext `customer_users` row (placeholder data): `alembic upgrade head` raised `RuntimeError: Cannot set email_hash NOT NULL: 1 row(s) still have NULL. Run scripts/backfill_encrypt_pii.py first.`, exit 1. The transaction rolled back to `b3f1a2c4d5e6`. Under the deploy script's `set -euo pipefail` that stops the deploy before `up -d`, so the old containers keep serving.
- The same DB then went through the runbook below: exit 0, `fr10_free_tier (head)`, the email became `gAAAAA…` ciphertext and `email_hash` was 64 characters long.

**3. Both CD blocks keep the same shape.** The staging block (`.github/workflows/cd.yml` around line 173) and the prod block (around line 642) got the same comment and the same single `alembic upgrade head`. Everything around them is unchanged: the `pg_isready` wait, `seed_data.py` / `seed_staging_e2e.py` (staging only, as before), `up -d`, the health loop, image pruning. Migrations that need `SET LOCAL lock_timeout` keep setting it themselves. The deploy step never set it.

## How (and alternatives rejected)

| Option | Verdict |
|---|---|
| **Drop the backfills from CD, keep the scripts plus a manual runbook** | **Chosen.** Smallest change; deploy behaviour equals "run migrations"; the scripts stay in the image for the rare restore |
| Filter the scripts to not-yet-encrypted rows | Rejected. Each script still runs on every deploy and still scans every table. Telling ciphertext from plaintext needs a decrypt attempt per row. The intermediate-revision trap stays |
| A manual `workflow_dispatch` "re-encrypt" job | Rejected for now. It adds a prod-writing job for an event that needs a hand-run restore anyway (you restore the dump by hand on the VPS, then run the sequence there) |

The scripts are kept, not deleted, for one job: restoring a pre-April-2026 (pre-encryption) dump. They are **not** a key-rotation tool, because they cover only 8 models. Rotation uses `scripts/rotate_encryption_key.py` (below). Their regression tests (`tests/migrations/test_backfill_payments_columns.py`, `tests/migrations/test_backfill_pii_columns.py`) stay too.

## What's involved

| File | Change |
|---|---|
| `.github/workflows/cd.yml` | staging and prod deploy scripts: the 7-command block replaced by a comment + `alembic upgrade head` |
| `docs/deployment/predeploy_guide.md` | local pre-deploy sequence matches CD; "every deploy" table replaced by a pointer here |
| `.github/workflows/README.md` | "Initial Deployment" notes the old-dump case |
| `docs/sop/cd_backfill_load_only.md`, `docs/sop/explore_b0_location.md` | marked: CD no longer runs the backfills |
| `scripts/backfill_encrypt_*.py`, `Dockerfile` (`COPY` lines 73-77) | unchanged, kept on purpose (pre-encryption restore only) |
| `scripts/rotate_encryption_key.py` (new), `Dockerfile` (`COPY` line 78) | key rotation over every encrypted column (runbook below) |
| `tests/scripts/test_rotate_encryption_key.py` (new) | Postgres tests of the rotation |

## Fresh environment / disaster-recovery runbook

**Empty database (new environment):** nothing special. CD's `alembic upgrade head` creates the schema. Every row written afterwards is encrypted by the app.

**Restoring a dump taken at or after `4f2a9b6c5d13`** (every backup since the April 2026 rollout): restore it, then let CD (or `alembic upgrade head`) apply the newer migrations. The data is already encrypted. No backfill is needed.

**Restoring a dump taken before `4f2a9b6c5d13`** (pre-encryption, plaintext PII): run the phases by hand on the VPS before the next deploy. Do it in the deploy directory, with the `.env` of that environment and the same image the stack runs:

```bash
cd /opt/luran            # or /opt/luran-staging
export API_IMAGE=luran-api:<sha currently deployed>
R="docker compose -f docker-compose.prod.yml run --rm -e ENCRYPTION_MIGRATION_MODE=true api"
$R alembic upgrade 145bebe88ecb
$R python /app/scripts/backfill_encrypt_secrets.py
$R python /app/scripts/backfill_encrypt_payments.py
$R python /app/scripts/backfill_encrypt_messages.py
$R python /app/scripts/backfill_encrypt_pii.py
$R alembic upgrade 3d8e2fa91c07
$R python /app/scripts/backfill_encrypt_user_admin.py
$R alembic upgrade head
```

- `ENCRYPTION_MIGRATION_MODE=true` lets the scripts read the plaintext they are about to encrypt. In strict mode the first plaintext read raises.
- Check the result with the `psql` spot check in `docs/deployment/predeploy_guide.md` ("Verifying encryption on the server").
- **Known limit:** the backfills run against the schema of revision `145bebe88ecb` / `3d8e2fa91c07`, but they compile against today's models. `messages`, `payment_transactions`, `customer_users`, `users` and `platform_admins` use `load_only` and are safe. `action_secrets`, `visitors` and `visitor_sessions` still use a bare `select(Model)`. If a later migration has added a column to one of those three tables, that script crashes with `UndefinedColumn`. Fix it with `load_only` first (pattern: `docs/sop/cd_backfill_load_only.md`). On 2026-12-08 the full sequence passed against today's head.
- If you skip the phases and run `alembic upgrade head` on such a dump, the migration stops at `2c7f9a1b4d8e` (or `4f2a9b6c5d13`) with the `RuntimeError` above and rolls back. That is the guard. Don't remove it. **It only fires when `customer_users`, `users` or `platform_admins` hold rows.** `action_secrets`, `payment_transactions` and `messages` have no NULL guard. A pre-encryption dump with none of those user rows would pass `upgrade head` and keep any plaintext secrets, payments or messages. Any real dump has a platform admin, so treat this as theory. It is still why the runbook, not CD, is the restore path.

## Key rotation runbook (`scripts/rotate_encryption_key.py`)

**The five backfill scripts are NOT a rotation tool.** They cover 8 models (ActionSecret, Message, CustomerUser, PaymentTransaction, PlatformAdmin, User, Visitor, VisitorSession). The app has 32 encrypted columns in 17 tables. Nine tables are outside those scripts: `audit_reports`, `leads`, `marketers`, `message_attachments`, `session_ratings`, `tenant_sales_agent_config`, `whatsapp_chats`, `whatsapp_connections` and `whatsapp_contact_exclusions`. So is `messages.reply_to_snapshot`. The old per-deploy CD re-run never covered them either. If you dropped the old key after re-running the backfills, those columns would raise in `decrypt_field`.

`scripts/rotate_encryption_key.py` finds every `EncryptedString` / `EncryptedJSON` column from `Base.metadata` (every module under `app/db/models/`), so a new encrypted column is covered without edits. It works like this:
- It walks each table by primary key (keyset batches) and reads the raw token as `Text`, so the column type never decrypts it.
- It re-wraps old-key tokens with `MultiFernet([new, old]).rotate()`, which keeps the plaintext.
- It writes back with a Core `UPDATE ... WHERE pk = … AND col = <the token it read>`. A value the app changed in between is skipped (counted as `raced`).
- It leaves `updated_at` untouched and commits per batch.
- It skips NULLs. Any value that is not a valid token under either key is listed with its table, column and primary key. It is never rewritten, and the run exits 3. Exit codes: 0 clean, 2 refused or bad arguments (nothing ran), 3 not clean, 1 crash.

Steps:

1. Generate a new key: `python /app/scripts/generate_encryption_key.py`. Store the current key somewhere safe.
2. In the environment's `.env` (re-encrypt `.env.<env>.enc`): set `ENCRYPTION_KEY=<new>` and `ENCRYPTION_KEY_PREVIOUS=<old>`. Keep `ENCRYPTION_MIGRATION_MODE=false`. Deploy. The app now writes under the new key and still reads old-key values.
3. **Make sure every app container runs the new config before the rotate pass**: `api`, `worker`, and any other service that loads the app `.env`. Run `docker compose -f docker-compose.prod.yml up -d --force-recreate api worker` and check in `docker compose ps` that both started after the `.env` change. A process still holding only the old key cannot read re-wrapped values. With migration mode on, it would even pass the raw token through as text and could re-save it double-encrypted.
4. `$R python /app/scripts/rotate_encryption_key.py --dry-run`: counts per column, writes nothing. Any `invalid` value (not a token under either key, e.g. leftover plaintext) must be investigated first. Exit 3 means "not clean".
5. `$R python /app/scripts/rotate_encryption_key.py`: the rotate pass. It prints progress per batch and per table and commits per batch. A crash (exit 1) or a re-run is safe: values already under the new key are skipped. It updates row by row, so on a large `messages` table run it off-peak and `VACUUM (ANALYZE) messages;` afterwards (each rewrite leaves a dead row). `platform_admins` and `session_ratings` have an `updated_at` trigger, which still bumps on rotation; every other table keeps `updated_at`.
6. `$R python /app/scripts/rotate_encryption_key.py --verify` **must exit 0**: every non-null value in Postgres decrypts with the new key alone.
7. **Postgres is not the only place with old-key tokens.** WhatsApp job payloads in Redis are sealed with `encrypt_field` (`app/services/whatsapp_enqueue.py`) and read with `try_decrypt_field`. A job queued before step 3 that is still waiting or retrying (up to 30 × 10 s) would send the raw token as message text once the old key is gone. Wait at least 10 minutes after step 3, then check the queue is empty: `docker compose -f docker-compose.prod.yml exec redis redis-cli ZCARD arq:queue` should return 0 (add `-a "$REDIS_PASSWORD"` if Redis has a password).
8. Only then remove `ENCRYPTION_KEY_PREVIOUS` and deploy again (recreate `api` and `worker` again).
9. **Keep the old key with the backups.** Every database dump taken before step 5 is encrypted under the old key. Store the old key next to the backup retention and destroy it only when the last such dump expires. To restore one later, set it as `ENCRYPTION_KEY_PREVIOUS` and run steps 4-6 again.

(`R` here is `docker compose -f docker-compose.prod.yml run --rm api`, without migration mode.)

Before 2026-12-08 every deploy re-encrypted the backfill-covered rows, so a rotation partly finished itself on the next deploy. It never covered the 9 tables above. Readable old-key rows rely on `ENCRYPTION_KEY_PREVIOUS` (`MultiFernet`, `app/core/encryption.py:24`) until the rotate pass and `--verify` are done. This is also gotcha 5 in `docs/deployment/predeploy_guide.md`.

## Verification

| Check | Result |
|---|---|
| Revision graph from `alembic/versions/` | one head `fr10_free_tier`; `4f2a9b6c5d13` is an ancestor |
| Prod deploy log, run 48091380489 | intermediate upgrades were no-ops, backfills succeeded, head `fr10_free_tier` |
| Scratch Postgres 15, empty → `upgrade head` | exit 0, 107 revisions, `fr10_free_tier (head)` |
| Scratch, pre-encryption row → `upgrade head` | exit 1, `RuntimeError` at `2c7f9a1b4d8e`, rolled back to `b3f1a2c4d5e6` |
| Scratch, same DB → runbook | exit 0, head reached, email ciphertext + hash present |
| `actionlint .github/workflows/cd.yml` | same 2 info-level SC2086 notes as `origin/develop` (line 93, untouched step); none new |
| Independent Opus review of the `cd.yml` diff | no blocker, and no way for this change to leave new data unencrypted or a hash NULL. Fixed: guard-scope wording in the `cd.yml` comment and here (nit). Noted: strict-mode alarm (below). Its rotation should-fix led to the rotation script below |
| `tests/scripts/test_rotate_encryption_key.py` (Postgres 15) | 11 passed: discovery matches every Encrypted* column on every mapper (32 / 17 tables) and covers tables outside the backfills; old-key rows on `leads`, `marketers` and a composite-PK table rotate with plaintext and `updated_at` kept; `--verify` fails before and passes after; NULLs untouched; second run writes nothing; dry run writes nothing; a value under no key exits 3, is listed and is not rewritten; a real app write between the read and the swap survives; the keyset page boundary splits rows sharing the first composite key column; the CLI goes verify (3) → rotate (0) → verify (0) with progress lines; refusal without a distinct previous key. A deliberate bug (writing the token back through the column type) fails 3 tests |
| Independent Opus review of the rotation script + tests | no data-loss or corruption path, no discovery gap. Fixed: runbook now recreates every app container before rotating, drains the Redis WhatsApp queue and keeps the old key with pre-rotation backups (should-fix); progress output per batch and table, plus distinct exit codes (should-fix / nit); the `updated_at` claim corrected for the two trigger tables (nit); tests strengthened (real concurrent write, composite page boundary, CLI exit codes) |
| `rotate_encryption_key.py` CLI on the fully migrated scratch DB | 32 columns found; `--dry-run` / `--verify` exit 0 on empty tables; rotate without `ENCRYPTION_KEY_PREVIOUS` refused (exit 2) |

Not verified here: the next real staging/prod deploy (CD runs only after merge), and the current `ENCRYPTION_MIGRATION_MODE` value in the prod `.env` (it is encrypted in the repo; checking it was not needed for this change).

## Operate / roll back

- Nothing to run at deploy time. The next deploy should finish its migration step faster and print no `Backfilled …` lines.
- Roll back by reverting the PR. The old block is idempotent and still works, because the scripts and their `COPY` lines are still in the image.

## Follow-ups

- `payment_transactions.paystack_data` is plaintext JSON, written and read by billing code. It may hold the Paystack `authorization` object; `referral/fraud.py` reads it. This predates this change. Decide whether to move the readers to an encrypted column and stop writing it.
- `payment_transactions.paystack_data_encrypted` is now written by nothing. Either drop it in a later migration, or write it from the app if the column above moves to encryption.
- The old per-deploy backfills doubled as a strict-mode alarm. With `ENCRYPTION_MIGRATION_MODE=false`, stray plaintext in a covered column made the deploy fail. That alarm is gone; no code path writing plaintext was found. Also pre-existing: `app/core/config.py:45` defaults `ENCRYPTION_MIGRATION_MODE` to `True`, while `app/core/encryption.py:56` reads the env var with a default of `false`. Align them.
- `backfill_encrypt_{secrets,pii}.py`: add `load_only` to the `ActionSecret`, `Visitor` and `VisitorSession` selects, so the runbook does not depend on those tables staying unchanged.
