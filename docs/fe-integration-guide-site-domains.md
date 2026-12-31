# Site Builder: custom domains — frontend integration guide

Every request and response below is copied from a REAL response captured against the running app
(`scripts/capture_site_domains.py`, files in `docs/fe-integration-captures/site-domains/`, 68 captures; the old certificate-list capture `39a` was replaced, see 8.1).
The 37 `gaps-*.json` files in the same folder (failed states, plan and account gates, limits) come from
`tests/site_builder/capture_guide_gaps_b_domains.py`: the same app through its test client (real routing, auth,
Postgres and Redis limiters; fake DNS and TLS probe; timers forced by setting a date back in the database).
The first script empties the folder, so run the second one after it. The
captured hostnames are obviously fake (`*.example-glow-salon.com`, `*.example.test`; no real DNS is queried); IDs, tokens and timestamps are
from throwaway local data and change on every run. Where something could not be exercised live it is marked
**NOT LIVE** and says where the shape came from. See the verification table at the end.

**State of the feature (2026-12-31):** installed on staging and tried there with a real domain. The part that
gets certificates lives in `luran-sites` (`deploy/cert-sync.sh`).

**Changed 2026-12-31, faster automatic checks (not yet deployed):** the background job looks at a new claim about
every minute, then less often as it ages (section 4). Every domain object gains one field, `routed_at` (section 2);
no endpoint changed. The captures were not re-taken, so **they do not show `routed_at`**; the field and the new timing
come from the code and its tests only.

**Changed 2026-12-31, checkout on the secure address:** `secure.<domain>` is now served (checkout opens there once
its record and certificate are in place) and the certificate list carries it. Details and captures:
`docs/fe-integration-guide-site-payments.md` sections 2a, 7a and 7b. The captures in this guide were taken before that
change; the domain object's shape did not change.

**Changed for "own web address" stage 1:** every domain object has a third DNS record, `records.secure`; a new
422 `domain_secure_reserved`; a new internal certificate list (section 8, the FE never calls it); and an address
that leaves that list loses HTTPS (section 5, item 9).

## 1. What this is

A site owner on Professional or higher can put their published website on their own address
(`www.theirshop.com`) instead of `their-shop.<sites domain>`. Connecting an address is a **claim** that moves
through a small state machine while the owner edits DNS at their registrar:

1. The owner types the address. We hand back three DNS records to create: a **TXT proof** record (proves they own
   the name), a **routing** record (a CNAME to us, or A/ALIAS for a root domain) and a **secure** record (a CNAME
   for `secure.<their domain>`, where checkout opens once it is ready: see section 5, item 2).
2. We look the records up (on a timer, and when the owner presses "Check now").
3. When both are right and the certificate is issued, the address goes **active** and the website is served on it.

The backend never serves anything for an address that has not proven ownership.

| Who | Calls | Auth |
|---|---|---|
| Dashboard (FE) | `/api/v1/sites/{siteId}/domains...` | the owner's JWT. **Reads: any signed-in user of the tenant. Writes (add, check, make primary, remove): tenant admin** |
| Renderer (server) | existing `GET /api/v1/public/sites/by-host` | `X-Renderer-Key`; **no renderer change was needed** (section 7) |
| Edge / TLS server | `GET /api/v1/internal/site-domains/certificates` and `/ask` | an edge key; **never the FE** (section 8) |

The tenant API answers `{ "data": ... }`. Its errors are flat `{ "code", "message", ... }`. Two exceptions you will
meet: an unauthenticated call is `{ "detail": "Could not validate credentials" }` and a malformed body is FastAPI's
`{ "detail": [ ... ] }` (both in section 6).

## 2. The domain object (read this first)

Every endpoint that returns a domain returns the same shape. Fields the FE should use:

| Field | Meaning |
|---|---|
| `status` | `pending_dns` → `verified` → `pending_tls` → `active`, or `failed`. (`removed` is never returned: a removed domain is a 404.) |
| `next_step` | what the owner should do next, **drive the UI from this**: `add_proof_record`, `add_routing_record`, `wait_for_certificate`, `none`, `fix_and_recheck`, `add_again`, `contact_support`, `restore_proof_record` |
| `is_apex` | `true` for a root domain (`example.com`); routing instructions differ (section 5) |
| `is_primary` | the address visitors are sent to; the platform address redirects to it |
| `records.proof` | `{type, name, value, status}`: the TXT record to create. `status`: `not_checked`, `found`, `missing`, `unknown` |
| `records.routing` | what to point the name at. **Nesting trap:** a normal subdomain has `value` (a CNAME target); a root domain has `values` (an array of IPs) **and** `alias_target` instead, and a `note` explaining it. `status`: `not_checked`, `ok`, `missing`, `unknown` |
| `records.secure` | `{type, name, value, status}`, always a `CNAME`, for root domains too (the name is `secure.<domain>`: beside `www`, under any other name, so `example.com` and `www.example.com` get the **same** record). `status`: `not_checked`, `ok`, `missing`, `unknown`. **It never changes `status` or `next_step`.** No `note` and no `values` here |
| `seen` | what our lookup actually saw: `proof_values`, `cname`, `addresses` (arrays). Show it in a "what we found" panel so the owner can spot a typo |
| `tls` | `{status: none/pending/active, detail}`; `detail` is a short machine string (`not_configured`, `certificate_served`) or `null` |
| `failure` | `null`, or `{code, message}` **only while `status` is `failed`** |
| `claim_expires_at` | while unproven (`pending_dns`): the claim lapses then. `null` once the proof is found. **It stays set on a claim that failed without ever being proven** (`claim_expired`, `domain_in_use`, `domain_unavailable`), so do not show a countdown from it unless `status` is `pending_dns` |
| `proof_lost_at`, `proof_grace_ends_at` | set when a proven domain's TXT record has gone missing (section 5) |
| `verified_at`, `active_at`, `last_checked_at`, `check_count` | timestamps (ISO-8601, UTC) and a counter |
| `routed_at` | **NOT LIVE: taken from tests, not in the captured bodies.** When we found the name pointing at us and started waiting for its certificate (ISO-8601 with offset). Present on every domain object: a string only while `status` is `pending_tls` or `active`, otherwise `null`. Can also be `null` on those two for a domain routed before this field existed. Use it to show how long "securing your address" has taken |

`records.proof.status`, `records.routing.status` and `records.secure.status` are **null-safe strings, never booleans**: do not treat "not
`found`" as "wrong". `unknown` means our DNS lookup itself failed (an outage); nothing changes status on `unknown`
(it does slow the automatic looks: section 4).

## 3. Endpoints

| Method and path | Purpose | Success | Notes |
|---|---|---|---|
| `GET /sites/{siteId}/domains` | list the site's domains (removed ones are hidden) | 200 `{data:[...]}` | |
| `POST /sites/{siteId}/domains` | claim an address | 201 `{data:{...}}` | body `{ "hostname": "www.example.com" }`; nothing is looked up yet |
| `GET /sites/{siteId}/domains/{domainId}` | one domain | 200 | |
| `POST /sites/{siteId}/domains/{domainId}/check` | look the records up now and advance | 200 `{data:{...}}` | cooldown 429 (section 6) |
| `POST /sites/{siteId}/domains/{domainId}/primary` | make an **active** domain the main address | 200 | 409 `domain_not_active` otherwise |
| `DELETE /sites/{siteId}/domains/{domainId}` | disconnect | 204, no body | the address stops being served at once; see section 9 |

### 3.1 List (empty) and unauthenticated

*Capture `01-list-empty.json`.*

```
GET /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": []
}
```

*Capture `02-unauthenticated.json`.*

```
GET /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains

HTTP 401
content-type: application/json
{
  "detail": "Could not validate credentials"
}
```

### 3.2 Add an address

The owner types the address. Case and a trailing dot are ignored (`WWW.Example.COM.` is `www.example.com`).

*Capture `03-add-www.json`. An owner adds the address they want. Nothing is looked up and nothing is served yet.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "www.example-glow-salon.com"
}

HTTP 201
content-type: application/json
{
  "data": {
    "id": "8bc1df10-f425-4579-aad9-c962624b1523",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "www.example-glow-salon.com",
    "status": "pending_dns",
    "is_apex": false,
    "is_primary": false,
    "next_step": "add_proof_record",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.www.example-glow-salon.com",
        "value": "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G",
        "status": "not_checked"
      },
      "routing": {
        "type": "CNAME",
        "name": "www.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "not_checked"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "not_checked"
      }
    },
    "seen": {
      "proof_values": [],
      "cname": [],
      "addresses": []
    },
    "tls": {
      "status": "none",
      "detail": null
    },
    "failure": null,
    "claim_expires_at": "2027-01-07T12:07:11.509485+01:00",
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": null,
    "active_at": null,
    "last_checked_at": null,
    "check_count": 0,
    "created_at": "2026-12-31T12:07:11.471856+01:00",
    "updated_at": "2026-12-31T12:07:11.471856+01:00"
  }
}
```

A **root domain** gets different routing instructions. Note `records.routing.values` / `alias_target` (not `value`)
and the plain-language `note` to show:

*Capture `04-add-apex.json`. A root domain gets different routing instructions (no CNAME).*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "example-glow-salon.com"
}

HTTP 201
content-type: application/json
{
  "data": {
    "id": "e599fb59-0a67-40de-ae33-ee919ea47591",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "example-glow-salon.com",
    "status": "pending_dns",
    "is_apex": true,
    "is_primary": false,
    "next_step": "add_proof_record",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.example-glow-salon.com",
        "value": "luran-site-verify=G4tnVfOJqMk7RWoGL6NR9pBtnpOFlnL5",
        "status": "not_checked"
      },
      "routing": {
        "type": "A or ALIAS",
        "name": "example-glow-salon.com",
        "values": [
          "203.0.113.10"
        ],
        "alias_target": "cname.sites.example.test",
        "note": "A root domain cannot use a CNAME. Point it at the addresses above with A/AAAA records, or use your DNS host's ALIAS/ANAME/CNAME-flattening record to cname.sites.example.test. Many people use www.example-glow-salon.com as the main address instead.",
        "status": "not_checked"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "not_checked"
      }
    },
    "seen": {
      "proof_values": [],
      "cname": [],
      "addresses": []
    },
    "tls": {
      "status": "none",
      "detail": null
    },
    "failure": null,
    "claim_expires_at": "2027-01-07T12:07:11.527957+01:00",
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": null,
    "active_at": null,
    "last_checked_at": null,
    "check_count": 0,
    "created_at": "2026-12-31T12:07:11.524017+01:00",
    "updated_at": "2026-12-31T12:07:11.524017+01:00"
  }
}
```

Both answers carry the same `records.secure` (`secure.example-glow-salon.com`). The `secure.` address itself is
not something the owner adds; it is refused (422 `domain_secure_reserved`, capture `13a`, section 6.2).

