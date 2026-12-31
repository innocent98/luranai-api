# Site Builder: payments on generated sites (tenants' own Paystack keys)

**What shipped (stream S6a, backend):** a tenant can save their own Paystack keys, and a buyer on their published site can pay for a cart of the tenant's offerings through Paystack. The money goes straight to the tenant's Paystack account; Luran never holds funds and disputes and chargebacks are the tenant's. Branch `feature/site-payments-backend` (PR to `develop`, link added when opened). Migration `sb28_site_commerce`. The renderer's `<luran-checkout>` part and the dashboard (Settings > Payments, Orders view) are S6b, built against `docs/fe-integration-guide-site-payments.md`.

**Why:** the chat-first builder (design `2026-12-20-site-builder-chat-first-design.md`, section 5.6) lets a business sell from its generated site. Decision by the owner, 2026-12-20: the tenant's OWN Paystack keys, so Luran carries no money-handling or dispute liability. Launch store scope: cart of offerings by quantity, buyer name, phone, email and a free-text address and note, one currency per cart, no variants, no stock decrement.

## How it works

| Step | What happens |
|---|---|
| Save keys | `PUT /site-payments` with the public and secret key. Shape check (`pk_`/`sk_` + `test`/`live`), both keys must be the same mode, then one **read-only** Paystack call (`GET /balance`) with the secret. Only then is the pair stored (secret `EncryptedString`). The mode comes from the key prefix, never from the client. |
| Checkout | **2026-12-31: only on a site's secure host, see `site_secure_checkout.md`.** `POST /public/sites/{host}/checkout` (renderer key). The tenant comes from the host. The **server prices the cart from the catalogue** (whole units x 100, integers). Order row `pending` is committed first, then Paystack `transaction/initialize` runs with the tenant's secret; the buyer gets the Paystack `authorization_url`. |
| Paid | **Only** `orders.verify_order`: asks Paystack `transaction/verify/:reference` with the tenant's secret and sets `paid` only when status is `success` AND amount AND currency equal the stored order. Three callers, none trusted alone: the buyer's return page, the arq poller, the (optional) webhook. |
| Poller | `poll_site_orders` (arq cron, every 2 minutes, `app/workers/site_builder.py`): re-verifies `pending` orders that are due (`next_check_at`: after each look 1, 2, 5, 15, 30 minutes, then hourly), 50 per run and at most 10 per tenant per run, one order per tenant before a second from any (a noisy shop cannot starve the others). An order past 24 h gets a last look, then `expired` **unless its last look failed** (an outage must not expire a sale). Orders flagged `key_changed` / `keys_removed` are left alone; the poller only re-checks `pending`. |
| Owner | `GET /site-orders` (filters, cursor paging), `GET /site-orders/export.csv` (every text cell goes through `collections._csv_cell`: a cell that starts with `= + - @`, a TAB or a CR, or one of `= + - @` after leading whitespace such as ` =1+1`, gets a leading `'`; plain `+234...` phones and plain negative numbers are exported as typed, see `site-builder-csv-phone-numbers.md`), `GET /site-orders/{id}`. Paid and mismatch events write an audit-log notice for the owner (the same notice channel forms use: forms have no e-mail/WhatsApp notification yet). |

## Money-path invariants (each has a test; the Opus review starts here)

