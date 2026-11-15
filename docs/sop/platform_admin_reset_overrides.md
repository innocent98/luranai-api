# SOP: Platform admin "reset capability overrides to plan"

## What shipped
Branch `feature/admin-reset-overrides` -> `develop` (**not merged**, the lead merges). One new route:

`POST /api/v1/platform/tenants/{tenant_id}/capabilities/reset-overrides` (super admin only, `platform_admin_rate_limit`), body `{"fields": [..] | null}`, response `{tenant_id, cleared, override_fields, capabilities}`.

FE contract with real captured bodies: `docs/fe-integration-guide-platform-admin-visibility.md` section 6 (captures `12` to `21` in `docs/captures/platform-admin-visibility/`). The UI is dashboard `feature/admin-reset-overrides-ui`. The existing `PUT /{tenant_id}/capabilities` is untouched.

## Why
Saving a field in Manage Companies writes it to `TenantCapabilities.override_flags`; a flagged field is skipped by every ordinary plan sync, so plan changes stop reaching that tenant. Before the dashboard fix (#146) every save flagged all ~26 keys, so existing tenants are frozen on whatever values they had. The owner needed an admin action to un-pin them before launch.

## How
| Decision | Choice | Alternative rejected |
|---|---|---|
| Where plan values come from | `entitlements.effective_tier()` (an active promotional grant's tier, else the tenant's own) + `_tier_values()`, the same resolution `get_entitlements` uses; `get_entitlements` now calls `effective_tier` too (behaviour identical) | `tenant.subscription_tier` alone: would disagree with the gates while a grant is active |
| How values are written | `entitlements.restore_plan_values()`: drop the flags first, then `apply_plan_to_capabilities(..., respect_overrides=True)` for exactly those keys, the single writer every tier sync uses | a second copy of the plan-to-column mapping; `respect_overrides=False` (it would write every plan field, not only the cleared ones) |
| What counts as cleared | keys that were actually flagged (truthy, as `override_fields` on insights reads them); naming a clean key is a no-op for that key, so a repeat call returns `cleared: []` | re-writing plan values onto un-flagged fields (they already follow the plan) |
| Bulk reset and revocations | `fields: null` skips a revoked `can_use_whatsapp` (flagged and stored False), mirroring `REVOCATION_FIELDS` in `apply_plan_to_capabilities`; it stays in `override_fields`. Naming `can_use_whatsapp` clears it | letting one click re-enable a tenant that was switched off for abuse (**this is a small deviation from "null = clear ALL"**, flagged to the lead) |
| Field validation | names must be in `TenantCapabilitiesUpdate.model_fields` (the keys the PUT can pin), checked before any write; 422 `Unknown capability field(s): a, b` | validating against the plan columns only (some pinnable keys are not plan columns) |
| Audit | `EnhancedAuditService.log_action` (the mechanism used by marketer, currency and enterprise admin changes) with `action=reset_capability_overrides`, `target_type=tenant_capabilities`, `metadata={cleared, scope}`; one row per effective reset, none for a no-op. `log_action` commits, so reset and audit land in one commit; a failure rolls back and answers a generic 500. The PUT does not audit; that is unchanged | app-logger only |

## What's involved
| Path | Change |
|---|---|
| `app/services/entitlements.py` | `effective_tier`, `restore_plan_values`, `revoked_override_fields`; `get_entitlements` uses `effective_tier` |
| `app/services/tenant_service.py` | `TenantService.reset_capability_overrides`, `UnknownCapabilityFieldsError`, `CapabilityResetNotSavedError` |
| `app/schemas/tenant.py` | `TenantCapabilitiesResetRequest` (`extra="forbid"`), `TenantCapabilitiesResetResponse` |
| `app/api/v1/endpoints/platform/tenants.py` | the route, with readable 404 / 422 / 500 `detail` strings (no exception text) |
| `tests/api/v1/platform/test_reset_capability_overrides.py` | 17 tests on real Postgres rows |
| `docs/fe-integration-guide-platform-admin-visibility.md`, `docs/captures/platform-admin-visibility/12..21` | FE contract |

No migration, no config, no new dependency.

## Verification
* New file: 17 tests, all on seeded rows through the real endpoints: clear all (`null`, omitted body), clear subset, naming a clean key, 422 (every unknown name, nothing changed), 404 tenant, 404 no capabilities row, 401, tenant token, 403 plain admin, idempotent no-op (twice, no audit row), a plan change after the reset flows to the cleared field and not to a still-pinned one (and, before the reset, did not), active promotional grant decides the restored values (resolver agrees), bulk reset keeps a revoked WhatsApp while naming it clears it, audit row content.
* `tests/entitlements/test_resolver.py` (36 tests) passes after the `effective_tier` refactor. `ruff check app/` and `black --check app/` clean (project toolchain, ruff 0.8.6 / black 24.10.0). The full suite runs in CI only.
* Live: the endpoint was called on the running app against a scratch Postgres, captures `12` to `21`.

## Operate / roll back
* Use: `POST` with `{"fields": null}` to un-pin everything (except a revoked WhatsApp), or a list of keys. Effects are immediate for that tenant; the previous pinned values are not kept (the audit row lists the cleared keys, not their old values).
* Roll back: revert the PR; nothing else depends on it. To undo one tenant's reset, re-save the values with `PUT /{tenant_id}/capabilities`.
* Audit rows: `GET /api/v1/platform/audit/logs?action=reset_capability_overrides&tenant_id=<id>`.

## Follow-ups
* The audit row records which keys were cleared but not their previous values; add `previous_values` if admins need to undo from the log.
* `PUT /{tenant_id}/capabilities` still writes no audit row.
* `capabilities` in the response is the stored row, not the entitlement-resolved view (same as `GET /tenants/insights`); the two agree for plan fields right after a reset.
