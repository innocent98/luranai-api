# Site Builder: abuse gates, reports and publish limits: frontend integration guide

Every request and response below is copied from a REAL response captured against the running app
(`scripts/capture_site_abuse_gates.py`, files in `docs/fe-integration-captures/site-builder-abuse-gates/`).
Names, ids and addresses are placeholders. **NOT LIVE** marks anything exercised only in tests.
Errors on the tenant API are flat `{code, message, ...}` (no `error` envelope). The one exception is request-body validation
(missing or wrong-typed fields), which uses FastAPI's own `{"detail": [...]}` shape: see the report form below.

## 1. What changed for the owner

Before a site can go live it passes five gates. The first three can stop an owner who did nothing wrong, so the UI must explain them.

| Gate | Where it bites | Error `code` (HTTP) |
|---|---|---|
| Brand / impersonation check | generate, publish, address check | `brand_not_allowed` (422), address check says "unavailable" |
| Account state | publish | `account_not_active` (403) |
| Quality check (QA) | publish | `qa_blocked` (422), `qa_unavailable` (503) |
| Daily publish cap (per account) | publish | `publish_limit_reached` (429) |
| Per-minute publish cap (existing) | publish | `rate_limited` (429) |

## 2. Brand / impersonation check

A site may not pose as a bank, a payment app or a government body (`mypaypal`, `paypa1`, `GTBank Online Loans`, `FIRS Tax Refund`).
It looks through look-alike spellings (digits for letters, other alphabets, spaces and dots between letters, one-letter typos).
It runs on: the business name when generating (the description is not checked); when publishing, the site name, address, navigation labels, header button, page addresses and titles, tagline, description, logo text, chat greeting, footer note and every section's heading, eyebrow, sub-heading and badges. **A well-known name used as a channel is fine** ("Order on WhatsApp", "Pay with Paystack or bank transfer", "Follow us on Instagram", "Customer support on WhatsApp"), and so are ordinary words and surnames that happen to match ("Apple Tree Bakery", "Kuda Kitchen"). What is refused: a name that IS the brand ("PayPal", "GTBank Nigeria"), a brand beside a word like *official*, *login*, *bank*, *verify* ("Official Paystack", "Kuda Bank", "FIRS Tax Refund"), a brand that leads a name beside *support* or *Nigeria* ("WhatsApp Support Team", "MTN Nigeria"), a disguise (`mypaypal`, `kudabank-login`, `F.I.R.S`, look-alike letters), a bank brand combined with BVN/OTP/PIN wording anywhere on the site, and **hidden or mixed-alphabet characters** (a Cyrillic letter inside a Latin word; the answer then has no brand name, only the message "This text contains hidden or mixed-alphabet characters ... retype it with ordinary letters", so show `message` as is). Offerings are checked when they are served: one that poses as a brand is left off the public site (the owner still sees it in the catalogue). The `where` list in a `brand_not_allowed` answer names the parts, for example `header button`, `chat greeting`, `page 2 address`, `page 1 section 3 heading`, `site (combined)`; show them as the owner's labels. The first versions of this check (captures 01-06) were stricter; the rules above are the current ones and are **tests only, NOT LIVE** (the captures below still show the refusals that remain refusals). Running copy (tagline, page titles, headings, greeting) only counts when a brand sits beside words like *official*, *login*, *support*, *verify*.

*Capture `01-generate-brand-refused.json`. The brief's business name is the only thing changed.*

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

**The address check** (`GET /sites/slug-check`) now also refuses look-alike addresses. It answers the same "unavailable" it uses for any taken or reserved address, with no brand-specific wording and no suggestions:

*Capture `02-slug-check-lookalike.json`.*

