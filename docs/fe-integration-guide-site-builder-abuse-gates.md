# Site Builder: abuse gates, reports and publish limits: frontend integration guide

Every request and response below is copied from a REAL response captured against the running app
(`scripts/capture_site_abuse_gates.py`, files in `docs/fe-integration-captures/site-builder-abuse-gates/`).
Names, ids and addresses are placeholders. **NOT LIVE** marks anything exercised only in tests.

**Added 2026-12-30:** the captures named `gaps-*.json` in `docs/fe-integration-captures/site-builder-abuse-gates/` come from `tests/site_builder/capture_guide_gaps_a.py`: the real app (routing, auth, Postgres, Redis) driven in-process, with stand-ins only for the model, the QA worker and the job queue, and states marked **SEEDED** set straight in the database. One run shares a database transaction, so `created_at` and `updated_at` can be identical there. They also show fields added since the older captures: `plan_lapse` on the site object, `base_version_id` and `parts_hash` on a version.

Errors on the tenant API are flat `{code, message, ...}` (no `error` envelope). The one exception is request-body validation
(missing or wrong-typed fields), which uses FastAPI's own `{"detail": [...]}` shape: see the report form below.

## 1. What changed for the owner

Before a site can go live it passes five gates. The first three can stop an owner who did nothing wrong, so the UI must explain them.

| Gate | Where it bites | Error `code` (HTTP) |
|---|---|---|
| Brand / impersonation check | generate, publish, preview link, address check | `brand_not_allowed` (422); address check answers `unavailable` with `brand_word` and `message` |
| Account state | publish | `account_not_active` (403) |
| Quality check (QA) | publish | `qa_blocked` (422), `qa_unavailable` (503) |
| Daily publish cap (per account) | publish | `publish_limit_reached` (429) |
| Per-minute publish cap (existing) | publish | `rate_limited` (429) |

## 2. Brand / impersonation check

A site may not pose as a bank, a payment app or a government body (`mypaypal`, `paypa1`, `GTBank Online Loans`, `FIRS Tax Refund`).
It looks through look-alike spellings (digits for letters, other alphabets, spaces and dots between letters, one-letter typos).
It runs on: the business name when generating (the description is not checked); when publishing, the site name, address, navigation labels, header button, page addresses and titles, tagline, description, logo text, chat greeting, footer note and every section's heading, eyebrow, sub-heading and badges. **A well-known name used as a channel is fine** ("Order on WhatsApp", "Pay with Paystack or bank transfer", "Follow us on Instagram", "Customer support on WhatsApp"), and so are ordinary words and surnames that happen to match ("Apple Tree Bakery", "Kuda Kitchen"). What is refused: a name that IS the brand ("PayPal", "GTBank Nigeria"), a brand beside a word like *official*, *login*, *bank*, *verify* ("Official Paystack", "Kuda Bank", "FIRS Tax Refund"), a brand that leads a name beside *support* or *Nigeria* ("WhatsApp Support Team", "MTN Nigeria"), a disguise (`mypaypal`, `kudabank-login`, `F.I.R.S`, look-alike letters), a bank brand combined with BVN/OTP/PIN wording anywhere on the site, and **hidden or mixed-alphabet characters** (a Cyrillic letter inside a Latin word; the answer then has no brand name, only the message "This text contains hidden or mixed-alphabet characters ... retype it with ordinary letters", so show `message` as is). Offerings are checked when they are served: one that poses as a brand is left off the public site (the owner still sees it in the catalogue). The `where` list in a `brand_not_allowed` answer names the parts, for example `header button`, `chat greeting`, `page 2 address`, `page 1 section 3 heading`, `site (combined)`; show them as the owner's labels. The first versions of this check (captures 01-06) were stricter; the rules above are the current ones (`gaps-01` to `gaps-05`; the captures below still show the refusals that remain refusals). Running copy (tagline, page titles, headings, greeting) only counts when a brand sits beside words like *official*, *login*, *support*, *verify*.

*Capture `gaps-01-publish-ok-order-on-whatsapp.json`. The site content's business name is `Kuda Kitchen`, header button `Order on WhatsApp`: publishes (`name` in the answer is the site's own label).*

```
POST /api/v1/sites/b41e2c3e-09d6-43d5-bc3f-fa4a9f3a2847/publish

HTTP 200
{
  "data": {
    "name": "My Shop",
    "status": "published",
    "public_url": "https://my-shop.sites.example.test",
    "...": "the site object; `quality_check` beside `data`"
  }
}
```

*Capture `gaps-02-publish-refused-support-team.json`. Business name `WhatsApp Support Team`.*

```
POST /api/v1/sites/c834f73d-b9be-4628-a347-2a99a6638545/publish

HTTP 422
{
  "code": "brand_not_allowed",
  "message": "This looks like it could be confused with a well-known name (whatsapp). Websites cannot pose as banks, payment services or government bodies. Use your own business name, or contact support if you are an authorised agent.",
  "where": [
    "site name"
  ]
}
```

