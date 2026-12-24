# Site Builder public API, preview tokens and cache purges (B4) (2026-12-19)

**What shipped:** the backend side of the renderer contract (luran-sites `docs/public-api.md`): by-host lookup with bound data, ETag/304, a site's hosts, a version for the editor preview, signed expiring preview tokens, purge calls to the renderer, suspended handling, the 14-day plan-lapse grace rule, and the platform-stamped chat credentials. Branch `feature/site-builder-public-api` off `develop` (it does not depend on the edit PR). PR: see the checklist. FE guide with live captures: `docs/fe-integration-guide-site-builder-public-api.md`.

## Why
B1 and B2 can build and publish a site, but nothing could serve it. The renderer (luran-sites) needs one authoritative read API, a way to be told when its cache is stale, and a way to show an unpublished draft in the editor without making drafts public.

## How: the decisions that matter
| Decision | Why | Rejected |
|---|---|---|
| **Separate router and error envelope** (`site_public.py`, `public_errors.py`): `{"error": {code, message, details?}}`, `X-Renderer-Key` auth with up to two keys compared in constant time, per-key rate limit (600/min) | The contract's envelope differs from the tenant API's flat body, and the renderer is a server, not a user | Reusing `SiteError` and tenant auth |
| **Not behind `SITE_BUILDER_ENABLED`** | The switch stops building; it must not take live sites down. A takedown is a suspension | Gating it |
| **`public.build` is the only place the payload is made.** Only a *published* version's spec leaves; unpublished and suspended answers carry `spec: null` and `bound: null`; versions of a suspended site are not served | One place to audit; a suspended site's content is never sent whatever else is true | Filtering in each route |
| **Chat credentials stamped at serve time** (`chatkey.stamp_chat`): `tenantId` is the site's own tenant, `publicKey` a `pk_live_` key minted once at first publish (hashed in `api_keys` like every key, plaintext on `sites.chat_public_key` because the platform must put it into every served spec); anything stored in the spec's `chat.tenantId/publicKey` is discarded | Versions are immutable, so "write at publish" would need a second copy of every published version. Serving-time stamping gives the same guarantee (never tenant-editable) and lets a rotated key reach published sites | Mutating the published version; reading the key back from the hash (impossible) |
| **Bound data read per tenant** (`bound.py`): offerings from the catalogue (cover photo, price in major units, `available`, 200 max); reviews, hours and contact have **no tenant-level source yet** and are returned empty (the contract's fall-back-to-spec) | Honest and contract-valid; a source added later changes one module | Inventing a store in this milestone |
| **Strong ETag over the whole payload** (`"v-<ver8>-<12 hex of sha256>"`), `If-None-Match` list/weak/`*` | Any change to spec, bound data, state or hosts changes it | Version id alone (misses bound changes) |
| **Hosts** (`hosts.py`): one parser (`normalise_host`: lowercase, trailing dot, punycode, no port/path/IP); subdomain by slug plus ACTIVE custom-domain rows; primary = active primary custom domain else subdomain | The only place an external host is parsed | Trusting the renderer's normalisation |
| **Preview tokens** (`preview.py`): EdDSA JWT, `typ: luran-preview`, `kid`, claims iss/aud/sub/ver/iat/exp/jti, lifetime clamped to 30 min, signed with `SITE_PREVIEW_PRIVATE_KEY` (the renderer holds only the public key). Minted only for the caller's own site and a version of that site; suspended sites get none; path validated (single leading `/`, ASCII, <=200, no `?#\\..`) | A preview token is a read credential for a draft | HMAC with a shared secret (the renderer could forge); long-lived tokens |
| **Plan lapse** (`lapse.py`): read time asks the entitlement resolver live and uses `sites.plan_lapsed_at`; a worker sweep every 10 min stamps/clears the clock and purges when a site goes offline or returns. After `SITE_PLAN_GRACE_DAYS` (14) the site is `suspended`/`plan_lapsed`; re-upgrade restores it on the next request | Immediate reversal on upgrade, no cron dependence for correctness, a missed sweep only delays the clock (never offline early) | A pure cron flag (stale after an upgrade); deleting on lapse |
| **Purges** (`revalidate.py`): job on the Site Builder queue, `Bearer` secret, retry 5/15/45/90/150 s (about 5 min) then a logged failure; fresh job id every time (a purge is never collapsed into an earlier one: found when the live run lost an unpublish purge to a dedup id). Offering changes purge via a SQLAlchemy `after_commit` listener, so every code path that commits an offering is covered | The renderer's TTL is only a safety net | A call inside the request (slow, can fail it) |
| **Left out on purpose:** form entries (`/collections/{key}/entries`): no collections tables exist | Contract section 4 is Phase 5 | A stub that accepts and drops data |

## Opus review fixes (PR #283, 2026-12-19)
| # | Finding | Fix |
|---|---|---|
| M1 | The lapse sweep covered only the first 500 published sites (no cursor): later sites never got a clock and stayed live after the plan lapsed | `lapse.sweep` pages by `id > last` and commits per page; `public.build` also stamps `plan_lapsed_at` when it reads a lapsed site with no clock |
| M2 | A suspended or deactivated tenant kept serving its sites | `public.build` treats `Tenant.status != active` as `suspended`/`abuse` (previews too); a `Tenant.status` change commits a purge of all that tenant's published and suspended sites (`site:` + `bound:`) |
| M3 | Nothing set `SiteStatus.SUSPENDED` or purged on takedown | `takedown.suspend/unsuspend` + `POST /platform/site-builder/sites/{id}/suspend|unsuspend` (super admin only): reason required, audit log row in the same transaction, chat key off/on, purge after commit |
| L4 | A custom-domain row on `*.SITES_BASE_DOMAIN` would shadow a slug | `hosts.custom_domain_error` (the future domain endpoint must call it) and `resolve_host`/`site_hosts` ignore any domain row on the platform domain |
| L5 | The `after_commit` purge enqueued inline (blocking; lost on the event-loop thread) | one dispatcher thread with its own loop and a shared arq pool; `_run` returns at once; a lost purge is logged as an error |
| L6 | URL set without secret sent an empty Bearer | `enabled()` needs both; production startup fails if the URL is set without the secret |
| L7 | Weak renderer keys, unlimited guessing | keys under 32 characters are ignored (production startup fails on one); wrong or missing keys are limited to 20 a minute per address (429) |
| L8 | Preview token in a URL | renderer must send `Referrer-Policy: no-referrer` and `Cache-Control: no-store` (FE guide section 6; the renderer repo owns `docs/public-api.md`); TTL clamp kept |
| L9 | A deleted or unpublished site kept a working chat key | unpublish, delete and suspend switch the `api_keys` row off; publish and unsuspend switch the same key back on |
| L10 | Slug enumeration through `unpublished` | **Not changed, on purpose:** the contract (`public-api-by-host` schema) requires `versionId`/`schemaVersion` and distinguishes `unpublished` (the renderer shows "coming soon") from 404; only holders of the renderer key (a 32+ character secret, limited per address) can ask, and the renderer key can already read any version. Reopen if the renderer can live without that state |

### Second pass (head c3e52477)
| # | Finding | Fix |
|---|---|---|
| M1 | A tenant could switch a suspended site's chat key back on, or rename it so takedown could not find it (the key was found by name) | `sites.chat_key_id` (FK `api_keys`, ON DELETE SET NULL, indexed; added to sb21, no backfill needed because the key columns are new in that migration). Switching goes by id; `PATCH`/`DELETE /api-keys/{id}` on a site key answer 409; `verify_api_key` (the widget's one choke point) refuses a site key unless the site is published and the tenant active; a missing key row is re-minted at the next publish |
| L2 | Unsuspend and publish enabled a key without checking the tenant | enabling needs an ACTIVE tenant; documented that publish and unsuspend re-enable a key the owner turned off |
| L3 | Over 25 sites silently cut to 50 tags | tags are no longer cut; delivery sends chunks of at most 50, one job; any failing chunk retries the job (a ceiling of 2000 tags is logged) |
| L4 | 429 instead of 401 for a wrong key | documented (FE guide) with the trusted-proxy note; luran-sites `docs/public-api.md` is the renderer team's file |
| L5 | Pool creation race, no timeout, unbounded queue | creation under a lock, enqueue under `asyncio.wait_for` (5 s), at most 1000 purges waiting (the rest dropped and logged) |
| I6 | A deactivated tenant answers reason `abuse` | **Left as is:** `public-api.md` line 78 allows exactly `abuse`, `plan_lapsed`, `owner_paused` ("only these three are ever sent"), so a distinct `inactive` reason would break the contract. `abuse` means the renderer answers 410 (neutral takedown page); an `INACTIVE` tenant is a staff soft-delete, so that is the intended outcome |