Adding the same name again (same tenant):

*Capture `05-add-duplicate.json`. Same name again (case and trailing dot ignored).*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "WWW.EXAMPLE-GLOW-SALON.COM."
}

HTTP 409
content-type: application/json
{
  "code": "domain_exists",
  "message": "You have already added this domain."
}
```

### 3.3 Re-check

`POST .../check` does the DNS lookup **now**. It is also run automatically by a background job (about every minute
while a claim is new, less often as it ages, daily for active ones: section 4), so the owner does not have to press
it; it just makes the feedback instant. Before any record exists:

*Capture `19-check-before-any-dns.json`. Nothing published yet: still pending, and what was seen is shown.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/8bc1df10-f425-4579-aad9-c962624b1523/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "8bc1df10-f425-4579-aad9-c962624b1523",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "www.example-glow-salon.com",
    "status": "pending_dns",
    "is_apex": false,
    "is_primary": false,
    "next_step": "add_proof_record",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.www.example-glow-salon.com",
        "value": "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G",
        "status": "missing"
      },
      "routing": {
        "type": "CNAME",
        "name": "www.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "not_checked"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "not_checked"
      }
    },
    "seen": {
      "proof_values": [],
      "cname": [],
      "addresses": []
    },
    "tls": {
      "status": "none",
      "detail": null
    },
    "failure": null,
    "claim_expires_at": "2027-01-07T12:07:11.509485+01:00",
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": null,
    "active_at": null,
    "last_checked_at": "2026-12-31T12:07:14.887013+01:00",
    "check_count": 1,
    "created_at": "2026-12-31T12:07:11.471856+01:00",
    "updated_at": "2026-12-31T12:07:14.892553+01:00"
  }
}
```

Pressing it again straight away is refused with a 429 and a `retry-after` header. The default cooldown is 10 seconds
(the capture ran with a 3 second cooldown, hence "2 seconds"). Disable the button until `retry_after_seconds` has
passed:

*Capture `20-check-too-soon.json`. Immediately again: the cooldown answers 429 before any lookup.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/8bc1df10-f425-4579-aad9-c962624b1523/check
Authorization: <jwt-placeholder>

HTTP 429
retry-after: 2
content-type: application/json
{
  "code": "check_too_soon",
  "message": "This domain was just checked. Try again in 2 seconds.",
  "retry_after_seconds": 2
}
```

The owner has added the TXT record. We found it and the status moves to `verified`; routing is not there yet.
`seen.proof_values` shows exactly what we saw:

*Capture `21-check-proof-found-no-routing.json`. The owner added the TXT record (written to the fake zone).*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/8bc1df10-f425-4579-aad9-c962624b1523/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "8bc1df10-f425-4579-aad9-c962624b1523",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "www.example-glow-salon.com",
    "status": "verified",
    "is_apex": false,
    "is_primary": false,
    "next_step": "add_routing_record",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.www.example-glow-salon.com",
        "value": "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G",
        "status": "found"
      },
      "routing": {
        "type": "CNAME",
        "name": "www.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "missing"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "missing"
      }
    },
    "seen": {
      "proof_values": [
        "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G"
      ],
      "cname": [],
      "addresses": []
    },
    "tls": {
      "status": "none",
      "detail": null
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:18.126781+01:00",
    "active_at": null,
    "last_checked_at": "2026-12-31T12:07:18.126781+01:00",
    "check_count": 2,
    "created_at": "2026-12-31T12:07:11.471856+01:00",
    "updated_at": "2026-12-31T12:07:18.129019+01:00"
  }
}
```

The CNAME is in place and the name routes to us. Now we wait for the certificate (`pending_tls`). In this capture no
edge probe was configured, hence `tls.detail: "not_configured"`; on a configured environment the detail is the probe
result:

*Capture `24-check-routed-waiting-for-certificate.json`. The CNAME is in place; no certificate yet (the probe is not satisfied).*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/8bc1df10-f425-4579-aad9-c962624b1523/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "8bc1df10-f425-4579-aad9-c962624b1523",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "www.example-glow-salon.com",
    "status": "pending_tls",
    "is_apex": false,
    "is_primary": false,
    "next_step": "wait_for_certificate",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.www.example-glow-salon.com",
        "value": "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G",
        "status": "found"
      },
      "routing": {
        "type": "CNAME",
        "name": "www.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "ok"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "missing"
      }
    },
    "seen": {
      "proof_values": [
        "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G"
      ],
      "cname": [
        "cname.sites.example.test"
      ],
      "addresses": []
    },
    "tls": {
      "status": "pending",
      "detail": "not_configured"
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:18.126781+01:00",
    "active_at": null,
    "last_checked_at": "2026-12-31T12:07:21.364391+01:00",
    "check_count": 3,
    "created_at": "2026-12-31T12:07:11.471856+01:00",
    "updated_at": "2026-12-31T12:07:21.366753+01:00"
  }
}
```

Certificate served: the domain is **active**, and being the site's first domain it became primary:

*Capture `30-check-active.json`. The certificate is served (stood in for by the fake probe): the domain is live and is the main address.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/8bc1df10-f425-4579-aad9-c962624b1523/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "8bc1df10-f425-4579-aad9-c962624b1523",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "www.example-glow-salon.com",
    "status": "active",
    "is_apex": false,
    "is_primary": true,
    "next_step": "none",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.www.example-glow-salon.com",
        "value": "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G",
        "status": "found"
      },
      "routing": {
        "type": "CNAME",
        "name": "www.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "ok"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "missing"
      }
    },
    "seen": {
      "proof_values": [
        "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G"
      ],
      "cname": [
        "cname.sites.example.test"
      ],
      "addresses": []
    },
    "tls": {
      "status": "active",
      "detail": "certificate_served"
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:18.126781+01:00",
    "active_at": "2026-12-31T12:07:24.624174+01:00",
    "last_checked_at": "2026-12-31T12:07:24.624174+01:00",
    "check_count": 4,
    "created_at": "2026-12-31T12:07:11.471856+01:00",
    "updated_at": "2026-12-31T12:07:24.628193+01:00"
  }
}
```

In the captures so far `records.secure.status` is `missing` while the domain is already `active`: it holds nothing
back. Once the owner publishes the `secure.` CNAME, the next check says `ok`:

*Capture `34a-check-secure-record-published.json`. The owner added the `secure.` CNAME too (written to the fake zone).*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/8bc1df10-f425-4579-aad9-c962624b1523/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "8bc1df10-f425-4579-aad9-c962624b1523",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "www.example-glow-salon.com",
    "status": "active",
    "is_apex": false,
    "is_primary": true,
    "next_step": "none",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.www.example-glow-salon.com",
        "value": "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G",
        "status": "found"
      },
      "routing": {
        "type": "CNAME",
        "name": "www.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "ok"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "ok"
      }
    },
    "seen": {
      "proof_values": [
        "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G"
      ],
      "cname": [
        "cname.sites.example.test"
      ],
      "addresses": []
    },
    "tls": {
      "status": "active",
      "detail": "certificate_served"
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:18.126781+01:00",
    "active_at": "2026-12-31T12:07:24.624174+01:00",
    "last_checked_at": "2026-12-31T12:07:27.904820+01:00",
    "check_count": 5,
    "created_at": "2026-12-31T12:07:11.471856+01:00",
    "updated_at": "2026-12-31T12:07:27.907169+01:00"
  }
}
```

The `secure.` record is only looked at when the routing record is (`verified`, `pending_tls`, `active`); before
that it is `not_checked`. A DNS outage makes it `unknown` (capture `40`, section 6.4). **NOT LIVE** (tests only): if
the `secure.` lookup alone overruns the check's time budget, `secure` is `unknown` and the rest of the check stands.

*Capture `34-get-domain.json`.*

```
GET /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/8bc1df10-f425-4579-aad9-c962624b1523
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "8bc1df10-f425-4579-aad9-c962624b1523",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "www.example-glow-salon.com",
    "status": "active",
    "is_apex": false,
    "is_primary": true,
    "next_step": "none",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.www.example-glow-salon.com",
        "value": "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G",
        "status": "found"
      },
      "routing": {
        "type": "CNAME",
        "name": "www.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "ok"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "missing"
      }
    },
    "seen": {
      "proof_values": [
        "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G"
      ],
      "cname": [
        "cname.sites.example.test"
      ],
      "addresses": []
    },
    "tls": {
      "status": "active",
      "detail": "certificate_served"
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:18.126781+01:00",
    "active_at": "2026-12-31T12:07:24.624174+01:00",
    "last_checked_at": "2026-12-31T12:07:24.624174+01:00",
    "check_count": 4,
    "created_at": "2026-12-31T12:07:11.471856+01:00",
    "updated_at": "2026-12-31T12:07:24.628193+01:00"
  }
}
```

A root domain whose records are already in place goes straight from `pending_dns` to `active` in one check
(every step that can run, does):

*Capture `35-apex-check-straight-to-active.json`. Every step that can run does: proof, address records and certificate in one check.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/e599fb59-0a67-40de-ae33-ee919ea47591/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "e599fb59-0a67-40de-ae33-ee919ea47591",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "example-glow-salon.com",
    "status": "active",
    "is_apex": true,
    "is_primary": false,
    "next_step": "none",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.example-glow-salon.com",
        "value": "luran-site-verify=G4tnVfOJqMk7RWoGL6NR9pBtnpOFlnL5",
        "status": "found"
      },
      "routing": {
        "type": "A or ALIAS",
        "name": "example-glow-salon.com",
        "values": [
          "203.0.113.10"
        ],
        "alias_target": "cname.sites.example.test",
        "note": "A root domain cannot use a CNAME. Point it at the addresses above with A/AAAA records, or use your DNS host's ALIAS/ANAME/CNAME-flattening record to cname.sites.example.test. Many people use www.example-glow-salon.com as the main address instead.",
        "status": "ok"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "ok"
      }
    },
    "seen": {
      "proof_values": [
        "luran-site-verify=G4tnVfOJqMk7RWoGL6NR9pBtnpOFlnL5"
      ],
      "cname": [],
      "addresses": [
        "203.0.113.10"
      ]
    },
    "tls": {
      "status": "active",
      "detail": "certificate_served"
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:31.135430+01:00",
    "active_at": "2026-12-31T12:07:31.135430+01:00",
    "last_checked_at": "2026-12-31T12:07:31.135430+01:00",
    "check_count": 1,
    "created_at": "2026-12-31T12:07:11.524017+01:00",
    "updated_at": "2026-12-31T12:07:31.139717+01:00"
  }
}
```

### 3.4 Make a domain the main address

Only an active domain can be primary. The platform address (`xxx.<sites domain>`) and the other custom addresses
then redirect to it.

