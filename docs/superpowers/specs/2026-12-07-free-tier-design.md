# Luran Free tier — design (2026-12-07)

Status: **DRAFT, awaiting Adebayo's approval.** Nothing is built until this is approved.
Prod is NOT touched by this design; rollout is a later, separate step.

Source of the numbers: the brainstorm on 2026-12-07 (this session), building on the pricing
matrix in `docs/superpowers/specs/2026-10-27-pricing-and-entitlements-design.md` and the
entitlements contract in `docs/specs/2026-10-28-entitlements-contract.md`.

## Intent / why

We have paying plans and a near-full 30-day Trial, but almost no users. Before we can ask people
to pay we need a user base, and the market (Nigerian SMBs, many WhatsApp-first with no website)
needs a way in that does not depend on a card or a countdown. So: a **permanent Free plan** that
sits below Lite and never expires, giving a genuinely useful slice of Luran for ₦0, with clear
reasons to upgrade. This is the "get them in the door, convert later" play (Slack/Notion/Figma),
done honestly against our cost structure.

Luran's architecture already supports this: plans are DB rows (`subscription_plans`, defined in
`app/services/plan_catalog.py`), the expensive capabilities are already isolated behind gates
(`ai_actions`, `whatsapp`, `voice`), and a set of capabilities is already never-gated (web widget,
tickets, human handoff, lead capture, ratings). A Free tier is therefore **a new plan row + a
resolver-order change + one behaviour change at trial expiry** — not a new subsystem.

## Goals

- A permanent, no-cost, no-expiry **Free** plan that delivers something substantial on its own:
  the embeddable web widget answering visitor questions 24/7 from a small knowledge base, plus the
  already-ungated core (tickets, human handoff, lead capture + email alerts, ratings), **on both
  web and WhatsApp**.
- Costs are bounded: every AI answer lives inside a conversation, and Free is capped at **50
  conversations/month** (web + WhatsApp combined — they already share the same meter).
- Keep the 30-day Trial, but change its role: Trial becomes a time-boxed taste of the *premium*
  features; when it ends the tenant **drops to Free instead of being locked out**, so we never lose
  the user.

## Non-goals

- No change to Lite/Professional/Growth/Enterprise values or prices.
- No Paystack plan work: Free is ₦0 / $0, so it needs no payment-provider plan (same as Trial).
- No Beyric / cross-product work (parked by decision on 2026-12-07).

## Anti-goals (would make this a failure even if it ships)

- Free that quietly degrades the *answer quality* (truncated replies read as "broken AI" and kill
  the acquisition we are paying for). We differentiate on **volume and features, never on answer
  quality**.
- Free that accidentally disables the base Q&A (the whole point). The automation flag must not take
  the answering engine with it (see Design §4).
- An open-ended cost tap (an uncapped free user, or free WhatsApp that is not bounded by the cap).

## Constraints

- **Prod untouched** by this change set; deploy is a separate, later decision.
- Feature gates return **HTTP 403** `{code, feature, min_tier, message}` (`app/main.py:141`); the
  conversation cap returns **HTTP 402** `conversation_limit_reached`
  (`app/services/conversation_counting.py:154`). The dashboard must keep routing these differently
  (403 = feature-not-in-plan inline notice; 402 = cap/upgrade).
- Plan values have one source of truth: `plan_catalog.py` → upserted by `scripts/seed_data.py`, with
  a frozen copy carried in the pricing/entitlements migration. A staging re-seed must not be able to
  revert them (the 2026-10-16 drift incident). The Free row follows the same rule.

## Approaches considered

1. **New DB plan row "free" + resolver order + trial-expiry drop to Free (CHOSEN).** Uses the
   system exactly as built: `_CAPABILITIES["free"]` in `plan_catalog.py`, `"free"` prepended to
   `TIER_ORDER`, a migration that inserts the row and backfills, and the trial-expiry transition
   changed to land on Free. Smallest, most consistent, data-driven (future tuning is a value change,
   not code).
2. **A hard-coded "free mode" flag on the tenant, outside the plan system.** Rejected: duplicates
   the capability model, bypasses the entitlements resolver and the feature-string generator, and
   reintroduces exactly the drift the DB-plan design removed.
