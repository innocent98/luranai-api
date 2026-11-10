# Knowledge Writer — Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a "Write with AI" tab to the Knowledge Base upload page where a tenant answers interview questions, edits a live draft, and saves it as a knowledge source.

**Architecture:** One container component holds the transcript and draft in React state (mirrored to `sessionStorage` as a convenience), talks to three backend endpoints through small TanStack Query hooks, and saves through the existing `useUploadText` hook. Built against the frozen contract in the backend plan using mocked hooks, then pinned to real staging captures in the last task.

**Tech Stack:** Next.js (App Router), React, TanStack Query via `app/hooks/useApi.ts`, vitest + Testing Library, dashboard primitives in `app/components/luran/dashboard/primitives`.

**Specs:** `docs/superpowers/specs/2026-11-10-knowledge-writer-design.md` (§3, §5.5, §6, §7b) and the frozen API contract in `docs/superpowers/plans/2026-11-10-knowledge-writer-backend.md`. Both live in the `luran` repo on branch `feature/kb-assistant-backend`; copy the contract section into your task context before starting.

## Global Constraints

- Branch `feature/kb-assistant-dashboard` (worktree `luran-dashboard/.claude/worktrees/kb-assistant-dashboard`), PR base **`staging`**. Builders open the PR and never merge.
- No AI attribution in commits or PR bodies. No branch containing `claude`.
- User-facing name is exactly **"Knowledge Writer"**; the tab label is exactly **"Write with AI"**.
- Limits mirrored from the backend (constants in one file): message **2,000** chars, draft **20,000** chars, interview **30** turns (60 messages), save title ≤ **500** chars (existing `document_name` max).
- Topics shown in the progress list, in order, with these ids: `about`, `services`, `pricing`, `location_hours`, `contact`, `policies`, `faqs`, `other`.
- Use the dashboard primitives and existing CSS variables only: no new colors, no new fonts, no new UI library. Layout works at 320px width (chat above draft on phones).
- Local checks only: `npm run lint`, `npm run typecheck`, `npx vitest run <the test files you touched>`. **Never run the full vitest suite, e2e, or a production build locally**; CI runs them (GitHub Actions on this repo may show a billing block that is not a code failure; Vercel preview is the signal).
- Never print env or secret values.

## Review Focus

- Double-click or Enter-twice on send while a request is in flight: exactly one request, input disabled while pending.
- A 5,000-character paste into the message box: counter shows over the limit, Send disabled, nothing is sent or truncated silently.
- Cap reached mid-interview (`kb_writer_cap_reached`): transcript and draft stay on screen and editable, Save still works, input replaced by the upgrade prompt.
- `sessionStorage` unavailable or throwing (private window): page works, nothing crashes, no restore.
- Response arriving after the tenant switched tabs or navigated: no state update on an unmounted component, no duplicate append.
- Regenerate after the tenant hand-edited the draft: a confirmation says the edits will be replaced; cancelling changes nothing.
- Saving when `free_source_slots` is 0 or the save call returns the source-limit error: clear message with the next step, draft is not lost.

---

### Task 1: Types, limits, error mapping, hooks

**Files:**
- Create: `app/lib/kb-writer.ts`, `app/hooks/useKbWriter.ts`
- Modify: `app/hooks/useKnowledge.ts` (fix `useUploadText` payload type to `{ tenant_id: string; document_name: string; document_text: string; source_type: string; metadata?: Record<string, unknown> }` and response `KnowledgeSource`; the URL `/knowledge/upload` is already right)
- Test: `app/lib/kb-writer.test.ts`, `app/hooks/useKbWriter.test.ts`