*Capture `36-make-apex-primary.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/e599fb59-0a67-40de-ae33-ee919ea47591/primary
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "e599fb59-0a67-40de-ae33-ee919ea47591",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "example-glow-salon.com",
    "status": "active",
    "is_apex": true,
    "is_primary": true,
    "next_step": "none",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.example-glow-salon.com",
        "value": "luran-site-verify=G4tnVfOJqMk7RWoGL6NR9pBtnpOFlnL5",
        "status": "found"
      },
      "routing": {
        "type": "A or ALIAS",
        "name": "example-glow-salon.com",
        "values": [
          "203.0.113.10"
        ],
        "alias_target": "cname.sites.example.test",
        "note": "A root domain cannot use a CNAME. Point it at the addresses above with A/AAAA records, or use your DNS host's ALIAS/ANAME/CNAME-flattening record to cname.sites.example.test. Many people use www.example-glow-salon.com as the main address instead.",
        "status": "ok"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "ok"
      }
    },
    "seen": {
      "proof_values": [
        "luran-site-verify=G4tnVfOJqMk7RWoGL6NR9pBtnpOFlnL5"
      ],
      "cname": [],
      "addresses": [
        "203.0.113.10"
      ]
    },
    "tls": {
      "status": "active",
      "detail": "certificate_served"
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:31.135430+01:00",
    "active_at": "2026-12-31T12:07:31.135430+01:00",
    "last_checked_at": "2026-12-31T12:07:31.135430+01:00",
    "check_count": 1,
    "created_at": "2026-12-31T12:07:11.524017+01:00",
    "updated_at": "2026-12-31T12:07:31.163826+01:00"
  }
}
```

*Capture `38-primary-of-pending-409.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/3f28e832-6707-458c-a14c-5071f9204e79/primary
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "code": "domain_not_active",
  "message": "Only a domain that is already working can be the main address."
}
```

*Capture `39-list-with-two-live.json`.*

```
GET /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": [
    {
      "id": "8bc1df10-f425-4579-aad9-c962624b1523",
      "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
      "hostname": "www.example-glow-salon.com",
      "status": "active",
      "is_apex": false,
      "is_primary": false,
      "next_step": "none",
      "records": {
        "proof": {
          "type": "TXT",
          "name": "_luran-verify.www.example-glow-salon.com",
          "value": "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G",
          "status": "found"
        },
        "routing": {
          "type": "CNAME",
          "name": "www.example-glow-salon.com",
          "value": "cname.sites.example.test",
          "note": null,
          "status": "ok"
        },
        "secure": {
          "type": "CNAME",
          "name": "secure.example-glow-salon.com",
          "value": "cname.sites.example.test",
          "status": "ok"
        }
      },
      "seen": {
        "proof_values": [
          "luran-site-verify=jQ3Hy0AZ92rwbpFTP0ij0Uu_Vn6u8K8G"
        ],
        "cname": [
          "cname.sites.example.test"
        ],
        "addresses": []
      },
      "tls": {
        "status": "active",
        "detail": "certificate_served"
      },
      "failure": null,
      "claim_expires_at": null,
      "proof_lost_at": null,
      "proof_grace_ends_at": null,
      "verified_at": "2026-12-31T12:07:18.126781+01:00",
      "active_at": "2026-12-31T12:07:24.624174+01:00",
      "last_checked_at": "2026-12-31T12:07:27.904820+01:00",
      "check_count": 5,
      "created_at": "2026-12-31T12:07:11.471856+01:00",
      "updated_at": "2026-12-31T12:07:31.163826+01:00"
    },
    {
      "id": "e599fb59-0a67-40de-ae33-ee919ea47591",
      "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
      "hostname": "example-glow-salon.com",
      "status": "active",
      "is_apex": true,
      "is_primary": true,
      "next_step": "none",
      "records": {
        "proof": {
          "type": "TXT",
          "name": "_luran-verify.example-glow-salon.com",
          "value": "luran-site-verify=G4tnVfOJqMk7RWoGL6NR9pBtnpOFlnL5",
          "status": "found"
        },
        "routing": {
          "type": "A or ALIAS",
          "name": "example-glow-salon.com",
          "values": [
            "203.0.113.10"
          ],
          "alias_target": "cname.sites.example.test",
          "note": "A root domain cannot use a CNAME. Point it at the addresses above with A/AAAA records, or use your DNS host's ALIAS/ANAME/CNAME-flattening record to cname.sites.example.test. Many people use www.example-glow-salon.com as the main address instead.",
          "status": "ok"
        },
        "secure": {
          "type": "CNAME",
          "name": "secure.example-glow-salon.com",
          "value": "cname.sites.example.test",
          "status": "ok"
        }
      },
      "seen": {
        "proof_values": [
          "luran-site-verify=G4tnVfOJqMk7RWoGL6NR9pBtnpOFlnL5"
        ],
        "cname": [],
        "addresses": [
          "203.0.113.10"
        ]
      },
      "tls": {
        "status": "active",
        "detail": "certificate_served"
      },
      "failure": null,
      "claim_expires_at": null,
      "proof_lost_at": null,
      "proof_grace_ends_at": null,
      "verified_at": "2026-12-31T12:07:31.135430+01:00",
      "active_at": "2026-12-31T12:07:31.135430+01:00",
      "last_checked_at": "2026-12-31T12:07:31.135430+01:00",
      "check_count": 1,
      "created_at": "2026-12-31T12:07:11.524017+01:00",
      "updated_at": "2026-12-31T12:07:31.163826+01:00"
    },
    {
      "id": "3f28e832-6707-458c-a14c-5071f9204e79",
      "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
      "hostname": "blog.example-glow-salon.com",
      "status": "pending_dns",
      "is_apex": false,
      "is_primary": false,
      "next_step": "add_proof_record",
      "records": {
        "proof": {
          "type": "TXT",
          "name": "_luran-verify.blog.example-glow-salon.com",
          "value": "luran-site-verify=ZubP3I-f2_mpgrjevEmeadWWUE9-eddd",
          "status": "not_checked"
        },
        "routing": {
          "type": "CNAME",
          "name": "blog.example-glow-salon.com",
          "value": "cname.sites.example.test",
          "note": null,
          "status": "not_checked"
        },
        "secure": {
          "type": "CNAME",
          "name": "secure.blog.example-glow-salon.com",
          "value": "cname.sites.example.test",
          "status": "not_checked"
        }
      },
      "seen": {
        "proof_values": [],
        "cname": [],
        "addresses": []
      },
      "tls": {
        "status": "none",
        "detail": null
      },
      "failure": null,
      "claim_expires_at": "2027-01-07T12:07:31.196262+01:00",
      "proof_lost_at": null,
      "proof_grace_ends_at": null,
      "verified_at": null,
      "active_at": null,
      "last_checked_at": null,
      "check_count": 0,
      "created_at": "2026-12-31T12:07:31.191893+01:00",
      "updated_at": "2026-12-31T12:07:31.191893+01:00"
    }
  ]
}
```

### 3.5 Remove

*Capture `45-remove-domain.json`.*

```
DELETE /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/8bc1df10-f425-4579-aad9-c962624b1523
Authorization: <jwt-placeholder>

HTTP 204
```

*Capture `48-get-removed-404.json`.*

```
GET /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/8bc1df10-f425-4579-aad9-c962624b1523
Authorization: <jwt-placeholder>

HTTP 404
content-type: application/json
{
  "code": "domain_not_found",
  "message": "Domain not found"
}
```

## 4. State machine and polling

| `status` | Meaning | `next_step` | What the FE shows |
|---|---|---|---|
| `pending_dns` | claimed; proof record not found yet | `add_proof_record` | the TXT record to copy (name, type, value), the routing record, and "we check automatically" |
| `verified` | proof found; routing not right yet | `add_routing_record` | the routing record, `seen.cname` / `seen.addresses` ("we found X, expected Y") |
| `pending_tls` | proof and routing right; waiting for the certificate | `wait_for_certificate` | "Almost there, securing your address" (usually minutes) |
| `active` | served | `none` | the address, a "Make main address" action if not primary; a warning if `next_step` is `restore_proof_record` |
| `failed` | gave up; see `failure` | `fix_and_recheck`, `add_again` or `contact_support` | `failure.message`; for `claim_expired` the owner removes and re-adds; for `domain_in_use` / `domain_unavailable` (another account holds the name, or it is held: `next_step: contact_support`) show the support link, and the owner can press "Check now" again later. The background job produces the `failed` state; a manual check on a claim that is still `pending_dns` gets the 409 instead (captures `gaps-09`, `gaps-12`, section 6.5) |
| (removed) | gone | n/a | the domain disappears from the list |

Polling: while any domain is `pending_dns`, `verified` or `pending_tls`, refresh the list every 15 to 30 seconds
while the page is open, and offer "Check now" (rate limited, see section 6). Stop polling when every domain is
`active` or `failed`. DNS changes can take minutes to hours to spread, so tell the owner that "not found yet" is
normal and to leave the page, we keep checking.

**How often the background job looks on its own.** It runs every minute. These are the gaps between two looks at one
domain (**NOT LIVE**: from the code and its tests; not yet deployed):

| `status` | Age | Looked at again after |
|---|---|---|
| `pending_dns` | counted from `created_at`: under 30 minutes | about 1 minute |
| | 30 minutes to 2 hours | 5 minutes |
| | 2 hours to 24 hours | 10 minutes |
| | older | 30 minutes |
| `verified` | counted from `verified_at`: under 30 minutes | about 1 minute |
| | older | 5 minutes |
| `pending_tls` | counted from `routed_at` (else `verified_at`): under 30 minutes | about 1 minute |
| | older | 5 minutes |
| `active` | any | 24 hours (sooner for the `secure.` record: `fe-integration-guide-site-payments.md` section 7a) |

A look that fails or runs out of time doubles the gap for each failure in a row, up to a day. So does a look at a
domain not yet `active` whose proof or routing lookup goes unanswered (`records.proof.status` or
`records.routing.status: "unknown"`), so after a nameserver
problem the next automatic look can be a long way off; "Check now" looks at once, and a look that gets an answer
resets the gap. One run of the job takes at most 3 domains of one account, so an account with many waiting domains,
or a busy queue, is looked at later than this. Do not show a countdown, and do not promise "within a minute".

Because the job's look counts as a check, `last_checked_at` and `check_count` change without the owner doing
anything, and **"Check now" can answer 429 `check_too_soon` on the owner's first press** if the job has just looked
(10 seconds by default; more likely while the claim is new). Do not show that as a failure: say "just checked",
reload the domain, and enable the button again after `retry_after_seconds`.

