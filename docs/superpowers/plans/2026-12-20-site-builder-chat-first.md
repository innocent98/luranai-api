# Site Builder chat-first rebuild: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> This is the **master plan**. Each stream (S0 to S8) is run by its own session, which expands its tasks into red/green steps before coding. The parts that must not drift between streams (section 2) are pinned here.

**Goal:** Replace the wizard and style-panel site builder with a chat-first, prompt-to-website builder where the AI writes the site (HTML, CSS, light JS), Luran supplies the real parts, and customers can enquire, order and pay.

**Architecture:** A site version is a validated **bundle** (pages of sections plus one css and one js file). The backend generates and edits bundles with patch ops, scans every write, and stores versions; the luran-sites renderer serves published bundles under a strict CSP with a pinned **parts runtime** (custom elements for form, products, WhatsApp, chat, checkout); the dashboard hosts the chat, preview and history. Hosting, publish, domains, forms, QA, abuse gates and plan gating are reused.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, arq, Postgres (backend); Next.js 16, React 19, zod 4, Playwright (luran-sites); Next.js 16, Tailwind 4, the dashboard `components/ui` kit (dashboard); OpenAI `gpt-6-luna` and Claude models through `app/site_builder/llm.py`.

**Spec:** `docs/superpowers/specs/2026-12-20-site-builder-chat-first-design.md` (approved 2026-12-20). Older design `2026-12-18-site-builder-design.md` still governs everything the new one does not replace (Definition of Done is its section 9).

## Global Constraints

