# CD backfill crashed on a column added by a later migration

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
Pure script change; revert the commit to roll back. The rule for any future migration that adds a column: any backfill that runs before `alembic upgrade head` must use `load_only`.

## Follow-ups
The empty scratch DB did not exercise real row data; the next staging deploy does. Each new column on a table a backfill reads needs the same care.