A claim that is never proven expires: after `claim_expires_at` (7 days by default) the domain becomes `failed` with
`failure.code: "claim_expired"`, `next_step: "add_again"`. The check (or the background job) that notices it
answers 200 with the failed domain; every later check answers 409 `claim_expired`.

*Capture `gaps-01-check-claim-expired.json`. Expiry date set back in the database, then "Check now". Other fields trimmed here; the file has them.*

```
POST /api/v1/sites/53cf99cb-bc08-425c-8a69-b112fd8e8cc3/domains/6db8f985-d469-4810-9a59-50312bbe68c0/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "failed",
    "next_step": "add_again",
    "failure": {
      "code": "claim_expired",
      "message": "The proof record was not found in time. Remove this domain and add it again."
    },
    "claim_expires_at": "2026-12-31T12:07:03.185564+01:00",
    "check_count": 1
  }
}
```

*Capture `gaps-02-check-again-409-claim-expired.json`. The next check on it.*

```
POST /api/v1/sites/53cf99cb-bc08-425c-8a69-b112fd8e8cc3/domains/6db8f985-d469-4810-9a59-50312bbe68c0/check
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "code": "claim_expired",
  "message": "This claim expired. Remove the domain and add it again."
}
```

## 5. UX consequences the FE must surface

These are surprising if shown silently. Treat each as an explicit instruction.

1. **Root domains need A or ALIAS, not CNAME.** For `is_apex: true` show `records.routing.values` (A/AAAA) *or* the
   `alias_target` (ALIAS/ANAME/CNAME-flattening at hosts that support it), and the `note`. Suggest `www.` as the
   main address for owners whose DNS host has neither.
2. **Ask for the `secure.` record with the other two.** Show all three records together, with copy buttons. Say that
   with it, buyers check out on `secure.<their domain>`; without it (or until its certificate is ready) they check out
   on a Luran secure address, so selling still works. It is not sign-in yet. Never treat a `missing` `secure` record as
   the domain not working, and never block or warn on it as an error. Timers and the captured steps:
   `docs/fe-integration-guide-site-payments.md` section 7a. When the owner has both `www.` and the root domain, the two rows show the same
   record: create it once.
3. **The TXT proof record must stay in DNS.** It is not a one-time step. If it disappears from a live domain, the
   domain keeps serving for a grace period (`SITE_DOMAIN_PROOF_GRACE_DAYS`, default 7 days) and `next_step` becomes
   `restore_proof_record`, `proof_lost_at` and `proof_grace_ends_at` are set. Show a banner with the deadline. After
   the deadline the domain stops being served (`failed`, `failure.code: "proof_lost"`). Putting the record back and
   pressing "Check now" restores it, **for the same account**: a domain that stopped serving is held like a removed
   one (item 6), so someone else who now controls that DNS gets `domain_unavailable` and must go through support.
   The address also loses its certificate (item 9), so visitors get a browser error, not a page.
   A DNS outage on our side (`unknown`) never starts the clock.
4. **Cloudflare orange cloud breaks the routing check.** If the owner's DNS is on Cloudflare, the CNAME must be
   "DNS only" (grey cloud). A proxied record resolves to Cloudflare's addresses, not ours, and shows `routing.status:
   missing` with those addresses in `seen.addresses`. Say so next to the routing record. The same applies to the
   `secure.` record.
5. **The first domain to go active becomes the main address, and the platform address redirects to it.** After that,
   anyone visiting `their-shop.<sites domain>` is sent (308) to the custom address. Tell the owner before they
   connect their first domain, and remember it when you show "your website address" (use `primaryHost` from the
   site's hosts, not the platform subdomain). Capture 32 below shows this.
6. **Removing a domain is not instantly undoable.** A domain that was ever active is *held* for its former owner:
   nobody else can connect it (they get `domain_unavailable`), and the former owner can reconnect it by adding it
   again. Say "this address stays reserved for you". The hold lasts 60 days by default (configurable; a hold on a site that had a report actioned has no end until support lifts it). A single open report from a visitor does not hold your address against you.
7. **A rival claiming your name is not told anything at add time.** Two accounts may both claim an unproven name;
   the **first to prove DNS control wins** and the second gets `domain_in_use` at check time. If the owner is sure
   the name is theirs and cannot get in, the only route is support (`domain_in_use` and `domain_unavailable` both say
   "contact support"; show a link).
8. **Plan.** Adding needs the `custom_domain` feature (Professional and up). After a downgrade, domains that are
   already active keep serving, but a claim that is not active yet cannot be finished: `POST .../check` answers
   403 `feature_not_in_plan`, the background job does not move it forward (it still expires after 7 days, and a verified name whose TXT record stays gone is released), and no certificate is approved for it. Show the upgrade
   prompt on that error and keep the claim in the list. An already active domain still checks and still gets
   certificates (captures `gaps-24` to `gaps-29`, section 6.5). Trap: such a waiting claim can show
   `records.proof.status: "found"` while `next_step` is still `add_proof_record` (the job read the record but
   may not bind it), so check the plan before telling the owner to add the record again.
9. **A suspended, deactivated or long-lapsed site's own address stops working over HTTPS.** The server only holds
   certificates for the names in the certificate list (section 8). A taken-down site, a suspended or deactivated
   account, a plan lapsed past the 14-day grace and a `failed` domain are not listed, so within a couple of minutes
   the certificate stops being served: visitors get a **browser security error, not our "unavailable" page** (the
   by-host answers in section 7 still say `suspended`, but the browser never gets that far on the custom address).
   Tell the owner their own address is offline until the problem is fixed. (The Luran address does not redirect while a
   site is suspended or lapsed; it shows the unavailable page itself.) After recovery the address comes back by itself
   within a few minutes. **NOT LIVE:** the certificate side is from
   `luran-sites` `deploy/cert-sync.sh` (installed on staging; removing a certificate has not been tried there); the list
   leaving these names out is captured.
10. **Limits:** 10 domains per account (`domain_limit_reached`, `limit` in the body), 20 adds per hour, 60 checks per
   hour and the per-domain cooldown. Show `limit` in the message.
11. **A lookalike or reserved name is refused at add time** with a message safe to show verbatim (section 6).
12. **A new address is not ready until `status` is `active`.** Between the certificate being installed and the domain turning `active`, the address shows the renderer's "There is no site at this address" page. Seen on staging 2026-12-31, when the job ran every 10 minutes (staging still does until this change is deployed).
    With the change, the job looks about every minute for the first 30 minutes after the name was found pointing at us
    (`routed_at`), however late that record was added, so the gap should be about a minute; after 30 minutes of waiting
    for the certificate, up to about 5 minutes (**NOT LIVE**, tests only).
    While `pending_tls`, tell the owner to wait before opening or sharing the address. "Check now" should turn it active
    sooner once the certificate is there (read from the code, not tried on staging).

## 6. Errors the FE must handle

Flat shape `{ "code", "message", ... }`. Every `message` below is safe to show to the owner as is. Switch on `code`.

| HTTP | `code` | When |
|---|---|---|
| 401 | none: `{"detail": "Could not validate credentials"}` | no or bad token |
| 403 | `feature_not_in_plan` (+ `feature`, `min_tier`) | plan has no custom domains (on add, and on a re-check of a claim that is not active) |
| 404 | `site_not_found`, `domain_not_found` | not yours, or does not exist, or removed (no leak of other tenants) |
| 409 | `domain_exists` | you already added this name |
| 409 | `domain_in_use` | another account proved DNS control of the name first |
| 409 | `domain_unavailable` | the name is reserved for its former owner or held for abuse |
| 409 | `domain_limit_reached` (+ `limit`) | 10 domains |
| 409 | `domain_not_active` | make-primary on a domain that is not active |
| 409 | `claim_expired` | check on a claim that expired (`gaps-02`) |
| 409 | `site_suspended` | add on a suspended site (`gaps-33`). A re-check of an existing claim is not refused (`gaps-34`) |
| 422 | `domain_invalid`, `domain_wildcard`, `domain_public_suffix`, `domain_internal`, `domain_reserved`, `domain_idn_unsafe` | refused names |
| 422 | `domain_secure_reserved` | the name starts with `secure.` under a domain (`secure.example.com`), or its first label ends `--secure` (`shop--secure.example.com`, `site-secure-checkout/54`); add the main address instead |
| 422 | none: `{"detail": [...]}` | body missing or wrong type (FastAPI validation) |
| 429 | `check_too_soon` (+ `retry_after_seconds`, header `retry-after`) | re-check cooldown (a check that was refused with 409 also starts it, and so does a look by the background job: section 4) |
| 429 | `check_busy` (+ `retry_after_seconds`, header `retry-after`) | this account already has checks running; try again in a few seconds (`gaps-13`) |
| 403 | `account_not_active` | the account is suspended or deactivated: add and re-check are refused, the list still reads (`gaps-14` to `gaps-16`) |
| 429 | `rate_limited` (+ `retry_after_seconds`, header `retry-after`) | 20 adds / 60 checks per hour per user; refused requests count too (`gaps-19`, `gaps-20`) |
| 503 | `custom_domains_unavailable` | feature not configured on this environment (`gaps-21`, `gaps-22`) |
| 503 | `site_builder_disabled` | the Site Builder is switched off; even the list answers it (`gaps-23`) |

### 6.1 Auth, plan and ownership

*Capture `15-lite-plan-refused.json`.*

```
POST /api/v1/sites/410e57ba-bf70-4102-bd7d-e0130697b5d1/domains
Authorization: <jwt-placeholder>

{
  "hostname": "www.example-lite-shop.com"
}

HTTP 403
content-type: application/json
{
  "code": "feature_not_in_plan",
  "feature": "custom_domain",
  "min_tier": "professional",
  "message": "Your plan does not include custom domains for websites. Upgrade to Professional to use it."
}
```

*Capture `16-other-tenants-site-404.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "www.example-rival.com"
}

HTTP 404
content-type: application/json
{
  "code": "site_not_found",
  "message": "Site not found"
}
```

*Capture `17-other-tenants-domain-404.json`.*

```
GET /api/v1/sites/9c2c09d7-bec0-4e0d-8c02-8456a58e3683/domains/8bc1df10-f425-4579-aad9-c962624b1523
Authorization: <jwt-placeholder>

HTTP 404
content-type: application/json
{
  "code": "domain_not_found",
  "message": "Domain not found"
}
```

### 6.2 Refused names (422)

Show `message` as is. The field `code` lets you highlight the input.

*Capture `06-refuse-wildcard.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "*.example-glow-salon.com"
}

HTTP 422
content-type: application/json
{
  "code": "domain_wildcard",
  "message": "Wildcard domains are not supported. Add each address (for example www.example.com) on its own."
}
```

*Capture `07-refuse-platform-domain.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "shop.sites.example.test"
}

