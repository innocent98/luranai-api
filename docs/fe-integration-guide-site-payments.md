# FE integration guide: payments on generated sites (tenant's own Paystack keys)

> **Updated 2026-12-25 (Q6):** the buyer-facing **messages** of the checkout refusals were reworded (plain what-happened-and-what-to-do text) and `payment_provider_error` gained `details.reason` (`refused` / `unreachable`). Codes and statuses are unchanged. Where a body below quotes an older message, the current wording and live captures are in `docs/fe-integration-guide-site-naming-checkout.md` section 4.

Backend: branch `feature/site-payments-backend` (PR to `develop`). SOP: `docs/sop/site-payments.md`. Consumers: the renderer's `<luran-checkout>` part and `/_luran/checkout` routes (luran-sites, stream S6b) and the dashboard (Settings > Payments, Orders; S6b).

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
| Tenant API (dashboard) | `/api/v1/site-payments`, `/api/v1/site-orders` | tenant admin bearer token (support agents and viewers get 403) | **flat** `{"code": "...", "message": "..."}`, except the role 403, which is `{"detail": "Not enough permissions. Tenant admin access required."}` |
| Public API (renderer server only) | `/api/v1/public/sites/{host}/checkout`, `.../checkout/config`, `.../checkout/return`, `/api/v1/public/sites/secure-host` | `X-Renderer-Key` + `X-Luran-Client-Ip` (the visitor's address) | **enveloped** `{"error": {"code": "...", "message": "...", "details": {...}}}` |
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
Send **only** `offering_id` and `qty` per line. Prices, totals and amounts in the body are ignored (the server prices from the catalogue); an optional per-line `currency` is only checked against the catalogue and refused if it differs. `qty`: whole number 1 to 50 (the same offering twice counts together); at most 40 lines. Buyer: `name` (required, up to 120), `phone` (required, 7 to 15 digits, `+0-9 ()-.`), `email` (**required** unless the platform configured a fallback mailbox: Paystack needs one for the receipt), `address` and `note` optional (up to 500 each).

Response 201 (`site-secure-checkout/10`; `authorization_url` is a Paystack-shaped placeholder from the mock: **real shape pending**):
```json
{"authorization_url": "https://checkout.paystack.com/mock-1", "reference": "lo-00000000000000000000000000000001"}
```
Redirect the buyer to `authorization_url` (full page navigation) and remember `reference`. Headers: `Cache-Control: no-store`.

### The total the buyer was shown (`expected_total_minor`, `expected_currency`)

Both optional, and the renderer should always send them: the integer total in minor units and the three-letter currency **the page showed**. The server never prices from them; it only compares them with its own pricing, and when a **new** order would differ it creates nothing and charges nothing.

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
* The same key with a **different cart** (different items or quantities) is `422 idempotency_key_reused` (capture `65`): start a new key. Buyer fields are not compared.
* `409 checkout_in_progress` with `Retry-After: 2` (capture `67`) means the first request is still talking to Paystack: wait the given seconds and send the same request again with the same key.
* A key whose first attempt failed (502/503, order marked failed) is not remembered: a retry with the same key starts a fresh attempt.
* The key is scoped to the visitor's address as well: another visitor sending the same key gets their own order and can never read yours. A buyer whose address changes between two clicks gets a second order.
* A replay is not counted against the "unpaid orders" cap, but it still counts against the checkout rate limit.
* Without the header nothing changes: two clicks make two orders.

## 5. Renderer: the return page (`GET /api/v1/public/sites/{host}/checkout/return?reference=...`)

Paystack is told to send the buyer back to `https://<the secure host the checkout was made on>/_luran/checkout/return` (read from what the backend sent the mock, `10a` and `39c`; the `?reference=lo-...&trxref=lo-...` Paystack appends is its documented behaviour, **not live**). The API answers this call on either kind of host of the same site; a reference of another site is 404 (`23`). The renderer page reads `reference` and asks (each call verifies with Paystack server-side, at most once every 5 seconds per order). Same headers as above. A reference of another host, an unknown one and a malformed one are all the same 404 (capture `22`):
```json
{"error": {"code": "order_not_found", "message": "No order with that reference."}}
```
Still unpaid (capture `20`) and paid (capture `21`), status 200, `Cache-Control: no-store`:
```json
{"order": {"reference": "lo-a29b7ef23a5b9269ffce367362627cfc", "status": "pending", "currency": "NGN", "amount_minor": 2099900, "items": [{"name": "Jollof rice (family pack)", "qty": 2, "unit_amount_minor": 250000, "line_amount_minor": 500000}, {"name": "Birthday cake", "qty": 1, "unit_amount_minor": 1599900, "line_amount_minor": 1599900}], "buyer_name": "Ada Obi", "created_at": "2026-12-20T22:39:52.775647+00:00", "paid_at": null}}
```
The paid body is identical with `"status": "paid"` and `paid_at` set. Only the buyer's own name is returned (no phone, email, address, note, order id or tenant id).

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

## 6. Dashboard: orders (`/api/v1/site-orders`)

Tenant admin only; every query is scoped to the caller's tenant; another tenant's order or site is a 404. Not gated by plan or the builder switch (an owner can always see and export what customers paid for).

`GET /api/v1/site-orders?site_id=&status=&limit=&cursor=` (capture `30`): newest first; `status` is one of `pending`, `paid`, `failed`, `expired`, `mismatch`; `limit` 1 to 100 (default 25); pass back `next_cursor` for the next page (`null` at the end; a bad cursor is 422 `invalid_cursor`). **Field trap:** the list is `{"data": [...], "next_cursor": ...}` (the cursor sits beside `data`), a single order is `{"data": {...}}`.
```json
{"data": [{"id": "62f10bc8-6a3d-44e3-8ffd-3e5acc93d22a", "site_id": "6efe8106-723d-4276-827a-c5c82a2b8744", "reference": "lo-a29b7ef23a5b9269ffce367362627cfc", "status": "paid", "status_note": null, "mode": "test", "currency": "NGN", "amount_minor": 2099900, "buyer": {"name": "Ada Obi", "phone": "+2348012345678", "email": "ada@example.com", "address": "12 Allen Avenue, Ikeja", "note": "Call at the gate"}, "items": [{"qty": 2, "name": "Jollof rice (family pack)", "offering_id": "cd9cf2c6-66b5-4d91-b4fc-7a4a9274a9a0", "line_amount_minor": 500000, "unit_amount_minor": 250000}], "created_at": "2026-12-20T22:39:52.775647+00:00", "paid_at": "2026-12-20T22:39:53.899105+00:00"}], "next_cursor": null}
```
(One item shown for brevity; the capture has both lines.) `GET /api/v1/site-orders/{id}` (capture `31`) returns the order under `data`. `buyer.email`, `address` and `note` are absent when the buyer left them out (not `null`). `status_note` explains non-paid endings: `amount_mismatch`, `currency_mismatch`, `init_failed`, `key_rejected`, `failed`, `reversed`, `unpaid_after_ttl`; otherwise `null`.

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
* Paid and mismatch orders also write a notice in the owner's audit log (action `site_order_paid` / `site_order_mismatch`); there is no e-mail or WhatsApp alert yet.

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