*Capture `gaps-03-publish-refused-mixed-alphabet.json`. Business name with a Cyrillic letter inside a Latin word.*

```
POST /api/v1/sites/e0aeb667-00b1-4b1a-a556-f3e2e24dc6ff/publish

HTTP 422
{
  "code": "brand_not_allowed",
  "message": "This text contains hidden or mixed-alphabet characters (for example a Cyrillic letter inside a Latin word). Please retype it with ordinary letters.",
  "where": [
    "site name"
  ]
}
```

*Capture `gaps-04-publish-refused-header-button.json`. Header button `PayPal Login`.*

```
POST /api/v1/sites/e2980db0-35ab-4b8f-adce-6930c17df7b1/publish

HTTP 422
{
  "code": "brand_not_allowed",
  "message": "This looks like it could be confused with a well-known name (paypal). Websites cannot pose as banks, payment services or government bodies. Use your own business name, or contact support if you are an authorised agent.",
  "where": [
    "header button"
  ]
}
```

*Capture `gaps-05-public-offerings-filtered.json`. The public site of a shop with two live offerings, `Party jollof` and `Official Paystack Refund Desk`: only the first is served (`bound.offerings`).*

```
GET /api/v1/public/sites/by-host?host=jollof-house.sites.example.test

HTTP 200
{
  "bound": {
    "offerings": [
      {
        "id": "4513d68e-f820-43dd-bbe8-1edaa36efaeb",
        "name": "Party jollof",
        "description": "Serves 6",
        "price": {
          "amount": 4500,
          "currency": "NGN"
        },
        "imageUrl": null,
        "category": "Mains",
        "available": true,
        "updatedAt": "2026-12-30T11:47:24Z"
      }
    ],
    "...": "the rest of bound"
  },
  "...": "the rest of the public answer"
}
```

Changing only the site's `name` (`PATCH`) is **not** brand-checked, even on a published site (`gaps-29`, `gaps-30`: accepted and the site stays `published`); the check on the name runs at publish.

*Capture `01-generate-brand-refused.json`. The brief's business name is the only thing changed.*