HTTP 422
content-type: application/json
{
  "code": "domain_reserved",
  "message": "That domain belongs to the platform and cannot be used for a site."
}
```

*Capture `08-refuse-url.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "https://www.example-glow-salon.com/home"
}

HTTP 422
content-type: application/json
{
  "code": "domain_invalid",
  "message": "That is not a valid domain name. Enter only the domain, like www.example.com (no https://, path, port or spaces)."
}
```

*Capture `09-refuse-public-suffix.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "co.uk"
}

HTTP 422
content-type: application/json
{
  "code": "domain_public_suffix",
  "message": "That is a shared extension, not a domain anyone owns. Use your own domain name."
}
```

*Capture `10-refuse-internal-name.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "shop.internal"
}

HTTP 422
content-type: application/json
{
  "code": "domain_internal",
  "message": "That name is not a public domain."
}
```

*Capture `11-refuse-brand-lookalike.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "kudabank-login.com"
}

HTTP 422
content-type: application/json
{
  "code": "domain_reserved",
  "message": "That domain reads as a well-known bank, payment or government name. If it really is yours, contact support."
}
```

*Capture `12-refuse-mixed-alphabets.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "pаypal-shop.com"
}

HTTP 422
content-type: application/json
{
  "code": "domain_idn_unsafe",
  "message": "That domain mixes alphabets or hides characters, which is how look-alike domains are made. Use a domain written in one alphabet."
}
```

*Capture `13-refuse-our-own-domain.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "app.luranai.com"
}

HTTP 422
content-type: application/json
{
  "code": "domain_reserved",
  "message": "That domain belongs to the platform and cannot be used for a site."
}
```

*Capture `13a-refuse-secure-address.json`. The `secure.` address is set up with the main one and cannot be claimed by itself.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{
  "hostname": "secure.example-glow-salon.com"
}

HTTP 422
content-type: application/json
{
  "code": "domain_secure_reserved",
  "message": "Add your main address (for example www.yourbusiness.com). The secure. address is set up with it."
}
```

A business whose domain **is** the word (`secure.com`, `www.secure.com`) is not refused (**NOT LIVE**, tests only).

**Body validation uses FastAPI's shape, not ours** (nesting trap: `detail` is an array):

*Capture `14-refuse-missing-hostname.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains
Authorization: <jwt-placeholder>

{}

HTTP 422
content-type: application/json
{
  "detail": [
    {
      "type": "missing",
      "loc": [
        "body",
        "hostname"
      ],
      "msg": "Field required",
      "input": {}
    }
  ]
}
```

### 6.3 Conflicts

*Capture `57-cap-reached.json`.*

```
POST /api/v1/sites/e56cf157-4cf3-45ce-9000-d008f1e2d402/domains
Authorization: <jwt-placeholder>

{
  "hostname": "d10.example-cap-shop.com"
}

HTTP 409
content-type: application/json
{
  "code": "domain_limit_reached",
  "message": "You can connect up to 10 domains. Remove one you no longer use first.",
  "limit": 10
}
```

Two accounts claim one name; only the one that proves DNS control gets it. Both adds succeed (`201`), nothing tells either
about the other:

*Capture `54-claim-by-b.json`. Two tenants may hold an unproven claim to one name; neither can see the other's.*

```
POST /api/v1/sites/9c2c09d7-bec0-4e0d-8c02-8456a58e3683/domains
Authorization: <jwt-placeholder>

{
  "hostname": "shared.example-glow-salon.com"
}

HTTP 201
content-type: application/json
{
  "data": {
    "id": "488bcd92-4e96-40b4-a6cf-532a39eee6e7",
    "site_id": "9c2c09d7-bec0-4e0d-8c02-8456a58e3683",
    "hostname": "shared.example-glow-salon.com",
    "status": "pending_dns",
    "is_apex": false,
    "is_primary": false,
    "next_step": "add_proof_record",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.shared.example-glow-salon.com",
        "value": "luran-site-verify=YQY9UWMN9UGAwPEXYJk5mQ08j3SxtWQ4",
        "status": "not_checked"
      },
      "routing": {
        "type": "CNAME",
        "name": "shared.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "not_checked"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.shared.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "not_checked"
      }
    },
    "seen": {
      "proof_values": [],
      "cname": [],
      "addresses": []
    },
    "tls": {
      "status": "none",
      "detail": null
    },
    "failure": null,
    "claim_expires_at": "2027-01-07T12:07:44.275574+01:00",
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": null,
    "active_at": null,
    "last_checked_at": null,
    "check_count": 0,
    "created_at": "2026-12-31T12:07:44.270769+01:00",
    "updated_at": "2026-12-31T12:07:44.270769+01:00"
  }
}
```

The first proof wins. `seen.proof_values` lists every proof value present at that DNS name (here both claimants'
tokens, since the test zone had both), only the claimant's own matches:

*Capture `55-first-proof-wins.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/b74d6393-6011-46a7-bc7d-8cf9e7ca96c4/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "b74d6393-6011-46a7-bc7d-8cf9e7ca96c4",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "shared.example-glow-salon.com",
    "status": "verified",
    "is_apex": false,
    "is_primary": false,
    "next_step": "add_routing_record",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.shared.example-glow-salon.com",
        "value": "luran-site-verify=kIOjUq2RgE0IlBJKJAFwcmSlZKN_3y_R",
        "status": "found"
      },
      "routing": {
        "type": "CNAME",
        "name": "shared.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "missing"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.shared.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "missing"
      }
    },
    "seen": {
      "proof_values": [
        "luran-site-verify=kIOjUq2RgE0IlBJKJAFwcmSlZKN_3y_R",
        "luran-site-verify=YQY9UWMN9UGAwPEXYJk5mQ08j3SxtWQ4"
      ],
      "cname": [],
      "addresses": []
    },
    "tls": {
      "status": "none",
      "detail": null
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:47.496370+01:00",
    "active_at": null,
    "last_checked_at": "2026-12-31T12:07:47.496370+01:00",
    "check_count": 1,
    "created_at": "2026-12-31T12:07:44.252817+01:00",
    "updated_at": "2026-12-31T12:07:47.499419+01:00"
  }
}
```

The second claimant's check is refused:

*Capture `56-second-proof-is-refused-name-in-use.json`.*

```
POST /api/v1/sites/9c2c09d7-bec0-4e0d-8c02-8456a58e3683/domains/488bcd92-4e96-40b4-a6cf-532a39eee6e7/check
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "code": "domain_in_use",
  "message": "This domain is already connected to another Luran account. If it is yours, contact support."
}
```

A removed name is held for its former owner. A rival can still add it (so nothing is revealed) but cannot connect it:

*Capture `49-rival-adds-the-removed-name.json`. Adding is allowed (and tells the rival nothing about who held it).*

```
POST /api/v1/sites/9c2c09d7-bec0-4e0d-8c02-8456a58e3683/domains
Authorization: <jwt-placeholder>

{
  "hostname": "www.example-glow-salon.com"
}

HTTP 201
content-type: application/json
{
  "data": {
    "id": "c084647f-8dce-41f4-a71f-3c1fb0881b58",
    "site_id": "9c2c09d7-bec0-4e0d-8c02-8456a58e3683",
    "hostname": "www.example-glow-salon.com",
    "status": "pending_dns",
    "is_apex": false,
    "is_primary": false,
    "next_step": "add_proof_record",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.www.example-glow-salon.com",
        "value": "luran-site-verify=rTWo4rwUDn6X-Ln54DWIkU3-C0UcBqWK",
        "status": "not_checked"
      },
      "routing": {
        "type": "CNAME",
        "name": "www.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "not_checked"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "not_checked"
      }
    },
    "seen": {
      "proof_values": [],
      "cname": [],
      "addresses": []
    },
    "tls": {
      "status": "none",
      "detail": null
    },
    "failure": null,
    "claim_expires_at": "2027-01-07T12:07:37.759260+01:00",
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": null,
    "active_at": null,
    "last_checked_at": null,
    "check_count": 0,
    "created_at": "2026-12-31T12:07:37.755440+01:00",
    "updated_at": "2026-12-31T12:07:37.755440+01:00"
  }
}
```

*Capture `50-rival-proves-dns-but-name-is-held.json`. The rival really controls the DNS, but a once-served name is held for its former tenant.*

```
POST /api/v1/sites/9c2c09d7-bec0-4e0d-8c02-8456a58e3683/domains/c084647f-8dce-41f4-a71f-3c1fb0881b58/check
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "code": "domain_unavailable",
  "message": "This domain cannot be connected right now. Contact support."
}
```

The former owner re-adds it and reconnects with the same DNS records working:

*Capture `52-former-owner-reclaims.json`.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/28d60f1f-d83f-4d3e-885d-d03d00cb4b08/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "28d60f1f-d83f-4d3e-885d-d03d00cb4b08",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "www.example-glow-salon.com",
    "status": "active",
    "is_apex": false,
    "is_primary": false,
    "next_step": "none",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.www.example-glow-salon.com",
        "value": "luran-site-verify=3sBso1CXgMN2hN6v28nAMfJWyIX9fOP_",
        "status": "found"
      },
      "routing": {
        "type": "CNAME",
        "name": "www.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "note": null,
        "status": "ok"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "ok"
      }
    },
    "seen": {
      "proof_values": [
        "luran-site-verify=3sBso1CXgMN2hN6v28nAMfJWyIX9fOP_"
      ],
      "cname": [
        "cname.sites.example.test"
      ],
      "addresses": []
    },
    "tls": {
      "status": "active",
      "detail": "certificate_served"
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:44.225000+01:00",
    "active_at": "2026-12-31T12:07:44.225000+01:00",
    "last_checked_at": "2026-12-31T12:07:44.225000+01:00",
    "check_count": 1,
    "created_at": "2026-12-31T12:07:40.991939+01:00",
    "updated_at": "2026-12-31T12:07:44.229229+01:00"
  }
}
```

### 6.4 Trouble with a live domain

A DNS outage on our resolvers is `unknown` and changes nothing (the domain keeps serving, no clock starts):

*Capture `40-dns-outage-changes-nothing.json`. Lookups failed: the answer is `unknown`, the status is untouched.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/e599fb59-0a67-40de-ae33-ee919ea47591/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "e599fb59-0a67-40de-ae33-ee919ea47591",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "example-glow-salon.com",
    "status": "active",
    "is_apex": true,
    "is_primary": true,
    "next_step": "none",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.example-glow-salon.com",
        "value": "luran-site-verify=G4tnVfOJqMk7RWoGL6NR9pBtnpOFlnL5",
        "status": "unknown"
      },
      "routing": {
        "type": "A or ALIAS",
        "name": "example-glow-salon.com",
        "values": [
          "203.0.113.10"
        ],
        "alias_target": "cname.sites.example.test",
        "note": "A root domain cannot use a CNAME. Point it at the addresses above with A/AAAA records, or use your DNS host's ALIAS/ANAME/CNAME-flattening record to cname.sites.example.test. Many people use www.example-glow-salon.com as the main address instead.",
        "status": "unknown"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "unknown"
      }
    },
    "seen": {
      "proof_values": [],
      "cname": [],
      "addresses": []
    },
    "tls": {
      "status": "active",
      "detail": "certificate_served"
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": null,
    "proof_grace_ends_at": null,
    "verified_at": "2026-12-31T12:07:31.135430+01:00",
    "active_at": "2026-12-31T12:07:31.135430+01:00",
    "last_checked_at": "2026-12-31T12:07:34.437529+01:00",
    "check_count": 2,
    "created_at": "2026-12-31T12:07:11.524017+01:00",
    "updated_at": "2026-12-31T12:07:34.441083+01:00"
  }
}
```

