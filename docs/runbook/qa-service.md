# Runbook: the QA service (publish-time quality check)

Audience: Adebayo (owner) for the steps marked **OWNER** (the VM, DNS, a certificate, secrets); the lead for the API side. **Nothing here has been deployed or run on a Linux host.** The gate is **optional** (owner decision 2026-12-30: no budget for another server): `SITE_QA_GATE=off` is allowed everywhere, and the builder can launch without this service. Follow this runbook only when you decide to turn the check on. See `docs/sop/site_builder_qa_optional.md`.

## 0. What it is

> **DO NOT set `SITE_QA_GATE=enforce` against a live worker until two things have happened: (1) the worker fix for drafts has landed in luran-sites (today the worker drops `?preview=1&pt=` on its first navigation, so the **draft is never rendered**, and luran-sites #14 blocks document loads), and (2) a real **draft round trip** has been captured: publish a draft that differs from the published version, with a deliberate defect only in the draft, and see `qa_blocked` name it.** Until then a green QA verdict is a verdict on the wrong page. Section 9 below is the checklist for that.


```
publish ─> API (SITE_QA_GATE=enforce) ──https + Bearer secret──> QA VM (own host, 2 vCPU / 4 GB)
           mints a 15-min signed preview URL                      TLS front (Caddy) ─> QA worker (Playwright + Chromium, 1 job at a time)
           for the exact draft                                                              │ egress: ONLY the renderer + image hosts (+ DNS)
                                                                                            ▼
                                                                         https://<slug>.<sites-domain>/?preview=1&pt=<token>   (the renderer)
```

* **The service is the QA worker already built in `luran-sites`** (`src/qa/server.ts`, image `deploy/qa/Dockerfile`, contract `docs/qa/service.md` there). This repo adds the API client (`app/site_builder/qa.py`, `HttpQaGate`), the deploy files in `deploy/qa-service/` and this runbook. It is not duplicated here: one SSRF-hardened worker, one set of tests.
* The API sends `POST /qa {renderUrl, viewports:[360,768,1280], maxPages:6}` with `Authorization: Bearer <secret>` and gets a report. `blocked: true` (any error finding) refuses the publish (422 `qa_blocked`); anything that is not a well-formed report refuses it with 503 `qa_unavailable`. It never turns a failure into a pass.
* The worker never sees the database or any customer secret. It is handed a URL on the sites domain and a token that names one site and one version and lives 15 minutes.

| Decision | Choice | Why |
|---|---|---|
| Where | its **own** VM, 2 vCPU / 4 GB, not the API host | a Chromium that renders strangers' pages must not share a kernel, disk or network with the API and databases. Measured: 300 MB at rest, 535 MB peak, so 4 GB leaves room for one job, the TLS front and the OS |
| Concurrency | 1 job at a time, queue of 10 (429 beyond), 60 s job timeout (504) | what the VM can carry; the API retries a 429 with back-off and treats a timeout as "unavailable" |
| Egress | **deny by default**; allow TCP 443 to the renderer's edge address and the image hosts, DNS to two resolvers | SSRF is the main risk. Two layers: the worker's own checks (private/metadata ranges, redirect re-check, DNS pin, tested in luran-sites) and the network (this runbook) |
| Inbound | TCP 443 from the API host(s) only; SSH from admin addresses only | the worker answers anyone with the secret; the firewall makes the secret the second lock, not the only one |
| TLS | Caddy in front, with a certificate issued elsewhere and copied in | the worker speaks plain HTTP; the VM needs no inbound port 80 and no ACME egress |
| Image | the worker image **by digest** | same rule as the renderer: deploy the bytes that passed CI |
| Secret | one shared bearer secret, 48+ random characters, rotated by the steps in section 7 | the worker supports one secret at a time (follow-up: two) |

## 1. Names to set (values are never written down)

**On the API** (the lead adds these to the staging env file, then production; this PR touches no env file):

| Variable | Required | Meaning |
|---|---|---|
| `SITE_QA_GATE` | yes | `enforce` (anything but exactly `off` means enforce) |
| `SITE_QA_URL` | yes | `https://<qa public host>` with no path. The API refuses any non-https URL outside dev/test, so the secret never travels in clear |
| `SITE_QA_TOKEN` | yes | the shared secret. Production refuses to start with the builder on and this under 32 characters |
| `SITE_QA_TIMEOUT_SECONDS` | no (75) | one call. Keep above the worker's 60 s job timeout. The whole call, retries included, is capped at 100 s because gunicorn and nginx cut a request at 120 s |
| `SITE_QA_MAX_ATTEMPTS` | no (3) | tries when the worker answers "queue full" (429); a 5xx or a refused connection gets one retry; a timeout none |

Already needed for the preview URL the client builds: `SITE_PREVIEW_PRIVATE_KEY`, `SITE_PREVIEW_KEY_ID`, `SITES_BASE_DOMAIN`, and the renderer must hold the matching public key (`PREVIEW_PUBLIC_KEY`). Without them the gate answers `qa_unavailable`.

**How the sites domain must be listed (staging example).** The API builds the render URL as `https://<slug>.<SITES_BASE_DOMAIN>/?preview=1&pt=...`, and the worker accepts a `renderUrl` only when its host ends with an entry of `QA_ALLOWED_HOSTS`. So the two settings are the same domain written two ways, and one entry covers every tenant:

| Where | Setting | Staging value | Rule |
|---|---|---|---|
| API | `SITES_BASE_DOMAIN` | `staging-sites.luranai.com` | no leading dot, no scheme |
| VM | `QA_ALLOWED_HOSTS` | `.staging-sites.luranai.com` | **leading dot** (suffix match); a single entry; never a bare TLD, never `localhost`, never a list of tenants |
| API | `SITE_QA_URL` | `https://qa-staging.luranai.com` | https, no path, a name that is **not** under the sites domain |
| VM | `QA_PUBLIC_HOST` | `qa-staging.luranai.com` | same name as `SITE_QA_URL`, matches the certificate |
| VM | `egress-allow.txt` | `probe.staging-sites.luranai.com` | any label resolves to the renderer through the wildcard record |

Production repeats this with the production sites domain (an owner decision, O1). A custom domain is never QA'd by its own name: the check always uses the platform subdomain.

**On the VM**, `/etc/luran-qa/qa.env` (root, 0600), read by the compose file:

| Variable | Meaning |
|---|---|
| `QA_IMAGE` | `ghcr.io/<owner>/luran-qa@sha256:<digest>` (see step 3) |
| `QA_TOKEN` | the same secret as the API's `SITE_QA_TOKEN` |
| `QA_ALLOWED_HOSTS` | the sites domain **with a leading dot**: `.staging-sites.luranai.com` for staging. The worker refuses any other host, and any IP literal |
| `QA_PUBLIC_HOST` | the name the API calls, e.g. `qa-staging.luranai.com`; must match the certificate |
| `QA_DNS_1`, `QA_DNS_2` | the resolvers the worker uses, also in `egress.conf` |
| `QA_BIND_IP` | the VM's public IPv4 address: the TLS port is published on that address only (never `0.0.0.0` or IPv6) |

## 2. OWNER: the VM

1. Any provider with a **cloud firewall that can filter outbound traffic** (Hetzner, DigitalOcean, AWS and similar). Ubuntu 24.04, 2 vCPU, 4 GB RAM, 40 GB disk, **no swap**, IPv4 only (do not enable IPv6 on the VM or in Docker: the rules below are IPv4).
2. A DNS `A` record `qa-staging.<your domain>` to the VM (grey cloud / DNS only).
3. Install Docker Engine and the compose plugin from Docker's apt repository, `unattended-upgrades`, and `chrony`.
4. Create `/opt/luran-qa` (copy `deploy/qa-service/*` there), `/etc/luran-qa/` (0700), and `/etc/luran-qa/tls/`.

## 3. The image

`luran-sites/deploy/qa/Dockerfile` builds the worker (3.7 GB, Playwright 1.66.1 on Ubuntu noble). **Today luran-sites CI builds only the renderer image**, so there is no published QA image. Until a CI job exists (follow-up), build it once from a clean checkout of luran-sites `main` on a workstation and ship it by digest:

```bash
docker build -f deploy/qa/Dockerfile -t luran-qa:<short-sha> .
docker save luran-qa:<short-sha> | gzip -1 | ssh <vm> 'gunzip | docker load'
ssh <vm> docker image inspect luran-qa:<short-sha> --format '{{.Id}}'     # use this sha256 as QA_IMAGE: QA_IMAGE=sha256:<id>
```

(After a registry push, `QA_IMAGE=ghcr.io/<owner>/luran-qa@sha256:<digest>` and `docker login ghcr.io` on the VM with a read-only token.) Never run it from a mutable tag.

## 4. Firewall (do both layers)

**Why two layers, and why not ufw alone.** ufw filters the host's own INPUT and OUTPUT. Docker's published ports and every container's traffic go through the FORWARD chain, which ufw does not control: `ufw default deny outgoing` leaves the worker's container free to reach the cloud metadata address and every private network, and `ufw deny 443` does not stop a published port. So:

1. **The cloud firewall (the strongest layer, outside the VM).** Inbound: TCP 443 from the API host address(es); TCP 22 from your admin address(es); nothing else. **Outbound: deny all, then allow** TCP 443 to the renderer edge address and the image hosts (see the allow-list below), UDP+TCP 53 to the two resolvers, UDP 123 to your NTP servers, and TCP 443 to `ghcr.io`/the Docker apt mirror **only while you are installing or updating** (open it, update, close it again; or allow it and accept the risk for the host only).
2. **On the VM: `egress.sh` + `luran-qa-egress.service/.timer`** (`deploy/qa-service/`). They own Docker's `DOCKER-USER` hook for the QA subnet `172.30.0.0/24` and enforce, per container: the worker may open TCP 443 only to the addresses in `/etc/luran-qa/egress-allow.txt` and DNS only to the two resolvers; the TLS front gets no new outbound connection; only `API_HOSTS` may open a new connection into the subnet (port 443 of the TLS front), from **any** interface, so a second network card, a private network or a proxied (docker-proxy, IPv6) connection gets no way in; the script refuses to run while IPv6 is enabled on the host (the rules are IPv4 only). Private, loopback, link-local (169.254.169.254, the metadata address), CGNAT and multicast addresses in the allow-list are refused by the script itself. The rules replace the chain atomically and are refreshed every 15 minutes (CDN addresses move). If the allow-list resolves to nothing, the previous rules stay and the unit fails.
3. Host-level ufw for what it does govern (SSH and the host's own services):

```bash
ufw default deny incoming
ufw default allow outgoing        # the HOST may update itself; containers are governed by DOCKER-USER above
ufw allow from <admin-ip> to any port 22 proto tcp
ufw enable
```

Files: copy `egress.conf.example` to `/etc/luran-qa/egress.conf` and `egress-allow.txt.example` to `/etc/luran-qa/egress-allow.txt`, edit the values (`API_HOSTS`, `DNS_SERVERS`), then **preview before applying**:

```bash
DRY_RUN=1 CONF=/etc/luran-qa/egress.conf ALLOW=/etc/luran-qa/egress-allow.txt /opt/luran-qa/egress.sh
```

**The allow-list (`egress-allow.txt`).** (a) The renderer: any name under the sites domain resolves to the renderer's edge address (a wildcard record), so list `probe.<sites-domain>`. It must be a **public** address: the worker itself refuses a name that resolves to a private one, so a renderer reached on a private network address cannot be tested. (b) Each host in the API's `SITE_BUILDER_IMAGE_HOSTS` (the only hosts a site's images may come from). A name served from a large CDN resolves to many changing addresses; the 15-minute refresh covers most of it. If a site image host cannot be pinned this way, put a forward proxy in front instead of widening the allow-list to a CDN's ranges. A site whose images are blocked by the network layer gets a QA finding, not a pass.

## 5. TLS

The certificate is issued **off the VM** and copied in, so the VM needs no inbound 80, no ACME egress and no DNS API token. For staging use the same method as the renderer's wildcard (certbot, DNS-01, Cloudflare plugin) on your workstation for the single name `qa-staging.<domain>`, then:

```bash
scp fullchain.pem privkey.pem <vm>:/etc/luran-qa/tls/ && ssh <vm> 'chmod 0640 /etc/luran-qa/tls/*; docker restart luran_qa_tls'
```

Renew every 60 days (calendar it; a certificate error on the API side shows as `qa_unavailable`, so publishes fail closed, not open). Pin the Caddy image by digest in the compose file before first use (`docker pull caddy:2.8-alpine; docker image inspect --format '{{index .RepoDigests 0}}'`).

## 6. Start

```bash
sudo install -m 0600 /dev/null /etc/luran-qa/qa.env && sudoedit /etc/luran-qa/qa.env      # the names in section 1; generate the secret: openssl rand -base64 48 | tr -d '\n=+/' | cut -c1-48
sudo cp /opt/luran-qa/luran-qa*.service /opt/luran-qa/luran-qa-egress.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now luran-qa-egress.timer luran-qa.service
docker ps --format '{{.Names}} {{.Status}}'      # luran_qa (healthy), luran_qa_tls
```

The compose file runs the worker **non-root (`pwuser`), read-only root filesystem, `cap_drop: ALL`, `no-new-privileges`, 2.5 GB memory with swap off, 1.8 CPU, 512 processes, three small tmpfs mounts, no published port**, on its own bridge `br-luranqa`. Chromium's own sandbox stays **on**.

**If Chromium does not start** (log says "No usable sandbox" or "clone failed"): the kernel or Docker's default seccomp profile blocks unprivileged user namespaces. Use Playwright's own profile, never `QA_NO_SANDBOX=1`: save `seccomp_profile.json` from the microsoft/playwright repository **at tag `v1.66.1`** (`utils/docker/seccomp_profile.json`) to `/etc/luran-qa/chromium-seccomp.json`, read it before use, then `docker compose -f docker-compose.yml -f docker-compose.seccomp.yml up -d`.

## 7. Rotate the secret

The worker holds one secret, so there is a short window (about a minute) in which the API and the worker disagree and every publish answers `qa_unavailable` (fail closed, owners just retry). Do it at a quiet hour.

1. `NEW=$(openssl rand -base64 48 | tr -d '\n=+/' | cut -c1-48)`; keep it in your password manager, never in a shell history or a chat.
2. On the VM: replace `QA_TOKEN` in `/etc/luran-qa/qa.env`, then `sudo systemctl restart luran-qa.service` (about 15 s).
3. On the API: the lead updates `SITE_QA_TOKEN` in the env file (encrypted workflow) and deploys; the API picks the new value up on restart (the client is rebuilt when the setting changes).
4. Verify (section 8, checks 3 and 5). The old value is dead as soon as step 2 finishes. If a secret leaks, do steps 2 to 4 immediately.

## 8. Verify with a canned site

Needs a staged site on the sites domain: the staging smoke seed (`scripts/seed_staging_renderer_smoke.py`, two sites) or any published staging site, and the renderer deployed (`luran-sites/docs/runbook/renderer-staging.md`). Run from **the API host** (the only address the firewall lets in). `$QA` is the public host, `$SECRET` is read from the env file, not typed.

| # | Check | Command | Expect |
|---|---|---|---|
| 1 | up | `curl -s https://$QA/healthz` | `200 {"ok":true,"queued":0}` |
| 2 | other sources refused | the same from any other address | connection times out (firewall) |
| 3 | auth | `curl -s -X POST https://$QA/qa -H 'content-type: application/json' -d '{}'` | `401 {"error":"unauthorized"}` |
| 4 | a clean site | `curl -s -X POST https://$QA/qa -H "authorization: Bearer $SECRET" -H 'content-type: application/json' -d '{"renderUrl":"https://<smoke-slug>.<sites-domain>/","viewports":[360],"maxPages":2}'` | `200`, `"blocked":false` (warnings and `notVerified` are normal) |
| 5 | wrong host | the same with `"renderUrl":"https://example.com/"` | `400 {"error":"renderUrl host is not allowed"}` |
| 6 | metadata | `"renderUrl":"http://169.254.169.254/latest/meta-data/"` | `400 {"error":"renderUrl host is not allowed"}` |
| 7 | private literal | `"renderUrl":"https://10.0.0.5/"` | `400` same |
| 8 | **network egress** (from the VM) | `docker exec luran_qa node -e "fetch('http://169.254.169.254/').then(()=>console.log('REACHED'),e=>console.log('blocked',e.cause?.code||e.message))"` | `blocked` (timeout). Repeat for `http://10.0.0.1/` and `https://example.com/`: all `blocked` |
| 9 | egress to the renderer works | `docker exec luran_qa node -e "fetch('https://probe.<sites-domain>/').then(r=>console.log(r.status),e=>console.log('blocked'))"` | a status (404 from the renderer is fine), not `blocked` |
| 10 | end to end | on staging with `SITE_QA_GATE=enforce`, publish a draft; then publish a draft with a dead link | the first goes live; the second answers `422 qa_blocked` with the finding |
| 11 | worker down | `docker stop luran_qa`, publish | `503 qa_unavailable`, nothing published; `docker start luran_qa` |
| 12 | the log carries no secret | `docker logs luran_qa luran_qa_tls 2>&1 \| grep -c "$SECRET"` and `journalctl -u luran-qa \| grep -c "$SECRET"` | `0` |

Checks 8 and 9 are the proof that the network layer, not only the worker's own filter, holds.

## 9. Before `SITE_QA_GATE=enforce` anywhere

**First:** the worker draft fix is merged and deployed, and a draft round trip is captured (the box at the top of this runbook). `SITE_BUILDER_ENABLED=true` with the gate on, in **any deployed environment**, needs an https `SITE_QA_URL` and a 32+ character `SITE_QA_TOKEN`, or the API refuses to start.

All of section 8 green on staging; the cloud firewall inbound and outbound rules in place and screenshotted; `SITE_QA_GATE=enforce` on staging for at least one real publish and one blocked publish; the lead has the production secret, URL and a second VM (or the same pattern) ready. Production repeats sections 2 to 8 with its own VM, secret and sites domain.

## 10. Operate

| Need | Do |
|---|---|
| Status | `systemctl status luran-qa luran-qa-egress.timer`; `docker ps`; `curl -s https://$QA/healthz` (`queued` = jobs waiting) |
| Logs | `docker logs --tail 100 luran_qa`; dropped egress attempts: `journalctl -k \| grep luran-qa-egress-drop` (a burst is a worker being asked to fetch something it may not: look at which site) |
| Update the worker | load the new image, set `QA_IMAGE` to its digest in `qa.env`, `systemctl restart luran-qa`. Roll back by setting the previous digest back |
| Stop QA without opening the gate | `systemctl stop luran-qa`: publishes answer `qa_unavailable`. To publish without the check instead, set `SITE_QA_GATE=off` and restart the API: a deliberate choice, logged as a warning at startup |
| Emergency unblock (worker down) | set `SITE_QA_GATE=off` and restart the API; turn it back to `enforce` once the worker is healthy |
| Capacity | one job at a time, about 5 to 20 s each: roughly 200 to 700 publishes an hour. The API caps a tenant at 40 publishes a day. If `queued` stays above 5, add a second VM and make the API choose (a follow-up: today `SITE_QA_URL` is one address) |
| A job hangs | the worker kills it at 60 s and restarts the browser; a stuck container: `docker restart luran_qa` |

## 11. Not verified

* **None of the deploy files has run on a Linux host.** `egress.sh` was only dry-run and shellchecked on a Mac (the rule text printed; Docker, iptables and `getent` were not involved). The compose files parse (`docker compose config`, with and without the seccomp override) but were not started; the Caddyfile was not run (no Caddy here). Expect to fix small things on first contact (the bridge name, interface names, the sysctl check).
* Chromium under `cap_drop: ALL` and Docker's default seccomp profile on a Linux production kernel (luran-sites verified it on Docker Desktop only).
* TLS to a real `https://*.<sites-domain>` origin and the renderer's handling of `?preview=1&pt=` when the worker crawls more than the home page (the token reaches the first page; whether the following pages of an unpublished draft render the draft is a renderer question: see Follow-ups).
* Everything that needs the deployed renderer: checks 4, 9 and 10.
* The 500 answer of the worker, and the 429 retry timing against a real busy worker (the client's behaviour is unit-tested against scripted answers).

## Follow-ups

1. luran-sites: a CI job that builds and pushes the QA image by digest (today only the renderer image is built).
2. luran-sites: accept two secrets (`QA_TOKEN` and `QA_TOKEN_NEXT`) so rotation has no failing window.
3. luran-sites: confirm the worker's multi-page crawl of a **draft** (preview token on every page, or a cookie) and that it never writes `pt=` into logs or reports.
4. luran-sites: the renderer's single-use preview token (`jti`) and signed `started_at` (already on the lead's list) matter more now that a QA call carries one.
5. API: a second QA address for capacity. (The database transaction is already released before the QA call; the publish request still holds one threadpool thread for up to 100 s, so at most about 40 publishes can be waiting on QA at once, the server's default thread pool. The 40-a-day-per-tenant and 20-a-minute-per-user caps keep that far away.)
6. A forward proxy with a hostname allow-list in place of the IP list, if the image hosts prove too slippery.
