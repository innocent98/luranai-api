# SOP: `form` section in the vendored SiteSpec contract

**What shipped (2026-12-19, branch `fix/site-contract-form-section`):** re-synced the vendored contract from luran-sites `main` (`ca6e63f`), which adds the `form` section type. A spec holding a `form` section is now accepted by every API gate; a malformed one is refused with its path. The AI writer is told, and checked, not to add one.

## Why
The renderer shipped the `form` block in luran-sites PR #9 (owner forms rendered from `bound.collections`). The API's vendored copy still stopped at `561c2a8`, so the version store, publish gate and edit engine answered `422 invalid_spec` ("unknown section type") for any spec with a form. A form could not be saved until `scripts/sync_site_contract.py` was run.

## How
| Decision | Why |
|---|---|
| Plain re-sync (`python scripts/sync_site_contract.py ../luran-sites`), nothing hand-edited | The schema files and corpus are generated; `SOURCE.json` hashes catch drift. The diff is exactly the `form` block in `site-spec.schema.json` and `edit-ops.schema.json` plus 3 invalid and 4 changed valid corpus files |
| Every validator, the generator's strict response format, and both prompts' block catalogues are **derived** from the schema (`describe_schema`, `strict_response_format`), so no code change was needed for them to know `form` | Checked against the renderer: `src/blocks/sections/form.tsx` exists and renders `variant` `card` or `split`, `heading`, `body`, `collection` |
| **The generator may NOT add a `form` section.** Prompt rule 2b says so and the linter reports `form_not_allowed` (error, repaired or refused like `team` / `logo_strip`) | The section names a `collection` key. Forms are created by the owner in the dashboard, and no brief field can ground the key, so the model could only guess one. The renderer shows nothing for an unknown key, so a guess is a silent dead block |
| **The editor may edit, move or remove an existing `form` section but may not add one or invent a key** (edit prompt rule 5) | Same reason. A human editing through the API (direct version) can add a form freely |
| Rejected: let the writer add `form` with the default key `enquiry` | The key only exists if the owner created that form first; otherwise the block is empty |

## What's involved
`app/site_builder/contract/schema/{site-spec,edit-ops}.schema.json` and `SOURCE.json` (synced), `tests/site_builder/contract_corpus/**` (synced), `app/site_builder/prompt.py` (rule 2b), `app/site_builder/linter.py` (`form_not_allowed`), `app/site_builder/edit_prompt.py` (rule 5), `tests/site_builder/test_form_section.py` (21 tests).

## Verification
`tests/site_builder/test_form_section.py` (version store accepts a form and refuses 8 malformed shapes with the path, both variants, edit engine update/add/refuse, text safety, prompts mention the rule, strict response format builds at every level, linter flags a writer form and not a bare spec); `test_contract_parity.py` and `test_edit_engine_parity.py` (the shared corpus incl. the new form cases, 296 passed with these); bounded neighbours `test_linter_grounding`, `test_grounding_hardening`, `test_edit_units`, `test_generator`, `test_spec_gate`, `test_edit_review_fixes`, `test_review_fixes`: 196 passed. `ruff check` clean. Not run: a real model call (no key used; the strict schema is checked structurally only).

## Operate / roll back
Deploy order: **either side first**. Renderer main already supports `form`, and the older renderer image on staging fails a `form` section's validation (it answers 503 for that site), so do not publish a spec with a form to a site served by an old image. Roll back = revert the PR; any stored version that already holds a `form` section would then be refused on its next write or publish, so revert only before owners use forms.

## Follow-ups
Re-tag the renderer contract (tag `contract-v1` predates M2 and forms) and re-sync from the tag. Optionally let the writer place a form when the owner has already created one (the brief would need to carry the collection keys).
