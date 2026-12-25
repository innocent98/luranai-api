# `site_worker` on the renderer link

**What shipped.** The job worker that pushes cache purges to the sites renderer (`site_worker`) is now on the renderer's private network `<project>_renderer_link` (staging: `luran_staging_renderer_link`), declared in compose so it survives every `up -d` recreate. `scripts/deploy_renderer_staging.sh` accepts it as a member of the link, attaches it with `--attach-if-exists`, and proves `site_worker -> renderer` in `--status` and at the end of every renderer deploy. Branch `fix/site-worker-renderer-link`, PR into `develop` (not merged). No migration, no API change.

## Why
The renderer is internet-facing, so it sits on its own network (the link) with the API and not on the stack's default network, where redis and qdrant have no password. The link had exactly two members: `api` and `renderer`. But the API is not the service that calls the renderer's purge endpoint: `deliver_site_revalidation` is an arq job registered on the **`site_worker`** (`app/workers/site_builder.py`, `WorkerSettings.functions`; the compose service `site_worker` runs `arq app.workers.site_builder.WorkerSettings`). After a publish, unpublish, address change, offering change or plan lapse the API only queues the job; the worker does `POST http://renderer:3000/api/revalidate` (`revalidate.post_tags`). The name `renderer` only resolves on the link, which the `site_worker` was not on, so every purge failed to connect, was retried for about 5 minutes, then dropped; a site changed only when the renderer's 60 s cache lapsed. (Found in the 2026-12-23 deploy-automation work, noted as a follow-up in `staging-deploy-automation.md`; decided here.)

Who calls the renderer, checked in code (`grep` over `app/`):

| Caller | What | Runs in | On the link? |
|---|---|---|---|
| `revalidate.post_tags` (`SITE_RENDERER_REVALIDATE_URL`) | cache purge | **site_worker** | **no, now yes** |
| `parts_runtime.renderer_hash` (manifest from the same host) | pin the parts runtime at publish | api | yes |
| `qa.HttpQaGate` | QA service over `SITE_QA_URL` (https), which renders a signed *public* preview URL | site_worker, api | not needed: it never uses the private name |
| main `worker` (documents, WhatsApp, e-mail) | no renderer call | worker | no, stays off |

## How
| Decision | Why / alternative rejected |
|---|---|
| **`site_worker` gets `networks: default + renderer_net` in `docker-compose.prod.yml`**, the same mechanism as the `api` (compose owns the network, any recreate re-joins). No alias: nothing calls the worker | A `docker network connect` by hand is dropped by every recreate (what broke the API link on 2026-12-23). `default` must be listed too: an explicit `networks:` replaces the implicit default, and without it the worker would lose pgbouncer and redis. Rejected: sending purges from the API process (moves a retried, queued job into the request path, loses the arq backoff, and changes the design for one hostname) |
| **The isolation argument still holds.** The worker holds database credentials but listens on **no port**; Docker does not route between networks, so the renderer, if compromised, can reach the link's listening ports only: the api's port 8000 (as before) and nothing on the worker. redis, qdrant and the databases are still on `default` only | The only new thing on the link is an outbound-only client |
| **The script's allow-list is the three real members** (`api`, `site_worker`, `renderer`); any other container on the link is still a hard stop | A hand-run `network connect` of redis or qdrant would still end the deploy |
| **`--attach-if-exists` joins a `site_worker` that is off the link** (no alias), skips one that does not exist, never creates, starts or disconnects anything | The repair for a worker created before the compose file declared the link |
| **`--status` and the deploy's last step run `site_worker -> renderer` (`GET http://renderer:3000/api/health`) inside the worker container**, the same probe as the API's; a stopped worker is `skip`, not a failure | Proves the purge path itself, not just the network membership. A deploy fails if the worker cannot reach the renderer |
| **No `grep -q` in a pipe for the "is it running" test** (`docker ps | tr` into a variable) | with `pipefail`, `grep -q` can close the pipe early and make a healthy check fail |

