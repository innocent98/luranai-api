# Site Builder editing (B3): edit engine, AI chat edit, direct ops, undo and redo (2026-12-18)

**What shipped:** the editing half of the AI Site Builder in `luran-api`. A Python port of the renderer repo's `applyEditOps`, proven against the shared 70-case ops corpus; `POST /sites/{id}/edit` (AI chat edit), `POST /sites/{id}/ops` (direct edits from the editor's own controls), `POST /sites/{id}/undo` and `/redo`. Ships dark behind `SITE_BUILDER_ENABLED`.

Branch `feature/site-builder-edit`, stacked on `feature/site-builder-generation` (PR [#279](https://github.com/innocent98/luranai-api/pull/279)) on `feature/site-builder-core` (PR [#278](https://github.com/innocent98/luranai-api/pull/278)). PR: see the checklist entry. FE guide: `docs/fe-integration-guide-site-builder-edit.md` (41 live captures).

## Why
B2 writes a site once. The product is the conversation after it: "make the hero darker", "add an FAQ about delivery", plus the editor's own typing and dragging. Both must go through one engine so the same safety rules protect every edit, and both must be undoable.

## How: the decisions that matter
| Decision | Why | Rejected |
|---|---|---|
| **One engine, ported, not re-designed** (`edit_engine.apply_edit_ops`): atomic, pure, id-addressed, strict (unknown fields are errors), the whole result is revalidated, no NEW dangling anchors, `null` clears an optional field, arrays are replaced. Parity test `test_edit_engine_parity.py` runs all 70 `fixtures/contract/ops` files (result, error set `(code, opIndex, path)` and safety label). | The renderer and the API must agree on what an edit means. A shared corpus makes drift a failing test. | Re-implementing from the doc; a looser merge. |
| **Validator learned `anyOf` and `null`** (`contract/validate.py`). The ops schema uses `afterSectionId: anyOf[string, null]`. | The corpus failed 9 cases without it. | Special-casing the ops schema. |
| **Safety verdict** (`evaluate_edit_safety`): `mass_delete` needs confirmation (>= 3 sections removed and at least half), `bulk_link_rewrite` refused (2+ new URLs on a new host), `unsafe_text` refused (new strings with markup or script URLs). | A prompt-injected or mistaken edit cannot silently gut or hijack a live site. | A per-request model judgement. |
| **Platform fields are not editable** (`edit_guard.platform_field_errors`): `chat.tenantId` / `chat.publicKey` are stripped from what the model sees and any change is an error, for AI and direct edits alike. | They route widget conversations to a tenant. | Trusting the prompt. |
| **AI edits are grounded** (`edit_guard.ungrounded_additions`, reusing the generation linter): new phone, e-mail, price, offer, statistic, credential or link must already be on the site or in the owner's own instruction. A failure is fed to the one repair round. | Same hard gate as generation: no invented claims on a live business site. | Warn-only. |
| **The AI edit runs synchronously in the request** (2 to 7 s), no worker and no queue. The model call holds no database transaction (`commit` after reserve and mark-running). | Interactive; a job to poll would be worse UX. A held transaction across a 5 s model call would pin a connection. | An arq job like generation. |
| **`Idempotency-Key` and `base_version_id` are required** on `/edit`; a draft that moved during the model call fails the edit for free (409 `stale_draft`). | A retried POST never charges twice; an edit made against a draft the owner is no longer looking at is never saved. | Last write wins. |
| **Charging**: applied -> job `succeeded` (one edit). Unsupported / clarify / noop -> `canceled`, free. Rejected after one repair, model errors -> `failed`, free. The outcome is stored in `job.request["outcome"]` so a replay answers identically with no migration. | Tenants pay only for edits that changed their site. | Charging every call. |
| **Abuse caps for the free outcomes**: `SITE_BUILDER_MONTHLY_FAILED_EDITS_CAP` (30) and `SITE_BUILDER_MONTHLY_DECLINED_EDITS_CAP` (200) -> 429 `too_many_failed_edits` / `too_many_declined_edits`. Rate limits: 20 AI edits a minute, 120 direct ops a minute per user. | Free outcomes still cost tokens; a loop of free "unsupported" answers must not be unbounded. | No cap (a cost-amplification path). |
| **Direct ops write no job row**, so they never reach the meter; they still need the `site_edits` entitlement (a lapsed account cannot edit) and, to confirm a mass delete, `confirm_mass_delete: true`. | Typing a title must never use up AI edits. | Counting them. |
| **Undo and redo move the draft pointer** (`SiteService.move_draft`, `expected_current` guards the race); they create no version. Only `edit` and `direct` versions with a parent can be undone; redo needs the id undo returned and a parent equal to the current draft. | Versions are immutable history; moving a pointer cannot lose anything. | Writing a "revert" version for every undo. |
| **Model sees a compact site**: ids, a digest of sections and the selected / relevant sections in full; its block catalogue is derived from the vendored schema (`describe_schema()`). `editor.propose_edit` uses JSON mode (not strict structured outputs: the ops schema is too open for strict mode) with one repair. | Cheap (about $0.0009 an edit) and fast. | Sending the whole spec every time. |

## What's involved
| Area | Paths |
|---|---|
| Engine | `app/site_builder/edit_engine.py`, `edit_diff.py` (the `changes` list), `edit_guard.py`, `contract/validate.py` (`edit_ops_schema`, `anyOf`, `null`) |
| Model | `edit_prompt.py`, `editor.py`, `llm.py` (`TASK_EDIT`, per-call timeout) |
| Service and API | `edits.py`, `service.py` (`move_draft`), `ledger.py` (`record_declined`, edit caps, `find_by_key`), `usage.py` (`count_declined_jobs`), `app/api/v1/endpoints/sites.py` (`/edit`, `/ops`, `/undo`, `/redo`), `app/schemas/site.py`, `app/utils/http_rate_limiter.py` |
| Config | `SITE_BUILDER_EDIT_{MODEL,EFFORT,MAX_OUTPUT_TOKENS,CALL_TIMEOUT_S,MAX_REPAIRS}`, `SITE_BUILDER_MONTHLY_{FAILED,DECLINED}_EDITS_CAP` |
| Evidence | `scripts/capture_site_edit.py`, `docs/fe-integration-captures/site-builder-edit/`, `scripts/run_site_edit_eval.py`, `docs/site-builder/edit-evals/2026-12-18-gpt-6-luna-b3/` |
| Migrations | none (no new column: the outcome lives in the existing `request` JSON) |

## Verification
* Tests (`tests/site_builder`, local, touched area only; CI runs the rest): `test_edit_engine_parity.py` (all 70 corpus files), `test_edit_api.py` (50 cases: applied, replay, key reuse, stale, repair, rejection, grounding, platform fields, unsafe text, mass delete, caps, plan limit, roles, tenant isolation, direct ops, undo/redo, commit-on-every-write), `test_edit_units.py`.
* **Live** (real API, real Postgres and Redis, real `gpt-6-luna`): 41 captures. The run **found a real bug the tests could not**: direct ops, undo and redo never committed (the test session is shared with the app, so a missing `commit` passes silently). Fixed, with a regression test that counts commits.
* **Edit evaluation** (`scripts/run_site_edit_eval.py`, 21 requests incl. injection attempts): 20/21 inside the accepted outcomes, 0 repairs; 14 applied, 6 unsupported, 1 clarify; p50 2.4 s, p95 5.2 s, $0.019 total. The design gate "edit p95 <= 5 s" is **0.2 s over on a sample of 21**: borderline, not claimed as met.
* Not exercised live: provider failure mid-call (503 `model_error`), a draft that moves during the model call, an unexpected crash (tests only).

## Operate / roll back
* Ships dark with the rest of the Site Builder. No worker is needed for edits. Model per task: `SITE_BUILDER_EDIT_MODEL` (empty = `OPENAI_LLM_MODEL`).
* Cost watch: `site_generation_jobs` rows of kind `edit` by `status` and `error_code` (`edit_rejected`, `unsupported`, `model_error`) and `cost_usd` by tenant.
* Roll back: revert the branch; no migration. Versions written by edits (`source` `edit` / `direct`) stay valid history.

## Opus review fixes (PR #282, 2026-12-19)
One High, three Medium, three Low; each has a test that failed on the old code (`tests/site_builder/test_edit_review_fixes.py`, `test_edit_api.py`).
| # | Finding | Fix |
|---|---|---|
| High 1 | An external link in `price_list.itemCta` passed grounding: `walk_actions` only knew five CTA keys and `_url_fields` skipped every `href` | `walk_actions` yields EVERY object whose `kind` is a contract action kind, anywhere in the spec (a contract change cannot hide one again); `edit_guard` no longer skips an `href` that is not a link action, and any other string that is a web address is denied by default. The generation lint shares `walk_actions`, so it is fixed too |
| Medium 2 | `confirm_mass_delete=true` also waived the bulk-link and unsafe-text checks | `evaluate_edit_safety` computes all three independently (`also` lists the rest); `apply_direct` waives only `mass_delete` |
| Medium 3 | Model text shown to the owner (`reason`, `suggestion`, `question`, `summary`) unchecked and unbounded | `editor.owner_text`: 200 characters, fixed sentence when it holds a URL, markup, e-mail, phone, domain or script text. The FE guide says to render it as plain text |
| Medium 4 | `ai_edit_site` is a sync route holding a thread for up to ~105 s | `ledger._check_edit_inflight`: at most 2 AI edits in flight per tenant (429 `edit_busy`) and 12 overall (429 `editor_busy`), under the tenant lock; rows older than `SITE_BUILDER_EDIT_INFLIGHT_WINDOW_S` (180 s) are ignored so a crash cannot block anyone. Idempotent replays are not limited |
| Low 5 | `_UNSAFE_TEXT` missed `javascript :`, `data: text`, `alert(`, injection residue | also applies the generation lint's hostile pattern to folded text |
| Low 6 | Phone grounding matched concatenated digits | each phone-like run in the request is matched on its own |
| Low 7 | `update_section` array replacement for sections the model saw only as a digest; big item drops | blind replacements are a repair problem (the full section is then shown); an edit that removes at least 3 items and at least half of a list of 4+ returns a `clarify` |
New config: `SITE_BUILDER_EDIT_MAX_INFLIGHT_PER_TENANT` (2), `SITE_BUILDER_EDIT_MAX_INFLIGHT_GLOBAL` (12), `SITE_BUILDER_EDIT_INFLIGHT_WINDOW_S` (180). Rejected alternative for Medium 4: an async route with an async provider client (a larger change to the LLM layer; the cap bounds the exposure now). The global count is read without a lock (a safety valve, off by a few is fine).

## What counts against the monthly allowance
Unchanged from the generation SOP, now enforced in code: **applied AI edits and generations count**; direct edits, undo and redo, and every unsupported / clarify / noop / rejected / failed AI answer do not.

## Follow-ups
* Design-quality scoring of AI edits (does "more luxurious" look better?) needs renderer screenshots and raters.
* `recent` (last instructions) is accepted and shown to the model but not yet sent by any client; confirm the editor sends it for follow-ups.
* Contract re-sync (renderer M2: new blocks and fonts) must also teach `edit_prompt` the new block catalogue; it is derived from the schema, so a re-sync should do it, but a real model call must confirm.
* Edit p95 is at the 5 s gate; if it matters, test `SITE_BUILDER_EDIT_EFFORT=none` and a smaller context.
