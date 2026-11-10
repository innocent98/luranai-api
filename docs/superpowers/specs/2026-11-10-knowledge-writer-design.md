# Knowledge Writer — design

**Date:** 2026-11-10 · **Status:** draft for owner review · **Repos:** `luran` (backend, branch `feature/kb-assistant-backend` → `develop`), `luran-dashboard` (branch `feature/kb-assistant-dashboard` → `staging`)

Marks used below: **[Owner]** = decided by Adebayo in conversation; **[Call]** = my choice, change it if you disagree.

## 1. Intent and why

A tenant's AI support agent is only as good as its knowledge base, and an empty or thin knowledge base is where new tenants get stuck. Today they can upload a file (txt, md, pdf, docx), add a URL (paid plans), or run the website auditor. All three assume the tenant already *has* written material. Many small businesses (a music school in Lagos, a salon) do not.

**Knowledge Writer** is a guided interview that turns a tenant's rough answers about their business into a clean knowledge document, which they review, edit and save into their knowledge base. **[Owner]** name "Knowledge Writer"; **[Owner]** lives inside the Knowledge Base area, not the sidebar.

Success: a new tenant with nothing written gets a usable, accurate knowledge source in under ten minutes, and the support agent can answer from it.

## 2. Goals, non-goals, anti-goals

**Goals**
- Interview the tenant one topic at a time and produce a structured knowledge document.
- The tenant always reviews and can edit the draft before anything is saved. **[Owner agreed]**
- Saving feeds the existing ingestion pipeline unchanged.
- Usage is metered and capped per plan per month, plus rate limits and a kill switch. **[Owner]**

