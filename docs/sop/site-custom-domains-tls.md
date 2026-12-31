# Decision: TLS for customer custom domains (Cloudflare for SaaS vs on-demand TLS)

> **Superseded 2026-12-31.** This describes an earlier option (Caddy on-demand TLS behind an nginx split). The built
> design is **one added nginx catch-all plus a scheduled script** in the `luran-sites` repo (`deploy/cert-sync.sh`),
> fed by `GET /api/v1/internal/site-domains/certificates`. Runbook: `luran-sites`
> `docs/runbook/renderer-staging.md` Step 10; background: `docs/sop/site-custom-domain-certificates.md` there. Built,
> not yet installed or tried on staging. The comparison below is kept for the record.

**Status:** recommendation for the lead and the owner. Nothing here is built or deployed: the backend ships the
*decision input* (the `ask` endpoint and the domain state machine, SOP `docs/sop/site_builder_custom_domains.md`);
issuing certificates and touching the VPS are separate infra work.
**Date:** 2026-12-19. Prices and limits were checked against the vendors' pages on this date; re-check before buying.

## The problem

A tenant's site is served by one multi-tenant renderer. When `www.theirshop.com` points at us, someone has to
terminate TLS for that name with a certificate that browsers trust, issue it without a human, renew it for ever, and
**refuse to issue one for a name we do not host** (otherwise anyone can make our edge request certificates for
arbitrary names). Two realistic ways to do it:

| | A. Cloudflare for SaaS (custom hostnames) | B. Caddy (or nginx) on-demand TLS with an `ask` endpoint |
|---|---|---|
| Who terminates TLS | Cloudflare's edge, in front of our origin | our own edge process on the VPS |
| Who issues and renews | Cloudflare (DigiCert / Let's Encrypt / Google CAs, you pick) | our process, via ACME (Let's Encrypt, ZeroSSL) |
| What decides "may this name get a certificate" | we call the Cloudflare API to create a *custom hostname* per active domain | the edge calls our `ask` endpoint per unknown SNI |
| What the customer points at | a CNAME to a hostname on our Cloudflare zone ("fallback origin" / "custom hostnames target") | a CNAME to our hostname, or A records to our IP |
| Root domains (apex) | **hard**: a CNAME is not allowed at the apex; Cloudflare's answer is apex proxying (Enterprise) or dedicated IPs; otherwise the customer must move DNS to Cloudflare or use their DNS host's ALIAS | **easy**: A record to our stable IP works; ALIAS works too |
| Per-hostname cost | first 100 hostnames free, then **$0.10 per hostname per month** (Free, Pro and Business; Enterprise custom), soft cap 50,000 on non-Enterprise | none (our VPS) |
| DDoS / WAF / bot protection for tenant sites | included (their traffic is proxied) | none beyond what we build |
| New moving parts for us | Cloudflare account, API token, a zone, webhook/polling for validation status | a Caddy (or nginx+lua) process, persistent cert storage, ACME rate-limit awareness |
| Lock-in | high (hostnames live in their account; a move means every customer edits DNS if the target changes) | low (the CNAME target is ours) |

## How each one gets abused (takeover and abuse limits)

Both need the same first line of defence, which the backend now provides: **no hostname is ever served, or allowed
a certificate, until its owner proved DNS control** (a per-claim random TXT token) **and** the name routes to us.

### A. Cloudflare for SaaS

