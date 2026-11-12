# SOP: `WHATSAPP_ENABLED` is on by default in code, 2026-11-09

## What shipped
`WHATSAPP_ENABLED` in `app/core/config.py` now defaults to `True` (was `False`), plus a guard so a checkout with no sidecar behaves exactly as before. PR to `develop` (not merged; the lead promotes on the owner's word).

## Why
WhatsApp has been live in production since 2026-10-30 (enabled through the encrypted prod env). The code default was left off as a fail-safe; the owner decided on 2026-11-09 that it should be on in code too, so the knowledge docs that say "WhatsApp is on every plan" are true without depending on an env line. Access stays plan-driven (`can_use_whatsapp`, unchanged); this flag is only the global kill switch.

## How
| Decision | Why |
|---|---|
| Field default `True`, plus an `after` model validator `_whatsapp_default_needs_a_sidecar` | A bare `True` would make local dev and CI report `platform_available: true` and answer create calls with a sidecar error instead of the clean 403. |
| The validator sets the flag to `False` only when `WHATSAPP_ENABLED` is **not in `model_fields_set`** (not in env or `.env`) **and** `WHATSAPP_SIDECAR_URL` or `WHATSAPP_SIDECAR_TOKEN` is empty | An unset flag with no sidecar is "off" exactly like today. An explicit value, true or false, is never overridden: production and staging set it explicitly, and `WHATSAPP_ENABLED=false` is still the kill switch everywhere. |
| No change to any gate site, plan gating, CD, sidecar gates or env files | Out of scope; the gates all read `settings.WHATSAPP_ENABLED`, so the guard covers them at the source. |
| Rejected: gating every call site on `URL and TOKEN` | Eight call sites, and tests that monkeypatch the flag would all need sidecar settings too. |

Effective state by environment:
| Env | Flag in env | Sidecar URL+token | Effective |
|---|---|---|---|
| Production | `true` (encrypted env) | set | on (unchanged) |
| Staging | `true` (`prepare_staging_whatsapp_env.sh`, `generate_whatsapp_staging_secrets.sh`) | set | on (unchanged) |
| CI / `pytest` / fresh checkout | unset | unset | **off** (unchanged, thanks to the guard) |
| Local `.env` from `.env.example` | `false` | any | off (unchanged) |
| Any env with the sidecar configured and the flag unset | unset | set | **on (new)** |
| Any env | `false` | any | off (kill switch) |

## What's involved
* `app/core/config.py`: default, comment, `_whatsapp_default_needs_a_sidecar`, `model_validator` import.
* `tests/test_config_whatsapp_default.py` (new, 7 tests): field default, unset+sidecar on, unset without sidecar (or with half a sidecar) off, explicit false wins, explicit true honoured without a sidecar.
* `.env.example`: comment rewritten; the line stays `false` so a local checkout never reaches for a sidecar.
* Docs that stated the old default: `docs/sop/whatsapp_channel_backend.md`, `docs/sop/whatsapp_default_on.md`, `docs/fe-integration-guide-whatsapp-default-on.md`, `docs/deployment/prod-release-plan-2026-10.md` (historical note), `docs/checklist/master-checklist.md`.
* No existing test needed a change: every test that needs the flag off already sets it off explicitly (`monkeypatch.setattr(..., "WHATSAPP_ENABLED", False)`), and `tests/whatsapp/conftest.py` sets it on with a fake sidecar.

## Verification
| Check | Result |
|---|---|
| `ruff check app/`, `black --check app/` (project toolchain, ruff 0.8.6 / black 24.10.0) | clean |
| `pytest tests/whatsapp tests/entitlements tests/deploy tests/test_config_whatsapp_default.py tests/test_config_db_driver.py` on scratch Postgres 15 + Redis 7 | 730 passed |
| Full suite, e2e, integration | left to CI |
| Not exercised | a real boot of production or staging with the new default (both set the flag explicitly, so they do not depend on it) |

## Operate / roll back
* Kill switch unchanged: `WHATSAPP_ENABLED=false` in the env and redeploy (webhook 503, connections 403, inbound dropped, sender stops).
* Revert: revert the PR; production keeps working because its env sets the flag explicitly.

## Follow-ups
* `scripts/prepare_production_whatsapp_env.sh` decides its smoke `backend_mode` from the env line only (`truthy WHATSAPP_ENABLED`), so an env with the line removed reads as `disabled` there while the backend would now be on (when the sidecar is configured). Production keeps the explicit line, so nothing changes today; align the script if that line is ever dropped.
* `scripts/generate_whatsapp_production_secrets.sh` still writes `WHATSAPP_ENABLED=false` (it is for a first, dark production deploy and is no longer needed in production).
