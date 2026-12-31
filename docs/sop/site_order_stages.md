# Site shop: order stages, order emails and the tracking link (API, 2026-12-31)

**What shipped:** the owner moves a paid order through `received` → `packed` → `shipped` → `delivered` (or
`cancelled`); the buyer and the owner get email; the buyer's email carries a private tracking link. Branch
`feature/site-order-stages`. Migration `sb35_site_order_stages`. **No PR yet; not deployed.** The renderer's tracking
page and the dashboard's buttons are separate work against the same contract.

**Commits:** `d219c612` (stages), `c5784b06` (tracking link), `93ab73c1` (emails), `a7f68eee` (return page drops
`buyer_name`), `1129fe60` (review fixes to what an email may carry).

**FE guide:** `docs/fe-integration-guide-site-payments.md` (5, 6a, 6b). Captures:
`docs/fe-integration-captures/site-order-stages/`, written by `scripts/capture_site_order_stages.py`.

**Why:** after paying, a buyer heard nothing, and the owner had nowhere to record where an order was.

## How it works

| Step | What happens |
|---|---|
| Paid | The paid step (`orders.verify_order`) sets `stage = received` in the same assignment as `status`, and adds two queue rows (`paid_buyer`, `paid_owner`). No new lock, no network, no Redis. |
| Owner moves | `POST /api/v1/site-orders/{id}/stage`, under the order's row lock. Forward only, `cancelled` until `delivered`, same stage is a no-op. One buyer email is queued per move. Audit `site_order_stage_changed`. |
| Send | `app/workers/site_order_emails.py`, a cron each minute on the **main** worker. |
| Link | The sender mints a token per buyer email, stores its SHA-256 with a 90 day expiry, commits, then speaks SMTP. |
| Track | `POST /api/v1/public/sites/{secure host}/orders/track` `{token}`: order state and items, no buyer field. |

## Sending rules

| Rule | Value |
|---|---|
| Switch | `SITE_ORDER_EMAILS_ENABLED`, default **false**: rows queue, nothing is sent |
| Claim | one row at a time, `FOR UPDATE SKIP LOCKED`, buyers before owners, at most 50 a run |
| Run budget | no new send is started 45 s into a run, so a hanging mail server cannot keep filling the main worker's 5 job slots (chat messages use them) |
| Per site | `SITE_ORDER_EMAILS_PER_SITE_PER_DAY` = 200 claimed in any 24 h, counted under an advisory lock on the site; past it all the site's queued rows move on 1 h |
| Failure | retry after 1 min, then 10 min; the third ends as `failed` |
| Crash | a `sending` row older than 10 min is taken again (may send twice, better than never) |
| Age | queued more than 72 h → `skipped` |
| Skipped | site suspended; tenant not active; no buyer email (buyer row) or no active admin (owner row); `packed`/`shipped`/`delivered` on a cancelled order. Unpublished and lapsed shops **do** send |
| Unreadable row | logged, left queued, the run carries on |

## What an email may carry

Luran's mail server sends it, and anyone can type a stranger's address at checkout, so it must be useless to a
scammer. A shop controls only its name and item names. Both lose control and invisible characters, any word with a
link or address in it, and any run of 7+ digits however it is spaced; a name that poses as a brand (as typed or as
shown) becomes `Shop` / `Item`. Nothing the buyer typed, no zone name, no discount code. No Reply-To.

Known false positives, accepted: a price or code of 7+ digits inside a name (`Sofa 1,500,000`) is removed; a
size list such as `40, 41, 42, 43` is too.

## Tracking link

* 32 random bytes; only the SHA-256 is stored. One answer (404 `order_not_found`) for malformed, unknown, expired and
  another shop's.
* The token travels to the API in the body. The edge must not log it: `error_log ... crit` on `location = /_luran/order`
  (renderer work), and **click tracking must be off at the SMTP provider**.
* Because the order reference is now printed in forwardable emails, `GET checkout/return` no longer returns
  `buyer_name`. The renderer discarded it already.

## What's involved

| Area | Files |
|---|---|
| Migration | `alembic/versions/sb35_site_order_stages.py`: `site_orders.stage`, `stage_updated_at`; tables `site_order_emails`, `site_order_links`; backfills paid orders to `received` |
| Model, schema | `app/db/models/site_commerce.py`, `app/schemas/site_commerce.py` |
| Logic | `app/site_builder/orders.py`, `order_emails.py`, `order_links.py` |
| Endpoints | `app/api/v1/endpoints/site_orders.py`, `site_checkout.py` |
| Worker | `app/workers/site_order_emails.py`, `document_processor.py` (cron) |
| Template | `app/templates/emails/site_order.html` |
| Config | `SITE_ORDER_EMAILS_ENABLED`, `SITE_ORDER_EMAILS_PER_SITE_PER_DAY`, `SITE_ORDER_LINK_DAYS` |
| Purge | `app/services/account_purge_service.py` deletes both new tables |
| Tests | `tests/site_builder/test_site_order_{stages,links,emails}.py`, `tests/migrations/test_sb35_site_order_stages.py`, updates to purge, sb34, verification |

## Verification

* The test files above plus `test_site_orders.py`, on a scratch Postgres 17 and Redis (the full suite runs in CI).
* Migration: upgrade, downgrade, upgrade, one head (scratch database, and `test_sb35_site_order_stages.py`).
* Captures from the running app (Paystack and SMTP faked). **Not done:** a real email through the SMTP provider, the
  renderer's page, the dashboard's buttons.

## Deploy and roll back

1. API: run the migration, restart the API **and the main worker**, flag off.
2. Renderer by hand (`deploy_renderer_staging.sh`, by digest), copy the nginx locations file, reload nginx.
3. Turn off click tracking at the SMTP provider.
4. Small follow-up PR: add `SITE_ORDER_EMAILS_ENABLED=true` to `.env.staging.enc`. Rows younger than 72 h go out.
5. Dashboard.

**Roll back:** flag off first, then the images. The columns and tables can stay. A downgrade drops stages, the queue
and the links (every emailed link stops working).

## Notes

* A queue row's foreign key takes `FOR KEY SHARE` on the tenant row. It can only wait behind the one
  `FOR UPDATE` on tenants (`subscription_service.py`), which locks no order, so no deadlock.

## Follow-ups

* Open questions for the owner: may buyers reply to these emails (today no Reply-To); is 90 days right for a link; the
  "new paid order" email goes to the oldest active admin only, counts in the 200, and has no off switch.
* A suspended shop's tracking links still answer (like its return page). Decide in the renderer whether to show them.
* Sent queue rows and expired links are never deleted.
