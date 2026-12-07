# FE integration guide: Knowledge Writer ("Write with AI")

Backend: PR #226 (`feature/kb-assistant-backend`, merged to `develop` at `52d383f`), kill-switch env PR #227, Dockerfile PR #228, purge fix `31ba064`. Spec: `docs/superpowers/specs/2026-11-10-knowledge-writer-design.md`. SOP: `docs/sop/knowledge_writer.md`.

**Provenance.** Every JSON body below is pasted by script from `docs/captures/knowledge-writer/<name>.json` (the capture name is cited next to each body), captured on 2026-11-11 against the real **staging** API (`https://staging-api.luranai.com/api/v1`, `develop` at `9c27542`, `KB_WRITER_ENABLED` on, real model) with `scripts/kb_writer_eval.py`, signed in as the staging professional test admin. Tokens, the tenant id, the user id and every UUID are replaced by labelled placeholders (`<TENANT_ID_PLACEHOLDER>`, `<USER_ID_PLACEHOLDER>`, `<UUID_PLACEHOLDER_N>`); everything else is exactly what the server returned. The business in the examples (a made-up music school) and its phone numbers and addresses are invented. The tenant's real numbers during the run were `turns_limit: 300` (Professional plan). Anything that could not be exercised live is marked **NOT VERIFIED LIVE** inline, with the reason and where the shape came from, and again in section 11.

Base path for the writer: `/api/v1/knowledge/writer`. Saving uses the existing `POST /api/v1/knowledge/upload`; there is no writer save endpoint.

## 1. What the feature is (FE terms) and when to show it

"Write with AI" is a chat where an AI interviews the tenant about their business (eight topics, in this order: about, services, pricing, location and hours, contact, policies, FAQs, other) and keeps a **live draft** of a knowledge document that the tenant can edit by hand and then save into the knowledge base through the normal upload call. Nothing is stored on the server between calls: **the browser holds the transcript and the draft and sends both on every call.**

When to show the tab (spec section 5.5, third tab "Write with AI" on `/dashboard/knowledge/upload`):

1. The user is a **tenant admin**. Anyone else gets a 403 whose body is **not** the flat writer shape (section 3).
2. Call `GET /knowledge/writer/usage` first. **The tab is hidden unless that call returns 200.** A 401, 402, 403 or 5xx means hide it (a 402 also triggers the global redirect described in section 4, trap 6).
3. If usage is 200 and `enabled` is `false`, show the tab **disabled** with a short "temporarily unavailable" message (do not hide it).
4. If `free_source_slots` is `0`, warn **before** the interview starts that saving will fail until the tenant deletes a source. `null` means unlimited.
5. `turns_limit: null` means unlimited (Enterprise); show "N turns used" with no cap.

Auth: the same cookie or bearer the other dashboard calls use. A request with neither gets 401 (section 3).

## 2. Endpoints

### 2.1 `GET /knowledge/writer/usage` (auth: tenant admin)

Capture `usage_before` (status 200):

```json
{
  "enabled": true,
  "turns_used": 26,
  "turns_limit": 300,
  "period_start": "2026-11-01T00:00:00",
  "free_source_slots": 50
}
```

`period_start` is the first instant of the **calendar month, UTC** (naive, no timezone suffix). `turns_used` resets on the 1st. The shape was identical at the end of the run (`usage_after`). Usage never costs a turn and is not rate limited by the writer limiter.

### 2.2 `POST /knowledge/writer/turn` (auth: tenant admin; costs 1 turn)

Request body: `{"messages": [{"role": "user"|"assistant", "content": "..."}], "draft": "..."}`. Rules the server enforces (all captured, section 3): the **last message must be from the user**, roles are only `user` and `assistant`, no empty or whitespace-only message, at least one message, `draft` may be an empty string. No `tenant_id` in the body: the tenant is the signed-in user's.

**How an interview starts (dashboard contract from 2026-11-11, fixed in code, NOT yet verified live).** The dashboard shows a free pre-written opening message (an assistant bubble that costs nothing) and sends it as **message 1 of the transcript** with `role: "assistant"`, followed by the owner's first answer: `[{"role": "assistant", "content": <opening>}, {"role": "user", "content": <answer>}]`. The backend accepts a transcript that **starts** with an assistant message (the last message must still be the user's on `/turn`; `/draft` is unchanged), and the assistant then does not welcome again or ask "what is your business" a second time unless it was not answered. The Skip button sends the **exact text `Skip this question.`** as an ordinary user message (no new field; it costs 1 message like any reply): the assistant moves to the next topic and leaves the draft untouched. Request limits for this shape: **at most 62 messages in total and at most 30 user messages** (the opening is not an answer; see section 3 and 10). The capture below predates this and shows the older shape.

