# FE integration guide — dual-currency billing (NGN on Paystack, USD on Flutterwave)

> **STATUS: DRAFT CONTRACT — NOT YET LIVE-CAPTURED (2026-11-08).**
> Everything below is the agreed shape from the implementation plan
> (`docs/superpowers/plans/2026-11-08-dual-currency-billing.md`), published early so the dashboard can
> start building. It is **not** copied from a running app yet. When the backend lands, every body here
> is replaced by real captures under `docs/fe-integration-captures/billing/` and this banner is removed.
> Field names are firm; example values are illustrative.

Spec: `docs/superpowers/specs/2026-11-08-dual-currency-billing-design.md`.

## 1. What changes for the FE

- **Currency is decided by location only (owner decision, spec §16).** There is no pricing switch input
  and no tenant self-switch.
- A tenant has a **billing currency** (`NGN` or `USD`).
  - **Signup** sets an initial one from `signup_country`. This is for display only.
  - **Soft lock.** While the tenant has an active paid subscription, the currency and provider are
    fixed. That includes a cancelled plan whose paid period has not ended. Renewals, upgrades and
    downgrades stay in that currency.
  - **No active paid subscription** (trial, never paid, or lapsed): the currency is re-derived from
    the **request country at the moment checkout starts**. `NG` gives NGN on Paystack; anything else,
    or unknown, gives USD on Flutterwave. A Nigerian who lapses and resubscribes from abroad pays
    USD, and the reverse case pays NGN.
- The backend picks the provider. The FE never chooses one: it calls the same checkout endpoints and
  follows `authorization_url`.
- All amounts are **integers in minor units** of the stated `currency`: kobo for NGN, cents for USD.
  Never add NGN and USD amounts together.

## 2. Signup: `POST /api/v1/auth/register-company`

One new optional field, `signup_country`: ISO-2 (e.g. `"NG"`).
- Source: the server-side register handler forwards `x-vercel-ip-country`. Omit the field when the
  country is unknown.
- It is **lenient**: an invalid value is ignored, never a 422.
- Rule: `"NG"` gives NGN; anything else or absent gives USD.
- `pricing_currency` does **not** exist. The body uses `extra="forbid"`, so sending it returns 422.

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
| `billing_currency_locked` | `true` while the tenant has an active paid subscription (soft lock). `false` means the next checkout's currency follows the request country. |
| `enterprise_offer` | `null` or `{offer_id, currency, members, billing_cycle, amount, amount_display}`. Show "Pay for your Enterprise plan" and check out with `tier: "enterprise"`. |
| `checkout_available` | whether checkout works in this tenant's currency right now |
| `current_plan_price` | minor units of `billing_currency`; `null` on trial or enterprise |

## 5. Checkout

### 5.1 Start — `POST /api/v1/subscription/upgrade/initialize` (tenant admin)

Request: `{"tier": "professional", "billing_cycle": "monthly", "checkout_country": "NG"}`.

- **`checkout_country` (new):** ISO-2. The dashboard's server-side handler forwards `x-vercel-ip-country`.
  - It is lenient: an invalid value counts as absent.
  - It only matters when the tenant has **no active paid subscription**. Absent or non-`NG` then
    gives USD.
  - While a paid subscription is active it is ignored, and the tenant's fixed currency is used.
  - The response's `currency` tells you which one was chosen. Show prices from the plans endpoint in
    that currency.
- **`tier: "enterprise"`:** allowed only when the admin has created an enterprise offer for the
  tenant (see `enterprise_offer` in my-subscription). Amount, currency and provider come from the
  offer.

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
- **Billing-flags row** (exact fields): `id`, `tenant_id`, `tenant_name`, `reason` (`"non_ng_card_on_naira"`),
  `card_country` (ISO-2 or null), `status` (`open` or `resolved`), `payment_reference` (nullable), `created_at`,
  `reviewed_by` (nullable admin id), `reviewed_at` (nullable), and `resolution` (nullable text).
  - **Trap:** the fields are `reviewed_*`, not `resolved_*`.
- **Tenants list** (`GET /api/v1/platform/tenants`) and tenant detail (`GET /api/v1/platform/tenants/{id}`) gain:
  - `billing_currency`: `"NGN"` or `"USD"`, never null (legacy tenants are NGN).
  - `billing_provider`: `"paystack"`, `"flutterwave"` or null.
  - The tenants list has **no** `total_revenue` field, now or before.
- **Subscription details** (`GET /api/v1/platform/subscriptions/{tenant_id}`) gains `billing_currency`,
  `billing_provider` and `billing_currency_locked`, plus `revenue_by_currency`.
  - `revenue_by_currency` is an object of **minor-unit integers** keyed by currency, e.g.
    `{"NGN": 4500000, "USD": 1500}`.
  - `total_revenue_naira` stays as a **major-unit float of NGN payments only**. It summed all
    currencies before; it no longer does.
- **Units in the financials endpoints** (`/api/v1/platform/financials/*?currency=NGN|USD`): every money
  figure is a **major-unit float in the requested currency**, as today (naira for NGN, dollars for USD).
  The response `currency` echoes the request. Never sum two calls with different currencies.
- `POST /api/v1/platform/subscriptions/billing-flags/{flag_id}/resolve` with body `{"resolution":"..."}`
  resolves a flag. A flag that is already resolved returns 409.
- `POST /api/v1/platform/pricing/enterprise/calculate`: the body is
  `{"currency":"NGN"|"USD","members":25,"billing_cycle":"monthly"|"annual"}`.
  - USD 25 members, monthly: `{"currency":"USD","members":25,"per_member_monthly":300,"monthly_total":7500,"total":7500,"total_display":"$75",...}`.
  - NGN: 300000 kobo (₦3,000) per member per month.
  - Yearly is 10 × monthly in both currencies.
  - **The old `conversations` body is retired** and returns 422.
- `POST /api/v1/platform/subscriptions/{tenant_id}/enterprise-offer` with body
  `{"members":25,"billing_cycle":"annual","reason":"..."}` creates a custom card plan on the tenant's
  provider, in the tenant's currency. Creating a new offer voids the previous open one. `GET` on the
  same path returns the open offer, or 404.
  - Response (POST 201 and GET 200): `{offer_id, currency, members, billing_cycle, amount, amount_display, provider, status}`.
    `amount` is minor units. This is the same shape as `my-subscription.enterprise_offer`, plus `provider` and `status`
    (`open`, `paid` or `void`).
- Financial endpoints take `?currency=NGN|USD` (default NGN) and return `available_currencies`.

## 8. Verification table

| Behaviour | Verified live? |
|---|---|
| Everything above | **No.** Draft contract; live captures follow with the backend PR |