The TXT record is removed from DNS: the domain keeps serving for the grace period; `next_step` is
`restore_proof_record`, `proof_grace_ends_at` says when serving would stop:

*Capture `41-proof-record-removed-grace-starts.json`. The TXT record is gone: still serving, `proof_lost_at` starts a 7-day clock.*

```
POST /api/v1/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/domains/e599fb59-0a67-40de-ae33-ee919ea47591/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "id": "e599fb59-0a67-40de-ae33-ee919ea47591",
    "site_id": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
    "hostname": "example-glow-salon.com",
    "status": "active",
    "is_apex": true,
    "is_primary": true,
    "next_step": "restore_proof_record",
    "records": {
      "proof": {
        "type": "TXT",
        "name": "_luran-verify.example-glow-salon.com",
        "value": "luran-site-verify=G4tnVfOJqMk7RWoGL6NR9pBtnpOFlnL5",
        "status": "missing"
      },
      "routing": {
        "type": "A or ALIAS",
        "name": "example-glow-salon.com",
        "values": [
          "203.0.113.10"
        ],
        "alias_target": "cname.sites.example.test",
        "note": "A root domain cannot use a CNAME. Point it at the addresses above with A/AAAA records, or use your DNS host's ALIAS/ANAME/CNAME-flattening record to cname.sites.example.test. Many people use www.example-glow-salon.com as the main address instead.",
        "status": "ok"
      },
      "secure": {
        "type": "CNAME",
        "name": "secure.example-glow-salon.com",
        "value": "cname.sites.example.test",
        "status": "ok"
      }
    },
    "seen": {
      "proof_values": [],
      "cname": [],
      "addresses": [
        "203.0.113.10"
      ]
    },
    "tls": {
      "status": "active",
      "detail": "certificate_served"
    },
    "failure": null,
    "claim_expires_at": null,
    "proof_lost_at": "2026-12-31T12:07:37.654898+01:00",
    "proof_grace_ends_at": "2027-01-07T12:07:37.654898+01:00",
    "verified_at": "2026-12-31T12:07:31.135430+01:00",
    "active_at": "2026-12-31T12:07:31.135430+01:00",
    "last_checked_at": "2026-12-31T12:07:37.654898+01:00",
    "check_count": 3,
    "created_at": "2026-12-31T12:07:11.524017+01:00",
    "updated_at": "2026-12-31T12:07:37.657421+01:00"
  }
}
```

When the grace period ends the domain stops being served (`status: failed`, `failure.code: "proof_lost"`). The
same owner gets it back by restoring the record and pressing "Check now"; anyone else is refused because the name
is now held.

*Capture `gaps-03-check-proof-lost-after-grace.json`. `proof_lost_at` set back 8 days in the database, then "Check now". Other fields trimmed here; the file has them.*

```
POST /api/v1/sites/e1c8602f-ff60-4095-842a-ac7817893de8/domains/fb93f8a0-1928-4378-93e6-6764ece0b9fb/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "failed",
    "next_step": "fix_and_recheck",
    "failure": {
      "code": "proof_lost",
      "message": "The verification record is no longer in your DNS, so this domain stopped being served. Add the record back and check again."
    },
    "proof_lost_at": "2026-12-23T12:08:03.766559+01:00",
    "proof_grace_ends_at": "2026-12-30T12:08:03.766559+01:00",
    "is_primary": false,
    "records": {
      "proof": {
        "status": "missing"
      }
    }
  }
}
```

*Capture `gaps-04-renderer-after-proof-lost-404.json`.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 404
content-type: application/json
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

*Capture `gaps-05-ask-after-proof-lost-403.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 403
cache-control: no-store
content-type: application/json
{
  "allowed": false
}
```

*Capture `gaps-06-check-proof-back-active-again.json`. The record is back and the same owner checks. Other fields trimmed here; the file has them.*

```
POST /api/v1/sites/e1c8602f-ff60-4095-842a-ac7817893de8/domains/fb93f8a0-1928-4378-93e6-6764ece0b9fb/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "active",
    "next_step": "none",
    "failure": null,
    "is_primary": true
  }
}
```

*Capture `gaps-07-rival-of-lapsed-proof-409-domain-unavailable.json`. The proof lapsed again and another account proves DNS control.*

```
POST /api/v1/sites/e8c2c446-0686-429c-90d6-eb319c00cff2/domains/1c86f626-4fdd-4b3b-8fc3-80ed6aabf1d2/check
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "code": "domain_unavailable",
  "message": "This domain cannot be connected right now. Contact support."
}
```

### 6.5 Gates, limits and states from the background job

All from the `gaps-*` run (see the top of this guide for what was faked or forced). Ids and hosts differ from the captures above.

*Capture `gaps-08-get-after-sweep-active.json`. The background job (called directly) takes a proven, routed claim to `active` with no "Check now". Other fields trimmed here; the file has them.*

```
GET /api/v1/sites/e0c176e3-d0ee-4afc-a0a0-d2de81506ccf/domains/d977aa13-89bf-4fb3-8332-0a1cfa967117
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "active",
    "next_step": "none",
    "failure": null,
    "is_primary": true,
    "tls": {
      "status": "active",
      "detail": "certificate_served"
    }
  }
}
```

*Capture `gaps-09-get-after-sweep-domain-in-use.json`. Another account proved the name first; what the owner reads after the job ran. Other fields trimmed here; the file has them.*

```
GET /api/v1/sites/e9e499ff-8c3e-4ce7-9437-1c9b5a539352/domains/ee0eb033-9f05-451b-bf9b-07debbd402a6
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "failed",
    "next_step": "contact_support",
    "failure": {
      "code": "domain_in_use",
      "message": "This domain is already connected to another Luran account. If it is yours, contact support."
    },
    "claim_expires_at": "2027-01-07T12:08:04.734328+01:00"
  }
}
```

*Capture `gaps-10-check-failed-claim-409-domain-in-use.json`. "Check now" on that failed claim while the other account still holds the name.*

```
POST /api/v1/sites/e9e499ff-8c3e-4ce7-9437-1c9b5a539352/domains/ee0eb033-9f05-451b-bf9b-07debbd402a6/check
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "code": "domain_in_use",
  "message": "This domain is already connected to another Luran account. If it is yours, contact support."
}
```

*Capture `gaps-11-check-failed-claim-recovers.json`. "Check now" after the other account removed its claim: the failed claim recovers. Other fields trimmed here; the file has them.*

```
POST /api/v1/sites/e9e499ff-8c3e-4ce7-9437-1c9b5a539352/domains/ee0eb033-9f05-451b-bf9b-07debbd402a6/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "verified",
    "next_step": "add_routing_record",
    "failure": null
  }
}
```

*Capture `gaps-12-get-after-sweep-domain-unavailable.json`. The name once served another account and is held. Other fields trimmed here; the file has them.*

```
GET /api/v1/sites/e9e499ff-8c3e-4ce7-9437-1c9b5a539352/domains/b06c9364-d1fe-470d-859b-a5ccd6fbabea
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "failed",
    "next_step": "contact_support",
    "failure": {
      "code": "domain_unavailable",
      "message": "This domain cannot be connected right now. Contact support."
    }
  }
}
```

*Capture `gaps-13-check-busy-429.json`. In-flight limit lowered to 1 and the slot held by the script.*

```
POST /api/v1/sites/6970cff2-b3df-4615-bbd8-822c029c277b/domains/64c5e150-d6ad-41b9-b060-b97cac1d0c17/check
Authorization: <jwt-placeholder>

HTTP 429
retry-after: 5
content-type: application/json
{
  "code": "check_busy",
  "message": "Other checks for your domains are still running. Try again in a few seconds.",
  "retry_after_seconds": 5
}
```

*Capture `gaps-14-check-deactivated-account.json`. Account suspended directly in the database.*

```
POST /api/v1/sites/4770c6f8-f250-42da-b5f6-54fbfca23f5d/domains/9a026413-e380-42d0-a6da-de75bbeac380/check
Authorization: <jwt-placeholder>

HTTP 403
content-type: application/json
{
  "code": "account_not_active",
  "message": "This account is not active, so sites cannot be published. Contact support."
}
```

*Capture `gaps-15-add-deactivated-account.json`.*

```
POST /api/v1/sites/4770c6f8-f250-42da-b5f6-54fbfca23f5d/domains
Authorization: <jwt-placeholder>
{"hostname": "new.example-glow-salon.com"}

HTTP 403
content-type: application/json
{
  "code": "account_not_active",
  "message": "This account is not active, so sites cannot be published. Contact support."
}
```

*Capture `gaps-19-add-rate-limited-429.json`. The 21st add within an hour.*

```
POST /api/v1/sites/5a11f261-38e7-4a67-a720-13eeaf2101b8/domains
Authorization: <jwt-placeholder>
{"hostname": "late.example-cap-shop.com"}

HTTP 429
retry-after: 3600
content-type: application/json
{
  "code": "rate_limited",
  "message": "Too many domain requests. Try again later.",
  "retry_after_seconds": 3600
}
```

*Capture `gaps-20-check-rate-limited-429.json`. The 61st check within an hour (cooldown set to 0 for the run).*

```
POST /api/v1/sites/5a11f261-38e7-4a67-a720-13eeaf2101b8/domains/f28b8c09-2aea-43bc-bd25-6b4cc44802c4/check
Authorization: <jwt-placeholder>

HTTP 429
retry-after: 3600
content-type: application/json
{
  "code": "rate_limited",
  "message": "Too many domain check requests. Try again later.",
  "retry_after_seconds": 3600
}
```

*Capture `gaps-21-add-not-configured-503.json`. No CNAME target configured.*

```
POST /api/v1/sites/2429a055-a997-4188-946f-78e53d5869c3/domains
Authorization: <jwt-placeholder>
{"hostname": "x.example-glow-salon.com"}

HTTP 503
content-type: application/json
{
  "code": "custom_domains_unavailable",
  "message": "Custom domains are not available yet. Try again later."
}
```

