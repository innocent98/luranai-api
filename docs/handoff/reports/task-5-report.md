# Task 5 report: plans by currency + my-subscription billing fields

Commit: feat(billing): plans and my-subscription in the tenant's currency.
Also created app/services/billing/currency.py (`has_active_paid_subscription`, per controller ruling) with tests/billing/test_currency_lock.py (9 tests).

Notes
- `checkout_available` is false in the captures below because the test env has BILLING_PROVIDER_USD=flutterwave without a Flutterwave key (registry returns None). Real value depends on deploy config.
- `PricingPlanResponse` new fields have defaults (platform pricing endpoints also build this model); `/subscription/plans` always fills them.
- `current_plan_price` is None for trial/enterprise or when the plan row is missing; otherwise the plan price for the tenant currency and cycle (annual if billing_cycle == "annual", else monthly).
- Public /plans does not need auth; /my-subscription captured from a TestClient with a USD/flutterwave active lite tenant (dates null as seeded).

## GET /api/v1/subscription/plans?currency=USD (lite, capabilities trimmed)
```json
{
  "tier": "lite",
  "display_name": "Lite",
  "description": "For small teams getting started.",
  "monthly_price_kobo": 1500000,
  "annual_price_kobo": 15000000,
  "monthly_price_naira": 15000.0,
  "annual_price_naira": 150000.0,
  "annual_savings_naira": 30000.0,
  "annual_discount_percentage": 16.7,
  "currency": "USD",
  "monthly_price": 1500,
  "annual_price": 15000,
  "monthly_price_display": "$15",
  "annual_price_display": "$150",
  "annual_savings": 3000,
  "checkout_available": false,
  "capabilities": { "can_access_analytics": true, "max_team_members": 3, "...": "trimmed" },
  "features": ["...trimmed"],
  "is_popular": false
}
```

## GET /api/v1/subscription/my-subscription
```json
{
  "tenant_id": "5f256ac6-7864-4ffc-bb91-17b70557b10a",
  "tenant_name": "t_2a4db1c9",
  "subscription_tier": "lite",
  "subscription_status": "active",
  "billing_cycle": "monthly",
  "trial_ends_at": null,
  "subscription_starts_at": null,
  "subscription_ends_at": null,
  "next_billing_date": null,
  "can_upgrade": true,
  "can_cancel": true,
  "is_trial": false,
  "days_until_expiry": null,
  "billing_currency": "USD",
  "billing_provider": "flutterwave",
  "billing_currency_locked": true,
  "checkout_available": false,
  "current_plan_price": 1500
}
```
