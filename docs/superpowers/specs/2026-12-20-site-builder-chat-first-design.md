# Luran Site Builder, chat-first rebuild: design (2026-12-20)

Status: **DRAFT, awaiting Adebayo's approval.** Nothing is built until this is approved and the build plan
(written next, `docs/superpowers/plans/2026-12-20-site-builder-chat-first.md`) is agreed.
Supersedes the product shape of `2026-12-18-site-builder-design.md` (decisions D1, D6, D12 and the "no free-form
code" principle). Everything in that document that is not named below stays: hosting, publish, domains, forms and
inbox, plan gating, the QA service, abuse tooling, the Definition of Done (section 9 there).

## 1. Intent and why

**What he wants (Adebayo, 2026-12-20, after using the staging build):** a chat-first, prompt-to-website builder in
the style of Claude, v0, Cursor and ChatGPT. One chat window. The customer writes what their business is
("I run a fashion business in Lagos, I need a store site", "I am a software developer, build my portfolio"), the AI
builds the whole site, and they refine it by chatting. Any kind of business. No wizard, no template feel, no
technical style panel.

**Why:** a startup can already prompt Claude, GPT or v0 for a decent site. A form-filling wizard that produces a
rearrangement of 16 fixed sections cannot compete with that. What Luran adds that those tools cannot: the site is
hosted and live in one click, is already wired to the customer's own data (offerings, reviews, hours), takes
enquiries and orders into the inbox they already use, answers visitors with the Luran chat widget, and takes
payments through their own Paystack account.

**What is wrong with staging today:** Websites > New website is a wizard (business name, address, offers), then an
editor with a "Look and font" panel (4 style families, fonts, colours, corners, spacing, buttons). Output is always
an order-on-WhatsApp store drawn from 16 fixed section types.

## 2. Goals, non-goals, anti-goals

**Goals**
1. One prompt box produces a complete, good-looking, mobile-ready, multi-page site in about a minute and a half
   (first visible content within about 10 s).
2. Chat can change anything: look, layout, copy, add or remove sections and pages, add behaviour ("a price
   calculator", "animate the hero on scroll"). The ceiling is what static HTML, CSS and light JavaScript can do.
3. Real functions come from Luran-supplied parts the customer asks for in plain words: enquiry forms, product list
   from their catalogue, WhatsApp contact, order on chat or WhatsApp, real checkout with Paystack, the Luran chat
   widget.
4. Projects with history: each website is a project; closing the page loses nothing; new chat threads can continue
   the same project; every AI change is a saved version that can be restored.
5. Images: upload, use the business's own photos, or generate with AI, all capped by credits.
6. Premium feel, built with Luran's own dashboard design system (not a copy of v0's dark look).
7. Cost is metered and bounded per tenant: plans give monthly credits, measured from real model cost.

**Non-goals (not in this release)**
- Member logins on generated sites; custom server code or per-tenant databases; multi-vendor marketplaces.
- Export or self-hosting of the rendered site (decided 2026-12-18: hosting is bundled; owner content export stays).
- A code editor for customers, a template gallery, a model picker.
- A full app builder (React/Next project with an npm build per edit).

**Anti-goals (a failure even if it technically works)**
- Any screen that asks the customer for styling decisions before or after the first build.
- Two sites that look the same because they came from the same pieces.
- A site that invents facts: phone numbers, prices, addresses, "10 years of experience" the customer never gave.
- Customer sites that can harm visitors (phishing, credential or card capture, malicious scripts) or each other.
- Cost per site that nobody can state.

## 3. Constraints

- Reuse what works; do not rewrite it: hosting and host routing, signed previews, publish and republish, custom
  domains backend, forms intake and inbox, plan gating and entitlements, QA service, abuse gates, usage ledger.
- The builder is **off in production** (`SITE_BUILDER_ENABLED=false`) and the only staging site is the wave 2 test
  site, so nothing needs migrating; the old spec path can be removed, not kept in parallel.
- Hard rules of the repo: Definition of Done (old design section 9), no AI attribution, no `claude/` branches, fast
  local checks only, CI authoritative.
- Paid model runs are bounded; the model comparison (2026-12-20) is capped at USD 6.
- The customer's chat text goes to a third-party model: **secrets (Paystack keys) are never entered in chat**.

## 4. Approaches considered

| | Approach | Verdict |
|---|---|---|
| A | **Bigger fixed library:** 50+ section types, AI picks the theme invisibly, no styling panel. Safe and cheap. | Rejected. It is still arranging fixed pieces: sites converge, and "add a price calculator" or "animate the hero" cannot be done unless we build it first. This is the template feel he rejected. |
| B | **AI writes the whole site as raw files**, including forms, payments and the widget wiring. | Rejected. Maximum freedom, but the model hand-wires money and data endpoints: unreliable and the worst security surface. |
| C | **AI writes HTML, CSS and light JavaScript; Luran supplies the real parts as custom elements** (`<luran-form>`, `<luran-products>`, `<luran-checkout>`, `<luran-whatsapp>`, `<luran-chat>`). Output is stored as a validated bundle, scanned, and served static from the existing renderer under a strict CSP. | **Chosen (Adebayo accepted, 2026-12-20).** Freedom for look and behaviour; the only code that touches data, money or keys is ours and tested once. |
| D | **AI writes a React/Next app, built in a sandbox per edit** (v0, Lovable style). | Deferred. Needs a build service, is slower and dearer per edit, and adds npm supply-chain risk. Static HTML plus JS covers most business sites. Revisit if design partners hit the ceiling. |

## 5. The design

### 5.1 Experience

```
 Sidebar                       Chat                               Live preview
 + New website                 You: I run a fashion brand in      (the real site, in an iframe;
 Search                        Lagos, build me a store...          click any part, then say
 Projects (2 of 3)             AI:  Built 5 pages. I assumed       "change this")
   Lagos Threads  live         ... tell me if wrong.
   My portfolio   draft        You: darker, add a lookbook                            [Publish]
 Credits left: 82%
```

- **First screen is only a prompt box** (plus a few example prompts). No wizard. If the prompt is thin, the AI builds
  with sensible assumptions and states them in its reply (my call: building immediately, as v0 does, beats
  asking questions first).
- **Projects:** one project is one website. A plan allows N projects (existing plan caps stay; proposals Lite 1,
  Professional 3, Growth 10). Sidebar lists projects and their threads.
- **Chat threads:** a project can have many threads. Messages and versions are stored server-side; opening a
  project restores the thread and the current site.
- **Pointing:** clicking an element in the preview selects its section; the next message carries that section as
  context. There is no styling panel.
- **History:** every AI change creates a version tied to the message that caused it; "go back" is a chat command and a
  one-click list. Publish makes an immutable published version, as today.
- **Credits** are shown at the top; at the limit the customer sees an upgrade or top-up prompt, never a silent failure.
- **UI follows Luran's dashboard design system** (Tailwind 4, `app/components/ui` Button/Card/Modal/Select, indigo
  primary, Inter, light and dark theme), using v0 only for the interaction pattern. Dashboard sidebar entry stays
  "Websites".