3. **No Free tier; make the Trial indefinite instead.** Rejected: a never-ending near-full Trial
   gives away the premium (and expensive) features for free forever, the opposite of a bounded-cost
   acquisition tier, and leaves nothing to upgrade *to*.

## Design

### 1. The Free plan row (`_CAPABILITIES["free"]` in `plan_catalog.py`)

Free = Trial's capabilities **minus the Sales Agent and the premium gates, with conversations
halved**. Values and how they compare to Trial:

| Field | Free | Trial | Note |
|---|---|---|---|
| `monthly_price_kobo` / `annual_price_kobo` | 0 / 0 | 0 / 0 | Free forever |
| `monthly_price_usd_cents` / `annual_price_usd_cents` | 0 / 0 | 0 / 0 | Not sold in USD either |
| `max_conversations_per_month` | **50** | 100 | The bait; web + WhatsApp combined |
| `max_response_tokens` | **450** | 450 | Same — do NOT degrade the answer |
| `max_knowledge_sources` | **2** | 2 | FAQ-sized |
| `max_knowledge_mb` | **10** | 10 | Same |
| `can_use_url_sources` | false | false | URL crawl is a cost + premium |
| `can_access_analytics` | false | false | Lite's hook |
| `max_automation_actions` | **0** | 2 | No Sales Agent |
| `max_automation_executions_per_month` | **0** | 100 | No automation runs |
| `can_use_ai_chat_automation` | **false** | true | Disables the automation orchestrator only (§4) |
| `can_use_lookup_chains` | false | false | Pro+ |
| `can_use_sales_close` | false | true | Premium hook |
| `can_use_crm_notifications` | false | true | Premium hook |
| `can_use_screen_recording` | false | true | Real cost |
| `can_export_ratings` | false | true | Premium |
| `can_use_whatsapp` | **true** | true | The market wedge; bounded by the 50 cap |
| `max_whatsapp_numbers` | **1** | 1 | BYO number via sidecar |
| `max_offerings` | **10** (proposed) | 25 | Small catalog taste |
| `max_offering_images` | 4 | 4 | Default |
| `max_flows` | **0** | 1 | Automation is paid |
| `max_nodes_per_flow` | 0 | 0 | — |
| `can_use_webhooks` / `max_webhooks_per_flow` | false / 0 | false / 0 | Pro+ |
| `max_audit_pages_per_crawl` | **10** (proposed) | 20 | Keep a taste of the audit |
| `max_audits_per_month` | **1** | 2 | One audit/month |
| `max_kb_writer_turns_per_month` | **20** (proposed) | 40 | Half of Trial |

`_EXTRAS["free"]` = `{"support": ["AI support widget", "Community support"]}` (proposed copy).
Feature strings are generated from the values by `build_feature_strings`, so the pricing page and
the enforced caps stay in step automatically.

### 2. Resolver order

`TIER_ORDER` becomes `("free", "trial", "lite", "professional", "growth", "enterprise")` — Free is
the lowest tier, so `min_tier` hints and the entitlements resolver treat it as the floor.
`entitlements.py` `LAPSED_STATUSES` is unchanged, but a Free tenant must be in an **active**
(non-lapsed) status so entitlements resolve to the Free plan rather than locking (see §3).

### 3. Trial expiry → drop to Free (the one behaviour change)

Today the trial flips to `subscription_status = "trial_expired"` lazily on access at three spots:
`app/api/deps.py:318`, `app/api/v1/endpoints/chat.py:1346`, and the sweep in
`app/workers/document_processor.py:626`. `trial_expired` is in `LAPSED_STATUSES`, so the tenant is
then locked.

