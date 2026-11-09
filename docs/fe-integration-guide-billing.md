# FE integration guide — dual-currency billing (NGN on Paystack, USD on Flutterwave)

> **STATUS (2026-11-09): LIVE-CAPTURED over HTTP, with SIMULATED payment providers.**
> Every request body, response body, status code and error string below is pasted from the 127 files in
> `docs/fe-integration-captures/billing/` (index: `INDEX.md`), recorded by `scripts/capture_billing.py` against a
> **locally running app** (uvicorn) on a **scratch Postgres and Redis**. Nothing was captured from staging or production.
>
> **Simulated parts.** Paystack and Flutterwave were **fake servers written by the capture script**; the app was pointed
> at them with `PAYSTACK_BASE_URL` / `FLUTTERWAVE_BASE_URL`. So everything a provider says is simulated: checkout links,
> hosted-payment outcomes, transaction verification, subscription lookups and cancels, custom plan creation, and **every
> provider webhook** (the script sent them: `verif-hash` for Flutterwave, an HMAC with the app's fake key for Paystack).
> The captures prove Luran's own request/response contract. They do **not** prove how Paystack or Flutterwave behave.
> Each capture file's `note` says what was simulated; §9 lists what is still unverified on a real sandbox. To re-derive any claim, re-run
> `scripts/capture_billing.py` (its docstring has the recipe) and compare with the capture files.
>
> **Done through the project's code on the scratch database, not over HTTP** (named in the capture notes): creating the first
> super admin, seeding the plan rows with the project's own `scripts/seed_data.create_subscription_plans`, activating signed-up users (the
> temporary password is only e-mailed), and back-dating or ending a paid period
> (a real period takes 30 days). Per-IP rate-limit counters were cleared before every call, so the 429 shape is not captured.
>
> **Placeholders.** All ids, references, tenant names, e-mails (`@example.com`) and tokens are throwaway scratch values.
> Never copy them into real code or tests.
>
> **Deploy together.** The backend change and the dashboard PR #129 must go live together: the backend now answers USD when a
> checkout carries no usable country (see §1), so a dashboard that does not forward the visitor's country would charge
> Nigerians in USD.

Spec: `docs/superpowers/specs/2026-11-08-dual-currency-billing-design.md`.

## 0. Traps at a glance (read before building)

1. **`detail` has three shapes.** A plain string (most 400/401/403/404), an **object** `{code, message}` (every provider,
   checkout, currency and offer error), or a **list** (FastAPI 422). Always branch on type; when it is an object show
   `detail.message` and switch on `detail.code`. The 502 `provider_error` and the 503 `checkout_unavailable` are objects.
2. **Legacy `*_kobo` / `*_naira` plan fields are always NGN**, even on `?currency=USD`. Read `monthly_price` with `currency`.
3. **`checkout_country` (checkout) and `signup_country` (signup) are different fields on different endpoints.** Signup only sets
   the *initial* currency. At checkout the request country decides, unless the tenant is locked.
4. **`billing_currency_locked` means "has a lite/professional/growth period that has not ended".** It is `false` for trial,
   lapsed **and Enterprise** tenants (capture `94-my-subscription-enterprise-after-payment`), and it stays `true` after a
   currency override until the running period ends (capture `127-my-subscription-after-override`). It does not mean "has paid".
5. **A USD cancel or scheduled downgrade does not change `subscription_status`** (still `"active"`) and `can_cancel` stays `true`.
   The only change in `my-subscription` is that `subscription_ends_at` drops its 3-day grace and equals `next_billing_date`
   (captures `50`, `56`, `73`). There is no `cancel_at_period_end` field. See §4.
6. **`initialize.amount` is the amount of THIS first charge**, and on a USD upgrade it is lower than the plan price (credit).
7. **`access_code` is `null` for Flutterwave** (present for Paystack).
8. **Paystack verify "success" is not an upgrade.** The webhook settles; `my-subscription` is the authority (captures 18, 19).
   Flutterwave verify **does** settle the plan by itself.
9. **Money units differ by endpoint.** Plans, `my-subscription`, checkout, `revenue_by_currency` and `mrr_by_currency` are
   **integers in minor units** (kobo / cents). `total_revenue_naira` and every figure under `/platform/financials/*` and the
   legacy `mrr` / `arr` are **major-unit floats**. Never add NGN and USD figures.
10. **Flag fields are `reviewed_by` / `reviewed_at` / `resolution`**, not `resolved_*`.
11. **Timestamps** are ISO-8601 in UTC, but the shape varies (`Z` or `+00:00`, with or without fractional seconds). Parse, do not
    pattern-match.
12. **Plans include the `trial` tier** (price 0). It is not excluded from `GET /subscription/plans`.

## 1. What changes for the FE

- **Currency is decided by location only (owner decision, spec §16).** There is no pricing switch input and no tenant self-switch.
- A tenant has a **billing currency** (`NGN` or `USD`).
  - **Signup** sets an initial one from `signup_country` (display only).
  - **Soft lock.** While the tenant has an active paid (lite/professional/growth) subscription period, the currency and provider are
    fixed. That includes a cancelled plan whose paid period has not ended. Renewals, upgrades and downgrades stay in that currency.
    Verified: a paid NGN tenant sending `checkout_country: "US"` stays NGN (`25-init-ngn-lock-ignores-checkout-country`); a paid
    USD tenant sending `checkout_country: "NG"` stays USD (`39-init-usd-upgrade-credit-and-lock`).
  - **No active paid subscription** (trial, never paid, lapsed, or Enterprise): the currency is re-derived from the **request
    country at the moment checkout starts**. `NG` gives NGN on Paystack; anything else gives USD on Flutterwave. A tenant that signed
    up in the US and checks out from Nigeria pays NGN (`27-init-checkout-country-ng-overrides-signup-currency`).
  - **Default to USD.** With **no** `checkout_country`, or an unusable one, the answer is USD on Flutterwave, even for a tenant
    whose signup country was unusable (`28-init-usd-default-no-country`). The tenant's stored currency is not consulted.
- The backend picks the provider. The FE never chooses one: it calls the same checkout endpoints and follows `authorization_url`.
- All amounts are **integers in minor units** of the stated `currency`: kobo for NGN, cents for USD.

**UX consequences the FE must surface (do these):**

1. **Show the price in the currency the checkout will use.** Before the user clicks, compute it the way the backend will: if
   `billing_currency_locked` is `true` use `billing_currency`; otherwise `NG` request country gives NGN and everything else
   (including unknown) gives USD. After `initialize`, compare the response `currency` with what you showed; if they differ, show the
   real amount and currency before redirecting.
2. **The currency may differ from signup.** A Nigerian who lapses and resubscribes from abroad pays USD; the reverse pays NGN. Do not
   show "your currency is NGN" copy outside the soft-lock period.
3. **Forward the visitor's country on every checkout** (the dashboard's server-side handler forwards `x-vercel-ip-country` as
   `checkout_country`). Omitting it means USD for everyone.
4. **No refunds anywhere.** USD cancel returns `refund_eligible: false`; a downgrade is not refunded. Say so before the user confirms.
5. **Use the same e-mail as the Luran account at checkout** (hint text on the checkout page). Luran looks up the provider
   subscription by the signed-in admin's e-mail; a payer who types another e-mail on the provider's page may leave Luran unable to find
   the subscription, and a later cancel then answers `provider_cancel: "not_found"` (§6). Derived from the code path
   (`find_subscription_id` uses the stored account e-mail); not exercised with a different payer e-mail.

## 2. Signup: `POST /api/v1/auth/register-company`

No auth. One new optional field, `signup_country`: ISO-2 (e.g. `"NG"`).
- Source: the dashboard's server-side register handler forwards `x-vercel-ip-country`. Omit the field when the country is unknown.
- **Lenient:** an unusable value (not two ASCII letters) is ignored and never a 422.
- Rule: `"NG"` gives NGN; anything else or absent gives USD. The signup **response carries no currency**; read
  `billing_currency` from `my-subscription` (§4).
- `pricing_currency` does **not** exist: the body forbids unknown fields, so sending it is a 422.

`POST /api/v1/auth/register-company` returns **201** (capture `07-signup-ng`)

Request:
```json
{"company_name": "Placeholder NG Ltd", "admin_full_name": "Pat Placeholder", "admin_email": "ng.placeholder@example.com", "signup_country": "NG"}
```

Response:
```json
{
  "message": "Company registered successfully. Please check your email to verify your account.",
  "tenant_id": "cc71b8e6-1f36-43b3-b98d-426cb2822dcb",
  "admin_email": "ng.placeholder@example.com",
  "verification_required": true
}
```

`POST /api/v1/auth/register-company` returns **201** (capture `08-signup-us`)

Request:
```json
{"company_name": "Placeholder US Inc", "admin_full_name": "Pat Placeholder", "admin_email": "us.placeholder@example.com", "signup_country": "US"}
```

Response:
```json
{
  "message": "Company registered successfully. Please check your email to verify your account.",
  "tenant_id": "6e6be0a5-90a6-4835-9c33-814dd5915ec4",
  "admin_email": "us.placeholder@example.com",
  "verification_required": true
}
```

`POST /api/v1/auth/register-company` returns **201** (capture `09-signup-invalid-country`)

Request:
```json
{
  "company_name": "Placeholder Invalid Country Ltd",
  "admin_full_name": "Pat Placeholder",
  "admin_email": "bad.placeholder@example.com",
  "signup_country": "ZZZ"
}
```

Response:
```json
{
  "message": "Company registered successfully. Please check your email to verify your account.",
  "tenant_id": "7607cd85-9f8f-408e-9d09-49e21d3e9ba8",
  "admin_email": "bad.placeholder@example.com",
  "verification_required": true
}
```

Rejected retired field:

`POST /api/v1/auth/register-company` returns **422** (capture `10-signup-pricing-currency-rejected`)

Request:
```json
{
  "company_name": "Placeholder Rejected Ltd",
  "admin_full_name": "Pat Placeholder",
  "admin_email": "rejected.placeholder@example.com",
  "signup_country": "NG",
  "pricing_currency": "NGN"
}
```

Response:
```json
{"detail": [{"type": "extra_forbidden", "loc": ["body", "pricing_currency"], "msg": "Extra inputs are not permitted", "input": "NGN"}]}
```

The resulting currencies are visible in §4: `11-my-subscription-trial-ng` (NGN), `12-my-subscription-trial-us` (USD) and
`13-my-subscription-trial-invalid-country` (USD).

## 3. Public plans: `GET /api/v1/subscription/plans?currency=NGN|USD`

- **No auth.** With no `currency`, the response is **NGN**, for backward compatibility. The new dashboard always passes `currency`.
- Any other value is a **422** (FastAPI list `detail`).
- The list contains **four** entries in tier order: `trial`, `lite`, `professional`, `growth` (Enterprise is not listed; see §8).

Each plan has these fields (shown on the `lite` plan below; `capabilities`, `features` and `description` are trimmed here, the capture
files have the full body):

| Field | Meaning |
|---|---|
| `currency` | `"NGN"` or `"USD"`, echoing the request (NGN when omitted) |
| `monthly_price`, `annual_price` | **minor units of `currency`** (USD lite: `1500` / `15000`) |
| `monthly_price_display`, `annual_price_display` | `"$15"`, `"$150"`, `"₦15,000"` |
| `annual_savings` | minor units of `currency` |
| `annual_discount_percentage` | `16.7` |
| `checkout_available` | `false` when card checkout in this currency is switched off. Show "Contact us" instead of a checkout button. |
| `monthly_price_kobo`, `annual_price_kobo`, `monthly_price_naira`, `annual_price_naira`, `annual_savings_naira` | **Legacy. Always NGN values, even on `?currency=USD`.** Do not use them for USD. |
| `tier`, `display_name`, `description`, `capabilities`, `features`, `is_popular` | unchanged |

`GET /api/v1/subscription/plans?currency=USD` returns **200** (capture `03-plans-usd`)

Response:
```json
[
  {
    "tier": "lite",
    "display_name": "Lite",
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
    "checkout_available": true,
    "is_popular": false
  }
]
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

NGN, same plan:

`GET /api/v1/subscription/plans?currency=NGN` returns **200** (capture `02-plans-ngn`)

Response:
```json
[
  {
    "tier": "lite",
    "display_name": "Lite",
    "monthly_price_kobo": 1500000,
    "annual_price_kobo": 15000000,
    "monthly_price_naira": 15000.0,
    "annual_price_naira": 150000.0,
    "annual_savings_naira": 30000.0,
    "annual_discount_percentage": 16.7,
    "currency": "NGN",
    "monthly_price": 1500000,
    "annual_price": 15000000,
    "monthly_price_display": "₦15,000",
    "annual_price_display": "₦150,000",
    "annual_savings": 3000000,
    "checkout_available": true,
    "is_popular": false
  }
]
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