## What's involved
| Path | Change |
|---|---|
| `docker-compose.prod.yml` | `site_worker.networks` (`default`, `renderer_net`), comments on `api` and the top-level link |
| `scripts/deploy_renderer_staging.sh` | `SITE_WORKER` name, allow-list, attach in `ensure_network`, `RENDERER_HEALTH_PY` and the `site_worker -> renderer` check in `network_checks` (used by `--status`, a deploy and `--rollback`), header text |
| `tests/deploy/test_compose_renderer_link.py` | link members are exactly `api`, `site_worker`, `renderer`; the worker keeps `default`; every service that calls the renderer is on the link and every other is off it; the purge job really is on the site_worker's arq command |
| `tests/deploy/test_deploy_renderer_staging.py` | stub-docker cases: worker attached when off the link, left alone when on, skipped when absent, `--status` ok and FAIL lines, a deploy fails on a worker that cannot reach the renderer, a stopped worker is `skip` |
| `docs/sop/staging-deploy-automation.md`, `docs/sop/renderer_staging_compose.md` | the "API and renderer only" statements and the follow-up corrected |
| `docs/checklist/master-checklist.md` | Q7-B section |

## Verification
* `shellcheck -S warning scripts/deploy_renderer_staging.sh`: clean. `bash -n`: ok.
* `pytest tests/deploy/test_deploy_renderer_staging.py tests/deploy/test_compose_renderer_link.py`: **72 passed** (the 59 earlier script tests, adapted, plus the new ones above).
* `docker compose config` on the base file and on base + renderer file (scratch copy, dummy env): `api {default, renderer_net alias api}`, `site_worker {default, renderer_net}`, `renderer {renderer_net}`; `db`, `pgbouncer`, `qdrant`, `redis`, `worker` on `default` only; the link is named `luran_staging_renderer_link` for project `luran_staging`.
* **Not verified live:** the Docker daemon was not running on the Mac, and nothing here reaches the VPS. The survives-a-recreate behaviour of a compose-declared network was proven in the 2026-12-23 work for the API (stand-in project); the same declaration is used here but was not re-run. The first real proof is the `--status` line below on the VPS.

## Operate / roll back
Nothing happens on the VPS by itself until the compose file and the script are there (CD copies them only once this code reaches `main`; until then copy by hand). **Adebayo, on the VPS, once:**

1. From the backend repo on the Mac (this PR's branch, or `develop` after the merge), copy both files together (the old script would stop on `site_worker` as an unknown member of the link, so never copy the compose file alone):
```bash
scp docker-compose.prod.yml scripts/deploy_renderer_staging.sh <user>@<vps>:/tmp/ && ssh <user>@<vps> 'cd /opt/luran-staging && cp /tmp/docker-compose.prod.yml . && cp /tmp/deploy_renderer_staging.sh scripts/ && rm /tmp/docker-compose.prod.yml /tmp/deploy_renderer_staging.sh'
```
2. On the VPS, join the running worker to the link (no restart, nothing interrupted) and check:
```bash
cd /opt/luran-staging && bash scripts/deploy_renderer_staging.sh --attach-if-exists && bash scripts/deploy_renderer_staging.sh --status
```
`--attach-if-exists` should print `network luran_staging_renderer_link: attached luran_staging_site_worker`; `--status` should end with `ok    site_worker -> renderer (http://renderer:3000/api/health): 200` next to the API lines. The next CD deploy (or any `up -d`) recreates the worker **on the link by declaration**; no further command is ever needed.

If step 1 is skipped and CD recreates the worker from the old file, it drops off the link again: that is the only way to lose it.

**Production.** `docker-compose.prod.yml` is shared: the next production deploy also puts `site_worker` on the (renderer-less, API-only so far) `luran_renderer_link`. Nothing else changes there.

**Roll back.** Revert the PR and copy the two old files back; the next recreate drops the worker off the link (purges fail again, the renderer's 60 s cache still self-heals). To detach by hand: `docker network disconnect luran_staging_renderer_link luran_staging_site_worker`.

## Follow-ups
* **luran-sites runbook (other repo, not changed here).** `luran-sites/docs/runbook/renderer-staging.md` still names the old hand-made network `luran_staging_renderer_net` (lines about 21, 80-82, 198, 207, 237) and says the API re-attach is manual after every CD deploy; `luran-sites/docs/checklist/luran-sites.md:53` repeats that. They should say: network `luran_staging_renderer_link`, declared by compose on `api` and `site_worker`, shared with the renderer; `--attach-if-exists` is a repair, not a step. The backend SOPs were already corrected on 2026-12-23 and again here. Needs a small docs PR in luran-sites.
* Production has no renderer yet; when it gets one, the same three-member rule applies.
