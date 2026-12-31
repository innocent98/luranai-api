# Site shop: delivery zones, pickup and discount codes (API, 2026-12-31)

**What shipped:** a shop can charge a delivery fee by zone, offer pickup, and hand out discount codes. Branch `feature/site-shop-delivery` (stacked on `feature/site-secure-checkout`). Migration `sb34_site_shop_delivery`. The renderer and dashboard are separate branches against the same contract. Extends `site-payments.md`.

**Commits:** `0d02c50b` (tables), `49d36137` (owner endpoints), `e0790900` (checkout, quote), `d8b7fc1c`, `28e130bf`, `168b95da` (review fixes), `33717af6` (saves name their currency). No PR yet.

**FE guide:** `docs/fe-integration-guide-site-payments.md` (3a, 3b, 4b, 4c, 5a). Captures: `docs/fe-integration-captures/site-shop-delivery/`, written by `scripts/capture_site_shop_delivery.py`.

**Why:** a checkout could only charge for the items. Sellers need to charge for delivery and run promotions, and the server has to compute every total.

## How it works

| Step | What happens |
|---|---|
| Owner | `GET/PUT /site-payments/shop-settings`, `GET/POST /site-payments/discount-codes`, `PATCH .../{id}` (`active`, `ends_at`, `max_uses` only; no delete). Tenant admin; writing also needs `site_publish` and the builder switched on. `PUT shop-settings` and `POST discount-codes` also need `currency` (see below). Writes are audited. |
| Quote | `POST /public/sites/{host}/checkout/quote` (secure host, renderer key; 30/min per visitor, 300/min per site). Stores nothing, holds nothing, calls nobody. A bad code or delivery choice is left out, not an error. A total over the order ceiling is `order_too_large`, as at checkout. `delivery_unavailable: true` when checkout would answer 409 for that reason. |
| Checkout | `delivery` and `discount_code` added. Total = items - discount + delivery. With a zone chosen the buyer's address is required; email is always required. |
| Paid | `verify_order` counts the code use in the same commit that marks the order paid. |

## Money rules (each has a test)

| Rule | Where | Tests |
|---|---|---|
| Integers only; percent rounds down; fixed is capped at items; delivery is never discounted | `shop.discount_for`, `orders.create_checkout` | `test_the_discount_is_taken_off...`, `test_a_percentage_rounds_down` |
| Another tenant's zone id or code never applies | `shop.find_delivery`, `shop.usable_code` | `test_another_tenants_zone_never_applies`, `test_a_bad_code_refuses_the_checkout[THEIRS]` |
| Uses = `used_count` + holds, read under the code's row lock before the order is stored. A hold is an order made in the last 24 h that could still be paid: pending, expired, or declined/reversed; not `init_failed` / `key_rejected` (no payment link), not mismatch | `shop.usable_code(lock=True)` | `test_a_declined_order_still_holds_its_use`, `test_only_an_order_that_could_still_be_paid...` |
| One visitor holds at most a tenth of the uses left (at least 2, at most 20) orders per code in the window; one more reads as a bad code, in quote and checkout. Scaled because many buyers can share one carrier NAT address | `shop.visitor_hold_limit` | `test_a_visitors_holds_scale_with_the_uses_left`, `test_one_visitor_holds_at_most_two_uses...`, `test_the_visitor_limit_is_checked_again_under_the_lock` |
| Two buyers cannot take the last use | `shop.usable_code` | `test_two_buyers_cannot_both_take_the_last_use`, `test_a_checkout_that_waited_behind_a_payment...` |
| A use is counted once | `orders.verify_order` -> `shop.count_use` | `test_two_verifies_of_one_order_count_one_use`, `test_two_orders_paid_at_once_are_both_counted` |
| Locks: visitor advisory lock, then code (checkout); order, then code (verify, purge). Never code then order | `orders.py` | `test_the_order_is_locked_before_the_code` |
| A replay is answered before anything is priced or counted. A sent `expected_total_minor` or `expected_currency` that is not the earlier order's is `idempotency_key_reused` | `orders._replay` | `test_a_double_click_on_the_last_use...` (and the simultaneous one), `test_the_same_key_with_another_shown_total_is_refused` |

## When the shop changes its currency