### 5.2 Site bundle (the contract)

A site version is a **bundle**, validated on every write:

```
bundle = { pages: [{ path, title, description, sections: [{ id, html }] }],   // stable kebab-case section ids
           css: string, js: string,                                           // one stylesheet, one script
           assets: [{ slot, source, ... }] }                                  // image slots and what fills them
```

- Sections are the unit of editing: a chat edit returns **patch ops** (`replace`, `add_after`, `remove`, `reorder`,
  `css_append`, `js_replace`) applied atomically, then re-validated. Costs stay low on large sites.
- `js` is served as a same-origin file, never inline.
- Size caps (indicative, builder sets final): 600 KB total, 12 pages, 60 sections per page.
- Stored in `site_versions` (immutable; a new column or table for the bundle replaces the spec). The old `SiteSpec`,
  linter and block renderer are removed once the new path is live (section 8, last stream).

### 5.3 Luran parts (what the AI may use, and nothing else for real functions)

| Part | What it does | Data and keys |
|---|---|---|
| `<luran-form name fields>` | enquiry, booking request, quote request; submits to the existing forms intake | field types limited to text, email, phone, number, date, select, message; field names that look like secrets (password, pin, cvv, card, otp, bvn, ssn) are refused |
| `<luran-products source="catalogue">` | grid, list or carousel of the tenant's offerings with live price and availability | reads tenant data through a renderer proxy; no keys in the page |
| `<luran-checkout>` | cart and Paystack payment | see 5.6 |
| `<luran-whatsapp message>` | opens WhatsApp to the business number with a prefilled message, optionally with the cart | number comes from tenant settings, never from the AI |
| `<luran-chat prompt>` | opens the Luran chat widget, optionally with a first message (needs `Luran.open({prompt})` in the widget repo) | tenant public key injected at publish |
| `<luran-reviews>`, `<luran-hours>`, `<luran-map>` | live data blocks (review list, open now, location) | tenant data |

