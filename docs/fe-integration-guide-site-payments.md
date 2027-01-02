# FE integration guide: payments on generated sites (tenant's own Paystack keys)

> **Updated 2026-12-25 (Q6):** the buyer-facing **messages** of the checkout refusals were reworded (plain what-happened-and-what-to-do text) and `payment_provider_error` gained `details.reason` (`refused` / `unreachable`). Codes and statuses are unchanged. Where a body below quotes an older message, the current wording and live captures are in `docs/fe-integration-guide-site-naming-checkout.md` section 4.

Backend: branch `feature/site-payments-backend` (PR to `develop`). SOP: `docs/sop/site-payments.md`. Consumers: the renderer's `<luran-checkout>` part and `/_luran/checkout` routes (luran-sites, stream S6b) and the dashboard (Settings > Payments, Orders; S6b).

> **2026-12-31 (order stages): new sections 6a (the owner moves an order) and 6b (the buyer's tracking link and
> emails); orders gain `stage` and `stage_updated_at`, the CSV a `stage` column, and the return page no longer returns
> `buyer_name`.** Order bodies captured earlier lack the two fields. **Deploy order: API (migrate, restart the API and
> the main worker, emails off), renderer, then switch emails on, then dashboard.**

> **2026-12-31 (later): delivery zones, pickup and discount codes.** New: sections 3a (delivery settings), 3b
> (discount codes), 4b (quote), 4c (delivery and code at checkout) and 5a (code uses). Sections 4, 4a, 5 and 6
> changed. **`sd/NN` means the file `docs/fe-integration-captures/site-shop-delivery/NN-*.json`**, written by
> `scripts/capture_site_shop_delivery.py` (the app on localhost, Paystack faked; ids and references replaced by
> numbered placeholders). Branch `feature/site-shop-delivery`; SOP `docs/sop/site-shop-delivery-discounts.md`.
> Order bodies captured before this date lack the four (buyer view: three) new fields.
> **Deploy order: API (run the migration first), then renderer, then dashboard. Roll back in reverse.** With the
> dashboard ahead of the renderer, an owner who adds a zone breaks every checkout (the old renderer sends no
> `delivery`); a new renderer on an old API gets no quote and so has no Pay button.

> **2026-12-31: checkout moved to a secure address.** A checkout can no longer be made on a site's public host.
> Sections 1, 2a, 4, 4a, 5, 7a and 7b say what changed; their captures are in
> `docs/fe-integration-captures/site-secure-checkout/`, written by `scripts/capture_site_secure_checkout.py` (the app
> running on localhost; Paystack, DNS and the certificate probe faked; ids, references and tokens replaced by numbered
> placeholders). Older captures in `site-payments/` and `site-naming-checkout/` were taken before the move: their request
> URL shows the public host. Their bodies are still the current ones, except `checkout/config`, which gained
> `checkout_url` (captures `60` and `61` are superseded by `01`, `02`). **Deploy the API and the renderer together.**

> **2026-12-30:** states and refusals that were missing are now captured (`docs/fe-integration-captures/site-payments/gaps/`
> and `site-naming-checkout/gaps/`, written by `tests/site_builder/capture_guide_gaps_c_commerce.py`; Paystack still a mock),
> and the buyer messages in the table of section 4 are the current ones (captured in `site-naming-checkout/10` to `21`;
> the older refusal captures in `site-payments/` show the previous wording).

**Evidence level, read this first.** Every body below is copied from `docs/fe-integration-captures/site-payments/` (one file per call), written by `tests/site_builder/capture_site_payments.py` against the real FastAPI app on a scratch Postgres (real routing, auth, validation, encryption, rate limits). **Paystack itself was replaced by an HTTP mock shaped like Paystack's documented answers**, so anything that comes from Paystack (the `authorization_url` host and path, Paystack's error texts, the real webhook event body) is **contract draft, real captures pending** until the lead runs a Paystack TEST-mode payment. Never use live keys to capture. All ids, references, emails, phone numbers and keys are throwaway placeholders; the keys in the captures are not real and are never echoed back by the API.

## 1. What this is

A tenant pays nothing to Luran for taking payments: they paste their OWN Paystack keys in Settings > Payments, and buyers on their published site pay them directly through Paystack's hosted page. Luran prices the cart from the tenant's catalogue, starts the payment, confirms it with Paystack, and shows the owner the order. Luran never holds funds; refunds and disputes happen in the owner's Paystack dashboard.

Buyer journey (renderer): cart in `localStorage["luran-cart"]` on the public site -> "Checkout" button -> the browser goes to `checkout_url` (section 4a) on the **secure address**, where a Luran-written page takes the buyer's details -> `POST checkout` -> redirect to `authorization_url` (Paystack) -> Paystack sends the buyer to `https://<secure host>/_luran/checkout/return?reference=...` -> that page calls `GET checkout/return` until the order settles. The pages that carry the shop's own or AI-written code never see the buyer's details.

## 2. Two error shapes, and the auth of each family

