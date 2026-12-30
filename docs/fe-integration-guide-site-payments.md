# FE integration guide: payments on generated sites (tenant's own Paystack keys)

> **Updated 2026-12-25 (Q6):** the buyer-facing **messages** of the checkout refusals were reworded (plain what-happened-and-what-to-do text) and `payment_provider_error` gained `details.reason` (`refused` / `unreachable`). Codes and statuses are unchanged. Where a body below quotes an older message, the current wording and live captures are in `docs/fe-integration-guide-site-naming-checkout.md` section 4.

Backend: branch `feature/site-payments-backend` (PR to `develop`). SOP: `docs/sop/site-payments.md`. Consumers: the renderer's `<luran-checkout>` part and `/_luran/checkout` routes (luran-sites, stream S6b) and the dashboard (Settings > Payments, Orders; S6b).

> **2026-12-30:** states and refusals that were missing are now captured (`docs/fe-integration-captures/site-payments/gaps/`
> and `site-naming-checkout/gaps/`, written by `tests/site_builder/capture_guide_gaps_c_commerce.py`; Paystack still a mock),
> and the buyer messages in the table of section 4 are the current ones (captured in `site-naming-checkout/10` to `21`;
> the older refusal captures in `site-payments/` show the previous wording).

**Evidence level, read this first.** Every body below is copied from `docs/fe-integration-captures/site-payments/` (one file per call), written by `tests/site_builder/capture_site_payments.py` against the real FastAPI app on a scratch Postgres (real routing, auth, validation, encryption, rate limits). **Paystack itself was replaced by an HTTP mock shaped like Paystack's documented answers**, so anything that comes from Paystack (the `authorization_url` host and path, Paystack's error texts, the real webhook event body) is **contract draft, real captures pending** until the lead runs a Paystack TEST-mode payment. Never use live keys to capture. All ids, references, emails, phone numbers and keys are throwaway placeholders; the keys in the captures are not real and are never echoed back by the API.

## 1. What this is

A tenant pays nothing to Luran for taking payments: they paste their OWN Paystack keys in Settings > Payments, and buyers on their published site pay them directly through Paystack's hosted page. Luran prices the cart from the tenant's catalogue, starts the payment, confirms it with Paystack, and shows the owner the order. Luran never holds funds; refunds and disputes happen in the owner's Paystack dashboard.

Buyer journey (renderer): cart in `localStorage["luran-cart"]` -> buyer form -> `POST checkout` -> redirect to `authorization_url` (Paystack) -> Paystack sends the buyer to `https://<site host>/_luran/checkout/return?reference=...` -> that page calls `GET checkout/return` until the order settles.

## 2. Two error shapes, and the auth of each family

