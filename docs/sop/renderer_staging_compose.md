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
| Network | **Superseded 2026-12-23 (`docs/sop/staging-deploy-automation.md`).** Was: its own bridge `luran_staging_renderer_net`, made by the script, with `docker network connect --alias api`; every API recreate dropped the attachment. Now: `luran_staging_renderer_link`, declared in `docker-compose.prod.yml` on the `api` service (compose owns it, so any recreate keeps it), shared with the renderer (this file) and, since 2026-12-25, the `site_worker` (the job that POSTs cache purges to the renderer; also declared in `docker-compose.prod.yml`, see `site-worker-renderer-link.md`) and nothing else; the script refuses any other member and never creates the network by hand. `--attach-if-exists` is a repair command | the default network: the renderer is the internet-facing part and redis and qdrant there have no password (security review finding). Declaring the network on `api` in the base file was rejected here at first (it changes the base stack) and adopted later, because it is the only fix that works while `main`'s `cd.yml` is older than `develop`'s |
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
- Tests: `tests/deploy/test_deploy_renderer_staging.py` (49 since the preview cases, stub `docker` on PATH: network rules, the image allowlist, project pinning, rollback-image protection, digest log), `tests/site_builder/test_check_smoke_client_ip.py` (5, the verdict), seed guard tests (allowlist parametrised), `tests/site_builder/test_staging_smoke_seed.py` (4; two need Postgres, so they run in CI only)

## Verification
- Local: `bash -n`, the 49 deploy-script tests, the 2 pure seed tests, `docker compose config` renders (and errors without `RENDERER_IMAGE`, by design), `cd.yml` parses. Bug found by the stub test: `grep` under `pipefail` made the first deploy on a clean host exit 1.
- CI: DB-backed seed tests, the rest of the suite.
- Not verified here (needs the VPS): real memory headroom, the real API round trip. First run is the owner's runbook, Step 8.

## Operate / roll back
`bash scripts/deploy_renderer_staging.sh ghcr.io/innocent98/luran-sites:sha-<short>`; `--rollback`; `--stop`; `--status`; `--attach-if-exists` (all in `/opt/luran-staging`, the staging stack directory; the script itself is path-independent and only requires `COMPOSE_PROJECT_NAME=luran_staging` in `.env`). Since 2026-12-23 nothing has to be run after a recreate of the API: the link is part of its compose definition. `--attach-if-exists` only repairs (an API created before that change, or a renderer still on the old network).

**Until `develop` is promoted to `main`, CD does neither of these for you** (found live 2026-12-19, after #289 and #290 merged: CD copied only the old file list). `CD - Staging Gate and Deploy` is triggered by `workflow_run`, and GitHub runs a `workflow_run` workflow from the default branch, so the `cd.yml` change below (copy list + re-attach step) is dead until it reaches `main`. In the meantime: (1) copy the files by hand, from the backend repo root on a Mac: `scp docker-compose.renderer.yml <user>@<vps>:/opt/luran-staging/` and `scp scripts/deploy_renderer_staging.sh scripts/seed_staging_renderer_smoke.py scripts/check_smoke_client_ip.py <user>@<vps>:/opt/luran-staging/scripts/`; (2) after every staging CD deploy, which recreates the API and drops it off the renderer network, run `cd /opt/luran-staging && bash scripts/deploy_renderer_staging.sh --attach-if-exists`. The link is now part of the API's compose definition, so `--stop` plus `docker network rm` no longer removes it (compose would create it again); to drop it, delete the `networks:` stanzas in `docker-compose.prod.yml`. The API is never restarted by it. Reverting the PR removes the files; a running renderer container stays until `--stop`.

## Editor preview env (2026-12-19, branch `feature/renderer-preview-env`)
Dashboard wave 2's editor frames `https://<slug>.<sites-domain>/...?preview=1&pt=<token>`. The API signs the token with `SITE_PREVIEW_PRIVATE_KEY` (`app/site_builder/preview.py`); the renderer verifies with a public key and must be told which origin may frame the page.

| Decision | Choice | Rejected |
|---|---|---|
| Where the renderer's values come from | **new public API env names** `SITE_PREVIEW_PUBLIC_KEY` (SPKI PEM, newlines as `\n`) and `SITE_PREVIEW_FRAME_ANCESTORS` (space-separated https origins). `deploy_renderer_staging.sh` copies them to `PREVIEW_PUBLIC_KEY` / `PREVIEW_FRAME_ANCESTORS` in `.env.renderer`, like the other derived values | deriving the public key from the private one in shell: it needs `openssl` with Ed25519 (not on macOS's LibreSSL), puts the private key in a second place, and gives the renderer path no review surface |
| Partial config | **refused, nothing written or started**: key without ancestors, ancestors without key, a PRIVATE key in the public slot, anything but a one-line PEM public key, an origin that is not a plain `https://host[:port]` (no wildcard, path, comma, quote, `http`), more than 5 origins | silently running with half of it: previews would fail, or be framable by nobody, with no hint why |
| Neither set | unchanged behaviour; the script says `editor preview off` (the renderer boot warns, as designed) | |
| Wrong pair | when set, the public key is compared with the private key the **running API container** holds (`docker exec -i luran_staging_api python -c ...`, key on stdin, prints one word). `mismatch`/`unreadable` stop the deploy; `no-private-key` (API not yet redeployed with the env) warns and deploys | trusting the operator: pasting the wrong half is the likeliest mistake and every preview would then fail with `bad_signature` |
| `.env.renderer` format | both values in single quotes. Compose's `env_file` strips them and keeps `\n` literal (checked with `docker compose config`); the renderer turns `\n` into newlines | double quotes (compose would turn `\n` into a newline) |