Change: at each of those spots, instead of `trial_expired`, transition the tenant to
`subscription_tier = "free"` with an **active, non-lapsed** status (proposed: reuse `"active"`; a
dedicated `"free"` status is an alternative if analytics need to tell free-from-trial apart — see
Decisions). The tenant keeps working, now on the Free caps. Trial-expiry reminder emails
(`TRIAL_EXPIRY_REMINDER_DAYS`) get a reworded final notice ("your trial ended — you're now on Free,
here's what changed / upgrade for X").

**Backfill:** existing `trial_expired` tenants are migrated to Free in the same migration, which
reactivates dormant trials (a direct win for the user-base goal). Existing `canceled` / `past_due`
tenants are left as they are (that is a billing lapse, not a trial end — see Decisions).

### 4. Base Q&A must survive (verified risk)

`can_use_ai_chat_automation=false` gates **only** `chat_automation_orchestrator`
("chat-to-automation orchestration for tenant actions" — the Sales Agent / action layer). The base
answer is the separate RAG path (`conversation_service` / `rag_service`) and is **not** gated by
that flag. Free therefore answers normally with the flag off. A test in the Free-plan suite asserts
a Free tenant still gets a KB-grounded answer with automation disabled.

### 5. Cap-reached behaviour (v1)

At 50 conversations the existing `conversation_limit_reached` 402 fires — the same hard cap every
tier has today. The web widget and WhatsApp path already handle this; Free needs only the right
**upgrade copy** on that 402 for a free tenant. The nicer "fall back to collecting the question as a
ticket at the cap" is **out of scope for v1** (it changes the widget runtime) and is listed as a
follow-up.

### 6. Signup / new tenants

Unchanged: new tenants still start on the 30-day **Trial**, so everyone gets the premium taste, then
drops to Free at expiry (§3). No separate "start on Free now" entry in v1 — the Trial→Free path
covers the inclusiveness goal. (A "skip the trial, start Free" button is a possible follow-up.)

### 7. Dashboard + widget (`luran-dashboard`, `luran-widget`, `luran-chat`)

- Pricing page: a new **Free** column (lowest), generated from the plan row.
- Entitlements-driven UI already reads `GET /api/v1/tenant/entitlements`; Free resolves through it
  with no new endpoint. Confirm the 403 `feature_not_in_plan` inline notice vs the 402 cap/upgrade
  routing still holds for a Free tenant.
- Final trial-expiry screen changes from "locked, upgrade to continue" to "you're on Free now".

## Scope — v1 vs follow-ups

**v1:** Free plan row + feature strings; `TIER_ORDER`; migration (insert row + backfill
`trial_expired`→Free); trial-expiry transition change at the three spots + reminder copy; Free
upgrade copy on the 402; dashboard pricing + trial-end screen; tests; SOP; master-checklist update;
FE integration guide update (entitlements/plans/subscription shapes for Free).

**Follow-ups (not v1):** graceful ticket fallback at the cap; paid cancellation landing on Free
(retention) rather than `canceled`; a "start Free, skip trial" signup entry; any Free-specific
abuse limits beyond the conversation cap if abuse shows up.

## Verification

- Unit: Free row values; `build_feature_strings` output; resolver returns Free caps + correct
  `min_tier` hints; Free tenant is non-lapsed.
- Behaviour: a Free tenant gets a KB answer with automation off (§4); the 51st conversation in a
  month 402s; a gated feature (e.g. `sales_close`) 403s with `feature_not_in_plan`, not the 402
  path; WhatsApp inbound for a Free tenant counts against the same 50.
- Migration: one head; upgrade inserts Free and backfills `trial_expired`→Free; downgrade removes
  the row and is a no-op on tenants (round-trip on a scratch DB).
- Trial→Free transition at all three spots (deps, chat, worker) lands on Free/active, not
  `trial_expired`.
- Live capture for the FE guide: run the entitlements + a gated-feature call against the running app
  for a Free tenant and paste the real bodies.
- CI is the authority for the full suite; locally run only lint/format/type-check and the touched
  modules' tests (per the fast-checks rule).

## Decisions I made as defaults (veto any while reading)

1. **v1 keeps the existing 402 hard cap**; graceful ticket fallback is a follow-up.
2. **Backfill existing `trial_expired` tenants to Free** (reactivates dormant trials); leave
   `canceled` / `past_due` as they are.
3. **New signups stay Trial-first** (no "start Free" button in v1).
4. **Reuse `"active"` status for Free** (simplest); a dedicated `"free"` status only if analytics
   must separate free-from-paid-active.
5. **`max_offerings=10`, `max_audit_pages_per_crawl=10`, `max_kb_writer_turns_per_month=20`** for
   Free (the three values we did not fix explicitly in the brainstorm — set to a clear step below
   Trial).

## Open for you (changes what gets built)

- Any of the five defaults above you want changed.
- Status model: reuse `"active"` vs add `"free"` (affects analytics dashboards and the backfill).