## What's involved
| Area | Where |
|---|---|
| Renderer routes | `app/api/v1/endpoints/site_public.py` (`/api/v1/public/sites/by-host`, `/{id}/hosts`, `/{id}/versions/{vid}`), error handler in `app/main.py` |
| Payload, state, ETag | `app/site_builder/public.py`, `bound.py`, `chatkey.py`, `hosts.py`, `public_errors.py` |
| Preview | `app/site_builder/preview.py`; `POST /api/v1/sites/{id}/preview-token` in `app/api/v1/endpoints/sites.py` |
| Lapse | `app/site_builder/lapse.py`; `plan_lapse` in the tenant site payload (`SiteService.site_dict`) |
| Purges | `app/site_builder/revalidate.py`; hooks in publish/unpublish/patch/delete; worker job `deliver_site_revalidation` and cron `sweep_site_plan_lapses` in `app/workers/site_builder.py` |
| Migration | `alembic/versions/sb21_site_public_api.py`: four NULLABLE columns on `sites` (`plan_lapsed_at`, `plan_offline_notified_at`, `chat_public_key`, `chat_key_id`) |
| Contract | `scripts/sync_site_contract.py` now also vendors `schema/public-api-*.schema.json`; tests validate every response against them |
| Config | `SITE_RENDERER_KEYS`, `SITE_RENDERER_RATE_PER_MINUTE`, `SITE_RENDERER_REVALIDATE_URL`, `SITE_RENDERER_REVALIDATE_SECRET`, `SITE_PREVIEW_PRIVATE_KEY`, `SITE_PREVIEW_KEY_ID`, `SITE_PREVIEW_TTL_SECONDS`, `SITE_PLAN_GRACE_DAYS` (all in `app/core/config.py`) |