**Interfaces:**
- Produces in `kb-writer.ts`: `export const KB_WRITER_LIMITS = { message: 2000, draft: 20000, turns: 30, title: 500 } as const`; `export type WriterTopic = "about" | "services" | "pricing" | "location_hours" | "contact" | "policies" | "faqs" | "other"`; `export const WRITER_TOPICS: { id: WriterTopic; label: string }[]` (labels: About your business, Services or products, Pricing, Location and hours, Contact, Policies, FAQs, Other); `export interface WriterMessage { role: "user" | "assistant"; content: string }`; `export interface WriterTurnResponse { reply: string; draft: string; topics_covered: WriterTopic[]; turns_used: number; turns_limit: number | null }`; `export interface WriterUsage { enabled: boolean; turns_used: number; turns_limit: number | null; period_start: string; free_source_slots: number | null }`; `export function kbWriterErrorMessage(err: unknown): { code: string | null; message: string }` returning plain-language text per code in the backend contract table (flat `{code,message}` body or `{detail:{...}}` wrapper, same tolerance as `app/lib/knowledge-errors.ts`; unknown/no-response errors get a generic "Something went wrong. Please try again." with `code: null`).
- Produces in `useKbWriter.ts`: `useKbWriterUsage()` (GET `/knowledge/writer/usage`, query key `["kb-writer-usage"]`), `useKbWriterTurn()` (POST `/knowledge/writer/turn`, payload `{ messages: WriterMessage[]; draft: string }`, returns `WriterTurnResponse`), `useKbWriterDraft()` (POST `/knowledge/writer/draft`, same types). Note `useApiPost` invalidates all queries on success, which refreshes usage for free; keep that behaviour.

- [ ] **Step 1: Failing tests:** `kbWriterErrorMessage` returns a distinct non-empty message for each of the eight codes and `code: null` for a network error; `cap_reached` message mentions upgrading; `KB_WRITER_LIMITS` values equal 2000/20000/30/500; hooks test with `apiClient` mocked: `useKbWriterTurn` posts to `/knowledge/writer/turn` with the payload, `useKbWriterUsage` GETs `/knowledge/writer/usage`.
- [ ] **Step 2:** Run `npx vitest run app/lib/kb-writer.test.ts app/hooks/useKbWriter.test.ts`; expect FAIL.
- [ ] **Step 3:** Implement. Error copy is plain, no jargon, no "AI" blame.
- [ ] **Step 4:** Run; expect PASS. `npm run typecheck`.
- [ ] **Step 5:** Commit `feat(knowledge-writer): types, error mapping and hooks`.

### Task 2: Usage meter and availability states

**Files:**
- Create: `app/components/knowledge/WriterUsageMeter.tsx`
- Test: `app/components/knowledge/WriterUsageMeter.test.tsx`

**Interfaces:**
- Consumes: `WriterUsage` from Task 1.
- Produces: `export function WriterUsageMeter(props: { usage: WriterUsage | undefined; isLoading: boolean }): JSX.Element` showing "`{used} of {limit}` turns used this month" (unlimited: "Unlimited turns"), a skeleton while loading, and "Knowledge Writer is temporarily unavailable." when `enabled` is false; when `free_source_slots === 0` an inline notice "You have no free knowledge slots. Delete a source or upgrade before saving."; when used ≥ limit a notice "You have used all your turns for this month." with an upgrade link to `/dashboard/upgrade` (the existing upgrade path used in the backend error copy).

- [ ] **Step 1: Failing tests:** `shows used of limit`, `shows unlimited when limit is null`, `shows skeleton while loading`, `shows unavailable message when enabled is false`, `shows no-slots notice when free_source_slots is 0`, `shows cap-reached notice with upgrade link at the limit`.
- [ ] **Step 2:** Run `npx vitest run app/components/knowledge/WriterUsageMeter.test.tsx`; expect FAIL.
- [ ] **Step 3:** Implement with `Panel`/`StatusPill`-style primitives.
- [ ] **Step 4:** Run; expect PASS.
- [ ] **Step 5:** Commit `feat(knowledge-writer): usage meter`.

### Task 3: Chat pane

**Files:**
- Create: `app/components/knowledge/WriterChat.tsx`
- Test: `app/components/knowledge/WriterChat.test.tsx`

**Interfaces:**
- Consumes: `WriterMessage`, `KB_WRITER_LIMITS`, `WRITER_TOPICS`, `WriterTopic`.
- Produces: `export function WriterChat(props: { messages: WriterMessage[]; topicsCovered: WriterTopic[]; isSending: boolean; disabledReason: string | null; error: string | null; onSend: (text: string) => void; onStartOver: () => void }): JSX.Element`. Shows the transcript, the eight-topic progress list (covered ones marked), a textarea with a live character counter, a Send button, and a "Start over" button. The initial greeting (shown when `messages` is empty, not sent to the backend) says the tenant can answer in rough sentences and skip any topic. After 30 user messages it replaces the input with "This interview is long enough. Save your draft or start over." `disabledReason` (cap reached / unavailable) replaces the input with that text.

