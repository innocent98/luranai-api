# Site shop: product options and stock (API, 2027-01-02)

**What shipped:** a catalogue item can have up to two options (for example size and colour), each
combination with its own price, stock count and photo. A website buyer buys one combination. Stock goes
down only when an order is paid, and an order that paid for more than there was is flagged for the owner.
Branch `feature/site-product-options`, stacked on `feature/site-buyer-sign-in`. Migration
`sb37_site_offering_options`. **No PR yet; not deployed.** Slice E task E2 of
`docs/superpowers/plans/2026-12-31-site-shop.md` (on the design branch). The renderer (E1), the dashboard
editor (E3) and chat and WhatsApp (E4) are separate work.

**FE guide:** `docs/fe-integration-guide-site-product-options.md`. Captures:
`docs/fe-integration-captures/site-product-options/`, written by
`tests/site_builder/capture_site_product_options.py`.

**Why:** a shop selling clothes or sizes had to make one item per size, with no count of what was left.

## The rule that makes it safe

A **buyable id** is an item's id (no options) or a combination's id (with options). The cart keeps its
`offering_id` field; the API works out which it is.

| Sent as `offering_id` | Result |
|---|---|
| Item without options | as before |
| Combination id | priced and stocked from the combination; order line keeps the item id in `offering_id`, adds `variant_id`, name `Shirt (L, Red)` |
| Id of an item that has options | 422 `not_purchasable`, "Shirt comes in more than one option. Remove it from your cart, choose one in the shop, and try again." Checked on the options themselves, not only on the `from` price mode |
| Removed combination, hidden or archived item, catalogue off, another tenant's id | 422 `unknown_offering`, one body for all |

**A combination keeps its identity by `id`** in `PUT /offerings/{id}/options` (scoped to that item and
tenant; 422 `variant_not_found` or `duplicate` at `variants.N.id`), and without one by its values. Before,
renaming a value or adding an option made a new row with no count, which meant unlimited stock. So on an
item that already has options a new row must send `stock` (422 `stock_required`). Values differing only in
case are stored as first spelled. Rows can trade values: the deleted go and the renamed step aside before
the final values are written (the unique constraint is checked row by row).

The item's `price` is set by the server to the lowest combination price and `price_mode` to `from`.
PATCHing either on such an item is 409 `offering_has_options`.

## Stock

* `stock` null = not counted. A cart is refused (422 `out_of_stock`, "<line name> does not have enough in
  stock.") when it asks for more than the count, counting every line of the same combination. The count
  itself is never sent to a buyer.
* Nothing is held while a buyer pays. The count drops in the one transition to paid
  (`orders.verify_order` calling `option_stock.take`), under row locks taken in id order, and stops at 0.
  A short line sets `site_orders.oversold`; the payment is kept. The owner's order views and CSV show it and
  the "paid order" email says so.
* A mismatch or failed payment takes nothing. A line whose combination was removed between checkout and
  payment takes nothing and also sets `oversold`; the owner's email says "no longer listed". Cancelling an
  order does not restock.

## Locks

| Path | Order |
|---|---|
| Owner: save options, PATCH to active | settings row, item row, then the item's combinations in id order |
| Owner: delete item or photo | item row, then the item's combinations in id order |
| Paid step | order row, the order's combinations in id order, discount code row |
| Account purge | site orders, then combinations, photos, items, then discount codes |

The paid step must write the order row only once per transaction: a second write re-checks the key to
`sites` and can deadlock with a site delete. `option_stock.take` therefore runs with autoflush off.

An owner's save that does not send `stock` never puts back what a payment just took. One that sends `stock`
overwrites the count, so the dashboard should send only stock the owner changed.

## Public catalogue data

The renderer sends `X-Renderer-Features: options`; only by-host and the version preview serve `bound`, and
both read it (`Vary` includes it). So the API and the renderer can deploy in either order.

Shop slice F added a second feature to the same header (comma separated): `gallery` adds `images` (every
photo, cover first, at most 20) to each item; without it nothing changes (`app/site_builder/bound.py`
`_galleries`, `tests/site_builder/test_site_options.py`).

| | With the header | Without |
|---|---|---|
| Item with options | `price` (lowest), `priceFrom: true`, `options` | `price: null` (no cart button) |
| Other item priced "from" | `price`, `priceFrom: true` | as before |
| Every combination sold out | `available: false` | `available: false` |

The site builder's AI brief uses the "without" shape, so it is never told the lowest price as the price.
Option names and values are part of the brand check (a hit withholds the item and refuses its ids).

## What is involved

| Area | Files |
|---|---|
| Data | `app/db/models/offering.py` (`OfferingVariant`, `Offering.option_names`), `app/db/models/site_commerce.py` (`oversold`), `alembic/versions/sb37_site_offering_options.py` |
| Owner API | `app/services/offering_options.py`, `app/api/v1/endpoints/offerings.py`, `app/schemas/offering.py`, `app/services/offering_service.py`, `offering_images.py`, `offering_import.py` |
| Buying | `app/site_builder/orders.py`, `option_stock.py`, `order_emails.py` |
| Public data | `app/site_builder/bound.py`, `public.py`, `app/api/v1/endpoints/site_public.py`, `revalidate.py`, vendored schema from `luran-sites` commit `85dadc9` |
| Also | account purge, content export |

Limits: 60 combinations an item, 1,000 a tenant, option names 30 characters, values 40. Combinations do not
count towards the plan's item limit. An import keeps the price of an item with options and notes the row.

## Verification

Tests: `tests/offerings/test_options.py`, `tests/site_builder/test_site_options.py`,
`tests/site_builder/test_site_options_concurrency.py` (real connections and row locks: two payments for the
last one, opposite line orders, double verify, an owner's save racing a payment or a delete of the item),
`tests/migrations/test_sb37_site_offering_options.py`. The row lock and the autoflush guard were each
removed once to see the matching test fail. Deleting an item deadlocked against an options save until it
took the item row first, and the account purge deadlocked against a payment while it removed the catalogue
before the orders; a test reproduced each. The full suite is CI's.

Not verified: a real Paystack charge (mocked), a real photo upload, the renderer against a running API, and
the dashboard.

## Operate / roll back

* Deploy the API **and** its workers on the new image together: an old worker confirming a variant order
  would not take the stock, and an old API container would still let PATCH change an option item's price.
* `alembic upgrade head` is additive. `downgrade -1` drops the table, `option_names` and `oversold`; items
  that had options are left priced "from" their old lowest price.

## Follow-ups

* E4: chat, WhatsApp and the price guard do not know combinations yet; they say "from X".
* The AI brief still passes a plain price for a "from" item without options (older than this change).
* The order-email name filter drops a run that looks like a phone number, so a label made of two numeric
  ranges (`40-45, 46-50`) loses them in the email.
