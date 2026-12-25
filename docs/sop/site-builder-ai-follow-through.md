# Site Builder: the assistant follows through (stream Q11, 2026-12-25)

**What shipped.** The chat-first builder AI now does what was asked, completely, in one turn, and reports truthfully.
(1) On "fill all the image spaces" every empty space ends filled: Unsplash first (retried with broader words), then an AI
picture within the allowance, else the designed fallback art, and the reply names each space that stayed empty and why.
(2) The reflexive "replace them before you publish" lecture and the timid refusals are gone. (3) The edit call now **reads the
conversation** (the assistant's own earlier answers included) and the **list of picture spaces**, so "the ones you sketch", "these",
"all image spaces" have a referent. (4) A one-line `@@plan` is shown first, and a final line counted from the site diff
(never from the model) says what changed. (5) The edit prompt lost its wizard-era contradictions and about 5% of its size.
(6) People pictures can be filled as **samples** (when the owner says practice or asks for them), marked so the publish dialog lists them and asks for confirmation. PR: backend `feature/ai-follow-through` into `develop` (not merged by this stream). No migration, no new endpoint, no new SSE event.

## Why (root causes, found by reading the code against Adebayo's staging thread)

Thread `67c16a10-...`, site `0a24f20d-...` (Professional photographer portfolio): he asked for free Unsplash images on all spaces,
got 4 photos, "could not add one", "left home gallery 2 empty on purpose", and the replace-before-publish lecture. His follow-up
("just add image every image spaces... this is for practice, and not going public. I need all image spaces to be filled") was not understood.

| # | Root cause | Where |
|---|---|---|
| 1 | The edit call saw **only the newest message plus the project brief**, and the brief records only the customer's statements. The assistant's earlier turns were invisible, so "the ones you sketch", "these", "all image spaces" had no referent | `engine/edit.py::edit_messages`, `engine/brief.py` |
| 2 | In `_paint`, **any stock mention returned early** (`skipped="stock_asked"`): no AI fallback, no coverage pass. A stock miss (`no_results`) left the slot empty, and only slots the model named with `stock=` were tried, with **one query** and no broadening | `engine/pictures.py` |
| 3 | **People slots were always excluded**, with no override, and the note repeated "left X empty on purpose" and the stand-in lecture | `engine/pictures.py::PictureReport.note` |
| 4 | Caps (`SITE_AI_EDIT_IMAGES_MAX=4`, `SITE_STOCK_PHOTOS_MAX_PER_EDIT=6`) ignored "all image spaces" | `engine/pictures.py` |
| 5 | A model answer with **no ops** ("declined") never reached the picture hook, so "fill all spaces" answered with words alone did nothing | `engine/edit.py::edit_bundle` |
| 6 | The model wrote its reply **before** the pictures existed, so its counts and claims could contradict what happened. Nothing verified the outcome | `engine/edit.py` |
| 7 | The edit prompt was the full build guide plus the edit format: "write the whole site" next to "the smallest set of blocks", plus build-only "Page depth" and "What to say in @@reply" | `engine/prompts/__init__.py` |

## How

| Piece | Decision |
|---|---|
| `engine/follow_through.py` (new, pure: no DB, no model) | `read_intent` (practice, all spaces, people, stock vs AI; practice counts from the last 5 earlier messages, the rest only from the newest), `stock_queries` (up to 4 queries, specific to broad), `diff_summary` (counts from the bundles), `clean_reply`, `spaces_listing` |
| Tiered fill | `_paint_edit` runs tiers: stock then AI when stock was asked and AI is allowed; AI then stock when the owner said all spaces or practice. A scoped request ("a free photo for the hero") stays scoped. Transient AI failures retry once (edits only). A time budget bounds the stock search |
| Verification | `PictureReport.finalize(bundle)` re-reads the final bundle: `unfilled` is what is **actually** empty, each with a plain reason. The reply's "Filled X of Y" and "Still empty: ... (reason)" come from it |
| Samples | A person slot is filled only when `people_ok` (practice, all spaces, or the owner asked for people). It is marked `data-luran-sample="photo"` on the `<img>` (`bundle/samples.py::mark_photo_samples`), so Q3's publish check lists it and asks the owner to confirm (409 `sample_content_confirmation_required`; since 2026-12-25 samples never hard-block publishing, see "Publish is a two-step flow" below) (`chat/slots.py::write_slot` clears the mark). The bundle contract has **no new slot kind** (it is shared with luran-sites) |
| Reading the conversation | `ThreadContext.recent_turns` / `Brief.recent_turns` (6 turns, owner clipped to 700 chars, assistant to 1000, failed-job replies skipped) go into the **uncached** last message inside nonce-fenced `<<<CONVERSATION-...>>>` markers (data, not rules). The cached system prompt and the cached brief+site message are unchanged, so cache hits are kept |
| Plan then do | the model starts with `@@plan` (one sentence), shown first. Reply order: plan, the model's cleaned sentences, an optional `Changed:` line, the picture note |
| No lecture | `EDIT_FORMAT` says never refuse what the engine can do, never promise what it cannot, never lecture; at most one short note per site (the existing once-per-site stand-in note, never when practice is said) |
| Multi-part asks | `is_multi_part` (over 45 words, 3 or more clauses, or an all-spaces phrase) raises the edit effort to "high" for that call |
| Reply-only answers | if the model changed nothing but the owner asked for pictures, the sweep still runs |

Rejected: a new slot kind for samples (breaks the shared contract); an LLM call for the verification (it is deterministic: bounded
retries, counts from the diff); varying the system prompt per request (kills the prompt cache).

## What's involved

`app/site_builder/engine/follow_through.py` (new), `engine/pictures.py` (`_paint` split into `_paint_edit` and `_paint_ai`, `PictureReport`
gains `targets`, `unfilled`, `sample_slots`), `engine/edit.py` (`edit_messages`, `_ask`, `_compose_reply`, `reapply`),
`engine/prompts/__init__.py` (`EDIT_FORMAT`, `edit_guide`, `conversation_block`), `engine/directives.py` (`@@plan`, `plan_text`),
`engine/memory.py` (`load_recent_turns`; the project memory also records what the site is for), `engine/brief.py`, `engine/types.py`,
`engine/runner.py` (loads the turns; `Finished.ran` and `.sampled`), `bundle/samples.py`, `chat/slots.py`, `stock.py` (`timed_out`).
Config: none new. Job status `pictures` gains additive keys `targets`, `unfilled`, `samples`.

## Verification

- `tests/site_builder/test_ai_follow_through.py` (26 tests): a **scripted replay of Adebayo's exchange** with a fake model, a fake
  stock provider that only knows some subjects and a fake image provider, over real Postgres rows (thread, messages, assets, jobs).
  (A) stock ladder fills everything, the person space becomes a sample that is listed for confirmation at publish, no AI picture spent; (B) stock has nothing
  for one space and an AI picture fills it; (C) stock and AI both fail: a version is still saved, the reply names exactly the two empty
  spaces and why, the retry is bounded, nothing is marked a sample; the same wish in the first message ends complete in one edit; a scoped
  stock request stays scoped. Unit tests: intent cases, the query ladder, the diff counts, `clean_reply`, the sample mark round trip,
  `reapply` keeping marks, `write_slot` clearing the mark, `load_recent_turns`, and the prompt contract (the last message carries the
  conversation and the spaces list; the system prompt has the "Resolve" rule and `@@plan`, no build-only sections, and still has the claim-grounding rule).
- The 11 existing engine and picture test files still pass: 289 tests in all (run locally; CI runs the whole suite).
- `ruff check app/`, `black --check app/`: clean.
- Live-app captures (real API, job sink, runner, ledger and Postgres; scripted model, fake providers): `docs/fe-integration-captures/site-chat-ai-follow-through/`
  (`tests/site_builder/capture_site_ai_follow_through.py`).
- **Not verified:** a real model run (no Anthropic key in this environment, and none was created); live Unsplash behaviour
  (and the staging `UNSPLASH_*` env lines, which are an owner item); the real OpenAI image call.

### Tokens and credits (estimates: characters / 4, corpus `portfolio-developer`, Adebayo's second message as the request)

| | before | after | change |
|---|---|---|---|
| Edit system prompt (cached) | 45,356 chars, ~11,339 tokens | 43,334 chars, ~10,833 tokens | **-4.5%** |
| Brief + site message (cached) | ~2,596 | ~2,596 | 0 |
| Last message (uncached): request, conversation, spaces list | ~84 | ~339 (with a 2-turn conversation) | +255 |
| Total input | ~14,019 | ~13,768 | **-1.8%** |

A typical edit costs about 3 to 5 credits (1 credit = $0.01; $2/M input, $0.10/M cached input, $10/M output): the cost is dominated by
output and thinking tokens, not the cached input. `@@plan` adds about 40 output tokens (about 0.04 credit). So the per-edit price is
**about flat**; the saving is **fewer follow-up edits** (the staging thread needed three turns to get nowhere). These are estimates from
character counts, not a metered model run.

## Publish is a two-step flow for sample content (changed 2026-12-25, Adebayo via the lead)

Adebayo does not want hard blocking. The Q3 refusal `422 sample_content_present` is replaced, for sample testimonials **and** sample pictures:

| Step | Request | Answer |
|---|---|---|
| 1 | `POST /sites/{id}/publish` | `409 sample_content_confirmation_required`: `message`, `samples[]` (page, section id, kind, count; photos also `slots`), `counts` per kind, `draft_version_id`, `confirm_with`. Nothing is published, the daily allowance is given back, no quality check runs |
| 2 | `POST /sites/{id}/publish?confirm_samples=<draft_version_id>` | proceeds (the quality, identity and plan checks still apply); the marks stay in the site's data, so the next publish asks again until the samples are gone. The id is the one step 1 returned (see "Hardening" below); `confirm_samples=true` no longer confirms anything |

Decisions: the extras are top-level fields like every other `SiteError` body (no `details` wrapper); a query parameter, because publish has no body; sample testimonials
get firmer wording (invented customer quotes can breach advertising and consumer-protection rules; the owner answers for what goes live); `counts` counts a picture shown
in two sections once (this closes the "per section" follow-up); the build prompt tells the model to mention sample testimonials **once**; the chat note about sample pictures is
one short clause. Files: `bundle/samples.py` (`require_confirmed_samples`, `sample_counts`), `service.py`, `api/v1/endpoints/sites.py`, `engine/pictures.py`, `engine/prompts/design_guide.md`.
The renderer's preview "Sample" tag is unchanged. Dashboard: a publish-dialog change (separate PR `feature/publish-sample-confirm`).

## Hardening of the sample confirmation (2026-12-25, automated review of #334; branch `fix/sample-confirm-hardening`)

Three findings, each with a test that fails without the fix:

| # | Finding | Fix | Where |
|---|---|---|---|
| 1 | After the head moved during an edit, the retry could fill a picture space and leave it unmarked: a picture-only answer carries the picture step's fills as its patch, and the mark is HTML, not a slot write, so applying the patch to the new head dropped it | `reapply(bundle, ops, sampled, written)` marks every `sampled` slot that Luran wrote on the new head, whether `reapply` wrote it or the patch just applied did (`written` = the slots that patch filled). Owner-placed pictures (Q10) are never in `sampled`, and a space the owner filled on the newer head is never marked | `engine/edit.py` `reapply`, `_retry_on_new_head` |
| 2 | `PictureReport.sample_slots` was the person-photo *targets* that ended non-empty, not what the pass wrote: a person space filled because the assistant named it for a stock photo (not an empty target) stayed unmarked, and a target the owner filled in the same edit would have been marked | `written_samples(bundle, report.ops)`: the person spaces among the slots the pass itself wrote (`report.ops`) that hold a picture now | `engine/pictures.py` `written_samples` |
| 3 | `confirm_samples` was a plain boolean: a confirmation was not tied to the draft the owner looked at (an edit between the list and the click could publish new samples unseen) | the 409 returns `draft_version_id` (the draft version row; every edit makes a new row, so the id is the digest) and the confirmation must send it back: `?confirm_samples=<id>`. Checked twice: before the QA check and again under the site's row lock against the draft being published. A different draft answers `409 sample_content_changed` with the new list and id (nothing published, the daily slot is given back); a value that is not a draft id (including `true`) confirms nothing. If the new draft has no samples the old confirmation is ignored | `bundle/samples.py` (`parse_confirmation`, `require_confirmed_samples`), `service.py`, `api/v1/endpoints/sites.py` |

**Alternatives rejected:** a digest of the sample list (a draft can change without changing the list, and a list-only digest would confirm text the owner never saw changing around it);
keeping `true` working next to the id (leaves the race open). **Contract change, merge order:** the backend merges **first**. Until the dashboard change lands, "Publish anyway" in the old dialog sends
`?confirm_samples=true`, gets the step-1 409 again and the dialog stays on screen (nothing unsafe, but the button does nothing). Merging the dashboard first is worse: it sends the id, and the old backend reads a
non-boolean as invalid input and answers `422`. So: backend, then dashboard immediately. **Verification:** `test_ai_follow_through.py` (the retry keeps the mark on both retry paths, `reapply` never marks owner pictures,
`written_samples`, a named person space is marked), `test_sample_content.py` (`parse_confirmation`, stale confirmation at the function, the service and the endpoint, `true` confirms nothing); captures `site-design-quality/01, 02, 05`
and `site-chat-ai-follow-through/07, 08` regenerated from the running app. 458 tests across the touched areas pass locally; CI runs the rest.

## Operate / roll back

Nothing to deploy beyond the backend image. To undo, revert the PR: no data shape changed (the sample mark is a plain attribute in
section HTML that the existing gate already reads). Slots filled as samples stay in saved versions; the owner replaces them (the mark is
removed when they upload or choose their own photo) or confirms them when publishing.

## Follow-ups

- A real model run on staging with Adebayo's thread (the first check of the new prompt), and the owner's `UNSPLASH_*` env lines.
- Q10 (image attachments in the chat input) edits the same prompt area; the Q11 sections are kept separate (`EDIT_FORMAT`, `conversation_block`).
- Reply quality for the "Changed:" line on mixed edits is counted from the diff but the wording is plain; the dashboard could render it as a list.
