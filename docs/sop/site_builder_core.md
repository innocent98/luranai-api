# Site Builder core backend (B1): tables, versions, plan limits, site API (2026-12-18)

**What shipped:** the production foundation of the AI Site Builder in `luran-api`: eight tables, an immutable version store with draft and published pointers, plan entitlements (including the Free preview-only rule), the credits ledger, slug allocation, and the tenant API `/api/v1/sites`. It ships **dark** behind `SITE_BUILDER_ENABLED` (default `false`). No AI generation yet (B2), no editing (B3), no public read API (B4), no abuse controls (B5).

Branch `feature/site-builder-core` (base `develop`). PR: see the checklist entry. Design `docs/superpowers/specs/2026-12-18-site-builder-design.md` (sections 4, 7, 9); plan `docs/superpowers/plans/2026-12-18-site-builder.md`. FE guide: `docs/fe-integration-guide-site-builder-core.md` (53 live captures in `docs/fe-integration-captures/site-builder-core/`).

## Why
The spike (PR #276, "do not merge") proved the idea on a scratch store. Production needs durable, tenant-isolated storage, plan gates and a ledger before any generation code lands, so that B2 to B5 build on a base that was reviewed once.

## How: the decisions that matter
| Decision | Why | Rejected |
|---|---|---|
| **Specs are immutable rows** (`site_versions`), guarded twice: an ORM `before_update` listener (`SiteVersionImmutable`) and a Postgres trigger `trg_site_versions_immutable` (migration sb10). The trigger lets `author_user_id` / `parent_version_id` become NULL only, because `ON DELETE SET NULL` is an UPDATE. | History is the safety net for AI edits and the publish target; a stray UPDATE must be impossible, not just unlikely. | Application-only guard (raw SQL and future scripts would bypass it). |
| **One writer of versions**: `SiteService.create_version` locks the site row, bumps `last_version_no`, stamps `spec.slug` with the platform's slug, checks the envelope (`spec_check.py`), sets the draft head, prunes past 100. | Concurrency-safe numbering, and the model cannot choose a site's address. | Writers inserting rows themselves. |
| **Publish is a pointer move** (`published_version_id`), never a copy. Draft and live are different pointers on `sites`. | Atomic publish and instant rollback. | Copying specs into a "live" table. |
| **Restore writes a new version** (copy of the old spec, parent = current draft). | History stays append-only and auditable. | Rewinding the draft pointer. |
| **`site_generation_jobs` is the job table and the credits ledger.** Jobs queued/running/succeeded count against the UTC month; failed and cancelled do not. `(tenant_id, idempotency_key)` unique where a key was sent. A per-tenant Postgres advisory lock serialises the limit check. | A tenant is never charged for our failure; a retried POST is not a second charge; two concurrent requests cannot both take the last slot. | A separate counter table (drifts from jobs). |
| **A sixth capability, `can_publish_site`**, implements "Free may generate and preview one draft, cannot publish" as data. | Rule lives in the plan catalog, not in code branches on tier names. | `if tier == "free"` in the endpoint. |
| **Slug rules**: 3 to 40 chars, lower-case letters/digits/single hyphens, platform-wide unique, reserved-word list, whole-token brand blocklist (paypal, paystack, gtbank, ...), locked after the first publish. **A deleted site's address is retired, not freed** (`site_retired_slugs`, no FK to tenants so it survives account deletion; written on delete and on account purge, checked in `slugs.is_taken`/`validate_slug`): an address that was ever published is reserved **permanently**, a never-published one for **30 days** (`NEVER_PUBLISHED_QUARANTINE`); only the former tenant can reclaim it, and a permanent hold is never weakened by a later delete. Found by the automated and Opus security reviews: otherwise a squatter inherits the links and QR codes of a deleted business. `GET /sites/slug-check` answers only `unavailable` for in-use, reserved and held addresses (no hint about other tenants' drafts) and is limited to 30 probes a minute per user. | Subdomain safety and no impersonation of payment/bank brands by exact token (fuzzy impersonation is B5). | Case-insensitive collation (a CHECK for lower-case plus a plain unique index is simpler and portable). |
| **Entitlements response unchanged.** The site features are in `FEATURES` (so gates work) but the dashboard-wide `GET /tenant/entitlements` schema was not extended; the builder reports its own meter at `GET /sites/usage`. | That response is a frozen contract with exact-body tests; adding six entries would change every dashboard consumer for a feature that is dark. | Extending `EntitlementFeatures` now (do it when the dashboard shows the builder). |
| **Kill switch** `SITE_BUILDER_ENABLED`: router-level dependency, 503 `site_builder_disabled` before auth. | Ship dark; switch off instantly. | Per-route checks. |

