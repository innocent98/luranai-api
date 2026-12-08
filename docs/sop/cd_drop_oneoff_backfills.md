# CD no longer re-runs the one-off encryption backfills

**What shipped:** the staging and production deploy jobs in `.github/workflows/cd.yml` now run one `alembic upgrade head` instead of the old multi-phase block (`upgrade 145bebe88ecb` → 4 backfills → `upgrade 3d8e2fa91c07` → 1 backfill → `upgrade head`). The five `scripts/backfill_encrypt_*.py` scripts, their Dockerfile `COPY` lines and their tests stay, as manual tooling for the restore runbook below. Branch `chore/cd-drop-oneoff-backfills`, PR to `develop` (link in the checklist entry "CD cleanup").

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

The scripts are kept, not deleted. Uses: restoring a pre-April-2026 dump, key rotation (re-run under the new key with `ENCRYPTION_KEY_PREVIOUS` set), and a pattern for encrypting a new column. Their regression tests (`tests/migrations/test_backfill_payments_columns.py`, `tests/migrations/test_backfill_pii_columns.py`) stay too.

## What's involved

| File | Change |
|---|---|
| `.github/workflows/cd.yml` | staging and prod deploy scripts: the 7-command block replaced by a comment + `alembic upgrade head` |
| `docs/deployment/predeploy_guide.md` | local pre-deploy sequence matches CD; "every deploy" table replaced by a pointer here |
| `.github/workflows/README.md` | "Initial Deployment" notes the old-dump case |
| `docs/sop/cd_backfill_load_only.md`, `docs/sop/explore_b0_location.md` | marked: CD no longer runs the backfills |
| `scripts/backfill_encrypt_*.py`, `Dockerfile` (`COPY` lines 73-77) | unchanged, kept on purpose |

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

**Key rotation (behaviour change).** Before this change, every deploy re-encrypted all covered rows under the current `ENCRYPTION_KEY`, so a rotation finished itself on the next deploy. Now rows stay under the old key, readable through `ENCRYPTION_KEY_PREVIOUS` (`MultiFernet`, `app/core/encryption.py:24`), until someone re-encrypts them. After rotating, run the five scripts by hand with both keys set: the same `$R python /app/scripts/backfill_encrypt_*.py` lines as above. Migration mode is not needed for this. Only then remove `ENCRYPTION_KEY_PREVIOUS`, or the rows left under the old key become unreadable. This is also written into gotcha 5 of `docs/deployment/predeploy_guide.md`.

## Verification

| Check | Result |
|---|---|
| Revision graph from `alembic/versions/` | one head `fr10_free_tier`; `4f2a9b6c5d13` is an ancestor |
| Prod deploy log, run 48091380489 | intermediate upgrades were no-ops, backfills succeeded, head `fr10_free_tier` |
| Scratch Postgres 15, empty → `upgrade head` | exit 0, 107 revisions, `fr10_free_tier (head)` |
| Scratch, pre-encryption row → `upgrade head` | exit 1, `RuntimeError` at `2c7f9a1b4d8e`, rolled back to `b3f1a2c4d5e6` |
| Scratch, same DB → runbook | exit 0, head reached, email ciphertext + hash present |
| `actionlint .github/workflows/cd.yml` | same 2 info-level SC2086 notes as `origin/develop` (line 93, untouched step); none new |
| Independent Opus review of the `cd.yml` diff | no blocker, and no way for this change to leave new data unencrypted or a hash NULL. Fixed: key-rotation runbook (should-fix), guard-scope wording in the `cd.yml` comment and here (nit). Noted: strict-mode alarm (below) |

Not verified here: the next real staging/prod deploy (CD runs only after merge), and the current `ENCRYPTION_MIGRATION_MODE` value in the prod `.env` (it is encrypted in the repo; checking it was not needed for this change).

## Operate / roll back

- Nothing to run at deploy time. The next deploy should finish its migration step faster and print no `Backfilled …` lines.
- Roll back by reverting the PR. The old block is idempotent and still works, because the scripts and their `COPY` lines are still in the image.

## Follow-ups

- `payment_transactions.paystack_data` is plaintext JSON, written and read by billing code. It may hold the Paystack `authorization` object; `referral/fraud.py` reads it. This predates this change. Decide whether to move the readers to an encrypted column and stop writing it.
- `payment_transactions.paystack_data_encrypted` is now written by nothing. Either drop it in a later migration, or write it from the app if the column above moves to encryption.
- The old per-deploy backfills doubled as a strict-mode alarm. With `ENCRYPTION_MIGRATION_MODE=false`, stray plaintext in a covered column made the deploy fail. That alarm is gone; no code path writing plaintext was found. Also pre-existing: `app/core/config.py:45` defaults `ENCRYPTION_MIGRATION_MODE` to `True`, while `app/core/encryption.py:56` reads the env var with a default of `false`. Align them.
- `backfill_encrypt_{secrets,pii}.py`: add `load_only` to the `ActionSecret`, `Visitor` and `VisitorSession` selects, so the runbook does not depend on those tables staying unchanged.
