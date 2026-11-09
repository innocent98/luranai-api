# Task 6 report: signup currency hint

Added `normalize_country` and `currency_for_country` to `app/services/billing/currency.py` (the existing `has_active_paid_subscription` and its tests are untouched).
Added `signup_country` to `CompanyRegistrationRequest` (lenient `mode="before"` validator, never raises). There is no `pricing_currency`; `extra="forbid"` rejects it with 422.
`company_registration_service.py` sets `billing_currency=currency_for_country(...)` and `billing_currency_locked_at=None`. Other `Tenant(` creators are left NULL, which is treated as NGN.

Tests: tests/billing/test_signup_currency.py (currency_for_country, normalize_country, ng -> NGN, "Nigeria" -> USD with 201, no country -> USD, pricing_currency -> 422).
Results: billing signup + lock tests 23 passed; `-k register_company` 5 passed; tests/referral/test_attribution.py 33 passed. ruff and black clean.

Real request/response (placeholder data, no token in response):
Request: {"company_name": "Acme 0e0e7ce2", "admin_full_name": "Alice Admin", "admin_email": "alice_0e0e7ce2@signup-co.example", "signup_country": "ng"}
Response 201: {"message": "Company registered successfully. Please check your email to verify your account.", "tenant_id": "3c374f30-4844-4e24-91fe-fc39683a069c", "admin_email": "alice_0e0e7ce2@signup-co.example", "verification_required": true}
