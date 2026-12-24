# SOP: Site Builder design quality (stream Q3)

**What shipped (2026-12-24):** chat-built sites are built from a site-type playbook with at least six home sections, a `<luran-nav>` header (hamburger on phones) and a real footer; thinking effort is now actually sent to Claude and set per task; marked SAMPLE testimonials are allowed in drafts and **block publishing**; two new QA findings. Backend branch `feature/site-design-quality` (PR into `develop`, not merged); renderer half: `luran-sites` PR [#27](https://github.com/innocent98/luran-sites/pull/27) (`feature/site-nav-part`, see its `docs/sop/site-nav-part.md`).

## Why
Adebayo's feedback: generated sites were shallow (three sections), the mobile header had no hamburger, the footer was thin, and the owner wants them to compete with Lovable. Root causes found in the code:

| Symptom | Cause |
|---|---|
| 3-section pages | The design guide itself said "4 to 8 sections on the home page", "do not pad a page", "if a section needs a fact you do not have, leave that section out" and banned testimonials, stats and badges. A model told to drop anything it cannot prove drops most of a page. It was not the thinking effort. |
| "Effort low" changed nothing | `llm._engine_choice` hard-coded `effort="low"`, but `AnthropicClient.stream()` / `.complete()` **ignored** `reasoning_effort` (never sent `output_config.effort`). Every Claude call ran at the model's default: `high` for Sonnet 5.5, `medium` for Opus 5.5 and Haiku 5.5. |
| No hamburger | A model-written menu needs script; the tenant script subset (no `aria-label` writes, no `dispatchEvent`) made many sites ship without one. |

## How (decisions, and what was rejected)
| Area | Decision | Rejected |
|---|---|---|
| Site types | The art director (Haiku, strict schema) names a `site_type` from `restaurant, ecommerce, portfolio, agency, organisation, event, landing, general`; a keyword guess is the fallback when the model fails. `engine/playbooks.py` holds one playbook per type (home arc of 8 to 9 sections, pages worth adding, layout ideas). | A separate model call to classify (extra cost); one prompt per type in the system prompt (breaks the cached prefix) |
| Where the playbook goes | In the **user** message (`build_user_message`), after the direction. The system prompt (`design_guide.md`) stays one stable cached block for every site type. | Appending to the system prompt |
| Depth rule | `MIN_HOME_SECTIONS = 6` (`playbooks.py`); the guide says "AT LEAST 6 sections" and defines the arc (hero, offer, why/how, feature or gallery, social proof, FAQ, closing CTA). The "leave that section out" rule became "build it from what you have, or from copy that claims nothing". | Raising only the effort |
| Structural check | `engine/design_checks.py` (home section count, `<luran-nav>` in the header). After a valid first answer, **one soft improvement call** (`build.improve_once`) asks for `@@add_after` / `@@header` / `@@css_append` ops. It never fails a build: a refusal, a cut-off, unsafe or ungrounded additions, or an improvement that does not help leave the first site. Off switch: `SITE_ENGINE_IMPROVE_PASS=false`. Not run after a hard repair (bounded cost). | A hard failure on a thin site (a valid site is better than none); an improvement after every build |
| Nav and footer | Guide section "The page shell": header with the brand link plus one `<luran-nav label breakpoint>` (the backend scan now allows the part, `label` at most 30 chars, `breakpoint` 600 to 1200), and a three-column footer pattern in CSS. Both CSS/HTML snippets are tested against `scan_css` / `scan_html`. | A CSS-only `<details>` menu (no Escape, no focus return, no drawer) |
| Sample testimonials | A draft may carry `<figure data-luran-sample="testimonial">` quotes, generic, with the caption "Sample customer" (Adebayo/lead decision). `engine/grounding.py` exempts quotes inside a sample element; it also now accepts a quote that appears word for word in what the owner typed (their real quote). `bundle/samples.py::find_samples` + `SiteService.publish` / `publish_site` refuse with 422 `sample_content_present`. Invented, unmarked quotes are still refused by the grounding gate. | Letting samples publish; a flag column on the version |
| Effort | `ModelChoice.effort` now comes from settings and `AnthropicClient` sends `output_config={"effort": ...}` for the Claude 5 family (a model that rejects it is asked again without it, once, remembered). | Keeping the hard-coded `"low"` |

## Model and effort decision (with numbers)
**No billed evaluation was run in this stream:** no `ANTHROPIC_API_KEY` is in the environment, and none was typed or created. The decision comes from the code and the S0 comparison (`model-compare/REPORT.md` in the S0 session notes; n=1 per cell, default effort, USD 1.60 for 8 sites and 8 edits).

| Model (default effort) | USD / site | USD / edit | Time (site / edit) | Home sections | 390 px overflow | Repairs |
|---|---|---|---|---|---|---|
| Haiku 5.5 | 0.005 | 0.005 | quick | thin | not judged good enough | n/a |
| **Sonnet 5.5** (default effort `high`) | **0.090** | **0.063** | 52 s / 29 s | 7 to 11 | none in the engine's saved sites | 0 |
| Opus 5.5 (default `medium`) | 0.242 | 0.162 | 89 s / 45 s | 8 to 11 | 16 to 21 px in S0 | 0 |

The engine's own real runs (`docs/sop/site-bundle-engine.md`) measured USD 0.10 to 0.12 (10 to 13 credits) per site and 4 to 8 credits per edit. Opus is richest but about 2.7x Sonnet per site, and it overflowed a phone in S0.

**Chosen (settings, all overridable by env):**

| Task | Model | Effort | Why |
|---|---|---|---|
| Build | Sonnet 5.5 | `high` (`SITE_ENGINE_BUILD_EFFORT`) | the level S0 measured (Sonnet's default); best quality per credit; Opus would cost about 24 credits a site for a richer but overflow-prone result |
| Edit | Sonnet 5.5 | `medium` (`SITE_ENGINE_EDIT_EFFORT`) | narrow patches; **medium is not measured** here: if edit quality drops, set `high` |
| Repair / improvement | Sonnet 5.5 | `medium` (`SITE_ENGINE_REPAIR_EFFORT`) | mechanical fixes |
| Direction, memory | Haiku 5.5 | `low` (`SITE_ENGINE_SMALL_EFFORT`) | tiny JSON/summary calls |

Opus for builds is one env change away (`SITE_ENGINE_BUILD_MODEL=claude-opus-5-5`, effort `medium` or `high`) and doubles to triples the credits. **To confirm with a key:** build the same four prompts at Sonnet `medium` / `high` and Opus `medium` with the S0 harness and compare quality per credit; the expected shape is that `medium` saves 20 to 40 percent of the thinking tokens.

### Credits: does a full build fit the plans?
Credit price is unchanged (one credit = one cent of measured model cost; `SITE_CREDIT_USD=0.01`). The new guide writes longer pages (25 to 55 KB of HTML) and may add one improvement call, so plan for **12 to 20 credits per build** (S0 measured 9 to 13 for the old prompt; the new figure is an estimate to be re-measured on staging) and 5 to 8 per edit.

| Plan | Credits / month | Builds at 15 credits | Builds if Opus (24) |
|---|---|---|---|
| Free | 50 | 3 | 2 |
| Trial | 100 | 6 | 4 |
| Lite | 500 | 33 | 20 |
| Professional | 1500 | 100 | 62 |
| Growth | 3000 | 200 | 125 |

A Free owner gets one build and several edits, or two or three builds. The job reserve (`SITE_CREDIT_RESERVE_BUILD_USD=0.25`) is **unchanged**: it sits in `engine/credits.py` territory (stream Q1) and is deliberately above the mean; if staging shows builds regularly over 0.25 USD, raise it there. The improvement call is skipped if credits run out (the guard stops it, the build still succeeds).

## What's involved
| Path | Change |
|---|---|
| `app/site_builder/engine/playbooks.py` (new) | playbooks, `MIN_HOME_SECTIONS`, `infer_site_type`, `playbook_text` |
| `app/site_builder/engine/design_checks.py` (new) | `design_shortfalls` (section count, nav part) |
| `app/site_builder/engine/build.py` | `improve_once` after a valid first answer |
| `app/site_builder/engine/direction.py`, `types.py` | `site_type` in the schema, `Direction.site_type`, cleaning and fallback; the `design_direction` **event is unchanged** |
| `app/site_builder/engine/prompts/` | `design_guide.md` rewritten sections (facts, sample content, page shell, page depth, design, responsive); `build_user_message` adds the playbook; `improve_message` |
| `app/site_builder/engine/grounding.py` | quotes in `data-luran-sample` and owner-typed quotes are not testimonial claims |
| `app/site_builder/bundle/samples.py` (new), `service.py`, `api/v1/endpoints/sites.py` | `find_samples`, 422 `sample_content_present` in `SiteService.publish` and early in `publish_site` |
| `app/site_builder/bundle/html_rules.py`, `bundle/text.py` | `<luran-nav label breakpoint>` allowed; `breakpoint` classed as structural |
| `app/site_builder/llm.py`, `app/core/config.py` | `output_config.effort` plumbing (`anthropic_output_config`, retry without it), `SITE_ENGINE_{BUILD,EDIT,REPAIR,SMALL}_EFFORT`, `SITE_ENGINE_IMPROVE_PASS` |
| `app/site_builder/qa_findings.py` | owner sentences for `QA_MOBILE_NAV_MISSING`, `QA_SECTIONS_FEW` |
| `tests/site_builder/test_design_quality.py`, `test_nav_part.py`, `test_sample_content.py`, `capture_site_design_quality.py`; `conftest.py` | tests and the capture script; the improvement pass is off by default in `tests/site_builder` (scripted one-answer-per-call fixtures) |
| `docs/fe-integration-guide-site-bundles.md`, `-site-chat.md`; `docs/fe-integration-captures/site-design-quality/` | the new 422 and the two findings, from real captures |

## Verification
* Unit and integration (local, named files only; the full suite runs in CI): `test_design_quality.py` (playbooks, site type, guide snippets validated by the real scans, structural bar, the improvement pass with a scripted model: adds sections and nav, never fails the build, one call when the bar is met, effort per task, `output_config` sent and retried without), `test_nav_part.py`, `test_sample_content.py` (grounding exemptions, the 422 at service and endpoint level), plus the existing engine, publish-gate, QA-gate, checkout-part, Anthropic-client and bundle-scan tests: 690 passed.
* Structural golden: `test_a_thin_first_build_gets_one_improvement_that_adds_sections_and_the_nav` builds a 3-section site without a nav and asserts the result has 7 home sections and `<luran-nav>`.
* Renderer: see the renderer SOP (nav behaviour in a real browser, QA codes, corpus bar).
* **Not verified:** a real model following the new guide (no key; the first staging build is the real test: check section count, `<luran-nav>`, sample marker use, cost); the new QA codes against the real worker; the "Sample" tag on staging.

## Operate / roll back
* Deploy order: merge the renderer PR, build and deploy the image (`bash scripts/deploy_renderer_staging.sh ghcr.io/innocent98/luran-sites:sha-<7 chars of luran-sites main>`), then the backend. The backend's `SITE_PARTS_HASH` follows the renderer's manifest. A backend without the new image would have models write `<luran-nav>`, which renders as plain links (an unknown custom element is inert), so the order is not critical.
* Kill the extra call: `SITE_ENGINE_IMPROVE_PASS=false`. Back to the old effort: `SITE_ENGINE_BUILD_EFFORT=high` is already the old effective behaviour for Sonnet; `SITE_ENGINE_EDIT_EFFORT=high` restores the old edit behaviour.
* Revert the code: revert the backend PR; no migration, no new column. Sites already built keep working; a draft with `data-luran-sample` markers would then be publishable again.

## Follow-ups
* Re-vendor the renderer's corpus after its PR merges: `python scripts/sync_site_contract.py` (the home sections added to the four corpus sites).
* Re-measure on staging: cost per build and per edit with the new prompt, section counts, and whether `medium` edit effort holds quality; then revisit `SITE_CREDIT_RESERVE_BUILD_USD` (with Q1).
* Send `site_type` in the `design_direction` event if the dashboard wants to show it (additive).
* An owner action to turn a sample into a real quote in one click (today: paste the real quote in the chat and say it is real).
* A hard repair path does not run the improvement pass; a thin site after a repair stays thin (the QA warning `QA_SECTIONS_FEW` tells the owner).