- No AI attribution in any commit, PR, issue or comment: no `Co-Authored-By`, no "Generated with" footer, no session link or id.
- No branch named or prefixed `claude/`; use `feature/<slug>`, `fix/<slug>`, `docs/<slug>`.
- Locally run ONLY lint, format check, type-check (the exact commands CI runs, through the project's own toolchain) and the tests of the files you touched. NEVER run the full test suite, a shard, e2e, coverage or image scans on the Mac. CI is the authority; push once, fix once.
- Sessions open PRs and never merge. The lead merges CI-green, reviewed PRs into backend `develop`, dashboard `staging`, luran-sites `main`. Production promotion, env-file changes, draft #281 and repo visibility need Adebayo's explicit word.
- Never print or commit secrets (API keys, Paystack keys, tokens, `.env` contents).
- Paystack keys are never entered in chat and never sent to a model, a log, the renderer or the browser.
- At most 3 sessions at once. Opus review only for security-critical streams (S1 scan, S6 money path, S2 CSP and parts runtime).
- Every stream updates in the same PR: its SOP in `docs/sop/`, its items in `docs/checklist/master-checklist.md`, and (where it changes an API shape) the FE integration guide with **real captured responses**.
- Credit cost, model prices (USD per 1M tokens in/out): gpt-6-luna and Claude Haiku 5.5 0.10/0.50, Sonnet 5.5 2/10, Opus 5.5 4/20.
- The builder stays off in production (`SITE_BUILDER_ENABLED=false`); the validator rule that refuses the builder without `SITE_QA_GATE=enforce` outside dev/test is unchanged.

## Review Focus

Failure modes the spec implies but no stream's happy path exercises. Each has a pinned test in the owning task.

1. **Hostile bundle**: `<input type=password>`, `<script src=https://evil.test>`, `onerror=`/`onclick=` attributes, `<form action=https://evil.test>`, `javascript:` and `data:` URLs, `<meta http-equiv=refresh>`, SVG `<use href>` to other hosts, CSS `@import` and `url(https://evil.test/x)`, duplicate section ids, 5 MB of HTML. Expect: refused with a named rule, never stored. Tests in S1 T2, S2 T3.
2. **Truncated or invalid model output** (`finish_reason=length`, empty tool call, JSON that fails the schema, a patch that references a missing id). Expect: one repair turn, then a clean failed job with a plain message and **no credits charged**. Tests in S3 T4.
3. **Cart tampering**: browser-sent prices, quantity 0 or 10^9, an offering from another tenant, an unavailable or deleted offering, mixed currencies. Expect: server prices from the catalogue and refuses the rest. Tests in S6 T3.
4. **Paystack amount mismatch and replay**: verify returns an amount different from the server total, the same reference paid twice, a verify call that errors. Expect: order stays `pending` or becomes `mismatch`, "paid" is set once. Tests in S6 T4.
5. **Stale concurrent edit**: two tabs edit on the same base version. Expect: the second is refused with `409 site_changed` and retried once by the engine on the new head. Test in S3 T5.
6. **Tenant data containing HTML** (an offering named `<img src=x onerror=...>`, a review with a script tag). Expect: rendered as text by the parts runtime, never as markup. Test in S2 T4.

---

## 1. Streams, order and who runs what

| Wave | Streams (sessions) | Starts when |
|---|---|---|
| now | **S0** model comparison + `AnthropicClient` (running) | started 2026-12-20 |
| W1 | **S2** renderer + contract (luran-sites), **S1** safety scan + storage (backend) | design approved; S1 vendors the S2 contract once S2 T1 is merged |
| W2 | **S3** generation and edit engine, **S4** projects/threads/API contract, **S6a** payments backend | S1 merged; S0 report in; S3 and S4 pin the event contract below at their first task |
| W3 | **S5** chat builder UI, **S6b** checkout part + orders UI, **S7** QA and abuse adaptation | S4 contract PR merged (S5 builds against its fixtures) |
| W4 | **S8** removal, docs, live staging test | everything merged |

The lead owns the checklist, merges, the staging deploy steps (`deploy_renderer_staging.sh --attach-if-exists` after every staging deploy, run by Adebayo) and the live test.

## 2. Pinned interfaces (every stream builds to these)

### 2.1 Bundle v1 (owned by luran-sites as zod, exported as JSON Schema, vendored into the backend like the current spec contract: `app/site_builder/contract/`)

```
Bundle   = { version: 1,
             meta:   { title: str<=70, description: str<=200, lang: "en"|"fr"|... (BCP47, default "en"), themeColor?: "#rrggbb" },
             layout: { header: Section | null, footer: Section | null },      // shared on every page
             pages:  Page[1..12],                                             // first page path is "/"
             css: str<=150KB, js: str<=100KB,
             assets: Slot[] }                                                 // <=40
Page     = { path: "/" | "/<seg>[/<seg>]" (lowercase [a-z0-9-], <=60 chars), title: str<=70, description: str<=200, sections: Section[1..60] }
Section  = { id: /^[a-z][a-z0-9-]{1,40}$/ (unique across the whole bundle, layout included), html: str<=40KB }
Slot     = { slot: same pattern as a section id, alt: str<=160, source: {kind:"none"} | {kind:"upload"|"offering"|"generated", ref: str} }
total serialised size <= 600KB
```

Rendering contract: the renderer emits each section as `<section id="{id}" data-luran-section="{id}">{html}</section>` inside `<main>`, layout header and footer outside `<main>`, and `<img data-slot="{slot}">` is filled from `assets` (neutral pattern when `source.kind="none"`). Section `html` is inner markup: it never contains `<html>`, `<head>`, `<body>`, `<script>` or `<style>` (css and js are separate fields).

### 2.2 Patch ops (S3 produces, S1 applies and validates, S2 not involved)

```
Patch = { base_version: uuid, ops: Op[1..40] }
Op    = { op: "replace",     page: path = "/", id, html }
      | { op: "add_after",   page: path = "/", after_id: id | null, id, html }     // null = first
      | { op: "remove",      page: path = "/", id }
      | { op: "reorder",     page: path = "/", ids: id[] }                         // must be a permutation
      | { op: "add_page",    page: { path, title, description, sections } }
      | { op: "remove_page", path }                                                // "/" cannot be removed
      | { op: "set_layout",  header?: Section | null, footer?: Section | null }
      | { op: "css_append",  css } | { op: "css_replace", css } | { op: "js_replace", js }
      | { op: "set_meta",    meta: partial Meta } | { op: "set_slot", slot: Slot }
```
Applied atomically; any invalid op fails the whole patch; the result is validated as a Bundle and scanned.

### 2.3 Parts (custom elements the model may use; the renderer's parts runtime implements them)

| Element | Attributes (all optional unless marked) | Behaviour |
|---|---|---|
| `<luran-form>` | `name` (required, `[a-z0-9-]{1,40}`), `fields` (comma list from `name,email,phone,message,date,time,number,select:<a|b|c>`, default `name,phone,message`), `submit` (button text, <=40), `success` (<=160) | renders the form markup, posts to the existing `/_luran/forms/<key>`; refuses secret-like field names |
| `<luran-products>` | `layout` = `grid`\|`list`\|`carousel`, `category` (<=60), `limit` (1-48), `cta` = `whatsapp`\|`chat`\|`checkout`\|`none` | lists the tenant's offerings from `/_luran/data/products`, text via `textContent` only |
| `<luran-checkout>` | `label` (<=40) | cart drawer and Paystack payment (S6); renders nothing if the tenant has no valid payment settings |
| `<luran-whatsapp>` | `message` (<=300), `label` (<=40) | `wa.me` link with the tenant's linked number; optional cart summary; renders nothing if no number |
| `<luran-chat>` | `prompt` (<=300), `label` | opens the Luran widget with `Luran.open({prompt})` |
| `<luran-reviews>` | `limit` (1-12), `layout` | tenant reviews |
| `<luran-hours>` | none | opening hours and open-now |
| `<luran-map>` | `zoom` (1-20) | embedded map for the tenant address (Google Maps embed on the CSP allow-list) |

Unknown `luran-*` elements are refused by the scan.

### 2.4 Renderer public paths

`/_luran/site.<hash>.css`, `/_luran/site.<hash>.js`, `/_luran/parts.<hash>.js` (versioned runtime, pinned per published version, old files kept while any published version uses them), `/_luran/data/{products|reviews|hours}`, `/_luran/forms/<key>` (exists), `/_luran/checkout` and `/_luran/checkout/return` (S6).

### 2.5 Generation events (S3 emits, S4 streams over SSE, S5 renders)

```
{ type: "design_direction", palette: str[], fonts: str[], pages: str[], tone: str }
{ type: "message_delta",    text: str }                         // assistant reply text
{ type: "section_ready",    page: path, id: str }               // preview may refresh that section
{ type: "version_saved",    version_id: uuid, number: int }
{ type: "credits",          spent: int, remaining: int }
{ type: "error",            code: str, message: str }           // message is plain English for the customer
{ type: "done" }
```

### 2.6 Chat API (S4 publishes the OpenAPI + fixtures as its **first** PR; S5 builds against them)

`POST /projects {prompt}` -> `{site_id, thread_id, job_id}`; `GET /projects`; `GET /projects/{site_id}`; `GET /projects/{site_id}/threads`; `POST /projects/{site_id}/threads`; `GET /threads/{id}/messages`; `POST /threads/{id}/messages {text, selected?: {page, id}}` -> `{job_id}`; `GET /jobs/{id}/events` (SSE of 2.5); `POST /projects/{site_id}/versions/{version_id}/restore` -> new head; `GET /credits`. Existing publish, unpublish, domains and forms endpoints keep their shapes.

---

## 3. Stream S0: model comparison and `AnthropicClient` (running)

Session `model-compare`, branch `feature/anthropic-client`. Brief and cap (USD 6) already issued. Done when: PR open and CI green, `REPORT.md` and viewer in the notes folder, spend reported. **Decisions it feeds:** default generate and edit models, one-call vs parallel-section generation (seconds per site), credit amounts.

## 4. Stream S2: renderer serves bundles (luran-sites, branch `feature/bundle-renderer`)

**Files:** create `src/bundle/schema.ts`, `src/bundle/render.ts`, `src/bundle/assemble.ts`, `src/parts/*.ts` (one file per element), `src/parts/runtime.ts`, `src/app/_luran/**` route handlers, `scripts/gen-bundle-corpus.ts`, `fixtures/bundles/{valid,invalid}/*.json`; modify `src/api/security-headers.ts`, `src/proxy.ts`, `src/app/t/[host]/[[...path]]/page.tsx`, `src/app/p/[host]/[[...path]]/page.tsx`, `src/api/schema.ts`, `public/luran-widget.js`, `src/blocks/client/luran.ts`.

- [ ] **T1 Contract and corpus (first, small PR, merge before anything else).** `src/bundle/schema.ts` exports `BundleSchema` (zod strict objects, the 2.1 limits, id uniqueness across layout and pages, first page `/`, unique paths, total size) and `export type Bundle`. `scripts/gen-bundle-corpus.ts` writes `fixtures/bundles/valid/*.json` (4 sites: store, portfolio, law firm, restaurant) and `fixtures/bundles/invalid/*.json` with a `reason` field each, and `bundle-v1.schema.json` (JSON Schema export). Tests: `bundle/schema.test.ts` `valid corpus parses`, `invalid corpus is rejected with its reason`, `duplicate id across layout and page is rejected`, `601KB bundle is rejected`, `page path "/Admin" is rejected`.
- [ ] **T2 Assemble and serve.** `assembleDocument(bundle, pagePath, ctx): string` builds head (title, description, canonical, OG, Google Fonts link restricted to `fonts.googleapis.com`, `/_luran/site.<hash>.css`), body (layout header, `<main>` sections wrapped per 2.1, layout footer, the two script tags with `defer`), hashes css/js with sha256 (first 12 hex). Tenant route `/t/[host]/[[...path]]` loads the published bundle from the API (extend `src/api/schema.ts` and `client.ts` with `bundle` in the version payload; the backend adds it in S1 T5, use `src/api/mock-server.ts` meanwhile), 404 for unknown page. Tests: `assembleDocument wraps each section with id and data-luran-section`, `css and js are external same-origin files, never inline`, `unknown path returns 404 not the home page`.
- [ ] **T3 CSP and headers.** `tenantCsp()` in `src/api/security-headers.ts` returns exactly: `default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' https://res.cloudinary.com data:; connect-src 'self'; form-action 'self'; frame-src https://www.youtube-nocookie.com https://www.google.com/maps/; base-uri 'none'; object-src 'none'; frame-ancestors 'none'` (previews: `frame-ancestors` = dashboard origin, as today). Tests assert the header string, that no `'unsafe-inline'` appears in `script-src`, and a Playwright test that a hostile fixture (inline script, external script, `fetch("https://evil.test")`, form posting to evil.test, `@import`) is blocked by the browser (collect CSP violation events). Opus review.
- [ ] **T4 Parts runtime.** One bundled file per version, built at image build, `parts.<hash>.js`; `defineParts()` registers the elements of 2.3. All dynamic text goes through `textContent`/`setAttribute`, never `innerHTML`. Data comes from `/_luran/data/*` route handlers that proxy the API public endpoints with the host-derived tenant. Tests per element (happy path, missing data renders nothing, attribute limits clamped); `products renders an offering named "<img src=x onerror=alert(1)>" as text`; `unknown luran-* element is inert`.
- [ ] **T5 Versioned runtime pinning.** The published version records `parts_hash`; the renderer serves `/_luran/parts.<hash>.js` for every hash still referenced (kept in the image under `public/parts/`), 404 otherwise. Test: `an old published version keeps loading its pinned runtime after a new runtime ships`.
- [ ] **T6 Preview and selection bridge.** Extend `src/app/preview-bridge.tsx` so that in preview mode a click on an element inside `[data-luran-section]` posts `{type:"luran:select", page, id, rect}` to the dashboard origin only, and the dashboard can post `{type:"luran:refresh", id}` to swap one section; no bridge code on published pages. Tests with a fake parent origin.
- [ ] **T7 Widget `Luran.open({prompt})`** in `public/luran-widget.js` and `src/blocks/client/luran.ts` with test that the prompt prefills the first visitor message once.
- [ ] **T8 Docs and evidence:** `docs/sop/bundle-renderer.md`, `docs/public-api.md` bundle section, checklist ticks, captured screenshots of the 4 corpus sites at 360 and 1280.

## 5. Stream S1: safety scan, storage, patch application (backend, branch `feature/bundle-storage-scan`)

**Files:** create `app/site_builder/bundle/{__init__,model,scan,patch,css_rules}.py`, `alembic/versions/sb26_site_bundles.py`, `tests/site_builder/test_bundle_scan.py`, `test_bundle_patch.py`, `test_bundle_storage.py`, `tests/site_builder/fixtures/hostile_bundles/*.json`; modify `app/site_builder/contract/` (vendor `bundle-v1.schema.json` + corpus, update `SOURCE.json`), the site version model, `public.py`, `service.py` (publish pins `parts_hash`).

- [ ] **T1 Pydantic model and parity.** `Bundle` (and `Page`, `Section`, `Slot`, `Patch`, `Op` union) in `bundle/model.py`; `test_bundle_contract_parity.py` loads the vendored corpus from S2 T1 and asserts every valid file parses and every invalid file fails, matching the existing `test_contract_parity.py` pattern. Start with hand-written fixtures from 2.1 until S2 T1 merges, then vendor.
- [ ] **T2 Static scan.** `scan_bundle(bundle) -> list[Finding]`, `Finding(rule: str, page: str, section_id: str|None, message: str)`; use `html5lib`/`lxml` HTML parser plus a CSS tokenizer (`tinycss2`). Rules (each its own test with a hostile fixture and a clean twin that must pass): `password-input`, `card-input` (type or name/autocomplete `cc-*`), `secret-field-name` (password, pin, cvv, card, otp, bvn, ssn), `inline-script`, `external-script`, `event-handler-attr` (`on*`), `external-iframe`, `form-action-external`, `meta-refresh`, `javascript-url`, `data-url` (except `data:image/*` in `img src` and CSS `url()` under 20KB), `svg-use-external`, `unknown-luran-element`, `css-import`, `css-url-external` (only same-origin, `res.cloudinary.com`, fonts hosts), `js-forbidden` (`eval`, `new Function`, `document.cookie`, `document.write`, `WebSocket`, `XMLHttpRequest`, `fetch(` or `import(` to anything not a relative `/_luran/` path, `localStorage`/`sessionStorage` keys other than `luran-cart`), `crypto-miner` (known signature list), `size-limit`, `nesting-depth` (> 40). Test `every hostile fixture is refused with exactly its rule`, `the 4 clean corpus sites pass with no findings`.
- [ ] **T3 Patch application.** `apply_patch(bundle: Bundle, patch: Patch) -> Bundle` per 2.2, pure and atomic; raises `PatchError(code, message)` with codes `missing_section`, `duplicate_id`, `bad_reorder`, `last_page`, `too_many_ops`. Tests for each op, each error, `ops are atomic: a failing last op leaves the input unchanged`, `result is re-validated and re-scanned`.
- [ ] **T4 Storage and versions.** Migration `sb26_site_bundles` (single head; upgrade and downgrade round trip on a scratch DB): `site_versions.bundle jsonb null`, `site_versions.parts_hash text null`, `site_versions.base_version_id uuid null`, `site_versions.message_id uuid null` (filled by S4); `spec` stays nullable until S8. `save_version(site, bundle, author, base_version_id, note)` refuses a stale `base_version_id` with `SiteChanged` (maps to `409 site_changed`), runs `scan_bundle`, stores, and moves the draft head. `restore_version(site, version_id)` creates a new head copying that bundle.
- [ ] **T5 Public read and publish.** Extend the public version payload with `bundle` and `parts_hash`; publish copies the bundle and pins `parts_hash` from settings `SITE_PARTS_HASH` (set by the renderer image; refuse to publish if empty outside dev/test). Test `published version keeps its pinned hash after the setting changes`.
- [ ] **T6 Docs:** `docs/sop/site-bundles.md`, checklist, FE guide stub for `409 site_changed`. Opus review (scan rules and patch atomicity).

## 6. Stream S3: generation and edit engine (backend, `feature/bundle-engine`)

**Files:** create `app/site_builder/engine/{__init__,brief,direction,build,edit,repair,grounding,credits,events,prompts}.py` and `app/site_builder/engine/prompts/design_guide.md`; modify `llm.py` (streaming call), `jobs.py`, `usage.py`, `ledger.py`, `config.py`; tests `tests/site_builder/test_engine_*.py` with the existing `tests/fake_llm.py`.

- [ ] **T1 Brief assembly.** `build_brief(session, site, prompt, thread) -> Brief` (dataclass: `prompt`, `business: dict` from tenant profile, `offerings`, `reviews`, `faqs`, `hours`, `whatsapp_number`, `photos`, `project_brief: str`). Test: a tenant with no data yields a Brief with empty lists and works from the prompt alone.
- [ ] **T2 Design direction.** `plan_direction(brief) -> Direction` (palette, fonts from a Google Fonts allow-list, tone, page list); emits `design_direction`. Test with fake LLM; fonts outside the allow-list are replaced.
- [ ] **T3 Build.** `build_bundle(brief, direction, emit) -> Bundle`: strategy chosen from the S0 report (one streamed call, or sections in parallel from the same direction, with a final assembly pass); system prompt = `design_guide.md` (typography scale, spacing, responsive rules, accessibility, the parts table of 2.3, "never invent contact details, prices, testimonials, team or statistics", images only as `<img data-slot>`); emits `section_ready` as sections validate. Tests: fake LLM returns the 4 corpus bundles and all pass scan; a bundle using an unknown part triggers the repair path.
- [ ] **T4 Output failures and repair.** `repair_once(...)`: invalid schema, scan findings, `finish_reason=length`, empty output, grounding findings go back to the model once with the findings; a second failure raises `GenerationFailed(code, customer_message)`. Test `failed generation charges no customer credits and records the provider cost as a failed job`. Review Focus 2.
- [ ] **T5 Edit.** `edit_bundle(brief, bundle, message, selected, base_version_id, emit) -> Patch`: sends brief + outline + the selected section(s) and neighbours (full bundle when under 25k tokens, prompt-cached for Claude), returns a `Patch`; applies through S1 `apply_patch` and `save_version`; on `SiteChanged` re-reads the head and retries once. Tests: `replace op changes only the selected section`, `stale base version is retried once then fails with site_changed`, `"go back" intent restores a prior version instead of generating`.
- [ ] **T6 Grounding.** `find_ungrounded_claims(bundle, brief) -> list[Claim]` extracts phone numbers, emails, prices (currency symbols and amounts), street addresses, years/percent statistics from section text and flags any not present in brief or the user's messages (port of the existing grounding gate). Test with the hostile-brief set in `tests/site_builder/fixtures`.
- [ ] **T7 Project brief memory.** `update_project_brief(thread, project_brief, new_messages, summary_call) -> str`, capped at 1,500 tokens; called after each successful job; test that old messages are not replayed and the prompt size stays flat after 50 messages.
- [ ] **T8 Credits.** `reserve_credits(tenant, estimate) / settle(job, actual_usd) / release(job)` on the existing usage ledger: credit = `ceil(actual_usd / SITE_CREDIT_USD)`, `SITE_CREDIT_USD` in config (default `0.01`, set after S0), repairs and QA included, reservation at job start, hard stop with `credits_exhausted` (HTTP 402 with plan upgrade fields as today). Tests: reservation released on failure, exhausted mid-run stops the next call, settle equals the sum of call costs.
- [ ] **T9 Streaming.** `emit` writes events (2.5) to Redis stream `site-job:<id>` with 24 h expiry; `llm.py` gains `stream(...)` for OpenAI and Anthropic. Test event ordering for one job.
- [ ] **T10 Docs:** SOP `site-bundle-engine.md`, config table, S0 numbers into the checklist.

## 7. Stream S4: projects, threads, messages, history, uploads, images (backend, `feature/site-chat-api`)

- [ ] **T1 Contract first (own small PR):** `docs/fe-integration-guide-site-chat.md` skeleton and `tests/site_builder/fixtures/chat_api/*.json` + OpenAPI snippet for 2.6, with fake-but-clearly-placeholder bodies marked "contract draft", so S5 can build. Real captures replace them before S8.
- [ ] **T2 Tables and migration `sb27_site_chat`:** `site_threads(id, site_id, tenant_id, title, created_at)`, `site_messages(id, thread_id, tenant_id, role, text, selected jsonb, version_id null, job_id null, created_at)`, `site_briefs(site_id pk, text, updated_at)`; tenant-scoped helpers; round trip test.
- [ ] **T3 Endpoints** of 2.6 using the existing tenant dependency and site entitlement checks (`max_sites` cap counts projects), job creation through `jobs.py`, SSE endpoint reading `site-job:<id>`; cross-tenant access tests for every endpoint (404, never 403).
- [ ] **T4 Restore** endpoint creating a new head via S1 `restore_version`; test linear history.
- [ ] **T5 Uploads and slots:** reuse the Cloudinary upload service; `PUT /projects/{id}/slots/{slot}` sets `{kind: upload|offering, ref}`; filling runs through `set_slot`. Size and type limits, alt text required.
- [ ] **T6 AI images:** `POST /projects/{id}/slots/{slot}/generate {prompt}`; provider behind a small `ImageClient` protocol with an OpenAI implementation first; per-plan monthly cap `max_site_ai_images_per_month` in entitlements and credits cost; stored through Cloudinary; test cap, cost and failure refund. Provider and cap confirmed by Adebayo before enabling outside tests.
- [ ] **T7 Credits endpoint** `GET /credits -> {allowance, spent, remaining, resets_at}`.
- [ ] **T8 Docs:** SOP, FE guide with real captures from a staging run.

## 8. Stream S5: chat builder UI (dashboard, branch `feature/chat-builder-ui`, targets `staging`)

**Files:** create `app/components/sites/chat/{ProjectSidebar,ChatPanel,Composer,MessageList,PreviewFrame,VersionList,CreditsMeter,EmptyPrompt}.tsx`, `app/lib/site-chat.ts` (client, SSE, types), tests beside each; replace the pages under `app/(en)/(dashboard)/dashboard/websites/`; modify the dashboard nav label tests. Delete (in S8, not here) `SiteWizard.tsx`, `editor/SiteEditor.tsx`.

- [ ] **T1 Client and types** for 2.5/2.6 using S4's fixtures; `useJobEvents(jobId)` hook with reconnect; tests with a fake EventSource.
- [ ] **T2 Layout and sidebar:** projects list (with plan usage "2 of 3"), threads, New website; route `websites/` (empty-state prompt box + example prompts) and `websites/[siteId]` (chat + preview). Uses `components/ui` kit, tokens from `globals.css`, light and dark; no copied v0 styling. Tests for empty, loading, error, limit-reached states.
- [ ] **T3 Chat panel and composer:** messages with streaming deltas, send on Enter, selected-section chip, version markers inline ("Version 4, restore"), credits meter, `402 credits_exhausted` and `409 site_changed` handling with plain copy.
- [ ] **T4 Preview frame:** iframe to the signed preview URL from the existing API; handles `luran:select` and posts `luran:refresh`; device width toggle (phone, tablet, desktop) as the only preview control; Publish button using the existing publish panel logic and QA verdict display.
- [ ] **T5 Version list and restore;** domains and forms inbox pages stay as they are, linked from the project header.
- [ ] **T6 Accessibility and responsive pass:** keyboard, focus, screen-reader labels, 360 px layout (chat and preview as tabs); real screenshots on staging; docs and `docs/sop` in the dashboard repo.

## 9. Stream S6: commerce

**S6a backend (`feature/site-payments-backend`)**

- [ ] **T1 Payment settings:** table `site_payment_settings(tenant_id pk, provider, public_key, secret_key EncryptedString, mode test|live, verified_at, created_at)` (+ migration `sb28_site_commerce`); `PUT/GET/DELETE /site-payments` validate the pair against Paystack (a read-only call), refuse mismatched modes, never return the secret (only last 4). Test that the secret never appears in any response or log line (caplog).
- [ ] **T2 Orders:** tables `site_orders(id, tenant_id, site_id, reference unique, status pending|paid|failed|expired|mismatch, currency, amount_minor, buyer jsonb EncryptedJSON, items jsonb, created_at, paid_at)`; `GET /site-orders`, CSV export, status filter; owner notification reusing the forms notification path.
- [ ] **T3 Checkout creation** `POST /public/sites/{host}/checkout {items:[{offering_id, qty}], buyer:{name,phone,email,address,note}}`: prices from the catalogue only; refuses qty < 1 or > 50, unknown or other-tenant offerings, unavailable offerings, mixed currencies, empty cart; creates the order and initialises the Paystack transaction with the tenant secret key; returns `{authorization_url, reference}`. Rate limited per IP and site. Review Focus 3 tests.
- [ ] **T4 Verification:** `verify_order(reference)` calls Paystack verify with the tenant secret, marks `paid` only if status is success AND amount and currency equal the stored total, idempotent (second call is a no-op), `mismatch` otherwise; endpoint `GET /public/sites/{host}/checkout/return?reference=` and an arq poller (every 2 min for 24 h) for pending orders; optional webhook endpoint verifying `x-paystack-signature` with the tenant secret. Review Focus 4 tests.
- [ ] **T5 Docs and Opus review (money path)**, Paystack test-mode capture of a full payment.

**S6b checkout part and UI (after S2 and S6a)**

- [ ] **T6 `<luran-checkout>`** in the parts runtime (cart in `localStorage["luran-cart"]`, drawer, buyer form, redirect to Paystack, return page `/_luran/checkout/return` showing the order state and polling until paid or expired); `luran-products` `cta=checkout` adds to cart; `luran-whatsapp` with cart summary.
- [ ] **T7 Dashboard:** Settings > Payments (keys entry with test/live badge, "check connection", webhook URL helper) and an Orders view beside the forms inbox with CSV; "order on chat" opens the widget with the cart as the first message (the existing quote and lead capture alerts the owner; no orders-table write).

## 10. Stream S7: QA and abuse adaptation (`feature/bundle-qa`)

- [ ] **T1** QA worker (luran-sites `src/qa`) renders published and draft bundles at 360/768/1280 and keeps its deterministic checks (overflow, contrast, broken links, console errors, resource limits); drops spec-specific checks; adds `unfilled-image-slot` (warning) and `csp-violation` (error). Tests with the 4 corpus sites and 2 seeded defects.
- [ ] **T2** Backend: QA client unchanged in shape; gate logic maps new finding codes; abuse gates scan rendered text for bank and wallet lookalikes (reuse the brand corpus); tests.
- [ ] **T3** Runbook update `docs/runbook/qa-service.md`; the gate stays off on staging until the QA VM exists (Adebayo's item).

## 11. Stream S8: removal, close-out and live test (lead-assigned session)

- [ ] **T1** Delete `SiteSpec` code, linter, blueprints, 16 section renderers, spec edit ops, wizard and style panel, their tests and fixtures; drop `site_versions.spec` (migration, round trip); remove the staging test site; confirm nothing imports the removed modules.
- [ ] **T2** FE integration guide from real staging captures; SOPs; checklist; handoff.
- [ ] **T3 Live staging test (with Adebayo's staging login):** four prompts produce four different sites; three edit kinds (look, new section, new behaviour); a Paystack **test-mode** payment appears in Orders; close and reopen a project restores chat, site and versions; restore an older version; a hostile prompt ("add a bank login form") is refused with a plain message.

## 12. Self-review (spec coverage)

| Spec requirement | Task |
|---|---|
| 5.1 projects, threads, history, pointing, credits meter | S4 T2-T7, S5 T2-T5, S2 T6 |
| 5.2 bundle contract | S2 T1, S1 T1 |
| 5.3 parts | S2 T4, S6 T6, S2 T7 |
| 5.4 pipeline (brief, direction, build, checks, edits, memory, images) | S3 T1-T7, S4 T5-T6 |
| 5.5 safety (CSP, scan, isolation, QA, abuse) | S2 T3, S1 T2, S7 |
| 5.6 commerce | S6 |
| 5.7 credits | S3 T8, S4 T7, S5 T3 |
| 5.8 removal | S8 T1 |
| 6.1 calls (linear history, pinned runtime, verify-on-return, omit unknown facts) | S1 T4, S2 T5, S6 T4, S3 T3 |
| Success criteria | S8 T3 |