| Family | Paths | Auth | Error body |
|---|---|---|---|
| Tenant API (dashboard) | `/api/v1/site-payments` (with `/shop-settings`, `/discount-codes`), `/api/v1/site-orders` | tenant admin bearer token (support agents and viewers get 403) | **flat** `{"code": "...", "message": "..."}`, except the role 403, which is `{"detail": "Not enough permissions. Tenant admin access required."}` |
| Public API (renderer server only) | `/api/v1/public/sites/{host}/checkout`, `.../checkout/quote`, `.../checkout/config`, `.../checkout/return`, `/api/v1/public/sites/secure-host` | `X-Renderer-Key` + `X-Luran-Client-Ip` (the visitor's address) | **enveloped** `{"error": {"code": "...", "message": "...", "details": {...}}}` |
| Paystack webhook | `/api/v1/public/site-checkout/webhook` | none (the signature is the credential) | enveloped like the public API |

Traps: the same word (`code`) sits at the top level in one family and under `error` in the other. The browser never calls the public API directly: the renderer's server routes relay it (like forms) and add the two headers. Amounts everywhere are **integers in minor units** (`amount_minor: 2099900` is NGN 20,999.00): divide by 100 only for display, never send or compute a float.

## 2a. The secure address

Every site has a second host that serves only Luran-written pages. Two shapes, nothing else:

| Shape | When |
|---|---|
| `<slug>--secure.<sites domain>` | every site, always |
| `secure.<their domain>` | beside an **active** custom domain (`secure.example-shop.com` for `www.example-shop.com` and for `example-shop.com`), once its DNS record and certificate are in place (section 7a) |

What answers where (`{host}` in the URL of each call):

| Call | public host | secure host |
|---|---|---|
| `GET checkout/config` | 200 (`02`) | **404** (`03`) |
| `POST checkout` | **404** (`11`) | 201 (`10`, `39b`) |
| `POST checkout/quote` | **404** (`sd/49`) | 200 (`sd/40`) |
| `GET checkout/return` | 200 (`22`) | 200 (`20`, `21`) |
| `GET secure-host?host=` | **404** (`06`) | 200 (`04`, `05`, `39a`) |

The refusal is the same everywhere, status 404 (`11`):

```json
{"error": {"code": "site_not_found", "message": "No site is mapped to this host."}}
```

**The renderer's own public host** also refuses an old page's `POST /_luran/checkout`: 410 `checkout_moved`, "This shop's checkout has moved. Refresh the page. If you still see this, contact the shop to order." That is the renderer's answer, not the API's: **not captured here**, the text is from `luran-sites` `src/app/lsb/checkout/[host]/route.ts`.

### `GET /api/v1/public/sites/secure-host?host=<secure host>` (renderer key)

How the renderer learns whose secure host it is serving. Status 200, `Cache-Control: no-store` (`04`):

```json
{"siteId": "00000000-0000-4000-8000-000000000001", "publicHost": "mama-nkechi-kitchen.sites.example.test", "state": "published"}
```

| `state` | Meaning |
|---|---|
| `published` | the shop may sell |
| `offline` | the site is not showing to visitors: never published (`05`), taken down or lapsed. Sell nothing. A buyer can still read an order back (section 5) |

`publicHost` is the site's main address (its custom domain when one is primary, `39a`). Anything that is not a secure host of a site, including a public host, is 404 `site_not_found` (`06`).

**A renamed site keeps its old secure host** for as long as its old address redirects, so a buyer who was paying during the rename still reaches the order: the lookup on the old host answers with the new `publicHost` (`24`), the return page on the old host still shows the order (`25`), and `checkout/config` hands new carts the new secure URL (`26`):

```json
{"siteId": "00000000-0000-4000-8000-000000000004", "publicHost": "kola-bakes-lagos.sites.example.test", "state": "published"}
```

An abuse report that pastes a secure URL is accepted like any other (`27`, 202; the answer never says whether the address exists).

## 3. Dashboard: Settings > Payments (`/api/v1/site-payments`)

Needs a tenant admin. Saving needs a plan that can publish a site (Lite and above) and the builder switched on; reading and removing never do.

### `GET /api/v1/site-payments`: nothing saved yet (capture `01`), status 200
```json
{"data": {"configured": false, "provider": "paystack", "mode": null, "public_key_last4": null, "secret_key_last4": null, "verified_at": null, "webhook_url": "http://localhost:8000/api/v1/public/site-checkout/webhook"}}
```

### `PUT /api/v1/site-payments` (capture `02`), status 200
Request `{"public_key": "pk_test_...", "secret_key": "sk_test_..."}` (both required, nothing else). The mode is read from the prefixes; do not send one. The backend makes one read-only call to Paystack with the secret before saving.
```json
{"data": {"configured": true, "provider": "paystack", "mode": "test", "public_key_last4": "QRST", "secret_key_last4": "WXYZ", "verified_at": "2026-12-20T22:40:20.605686+00:00", "webhook_url": "http://localhost:8000/api/v1/public/site-checkout/webhook"}}
```
`GET` returns the same body (capture `03`). **The secret and the full public key are never returned**; only the last four characters. After saving, clear the secret field in the UI and never keep it in state, a URL, local storage or a log.

| Status | `code` | `message` (exact) | When |
|---|---|---|---|
| 422 | `key_mode_mismatch` | One key is a test key and the other is a live key. Use two test keys or two live keys. | capture `04` |
| 422 | `invalid_request` | Send public_key and secret_key as text, exactly as Paystack shows them. (a body that is not two strings, or a key over 400 characters; nothing the caller sent is echoed back) | capture `08` |
| 422 | `invalid_key_format` | Enter your Paystack public key (pk_test_ or pk_live_) and secret key (sk_test_ or sk_live_) exactly as the Paystack dashboard shows them. | capture `05` |
| 422 | `paystack_rejected_key` | Paystack did not accept that secret key. Check it in your Paystack dashboard (Settings, API Keys & Webhooks) and try again. | capture `06` (Paystack's refusal is mocked) |
| 502 | `paystack_unavailable` | We could not reach Paystack to check your keys. Try again in a minute. | capture `07` (mocked outage) |
| 403 | `feature_not_in_plan` | Your plan does not include publishing a website. Upgrade to Lite to use it. | plan cannot publish; the body also has `feature`, `min_tier` (`gaps/10`) |
| 429 | `rate_limited` | Too many attempts to save payment keys. Try again later. | 10 saves per hour per tenant; `Retry-After` header and `retry_after_seconds` (`gaps/12`) |
| 503 | `site_builder_disabled` | The website builder is not available yet. | kill switch (PUT only; `gaps/11`) |

`DELETE /api/v1/site-payments` (capture `50`) answers 200 with the "not configured" body above, and is safe to repeat.

**UX the dashboard must surface**
* Show a **TEST MODE** badge when `mode` is `"test"` and a **LIVE** badge when `"live"`. A test-mode site takes no real money; do not let the owner believe otherwise. Orders carry their own `mode` (section 5).
* Show `webhook_url` with a copy button and the text: optional, paste it under Settings, API Keys & Webhooks in the Paystack dashboard; payments are confirmed without it (the page and a background check do it), the webhook only makes it faster. No key is ever needed in the URL.
* Without saved keys the renderer's checkout part shows nothing (checkout answers 409, section 4).

## 3a. Dashboard: delivery zones and pickup (`/api/v1/site-payments/shop-settings`)

Tenant admin. Reading works on any plan (`sd/15a`); writing needs a plan that can publish a site and the builder switched on. The key-save rate limit does not apply. Errors are **flat** `{"code", "message"}` (section 2). Every successful answer is under `data`.

### `GET`: nothing saved yet (`sd/01`), status 200
```json
{"data": {"delivery_zones": [], "pickup_enabled": false, "currency": "NGN", "zones_currency": null}}
```

### `PUT`: replace the list (`sd/05`), status 200
Request:
```json
{
  "delivery_zones": [
    {
      "name": "Island",
      "fee_minor": 250000
    },
    {
      "name": "Mainland",
      "fee_minor": 150000
    }
  ],
  "pickup_enabled": true,
  "currency": "NGN"
}
```
Response:
```json
{
  "data": {
    "delivery_zones": [
      {
        "id": "00000000-0000-4000-8000-000000000002",
        "name": "Island",
        "fee_minor": 250000
      },
      {
        "id": "00000000-0000-4000-8000-000000000003",
        "name": "Mainland",
        "fee_minor": 150000
      }
    ],
    "pickup_enabled": true,
    "currency": "NGN",
    "zones_currency": "NGN"
  }
}
```

* **All three of `delivery_zones`, `pickup_enabled` and `currency` are required.** `PUT` replaces the whole list: a zone sent with its `id` keeps it, one sent without `id` is new (server-made id), one left out is removed. The edit below kept Island by id, removed Mainland and added Ikorodu (`sd/07`):
```json
{"delivery_zones": [{"id": "00000000-0000-4000-8000-000000000002", "name": "Lagos Island", "fee_minor": 300000}, {"name": "Ikorodu", "fee_minor": 0}], "pickup_enabled": true, "currency": "NGN"}
{"delivery_zones": [{"id": "00000000-0000-4000-8000-000000000002", "name": "Lagos Island", "fee_minor": 300000}, {"id": "00000000-0000-4000-8000-000000000004", "name": "Ikorodu", "fee_minor": 0}], "pickup_enabled": true, "currency": "NGN", "zones_currency": "NGN"}
```
* `fee_minor`: a whole number of minor units, 0 (free) to 10,000,000,000. Convert what the owner types in major units without floating point; a decimal is refused. `name`: 1 to 60 characters after trimming, different from the others ignoring case. At most 20 zones.
* **`currency`: the currency your form showed beside the amounts** (three letters, any case): `data.currency` of the `GET` the form was filled from. Do not read it again just before saving, or the check is worthless.
* In the answer, `currency` is the catalogue's currency now; `zones_currency` is the one the saved fees were typed in, `null` when there are no zones.

| Status | `code` | `message` (exact) | When |
|---|---|---|---|
| 409 | `currency_changed` | Your shop's currency changed. Reload the page and check the amounts. | the catalogue's currency is not the `currency` sent; **nothing is saved** (`sd/138`) |
| 422 | `invalid_request` | Each delivery zone needs a different name. | two zones with the same name (`sd/08`) |
| 422 | `invalid_request` | Each delivery zone needs a name of 1 to 60 characters. | a blank name (or over 60) (`sd/09`) |
| 422 | `invalid_request` | A delivery fee must be zero or more, and not absurdly large. | a negative fee (`sd/10`) |
| 422 | `invalid_request` | One of the delivery zones has changed. Reload the page and try again. | a zone `id` the shop does not have (removed in another tab) (`sd/13`) |
| 422 | `invalid_request` | A shop can have at most 20 delivery zones. | more than 20 zones (`sd/14`) |
| 422 | `invalid_request` | Some of what you sent is missing or not valid. Check it and try again. | a decimal or string fee; also a missing field (`sd/12`, `12a`) or wrong type. Nothing sent is echoed (`sd/11`) |
| 403 | `feature_not_in_plan` | Your plan does not include publishing a website. Upgrade to Lite to use it. | the plan cannot publish (body also has `feature`, `min_tier`) (`sd/15`) |
| 503 | `site_builder_disabled` | The website builder is not available yet. | builder kill switch (`sd/16`) |

A support agent is 403 `{"detail": "Not enough permissions. Tenant admin access required."}` (`sd/17`); no token is 401 `{"detail": "Could not validate credentials"}` (`sd/18`).

### The currency rules (the dashboard must surface these)

Fees are stored with the currency they were typed in. After the owner changes the catalogue's currency (`sd/130`):
```json
{"data": {"delivery_zones": [{"id": "00000000-0000-4000-8000-000000000002", "name": "Island", "fee_minor": 250000}, {"id": "00000000-0000-4000-8000-000000000005", "name": "Mainland", "fee_minor": 150000}], "pickup_enabled": true, "currency": "USD", "zones_currency": "NGN"}}
```
| Shop state | What buyers get | Capture |
|---|---|---|
| pickup on | zones are not offered (never offered as free); pickup still works | `sd/132`, `135` |
| pickup off | the quote says `delivery_unavailable: true`; checkout is 409 `delivery_unavailable` | `sd/136`, `137` |

* **`checkout/config` still says `enabled: true`** in the second state (`sd/137a`), so buyers see a cart they cannot pay. Warn the owner prominently whenever `zones_currency` is not `null` and differs from `currency`.
* **Do not show the stored numbers as amounts in the new currency.** Ask for each fee again (empty inputs, or the old amount labelled with `zones_currency`).
* **Any successful `PUT` stamps every zone with the current currency, keeping the numbers as sent**, even a save meant only to switch pickup. A page loaded before the change is stopped by `currency_changed` (`sd/138`):
```json
{"delivery_zones": [{"id": "00000000-0000-4000-8000-000000000002", "name": "Island", "fee_minor": 250000}, {"id": "00000000-0000-4000-8000-000000000005", "name": "Mainland", "fee_minor": 150000}], "pickup_enabled": true, "currency": "NGN"}
{"code": "currency_changed", "message": "Your shop's currency changed. Reload the page and check the amounts."}
```
* On `currency_changed`: fetch `GET shop-settings` again, show the amounts with the new currency and let the owner check them. **Never resubmit automatically with the new currency**: a reloaded page that sends the old numbers succeeds (`sd/139`), and a 2,500 naira fee is then charged as 2,500 dollars (`sd/139a`).

## 3b. Dashboard: discount codes (`/api/v1/site-payments/discount-codes`)

Same auth and gates as 3a. There is no `DELETE` and no paging.

### `POST`: create (`sd/21`), status 201
```json
{
  "code": "save10",
  "kind": "percent",
  "value": 10,
  "ends_at": "2027-12-31T23:59:59Z",
  "max_uses": 100,
  "currency": "NGN"
}
```
```json
{
  "data": {
    "id": "00000000-0000-4000-8000-000000000007",
    "code": "SAVE10",
    "kind": "percent",
    "value": 10,
    "currency": "NGN",
    "ends_at": "2027-12-31T23:59:59+00:00",
    "max_uses": 100,
    "used_count": 0,
    "active": true,
    "created_at": "2026-12-31T13:36:27.359255+00:00"
  }
}
```
The code is stored and returned in upper case. A fixed code (`sd/22`): `value` is minor units.
```json
{"kind": "fixed", "value": 100000, "ends_at": "2027-12-31T23:59:59Z", "max_uses": 100, "currency": "NGN", "code": "NAIRA1000"}
{"id": "00000000-0000-4000-8000-000000000008", "code": "NAIRA1000", "kind": "fixed", "value": 100000, "currency": "NGN", "ends_at": "2027-12-31T23:59:59+00:00", "max_uses": 100, "used_count": 0, "active": true, "created_at": "2026-12-31T13:36:27.372223+00:00"}
```

| Field | Rule |
|---|---|
| `code` | 3 to 24 letters, numbers or dashes; unique per shop, ignoring case |
| `kind`, `value` | `percent`: 1 to 90. `fixed`: minor units, above 0 |
| `currency` | **required**, as in 3a: the currency the form showed. Required for percentage codes too |
| `ends_at` | ISO 8601 **with a time zone**. A past date is accepted (`sd/39`): warn in the form |
| `max_uses` | 1 to 100,000 |
| `active` | optional, default `true` |

### `GET`: list, newest first
`{"data": [...]}` of the objects above (`sd/31`); empty is `{"data": []}` (`sd/20`).

### `PATCH /{id}`: only `active`, `ends_at`, `max_uses`
No `currency` here. Send only what changes; never `null`. `sd/32`, `33`:
```json
{"active": false}
{"active": true, "ends_at": "2027-06-30T23:00:00+01:00", "max_uses": 50}
{"data": {"id": "00000000-0000-4000-8000-000000000008", "code": "NAIRA1000", "kind": "fixed", "value": 100000, "currency": "NGN", "ends_at": "2027-06-30T22:00:00+00:00", "max_uses": 50, "used_count": 0, "active": true, "created_at": "2026-12-31T13:36:27.372223+00:00"}}
```
(`ends_at` sent with `+01:00` came back in UTC here; parse the offset, do not compare strings.) `max_uses` may be set below `used_count`: no more uses.

| Status | `code` | `message` (exact) | When |
|---|---|---|---|
| 409 | `currency_changed` | Your shop's currency changed. Reload the page and check the amounts. | stale page, `POST` only; nothing is saved. Refetch `GET shop-settings` and let the owner check the value (`sd/138a`) |
| 409 | `discount_code_exists` | You already have this code. | the shop already has this code, in any state (`sd/23`) |
| 409 | `discount_code_limit` | You can have at most 100 discount codes. | the shop has 100 codes (`sd/38`) |
| 422 | `invalid_request` | A code is 3 to 24 letters, numbers or dashes. | code format (`sd/24`) |
| 422 | `invalid_request` | A percentage must be from 1 to 90. | percentage out of range (`sd/25`) |
| 422 | `invalid_request` | A fixed discount must be more than zero, and not absurdly large. | fixed value 0 or less (or over 10,000,000,000) (`sd/26`) |
| 422 | `invalid_request` | The number of uses must be from 1 to 100000. | `max_uses` out of range (`sd/27`) |
| 422 | `invalid_request` | Choose a real end date. | `ends_at` before 2000 or after 9998 (`sd/28`) |
| 422 | `invalid_request` | Some of what you sent is missing or not valid. Check it and try again. | `ends_at` without a time zone; also a decimal value (`sd/30`), a `PATCH` of anything else (`sd/34`) or with `null` (`sd/35`) (`sd/29`) |
| 404 | `discount_code_not_found` | Discount code not found | unknown id, or another shop's (`sd/37`) (`sd/36`) |

Plan 403, kill switch 503 and role 403 are as in 3a (`sd/19`).

**UX the dashboard must surface**
* There is **no status field**; derive it. Off: `active` is `false`. Ended: `ends_at` is past (`active` stays `true`). Used up: `used_count >= max_uses`. Not working since the currency change: `kind` is `fixed` and its `currency` differs from `data.currency` of `GET shop-settings` (`sd/131`); it cannot be re-priced, so the owner makes a new code.
* A code name is taken for good, and ended or switched-off codes still count towards the 100: nothing can be deleted.
* `used_count` counts **paid** orders only. Unpaid orders also hold uses (5a), so a buyer can be refused while the list shows uses left. Say "paid uses".
* The limit is soft: `used_count` can exceed `max_uses` (5a). Show "2 of 1" without breaking.
* Suggest codes of 6 or more characters: the quote tells a guesser whether a code is good.

## 4. Renderer: creating a checkout (`POST /api/v1/public/sites/{host}/checkout`)

`{host}` is the **secure host** the buyer is on (section 2a); the public host is a 404 (`11`). The tenant is derived from it, never from the body. Headers: `X-Renderer-Key`, `X-Luran-Client-Ip` (a valid IP, else 400), `Content-Type: application/json`. Body up to 16 KB.

`POST /api/v1/public/sites/mama-nkechi-kitchen--secure.sites.example.test/checkout`, request (`site-secure-checkout/10`):
```json
{
  "items": [
    {
      "offering_id": "00000000-0000-4000-8000-000000000003",
      "qty": 2
    }
  ],
  "buyer": {
    "name": "Ada Obi",
    "phone": "+2348012345678",
    "email": "ada@example.com",
    "address": "12 Allen Avenue, Ikeja",
    "note": "Call at the gate"
  },
  "expected_total_minor": 500000,
  "expected_currency": "NGN"
}
```
Send **only** `offering_id` and `qty` per line. Prices, totals and amounts in the body are ignored (the server prices from the catalogue); an optional per-line `currency` is only checked against the catalogue and refused if it differs. `qty`: whole number 1 to 50 (the same offering twice counts together); at most 40 lines. Buyer: `name` (required, up to 120), `phone` (required, 7 to 15 digits, `+0-9 ()-.`), `email` (**always required** now: Paystack sends the receipt there, `sd/60`), `address` (up to 500; **required when a delivery zone is chosen**, else optional), `note` optional (up to 500). `delivery` and `discount_code` are in section 4c.

Response 201 (`site-secure-checkout/10`; `authorization_url` is a Paystack-shaped placeholder from the mock: **real shape pending**):
```json
{"authorization_url": "https://checkout.paystack.com/mock-1", "reference": "lo-00000000000000000000000000000001"}
```
Redirect the buyer to `authorization_url` (full page navigation) and remember `reference`. Headers: `Cache-Control: no-store`.

### The total the buyer was shown (`expected_total_minor`, `expected_currency`)

Both optional, and the renderer should always send them: the integer total in minor units (**items, less the discount, plus delivery**: the quote's `total_minor`) and the three-letter currency **the page showed**. The server never prices from them; it only compares them with its own pricing, and when a **new** order would differ it creates nothing and charges nothing.

Price raised after the page was drawn (`12`), or the shop's currency is not the one shown (`13`): status **409**
```json
{"error": {"code": "price_changed", "message": "The price of something in your cart changed. Check the new total, then pay."}}
```

* On 409 `price_changed`: read the catalogue again (bypass any cache), show the new total, and let the buyer press Pay again. **Never resend with the new total without showing it.** It is a 409 with no `details`: the new total is not in the answer.
* A repeat with the same `Idempotency-Key` of an order **already made** returns that order (201, `Idempotent-Replayed: true`, `16`) even if the price has changed since: the buyer pays the price they were shown.
* **Omit a field rather than send `null`.** A present `null`, a string total, a decimal, a negative number or a currency that is not exactly three letters is 422 (`14`, then `15`):

```text
{"error": {"code": "validation_failed", "message": "Please check the highlighted fields.", "details": {"fields": {"expected_total_minor": "invalid", "expected_currency": "invalid"}}}}
{"error": {"code": "validation_failed", "message": "Please check the highlighted fields.", "details": {"fields": {"expected_total_minor": "invalid"}}}}
```

Errors (public envelope, captures in brackets). Copy the `message` to the buyer as is: they are written for shoppers.

| Status | `code` | Meaning |
|---|---|---|
| 422 | `invalid_quantity` | "Each item needs a quantity from 1 to 50. Change the quantity in your cart and try again." |
| 422 | `unknown_offering` | "One of the items in your cart is no longer for sale. Remove it, or refresh the page, and try again." Unknown, deleted, archived, hidden or another shop's item: one answer for all |
| 422 | `offering_unavailable` | "<name> is not available right now." (out of stock or on request) |
| 422 | `not_purchasable` | "<name> cannot be paid for online (it has no fixed price). Please contact the shop to order it." (price "from" or on request): offer WhatsApp or chat instead |
| 422 | `mixed_currency` | "The prices in your cart are not in the shop's currency, or are in two currencies. Empty the cart, add your items again and try once more." |
| 422 | `currency_not_supported` | the shop's currency cannot be paid online (only NGN, GHS, ZAR, KES, USD) |
| 422 | `empty_cart`, `too_many_items`, `order_too_large` | cart rules (40 lines, total above NGN 100,000,000) [`15`] |
| 422 | `validation_failed` | `details.fields` maps each bad buyer field to `required`, `invalid` or `too_long` [`14`]: `{"fields": {"name": "required", "phone": "invalid", "email": "invalid"}}` |
| 409 | `price_changed` | "The price of something in your cart changed. Check the new total, then pay." Nothing was stored or charged (see above) [`site-secure-checkout/12`, `13`] |
| 409 | `payments_test_mode` | "This shop is not taking real payments yet. Please contact the shop to order." Production only: the shop saved Paystack TEST keys but the site is published, so checkout is refused rather than showing buyers a checkout that takes no money. Render no checkout |
| 409 | `payments_not_configured` | "This shop has not connected a payment account yet, so it cannot take payments online. Please contact the shop to order." Render no checkout |
| 404 | `site_not_found` | host unknown, unpublished (`07`), suspended or lapsed, **or a public host** (`11`): "No site is mapped to this host." |
| 429 | `rate_limited` | "Too many attempts. Wait a minute, then try again." `Retry-After: 60`, `details.retryAfterSeconds`; limits: 6 per minute per visitor per site, 30 per minute per site |
| 429 | `checkout_busy` | "You already have unpaid orders open. Finish paying for one, or try again in about ten minutes." This visitor already has 10 unpaid orders open in the last hour (2 if the shop is flooded with unpaid orders); it never closes the shop for other buyers (`Retry-After: 600`) |
| 502 | `payment_provider_error` | the order is marked failed. `details.reason` = `refused`: "The payment service did not accept this order. The total may be very small, or the shop's account may not take this currency. Please contact the shop." (do not offer a retry). `unreachable`: "We could not reach the payment service. You have not been charged. Please try again in a minute." (offer a retry) |
| 503 | `payments_unavailable` | "This shop's payment account is not working right now, so it cannot take payments. Please contact the shop to order." (the owner's key was rejected) |
| 415 / 422 / 413 | `unsupported_media_type`, `invalid_json`, `payload_too_large` | malformed request |

Delivery and discount refusals are in section 4c.

The request-level refusals, captured (`site-naming-checkout/gaps/05` to `09`, public envelope):

| Status | Body | When |
|---|---|---|
| 401 | `{"error": {"code": "unauthorized", "message": "Missing or invalid renderer key."}}` | wrong or missing renderer key |
| 400 | `{"error": {"code": "invalid_request", "message": "X-Luran-Client-Ip must be the visitor's IP address."}}` | no `X-Luran-Client-Ip` |
| 415 | `{"error": {"code": "unsupported_media_type", "message": "Send application/json."}}` | not JSON by content type |
| 422 | `{"error": {"code": "invalid_json", "message": "The request body is not valid JSON."}}` | broken JSON |
| 413 | `{"error": {"code": "payload_too_large", "message": "The submission is too large."}}` | body over 16 KB |

**UX the renderer must surface**
* The buyer pays the **shop**, on Paystack's page; say so near the pay button. Send the total you showed as `expected_total_minor` (above), and on the return page show the total the server returns: the catalogue can change between add-to-cart and checkout, and the server's price wins.
* Disable the pay button after a click and send an `Idempotency-Key` (section 4a): without one a double click makes two orders.
* Never put buyer data or the reference in a URL you share, log or send to analytics.

## 4a. Renderer: should the page show a cart? (`GET /api/v1/public/sites/{host}/checkout/config`)

Call it when the page is rendered; hide the cart and the "Buy" buttons unless `enabled` is `true`. Same auth (`X-Renderer-Key`, `X-Luran-Client-Ip`). `{host}` is the **public** host; a secure host (`site-secure-checkout/03`), an unknown host or a site that is not showing to visitors (`site-payments/62`) is 404 `site_not_found`. Status 200, `Cache-Control: public, max-age=60` (`02`):
```json
{"enabled": true, "currency": "NGN", "mode_ok": true, "checkout_url": "https://mama-nkechi-kitchen--secure.sites.example.test/_luran/checkout"}
```
and when the shop cannot take payments (no keys saved (`01`), **or** Paystack TEST keys on a production site, **or** a currency checkout cannot charge):
```json
{"enabled": false, "currency": null, "mode_ok": false, "checkout_url": null}
```
`checkout_url` is where the cart's "Checkout" button must navigate (a full page navigation, the renderer adds its own cart query). **Use it as given; never build it from the host.** It is the platform secure host unless the shop's own `secure.` name is ready (`39`):
```json
{"enabled": true, "currency": "NGN", "mode_ok": true, "checkout_url": "https://secure.example-glow-salon.com/_luran/checkout"}
```
It is `null` exactly when `enabled` is `false`, and when the platform has no sites domain configured (from the code, not captured).

* `enabled` is the only field to act on. `currency` is the shop's ISO currency when enabled, else `null`. `mode_ok` always equals `enabled` (it exists so the shape can grow): "no keys" and "test keys in production" look identical on purpose, and nothing about the keys, not even their mode, is ever returned.
* Cached for a minute: after the owner saves keys the cart can take up to 60 seconds to appear, and a changed `checkout_url` takes as long to reach carts (longer where the renderer holds the answer itself). Do not retry in a loop; a 429 `rate_limited` (30 a minute per visitor) means wait.
* Even when `enabled` is `true`, handle the checkout's own errors (section 4): the keys can be removed between the check and the click.

**Idempotency-Key (optional header on the checkout POST)**

Send `Idempotency-Key: <a fresh UUID per cart>` on `POST /checkout`, and send the **same** key if the buyer double-clicks or the request is retried. Within 24 hours the same key from the same visitor on the same site returns the **same** order: same status 201, same body, plus the response header `Idempotent-Replayed: true` on the repeat (captures `63`, `64`):
```json
{"authorization_url": "https://checkout.paystack.com/a6335091", "reference": "lo-cbc2262c6c975ecd7d429251a6335091"}
```
(The `authorization_url` is a Paystack-shaped placeholder from the mock: **real shape pending**.) Rules the renderer must follow:
* The key is 8 to 100 characters of `A-Z a-z 0-9 - _ . :` (a UUID fits). Anything else is `422 invalid_idempotency_key` (capture `66`). Generate a new key when the cart changes.
* The same key with **different items, quantities, delivery choice or discount code, or with an `expected_total_minor` / `expected_currency` that is not the first order's**, is `422 idempotency_key_reused` (`65`, `sd/72`, `73`, `74`): start a new key. Buyer fields are not compared.
* `409 checkout_in_progress` with `Retry-After: 2` (capture `67`) means the first request is still talking to Paystack: wait the given seconds and send the same request again with the same key.
* A key whose order failed (502/503 at the start, or declined later) is not remembered: a retry with the same key starts a fresh attempt (`sd/111`).
* The key is scoped to the visitor's address as well: another visitor sending the same key gets their own order and can never read yours. A buyer whose address changes between two clicks gets a second order.
* A replay is not counted against the "unpaid orders" cap, but it still counts against the checkout rate limit.
* Without the header nothing changes: two clicks make two orders.

## 4b. Renderer: the quote (`POST /api/v1/public/sites/{host}/checkout/quote`)

The total for a cart, delivery choice and code, priced as checkout would price it. **Secure host only** (`sd/49`), same headers and JSON rules as checkout. It stores nothing, holds no code use, calls nobody, and takes no buyer details. It answers even when no Paystack keys are saved (`sd/02`), so `checkout/config` still decides whether to show a cart.

Request (`sd/41`): `items` as at checkout (required), `delivery` (a zone `id` or `"pickup"`, optional), `discount_code` (optional, any case). `expected_*` are not read.
```json
{
  "items": [
    {
      "offering_id": "00000000-0000-4000-8000-000000000001",
      "qty": 2
    }
  ],
  "delivery": "00000000-0000-4000-8000-000000000002",
  "discount_code": "save10"
}
```
Response, status 200, `Cache-Control: no-store`. **No `data` or `order` wrapper:**
```json
{
  "currency": "NGN",
  "items_minor": 500000,
  "discount_minor": 50000,
  "delivery_minor": 250000,
  "total_minor": 700000,
  "lines": [
    {
      "name": "Jollof rice (family pack)",
      "qty": 2,
      "unit_amount_minor": 250000,
      "line_amount_minor": 500000
    }
  ],
  "delivery_options": [
    {
      "id": "00000000-0000-4000-8000-000000000002",
      "name": "Island",
      "fee_minor": 250000
    },
    {
      "id": "00000000-0000-4000-8000-000000000005",
      "name": "Mainland",
      "fee_minor": 150000
    }
  ],
  "pickup_enabled": true,
  "delivery_unavailable": false,
  "delivery": "00000000-0000-4000-8000-000000000002",
  "discount": "SAVE10",
  "discount_error": null
}
```

| Field | Meaning |
|---|---|
| `total_minor` | `items_minor - discount_minor + delivery_minor` |
| `delivery_options` | the zones on offer; `[]` when none |
| `pickup_enabled` | offer pickup, value `"pickup"` |
| `delivery` | the choice applied: a zone id, `"pickup"`, or `null` (none sent, or one that is not offered) |
| `discount` | the code applied, upper case, or `null` |
| `discount_error` | a message when a code was sent and not applied, else `null` |
| `delivery_unavailable` | `true`: checkout would answer 409 `delivery_unavailable` |

**Field names differ from the order:** the quote has `delivery` (an id), `delivery_minor`, `total_minor`, `discount`, `lines`; the request has `discount_code`; orders and the return page have `delivery_name`, `delivery_fee_minor`, `amount_minor`, `items`.

A bad code or delivery choice is **not** an error status: it is left out.

* Unknown, ended, switched off, used up, held, or a fixed code in another currency all look the same (`sd/43`, `44`, `100`, `133`). Response of `sd/44`, cut to the fields that matter:
```text
"discount_minor": 0, "discount": null, "discount_error": "That code is not valid or has ended."
```
* Unknown delivery (`sd/45`): `"delivery": null`, `"delivery_minor": 0`, so `total_minor` is **without** delivery.
* The total can be **0** (`sd/46`: a fixed code covering the cart, with pickup). Checkout refuses it.

Errors (public envelope). A cart is refused exactly as at checkout (section 4), for example:

| Status | `code` | `message` (exact) | When |
|---|---|---|---|
| 422 | `unknown_offering` | One of the items in your cart is no longer for sale. Remove it, or refresh the page, and try again. | an item that cannot be bought (`sd/47`) |
| 422 | `order_too_large` | This order is too large to pay for online. Please order a smaller amount or contact the shop. | the total is over the ceiling (`sd/48`) |
| 404 | `site_not_found` | No site is mapped to this host. | a public host (`sd/49`) |
| 429 | `rate_limited` | Too many attempts. Wait a minute, then try again. | over 30 quotes a minute by one visitor on a site (`Retry-After: 60`, `details.retryAfterSeconds`). Also 300 a minute per site (from config, not captured) (`sd/50`) |

**UX the renderer must surface**
* Every total shown comes from the quote; never add or subtract in the renderer.
* Quote when the page loads and when the buyer asks to update the total, not on each keystroke (30 a minute). There is nothing to poll.
* Show delivery choices only when `delivery_options` is not empty or `pickup_enabled` is `true`. While there are choices and `delivery` is `null`, ask the buyer to choose and label the total as before delivery.
* Label the address as required once a zone is chosen.
* Show `discount_error` by the code field. The total excludes that code, and paying with it is refused (422).
* `total_minor` 0: no Pay button; show "This total is too small to pay for online. Remove the discount code or add another item.". `delivery_unavailable`: no Pay button; show "This shop's delivery prices need updating. Please contact the shop to order.".
* Pay with the same `items`, `delivery` and `discount_code` the quote was made with, `expected_total_minor = total_minor` and `expected_currency = currency`. Things change between the two: on `price_changed`, `unknown_delivery`, `invalid_discount_code` or `delivery_unavailable`, fetch a fresh quote and show it before the buyer pays. Never send a new total they have not seen.

## 4c. Renderer: delivery and discount at checkout

Two optional body fields beside `items`, `buyer` and `expected_*`: `delivery` (a zone id or `"pickup"`) and `discount_code`. Request (`sd/68`):
```json
{
  "items": [
    {
      "offering_id": "00000000-0000-4000-8000-000000000001",
      "qty": 2
    }
  ],
  "buyer": {
    "name": "Ada Obi",
    "phone": "+2348012345678",
    "email": "ada@example.com",
    "address": "12 Allen Avenue, Ikeja",
    "note": "Call at the gate"
  },
  "delivery": "00000000-0000-4000-8000-000000000002",
  "discount_code": "save10",
  "expected_total_minor": 700000,
  "expected_currency": "NGN"
}
```
201, as before:
```json
{"authorization_url": "https://checkout.paystack.com/mock-3", "reference": "lo-00000000000000000000000000000003"}
```
and what the backend asked the (fake) Paystack to charge (`sd/68a`):
```json
{"callback_url": "https://mama-nkechi-kitchen--secure.sites.example.test/_luran/checkout/return", "amount": 700000, "currency": "NGN"}
```

* `total = items - discount + delivery`. The discount applies to items only: a percentage rounds down to a whole minor unit, a fixed amount is capped at the items. Delivery is never discounted.
* **When the shop has any zone or pickup, `delivery` is required.** When it has neither, `delivery` is ignored (`sd/03`).
* A zone needs `buyer.address`; pickup does not (`sd/64`).

| Status | `code` | `message` (exact) | When |
|---|---|---|---|
| 422 | `delivery_required` | Choose delivery or pickup for your order, then pay. | the shop has choices and none was sent (`sd/61`) |
| 422 | `unknown_delivery` | That delivery choice is no longer offered. Choose another one, then pay. | an id that is not offered (zone removed, or old currency, `sd/135`), or pickup while off (`sd/69a`) (`sd/62`) |
| 409 | `delivery_unavailable` | This shop's delivery prices need updating. Please contact the shop to order. | only zones, all in another currency (`sd/137`) |
| 422 | `invalid_discount_code` | That code is not valid or has ended. | unknown, ended (`sd/66`), switched off, used up or held (`sd/101` to `103`) (`sd/65`) |
| 409 | `price_changed` | The price of something in your cart changed. Check the new total, then pay. | the sent total is not items - discount + delivery (`sd/67`) |
| 422 | `order_too_small` | This total is too small to pay for online. Remove the discount code or add another item. | the total would be 0 (`sd/69`) |
| 422 | `idempotency_key_reused` | Your cart changed. Please try paying again. | same key, another choice, code or shown total (`sd/74`) |

Field errors are `validation_failed` with `details.fields`: missing address for a zone (`sd/63`) and missing email (`sd/60`):
```text
{"error": {"code": "validation_failed", "message": "Please check the highlighted fields.", "details": {"fields": {"address": "required"}}}}
{"error": {"code": "validation_failed", "message": "Please check the highlighted fields.", "details": {"fields": {"email": "required"}}}}
```
Nothing is stored or charged for any refusal above.

## 5. Renderer: the return page (`GET /api/v1/public/sites/{host}/checkout/return?reference=...`)

Paystack is told to send the buyer back to `https://<the secure host the checkout was made on>/_luran/checkout/return` (read from what the backend sent the mock, `10a` and `39c`; the `?reference=lo-...&trxref=lo-...` Paystack appends is its documented behaviour, **not live**). The API answers this call on either kind of host of the same site; a reference of another site is 404 (`23`). The renderer page reads `reference` and asks (each call verifies with Paystack server-side, at most once every 5 seconds per order). Same headers as above. A reference of another host, an unknown one and a malformed one are all the same 404 (capture `22`):
```json
{"error": {"code": "order_not_found", "message": "No order with that reference."}}
```
Still unpaid (`os/01`) and paid (`os/02`), status 200, `Cache-Control: no-store`. These two were captured after
`buyer_name` was removed: **no buyer field is returned** (the reference is printed in order emails that get
forwarded). Capture files and bodies elsewhere in this guide that still show `buyer_name` are older.
```json
{"order": {"reference": "lo-00000000000000000000000000000001", "status": "pending", "currency": "NGN", "amount_minor": 750000, "discount_minor": 0, "delivery_name": "Island", "delivery_fee_minor": 250000, "items": [{"name": "Jollof rice (family pack)", "qty": 2, "unit_amount_minor": 250000, "line_amount_minor": 500000}], "created_at": "2026-12-31T17:31:00.636126+00:00", "paid_at": null}}
```
```json
{"order": {"reference": "lo-00000000000000000000000000000002", "status": "paid", "currency": "NGN", "amount_minor": 750000, "discount_minor": 0, "delivery_name": "Island", "delivery_fee_minor": 250000, "items": [{"name": "Jollof rice (family pack)", "qty": 2, "unit_amount_minor": 250000, "line_amount_minor": 500000}], "created_at": "2026-12-31T17:31:00.604130+00:00", "paid_at": "2026-12-31T17:31:00.663810+00:00"}}
```
No buyer field, order id or tenant id is returned. `delivery_name` is `null` with `delivery_fee_minor` 0 when the
order had no delivery choice (`sd/83`), and `"Pickup"` with 0 for pickup (`sd/110`). The discount code itself is
not returned. The items do not add up to `amount_minor` by themselves: show items, minus `discount_minor`, plus
`delivery_fee_minor`, then `amount_minor` as the total.

A `pending` order can also stay `pending` for good if the owner removed or swapped their Paystack keys after the order was started (the server can no longer ask Paystack about it). The return page cannot tell: keep the normal "still waiting" message and the reference.

The other states, captured (`site-payments/gaps/01` to `05` and `07`; each cut to `status` and `paid_at`, same body shape):

| Capture | How it was made | `order.status` | `order.paid_at` |
|---|---|---|---|
| `gaps-01` | Paystack verify says `failed` | `failed` | `null` |
| `gaps-02` | same order, Paystack then says `success` | `paid` | `"2026-12-30T12:53:20.346145+01:00"` |
| `gaps-03` | successful charge of another amount | `mismatch` | `null` |
| `gaps-04` | age set back 25 hours, poller run | `expired` | `null` |
| `gaps-05` | owner saved a different key after checkout | `pending` | `null` |
| `gaps-07` | owner removed the keys after checkout | `pending` | `null` |

**State machine and polling**

| `status` | Meaning | Return page shows | Keep polling? |
|---|---|---|---|
| `pending` | not confirmed by Paystack yet | "Confirming your payment..." | yes: every 3 s for the first 2 minutes, then every 10 s up to 10 minutes, then stop with "We are still waiting for confirmation. Keep this reference: <reference>. If you were charged, the shop will see it." |
| `paid` | Paystack confirmed the amount | "Payment received. Thank you." Clear `luran-cart` | no |
| `failed` | Paystack reported the charge failed or reversed | "The payment did not go through." with a "Try again" that starts a new checkout. (Paystack lets a buyer retry on its own page, so a later success is still possible: if the buyer returns again the state can change to `paid`) | stop, but a re-open re-asks |
| `expired` | unpaid after 24 hours | "This payment window has closed." | no |
| `mismatch` | money was taken but the amount or currency differs from the order total | "We received your payment but need to check it. The shop will contact you. Reference: <reference>." **Never say "paid"** | no |

Clear `luran-cart` only on `paid`. `Cache-Control: no-store` is set; do not cache the page's data.

## 5a. Discount code uses: holds, declined orders, late payments

A use is **taken** by a paid order (`used_count`) and **held** by an unpaid one, so two buyers cannot both get the last use.

| Rule | Evidence |
|---|---|
| A code is refused when `used_count` + holds reaches `max_uses` | `sd/100`, `101` |
| A hold is an order made with the code in the last 24 hours that could still be paid: pending, expired, or declined/reversed | pending `sd/101`, declined `sd/111`; the rest from the tests |
| An order Paystack never started (502/503 at checkout) holds nothing, nor does a `mismatch` one | from the code and tests, not captured |
| One visitor (IPv4 address, or IPv6 /64) may hold a tenth of the uses **left**, at least 2 and at most 20, unpaid orders with one code | the minimum of 2 is `sd/103`; the tenth and the 20 are from the tests |
| A buyer's **own** unpaid or declined order holds its use too | `sd/102`, `111` |
| A payment arriving after its hold ended is honoured and counted: **the limit is soft** | `sd/120` |

After a decline, the return page reads `failed` (`sd/110`) and "Try again" may be refused the code (`sd/111`: same visitor, same key, one-use code):
```json
{"error": {"code": "invalid_discount_code", "message": "That code is not valid or has ended."}}
```
**Tell the buyer** an unfinished order keeps the code for 24 hours. They can pay on the first Paystack page (Paystack's own retry, not verified here), pay without the code, or try later. Buyers behind one shared address share the per-visitor limit.

`sd/120`, a code with `max_uses` 1 after a late payment (cut to one code):
```json
{"id": "00000000-0000-4000-8000-000000000016", "code": "LATE", "kind": "percent", "value": 10, "currency": "NGN", "ends_at": "2027-12-31T23:59:59+00:00", "max_uses": 1, "used_count": 2, "active": true, "created_at": "2026-12-31T13:36:29.060515+00:00"}
```

## 6. Dashboard: orders (`/api/v1/site-orders`)

Tenant admin only; every query is scoped to the caller's tenant; another tenant's order or site is a 404. Not gated by plan or the builder switch (an owner can always see and export what customers paid for).

`GET /api/v1/site-orders?site_id=&status=&limit=&cursor=` (capture `30`): newest first; `status` is one of `pending`, `paid`, `failed`, `expired`, `mismatch`; `limit` 1 to 100 (default 25); pass back `next_cursor` for the next page (`null` at the end; a bad cursor is 422 `invalid_cursor`). **Field trap:** the list is `{"data": [...], "next_cursor": ...}` (the cursor sits beside `data`), a single order is `{"data": {...}}`.
```json
{"data": [{"id": "62f10bc8-6a3d-44e3-8ffd-3e5acc93d22a", "site_id": "6efe8106-723d-4276-827a-c5c82a2b8744", "reference": "lo-a29b7ef23a5b9269ffce367362627cfc", "status": "paid", "status_note": null, "mode": "test", "currency": "NGN", "amount_minor": 2099900, "buyer": {"name": "Ada Obi", "phone": "+2348012345678", "email": "ada@example.com", "address": "12 Allen Avenue, Ikeja", "note": "Call at the gate"}, "items": [{"qty": 2, "name": "Jollof rice (family pack)", "offering_id": "cd9cf2c6-66b5-4d91-b4fc-7a4a9274a9a0", "line_amount_minor": 500000, "unit_amount_minor": 250000}], "created_at": "2026-12-20T22:39:52.775647+00:00", "paid_at": "2026-12-20T22:39:53.899105+00:00"}], "next_cursor": null}
```
(One item shown for brevity; the capture has both lines.)

**Since delivery and discounts** every order (list and `GET /{id}`) also has `discount_code` (string or `null`), `discount_minor`, `delivery_name` (string or `null`) and `delivery_fee_minor`; `amount_minor` is what was charged, after both. An order with a zone and a code, first row of `sd/90` (`sd/91` is the single order):
```json
{"id": "00000000-0000-4000-8000-000000000013", "site_id": "00000000-0000-4000-8000-000000000014", "reference": "lo-00000000000000000000000000000003", "status": "paid", "status_note": null, "mode": "test", "currency": "NGN", "amount_minor": 700000, "discount_code": "SAVE10", "discount_minor": 50000, "delivery_name": "Island", "delivery_fee_minor": 250000, "buyer": {"name": "Ada Obi", "phone": "+2348012345678", "email": "ada@example.com", "address": "12 Allen Avenue, Ikeja", "note": "Call at the gate"}, "items": [{"qty": 2, "name": "Jollof rice (family pack)", "offering_id": "00000000-0000-4000-8000-000000000001", "line_amount_minor": 500000, "unit_amount_minor": 250000}], "created_at": "2026-12-31T13:36:28.803209+00:00", "paid_at": "2026-12-31T13:36:28.882284+00:00"}
```
An order with neither has `"discount_code": null, "discount_minor": 0, "delivery_name": null, "delivery_fee_minor": 0` (second row of `sd/90`). The CSV gains four columns **at the end** (`sd/92`, shown as lines):
```text
"reference,created_at,paid_at,status,mode,currency,amount,items,buyer_name,buyer_phone,buyer_email,buyer_address,buyer_note,discount_code,discount,delivery_name,delivery_fee"
"lo-00000000000000000000000000000001,2026-12-31T13:36:25.933199+00:00,,pending,test,NGN,5000.00,2 x Jollof rice (family pack),Ada Obi,+2348012345678,ada@example.com,,Call at the gate,,0.00,,0.00"
"lo-00000000000000000000000000000003,2026-12-31T13:36:28.803209+00:00,2026-12-31T13:36:28.882284+00:00,paid,test,NGN,7000.00,2 x Jollof rice (family pack),Ada Obi,+2348012345678,ada@example.com,\"12 Allen Avenue, Ikeja\",Call at the gate,SAVE10,500.00,Island,2500.00"
```
(Since order stages there is one more column after these, `stage`: section 6a.) `discount` and `delivery_fee` are whole units with two decimals, `0.00` when none; `discount_code` and `delivery_name` are empty. Show the discount and delivery on the order detail, so the items and the total can be reconciled. `GET /api/v1/site-orders/{id}` (capture `31`) returns the order under `data`. `buyer.email`, `address` and `note` are absent when the buyer left them out (not `null`). `status_note` explains non-paid endings: `amount_mismatch`, `currency_mismatch`, `init_failed`, `key_rejected`, `failed`, `reversed`, `unpaid_after_ttl`; otherwise `null`.

`GET /api/v1/site-orders/export.csv?site_id=&status=` (capture `32`): `text/csv`, `Content-Disposition: attachment; filename="orders.csv"`, oldest first, up to 10,000 rows. Header row: `reference,created_at,paid_at,status,mode,currency,amount,items,buyer_name,buyer_phone,buyer_email,buyer_address,buyer_note`. `amount` is a decimal in whole units (`20999.00`). A text cell that starts with `=`, `+`, `-` or `@`, or with a TAB or a carriage return, or with any of those four after leading whitespace (a space, TAB, newline or no-break space, for example ` =1+1`), is prefixed with `'` so a spreadsheet will not run it as a formula (capture `33`: a buyer name ` =1+1` is exported as `' =1+1`, a phone `\t+234...` as `'\t+234...`, `\r@SUM(1)` as a quoted `"'\r@SUM(1)"`). Text that only contains those characters, or has leading whitespace before ordinary text, is exported as typed, and a plain `+234...` phone number (digits, spaces, `()-.`) is left without the apostrophe. The apostrophe is part of the cell text when read as raw CSV: show it as-is in any in-app preview, do not strip it. Download it with the user's token and save the stream: do not put the token in a URL.

`status_note` as the list shows it (`gaps/06`, rows cut to three fields; then `gaps/08`, after the keys were removed):

```text
{"status": "pending", "status_note": "key_changed", "paid_at": null}
{"status": "mismatch", "status_note": "amount_mismatch", "paid_at": null}
{"status": "paid", "status_note": null, "paid_at": "2026-12-30T12:53:20.346145+01:00"}
{"status": "expired", "status_note": "unpaid_after_ttl", "paid_at": null}
{"status": "pending", "status_note": "keys_removed"}
```

A bad cursor is **422** `{"code": "invalid_cursor", "message": "That page cursor is not valid."}`; an unknown order id is **404** `{"code": "order_not_found", "message": "Order not found"}` (`gaps/15`, `16`).

**UX the dashboard must surface**
* Render every buyer field as **text** (never as HTML): the buyer typed it.
* **TEST orders must look like test orders.** Every order carries `mode` (`"test"` or `"live"`): show a TEST badge on the order row and detail, and keep the `mode` column in the CSV. A test order is never real money; do not offer to fulfil it as one. The owner notice for a test payment starts with `[TEST]`.
* An order with `status_note` `key_changed` or `keys_removed` (it stays `pending`) was started with Paystack keys that are no longer on file, so it can no longer be checked here: tell the owner to look the reference up in their Paystack dashboard. An `expired` order only means Paystack had not confirmed it 24 hours on (or an outage prevented the check): **re-check `expired` orders in the Paystack dashboard before fulfilling them elsewhere**; the poller only re-checks `pending` orders, a late payment is picked up when the buyer returns or the webhook fires.
* When the shop passes Paystack's fee on to the customer the buyer pays slightly more than the order total; the order is still `paid` and `amount_minor` stays the order total.
* Show `mode`: a `test` order is not real money. Highlight `mismatch` rows ("Customer was charged a different amount: check your Paystack dashboard and contact them") and show `paid_at`.
* Paid and mismatch orders also write a notice in the owner's audit log (action `site_order_paid` / `site_order_mismatch`); the owner also gets the `New paid order` email once order emails are on (section 6b); there is no WhatsApp alert.

## 6a. Dashboard: order stages (`POST /api/v1/site-orders/{order_id}/stage`)

**`os/NN` means the file `docs/fe-integration-captures/site-order-stages/NN-*.json`**, written by
`scripts/capture_site_order_stages.py` (the app on localhost; Paystack faked; the SMTP call faked; ids, references
and tracking tokens replaced by numbered placeholders). SOP `docs/sop/site_order_stages.md`.

Every order (list, `GET /{id}`, and this call) now has **`stage`** and **`stage_updated_at`**, both `null` until the
order is paid. A paid order starts at `received` (orders paid before this release too).

| `stage` | Owner may move it to |
|---|---|
| `received` | `packed`, `shipped`, `delivered`, `cancelled` |
| `packed` | `shipped`, `delivered`, `cancelled` |
| `shipped` | `delivered`, `cancelled` |
| `delivered`, `cancelled` | nothing: final |

Skipping forward is allowed. `status` (the payment) is separate and never changes here: a cancelled order is still
`paid`. An unpaid order (`os/11`) has `"stage": null, "stage_updated_at": null`.

Tenant admin. Body `{"stage": "packed" | "shipped" | "delivered" | "cancelled"}` and nothing else. No plan gate and
no kill switch. Success is 200 with the order under `data` (`os/20`):
```json
{"data": {"id": "00000000-0000-4000-8000-000000000001", "site_id": "00000000-0000-4000-8000-000000000002", "reference": "lo-00000000000000000000000000000002", "status": "paid", "status_note": null, "mode": "test", "currency": "NGN", "amount_minor": 750000, "discount_code": null, "discount_minor": 0, "delivery_name": "Island", "delivery_fee_minor": 250000, "buyer": {"name": "Ada Obi", "phone": "+2348012345678", "email": "ada@example.com", "address": "12 Allen Avenue, Ikeja", "note": "Call at the gate"}, "items": [{"qty": 2, "name": "Jollof rice (family pack)", "offering_id": "00000000-0000-4000-8000-000000000003", "line_amount_minor": 500000, "unit_amount_minor": 250000}], "created_at": "2026-12-31T17:31:00.604130+00:00", "paid_at": "2026-12-31T17:31:00.663810+00:00", "stage": "packed", "stage_updated_at": "2026-12-31T17:31:00.753502+00:00"}}
```

The same stage again is also 200 with the order unchanged (`os/21`), and sends nothing: a double click is safe.

| Status | When | Body |
|---|---|---|
| 409 | the order is not paid (`os/12`) | `{"code": "order_not_paid", "message": "Only a paid order can be moved."}` |
| 409 | an earlier stage (`os/23`) | `{"code": "stage_not_forward", "message": "An order can only move forward."}` |
| 409 | the order is delivered or cancelled (`os/26`, `os/28`) | `{"code": "order_closed", "message": "This order is delivered or cancelled. It cannot change."}` |
| 404 | unknown order (`os/29`), or another shop's (`os/30`) | `{"code": "order_not_found", "message": "Order not found"}` |
| 422 | not one of the four (`os/31`), or an extra field (`os/32`) | `{"code": "invalid_request", "message": "Send stage as one of packed, shipped, delivered or cancelled."}` |
| 401 | no token (`os/34`) | `{"detail": "Could not validate credentials"}` |
| 403 | not a tenant admin | **not captured**: covered by tests |

The CSV export gains `stage` as its **last** column, empty for an unpaid order (`os/36`):
```text
"reference,created_at,paid_at,status,mode,currency,amount,items,buyer_name,buyer_phone,buyer_email,buyer_address,buyer_note,discount_code,discount,delivery_name,delivery_fee,stage"
```

**UX the dashboard must surface**
* **A move sends the buyer an email that cannot be unsent** (once order emails are switched on). Ask before
  moving, and say so. If the order moves on again before an earlier email has gone out, only the later one is sent.
* **Cancelling does not refund.** Say it next to the button: the owner refunds in their own Paystack dashboard. The
  buyer's email says the same.
* Offer only the moves in the table; on a 409, reload the order (someone else moved it).
* A buyer with no email on the order gets nothing; show the move as done, not as "buyer notified".

## 6b. Renderer: the tracking page (`POST /api/v1/public/sites/{secure host}/orders/track`)

Each order email to a buyer links to `https://<secure host>/_luran/order?t=<43 characters>`. The renderer takes `t`
and sends it **in the body** (never in a URL to the API, so no access log holds it). Secure hosts only, the same
`X-Renderer-Key` and `X-Luran-Client-Ip` headers as the other checkout calls. 200, `Cache-Control: no-store`
(`os/13`, `os/24`):
```json
{"order": {"reference": "lo-00000000000000000000000000000002", "status": "paid", "currency": "NGN", "amount_minor": 750000, "discount_minor": 0, "delivery_name": "Island", "delivery_fee_minor": 250000, "items": [{"name": "Jollof rice (family pack)", "qty": 2, "unit_amount_minor": 250000, "line_amount_minor": 500000}], "paid_at": "2026-12-31T17:31:00.663810+00:00", "stage": "received", "stage_updated_at": "2026-12-31T17:31:00.663810+00:00"}}
```
```json
{"order": {"reference": "lo-00000000000000000000000000000002", "status": "paid", "currency": "NGN", "amount_minor": 750000, "discount_minor": 0, "delivery_name": "Island", "delivery_fee_minor": 250000, "items": [{"name": "Jollof rice (family pack)", "qty": 2, "unit_amount_minor": 250000, "line_amount_minor": 500000}], "paid_at": "2026-12-31T17:31:00.663810+00:00", "stage": "shipped", "stage_updated_at": "2026-12-31T17:31:00.777746+00:00"}}
```

`os/40` and `os/41` are the same shape with `delivered` and `cancelled`. There is **no buyer field** and no
`created_at` (unlike the return page). Show the stage as progress (`received`, `packed`, `shipped`, `delivered`), or
"cancelled" by itself. `stage_updated_at` is when the current stage began. There is nothing to poll fast: load on open.

| Status | When | Body |
|---|---|---|
| 404 | unknown, malformed, missing, expired or another shop's link (`os/42` to `45`, `52`): one answer | `{"error": {"code": "order_not_found", "message": "This link is no longer valid."}}` |
| 404 | asked on a public host (`os/46`) | `{"error": {"code": "site_not_found", "message": "No site is mapped to this host."}}` |
| 400 | the host is not a hostname (`os/47`) | `{"error": {"code": "invalid_host", "message": "The host is missing or not a valid hostname."}}` |
| 401 | no renderer key (`os/48`) | `{"error": {"code": "unauthorized", "message": "Missing or invalid renderer key."}}` |
| 415 | not `application/json` (`os/49`) | `{"error": {"code": "unsupported_media_type", "message": "Send application/json."}}` |
| 422 | not JSON (`os/50`) | `{"error": {"code": "invalid_json", "message": "The request body is not valid JSON."}}` |
| 429 | more than 30 a minute from one visitor, shared with the return page (`os/53`) | `{"error": {"code": "rate_limited", "message": "Too many attempts. Wait a minute, then try again.", "details": {"retryAfterSeconds": 60}}}` |
| 413 | a body over 16 KB | **not captured**: the shared body limit, code `payload_too_large` |

* A link works for **90 days** from the email it came in. Every email carries a new link and older ones keep working
  until their own expiry. Show the 404 as "This link is no longer valid. Use the link in your latest order email."
* An unpublished, lapsed or **suspended** shop still answers (`os/51`): the buyer has paid. The renderer decides what
  it shows around it.
* Render item names as **text**: the shop typed them.

### The emails (for reference; the API sends them)

One per order and stage: `Order received` to the buyer and `New paid order` to the oldest active tenant admin when
paid, then one to the buyer for each move. Nothing is sent until `SITE_ORDER_EMAILS_ENABLED` is on. Sender name
`<shop> via Luran`, no Reply-To, `[TEST] ` before the subject of a test order. They never contain anything the buyer
typed, a delivery zone name or a discount code. A shop or item name that carries a link, an address or a phone
number has it removed. It reads `Shop` or `Item` instead when it still holds nine or more digits, or names a bank,
payment service, government body or well-known app anywhere in it (`Kuda Kitchen`, `Order on WhatsApp` and
`DSTV subscription` included), or names Luran; an ordinary-word brand counts beside a word like "billing"
(`Apple Billing`; `Apple Juice` is fine), and any name with a Greek, Cyrillic or unusual Latin letter (`ø`, `ł`,
`ɛ`; Yoruba, Igbo and Hausa letters are fine). So an email's names can differ from the order's: tell the owner if their
shop name is one of these. A failed send is retried after 1 and 10 minutes, then 1, 3, 8 and 24 hours, then once
more before the 72nd hour, and then given up. The owner's plain text and the buyer's cancellation, as handed to the (faked) SMTP call
(`os/60`):
```text
New paid order

A customer paid for an order on Mama Nkechi Kitchen.
Reference: lo-00000000000000000000000000000002

2 x Jollof rice (family pack): NGN 5,000.00
Delivery: NGN 2,500.00
Total: NGN 7,500.00

Open your orders: https://dashboard.example.test/dashboard/orders

Sent by Luran for Mama Nkechi Kitchen.
```
```text
Your order was cancelled

Mama Nkechi Kitchen has cancelled your order.
Reference: lo-00000000000000000000000000000003

2 x Jollof rice (family pack): NGN 5,000.00
Delivery: NGN 2,500.00
Total: NGN 7,500.00

See your order: https://mama-nkechi-kitchen--secure.sites.example.test/_luran/order?t=PLACEHOLDER-TRACKING-TOKEN-7

This email does not refund you. The shop handles refunds.

Sent by Luran for Mama Nkechi Kitchen.
```


## 7. Paystack webhook (`POST /api/v1/public/site-checkout/webhook`), optional

Paystack calls it (not the renderer or the dashboard): FE work is only to show `webhook_url` (section 3). Behaviour, for support: HMAC-SHA512 signature of the raw body with the tenant's secret in `x-paystack-signature`; a good `charge.success` makes the server run its own verify; **the event never marks anything paid by itself**. Answers (captures `40`, `41`, `42`): `200 {"status": "ok"}`, `200 {"status": "ignored"}` for everything else: other events, junk, an unknown reference **and a bad signature** (identical answers on purpose, so the URL cannot be used to find out which references exist, and a Paystack account shared with other products does not see this URL fail). Capture `41`. Real Paystack event bodies are **contract draft, real captures pending** (the capture uses the documented shape).

## 7a. Dashboard: checkout on the shop's own domain (`records.secure`)

The domain object is unchanged in shape (`docs/fe-integration-guide-site-domains.md` section 2); `records.secure` now matters, because checkout opens on `secure.<domain>` when it is ready. When added (`30`):
```json
{
  "type": "CNAME",
  "name": "secure.example-glow-salon.com",
  "value": "cname.sites.example.test",
  "status": "not_checked"
}
```

| Step | `records.secure.status` | `checkout_url` given to carts | In the certificate list | Capture |
|---|---|---|---|---|
| domain active, no `secure.` record | `missing` | platform secure host | no | `31`, `32`, `33` |
| record published, certificate not yet served | `ok` | platform secure host | **yes** | `34`, `35`, `36` |
| certificate served | `ok` (reading looks the same) | `https://secure.<domain>/_luran/checkout` | yes | `38`, `39` |
| a DNS outage during a check | stays `ok` | unchanged (from the code) | unchanged (from the code) | `50` |
| owner deleted the record, first check that misses it | stays `ok` | unchanged: `https://secure.<domain>/_luran/checkout` | yes | `51`, `52`, `53` |
| a second miss at least 5 minutes later | `missing` | platform secure host again | no | `51a`, `52a`, `53a` |

The certificate list (`GET /api/v1/internal/site-domains/certificates`, called by the server's certificate script, never by the FE) now carries the `secure.` names (`36`):
```json
{"hostnames": ["secure.example-glow-salon.com", "www.example-glow-salon.com"]}
```

* **A deleted record is not shown at once.** For a serving `secure.` name one "no record" answer is not believed: pressing **Check now** again straight away still reads `ok` (`51`); it turns `missing` on a look at least 5 minutes after the first miss (`51a`). The sweep does that look by itself. In the capture the 5 minutes were not waited: the stored time of the first miss was moved back in the local database.
* **Checkout works without the record.** Never show a missing `secure` record as a broken domain or a broken shop.
* **The reading has no field for the `secure.` certificate**, so the dashboard cannot say "checkout is now on your domain". Say "after the record is found, checkout moves to secure.<domain> once its certificate is ready".
* After the owner adds the record, tell them to press **Check now**: an active domain without it is otherwise looked at once a day. While the record is there without a certificate it is rechecked every 5 minutes, and once serving every hour (timers from the code, **not captured**).
* Two different shops can hold `example-shop.com` and `www.example-shop.com`. The `secure.` name then belongs to the **bare** domain's shop. The `www.` shop's reading still says `records.secure.status = "ok"` (`56`) but its carts keep the platform secure host (`57`); nothing in the reading explains why.

Refused as a domain, status 422 (`54` for `shop--secure.example-mybiz.com`, `55` for `secure.example-glow-salon.com`):
```json
{"code": "domain_secure_reserved", "message": "Add your main address (for example www.yourbusiness.com). The secure. address is set up with it."}
```

## 7b. Site addresses that are now refused

`secure`, anything starting `secure-` and anything ending `-secure` cannot be chosen as a site address (it would read as another shop's checkout host). Sites that already have such an address keep it. The slug check answers `unavailable`, never "reserved" (`40`, `41`, `42`):
```text
{"data": {"slug": "secure", "available": false, "reason": "unavailable", "suggestions": ["securesite", "securesite-2", "securesite-3"]}}
{"data": {"slug": "mama-nkechi-secure", "available": false, "reason": "unavailable", "suggestions": ["mama-nkechi-secure-site", "mama-nkechi-secure-site-2", "mama-nkechi-secure-site-3"]}}
{"data": {"slug": "secure-mama-nkechi", "available": false, "reason": "unavailable", "suggestions": ["securemama-nkechi", "securemama-nkechi-2", "securemama-nkechi-3"]}}
```
A rename to one is 409 (`43`):
```json
{"code": "slug_taken", "message": "That address is not available.", "suggestions": ["kola-bakes-secure-site", "kola-bakes-secure-site-2", "kola-bakes-secure-site-3"]}
```
A business whose **name** ends that way is not refused: its derived address is changed for it (`44`, a site named "Acme Secure"):
```json
{"data": {"name": "Acme Secure", "slug": "acme-secure-site"}}
```

## 8. Verification table

| Behaviour | Status |
|---|---|
| Settings save/get/delete, masking, mode from prefix, mismatch and format errors, encrypted at rest, secret absent from responses and logs, rate limit, audit | **verified live** (real app, Postgres; Paystack mocked) |
| Paystack accepting or rejecting a key, `GET /balance` shape | **not live**: mocked from Paystack's documented shape; real capture pending |
| Checkout creation: pricing, all refusals, buyer validation, limits, order stored encrypted | **verified live** (real app, Postgres) |
| Paystack `transaction/initialize` answer and the real `authorization_url` | **not live**: mocked; real capture pending |
| Callback URL actually sent (`https://<secure host>/_luran/checkout/return`) | verified in the request the backend sent to the (mock) Paystack; the redirect itself **not live** |
| Return page states `pending`/`paid`/404/`failed`/`mismatch`/`expired`, and `pending` after a key change or removal | **verified live** with Paystack mocked (captures `20` to `22`, `gaps/01` to `08`; expiry by setting the order's age back and calling the poller) |
| Poller (every 2 min, 24 h expiry) | verified by tests that call the poller directly and by a test that the cron is registered; the arq schedule **not run live** |
| Webhook signature, replay, never-trusted | verified live with signatures computed locally; **real Paystack events not live** |
| Orders list, filters, paging, CSV, isolation between tenants | **verified live** (real app, Postgres) |
| Settings 403/429/503, role 403, bad cursor, unknown order, checkout request-level refusals | **verified live** (`site-payments/gaps/10` to `16`, `site-naming-checkout/gaps/05` to `09`) |
| CSV formula guard on leading whitespace, TAB and carriage return (capture `33`, `tests/site_builder/capture_site_payments.py::test_capture_csv_formula_guard`) | **verified live** (real app, Postgres; the buyer values are throwaway placeholders written straight to the order row: checkout already strips control characters and surrounding whitespace from buyer text (`orders.py` `_CONTROL.sub("", value).strip()`), so these shapes cannot arrive through checkout today and the guard is defence in depth) |
| Cart config (`/checkout/config`) and `Idempotency-Key` replays, conflicts, in-progress and invalid keys | **verified live** (real app, Postgres; Paystack mocked; captures `60` to `67`); the `authorization_url` in a replay is the mock's placeholder, **real shape pending** |
| Per-visitor cap, backstop, test keys refused in production, no-echo 422, identical webhook answers, key-change flag | **verified live** (real app, Postgres; captures `08`, `18`, `19`, `41`) |
| Fee pass-through (`requested_amount` on a successful verify) | **not live, and not confirmed from Paystack's docs**: the field is present in Paystack's sample verify responses but its meaning when fees are passed on is inferred; tested with a hand-made fixture. The strict equality path is kept whenever the field is absent. Confirm with a TEST-mode payment |
| A full test-mode payment through Paystack's hosted page | **not done**: planned by the lead (S6a T5) |
| Public host refused for checkout, secure host accepted, config refused on the secure host, `checkout_url` null/platform/own name | **verified live** on the running app (`site-secure-checkout/01` to `11`, `39`, `39b`) |
| `price_changed` (total, currency), `expected_*` validation, replay after a price change | **verified live** (`12` to `16`; Paystack mocked) |
| `secure-host` lookup: published, offline (never published), not a secure host; old host after a rename; another shop's reference | **verified live** (`04` to `06`, `23` to `27`, `39a`). Offline because suspended or lapsed: tests only |
| `records.secure` through add, missing, found, serving, outage, deletion; certificate list; `www.` beside another shop's bare domain | **verified live** with **fake DNS and a fake certificate probe** (`30` to `39`, `50` to `57`, with `51a` to `53a`). The gap before the second miss was made by ageing the stored time, not waited. No real DNS record or certificate was used |
| Refused domains and site addresses | **verified live** (`40` to `44`, `54`, `55`) |
| The 5 minute and 1 hour rechecks, including the sweep doing the second look; the edge `ask` endpoint's answer for a `secure.` name | **not captured**: tests (`test_domains_security.py`, `test_secure_hosts.py`) |
| The renderer's 410 `checkout_moved` and its pages | **not captured here**: renderer tests |
| Buyer to Paystack and back on a secure address, real edge, real certificate | **not done** |
| Shop settings and discount codes: save, edit, list, every refusal in 3a and 3b, `currency_changed`, role, plan and kill switch | **verified live** (`sd/01` to `39`, `138`, `138a`) |
| Currency change: zones hidden, `delivery_unavailable`, fixed code refused, percentage kept, re-save | **verified live** (`sd/130` to `139a`; currency changed through `PATCH /api/v1/offerings/settings`) |
| Quote: totals, bad code and delivery, total 0, ceiling, public host, per-visitor 429 | **verified live** (`sd/40` to `50`) |
| Quote's 300 a minute per site | **not captured**: from config |
| Checkout with delivery and code, every new refusal, idempotent repeats; the amount sent to Paystack | **verified live** with Paystack faked (`sd/60` to `74`) |
| Buyer view, orders and CSV with the new fields | **verified live** (`sd/80` to `92`) |
| Holds, per-visitor minimum of 2, decline, late payment past the limit | **verified live** with Paystack faked (`sd/100` to `120`; one order's age moved back in the database) |
| Per-visitor tenth and maximum of 20; expired and reversed orders holding; `init_failed` and `mismatch` holding nothing; two buyers racing for the last use | **not captured**: tests (`test_site_shop_checkout.py`, `test_site_shop_concurrency.py`) |
| Renderer's and dashboard's own delivery and discount pages against this API | **not done** |
| Order stages: every move and refusal in 6a except 403; the CSV column; the return page without `buyer_name` | **verified live** (`os/01` to `36`; Paystack mocked) |
| Tracking link: the answers and refusals in 6b except 413; a suspended shop | **verified live** (`os/13`, `24`, `40` to `53`; the link was taken from the email handed to a faked SMTP call; the expiry was moved back in the database) |
| Order emails really delivered, their HTML in mail clients, SMTP click tracking | **not done**: SMTP faked (`os/60`) |
| Renderer's tracking page and dashboard's stage buttons against this API | **not done** |
