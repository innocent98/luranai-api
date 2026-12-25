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
| Sample testimonials | A draft may carry `<figure data-luran-sample="testimonial">` quotes, generic, with the caption "Sample customer" (Adebayo/lead decision). `engine/grounding.py` exempts quotes inside a sample element; it also now accepts a quote that appears word for word in what the owner typed (their real quote). `bundle/samples.py::find_samples` + `SiteService.publish` / `publish_site` ask for confirmation with 409 `sample_content_confirmation_required` (changed 2026-12-25, Q11: no longer a hard refusal; publishing again with `?confirm_samples=<draft id>` goes through, the marks stay in the data, and testimonials get firmer legal wording). Invented, unmarked quotes are still refused by the grounding gate. | Letting samples publish; a flag column on the version |
| Effort | `ModelChoice.effort` now comes from settings and `AnthropicClient` sends `output_config={"effort": ...}` for the Claude 5 family (a model that rejects it is asked again without it, once, remembered). | Keeping the hard-coded `"low"` |

## Model and effort decision (with numbers)
**Owner decision, 2026-12-24 (Adebayo, relayed by the lead): Sonnet 5.6 (`claude-sonnet-5-6`, released 2026-12-21) does every engine task** (build, edit, repair, design direction, project memory), and thinking effort is never `low`. This replaces my first choice (Sonnet 5.5 for build/edit, Haiku 5.5 for direction/memory, Opus left out), which is kept below only as the measured baseline.

**What was measured, and what was not.** **No billed evaluation was run in this stream:** no `ANTHROPIC_API_KEY` is in the environment, and none was typed or created, so the "high vs xhigh" comparison on the S0 harness (`scripts/spikes/site_model_compare.py`, S0 notes `model-compare/`) has **not** been re-run for Sonnet 5.6 and **USD 0 was spent**. The only measured numbers are S0's (n=1 per cell, USD 1.60 for 8 sites and 8 edits, Sonnet 5.5 at its default `high`):

| Model (default effort) | USD / site | USD / edit | Time (site / edit) | Home sections | 390 px overflow |
|---|---|---|---|---|---|
| Haiku 5.5 | 0.005 | 0.005 | quick | thin | n/a |
| Sonnet 5.5 (`high`) | 0.090 | 0.063 | 52 s / 29 s | 7 to 11 | none in the engine's saved sites |
| Opus 5.5 (`medium`) | 0.242 | 0.162 | 89 s / 45 s | 8 to 11 | 16 to 21 px in S0 |

The engine's own real runs (`docs/sop/site-bundle-engine.md`, Sonnet 5.5): USD 0.10 to 0.12 (10 to 13 credits) per site, 4 to 8 credits per edit. Sonnet 5.6 has the same prices as Sonnet 5.5 (USD 2 in, 10 out per MTok; cache write 2.50, cache read 0.10; 1M context, 128K output).

