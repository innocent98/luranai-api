# SOP — Renderer on STAGING: compose service, deploy script, smoke seed

**Status:** Built, PR to `develop` (not merged) · `feature/renderer-staging-compose` · 2026-12-19
**Pair:** renderer repo `luran-sites`, `feature/renderer-staging-deploy` (image, edge nginx, boot check, smoke). Owner runbook: `luran-sites/docs/runbook/renderer-staging.md`; its SOP: `docs/sop/renderer-staging-deploy.md` there.

## What shipped
The staging side of running the multi-tenant sites renderer next to the API: a compose override, a guarded deploy script, and an idempotent script that seeds two smoke sites. No migration, no app code, no env-file change. `SITE_BUILDER_ENABLED` is untouched (off). Nothing is deployed by this PR.

## Why
The renderer was merged but could not run anywhere. Staging needed a service definition that follows the WhatsApp sidecar precedent, a safe way to roll it forward and back, and published/suspended test sites to prove the public path while the builder stays off.

## How (decisions)

| Decision | Choice | Rejected |
|---|---|---|
| Layout | override file `docker-compose.renderer.yml` layered on `docker-compose.prod.yml`, container `${COMPOSE_PROJECT_NAME}_renderer` | |
| Network | its **own** bridge `luran_staging_renderer_net` (external in compose), shared with `api` (alias `api`) and nothing else. The script creates it, runs `docker network connect --alias api` (no API restart) and **fails if any other container is on it**. CD runs `deploy_renderer_staging.sh --attach-if-exists` after every staging deploy, because recreating the API drops the attachment | the default network: the renderer is the internet-facing part and redis and qdrant there have no password (security review finding); declaring the network on `api` in the base file: changes the base stack |
| Exposure | `127.0.0.1:${RENDERER_PORT:-3100}:3000` only; the public edge is host nginx | public port |
| Limits | 512 MB (swap off), 1 CPU, 256 pids, `oom_score_adj 500` (renderer dies before the API or DB), read-only root with tmpfs for `/tmp` and the two ISR cache dirs (uid 1000), all capabilities dropped, no-new-privileges | |
| Image | `RENDERER_IMAGE` is required. The script accepts ONLY `^ghcr.io/innocent98/luran-sites:sha-[0-9a-f]{7,40}$` or `ghcr.io/innocent98/luran-sites@sha256:<64 hex>` (the digest CI prints for the tested bytes), and refuses anything else, including any argument starting with `-`, before it runs anything; the file that records the previous image is validated the same way on `--rollback`. Every compose call pins `-p luran_staging`. Each deploy appends time, image and registry digest to `.renderer-deploys.log` | floating tags; a free-form image argument |
| Secrets | **no new names.** `.env.renderer` (mode 600) is derived from `.env` on each run: key = first entry of `SITE_RENDERER_KEYS`, purge secret = `SITE_RENDERER_REVALIDATE_SECRET`, domain = `SITES_BASE_DOMAIN`. The script checks length 32+, key differs from secret, valid hostname, not `beyrictech.com` | a second copy of the secrets |
| Roll-out | by script, **not CD** (the image is built by another repo and the VPS cannot pull a private repo's CI artifacts); CD only copies the files | CD deploy of the renderer |
| Smoke data | `scripts/seed_staging_renderer_smoke.py` writes a tenant and two sites (`smoke-live` published with an `enquiry` collection, `smoke-suspended` suspended for abuse) straight to the database, so the builder switch stays off. Refuses production and an empty sites domain | enabling the builder to create them |

## What's involved
- `docker-compose.renderer.yml` (new)
- `scripts/deploy_renderer_staging.sh` (new): `<image>`, `--rollback`, `--stop`, `--status`. Guards (project `luran_staging`, `luran_staging_api` running), derives `.env.renderer`, records the previous image in `.renderer-previous-image`, `up -d --no-deps renderer`, waits healthy, rolls back or stops on failure and prints the renderer's log, checks API to renderer (`/api/health`) and renderer to API (by-host lookup with its key: 404 or 200 fine, 401 means the key is not in `SITE_RENDERER_KEYS`), prunes old images (never one a container uses, never the one in `.renderer-previous-image`, which may be a tagless digest-pulled image)
- `scripts/seed_staging_renderer_smoke.py` (new), run as `docker exec -i luran_staging_api python - < scripts/seed_staging_renderer_smoke.py`. The guard is an **allowlist**: only `ENVIRONMENT=staging` (anything else, including `production`, empty, `test`, a typo, is refused), `SITES_BASE_DOMAIN` set and never `beyrictech.com`
- `scripts/check_smoke_client_ip.py` (new, read-only): `docker exec -i luran_staging_api python - --expect-ip <caller's public IPv4> < scripts/check_smoke_client_ip.py`. Hashes the caller's address exactly as the API does (`ip_hash`) and requires every `smoke-live` entry of the last 30 minutes to carry that hash and none to carry the hash of loopback, the container's own address, its default gateway (the Docker bridge) or any `--not-ip`. Prints counts and 8-character hash prefixes, never an address. The renderer repo's `deploy/smoke-staging.sh` runs it over ssh as check F: the forged-header check alone cannot tell the visitor's address from the edge's, because an edge passing its own address still rate-limits
- `.github/workflows/cd.yml`: staging "Copy files" list gains the three files above; one new step re-attaches the API to the renderer network after the API deploy (warns, never fails the deploy; a no-op until the first renderer deploy). Production untouched
- Tests: `tests/deploy/test_deploy_renderer_staging.py` (31, stub `docker` on PATH: network rules, the image allowlist, project pinning, rollback-image protection, digest log), `tests/site_builder/test_check_smoke_client_ip.py` (5, the verdict), seed guard tests (allowlist parametrised), `tests/site_builder/test_staging_smoke_seed.py` (4; two need Postgres, so they run in CI only)

## Verification
- Local: `bash -n`, the 31 deploy-script tests, the 2 pure seed tests, `docker compose config` renders (and errors without `RENDERER_IMAGE`, by design), `cd.yml` parses. Bug found by the stub test: `grep` under `pipefail` made the first deploy on a clean host exit 1.
- CI: DB-backed seed tests, the rest of the suite.
- Not verified here (needs the VPS): real memory headroom, the real API round trip. First run is the owner's runbook, Step 8.

## Operate / roll back
`bash scripts/deploy_renderer_staging.sh ghcr.io/innocent98/luran-sites:sha-<short>`; `--rollback`; `--stop`; `--status`; `--attach-if-exists` (all in `/opt/luran`). After a manual `docker compose up -d` that recreates the API, run `--attach-if-exists`, or the sites answer 503 until you do. To remove the isolation network entirely: `--stop`, then `docker network rm luran_staging_renderer_net`. The API is never restarted by it. Reverting the PR removes the files; a running renderer container stays until `--stop`.

## Env variable NAMES that must change (owner's word needed; values never written here)
`SITES_BASE_DOMAIN` (`staging-sites.luranai.com`), `SITE_RENDERER_KEYS` (`openssl rand -hex 32`), `SITE_RENDERER_REVALIDATE_SECRET` (`openssl rand -hex 32`, different), `SITE_RENDERER_REVALIDATE_URL` (`http://renderer:3000/api/revalidate`). Optional overrides: `RENDERER_API_BASE`, `RENDERER_PORT`, `RENDERER_WIDGET_ENV`, `RENDERER_WIDGET_API_BASE`, `RENDERER_WIDGET_ORIGINS`.

## Follow-ups
- The vendored site contract lacks the `form` section type (`scripts/sync_site_contract.py`).
- Preview env passthrough with dashboard wave 2.
- One renderer instance until a shared ISR cache exists.
- A production variant (own sites domain, TLS, CD or a dispatch workflow) is a separate piece of work.
- **Alert on the re-attach warning.** CD's step "Re-attach API to the renderer network (staging)" never fails the deploy; it prints `WARNING: could not re-attach the API to the renderer network` instead. If that line appears, the sites answer 503 (and the API's purges fail) until `bash scripts/deploy_renderer_staging.sh --attach-if-exists` is run on the VPS. Someone should be told: add an alert on that log line (or turn the `|| echo` into a failing step once the renderer is in daily use).
- The API's keyed `ip_hash` is the only stored form of a visitor's address; check F compares hashes, so no raw address is read or printed.