*Capture `gaps-23-list-site-builder-disabled-503.json`. Site Builder switched off.*

```
GET /api/v1/sites/2429a055-a997-4188-946f-78e53d5869c3/domains
Authorization: <jwt-placeholder>

HTTP 503
content-type: application/json
{
  "code": "site_builder_disabled",
  "message": "The website builder is not available yet."
}
```

*Capture `gaps-24-check-unfinished-claim-without-plan.json`. Plan moved to Lite; "Check now" on a `pending_tls` claim.*

```
POST /api/v1/sites/30f70100-5008-455b-8213-a9a6cdbdc29a/domains/9d8a4c33-b612-4291-956d-b82b38d8524c/check
Authorization: <jwt-placeholder>

HTTP 403
content-type: application/json
{
  "code": "feature_not_in_plan",
  "feature": "custom_domain",
  "min_tier": "professional",
  "message": "Your plan does not include custom domains for websites. Upgrade to Professional to use it."
}
```

*Capture `gaps-29-check-active-domain-without-plan.json`. The same account's active domain still checks fine. Other fields trimmed here; the file has them.*

```
POST /api/v1/sites/30f70100-5008-455b-8213-a9a6cdbdc29a/domains/fe42e5ca-c9bb-4b97-a3ea-64e2fd24215d/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "active",
    "next_step": "none",
    "failure": null
  }
}
```

*Capture `gaps-33-add-suspended-site-409.json`. Site taken down first.*

```
POST /api/v1/sites/cc0adfe6-0788-4d9e-9457-8b9c9185985d/domains
Authorization: <jwt-placeholder>
{"hostname": "x.example-glow-salon.com"}

HTTP 409
content-type: application/json
{
  "code": "site_suspended",
  "message": "A suspended site cannot get a custom domain."
}
```

**A slow or unreachable DNS does not fail the request.** The check gives up after 8 s and answers 200 with `unknown`; allow for that in the button's spinner and timeout.

*Capture `gaps-32-check-dns-too-slow-unknown.json`. Fake resolver that never answers in time; the request took 8.0 s. Other fields trimmed here; the file has them.*

```
POST /api/v1/sites/0807bbe5-6f21-447d-8350-68d843afb959/domains/6f0d8f75-7db2-4b57-868b-10f992fe2fbf/check
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "status": "pending_dns",
    "next_step": "add_proof_record",
    "records": {
      "proof": {
        "status": "unknown"
      },
      "routing": {
        "status": "not_checked"
      }
    }
  }
}
```

## 7. What the renderer sees (for the FE's "preview" and "your address" logic)

No renderer change was needed. The renderer already treats any host that is not its own as a tenant host and asks
`GET /public/sites/by-host?host=...`. A custom domain answers **only once it is `active`**; before that it is the same
404 as an unknown host:

*Capture `22-renderer-before-active-404.json`.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 404
content-type: application/json
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

*Capture `29-renderer-pending-tls-404.json`.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 404
content-type: application/json
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

When active, the custom host serves the site and `primaryHost` names the main address (spec trimmed here, the
capture has it all):

*Capture `31-renderer-serves-custom-domain.json`.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-e7919dec-a731851c5583"
cache-control: no-cache
content-type: application/json
{
  "state": "published",
  "siteId": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
  "versionId": "e7919dec-1ea2-4299-b4cf-27f5f4455c47",
  "etag": "\"v-e7919dec-a731851c5583\"",
  "schemaVersion": 1,
  "host": "www.example-glow-salon.com",
  "primaryHost": "www.example-glow-salon.com",
  "publishedAt": "2026-12-31T11:07:09Z",
  "suspended": false,
  "suspension": null,
  "plan": {
    "poweredByRequired": false
  },
  "spec": "<trimmed here: the full page spec, see the capture file>",
  "bound": "<trimmed here: see the capture file>"
}
```

The platform address now carries `primaryHost` of the custom domain; the renderer redirects visitors there (308):

*Capture `32-renderer-platform-host-now-points-to-custom.json`.*

```
GET /api/v1/public/sites/by-host?host=glow-salon-a.sites.example.test
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-e7919dec-c0d575a4ead5"
cache-control: no-cache
content-type: application/json
{
  "state": "published",
  "siteId": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
  "versionId": "e7919dec-1ea2-4299-b4cf-27f5f4455c47",
  "etag": "\"v-e7919dec-c0d575a4ead5\"",
  "schemaVersion": 1,
  "host": "glow-salon-a.sites.example.test",
  "primaryHost": "www.example-glow-salon.com",
  "publishedAt": "2026-12-31T11:07:09Z",
  "suspended": false,
  "suspension": null,
  "plan": {
    "poweredByRequired": false
  },
  "spec": "<trimmed here: the full page spec, see the capture file>",
  "bound": "<trimmed here: see the capture file>"
}
```

*Capture `33-renderer-hosts-of-site.json`.*

```
GET /api/v1/public/sites/04a4ab0d-0b02-4bf3-b682-2af79a9d41ec/hosts
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "siteId": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
  "hosts": [
    "glow-salon-a.sites.example.test",
    "www.example-glow-salon.com"
  ],
  "primaryHost": "www.example-glow-salon.com"
}
```

After the owner switches the main address to the root domain, the `www` host's `primaryHost` follows:

*Capture `37-renderer-www-redirects-to-apex.json`.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-e7919dec-527db1f57d13"
cache-control: no-cache
content-type: application/json
{
  "state": "published",
  "siteId": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
  "versionId": "e7919dec-1ea2-4299-b4cf-27f5f4455c47",
  "etag": "\"v-e7919dec-527db1f57d13\"",
  "schemaVersion": 1,
  "host": "www.example-glow-salon.com",
  "primaryHost": "example-glow-salon.com",
  "publishedAt": "2026-12-31T11:07:09Z",
  "suspended": false,
  "suspension": null,
  "plan": {
    "poweredByRequired": false
  },
  "spec": "<trimmed here: the full page spec, see the capture file>",
  "bound": "<trimmed here: see the capture file>"
}
```

A taken-down (suspended) site answers on its custom domain with the suspended state, and recovers when restored:

*Capture `42-renderer-suspended-site-on-custom-domain.json`.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-e7919dec-35b69f6c2951"
cache-control: no-cache
content-type: application/json
{
  "state": "suspended",
  "siteId": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
  "versionId": "e7919dec-1ea2-4299-b4cf-27f5f4455c47",
  "etag": "\"v-e7919dec-35b69f6c2951\"",
  "schemaVersion": 1,
  "host": "www.example-glow-salon.com",
  "primaryHost": "example-glow-salon.com",
  "publishedAt": null,
  "suspended": true,
  "suspension": {
    "reason": "abuse",
    "since": "2026-12-31T11:07:37Z"
  },
  "plan": {
    "poweredByRequired": false
  },
  "spec": null,
  "bundle": null,
  "partsHash": null,
  "widget": null,
  "bound": null
}
```

*Capture `44-renderer-unsuspended.json`.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-e7919dec-527db1f57d13"
cache-control: no-cache
content-type: application/json
{
  "state": "published",
  "siteId": "04a4ab0d-0b02-4bf3-b682-2af79a9d41ec",
  "versionId": "e7919dec-1ea2-4299-b4cf-27f5f4455c47",
  "etag": "\"v-e7919dec-527db1f57d13\"",
  "schemaVersion": 1,
  "host": "www.example-glow-salon.com",
  "primaryHost": "example-glow-salon.com",
  "publishedAt": "2026-12-31T11:07:09Z",
  "suspended": false,
  "suspension": null,
  "plan": {
    "poweredByRequired": false
  },
  "spec": "<trimmed here: the full page spec, see the capture file>",
  "bound": "<trimmed here: see the capture file>"
}
```

After removal the host is a 404 again:

*Capture `46-renderer-after-removal-404.json`.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 404
content-type: application/json
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

## 8. The edge's two endpoints (infra only, the FE never calls them)

Both need an edge key (`SITE_DOMAIN_ASK_KEYS`, sent as `Authorization: Bearer`, the password of `Basic`, or
`X-Edge-Key`); with no key configured both routes are a 404. Both are rate limited per caller.

### 8.1 The certificate list

`GET /api/v1/internal/site-domains/certificates` answers `{"hostnames": [...]}`, sorted: every name the server may
hold a certificate for. The script on the server (`luran-sites` `deploy/cert-sync.sh`) reads it every 2 minutes,
gets certificates for listed names and **stops serving the certificate of any name that is no longer listed**.

Listed: a `pending_tls` or `active` domain whose site is not suspended and not lapsed past grace, whose account is
active, and (for `pending_tls` only) whose plan still has custom domains. Also listed: the `secure.` name of an
`active` domain whose `secure` record is `ok`, under the same site and account conditions.

The answer is complete or it is an error: any failure while building it is a 500, never a shorter list (**NOT LIVE**,
tests only: `test_certificates_is_never_a_short_or_empty_200_when_a_lookup_fails`). The 429 of this route was not
captured (shape from `test_certificates_is_rate_limited_like_ask`: `{"error": {...}}` as on the 401, with code
`rate_limited`).

*Capture `00a-certificates-empty.json`. No domain exists yet.*

```
GET /api/v1/internal/site-domains/certificates
X-Edge-Key: <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "hostnames": []
}
```

*Capture `25a-certificates-routed-name-listed.json`. The `www` domain is `pending_tls` (listed); the root claim is unproven (not listed).*

```
GET /api/v1/internal/site-domains/certificates
X-Edge-Key: <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "hostnames": [
    "www.example-glow-salon.com"
  ]
}
```

*Capture `site-secure-checkout/36-certificates-with-the-secure-name.json`. An active `www` domain whose `secure.` record is found: its `secure.` name is listed too.*

```
GET /api/v1/internal/site-domains/certificates
X-Edge-Key: <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "hostnames": [
    "secure.example-glow-salon.com",
    "www.example-glow-salon.com"
  ]
}
```

*Capture `43a-certificates-suspended-site-empty.json`. The only site with domains is taken down.*

```
GET /api/v1/internal/site-domains/certificates
X-Edge-Key: <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "hostnames": []
}
```

*Capture `47a-certificates-after-removal.json`. The owner removed `www`.*

```
GET /api/v1/internal/site-domains/certificates
X-Edge-Key: <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "hostnames": [
    "example-glow-salon.com"
  ]
}
```

The next three are from the `gaps-*` run (test client, see the top of this guide):

*Capture `gaps-18a-certificates-deactivated-account.json`. Account suspended in the database.*

```
GET /api/v1/internal/site-domains/certificates
Authorization: Bearer <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "hostnames": []
}
```

*Capture `gaps-27a-certificates-without-plan.json`. Plan moved to Lite: the active name stays, the `pending_tls` one goes.*

