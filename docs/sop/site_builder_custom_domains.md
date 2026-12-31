# SOP: Site Builder custom domains (Release 1 backend)

**What shipped.** A Professional-or-higher owner can claim their own address for a published site, prove they own
it with a DNS TXT record, point it at us, and have it served: `pending_dns` → `verified` → `pending_tls` → `active`
(or `failed`). Endpoints to add, list, get, re-check, make primary and remove; a background sweep that advances
claims; an internal TLS `ask` endpoint for the edge; retirement holds; audit log. PR: `feature/site-custom-domains`
into `develop` (not merged). Migration `sb25_site_custom_domains`. TLS decision: `docs/sop/site-custom-domains-tls.md`.
FE guide: `docs/fe-integration-guide-site-domains.md` (live captures, re-run 2026-12-31). **Later:** the `secure.` record and the certificate list, section
"Own web address, stage 1" below.

## Why
Phase 6 of the Site Builder plan: a business wants `www.theirshop.com`, not a platform subdomain. The risk is not the
feature, it is **takeover**: if we serve a name whose owner never proved control, or keep serving one after it
changed hands, we host someone else's address. So ownership is proven first, enforced by the database, and held
after removal.

## How (decisions and trade-offs)
| Decision | Why / rejected alternative |
|---|---|
| Proof is a per-claim random token in `_luran-verify.<host>` TXT (`luran-site-verify=<token>`), compared in constant time | a CNAME alone proves nothing (anyone can point a name at us); a token per *claim* means a leaked or replayed proof from a previous claim is useless. Rejected: file-over-HTTP proof (needs us to fetch a tenant-controlled host, an SSRF surface) |
| **Unproven claims by different tenants coexist; a PROVEN name is bound to one tenant by a partial unique index** (`uq_site_domains_bound_hostname` on `hostname` where status in verified/pending_tls/active) | first-to-add must not be first-to-win (squatting, and an oracle that tells you who else wants a name). First to *prove* wins, race-safe in the DB. A second index (`uq_site_domains_tenant_hostname_live`) gives one live claim per tenant and name |
| The TXT record must **stay** in DNS. Missing for 7 days (`SITE_DOMAIN_PROOF_GRACE_DAYS`) → `failed` / `proof_lost`; a DNS outage ("unknown") never counts as missing | otherwise a domain sold or expired could keep serving the old owner's site. Grace avoids killing a site over a registrar mistake |
| Routing check: the CNAME chain (max 5 hops) must reach `SITE_DOMAIN_CNAME_TARGET`, or every resolved address must be within the edge IPs plus the target's addresses (strict subset); apex via A/ALIAS | "some address of ours" is not enough: one address of many being ours means we cannot tell who serves the rest. Proxied (Cloudflare orange) records therefore fail; documented |
| Retirement hold (`site_retired_domains`): a domain that reached `active` is reserved to its former tenant after removal, for 60 days by default (`SITE_DOMAIN_RETIRE_HOLD_DAYS`; 0 means for good, an explicit choice), and a hold made because the proof lapsed always ends (`SITE_DOMAIN_LAPSE_HOLD_DAYS`, 60). `abuse_hold` blocks everyone, with no end until staff lift it, only when a report about the site was **actioned** (the staff action that also suspends a reported site). A merely open report does not count (anyone can file one), and neither does a bare suspension: it carries only a free-text audit reason, so it cannot tell abuse from a non-abuse takedown. Checked at *verify* time, not at add | same pattern as retired slugs, but a sold or expired domain must not lock its next owner out for ever, and an anonymous report must not lock the owner out of its own name (second review). Checking at add would be an oracle ("this name was once served"). A name that never served is not held |
| The first domain to go active becomes primary (`ensure_primary`); `POST .../primary` switches | `site_hosts` falls back to the platform subdomain when no custom domain is flagged primary, so without this the custom domain would never be the redirect target |
| DNS resolver is SSRF-safe: only public resolvers (`SITE_DOMAIN_RESOLVERS`, default 1.1.1.1, 8.8.8.8, 9.9.9.9; non-global IPs refused), `configure=False` (never the host's resolv.conf), name guard (no internal names, IP literals, wildcards), caps of 20 values and 512 characters, 2 s timeout and 6 s lifetime | the tenant chooses the name we look up; it must not reach our network or hang a worker. Never HTTP-fetches a tenant host |
| TLS probe connects to **our configured edge** (`SITE_DOMAIN_TLS_PROBE_ADDRESS`) with the domain as SNI, never to the tenant's host | same SSRF reasoning. No address configured: a routed domain waits in `pending_tls` |
| Refusals before anything is stored (`domain_policy.clean`): wildcard, URL/port/path/space, public suffix (private PSL too), internal TLDs, platform base domain and subdomains, `SITE_DOMAIN_RESERVED`, our own hosts and CNAME target, bank/payment/government lookalikes (`brands`), mixed-alphabet and hidden-character IDNs | reuses the site-slug gates (`brands`) so a domain cannot say what a slug may not |
| Cap 10 per tenant (enforced under a `FOR NO KEY UPDATE` row lock on the tenant, so parallel adds cannot pass it and unrelated inserts that reference the tenant are not blocked), add 20/h, check 60/h, per-domain cooldown 10 s (429 with `retry-after`; a refused check still counts), at most 2 checks per tenant in flight per process (429 `check_busy`), claim lifetime 7 days | each check is a DNS lookup; adds are free for an attacker |
| A check holds **no database lock or connection while it waits for DNS or the edge**: (1) lock the row, enforce the cooldown, stamp the check, commit; (2) look up DNS and the edge in a bounded daemon thread (`SITE_DOMAIN_CHECK_BUDGET_S`, 8 s in total; past it everything is `unknown`, nothing is decided and the row's failure streak grows so it backs off); (3) lock again, check the row is still the one we looked at (status and token), apply. The sweep does the same | a slow or hostile resolver used to pin a row lock, a pooled connection and a worker thread for up to about 70 s (second review) |
| The sweep writes a row's `next_check_at` (with a doubling backoff after errors **and after checks that ran out of time**, at most a day) and commits it BEFORE the lookups, then moves it again after the check by the state the row ended in (a claim that just became verified is looked at in about a minute, not at the pace of `pending_dns`: see "Faster automatic checks" below); a name refused for a claim (`domain_in_use`, `domain_unavailable`) moves the claim to `failed` with that code (`next_step: contact_support`) and out of the sweep | before, a refused row was rolled back, its `last_checked_at` never saved, and it stayed at the head of a 50-row batch: a few paid accounts could starve activations and the daily proof re-read of live domains (second review) |
| Account purge and site delete retire the site's domains (hold for those that served) | same retirement hold as slugs |
| A domain that stops serving because its proof lapsed (`proof_lost`) is retired exactly like a removed one (`_fail` calls `retire_domain`) | found in the post-commit security review: otherwise letting the proof lapse sidestepped the abuse hold and the former-tenant hold. The former tenant can still come back with its own proof |
| `_bind` re-checks the hold after the unique-index flush, inside its savepoint, and refuses to run unless the transaction is READ COMMITTED (`SHOW transaction_isolation`) | a removal writes its hold in the same transaction that frees the name; a rival's bind waits on the index and would pass a check made before the commit (review finding, test `test_a_hold_that_appears_while_the_name_is_being_bound_still_wins`) |
| Hosts are normalised with IDNA 2008 / UTS 46 non-transitional (the `idna` package, already in the lock through other dependencies, not a new dependency); `ß ς` and the zero-width joiners are refused. The standard-library codec is IDNA 2003 and turned `faß.de` into `fass.de`, not the `xn--fa-hia.de` a browser sends. A CHECK on `site_domains.hostname` (`ck_site_domains_hostname_shape`) refuses a trailing dot and stray characters; the migration adds it `NOT VALID`, tidies any rows that would fail (normalises a name when that cannot collide, deletes one that could never have been served, logs both counts), then `VALIDATE`s it (no write-blocking scan). Retirements are one `INSERT .. ON CONFLICT DO UPDATE`, so two cannot collide. `check` also requires an active account, like add | second review, low items |
| A claim that is not yet `active` needs the `custom_domain` plan to advance: `check` answers 403, the sweep does not bind or advance it, `ask` denies a `pending_tls` name; `active` domains are unaffected. Only the forward steps are gated (`_advance(allow_forward=False)`): claims still expire and a bound name whose proof is gone still runs out its grace, so a downgraded tenant cannot park a name (second review finding) | stops a downgraded tenant finishing new connections without taking live sites down at a plan change (review finding; the live-site policy is still a follow-up below) |

## What's involved
| Area | Path |
|---|---|
| Config (all `SITE_DOMAIN_*`) | `app/core/config.py` |
| Models: `SiteDomain` (new columns, partial unique indexes), `SiteRetiredDomain`, `DomainStatus` (`PENDING` renamed `PENDING_DNS`, `VERIFIED`, `PENDING_TLS` added) | `app/db/models/site.py`, `app/db/models/__init__.py` |
| Migration (replaces the status CHECK, adds columns and indexes, creates `site_retired_domains`; downgrade is lossy: removed tombstones deleted, duplicates collapsed) | `alembic/versions/sb25_site_custom_domains.py` |
| Name rules | `app/site_builder/domain_policy.py` |
| DNS lookups (`PublicResolver`, `FakeZone`, `proof_status`, `routing_status`) | `app/site_builder/dns_check.py` |
| TLS probe (`EdgeProbe`, `FakeProbe`) | `app/site_builder/tls_probe.py` |
| State machine, service, holds, sweep, `may_issue_certificate` | `app/site_builder/domains.py` |
| Owner API (`/sites/{id}/domains...`) | `app/api/v1/endpoints/site_domains.py`, `app/schemas/site_domain.py` |
| Edge ask and certificate list (`/internal/site-domains/ask`, `/certificates`) | `app/api/v1/endpoints/site_domain_ask.py` |
| Router wiring; rate limiters | `app/api/v1/api.py`, `app/utils/http_rate_limiter.py` |
| Site delete and tenant purge retire domains | `app/site_builder/service.py`, `app/services/account_purge_service.py` |
| Sweep cron `sweep_site_domains` (every minute, batch 50, no new row after 40 s; how often a row is due: "Faster automatic checks" below) | `app/workers/site_builder.py` |
| Dependency `dnspython` made explicit | `pyproject.toml`, `poetry.lock` (content hash only) |
| Live-capture script and fake DNS/TLS for the stub | `scripts/capture_site_domains.py`, `tests/fakes/live_stub.py` (`--fake-dns`) |

Audit actions: `site_domain_added`, `_verified`, `_routing_ok`, `_activated`, `_failed`, `_primary_set`, `_removed`.

**Renderer (`luran-sites`): no change required.** By-host already resolves ACTIVE custom domains and returns
`primaryHost`; purges go by `host:` tags. Needed from infra only: edge routing and TLS for custom names (see the TLS
decision doc).

## Verification
| Check | Result |
|---|---|
| `tests/site_builder/test_domains_policy.py` (62), `test_domains_api.py` (about 40), `test_domains_security.py` (42), `tests/migrations/test_sb25_site_custom_domains.py` (3) | pass locally on Postgres |
| Race: a real two-thread claim of one name on Postgres (Barrier), the add-race IntegrityError path, DB-level uniqueness per status | in `test_domains_security.py` |
| Every refusal path; every error code; holds (permanent, time-boxed, finite default, lapsed-proof ends, never-served, abuse only when a report was actioned, open report and bare suspension not, site delete, account purge); a timed-out check backs off, a completed one resets, the next look follows the new state, a failed claim leaves the queue, the plan gate uses the locked row's status (deterministic stale-read race test, mutation-checked), `FOR NO KEY UPDATE` on the cap lock, the migration over pre-existing rows; sweep starvation (60 refused claims plus a good one), backoff on errors; a slow resolver capped at its budget; no row lock held during the lookup (second real connection); per-tenant in-flight cap; hostname CHECK; IDNA deviations; takedown, deactivated tenant and lapse deny ask and by-host; ask auth variants, short keys, rate limit; sweep (bounded, outage, proof gone); probe target | in the same files |
| Migration round trip upgrade, downgrade, upgrade with a legacy row, one head | passed on a scratch Postgres |
| Live: 68 captures against the running app (fake DNS zone and fake TLS probe file-backed), 37 `gaps-*` through the test client | `docs/fe-integration-captures/site-domains/` |
| Not live: real DNS over the network, real certificates, timers (claim expiry, proof grace), rate limits at volume, the sweep cadence | marked in the FE guide |
| Existing-area regression (public API, sites API, slug hold, abuse gates, sb10/sb24 migration tests, account purge) | 141 passed; 6 failures are Redis-dependent rate-limit tests with no local Redis, left to CI |
| `ruff check app/`, `black --check app/` | pass |

## Operate / roll back
* Enable: set `SITE_DOMAIN_CNAME_TARGET` (the endpoints answer 503 `custom_domains_unavailable` until it is set),
  `SITE_DOMAIN_EDGE_IPS` (needed for apex), optionally `SITE_DOMAIN_ASK_KEYS` (the ask route is 404 until a key
  exists) and `SITE_DOMAIN_TLS_PROBE_ADDRESS` (without it a routed domain stays `pending_tls`). `SITE_BUILDER_ENABLED`
  gates everything, so this ships dark.
* A stuck dispute: delete the row from `site_retired_domains` (hold) or set the stale `site_domains` row to `removed`
  by SQL; there is no staff UI yet.
* Emergency stop for one domain: set its status to `removed` (or suspend the site): the ask answers 403 and by-host
  404s on the next request (call the renderer purge for caches).
* Roll back: `alembic downgrade sb24_site_report_keeps_site` is lossy (removed tombstones deleted, duplicates
  collapsed, new statuses folded). Prefer turning `SITE_BUILDER_ENABLED` off.

## Self-review: takeover and dangling-record scenarios
| Scenario | Outcome |
|---|---|
| Attacker adds a victim's name | allowed (no oracle), serves nothing; cannot verify without the victim's DNS; expires in 7 days |
| Attacker replays a token seen in public DNS (e.g. from a rival's claim) | token is per claim; the sweep and check compare the claim's own token only |
| Two tenants race to prove the same name | DB partial unique index; loser gets `domain_in_use` (thread race test) |
| Victim deletes the site, leaves CNAME and TXT; a rival adds the name | rival blocked by the retirement hold (`domain_unavailable`), even with valid DNS; only the former tenant can reclaim |
| Name expires, a new registrant keeps the old TXT | `proof_lost` after the grace period and the claim stops serving; the name is then held for the former tenant for 60 days (and for everyone if a report about the site was actioned), after which the new registrant can claim it. Support can lift it earlier |
| One anonymous report against a site | does not hold the name against its owner (only an actioned report does) |
| A few accounts fill the sweep with refused or erroring claims | refused claims become `failed` and leave the queue; errors back off; live domains keep their daily proof re-read |
| A slow or hostile resolver | the check gives up after 8 s with nothing decided and holds no lock, connection or (after the lookup thread's own timeouts) thread |
| CNAME left dangling to us after removal | by-host 404 and ask 403 (live captures 46-47); a certificate already issued is never served |
| Site is taken down, tenant deactivated, plan lapsed | by-host reflects the takedown; ask answers 403 and the name leaves the certificate list, so its HTTPS stops; domain not deleted |
| SSRF through the name we resolve | public resolvers only, name guard, size caps; no HTTP fetch of tenant hosts; the probe connects only to our edge |
| IDN homograph, mixed scripts, zero-width characters, brand lookalike | refused before storing |
| Wildcard, public suffix, our own domain, internal TLD | refused |
| Flood of adds or checks | per-tenant cap, hourly limits, cooldown; ask limited per caller |
| Stolen ask key | attacker only learns allowed/denied for names; cannot add domains; two rotating keys |

## Own web address, stage 1 (2026-12-31)

**What shipped.** Every domain object now carries `records.secure` (a CNAME for `secure.<domain>`), adding a
`secure.` name is refused (422 `domain_secure_reserved`), and the edge can read the full list of names it may hold
certificates for (`GET /api/v1/internal/site-domains/certificates`). Branch `feature/site-own-address`, commits
`9e411830` and `8db6dac9`. **Merged, installed and proven with a real domain on staging 2026-12-31.**

**Why.** Release 1 (below) could claim and prove a domain but nothing got it a certificate. And checkout and visitor
sign-in (stage 2) will be served on `secure.<domain>`: asking for that record now saves every owner a second trip to
their registrar.

| Decision | Why / rejected alternative |
|---|---|
| `secure.` sits beside `www` and under any other name, so `example.com` and `www.example.com` share it | one record per business domain |
| `records.secure` is reported only: it never moves `status`, and a lookup that fails or overruns is `unknown` while the rest of the check stands | nothing is served on it yet, so it must not hold a domain back |
| A name whose first label is `secure` is refused unless it is a root domain | `secure.<their domain>` stays reserved; `secure.com` is somebody's ordinary business name |
| The edge gets a **list** and obtains certificates ahead of time, instead of asking per handshake | nginx + certbot are already on the VPS; no second process has to share ports 80 and 443 |
| The list is exactly the names `may_issue_certificate` allows, sorted; any failure while building it is a 500, never a shorter list | the edge removes the certificate of anything missing |
| No `secure.` name is listed until stage 2 | nothing serves it |

**Behaviour to know (follows from the list).**

* **An unlisted name loses its certificate:** the server stops serving it within 2 minutes (certbot's copy is deleted
  after 7 days off the list).
* **Suspended sites, deactivated or suspended accounts, and sites lapsed past the 14-day grace are unlisted**, so
  their own domain stops serving HTTPS. Visitors get a browser security error, not the "unavailable" page. The same
  holds for a removed or `failed` domain (for example `proof_lost`).
* Losing only the `custom_domain` feature keeps an `active` domain listed; a `pending_tls` one is dropped.
* A site that is only unpublished or a draft stays listed.

**What's involved.** `app/site_builder/domain_policy.py` (`secure_hostname`, the refusal), `app/site_builder/domains.py`
(the `secure` lookup, `certificate_hostnames`), `app/api/v1/endpoints/site_domain_ask.py` (the list, same edge key and
limiter as `ask`). No migration, no new setting. Server side in `luran-sites`: one added nginx catch-all
(`deploy/edge/luran-sites-custom.conf`) and a script on a 2-minute timer (`deploy/cert-sync.sh`); runbook
`docs/runbook/custom-domains-edge.md`, background `docs/sop/site-custom-domain-certificates.md`.

**Verification.** Tests: `test_domains_policy.py`, `test_domains_api.py`, `test_domains_security.py` (210 domain
tests passed when the list landed). Captures from the running app with a fake DNS zone and TLS probe (all four
`secure` statuses, the 422, the list empty / filled / 401 / 404); deactivated and lapsed lists through the test client.
See the FE guide's verification table.

**Staging install, 2026-12-31** (renderer `sha-0c7f8a8`). The owner ran the edge runbook, steps 1-5. These results
were reported by the session that watched the deploy; they were not re-run while writing this.

| Check on staging | Result |
|---|---|
| `/api/v1/internal/` on the public API host (blocked in `/etc/nginx/sites-available/luran`) | 404 |
| New nginx vhosts; API on port 8001 | installed. `nginx -t` passed with `protocol options redefined for 0.0.0.0:443` warnings (`luran-sites-staging:24`, another project's site file): server blocks on one address and port declare different `listen` options (such as `http2`), and nginx applies them to the whole socket. Every host checked still answered; which block differs was not investigated. |
| `luran-cert-sync` service and timer | service ran clean, timer enabled |
| From outside: staging API, sites, a test site, another project's site on the same server | all 200 |
| A name nobody has connected | refused at TLS |

**Real domain test, 2026-12-31** (a domain the owner controls, subdomain form). Certificate issued about 16:58 WAT and the
domain `active` by 17:06; checked at 17:09: the address answers 200 and `secure.<domain>` answers 303, both with a
trusted Let's Encrypt certificate.

**Found:** Between the certificate being installed and the domain turning `active`, the address shows the renderer's "There is no site at this address" page. The sweep ran every 10 minutes, so this could last about that long. **Fixed on branch `fix/site-domain-faster-checks`, not yet deployed** (next section).

**Not verified:** a root (apex) domain, removal or takedown on the server, certificate renewal.

**Operate / roll back.** Nothing new to set beyond Release 1's settings; the list needs `SITE_DOMAIN_ASK_KEYS`
(404 without one). The script calls the API on the server's loopback address; the public API vhost must not serve
`/api/v1/internal/`. Rolling the API back to before this removes the route: the script then changes nothing (it acts
only on a 200), so certificates already installed keep being served but stop following takedowns. Disable its timer
too.

## Faster automatic checks (2026-12-31)

**What shipped.** A new claim is checked about every minute without the owner pressing anything, then less often as
it ages. Branch `fix/site-domain-faster-checks`. **Not yet merged or deployed.**

**Why.** The sweep ran every 10 minutes and a claim was due again after 5 or 30 minutes. Owners saw nothing happen and
did not know to press "Check now"; a new address also showed "There is no site at this address" for up to about 10
minutes after its certificate was installed.

| `status` | Age | Due again after |
|---|---|---|
| `pending_dns` | from `created_at`: < 30 min / < 2 h / < 24 h / older | 50 s / 5 min / 10 min / 30 min |
| `verified` | from `verified_at` (else `created_at`): < 30 min / older | 50 s / 5 min |
| `pending_tls` | from `dns_report.routed_at` (else `verified_at`, else `created_at`): < 30 min / older | 50 s / 5 min |
| `active` | any | unchanged: 24 h, 1 h or 5 min for the `secure.` name |

| Decision | Why / rejected alternative |
|---|---|
| "Every minute" is 50 s | a full 60 s would miss the next tick over a little jitter and become 2 minutes |
| The failure back-off (doubling, at most a day) applies on top of the age interval | a broken row still backs away; a young one starts from 100 s instead of an hour |
| A claim (not `active`) whose proof lookup is `unknown` counts as a failure, like a check that ran out of time | found in review: a nameserver that never answers fails inside the 8 s budget (about 6 s), so the row was retried every 50 s for good. Active domains are left out: their pace is 5 minutes or slower, and counting it would put a pending `secure.` certificate check off by a day after one blip |
| A run takes at most 3 rows of one tenant (`SWEEP_PER_TENANT`), cut in the query before the batch limit | found in review: one tenant's 10 slow claims exceeded the 40 s and starved everyone. Cutting in the query means the rows left out take no room in the batch of 50 and are not written to |
| The sweep starts no new row after 40 s (`SWEEP_BUDGET_S`); the check is before anything is written to the row | a run hands its worker slot back to website builds. Rows not reached stay due, oldest first. Runs queued while all slots are busy can still overlap; `skip_locked` and the due check keep rows safe |
| The move into `pending_tls` records `dns_report.routed_at`; it is dropped when the row leaves the bound states and set afresh by a later move | counting from `verified_at` left a routing record added more than 30 minutes after the proof on the 5 minute step, so "no site at this address" could still last about 5 minutes. A column was rejected: no migration needed |
| `SWEEP_INTERVALS` stays: the swept statuses and the slowest interval of each; `CLAIM_PACE` holds the faster steps | no new setting or migration |

**What's involved.** `app/site_builder/domains.py` (`_interval`, `_next_check`, `CLAIM_PACE`, `sweep`),
`app/workers/site_builder.py` (the cron). Domain objects gain `routed_at` (`view`; `null` unless `pending_tls` or
`active`) for the dashboard; there is no response schema class to change. No migration, setting, permission, plan,
certificate, hold or rate-limit change.

**Behaviour to know.**

* The sweep stamps `last_checked_at`, which "Check now" also reads for its cooldown
  (`SITE_DOMAIN_CHECK_COOLDOWN_S`, 10 s). For a new claim, looked at about once a minute, a press can now often answer
  429 `check_too_soon`. The cooldown logic was deliberately left as it is.
* With a run every minute, the 5 minute `secure.` rechecks now happen after about 5 minutes; they used to wait for the
  next 10-minute run.
* A name still without a certificate 30 minutes after it was routed is due every 5 minutes. A claim already in
  `pending_tls` at deploy time has no `routed_at` and is paced from `verified_at`.

**Verification.** Tests only (`tests/site_builder/test_domains_security.py`): each age step, back-off, active
unchanged, every place that sets the next look, the 40 s limit leaving rows untouched, the cron, the cooldown after a
sweep, `routed_at` (recorded, kept, dropped, recorded afresh, shown), the unanswered-proof back-off and the
per-tenant limit. The domain test files pass on a scratch Postgres and Redis. Not run live or on staging.

**Operate / roll back.** Nothing to set: deploy the API and the site-builder worker. Roll back by reverting; no data
changes. If lookups are slow and rows fall behind, they are delayed, not lost.

**Limits that remain.** After a resolver outage on our side, claims have backed off (up to a day) until their next
look or a "Check now". A claim whose proof answers while its routing lookup goes unanswered is not backed off; the
3-per-tenant limit bounds what it can take from a run.

## Follow-ups
* **Downgrade drift (remaining part):** a tenant that loses `custom_domain` keeps its already-active domains serving
  (new and unfinished claims are blocked, see above). Decide whether the lapse job should disable them.
* **Staff UI** to lift a hold or reassign a disputed name (today SQL).
* ~~**Install on staging** (owner).~~ Done 2026-12-31 (see Verification above).
* ~~**"No site here" while a new domain waits to turn active**: sweep `pending_tls` more often.~~ Fixed on
  `fix/site-domain-faster-checks`, not yet deployed ("Faster automatic checks" above). It is shorter, not gone: the
  renderer could still say the address is nearly ready.
* Check the new timing on staging with a real domain after deploying.
* "Check now" can be refused because the sweep just looked: consider not counting the sweep's look in the cooldown.
* ~~**Stage 2:** serve `secure.<domain>` and list it for certificates.~~ Built 2026-12-31: `docs/sop/site_secure_checkout.md` (the rows above about `secure.` not being served or listed describe stage 1).
* Decide whether a suspended or lapsed site's own domain should keep a certificate so visitors see the
  "unavailable" page instead of a browser error.
* **Dashboard UI:** the Domains panel is built on the `feature/site-own-address` branch of `luran-dashboard`, not
  merged.
* `tls_failed` is not produced; the probe detail is informational.
* Renderer: none. Cloudflare-proxied records fail the routing check by design.
* Hold defaults (60 days; permanent abuse holds) are a guess: revisit once support has a rhythm. `SITE_DOMAIN_RETIRE_HOLD_DAYS=0` makes removal holds permanent again.
* The per-tenant in-flight cap is per process (not shared across workers); the hourly Redis limiter is the global bound.
* No staff UI to clear an abuse hold (SQL on `site_retired_domains`).
* Notify the owner (email) when a domain turns `failed` or the proof goes missing (nothing is sent today).
