# Site Builder plan allowances (the owner's numbers)

**What shipped:** the owner's real monthly builder allowances (credits, AI pictures) and site caps replace the
provisional ones, in the plan catalog and in the database. Branch `chore/site-plan-allowances`, migration
`sb29_site_plan_allowances`. PR: see the checklist entry (opened to `develop`, not merged by this work).

## Why
sb20 (sites) and sb27 (credits, pictures) froze provisional numbers "so the limits could be built and tested".
Adebayo has now chosen the real ones. A credit is one cent of model cost (`SITE_CREDIT_USD`); a build is about 9
credits and an edit about 6. *(Updated 2026-12-24: the richer pages of `docs/sop/site-builder-design-quality.md` make a build about 12 to 20 credits, still an estimate until re-measured on staging; the numbers below are unchanged and still fit: Free 50 is about three builds.)*

## The numbers

| tier | credits / month | AI pictures / month | sites | can publish |
|---|---|---|---|---|
| free | 100 -> **50** | 0 | 1 | no |
| trial | 200 -> **100** | 2 | 1 | no |
| lite | 500 | 10 -> **8** | 1 | yes |
| professional | 2000 -> **1500** | 40 -> **50** | 3 | yes |
| growth | 6000 -> **3000** | 150 -> **80** | 10 -> **8** | yes |
| enterprise | unlimited | unlimited | unlimited | yes |

Free and Trial cannot publish (`can_publish_site=False`, unchanged).

## How
* `app/services/plan_catalog.py`: the catalog (the source for new databases and new tenants) holds the new numbers.
* `alembic/versions/sb29_site_plan_allowances.py` (down_revision `sb27_site_chat`, single head): a data-only
  migration, `CHANGES[tier][column] = (provisional, owners)`. **Per column**, a plan row is updated only while it
  still holds the provisional value, so a number an admin edited by hand is never overwritten and a second run
  changes nothing. A tenant's `tenant_capabilities` snapshot is updated the same way (set from the plan row) unless
  the field is named in `override_flags`. The downgrade puts the sb27 numbers back under the same rules.
* Alternative rejected: updating whole rows when "all three still match" (one hand-edited column would then block
  the others). Per-column is more precise and just as idempotent.

## Lowering Growth's `max_sites` (10 -> 8) takes nothing away
`max_sites` is enforced **only when a site is created**: `SiteService.create` (`app/site_builder/service.py:193-204`)
refuses with 403 `site_limit_reached` when `used >= limit`. Nothing else reads it: listing, opening, renaming,
editing, restoring, publishing and unpublishing do not count sites. A Growth tenant that already has 9 or 10 sites
keeps and can use all of them; `GET /sites/usage` reports `limit: 8, used: 10`; a new site is refused until the
tenant is below 8 (delete down to 7). The dashboard should show the over-limit state as information, not an error.

## What's involved
`app/services/plan_catalog.py`; `alembic/versions/sb29_site_plan_allowances.py`; tests below; docs
(`site-chat-api.md`, `site-bundle-engine.md`, `docs/fe-integration-guide-site-chat.md`, master checklist). No schema
change, no API change, no env change. Provider and model settings untouched.

## Verification
* `tests/migrations/test_sb29_site_plan_allowances.py` (real Postgres): plan rows move, tenant snapshots follow,
  overrides kept, hand-edited values untouched, second run is a no-op, downgrade restores sb27, Enterprise
  untouched. CLI round trip `alembic upgrade head` -> `downgrade sb27_site_chat` -> `upgrade head` on a scratch DB.
* `tests/site_builder/test_site_plan_allowances.py`: hand-written per-tier numbers against the catalog and the
  resolver; a Growth tenant with 10 sites keeps all, can read and rename them, cannot create, and can create again
  only below 8; a fresh Growth tenant gets exactly 8.
* Parity: `tests/entitlements/test_plan_parity.py` checks the sb20 and sb27 frozen copies chain into sb29 and then
  into the catalog. `test_sb20_*` now pins to its own revision (later migrations move the numbers it asserted).

## Operate / roll back
Deploy runs `alembic upgrade head` (nothing else). Roll back with `alembic downgrade sb27_site_chat` (restores the
provisional numbers where the values are still the owner's). Changing the numbers again needs a new migration.

## Follow-ups
* Chat tests that use the Professional `owner` fixture (`tests/site_builder/test_chat_api.py`) now read the allowance and picture cap from the plan catalog, so the next allowance change cannot break them. Only capture `41` was regenerated from a live run (`scripts/capture_site_chat.py`: allowance 1500, remaining 1490, pictures 50); the credits events in captures `21`, `23`, `24` and the guide were shifted by the 500-credit difference by hand, because the script does not finish on current `develop` (it stops after capture `54`, at the first publish step, so a full regeneration is not possible until that is fixed). The next full regeneration replaces them.
Dashboard copy that names a plan's site count or credits should read from `GET /sites/usage` / the plan endpoints,
never a hard-coded number. Growth tenants above 8 sites should be told they cannot add more.
