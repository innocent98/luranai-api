# Luran Site Builder — build plan (2026-12-18)

Design: `docs/superpowers/specs/2026-12-18-site-builder-design.md` (read first). Status: **APPROVED by Adebayo 2026-12-18 ("get started asap, aggressively"); Phases 0, 1, 2 and the Phase 3 harness started the same day.**
Every phase ends in a **gate**: evidence committed, not a claim. A phase is not "mostly done"; it passes its gate or it is not done.
Estimates are calendar working days with 2 to 3 parallel build sessions and are **estimates, not commitments**; the spike shows the
core is tractable, while hosting, domains, security and quality tuning are where schedules slip.

Rules for every session (repeat in every brief): no AI attribution in any commit, PR or comment; no `claude/` branch names
(`feature/site-builder-<slug>`); run only lint, format, type-check and the touched files' tests locally, never a full suite, e2e, coverage or scans
(CI runs them); one heavy job at a time; sessions open PRs, never merge; explicit-path commits; secrets never printed or committed.

## Phase 0 — Foundations and decisions (about 3 days)

Goal: remove every unknown that could invalidate later work.
- [ ] O4: GitHub Actions billing fixed (CI cannot run on any PR until then)
- [ ] O3: `luran-sites` pushed to a private GitHub repo with CI (lint, type-check, unit tests, build)
- [ ] Contract v1 freeze: JSON Schema parity with zod including URL and cross-field rules (generated, with a parity test); `schema_version` plus migrator framework
- [ ] O2: hosting spike: wildcard sub-domains plus host routing plus custom-domain add/verify on the candidate platform; record limits, cost per site, TLS automation; decision D13
- [ ] O1: sites domain bought and DNS under our control
- [ ] O5: Anthropic key placed in server env; model-eval harness extended (generate, edit, vision critique) on frozen held-out sets, thresholds from design section 7
- [ ] Design quality rubric (hierarchy, spacing, imagery, copy, brand fit, mobile) and a 20-brief benchmark set across launch blueprints, including hostile and sparse-data briefs
- [ ] Spike PR #276 closed after its code is re-homed in Phase 1 (no merge of spike code as-is)

**Gate G0:** decisions O1 to O5 recorded; host platform chosen with measured limits; benchmark set and thresholds committed; CI green on both repos.

## Phase 1 — Platform core, backend (about 8 days) · stream BE

