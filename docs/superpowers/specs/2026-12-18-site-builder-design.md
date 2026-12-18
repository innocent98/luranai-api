# Luran Site Builder — design (2026-12-18)

Status: **DRAFT, awaiting Adebayo's approval.** Nothing is built until this and the build plan
(`docs/superpowers/plans/2026-12-18-site-builder.md`) are approved. Prod is not touched.

Evidence base: the one-day spike (2026-12-18) in the local repo `luran-sites`
(`docs/spike/a-renderer.md`, `b-report.md`, `c-report.md`, screenshots) and draft PR
[#276](https://github.com/innocent98/luranai-api/pull/276) (generator spike, do not merge).
Spike code is the **starting point, not production code**: every module below is rebuilt or hardened to
the Definition of Done in section 9 before it ships.

## 1. What we are building

A business owner on Luran (Lite plan or above) describes their business once. Luran generates a
professional, distinctive website from their real data (offerings, reviews, FAQs, hours, photos,
brand colours), hosts it for them, puts the Luran chat widget on it, and lets them refine it by chat
or by direct editing. Their website is also a lead and order channel: enquiries, bookings and order
requests land in the Luran inbox they already use.

The sentence we sell: **"Your business, online in minutes, with an AI that answers your customers on
it."** The website is the front door; Luran chat and WhatsApp are what is behind it.

## 2. Principles ("solid from the start")

1. **No placeholder features.** A capability is either in a release, fully built to the Definition of
   Done, or explicitly out of scope (section 8). We do not ship stubs, fake buttons, or "coming soon" inside the product.
2. **The AI chooses from a curated, tested system; it does not write free-form code.** This is what
   makes every generated site responsive, accessible, fast, safe and consistent, and lets us improve
   all sites at once (section 3.2).
3. **Everything the AI produces is validated by deterministic code before a human sees it**
   (schema, link safety, contrast, fact grounding, render checks).
4. **Real data, not lorem ipsum.** Sites bind to the tenant's own catalogue, reviews, FAQs and hours.
5. **Measure, then choose.** Models, costs and quality thresholds are chosen by evals we can re-run, not by taste.
6. **Release in complete slices.** Release 1 is a whole product (generate, edit, publish, collect leads);
   Release 2 adds more capability on the same foundation. Rollout stages (internal, design partners, general)
   are the only use of feature flags.

## 3. Architecture

```
                  Dashboard (luran-dashboard, Vercel)
        wizard · editor (preview iframe + chat + inspector) · inbox · domains · analytics
                                  │  REST (tenant JWT)
                                  ▼
 ┌────────────────────────── Luran API (FastAPI, existing) ──────────────────────────┐
 │ site_builder/                                                                     │
 │  sites · versions · assets · collections · domains · credits/entitlements         │
 │  generator (blueprints → LLM strict JSON → linter)   editor (EditOps → apply)     │
 │  publisher (immutable snapshot, SEO, sitemap)        public API (site data, forms)│
 └───────┬───────────────────────────────┬───────────────────────────┬──────────────┘
         │ arq queues                    │ Postgres (+ EncryptedJSON) │ Cloudinary
         ▼                               ▼                            ▼
  generation / QA workers          sites, site_versions,        images (existing)
  (QA worker = headless Chromium,  site_collections, entries,
   separate container)             credits ledger, QA reports

            Public internet
   <slug>.<sites-domain>  or  custom domain (CNAME)
                │
                ▼
     Renderer (Next.js, multi-tenant, stateless, CDN-cached)
     host → published version (API) → blocks · style families · widget · SEO
```

### 3.1 The site spec (the contract)

A site is a validated JSON document (`SiteSpec`, version-stamped). Sections come from a block
library (11 today, more in Release 1) with named variants; a theme picks a style family, font
pairing, palette and shape tokens. Edits are `EditOps` patches addressed by section id, applied
atomically and re-validated. The contract lives in one place (zod in the renderer repo) and is
**exported as JSON Schema with the link-safety rules and cross-field rules mirrored by tests**
(the spike found the export drops them). Spec changes are versioned with a migrator per version,
so old saved sites always render.

### 3.2 Why the AI does not write free-form CSS or code

It could; we choose not to, for these reasons:

| Reason | What goes wrong with free-form CSS/HTML |
|---|---|
| Security | The sites share our domain family. Free CSS can overlay a fake login, hide content or exfiltrate via `url()`. Tenant JS would be worse. |
| Quality | Responsive behaviour, spacing rhythm, contrast and accessibility stop being guaranteed. The spike's renderer QA found four phone-layout bugs; fixing each once fixed every site. |
| Editing | "Make the hero darker" is a reliable one-op patch on a section; on arbitrary CSS it is a guess (the edit eval hit 100% in-sample on the structured contract). |
| Operations | One renderer means one place to fix, upgrade, optimise and audit. |

Freedom comes from a **wider design vocabulary**, not from raw code: more families, variants, fonts,
motion and block types over time, plus export of real code in Release 2. A sandboxed "advanced
styling" mode (property allow-list, section-scoped, no `url()`/`position:fixed`/`@import`) is an
option after Release 2 if design partners ask for it. Decision recorded as D12.

### 3.3 What the tenant can customise (Release 1)

| Area | Release 1 |
|---|---|
| Style | 4 families (atelier, pulse, bloom, slate), each showcased and QA'd; pick or let AI pick |
| Colour | Any brand palette; contrast auto-checked and fixed with a visible notice |
| Fonts | 20 curated pairings loaded via `next/font` (self-hosted), covering editorial, modern, rounded, bold, classic, mono, plus a Nigerian-market-friendly set. **Not** arbitrary font upload (licensing, performance). |
| Shape/feel | Corner radius, density, button style, motion level (incl. reduced motion) |
| Content | Inline text editing; add/remove/reorder sections; swap section variant; add pages |
| Images | Upload (Cloudinary, existing), pick from the tenant's offerings photos, curated illustration/pattern set |
| AI | Chat edits ("make it feel more luxurious", "add a delivery FAQ"), selected-section context, undo/redo, full version history and restore |
| Not offered | Custom CSS/JS, free-form drag layout, arbitrary new section types (D12) |

### 3.4 Data-bound blocks

Blocks that show catalogue items, reviews, opening hours and contact details **bind to live tenant data**
(offerings catalogue, reviews, business profile) instead of copying it into the spec. Price,
availability and review changes appear on the live site within about a minute (ISR revalidation, tag-based
revalidate on change) with no republish. Static copy (headlines, story) is versioned in the spec.

### 3.5 The "minimal backend" for tenants (answering: what if a site needs a backend and a database?)

We never run tenant-written backend code. Instead Luran provides **managed data capabilities** the
AI configures and we test once for everyone:

| Tier | What | Release |
|---|---|---|
| 1. Collections | Tenant-defined typed collections with generated forms, validated, rate-limited, spam-protected, stored per tenant in Postgres, encrypted at rest (customer PII), visible in the dashboard inbox, e-mail/WhatsApp notified, CSV export, retention controls. Examples: enquiries, quote requests, booking requests, order requests, newsletter sign-ups, RSVPs, waitlists. | R1 |
| 2. Built-in capabilities | Catalogue (existing offerings), reviews, chat widget, meetings/bookings link (existing meetings), WhatsApp order, search within site, analytics | R1 |
| 3. Automations | "When a collection entry arrives: notify, tag lead, send WhatsApp/e-mail template, call a webhook" | R2 |
| 4. Payments | Paystack checkout via subaccounts/split (D9, to verify with Paystack) | R2 |
| Not supported | Custom server code, member logins, multi-vendor marketplaces, per-tenant databases | out of scope |

If a request needs more than tiers 1 to 3, the AI says so plainly and proposes the nearest supported
feature; it never fakes it. Smoke tests are therefore **ours**: platform features carry automated tests,
and each publish runs a per-site check (section 5.3).

## 4. Data model (new tables; names indicative)

All tenant-scoped (`tenant_id` FK, queried through the existing tenant-scoping helpers), UUID keys,
reversible Alembic migrations.

| Table | Purpose |
|---|---|
| `sites` | one per site: tenant, slug (unique across platform), status (draft/published/suspended), blueprint, current draft/published version ids, plan-limit counters |
| `site_versions` | immutable spec snapshots (`spec jsonb`, `schema_version`, author = user/AI, parent, note); draft head + published pointer enable rollback and history |
| `site_domains` | subdomain and custom domains, verification token, TLS/DNS status, primary flag |
| `site_assets` | Cloudinary public ids, alt text, dimensions, source (upload/offering/illustration) |
| `site_collections` | collection definition (fields, validation, notifications, retention) |
| `site_entries` | entries, payload in `EncryptedJSON`, status, source IP hash, spam score |
| `site_generation_jobs` | generation/edit/QA jobs: model, tokens, cost, latency, status, error (also the credits ledger) |
| `site_qa_reports` | render checks and critique per version and viewport, screenshot URLs, pass/fail gates |
| `site_events` | privacy-friendly page-view and conversion counters (aggregated, no raw IPs) |
| `site_reports` | abuse reports from the public footer link and admin takedown actions |

## 5. Capabilities in detail

### 5.1 Generation
Pipeline: tenant profile + offerings + reviews + FAQs + user prompt → blueprint (industry art direction as data)
→ LLM with strict structured outputs (spike: 12/12 valid first try, about $0.0034, p50 28 s on `gpt-6-luna`)
→ deterministic linter (schema, link allow-list, WCAG contrast, **claim grounding**: no phone, email, price,
offer or statistic that is not in the brief) → QA loop (5.2) → draft version. Runs as an arq job with status polling.
Prompt-injection posture: brief fields are data; the hostile-brief test leaked a planted claim once in 12 luna runs and
3 of 3 on the mini model, so claim grounding is a hard gate and the mini model is not used.

### 5.2 Self-check loop ("the AI looks at what it built")
1. Render the draft in headless Chromium at 360, 768, 1280 widths.
2. **Deterministic checks** from the live DOM: horizontal overflow, text clipped, contrast, tap-target size,
   missing alt text, broken images/links, console errors, layout shift, Lighthouse-style performance and accessibility (axe) scores.
3. **Visual critique**: screenshots go to a vision-capable model with a rubric (hierarchy, spacing, imagery, readability, brand fit);
   it returns `EditOps`, applied through the same validated engine.
4. At most 2 rounds; every round is stored in `site_qa_reports`. Remaining failures at error level **block publish**; warnings are shown to the owner.

Resources: Chromium is heavy (order of a few hundred MB of RAM and a few CPU-seconds per render, to be measured).
It therefore runs **only on generate and on publish, never per visitor request**, in a **dedicated worker container with
a memory limit and concurrency 1**, on its own arq queue, never in the API process. The production VPS has an open capacity item
(`docs/checklist/master-checklist.md`, "Memory and capacity"), so Phase 3 measures it and decides between a spare slice of the VPS and a small separate VM.

### 5.3 Publish and per-site sanity checks
Publish creates an immutable published version, regenerates SEO artefacts (title/description/OG image, `sitemap.xml`,
`robots.txt`, JSON-LD LocalBusiness/Product), warms the CDN, then runs **smoke checks**: site returns 200 on every page,
widget config loads for the tenant, WhatsApp/phone/mail links are well formed, a test submission to each collection is accepted
and appears in the inbox (then marked as test and removed), and a mobile performance budget passes. Failure keeps the previous version live.
An owner-triggered "Check my site" re-runs the same checks. Rollback to any prior version is one action.

### 5.4 Hosting, domains, tenancy
Renderer is one stateless multi-tenant Next.js app; host header resolves to a published version via the API
with cache. Sites run on a **separate registrable domain** (not `luranai.com`) so cookies and trust never mix with the
dashboard (D2). Custom domains: owner adds a CNAME (and an apex flow), we verify DNS, TLS is issued automatically, status is visible.
Host platform decision (D13, open item O2, Phase 0): Vercel (already used for the dashboard; fastest, need to verify wildcard and per-project custom-domain limits and cost)
versus self-hosted Caddy/nginx with on-demand TLS versus Cloudflare for SaaS. The renderer stays host-agnostic so it can move.

### 5.5 Chat widget
Every site loads the Luran widget from `spec.chat` automatically (tenant id and public key injected at publish,
never in tenant-editable fields). Spike proved launcher, greeting, and the `chat` action against a mock; **not yet proven against a
real tenant**, and the widget cannot receive a pre-filled first message. Phase 2 adds a `Luran.open({prompt})` API in the widget repo
and an end-to-end test with a real staging tenant.

### 5.6 Entitlements and credits
Lite and above can publish. Proposal (O6, numbers need Adebayo): Free can generate and preview one draft but not publish
(conversion lever; cost is about a third of a cent); Lite 1 site; Professional 3; Growth 10. Monthly generation and edit
allowances are generous because edits cost about $0.0005; the limits exist for abuse control, not margin. Capabilities are plan
rows resolved by the existing entitlements engine (`max_sites`, `max_site_generations_per_month`, `max_site_edits_per_month`,
`can_use_custom_domain`, `can_export_site`).

## 6. Security and trust

| Area | Control |
|---|---|
| Origin isolation | separate sites domain, strict CSP, no tenant JS, `frame-ancestors` limited to the dashboard for previews |
| Links and URLs | allow-list at schema, again at render (spike: 16 unit tests); external links `rel="noopener noreferrer"` |
| Previews | signed, expiring preview tokens; never publicly guessable |
| Tenant isolation | every query tenant-scoped; cross-tenant access tests in CI for each endpoint |
| PII | collection entries `EncryptedJSON`; IPs hashed; retention and delete-on-request; privacy-policy block generated per site; NDPA compliance reviewed (D10, O10) |
| Prompt injection | inputs treated as data, structured output only, claim-grounding gate, ops safety filter (mass delete and bulk link rewrite guards, from spike) |
| Abuse and phishing | verified e-mail and paid plan required to publish; brand-impersonation and blocked-category checks at generate/publish; public "Report this site" link; platform-admin one-click suspend with takedown page; rate limits on generate/publish/forms |
| Spam | honeypot, per-IP and per-site rate limits, optional Turnstile on forms |
| Secrets | LLM keys only in server env; no Paystack secrets stored (R2 uses Luran's integration) |
| Audit | every AI and human edit recorded with author, ops and diff in `site_versions` |

## 7. Models

Evaluate by task on fixed held-out sets and pick by cost, latency and quality, with thresholds fixed in advance:

| Task | Baseline | Candidates to compare in Phase 0/3 |
|---|---|---|
| Generate site | `gpt-6-luna`, strict structured outputs (measured) | a Claude model (needs an Anthropic key, O5), at least one other |
| Chat edit | `gpt-6-luna` JSON mode (measured, 12/12 held-out) | same set |
| Visual critique | **not yet measured** (vision support of the baseline unverified) | at least one OpenAI vision model and one Claude model |

Proposed gates: first-pass valid at least 95%; generate plus QA p95 at most 90 s; edit p95 at most 5 s; cost per published site (generate,
QA, 3 edits) at most $0.05; zero ungrounded claims on the held-out hostile set. Model is a per-task config value so it can change without a deploy.

## 8. Scope

**Release 1 (complete product):** generation for the launch blueprints, direct and chat editing, version history, image upload and
offerings photos, 20 fonts, 4 style families polished, data-bound blocks, collections and inbox, WhatsApp/chat ordering, SEO, analytics,
self-check loop, publish with smoke checks, subdomains, custom domains, plan gating and credits, abuse tooling, widget on every site.

**Release 2:** static code export, Paystack checkout via subaccounts (after verifying Paystack terms), automations, blog/CMS, more blueprints and blocks,
template gallery, team editing.

**Out of scope (not "later", not planned):** tenant-written server code, member logins, multi-vendor marketplaces, native apps, per-tenant databases.

## 9. Definition of Done (every feature, no exceptions)

1. Code with unit tests on deterministic logic; fast local checks pass (lint, format, type-check, touched tests); CI green on the pushed head.
2. Migrations: single head, upgrade and downgrade round trip on a scratch DB (db-ops review for non-trivial ones).
3. Tenant-isolation tests for every endpoint that touches tenant data; security review (Opus) for auth, permissions, publishing, domains, form intake and anything storing PII.
4. Eval or QA evidence where AI is involved (numbers committed, not claimed).
5. FE integration guide updated with **real captured responses** against the running app; gaps marked inline.
6. SOP written, master checklist ticked, memory and handoff current.
7. Observability: structured logs, per-tenant cost metric, alert on failure rate, kill switch.
8. No AI attribution in any commit or PR; no `claude/` branch names; one PR per stream, merged only on Adebayo's "merge #N".

## 10. Decisions

Locked (earlier): D1 spec-driven rendering; D2 separate sites domain; D3 one-way static export later; D4 v1 commerce via WhatsApp/chat orders;
D5 builder credits plus Lite+ gating; D6 hybrid blueprints plus style families plus real data; D7 widget on every site; D8 edits as section-addressed patches;
D9 Paystack checkout is Release 2, via subaccounts, never storing tenant secret keys (verify terms first).
New in this document: D10 NDPA/privacy handling; D11 collections instead of tenant backends; D12 curated design vocabulary, no raw CSS; D13 renderer host.

Open items needing Adebayo are listed in the plan (section "Decisions to confirm").