The system prompt tells the model these are the only ways to do forms, payments, data and chat, and gives it each
part's attributes. The parts runtime is one small script (`/_luran/parts.js`) maintained in luran-sites and tested once
for every site. New parts are added over time without touching existing sites.

### 5.4 Generation and editing pipeline

1. **Brief assembly:** the user's prompt plus any Luran data (offerings, reviews, FAQs, hours, photos, brand colours,
   WhatsApp number). Missing data is fine (a developer portfolio works from the prompt alone).
2. **Design direction step (small and fast):** palette, fonts (Google Fonts), tone, page and section list. Streamed to
   the chat so the customer sees progress immediately.
3. **Build:** the model writes the bundle. Method (one streamed call, or sections in parallel from the shared design
   direction) is chosen from the model comparison, because **time to finish is a real risk**: about 30k output
   tokens is several minutes on a large model if written in one stream. Target: first content visible in about 10 s,
   whole site p50 about 90 s, sections appearing in the preview as they finish.
4. **Checks before the customer sees it:** the safety scan (5.5), claim grounding (no phone, email, price, address
   or statistic that is not in the brief or the prompt), then at most one repair turn.
5. **Draft version saved**, preview refreshed. Edits follow the same path with patch ops, selected-section context,
   prompt caching of the unchanged bundle, one repair turn.
6. **Project brief (memory):** a short, AI-maintained summary of the business, decisions and preferences ("brand is
   deep green, tone is warm") stored per project. Each call sends: brief + current site (or outline plus the relevant
   sections when large) + the last few messages. The full transcript is never replayed, so the context window is not
   a limit and cost stays flat as a project ages.
7. **Models:** configured per task, chosen from the comparison (cost per site, cost per edit, seconds, failures,
   design quality). `AnthropicClient` is implemented as part of that work. Prompt caching is on for Claude.
8. **Images:** the AI places `<img data-slot="hero" alt="...">`. Slots are filled from, in order, the customer's
   uploads, the tenant's offering photos, and AI-generated images (credits). An unfilled slot renders a neutral
   pattern, never an empty box, and publish warns about unfilled slots. The image model and its cost are chosen in the
   build (cheap model, small sizes, per-plan cap).

### 5.5 Safety (replaces "no free-form code" with isolation and checks)