- [ ] Migrations: `sites`, `site_versions`, `site_domains`, `site_assets`, `site_generation_jobs`, `site_reports`; entitlement fields on `subscription_plans` (`max_sites`, `max_site_generations_per_month`, `max_site_edits_per_month`, `can_use_custom_domain`, `can_export_site`) and plan rows per O6
- [ ] Site CRUD, draft/published versioning, restore, slug allocation and reserved-word list, tenant scoping and cross-tenant tests
- [ ] Credits ledger and limit checks through the existing entitlements engine; per-tenant cost metric
- [ ] Generation service (productionised from PR #276): blueprints for the launch set (O7), strict structured outputs with repair, linter incl. claim grounding, runs as arq job, status endpoint, idempotency key, retries, timeout, cost recording
- [ ] Edit service (productionised from the edit loop): `EditOps` apply and validate on the server (Python port of the engine, parity-tested against the TS engine on a shared fixture set) or call the renderer-repo engine; summary derived from the diff, not the model
- [ ] Preview tokens (signed, expiring); public read API for the renderer (published spec by host, bound data bundle) with caching headers and tag revalidation hook
- [ ] Abuse controls: verified e-mail and paid-plan gate on publish, rate limits, blocked-category and impersonation checks, platform-admin suspend and takedown, `site_reports`
- [ ] FE integration guide with live captures; SOP; checklist

**Gate G1:** all endpoints live-captured on staging; tenant-isolation tests pass in CI; migration round trip; Opus security review of publish, preview tokens and admin takedown clean; generation benchmark meets design-section-7 thresholds on the 20-brief set.

## Phase 2 — Renderer to production grade (about 8 days, parallel with Phase 1) · stream RENDER

- [ ] Host routing against the real API with cache, ISR and tag revalidation; 404, suspended and "not yet published" pages
- [ ] Data-bound blocks (catalogue, reviews, hours, contact) reading the bound bundle
- [ ] 20 curated font pairings via `next/font`, 3+ variants per section type, new blocks (menu, services/price list with booking CTA, location and map-less directions, team, process steps, logo strip, blog-ready layout shell), Pulse showcase, fix Bloom stat alignment and Slate illustration contrast
- [ ] SEO suite: metadata, OG image generation, sitemap, robots, JSON-LD; image optimisation; performance budget
- [ ] Accessibility: axe pass, keyboard navigation, focus states, reduced motion verified live
- [ ] Widget: `Luran.open({prompt})` in `luran-widget`; end-to-end test with a real staging tenant and key (closes spike gap A5); injected from `spec.chat` at publish only
- [ ] Trust model for previews (`frame-ancestors`, signed token) and strict CSP

**Gate G2:** screenshot regression suite (Playwright on CI) across 4 families x 3 widths x blueprints; Lighthouse mobile at least 90 performance, 95 accessibility, 95 SEO on showcase sites (targets); real chat answer shown on a generated site; no `dangerouslySetInnerHTML`, no unguarded URL.

## Phase 3 — Quality loop (about 5 days, after G1 and G2) · stream QA

- [ ] QA worker image (Chromium) on its own arq queue; concurrency 1; memory limit; **measure** RAM, CPU seconds and wall time per generate and per publish; decide hosting (VPS slice vs small VM) with numbers
- [ ] Deterministic render checks (overflow, clipping, contrast, tap targets, alt text, broken assets, console errors, axe)
- [ ] Vision critique with rubric returning `EditOps`; two-round cap; `site_qa_reports` with screenshots
- [ ] Publish smoke checks (design 5.3) including test form submission and widget config; "Check my site" endpoint
- [ ] Model comparison for critique (O5) and final model choice per task recorded

**Gate G3:** on the benchmark set the loop fixes at least the agreed share of seeded defects (seeded-bug set: overflow, low contrast, missing alt, broken link) without introducing new ones; p95 generate plus QA at most 90 s; cost at most $0.05 per site; resource numbers committed and accepted.

## Phase 4 — Editor and wizard, dashboard (about 10 days, starts after contract freeze) · stream FE

Repo `luran-dashboard`; builds against the Phase 1 guide.
- [ ] Sites list and status; creation wizard prefilled from business profile, offerings and reviews (what we know, what to add, style and tone, prompt)
- [ ] Editor: live preview (iframe, preview bridge), chat panel with selected-section chip and diff-derived summaries, undo/redo, section tools (move, duplicate, delete, swap variant), inline text editing, theme panel (family, palette with contrast feedback, fonts, shape, motion), page manager, asset picker and upload, version history with restore
- [ ] Publish flow with QA report, blocking errors and owner-readable warnings; share link, QR code
- [ ] Domains screen (subdomain change, custom domain with DNS instructions and live status)
- [ ] Inbox for collections (filters, status, notes, export), notification settings
- [ ] Analytics (visits, top pages, chat starts, enquiries, orders)
- [ ] Entitlement states: locked, Free preview, limits reached, upgrade prompts using the existing billing flows
- [ ] Accessibility and mobile layout of the editor itself (many owners will edit on phones)

**Gate G4:** end-to-end run on staging by a person (not a script) from signup to a published site on a subdomain in under 10 minutes; Playwright journey in CI; empty, error, loading and limit states all designed and present.

## Phase 5 — Collections, commerce v1, inbox backend (about 6 days, parallel with Phase 4) · stream BE2

- [ ] `site_collections` and `site_entries`; field types, validation, generated form blocks; honeypot, rate limit, optional Turnstile; encrypted payload; retention and delete
- [ ] Notifications by e-mail and WhatsApp (existing channels), lead creation in the existing leads model, link to the chat conversation when started from the widget
- [ ] Catalogue pages and product detail from offerings; "Order on WhatsApp" and "Ask in chat" creating an **order request** entry with the cart summary (the existing offerings cart logic is the source of truth)
- [ ] Bookings: request form plus link to existing meetings where enabled
- [ ] CSV export; admin tools; abuse reporting on forms
- [ ] AI configures collections from the brief (for example "quote request" for a services business) from a fixed catalogue of collection templates

**Gate G5:** public form to inbox to notification proven live on staging with captures; tenant-isolation and PII-at-rest tests; spam test (scripted bursts) rejected; security review clean.

## Phase 6 — Hosting, domains, publish, rollback (about 7 days) · stream OPS

- [ ] Production renderer deployment on the chosen platform; wildcard sub-domains; CDN caching and purge on publish
- [ ] Custom domains: add, verify (TXT/CNAME), automated TLS, apex guidance, status machine, removal; failure and expiry handling
- [ ] Publish pipeline: immutable version, SEO regeneration, smoke checks, atomic pointer swap, one-click rollback
- [ ] Monitoring: uptime for renderer, error rates, cost dashboard per tenant, alerts; runbook SOPs
- [ ] Backups and restore drill for site tables; takedown drill
- [ ] Submit the sites domain to the Public Suffix List (so browsers isolate cookies between tenants' sub-domains) and verify it is accepted before GA
- [ ] Staging and prod deployment wiring (CD), env encryption, no secrets in the renderer

**Gate G6:** staged domain add, publish, rollback and takedown drills done and recorded; restore drill done; runbooks written; prod renderer healthy behind monitoring.

## Phase 7 — Hardening and design-partner beta (about 7 days plus 2 weeks beta)

- [ ] Whole-system security review (Opus): injection, XSS, CSRF on public forms, SSRF via image/URL inputs, takeover of dangling custom domains, tenant isolation, secrets
- [ ] Load and abuse tests run **on staging or CI**, never on the Mac (bounded: renderer throughput, form intake, generation queue under burst)
- [ ] Privacy: privacy-policy block, data processing terms for tenants, deletion flows, reviewed per O10
- [ ] Marketing-site updates (Solutions: "AI Website Builder"), pricing page rows, help articles
- [ ] Beta with O11 partners (5 to 10 real tenants): feedback loop, bug triage, usage and cost review, quality score on real briefs
- [ ] General availability behind plan gating, announce

**Gate G7 (GA):** beta exit criteria met: at least 80% of partners publish a site they keep, no sev-1 security or isolation bug open, cost per tenant within budget, support load acceptable, owner sign-off.

## Release 2 (planned after GA, same Definition of Done)
Static code export; Paystack checkout via subaccounts (after O9 verification, refund/dispute tooling, fee model); automations; blog/CMS; more blueprints
and blocks; template gallery; team roles; optional sandboxed advanced styling.

## Parallelism and ordering

```
P0 ─► P1 (BE) ──────────┐
  └► P2 (RENDER) ───────┼─► P3 (QA) ─► P6 (OPS) ─► P7
        P4 (FE) ────────┤
        P5 (BE2) ───────┘
```
At most 3 build sessions at once. Contract freeze (G0) unlocks P1, P2 and P4. P3 needs G1 and G2. P6 can start its platform decisions in P0 and
its pipeline after G2. Each stream session gets a full brief (worktree, branch, ledger, gate, rules above) and reports in about 15 lines.

## Decisions to confirm (Adebayo)

| # | Question | Recommendation |
|---|---|---|
| O1 | Sites domain (separate from luranai.com) | buy a short, neutral `.com`; check availability and brand fit before purchase |
| O2 | Renderer host | Vercel for Release 1 (already used, fastest), pending Phase 0 limit and cost check; keep it portable |
| O3 | Push `luran-sites` to a private GitHub repo (`innocent98/luran-sites`) | yes, today: the spike lives only on this Mac |
| O4 | GitHub Actions billing failure ("recent account payments have failed or spending limit needs increasing") | fix now; blocks all CI |
| O5 | Anthropic API key in server env for model comparison | yes; evaluate, then choose per task |
| O6 | Plan gating numbers; Free generates and previews one draft but cannot publish | Free preview-only, Lite 1 site, Professional 3, Growth 10; generous edit allowances |
| O7 | Launch blueprints | 4 built (retail, restaurant, salon/services, professional) plus education/training and real estate/agency, each gated on the rubric, not on count |
| O8 | Image sourcing | uploads, offerings photos and our illustration set at launch; a stock-photo provider only after its licence and API terms are read |
| O9 | Paystack checkout approach (Release 2) | subaccounts; confirm platform terms, dispute and refund responsibilities with Paystack first |
| O10 | Privacy and NDPA handling, tenant data-processing terms | get a lawyer's review of the generated privacy text and terms before GA |
| O11 | Design partners | choose 5 to 10 existing Luran tenants across the launch industries |

## Decisions recorded 2026-12-18 (Adebayo)

O2 Vercel for Release 1, pending the Phase 0 limits and cost check. O3 `luran-sites` pushed to a private repo (done: `innocent98/luran-sites`). O4 CI unblocked
by making the API repo temporarily public (**must be set back to private**; the private `luran-sites` repo has the same billing dependency). O5 yes, Anthropic key to be
added by Adebayo to local and server env (never pasted in chat). O6 as recommended. O7 six launch blueprints, rubric-gated. O8 uploads, offerings photos and our illustration
set at launch. O9 subaccounts, verify terms first. O10 and O11 are Adebayo's actions (lawyer review; pick 5 to 10 design-partner tenants). O1 open: Adebayo to choose and buy the domain.
Member logins stay out of scope (the AI says so and offers the nearest supported feature).

## Streams started 2026-12-18

| Stream | Phase | Where | Session |
|---|---|---|---|
| RENDER | P0 contract freeze, then P2 | `luran-sites` | site-renderer |
| BE | P0 benchmark/rubric, then P1 | backend worktree, branch `feature/site-builder-core` | site-generator |
| QA | P3 harness and resource measurement | `luran-sites` (`src/qa/**`) | site-edit-loop |

## Risks

| Risk | Mitigation |
|---|---|
| Generic-looking output | rubric-gated blueprints, real data binding, photos, benchmark set, vision critique, design partners |
| Free hosting abused for phishing | paid-plan and verified-e-mail gate, impersonation checks, report link, admin suspend, separate domain |
| Headless browser load on the VPS | dedicated worker, concurrency 1, measured in Phase 3, own VM if needed |
| Custom-domain and TLS complexity | platform with managed domains chosen in Phase 0; drills in Phase 6 |
| Model or pricing changes | per-task model config, evals re-runnable, cost metric and alert |
| Contract drift between repos | single source of truth, generated schema, parity tests, `schema_version` plus migrators |
| Scope creep toward "a backend for everything" | collections tiers and explicit out-of-scope list in the design |
| Spike code treated as production | spike PR closed; every module goes through the Definition of Done |