## Plan numbers (assumptions to confirm)
Only "Free preview-only, Lite 1 site, Professional 3, Growth 10, generous edits" came from the brief. The rest are **my assumptions**, frozen in `plan_catalog.py` and migration sb20:

| Tier | Sites | Generations / month | Edits / month | Publish | Custom domain | Export |
|---|---|---|---|---|---|---|
| Free | 1 (draft) | 3 | 30 | no | no | no |
| Trial | 1 | 5 | 60 | no (abuse control) | no | no |
| Lite | 1 | 10 | 300 | yes | no | no |
| Professional | 3 | 30 | 1,000 | yes | yes | no |
| Growth | 10 | 100 | 3,000 | yes | yes | no |
| Enterprise | unlimited | unlimited | unlimited | yes | yes | no |

`can_export_site` is off everywhere (code export is Release 2). No pricing-page feature strings were added (do not advertise a dark feature). Changing any number needs a new migration (the parity test fails otherwise).

## What's involved
| Area | Paths |
|---|---|
| Models | `app/db/models/site.py` (Site, SiteVersion, SiteDomain, SiteAsset, SiteGenerationJob, SiteReport, SiteRetiredSlug; enums `SiteStatus`, `VersionAuthor`, `VersionSource`, `SiteJobKind`, `SiteJobStatus`, ...). **The job enums are named `SiteJob*` because `app.db.models.job.JobStatus` already exists** (an earlier draft shadowed it in `app.db.models`). |
| Migrations | `alembic/versions/sb10_site_builder_tables.py` (tables, indexes, CHECKs, pointer FKs, immutability trigger; idempotent), `sb20_site_builder_entitlements.py` (6 columns on `subscription_plans` and `tenant_capabilities`; plan backfill only while a row is still at defaults; tenant backfill per field unless `override_flags` names it; built with SQLAlchemy Core, no string SQL). Head: `sb20_site_builder_entitlements`. |
| Services | `app/site_builder/{service,slugs,spec_check,usage,ledger,errors}.py` |
| API | `app/api/v1/endpoints/sites.py` (`/sites`), `.../platform/site_builder.py` (`/platform/site-builder/costs`); `SiteError` handler in `app/main.py`; schemas `app/schemas/site.py` |
| Plans | `app/services/plan_catalog.py`, `app/services/entitlements.py` (FEATURES + usage), `app/schemas/{pricing,tenant}.py`, `app/db/models/{subscription_plan,tenant}.py` |
| Account deletion | `app/services/account_purge_service.py`: the purge guard requires an explicit delete for every tenant-scoped table; uploaded Cloudinary image ids are written to `site_pending_asset_deletions` in the same transaction (delete and purge) and destroyed only after commit by `site_builder/cleanup.flush_pending`; failures stay queued, are logged and retried by the next flush (no tenant FK, it outlives the tenant) |
| Config | `SITE_BUILDER_ENABLED` (false), `SITES_BASE_DOMAIN` (empty: no `public_url`) in `app/core/config.py` |
| Capture | `scripts/capture_site_builder.py` |

## Verification
Local, bounded runs only (CI runs the full suite): `tests/site_builder` (slugs, API incl. cross-tenant on every endpoint, ledger, versions, entitlement matrix), `tests/migrations/test_sb10_*` and `test_sb20_*` (single head, real upgrade/downgrade/upgrade on a scratch Postgres, trigger behaviour, constraints, override-respecting backfill, tolerance of a `create_all` database), plus the existing entitlement, plan-parity, purge-guard and earlier migration tests that enumerate plan columns (adjusted: `test_fr10_free_tier` now compares only the fields fr10 froze; resolver `min_tier` table gained the six features). `ruff check app/` and `black --check app/` clean. 53 live captures against a freshly migrated database (`alembic upgrade head` through the real chain) with the API running; the cross-tenant, plan-gate, kill-switch and platform-cost behaviours are in them.