- [ ] **Step 1: Failing tests:** `shows greeting when empty`, `send calls onSend with trimmed text and clears the box`, `send disabled when empty or whitespace`, `send disabled and counter red over 2000 characters`, `input and send disabled while isSending (two clicks send once)`, `Enter sends and Shift+Enter inserts a newline`, `marks covered topics`, `after 30 user messages shows the long-interview notice and no input`, `disabledReason replaces the input`, `error text is shown above the input`.
- [ ] **Step 2:** Run `npx vitest run app/components/knowledge/WriterChat.test.tsx`; expect FAIL.
- [ ] **Step 3:** Implement; transcript container scrolls to the newest message; `aria-live="polite"` on the transcript.
- [ ] **Step 4:** Run; expect PASS.
- [ ] **Step 5:** Commit `feat(knowledge-writer): chat pane`.

### Task 4: Draft pane

**Files:**
- Create: `app/components/knowledge/WriterDraftPane.tsx`
- Test: `app/components/knowledge/WriterDraftPane.test.tsx`

**Interfaces:**
- Produces: `export function WriterDraftPane(props: { draft: string; onChange: (v: string) => void; canRegenerate: boolean; isRegenerating: boolean; regenerateLabel: string; onRegenerate: () => void; canSave: boolean; onSave: () => void }): JSX.Element`. Plain editable textarea (markdown text, not rich text) with a counter against 20,000 (over limit: counter red and `canSave` is the parent's job, but the pane disables Save too); "Regenerate draft" button (label from the parent, e.g. "Regenerate draft (uses 3 turns)") opens a confirm modal (`ConfirmModal` primitive) saying "Regenerating replaces any changes you made to the draft." and calls `onRegenerate` only on confirm; "Save to knowledge base" button. Empty state: "Your draft will appear here as you answer."

- [ ] **Step 1: Failing tests:** `shows empty-state text when draft is empty`, `edits call onChange`, `counter turns red over 20000 and save is disabled`, `regenerate asks for confirmation and does nothing on cancel`, `confirm calls onRegenerate once`, `regenerate disabled when canRegenerate is false`, `save disabled when canSave is false and enabled otherwise`.
- [ ] **Step 2:** Run `npx vitest run app/components/knowledge/WriterDraftPane.test.tsx`; expect FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run; expect PASS.
- [ ] **Step 5:** Commit `feat(knowledge-writer): draft pane`.

### Task 5: Container, save dialog, persistence

**Files:**
- Create: `app/components/knowledge/KnowledgeWriter.tsx`, `app/components/knowledge/WriterSaveDialog.tsx`
- Test: `app/components/knowledge/KnowledgeWriter.test.tsx`

**Interfaces:**
- Consumes: Tasks 1–4 exports, `useUploadText`, `useAuthStore` (`tenantUser.tenant_id`), `documentTooShortMessage` from `app/lib/knowledge-errors.ts`, `toast` from `sonner`, `useRouter`.
- Produces: `export function KnowledgeWriter(): JSX.Element`; `export function WriterSaveDialog(props: { open: boolean; defaultTitle: string; isSaving: boolean; error: string | null; onCancel: () => void; onConfirm: (title: string, sourceType: string) => void }): JSX.Element` (title input ≤ 500 chars, type select with the same options as the file tab, default `help_doc`, note "If this replaces a source you saved earlier, delete the older one from the Knowledge Base list.").

Behaviour: sending calls `useKbWriterTurn` with `{ messages: [...messages, {role:"user", content}], draft }`; on success append the user message and the reply, replace `draft` and `topicsCovered` from the response; on failure keep the typed text out of the transcript (the box is restored to what the user typed) and show `kbWriterErrorMessage(err).message`. The `disabledReason` is set from `kb_writer_cap_reached`, `kb_writer_disabled` or `usage.enabled === false`. Regenerate calls `useKbWriterDraft` with the current messages and draft. Save calls `useUploadText` with `{ tenant_id, document_name: title, document_text: draft, source_type, metadata: { origin: "knowledge_writer" } }`; success → `toast.success("Saved to your knowledge base.")`, clear `sessionStorage`, `router.push("/dashboard/knowledge")`; `document_too_short` → `documentTooShortMessage(err)` shown in the dialog; any other error → dialog error with the draft kept. `sessionStorage` key `kb-writer-session` holds `{messages, draft, topicsCovered}`; every read/write is in try/catch; restore on mount; "Start over" clears it after a confirm.

- [ ] **Step 1: Failing tests (hooks mocked as in `app/(dashboard)/dashboard/knowledge/upload/page.test.tsx`):** `send posts messages plus draft and renders the reply and new draft`, `failed send restores the typed text and shows the mapped message`, `cap reached keeps transcript and draft and shows the upgrade notice while save still works`, `regenerate confirm posts to the draft hook`, `save posts the exact upload payload with metadata origin`, `save success navigates to /dashboard/knowledge and clears storage`, `too-short save error shows inline guidance and keeps the draft`, `restores from sessionStorage on mount`, `works when sessionStorage throws`, `no state update after unmount` (resolve the mutation after unmount, no React warning), `start over asks for confirmation then clears everything`.
- [ ] **Step 2:** Run `npx vitest run app/components/knowledge/KnowledgeWriter.test.tsx`; expect FAIL.
- [ ] **Step 3:** Implement; two-pane desktop layout (chat left, draft right), stacked below 768px.
- [ ] **Step 4:** Run; expect PASS. `npm run typecheck` and `npm run lint`.
- [ ] **Step 5:** Commit `feat(knowledge-writer): interview container and save flow`.

### Task 6: Placement (tab and empty-state call to action)

**Files:**
- Modify: `app/(dashboard)/dashboard/knowledge/upload/page.tsx` (third tab `{ id: "write", label: "Write with AI" }`; widen the `activeMode` union to `"file" | "url" | "write"`; render `<KnowledgeWriter />` for it; if `useKbWriterUsage` reports `enabled === false` show the tab but render only the unavailable message; follow whatever role gating the file and URL tabs already use), `app/(dashboard)/dashboard/knowledge/page.tsx` (in the `EmptyState` action, when there is no search term, add a second link "Write with AI" to `/dashboard/knowledge/upload?mode=write`; the upload page reads `mode=write` from the query string to open on that tab)
- Test: extend `app/(dashboard)/dashboard/knowledge/upload/page.test.tsx` and `app/(dashboard)/dashboard/knowledge/page.test.tsx`

- [ ] **Step 1: Failing tests:** `third tab "Write with AI" is present and opens the writer`, `?mode=write opens on the writer tab`, `tab shows unavailable message when usage.enabled is false`, `existing file and url tests still pass unchanged`, empty state shows both "Upload knowledge" and "Write with AI" links, and neither shows while a search term is active.
- [ ] **Step 2:** Run both page test files; expect FAIL.
- [ ] **Step 3:** Implement. Add `useKbWriterUsage` to the existing `vi.mock` blocks in the page tests so they do not hit the network.
- [ ] **Step 4:** Run both page test files; expect PASS. Lint and typecheck.
- [ ] **Step 5:** Commit `feat(knowledge-writer): Write with AI tab and empty-state entry`.

### Task 7: Contract pin and live check (after the backend PR is merged and deployed to staging)

**Files:**
- Create: `app/lib/kb-writer.contract.test.ts` and fixtures copied verbatim from the backend repo's `docs/captures/knowledge-writer/` into `app/lib/__fixtures__/kb-writer/`; `docs/sop/knowledge_writer_dashboard.md`; update the master checklist (workspace `docs/checklist/`)

- [ ] **Step 1:** Write the contract test: each captured success body satisfies the `WriterTurnResponse`/`WriterUsage` types (shape and key presence) and each captured error body maps through `kbWriterErrorMessage` to a non-generic message with the right `code`.
- [ ] **Step 2:** Run `npx vitest run app/lib/kb-writer.contract.test.ts`; fix any drift in types or error mapping, not in the fixtures.
- [ ] **Step 3:** On the Vercel staging preview with a staging Trial admin: run a real interview, edit the draft, regenerate, save, see the source in the list; test at phone width; test the cap (ask the lead to set the tenant's cap to 1 temporarily); test the kill-switch state if the lead can flip it. Record what was and was not checked in the SOP, with screenshots saved under `docs/`.
- [ ] **Step 4:** Commit; update the PR description with the verification table (verified-live vs not).

**Review gate:** one review of the whole dashboard branch before the PR is declared ready, focused on the Review Focus list.