| Family | Paths | Auth | Error body |
|---|---|---|---|
| Tenant API (dashboard) | `/api/v1/site-payments`, `/api/v1/site-orders` | tenant admin bearer token (support agents and viewers get 403) | **flat** `{"code": "...", "message": "..."}`, except the role 403, which is `{"detail": "Not enough permissions. Tenant admin access required."}` |
| Public API (renderer server only) | `/api/v1/public/sites/{host}/checkout`, `.../checkout/return` | `X-Renderer-Key` + `X-Luran-Client-Ip` (the visitor's address) | **enveloped** `{"error": {"code": "...", "message": "...", "details": {...}}}` |
| Paystack webhook | `/api/v1/public/site-checkout/webhook` | none (the signature is the credential) | enveloped like the public API |

Traps: the same word (`code`) sits at the top level in one family and under `error` in the other. The browser never calls the public API directly: the renderer's server routes relay it (like forms) and add the two headers. Amounts everywhere are **integers in minor units** (`amount_minor: 2099900` is NGN 20,999.00): divide by 100 only for display, never send or compute a float.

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

`{host}` is the site host the buyer is on (platform subdomain or custom domain); the tenant is derived from it, never from the body. Headers: `X-Renderer-Key`, `X-Luran-Client-Ip` (a valid IP, else 400), `Content-Type: application/json`. Body up to 16 KB.

Request (capture `10`):
```json
{"items": [{"offering_id": "d108743c-37c0-4fd0-a66b-b2cb37e263cf", "qty": 2}, {"offering_id": "5c488bbc-36be-41b2-8df9-bf22d628a723", "qty": 1}],
 "buyer": {"name": "Ada Obi", "phone": "+2348012345678", "email": "ada@example.com", "address": "12 Allen Avenue, Ikeja", "note": "Call at the gate"}}
```
Send **only** `offering_id` and `qty` per line. Prices, totals and amounts in the body are ignored (the server prices from the catalogue); an optional per-line `currency` is only checked against the catalogue and refused if it differs. `qty`: whole number 1 to 50 (the same offering twice counts together); at most 40 lines. Buyer: `name` (required, up to 120), `phone` (required, 7 to 15 digits, `+0-9 ()-.`), `email` (**required** unless the platform configured a fallback mailbox: Paystack needs one for the receipt), `address` and `note` optional (up to 500 each).

Response 201 (capture `10`; `authorization_url` is a Paystack-shaped placeholder from the mock: **real shape pending**):
```json
{"authorization_url": "https://checkout.paystack.com/62627cfc", "reference": "lo-a29b7ef23a5b9269ffce367362627cfc"}
```
Redirect the buyer to `authorization_url` (full page navigation) and remember `reference`. Headers: `Cache-Control: no-store`.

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
| 409 | `payments_test_mode` | "This shop is not taking real payments yet. Please contact the shop to order." Production only: the shop saved Paystack TEST keys but the site is published, so checkout is refused rather than showing buyers a checkout that takes no money. Render no checkout |
| 409 | `payments_not_configured` | "This shop has not connected a payment account yet, so it cannot take payments online. Please contact the shop to order." Render no checkout |
| 404 | `site_not_found` | host unknown, unpublished, suspended or lapsed |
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
* The buyer pays the **shop**, on Paystack's page; say so near the pay button. Show the total the server returns on the return page, not a total computed in the browser: the catalogue can change between add-to-cart and checkout, and the server's price wins.
* Disable the pay button after a click and send an `Idempotency-Key` (section 4a): without one a double click makes two orders.
* Never put buyer data or the reference in a URL you share, log or send to analytics.

## 4a. Renderer: should the page show a cart? (`GET /api/v1/public/sites/{host}/checkout/config`)

Call it when the page is rendered; hide the cart and the "Buy" buttons unless `enabled` is `true`. Same auth (`X-Renderer-Key`) and the same host resolution as the checkout (a host that is not showing to visitors is a 404 `site_not_found`, capture `62`). Answer (captures `60`, `61`), status 200, `Cache-Control: public, max-age=60`:
```json
{"enabled": true, "currency": "NGN", "mode_ok": true}
```
and when the shop cannot take payments (no keys saved, **or** Paystack TEST keys on a production site, **or** a currency checkout cannot charge):
```json
{"enabled": false, "currency": null, "mode_ok": false}
```
* `enabled` is the only field to act on. `currency` is the shop's ISO currency when enabled, else `null`. `mode_ok` always equals `enabled` (it exists so the shape can grow): "no keys" and "test keys in production" look identical on purpose, and nothing about the keys, not even their mode, is ever returned.
* Cached for a minute: after the owner saves keys the cart can take up to 60 seconds to appear. Do not retry in a loop; a 429 `rate_limited` (30 a minute per visitor) means wait.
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

Paystack sends the buyer to `https://<host>/_luran/checkout/return?reference=lo-...&trxref=lo-...`. The renderer page reads `reference` and asks (each call verifies with Paystack server-side, at most once every 5 seconds per order). Same headers as above. A reference of another host, an unknown one and a malformed one are all the same 404 (capture `22`):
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

## 8. Verification table

| Behaviour | Status |
|---|---|
| Settings save/get/delete, masking, mode from prefix, mismatch and format errors, encrypted at rest, secret absent from responses and logs, rate limit, audit | **verified live** (real app, Postgres; Paystack mocked) |
| Paystack accepting or rejecting a key, `GET /balance` shape | **not live**: mocked from Paystack's documented shape; real capture pending |
| Checkout creation: pricing, all refusals, buyer validation, limits, order stored encrypted | **verified live** (real app, Postgres) |
| Paystack `transaction/initialize` answer and the real `authorization_url` | **not live**: mocked; real capture pending |
| Callback URL actually sent (`https://<host>/_luran/checkout/return`) | verified in the request the backend sent to the (mock) Paystack; the redirect itself **not live** |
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