## Operate / roll back
* Enable: `SITE_BUILDER_ENABLED=true` (and `SITES_BASE_DOMAIN` once the sites domain exists). Disable the same way; data is untouched.
* Migrate: `alembic upgrade head` (sb10 only creates new objects; sb20 adds columns with `lock_timeout 5s`). **Downgrade is lossy**: `alembic downgrade fr10_free_tier` drops all site tables and the six columns. Take a backup first if any real site exists.
* Cost: `GET /platform/site-builder/costs`, or `usage.tenant_cost` per tenant.

## Review fixes (Opus security review of PR #278)

| Finding | Fix |
|---|---|
| Medium: slug takeover after delete/purge | `site_retired_slugs` tombstone, permanent for ever-published addresses, 30 days otherwise (above) |
| Low: tier without a plan row resolved site limits to NULL = unlimited | `get_entitlements` closes `max_sites`, `max_site_generations_per_month`, `max_site_edits_per_month` to 0 unless an admin override names them; sb20 backfills such tenants with 0 (test: `test_a_tier_without_a_plan_row_...`) |
| Low: slug-check was unlimited and leaked draft slugs | per-user limiter `site_slug_check_rate_limiter` (30/min, `rate_limited` + `Retry-After`); one `unavailable` answer |
| Medium (post-push review): create and rename gave a different answer for a reserved word (`422 slug_invalid`) than for a taken address, and were unthrottled, so they were an enumeration side channel | a reserved or blocked word now answers `409 slug_taken` with the same message as an address in use; `POST`/`PATCH` that name an address take a slot of the same 30-per-minute per-user budget as the probe (`_limit_named_address`). Suggestions remain (they only ever list free addresses) |
| Small: `is_unique_violation` matched any "unique" error | matches only the `ix_sites_slug` index (SQLite: `sites.slug`) |
| Small: Cloudinary destroy ran before commit | queued in the delete transaction, destroyed after commit, retried (above) |

The monthly numbers stay proposals pending Adebayo's confirmation; they live in one place (`app/services/plan_catalog.py`, frozen in `alembic/versions/sb20_site_builder_entitlements.py`), so a change is one edit plus a data migration.

## Follow-ups
* B2 reuses `ledger.reserve_job / mark_running / record_success / record_failure`; `spec_check.spec_errors` becomes the full vendored contract validator behind the same function. **Done in B2** (see `docs/sop/site_builder_generation.md`): the full validator is live behind `spec_errors`, and `publish`/`restore` enforce it.
* "Verified e-mail required to publish" needs no new gate: login already requires a verified e-mail (`is_active` doubles as the verified flag; registration creates the admin inactive). B5 audits that no path creates an active user without verification and that deactivated users cannot publish or keep serving sites.
* Planned for later PRs (from the Opus review): B2 or earlier runs the full vendored contract validator plus URL allow-list in `publish()` and `create_version`, and `restore` re-validates against the current rules; publish rate limit; failed jobs count toward a monthly cap. B4: a tenant that loses `can_publish_site` stops being served after a grace period (default 14 days, reversible on re-upgrade). B5, hard gate before `SITE_BUILDER_ENABLED` can be true: fuzzy brand blocklist (substring, leetspeak, homoglyph), verified-email gate, publish QA gate.
* Domains, assets and reports are tables only (no endpoints yet; endpoints belong to B4/B5 and Phase 6). **When custom-domain endpoints arrive, give retired hostnames the same hold as slugs** (same takeover risk on `site_domains.hostname`).
* Extend `GET /tenant/entitlements` with the builder when the dashboard needs it (its exact-body tests must change with it).
* Suspend/restore endpoints for staff (takedown) belong to B5; the `suspended` state is enforced here but nothing sets it yet.
* **Security review:** the publish path, version store and tenant isolation need the lead's Opus review before sign-off.
