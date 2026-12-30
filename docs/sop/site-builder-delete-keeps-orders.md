# Site Builder: deleting a website no longer destroys its paid orders

## What shipped

`DELETE /api/v1/sites/{site_id}` answers `409 site_has_orders` while the site has a live order that took money or may still take it. Branch `fix/keep-paid-orders` into `develop` (2026-12-30). No migration, no config change.

## Why

`site_orders.site_id` is `ondelete="CASCADE"` and `SiteService.delete` refused only published and suspended sites. An owner could unpublish, delete, and lose every paid order; the buyer's return page (keyed by the order reference, on the site's host) stopped working too.

## How

`orders.holds_money` (`app/site_builder/orders.py`) lists what is **dead**; every other live order blocks, so a status added later blocks by default. It runs after the site row lock in `SiteService.delete`: a checkout inserting an order needs a key-share lock on that row, so none can appear between the check and the delete.

It also locks the site's order rows (`SELECT ... FOR UPDATE`, by id) before reading them. Without that, a verify could turn a dead (`expired`) order `paid` after the check, and the cascade would remove the paid row (found in review, reproduced by the test). Lock order, no cycle possible: delete takes site then orders; checkout takes its advisory lock then the site (key share, through the foreign key) and locks no existing order; a verify locks one order row and never the site.

| Order | Blocks | Reason |
|---|---|---|
| test mode, any status | no | no money moved; test checkout is refused in production anyway |
| `paid` | yes | money taken |
| `mismatch` | yes | money taken, wrong amount or currency |
| `pending` | yes | the buyer may still pay, or has paid and no verify has seen it. Includes a failed last check and `key_changed` / `keys_removed` |
| `failed`, `reversed` | yes | the money arrived and was sent back: a record of a movement |
| `failed`, `failed` (declined), within the pending TTL (24 h) | yes | the buyer can retry on the same Paystack page and the order flips to `paid` |
| `failed`, `failed`, older than the TTL | no | same line the platform draws for unpaid orders |
| `failed`, `init_failed` / `key_rejected` | no | the buyer never got a payment link |
| `expired` | no | see below |

`next_check_at` is not read: it only schedules the poller's next look, and `status` already says whether an order is open.

**`expired` is a judgement call** (as are older declined orders). The order code allows a late successful verify to flip either to `paid`. Blocking on it would mean any shop that ever had an abandoned cart could never be deleted, with no way to clear the order. If such a payment happens after a delete, the webhook answers `ignored`; the money and the reference are still in the tenant's own Paystack account (with `site_id` in the metadata).

**Rejected: keeping the orders** (nullable `site_id`, `SET NULL`). It needs a migration, changes to the order API's `site_id`, and it still would not keep the buyer's return page working, because that page is served on the deleted site's host. It would cover the late-payment case above; revisit it if owners need to delete sites that have sold.

## Other tables that cascade from `sites.id` (reported, unchanged)

| Table | What a delete loses |
|---|---|
| `site_entries`, `site_collections` | Inbox: enquiries, booking requests, order sheets and WhatsApp orders the owner recorded. No amount is charged through them, but they are business records (otherwise kept up to `retention_days`) |
| `site_versions` | what the site said while it was live |
| `site_threads` (and their messages), `site_briefs`, `site_chat_attachments` | the owner's build chat |
| `site_assets` | images (queued for Cloudinary deletion) |
| `site_domains`, `site_slug_aliases` | turned into holds before the delete |

`site_generation_jobs` (credits ledger), `site_reports` and `site_address_changes` are `SET NULL` and survive. No other table holds money.

**Account deletion still erases orders:** `account_purge_service` deletes `SiteOrder` by `tenant_id` after the grace period. That is deliberate (buyers' personal data), but whether payment records must be retained is an owner/legal decision.

## Verification

* `tests/site_builder/test_site_delete_orders.py` (17 cases, written first: the refusals returned 204 before the fix; the race case, on two real connections, deleted the paid order before the row lock).
* Existing delete and order test files (`test_sites_api`, `test_site_orders`, `test_site_checkout`, `test_site_order_verification`, `test_slug_hold`) pass.
* Live: `scripts/capture_site_delete_orders.py` against a running API, captures in `docs/fe-integration-captures/site-delete-orders/`.

## Operate / roll back

Nothing to run. Revert the PR to roll back.

## Follow-ups

* Dashboard delete dialog: handle `site_has_orders`.
* A verify that reaches a dead order while its site is being deleted finds the row gone and raises (`_locked` uses `scalar_one`): that request answers 500, and Paystack's retry answers `ignored`. Not new, not changed here.
* A live `pending` order flagged `key_changed` / `keys_removed` (for example after a Paystack key rotation with a cart left open) is never settled, so it blocks its site for good.
