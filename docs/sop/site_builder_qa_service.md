# SOP: the publish-time QA service and its client

**What shipped.** The real client for the publish-time QA gate, `qa.HttpQaGate` (`app/site_builder/qa.py`), the deploy files for the QA VM (`deploy/qa-service/`) and the runbook (`docs/runbook/qa-service.md`). Branch `feature/site-qa-service` (PR into `develop`, not merged). **The service is not deployed**: the VM, DNS, certificate, secret and cloud firewall are owner steps in the runbook.

## Why
The QA gate (B5) was a seam: `enforce` mode had no client and answered `qa_unavailable` to every publish, and production refuses `SITE_BUILDER_ENABLED=true` without `SITE_QA_GATE=enforce`. So the builder could not go live until a real client and a real, safely deployed worker existed. That was the last GA blocker on the quality side.

## How
| Decision | Why / alternative rejected |
|---|---|
| **The service is the QA worker that already exists in luran-sites** (`src/qa/server.ts`, `deploy/qa/Dockerfile`, `docs/qa/service.md`), not a new `qa-service/` here | The brief assumed the service was unbuilt. It was built, with a tested SSRF layer (private/metadata ranges, per-hop redirect re-check, DNS-rebinding pin, Node-side fetching so Chromium never opens a socket to a tenant-chosen host, 16+ egress tests). A second service with a different contract (`/v1/check`) would have meant two SSRF surfaces to keep safe. The client follows the worker's documented `POST /qa` contract. Raised with the lead before building |
| The client renders the exact **draft** through a signed preview URL (`preview.mint_url`, 15 minutes, names one site and one version) | The worker needs no database access and no new secret; it can only reach a host under the sites domain. `preview.mint` was split so the gate can mint from ids (`mint_url`); `mint` is unchanged for the editor |
| Fail closed everywhere: any transport error, non-200, redirect, oversized body (2 MB), non-JSON, missing/non-boolean `blocked`, non-list `findings`, bad `summary` -> `unavailable`. A report that says `blocked:false` but carries an error finding or a non-zero error count -> **blocked** | A pass must be an explicit, well-formed `blocked:false`; a contradiction never becomes one |
| Secret only in the `Authorization` header; https required for `SITE_QA_URL` outside dev/test, no userinfo/query/fragment; `repr` and logs carry neither the secret nor the render URL (which holds a token); finding text is scrubbed of `pt=` and JWT-like strings | The URL and the secret are the two things an attacker would want from a log |
| Retries only where safe: 429 (queue full, nothing ran) up to `SITE_QA_MAX_ATTEMPTS` with 2/4/8 s back-off; 500/502/503/504 and a refused connection once; **never after a read timeout** (the job may still be running) | The check is a read-only render, so a retry is harmless, but a retry after a timeout doubles load on a worker that is already slow |
| The whole call is capped at 100 s, each retry gets only the time left | gunicorn (`--timeout 120`) and the nginx `proxy_read_timeout 120s` cut the request that is waiting on this |
| Circuit breaker (3 failures in a row -> 30 s open, then one probe); 429 does not count | a dead QA VM costs a publish nothing instead of 75 s each time |
| Gate resolution (`qa._resolve_gate`): an explicit `set_gate` wins (tests); else `HttpQaGate` from `SITE_QA_URL` + `SITE_QA_TOKEN` (cached, rebuilt when a setting changes, so a rotated secret needs no code change); else `UnwiredGate` (unavailable) | no startup hook to forget |
| Findings kept: `code`, `severity`, `message`, `page`, optional `section_id`; errors first; at most 50 kept, 25 sent. `detail` and `selector` are dropped | the owner needs the message; the rest can carry URLs |
| Production start-up check extended: builder on needs `SITE_QA_URL` starting `https://` and `SITE_QA_TOKEN` of 32+ characters | a deploy missing them would otherwise fail every publish, quietly |
| Deploy: own VM, compose with read-only fs, `cap_drop: ALL`, `no-new-privileges`, memory 2.5 GB with swap off, 1.8 CPU, 512 pids, tmpfs only; a Caddy TLS front with a supplied certificate; **egress by `egress.sh` on Docker's `DOCKER-USER` hook** plus the cloud firewall | ufw does not govern Docker's forwarded traffic, so `ufw default deny outgoing` would not have contained the worker. Alternative rejected: `QA_NO_SANDBOX=1` (weaker isolation from hostile pages); a seccomp override is documented instead |