**Sonnet 5.6 facts the code now respects** (source: the model's overview, what's-new and migration pages):
| Fact | What the code does |
|---|---|
| Adaptive thinking is always on and cannot be turned off; effort is the only control; default effort is `medium` (Sonnet 5.5's was `high`) | effort is set explicitly for every task (`SITE_ENGINE_*_EFFORT`), sent as `output_config.effort`; no `thinking` parameter, no sampling parameters, no prefill |
| Thinking counts toward `max_tokens`; a response can stop at `max_tokens` before any text | `SITE_ENGINE_BUILD_MAX_OUTPUT_TOKENS` 32k to **64k**, `EDIT` 16k to **32k**, `SMALL` (direction, memory) 2k to **8k**. All calls are streamed (the build and edit ones), so the long limit is safe |
| Forced `tool_choice` (`any`/`tool`) returns a 400 | the direction call (a tool call) goes straight to `auto` for `claude-sonnet-5-5+`, `claude-opus-5-5+`, `claude-fable/mythos-5-1+` (`llm._NO_FORCED_TOOL_MODEL`); other models keep the ask-then-remember fallback |
| Editing earlier turns when thinking blocks are sent back returns a 400 | the engine replays **text only** (it never sends thinking blocks back), so nothing to keep identical |
| Silent thinking: summaries arrive after the reasoning, up to 30 s between stream events | `SITE_BUILDER_CALL_TIMEOUT_S` (the SDK's idle limit) 150 to **300**, `SITE_ENGINE_CALL_TIMEOUT_S` 240 to **300**, `SITE_BUILDER_JOB_TIMEOUT_S` 600 to **960**, `SITE_BUILDER_STALLED_JOB_S` 900 to **1300** (the "no new call after deadline" arithmetic is kept: 960 - 300 - 30 = 630 s; `test_generation_api.py` pins the relations) |
| New stop reasons `model_context_window_exceeded`, `schema_enforcement_failed` | the first maps to `length`; the second only applies to structured outputs and strict tools, which the engine does not use (the direction tool is not `strict`) |
| It does not output images | art is **drawn as inline SVG by the model** (see Artwork below); photographs stay with the picture stream (Q2) |
| Price | `claude-sonnet-5-6` added to `cost.BUILT_IN_PRICING` (a model with no price would have metered as free) |

**Chosen (settings, all overridable by env):**
| Task | Model | Effort | Why |
|---|---|---|---|
| Build | Sonnet 5.6 | `high` (`SITE_ENGINE_BUILD_EFFORT`) | the level the baseline was measured at; `xhigh` is one env change away and **has not been compared** (it can spend several times the thinking tokens for little gain; compare quality per credit before turning it on) |
| Edit | Sonnet 5.6 | `medium` (`SITE_ENGINE_EDIT_EFFORT`) | narrow patches; set `high` if edit quality disappoints (unmeasured) |
| Repair / improvement | Sonnet 5.6 | `medium` (`SITE_ENGINE_REPAIR_EFFORT`) | mechanical fixes |
| Direction, memory | Sonnet 5.6 | `medium` (`SITE_ENGINE_SMALL_EFFORT`) | small JSON/summary calls; no longer Haiku and never `low` |

**Expected cost (an estimate, not a measurement).** The richer pages (25 to 55 KB of HTML plus SVG artwork), thinking at `high`, one improvement call at times, and a direction call that now costs about 20 times Haiku's (still about 1 cent) put a full build at roughly **USD 0.15 to 0.30 (15 to 30 credits)** and an edit at **5 to 12 credits**. **To confirm with a key:** run the S0 harness on the portfolio, shop, NGO and church prompts at Sonnet 5.6 `high` vs `xhigh` (and `medium`) and record USD per site, seconds, section count and 390 px overflow; the first staging builds give the same numbers from `credits` events.

### Credits: does a full build fit the plans?
Credit price is unchanged (one credit = one cent of measured model cost; `SITE_CREDIT_USD=0.01`).

| Plan | Credits / month | Builds at 20 credits | Builds at 30 credits |
|---|---|---|---|
| Free | 50 | 2 | 1 |
| Trial | 100 | 5 | 3 |
| Lite | 500 | 25 | 16 |
| Professional | 1500 | 75 | 50 |
| Growth | 3000 | 150 | 100 |

So a Free owner gets one or two builds and a handful of edits, and Lite about two builds a week. If staging shows builds above 25 credits regularly, either lower the build effort to `medium`, or raise the allowances (owner's call, `docs/sop/site-plan-allowances.md`). The job reserve (`SITE_CREDIT_RESERVE_BUILD_USD=0.25`, `engine/credits.py`, Q1's area) is **unchanged**: the guard only stops a job *before starting another call*, so one build call can overshoot the hold and still settles at its true cost; but a build that has already spent 25 credits cannot be repaired, and the improvement call is skipped (kept: the first site). Raise the reserve with Q1 if repairs start being refused.

## Artwork: the model draws it (inline SVG)
Sonnet 5.6 cannot output images, but it can write SVG, and the bundle scan already accepts rich inline SVG (gradients, patterns, clip paths, masks, `<use>` to an id in the same section, CSS and SMIL animation; it refuses `<script>`, event attributes, `<style>`, external `href`/`src`, so art stays scan-safe). I probed these constructs against `scan_html` before writing the rule.
* `design_guide.md` has a new section "Artwork: you draw it" (kept apart from the Images paragraph, which the picture stream edits): at least a hero illustration, one icon per feature/service/step and a divider or pattern on the home page; flat geometric style; `viewBox` and CSS sizing; colours through CSS classes and variables; unique gradient ids prefixed by the section id; size budget (hero about 3 KB, icon under 400 bytes, 12 KB of SVG per site); decorative art `aria-hidden`; photographs of real people, products or places still go in `<img data-slot>`. One fenced example (a hero drawing and an icon) is scanned by a test, so it can never teach the model something the scan refuses.
* `playbooks.ART` adds a per-site-type line ("Artwork: draw ...") to the user message (restaurant: still life with plate and steam; shop: product silhouettes on a pedestal; organisation: community, hands, light rays; and so on).
* `design_checks.home_svg_count` / `MIN_HOME_SVGS = 3`: a home page with fewer than three inline drawings triggers the same single improvement call (never a failure), so "No photo" boxes are replaced by artwork even when the first answer forgot it.
* The picture stream (Q2) keeps photographic pictures and the renderer fallback art for slots; the two meet in the guide only (Q2 edits the Images paragraph, this edits a new section).

## Motion: lively, elegant, never in the way (added 2026-12-24)
Adebayo asked for animation ("more premium, elegant, artistic, creative"). The renderer already had `data-motion`, scroll reveal and `prefers-reduced-motion` in `base.css`, and the bundle scan already allowed `IntersectionObserver`, scrolling and `style.animation*`/`transition*` writes; what was missing was a vocabulary the model uses by default and a way to stop motion hurting a page.

| Area | Decision | Rejected |
|---|---|---|
| Vocabulary | New guide section "Motion" (`design_guide.md`, kept apart from Q2's Images paragraph): staggered scroll reveal, hero entrance, drifting gradient/mesh background, parallax-lite (CSS `animation-timeline: view()` inside `@supports`), marquee, count-up, hover/press, SVG line-draw (`stroke-dashoffset`), floating drawn shapes, a header that blurs after scrolling. It carries one CSS block, one script block and one markup block, all **tested against the real CSS/JS/HTML scans** (`test_motion.py`) | A JS animation library (nothing external can load); GIFs (heavy, no reduced-motion control); looping video (below) |
| Per-site-type mix | `playbooks.MOTION` adds a "Motion ..." line to the user message per site type (a restaurant gets drifting warm gradients and floating garnishes; a law firm calmer, slower motion) | One mix for every site (sites would look alike) |
| Safety rules in the prompt | transform/opacity (and `filter`, `clip-path`, SVG `stroke-dashoffset`) only; hidden start states **only behind the `js` class** the first line of the script adds to `<html>` (or a CSS entrance with `both` fill); a `prefers-reduced-motion: reduce` block that puts everything in its final state; one ambient loop at a time; no autoplay sound or video, no GIFs; count-ups only for owner-provided numbers (the real number is in the markup) | Gating with `<noscript>` (not reliably allowed by the scan; the `js` class is simpler) |
| Vague asks | New guide section "When the owner asks for more premium, more creative, artistic, luxury or modern": the answer changes **layout, typography, colour, artwork and motion together** (for an existing site: `@@css_replace` plus `@@replace` on most sections and the header/footer), keeping facts, wording, links, parts and slots; "never refuse 'more creative' as too vague" | A slight restyle (the complaint this fixes) |
| Static checks (backend) | `engine/motion_checks.py`, folded into `design_checks.design_shortfalls` so a violation triggers the same single soft improvement call: (1) animates with no `prefers-reduced-motion` block, (2) a rule starts `opacity:0`/`visibility:hidden` with nothing gating it (not behind `.js`, not a state like `:hover`/`[open]`/`[hidden]`, a pseudo-element, a nav drawer, a modal), (3) a layout property animated in `@keyframes` or listed in `transition` | Hard failures (motion is polish: the owner still gets the site) |
| Runtime checks (renderer) | The QA browser already runs with `reducedMotion: "reduce"`, so the collector reads `document.getAnimations()` and the text that is invisible after the page settled: `QA_MOTION_IGNORES_REDUCED` (warning: an animation still runs in reduced mode) and `QA_MOTION_HIDES_CONTENT` (warning for 1 to 2 blocks, **error** from 3: the page is mostly empty for those visitors). The renderer's own `lsite-*` animations, its parts and the preview chrome are skipped | A separate no-JS pass (the `js`-class rule is judged statically; doubling the QA browser runs costs more than it finds) |
| Layout shift from reveals | Not a new check: `QA_CLS_HIGH` already measures CLS at load, and the guide says reveals use `transform` only | |

**No GIFs, and no video in this PR.** A short looping background video is a likely next ask; it is out of scope here (see Follow-ups).

## What's involved
| Path | Change |
|---|---|
| `app/site_builder/engine/playbooks.py` (new) | playbooks, `ART` and `MOTION` lines per site type, `MIN_HOME_SECTIONS`, `infer_site_type`, `playbook_text` |
| `app/site_builder/engine/design_checks.py` (new) | `design_shortfalls` (section count, nav part, inline drawings) |
| `app/site_builder/engine/build.py` | `improve_once` after a valid first answer |
| `app/site_builder/engine/direction.py`, `types.py` | `site_type` in the schema, `Direction.site_type`, cleaning and fallback; the `design_direction` **event is unchanged** |
| `app/site_builder/engine/prompts/` | `design_guide.md` rewritten sections (facts, sample content, page shell, page depth, design, responsive); `build_user_message` adds the playbook; `improve_message` |
| `app/site_builder/engine/grounding.py` | quotes in `data-luran-sample` and owner-typed quotes are not testimonial claims |
| `app/site_builder/bundle/samples.py` (new), `service.py`, `api/v1/endpoints/sites.py` | `find_samples`, 409 `sample_content_confirmation_required` (`require_confirmed_samples`) in `SiteService.publish` and early in `publish_site`; `confirm_samples` query parameter |
| `app/site_builder/bundle/html_rules.py`, `bundle/text.py` | `<luran-nav label breakpoint>` allowed; `breakpoint` classed as structural |
| `app/site_builder/llm.py`, `app/core/config.py`, `app/site_builder/cost.py` | `output_config.effort` plumbing (`anthropic_output_config`, retry without it), Sonnet 5.6 for every engine task, `SITE_ENGINE_{BUILD,EDIT,REPAIR,SMALL}_EFFORT`, output-token and timeout limits that include thinking, `_NO_FORCED_TOOL_MODEL`, the Sonnet 5.6 price, `SITE_ENGINE_IMPROVE_PASS` |
| `app/site_builder/qa_findings.py` | owner sentences for `QA_MOBILE_NAV_MISSING`, `QA_SECTIONS_FEW`, `QA_MOTION_IGNORES_REDUCED`, `QA_MOTION_HIDES_CONTENT` |
| `app/site_builder/engine/motion_checks.py` (new), `tests/site_builder/test_motion.py` (new) | the static motion checks and their tests (guide patterns pass the scans, checker cases, the design bar) |
| `tests/site_builder/test_design_quality.py`, `test_nav_part.py`, `test_sample_content.py`, `capture_site_design_quality.py`; `conftest.py` | tests and the capture script; the improvement pass is off by default in `tests/site_builder` (scripted one-answer-per-call fixtures) |
| `docs/fe-integration-guide-site-bundles.md`, `-site-chat.md`; `docs/fe-integration-captures/site-design-quality/` | the sample-content confirmation (409, then `?confirm_samples=<draft id>`) and the two findings, from real captures |

## Verification
* Unit and integration (local, named files only; the full suite runs in CI): `test_design_quality.py` (playbooks, site type, guide snippets validated by the real scans, structural bar, the improvement pass with a scripted model: adds sections and nav, never fails the build, one call when the bar is met, effort per task, `output_config` sent and retried without), `test_nav_part.py`, `test_sample_content.py` (grounding exemptions, the 422 at service and endpoint level), plus the existing engine, publish-gate, QA-gate, checkout-part, Anthropic-client and bundle-scan tests: 690 passed.
* Structural golden: `test_a_thin_first_build_gets_one_improvement_that_adds_sections_and_the_nav` builds a 3-section site without a nav and asserts the result has 7 home sections and `<luran-nav>`.
* Renderer: see the renderer SOP (nav behaviour in a real browser, QA codes, corpus bar).
* Motion: `test_motion.py` (the guide's CSS/JS/HTML patterns pass `scan_css`, `scan_js`, `scan_html` and meet their own motion rules; 13 hidden-start cases; layout-property cases; nested at-rule parsing; the design bar). Renderer: unit tests for both new findings and a browser test (`bundle-qa.test.ts`, seeded fixture `fixtures/qa/bundles/seeded-motion.json`: three paragraphs stuck at `opacity:0` give the error, an infinite animation gives the warning); the four corpus sites stay clean (the 15-test file passes).
* **Not verified:** a real model following the new guide (no key; the first staging build is the real test: check section count, `<luran-nav>`, sample marker use, cost); the new QA codes against the real worker; the "Sample" tag on staging.

## Operate / roll back
* Deploy order: merge the renderer PR, build and deploy the image (`bash scripts/deploy_renderer_staging.sh ghcr.io/innocent98/luran-sites:sha-<7 chars of luran-sites main>`), then the backend. The backend's `SITE_PARTS_HASH` follows the renderer's manifest. A backend without the new image would have models write `<luran-nav>`, which renders as plain links (an unknown custom element is inert), so the order is not critical.
* Kill the extra call: `SITE_ENGINE_IMPROVE_PASS=false`. Back to Sonnet 5.5 and Haiku 5.5: set `SITE_ENGINE_BUILD_MODEL=claude-sonnet-5-5`, `SITE_ENGINE_DIRECTION_MODEL` and `SITE_ENGINE_MEMORY_MODEL=claude-haiku-5-5` (the 5.5 prices are still in the table). The longer timeouts and token limits are harmless on 5.5.
* Revert the code: revert the backend PR; no migration, no new column. Sites already built keep working; a draft with `data-luran-sample` markers would then be publishable again.

## Follow-ups
* **Background video (out of scope here, decided with the lead):** (a) an owner-uploaded video or a YouTube/Vimeo embed part (`luran-video`: poster image, lazy load, no autoplay with sound, `prefers-reduced-motion` shows the poster); (b) later, AI video loops through a video provider billed in plan credits (needs Q1's pricing). **No GIFs** in either.
* Motion is judged from CSS in the backend and from a reduced-motion browser in the worker; nobody yet measures dropped frames on a phone. If staging sites feel janky, add a long-task/animation-frame probe to the worker.
* Watch the first staging builds for over-animated sites (many ambient loops) and tune the playbook `MOTION` lines.
* Re-vendor the renderer's corpus after its PR merges: `python scripts/sync_site_contract.py` (the home sections added to the four corpus sites).
* Run the Sonnet 5.6 comparison once a key is available (high vs xhigh vs medium, four prompts: portfolio, shop, NGO, church) and record USD, seconds, sections and 390 px overflow in this SOP; the numbers above are estimates until then. Also re-measure on staging, and revisit `SITE_CREDIT_RESERVE_BUILD_USD` (with Q1) and the plan allowances.
* Send `site_type` in the `design_direction` event if the dashboard wants to show it (additive).
* An owner action to turn a sample into a real quote in one click (today: paste the real quote in the chat and say it is real).
* A hard repair path does not run the improvement pass; a thin site after a repair stays thin (the QA warning `QA_SECTIONS_FEW` tells the owner).
* **Spend bound (resolved by Q1's reserve fix, `docs/sop/site-builder-credit-reserve-fix.md`, merged into `develop`):** the hold is no longer a limit; a job finishes and is charged its actual cost, with a runaway backstop at `SITE_CREDIT_RUNAWAY_USD` (2.00 USD, 200 credits), far above the estimated 15 to 30 credits of a Sonnet 5.6 build at `high`. `CreditsRanOut` became `RunawayJob`; the optional improvement pass and the project-brief update catch it and degrade (the finished site is kept) instead of failing the job. Re-check on staging that real builds stay well under the backstop.
* **Stream watchdog (accepted for now):** the 300 s wall-clock check in `AnthropicClient.stream` runs when text arrives; while the model thinks silently only the SDK's idle limit (300 s) and the worker's job timeout (960 s) apply, and a timed-out call is metered from the text received, not the hidden thinking. Timed-out jobs are free to the customer, so this is our cost, not theirs. A watchdog thread that closes the stream, and booking `max_tokens` as the worst case on a timeout, are the fix if staging shows timeouts.