| Layer | Control |
|---|---|
| Origin isolation | each site on its own host under the separate sites domain; custom domains are their own origins; ask the owner to submit the sites domain to the Public Suffix List; no meaningful cookies on tenant hosts |
| CSP (real enforcement) | `default-src 'none'`; `script-src 'self'` (tenant js and parts runtime are same-origin files, no inline script); `style-src 'self' 'unsafe-inline'` plus Google Fonts; `img-src 'self' https://res.cloudinary.com data:`; `font-src` Google Fonts; `connect-src 'self'` (so tenant code can only call Luran's own `/_luran/*` endpoints on its own host); `form-action 'self'`; `base-uri 'none'`; `object-src 'none'`; `frame-src` only YouTube-nocookie and Google Maps; `frame-ancestors 'none'` (dashboard origin for previews) |
| Static scan on every write | rejects password and card inputs, secret-like field names, `<script src>` to other hosts, `<iframe>` outside the allow-list, `<form action>` to other hosts, `<meta refresh>`, `javascript:` and `data:` URLs, `eval`, `new Function`, `document.cookie`, `document.write`, WebSocket or `fetch` to other hosts, `localStorage` reads of other keys, crypto-miner signatures; refused output goes back to the model for one repair, then fails the job with a clear message |
| Endpoints tenant JS can reach | only `/_luran/*` on its own host: rate-limited, tenant-scoped, validated; the parts runtime is the only intended caller |
| Phishing and impersonation | existing abuse gates stay (verified email, paid plan to publish, brand-impersonation and blocked-category checks, public report link, one-click suspend with takedown page), extended to scan rendered text for bank and wallet lookalikes |
| Prompt injection | brief fields and customer text are data; the model can only produce a bundle; scan plus CSP bound what a hijacked output can do |
| QA | the existing render QA (headless Chromium, 360/768/1280 px: overflow, contrast, broken links, console errors, resource limits) runs on the rendered bundle and blocks publish at error level; spec-specific checks are replaced by bundle checks |
| Audit | every AI and human edit stored with author, patch ops and diff, as now |

### 5.6 Commerce

- **Enquiry, WhatsApp and chat ordering** are parts (5.3), chosen by the AI from the customer's words ("users should
  reach me on WhatsApp", "they can order on chat").
- **Paystack checkout (decided 2026-12-20): the tenant's own Paystack keys.** Money goes straight to the tenant's
  Paystack account; disputes and chargebacks are theirs; Luran never holds funds.
  - Keys are entered in **Settings > Payments**, never in chat; stored with `EncryptedString`; validated against Paystack
    when saved (test-mode key shown as test mode); decrypted only server-side for the two calls below; never sent to the
    renderer, a model or a log.
  - `<luran-checkout>` keeps the cart in the browser, posts it to `/_luran/checkout`; the API prices the cart **from
    the catalogue, not from the browser**, creates an order, initialises the Paystack transaction with the tenant's secret key and
    returns the Paystack page; the Paystack webhook (signature checked with the same secret) marks the order paid and
    notifies the owner; failures and refunds are visible to the owner.
  - Orders appear in an orders view next to the forms inbox, with CSV export.
  - Requires a security review (Opus) and a money-path test suite; Paystack test mode is the proof, no live money in
    tests.
- Not in this release: subscriptions, discount codes, inventory sync beyond the existing offering availability,
  multi-currency carts.

### 5.7 Credits and plans

- Existing gating stays: Lite and above publish; Free may generate and preview one draft (to be confirmed with the
  numbers below).
- Plans carry a **monthly credit allowance**. A credit is a fixed amount of measured model cost (tokens times price from
  `SITE_BUILDER_PRICING_JSON`, including repairs and QA), recorded per action in the existing usage ledger, so a
  full site build, a small edit and an AI image each cost their real, different amounts.
- Hard stop at zero with an upgrade or top-up prompt; per-tenant and global in-flight limits stay.
- **The credit amounts are set after the model comparison**, from measured cost per site and per edit. Reference
  prices (USD per million tokens in/out): gpt-6-luna and Claude Haiku 5.5 0.10/0.50, Sonnet 5.5 2/10, Opus 5.5 4/20;
  a full site is roughly 30k output tokens (about USD 0.02 to 0.65 by model). Plan numbers go to Adebayo as one table.

### 5.8 What is reused, changed and removed

| Area | Fate |
|---|---|
| Hosting, host routing, signed previews, publish and republish, immutable versions | reused; renderer serves bundles instead of spec pages |
| Custom domains backend, TLS ask endpoint, retirement hold | reused unchanged (dashboard UI for domains stays queued) |
| Forms intake, collections, inbox, CSV, spam controls | reused; `<luran-form>` posts to it |
| Plan gating, entitlements, usage ledger, kill switch | reused; credit metering added |
| QA service and gate | reused; checks adapted to bundles |
| Abuse gates and takedown | reused; extended (5.5) |
| `SiteSpec`, linter, blueprints, style families, 16 section renderers, spec edit ops | **removed** after the new path is live |
| Dashboard wizard and "Look and font" editor | **removed**, replaced by the chat builder |

## 6. What is left to the builder (my calls, mark any you dislike)

- Bundle size caps, page and section limits; exact CSP source lists; the scan's rule list and parser.
- One-call versus parallel-section generation; streaming transport (existing SSE/WebSocket or polling).
- Whether the scan lives in the API only or is mirrored in the renderer as defence in depth (default: API enforces on
  write, CSP enforces at serve time).
- Image model and size, upload limits, alt-text handling.
- Data model for projects, threads, messages, briefs and credits (indicative: `site_threads`, `site_messages`,
  `site_briefs`, bundle storage on `site_versions`, orders and payment settings tables for commerce).
- Pricing numbers of the credit allowance (after the comparison).

### 6.1 Calls settled after the builder check (lead's calls, 2026-12-20; mark any you dislike)

| Question | Call |
|---|---|
| Is a project a new record? | No. **A project is the existing `sites` row**: same slug, host, domains, publish links and the existing site-count plan cap. Threads, messages and briefs hang off it. No re-keying. |
| Two threads or two tabs editing at once | History is **one linear chain per project**. Every edit carries the base version it was made on; a stale edit is refused with "the site changed, try again" and the AI retries once on the new head. One in-flight edit per project (on top of the existing per-tenant limits). **Restore creates a new head version** (history is never rewritten). |
| Shared parts runtime changing under published sites | The runtime is **versioned and pinned at publish** (`/_luran/parts.<hash>.js`). Old runtime files stay served while any published site uses them. A security fix can force a bump with a republish sweep. A published version stays immutable in behaviour as well as content. |
| Paystack webhook on the tenant's own account | **Verify-on-return plus background polling of Paystack's verify endpoint is the primary path** (works with no setup). The webhook is an optional extra: Settings > Payments shows the URL to paste and a "check connection" button. "Paid" is only ever trusted from a server-side verify call with the tenant's secret key. Pending orders are polled for 24 hours, then marked expired. |
| Facts the brief does not contain | The model **omits** sections that need invented facts (testimonials, team, stats, hours, address); it never writes placeholder text. Contact comes from parts (form, WhatsApp number from tenant settings). Unknown facts are listed in the AI's reply ("add your hours and I will add that section"). Only unfilled **image slots** warn at publish (neutral pattern shown meanwhile); nothing blocks publish. |
| Widget change for `Luran.open({prompt})` | In scope: the widget ships from the `luran-sites` repo (`public/luran-widget.js`, `src/blocks/client/luran-widget.tsx`), same CI and release as the renderer. |

## 7. Open items needing Adebayo (do not block the first streams)

1. Credit allowances and top-up prices per plan (after measured costs).
2. Submit the sites domain to the Public Suffix List once it is bought (needs the sites domain, O1).
3. Which image-generation provider to enable and its monthly cap (a small bounded run is proposed once the builder
   exists).
4. Whether Free keeps "generate and preview one draft".
5. **How big is the store at launch?** Offerings today have a price (whole number), currency and availability only:
   no sizes or colours, no stock counts, no delivery fee, no buyer address. Recommended first release: cart of
   offerings by quantity, buyer name, phone, email and a free-text delivery address and note, one currency per cart,
   delivery arranged afterwards on WhatsApp; sizes and colours handled as separate offerings or in the note. The
   bigger version (variants, stock decrement, delivery fees, address book) is a data-model project of its own.
6. **What does "order on chat" mean?** Recommended first release: the part opens the Luran chat widget with the cart or
   the customer's wish as the first message, and the AI answers from the catalogue, using the existing quote and lead
   capture that alerts the owner. It does not write to the orders table; only checkout does. Conversational ordering
   into the orders table would be a separate stream after launch.

## 8. Build streams and order (the plan expands these)

| Stream | Repo | Depends on | Notes |
|---|---|---|---|
| S0 Model comparison + `AnthropicClient` | backend | none | running, results decide models and generation method |
| S1 Bundle contract, static scan, versions storage | backend (+ shared schema in luran-sites) | none | contract first, everything else builds on it |
| S2 Renderer: serve bundles, CSP, parts runtime, data proxy, preview | luran-sites | S1 contract | `luran-products`, `luran-form`, `luran-whatsapp`, `luran-chat` first |
| S3 Generation and edit engine, project brief, credits metering | backend | S0, S1 | prompt and design guide, streaming progress |
| S4 Projects, threads, messages, history API, uploads, image generation | backend | S1, S3 | |
| S5 Chat builder UI | dashboard | S4 API contract (mock first) | Luran design system, pointing in preview, versions, credits meter |
| S6 Commerce: payment settings, orders, `luran-checkout`, webhook | backend + luran-sites + dashboard | S1, S2 | Opus review, Paystack test mode |
| S7 QA and abuse adaptation | backend + luran-sites | S2 | |
| S8 Removal of the old spec path, docs, FE guide, SOPs, live staging test | all | all | |

Waves of at most 3 sessions at once; every PR is reviewed and CI-green before merge; the lead merges into
`develop`, `staging` and `main` of luran-sites under the standing pre-approval; production promotion needs
Adebayo's word.

## 9. Success looks like

- Four different prompts (store, portfolio, services, restaurant) produce four visibly different, mobile-ready sites
  Adebayo would be proud to send to a customer, with measured cost and time per site on record.
- Chat edits of three kinds work live on staging: a look change, a new section, a new behaviour (for example a price
  calculator).
- A store site takes a real Paystack **test-mode** payment end to end into the orders view.
- Closing and reopening a project restores the chat, the site and the versions; restore to an older version works.
- The safety scan and CSP stop a deliberately hostile generated page (credential field, outside script, outside form
  action) in tests.
- Every part of 5.8 marked "removed" is gone, and docs, checklist, SOPs and the FE guide match the running app.