| Invariant | Where | Tests |
|---|---|---|
| Prices come only from the catalogue; browser-sent `price`/`amount`/`total` are never read | `orders.price_cart`, `parse_cart` | `test_a_price_sent_by_the_browser_is_ignored` |
| qty 1..50 integer only (0, -1, 51, 10**9, 1.5, "2", true refused); the same offering twice cannot exceed 50; at most 40 lines; empty cart refused | `orders.parse_cart` | `test_a_bad_quantity_is_refused[...]`, `test_forty_lines...` |
| Another tenant's, unknown, archived, deleted, hidden or brand-impersonating offering is refused with ONE indistinguishable body | `price_cart` | `test_an_offering_of_another_tenant...`, `..._archived_...`, `..._deleted_...` |
| Unavailable (`out_of_stock`, `on_request`) and not firmly priced (`from`, `on_request`) offerings are refused | `price_cart` | `test_an_unavailable_offering...`, `test_an_offering_without_a_firm_price...` |
| One currency per cart (also if a browser names another one); only NGN/GHS/ZAR/KES/USD (all 100-unit minor) | `price_cart` | `test_mixed_currencies_are_refused` and 3 more |
| `paid` needs `success` AND equal amount AND equal currency; amount must be an `int` in Paystack's answer (a float or string is unusable) | `orders.verify_order`, `payments.verify_transaction` | `test_a_matching_successful_charge...`, `..._different_amount...[5]`, `..._not_an_integer...[5]` |
| Idempotent: second verify is a no-op, `paid_at` set once, owner told once, also under a race between two verifies | `verify_order` (re-read under `SELECT ... FOR UPDATE`) | `test_verifying_twice...`, `test_two_verifies_racing_still_pay_once` |
| Mismatch is terminal and tells the owner; a later "correct" answer does not rescue it | `verify_order` | `test_a_mismatch_stays_a_mismatch` |
| A verify error (network, 5xx, 401, 404, junk body, wrong reference) leaves the order as it was | `verify_order` | `test_an_unusable_answer_leaves_the_order_pending[7]` and 3 more |
| A late payment is not lost: `failed` and `expired` orders flip to `paid` on a later successful verify | `verify_order` | `test_an_order_paid_late...`, `test_an_expired_order_that_is_paid_afterwards...` |
| Webhook: HMAC-SHA512 of the raw body with the tenant's secret; a valid event only triggers `verify_order`; a signed event that lies about amount or status changes nothing | `payments.signature_valid`, `site_checkout.paystack_webhook` | `test_the_webhook_is_never_trusted_for_paid_by_itself` and 8 more |
| A reference of another host is a 404 and Paystack is not even called | `site_checkout.checkout_return` | `test_a_reference_of_another_host_is_a_404` |
| The secret never appears in a response, a log line (loguru and stdlib) or an exception; the buyer's data never reaches a log, an audit notice or Paystack (except the e-mail, which Paystack needs) | `payments._request`, everywhere | `test_the_secret_never_appears_in_any_response_or_log_line`, `test_nothing_secret_or_personal_reaches...` |

Mutation check done by hand before the PR: removing the amount comparison, the availability check, the signature check and the host check each made at least one test fail.

## Decisions and alternatives

