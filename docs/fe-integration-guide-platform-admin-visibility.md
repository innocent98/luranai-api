# FE integration guide: platform-admin visibility (conversations, WhatsApp capacity, per-tenant capabilities)

Backend branch: `feature/admin-visibility` (PR to `develop`). SOP: `docs/sop/platform_admin_visibility_backend.md`.

**Every JSON body below is pasted from `docs/captures/platform-admin-visibility/` (one file per call).** The captures were taken against the real FastAPI app (uvicorn, `ENVIRONMENT=test`) on a scratch Postgres seeded with four fake tenants. Reproduce with the commands in that folder's `README.md`. Trims are marked with a `// ...` line; nothing was edited or tidied. Anything that could not be exercised live is marked **NOT LIVE** with where its shape came from.

**Placeholders:** all ids (`00000000-0000-4000-8000-...`), tenant names (`Example Tenant ...`) and e-mail addresses are obviously fake seed values, not real data. Timestamps are real capture times. Counts are specific to the seed; do not treat them as expectations.

**Capture environment (differs from prod):** `WHATSAPP_MAX_CONNECTIONS=8` (the code default is 3) and `WHATSAPP_ENABLED=true`, so the capacity numbers below are from that setting. Read `capacity.max_connections` and `capacity.enabled` from the response, never hard-code them.

## 1. What this is

The platform admin (super-admin dashboard) could not see how many AI conversations the platform or a tenant produces, which tenant has which capability, or how full WhatsApp is. Four read-only endpoints answer that. They never write anything. A fifth endpoint (section 6) is the one write: it clears a tenant's manual capability overrides.

**"A conversation" is one conversation session** (the same definition as the existing `GET /platform/analytics/usage` numbers).

