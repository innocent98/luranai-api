# SOP: Site Builder forms (collections) and the inbox (B5, collections slice)

**What shipped.** Owners add forms to a site (enquiry, quote, booking, order); visitors submit them through the renderer; entries land in an encrypted per-tenant inbox with a status workflow, notes, CSV/JSON export, deletion and automatic retention. PR: `feature/site-builder-collections` (to `develop`). Migration `sb22_site_collections`. Contract: luran-sites `docs/public-api.md` section 4.

## Why
Phase 5 of the Site Builder plan: a website with no way for a visitor to reach the owner is a brochure. Design D10 (customer PII: encrypted at rest, IPs hashed, retention, delete on request) and D11 (collections instead of tenant backends) decided the shape.

## How (decisions and trade-offs)
| Decision | Why / rejected alternative |
|---|---|
| Forms belong to a **site** (`site_collections`, unique `(site_id, key)`), not the tenant | the public URL is per site and the renderer posts to `/public/sites/{siteId}/collections/{key}`; a tenant-wide form would need a mapping table |
| Whole entry payload in one `EncryptedJSON` column, note in `EncryptedString` (existing Fernet helpers) | every field a visitor sends is PII; encrypting only "PII fields" needs a per-field PII flag the owner can get wrong. Cost: no SQL search over entry text (filters are status/form/date only) |
| Visitor address stored only as a keyed hash (`HMAC(SECRET_KEY, "form-ip:"+ip)`) | counts abuse, cannot be reversed or joined with other data. The raw address lives only in the renderer's header for the length of the request |
| Public endpoint is `async`, takes the visitor's IP from `X-Luran-Client-Ip` **only after the renderer key is valid**, and requires `X-Luran-Host` to be one of the site's hosts | the contract; a spoofable origin check would be worthless without the key. Missing/invalid headers are `400 invalid_request` |
| Spam controls in order: key, size/type, JSON, site live? host? form? -> three rate limits -> honeypot / too-fast -> field validation -> link-count spam filing | cheap checks first; honeypot answers before validation so a bot learns nothing. Link-stuffed entries (3+ links) are **stored as `spam`**, not dropped: a false positive must not lose a customer |
| Limits `5/min`, `30/day` per hashed visitor per site, `200/day` stored entries per form (settings `SITE_FORM_*`). A visitor is an IPv4 address or an IPv6 /64. The form limit is charged only after the honeypot, timing and validation checks, so only entries that will be stored use it; over it the answer is `429` (contract), an audit-log notice `site_form_capped` (once a day per form, no visitor data) tells the owner. The visitor limiters fail open if Redis is down; the **form limiter fails closed** (429, retry 60 s) | the contract defaults. Review H1: a flood of junk must not be able to lock real customers out of a form; one /64 must not be unlimited |
| Idempotency: always visitor + content, plus the `Idempotency-Key` header if sent (else `startedAt` plus a 5-minute time bucket, so a cached page's reused `startedAt` cannot swallow a genuine later identical entry), so a reused key can never suppress another visitor's entry; partial unique index `(collection_id, idempotency_hash)` | a double click or a renderer retry stores one entry and gets the same `202`; no renderer change needed |
| Entries expire (`expires_at = created + retention_days`, 7..3650, default 365); daily arq cron `purge_expired_site_entries` (02:17) deletes in batches of 1000 | NDPA data minimisation. The owner can shorten retention, never switch it off. Changing `retention_days` recomputes `expires_at` of the form's existing entries (review M2). Spam entries are deleted after 30 days and do not count toward the 20,000-entry cap (M1); the cap check and the insert run under a per-form Postgres advisory lock |
| Inbox, export and deletion (of entries AND of a form) are **not** behind `SITE_BUILDER_ENABLED`; creating/changing a form is. Entry export is rate limited (120/min per user) and the JSON export is streamed | live sites keep taking submissions when the kill switch is off, so the owner must still reach their data |
| Inbox is tenant-admin only | entries are customer PII; widen deliberately later |
| `created_at` set in Python, not `now()` | `now()` is the transaction start: a batch would share one timestamp and an arbitrary order |
| Duplicate-key races use a savepoint (`begin_nested`), never `session.rollback()` | a rollback would undo the caller's other work |
| CSV export prefixes a cell that starts with `= + - @`, TAB or CR, or with `= + - @` after leading whitespace (` =1+1`), with `'` (`_csv_cell`, shared with the orders export; a plain `+234...` phone number and a plain negative number are exported as typed, see `site-builder-csv-phone-numbers.md`) | spreadsheet formula injection from visitor text (OWASP CSV injection) |
| Not built (rejected for now): Turnstile (no verifier or config exists; `turnstileToken` is accepted and ignored), owner e-mail/WhatsApp notification, `is_test` test submissions (the publish QA gate will use them) | would have shipped dead switches |

## What's involved
| Area | Where |
|---|---|
| Models | `app/db/models/site_collection.py` (`SiteCollection`, `SiteEntry`, enums), exported from `app/db/models/__init__.py` |
| Migration | `alembic/versions/sb22_site_collections.py` (two new tables, idempotent, reversible; downgrade deletes all entries) |
| Domain | `app/site_builder/collections.py` (templates, field validation, submission validation, hashing, service, CSV) |
| Public route | `app/api/v1/endpoints/site_public.py` `submit_entry`, `public.is_serving` in `app/site_builder/public.py` |
| Tenant routes | `app/api/v1/endpoints/site_collections.py` (mounted at `/sites`), schemas `app/schemas/site_collection.py` |
| Renderer data | `bound.collections` in `app/site_builder/bound.py` (active forms of the site) |
| Limiters/config | `app/utils/http_rate_limiter.py` (`site_form_*`), `SITE_FORM_*` in `app/core/config.py` |
| Retention | `purge_expired_site_entries` in `app/workers/site_builder.py` |
| Account purge | entries and forms cascade with the tenant/site; `tests/services/test_account_purge_service.py` seeds both |
| Tests | `tests/site_builder/test_collections.py` (52), `tests/migrations/test_sb22_site_collections.py` |
| FE guide + captures | `docs/fe-integration-guide-site-builder-collections.md`, `docs/fe-integration-captures/site-builder-collections/` (32 live), `scripts/capture_site_collections.py` |

## Verification
- 52 collection tests + 3 migration tests + the account-purge suite (25) green locally (bounded run); the migration round trip (upgrade, downgrade to sb21, upgrade) was run on a scratch Postgres.
- Live: 32 captures against a running API on a migrated scratch Postgres/Redis (see the guide's verification table for what is tests-only).
- Mutation check: logging the payload in `submit_public` makes `test_no_personal_data_reaches_the_logs` fail.
- Honest note: the code was written before the tests this time (not test-first); the tests were then checked against deliberate regressions.

## Operate / roll back
- No new env is required. Optional: `SITE_FORM_IP_PER_MINUTE` (5), `SITE_FORM_IP_PER_DAY` (30), `SITE_FORM_COLLECTION_PER_DAY` (200).
- The worker (`arq app.workers.site_builder.WorkerSettings`) must run for retention; without it entries are kept past `expires_at` (nothing else breaks).
- Roll back: `alembic downgrade sb21_site_public_api` **deletes every stored entry and form**: export first. Code rollback alone is safe (the tables are simply unused).
- A scratch DB created by `create_all` before this migration has the tables already; the migration skips them.

## Follow-ups
- Owner notification (e-mail/WhatsApp) when an entry arrives; Turnstile verification; entry search; bulk status/delete; a webhook/automation hook (Release 2).
- Tenant-level limits per plan (max forms/entries) via entitlements.
- Anonymise-on-request for a single visitor across forms.


## Opus review of #285 (2026-12-19): what changed
H1 form cap charged only for stored entries, visitor keyed by IPv6 /64, form limiter fails closed, `site_form_capped` notice. M1 spam excluded from the stored cap and purged after 30 days, count+insert under an advisory lock. M2 retention changes rewrite `expires_at`. L1 deeply nested JSON gives 422 not 500. L2 content export: a published site of a lapsed tenant gets its grace clock started at the first look; a site with no right to publish and no grace running (never published) is refused. L3 dedupe token bucketed by 5 minutes (no contract change; a renderer that sends a per-view `Idempotency-Key` is still exact). L4 entry export rate limited and JSON streamed. L5 `ip_hash` uses a key derived from `SECRET_KEY` (`HMAC(SECRET_KEY, "form-ip-v1")`). L6 deleting a form is no longer behind the kill switch. Tests: `tests/site_builder/test_collections_review.py` (15, written failing first).
Known and unchanged: spam entries still use the per-form daily allowance (they are stored); an attacker who passes validation from many /64s can still use the 200/day allowance: the per-visitor limits are what bound that, and the owner is told when it happens. Existing stored `ip_hash` values (not deployed yet) do not match the new key.
