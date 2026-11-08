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
  - Response (POST 200 and GET 200): `{offer_id, currency, members, billing_cycle, amount, amount_display, provider, status}`.
    `amount` is minor units. This is the same shape as `my-subscription.enterprise_offer`, plus `provider` and `status`
    (`open`, `paid` or `void`).
- Financial endpoints take `?currency=NGN|USD` (default NGN) and return `available_currencies`.

## 8. Enterprise (priced per team member, paid by card)

Enterprise is **not self-serve**. A platform super admin creates an *offer* for a tenant; the tenant then
pays it through the normal checkout with `tier: "enterprise"`. Bodies below are pasted from real
TestClient captures (`.superpowers/sdd/2026-11-08-dual-currency-billing/captures-task-12/`). Ids,
references and tenant names are throwaway test values, i.e. **placeholders**. Provider calls
(plan creation, checkout link) ran against fake transports in those captures; see the table at the end.

### 8.1 Price

NGN 300000 kobo (₦3,000) or USD 300 cents ($3) **per member per month**; annual is 10 x monthly. The
amount is always computed by the server from `members`, `billing_cycle` and the tenant's own currency;
no request can set an amount or currency.

**Quote, USD 25 members monthly: `POST /api/v1/platform/pricing/enterprise/calculate`** (status 200; capture `quote_usd_monthly`)

Request:
```json
{
  "members": 25,
  "billing_cycle": "monthly",
  "currency": "USD"
}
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

**Quote, NGN 25 members annual** (status 200; capture `quote_ngn_annual`)

Request:
```json
{
  "members": 25,
  "billing_cycle": "annual",
  "currency": "NGN"
}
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

The old `{"conversations": n}` body is retired and returns 422. The quote does not apply the offer size cap below.

### 8.2 Offer lifecycle (what the FE must show)

- A tenant has **at most one open offer**. Creating a new offer **voids** the previous open one. A
  void offer can never be paid, so if the tenant is on a checkout page for an older offer it will be refused.
- An offer **expires 14 days after creation**. An expired offer disappears from `my-subscription`, from the
  admin GET (404) and cannot be checked out. A payment made before the 14 days ended still counts even if it is confirmed later.
- An offer is **paid once**. After settlement it is `paid` and never offered again.
- **UX:** show the offer's `amount_display`, `members` and `billing_cycle` on the billing page and say
  "valid for 14 days". Never let the user edit the amount.
- `members` is capped so the first charge fits the payment record: **annual NGN allows at most 666 members**
  (monthly NGN 6,666; annual USD 666,666; monthly USD 6,666,666). Above that, creating the offer returns 422 `members_too_large`.

### 8.3 Admin: `POST` / `GET /api/v1/platform/subscriptions/{tenant_id}/enterprise-offer` (super admin only)

Body: `{"members": int >= 1, "billing_cycle": "monthly" | "annual", "reason": "3-500 chars"}`. Extra fields
(including an amount or currency) are ignored. Create answers **200** (not 201).

**Create, USD tenant (Flutterwave plan)** (status 200; capture `offer_create_usd_200`)

Request:
```json
{
  "members": 25,
  "billing_cycle": "monthly",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "offer_id": "6f963f03-eccb-4a85-825f-941152ecc23b",
  "currency": "USD",
  "members": 25,
  "billing_cycle": "monthly",
  "amount": 7500,
  "amount_display": "$75",
  "provider": "flutterwave",
  "status": "open"
}
```

**Create, NGN tenant (Paystack plan)** (status 200; capture `offer_create_ngn_200`)

Request:
```json
{
  "members": 25,
  "billing_cycle": "monthly",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "offer_id": "8f6e9fd7-62d8-4c63-b9a0-c40fd933743f",
  "currency": "NGN",
  "members": 25,
  "billing_cycle": "monthly",
  "amount": 7500000,
  "amount_display": "₦75,000",
  "provider": "paystack",
  "status": "open"
}
```

**Second offer for the same tenant (the first becomes `void`)** (status 200; capture `offer_create_second_voids_first`)

Request:
```json
{
  "members": 40,
  "billing_cycle": "annual",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "offer_id": "058db6e0-0bad-449f-ad67-32b43e712cd4",
  "currency": "USD",
  "members": 40,
  "billing_cycle": "annual",
  "amount": 120000,
  "amount_display": "$1,200",
  "provider": "flutterwave",
  "status": "open"
}
```

**GET the open offer** (status 200; capture `offer_get_200`)

Response:
```json
{
  "offer_id": "527faf23-a327-4a7a-90e8-7c8bff209eca",
  "currency": "USD",
  "members": 25,
  "billing_cycle": "monthly",
  "amount": 7500,
  "amount_display": "$75",
  "provider": "flutterwave",
  "status": "open"
}
```

