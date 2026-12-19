# SOP: Site Builder abuse gates (B5-2)

**What shipped.** The gates that must be in place before `SITE_BUILDER_ENABLED` can be true: a fuzzy brand/impersonation check (generation, publish, address check), an account-state gate and audit, a publish-time QA gate seam, a daily publish cap, and the public "Report this site" endpoint with a staff queue. Branch `feature/site-builder-abuse-gates`, PR to `develop` (number in the checklist). No migration.

## Why
Free hosting is a phishing venue ("paypa1-login", "gtbankng", "firs-tax-refund"). The first slug rule only caught whole-word brands, so `mypaypal`, `paypa1` and `gtbankng` passed. Publishing also needed a quality gate, an audit that nobody unverified can publish, and a way for the public to report a site.

## How
| Decision | Why / alternative rejected |
|---|---|
| `app/site_builder/brands.py`: text is folded (lower-case, accents and look-alike letters from Cyrillic/Greek mapped to Latin, leetspeak undone, separators dropped, repeated letters collapsed), then matched. **Distinctive names** (6+ letters: paypal, paystack, gtbank, ...) match as a substring or one edit away. **Short or ordinary-word names** (uba, mtn, apple, visa) match only as a whole word; the ordinary-word ones only beside a trust word | A plain substring blocklist blocks "Pineapple Farm" and "Apple Tree Bakery"; an edit-distance-only one misses "mypaypal". An AI classifier was rejected: slower, costs money per check, harder to test and explain to an owner |
| Strict fields: business name (generation), site name, address, nav labels. Soft (brand must sit beside official/login/support/verify...): tagline, page titles, opening heading. Not checked: description and all body copy | "We accept Paystack" must pass. Found live: the first soft rule counted "bank" and "transfer" as trust words and blocked "Pay with Paystack, Flutterwave or bank transfer"; the soft list is now narrow |
| Address check (`validate_slug`) uses the same matcher; the refusal reuses the `reserved` reason, so the answer is the same "unavailable" with no hint | the old whole-word `BLOCKED_TOKENS` stays |
| Staff exemption: `SITE_BRAND_EXEMPT_TENANTS` (comma-separated tenant ids) | a real bank agent or a business called "Kuda" needs a way through; no API for it yet |
| Account state (`account_state.py`): publish needs an ACTIVE tenant (checked in `SiteService.publish` and the endpoint) and an active user not in deletion (endpoint) | the sign-in guard already stops inactive/deleting users on every call; the real gap was a suspended or deactivated TENANT whose admin was still signed in |
| QA gate (`qa.py`): `SITE_QA_GATE=off|enforce`; `enforce` needs a `passed` verdict from a registered client. `blocked` -> 422 `qa_blocked`; unavailable, crashing or not wired -> 503 `qa_unavailable`. Not run when the draft is already live. Runs before the publish row lock | the QA contract says unavailable is never "passed". The HTTP client is deliberately not built: it needs the draft's render URL (a preview URL the QA worker accepts), which depends on preview rendering being deployed |
| Daily cap `SITE_PUBLISH_PER_DAY` (40) per tenant, attempts count; the per-user 20/min cap stays | stops flip-live-and-back loops; the cap counts attempts so refused ones cannot be spammed either |
| Reports: `POST /public/site-reports`, no sign-in, no e-mail collected; same 202 for every well-formed report; honeypot `hp`; 5/hour per visitor address (keyed hash), 50/day per site, charged only for a report that is stored (one per distinct visitor: a repeat or a honeypot hit costs nothing), further reports are dropped with the same answer and staff get one `site_reports_capped` audit-log entry a day (automated security review finding); a repeat from the same visitor and site in a day is stored once; staff queue lists/resolves. A report never takes a site down by itself | auto-suspend on N reports would be a griefing tool; staff use the existing takedown |

### Account-state audit (the B5 item)
| Path that creates a user | Active at birth? | Can it publish? |
|---|---|---|
| Company registration | No (`is_active=False` until the e-mail link is used; login refuses until then) | yes, once verified |
| Team invite | Yes (temporary password sent to the invited address) | **No**: only SUPPORT_AGENT / VIEWER can be invited; publish needs TENANT_ADMIN |
| `AuthService.create_user` | Yes | not reachable: only tests and the capture fake call it |
| E-mail change | n/a | no endpoint changes e-mail (`UserUpdate` has no `email`) |
| Deactivated / deleting user | n/a | 403 on every call (`get_current_user`, `account_pending_deletion`) |
| Suspended or inactive tenant | n/a | **gap closed here**: publish answers 403 `account_not_active` (the public API already stopped serving such a site) |
Not found, so not changed: social sign-up (none exists for tenant users). No gap needs a new verification flow.

## What's involved
`app/site_builder/brands.py`, `account_state.py`, `qa.py`, `reports.py` (new); `app/api/v1/endpoints/site_reports.py` (new, mounted at `/public/site-reports`); `app/api/v1/endpoints/platform/site_builder.py` (+reports list/resolve); `app/api/v1/endpoints/sites.py` (generate brand check, publish gates and daily cap); `app/site_builder/service.py` (`publish`: active tenant, brand check); `app/site_builder/slugs.py`; `app/utils/http_rate_limiter.py` (3 limiters); `app/core/config.py` (`SITE_BRAND_EXEMPT_TENANTS`, `SITE_PUBLISH_PER_DAY`, `SITE_REPORT_IP_PER_HOUR`, `SITE_REPORT_PER_SITE_PER_DAY`, `SITE_QA_GATE`, `SITE_QA_URL`, `SITE_QA_TOKEN` (the last two unused until the client exists)).

## Verification
`tests/site_builder/test_abuse_gates.py` (69 tests: 22 look-alikes found, 20 honest names pass, slugs, generation, publish, exemption, tenant states, user deletion/deactivation, invited roles, QA off/passed/blocked/unavailable/crash/unwired/already-live, daily cap, reports stored/identical answers/honeypot/dedupe/caps/staff queue/permissions). Mutation check: removing the brand check, the tenant check or the QA call fails 8 tests. Bounded run `tests/site_builder` + `tests/entitlements`: 1112 passed. 18 live captures against the running API (`docs/fe-integration-captures/site-builder-abuse-gates/`); the suspended tenant is seeded in the DB, the daily cap run with `SITE_PUBLISH_PER_DAY=4`, the QA capture with `SITE_QA_GATE=enforce`. Two things live use caught that the tests had not: a brief fixture linking to a refused image host, and the over-broad soft trust list above.

## Operate / roll back
All gates ship with the builder, which is dark. `SITE_QA_GATE` defaults to `off`: **before GA set it to `enforce` and register the client, or publishing will answer `qa_unavailable`.** Brand exemptions: add the tenant id to `SITE_BRAND_EXEMPT_TENANTS` and restart. Revert = revert the PR (no migration, nothing stored except the existing `site_reports` rows).

## Follow-ups
Real QA HTTP client and render URL; a sweep that re-checks published sites when the brand list grows; the report page (FE) and the renderer's link; e-mail to staff on new reports; auto-flag after N distinct reporters; a staff API for brand exemptions; extend the list from the regulator/bank directories rather than by hand.
