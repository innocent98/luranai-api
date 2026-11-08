# Dual-currency billing (NGN on Paystack, USD on Flutterwave) — design

**Date:** 2026-11-08 · **Owner:** Adebayo · **Status:** approved in chat 2026-11-08 ("lets go with it and start building")
**Repos:** `luran` (backend), `luran-dashboard` (public site + tenant billing + platform admin). `luran-chat` untouched (its ₦ is tenant offering money).

## 1. Intent

Partners asked for dollar pricing so Luran can sell to customers outside Nigeria. Paystack can only *charge* USD once a USD (Zenith) domiciliary account is attached, and that account is not ready. Flutterwave can charge USD on our Nigerian account now (owner confirmed) and its USD balance can be withdrawn to naira (owner confirmed; payout stays internal, out of scope).

Nigeria stays the core market (small chat-first sellers), so naira pricing stays for Nigerians. Result: **two currencies, two providers, one plan model.**

## 2. Goals

- G1. Nigerians see and pay **naira** prices on **Paystack** (today's flow, unchanged for existing subscribers).
- G2. Everyone else sees and pays **USD** prices on **Flutterwave**, recurring (monthly/yearly).
- G3. Search engines index the right price per market: `/pricing` (USD, world default) and `/ng/pricing` (NGN), linked with hreflang.
- G4. The system routes automatically: visitor location picks the public page; the tenant's locked billing currency picks the price set and the provider.
- G5. Bad actors cannot get naira prices from abroad cheaply (see §6).
- G6. Paystack code is **never removed**. The provider for each currency is configuration, so USD can move to Paystack later when the domiciliary account exists.

## 3. Non-goals / anti-goals

- No payout/withdrawal code (Flutterwave USD balance → naira bank is manual/internal).
- No change to conversation caps or other entitlements.
- No change to the referral reward (₦5,000 flat, NGN bank transfer).
- Anti-goal: a tenant's price or currency silently changing between visits or renewals.
- Anti-goal: crawlers being redirected by IP (cloaking risk, hides a market from search).
- Anti-goal: breaking existing Paystack subscribers' renewals.

## 4. Prices (owner's numbers)

| Plan | NGN / month (unchanged) | USD / month | Seat math (USD) | Team members | Conversations / month |
|---|---|---|---|---|---|
| Trial | 0 | 0 | — | 1 | 100 |
| Lite | ₦15,000 | **$15** | $5 × 3 | 3 | 1,000 |
| Professional | ₦40,000 | **$40** | $4 × 10 | 10 | 5,000 |
| Growth | ₦80,000 | **$70** | $3.50 × 20 | 20 | 10,000 |
| Enterprise | custom (see §7) | **$3 × members / month** | — | as agreed | as agreed (≥10,001 today) |

- Yearly = 10 × monthly in both currencies ("2 months free"): Lite $150, Pro $400, Growth $700.
- Plan member caps are fixed per plan (no buying extra seats on Lite/Pro/Growth; more members = upgrade). Unchanged from today.
- The per-member figure is marketing copy ("$5 per member") as well as the derivation; the charge is the flat plan price.

## 5. Routing

### 5.1 Public site (luran-dashboard)
- `/pricing` renders USD. `/ng/pricing` renders NGN. Both static/ISR per currency (no per-IP rendering of a single URL → no cache mix-ups).
- `<link rel="alternate" hreflang="en-NG" href=".../ng/pricing">`, `hreflang="x-default"` and `"en"` → `/pricing`, canonical on each to itself. JSON-LD `Offer.priceCurrency` matches the page (USD on `/pricing`, NGN on `/ng/pricing`).
- Middleware: a **human** visitor whose Vercel country header (`x-vercel-ip-country`) is `NG` and who requests `/pricing` with no `pricing_currency` cookie is redirected (307) once to `/ng/pricing`. Known crawlers (user-agent bot list) are never redirected. `/ng/pricing` never redirects away.
- A visible "Prices in ₦ NGN / $ USD" switch on both pages; choosing sets the `pricing_currency` cookie and navigates. Cookie wins over geo.
- Missing/unknown country → USD.
- `site-facts.ts`: add `/ng/pricing` to `ROUTES`, sitemap and llms files; replace "Simple plans priced in naira" copy.

### 5.2 Tenant billing currency (backend)
- New `tenants.billing_currency` (`NGN` | `USD`, nullable until decided).
- **Set at signup** from, in order: (1) the visitor's explicit choice on the pricing switch (`pricing_currency` cookie), so a diaspora business that chose ₦ signs up as `NGN`; (2) else the signup request's country (dashboard forwards the Vercel country to the register call; `NG` → `NGN`, else `USD`); (3) unknown → `USD`. Paying the naira price still needs a Nigerian card/bank because Paystack international card payments are **off** (owner confirmed 2026-11-08).
- **Locked at first successful payment**: after that only a platform admin can change it (admin endpoint + audit log). Before the first payment the tenant may switch it once from the billing page (covers the Nigerian-abroad case).
- **Existing tenants (migration backfill):** every existing tenant → `NGN` (they all signed up and paid in naira). Existing Paystack subscriptions keep renewing untouched.
- In-app billing screens and `GET /subscription/plans` return the price set for the tenant's currency (public unauthenticated call takes `?currency=USD|NGN`, default USD).

### 5.3 Provider selection
- Config map, not code branches: `BILLING_PROVIDER_NGN=paystack`, `BILLING_PROVIDER_USD=flutterwave` (env, validated at startup; allowed values `paystack`, `flutterwave`).
- A `BillingProvider` interface in the backend with `initialize_subscription`, `verify`, `cancel`, `get_subscription`, `handle_webhook`. `PaystackProvider` wraps today's `paystack_service.py` (moved behind the interface, not rewritten). `FlutterwaveProvider` is new.
- Subscription records store `provider` and `currency` so renewals, cancels and webhooks always go to the provider that owns that subscription, regardless of the current config.

## 6. Abuse guard (VPN into Nigeria for naira)

- Geo only chooses what a visitor *sees* first. The **charge currency is the tenant's locked `billing_currency`**.
- Naira checkout runs on Paystack. Paystack **international card payments are disabled** (owner confirmed 2026-11-08) so only Nigerian cards/banks can pay naira. Backend also checks the Paystack authorization's card `country_code` on the first naira charge: non-`NG` → payment still recorded (money is taken) but tenant flagged for admin review in platform admin (no auto-cancel; avoids punishing edge cases).
- A tenant cannot flip currency after first payment without an admin.

## 7. Enterprise

- USD: `$3 × members × months`. Admin calculator input changes from conversations to **member count** (+ billing cycle); yearly = 10 × monthly. Conversation allowance stays an admin-entered field on the custom plan.
- NGN enterprise rate per member: **OPEN — owner to give** (until then the NGN calculator keeps today's conversation-based formula).
- How an enterprise pays: **OPEN — owner to decide** (default if not answered: same card checkout via a custom provider plan created by the admin for that amount).

## 8. Flutterwave integration (USD)

- Payment plans (v3): one plan per (tier, cycle) in USD: 6 plans, created by a one-off idempotent script; IDs in env (`FLUTTERWAVE_PLAN_<TIER>_<CYCLE>`), mirroring Paystack plan-code config.
- Checkout: Standard (`POST /v3/payments`) with `payment_plan`, `currency=USD`, `tx_ref` = our reference, `redirect_url` back to the billing page; on return, **verify by transaction id server-side** (`GET /v3/transactions/{id}/verify`), check amount, currency and `tx_ref` before activating.
- Webhooks: `verif-hash` header compared (constant time) to `FLUTTERWAVE_WEBHOOK_HASH`; handle `charge.completed` (initial + renewals: extend period, idempotent on transaction id) and `subscription.cancelled`; always re-verify the transaction via API before acting. New route `/api/v1/webhooks/flutterwave`; Paystack route unchanged.
- Renewal failures: Flutterwave retries 3× then cancels → our `subscription.cancelled` handler marks the subscription cancelled; the tenant falls to today's expiry behaviour at period end.
- Cancel from our UI → Flutterwave cancel-subscription endpoint.
- Subscriptions are tied to the payer email and cannot change: store the email used.
- Card only for plans (Flutterwave rule).
- Sandbox keys for dev/staging; live keys prod only. Secrets only via env, never logged.

## 9. Data/model changes (backend)

- `subscription_plans`: add USD prices as **cents** (`monthly_price_usd_cents`, `annual_price_usd_cents`), keep the kobo columns. `plan_catalog.py` gains the USD values; migration backfills them. API responses add a `currency` field and currency-neutral `monthly_price` / `annual_price` (minor units) + `monthly_price_display`; keep existing `*_naira`/`*_kobo` fields for old clients.
- `tenants.billing_currency`, `tenants.billing_currency_locked_at`.
- Subscription/payment records: `provider`, `currency` (payment already has `currency`, default NGN).
- Money stays integer minor units everywhere; no float math.
- Emails, admin revenue and financial reports group by currency (never add naira and dollars together).

## 10. Dashboard changes

- `/pricing` (USD) + new `/ng/pricing` (NGN), currency switch, middleware redirect (§5.1), JSON-LD per page.
- Replace hardcoded `₦` with a `formatMoney(minor, currency)` helper (keep `formatNaira`/`formatKobo` as thin wrappers).
- Billing page/upgrade/downgrade modals use the tenant's currency and call checkout; the backend chooses the provider.
- Pre-first-payment "switch currency" control on the billing page.
- Platform admin: currency column on subscriptions/payments, revenue per currency, enterprise calculator by member count (USD), billing-currency override with reason, flagged non-NG-card list.

## 11. Rollout

1. Backend behind `BILLING_PROVIDER_USD` unset = USD checkout disabled (public USD page shows "Contact us" / waitlist instead of checkout).
2. Staging with Flutterwave sandbox: full USD subscribe → renew (sandbox) → cancel; NGN Paystack path re-tested unchanged.
3. Prod: set live Flutterwave keys + plan IDs + webhook URL in Flutterwave dashboard, then enable.
4. FE integration guide `docs/fe-integration-guide-billing.md` from live captures; SOP + checklist.

## 12. Owner inputs needed

1. Flutterwave **sandbox** keys: `FLUTTERWAVE_SECRET_KEY`, `FLUTTERWAVE_PUBLIC_KEY`, `FLUTTERWAVE_ENCRYPTION_KEY` added by owner to `.env` and `.env.staging` (2026-11-08, NOT yet encrypted for CD; never read or print them). Still needed: `FLUTTERWAVE_WEBHOOK_HASH` (a secret we choose and also enter in the Flutterwave dashboard webhook settings); later live keys for prod.
2. ~~Confirm Paystack international card payments are off~~ — confirmed off 2026-11-08.
3. Enterprise: naira per-member rate, and how enterprises pay (card vs invoice/transfer).
4. Copy approval for the price-change wording on the public site.

## 13. Calls made after the builder check (lead's calls, owner may override)

- **Where provider lives:** subscription state is on `tenants` (no separate subscription table). Add `tenants.billing_provider` (`paystack`|`flutterwave`) and `tenants.provider_subscription_id` (Flutterwave subscription id; Paystack keeps its existing code/token columns). `payments` gains `provider`. Backfill: tenants with a Paystack subscription/payment → `paystack`.
- **Backfill of currency:** tenants that have ever paid → `NGN` and locked. Tenants that never paid (trials) → `NGN`, unlocked (they get the one-time switch before first payment).
- **Admin override NGN→USD while a Paystack subscription is live:** the override flow cancels the Paystack subscription (end of period) first; the tenant re-subscribes in USD at period end.
- **USD cancel:** stops renewals on Flutterwave, access continues to `subscription_ends_at`. No automated USD refunds; refunds are manual in the Flutterwave dashboard.
- **USD renewal failures:** a failed `charge.completed` sends the same payment-failed email as Paystack's `invoice.payment_failed`; after Flutterwave's final retry, `subscription.cancelled` → end-of-period expiry as today.
- **Signup country:** the dashboard's server-side register handler reads `x-vercel-ip-country` and forwards it; the API accepts it as a hint only (spoofing is harmless because of the lock + card-country check). Other signup paths with no country → `USD`.
- **Card-country check:** first naira charge only. Flag record holds reason, card country, reviewed_by, resolution, timestamps.
- **`GET /subscription/plans` with no `currency`:** stays **NGN** for backward compatibility; the new dashboard always passes `currency` explicitly.
- **Enterprise custom plan:** created on demand at admin-assign time, in the tenant's billing currency (a Flutterwave plan with the custom amount for USD).

## 14. Owner decisions after the builder check (2026-11-08, "Yes, both")

- **USD plan changes (Flutterwave has no in-place plan switch):** upgrade = immediate, new checkout, unused part of the old plan credited on the **first charge** (Flutterwave custom first-payment amount), then the plan's standard amount renews; old Flutterwave subscription cancelled after the new one is verified. Downgrade = end of current period: cancel renewals now, at period end the tenant checks out on the smaller plan; no refunds. NGN/Paystack keeps today's behaviour.
- **Referral reward for USD-paying referees:** same ₦5,000 to the referrer via the normal NGN payout, same 7-day hold, voided by a Flutterwave dispute/reversal. The first-payment trigger must fire from the Flutterwave `charge.completed` path as well as Paystack `charge.success`.

## 15. Left to the builder

Bot user-agent list, cookie name/lifetime (default 1 year), exact admin screen layout, Flutterwave SDK vs plain `httpx` (default: plain `httpx`, matching the Paystack service), retry/backoff for provider HTTP calls.

## 16. Owner decision 2026-11-08 ~20:05 WAT: currency by location, soft lock (supersedes §5.2's pricing-switch input, the one-time self-switch and the hard lock)

- **Location only.** No pricing switch input, no `pricing_currency` field, no tenant self-switch endpoint.
- **Soft lock.** While a tenant has an active paid subscription, its currency and provider are fixed. That includes a cancelled one whose paid period has not ended. Renewals, upgrades and downgrades stay in that currency.
- **Re-derived at checkout otherwise.** With no active paid subscription (trial, never paid, or expired after cancel), the currency comes from the **current request country** when checkout starts: `NG` → NGN/Paystack, anything else or unknown → USD/Flutterwave. A Nigerian who cancels, moves abroad and resubscribes therefore pays USD, and the reverse case pays NGN.
- **Checkout carries the country.** The dashboard forwards it server-side from `x-vercel-ip-country`, just like `signup_country`. Signup still sets an initial `billing_currency` (from `signup_country`) for display.
- **Kept:** platform-admin currency override with audit for edge cases, and the Paystack card-country flag on the first naira charge.
- **Still open:** enterprise naira per-member rate; how enterprises pay.
- **Enterprise (owner, 2026-11-08 ~20:06, "Yes, both"):** NGN is ₦3,000 per member per month and USD is $3 per member per month; yearly is 10 × monthly in both. The NGN calculator moves to member count, replacing the conversation formula. Enterprise pays by **card** in both currencies, through a custom provider plan the admin creates on demand in the tenant's currency. There is no invoice or bank-transfer flow. This closes §7's open items and §12 item 3.