**GET when there is no open (unexpired) offer** (status 404; capture `offer_get_404`)

Response:
```json
{
  "detail": {
    "code": "offer_not_found",
    "message": "No open Enterprise offer"
  }
}
```


Error shapes (admin endpoints):

**Too many members** (status 422; capture `offer_create_422_members_too_large`)

Request:
```json
{
  "members": 667,
  "billing_cycle": "annual",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "detail": {
    "code": "members_too_large",
    "message": "That team size is above the largest Enterprise price that can be charged online."
  }
}
```

**No card provider configured for the tenant currency** (status 503; capture `offer_create_503_checkout_unavailable`)

Request:
```json
{
  "members": 25,
  "billing_cycle": "monthly",
  "reason": "Signed 25 seat deal"
}
```
Response:
```json
{
  "detail": {
    "code": "checkout_unavailable",
    "message": "No card provider is configured for this tenant's currency."
  }
}
```

**A tenant (non-admin) token** (status 401; capture `offer_create_403_tenant_token`)

Request:
```json
{
  "members": 5,
  "billing_cycle": "monthly",
  "reason": "five seats"
}
```
Response:
```json
{
  "detail": "Could not validate credentials"
}
```

Other errors: 404 `{"detail": {"code": "tenant_not_found", ...}}` for an unknown tenant; 422 (standard validation shape) for
`members < 1`, a reason shorter than 3 or longer than 500 characters, or a bad cycle; 502
`{"code": "provider_error", "message": "Payment provider error"}` when the provider cannot create the plan (nothing stored);
409 `subscription_changed` if the tenant's currency changed while the plan was being created; 500 `offer_not_recorded` (retry).
**401 vs 403:** a tenant token or no token gets **401** (it fails the platform-admin token check first); a platform
staff member below super admin gets **403**.

### 8.4 Tenant: my-subscription and checkout

**`GET /api/v1/subscription/my-subscription` with an open offer** (status 200; capture `my_subscription_with_offer`)

Response:
```json
{
  "tenant_id": "af6257e6-73f0-42bc-b7fb-23e36fd2d611",
  "tenant_name": "t-ccc554c7",
  "subscription_tier": "trial",
  "subscription_status": "trial_expired",
  "billing_cycle": null,
  "trial_ends_at": null,
  "subscription_starts_at": null,
  "subscription_ends_at": null,
  "next_billing_date": null,
  "can_upgrade": true,
  "can_cancel": false,
  "is_trial": true,
  "days_until_expiry": null,
  "billing_currency": "USD",
  "billing_provider": null,
  "billing_currency_locked": false,
  "checkout_available": true,
  "current_plan_price": null,
  "enterprise_offer": {
    "offer_id": "a9d0c1aa-d92f-411b-9e80-943985184cc5",
    "currency": "USD",
    "members": 25,
    "billing_cycle": "annual",
    "amount": 75000,
    "amount_display": "$750"
  }
}
```

`enterprise_offer` is `null` when there is no open, unexpired offer. It never carries `provider` or `status`.

**`POST /api/v1/subscription/upgrade/initialize`, tier `enterprise`, USD offer** (status 200; capture `initialize_enterprise_200_usd`)

Request:
```json
{
  "tier": "enterprise",
  "billing_cycle": "annual"
}
```
Response:
```json
{
  "authorization_url": "https://checkout.example/ent",
  "access_code": null,
  "reference": "luran_usd_c6f09626_4d4b2101dc6f",
  "amount": 75000,
  "currency": "USD",
  "provider": "flutterwave"
}
```

**Same, NGN offer (Paystack: `access_code` is set, reference starts `luran_ent_`)** (status 200; capture `initialize_enterprise_200_ngn`)

Request:
```json
{
  "tier": "enterprise",
  "billing_cycle": "monthly"
}
```
Response:
```json
{
  "authorization_url": "https://checkout.paystack.example/ent",
  "access_code": "AC_placeholder",
  "reference": "luran_ent_4370447a_7d0a878d5dd5",
  "amount": 7500000,
  "currency": "NGN",
  "provider": "paystack"
}
```

Rules:
- Currency, provider, plan and amount come from the offer; `checkout_country` is ignored for enterprise.
- `billing_cycle` in the request **must equal the offer's** cycle, else 400.
- No offer, a void/paid/expired offer, or a tenant whose billing currency changed since the offer: **400** with a plain
  string `detail`. Without an offer the string is:

**Enterprise without an offer** (status 400; capture `initialize_enterprise_400_no_offer`)

Request:
```json
{
  "tier": "enterprise",
  "billing_cycle": "monthly"
}
```
Response:
```json
{
  "detail": "Enterprise needs an offer from our team first. Contact sales to get your Enterprise offer."
}
```

