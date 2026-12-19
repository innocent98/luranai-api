# SOP: the publish-time QA service and its client

> **DO NOT set `SITE_QA_GATE=enforce` against a live worker until two things have happened: (1) the worker fix for drafts has landed in luran-sites (today the worker drops `?preview=1&pt=` on its first navigation, so the **draft is never rendered**, and luran-sites #14 blocks document loads), and (2) a real **draft round trip** has been captured: publish a draft that differs from the published version, with a deliberate defect only in the draft, and see `qa_blocked` name it.** Until then a green QA verdict is a verdict on the wrong page. Runbook section 9 is the checklist for that.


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
| Retries only where safe: 429 (queue full, nothing ran) up to `SITE_QA_MAX_ATTEMPTS` with 2/4/8 s back-off; 500/502/503/504 and a refused connection once; **never after a read timeout** (the job may still be running) | **Every retry signs a new preview link** (new `jti`): the worker redeems the token once per call and the renderer's `PREVIEW_SINGLE_USE=1` refuses a second redemption, so re-sending the same URL (the old behaviour) turned every retry of a 502 `preview_unavailable` into a second failure. If a new link cannot be signed, the call fails closed (`unavailable`) | The check is a read-only render, so a retry is harmless, but a retry after a timeout doubles load on a worker that is already slow |
| The whole call is capped at 100 s, each retry gets only the time left | gunicorn (`--timeout 120`) and the nginx `proxy_read_timeout 120s` cut the request that is waiting on this |
| Circuit breaker (3 failures in a row -> 30 s open, then one probe); 429 does not count | a dead QA VM costs a publish nothing instead of 75 s each time |
| Gate resolution (`qa._resolve_gate`): an explicit `set_gate` wins (tests); else `HttpQaGate` from `SITE_QA_URL` + `SITE_QA_TOKEN` (cached, rebuilt when a setting changes, so a rotated secret needs no code change); else `UnwiredGate` (unavailable) | no startup hook to forget |
| Findings kept: `code`, `severity`, `message`, `page`, optional `section_id`; errors first; at most 50 kept, 25 sent. `detail` and `selector` are dropped | the owner needs the message; the rest can carry URLs |
| Start-up check extended: builder on needs `SITE_QA_GATE` not `off`, `SITE_QA_URL` starting `https://` and `SITE_QA_TOKEN` of 32+ characters, in **every environment that is not dev/test** (production, staging, anything else; first version only covered `production`/`prod`) | a deploy missing them would otherwise fail every publish, quietly; a typo in `ENVIRONMENT` must not switch the check off |
| `require_pass` logs a crashing gate with `logger.exception` (type, traceback, site and version ids) before answering `unavailable`. The log sinks run with `diagnose=False`, so no variable values are printed; a test checks the secret never appears in the formatted line or the record | a silent catch-all hid every bug in a gate |
| `publish_site` reads what the check needs and calls `db.commit()` before `require_pass` | the endpoint is a plain `def` and held an open transaction (a pooled connection, "idle in transaction") for up to 100 s. Nothing pending is lost (only reads happened before); `publish` re-reads the site under its own lock and nothing from the expired objects is used after. Test: `test_the_database_transaction_is_released_before_the_qa_call`. The request still holds one threadpool thread (about 40 at once): documented, not removed |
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
* `tests/site_builder/test_qa_client.py`: 80 tests (6 for fresh-token retries, with a worker that refuses a token it has already seen; they fail without the fix), no database, no network (the worker is an `httpx.MockTransport`). Covers the exact request (URL, header, body, signed token claims), pass/blocked, the contradiction rules, 11 malformed bodies, every status class, retry counts and sleeps, timeouts never retried, redirect not followed, 8 refused base URLs (http, ftp, userinfo, query, fragment, empty), logs free of the secret/URL/token, breaker open/probe/close, the time budget, settings -> client wiring and rotation, `require_pass` 422/503 mapping, and the production validator. Mutation check: five deliberate breaks (contradiction rule, retry guard, boolean check, https guard, breaker count) each fail the suite.
* `tests/site_builder/test_abuse_gates_review.py` updated for the stricter start-up check; `test_abuse_gates.py` gained the transaction test. With a scratch Postgres and Redis: `test_qa_client.py`, `test_abuse_gates.py` and `test_abuse_gates_review.py` pass (222 tests).
* Worker responses used in the tests and in the FE capture are the real captures from luran-sites (`docs/qa/captures`).
* `docker compose config` parses both compose files; `egress.sh` was shellchecked and dry-run (it refuses 169.254.169.254, RFC1918, CGNAT and loopback entries, and keeps the old rules when nothing resolves).
* **Not verified:** any run on a Linux host (iptables rules, compose up, Caddy, Chromium under `cap_drop: ALL`), a real worker round trip from the API, the renderer rendering the draft for the worker, the 500 answer. See the runbook, section 11.

## Operate / roll back
Runbook sections 6 to 10. Roll back the client by setting `SITE_QA_GATE=off` **on staging only** (production refuses it with the builder on); stopping `luran-qa` makes publishes answer `qa_unavailable`. Rotation: runbook section 7.

## Follow-ups
1. luran-sites: CI job to push the QA image by digest; two-secret rotation; confirm the multi-page crawl of an unpublished draft carries the preview token and that `pt=` never reaches worker logs or reports; single-use preview `jti`.
2. API: a second QA address for capacity; the threadpool-thread limit above (an async endpoint with an async client would remove it).
3. Owner: the VM, DNS, certificate, secret, cloud firewall (runbook sections 2 to 5); then staging proof (section 8) before any `SITE_BUILDER_ENABLED=true`.
