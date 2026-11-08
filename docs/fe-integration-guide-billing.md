# FE integration guide — dual-currency billing (NGN on Paystack, USD on Flutterwave)

> **STATUS: DRAFT CONTRACT — NOT YET LIVE-CAPTURED (2026-11-08).**
> Everything below is the agreed shape from the implementation plan
> (`docs/superpowers/plans/2026-11-08-dual-currency-billing.md`), published early so the dashboard can
> start building. It is **not** copied from a running app yet. When the backend lands, every body here
> is replaced by real captures under `docs/fe-integration-captures/billing/` and this banner is removed.
> Field names are firm; example values are illustrative.

Spec: `docs/superpowers/specs/2026-11-08-dual-currency-billing-design.md`.

## 1. What changes for the FE

- A tenant has a **billing currency** (`NGN` or `USD`). It is set at signup and **locked at the first
  successful payment**. After that only a platform admin can change it. There is no tenant
  self-switch endpoint.
- The backend picks the payment provider from the tenant's currency: NGN → Paystack, USD → Flutterwave.
  The FE never chooses a provider. It calls the same checkout endpoints and follows `authorization_url`.
- All amounts are **integers in minor units** of the stated `currency`: kobo for NGN, cents for USD.
  Never add NGN and USD amounts together.

## 2. Signup — `POST /api/v1/auth/register-company`

Two new optional fields. Both are **lenient**: an unknown or invalid value is ignored, never a 422.

| Field | Values | Source |
|---|---|---|
| `pricing_currency` | `"NGN"` \| `"USD"` | the `pricing_currency` cookie (pricing switch). **Wins** when valid. **Likely to be dropped** (lead note 2026-11-08), so the FE should not depend on it. |
| `signup_country` | ISO-2, e.g. `"NG"` | the server-side register handler forwards `x-vercel-ip-country`. Omit it when unknown. |

Rule: a valid `pricing_currency` wins. Otherwise `signup_country == "NG"` gives NGN, and anything else or unknown gives USD.

## 3. Public plans — `GET /api/v1/subscription/plans?currency=NGN|USD`

- No auth.
- With no `currency`, the response is **NGN**, for backward compatibility. The new dashboard always
  passes `currency`.
- Any other value returns **422**.

Each plan (trial excluded as today; enterprise excluded) has these fields:

| Field | Meaning |
|---|---|
| `currency` | `"NGN"` or `"USD"`, echoing the request |
| `monthly_price`, `annual_price` | minor units of `currency` (USD lite: `1500` / `15000`) |
| `monthly_price_display`, `annual_price_display` | `"$15"`, `"$150"`, `"₦15,000"` |
| `annual_savings` | minor units of `currency` |
| `annual_discount_percentage` | `16.7` |
| `checkout_available` | `false` when card checkout in this currency is switched off (USD before launch). Show "Contact us" instead of a checkout button. |
| `monthly_price_kobo`, `annual_price_kobo`, `monthly_price_naira`, `annual_price_naira`, `annual_savings_naira` | **Legacy. Always NGN values, even on `?currency=USD`.** Do not use them for USD. |
| `tier`, `display_name`, `description`, `capabilities`, `features`, `is_popular` | unchanged |

> **Trap:** `?currency=USD` still returns `monthly_price_kobo: 1500000` (NGN). Read `monthly_price`
> together with `currency`.

USD prices (cents): lite 1500 / 15000, professional 4000 / 40000, growth 7000 / 70000.

## 4. My subscription — `GET /api/v1/subscription/my-subscription`

New fields:

| Field | Meaning |
|---|---|
| `billing_currency` | `"NGN"` or `"USD"` (legacy tenants: `"NGN"`) |
| `billing_provider` | `"paystack"`, `"flutterwave"` or `null` (never paid) |
| `billing_currency_locked` | `true` after the first payment |
| `checkout_available` | whether checkout works in this tenant's currency right now |
| `current_plan_price` | minor units of `billing_currency`; `null` on trial or enterprise |

## 5. Checkout

### 5.1 Start — `POST /api/v1/subscription/upgrade/initialize` (tenant admin)

The request is unchanged: `{"tier": "professional", "billing_cycle": "monthly"}`.

Response fields:

| Field | Meaning |
|---|---|
| `authorization_url` | redirect the browser here |
| `reference` | our reference; Flutterwave returns it as `tx_ref` on redirect |
| `amount` | **minor units of `currency`, the amount of THIS first charge** |
| `currency` | `"NGN"` or `"USD"` |
| `provider` | `"paystack"` or `"flutterwave"` |
| `access_code` | Paystack only; **`null` for Flutterwave** |

> **UX:** For a USD tenant upgrading mid-period, `amount` is **lower than the plan price**. The unused
> part of the old plan is credited on this first charge (minimum $1.00), and the plan renews at its
> standard price afterwards. Show the user: "Today: $32.50, then $40/month".

Rules:
- An active tenant cannot initialize a lower or equal tier. That returns 400 as today; use downgrade.
- A tenant whose plan has lapsed (`canceled`, `expired`, `past_due`) may check out any paid tier. This
  is how a USD tenant moves to the smaller plan after a scheduled downgrade.

Errors (`detail` is an object; switch on `code`):

| Status | `detail` |
|---|---|
| 503 | `{"code":"checkout_unavailable","message":"Card checkout in this currency is not available yet. Please contact us."}` |
| 502 | `{"code":"provider_error","message":"Payment provider error"}` |
| 400 | today's string details (invalid tier/cycle, lower-tier) |

### 5.2 Return and verify — `POST /api/v1/subscription/upgrade/verify` (tenant admin)

- **Paystack:** today's flow. Body `{"reference": "<reference>"}`. The webhook settles the upgrade.
- **Flutterwave** redirects to the callback URL with query `status`, `tx_ref`, `transaction_id`. Send
  `{"reference": "<tx_ref>", "transaction_id": "<transaction_id>"}`. The backend verifies the transaction with
  Flutterwave server-side, checks amount, currency and reference, and activates the plan
  immediately. The call is idempotent: calling it twice, or after the webhook, is safe.

New response fields: `provider`, `tier`, `billing_cycle`.

Error: 409 `{"code":"payment_mismatch","message":"This payment does not match the checkout. You have not been upgraded; contact support if you were charged."}`

> **UX:** Never trust the `status` query param from the redirect. Show the result of `/upgrade/verify`.

## 6. Cancel and downgrade (USD specifics)

- `POST /subscription/cancel`: for USD, it is always end of period. Renewals stop on Flutterwave,
  access continues to `ends_at`, and `refund_eligible: false`. `immediate` is ignored for USD.
- `POST /subscription/downgrade`: for USD, the downgrade is **scheduled for the period end**. The tier
  stays the same until then.
  - The response adds `effective_at` and `checkout_required: true`, plus `next_billing_amount` and
    `next_billing_currency`.
  - At `effective_at` the user must check out on the smaller plan. Tell them this explicitly.
  - NGN behaviour is unchanged (immediate).

## 7. Platform admin (super admin)

- `POST /api/v1/platform/subscriptions/{tenant_id}/billing-currency`
  - Body: `{"currency":"USD","reason":"..."}`.
  - If the tenant has a live subscription in the other currency, it is cancelled at the end of the
    period, and the tenant re-subscribes in the new currency.
  - Errors: 400 `{"code":"currency_unchanged"}`, 502 `provider_error`.
- `GET /api/v1/platform/subscriptions/billing-flags?status=open|resolved|all` lists tenants whose first
  naira payment used a non-NG card. The payment stands; this is for review only.
- `POST /api/v1/platform/subscriptions/billing-flags/{flag_id}/resolve` with body `{"resolution":"..."}`
  resolves a flag. A flag that is already resolved returns 409.
- `POST /api/v1/platform/pricing/enterprise/calculate` takes
  `{"currency":"USD","members":25,"billing_cycle":"monthly"}` and returns
  `{"currency":"USD","members":25,"per_member_monthly":300,"monthly_total":7500,"total":7500,"total_display":"$75",...}`.
  The NGN request without `currency` is unchanged.
- Financial endpoints take `?currency=NGN|USD` (default NGN) and return `available_currencies`.

## 8. Verification table

| Behaviour | Verified live? |
|---|---|
| Everything above | **No.** Draft contract; live captures follow with the backend PR |
