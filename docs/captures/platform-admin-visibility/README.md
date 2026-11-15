# Captures: platform-admin visibility

Real responses from the four endpoints, taken 2026-11-15 against the FastAPI app (uvicorn,
`ENVIRONMENT=test`) on a scratch Postgres with four fake tenants. Each call has a `.json` body and a
`.status` file. The guide `docs/fe-integration-guide-platform-admin-visibility.md` pastes these files.

| File | Call |
|---|---|
| `01_conversations_30d` / `02_conversations_7d` | `GET /api/v1/platform/analytics/conversations?days=30` / `?days=7` |
| `03_whatsapp` | `GET /api/v1/platform/analytics/whatsapp` |
| `04_tenants_insights` | `GET /api/v1/platform/tenants/insights?days=30` |
| `05_tenant_activity` | `GET /api/v1/platform/tenants/00000000-0000-4000-8000-000000000a01/activity?days=30` |
| `06`, `07`, `08`, `09`, `11` | error cases (404, 422, 401, 403, 422) |
| `10_plain_admin_conversations_ok` | an `ADMIN` (not `SUPER_ADMIN`) platform admin on an analytics route |

| `12` to `21` | `reset-overrides` (2026-11-15, same seed, tenant `...a03`): `12` PUT that creates overrides, `13` insights before the reset, `14` reset one field, `15` reset all, `16` reset the named WhatsApp revocation, `17` clean no-op, `18` to `21` errors (422, 404, 401, 403) |

All ids are fake (`00000000-0000-4000-8000-...`); names are `Example Tenant ...`.
The server ran with `WHATSAPP_ENABLED=true` and `WHATSAPP_MAX_CONNECTIONS=8` (code default is 3).

## Reproduce

1. A scratch Postgres with the schema (`Base.metadata.create_all` or `alembic upgrade head`) and a scratch Redis.
2. Seed (refuses non-local databases): `python scripts/seed_platform_visibility_captures.py <dir>` writes `super.tok` and `plain.tok` into `<dir>`.
3. Start the app: `uvicorn app.main:app --port 58001`.
4. Call each endpoint with `curl -H "Authorization: Bearer $(cat <dir>/super.tok)" <url>` (the `plain.tok` token for files `09` and `10`, no header for `08`) and pretty-print with `python -m json.tool`.

Counts depend on the seed day (conversations are seeded relative to "today").

### Reset-overrides captures (12 to 21)

Run in this order on a freshly seeded database (the calls change the tenant): `PUT /api/v1/platform/tenants/<a03>/capabilities` with `{"max_team_members":77,"max_flows":88,"can_use_webhooks":true}`, then `POST /api/v1/platform/tenants/<a03>/capabilities/reset-overrides` with the bodies shown in the guide. `ENCRYPTION_KEY` must be set (any throwaway Fernet key) for the seed script.