```
GET /api/v1/sites/slug-check?slug=paypa1-login

HTTP 200
{
  "data": {
    "slug": "paypa1-login",
    "available": false,
    "reason": "unavailable",
    "suggestions": []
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

The answer is identical whether or not the site exists, and whether or not the report was stored: the form cannot be used to find out which addresses are taken. **Show the same "thank you" every time.** The same visitor reporting the same site again the same day is stored once (verified live: two posts, one row). A site gets at most 50 stored reports a day (one per distinct visitor; repeats and honeypot hits do not count); further ones are dropped with the same 202, and staff see one `site_reports_capped` audit-log entry a day (tests only, NOT LIVE).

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

## 7b. Added after the review (tests only, **NOT LIVE**: no capture, shapes below come from the tests)

* **Publish while the draft changes** (QA gate on): `POST /sites/{id}/publish` can answer `409` `{"code": "draft_changed", "message": "The site was edited while it was being checked. Publish again."}`. Nothing was published. **Tell the owner and let them publish again; do not retry silently.** Publishing a site that is offline (unpublished or lapsed) now runs the QA check too, and a publish that was refused (brand check, QA, this 409) does not use up the day's publish allowance.
* **Staff queue**: every report row now carries `overflow_count` (an integer, `0` normally). A number above 0 means that many more reports about the same site were filed after its daily allowance was used and were not stored one by one. Show it ("+N more reports") and treat the site as urgent. The IPv6 visitor key is the /64, so one phone network counts as one reporter.
* **Staff resolve**: `actioned` on a site that is not suspended answers `409` `{"code": "site_not_suspended", "message": "Mark a report actioned only after the site is suspended, or say in the note what was done instead.", "site_status": "published"}`. Suspend the site first, or send a `note`. Every resolution is written to the audit log (`site_report_resolved`).
* **QA setting**: the server now treats any `SITE_QA_GATE` value but `off` as `enforce`, and refuses to start in production with the builder on and the gate off. No FE change.

## 7c. Address refused because of a brand word (tests only, **NOT LIVE**)

`GET /api/v1/sites/slug-check?slug=the-firs-lodge` still answers `reason: "unavailable"` (so the FE keeps one code path) and now also carries `brand_word` and `message` when the address was refused because it reads as a well-known name. Show `message` next to the address field: it names the word and says the business name is not affected. `POST /sites` and rename answer `409 slug_taken` with the same `message` and `brand_word` plus `suggestions` (the word is dropped from them). System words such as `admin` give no hint. Shape taken from `tests/site_builder/test_abuse_gates_review.py`, not from a live capture.

## 7d. After the end-of-phase review (bodies captured from a test run of the live app code, **not** from a running server: see the table)

* **Staff reports queue**: a report whose site was deleted still appears. `site_id` is `null`, `slug` is the address the site had, `site_status` is `"deleted"`:
  `{"id": "<report-id>", "site_id": null, "tenant_id": "<tenant-id>", "slug": "second-place", "site_status": "deleted", "reason": "phishing", "details": "Asks for my PIN", "status": "open", "created_at": "...", "handled_at": null, "resolution_note": null, "overflow_count": 0}`. **Trap:** `site_id` was never null before; do not build a link from it without a null check. Resolving such a report as `actioned` needs no suspension and no note.
* **Owner: an address that had reports cannot be taken again after the site is deleted.** `slug-check` answers `{"slug": "second-place", "available": false, "reason": "unavailable", "suggestions": ["second-place-2", ...]}` and `POST /sites` with that address answers `409 {"code": "slug_taken", "message": "That address is not available.", "suggestions": [...]}`, for the former owner too. This looks the same as any taken address on purpose; show the suggestions, say nothing more.
* **Preview link** (`POST /sites/{id}/preview-token`) can now be refused with three more answers. Show each as a message next to the Preview button and do not retry:
  * `403 {"code": "feature_not_in_plan", "feature": "site_publish", "min_tier": "lite", "message": "Your plan does not include publishing a website. Upgrade to Lite to use it."}` (a lapsed or Free account: show the upgrade prompt, as for Publish)
  * `403 {"code": "account_not_active", "message": "This account is not active, so sites cannot be published. Contact support."}`
  * `422 {"code": "brand_not_allowed", "message": "This looks like it could be confused with a well-known name (paypal). Websites cannot pose as banks, payment services or government bodies. Use your own business name, or contact support if you are an authorised agent.", "where": ["site name"]}` (the draft itself must change; the same answer a publish gives)
  An already-open preview of an account that lapses or a draft that is changed to pose as a brand shows the renderer's suspended page on its next load.
* **Public form**: one visitor can take at most 10 % of a form's daily allowance; past that they get the same `429 rate_limited` as any other limit. No new shape.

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
| Brand exemption setting, user deactivated or mid-deletion, invited roles cannot publish, per-site report cap | tests only, **NOT LIVE** |
| Review fixes: joined brands, new checked fields, offerings filtered, `draft_changed`, `overflow_count`, `site_not_suspended`, resolve audit | tests only, **NOT LIVE** (`test_abuse_gates_review.py`) |
| Address refused for a brand word: `brand_word` + `message` on slug-check and 409 `slug_taken` | tests only, **NOT LIVE** |
| Report of a deleted site (`site_id: null`), address hold on `slug-check` / `slug_taken` | tests only, **NOT LIVE** (bodies printed from `test_abuse_gates_fixes.py`) |
| Preview token refused: `feature_not_in_plan`, `account_not_active`, `brand_not_allowed` | tests only, **NOT LIVE** (bodies printed from the test run) |
| Per-visitor share of a form's daily allowance | tests only, **NOT LIVE** |
