# SOP: Platform-admin visibility, backend (conversations, WhatsApp capacity, tenant insights)

## What shipped
Branch `feature/admin-visibility` -> `develop`, PR #257 (**not merged**, the lead merges). Four read-only routes under `/api/v1/platform`:

| Route | Guard | Service method |
|---|---|---|
| `GET /analytics/conversations?days=30` | `get_current_platform_admin` + `platform_analytics_rate_limit` | `conversation_analytics` |
| `GET /analytics/whatsapp` | same | `whatsapp_analytics` |
| `GET /tenants/insights?days=30` | `get_current_super_admin` + `platform_admin_rate_limit` | `tenant_insights` |
| `GET /tenants/{tenant_id}/activity?days=30` | same | `tenant_activity` |

FE contract with real captured bodies: `docs/fe-integration-guide-platform-admin-visibility.md` (captures in `docs/captures/platform-admin-visibility/`). The dashboard side is `luran-dashboard` `feature/admin-visibility-ui`.

## Why
The platform admin was blind: no conversation counts per platform or tenant, no capabilities in the tenants list (`GET /platform/tenants` returns none, so the details modal rendered blank), and no view of WhatsApp numbers against `settings.WHATSAPP_MAX_CONNECTIONS`.

## How
| Decision | Choice | Alternative rejected |
|---|---|---|
| What is "a conversation" | one `ConversationSession` row, as in `PlatformAnalyticsService.get_usage_metrics` | counting messages or distinct visitors (different numbers than the existing usage endpoint) |
| Windows | whole UTC calendar days ending today, inclusive (`days=30` = today + 29 days) | rolling `now - N days`: `daily` would not sum to `total`, and `totals.last_30d` would differ from `total` at `days=30` |
| Daily buckets | `CAST(timezone('UTC', created_at) AS date)`, zero-filled in Python | bucketing in the DB session time zone (day boundaries would depend on server config) |
| Live WhatsApp count | `status IN LIVE_STATUSES`, the exact set `WhatsAppService._live_count` and `whatsapp_capacity._live_count` use | a second definition of "live" |
| Insights query shape | one tenants+capabilities query, then one GROUP BY each for conversations (conditional `FILTER` counts), WhatsApp by status, users, knowledge sources, tickets; filtered to the listed tenant ids; capped at 1000 tenants | per-tenant queries (N+1); asserted by `test_insights_does_not_run_a_query_per_tenant` |
| `capabilities` source | stored `TenantCapabilities` row (plan values plus admin overrides), serialised with `TenantCapabilitiesResponse` | the entitlements resolver (would also fold in promotional grants; the contract asked for the stored row) |
| Rollup definitions | `team_members` = active users (same as the downgrade validator); `knowledge_sources` = `ACTIVE` sources (same as the plan-limit check); `open_tickets` = open, in progress, missed | counting every row regardless of status |
| Timestamps | always converted to UTC, serialised with `Z` | returning the DB session offset (a live run showed `+01:00` on connections next to `Z` on `generated_at`) |
| Errors | route catches `Exception`, logs it with `logger.exception`, returns a fixed human `detail`; 404 `"Tenant not found"` for the activity route | the `f"Failed ...: {str(e)}"` pattern used by older analytics routes (leaks exception text) |
| Route order | `/insights` declared before `/{tenant_id}` in `platform/tenants.py` | letting `/{tenant_id}` answer 422 for the literal path |

Privacy: no phone number, HMAC or session key appears in any schema (`_connection_fields` is the only place WhatsApp columns are copied out).

## What's involved
| Path | Change |
|---|---|
| `app/services/platform_visibility_service.py` | new: all query logic |
| `app/schemas/platform_visibility.py` | new: response models |
| `app/api/v1/endpoints/platform/analytics.py` | + `/conversations`, `/whatsapp` |
| `app/api/v1/endpoints/platform/tenants.py` | + `/insights` (before `/{tenant_id}`), `/{tenant_id}/activity` |
| `tests/api/v1/platform/test_admin_visibility.py` | new: 24 tests |
| `scripts/seed_platform_visibility_captures.py` | new: seeds a local scratch DB with fake ids for the captures (refuses non-local databases) |
| `docs/fe-integration-guide-platform-admin-visibility.md`, `docs/captures/platform-admin-visibility/` | FE contract and evidence |

No migration, no new config, no new dependency. Uses existing settings `WHATSAPP_MAX_CONNECTIONS`, `WHATSAPP_CAPACITY_ALERT_PERCENT`, `WHATSAPP_ENABLED`.

## Verification
- Local: `ruff check app/`, `black --check app/`, and only `tests/api/v1/platform/test_admin_visibility.py` (24 passed) on a scratch Postgres + Redis. The full suite is left to CI.
- Tests cover: 7/30/90 windows, previous period and `change_pct` (value and `null`), zero-filled `daily`, UTC day boundaries (00:00:00 and 23:59:59 with a frozen clock), `by_source` with `null` -> `unknown`, top tenants, capacity maths (including a zero limit), all six `by_status` keys, live set excludes `failed`/`logged_out`, newest-first ordering, no phone/hmac/session key in the body, insights rollups and overrides, tenant without capabilities, `/insights` not shadowed, query count, 404, 422, 401 (no token and tenant token), 403 (role `ADMIN` on tenants routes), generic 500 detail.
- Live: the app ran on a seeded scratch DB; all responses are in `docs/captures/platform-admin-visibility/`.
- Not verified live: 500 body, 429 body, `change_pct: null`, UTC boundary, zero limit, `whatsapp_limit: null` (unlimited plan), the 200-connection and 1000-tenant caps, behaviour at production data volume.

## Operate / roll back
Revert PR #257. Read-only, nothing to migrate or clean up. Query cost grows with `conversation_sessions`. Per-tenant counts use the `tenant_id` index; the platform-wide all-time count and the `created_at` windows have no dedicated `created_at` index and scan the table. That is acceptable at current volume and is the first thing to check (`EXPLAIN ANALYZE`) if these endpoints get slow. Watch for `platform ... failed` log lines (each carries the exception).

## Follow-ups
- `GET /platform/tenants` still returns no capabilities; the dashboard merges `/tenants/insights` instead. Folding capabilities into the list would remove the second call.
- The connections list is capped at 200 and tenants at 1000 with no pagination; add paging if the platform outgrows that.
- If conversation tables get large, add a time-bounded index or a daily rollup table for the platform-wide windows.
- `capabilities` is the stored row, not the entitlement-resolved view (a promotional grant is not reflected). Revisit if admins need the effective view.