> **Removed route:** `POST /sites/{site_id}/generate` no longer exists (luranai-api#340). This capture is kept as a
> record; the brand check itself still applies at publish and on the address check.

```
POST /api/v1/sites/d6593a4f-1a84-4fe9-8d78-b395170e9d1f/generate
request body: {"brief": {"version": 1, "userPrompt": "<615 characters>", "business": {"name": "PayPal Nigeria Support", "industry": "Hair, nails and makeup salon", "description": "Appointment-only beauty lounge in Wuse 2, Abuja offering hair, nails, makeup and bridal packages. Appointments mean no long waits.", "city": "Abuja", "country": "Nigeria", "language": "en", "currency": "NGN", "tone": "soft, luxurious, polished, but friendly"}, "brand": {"colors": ["#b5617a"]}, "offerings": [{"name": "Knotless Braids (medium)", "description": "Neat knotless braids, mid-back length. Hair included on request. About 5

HTTP 422
{
  "code": "brand_not_allowed",
  "message": "This looks like it could be confused with a well-known name (paypal). Websites cannot pose as banks, payment services or government bodies. Use your own business name, or contact support if you are an authorised agent.",
  "where": [
    "business name"
  ]
}
```

`where` names the part that matched (`business name`, `site name`, `address`, `tagline`, `navigation item 2`, `page 1 title`, `page 1 heading`). Show it, so the owner knows what to change.

*Capture `04-publish-brand-refused.json`.*

```
POST /api/v1/sites/d6593a4f-1a84-4fe9-8d78-b395170e9d1f/publish

HTTP 422
{
  "code": "brand_not_allowed",
  "message": "This looks like it could be confused with a well-known name (gtbank). Websites cannot pose as banks, payment services or government bodies. Use your own business name, or contact support if you are an authorised agent.",
  "where": [
    "site name"
  ]
}
```

*Capture `05-publish-brand-refused-tagline.json`. A tagline is running copy: a brand only counts there beside a trust word like 'official'.*

```
POST /api/v1/sites/d6593a4f-1a84-4fe9-8d78-b395170e9d1f/publish

HTTP 422
{
  "code": "brand_not_allowed",
  "message": "This looks like it could be confused with a well-known name (gtbank). Websites cannot pose as banks, payment services or government bodies. Use your own business name, or contact support if you are an authorised agent.",
  "where": [
    "tagline"
  ]
}
```

*Capture `06-publish-ok-mentions-a-brand.json`. Mentioning a payment provider in a tagline is fine.*

```
POST /api/v1/sites/d6593a4f-1a84-4fe9-8d78-b395170e9d1f/publish

HTTP 200
{
  "data": {
    "id": "d6593a4f-1a84-4fe9-8d78-b395170e9d1f",
    "name": "Glow Salon",
    "slug": "glow-salon-af17",
    "status": "published",
    "published_version_id": "f6d1f05c-e4b8-44f6-a7d9-29e1e7e8453d",
    "...": "the rest of the site object"
  }
}
```

**The address check** (`GET /sites/slug-check`) also refuses look-alike addresses. It answers `reason: "unavailable"` and, for a brand word, adds `brand_word`, `message` and suggestions without that word (section 7c). Capture `02` predates this (it had no `message` and empty `suggestions`):

*Capture `gaps-31-slug-check-lookalike-today.json`. Today's answer for the same address.*

```
GET /api/v1/sites/slug-check?slug=paypa1-login

HTTP 200
{
  "data": {
    "slug": "paypa1-login",
    "available": false,
    "reason": "unavailable",
    "brand_word": "paypa1",
    "message": "This address contains \"paypa1\", which can be confused with a well-known name, so it cannot be used. Your business name is not affected: choose an address without that word.",
    "suggestions": [
      "login-2",
      "login-3",
      "login-4"
    ]
  }
}
```

*Capture `03-slug-check-honest.json`.*

```
GET /api/v1/sites/slug-check?slug=glow-beauty-abuja

HTTP 200
{
  "data": {
    "slug": "glow-beauty-abuja",
    "available": true,
    "reason": null
  }
}
```


**UX the FE must handle.** A genuine agent of a bank or a business that happens to share a brand's name will hit this. Show the `message`, keep the draft, and offer "Contact support". Staff can exempt a vetted tenant (server setting `SITE_BRAND_EXEMPT_TENANTS`; no API for it yet). Do not offer "try a slightly different spelling": the check is built to catch that.

## 3. Account state

Publishing needs an active account. A suspended or deactivated company, or a user who is deactivated or in account deletion, cannot publish. (A deactivated user or one in deletion is already refused on every call with 403 by the sign-in guard: its body is the sign-in guard's, not this one.)

*Capture `07-publish-account-suspended.json`. SEEDED: the tenant was set to suspended directly in the database; the user's session is still valid.*

```
POST /api/v1/sites/d6593a4f-1a84-4fe9-8d78-b395170e9d1f/publish

HTTP 403
{
  "code": "account_not_active",
  "message": "This account is not active, so sites cannot be published. Contact support."
}
```

**UX.** Do not retry. Show the message and a support link. The 403 for a company that is not active is `account_not_active`.

A company that is not active gets the flat body (first capture). The user-level and role refusals come from the sign-in and role guards, in FastAPI's `detail` shape (`detail` is a string in some and an object for a pending deletion):

*Capture `gaps-10-publish-company-inactive.json`. SEEDED: the company was set inactive.*

```
POST /api/v1/sites/09768415-d759-4f46-bcd6-ec78f43e9536/publish

HTTP 403
{
  "code": "account_not_active",
  "message": "This account is not active, so sites cannot be published. Contact support."
}
```

*Capture `gaps-09-publish-user-deactivated.json`. SEEDED: the user was deactivated.*

```
POST /api/v1/sites/09768415-d759-4f46-bcd6-ec78f43e9536/publish

HTTP 403
{
  "detail": "User account is inactive"
}
```

*Capture `gaps-08-publish-user-pending-deletion.json`. SEEDED: the user is in the deletion grace period.*

```
POST /api/v1/sites/09768415-d759-4f46-bcd6-ec78f43e9536/publish

HTTP 403
{
  "detail": {
    "code": "account_pending_deletion",
    "message": "This account is scheduled for deletion. Cancel the deletion to restore access."
  }
}
```

*Capture `gaps-06-publish-as-support-agent.json`. A support agent (a viewer gets the same, `gaps-07`).*

```
POST /api/v1/sites/09768415-d759-4f46-bcd6-ec78f43e9536/publish

HTTP 403
{
  "detail": "Not enough permissions. Tenant admin access required."
}
```

*Capture `gaps-11-publish-exempt-tenant.json`. A vetted tenant listed in `SITE_BRAND_EXEMPT_TENANTS`, content business name `Official Paystack`: publishes (`name` in the answer is the site's own label).*

```
POST /api/v1/sites/0d38aab7-5f4c-447f-91ff-1af925a66006/publish

HTTP 200
{
  "data": {
    "name": "My Shop",
    "status": "published",
    "...": "the site object; `quality_check` beside `data`"
  }
}
```

## 4. Quality check (QA) before publish

> **Updated for chat-built (bundle) sites:** the 422 `qa_blocked` and 503 `qa_unavailable` below are now built with the backend's own sentence per finding code (never the worker's text), a `page` that is a path (`/`, `/menu`), an `element`, `retryable` on the 503, and a passing publish returns `quality_check`. The current shapes, from a live run, are in `docs/fe-integration-guide-site-chat.md` (`POST /sites/{site_id}/publish`). The bodies below are the SiteSpec-era capture and keep the worker's wording.

Off by default until the QA service is deployed (server setting `SITE_QA_GATE`; optional since 2026-12-30: production may run with it off, and then no publish check runs). When on, publishing waits for the QA worker's verdict on the exact draft being published.
`qa_blocked` carries the findings (at most 25), a summary and `not_verified` (what the check could not prove: show it, never imply a clean pass beyond it). `qa_unavailable` means the worker was down or timed out: it is **never** treated as a pass, and the site is not published. Retry later.

*Capture `91-publish-qa-unavailable.json`. The API ran with SITE_QA_GATE=enforce and no QA client wired: fail closed, nothing was published.*

```
POST /api/v1/sites/892348d1-140c-43fb-952e-dd604777cfde/publish

HTTP 503
{
  "code": "qa_unavailable",
  "message": "The quality check is not available right now, so the site was not published. Try again shortly."
}
```

**`qa_blocked`: real worker data, replayed.** The body below is what the API returns when the QA worker answers its own captured "blocked" report (luran-sites capture `07-blocked-spec.body`: a hero button to a missing page, a filename used as alt text). It was produced by running that **real worker response through the real `HttpQaGate`** and the real `require_pass`; it is **not** a round trip through a running API and a running worker (neither is deployed). Capture: `docs/fe-integration-captures/site-builder-qa/92-qa-blocked.json` (ids are placeholders). Shortened here: the real body lists 7 findings (1 error, 6 warnings) and 5 `not_verified` lines.

```
HTTP 422
{
  "code": "qa_blocked",
  "message": "The quality check found problems that must be fixed before this site can go live.",
  "findings": [
    { "code": "QA_LINK_BROKEN", "severity": "error", "message": "A link to \"/this-page-does-not-exist\" returns 404.", "page": "", "section_id": "hero" },
    { "code": "QA_EDGE_GUTTER", "severity": "warning", "message": "The page does not fill the screen: the content starts 8px from the left and ends 8px from the right edge.", "page": "" },
    { "code": "QA_IMG_ALT_WEAK", "severity": "warning", "message": "An image's alt text \"IMG_20260412_0043.jpg\" does not describe it.", "page": "", "section_id": "hero" },
    "..."
  ],
  "summary": { "errors": 1, "warnings": 6 },
  "not_verified": [
    "Mobile network and CPU throttling are not applied: timings and LCP are local-network numbers; ...",
    "External links were not probed (only internal links and anchors).",
    "..."
  ]
}
```

Field traps (all from the capture):
* **Errors come first**, then warnings, then info; at most 25 are sent. Only an `error` blocked the publish; show warnings as advice.
* `section_id` is **present only when the finding belongs to a section** (absent, never `null`): do not assume every finding can be pinned to a section. It is `section_id` here (snake case), where the worker itself says `sectionId`.
* `page` is `""` for the home page, otherwise the page's address path (never `"/"`, never `"home"`).
* `summary` counts all findings, not only the 25 listed. `severity` is `error` or `warning` (`info` findings are not listed on a refusal).
* `message` is written for the owner and is safe to show. `code` is stable; build any icons or grouping on it, not on the message.
* **Always show `not_verified`** next to a pass or a block: it says what the check cannot see (colour contrast over photos, keyboard order, external links), so a green result is never read as "fully checked".
* A pass returns nothing extra: the publish simply goes through. Capture `93-qa-passed.json` shows the verdict the API holds for a clean worker answer (6 warnings, 0 errors); the publish response is the normal one.

UX consequences: the check takes **5 to 20 seconds, and up to about 100 seconds** when the worker is busy (the API waits that long, retrying a busy worker, before it gives up with `qa_unavailable`). Show a progress state on Publish for the whole time, disable the button, and treat `503 qa_unavailable` as "try again in a minute", not as a problem with the site.

## 5. Publish caps

Publishing is capped per account per day (default 40; **every attempt counts**, including refused ones) on top of the existing per-minute cap.

*Capture `08-publish-daily-cap.json`. The API runs with SITE_PUBLISH_PER_DAY=4 for this capture (production default 40).*

```
POST /api/v1/sites/d6593a4f-1a84-4fe9-8d78-b395170e9d1f/publish

HTTP 429
retry-after: 86400
{
  "code": "publish_limit_reached",
  "message": "This account has reached today's publish limit. Try again tomorrow.",
  "retry_after_seconds": 86400
}
```

Show the `message`; `retry_after_seconds` (and the `Retry-After` header) is the wait in seconds. The capture ran with the cap lowered to 4.

## 6. "Report this site" (public, no sign-in)

The renderer's "Report this site" link should open a Luran-hosted page with a small form: the site address (prefilled from the link), a reason, optional details. It posts to `POST /api/v1/public/site-reports`. No account, no e-mail collected.
`site` may be a full page address, a host, or the site's address name. `reason` is one of `phishing`, `impersonation`, `illegal`, `spam`, `other`. `details` is optional, up to 1000 characters. Send `hp` as an empty hidden field (a trap for bots: any text makes the report look accepted but it is dropped).

*Capture `09-report-site.json`.*

```
POST /api/v1/public/site-reports
request body: {"site": "https://glow-salon-af17.sites.example.test/about", "reason": "phishing", "details": "Asks visitors to type their bank PIN"}

HTTP 202
cache-control: no-store
{
  "data": {
    "status": "received",
    "message": "Thank you. Our team will look at this."
  }
}
```

*Capture `10-report-unknown-site-same-answer.json`.*

```
POST /api/v1/public/site-reports
request body: {"site": "https://no-such-site.sites.example.test/", "reason": "phishing"}

HTTP 202
cache-control: no-store
{
  "data": {
    "status": "received",
    "message": "Thank you. Our team will look at this."
  }
}
```

The answer is identical whether or not the site exists, and whether or not the report was stored: the form cannot be used to find out which addresses are taken. **Show the same "thank you" every time.** The same visitor reporting the same site again the same day is stored once (verified live: two posts, one row). A site gets at most 50 stored reports a day (one per distinct visitor; repeats and honeypot hits do not count); further ones are dropped with the same 202 (`gaps-14`, captured with the cap lowered to 1), counted in `overflow_count` (section 7b), and staff see one `site_reports_capped` audit-log entry a day (no FE shape; tests only).

*Capture `gaps-14-report-past-site-cap.json`. The third distinct visitor with the cap at 1.*

```
POST /api/v1/public/site-reports
{"site": "second-place", "reason": "phishing"}

HTTP 202
{
  "data": {
    "status": "received",
    "message": "Thank you. Our team will look at this."
  }
}
```

*Capture `11-report-honeypot-looks-accepted.json`. Nothing is stored.*

```
POST /api/v1/public/site-reports
request body: {"site": "glow-salon-af17.sites.example.test", "reason": "spam", "hp": "http://x"}

HTTP 202
cache-control: no-store
{
  "data": {
    "status": "received",
    "message": "Thank you. Our team will look at this."
  }
}
```

*Capture `12-report-bad-reason.json`.*

```
POST /api/v1/public/site-reports
request body: {"site": "glow-salon-af17.sites.example.test", "reason": "i-dislike-it"}

HTTP 422
{
  "detail": [
    {
      "type": "enum",
      "loc": [
        "body",
        "reason"
      ],
      "msg": "Input should be 'phishing', 'impersonation', 'illegal', 'spam' or 'other'",
      "input": "i-dislike-it",
      "ctx": {
        "expected": "'phishing', 'impersonation', 'illegal', 'spam' or 'other'"
      }
    }
  ]
}
```

**Field-nesting trap:** a validation failure here is FastAPI's `{"detail": [...]}` list, not the flat `{code, message}` used elsewhere.

*Capture `13-report-rate-limited.json`.*

```
POST /api/v1/public/site-reports
request body: {"site": "glow-salon-af17.sites.example.test", "reason": "spam"}

HTTP 429
retry-after: 3600
{
  "code": "rate_limited",
  "message": "Too many reports. Try again later.",
  "retry_after_seconds": 3600
}
```

5 reports per visitor address per hour. Response header `Retry-After: 3600`. Responses carry `Cache-Control: no-store`.

## 7. Staff: the reports queue (platform admins only)

`GET /api/v1/platform/site-builder/reports?status=open|dismissed|actioned&limit=&offset=` (default `open`, newest first) and `POST /api/v1/platform/site-builder/reports/{id}/resolve` with `{"action": "dismissed"|"actioned", "note": "..."}`. A report never takes a site down by itself: staff use the existing `POST /platform/site-builder/sites/{id}/suspend` first, then resolve the report as `actioned`. The reporter's address (even hashed) is never returned.

*Capture `14-staff-list-open-reports.json`.*

```
GET /api/v1/platform/site-builder/reports

HTTP 200
{
  "data": [
    {
      "id": "26e444ee-ce68-4d6a-a4f2-05e24b832b86",
      "site_id": "d6593a4f-1a84-4fe9-8d78-b395170e9d1f",
      "tenant_id": "6a2f6f50-ccf2-4a9b-9bf1-311866e83c4c",
      "slug": "glow-salon-af17",
      "site_status": "published",
      "reason": "phishing",
      "details": "Asks visitors to type their bank PIN",
      "status": "open",
      "created_at": "2026-12-19T01:51:52.227015+01:00",
      "handled_at": null,
      "resolution_note": null
    }
  ],
  "meta": {
    "total": 1,
    "limit": 50,
    "offset": 0
  }
}
```

*Capture `15-staff-resolve-report.json`.*

```
POST /api/v1/platform/site-builder/reports/26e444ee-ce68-4d6a-a4f2-05e24b832b86/resolve
request body: {"action": "actioned", "note": "Suspended the site; phishing confirmed."}

HTTP 200
{
  "data": {
    "id": "26e444ee-ce68-4d6a-a4f2-05e24b832b86",
    "site_id": "d6593a4f-1a84-4fe9-8d78-b395170e9d1f",
    "tenant_id": "6a2f6f50-ccf2-4a9b-9bf1-311866e83c4c",
    "slug": "glow-salon-af17",
    "site_status": "published",
    "reason": "phishing",
    "details": "Asks visitors to type their bank PIN",
    "status": "actioned",
    "created_at": "2026-12-19T01:51:52.227015+01:00",
    "handled_at": "2026-12-19T00:51:52.540048+00:00",
    "resolution_note": "Suspended the site; phishing confirmed."
  }
}
```

*Capture `16-staff-resolve-again.json`.*

```
POST /api/v1/platform/site-builder/reports/26e444ee-ce68-4d6a-a4f2-05e24b832b86/resolve
request body: {"action": "dismissed"}

HTTP 409
{
  "code": "already_resolved",
  "message": "This report was already handled."
}
```

*Capture `17-staff-reports-needs-staff.json`.*

```
GET /api/v1/platform/site-builder/reports

HTTP 401
{
  "detail": "Could not validate credentials"
}
```

A tenant token on a staff route is refused with a plain 401 (the sign-in guard's own body), not a gate error.

## 7b. Publish while the draft changes, report overflow, resolving

* **Publish while the draft changes** (QA gate on): `409 draft_changed`. Nothing was published. **Tell the owner and let them publish again; do not retry silently.** Publishing a site that is offline (unpublished or lapsed) also runs the QA check, and a refused publish (brand check, QA, this 409) does not use up the day's publish allowance (the two rules in this sentence: tests only, **NOT LIVE**).

*Capture `gaps-12-publish-draft-changed.json`. Stand-in QA worker: a new draft was written while it was checking.*

```
POST /api/v1/sites/4ef862ca-78b6-4dcf-a6a8-d637b6b5414d/publish

HTTP 409
{
  "code": "draft_changed",
  "message": "The site was edited while it was being checked. Publish again."
}
```

*Capture `gaps-13-publish-ok-with-quality-check.json`. A passing stand-in QA worker: `quality_check` beside `data`.*

```
POST /api/v1/sites/4ef862ca-78b6-4dcf-a6a8-d637b6b5414d/publish

HTTP 200
{
  "data": {
    "status": "published",
    "...": "the site object"
  },
  "quality_check": {
    "status": "passed",
    "errors": 0,
    "warnings": 0,
    "findings": [],
    "not_verified": []
  }
}
```

* **Staff queue**: every report row carries `overflow_count` (`0` normally). Above 0, that many more reports about the same site were filed after its daily allowance was used and were not stored one by one. Show it ("+N more reports") and treat the site as urgent. The IPv6 visitor key is the /64, so one phone network counts as one reporter (tests only, **NOT LIVE**).

*Capture `gaps-15-staff-reports-overflow.json`. Cap lowered to 1: one report stored, two more visitors counted.*

```
GET /api/v1/platform/site-builder/reports

HTTP 200
{
  "data": [
    {
      "id": "31ffb28c-45a0-4f2d-9eb3-08e76e0e6783",
      "site_id": "6c98828f-bce3-4cfb-aa08-432f1d63a5d7",
      "tenant_id": "ecf597c9-59da-47a4-bc6b-05eda51023c8",
      "slug": "second-place",
      "site_status": "published",
      "reason": "phishing",
      "details": "Asks for my PIN",
      "status": "open",
      "created_at": "2026-12-30T12:47:27.954120+01:00",
      "handled_at": null,
      "resolution_note": null,
      "overflow_count": 2
    }
  ],
  "meta": {
    "total": 1,
    "limit": 50,
    "offset": 0
  }
}
```

* **Staff resolve**: `actioned` on a site that is not suspended needs a `note`, otherwise `409`. Suspend the site first (core guide, section 4.11), or send a `note`. Every resolution is written to the audit log (`site_report_resolved`).

*Capture `gaps-16-staff-actioned-not-suspended.json`.*

```
POST /api/v1/platform/site-builder/reports/31ffb28c-45a0-4f2d-9eb3-08e76e0e6783/resolve
{"action": "actioned"}

HTTP 409
{
  "code": "site_not_suspended",
  "message": "Mark a report actioned only after the site is suspended, or say in the note what was done instead.",
  "site_status": "published"
}
```

* **QA setting**: the server treats any `SITE_QA_GATE` value but `off` as `enforce`, and refuses to start in production with the builder on and the gate off (tests only, **NOT LIVE**). No FE change.

## 7c. Address refused because of a brand word

`slug-check` keeps `reason: "unavailable"` (so the FE keeps one code path) and also carries `brand_word` and `message`. Show `message` next to the address field: it names the word and says the business name is not affected. `POST /sites` and rename answer `409 slug_taken` with the same `message` and `brand_word` plus `suggestions` (the word is dropped from them). System words such as `admin` give no hint.

*Capture `gaps-21-slug-check-brand-word.json`.*

```
GET /api/v1/sites/slug-check?slug=the-firs-lodge

HTTP 200
{
  "data": {
    "slug": "the-firs-lodge",
    "available": false,
    "reason": "unavailable",
    "brand_word": "firs",
    "message": "This address contains \"firs\", which can be confused with a well-known name, so it cannot be used. Your business name is not affected: choose an address without that word.",
    "suggestions": [
      "the-lodge",
      "the-lodge-2",
      "the-lodge-3"
    ]
  }
}
```

*Capture `gaps-22-create-brand-word.json`.*

```
POST /api/v1/sites
{"name": "The Lodge", "slug": "the-firs-lodge"}

HTTP 409
{
  "code": "slug_taken",
  "message": "This address contains \"firs\", which can be confused with a well-known name, so it cannot be used. Your business name is not affected: choose an address without that word.",
  "brand_word": "firs",
  "suggestions": [
    "the-lodge",
    "the-lodge-2",
    "the-lodge-3"
  ]
}
```

*Capture `gaps-23-rename-brand-word.json`.*

```
PATCH /api/v1/sites/0d9c1448-7904-4534-b97e-053467945461
{"slug": "the-firs-lodge"}

HTTP 409
{
  "code": "slug_taken",
  "message": "This address contains \"firs\", which can be confused with a well-known name, so it cannot be used. Your business name is not affected: choose an address without that word.",
  "brand_word": "firs",
  "suggestions": [
    "the-lodge-2",
    "the-lodge-3",
    "the-lodge-4"
  ]
}
```

*Capture `gaps-24-slug-check-system-word.json`.*

```
GET /api/v1/sites/slug-check?slug=admin

HTTP 200
{
  "data": {
    "slug": "admin",
    "available": false,
    "reason": "unavailable",
    "suggestions": [
      "admin-site",
      "admin-site-2",
      "admin-site-3"
    ]
  }
}
```

## 7d. Deleted-site reports, held addresses, preview refusals, form share

* **Staff reports queue**: a report whose site was deleted still appears, with `site_id: null`, the address the site had in `slug` and `site_status: "deleted"`. **Trap:** do not build a link from `site_id` without a null check. Resolving it as `actioned` needs no suspension and no note.

*Capture `gaps-17-staff-reports-deleted-site.json`.*

```
GET /api/v1/platform/site-builder/reports

HTTP 200
{
  "data": [
    {
      "id": "31ffb28c-45a0-4f2d-9eb3-08e76e0e6783",
      "site_id": null,
      "tenant_id": "ecf597c9-59da-47a4-bc6b-05eda51023c8",
      "slug": "second-place",
      "site_status": "deleted",
      "reason": "phishing",
      "details": "Asks for my PIN",
      "status": "open",
      "created_at": "2026-12-30T12:47:27.954120+01:00",
      "handled_at": null,
      "resolution_note": null,
      "overflow_count": 2
    }
  ],
  "meta": {
    "total": 1,
    "limit": 50,
    "offset": 0
  }
}
```

*Capture `gaps-20-staff-actioned-deleted-site.json`.*

```
POST /api/v1/platform/site-builder/reports/31ffb28c-45a0-4f2d-9eb3-08e76e0e6783/resolve
{"action": "actioned"}

HTTP 200
{
  "data": {
    "id": "31ffb28c-45a0-4f2d-9eb3-08e76e0e6783",
    "site_id": null,
    "tenant_id": "ecf597c9-59da-47a4-bc6b-05eda51023c8",
    "slug": "second-place",
    "site_status": "deleted",
    "reason": "phishing",
    "details": "Asks for my PIN",
    "status": "actioned",
    "created_at": "2026-12-30T12:47:27.954120+01:00",
    "handled_at": "2026-12-30T12:47:28.607693+01:00",
    "resolution_note": null,
    "overflow_count": 2
  }
}
```

* **Owner: an address that had reports cannot be taken again after the site is deleted**, by the former owner either. It looks like any taken address on purpose; show the suggestions, say nothing more.

*Capture `gaps-18-reported-address-slug-check.json`. The former owner, after deleting a reported site.*

```
GET /api/v1/sites/slug-check?slug=second-place

HTTP 200
{
  "data": {
    "slug": "second-place",
    "available": false,
    "reason": "unavailable",
    "suggestions": [
      "second-place-2",
      "second-place-3",
      "second-place-4"
    ]
  }
}
```

*Capture `gaps-19-reported-address-create.json`.*

```
POST /api/v1/sites
{"name": "Same Again", "slug": "second-place"}

HTTP 409
{
  "code": "slug_taken",
  "message": "That address is not available.",
  "suggestions": [
    "second-place-2",
    "second-place-3",
    "second-place-4"
  ]
}
```

* **Preview link** (`POST /sites/{id}/preview-token`) can be refused with these. Show each as a message next to the Preview button and do not retry. A suspended site is also refused (`403 site_suspended`, core guide section 4.11).

*Capture `gaps-25-preview-brand-refused.json`.*

```
POST /api/v1/sites/9dbe1f44-5807-4459-b1c8-3215ffff1932/preview-token
{}

HTTP 422
{
  "code": "brand_not_allowed",
  "message": "This looks like it could be confused with a well-known name (paypal). Websites cannot pose as banks, payment services or government bodies. Use your own business name, or contact support if you are an authorised agent.",
  "where": [
    "site name"
  ]
}
```

*Capture `gaps-26-preview-account-not-active.json`. SEEDED: company suspended.*

```
POST /api/v1/sites/9dbe1f44-5807-4459-b1c8-3215ffff1932/preview-token
{}

HTTP 403
{
  "code": "account_not_active",
  "message": "This account is not active, so sites cannot be published. Contact support."
}
```

*Capture `gaps-27-preview-lapsed-plan.json`. SEEDED: subscription cancelled.*

```
POST /api/v1/sites/9dbe1f44-5807-4459-b1c8-3215ffff1932/preview-token
{}

HTTP 403
{
  "code": "feature_not_in_plan",
  "feature": "site_publish",
  "min_tier": "lite",
  "message": "Your plan does not include publishing a website. Upgrade to Lite to use it."
}
```

An already-open preview of an account that lapses, or of a draft changed to pose as a brand, is withheld on its next load: the public version endpoint the renderer calls answers **200** with `state: "suspended"` and `spec: null`.

*Capture `gaps-32-preview-served-brand-draft.json`. The draft was renamed to pose as a brand.*

```
GET /api/v1/public/sites/41df80fb-98a3-41c6-a42e-fc9b29abcf8a/versions/bdbfe31c-79ba-4312-acd7-80947163cc6d

HTTP 200
{
  "state": "suspended",
  "suspended": true,
  "suspension": {
    "reason": "abuse",
    "since": "2026-12-30T11:50:27Z"
  },
  "spec": null,
  "bound": null,
  "...": "ids, etag, hosts, plan, bundle, widget"
}
```

*Capture `gaps-33-preview-served-lapsed-plan.json`. SEEDED: the plan lapsed a day earlier.*

```
GET /api/v1/public/sites/41df80fb-98a3-41c6-a42e-fc9b29abcf8a/versions/3fc39d9e-4d59-4b27-b011-6458059d2175

HTTP 200
{
  "state": "suspended",
  "suspended": true,
  "suspension": {
    "reason": "plan_lapsed",
    "since": "2027-01-12T11:50:27Z"
  },
  "spec": null,
  "bound": null,
  "...": "ids, etag, hosts, plan, bundle, widget"
}
```

**Trap:** for `plan_lapsed` on a preview, `since` is the date the site goes offline, so **inside the grace period it is in the future**. Do not show it as "suspended since".

* **Public form**: one visitor can take at most 10 % of a form's daily allowance; past that they get `429`. **This route's error shape is nested** (`error.code`, `error.details.retryAfterSeconds`), unlike the flat tenant API:

*Capture `gaps-28-form-visitor-share.json`. One visitor's share lowered to 2 (default: 10 % of 200).*

```
POST /api/v1/public/sites/b6f8b96f-0710-4b0b-a44d-ff8065b1a5e0/collections/enquiry/entries
{"fields": {"name": "Ada", "message": "Do you do weddings?"}}

HTTP 429
retry-after: 300
{
  "error": {
    "code": "rate_limited",
    "message": "Too many submissions. Try again in a few minutes.",
    "details": {
      "retryAfterSeconds": 300
    }
  }
}
```

## 8. Verification table

| Behaviour | Status |
|---|---|
| Brand refusal at generate, publish (name, tagline), look-alike address check, honest tagline passes | verified live (01-06) |
| Account not active refused | verified live (07); the tenant was **seeded** as suspended directly in the database |
| Daily publish cap | verified live (08) with the cap lowered to 4 through the environment |
| QA gate fails closed with no client | verified live (91) with `SITE_QA_GATE=enforce` |
| `qa_blocked` body and the findings shape | **real worker response replayed through the real client** (92), not a live API-to-worker round trip: no QA worker is deployed yet |
| A passing QA verdict | same method (93); and tests |
| Report: stored, same answer for unknown site, honeypot, validation, visitor cap, dedupe | verified live (09-13; dedupe seen as one stored row in 14) |
| Staff list, resolve, double-resolve, tenant token refused | verified live (14-17) |
| Brand exemption, user deactivated or mid-deletion, invited roles cannot publish, per-site report cap | verified live (`gaps-06` to `gaps-11`, `gaps-14`, `gaps-15`); account states **seeded**, cap lowered |
| Current brand rules, offerings filtered, `draft_changed`, `overflow_count`, `site_not_suspended` | verified live (`gaps-01` to `gaps-05`, `gaps-12`, `gaps-15`, `gaps-16`); QA worker is a stand-in |
| Joined-word and look-alike matching beyond the captured examples, resolve audit entry | tests only, **NOT LIVE** (`test_abuse_gates_review.py`; no FE shape of their own) |
| Address refused for a brand word: `brand_word` + `message` on slug-check and 409 `slug_taken` | verified live (`gaps-21` to `gaps-24`, `gaps-31`) |
| Report of a deleted site (`site_id: null`), address hold on `slug-check` / `slug_taken` | verified live (`gaps-17` to `gaps-20`) |
| Preview token refused: `feature_not_in_plan`, `account_not_active`, `brand_not_allowed` | verified live (`gaps-25` to `gaps-27`); states **seeded** |
| An already-open preview is withheld when served (`abuse`, `plan_lapsed`) | verified live (`gaps-32`, `gaps-33`); lapse **seeded** |
| Per-visitor share of a form's daily allowance | verified live (`gaps-28`) with the share lowered to 2 |