```
GET /api/v1/internal/site-domains/certificates
Authorization: Bearer <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "hostnames": [
    "www.example-glow-salon.com"
  ]
}
```

*Capture `gaps-31a-certificates-plan-lapsed.json`. Subscription cancelled, grace clock set back 15 days.*

```
GET /api/v1/internal/site-domains/certificates
Authorization: Bearer <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "hostnames": []
}
```

Refusals:

*Capture `00b-certificates-no-key-401.json`.*

```
GET /api/v1/internal/site-domains/certificates

HTTP 401
content-type: application/json
{
  "error": {
    "code": "unauthorized",
    "message": "Missing or invalid edge key."
  }
}
```

*Capture `00c-certificates-wrong-key-401.json`.*

```
GET /api/v1/internal/site-domains/certificates
X-Edge-Key: <edge-key-placeholder>

HTTP 401
content-type: application/json
{
  "error": {
    "code": "unauthorized",
    "message": "Missing or invalid edge key."
  }
}
```

*Capture `00d-certificates-no-key-configured-404.json`. A second API process started with `SITE_DOMAIN_ASK_KEYS` empty.*

```
GET /api/v1/internal/site-domains/certificates
X-Edge-Key: <edge-key-placeholder>

HTTP 404
content-type: application/json
{
  "error": {
    "code": "not_found",
    "message": "Not found."
  }
}
```

### 8.2 The one-name "ask"

`GET /api/v1/internal/site-domains/ask?domain=<host>` is the same decision for one name, for an on-demand-TLS edge
(Caddy `ask`). The built design does not use it (nginx plus the script above); it stays for that alternative. It
answers 200 `{"allowed": true}` for exactly the listed names, otherwise 403 `{"allowed": false}`.

*Capture `25-ask-pending-tls-allowed.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "allowed": true
}
```

*Capture `23-ask-verified-not-routed-403.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 403
cache-control: no-store
content-type: application/json
{
  "allowed": false
}
```

*Capture `26-ask-unknown-host-403.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.never-added-example.com
Authorization: Bearer <edge-key-placeholder>

HTTP 403
cache-control: no-store
content-type: application/json
{
  "allowed": false
}
```

*Capture `27-ask-no-key-401.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com

HTTP 401
content-type: application/json
{
  "error": {
    "code": "unauthorized",
    "message": "Missing or invalid edge key."
  }
}
```

*Capture `28-ask-wrong-key-401.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 401
content-type: application/json
{
  "error": {
    "code": "unauthorized",
    "message": "Missing or invalid edge key."
  }
}
```

*Capture `43-ask-suspended-site-403.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 403
cache-control: no-store
content-type: application/json
{
  "allowed": false
}
```

*Capture `47-ask-after-removal-403.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 403
cache-control: no-store
content-type: application/json
{
  "allowed": false
}
```

A deactivated or suspended **account**, and a plan lapsed past the 14-day grace period, also take the custom
address offline and remove it from the list (section 5, item 9). Losing only the custom-domain feature keeps an
active domain listed but refuses a first certificate.

*Capture `gaps-17-renderer-deactivated-account.json`. Account suspended in the database. Other fields trimmed here; the file has them.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-3644bec5-e4f49249eb16"
cache-control: no-cache
content-type: application/json
{
  "state": "suspended",
  "suspended": true,
  "suspension": {
    "reason": "abuse",
    "since": "2026-12-31T11:08:05Z"
  }
}
```

*Capture `gaps-18-ask-deactivated-account-403.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 403
cache-control: no-store
content-type: application/json
{
  "allowed": false
}
```

*Capture `gaps-30-renderer-plan-lapsed-offline.json`. Subscription cancelled, grace clock set back 15 days. Other fields trimmed here; the file has them.*

```
GET /api/v1/public/sites/by-host?host=www.example-glow-salon.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 200
etag: "v-239b998b-e9d114e8f3f7"
cache-control: no-cache
content-type: application/json
{
  "state": "suspended",
  "suspended": true,
  "suspension": {
    "reason": "plan_lapsed",
    "since": "2026-12-30T11:08:08Z"
  },
  "spec": null,
  "bound": null
}
```

*Capture `gaps-31-ask-plan-lapsed-403.json`.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 403
cache-control: no-store
content-type: application/json
{
  "allowed": false
}
```

*Capture `gaps-26-ask-unfinished-claim-without-plan-403.json`. Plan moved to Lite: a first certificate is refused.*

```
GET /api/v1/internal/site-domains/ask?domain=shop.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 403
cache-control: no-store
content-type: application/json
{
  "allowed": false
}
```

*Capture `gaps-27-ask-active-domain-without-plan-200.json`. Plan moved to Lite: an active domain keeps its certificate.*

```
GET /api/v1/internal/site-domains/ask?domain=www.example-glow-salon.com
Authorization: Bearer <edge-key-placeholder>

HTTP 200
cache-control: no-store
content-type: application/json
{
  "allowed": true
}
```

## 9. Audit trail

Every add, verify, routing success, activation, failure, make-primary and removal writes an audit-log row
(`site_domain_added`, `site_domain_verified`, `site_domain_routing_ok`, `site_domain_activated`,
`site_domain_failed`, `site_domain_primary_set`, `site_domain_removed`). There is **no owner-facing endpoint** for it;
this is what the capture read straight from the database:

*Capture `58-audit-log-actions-seen-in-the-database.json`. Read straight from audit_logs (no HTTP endpoint exposes it to the owner).*

```
{
  "actions": [
    "site_domain_added",
    "site_domain_added",
    "site_domain_verified",
    "site_domain_routing_ok",
    "site_domain_activated",
    "site_domain_activated",
    "site_domain_primary_set",
    "site_domain_added",
    "site_domain_removed",
    "site_domain_added",
    "site_domain_activated",
    "site_domain_added",
    "site_domain_verified"
  ]
}
```

## 10. Verification table

| Behaviour | Status |
|---|---|
| Add (subdomain and root), duplicate 409, list, get, check, make primary, remove | verified live (captures 01-05, 18-19, 21, 24, 30, 34-36, 39, 45, 48) |
| All refusal codes: wildcard, platform domain, URL, public suffix, internal name, brand lookalike, mixed alphabets, own domain, missing body | verified live (06-14) |
| Plan gate 403 with `min_tier`, cross-tenant 404s, 401, cap 409 with `limit`, cooldown 429 with `retry-after` | verified live (02, 15-17, 20, 57) |
| Status path `pending_dns` → `verified` → `pending_tls` → `active`; apex straight to active; first domain becomes primary | verified live against a **file-backed fake DNS zone and fake TLS probe** (19-36). The record shapes and the state machine are real; the DNS answers are staged |
| Renderer by-host 404 before active, serves when active, `primaryHost` redirect targets, suspended state, recovery, 404 after removal | verified live (22, 29, 31-33, 37, 42, 44, 46) |
| Ask endpoint 200 / 403 / 401 cases and suspended and removed denials | verified live (23, 25-28, 43, 47) |
| `records.secure`: `not_checked`, `missing`, `ok`, `unknown`; never changes `status`; same record for root and `www`; 422 `domain_secure_reserved` | verified live against the fake DNS zone (03, 04, 24, 30, 34a, 36, 40, 13a) |
| A `secure.` lookup that alone overruns the budget; `secure.com` accepted | **NOT LIVE**, tests only |
| Certificate list: empty, listed names, `secure.` name listed once its record is found, suspended and removed names gone, 401 (no key, wrong key), 404 (no key configured) | verified live (00a-00d, 25a, 43a, 47a, `site-secure-checkout/33`, `36`, `53`, `53a`) |
| Certificate list: deactivated account, plan lost, lapsed past grace | verified through the test client (`gaps-18a`, `gaps-27a`, `gaps-31a`) |
| Certificate list: 500 instead of a short list, 429 | **NOT LIVE**, tests only |
| The server script, nginx, Let's Encrypt | seen working on staging 2026-12-31 with a real domain (subdomain form); observed, not captured |
| An unlisted name losing HTTPS; certificate renewal | **NOT LIVE**: not tried on staging |
| Removal hold, rival blocked, former owner reclaims; two claimants and first proof wins | verified live (49-52, 53-56) |
| DNS outage changes nothing; TXT removed starts the grace period | verified live (40-41) |
| **Real DNS** (public resolvers over the network) | seen working on staging 2026-12-31, not captured; the captures used a staged zone. The resolver is unit-tested (`tests/site_builder/test_domains_policy.py`, `test_domains_security.py`) |
| **Real certificate issuance and the real TLS probe** | seen working on staging 2026-12-31 (domain reached `active`), not captured; in the captures `tls.detail: "certificate_served"` came from a fake probe |
| Claim expiry and the end of the proof-lost grace (both 7 days), recovery, and the hold after a lapsed proof | verified live (`gaps-01` to `gaps-07`); the dates were set back in the database rather than waited for |
| The background job advancing a claim, failing it with `domain_in_use` / `domain_unavailable`, recovery | verified live (`gaps-08` to `gaps-12`), job function called directly |
| The job's schedule, batching, back-off and starvation protection | **NOT LIVE**, tests only (no FE-visible shape) |
| How often the job looks by age (section 4), its every-minute run and 40 s limit, and its look starting the "Check now" cooldown | **NOT LIVE**, tests only; not yet deployed |
| An unanswered proof or routing lookup backing off a domain not yet `active`; at most 3 domains of one account per run | **NOT LIVE**, tests only; not yet deployed |
| `routed_at`: set on the move to `pending_tls`, shown on `pending_tls` and `active`, `null` otherwise, dropped with the binding | **NOT LIVE**, tests only; not in any capture; not yet deployed |
| 429 `rate_limited` and `check_busy`; 503 `custom_domains_unavailable` and `site_builder_disabled` | verified live (`gaps-13`, `gaps-19` to `gaps-23`); `check_busy` with the limit lowered to 1 |
| Plan lost after claiming: add and re-check 403, job does not advance, ask denies unfinished claims, active domains keep serving | verified live (`gaps-24` to `gaps-29`) |
| A check gives up after 8 s with `unknown` | verified live with a fake resolver that stalls (`gaps-32`) |
| A check holds no database lock while it waits for DNS | **NOT LIVE**, tests only (no FE-visible shape) |
| Only an actioned report holds a name for everyone; the hold lasts 60 days by default | **NOT LIVE**, tests only |
| Takedown, deactivated account and plan lapse deny the ask and the by-host; add on a suspended site 409 | verified live (42-43, `gaps-17`, `gaps-18`, `gaps-30`, `gaps-31`, `gaps-33`) |
| Cloudflare-proxied (orange cloud) records | **NOT LIVE**: behaviour derived from the routing rule (every answer must be our address); no real Cloudflare zone was used |