**Windows are whole UTC calendar days that end today, inclusive.** `days=30` means today plus the 29 days before it, so `totals.last_30d == total` when `days=30`, and the `daily` series sums to `total`. A conversation just after UTC midnight counts in the new day, not the old one. Show dates as UTC dates (do not re-bucket them into the viewer's time zone).

| Endpoint | Who may call it | Rate limit (from the code, **NOT LIVE**) |
|---|---|---|
| `GET /api/v1/platform/analytics/conversations?days=30` | any platform admin (`ADMIN` or `SUPER_ADMIN`) | 100 requests per minute per admin |
| `GET /api/v1/platform/analytics/whatsapp` | any platform admin | 100 requests per minute per admin |
| `GET /api/v1/platform/tenants/insights?days=30` | `SUPER_ADMIN` only | 60 requests per minute per admin (shared with the other `/platform/tenants` routes) |
| `GET /api/v1/platform/tenants/{tenant_id}/activity?days=30` | `SUPER_ADMIN` only | 60 requests per minute per admin (shared with the other `/platform/tenants` routes) |

Auth is the same as every other platform route: the platform-admin JWT as `Authorization: Bearer <token>` (or the `access_token` cookie). `days` is an integer 1 to 365, default 30.

## 2. `GET /platform/analytics/conversations?days=30`

Status HTTP 200. Capture `01_conversations_30d.json` (`daily` trimmed):

```json
{
    "days": 30,
    "generated_at": "2026-11-15T17:51:28.017887Z",
    "total": 14,
    "previous_period_total": 4,
    "change_pct": 250.0,
    "totals": {
        "last_7d": 9,
        "last_30d": 14,
        "last_90d": 19,
        "all_time": 19
    },
    "by_source": [
        {
            "source": "widget",
            "count": 8
        },
        {
            "source": "whatsapp",
            "count": 2
        },
        {
            "source": "direct",
            "count": 1
        },
        {
            "source": "explore_browse",
            "count": 1
        },
        {
            "source": "explore_search",
            "count": 1
        },
        {
            "source": "unknown",
            "count": 1
        }
    ],
    "daily": [
        {
            "date": "2026-10-17",
            "count": 0
        },
        {
            "date": "2026-10-18",
            "count": 0
        },
        // ... 26 more entries omitted (full list in 01_conversations_30d.json) ...,
        {
            "date": "2026-11-14",
            "count": 2
        },
        {
            "date": "2026-11-15",
            "count": 2
        }
    ],
    "top_tenants": [
        {
            "tenant_id": "00000000-0000-4000-8000-000000000a01",
            "tenant_name": "Example Tenant Alpha",
            "count": 11
        },
        {
            "tenant_id": "00000000-0000-4000-8000-000000000a02",
            "tenant_name": "Example Tenant Bravo",
            "count": 3
        }
    ]
}
```

Field notes:
* `daily` has exactly `days` entries, oldest first, zero-filled. `date` is a `YYYY-MM-DD` UTC date.
* `by_source` is sorted by count descending. A conversation with no source is reported as `"unknown"`. Sources seen live: `widget`, `whatsapp`, `direct`, `explore_browse`, `explore_search`, `unknown`. Treat the set as open (new sources can appear); render any string.
* `top_tenants` is the top 10 inside the window only, sorted by count descending.
* `change_pct` compares `total` with `previous_period_total` (the `days` days immediately before the window), rounded to one decimal, and can be negative. It is `null` when the previous period is empty (cannot divide by zero): show "n/a" or "new", never "0%" or "Infinity". The `null` case is covered by an automated test (`test_change_pct_is_null_when_the_previous_period_is_empty`) but was **NOT LIVE** in the captures (the seed always had a previous period). `change_pct: 0.0` (equal periods) was seen live in `10_plain_admin_conversations_ok.json`.
* `totals` does not depend on `days` (always 7 / 30 / 90 days / all time, ending today).
* `tenant_name` is the tenant's display name.

A 7-day capture is in `02_conversations_7d.json` (`total` 9, `previous_period_total` 2, `change_pct` 350.0, 7 `daily` entries).

## 3. `GET /platform/analytics/whatsapp`

Status HTTP 200. Capture `03_whatsapp.json` (`connections` trimmed):

```json
{
    "generated_at": "2026-11-15T17:51:28.385736Z",
    "capacity": {
        "max_connections": 8,
        "live": 4,
        "connected": 3,
        "utilization_pct": 50.0,
        "alert_percent": 80,
        "enabled": true
    },
    "by_status": {
        "connected": 3,
        "awaiting_pair": 1,
        "connecting": 0,
        "reconnecting": 0,
        "logged_out": 1,
        "failed": 1
    },
    "tenants_with_access": 2,
    "tenants_connected": 2,
    "connections": [
        {
            "connection_id": "00000000-0000-4000-8000-000000000e04",
            "label": null,
            "status": "failed",
            "ai_enabled": true,
            "last_connected_at": null,
            "last_disconnect_at": "2026-11-15T17:40:21.469071Z",
            "last_disconnect_reason": "sidecar_error",
            "created_at": "2026-11-15T17:40:21.469073Z",
            "tenant_id": "00000000-0000-4000-8000-000000000a01",
            "tenant_name": "Example Tenant Alpha"
        },
        {
            "connection_id": "00000000-0000-4000-8000-000000000e03",
            "label": "Second shop",
            "status": "awaiting_pair",
            "ai_enabled": true,
            "last_connected_at": null,
            "last_disconnect_at": null,
            "last_disconnect_reason": null,
            "created_at": "2026-11-15T17:30:21.468638Z",
            "tenant_id": "00000000-0000-4000-8000-000000000a01",
            "tenant_name": "Example Tenant Alpha"
        },
        // ... 4 more entries omitted (full list in 03_whatsapp.json) ...
    ]
}
```

Field notes:
* **`capacity.live` is the number that counts against the platform limit.** It is the connections in status `awaiting_pair`, `connecting`, `connected` or `reconnecting` (exactly the set the capacity guard counts when it refuses a new number). `connected` is only those fully connected. `failed` and `logged_out` do not count.
* `capacity.utilization_pct` is `live / max_connections * 100`, one decimal. It is `0.0` when `max_connections` is 0 (no division by zero; the zero-limit case is covered by an automated test, **NOT LIVE**). It can exceed 100 if the limit is lowered below the current live count.
* `capacity.alert_percent` is the percent at which operators are e-mailed. `capacity.enabled` is whether WhatsApp is switched on for the platform at all.
* `by_status` always has all six keys, with `0` for an empty status.
* `tenants_with_access` counts tenants whose stored `can_use_whatsapp` is true. `tenants_connected` counts distinct tenants with at least one `connected` number.
* `connections` is newest first, at most 200 items (so for a platform with more than 200 numbers the list is not complete; the counts above are always complete). `label` can be `null`. `last_disconnect_reason` is a short machine code (`logged_out`, `sidecar_error` seen live). Phone numbers, hashes and session keys are never returned.
* All timestamps are UTC with a `Z` suffix.

**UX instruction:** when `live >= max_connections` the platform refuses new numbers (tenants get an error). Show a clear "capacity reached" state at 100% and a warning at or above `alert_percent`. If `capacity.enabled` is `false`, say WhatsApp is switched off platform-wide instead of showing an empty gauge as healthy.

## 4. `GET /platform/tenants/insights?days=30`

Status HTTP 200. Returns a JSON **array**, one row per tenant (newest tenant first, capped at 1000). `tenant_id` is the join key to `GET /platform/tenants`. This call replaces the blank capabilities in the tenant details modal: `GET /platform/tenants` itself still returns no capabilities.

Capture `04_tenants_insights.json`, first row (a Growth-plan tenant with conversations, WhatsApp numbers, users, sources and tickets; `capabilities` shortened here and shown in full below):

```json
{
    "tenant_id": "00000000-0000-4000-8000-000000000a01",
    "conversations_7d": 7,
    "conversations_30d": 11,
    "conversations_90d": 15,
    "conversations_total": 15,
    "conversations_in_window": 11,
    "last_conversation_at": "2026-11-15T12:00:00Z",
    "whatsapp_connected": 2,
    "whatsapp_live": 3,
    "whatsapp_total": 4,
    "whatsapp_limit": 5,
    "can_use_whatsapp": true,
    "team_members": 2,
    "knowledge_sources": 2,
    "open_tickets": 2,
    "capabilities": { ...see the full capabilities object below... },
    "override_fields": []
}
```

The same row's full `capabilities` object (the same shape as `TenantCapabilitiesResponse`, the body of `PUT /platform/tenants/{id}/capabilities`), verbatim:

```json
{
    "can_create_tickets": true,
    "can_access_analytics": true,
    "can_upload_knowledge": true,
    "max_knowledge_mb": 500,
    "max_conversations_per_month": 10000,
    "max_knowledge_sources": 100,
    "can_use_url_sources": true,
    "max_team_members": 20,
    "max_automation_actions": 40,
    "max_automation_executions_per_month": 25000,
    "can_use_ai_chat_automation": true,
    "can_use_lookup_chains": true,
    "can_use_webhooks": true,
    "max_flows": 25,
    "max_webhooks_per_flow": 10,
    "can_use_voice": false,
    "max_voice_minutes_per_month": null,
    "can_use_screen_recording": true,
    "max_audit_pages_per_crawl": 500,
    "max_audits_per_month": 30,
    "max_kb_writer_turns_per_month": 600,
    "can_use_sales_close": true,
    "can_use_crm_notifications": true,
    "can_export_ratings": true,
    "can_use_whatsapp": true,
    "max_whatsapp_numbers": 5,
    "max_offerings": 2000,
    "max_offering_images": 8,
    "id": "00000000-0000-4000-8000-000000000c01",
    "tenant_id": "00000000-0000-4000-8000-000000000a01",
    "created_at": "2026-11-15T18:50:21.444309+01:00",
    "updated_at": "2026-11-15T18:50:21.444309+01:00"
}
```

Second row, a Lite tenant (`capabilities` omitted here; same shape):

```json
{
    "tenant_id": "00000000-0000-4000-8000-000000000a02",
    "conversations_7d": 2,
    "conversations_30d": 3,
    "conversations_90d": 4,
    "conversations_total": 4,
    "conversations_in_window": 3,
    "last_conversation_at": "2026-11-14T12:00:00Z",
    "whatsapp_connected": 1,
    "whatsapp_live": 1,
    "whatsapp_total": 2,
    "whatsapp_limit": 1,
    "can_use_whatsapp": true,
    "team_members": 0,
    "knowledge_sources": 0,
    "open_tickets": 0,
    "override_fields": []
}
```

Third row, a tenant whose WhatsApp access an admin switched **off** by hand (note `whatsapp_limit` is still 1, and `override_fields` lists the edited field; `capabilities` omitted here):

```json
{
    "tenant_id": "00000000-0000-4000-8000-000000000a03",
    "conversations_7d": 0,
    "conversations_30d": 0,
    "conversations_90d": 0,
    "conversations_total": 0,
    "conversations_in_window": 0,
    "last_conversation_at": null,
    "whatsapp_connected": 0,
    "whatsapp_live": 0,
    "whatsapp_total": 0,
    "whatsapp_limit": 1,
    "can_use_whatsapp": false,
    "team_members": 0,
    "knowledge_sources": 0,
    "open_tickets": 0,
    "override_fields": [
        "can_use_whatsapp"
    ]
}
```

Fourth row, a tenant with **no capabilities row** (`capabilities` is `null`). Seeded artificially to prove the shape; real tenants always get a capabilities row, so expect this only for broken or legacy data:

```json
{
    "tenant_id": "00000000-0000-4000-8000-000000000a04",
    "conversations_7d": 0,
    "conversations_30d": 0,
    "conversations_90d": 0,
    "conversations_total": 0,
    "conversations_in_window": 0,
    "last_conversation_at": null,
    "whatsapp_connected": 0,
    "whatsapp_live": 0,
    "whatsapp_total": 0,
    "whatsapp_limit": null,
    "can_use_whatsapp": false,
    "team_members": 0,
    "knowledge_sources": 0,
    "open_tickets": 0,
    "capabilities": null,
    "override_fields": []
}
```

Field notes and traps:
* `capabilities` can be `null`. Render "Capabilities not available" with a retry, never a blank panel. When it is `null`, `can_use_whatsapp` is `false`, `whatsapp_limit` is `null` and `override_fields` is `[]`.
* **`whatsapp_limit` is only meaningful while `can_use_whatsapp` is `true`.** The third row shows `whatsapp_limit: 1` with `can_use_whatsapp: false`: the tenant cannot connect any number. When `can_use_whatsapp` is `true`, `whatsapp_limit: null` means unlimited (Enterprise); this null-means-unlimited case was **NOT LIVE** in the captures (no Enterprise tenant was seeded), its source is the model comment on `max_whatsapp_numbers` ("null = unlimited").
* `can_use_whatsapp` and `whatsapp_limit` are the tenant's **stored** capabilities (the plan values copied onto the tenant plus any admin override). They are the same values that the `capabilities` object shows.
* `override_fields` lists capability fields an admin edited by hand (they survive plan changes). Show a "custom" marker on those fields. Sorted alphabetically.
* `conversations_7d/30d/90d` and `conversations_total` do not depend on `days`; only `conversations_in_window` does. `last_conversation_at` is `null` when the tenant has never had one.
* `whatsapp_live` counts the same statuses as `capacity.live` in section 3; `whatsapp_total` counts every connection of the tenant, whatever its status.
* `team_members` is **active** users only. `knowledge_sources` is **active** sources only (not processing, failed or inactive ones). `open_tickets` is tickets that are open, in progress or missed (resolved and closed are excluded).

## 5. `GET /platform/tenants/{tenant_id}/activity?days=30`

Status HTTP 200. Capture `05_tenant_activity.json` (`daily` and `whatsapp_connections` trimmed):

```json
{
    "tenant_id": "00000000-0000-4000-8000-000000000a01",
    "days": 30,
    "total": 11,
    "daily": [
        {
            "date": "2026-10-17",
            "count": 0
        },
        {
            "date": "2026-10-18",
            "count": 0
        },
        // ... 26 more entries omitted (full list in 05_tenant_activity.json) ...,
        {
            "date": "2026-11-14",
            "count": 1
        },
        {
            "date": "2026-11-15",
            "count": 2
        }
    ],
    "by_source": [
        {
            "source": "widget",
            "count": 6
        },
        {
            "source": "whatsapp",
            "count": 2
        },
        {
            "source": "explore_browse",
            "count": 1
        },
        {
            "source": "explore_search",
            "count": 1
        },
        {
            "source": "unknown",
            "count": 1
        }
    ],
    "whatsapp_connections": [
        {
            "connection_id": "00000000-0000-4000-8000-000000000e04",
            "label": null,
            "status": "failed",
            "ai_enabled": true,
            "last_connected_at": null,
            "last_disconnect_at": "2026-11-15T17:40:21.469071Z",
            "last_disconnect_reason": "sidecar_error",
            "created_at": "2026-11-15T17:40:21.469073Z"
        },
        {
            "connection_id": "00000000-0000-4000-8000-000000000e03",
            "label": "Second shop",
            "status": "awaiting_pair",
            "ai_enabled": true,
            "last_connected_at": null,
            "last_disconnect_at": null,
            "last_disconnect_reason": null,
            "created_at": "2026-11-15T17:30:21.468638Z"
        },
        // ... 2 more entries omitted ...
    ]
}
```

Field notes:
* `daily` and `by_source` have the same meaning as in section 2, scoped to one tenant.
* **Nesting trap:** the items in `whatsapp_connections` here have **no** `tenant_id` or `tenant_name` (the tenant is the URL). The same item in `GET /platform/analytics/whatsapp` **does** have them (see section 3). Do not share a type that requires them.
* `whatsapp_connections` is newest first, at most 200, never contains phone numbers.
* An unknown tenant id answers 404 `"Tenant not found"` (section 7).

## 6. `POST /platform/tenants/{tenant_id}/capabilities/reset-overrides`

Backend branch: `feature/admin-reset-overrides` (PR to `develop`). SOP: `docs/sop/platform_admin_reset_overrides.md`. Captures `12` to `21` in `docs/captures/platform-admin-visibility/`, taken 2026-11-15 against the real app (uvicorn, `ENVIRONMENT=test`) on a scratch Postgres, tenant "Example Tenant Charlie" (lite plan, id `00000000-0000-4000-8000-000000000a03`, a fake seed id).

### What it is, in the FE's terms
Saving a capability in Manage Companies pins that field to the admin's value (a "manual override"): from then on a plan change no longer reaches the tenant for that field. This endpoint **un-pins** fields so the tenant follows its plan again. The cleared fields get the tenant's **current** plan values back immediately, and later plan changes flow to them.

* Auth: `SUPER_ADMIN` platform-admin JWT only (same as `PUT /tenants/{id}/capabilities`). Rate limit: the shared `/platform/tenants` limiter, 60 per minute per admin (from the code, **NOT LIVE**).
* Request body `{"fields": ["max_team_members", ...] | null}`. `null`, `{}` or no body at all means "reset every override" (all three give the same result; no body and `{}` are covered by automated tests, `null` is live in capture `15`). A list resets only those keys. An empty list resets nothing. Unknown extra keys in the body are rejected with 422.
* Valid field names are the capability keys of `PUT /tenants/{id}/capabilities` (the keys in `capabilities` below, minus `id`, `tenant_id`, `created_at`, `updated_at`).
* Response always 200 with the same four keys. It is idempotent: a tenant with nothing to clear answers `cleared: []`.

### Response fields (and the nesting traps)

| Field | Meaning |
|---|---|
| `tenant_id` | string |
| `cleared` | the keys whose override was actually removed by this call (a key you named that was not overridden is **not** listed) |
| `override_fields` | the keys that are **still** overridden, sorted. Same meaning and ordering as `override_fields` on `GET /tenants/insights` rows |
| `capabilities` | the stored capabilities row **after** the reset, same shape as the `PUT` response. It has its own `tenant_id` and no `override_fields` |

Traps: `tenant_id` appears at the top level **and** inside `capabilities`. `override_fields` is only at the top level here, while on insights it sits next to `capabilities` in the row. Write `capabilities` straight into the insights cache for that tenant and set that row's `override_fields` from the top-level `override_fields`.

### Reset one field (`14_reset_subset`, HTTP 200)
Request: `{"fields": ["max_team_members"]}`. The tenant had been pinned to `max_team_members: 77`, `max_flows: 88`, `can_use_webhooks: true` by `PUT` (capture `12_setup_put_overrides`; WhatsApp was already pinned off). After the reset `max_team_members` is back to the lite plan value 3 and the other pins stay.
```json
{
    "tenant_id": "00000000-0000-4000-8000-000000000a03",
    "cleared": [
        "max_team_members"
    ],
    "override_fields": [
        "can_use_webhooks",
        "can_use_whatsapp",
        "max_flows"
    ],
    "capabilities": {
        // ... (the remaining capability fields and ids, same as in the PUT response)
        "max_team_members": 3,
        "can_use_webhooks": true,
        "max_flows": 88,
        "can_use_whatsapp": false,
        "tenant_id": "00000000-0000-4000-8000-000000000a03",
        "updated_at": "2026-11-15T20:44:40.238896Z"
    }
}
```

### Reset everything (`15_reset_all`, HTTP 200)
Request: `{"fields": null}`. The two remaining ordinary pins are cleared (`max_flows` 88 back to 3, `can_use_webhooks` true back to false). **`can_use_whatsapp` is deliberately NOT cleared**, see the UX note below.
```json
{
    "tenant_id": "00000000-0000-4000-8000-000000000a03",
    "cleared": [
        "can_use_webhooks",
        "max_flows"
    ],
    "override_fields": [
        "can_use_whatsapp"
    ],
    "capabilities": {
        // ... (the remaining capability fields and ids, same as in the PUT response)
        "max_team_members": 3,
        "can_use_webhooks": false,
        "max_flows": 3,
        "can_use_whatsapp": false,
        "tenant_id": "00000000-0000-4000-8000-000000000a03",
        "updated_at": "2026-11-15T20:44:40.270201Z"
    }
}
```

### Reset the WhatsApp revocation by naming it (`16_reset_named_revoked_field`, HTTP 200)
Request: `{"fields": ["can_use_whatsapp"]}`. `can_use_whatsapp` goes from false (revoked) back to the plan value true and `override_fields` is now empty.
```json
{
    "tenant_id": "00000000-0000-4000-8000-000000000a03",
    "cleared": [
        "can_use_whatsapp"
    ],
    "override_fields": [],
    "capabilities": {
        // ... (the remaining capability fields and ids, same as in the PUT response)
        "max_team_members": 3,
        "can_use_webhooks": false,
        "max_flows": 3,
        "can_use_whatsapp": true,
        "tenant_id": "00000000-0000-4000-8000-000000000a03",
        "updated_at": "2026-11-15T20:44:40.286648Z"
    }
}
```

### Nothing to reset (`17_reset_clean_noop`, HTTP 200)
Request `{"fields": null}` on the now-clean tenant: still 200, `cleared` is `[]`, `override_fields` is `[]`, `capabilities` unchanged. No audit row is written. Safe to call twice (double click).
```json
{
    "tenant_id": "00000000-0000-4000-8000-000000000a03",
    "cleared": [],
    "override_fields": [],
    "capabilities": {
        // ... (the remaining capability fields and ids, same as in the PUT response)
        "max_team_members": 3,
        "can_use_webhooks": false,
        "max_flows": 3,
        "can_use_whatsapp": true,
        "tenant_id": "00000000-0000-4000-8000-000000000a03",
        "updated_at": "2026-11-15T20:44:40.286648Z"
    }
}
```

### Errors (all verbatim, `detail` is always a plain string here)

| Case | Status | Body | Capture |
|---|---|---|---|
| A field name that is not a capability | HTTP 422 | `{"detail": "Unknown capability field(s): not_a_field"}` | `18_err_reset_unknown_field_422` |
| Unknown tenant | HTTP 404 | `{"detail": "Tenant not found"}` | `19_err_reset_tenant_404` |
| No token | HTTP 401 | `{"detail": "Could not validate credentials"}` | `20_err_reset_no_token_401` |
| `ADMIN` (not `SUPER_ADMIN`) | HTTP 403 | `{"detail": "Not enough permissions. Super admin access required."}` | `21_err_reset_plain_admin_403` |

* The 422 lists **every** unknown name, sorted and comma-separated (`Unknown capability field(s): a, b`); with `["max_team_members", "not_a_field"]` only `not_a_field` is named (live). Nothing is changed when any name is unknown. A non-UUID tenant id gives FastAPI's validation **array** 422 (see section 7), not this string.
* **NOT LIVE, shapes from the code and automated tests:** a tenant with no capabilities row answers 404 `{"detail": "Capabilities not found for tenant"}`; an audit or commit failure answers 500 `{"detail": "The overrides were not reset. Try again."}` (nothing is changed); a tenant-user token is rejected like a missing token; 429 as in section 7.

### UX consequences the FE must surface
* **A reset changes what the tenant can do right away.** Lowering a pinned limit or switching a pinned feature off to the plan value takes effect immediately for that tenant. The confirm dialog must say so ("this tenant goes back to the Lite plan values for these fields").
* **"Reset all" can leave `can_use_whatsapp` in `override_fields`.** If an admin switched WhatsApp **off** for a tenant (a revocation, for example for abuse), a bulk reset keeps it off so one click cannot switch it back on. After a bulk reset, trust `override_fields` from the response; if `can_use_whatsapp` is still listed, keep its "Reset to plan" button and explain it is an intentional switch-off that has to be cleared on its own (call with `fields: ["can_use_whatsapp"]`).
* **A promotional grant wins.** While a tenant has an active grant, the plan values restored are the granted tier's, not the tenant's own tier, exactly as the gates resolve it (automated test). When the grant ends, the existing expiry job reverts values as it already does.
* Do not render `cleared: []` as an error: it means there was nothing to clear.
* After success, replace the tenant's cached capabilities and `override_fields` with the response, then refetch the list/insights if other columns depend on them.

## 7. Errors the FE must handle

Every error here is a FastAPI `detail`, not the `{success:false,error:...}` envelope used by the tenant-facing routes. Bodies below are verbatim captures (long ones trimmed).

| Case | Status | Body (verbatim) | Capture |
|---|---|---|---|
| No / invalid token | HTTP 401 | see below | `08_err_no_token_401.json` |
| Platform admin with role `ADMIN` calls a `SUPER_ADMIN` route (`/tenants/insights`, `/tenants/{id}/activity`) | HTTP 403 | see below | `09_err_plain_admin_insights_403.json` |
| Unknown tenant id on `/activity` | HTTP 404 | see below | `06_err_activity_404.json` |
| `days` outside 1..365 | HTTP 422 | see below | `07_err_days_422.json` |
| Tenant id that is not a UUID | HTTP 422 | see below | `11_err_activity_bad_uuid_422.json` |

401:
```json
{
    "detail": "Could not validate credentials"
}
```

403:
```json
{
    "detail": "Not enough permissions. Super admin access required."
}
```

404:
```json
{
    "detail": "Tenant not found"
}
```

422 (`days=0`; the `detail` is a FastAPI validation **array**, not a string, so do not render it as text):
```json
{
    "detail": [
        {
            "type": "greater_than_equal",
            "loc": [
                "query",
                "days"
            ],
            "msg": "Input should be greater than or equal to 1",
            "input": "0",
            "ctx": {
                "ge": 1
            }
        }
    ]
}
```

* A tenant (non-admin) token is rejected the same way as a missing token (401). That is covered by an automated test; the live capture used a missing token (**NOT LIVE** for the tenant-token variant).
* The `ADMIN` role can call both `/analytics/*` endpoints (live: `10_plain_admin_conversations_ok.json`, status HTTP 200) but not the two `/tenants/*` ones. If the dashboard is shown to `ADMIN` users, hide or soften the tenant-insight panels, or they will show 403.
* **500 (NOT LIVE):** an unexpected server failure returns a generic sentence and never exception text. Exact strings, from the route code and the automated test `test_service_failure_returns_a_generic_detail`: `{"detail": "Could not load conversation analytics. Please try again."}`, `"Could not load WhatsApp analytics. Please try again."`, `"Could not load tenant insights. Please try again."`, `"Could not load tenant activity. Please try again."`. Show a retry.
* **429 (NOT LIVE):** these routes sit behind the platform rate limiters (same ones as the existing platform routes). The 429 body was not exercised; handle 429 generically with a retry after a pause. The limits are 100 requests per minute (analytics) and 60 per minute (tenants routes, shared with the tenant list and edits) per admin, so do not fire one `/activity` call per table row.

## 8. Polling and caching guidance

None of these endpoints is real-time. Fetch on page open and on an explicit refresh. If the Platform Overview auto-refreshes, 60 seconds is plenty for the WhatsApp card (connection state changes come from the sidecar) and 5 minutes for conversation numbers. `insights` runs a fixed handful of GROUP BY queries for all tenants, so one call per page load is fine; do not call it once per row.

## 9. Verification table

| Behaviour | Verified |
|---|---|
| Four endpoints return the shapes pasted above | live (captures) |
| Conversation windows 7/30/90, previous period, `change_pct` value, zero-filled `daily`, `by_source` (null to `unknown`), `top_tenants` | live + automated tests |
| `change_pct` is `null` for an empty previous period | automated test only (**NOT LIVE**) |
| UTC day boundaries (00:00:00 counts in the new day, 23:59:59 in the old) | automated test only (**NOT LIVE**) |
| WhatsApp `by_status` six keys, `capacity.live` rule, tenants counts, newest-first | live + automated tests |
| `utilization_pct` with a zero limit | automated test only (**NOT LIVE**) |
| `capacity.live >= max_connections` (100%+) display | not exercised (live seed was at 50%) |
| No phone number, hash or session key in any response | live (captures contain none) + automated test |
| Insights row fields, `override_fields`, `capabilities: null` row | live |
| `whatsapp_limit: null` for an unlimited plan | **NOT LIVE** (shape from the model) |
| `/tenants/insights` is not shadowed by `/tenants/{tenant_id}` | live (200 array) + automated test |
| Activity item has no tenant fields | live |
| 401, 403, 404, 422 bodies | live |
| Tenant-token 401 | automated test only (**NOT LIVE**) |
| 500 generic details, 429 body | **NOT LIVE** (500 by automated test; 429 not exercised) |
| More than 200 connections / 1000 tenants truncation | **NOT LIVE** (caps are in the code, not seeded) |
| `POST .../capabilities/reset-overrides`: reset one field, reset all (`fields: null`), reset a named WhatsApp revocation, clean-tenant no-op | live (captures `14` to `17`) + automated tests |
| Reset: bulk reset keeps a revoked `can_use_whatsapp` in `override_fields` | live (`15`) + automated test |
| Reset: 422 unknown field, 404 tenant, 401, 403 bodies | live (`18` to `21`) |
| Reset: omitted body and `{}` mean "all" | automated test only (**NOT LIVE**) |
| Reset: plan change after a reset flows to cleared fields and not to still-pinned ones | automated test only (**NOT LIVE**) |
| Reset: active promotional grant decides the restored values | automated test only (**NOT LIVE**) |
| Reset: audit row written once per effective reset, none for a no-op | automated test only (**NOT LIVE**; the audit log is not exposed in these captures) |
| Reset: 404 `Capabilities not found for tenant`, 500 body, tenant-token 401, 429 | **NOT LIVE** (from code; 404/401 also by automated test) |
