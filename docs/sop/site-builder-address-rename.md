# Site Builder: change a site's address at any time (stream Q12, 2026-12-25)

**What shipped.** The owner can change a site's web address (`<slug>.<sites-domain>`) whether or not it is published. The `409 slug_locked` rule is gone. A published site's **old address keeps redirecting** (renderer `308`) to the new one for `SITE_ADDRESS_ALIAS_DAYS` (90) days. PRs: backend `feature/site-address-rename` into `develop` (this change), renderer [luran-sites#35](https://github.com/innocent98/luran-sites/pull/35) `feature/site-address-redirect` into `main` (a cache header; see below), dashboard `feature/site-address-edit` into `staging`. Not merged by this stream.

## Why

Adebayo, reading the dashboard text "You can change it until you publish. After that, never.": "should always be editable, anytime." The old rule (Q6, `site-builder-naming-checkout.md`) existed because a published address lives in links, search results and QR codes; the answer to that is to keep the old address working, not to forbid the rename.

## How (and what was decided)

| Topic | Decision | Why / alternative rejected |
|---|---|---|
| Validation of the new address | Unchanged: `slugs.allocate_slug` (format, length, reserved and brand words, uniqueness). Reserved words still answer `slug_taken` (not distinguishable from "in use") | One rule for create and rename |
| Old address of a **published** site | Kept as a row in `site_slug_aliases` (slug unique across tenants) for `SITE_ADDRESS_ALIAS_DAYS` days (default 90; `0` = no redirect). `hosts.resolve_host` maps the old host to the site; the by-host body then has `host` = old, `primaryHost` = current, which **the renderer already turns into a `308`** (the custom-domain code path). So the redirect needed no new routing in the renderer | Rejected: a `redirect_to` field (a second mechanism for something `primaryHost` already says); a redirect table inside the renderer (it has no database) |
| Old address of a **draft** | Freed at once, no redirect (nothing links to a draft; this is also how it behaved before) | Keeps names from being parked by people who only tinker |
| "Published" | `site.published_at is not None`: stays true after an unpublish, so an unpublished-after-published site still forwards (it shows "not live yet" on both addresses) | Same test the old lock used |
| Nobody can take a forwarding address | `slugs.is_taken` counts live sites, **unexpired aliases** and retired holds. Another tenant, and even **another site of the same tenant**, gets `slug_taken`. Only the **same site** may take its own old address back (rename back; `slug-check` and `PATCH` use `site_id`). The owner can release one early (`DELETE /sites/{id}/address/aliases/{slug}`) | Rejected: letting a tenant's second site take it (it would redirect old links to a different site) |
| After expiry | The alias is ignored everywhere at once (by-host 404, free to claim); the stale row is deleted when its slug is next claimed or the site's next rename. No cron | Rows are few (at most `SITE_ADDRESS_ALIASES_MAX` per site). The address is released to everyone: this is the bounded-period choice Adebayo asked for. A longer hold is one setting |
| Many renames | At most `SITE_ADDRESS_ALIASES_MAX` (5) old addresses forward per site; past that the oldest is released | A site cannot park unlimited names |
| Rate limit | `SITE_ADDRESS_CHANGES_PER_DAY` (3) per published site per 24 hours, counted from the ledger (`was_published` rows only: renaming a draft many times does not use the budget). `429 slug_change_rate_limited` with `Retry-After` and `retry_after_seconds` | DB-backed so it is exact and testable; the existing per-user probe limiter (30/min) still applies |
| Ledger | `site_address_changes`: old and new address, user, time, whether the site was published. `site_id` is set NULL when the site is deleted (history outlives the site until the account purge) | The audit record asked for |
| Delete a renamed site | `retire_slug` holds the current address for good (as before) and turns each unexpired alias into a retired-slug hold until the day it would have expired | A deleted site's links are not inherited either |
| Account purge | Both tables are deleted per tenant (completeness guard test seeds them); live aliases become holds first | |
| Cache purge | `PATCH` queues `site:<id>`, `bound:<id>`, `host:<old>` and `host:<new>` through the existing `revalidate.site_changed` -> `deliver_site_revalidation` job. `site_changed` and the `/hosts` answer now also include the site's forwarding old hosts, so a later publish, unpublish or takedown purges them too. Releasing an alias purges its host | Live proof: without the purge the new host kept a cached `404` and the old host a cached `200`; after it the new served and the old redirected |
| Preview / draft host | `preview.mint_url` already builds the host from the current slug; a version served for preview stamps the current address into `spec.slug` | |
| Served spec | `public._servable_spec` stamps the current `slug` into the spec (a version written before a rename names the old address) | The publish step already did this for a draft |
| Reported or suspended sites | A **suspended** site cannot release an old address (409 `site_suspended`). A site with **open or actioned abuse reports** never frees an address to anyone: renaming it, releasing an old address or evicting one past the cap writes a `site_retired_slugs` hold with `abuse_hold = true` and no expiry (the same hold `retire_slug` writes), which only staff lift by clearing the reports. The redirect itself still works until the alias expires. A report that arrives **after** the rename is covered too: `slugs.is_taken` keeps an expired alias taken while its site is reported or suspended, and rename/delete write the abuse hold before dropping an expired alias row. One predicate, `slugs.address_locked` (suspended or reported), drives `is_taken`, `rename`, `release`, the cap eviction and `retire_slug` (current, active and expired aliases alike), so no path frees what another holds; holds are skipped for an address a different live site now owns, and creating a site drops the dead alias row of the address it claims. Helper: `slugs.has_open_reports` | Closes the takedown-evasion / subdomain-takeover route found in the security review: rename, release, re-register the address under a new account and inherit its traffic |
| Identity gate on rename | A published site goes through the publish brand gate again (`brands.identity_texts_of_spec` / `_of_bundle` with the new slug) before the rename: 422 `brand_not_allowed` with `where` (`SiteService._require_clean_rename`). Draft sites are checked at publish as before | A rename must not be a way around the check publish runs. Slug validation already reserves brand words, so in practice this catches published content that no longer passes |
| Renderer | One header: the `308` to the primary host now has `Cache-Control: public, max-age=60` (it had none; browsers keep a bare `308` for good, which would loop after a rename-back) | Smallest change that makes "take my old address back" safe |

## What's involved

| Area | Where |
|---|---|
| Models | `app/db/models/site.py` `SiteSlugAlias`, `SiteAddressChange` (exported in `app/db/models/__init__.py`) |
| Migration | `alembic/versions/sb32_site_address_alias.py` (after `sb31_site_stock_photos`; idempotent with inspector checks; the downgrade drops both tables and is lossy) |
| Logic | `app/site_builder/addresses.py` (rename, rate limit, aliases, release); `app/site_builder/slugs.py` (`is_taken` with `site_id`, `retire_slug` holds aliases); `app/site_builder/service.py` (`update`, `address_info`, `slug_check(site_id)`) |
| Routes | `app/api/v1/endpoints/sites.py`: `PATCH /sites/{id}` (adds `data.address`), `GET /sites/{id}/address`, `DELETE /sites/{id}/address/aliases/{slug}`, `GET /sites/slug-check?site_id=` |
| Renderer-facing | `app/site_builder/hosts.py` (`resolve_host` falls back to an alias), `public.py` (`hosts_body`, served slug), `revalidate.py` (`site_changed` adds alias hosts) |
| Config | `SITE_ADDRESS_ALIAS_DAYS=90`, `SITE_ADDRESS_CHANGES_PER_DAY=3`, `SITE_ADDRESS_ALIASES_MAX=5` (`app/core/config.py`) |
| Account purge | `app/services/account_purge_service.py` |
| Tests | `tests/site_builder/test_address_rename.py` (40), `tests/migrations/test_sb32_site_address_alias.py`, `test_sites_api.py` (the old lock test now asserts a rename), `test_account_purge_service.py` (guard seeds both tables), `test_sb31...` (head check now allows later migrations) |
| FE guide, captures | `docs/fe-integration-guide-site-address-rename.md`, `docs/fe-integration-captures/site-address-rename/` |

## Verification

* Backend (local, fast checks only, per the repo rules): `ruff check app/`, `black --check app/` clean; `pytest tests/site_builder/test_address_rename.py tests/migrations/test_sb32_site_address_alias.py tests/site_builder/test_sites_api.py tests/site_builder/test_slug_hold.py tests/site_builder/test_public_api.py tests/site_builder/test_abuse_gates_fixes.py tests/migrations/test_sb31_site_stock_photos.py` and the account-purge completeness guard: all pass on Postgres 15. CI runs the full suite.
* Live: a real uvicorn of this branch on Postgres plus the real renderer (main build) in dev mode: rename (draft and published), every error, uniqueness against another tenant, rename-back, rate limit, release, the by-host answers, and the `308`/`200`/`404` and purge behaviour. Bodies are in the FE guide and `docs/fe-integration-captures/site-address-rename/`.
* **Not verified live:** the new `Cache-Control` on the `308` (unit-tested only; the live renderer build predates it); the purge going through the Redis queue and worker (sent by hand with the same tags; the delivery function is unit-tested); expiry after 90 days (tested with a past `expires_at`); a suspended site's rename (tested).

## Operate / roll back

* **Deploy:** nothing special on the backend: the CD job runs `alembic upgrade head` (adds two empty tables). No new env var is required (defaults above); to change them add `SITE_ADDRESS_ALIAS_DAYS`, `SITE_ADDRESS_CHANGES_PER_DAY`, `SITE_ADDRESS_ALIASES_MAX` to the `.env` and recreate `api site_worker`.
* **Renderer (after luran-sites#35 merges):** `bash scripts/deploy_renderer_staging.sh ghcr.io/innocent98/luran-sites:sha-<first 7 characters of luran-sites main after the merge>`. The backend works without it; only the one-minute cache on the redirect is missing until then.
* **Roll back:** revert the PRs. Aliases then stop being served (the `by-host` for an old address answers 404) and the old rule (409 `slug_locked`) returns for published sites. `alembic downgrade sb31_site_stock_photos` drops `site_slug_aliases` and `site_address_changes` (lossy: the redirects and the history are gone). Rows left in them are harmless if the code is rolled back and the tables kept.
* **Stop one redirect:** the owner uses the release endpoint; staff can `DELETE FROM site_slug_aliases WHERE slug = '<old>'` and purge `host:<old host>`.

## Follow-ups

* Redirect an unpublished-after-published site's old address too (today it shows the "not live yet" page, like its new address): needs the renderer to redirect for `unpublished`.
* A cron to delete expired alias rows (harmless now; they are ignored and replaced on demand).
* An admin screen for the ledger; email the owner when an address changes (a second admin or a stolen session could rename it): not built.
* Search-engine hint (a canonical link on the redirect target) is the renderer's job and unchanged.