| Risk | What happens | Mitigation |
|---|---|---|
| Custom-hostname pre-hijack | if we create the Cloudflare custom hostname *before* the owner proves control, a third party who points the name at us first can have traffic served | create the hostname only from `verified` (after our TXT proof), never from `pending_dns` |
| Dangling record | the customer deletes their site but leaves the CNAME; the name still reaches our zone and a later tenant could claim it | our retirement hold: a name that ever served is reserved to its former owner; remove the Cloudflare hostname when the domain is removed |
| Hostname-count exhaustion | an attacker adds thousands of hostnames to burn the paid quota | per-tenant cap (10), add rate limit, plan gate (Professional+): quota burn requires paying accounts |
| Orange-cloud customers | a customer already on Cloudflare proxies the CNAME; Cloudflare-to-Cloudflare routing needs the target to be on the same account or enterprise features | tell them "DNS only"; our routing check rejects proxied records |
| Account/API compromise | one API token controls every customer's TLS | scoped token, stored like other secrets, rotated |
| Vendor-side validation delays | Cloudflare DCV can take minutes to hours and can fail on CAA records | surface `pending_tls` honestly; our UI says "usually minutes" |

Abuse limits: the 50,000 cap and the per-hostname fee are the ceiling; certificates are Cloudflare's problem, so
Let's Encrypt limits are not ours.

### B. On-demand TLS with an `ask` endpoint

| Risk | What happens | Mitigation |
|---|---|---|
| **`ask` answers yes too easily** | anyone can open a TLS connection with any SNI; if `ask` approves unknown names, our edge requests certificates for them, floods the CA and gets us rate-limited or banned; a name we approve but do not serve gets a valid certificate for a site that is not ours | `ask` approves **only** `pending_tls` and `active` domains of a site that is not suspended, whose tenant is active and whose plan is not past lapse grace; everything else 403. The platform's own wildcard is handled by a separate path, not by `ask` |
| Unauthenticated `ask` | the endpoint leaks which names are customers, or can be hammered | edge key required (`SITE_DOMAIN_ASK_KEYS`, constant-time compare, auth-failure limiter); no key configured means 404; the **public edge must not proxy `/api/v1/internal/*`**, the edge calls the API over the private compose network |
| SNI flood | an attacker sends millions of handshakes for random names; each unknown name triggers an `ask` call | `ask` is a primary-key lookup and rate limited per caller (3,000/min); Caddy has its own on-demand limiter (about 10 issuances per 10 seconds) and caches positive answers; put an nginx `limit_conn`/`limit_req` on the SNI path |
| Let's Encrypt limits | 50 new certificates per registered domain per 7 days, 5 per identical name set per 7 days (renewals exempt); a tenant with dozens of subdomains of one domain, or a flapping name, can hit them | our per-tenant cap of 10 keeps one registered domain far below 50; `ask` only approves proven names, so retry storms are bounded; use ZeroSSL as a second issuer |
| Dangling record / takeover | the customer leaves, the CNAME stays, someone else claims the name | same retirement hold and `ask` deny after removal (verified live: capture 47 in the FE guide); a *certificate already issued* for a removed name stays in storage until it expires (up to 90 days) but is never served because the renderer returns 404 for an unmapped host |
| Key theft | the edge's ACME account key and every private key sit on the VPS disk | disk permissions, backups of the cert volume encrypted, no shared volume with app containers |
| Edge outage = no new certs | if the API is down, `ask` fails closed (no issuance); existing certificates keep serving | acceptable; monitor `ask` 5xx |

Abuse limits that are *ours*: cap per tenant, hourly add/check limits, the claim expiry (7 days) and the proof-lost
grace (7 days) all live in the backend and are configurable.

## Recommendation

**For Release 1 use B: on-demand TLS with Caddy, fronted by the existing nginx through an SNI split, driven by our
`ask` endpoint.** Move to A later if the numbers or the threat model change.

Why B first:
1. **Root domains.** Most small-business owners will type `theirshop.ng`, and many registrars in our market have no
   ALIAS/ANAME. With B they can use two A records to our stable IP. With A, apex support is an Enterprise
   feature or a DNS migration, which is a conversion killer.
2. **Cost and lock-in.** $0 against $0.10 per hostname per month (1,000 hostnames is about $90 a month, 10,000
   about $990). Trivial later, free now; lock-in is the real cost of A.
3. **We already own the control point.** The hard part is the allow-list, and the backend already has it. B is
   mostly configuration.