| Decision | Why / rejected alternative |
|---|---|
| Paid only via a server-side verify; the webhook is optional and never trusted | The tenant must not need any Paystack setup for payments to work (verify-on-return plus polling work out of the box). Rejected: trusting `charge.success` bodies (a forged or replayed event would mark orders paid). |
| Order committed before the Paystack initialise call | A crash between the two cannot lose a payment: the poller still sees the order. A failed initialise marks the order `failed` (`init_failed` / `key_rejected`). |
| Webhook has no tenant in its URL; the tenant is found through the order the reference names, then the signature is checked with that tenant's secret | One URL for all tenants (Paystack allows one URL per account, which is the tenant's). Unknown reference answers `200 ignored` (so Paystack stops retrying and the endpoint is no oracle); a known reference with a bad signature now gets the same `200 ignored` (review item: identical answers, so the endpoint is no oracle, and a Paystack account shared with other products does not see its other events fail and retry). |
| Buyer email required unless `SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN` is set | Paystack requires an email for initialise. Inventing a fake address would bounce receipts; the owner (platform) decides whether to run a catch-all domain. Default: email required. |
| Saving keys is gated by `site_publish` (Lite and above), checked on PUT only | The builder-wide entitlement a payment-taking site needs (it must be publishable). Reading and deleting keys is never gated, so a lapsed plan cannot trap keys. |
| Unpaid-order caps are per visitor (1 h window, `visitor_hash` = keyed hash of the address) with a high shop-wide backstop that only refuses visitors already over a lower cap; counted in the database under an advisory lock on (site, visitor) | Two security reviews: a plain shop-wide cap lets one abuser lock every buyer out; Redis limiters fail open, so the bound must live in the database; count-then-insert must not race. Rejected: a pure per-IP cap (no backstop against many addresses) and a shop-wide close. Junk is also cheap for the tenant's Paystack account: backoff polling and a per-tenant quota. |
| Fee pass-through: when Paystack reports `requested_amount` it must equal the stored price and `amount` (charged) must be at least the price; without the field the charge must equal the price | The merchant can pass Paystack's fee on to the customer, so `amount` can exceed the price. **Not confirmed from Paystack's current docs** (their pages refused automated fetches; search results show the field in sample verify responses without defining it): the meaning is inferred. Anything that does not fit is a `mismatch` the owner sees, never a silent `paid`. To be confirmed with a TEST-mode payment. |
| Test keys are refused at checkout when `ENVIRONMENT=production` (409 `payments_test_mode`); staging stays testable; the order records `mode` and notices say `[TEST]` | A published production site with test keys would hand real buyers a checkout that takes no money. |
| Each order stores a fingerprint of the key it was started with (hash of the last four characters and the length, never the key); a different key now on file flags it `key_changed` (`keys_removed` if the keys are gone) and stops polling | Paystack answers "not found" for another account's transaction, which would silently expire a real sale. |
| `GET /public/sites/{host}/checkout/config` returns `{enabled, currency, mode_ok}` (cacheable 60 s, renderer key, 404 like the checkout) | The renderer hides the cart when a shop cannot take payments. `enabled` = keys saved AND not (test keys in production) AND a currency checkout can charge. It deliberately keeps the renderer key (like every `/public/sites` route) instead of being open to browsers, and `mode_ok` equals `enabled`: a separate flag would reveal that a shop has test keys in production. |
| Optional `Idempotency-Key` on checkout: same key, same visitor, same site within 24 h returns the same order and link | A double click made two orders. Stores a sha256 of the key (never the key) and the Paystack `authorization_url` on the order. Scoped to the visitor so another visitor cannot read a payment link; a different cart under the same key is refused; an order still starting answers 409 `checkout_in_progress`; a failed first attempt is not remembered. Serialised with the same advisory lock as the caps. Rejected: a unique constraint (24 h expiry and failed retries need a window) and returning the first request's response while it is in flight (the order is committed before Paystack is called, by design). |
| The payments settings route answers a malformed body with a fixed 422 (`invalid_request`) | FastAPI's default 422 repeats the rejected value; here that could be a secret key. |
| PUT is rate limited per tenant (10 per hour) and audited | Review finding: an unrestricted PUT is a key-validity oracle for stolen Paystack keys. |
| Offering price unit | The catalogue stores whole currency units (naira). Minor units = price x 100. Only currencies with a 100-unit minor unit are allowed. |
| Return page re-verifies at most every 5 s per order | The page must not be a way to hammer the tenant's Paystack account; a settled order is never re-asked. |
| `failed` is not final | Paystack lets a buyer retry on the same page, so a later success still wins; only `paid` and `mismatch` are final. The poller only follows `pending`; `failed`/`expired` orders are re-checked when the buyer returns or the webhook fires. |

## What's involved

| File | Change |
|---|---|
| `app/db/models/site_commerce.py` | `SitePaymentSettings`, `SiteOrder`, `OrderStatus`, `PaymentMode` |
| `alembic/versions/sb28_site_commerce.py` | two new tables (revises `sb26_site_bundles`) |
| `app/site_builder/payments.py` | Paystack calls (`check_keys`, `initialize_transaction`, `verify_transaction`), key parsing and masking, signature check |
| `app/site_builder/orders.py` | cart parsing and pricing, `create_checkout`, `verify_order`, `verify_for_buyer`, `poll_pending`, owner list and CSV |
| `app/api/v1/endpoints/site_payments.py`, `site_orders.py`, `site_checkout.py`, `app/api/v1/api.py` | `/site-payments`, `/site-orders`, `/public/sites/{host}/checkout`, `/public/sites/{host}/checkout/return`, `/public/site-checkout/webhook` |
| `app/workers/site_builder.py` | `poll_site_orders` cron |
| `app/core/config.py`, `app/utils/http_rate_limiter.py` | `SITE_CHECKOUT_*`, `SITE_PAYMENT_KEYS_PER_HOUR`, five limiters |
| `app/services/account_purge_service.py` | account deletion removes orders and keys |
| `tests/site_builder/test_site_payment_settings.py`, `test_site_checkout.py`, `test_site_order_verification.py`, `test_site_orders.py`, `commerce_helpers.py` | 257 tests, Paystack mocked at the HTTP layer (`payments.TRANSPORT`) |
| `tests/site_builder/capture_site_payments.py` | writes `docs/fe-integration-captures/site-payments/*.json` (not collected by CI) |

