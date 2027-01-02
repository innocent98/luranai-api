# Site shop: order stages, order emails and the tracking link (API, 2026-12-31)

**What shipped:** the owner moves a paid order through `received` → `packed` → `shipped` → `delivered` (or
`cancelled`); the buyer and the owner get email; the buyer's email carries a private tracking link. Branch
`feature/site-order-stages`. Migration `sb35_site_order_stages`. **No PR yet; not deployed.** The renderer's tracking
page and the dashboard's buttons are separate work against the same contract.

**Commits:** `d219c612` (stages), `c5784b06` (tracking link), `93ab73c1` (emails), `a7f68eee` (return page drops
`buyer_name`), `1129fe60` (review fixes to what an email may carry), `2e207612` (second review: brands, digits,
retries, run lock, overtaken stages), then the third (joined and look-alike brand names, attempts charged to the
limit, sparse retries, outage rule) and the fourth and fifth (only listed characters are printed).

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
| One run at a time | Redis `SET site-order-emails:run NX EX 300`, released only by its owner; a run that cannot take it exits. Not a session advisory lock: pgbouncer pools per transaction |
| Run budget | no new send is started 45 s into a run, so a hanging mail server holds one of the main worker's 5 job slots (chat messages use them) for a bounded time |
| Outage | five failures in a row **over at least three shops** end the run; one shop's bad addresses stop nobody |
| Per site | `SITE_ORDER_EMAILS_PER_SITE_PER_DAY` = 200 **attempts** in any 24 h (the sum of `attempts` over the rows claimed in that time), counted under an advisory lock on the site; past it all the site's queued rows move on 1 h |
| Failure | retry after 1 and 10 min, then 1, 3, 8, 24 and 48 h, never past hour 71 of the row's life; then `failed` (8 attempts at most) |
| Crash | a `sending` row older than 10 min is taken again (may send twice, better than never) |
| Age | 72 h old: `failed` if it was ever tried, `skipped` if never (flag off, over the limit) |
| Skipped | site suspended; tenant not active; no buyer email (buyer row) or no active admin (owner row); a `packed`/`shipped`/`delivered` mail the order is already past (a later stage, or cancelled). Unpublished and lapsed shops **do** send |
| Unreadable row | logged, left queued, the run carries on |

## What an email may carry

Luran's mail server sends it, and anyone can type a stranger's address at checkout, so it must be useless to a
scammer. A shop controls only its name and item names. Both lose control and invisible characters, any word with a
link or address in it, and any run of 7+ digits however it is spaced; any Unicode numeric character counts as a
digit (`❼`, `七`). A name becomes `Shop` / `Item` when (as typed or as shown):

* it has a letter that could pass for Latin. Kept: plain Latin letters under their accents and tone marks (Yoruba,
  Igbo), Hausa ɓ ɗ ƙ ƴ (read as b d k y by the brand check), and the scripts listed in `_OTHER_SCRIPTS` (Arabic,
  Chinese, Japanese, Korean, Hebrew, Thai, Ethiopic and the large Indic ones). A letter from any other script,
  Greek and Cyrillic among them, is refused. Apart from that, every non-ASCII symbol but ₦ × ° becomes a space, so
  "£uran" or an emoji never reaches a mail. The three kept signs also become spaces where they would read as a
  letter, and one word mixing Latin letters with another listed script is refused;
* nine or more digits are still in it, whatever separates them;
* a distinctive, financial or government brand of `brands.py` appears anywhere in it, or "Central Bank"
  (`brands.named_in`: the publish gate's look-alike normalisation, plus words split at capitals and digits, and
  words like "alerts" split off a glued name). Staff-exempt tenants
  (`SITE_BRAND_EXEMPT_TENANTS`) are let through;
* an ordinary-word brand (Apple, Stripe, Visa, MTN, ...) stands within two words of "billing", "alerts",
  "security", "desk" and the like;
* it names Luran, also spelled across words (no exemption);
* it poses as any other brand (the publish gate's `check_fields`).

Nothing the buyer typed, no zone name, no discount code. No Reply-To.

Known false positives, accepted:

| Name | Result |
|---|---|
| `Sofa 1,500,000`, `Size 40, 41, 42, 43` | the digit run is removed |
| `iPhone 14 128GB 2023` (nine digits) | `Item` |
| `Kuda Kitchen`, `Uba Fabrics`, `Order on WhatsApp`, `DSTV subscription` | `Shop` / `Item` |
| `Global Visa Support`, `Apple Desk Lamp` (an ordinary-word brand beside "support", "desk") | `Shop` / `Item` |
| A Greek or Russian name, `Smørrebrød`, `Łódź`, Twi or Ewe ɛ ɔ ƒ ʋ, `10Ω`, `µg` | `Shop` / `Item` |

A word starting with `oluran` and at least two more letters (the Yoruba names in Olúràn-), or with `allurance`,
is let through although it holds "luran"; `revolut` is not
looked for inside longer words (`Revolution`). The publish gate for a tenant's own site is unchanged.

**A blocklist cannot stop every look-alike.** Spelled-out numbers, brands that are not on the list and tricks nobody
has thought of will get through, and this list is not meant to grow with each one. The real limits are that an email
goes out only for a paid order (production refuses test keys; the money goes to the shop's own Paystack account, so
each one costs at least the fees), the daily cap per shop, and staff takedown (a suspended site sends nothing).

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

* A queue row's foreign key takes `FOR KEY SHARE` on the tenant row, so the paid step can wait behind any
  `FOR UPDATE` on that row. There are several: billing checkout, both billing webhook handlers, enterprise offers, the
  currency override and the trial-to-free landing. None of them locks an order, and none holds the tenant lock across a
  provider call, so the wait is short and cannot deadlock.

## Follow-ups

* Open questions for the owner: may buyers reply to these emails (today no Reply-To); is 90 days right for a link; the
  "new paid order" email goes to the oldest active admin only, counts in the 200, and has no off switch.
* A suspended shop's tracking links still answer (like its return page). Decide in the renderer whether to show them.
* Sent queue rows and expired links are never deleted.