## What's involved
| Path | Change |
|---|---|
| `app/site_builder/qa.py` | `HttpQaGate`, `_Breaker`, `_parse_report`, `_resolve_gate`; docstring updated |
| `app/site_builder/preview.py` | `mint_url(site_id, slug, version_id, path)` split out of `mint` |
| `app/core/config.py` | `SITE_QA_TIMEOUT_SECONDS` (75), `SITE_QA_MAX_ATTEMPTS` (3); production validator needs an https `SITE_QA_URL` and a 32+ char `SITE_QA_TOKEN` when the builder is on |
| `deploy/qa-service/` | `docker-compose.yml`, `docker-compose.seccomp.yml`, `Caddyfile`, `egress.sh`, `egress.conf.example`, `egress-allow.txt.example`, `luran-qa.service`, `luran-qa-egress.service`, `luran-qa-egress.timer` |
| `docs/runbook/qa-service.md` | VM, firewall, TLS, start, rotation, 12 verification checks, operation, what is not verified |
| `docs/fe-integration-guide-site-builder-abuse-gates.md` section 4, `docs/fe-integration-captures/site-builder-qa/` | the real `qa_blocked` shape |
| Env names (the lead adds them; no env file touched) | API: `SITE_QA_GATE`, `SITE_QA_URL`, `SITE_QA_TOKEN`, optional `SITE_QA_TIMEOUT_SECONDS`, `SITE_QA_MAX_ATTEMPTS`. VM `qa.env`: `QA_IMAGE`, `QA_TOKEN`, `QA_ALLOWED_HOSTS`, `QA_PUBLIC_HOST`, `QA_BIND_IP`, `QA_DNS_1`, `QA_DNS_2` |

## Verification
* `tests/site_builder/test_qa_client.py`: 62 tests, no database, no network (the worker is an `httpx.MockTransport`). Covers the exact request (URL, header, body, signed token claims), pass/blocked, the contradiction rules, 11 malformed bodies, every status class, retry counts and sleeps, timeouts never retried, redirect not followed, 8 refused base URLs (http, ftp, userinfo, query, fragment, empty), logs free of the secret/URL/token, breaker open/probe/close, the time budget, settings -> client wiring and rotation, `require_pass` 422/503 mapping, and the production validator. Mutation check: five deliberate breaks (contradiction rule, retry guard, boolean check, https guard, breaker count) each fail the suite.
* `tests/site_builder/test_abuse_gates_review.py` updated for the stricter production check (collects only where `jsonschema` is installed: CI).
* Worker responses used in the tests and in the FE capture are the real captures from luran-sites (`docs/qa/captures`).
* `docker compose config` parses both compose files; `egress.sh` was shellchecked and dry-run (it refuses 169.254.169.254, RFC1918, CGNAT and loopback entries, and keeps the old rules when nothing resolves).
* **Not verified:** any run on a Linux host (iptables rules, compose up, Caddy, Chromium under `cap_drop: ALL`), a real worker round trip from the API, the renderer rendering the draft for the worker, the 500 answer. See the runbook, section 11.

## Operate / roll back
Runbook sections 6 to 10. Roll back the client by setting `SITE_QA_GATE=off` **on staging only** (production refuses it with the builder on); stopping `luran-qa` makes publishes answer `qa_unavailable`. Rotation: runbook section 7.

## Follow-ups
1. luran-sites: CI job to push the QA image by digest; two-secret rotation; confirm the multi-page crawl of an unpublished draft carries the preview token and that `pt=` never reaches worker logs or reports; single-use preview `jti`.
2. API: release the database session before the QA call (the publish request holds a transaction for up to 100 s); a second QA address for capacity.
3. Owner: the VM, DNS, certificate, secret, cloud firewall (runbook sections 2 to 5); then staging proof (section 8) before any `SITE_BUILDER_ENABLED=true`.
