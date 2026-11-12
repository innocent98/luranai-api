# Task 1 report: config and money helpers

Built: BILLING_PROVIDER_NGN/USD + FLUTTERWAVE_* settings (app/core/config.py, blank USD provider -> None),
.env.example keys, app/services/billing/{__init__,money}.py (normalize_currency, format_money, plan_price_minor,
tenant_currency, SUPPORTED_CURRENCIES), tests/billing/{test_money,test_config_providers}.py.
plan_catalog.py untouched (moved to Task 2 per controller).

RED: `poetry run pytest tests/billing --no-cov -q` -> collection error (no app.services.billing.money).
GREEN: same command -> 8 passed. ruff check clean; black --check: 348 files unchanged.
Config tests use Settings(_env_file=None) under the CI test.env.

Concerns: none. plan_price_minor USD branch only tested via SimpleNamespace (columns arrive Task 2).