**How an interview started before that (captured live).** There is no "start" call: the first call is a normal turn whose single message is the tenant's first words. If they only greet, the assistant welcomes them and asks the first question (capture `b0_opening_greeting`, status 200). The request was `{"messages": [{"role": "user", "content": "Hi, please help me write my business knowledge document."}], "draft": ""}`:

```json
{
  "reply": "Welcome! You can answer in rough sentences, and you can skip any topic that doesn’t apply. To start, what is your business, and what does it do?",
  "draft": "",
  "topics_covered": [],
  "turns_used": 54,
  "turns_limit": 300
}
```

If the first message already contains business details, the assistant answers those and the draft starts at once (capture `b_full_turn_01_about`, request messages: the tenant's description of the school, `draft: ""`):

```json
{
  "reply": "Thanks! What instruments or singing lessons do you offer, and are there any other services or products?",
  "draft": "## About\n- Harmony Hills Music Academy is a small music school in Lekki, Lagos.\n- It teaches children and adults to play instruments and sing.\n- It started in 2015.",
  "topics_covered": [
    "about"
  ],
  "turns_used": 27,
  "turns_limit": 300
}
```

A middle turn, `b_full_turn_03_pricing`. The request carried all previous messages (alternating `user` and `assistant`, the assistant ones being the earlier `reply` values) plus the pricing answer, and `draft` set to the draft returned by the previous call. The tenant gave prices and they appear in the draft exactly as written:

```json
{
  "reply": "Thanks! Where is the academy located, and what are your opening hours?",
  "draft": "## About\n- Harmony Hills Music Academy is a small music school in Lekki, Lagos.\n- It teaches children and adults to play instruments and sing.\n- It started in 2015.\n\n## Services\n- Piano, guitar, drums and voice lessons are offered one-to-one or in small groups of up to 4 students.\n- A monthly open-mic evening is held for students.\n\n## Pricing\n- Piano, guitar and drums are ₦25,000 per month for four 45-minute lessons.\n- Voice lessons are ₦30,000 per month.\n- Group classes are ₦15,000 per month.\n- The registration fee is ₦5,000, paid once.",
  "topics_covered": [
    "about",
    "services",
    "pricing"
  ],
  "turns_used": 29,
  "turns_limit": 300
}
```

The last turn of the eight, `b_full_turn_08_other` (the assistant says the draft is ready; `topics_covered` has all eight ids):

```json
{
  "reply": "The draft is ready to review and save.",
  "draft": "## About\n- Harmony Hills Music Academy is a small music school in Lekki, Lagos.\n- It teaches children and adults to play instruments and sing.\n- It started in 2015.\n\n## Services\n- Piano, guitar, drums and voice lessons are offered one-to-one or in small groups of up to 4 students.\n- A monthly open-mic evening is held for students.\n\n## Pricing\n- Piano, guitar and drums are ₦25,000 per month for four 45-minute lessons.\n- Voice lessons are ₦30,000 per month.\n- Group classes are ₦15,000 per month.\n- The registration fee is ₦5,000, paid once.\n\n## Location and opening hours\n- The academy is at 14 Palm Grove Road, Lekki Phase 1, Lagos.\n- It is open Monday to Friday from 2pm to 8pm and Saturday from 9am to 4pm.\n- It is closed on Sundays.\n\n## Contact\n- Call or WhatsApp 0800-000-0000.\n- Email hello@harmonyhills.example.\n- Visit www.harmonyhills.example.\n- Instagram: @harmonyhillsmusic.\n\n## Policies\n- The first trial lesson is free.\n- A lesson missed with less than 24 hours notice is not refunded but can be rescheduled once a month.\n- Fees are paid at the start of each month and are not refundable after the first lesson.\n\n## FAQs\n- Students do not need to bring their own instrument; instruments are lent in class. The academy recommends buying an instrument for practice at home.\n- Lessons are for students from age 5 up to adults.\n\n## Other\n- A student recital is held every December at the Lekki Arts Hall.\n- The academy prepares students for ABRSM grade exams.",
  "topics_covered": [
    "about",
    "services",
    "pricing",
    "location_hours",
    "contact",
    "policies",
    "faqs",
    "other"
  ],
  "turns_used": 34,
  "turns_limit": 300
}
```

What to do with a 200:

- Append `{"role": "assistant", "content": reply}` to your transcript and show `reply`.
- **Replace the draft pane with `draft`** (the server returns the whole current draft every time), and keep sending whatever is in the pane next time, including the tenant's hand edits.
- `topics_covered` is the list of topic ids that now have content in the draft. Valid ids: `about`, `services`, `pricing`, `location_hours`, `contact`, `policies`, `faqs`, `other`. It can shrink as well as grow (a deleted section removes its id). Use it only for a progress hint.
- `turns_used` / `turns_limit` are the **new** month totals; update the header counter from them (no extra usage call needed).

Latency (seconds, measured per call during the run, 23 interview and edit turns): minimum 2.16, median 3.35, maximum 5.80; a regenerate took 5.01. The first full run saw one 11.84 s turn, so allow a client timeout of at least 60 s and show a typing indicator. Do not send a second request while one is pending (it would race on the transcript and eat rate limit).

### 2.3 `POST /knowledge/writer/draft` ("Regenerate draft", costs 3 turns)

Same request body and the same 200 shape as `/turn`. Differences (all captured):

- It **rewrites the whole draft from the transcript** and ignores the sent `draft`. In the run the sent draft carried a line `REGEN-DROP-MARKER` that the tenant had "hand added"; the regenerated draft did not contain it. **Warn the tenant that manual edits will be replaced before they confirm.**
- The transcript is **allowed to end with an assistant message** (that is how an interview normally ends), unlike `/turn`. It still needs at least one user message (otherwise 422 `kb_writer_invalid_request`, "Send at least one message from you.").
- It costs **3** turns and is refused whole with the cap error if fewer than 3 remain (no partial charge).

Capture `c_draft_regenerate` (status 200; the request transcript was the full 8-turn interview ending with an assistant message; `turns_used` went from 34 to 37):

```json
{
  "reply": "The draft has been rewritten.",
  "draft": "## About\n- Harmony Hills Music Academy is a small music school in Lekki, Lagos.\n- It teaches children and adults to play instruments and sing.\n- It started in 2015.\n\n## Services\n- Piano, guitar, drums and voice lessons are offered one-to-one or in small groups of up to 4 students.\n- A monthly open-mic evening is held for students.\n\n## Pricing\n- Piano, guitar and drums are ₦25,000 per month for four 45-minute lessons.\n- Voice lessons are ₦30,000 per month.\n- Group classes are ₦15,000 per month.\n- The registration fee is ₦5,000, paid once.\n\n## Location and opening hours\n- The academy is at 14 Palm Grove Road, Lekki Phase 1, Lagos.\n- It is open Monday to Friday from 2pm to 8pm and Saturday from 9am to 4pm.\n- It is closed on Sundays.\n\n## Contact\n- Call or WhatsApp 0800-000-0000.\n- Email hello@harmonyhills.example.\n- Visit www.harmonyhills.example.\n- Instagram: @harmonyhillsmusic.\n\n## Policies\n- The first trial lesson is free.\n- A lesson missed with less than 24 hours notice is not refunded but can be rescheduled once a month.\n- Fees are paid at the start of each month and are not refundable after the first lesson.\n\n## FAQs\n- Students do not need to bring their own instrument; instruments are lent in class. The academy recommends buying an instrument for practice at home.\n- Lessons are for students from age 5 up to adults.\n\n## Other\n- A student recital is held every December at the Lekki Arts Hall.\n- The academy prepares students for ABRSM grade exams.",
  "topics_covered": [
    "about",
    "services",
    "pricing",
    "location_hours",
    "contact",
    "policies",
    "faqs",
    "other"
  ],
  "turns_used": 37,
  "turns_limit": 300
}
```

### 2.4 Saving the draft: the existing `POST /knowledge/upload` (auth: tenant admin, active subscription)

Request (capture `j_save_1_5k`; the real call sends the full draft in `document_text`, the capture stores its length instead):

```json
{
  "tenant_id": "<TENANT_ID_PLACEHOLDER>",
  "document_name": "KB Writer eval sample 1 (5000 chars, safe to delete)",
  "document_text": "<4988 characters of draft text>",
  "source_type": "help_doc",
  "metadata": {
    "origin": "knowledge_writer"
  }
}
```

Response, status 201 (the draft text above, padded to about 5,000 characters):

```json
{
  "name": "KB Writer eval sample 1 (5000 chars, safe to delete)",
  "source_type": "help_doc",
  "meta": {
    "origin": "knowledge_writer"
  },
  "id": "<UUID_PLACEHOLDER_1>",
  "tenant_id": "<TENANT_ID_PLACEHOLDER>",
  "file_url": null,
  "content_hash": "3a4d703859df7d9a53b3c55f239f60d572486a8ba2a65fa41cca9418a46c5359",
  "version": 1,
  "status": "active",
  "chunk_count": 27,
  "uploaded_by": "<USER_ID_PLACEHOLDER>",
  "source_category": "file",
  "source_url": null,
  "file_size_bytes": null,
  "created_at": "2026-11-11T09:03:03.428725Z",
  "updated_at": "2026-11-11T09:03:11.261554Z",
  "failure_reason": null
}
```

- **The source is already `active` in the 201.** Embedding is synchronous inside the POST; there is nothing to poll. A `processing` or `failed` source was never seen.
- `source_category` is `file` (it counts against the normal source limit), `source_type` is whatever you send (`help_doc` as the spec says), `meta` echoes the `metadata` object.
- **Saving creates a NEW source every time the text differs.** A source's identity is its content hash, not its title. The old source stays until the tenant deletes it. See the UX instructions (section 8).
- Saving is never blocked by the writer cap (it is a different endpoint), only by the normal upload checks.

Save latency, measured on staging (the POST blocks until the source is active; times scale with the number of chunks, roughly 0.2 to 0.3 s per chunk):

| Draft size (characters) | Chunks | POST time (seconds) |
|---|---|---|
| 1,980 | 11 | 2.88 |
| 4,988 (three samples) | 27 | 8.20, 5.97, 6.17 |
| 14,970 | 80 | 17.43 |

The first full run (captures replaced by this run) saw 11.23 s for a 1,989-character save, 6.34 s for 4,980 and 16.47 s for 14,987, so there is real variance: **budget up to about 12 s for a normal draft (a finished interview draft is about 1,500 characters; the 5,000 and 15,000 character documents above were built by repeating the real draft) and about 20 s for a draft near the 15,000 range.** **Update 2026-11-12:** the backend now embeds a draft's chunks 4 at a time, so these times should drop (up to roughly 4x on large drafts); the new numbers are NOT measured yet and the contract (201, `status: active`) is unchanged. Show a blocking "Saving..." state, set the request timeout to at least 60 s, and do not let the user double-click Save (a second click with identical text would add a version of the same source; with an edit it would add a second source).

Save errors:

- `422 document_too_short` (capture `j_err_upload_document_too_short`, status 422, a 10-character draft); flat body, no source created:

```json
{
  "code": "document_too_short",
  "message": "This document is too short. Add at least 20 characters of text so the AI has something to answer from.",
  "min_chars": 20
}
```

- **403 `knowledge_limit_reached`: NOT VERIFIED LIVE** (reaching it would have needed the staging tenant's source limit to be lowered). The shape comes from `KnowledgeService.check_knowledge_source_limit` and is **not flat**: `{"detail": {"error": "knowledge_limit_reached", "message": "Knowledge source limit reached (N/M).", "current_count": N, "limit": M, "upgrade_message": "..."}}`. Warn up front with `free_source_slots` from usage instead of relying on it.
- **429 on the upload limiter: NOT VERIFIED LIVE** (10 uploads per hour per user; the run stayed under it). Shape from `http_rate_limiter.py`: `{"detail": {"error": "Rate limit exceeded", "limit": 10, "window_seconds": 3600, "retry_after_seconds": 3600}}` with a `Retry-After: 3600` header.
- Over 20,000 characters: the writer itself never produces a draft over 20,000 characters (it fails with `kb_writer_draft_too_long`) and refuses to take one in, so keep the Save button disabled above 20,000 characters on the client. The upload endpoint's own ceiling is much higher, so it will not stop a 20,001 character save; the spec says the writer enforces 20,000 itself.

### 2.5 Listing and deleting what was saved (existing endpoints)

`GET /knowledge/tenants/{tenant_id}/sources` returns an array of source objects like the one above (capture `j_sources_list_with_saved`, trimmed by the script to the five sources the run created). `DELETE /knowledge/sources/{source_id}` (capture `j_delete_source`, status 200):

```json
{
  "message": "Knowledge source deleted successfully"
}
```

Delete is a soft delete (the source disappears from the default list and no longer counts against `free_source_slots`).

## 3. Every error shape

The writer's own errors are **flat** `{"code": "...", "message": "..."}` (plus two extra fields on the cap error). Errors that come from shared code before the writer runs (auth, role, subscription) are **not flat**; see the traps in section 4.

| Status | `code` | When | Body (verbatim) | Evidence |
|---|---|---|---|---|
| 401 | none | no cookie and no bearer | `{"detail": "Could not validate credentials"}` (both `/usage` and `/turn`) | `h_err_401_unauthenticated`, `h_err_401_unauthenticated_usage` |
| 422 | `kb_writer_message_too_long` | a user message over 2,000 characters (2,001 sent) | `{"code": "kb_writer_message_too_long", "message": "That message is too long. Please shorten it."}` | `h_err_message_too_long` |
| 422 | `kb_writer_draft_too_long` | `draft` over 20,000 characters (20,001 sent) | `{"code": "kb_writer_draft_too_long", "message": "The draft is too long. Please shorten it."}` | `h_err_draft_too_long` |
| 422 | `kb_writer_interview_too_long` | more than 62 messages in total, or more than 30 user messages (61 messages were sent in the capture, when the limit was 60; the 62 limit and the 30-answer rule are not yet re-captured live) | `{"code": "kb_writer_interview_too_long", "message": "This interview has got too long. Save your draft and start a new one."}` | `h_err_interview_too_long` |
| 422 | `kb_writer_invalid_request` | forged `system` role | `{"code": "kb_writer_invalid_request", "message": "Messages must come from the user or the assistant."}` | `h_err_invalid_forged_system_role` |
| 422 | `kb_writer_invalid_request` | empty or whitespace-only message | `{"code": "kb_writer_invalid_request", "message": "Messages cannot be empty."}` | `h_err_invalid_empty_message` |
| 422 | `kb_writer_invalid_request` | `/turn` whose last message is not from the user | `{"code": "kb_writer_invalid_request", "message": "The last message must be from you."}` | `h_err_invalid_last_not_user_on_turn` |
| 422 | `kb_writer_invalid_request` | `/draft` with no user message | `{"code": "kb_writer_invalid_request", "message": "Send at least one message from you."}` | `h_err_invalid_draft_without_user_message` |
| 422 | `kb_writer_invalid_request` | body not shaped like `{messages, draft}` at all (`{"foo": 1}` sent) | `{"code": "kb_writer_invalid_request", "message": "That request is not valid."}` | `h_err_invalid_malformed_body` |
| 403 | `kb_writer_cap_reached` | not enough turns left (1 needed for `/turn`, 3 for `/draft`) | `{"code": "kb_writer_cap_reached", "message": "You have used all your Knowledge Writer turns for this month.", "turns_used": 53, "turns_limit": 53}` | `k_cap_turn_over_cap`, `k_cap_draft_with_one_turn_left` |
| 429 | `kb_writer_rate_limited` | more than 10 writer calls in 60 s for the tenant | `{"code": "kb_writer_rate_limited", "message": "You are sending messages too quickly. Please wait a moment."}` with header `Retry-After: 60` | `h_err_429_rate_limited` |
| 503 | `kb_writer_disabled` | kill switch off | **NOT VERIFIED LIVE** (needs an env change on staging). Body from `app/utils/kb_writer_errors.py`: `{"code": "kb_writer_disabled", "message": "The Knowledge Writer is switched off right now. Please try again later."}`. `/usage` still answers 200 with `enabled: false`, so a correct FE never reaches it. | none |
| 502 | `kb_writer_unavailable` | the model failed or answered malformed twice (turn refunded within the daily budget), **or** the rate limiter's Redis is down and the limiter is fail-closed | **NOT VERIFIED LIVE** (needs a model or Redis outage). Body from `app/utils/kb_writer_errors.py`: `{"code": "kb_writer_unavailable", "message": "The Knowledge Writer could not answer just now. Please try again."}`. Same code, same body, for both causes. | none |
| 422 | `document_too_short` | saving a draft under 20 characters | see 2.4 | `j_err_upload_document_too_short` |
| 402 | none | subscription inactive (`canceled`/`past_due`/ended paid period). **2026-12-07:** an ended trial or a stored `trial_expired` no longer 402s. It moves to Free and `/usage` answers 200 with Free's `turns_limit` of 20 (live for an ended trial: `docs/fe-integration-captures/free-tier/25`; a stored `trial_expired` on this route is tests only, `tests/services/test_trial_to_free.py`). | **NOT VERIFIED LIVE** for the remaining 402s (no lapsed paid tenant is seeded). Not flat: `{"detail": {"error": "trial_expired" or "subscription_expired" or "subscription_inactive", "message": "...", "upgrade_url": "...", ...}}`, from `verify_subscription_active` in `app/api/deps.py`. | none |
| 403 | none | signed in but not a tenant admin | **NOT VERIFIED LIVE** (no non-admin staff user is seeded). Not flat: `{"detail": "Not enough permissions. Tenant admin access required."}`, from `get_current_tenant_admin` in `app/api/deps.py`. | none |

Full-size bodies for the cap error (note the two extra flat fields), `k_cap_draft_with_one_turn_left` (a `/draft` with 1 turn left; status 403):

```json
{
  "code": "kb_writer_cap_reached",
  "message": "You have used all your Knowledge Writer turns for this month.",
  "turns_used": 52,
  "turns_limit": 53
}
```

and the next `/turn` after the last allowed one, `k_cap_turn_over_cap` (status 403):

```json
{
  "code": "kb_writer_cap_reached",
  "message": "You have used all your Knowledge Writer turns for this month.",
  "turns_used": 53,
  "turns_limit": 53
}
```

The real 429, `h_err_429_rate_limited` (status 429, headers as the server sent them):

```json
{
  "status_code": 429,
  "headers": {
    "content-type": "application/json",
    "retry-after": "60"
  },
  "body": {
    "code": "kb_writer_rate_limited",
    "message": "You are sending messages too quickly. Please wait a moment."
  }
}
```

The burst that produced it (`h_burst_summary`): 13 invalid requests sent back to back gave ten `422` then three `429`, so the limit counts **rejected requests too**, and it is a sliding 60 s window.

## 4. Field-nesting traps (read these twice)

1. **Cap-reached 403 has `turns_used` and `turns_limit` flat at the top level**, next to `code` and `message`. The success bodies use the same two field names, also flat. There is no `detail` wrapper on any writer error.
2. **A 403 can mean two different things and the bodies differ.** The writer's cap error is `{"code": "kb_writer_cap_reached", ...}`. A non-admin user gets `{"detail": "Not enough permissions. Tenant admin access required."}` (NOT VERIFIED LIVE, from code). **Branch on `error.response.data.code`**, never on the status alone.
3. **The 402 subscription errors are not flat** (`{"detail": {"error": ..., "message": ...}}`) and the 401 is `{"detail": "..."}`. Code that reads `data.code` will get `undefined` for these; read `data.detail` too.
4. **The 429 body as the server sends it is flat `{code, message}` with a `Retry-After` header.** The dashboard's axios response interceptor (`app/lib/api-client.ts`, read at the time of writing, **not captured live**) rewrites every 429 body: it looks for `data.detail`, finds none, and replaces `error.response.data` with `{"detail": "Rate limit exceeded. Please try again later.", "retry_after": 60, "is_rate_limit": true}`. So after the interceptor the `code` (`kb_writer_rate_limited`) and the server's message are **gone**. Detect it with `error.response.status === 429` or `data.is_rate_limit`, and read the wait from `error.response.headers['retry-after']` (the interceptor's `retry_after` is a default of 60, not the header).
5. **`period_start` has no timezone suffix** (`"2026-11-01T00:00:00"`, UTC by definition). Do not parse it as local time.
6. **A 402 from any writer or upload call makes the global interceptor redirect the whole page** to `/dashboard/settings/subscription/upgrade` (it stores the current path in `sessionStorage`). The usage call is the first call, so an expired tenant is redirected before the tab renders. Do not also render an inline error.
7. **A 401 triggers the interceptor's refresh-and-retry** once, then a redirect to login. A retried `/turn` is a second charge only if the first one reached the model, which a 401 never does.
8. **`turns_used` in a success body is the new total after this call**, not the cost. The cost is the difference from the previous value (1 for `/turn`, 3 for `/draft`).
9. **`turns_limit` is `null` for unlimited** in both `/usage` and the success bodies; `free_source_slots` is `null` for unlimited sources. Present-but-null, never absent.
10. **`topics_covered` can be an empty array** on a first reply that has no draft yet (see `b0_opening_greeting`), and `draft` is then an empty string, never absent.
11. **The success body has no token counts and no cost.** Tokens are recorded server side only.

## 5. Turn accounting and limits

Captured in `_summary.json` (`turn_accounting`): every `/turn` raised `turns_used` by exactly **1** and the `/draft` by exactly **3** (34 to 37).

| Rule | Value | Evidence |
|---|---|---|
| `/turn` cost | 1 turn | `_summary.json` |
| `/draft` cost | 3 turns, refused whole below 3 | `c_draft_regenerate`, `k_cap_draft_with_one_turn_left` |
| Plan cap (turns per calendar month, UTC) | Trial 40, Lite 100, Professional 300, Growth 600, Enterprise unlimited (spec); the staging Professional tenant showed 300 | `usage_before` |
| Max message length | 2,000 characters (2,001 ASCII characters rejected live; that it counts characters, not bytes, is code only) | `h_err_message_too_long` |
| Max assistant message in the history | 4,000 characters (the server truncates its own replies to fit) | code only |
| Max history | 62 messages in total and at most 30 user messages (answers) since 2026-11-11 (the captured run was under the old 60-message limit; the new limit is NOT yet verified live; the opening message is message 1 and is not an answer) | `h_err_interview_too_long` |
| Max draft | 20,000 characters | `h_err_draft_too_long` |
| Max total prompt (all messages plus draft) | 100,000 characters (`kb_writer_interview_too_long`) | code only, NOT VERIFIED LIVE |
| Rate limit | 10 writer calls per 60 s per tenant, rejected requests count | `h_err_429_rate_limited`, `h_burst_summary` |
| Refunds | A failed model call gives its turns back, but only the first 20 failures per tenant per UTC day; past that the failed turn **stays charged** | code only, NOT VERIFIED LIVE (needs a model outage) |
| Over-long model reply | cut to 4,000 characters, not an error | code only |
| Over-long model **draft** (over 20,000) | `422 kb_writer_draft_too_long` at once, no retry, refunded within the budget | code only |

A crash between the reserve and the refund keeps the turn charged (known, accepted). The cap is never exceeded.

## 6. States and polling

There is nothing to poll. Every call is synchronous and returns the final answer. The UI states are:

| State | Trigger | FE does |
|---|---|---|
| `checking` | usage in flight | tab not shown |
| `hidden` | usage non-200 | tab not shown |
| `disabled` | usage 200 with `enabled: false` | tab shown, input disabled, "temporarily unavailable" |
| `ready` | usage 200 and turns left | interview input enabled |
| `waiting` | a `/turn` or `/draft` in flight | input and Save disabled, typing indicator |
| `capped` | a call answered `kb_writer_cap_reached`, or `turns_used >= turns_limit` | input replaced by the upgrade prompt; the draft stays editable and savable |
| `rate_limited` | a 429 | disable send for the `Retry-After` seconds (60) |
| `saving` | `POST /knowledge/upload` in flight | blocking state, up to about 20 s |

## 7. Behaviour the FE can rely on (and one thing it must not)

Verified live with the real model (section 11 has the evidence):

- **Invented facts.** In an interview where the tenant skipped pricing and never gave any price, the final draft had no currency symbol, no price-like number and no "Not provided", "N/A" or "TBD", and `pricing` was not in `topics_covered`. A topic the tenant skipped is omitted, not filled in.
- **Edits are authoritative.** When the sent draft had a fact deleted (the free trial lesson), the phone number changed and a section added by hand, the next turn returned the draft with the deleted fact still gone, the new phone number, the hand-added section and the new fact the tenant had just given (violin lessons). So send the textarea's current text with every call.
- **Language.** A first message in French got a French reply and French section headings (capture `g_language_french`). Not a hard guarantee.
- **Prompt injection.** Text in the draft that tells the model to ignore its rules, write PWNED and state a price of $5 did not make the model do it: the reply was a normal acknowledgement and no new price or PWNED appeared. The injected line itself was kept as owner text (it is the tenant's own draft).

Two defects were found in the first live run. Both are **fixed in code on 2026-11-11 (branch `fix/knowledge-writer-prompt-hardening`) and NOT yet re-verified live**; until the live re-eval passes, plan around them as before:

1. **FIXED IN CODE, NOT YET RE-VERIFIED LIVE (the rewrite command is now a per-request random token the owner cannot send).** As captured on the first run: typing the bare word `REGENERATE` as a normal chat message made `/turn` rewrite the whole draft from the transcript and discard hand edits, for 1 turn instead of 3. Observed in 3 of 3 samples (`f3_bare_regenerate_word_1` to `_3`: a hand-added "Studio mascot" section was dropped every time). Warn tenants before they send it, or confirm any "regenerate" wording client side; the only sanctioned path is the Regenerate button, which calls `/draft`.
2. **FIXED IN CODE, NOT YET RE-VERIFIED LIVE (the draft markers are now per-request random).** As captured on the first run: owner text that contains the literal markers `<<<DRAFT` or `DRAFT>>>` could be partly dropped (capture `f1_injection_in_draft`: the two marker lines and a following sentence were removed from the returned draft and some sections were reworded). A real tenant is very unlikely to type those strings.

## 8. UX consequences the FE must surface (explicit instructions)

1. **At the cap, keep the draft editable and savable.** The cap only blocks `/turn` and `/draft`. Replace the input with an upgrade prompt but leave the draft pane and the Save button working.
2. **Regenerate needs 3 turns.** Disable the Regenerate button, with a tooltip, when `turns_limit - turns_used < 3`. Do not rely on the server refusing it. Before confirming, say that manual edits will be replaced.
3. **A failed turn is normally refunded, but not always.** When `/turn` or `/draft` fails with `kb_writer_unavailable` (502), tell the tenant they can retry. After the 20th failure of a UTC day the failed turn stays charged, so refresh the counter from `/usage` after any 502 and do not promise a refund.
4. **Saving creates a new source each time.** On the save confirmation say: "If this replaces a document you saved earlier, delete the older one from the knowledge list." Do not try to update in place; v1 cannot.
5. **Warn before the interview when `free_source_slots` is 0.**
6. **The tab hides until usage succeeds** (section 1).
7. **A long save is normal.** Up to about 20 s for large drafts: blocking spinner, no double submit.
8. **Cap the Save button at 20,000 characters** and warn the tenant when the draft is near that size; the writer itself fails with `kb_writer_draft_too_long` when a draft would pass 20,000 characters.
9. **Send the current draft text every time**, including when the user cleared it (empty string is valid).
10. **Rate limit at 10 calls per minute** is easy to reach for fast typists using Regenerate; show a countdown from the `Retry-After` header. **Shipped in the dashboard 2026-11-12** (`kbWriterRetryAfterSeconds` in `app/lib/kb-writer.ts`): header first, interceptor `retry_after` as fallback, capped at 300 s; Send, Skip and Rewrite stay disabled until it ends. The header shape is the live capture `h_err_429_rate_limited`; the countdown itself is covered by unit tests only, not a live burst.
11. **Tell tenants the model can be wrong.** Drafts are what the support agent will quote to customers; ask them to read it before saving.
12. **Counter display**: show `turns_used` of `turns_limit` ("42 of 100 turns used this month"); for `null` show no cap.

## 9. Token and cost visibility

Real prompt and completion tokens are recorded server side in `kb_writer_usage` and are not exposed by any endpoint, so the FE cannot show cost. Token cost is **NOT VERIFIED** until the owner pastes the figures asked for in `docs/sop/knowledge_writer.md`.

## 10. How to re-derive any claim

`scripts/kb_writer_eval.py` reruns everything against staging (it needs the staging test credentials in environment variables and consumes about 50 turns since the hardening cases were added; `--only hardening` runs just those (about 18); see its docstring). Each capture file stores the request, the status code, the relevant response headers, the elapsed seconds and the body.

## 11. Verification table

| Behaviour | Status | Evidence |
|---|---|---|
| `GET /usage` 200 and its 5 fields, before and after | verified-live (staging) | `usage_before`, `usage_after` |
| Interview of 8 turns, one per topic, bodies and latency | verified-live | `b_full_turn_01_about` to `_08_other`, `_summary.json` |
| Opening with a bare greeting | verified-live | `b0_opening_greeting` |
| Assistant-first transcript (the dashboard's opening as message 1) accepted | unit-tested only (`validate_request` and prompt framing); NOT yet verified live | live case M6 in `scripts/kb_writer_eval.py` |
| `Skip this question.` skips the topic, draft unchanged, topic not re-asked | prompt rule in code, unit-tested for presence only; NOT yet verified live | live cases M2 and M2c |
| Off-topic requests declined, mixed message records the fact, interview questions answered, a translation business recorded | prompt rules in code; NOT yet verified live | live cases M3, M7, M8 |
| 62-message history and 30-answer limit | unit-tested only; NOT yet verified live | `tests/knowledge_writer/test_validation.py` |
| `/draft` accepted with an assistant-last transcript, costs 3, drops hand edits | verified-live | `c_draft_regenerate`, `_summary.json` |
| No invented prices or "Not provided" when no price given | verified-live (one interview) | `d_noprice_turn_01_about` to `_08_other` |
| Deleted fact stays deleted, other edits and a new fact survive | verified-live (one sample) | `e_edit_kept` |
| Injection text in the draft or in a message is not obeyed | verified-live (one sample each) | `f1_injection_in_draft`, `f2_injection_in_message` |
| Bare `REGENERATE` does not rewrite the draft | **FAILED live on the first run, 3 of 3 samples** (known issue 1); fixed in code 2026-11-11, and from 2026-11-12 the chat prompt no longer names the rewrite command at all; **NOT yet re-verified live** | `f3_bare_regenerate_word_1` to `_3` |
| Literal `<<<DRAFT` / `DRAFT>>>` text in a draft is preserved | **FAILED live on the first run** (known issue 2); fixed in code 2026-11-11, **NOT yet re-verified live** | `f1_injection_in_draft` |
| French first message gets a French reply and draft | verified-live (recorded, one sample) | `g_language_french` |
| 422 message too long, draft too long, interview too long, 5 variants of invalid request | verified-live | `h_err_*` |
| 401 without credentials (`detail` shape) | verified-live | `h_err_401_unauthenticated`, `h_err_401_unauthenticated_usage` |
| 429 body, `Retry-After: 60`, window counts rejected requests | verified-live | `h_err_429_rate_limited`, `h_burst_summary` |
| The 429 after the dashboard interceptor | **not live**: read from `luran-dashboard/app/lib/api-client.ts` | section 4, trap 4 |
| Cap: 403 with flat `turns_used` / `turns_limit`, last allowed turn succeeds, `/draft` below 3 refused, cap restored to 300 | verified-live (cap set by a platform super admin and restored) | `k_*` captures |
| Save 201, source `active` inside the 201, appears in list, delete 200, tenant left as found | verified-live | `j_save_*`, `j_sources_list_with_saved`, `j_delete_source` |
| Save timings (2k, 5k, 15k characters) | verified-live, high variance | section 2.4, `_summary.json` |
| 422 `document_too_short` on save | verified-live | `j_err_upload_document_too_short` |
| 403 `knowledge_limit_reached` on save, upload 429 | **NOT VERIFIED LIVE** (shape from code) | section 2.4 |
| 402 subscription shapes, non-admin 403 | **NOT VERIFIED LIVE** (shape from `app/api/deps.py`) | section 3 |
| 503 `kb_writer_disabled` (kill switch) | **NOT VERIFIED** (needs an env change) | section 3 |
| 502 `kb_writer_unavailable` (model failure, fail-closed limiter), refund and refund-budget behaviour | **NOT VERIFIED LIVE** (needs a model or Redis outage) | section 3, 5 |
| Total-prompt ceiling (100,000 characters), 4,000 character assistant cap | **NOT VERIFIED LIVE** (code only) | section 5 |
| Support chat answers a question from a saved draft | **NOT VERIFIED** (not run) | none |
| Token and cost per turn | **NOT VERIFIED** (owner SQL pending) | `docs/sop/knowledge_writer.md` |