- If the provider configuration changed since the offer was created: **503** `checkout_unavailable`:

**Provider configuration changed** (status 503; capture `initialize_enterprise_503_unset`)

Request:
```json
{
  "tier": "enterprise",
  "billing_cycle": "monthly"
}
```
Response:
```json
{
  "detail": {
    "code": "checkout_unavailable",
    "message": "Card checkout in this currency is not available yet. Please contact us."
  }
}
```

- An enterprise tenant may buy a **new** offer (a different seat count); the previous provider subscription is cancelled
  when the new payment settles. There is no upgrade credit for enterprise.

### 8.5 Verify and refusals

**`POST /api/v1/subscription/upgrade/verify` (Flutterwave) settling the offer** (status 200; capture `verify_enterprise_200_settled`)

Request:
```json
{
  "reference": "luran_usd_d8ae2c93_9dd33d64475a",
  "transaction_id": "7001"
}
```
Response:
```json
{
  "status": "success",
  "reference": "luran_usd_d8ae2c93_9dd33d64475a",
  "amount": 75000,
  "currency": "USD",
  "paid_at": "2026-11-09T00:27:16.372906+01:00",
  "channel": "card",
  "customer_email": "owner@example.com",
  "subscription_code": null,
  "provider": "flutterwave",
  "tier": "enterprise",
  "billing_cycle": "annual"
}
```

After settlement `my-subscription.subscription_tier` is `"enterprise"` and `enterprise_offer` is `null` (the offer is paid).

A charge that does not match the offer (wrong amount or currency, the offer void, expired when the customer paid, already paid
by another payment, or another tenant's offer) is **refused**: the row is marked failed, the tenant is not upgraded, and:

**Refusal** (status 409; capture `verify_enterprise_409_payment_mismatch`)

Request:
```json
{
  "reference": "luran_usd_f58601d8_f7fed2ef9612"
}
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

**UX:** show the `message` and tell the customer to contact support if they were charged. For Paystack (NGN) the
subscription is settled by the webhook, so verify only reports status; for an Enterprise payment the webhook refused,
verify returns this same 409 instead of Paystack's live "success".

**Paystack Enterprise: `my-subscription` is the authority, not the verify answer.** For an Enterprise charge paid through
Paystack (NGN), `POST /upgrade/verify` can report `"status": "success"` (Paystack's own view of the charge) before our
webhook has judged it, and the webhook may still **refuse** the charge (amount or currency not matching the offer, offer
void or expired, offer already paid). After verify says success the FE must therefore NOT show "you are now Enterprise" on
that alone. Re-read `GET /api/v1/subscription/my-subscription` and treat `subscription_tier == "enterprise"` (and
`enterprise_offer == null`, because the paid offer is no longer open) as the confirmation. While the tier is still the old
one, show a "confirming your payment" state and poll `my-subscription` every 3 seconds for up to about 30 seconds; if it
never turns Enterprise, tell the customer to contact support. *Not live-exercised: inferred from the code path (verify reads
the provider's charge status; the Paystack webhook settles and can refuse independently); a verify that follows an
already-refused webhook returns the 409 above.*

### 8.6 Operations the FE does not drive (so nobody is surprised)

- A refused **paid** Paystack Enterprise charge raises a billing review flag (`reason: "enterprise_charge_refused"`) in
  `GET /api/v1/platform/subscriptions/billing-flags` so an operator refunds it and stops any recurring subscription.
  Other flag reasons that can appear: `enterprise_subscription_not_disabled`, `enterprise_previous_subscription_not_cancelled`.
  Flags carry the payment reference only, never an e-mail.
- Changing an enterprise tenant's billing currency (admin override) cancels its live provider subscription at the period end,
  like a paid tier.

### 8.7 Enterprise verification table

| Behaviour | Verified live? |
|---|---|
| Quote, offer create/get, errors, my-subscription, initialize, verify success and refusal (bodies above) | Captured from the running app through TestClient on Postgres. |
| Plan creation and checkout link at Flutterwave / Paystack | **No.** Fake HTTP transports; request bodies are asserted in tests, provider responses are assumed from their docs. |
| Paystack webhook settlement, void-offer subscription disable, previous-subscription cancel | **No live Paystack.** Exercised by calling the handler / signed webhook route with fake provider doubles. |
| Offer expiry at 14 days | Tested by editing the offer's timestamp, not by waiting. |

## 9. Verification table

| Behaviour | Verified live? |
|---|---|
| Everything above except section 8 | **No.** Draft contract; live captures follow with the backend PR |
| Section 8 (Enterprise) | See 8.7: captured through TestClient; provider round trips are fake |