No `currency` parameter (the `trial` plan only; the response is NGN):

`GET /api/v1/subscription/plans` returns **200** (capture `04-plans-default-no-currency`)

Response:
```json
[
  {
    "tier": "trial",
    "display_name": "Trial",
    "monthly_price_kobo": 0,
    "annual_price_kobo": 0,
    "monthly_price_naira": 0.0,
    "annual_price_naira": 0.0,
    "annual_savings_naira": 0.0,
    "annual_discount_percentage": 0.0,
    "currency": "NGN",
    "monthly_price": 0,
    "annual_price": 0,
    "monthly_price_display": "₦0",
    "annual_price_display": "₦0",
    "annual_savings": 0,
    "checkout_available": true,
    "is_popular": false
  }
]
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

Invalid currency:

`GET /api/v1/subscription/plans?currency=EUR` returns **422** (capture `05-plans-invalid-currency`)

Response:
```json
{
  "detail": [
    {
      "type": "literal_error",
      "loc": [
        "query",
        "currency"
      ],
      "msg": "Input should be 'NGN' or 'USD'",
      "input": "EUR",
      "ctx": {
        "expected": "'NGN' or 'USD'"
      }
    }
  ]
}
```

USD plans while USD card checkout is switched off (second app instance with the USD provider unset). Only `checkout_available`
changes:

`GET /api/v1/subscription/plans?currency=USD` returns **200** (capture `06-plans-usd-checkout-unavailable`)

Response:
```json
[{"tier": "lite", "currency": "USD", "monthly_price": 1500, "checkout_available": false}]
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

USD prices (cents), from the capture above and `03-plans-usd`: lite 1500 / 15000, professional 4000 / 40000, growth 7000 / 70000.

## 4. My subscription: `GET /api/v1/subscription/my-subscription`

Auth: any signed-in user of the tenant. New fields:

| Field | Meaning |
|---|---|
| `billing_currency` | `"NGN"` or `"USD"` (legacy tenants: `"NGN"`) |
| `billing_provider` | `"paystack"`, `"flutterwave"` or `null` (never paid, or after a currency override) |
| `billing_currency_locked` | `true` while a lite/professional/growth period has not ended (soft lock). **`false` for trial, lapsed and Enterprise.** |
| `enterprise_offer` | `null` or `{offer_id, currency, members, billing_cycle, amount, amount_display}`. Show "Pay for your Enterprise plan" and check out with `tier: "enterprise"`. Never carries `provider` or `status`. |
| `checkout_available` | whether card checkout works in this tenant's currency right now |
| `current_plan_price` | minor units of `billing_currency`; `null` on trial **and on Enterprise** |

Every field is **always present** in the body; "none" is `null`, never absent.

Trial tenant, NGN (`billing_currency_locked` false, nothing paid):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `11-my-subscription-trial-ng`)

Response:
```json
{
  "tenant_id": "cc71b8e6-1f36-43b3-b98d-426cb2822dcb",
  "tenant_name": "placeholder_ng_ltd",
  "subscription_tier": "trial",
  "subscription_status": "trialing",
  "billing_cycle": null,
  "trial_ends_at": "2026-12-09T00:24:25.549544Z",
  "subscription_starts_at": null,
  "subscription_ends_at": null,
  "next_billing_date": null,
  "can_upgrade": true,
  "can_cancel": false,
  "is_trial": true,
  "days_until_expiry": 29,
  "billing_currency": "NGN",
  "billing_provider": null,
  "billing_currency_locked": false,
  "checkout_available": true,
  "current_plan_price": null,
  "enterprise_offer": null
}
```

Trial tenant, USD (same shape, only the currency differs):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `12-my-subscription-trial-us`)

Response:
```json
{
  "subscription_tier": "trial",
  "subscription_status": "trialing",
  "billing_currency": "USD",
  "billing_provider": null,
  "billing_currency_locked": false,
  "checkout_available": true,
  "current_plan_price": null,
  "enterprise_offer": null
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

Paid NGN tenant (Paystack: `subscription_ends_at` is `null`, `next_billing_date` is computed as start + 30 days):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `24-my-subscription-paid-ngn`)

Response:
```json
{
  "tenant_id": "cc71b8e6-1f36-43b3-b98d-426cb2822dcb",
  "tenant_name": "placeholder_ng_ltd",
  "subscription_tier": "lite",
  "subscription_status": "active",
  "billing_cycle": "monthly",
  "trial_ends_at": null,
  "subscription_starts_at": "2026-11-09T00:24:34.867109Z",
  "subscription_ends_at": null,
  "next_billing_date": "2026-12-09T00:24:34.867109Z",
  "can_upgrade": true,
  "can_cancel": true,
  "is_trial": false,
  "days_until_expiry": null,
  "billing_currency": "NGN",
  "billing_provider": "paystack",
  "billing_currency_locked": true,
  "checkout_available": true,
  "current_plan_price": 1500000,
  "enterprise_offer": null
}
```

Paid USD tenant (Flutterwave). **`subscription_ends_at` is the paid period plus a 3-day grace**, `next_billing_date` is start + 30 days:

`GET /api/v1/subscription/my-subscription` returns **200** (capture `38-my-subscription-paid-usd`)

Response:
```json
{
  "tenant_id": "6e6be0a5-90a6-4835-9c33-814dd5915ec4",
  "tenant_name": "placeholder_us_inc",
  "subscription_tier": "lite",
  "subscription_status": "active",
  "billing_cycle": "monthly",
  "trial_ends_at": null,
  "subscription_starts_at": "2026-11-09T00:24:35Z",
  "subscription_ends_at": "2026-12-12T00:24:35Z",
  "next_billing_date": "2026-12-09T00:24:35Z",
  "can_upgrade": true,
  "can_cancel": true,
  "is_trial": false,
  "days_until_expiry": 32,
  "billing_currency": "USD",
  "billing_provider": "flutterwave",
  "billing_currency_locked": true,
  "checkout_available": true,
  "current_plan_price": 1500,
  "enterprise_offer": null
}
```

After a USD **cancel**: status is **still `active`**, `can_cancel` is still `true`; `subscription_ends_at` now equals `next_billing_date`
(the grace is gone):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `50-my-subscription-usd-after-cancel`)

Response:
```json
{
  "subscription_tier": "professional",
  "subscription_status": "active",
  "subscription_starts_at": "2026-11-09T00:24:35Z",
  "subscription_ends_at": "2026-12-09T00:24:35Z",
  "next_billing_date": "2026-12-09T00:24:35Z",
  "can_cancel": true,
  "billing_currency_locked": true
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

After a USD **scheduled downgrade** (tier is still the old one, nothing names the target plan):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `56-my-subscription-usd-downgrade-scheduled`)

Response:
```json
{
  "subscription_tier": "growth",
  "subscription_status": "active",
  "subscription_starts_at": "2026-11-09T00:24:35Z",
  "subscription_ends_at": "2026-12-09T00:24:35Z",
  "next_billing_date": "2026-12-09T00:24:35Z",
  "can_upgrade": false,
  "can_cancel": true
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

Checkout switched off for this tenant's currency (`checkout_available: false`; the page shows "Contact us"):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `14-my-subscription-usd-checkout-unavailable`)

Response:
```json
{"billing_currency": "USD", "checkout_available": false}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

Tenant with an open Enterprise offer, and after paying it (tier `enterprise`, offer `null`, **`billing_currency_locked: false`**,
`current_plan_price: null`):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `88-my-subscription-with-enterprise-offer`)