## Verification

Run locally only: `ruff check app/`, `black --check app/` (the two lint commands CI runs; CI has no type-check step), the four test files above plus the account-purge completeness test, the `sb28` upgrade from an empty database, downgrade to `sb26`, upgrade again on a scratch Postgres, and a model-vs-migration comparison of both tables (only the `id` index the other site tables also lack differs). CI runs the full suite. **Not verified live:** nothing here has called the real Paystack API (no keys, by rule). The shapes of Paystack's answers (`/balance`, `transaction/initialize`, `transaction/verify`, webhook events) come from Paystack's documentation and the repo's existing billing code, and the mock replays exactly those. A Paystack **test-mode** capture of a full payment is the lead's next step (S6a T5).

## Operate / roll back

* No feature flag of its own: checkout exists only on a published site whose tenant saved keys. `SITE_BUILDER_ENABLED=false` stops saving keys; the public checkout, return page, webhook and poller keep working for live sites (like the rest of the public API).
* Config (all optional): `SITE_CHECKOUT_IP_PER_MINUTE` (6), `SITE_CHECKOUT_SITE_PER_MINUTE` (30), `SITE_CHECKOUT_MAX_PENDING_PER_VISITOR` (10 unpaid orders per visitor per hour), `SITE_CHECKOUT_BACKSTOP_PENDING_PER_HOUR` (300) and `SITE_CHECKOUT_BACKSTOP_VISITOR_CAP` (2), `SITE_CHECKOUT_IDEMPOTENCY_HOURS` (24), `SITE_CHECKOUT_RETURN_IP_PER_MINUTE` (30), `SITE_CHECKOUT_RETURN_MIN_INTERVAL_S` (5), `SITE_CHECKOUT_WEBHOOK_IP_PER_MINUTE` (120), `SITE_CHECKOUT_CALLBACK_TEMPLATE` (`https://{host}/_luran/checkout/return`), `SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN` (empty: email required), `SITE_CHECKOUT_PENDING_TTL_HOURS` (24), `SITE_PAYMENT_KEYS_PER_HOUR` (10). The Site Builder worker must run for the poller.
* Webhook URL a tenant pastes into Paystack: `<SERVER_HOST>/api/v1/public/site-checkout/webhook` (returned by `GET /site-payments` as `webhook_url`).
* Roll back: revert the PR; `alembic downgrade sb26_site_bundles` drops both tables (**deletes every order and the stored keys**; export orders first). Existing paid orders stay paid on Paystack's side whatever happens here.
* Stuck order: `pending` for a day and `expired` means Paystack never confirmed it; the owner checks their Paystack dashboard. A late payment on an `expired` or `failed` order is recorded the next time the buyer returns or the webhook fires.

## Follow-ups

* A Paystack test-mode capture of a full payment (lead, S6a T5), then replace the "mocked Paystack" notes in the FE guide.
* Refund and dispute events (`refund.processed`, `charge.dispute.create`) are not handled: the owner sees them in their Paystack dashboard.
* Owner e-mail or WhatsApp notification on a paid order (forms have none either): today a notice in the audit log.
* `Idempotency-Key` on checkout creation (a double click makes two orders; only the paid one matters).
* Stock: `limited` stock is not enforced and nothing is decremented (launch scope).
* An owner notice when orders are flagged `key_changed` / `keys_removed` or a key is rejected at initialise (today the owner sees the flag in the orders list).
* The poller verifies sequentially (50 per run, 10 per tenant); a very busy tenant base may need batching or per-tenant fan-out.
* Owners must re-check `expired` orders in their Paystack dashboard before fulfilling them elsewhere: only `pending` orders are polled.
* **Renderer (S6b):** the checkout return page must send `Referrer-Policy: no-referrer`; the order reference is in its query string and must not leak through the Referer header.
* Confirm the Paystack verify fields (`requested_amount`, `fees`) with a TEST-mode payment; the FE guide marks every shape that is still contract draft.