4. **Small footprint now.** Expected volume in R1 is tens of domains, far inside Let's Encrypt limits.

When to switch to A (or add it): sustained DDoS against tenant sites (A brings Cloudflare's network in front of
them), a need for a WAF, more than a few thousand domains, or the edge on a single VPS becoming a reliability risk.
The state machine does not change: A replaces "the edge calls `ask`" with "a worker creates the custom hostname
when a domain becomes `verified`".

### Shape of B (for the infra owner, **not built here**)

```
internet :443
  └─ nginx (stream, ssl_preread)        # existing edge
        ├─ SNI *.<sites base domain> and our own hosts  ──► existing nginx http server (wildcard cert)
        └─ any other SNI                                 ──► caddy :8443 (on_demand_tls, ask)
                                                                 │ GET /api/v1/internal/site-domains/ask?domain=<sni>
                                                                 ▼ (private network, edge key)
                                                              luran API  ──► 200 allowed / 403 denied
                                         caddy reverse_proxy ──► luran-sites renderer (Host header preserved)
```

* Caddy: `on_demand_tls { ask http://<edge-key-user>:<key>@api:8000/api/v1/internal/site-domains/ask }`. Caddy cannot
  set a header on `ask`, so the key is sent as the Basic-auth password, which the endpoint accepts (it also accepts
  `Authorization: Bearer <key>` and `X-Edge-Key`). Keep the URL on the private network.
* The `ask` call has a short timeout in Caddy (about 10 seconds): the endpoint is a single indexed lookup.
* Persist Caddy's `/data` volume; back it up; the ACME account lives there.
* nginx must **404 `/api/v1/internal/*` on the public listener** (a one-line `location` block).
* Set `SITE_DOMAIN_CNAME_TARGET` (e.g. `edge.<our domain>`), `SITE_DOMAIN_EDGE_IPS` (the stable IPs), and
  `SITE_DOMAIN_TLS_PROBE_ADDRESS` (the edge's address) so the backend can move `pending_tls` to `active` by doing a
  TLS handshake **to our own edge** with the customer's name as SNI. The probe never connects to the customer's
  server. Until the probe address is set, a routed domain waits in `pending_tls` (honest, not wrong).
* The first handshake for a new name triggers issuance (a few seconds). The backend's probe is the thing that
  warms it, so the owner does not see a certificate error.
* Rotate keys by setting two in `SITE_DOMAIN_ASK_KEYS` (at most two, each at least 32 characters).

### What stays out of scope here

No issuance code, no VPS change, no nginx or Caddy file is committed. The backend answers "may this name have a
certificate", and the infra work consumes it.

## Open questions for the owner

1. Is a stable public IPv4 for the edge available (needed for apex A records)? If the edge can only be reached by a
   changing address, B loses its main advantage.
2. The retirement hold is now 60 days by default (`SITE_DOMAIN_RETIRE_HOLD_DAYS`; 0 = permanent; a hold from a lapsed proof always ends; abuse holds, from an actioned report, last until staff lift them). Is 60 days right?
3. Who handles `domain_in_use` and `domain_unavailable` disputes (the message says "contact support")? There is no
   staff UI to lift a hold yet; today it is a SQL delete on `site_retired_domains`.

## Sources

* Cloudflare for SaaS plans and pricing: https://developers.cloudflare.com/cloudflare-for-platforms/cloudflare-for-saas/plans/
* Cloudflare for SaaS quotas and billing: https://developers.cloudflare.com/cloudflare-for-platforms/cloudflare-for-saas/quotas-and-billing/
* Let's Encrypt rate limits: https://letsencrypt.org/docs/rate-limits/
* Caddy on-demand TLS `ask` behaviour (community and source): https://caddy.community/t/tls-ask-url-frequency/3542 and https://community.letsencrypt.org/t/blocking-some-on-demand-issuance-caused-by-internet-scanning/245553