Response:
```json
{
  "subscription_tier": "trial",
  "subscription_status": "trialing",
  "billing_currency": "USD",
  "billing_currency_locked": false,
  "checkout_available": true,
  "enterprise_offer": {
    "offer_id": "a0c48700-8858-4c9a-89dc-9879b1850632",
    "currency": "USD",
    "members": 40,
    "billing_cycle": "annual",
    "amount": 120000,
    "amount_display": "$1,200"
  }
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

`GET /api/v1/subscription/my-subscription` returns **200** (capture `94-my-subscription-enterprise-after-payment`)

Response:
```json
{
  "tenant_id": "cedc5ca3-eeaf-4914-9e44-435144d62396",
  "tenant_name": "placeholder_enterprise_us_inc",
  "subscription_tier": "enterprise",
  "subscription_status": "active",
  "billing_cycle": "annual",
  "trial_ends_at": null,
  "subscription_starts_at": "2026-11-09T00:24:36Z",
  "subscription_ends_at": "2027-11-12T00:24:36Z",
  "next_billing_date": "2027-11-09T00:24:36Z",
  "can_upgrade": false,
  "can_cancel": true,
  "is_trial": false,
  "days_until_expiry": 367,
  "billing_currency": "USD",
  "billing_provider": "flutterwave",
  "billing_currency_locked": false,
  "checkout_available": true,
  "current_plan_price": null,
  "enterprise_offer": null
}
```

After a platform admin's currency override on a tenant with a live paid period (currency NGN, provider `null`, still locked):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `127-my-subscription-after-override`)

Response:
```json
{
  "subscription_tier": "lite",
  "subscription_status": "active",
  "subscription_ends_at": "2026-12-12T00:24:35Z",
  "billing_currency": "NGN",
  "billing_provider": null,
  "billing_currency_locked": true,
  "current_plan_price": 1500000
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

**Traps:**
- **Detecting a scheduled cancel or downgrade (USD).** Nothing in `my-subscription` says "cancelled" or names the downgrade target.
  For a `billing_provider: "flutterwave"` tenant a normal paid period has `subscription_ends_at` = `next_billing_date` + 3 days
  (capture 38); a cancelled or downgrade-scheduled one has `subscription_ends_at` equal to `next_billing_date` (captures 50, 56, 73).
  The FE may use that comparison to show "Your plan ends on <date>"; this is **inferred from the captures, not a documented field**.
  The target plan of a scheduled downgrade is only in the `POST /downgrade` response (§6): the FE must not rely on it surviving a
  page reload. *Backend follow-up suggested: a `cancel_at_period_end` flag and a `scheduled_tier`.*
- `billing_currency_locked` is `false` for Enterprise even though the tenant pays by card (§0 trap 4).
- `next_billing_date` is computed (start + 30 days monthly, 365 annual); it is not a provider date and it is unaffected by cancel.
- Statuses seen live: `trialing`, `active`. `past_due`, `canceled`, `expired` and `trial_expired` exist (model comment and code) but were
  **not exercised** in this run.

## 5. Checkout

### 5.1 Start: `POST /api/v1/subscription/upgrade/initialize` (tenant admin)

Auth: signed-in **tenant admin** (a non-admin was not exercised). Rate limited (a 429 is possible; not captured).

Request: `{"tier": "professional", "billing_cycle": "monthly", "checkout_country": "NG"}`. `tier` is `lite`, `professional`,
`growth` or `enterprise`; `billing_cycle` is `monthly` or `annual`.

- **`checkout_country` (new):** ISO-2. The dashboard's server-side handler forwards `x-vercel-ip-country`.
  - It is lenient: an unusable value counts as absent.
  - It only matters when the tenant has **no active paid subscription**. Absent or non-`NG` then gives **USD**.
  - While a paid subscription is active it is ignored and the tenant's fixed currency is used.
  - The response's `currency` says which one was chosen.
- **`tier: "enterprise"`:** allowed only when an admin created an Enterprise offer for the tenant (§8). Amount, currency and provider come
  from the offer and `checkout_country` is ignored.

Response fields:

| Field | Meaning |
|---|---|
| `authorization_url` | redirect the browser here |
| `reference` | our reference. Flutterwave returns it as `tx_ref` on redirect. Paystack references start `luran_sub_` (`luran_ent_` for Enterprise); Flutterwave `luran_usd_`. |
| `amount` | **minor units of `currency`, the amount of THIS first charge** |
| `currency` | `"NGN"` or `"USD"` |
| `provider` | `"paystack"` or `"flutterwave"` |
| `access_code` | Paystack only; **`null` for Flutterwave** |

NGN, from Nigeria (Paystack):

`POST /api/v1/subscription/upgrade/initialize` returns **200** (capture `17-init-ngn-checkout-country-ng`)

Request:
```json
{"tier": "lite", "billing_cycle": "monthly", "checkout_country": "NG"}
```

Response:
```json
{
  "authorization_url": "https://checkout.paystack.example/luran_sub_cc71b8e6_dc0d2467",
  "access_code": "AC_placeholder1",
  "reference": "luran_sub_cc71b8e6_dc0d2467",
  "amount": 1500000,
  "currency": "NGN",
  "provider": "paystack"
}
```

USD, from the US (Flutterwave):

`POST /api/v1/subscription/upgrade/initialize` returns **200** (capture `29-init-usd-checkout-country-us`)

Request:
```json
{"tier": "lite", "billing_cycle": "monthly", "checkout_country": "US"}
```

Response:
```json
{
  "authorization_url": "https://checkout.flutterwave.example/pay/luran_usd_6e6be0a5_f887bd213c7f",
  "access_code": null,
  "reference": "luran_usd_6e6be0a5_f887bd213c7f",
  "amount": 1500,
  "currency": "USD",
  "provider": "flutterwave"
}
```

**No country at all: USD** (this tenant's signup country was unusable):

`POST /api/v1/subscription/upgrade/initialize` returns **200** (capture `28-init-usd-default-no-country`)

Request:
```json
{"tier": "lite", "billing_cycle": "monthly"}
```

Response:
```json
{
  "authorization_url": "https://checkout.flutterwave.example/pay/luran_usd_7607cd85_4346077f6b5a",
  "access_code": null,
  "reference": "luran_usd_7607cd85_4346077f6b5a",
  "amount": 1500,
  "currency": "USD",
  "provider": "flutterwave"
}
```

**Request country wins over the signup country** (a US-signup trial tenant checking out from Nigeria gets NGN on Paystack):

`POST /api/v1/subscription/upgrade/initialize` returns **200** (capture `27-init-checkout-country-ng-overrides-signup-currency`)

Request:
```json
{"tier": "lite", "billing_cycle": "monthly", "checkout_country": "NG"}
```

Response:
```json
{
  "authorization_url": "https://checkout.paystack.example/luran_sub_6e6be0a5_2b05914f",
  "access_code": "AC_placeholder3",
  "reference": "luran_sub_6e6be0a5_2b05914f",
  "amount": 1500000,
  "currency": "NGN",
  "provider": "paystack"
}
```

**The lock, NGN:** a paid NGN tenant upgrading with `checkout_country: "US"` stays NGN on Paystack:

`POST /api/v1/subscription/upgrade/initialize` returns **200** (capture `25-init-ngn-lock-ignores-checkout-country`)

Request:
```json
{"tier": "professional", "billing_cycle": "monthly", "checkout_country": "US"}
```

Response:
```json
{
  "authorization_url": "https://checkout.paystack.example/luran_sub_cc71b8e6_aa36dfef",
  "access_code": "AC_placeholder2",
  "reference": "luran_sub_cc71b8e6_aa36dfef",
  "amount": 4000000,
  "currency": "NGN",
  "provider": "paystack"
}
```

**The lock and the upgrade credit, USD:** a paid USD tenant (lite, 10 days into the period: back-dated on the scratch database) upgrading to
professional while sending `checkout_country: "NG"`. It stays USD on Flutterwave, and `amount` (**3001**) is **lower than the professional
price (4000)**:

`POST /api/v1/subscription/upgrade/initialize` returns **200** (capture `39-init-usd-upgrade-credit-and-lock`)

Request:
```json
{"tier": "professional", "billing_cycle": "monthly", "checkout_country": "NG"}
```

Response:
```json
{
  "authorization_url": "https://checkout.flutterwave.example/pay/luran_usd_6e6be0a5_aa0d50b337a5",
  "access_code": null,
  "reference": "luran_usd_6e6be0a5_aa0d50b337a5",
  "amount": 3001,
  "currency": "USD",
  "provider": "flutterwave"
}
```

> **UX (explicit instruction):** For a USD tenant upgrading mid-period, `amount` is **lower than the plan price**. The unused part of the
> old plan is credited on this first charge (minimum $1.00), and the plan renews at its standard price afterwards. Show the user
> "Today: $30.01, then $40/month" using `amount` and the price from the plans endpoint. Do not show the plan price as the amount due.
> The credit is only honoured for a short window (about an hour, from the code) and only while the period it was computed from is unchanged;
> after that settlement can be refused (409 `payment_mismatch`, §5.2): start the checkout again.

Rules:
- An **active** tenant cannot initialize a lower or equal tier: 400 with a plain string `detail` (below); use the downgrade flow.
- A tenant whose plan has **lapsed** may check out any paid tier. For USD this is also true once the paid period has ended even if
  the status still says `active` (§6 capture `58`).

Errors. Validation and tier rules are **plain strings**; provider and availability errors are **objects**:

`POST /api/v1/subscription/upgrade/initialize` returns **400** (capture `15-init-invalid-tier`)

Request:
```json
{"tier": "platinum", "billing_cycle": "monthly"}
```

Response:
```json
{"detail": "Invalid tier. Choose 'lite', 'professional', or 'growth'. For Enterprise, contact sales."}
```

`POST /api/v1/subscription/upgrade/initialize` returns **400** (capture `16-init-invalid-cycle`)

Request:
```json
{"tier": "lite", "billing_cycle": "weekly"}
```

Response:
```json
{"detail": "Invalid billing cycle. Choose 'monthly' or 'annual'."}
```

`POST /api/v1/subscription/upgrade/initialize` returns **400** (capture `26-init-ngn-same-tier-400`)

Request:
```json
{"tier": "lite", "billing_cycle": "monthly", "checkout_country": "NG"}
```

Response:
```json
{"detail": "Lower-tier changes must use the downgrade flow. Please use the downgrade page to move to a lower plan."}
```

`POST /api/v1/subscription/upgrade/initialize` returns **400** (capture `42-init-usd-lower-tier-400`)

Request:
```json
{"tier": "lite", "billing_cycle": "monthly"}
```

Response:
```json
{"detail": "Lower-tier changes must use the downgrade flow. Please use the downgrade page to move to a lower plan."}
```

Provider failure on initialize. **Trap: `detail` is an OBJECT here, not a string. Render `detail.message` when `detail` is an object.**

`POST /api/v1/subscription/upgrade/initialize` returns **502** (capture `45-init-usd-provider-error`)

Request:
```json
{"tier": "growth", "billing_cycle": "monthly"}
```

Response:
```json
{"detail": {"code": "provider_error", "message": "Payment provider error"}}
```

USD card checkout switched off for the tenant's currency. Show "Contact us" instead of a checkout button
(`checkout_available: false` tells you in advance):

`POST /api/v1/subscription/upgrade/initialize` returns **503** (capture `46-init-usd-checkout-unavailable`)

Request:
```json
{"tier": "growth", "billing_cycle": "monthly"}
```

Response:
```json
{"detail": {"code": "checkout_unavailable", "message": "Card checkout in this currency is not available yet. Please contact us."}}
```

Enterprise errors are in §8.4.

### 5.2 Return and verify: `POST /api/v1/subscription/upgrade/verify` (tenant admin)

**Paystack (NGN).** Body `{"reference": "<reference>"}`. The call reports Paystack's own view of the charge; **the webhook settles the
upgrade**, which can be later. Right after the redirect the tenant can still be on trial although verify says `success`:

`POST /api/v1/subscription/upgrade/verify` returns **200** (capture `18-verify-paystack-before-webhook`)

Request:
```json
{"reference": "luran_sub_cc71b8e6_dc0d2467"}
```

Response:
```json
{
  "status": "success",
  "reference": "luran_sub_cc71b8e6_dc0d2467",
  "amount": 1500000,
  "currency": "NGN",
  "paid_at": "2026-11-09T00:24:34Z",
  "channel": "card",
  "customer_email": "ng.placeholder@example.com",
  "subscription_code": null,
  "provider": "paystack",
  "tier": "lite",
  "billing_cycle": "monthly"
}
```

`my-subscription` at that moment (still `trial`):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `19-my-subscription-ng-before-webhook`)

Response:
```json
{"subscription_tier": "trial", "subscription_status": "trialing", "billing_currency_locked": false}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

> **UX (explicit instruction):** after a Paystack `success`, do not say "you are upgraded". Re-read `my-subscription` and treat the tier
> change as the confirmation. Suggested cadence (not measured here): poll every 3 seconds for up to about 30 seconds, then show
> "We are still confirming your payment; contact support if you were charged".

**Flutterwave (USD).** The provider redirects to the callback URL with query `status`, `tx_ref`, `transaction_id`. Send
`{"reference": "<tx_ref>", "transaction_id": "<transaction_id>"}`. The backend verifies the transaction with Flutterwave server-side, checks
status, reference, currency and amount, and **activates the plan immediately**. The call is **idempotent**: calling it twice, or after the
webhook, is safe. **Never trust the `status` query parameter from the redirect.** Show the result of `/upgrade/verify`.

Response fields: `status` (`success`, `pending` or `failed` in the schema; `success` and `pending` seen live), `reference`, `amount`,
`currency`, `paid_at`, `channel`, `customer_email`, `subscription_code` (`null` for Flutterwave and in these Paystack captures), `provider`,
`tier`, `billing_cycle`.

Still pending at the provider (poll again; show no result yet). Note `paid_at` and `channel` are `null`:

`POST /api/v1/subscription/upgrade/verify` returns **200** (capture `35-verify-usd-pending`)

Request:
```json
{"reference": "luran_usd_6e6be0a5_f887bd213c7f", "transaction_id": "9001"}
```

Response:
```json
{
  "status": "pending",
  "reference": "luran_usd_6e6be0a5_f887bd213c7f",
  "amount": 1500,
  "currency": "USD",
  "paid_at": null,
  "channel": null,
  "customer_email": "us.placeholder@example.com",
  "subscription_code": null,
  "provider": "flutterwave",
  "tier": "lite",
  "billing_cycle": "monthly"
}
```

Success:

`POST /api/v1/subscription/upgrade/verify` returns **200** (capture `36-verify-usd-success`)

Request:
```json
{"reference": "luran_usd_6e6be0a5_f887bd213c7f", "transaction_id": "9001"}
```

Response:
```json
{
  "status": "success",
  "reference": "luran_usd_6e6be0a5_f887bd213c7f",
  "amount": 1500,
  "currency": "USD",
  "paid_at": "2026-11-09T00:24:35Z",
  "channel": "card",
  "customer_email": "us.placeholder@example.com",
  "subscription_code": null,
  "provider": "flutterwave",
  "tier": "lite",
  "billing_cycle": "monthly"
}
```

Repeat call (idempotent, same body):

`POST /api/v1/subscription/upgrade/verify` returns **200** (capture `37-verify-usd-success-repeat`)

Response:
```json
{
  "status": "success",
  "reference": "luran_usd_6e6be0a5_f887bd213c7f",
  "amount": 1500,
  "currency": "USD",
  "paid_at": "2026-11-09T00:24:35Z",
  "channel": "card",
  "customer_email": "us.placeholder@example.com",
  "subscription_code": null,
  "provider": "flutterwave",
  "tier": "lite",
  "billing_cycle": "monthly"
}
```

Credited upgrade settled (note `amount` is the credited first charge and `tier` the new tier):

`POST /api/v1/subscription/upgrade/verify` returns **200** (capture `40-verify-usd-upgrade-success`)

Request:
```json
{"reference": "luran_usd_6e6be0a5_aa0d50b337a5", "transaction_id": "9002"}
```

Response:
```json
{
  "status": "success",
  "reference": "luran_usd_6e6be0a5_aa0d50b337a5",
  "amount": 3001,
  "currency": "USD",
  "paid_at": "2026-11-09T00:24:35Z",
  "channel": "card",
  "customer_email": "us.placeholder@example.com",
  "subscription_code": null,
  "provider": "flutterwave",
  "tier": "professional",
  "billing_cycle": "monthly"
}
```

After the provider webhook already settled the same charge, the redirect verify is still a 200 success:

`POST /api/v1/subscription/upgrade/verify` returns **200** (capture `67-verify-usd-after-webhook`)

Request:
```json
{"reference": "luran_usd_2e2f785c_e7dbc4fa6a96", "transaction_id": "9020"}
```

Response:
```json
{
  "status": "success",
  "reference": "luran_usd_2e2f785c_e7dbc4fa6a96",
  "amount": 4000,
  "currency": "USD",
  "paid_at": "2026-11-09T00:24:35Z",
  "channel": "card",
  "customer_email": "wh.placeholder@example.com",
  "subscription_code": null,
  "provider": "flutterwave",
  "tier": "professional",
  "billing_cycle": "monthly"
}
```

**Verify errors**

Missing or malformed `transaction_id` for a Flutterwave checkout (`detail` is an object):

`POST /api/v1/subscription/upgrade/verify` returns **400** (capture `30-verify-usd-missing-transaction-id`)

Request:
```json
{"reference": "luran_usd_6e6be0a5_f887bd213c7f"}
```

Response:
```json
{"detail": {"code": "invalid_transaction", "message": "Invalid transaction reference"}}
```

`POST /api/v1/subscription/upgrade/verify` returns **400** (capture `31-verify-usd-malformed-transaction-id`)

Response:
```json
{"detail": {"code": "invalid_transaction", "message": "Invalid transaction reference"}}
```

Unknown reference (plain string):

`POST /api/v1/subscription/upgrade/verify` returns **404** (capture `32-verify-unknown-reference`)

Request:
```json
{"reference": "luran_usd_unknown_000000000000", "transaction_id": "9001"}
```

Response:
```json
{"detail": "Transaction not found"}
```

Another tenant's reference (plain string):

`POST /api/v1/subscription/upgrade/verify` returns **403** (capture `33-verify-other-tenants-reference`)

Request:
```json
{"reference": "luran_sub_cc71b8e6_dc0d2467"}
```

Response:
```json
{"detail": "Unauthorized: Transaction belongs to different tenant"}
```

Provider failure (here the fake Flutterwave answered 404 for a transaction id it never saw; any provider error produces this same body).
**`detail` is an object:**

`POST /api/v1/subscription/upgrade/verify` returns **502** (capture `34-verify-usd-provider-does-not-know-transaction`)

Request:
```json
{"reference": "luran_usd_6e6be0a5_f887bd213c7f", "transaction_id": "9001"}
```

Response:
```json
{"detail": {"code": "provider_error", "message": "Payment provider error"}}
```

The provider's charge does not match the checkout (here a 1.00 USD charge against a 30.01 checkout). Nothing is activated, the row is marked
failed:

`POST /api/v1/subscription/upgrade/verify` returns **409** (capture `44-verify-usd-payment-mismatch`)

Request:
```json
{"reference": "luran_usd_6e6be0a5_4921999cc5ff", "transaction_id": "9003"}
```

Response:
```json
{
  "detail": {
    "code": "payment_mismatch",
    "message": "This payment does not match the checkout. You have not been upgraded; contact support if you were charged."
  }
}
```

> **UX (explicit instruction):** show `detail.message` as returned and tell the customer to contact support if they were charged. **A
> paid charge that Luran refuses is a manual refund**: nothing refunds it automatically. The FE shows the support message; it cannot fix it.

State machine for the FE after the redirect:

| Provider | Call | Result | FE does |
|---|---|---|---|
| Flutterwave | verify | 200 `success` | show success, refresh `my-subscription` |
| Flutterwave | verify | 200 `pending` | poll verify (suggested every 3-5 s, up to about 60 s; cadence not measured), then "still processing, check back" |
| Flutterwave | verify | 409 `payment_mismatch` | support message, no retry |
| Flutterwave | verify | 502 `provider_error` | safe to retry later (verify is idempotent) |
| Flutterwave | verify | 400 `invalid_transaction` | the redirect lacked a usable `transaction_id`; ask the user to restart checkout |
| Paystack | verify | 200 `success` | poll `my-subscription` for the tier change (webhook settles) |
| either | verify | 404 / 403 plain string | wrong reference or tenant; restart checkout |

### 5.3 What happens behind the checkout: provider webhooks (the FE never calls these)

The FE does not call `POST /api/v1/webhooks/*`. These captures exist so the FE knows what can change **without a user action**. All events
were **sent by the capture script** (simulated; payload shapes are what the code reads, not captured provider deliveries).

- The Flutterwave webhook can **land before** the customer's redirect verify. The charge is settled once; the later verify still returns
  `success` (capture `67`).
- A **renewal** (a charge that is not one of our checkouts) is mapped to the tenant by the payer's e-mail and moves
  `subscription_starts_at` / `subscription_ends_at` forward to a new period plus grace (before: capture `68`; after: capture `70`; the
  period was back-dated on the scratch database so the move is visible).
- A `subscription.cancelled` event makes access end at the period end, like a cancel (capture `73`).
- A dispute event holds the tenant's referral reward; it changes nothing the customer sees.

Before and after a renewal (dates only):

`GET /api/v1/subscription/my-subscription` returns **200** (capture `68-my-subscription-wh-before-renewal`)

Response:
```json
{
  "subscription_starts_at": "2026-10-10T00:24:36.027274Z",
  "subscription_ends_at": "2026-11-12T00:24:36.027274Z",
  "next_billing_date": "2026-11-09T00:24:36.027274Z"
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

`GET /api/v1/subscription/my-subscription` returns **200** (capture `70-my-subscription-wh-after-renewal`)

Response:
```json
{"subscription_starts_at": "2026-11-09T00:24:36Z", "subscription_ends_at": "2026-12-12T00:24:36Z", "next_billing_date": "2026-12-09T00:24:36Z"}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

Authentication and answers (these are what a provider would receive; useful when debugging deliveries):

`POST /api/v1/webhooks/flutterwave` returns **401** (capture `60-webhook-flutterwave-bad-hash`)

Request:
```json
{"event": "charge.completed", "data": {"id": 9020}}
```

Response:
```json
{"error": "Invalid signature"}
```

`POST /api/v1/webhooks/flutterwave` returns **200** (capture `65-webhook-flutterwave-initial-charge`)

Request:
```json
{
  "event": "charge.completed",
  "data": {
    "id": 9020,
    "tx_ref": "luran_usd_2e2f785c_e7dbc4fa6a96",
    "status": "successful",
    "amount": 40,
    "currency": "USD"
  }
}
```

Response:
```json
{"status": "processed"}
```

`POST /api/v1/webhooks/flutterwave` returns **200** (capture `66-webhook-flutterwave-duplicate-delivery`)

Response:
```json
{"status": "already_processed"}
```

`POST /api/v1/webhooks/flutterwave` returns **200** (capture `69-webhook-flutterwave-renewal`)

Response:
```json
{"status": "processed"}
```

`POST /api/v1/webhooks/flutterwave` returns **200** (capture `72-webhook-flutterwave-subscription-cancelled`)

Response:
```json
{"status": "processed"}
```

`POST /api/v1/webhooks/flutterwave` returns **200** (capture `74-webhook-flutterwave-dispute-mapped`)

Response:
```json
{"status": "processed"}
```

`POST /api/v1/webhooks/flutterwave` returns **200** (capture `75-webhook-flutterwave-dispute-unmapped`)

Response:
```json
{"status": "skipped"}
```

Other deliveries: a missing `verif-hash` is the same 401 (`61-webhook-flutterwave-missing-hash`); a non-JSON body is 400 `{"error": "Invalid JSON"}`
(`62`); a body without an event name is 400 `{"error": "Missing event type"}` (`63`); a provider that cannot be reached for the re-verify gives
500 `{"status": "error", "message": "Event processing failed; retry"}` so the provider retries (`64`); any other event name is 200
`{"status": "ignored"}` (`76`); a renewal repeat is `already_processed` (`71`). Webhook answers use `{"error": ...}` / `{"status": ...}`, **not**
`{"detail": ...}`.

Paystack, for the NGN flow in §5.2 (answers are wrapped in `{status, message, result}`):

`POST /api/v1/webhooks/paystack` returns **200** (capture `21-webhook-paystack-charge-success`)

Response:
```json
{
  "status": "success",
  "message": "Webhook processed",
  "result": {
    "status": "success",
    "message": "Payment processed and subscription upgraded",
    "transaction_id": "f104d3a8-a7db-4e17-8f44-b8425027382d",
    "tenant_id": "cc71b8e6-1f36-43b3-b98d-426cb2822dcb"
  }
}
```

`POST /api/v1/webhooks/paystack` returns **200** (capture `22-webhook-paystack-charge-success-replay`)

Response:
```json
{"status": "success", "message": "Webhook processed", "result": {"status": "already_processed"}}
```

`POST /api/v1/webhooks/paystack` returns **200** (capture `23-webhook-paystack-subscription-create`)

Response:
```json
{
  "status": "success",
  "message": "Webhook processed",
  "result": {
    "status": "success",
    "message": "Subscription created and saved",
    "transaction_id": "f104d3a8-a7db-4e17-8f44-b8425027382d",
    "subscription_code": "SUB_placeholder1",
    "plan_code": "PLN_placeholder_lite_monthly"
  }
}
```

`POST /api/v1/webhooks/paystack` returns **400** (capture `20-webhook-paystack-bad-signature`)

Response:
```json
{"error": "Invalid signature"}
```

**Paystack `subscription.create` ordering (inferred, not exercised out of order):** the Paystack subscription code is stored by the
`subscription.create` event, which can arrive **after** `charge.success`. Until it arrives an operation that needs the code (a cancel or a
currency override) cannot find it. The capture shows the normal order (`21` then `23`).

## 6. Cancel and downgrade (USD specifics)

### 6.1 `POST /api/v1/subscription/cancel` (tenant admin)

Body `{"reason": "...", "immediate": false}`. **For USD it is always end of period.** `immediate` is ignored (the capture below sent
`immediate: true`). Renewals stop at the provider, access continues to `ends_at`, `refund_eligible` is `false`, and **`status` stays
`active`** (§4 trap).

`POST /api/v1/subscription/cancel` returns **200** (capture `48-cancel-usd`)

Request:
```json
{"reason": "Closing the account", "immediate": true}
```

Response:
```json
{
  "message": "Subscription will be canceled on 2026-12-09",
  "status": "active",
  "ends_at": "2026-12-09T00:24:35Z",
  "refund_eligible": false,
  "can_reactivate_until": "2026-12-09T00:24:35Z",
  "provider_cancel": "ok"
}
```

Repeat is harmless (same outcome, no second provider call):

`POST /api/v1/subscription/cancel` returns **200** (capture `49-cancel-usd-repeat`)

Response:
```json
{
  "message": "Subscription will be canceled on 2026-12-09",
  "status": "active",
  "ends_at": "2026-12-09T00:24:35Z",
  "refund_eligible": false,
  "can_reactivate_until": "2026-12-09T00:24:35Z",
  "provider_cancel": "ok"
}
```

When no provider subscription can be found, the cancel **still succeeds**, but `provider_cancel` is `"not_found"` and `message` has a notice
appended:

`POST /api/v1/subscription/cancel` returns **200** (capture `51-cancel-usd-subscription-not-found`)

Response:
```json
{
  "message": "Subscription will be canceled on 2026-12-09. We could not find your subscription with our payment provider. If you are still being charged, please contact support so renewals can be stopped.",
  "status": "active",
  "ends_at": "2026-12-09T00:24:35Z",
  "refund_eligible": false,
  "can_reactivate_until": "2026-12-09T00:24:35Z",
  "provider_cancel": "not_found"
}
```

> **UX (explicit instructions):**
> - Show `message` as returned (especially when `provider_cancel` is `"not_found"`: tell the customer to contact support if they are still charged).
> - Say "no refund" (`refund_eligible: false`).
> - **No USD undo before the period end.** `can_reactivate_until` is returned (it equals `ends_at` here) but **there is no reactivation
>   endpoint**. Do not show a "reactivate" or "undo cancel" button for USD. The customer can only check out again after the period ends.
> - Cancel of a trial is a plain string 400.

`POST /api/v1/subscription/cancel` returns **400** (capture `47-cancel-trial-400`)

Request:
```json
{"reason": "testing", "immediate": false}
```

Response:
```json
{"detail": "Cannot cancel trial subscription. Trial will expire automatically."}
```

A provider failure while stopping renewals is a 502 with an object `detail`, nothing changed (the body is captured on the downgrade below; the
cancel endpoint returns the same body, from the code, not captured separately). A cancel that races a checkout answers 409 `subscription_changed`: **not exercised** (needs a concurrent change during
the provider call; body from code: `{"detail": {"code": "subscription_changed", "message": "Your subscription changed while we processed this
request. Please review it and try again."}}`).

NGN cancel keeps today's behaviour (immediate or end of period, with the existing refund rules); it was **not exercised in this run**.

### 6.2 `POST /api/v1/subscription/downgrade` (tenant admin)

For USD the downgrade is **scheduled for the period end**. The tier stays the same until then. The response adds `effective_at` and
`checkout_required: true`, plus `next_billing_amount` (minor units) and `next_billing_currency`. `next_billing_amount_kobo` is `null` for USD.

`POST /api/v1/subscription/downgrade` returns **200** (capture `55-downgrade-usd`)

Request:
```json
{"tier": "lite", "reason": "Too expensive"}
```

Response:
```json
{
  "success": true,
  "message": "Your plan will change to lite when your current period ends on 2026-12-09. Until then you keep growth.",
  "previous_tier": "growth",
  "new_tier": "lite",
  "next_billing_date": "2026-12-09T00:24:35Z",
  "next_billing_amount_kobo": null,
  "next_billing_amount": 1500,
  "next_billing_currency": "USD",
  "effective_at": "2026-12-09T00:24:35Z",
  "checkout_required": true,
  "warnings": []
}
```

> **UX (explicit instructions):**
> - A USD downgrade **happens at the end of the period and requires a new checkout.** At `effective_at` the customer must check out on the
>   smaller plan: tell them so, with the date and `next_billing_amount`.
> - Until `effective_at` the tenant keeps the current tier (capture `56`), cannot buy the smaller plan early (below), and nothing in
>   `my-subscription` names the target (§4).
> - No refund and no proration.

Before the period ends, buying the smaller plan is refused (plain string 400):

`POST /api/v1/subscription/upgrade/initialize` returns **400** (capture `57-init-usd-after-downgrade-before-period-end`)

Response:
```json
{"detail": "Lower-tier changes must use the downgrade flow. Please use the downgrade page to move to a lower plan."}
```

After the period ended, the same checkout is allowed at the **full** smaller-plan price (the period end was forced on the scratch database;
the status was still `active`):

`POST /api/v1/subscription/upgrade/initialize` returns **200** (capture `58-init-usd-after-period-end-smaller-plan`)

Request:
```json
{"tier": "lite", "billing_cycle": "monthly"}
```

Response:
```json
{
  "authorization_url": "https://checkout.flutterwave.example/pay/luran_usd_82f2f54f_f4f310fcfac7",
  "access_code": null,
  "reference": "luran_usd_82f2f54f_f4f310fcfac7",
  "amount": 1500,
  "currency": "USD",
  "provider": "flutterwave"
}
```

`POST /api/v1/subscription/upgrade/verify` returns **200** (capture `59-verify-usd-smaller-plan-success`)

Response:
```json
{
  "status": "success",
  "reference": "luran_usd_82f2f54f_f4f310fcfac7",
  "amount": 1500,
  "currency": "USD",
  "paid_at": "2026-11-09T00:24:35Z",
  "channel": "card",
  "customer_email": "dg.placeholder@example.com",
  "subscription_code": null,
  "provider": "flutterwave",
  "tier": "lite",
  "billing_cycle": "monthly"
}
```

Errors (plain strings, then the provider failure object):

`POST /api/v1/subscription/downgrade` returns **400** (capture `52-downgrade-usd-same-tier-400`)

Request:
```json
{"tier": "growth", "reason": "test"}
```

Response:
```json
{"detail": "Use upgrade endpoint for tier increases"}
```

`POST /api/v1/subscription/downgrade` returns **400** (capture `53-downgrade-usd-invalid-target-400`)

Request:
```json
{"tier": "trial", "reason": "test"}
```

Response:
```json
{"detail": "Choose lite, professional or growth to downgrade to"}
```

`POST /api/v1/subscription/downgrade` returns **502** (capture `54-downgrade-usd-provider-error`)

Response:
```json
{"detail": {"code": "provider_error", "message": "Payment provider error"}}
```

NGN behaviour is unchanged (immediate); **not exercised in this run**. Data over the new tier's limits is a 400 with an object `detail`
(`{"error": "data_exceeds_limits", "violations": [...], "message": ...}`, from code, **not exercised**).

## 7. Platform admin (super admin)

Auth: platform admin session (cookies from `POST /api/v1/platform/auth/login`). Most endpoints below need **super admin**. A tenant token
gets **401** (`Could not validate credentials`), a platform ADMIN below super admin gets **403**:

`POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/billing-currency` returns **403** (capture `118-override-plain-admin-403`)

Request:
```json
{"currency": "NGN", "reason": "Customer moved to Lagos"}
```

Response:
```json
{"detail": "Not enough permissions. Super admin access required."}
```

### 7.1 Currency override: `POST /api/v1/platform/subscriptions/{tenant_id}/billing-currency`

Body: `{"currency": "USD", "reason": "..."}` (`reason` is stored in the audit trail). If the tenant has a **live** subscription in the other
currency, the provider subscription is cancelled and access runs to the end of the paid period; the tenant re-subscribes in the new currency.
Without a live subscription (a trial, or a lapsed tenant) only the stored currency changes.

**Under the soft lock (spec §16) an override on a trial or lapsed tenant changes only the displayed/initial currency.** Checkout re-derives
the currency from the request country as soon as there is no active paid subscription (§2), so the override does not pin that tenant to the new
currency; it is not a lock. Show the admin this caveat.

**An override also voids the tenant's open Enterprise offer** (offers are priced in the old currency): the offer ids are recorded in the
history row and the audit entry (`voided_offer_ids`, ids only), `my-subscription.enterprise_offer` becomes `null` and the admin offer `GET`
answers 404 `offer_not_found`. A checkout the customer had already started for that offer is refused at payment time. On Flutterwave (reason `offer_void`):
logged with ids, and the cancel of the subscription it enrolled is attempted, but it is **not** flagged, so an operator refunds the charge from
the log. On Paystack the webhook flags every such refusal (`enterprise_charge_refused`) and attempts no cancel. Either way it can never undo the override. Create a new offer in the new currency afterwards. *(From the code and the tests; not captured live.)*

Trial tenant (`cancelled_subscription` false, `subscription_ends_at` null):

`POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/billing-currency` returns **200** (capture `121-override-trial-tenant`)

Request:
```json
{"currency": "NGN", "reason": "Customer moved to Lagos"}
```

Response:
```json
{
  "tenant_id": "7607cd85-9f8f-408e-9d09-49e21d3e9ba8",
  "billing_currency": "NGN",
  "billing_currency_locked_at": "2026-11-09T00:24:37.177484Z",
  "cancelled_subscription": false,
  "subscription_ends_at": null
}
```

Live USD subscription (Flutterwave cancelled, `cancelled_subscription` true, access to the period end):

`POST /api/v1/platform/subscriptions/82f2f54f-4b5c-487a-a48d-773165d53822/billing-currency` returns **200** (capture `124-override-live-usd-subscription`)

Request:
```json
{"currency": "NGN", "reason": "Customer moved to Lagos"}
```

Response:
```json
{
  "tenant_id": "82f2f54f-4b5c-487a-a48d-773165d53822",
  "billing_currency": "NGN",
  "billing_currency_locked_at": "2026-11-09T00:24:37.212528Z",
  "cancelled_subscription": true,
  "subscription_ends_at": "2026-12-12T00:24:35Z"
}
```

Errors:

`POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/billing-currency` returns **400** (capture `122-override-currency-unchanged-400`)

Request:
```json
{"currency": "NGN", "reason": "Customer moved to Lagos"}
```

Response:
```json
{"detail": {"code": "currency_unchanged", "message": "The tenant already bills in this currency."}}
```

`POST /api/v1/platform/subscriptions/11111111-1111-4111-8111-111111111111/billing-currency` returns **404** (capture `120-override-unknown-tenant-404`)

Request:
```json
{"currency": "NGN", "reason": "Customer moved to Lagos"}
```

Response:
```json
{"detail": {"code": "tenant_not_found", "message": "Tenant not found"}}
```

`POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/billing-currency` returns **422** (capture `119-override-invalid-currency-422`)

Response:
```json
{
  "detail": [
    {
      "type": "literal_error",
      "loc": [
        "body",
        "currency"
      ],
      "msg": "Input should be 'NGN' or 'USD'",
      "input": "EUR",
      "ctx": {
        "expected": "'NGN' or 'USD'"
      }
    }
  ]
}
```

Provider failure (nothing changed; `detail` is an object):

`POST /api/v1/platform/subscriptions/82f2f54f-4b5c-487a-a48d-773165d53822/billing-currency` returns **502** (capture `123-override-provider-error-502`)

Response:
```json
{"detail": {"code": "provider_error", "message": "Payment provider error"}}
```

409 `subscription_changed` (a checkout settled during the provider call) was **not reachable** in this run; 500 `override_not_recorded_retry`
(provider cancelled but the write failed; retry) was **not exercised**.

**Live NGN (Paystack) subscription: first attempt returned 502 although the simulated subscription was disabled (behaviour changed after
capture).** The fake's disable answer is Paystack's documented `{status, message}` with no `data` field, and `PaystackService.cancel_subscription`
read `result["data"]` after the call, so the app raised after Paystack had already disabled the subscription. **That bug is fixed after this
capture** (`cancel_subscription` now tolerates an answer without `data`; covered by a test, not re-captured): the first attempt now answers
**200** like the retry below. The captures `125`/`126` show the old behaviour and are kept for history:

`POST /api/v1/platform/subscriptions/cc71b8e6-1f36-43b3-b98d-426cb2822dcb/billing-currency` returns **502** (capture `125-override-live-ngn-subscription-first-attempt`)

Request:
```json
{"currency": "USD", "reason": "Customer relocated abroad"}
```

Response:
```json
{"detail": {"code": "provider_error", "message": "Payment provider error"}}
```

A retry succeeds because Paystack now reports the subscription as `non-renewing`, which counts as already stopped:

`POST /api/v1/platform/subscriptions/cc71b8e6-1f36-43b3-b98d-426cb2822dcb/billing-currency` returns **200** (capture `126-override-live-ngn-subscription-retry`)

Request:
```json
{"currency": "USD", "reason": "Customer relocated abroad"}
```

Response:
```json
{
  "tenant_id": "cc71b8e6-1f36-43b3-b98d-426cb2822dcb",
  "billing_currency": "USD",
  "billing_currency_locked_at": "2026-11-09T00:24:37.260050Z",
  "cancelled_subscription": true,
  "subscription_ends_at": "2026-12-09T00:24:34Z"
}
```

> Fixed after this capture (see above). Admin UI: on a 502 from this endpoint, tell the operator to retry once and to check the provider
> dashboard if it fails again.

### 7.2 Billing review flags

`GET /api/v1/platform/subscriptions/billing-flags?status=open|resolved|all` (default `open`) lists tenants whose first naira payment used a
non-NG card (`reason: "non_ng_card_on_naira"`). **The payment stands; the flag is for review only.** An invalid `status` is a 422.
Other reasons that can appear: `enterprise_charge_refused`, `enterprise_subscription_not_disabled`,
`enterprise_previous_subscription_not_cancelled` (§8.6), and, added after the captures, `paid_charge_on_closed_checkout` (a paid charge reached
a checkout that was already closed or refused: refund it), `currency_locked_charge_refused` (a charge in the other currency was paid while the
tenant's paid period was live: refund it) and `previous_subscription_not_cancelled` (the previous Flutterwave subscription could not be
cancelled when a new checkout settled, or another tenant holds it: stop it by hand) and `previous_subscription_unchanged` (the subscription
found for a new checkout is the one already recorded, so nothing was cancelled: check the customer has only one live subscription). All from code and tests, not captured. The list is ordered newest first by **last
activity**: a resolved flag that a new incident reopens moves to the top.

Flag row fields: `id`, `tenant_id`, `tenant_name`, `reason`, `card_country` (ISO-2 or null), `status` (`open` or `resolved`),
`payment_reference` (nullable), `created_at`, `reviewed_by` (nullable admin id), `reviewed_at` (nullable), `resolution` (nullable text).
**Trap: the fields are `reviewed_*`, not `resolved_*`.**

`GET /api/v1/platform/subscriptions/billing-flags` returns **200** (capture `110-billing-flags-list-open`)

Response:
```json
[
  {
    "id": "801c27ba-da77-4c16-841a-f94468e3012d",
    "tenant_id": "cc71b8e6-1f36-43b3-b98d-426cb2822dcb",
    "tenant_name": "placeholder_ng_ltd",
    "reason": "non_ng_card_on_naira",
    "card_country": "US",
    "status": "open",
    "payment_reference": "luran_sub_cc71b8e6_dc0d2467",
    "created_at": "2026-11-09T00:24:34.875080Z",
    "reviewed_by": null,
    "reviewed_at": null,
    "resolution": null
  }
]
```

`POST .../billing-flags/{flag_id}/resolve` with `{"resolution": "..."}`:

`POST /api/v1/platform/subscriptions/billing-flags/801c27ba-da77-4c16-841a-f94468e3012d/resolve` returns **200** (capture `112-billing-flag-resolve`)

Request:
```json
{"resolution": "Checked: a travelling customer, payment accepted"}
```

Response:
```json
{
  "id": "801c27ba-da77-4c16-841a-f94468e3012d",
  "tenant_id": "cc71b8e6-1f36-43b3-b98d-426cb2822dcb",
  "tenant_name": "placeholder_ng_ltd",
  "reason": "non_ng_card_on_naira",
  "card_country": "US",
  "status": "resolved",
  "payment_reference": "luran_sub_cc71b8e6_dc0d2467",
  "created_at": "2026-11-09T00:24:34.875080Z",
  "reviewed_by": "f6cfa38c-b2d2-45f9-a521-6007348fc329",
  "reviewed_at": "2026-11-09T00:24:36.603717Z",
  "resolution": "Checked: a travelling customer, payment accepted"
}
```

Already resolved (409), unknown (404), invalid status (422):

`POST /api/v1/platform/subscriptions/billing-flags/801c27ba-da77-4c16-841a-f94468e3012d/resolve` returns **409** (capture `113-billing-flag-resolve-again`)

Response:
```json
{"detail": {"code": "already_resolved", "message": "This billing flag has already been resolved."}}
```

`POST /api/v1/platform/subscriptions/billing-flags/11111111-1111-4111-8111-111111111111/resolve` returns **404** (capture `114-billing-flag-resolve-unknown`)

Response:
```json
{"detail": {"code": "flag_not_found", "message": "Billing flag not found"}}
```

`GET /api/v1/platform/subscriptions/billing-flags?status=bogus` returns **422** (capture `111-billing-flags-list-invalid-status`)

Response:
```json
{
  "detail": [
    {
      "type": "literal_error",
      "loc": [
        "query",
        "status"
      ],
      "msg": "Input should be 'open', 'resolved' or 'all'",
      "input": "bogus",
      "ctx": {
        "expected": "'open', 'resolved' or 'all'"
      }
    }
  ]
}
```

### 7.3 Tenants and subscription details

`GET /api/v1/platform/tenants` (a list) and `GET /api/v1/platform/tenants/{id}` gain `billing_currency` (`"NGN"` or `"USD"`, never null) and
`billing_provider` (`"paystack"`, `"flutterwave"` or `null`). **The tenants list has no `total_revenue` field**, before or now. First row
shown, with the unchanged marketing fields trimmed:

`GET /api/v1/platform/tenants?limit=20` returns **200** (capture `98-platform-tenants-list`)

Response:
```json
{
  "name": "placeholder_no_subscription_inc",
  "status": "active",
  "id": "129c77bf-755d-494e-9d4f-fd29b0285b51",
  "subscription_tier": "lite",
  "subscription_status": "active",
  "billing_cycle": "monthly",
  "billing_currency": "USD",
  "billing_provider": "flutterwave"
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

Tenant detail (the same two new fields among many unchanged ones; trimmed):

`GET /api/v1/platform/tenants/6e6be0a5-90a6-4835-9c33-814dd5915ec4` returns **200** (capture `99-platform-tenant-detail`)

Response:
```json
{
  "name": "placeholder_us_inc",
  "status": "active",
  "id": "6e6be0a5-90a6-4835-9c33-814dd5915ec4",
  "subscription_tier": "professional",
  "subscription_status": "active",
  "billing_cycle": "monthly",
  "subscription_starts_at": "2026-11-09T00:24:35Z",
  "subscription_ends_at": "2026-12-09T00:24:35Z",
  "billing_currency": "USD",
  "billing_provider": "flutterwave"
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

`GET /api/v1/platform/subscriptions/{tenant_id}` gains `billing_currency`, `billing_provider`, `billing_currency_locked` and
`revenue_by_currency`. **`revenue_by_currency` is an object of minor-unit integers keyed by currency** (here 1500 + 3001 cents of USD).
**`total_revenue_naira` is a major-unit float of NGN payments only** (it summed all currencies before; it no longer does). `recent_changes` is
trimmed to one row:

`GET /api/v1/platform/subscriptions/6e6be0a5-90a6-4835-9c33-814dd5915ec4` returns **200** (capture `100-platform-subscription-details-usd`)

Response:
```json
{
  "tenant_id": "6e6be0a5-90a6-4835-9c33-814dd5915ec4",
  "tenant_name": "placeholder_us_inc",
  "subscription_tier": "professional",
  "subscription_status": "active",
  "billing_cycle": "monthly",
  "trial_ends_at": null,
  "subscription_starts_at": "2026-11-09T00:24:35Z",
  "has_overrides": false,
  "override_fields": [],
  "billing_currency": "USD",
  "billing_provider": "flutterwave",
  "billing_currency_locked": true,
  "recent_changes": [
    {
      "id": "a9414f37-984a-4dd8-899b-7a21925e6761",
      "tenant_id": "6e6be0a5-90a6-4835-9c33-814dd5915ec4",
      "action": "cancellation",
      "previous_tier": "professional",
      "new_tier": "professional",
      "previous_status": "active",
      "new_status": "active",
      "changed_by_type": "user",
      "changed_by_name": "us.placeholder@example.com",
      "reason": "Closing the account",
      "created_at": "2026-11-09T00:24:35.307434Z"
    }
  ],
  "total_payments": 2,
  "total_revenue_naira": 0.0,
  "revenue_by_currency": {
    "USD": 4501
  }
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

NGN tenant (`total_revenue_naira` 15000.0 and `revenue_by_currency.NGN` 1500000 are the same money in two units):

`GET /api/v1/platform/subscriptions/cc71b8e6-1f36-43b3-b98d-426cb2822dcb` returns **200** (capture `101-platform-subscription-details-ngn`)

Response:
```json
{
  "billing_currency": "NGN",
  "billing_provider": "paystack",
  "billing_currency_locked": true,
  "total_payments": 1,
  "total_revenue_naira": 15000.0,
  "revenue_by_currency": {
    "NGN": 1500000
  }
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

### 7.4 Financials and analytics

`/api/v1/platform/financials/{revenue-breakdown,payment-analytics,summary,forecast}?currency=NGN|USD` (default NGN; anything else 422). The
response `currency` echoes the request and `available_currencies` lists the currencies that have payments. **Every money figure is a
major-unit float in the requested currency** (naira for NGN, dollars for USD). **Never sum two calls with different currencies.**
(The older names `/financial-summary` and `/subscription-forecast` do not exist.)

Revenue breakdown, USD (`daily_revenue` trimmed to the last day):

`GET /api/v1/platform/financials/revenue-breakdown?currency=USD` returns **200** (capture `102-financials-revenue-breakdown-usd`)

Response:
```json
{
  "period": {
    "start": "2026-10-10T00:24:36.503172",
    "end": "2026-11-09T00:24:36.503172",
    "days": 30
  },
  "total_revenue": 1425.01,
  "total_payments": 8,
  "average_revenue_per_payment": 178.12625,
  "revenue_by_tier": {
    "lite": 45.0,
    "professional": 110.01,
    "growth": 70.0,
    "enterprise": 1200.0
  },
  "payment_counts_by_tier": {
    "lite": 3,
    "professional": 3,
    "growth": 1,
    "enterprise": 1
  },
  "revenue_by_billing_cycle": {
    "monthly": 225.01,
    "annual": 1200.0
  },
  "payment_counts_by_cycle": {
    "monthly": 7,
    "annual": 1
  },
  "daily_revenue": {
    "2026-11-09": 1425.01
  },
  "currency": "USD",
  "available_currencies": [
    "NGN",
    "USD"
  ]
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

Payment analytics, USD:

`GET /api/v1/platform/financials/payment-analytics?currency=USD` returns **200** (capture `103-financials-payment-analytics-usd`)

Response:
```json
{
  "period_days": 30,
  "total_attempts": 11,
  "status_counts": {
    "success": 8,
    "failed": 2,
    "pending": 1
  },
  "success_rate": 72.72727272727273,
  "successful_revenue": 1425.01,
  "potential_lost_revenue": 60.01,
  "payment_methods": {
    "unknown": {
      "count": 3.0,
      "success": 0.0,
      "failed": 2.0,
      "success_rate": 0.0
    },
    "card": {
      "count": 8.0,
      "success": 8.0,
      "failed": 0.0,
      "success_rate": 100.0
    }
  },
  "recent_failures": [
    {
      "payment_reference": "luran_usd_7607cd85_20daadaf2fb1",
      "amount": 30.0,
      "tenant_id": "7607cd85-9f8f-408e-9d09-49e21d3e9ba8",
      "created_at": "2026-11-09T00:24:36.373945+00:00"
    },
    {
      "payment_reference": "luran_usd_6e6be0a5_4921999cc5ff",
      "amount": 30.01,
      "tenant_id": "6e6be0a5-90a6-4835-9c33-814dd5915ec4",
      "created_at": "2026-11-09T00:24:35.239062+00:00"
    }
  ],
  "currency": "USD",
  "available_currencies": [
    "NGN",
    "USD"
  ]
}
```

Forecast, USD:

`GET /api/v1/platform/financials/forecast?currency=USD` returns **200** (capture `105-financials-forecast-usd`)

Response:
```json
{
  "current_mrr": 110.0,
  "current_arr": 1320.0,
  "monthly_growth_rate": 0.0,
  "forecast_months": 6,
  "forecast": [
    {
      "month": 1,
      "date": "2026-12",
      "projected_mrr": 110.0,
      "projected_arr": 1320.0
    },
    {
      "month": 2,
      "date": "2027-01",
      "projected_mrr": 110.0,
      "projected_arr": 1320.0
    }
  ],
  "total_projected_revenue": 660.0,
  "currency": "USD",
  "available_currencies": [
    "NGN",
    "USD"
  ],
  "disclaimer": "Limited historical conversion data; growth assumed at 0% for this forecast window."
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

Summary: the `revenue`, `payments` and `forecast` blocks each carry their own `currency` and `available_currencies`; the **`refunds` block
carries counts only** (`period`, `total_refunds`, `refunds_by_tier`, `refunds_by_reason`, `recent_refunds`) and has **no** `currency` or
`available_currencies`. See
`104-financials-summary-usd` (USD) and `106-financials-summary-ngn-default` (no `currency`: NGN). Top-level keys of the USD summary:

`GET /api/v1/platform/financials/summary?currency=USD` returns **200** (capture `104-financials-summary-usd`)

Response:
```json
{"currency": "USD", "available_currencies": ["NGN", "USD"], "generated_at": "2026-11-09T00:24:36.525523"}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

Invalid currency:

`GET /api/v1/platform/financials/summary?currency=EUR` returns **422** (capture `107-financials-invalid-currency`)

Response:
```json
{
  "detail": [
    {
      "type": "literal_error",
      "loc": [
        "query",
        "currency"
      ],
      "msg": "Input should be 'NGN' or 'USD'",
      "input": "EUR",
      "ctx": {
        "expected": "'NGN' or 'USD'"
      }
    }
  ]
}
```

Revenue metrics `GET /api/v1/platform/analytics/revenue` (and the `revenue` block of `/analytics/dashboard`, capture
`109-analytics-dashboard-summary`): **the legacy `mrr`, `arr`, `revenue_by_tier` are NGN tenants only, major-unit floats**; the new
`mrr_by_currency` is **minor-unit integers for every currency**:

`GET /api/v1/platform/analytics/revenue` returns **200** (capture `108-analytics-revenue-mrr-by-currency`)

Response:
```json
{
  "mrr": 15000.0,
  "arr": 180000.0,
  "mrr_growth_rate": 17.647058823529413,
  "revenue_by_tier": {
    "lite": 15000.0
  },
  "currency": "NGN",
  "mrr_by_currency": {
    "NGN": 1500000,
    "USD": 11000
  }
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

### 7.5 Enterprise quote and offers

See §8 (quote: `POST /api/v1/platform/pricing/enterprise/calculate`; offers: `POST` / `GET /api/v1/platform/subscriptions/{tenant_id}/enterprise-offer`).

## 8. Enterprise (priced per team member, paid by card)

Enterprise is **not self-serve**. A platform super admin creates an *offer* for a tenant; the tenant then pays it through the normal checkout
with `tier: "enterprise"`. Bodies below come from the live HTTP captures in this run, except where a block says it comes from the earlier
TestClient captures (`.superpowers/sdd/2026-11-08-dual-currency-billing/captures-task-12/`). Ids, references and tenant names are
**placeholders**. Provider calls (plan creation, checkout link, charge) ran against the capture script's fake servers.

### 8.1 Price

> **Do not use the legacy `GET /api/v1/platform/pricing/enterprise/tiers` or `/enterprise/compare`.** They still serve the OLD per-conversation
> price schedule, which no offer charges. Only `POST /api/v1/platform/pricing/enterprise/calculate` (below) quotes what an offer costs.

NGN 300000 kobo (₦3,000) or USD 300 cents ($3) **per member per month**; annual is 10 x monthly. The amount is always computed by the server
from `members`, `billing_cycle` and the tenant's own currency; no request can set an amount or currency.

**Quote, USD 25 members monthly:** `POST /api/v1/platform/pricing/enterprise/calculate` (super admin)

`POST /api/v1/platform/pricing/enterprise/calculate` returns **200** (capture `77-enterprise-quote-usd-monthly`)

Request:
```json
{"members": 25, "billing_cycle": "monthly", "currency": "USD"}
```

Response:
```json
{
  "currency": "USD",
  "members": 25,
  "billing_cycle": "monthly",
  "per_member_monthly": 300,
  "monthly_total": 7500,
  "total": 7500,
  "total_display": "$75"
}
```

**Quote, NGN 25 members annual:**

`POST /api/v1/platform/pricing/enterprise/calculate` returns **200** (capture `78-enterprise-quote-ngn-annual`)

Request:
```json
{"members": 25, "billing_cycle": "annual", "currency": "NGN"}
```

Response:
```json
{
  "currency": "NGN",
  "members": 25,
  "billing_cycle": "annual",
  "per_member_monthly": 300000,
  "monthly_total": 7500000,
  "total": 75000000,
  "total_display": "₦750,000"
}
```

The old `{"conversations": n}` body is retired and returns a 422 (FastAPI list; it also lists the missing required fields):

`POST /api/v1/platform/pricing/enterprise/calculate` returns **422** (capture `79-enterprise-quote-old-conversations-body`)

Response:
```json
{"detail": [{"type": "extra_forbidden", "loc": ["body", "conversations"], "msg": "Extra inputs are not permitted", "input": 50000}]}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

The quote does not apply the offer size cap below.

### 8.2 Offer lifecycle (what the FE must show)

- A tenant has **at most one open offer**. Creating a new offer **voids** the previous open one. A void offer can never be paid, so if the
  tenant is on a checkout page for an older offer it will be refused (captures `95`, `96`).
- An offer **expires 14 days after creation**. An expired offer disappears from `my-subscription`, from the admin GET (404) and cannot be
  checked out. A payment made before the 14 days ended still counts even if it is confirmed later. *(From code and tests that edit the offer's
  timestamp; not waited out live.)*
- An offer is **paid once**. After settlement it is `paid` and never offered again.
- **UX:** show the offer's `amount_display`, `members` and `billing_cycle` on the billing page and say "valid for 14 days". Never let the user
  edit the amount.
- `members` is capped so the first charge fits the payment record: **annual NGN allows at most 666 members** (verified with 667, capture `85`);
  monthly NGN 6,666; annual USD 666,666; monthly USD 6,666,666 (from the code constants, not captured).

### 8.3 Admin: `POST` / `GET /api/v1/platform/subscriptions/{tenant_id}/enterprise-offer` (super admin only)

Body: `{"members": int >= 1, "billing_cycle": "monthly" | "annual", "reason": "3-500 chars"}`. Create answers **200** (not 201). *(An extra
`amount` or `currency` in the body is ignored: from the schema and tests, not in the captures.)*

**Create, USD tenant (Flutterwave plan):**

`POST /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` returns **200** (capture `82-enterprise-offer-create-usd`)

Request:
```json
{"members": 25, "billing_cycle": "monthly", "reason": "Signed 25 seat deal"}
```

Response:
```json
{
  "offer_id": "a7fa7a77-7c89-48e3-a746-15fc22cbb610",
  "currency": "USD",
  "members": 25,
  "billing_cycle": "monthly",
  "amount": 7500,
  "amount_display": "$75",
  "provider": "flutterwave",
  "status": "open"
}
```

**Create, NGN tenant (Paystack plan):**

`POST /api/v1/platform/subscriptions/976888bd-df0f-4588-9a36-ddde213eecfa/enterprise-offer` returns **200** (capture `86-enterprise-offer-create-ngn`)

Request:
```json
{"members": 25, "billing_cycle": "monthly", "reason": "Signed 25 seat deal"}
```

Response:
```json
{
  "offer_id": "0be8389f-d007-4d74-bb21-b12ff1b212d5",
  "currency": "NGN",
  "members": 25,
  "billing_cycle": "monthly",
  "amount": 7500000,
  "amount_display": "₦75,000",
  "provider": "paystack",
  "status": "open"
}
```

**Second offer for the same tenant** (the first becomes `void`; this is the one `my-subscription` then shows):

`POST /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` returns **200** (capture `84-enterprise-offer-create-second-voids-first`)

Request:
```json
{"members": 40, "billing_cycle": "annual", "reason": "Signed 40 seat deal"}
```

Response:
```json
{
  "offer_id": "a0c48700-8858-4c9a-89dc-9879b1850632",
  "currency": "USD",
  "members": 40,
  "billing_cycle": "annual",
  "amount": 120000,
  "amount_display": "$1,200",
  "provider": "flutterwave",
  "status": "open"
}
```

**GET the open offer** (the `my-subscription` shape plus `provider` and `status`):

`GET /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` returns **200** (capture `83-enterprise-offer-get-200`)

Response:
```json
{
  "offer_id": "a7fa7a77-7c89-48e3-a746-15fc22cbb610",
  "currency": "USD",
  "members": 25,
  "billing_cycle": "monthly",
  "amount": 7500,
  "amount_display": "$75",
  "provider": "flutterwave",
  "status": "open"
}
```

**GET when there is no open (unexpired) offer:**

`GET /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` returns **404** (capture `80-enterprise-offer-get-404`)

Response:
```json
{"detail": {"code": "offer_not_found", "message": "No open Enterprise offer"}}
```

Error shapes (admin endpoints):

**Too many members:**

`POST /api/v1/platform/subscriptions/976888bd-df0f-4588-9a36-ddde213eecfa/enterprise-offer` returns **422** (capture `85-enterprise-offer-create-members-too-large`)

Request:
```json
{"members": 667, "billing_cycle": "annual", "reason": "Too big"}
```

Response:
```json
{"detail": {"code": "members_too_large", "message": "That team size is above the largest Enterprise price that can be charged online."}}
```

**No card provider configured for the tenant's currency** (second app instance with the USD provider unset):

`POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/enterprise-offer` returns **503** (capture `87-enterprise-offer-create-checkout-unavailable`)

Request:
```json
{"members": 25, "billing_cycle": "monthly", "reason": "Signed 25 seat deal"}
```

Response:
```json
{"detail": {"code": "checkout_unavailable", "message": "No card provider is configured for this tenant's currency."}}
```

**A tenant (non-admin) token:**

`POST /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` returns **401** (capture `81-enterprise-offer-create-tenant-token-401`)

Request:
```json
{"members": 5, "billing_cycle": "monthly", "reason": "five seats"}
```

Response:
```json
{"detail": "Could not validate credentials"}
```

Other errors (not in this run's captures; from code): 404 `{"detail": {"code": "tenant_not_found", ...}}` for an unknown tenant; 422 (standard
validation shape) for `members < 1`, a reason shorter than 3 or longer than 500 characters, or a bad cycle; 502
`{"code": "provider_error", "message": "Payment provider error"}` when the provider cannot create the plan (nothing stored); 409
`subscription_changed` if the tenant's currency changed while the plan was being created; 500 `offer_not_recorded` (retry). **401 vs 403:** a
tenant token or no token gets **401**; a platform staff member below super admin gets **403** (verified on the override endpoint, which uses the
same dependency; capture `118`).

### 8.4 Tenant: my-subscription and checkout

`my-subscription` with an open offer is in §4 (capture `88`). Checkout:

**`POST /api/v1/subscription/upgrade/initialize`, tier `enterprise`, USD offer:**

`POST /api/v1/subscription/upgrade/initialize` returns **200** (capture `91-init-enterprise-usd`)

Request:
```json
{"tier": "enterprise", "billing_cycle": "annual", "checkout_country": "NG"}
```

Response:
```json
{
  "authorization_url": "https://checkout.flutterwave.example/pay/luran_usd_cedc5ca3_bf0c2be27109",
  "access_code": null,
  "reference": "luran_usd_cedc5ca3_bf0c2be27109",
  "amount": 120000,
  "currency": "USD",
  "provider": "flutterwave"
}
```

**Same, NGN offer** (Paystack: `access_code` is set, reference starts `luran_ent_`):

`POST /api/v1/subscription/upgrade/initialize` returns **200** (capture `92-init-enterprise-ngn`)

Request:
```json
{"tier": "enterprise", "billing_cycle": "monthly"}
```

Response:
```json
{
  "authorization_url": "https://checkout.paystack.example/luran_ent_976888bd_a0e7c6f035fd",
  "access_code": "AC_placeholder4",
  "reference": "luran_ent_976888bd_a0e7c6f035fd",
  "amount": 7500000,
  "currency": "NGN",
  "provider": "paystack"
}
```

Rules:
- Currency, provider, plan and amount come from the offer; `checkout_country` is ignored for enterprise (capture 91 sent `"NG"` on a USD offer).
- `billing_cycle` in the request **must equal the offer's** cycle, else 400 (plain string).
- No offer, a void/paid/expired offer, or a tenant whose billing currency changed since the offer: **400** with a plain string `detail`.

**Enterprise without an offer:**

`POST /api/v1/subscription/upgrade/initialize` returns **400** (capture `89-init-enterprise-without-offer-400`)

Response:
```json
{"detail": "Enterprise needs an offer from our team first. Contact sales to get your Enterprise offer."}
```

**Wrong billing cycle:**

`POST /api/v1/subscription/upgrade/initialize` returns **400** (capture `90-init-enterprise-wrong-cycle-400`)

Response:
```json
{"detail": "The billing cycle does not match your Enterprise offer."}
```

- If the provider configuration changed since the offer was created: **503** `checkout_unavailable` (from the earlier TestClient capture
  `initialize_enterprise_503_unset`, **not re-run over HTTP**):

```json
{
  "detail": {
    "code": "checkout_unavailable",
    "message": "Card checkout in this currency is not available yet. Please contact us."
  }
}
```

- An enterprise tenant may buy a **new** offer (a different seat count); the previous provider subscription is cancelled when the new payment
  settles. There is no upgrade credit for enterprise. *(From code; not exercised.)*

### 8.5 Verify and refusals

**`POST /api/v1/subscription/upgrade/verify` (Flutterwave) settling the offer:**

`POST /api/v1/subscription/upgrade/verify` returns **200** (capture `93-verify-enterprise-usd-success`)

Request:
```json
{"reference": "luran_usd_cedc5ca3_bf0c2be27109", "transaction_id": "9030"}
```

Response:
```json
{
  "status": "success",
  "reference": "luran_usd_cedc5ca3_bf0c2be27109",
  "amount": 120000,
  "currency": "USD",
  "paid_at": "2026-11-09T00:24:36Z",
  "channel": "card",
  "customer_email": "eu.placeholder@example.com",
  "subscription_code": null,
  "provider": "flutterwave",
  "tier": "enterprise",
  "billing_cycle": "annual"
}
```

After settlement `my-subscription.subscription_tier` is `"enterprise"` and `enterprise_offer` is `null` (the offer is paid): capture `94`.

A charge that does not match the offer (wrong amount or currency, the offer void, expired when the customer paid, already paid by another
payment, or another tenant's offer) is **refused**: the row is marked failed, the tenant is not upgraded. Live example: the customer paid the
checkout of an offer that was voided in the meantime (captures `95` creating the replacement offer, `96` the refusal, `97` the unchanged
tenant):

`POST /api/v1/subscription/upgrade/verify` returns **409** (capture `96-verify-enterprise-usd-refused-409`)

Request:
```json
{"reference": "luran_usd_7607cd85_20daadaf2fb1", "transaction_id": "9031"}
```

Response:
```json
{
  "detail": {
    "code": "payment_mismatch",
    "message": "This payment does not match the checkout. You have not been upgraded; contact support if you were charged."
  }
}
```

`GET /api/v1/subscription/my-subscription` returns **200** (capture `97-my-subscription-after-refused-enterprise-payment`)

Response:
```json
{
  "subscription_tier": "trial",
  "subscription_status": "trialing",
  "enterprise_offer": {
    "offer_id": "2956d2a1-7d5e-4e07-a050-7b1b9f0345c9",
    "currency": "USD",
    "members": 12,
    "billing_cycle": "monthly",
    "amount": 3600,
    "amount_display": "$36"
  }
}
```

_Trimmed in this guide (fields removed only; the capture file has the full body)._

> **UX (explicit instruction):** show the `message` and tell the customer to contact support if they were charged. A refused paid charge is a
> **manual refund**; the FE cannot fix it. For Paystack (NGN) the subscription is settled by the webhook, so verify only reports status; for an
> Enterprise payment the webhook refused, verify returns this same 409 instead of Paystack's live "success".

**Paystack Enterprise: `my-subscription` is the authority, not the verify answer.** For an Enterprise charge paid through Paystack (NGN),
`POST /upgrade/verify` can report `"status": "success"` (Paystack's own view of the charge) before our webhook has judged it, and the webhook may
still **refuse** the charge. After verify says success the FE must therefore NOT show "you are now Enterprise" on that alone. Re-read
`GET /api/v1/subscription/my-subscription` and confirm the payment as follows:

- **First Enterprise purchase** (the tenant was not Enterprise before): `subscription_tier == "enterprise"` (and `enterprise_offer == null`,
  because the paid offer is no longer open) is the confirmation.
- **A tenant that is ALREADY Enterprise buying a new offer (a different seat count):** `subscription_tier == "enterprise"` and a `null`
  `enterprise_offer` do **not** prove the payment. An offer that expired or was voided, plus a webhook refusal, produces exactly the same view.
  Confirm instead by the **billing period moving forward** (`subscription_starts_at` / `subscription_ends_at` / `next_billing_date` later than
  before the payment), never by the tier and a null offer alone. *(Inferred from the code path; not
  exercised live: no already-Enterprise tenant was bought a second offer in this run.)*

While the confirmation has not appeared, show a "confirming your payment" state and poll `my-subscription` every 3 seconds for up to about
30 seconds; if it never confirms, tell the customer to contact support. *(Not live-exercised: inferred from the code path; a verify that follows
an already-refused webhook returns the 409 above. The Paystack Enterprise settlement itself was not run.)*

### 8.6 Operations the FE does not drive (so nobody is surprised)

- A refused **paid** Paystack Enterprise charge raises a billing review flag (`reason: "enterprise_charge_refused"`) in
  `GET /api/v1/platform/subscriptions/billing-flags` so an operator refunds it and stops any recurring subscription. Other flag reasons that can
  appear: `enterprise_subscription_not_disabled`, `enterprise_previous_subscription_not_cancelled`. Flags carry the payment reference only, never
  an e-mail. *(From code; not exercised.)*
- Changing an Enterprise tenant's billing currency (admin override) cancels its live provider subscription at the period end, like a paid tier.
  *(From code; not exercised.)*

### 8.7 Enterprise verification

The Enterprise rows of §9 are the table. In short: quote, offer create/get, errors, `my-subscription`, initialize, verify success and refusal
were **verified over HTTP against the fake providers** in this run; the Paystack Enterprise settlement, the void-offer subscription disable and
the previous-subscription cancel are **not exercised** here (earlier TestClient runs called the handlers with provider doubles); offer expiry
was tested by editing the timestamp in earlier runs, not by waiting.

## 9. Verification table

Labels: **live** = verified live over HTTP against the locally running app (no provider involved in the behaviour); **fake** = verified through
the capture script's fake provider (simulated provider side); **not exercised** = not run, with the reason.

| Behaviour | Status | Evidence |
|---|---|---|
| Plans NGN / USD / default / invalid currency (422), trial tier listed, legacy kobo fields NGN-only | live | `02`-`05` |
| USD plans and `my-subscription` with `checkout_available: false` | live (second instance, USD provider unset) | `06`, `14` |
| Signup: `signup_country` NG / US / unusable (ignored) / `pricing_currency` 422 | live | `07`-`10`, `11`-`13` |
| `my-subscription` trial NG, trial US, trial unusable country | live | `11`-`13` |
| `my-subscription` paid NGN, paid USD, after cancel, downgrade scheduled, offer, Enterprise paid, after override | fake (state reached through simulated provider flows) | `24`, `38`, `50`, `56`, `88`, `94`, `127` |
| Checkout validation errors (invalid tier / cycle, lower or equal tier) | live | `15`, `16`, `26`, `42`, `57` |
| Initialize NGN from NG; lock (NGN); request country beats signup currency | fake (Paystack) | `17`, `25`, `27` |
| Initialize USD (US country, no country, lock with NG country) | fake (Flutterwave) | `28`, `29`, `39` |
| USD upgrade credit (amount below plan price) | fake; the period was back-dated through the scratch database | `39`, `40` |
| Initialize 502 `provider_error` (object `detail`) | fake | `45` |
| Initialize 503 `checkout_unavailable` (object `detail`) | live (second instance, USD provider unset) | `46` |
| Verify Paystack (success before the webhook; tier unchanged until the webhook) | fake | `18`, `19` |
| Verify Flutterwave: pending, success, repeat, credited upgrade, after webhook | fake | `35`-`37`, `40`, `67` |
| Verify errors: 400 `invalid_transaction`, 404, 403 | live | `30`-`33` |
| Verify 409 `payment_mismatch`, 502 `provider_error` | fake | `44`, `34` |
| USD cancel (immediate ignored), repeat, `not_found`, trial 400 | fake (trial 400: live) | `47`-`51` |
| USD downgrade scheduled; early checkout refused; checkout after period end | fake; period end forced on the scratch database | `55`-`59` |
| Downgrade errors (same tier, invalid target) | live; 502 fake | `52`, `53`, `54` |
| Flutterwave webhook: bad / missing hash, invalid JSON, missing event | live | `60`-`63` |
| Flutterwave webhook: initial charge, duplicate, provider down (500), renewal, cancel event, disputes, unknown event | fake; events sent by the script | `64`-`76` |
| Paystack webhook: bad signature, `charge.success`, replay, `subscription.create` | fake; events sent by the script | `20`-`23` |
| Currency override: trial tenant, unchanged 400, unknown 404, 422, 403 plain admin | live | `118`-`122` |
| Currency override with a live USD / NGN subscription, 502 | fake | `123`-`126` |
| Billing flags list / resolve / 409 / 404 / 422 | live (the flag itself came from a simulated Paystack `charge.success`) | `110`-`115` |
| Tenants list and detail, subscription details (`billing_currency`, `revenue_by_currency`) | live (data from simulated payments) | `98`-`101` |
| Financials `currency=USD` (+ NGN default, 422), `mrr_by_currency`, dashboard summary | live (data from simulated payments) | `102`-`109` |
| Enterprise quote USD / NGN, old body 422 | live | `77`-`79` |
| Enterprise offer create (USD, NGN), second voids first, get 200 / 404, 422 too large, 401 tenant token | fake (plan creation); 404/422/401 live | `80`-`86` |
| Enterprise offer 503 `checkout_unavailable` | live (second instance) | `87` |
| Enterprise initialize (USD, NGN), no offer 400, wrong cycle 400, verify settles, refusal 409 | fake | `88`-`97` |
| Enterprise 503 when the provider configuration changed since the offer | earlier TestClient capture only; not re-run | task-12 `initialize_enterprise_503_unset` |
| Enterprise settlement on Paystack (webhook), void-offer subscription disable, previous-subscription cancel, already-Enterprise buying a new offer | **not exercised** (needs a Paystack settlement round trip; handlers were tested with provider doubles) | n/a |
| Offer expiry after 14 days | **not exercised live** (earlier tests edit the timestamp) | n/a |
| 409 `subscription_changed`, 500 `override_not_recorded_retry`, 500 `settlement_failed` | **not exercised** (need a concurrent change or an injected failure) | n/a |
| NGN cancel and NGN downgrade after this change | **not exercised** (unchanged code path) | n/a |
| Non-admin tenant user on admin-only endpoints; 429 rate limits; status words `past_due`, `canceled`, `expired` | **not exercised** | n/a |
| Failed or `past_due` Flutterwave renewal; underpaid renewal | **not exercised** (code only) | n/a |
| Real card-country flag from a real Paystack charge | **not exercised** (the flag came from a simulated `country_code: "US"`) | n/a |
| Email delivery of any billing notice | **not exercised** (SMTP not configured) | n/a |
| **Behaviour changed after capture (fix wave B), covered by tests only, not re-captured:** a declined or foreign-reference verify answers the same 409 `payment_mismatch` but no longer closes the checkout (a later paid retry under the same reference settles); a charge in the other currency paid during a live paid period is refused (409, flagged); the Paystack override/cancel no longer 502s on the documented disable answer; a Flutterwave `subscription.cancelled` event now only acts after the provider confirms the subscription stopped (captures `72`/`73` predate this); a currency override voids the open Enterprise offer | tests (no live HTTP run) | `tests/billing/` (fix wave B) |

### Owner-observed on staging, 2026-11-09 (real provider round trips; NO payloads captured)

The owner ran these by hand on `staging` against the real providers after the billing code deployed (`57e922e`). They prove the flows work end
to end. They do **not** replace the shapes above: no request or response body was saved, so every body in this guide is still the fake-provider
capture. Treat these rows as "behaviour confirmed by a human", not "shape verified live".

| Behaviour | Status | Evidence |
|---|---|---|
| USD checkout for a Lite plan from outside Nigeria (VPN): checkout opened, subscription showed active in the dashboard, confirmation e-mail arrived | **owner-observed live** (Flutterwave) | owner report 2026-11-09; no capture |
| USD upgrade Lite to Professional with the unused-time credit: charged **$25** instead of $40, because $15 had been paid earlier the same day (that is $40 minus the $15 credit); the upgrade went through | **owner-observed live** (Flutterwave) | owner report 2026-11-09; no capture |
| NGN upgrade Lite to Professional on Paystack (regression check: Paystack path still works after the dual-currency change) | **owner-observed live** (Paystack) | owner report 2026-11-09; no capture |

Still **not exercised on a real provider**: Flutterwave renewal, USD cancel, USD downgrade at period end, disputes, the custom Enterprise first
charge, webhook-only paths, and everything listed below. Whoever runs them next should save the request and response bodies so these rows can
be promoted from "owner-observed" to "verified live" and the guide's shapes can be corrected.

### Unverified on a real sandbox (shapes the code assumes; the captures cannot confirm them)

These are provider behaviours. The fake servers were written from the code's reading of the providers' public docs, so a green capture says
nothing about them. One sandbox or staging check is owed for each before production.

1. **Flutterwave custom first charge:** `POST /payments` with `payment_plan` **and** `amount` (the credited upgrade charge) being accepted, and
   the subscription then renewing at the plan's own price.
2. **`amount` vs `charged_amount`:** verification compares the provider's `amount`; the real field that carries what the customer paid may
   differ.
3. **Renewal `tx_ref` shape:** the renewal capture used an arbitrary reference (`69`/`70`).
4. **`subscription.cancelled` and dispute payload shapes** (`72`, `74`, `75`): written from the code's reading, not from a delivery.
5. **Plan-id presence in verify payloads:** used only to prove a failed charge is the tenant's own renewal (not exercised).
6. **Flutterwave cancelled-subscription status string** (`cancelled`): used to treat a failed cancel as already stopped.
7. **Paystack `get_subscription` fields:** `email_token`, `next_payment_date`, `customer.customer_code`, `plan.plan_code` and the status words
   (`non-renewing`, ...). The fail-closed previous-Paystack-subscription cancel (after an Enterprise settlement) **refuses when
   `get_subscription` lacks `customer.customer_code`**, so if the real shape differs the old subscription is never cancelled and a review flag is
   raised: **one Paystack sandbox/staging check is owed before prod.**
8. **Paystack `subscription/disable` answer:** whether it carries a `data` field. The backend now accepts both (the 502 in capture `125` was
   fixed after the capture; see §7.1).
9. **Flutterwave list-plans field names** (used by `scripts/create_flutterwave_plans.py`, not touched by this run), and the `/subscriptions`
   list filters (`email`, `status=active`) and response fields the lookup reads.
10. **Flutterwave error answer for an unknown transaction** (the fake used 404): any provider error is mapped to the same 502 body, so only the
    status the real provider returns is unverified.
