# Task 3 report
- RED: new tests errored at collection (modules missing). GREEN: `poetry run pytest tests/billing/test_registry.py tests/billing/test_paystack_provider.py tests/services/test_webhook_charge_success_idempotent.py --no-cov -q` all pass (36 incl. rest of tests/billing in earlier run).
- Files: app/services/billing/{registry.py,providers/{__init__,base,paystack,flutterwave}.py}; tests/billing/{test_registry,test_paystack_provider}.py. paystack_service.py untouched.
- Notes: 502 HTTPException -> ProviderError (detail kept); other HTTPExceptions propagate. verify() card_country is None (trimmed dict has no authorization). Paystack cancel without email_token raises ProviderError. One-time warning via module flag `_warned_missing_flutterwave_key`. FlutterwaveProvider is a NotImplementedError skeleton.
- Concern: PaystackService.verify_transaction wraps most errors as 500, so those propagate as HTTPException, not ProviderError.
- ruff + black clean.

## Fix round 1
- paystack.py: any HTTPException with status >= 500 now becomes ProviderError("Payment provider error", status_code=<code>); 4xx propagate. Only the status code is logged, never the detail text.
- base.py: ProviderError gained keyword-only `status_code` attribute.
- Tests: 502 and 500 across initialize/verify/get_subscription/cancel; asserts raw detail not in str(exc).
- Command: `poetry run pytest tests/billing/test_paystack_provider.py tests/billing/test_registry.py --no-cov -q` -> 17 passed. ruff + black clean.
