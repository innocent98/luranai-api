# CD backfill crashed on a column added by a later migration

> **Update 2026-12-08:** CD no longer runs the encryption backfills; each deploy runs only `alembic upgrade head` (`docs/sop/cd_drop_oneoff_backfills.md`). The deploy-crash risk described below is gone. The `load_only` rule still applies to the manual restore runbook in that SOP, which runs these scripts at the same intermediate revisions.

**What shipped:** `scripts/backfill_encrypt_payments.py` now selects only the columns it uses (`load_only`), so the staging/prod deploy no longer crashes on a database that is not at head yet. Regression test: `tests/migrations/test_backfill_payments_columns.py`. Found when the dual-currency billing PR (#217, migration `dc10`) first deployed to staging.

## Why
CD runs, in order: `alembic upgrade 145bebe88ecb`, the encryption backfills, `alembic upgrade 3d8e2fa91c07`, one more backfill, then `alembic upgrade head` (`.github/workflows/cd.yml`, staging and prod blocks). The backfills therefore run against an INTERMEDIATE schema. `select(PaymentTransaction)` compiles against every column of the current model, including `payment_transactions.provider`, which `dc10` adds. On staging (at `of10offerings`) the deploy failed with `psycopg2.errors.UndefinedColumn: column payment_transactions.provider does not exist`, exit 1, before `alembic upgrade head`. The old containers kept running (staging health stayed 200); nothing from #217 was live.

## How
`load_only(id, authorization_code, paystack_data, paystack_data_encrypted)` on the one query, the same pattern `backfill_encrypt_messages.py` and `backfill_encrypt_user_admin.py` already use. Alternative rejected: moving `alembic upgrade head` before the backfills, which changes the multi-phase migration contract for every environment.

## Involved
`scripts/backfill_encrypt_payments.py`, `tests/migrations/test_backfill_payments_columns.py`. Audited the other backfills: secrets (`ActionSecret`), pii (`CustomerUser`, `Visitor`, `VisitorSession`) touch tables `dc10` does not change; messages and user_admin already use `load_only`.

## Verification
Scratch Postgres 17 at `of10offerings`: the develop version of the script fails with the exact CI error, the fixed version passes. The full CD sequence (all five backfills and the three upgrades) then reaches `dc10_dual_currency_billing (head)`. The regression test fails when the script is reverted and passes with the fix. `ruff`/`black` clean on `app/`.

## Operate / roll back
Pure script change; revert the commit to roll back. The rule for any future migration that adds a column: any backfill that runs before `alembic upgrade head` must use `load_only`. Since 2026-12-08 that means the manual restore runbook only, not CD.

## Follow-ups
The empty scratch DB did not exercise real row data; the next staging deploy does. Each new column on a table a backfill reads needs the same care.

**Explore B0 (`explore_b0_location`) changed `customer_users`, so the audit above is extended.** The statement "pii (`CustomerUser`, ...) touch tables `dc10` does not change" no longer holds: migration `explore_b0_location` adds 7 columns to `customer_users` (and 4 to `tenants`, which no backfill reads). `scripts/backfill_encrypt_pii.py` did a bare `select(CustomerUser)` and would have crashed with `UndefinedColumn` at `145bebe88ecb`, so it now uses `load_only(email, full_name, email_hash)`; regression test `tests/migrations/test_backfill_pii_columns.py`. The pre-fix script was shown to crash on a throwaway DB at `145bebe88ecb`, and the full CD sequence then reaches `explore_b0_location (head)`. Details: `docs/sop/explore_b0_location.md`.

Still bare selects in the same script: `Visitor` and `VisitorSession`. B0 does not change those tables, so they are safe today, but any future migration that adds a column to either must add `load_only` there first. Every backfill that reads `CustomerUser` or `Tenant` must now be audited against `explore_b0_location` as well as `dc10`; the audit covers `explore_b0_location` (only `backfill_encrypt_pii.py` reads `CustomerUser`; no backfill reads `Tenant`).