`scripts/gen_site_preview_keypair.py --out-dir <dir outside git>` writes `site-preview-private.env` and `site-preview-public.env` (one line each, mode 600, directory 700, never overwrites, refuses a git checkout, prints paths and the key id only). The formats were read from the code: the API takes PEM PKCS8 Ed25519 with `\n` escapes allowed; the renderer takes one PEM with `\n` escapes. **Renderer bug found by proving it end to end:** with one `PREVIEW_PUBLIC_KEY` the renderer only tried keys whose id matched the token's `kid`, but the API always sends one, so every preview failed `unknown_key`. Fixed in luran-sites (PR "PREVIEW_PUBLIC_KEY verifies tokens that carry a kid"): the renderer image must carry that fix before previews work.

Tests: `tests/deploy/test_gen_site_preview_keypair.py` (8: a token signed by `preview.mint` verifies with the generated public line, file modes, no key printed, no overwrite, git refusal, kid validation) and 18 new cases in `tests/deploy/test_deploy_renderer_staging.py` (off/on, partial, private-in-public-slot, malformed, the origin rules, mismatch, no-private-key, rollback). Cross-repo, once, by hand: an API-minted token with a generated pair verified in the renderer's `verifyPreviewToken`. Operator steps: luran-sites runbook Step 9.

**Env names to add (lead, encrypted staging env; the owner's word for the file edit):** `SITE_PREVIEW_PRIVATE_KEY`, `SITE_PREVIEW_PUBLIC_KEY`, `SITE_PREVIEW_FRAME_ANCESTORS`, and `SITE_PREVIEW_KEY_ID` only if not `k1`.

## Env variable NAMES (added by env PR #290, merged to `develop`; values never written here)
`SITES_BASE_DOMAIN` (`staging-sites.luranai.com`), `SITE_RENDERER_KEYS` (`openssl rand -hex 32`), `SITE_RENDERER_REVALIDATE_SECRET` (`openssl rand -hex 32`, different), `SITE_RENDERER_REVALIDATE_URL` (`http://renderer:3000/api/revalidate`). Optional overrides: `RENDERER_API_BASE`, `RENDERER_PORT`, `RENDERER_WIDGET_ENV`, `RENDERER_WIDGET_API_BASE`, `RENDERER_WIDGET_ORIGINS`.

## Follow-ups
- The vendored site contract lacks the `form` section type (`scripts/sync_site_contract.py`).
- Preview env passthrough with dashboard wave 2.
- One renderer instance until a shared ISR cache exists.
- A production variant (own sites domain, TLS, CD or a dispatch workflow) is a separate piece of work.
- Promote `develop` to `main` so the staging copy list and the re-attach step go live; then remove the manual-copy and manual-re-attach notes above.
- `scripts/backup_cron.sh` (not part of this work) hard-codes `DEPLOY_DIR="/opt/luran"`; staging's directory is `/opt/luran-staging`. Check whether staging uses it.
- **Alert on the re-attach warning** (moot until `cd.yml` reaches `main`: the step does not run before then, so there is no warning to alert on, only the manual re-attach above). CD's step "Re-attach API to the renderer network (staging)" never fails the deploy; it prints `WARNING: could not re-attach the API to the renderer network` instead. If that line appears, the sites answer 503 (and the API's purges fail) until `bash scripts/deploy_renderer_staging.sh --attach-if-exists` is run on the VPS. Someone should be told: add an alert on that log line (or turn the `|| echo` into a failing step once the renderer is in daily use).
- The API's keyed `ip_hash` is the only stored form of a visitor's address; check F compares hashes, so no raw address is read or printed.