## Verification
* Tests: `tests/site_builder/test_public_api.py` (auth, envelope, hosts, states, ETag, bound, tenant isolation, chat stamping, hosts, versions, lapse and sweep), `test_preview_tokens.py` (claims, forgery, expiry, tenant isolation, path abuse, 503s), `test_revalidation.py` (which event sends which tags, delivery, backoff, listener, no duplicate collapse), `tests/migrations/test_sb21_site_public_api.py` (single head, upgrade, downgrade, upgrade).
* Live: migrated a scratch Postgres sb20 to sb21 with Alembic; ran the API, the Site Builder worker and a stand-in renderer; 30 captures in `docs/fe-integration-captures/site-builder-public-api/`, regenerate with `scripts/capture_site_public_api.py`. No model call is made by this milestone.
* Not exercised live (marked NOT LIVE in the guide): custom domains, retry/backoff against a failing renderer, a purge after an offering change, the 10-minute sweep itself, 503 `preview_not_configured`.

## Operate / roll back
* **Turn it on:** set `SITE_RENDERER_KEYS` (one key, two during a rotation; **each at least 32 characters**, e.g. `openssl rand -hex 32`; production refuses to start otherwise), `SITE_RENDERER_REVALIDATE_URL` (the renderer's `/api/revalidate`) and `SITE_RENDERER_REVALIDATE_SECRET` (same value as the renderer's `REVALIDATE_SECRET`; **required whenever the URL is set**, production refuses to start without it), `SITE_PREVIEW_PRIVATE_KEY` (generate with `openssl genpkey -algorithm ed25519`; give the renderer the public half as `PREVIEW_PUBLIC_KEY`) and `SITE_PREVIEW_KEY_ID`; `SITES_BASE_DOMAIN` must match the renderer's. The `site_worker` service must be running to deliver purges and run the lapse sweep.
* **Rotate a renderer key:** add the new key, deploy the renderer with it, then remove the old one.
* **Rotate the preview key:** publish the new public key to the renderer under a new `kid`, switch `SITE_PREVIEW_PRIVATE_KEY` and `SITE_PREVIEW_KEY_ID`; tokens last at most 30 minutes.
* **Roll back:** revert the code; `alembic downgrade sb20_site_builder_entitlements` drops the three columns (loses the grace clocks and the stored chat keys; the next publish mints a new chat key). The `api_keys` rows minted for site chat stay and can be deactivated by hand.
* **Capacity:** each renderer `by-host` call is a handful of indexed reads plus one entitlement resolution; the renderer caches 60 s per host. No new service.

## Follow-ups
* The platform takedown (suspend/unsuspend) now lives here; B5 adds the report/abuse workflow around it and an admin list view.
* Form entries and collections (Phase 5), live reviews, structured hours and contact sources, custom-domain management (the resolver already honours active domain rows).
* `plan.poweredByRequired` is now always false: the mark is removed for every site (see `site-builder-remove-powered-by.md`).
* Wrong-key attempts are capped per client address (20 a minute); behind a proxy make sure the API sees the real client address.
* The renderer key lets its holder read any site's draft versions (by design of the contract); keep it server-side.
