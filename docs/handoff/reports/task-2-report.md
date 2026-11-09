# Task 2 report: models + migration dc10_dual_currency_billing

Status: DONE. Commit: see `git log -1` on branch (feat(billing): currency/provider columns, USD plan prices, review flags (migration dc10)).

## RED
New tests failed first: tests/billing/test_models.py collection error (`app.db.models.billing_flag` missing); catalog/migration tests had no keys/file.

## GREEN
`pytest tests/billing tests/migrations/test_dc10_dual_currency_billing.py tests/entitlements/test_plan_parity.py` -> 34 passed (test DB dropped/recreated once so create_all picked up new columns).
ruff check app/ + black --check app/ clean; new test/migration files also clean.

## Migration round trip (scratch DB dc10_mig, port 55491)
- upgrade head: ran ... of10offerings -> dc10_dual_currency_billing (OK)
- downgrade of10offerings: OK
- upgrade head again: OK; second upgrade no-op
- `alembic heads`: `dc10_dual_currency_billing (head)` (exactly one)
- Backfill checked with data: tenant with success payment -> NGN, locked_at=2026-01-05, provider=paystack; tenant without payments -> NGN, no lock, no provider; existing payment row -> provider=paystack. Growth plan row -> 7000/70000.

## Files
Modified: app/db/models/{subscription_plan,tenant,payment,__init__}.py, app/services/plan_catalog.py (USD keys + ENTERPRISE_USD_CENTS_PER_MEMBER_MONTH=300).
Created: app/db/models/billing_flag.py, alembic/versions/dc10_dual_currency_billing.py, tests/billing/{test_models,test_catalog_usd}.py, tests/migrations/test_dc10_dual_currency_billing.py.
scripts/seed_data.py needed no change: it setattr's every build_plan_rows key on existing rows, so USD values are set on update too.

## Self-review
- USD columns added to PLAN_META_FIELDS; parity tests green. to_dict includes both USD fields.
- Migration is inspector-guarded, frozen literals, no app imports, reversible in opposite order.
- Test models carry the same unique index/constraint names as the migration.

## Concerns
- Untracked docs/fe-integration-guide-billing.md existed before my work; left uncommitted.
- Fresh-DB upgrade logs unrelated "growth features edited by hand" warnings from earlier migrations (not errors).
- SOP/checklist/FE-guide docs not updated in this task (not requested in brief).