Zone fees and codes store the `currency` they were saved in (the catalogue's at that moment). Without it, a 2,000 naira code would become 2,000 dollars off.

| Saved in another currency | What happens | Tests |
|---|---|---|
| Fixed code | A bad code like any other (quote and checkout). Percentage codes are unaffected | `test_a_fixed_code_in_another_currency...`, `test_a_code_that_fits_the_new_currency_works` |
| Delivery zones, pickup on | Zones are not offered, never treated as free; pickup still works | `test_zones_in_another_currency_are_not_offered...` |
| Delivery zones, pickup off | Quote has empty `delivery_options` and `delivery_unavailable: true`; checkout answers 409 `delivery_unavailable`: "This shop's delivery prices need updating. Please contact the shop to order." | `test_a_shop_left_with_no_delivery_choice...` |

**A save must say which currency the owner's form showed.** `PUT shop-settings` and `POST discount-codes` require `currency` (three letters, any case). If it is not the catalogue's, nothing is saved and the answer is 409 `currency_changed`: "Your shop's currency changed. Reload the page and check the amounts." Without it, a stale page (the dashboard caches settings for a minute, or a second tab) stamped old-currency numbers with the new currency. `PATCH` changes no amount and is unchanged. Check: `site_shop._shown_currency`; tests `test_a_stale_page_cannot_stamp_old_fees_with_the_new_currency`, `test_a_stale_page_cannot_make_a_code_in_the_new_currency`.

The owner sees `zones_currency` (null without zones) in `GET shop-settings` and `currency` on each code. Saving the zones again (any `PUT` with zones) stores the current currency, **with the fee numbers as sent**, so the owner must re-price them. A fixed code cannot be re-priced: make a new one.

## Decisions

| Decision | Why |
|---|---|
| A buyer's own earlier unpaid or declined order still holds its use | Strict on purpose: otherwise one code could be spent twice (Paystack's page lets a declined buyer try again, and a later verify turns the order paid). |
| Declined card, then retry from the shop | With free uses left and holds of their own under the limit, a new order gets the discount. With a one-use (or otherwise full) code, or at their limit of unfinished orders, the code reads "not valid or has ended" for 24 h: they can pay on the first Paystack page, pay without the code, or wait. |
| A payment arriving after its hold ended is honoured and counted | The money has been taken at the discounted price; `used_count` may pass `max_uses`. **The use limit is therefore soft**: tell an owner who asks that late payments can go over it. |
| `site_orders.delivery_id` (internal, never returned) | Needed to compare a retry's delivery choice; a zone's name can change. |
| Pickup is stored as `delivery_name = "Pickup"`, fee 0 | The buyer view and export show one field for the choice. |
| `SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN` removed | Email is now required. |

## What's involved

| File | Change |
|---|---|
| `app/site_builder/shop.py` | New: delivery and code rules, owner reads and writes |
| `app/site_builder/orders.py` | Totals, quote, holds, counting, views and CSV |
| `app/api/v1/endpoints/site_shop.py`, `site_checkout.py` | Owner routes; quote route |
| `app/db/models/site_commerce.py`, `alembic/versions/sb34_site_shop_delivery.py` | Two tables, six `site_orders` columns |
| `app/services/account_purge_service.py` | Purges both new tables |
| Config | `SITE_CHECKOUT_QUOTE_IP_PER_MINUTE` (30), `SITE_CHECKOUT_QUOTE_SITE_PER_MINUTE` (300), both optional |

## Verification

The test files `tests/site_builder/test_site_shop_{settings,checkout,concurrency}.py` (the concurrency ones use separate Postgres connections and real row locks), `tests/migrations/test_sb34_site_shop_delivery.py`, and the existing checkout, verification, orders, keys and purge tests. Upgrade, downgrade to `sb33` and upgrade again were run on a scratch database. After the currency fix the three shop files pass (196). Live captures of the running app (Paystack faked) cover the owner routes, quote, checkout, return page, orders, CSV, holds, the late payment past the limit and the currency change. Not yet exercised against Paystack, the renderer or the dashboard.

## Operate / roll back

**Deploy in this order: API (run `alembic upgrade head` before the new code serves), then renderer, then dashboard. Roll back in reverse.** With the dashboard ahead of the renderer, an owner who adds a zone breaks every checkout (the old renderer sends no `delivery`); a new renderer on an old API has no quote and so no Pay button.

`alembic downgrade sb33_site_chat_attachments` drops both tables and the order's discount and delivery columns (**lossy**; the charged `amount_minor` stays).

## Follow-ups

* Somebody with many addresses can still hold a code's uses for 24 h (bounded per address and by the checkout limits).
* The per-visitor hold limit is per address, so buyers behind one shared (carrier NAT) address share it (on a small code it is still 2).
* The dashboard must send `currency` in both bodies and handle 409 `currency_changed`; without it every save is 422.
* `checkout/config` still says `enabled: true` while every checkout answers 409 `delivery_unavailable` (capture `137a`).
* A shop can only ever create 100 codes: there is no delete, and ended or switched-off codes count.
* Changing the currency does not clear the saved fees; an owner who saves the old numbers as they are charges them in the new currency.