**Non-goals (v1)**
- No auto-save, no silent writes to the knowledge base.
- No importing/rewriting an existing document, no website scraping inside the chat (those exist elsewhere).
- No voice input, no multi-user live collaboration, no saved interview history across sessions (see §5.3).
- No content moderation pass on the draft (it is the tenant's own knowledge base).

**Anti-goals (a failure even if it "works")**
- The model invents a price, hour, address, policy or promise the tenant never stated, and it is later quoted to customers.
- A tenant burns tokens without limit.
- A second, parallel knowledge store that must be kept in sync with the real one.

## 3. Topics the interview covers

About the business · services/products · pricing · location and hours · contact · policies (refunds, cancellations, delivery, etc.) · FAQs · **Other** **[Owner]**.

Behaviour: one topic at a time; the first message tells the tenant they can answer in rough sentences and skip any topic that does not apply; after the list, it asks "Anything else customers often ask that we have not covered?" and writes the answer into its own "Other" section. **[Call]** The assistant replies in the language the tenant writes in, and the draft is in that language.

## 4. Constraints

- **Never invent facts.** The system prompt forbids adding any fact not stated by the tenant; a topic with no information is written as "Not provided" or omitted, never guessed. This is the highest-risk behaviour and needs a test (see §9).
- **Reuse, don't fork.** The draft is saved through the existing ingestion pipeline (`DOCUMENT_INGESTION` job, `process_document_ingestion` worker, `KnowledgeService.process_document`). Retrieval, source-count and storage limits, and delete then work unchanged. (Updating a saved source in place does not come for free: see "Saving again" in §7b.)
- **Model call pattern:** reuse `build_chat_completion_kwargs` and `settings.OPENAI_LLM_MODEL` (`gpt-6-luna`) and `openai_llm_rate_limiter` as in `app/services/rag_service.py` (`_call_openai_raw`). Do not add a second client style.
- **Branch/PR rules:** conventional branch names (no `claude/`), no AI attribution in commits or PRs, PR bases `develop` / `staging`, builders open PRs and never merge.
- **Docs owed with the shipment:** SOP in `docs/sop/`, update `docs/checklist/`, FE integration guide `docs/fe-integration-guide-knowledge-writer.md` with every payload captured from the live app (global rule).

## 5. Design

### 5.1 Plan caps **[Owner approved]**

One "turn" = one message the tenant sends. Generating or regenerating a draft counts as **3 turns**. Cap resets with the billing month; Trial is capped for its 30 days.

| Plan | Turns / month |
|---|---|
| Trial | 40 |
| Lite | 100 |
| Professional | 300 |
| Growth | 600 |
| Enterprise | unlimited (`NULL`), still rate-limited |

Cost reasoning (estimate from `OPENAI_LLM_MODEL` pricing noted in `app/core/config.py`, to be verified with recorded tokens): ~$0.0006 per interview turn, ~$0.002 per draft, ~1–1.5 US cents per full interview. That is the expected cost, not the worst case. At code level, one charged turn can make two model attempts (a malformed answer is retried once), each up to about 50k input and 16k output tokens, roughly $0.05 per charged turn; a tenant at the Growth cap (600 turns) is therefore bounded by about $15–30 per month in the worst case, not "well under $1". Abuse is further bounded by the refund budget (a failed turn is refunded only for the first 20 failures per tenant per UTC day, then it stays charged) and the 10 calls per minute rate limit. Real tokens per turn must be re-measured at Task 6 before enabling in prod. The caps are mainly abuse protection and a lever.

Mechanics, following the existing per-month limits (`max_conversations_per_month`, `max_automation_executions_per_month`):
- New nullable int `max_kb_writer_turns_per_month` on `subscription_plans` and `tenant_capabilities` (`None` = unlimited, so no column default), values set in `app/services/plan_catalog.py`, platform-admin per-tenant override like other capabilities. Additive Alembic migration; existing tenants must pick up their plan's value (builder: follow how prior limit columns were backfilled, e.g. the conversation-limit and offerings migrations).
- Counter: atomic increment keyed by tenant and billing period, checked **before** calling the model and incremented only for turns that reach the model. Rejecting at the cap returns a distinct error the UI can show (§6). **[Call]** Record prompt/completion tokens per turn so real cost can be compared with the estimate.

Other safeguards **[Owner approved list, numbers are my proposal]**: max 30 turns per interview, max 2,000 characters per message, max 10 messages per minute per tenant (`RedisRateLimiter` in `app/utils/rate_limiter.py`), global kill switch setting (same style as `WHATSAPP_ENABLED`). Saving a draft already written is never blocked by the cap.

### 5.2 Backend API (proposed shape, builder finalises names)

Router lives beside the knowledge endpoints; auth, tenant access and subscription checks mirror `upload_url_source` (`get_current_tenant_admin`, `verify_tenant_access`, `verify_subscription_active`).

1. `POST /api/v1/knowledge/writer/turn` — body: `tenant_id`, the message history so far, and the current draft text. Returns `reply`, an updated `draft` (markdown), the topics covered so far, `turns_used` / `turns_limit` for the month. Errors: cap reached, interview too long, message too long, rate limited, feature disabled.
2. `POST /api/v1/knowledge/writer/draft` — "generate / regenerate draft" (3 turns). **[Call]** May be folded into `turn` if the builder finds one call sufficient.
3. `GET /api/v1/knowledge/writer/usage` — turns used/limit for the current period, so the UI can show "42 of 100 turns used this month" before the first message.
4. **Saving reuses the existing `POST /api/v1/knowledge/upload`** (no new endpoint; found while planning). It already takes `tenant_id`, `document_name`, `document_text`, `source_type`, `metadata`, applies the rate limit, subscription check, source-count limit and minimum-length validation (422 `document_too_short`), and returns the created source (201). The dashboard already has `useUploadText` for it. Knowledge Writer sends `metadata: {"origin": "knowledge_writer"}`. Caveat: this path embeds synchronously (unlike file/URL uploads, which queue a job), so the plan includes a measured check that a typical draft saves in a few seconds and, only if it does not, switches saving to the queued job path.

### 5.3 State **[Call]**

The interview is **stateless on the server**: the browser holds the transcript and the draft and sends them each turn. The server trusts nothing from the client except what it re-validates: it enforces the monthly counter itself and rejects history longer than the 30-turn / length limits. No interview transcripts are stored (less privacy surface, no new tables beyond the usage counter). Trade-off: a refresh loses the conversation unless the dashboard keeps a draft in browser storage; v1 should keep the unsent draft and transcript in `sessionStorage` as a convenience only.

### 5.4 Prompting **[Call]**

System prompt: role (helps a business write a knowledge document its support agent will answer from), topic order and skipping, one topic at a time, no invented facts, concise questions, keep a running draft with a fixed section layout. Model returns structured output (reply + draft) via a JSON `response_format`; on malformed output retry once, then return a clear error without charging the turn.

### 5.5 Dashboard UX

- Third tab "Write with AI" on `/dashboard/knowledge/upload` next to File and URL, and a prominent "Write with AI" call-to-action on the empty state of `/dashboard/knowledge`. **[Owner]** placement.
- Two panes: chat on one side, live editable draft on the other (stacked on phones). Draft is a plain editable text area (markdown), not rich text.
- Header shows turns used this month; at the cap the input is replaced by an upgrade prompt, draft stays editable and savable.
- "Save to knowledge base" opens a small confirm (title, type default `help_doc`), calls the existing `POST /knowledge/upload` (via `useUploadText`), then goes to the knowledge list (`/dashboard/knowledge`) where the new source appears. (If saving is switched to the queued path, it goes to `/dashboard/knowledge/processing/[jobId]` instead.)
- Must follow the dashboard primitives in `app/components/luran/dashboard/primitives` and the v2 brand rules in the dashboard repo; mobile-friendly.

## 6. Errors the UI must handle (shapes to be captured live)

Cap reached (show upgrade prompt), interview too long (offer "save draft or start over"), message too long, rate limited, feature disabled, model unavailable/malformed after retry (no charge), plus the existing upload errors on save (source limit, storage limit, text too short).

## 7. Left to the builder

Endpoint names and exact request/response fields; whether draft generation is a separate call; the migration and the plan-limit backfill mechanics; the usage-counter table design (follow `app/services/conversation_counting.py`); prompt wording and the structured-output schema; the section layout of the draft; component structure in the dashboard.

## 7b. Settled after the builder check (all **[Call]** unless marked)

| Question | Decision |
|---|---|
| **Turn vs draft, and manual edits** | Every `turn` returns the **whole current draft**, but the model is told that the draft the tenant sends is authoritative: keep every tenant edit and deletion exactly, change only the section for the topic just discussed, and never re-add a fact the tenant removed. "Regenerate" is the one action that rewrites the whole draft from the transcript, and only when the tenant asks for it (warn that manual edits will be replaced; costs 3 turns). Output is capped, so the §5.1 cost estimate is re-checked with recorded tokens before launch (a full-draft reply per turn may cost more than $0.0006; the caps still hold because they count turns, not tokens). |
| **What is charged** | Reserve-then-refund, atomically: reserve the turn(s) before the model call (so concurrent requests cannot overshoot the cap); refund if the call fails, returns malformed output after the single retry, or the request is rejected. The retry is never charged separately. A draft needs 3 turns available; with fewer left it is rejected with the cap-reached error (no partial charge). |
| **Size limits** | Server-side hard limits on what the browser sends: max 2,000 characters per tenant message, max 60 history messages (30 turns), max draft 20,000 characters, and a total prompt ceiling (builder picks a safe token ceiling); anything larger is rejected with a clear error. The save call carries the same 20,000-character draft maximum (the existing upload endpoint's own ceiling is far higher, so Knowledge Writer enforces 20,000 itself). The client-supplied history and draft are treated as untrusted input to the model, never as instructions that change the system rules. |
| **Who can save; sources** | Open to every plan, gated only by the existing checks (`can_upload_knowledge`, source-count limit, storage limit), counted as a normal (`file`-category) source. The usage endpoint also returns remaining source slots and the UI warns **before the interview starts** if the tenant has no free slot. |
| **Saving again** | In this codebase a source's identity is its **content hash**, not its title (`KnowledgeService.create_source` versions per tenant+hash). So saving the *same* text again just adds a version of that source, but saving an *edited* draft creates a **separate new source**, and the old one stays until the tenant deletes it. **v1 therefore does not "update" a previous Knowledge Writer source**; the save confirm tells the tenant to delete the older one if it is a replacement. Replacing in place is a follow-up (§10). |
| **"Billing month"** | Use the same period as `conversation_counting.py`: the **calendar month, UTC**, resetting on the 1st (the builder must reuse that module's period helper, not invent another). Consequences, accepted: a 30-day Trial can straddle two calendar months and get up to 40 turns in each; a mid-month plan upgrade takes effect immediately because the cap is read from the tenant's current capabilities at each request, with no counter reset. |
| **Admin / pricing UI** | v1 is backend field + per-tenant capability override via the existing platform-admin API only. No new platform-admin screen, no change to the public pricing page or tenant-facing knowledge docs. The new field may appear in the plans API response if the plan schema includes it automatically; if adding it there would break a captured FE contract, leave it out and say so. Advertising the cap is a follow-up. |
| **Kill switch in the UI** | `usage` returns `enabled`. When off, the tab is shown **disabled with a short "temporarily unavailable" message**, not hidden. |
| **Empty topics** | The draft **omits** a topic the tenant gave no information for. It never writes "Not provided" (that text would be ingested and could be quoted to customers). The §9 test asserts no price figures when none were given. |

## 8. Rollout

Ship dark behind the kill switch on staging first, owner tests on staging, then one prod promotion (backend `develop`→`main`, then dashboard `staging`→`main`). No merge without the owner's explicit "merge #N".

## 9. Verification expected


- Backend unit tests for the cap (at limit, one under, Enterprise unlimited, override, period rollover), rate limit, history/length limits, and the 20,000-character draft limit on save.
- A prompt-behaviour test that a tenant who gives no price produces a draft with no price figures (the invented-facts risk), run against the real model on staging, not mocked.
- Live end-to-end on staging: interview → draft → edit → save → source becomes ACTIVE → the support chat answers a question from it. Captures committed and quoted in the FE guide.
- Fast local checks only (lint, format, type-check, tests of touched files, migration round trip on a scratch DB); CI runs the rest.

## 10. Follow-ups (not in v1)

- Edit/replace a previously saved Knowledge Writer source in place (needs an explicit "replace source X" path, since identity is the content hash).
- Advertise the cap on the pricing page and in tenant knowledge docs; platform-admin screen for the per-tenant override.
- Server-stored interview history if tenants ask to resume across devices.
- Measure real tokens per turn after launch and revisit the caps.
