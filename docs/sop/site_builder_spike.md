# SOP: AI site generator, stream B of the Luran Sites spike (2026-12-18)

## What shipped

A **spike** (not a product, no endpoint, nothing deployed) that turns a `BusinessBrief` into a validated `SiteSpec` with the backend's OpenAI stack: four industry blueprints as data, a prompt builder, strict structured outputs with a validate-and-repair loop, a deterministic quality linter with mechanical fixes, a cost meter, and a thin CLI. Outputs and the full report live in the sibling local repo `luran-sites` (`docs/spike/b-report.md`, `docs/spike/b-runs/`, `sites/gen-*.json`, `fixtures/briefs/`). Draft PR to `develop`, titled "spike: AI site generator (do not merge)".

## Why

Adebayo's bar for the website builder is "professional, not generic". The architecture is fixed (the AI emits structured JSON from a curated block library, never code; one multi-tenant renderer draws it). The open questions this spike answers: can a model reliably emit a valid spec, what does it cost and how long does it take, and does the output look like an agency wrote it or like a template.

## How (decisions and tradeoffs)

| Area | Decision | Why / alternative rejected |
|---|---|---|
| Art direction | Four blueprints as YAML data (`app/site_builder/blueprints/*.yaml`): style families and when to pick each, palette derivation rules plus four AA-checked fallback palettes, page plan, section order, CTA strategy, copy voice with do/don't and bad-vs-good examples, "omit when missing" list | taste lives in data a designer can edit, not in code. Rejected: one generic prompt (produces generic sites) |
| Model call | One chat.completions call, same shape as `rag_service` / the knowledge writer; reasoning effort `low`; default `gpt-6-luna` | helpers copied into `app/site_builder/llm.py` (importing `rag_service` pulls the whole app Settings) |
| Structured output | `response_format: json_schema, strict: true` with a schema **derived** from the contract (`schemas.strict_schema`): every property required, optional ones nullable, `oneOf` to `anyOf`, `const` to `enum`, `default`/`format` dropped; nulls stripped before validating | The API accepted the derived schema with `pattern` and min/max keywords intact (level 0). A fallback ladder (drop pattern, then drop all limits) exists and was never needed |
| Validation | `jsonschema` (Draft 7) against the contract JSON Schema **plus** code that mirrors what the schema cannot carry: the zod `superRefine` rules (unique section ids, home page, nav targets) and the `SafeUrl` / `SafeImageSrc` refinements | found live: `href: "menu"` passed JSON Schema and failed zod. Rejected: trusting the exported schema alone |
| Repair loop | Up to 2 repairs; the exact validation errors go back as a user turn after the model's own answer. Opt-in `--lint-repair` also feeds linter **errors** back | measured, see report |
| Linter | Deterministic, post-validation: WCAG AA contrast, structure and nav, CTA above the fold, facts-only (contact, prices, links, images, testimonials, numerals, unprovable claims), generic-copy phrases, markup/URLs in copy, length sanity. Two mechanical fixes run in code: contact/chat/currency grounding from the brief, and palette nudging to AA | the model chooses which facts to show, never their values |
| Injection | Brief is wrapped in per-request nonce markers (`<<<BRIEF-<nonce>`), system prompt says it is data; the blueprint is picked from industry/description/goals only, never from the owner's free text | same pattern as the knowledge writer's draft markers |

## What's involved

| Area | Paths |
|---|---|
| Package | `app/site_builder/` (`schemas.py`, `blueprints.py`, `prompt.py`, `llm.py`, `generator.py`, `linter.py`, `cost.py`, `brief.py`) |
| Blueprints | `app/site_builder/blueprints/{retail_store,restaurant,salon_services,professional_services}.yaml` |
| CLI | `scripts/site_builder_spike.py`, `scripts/site_builder_report.py` (tables, re-lint), `scripts/site_builder_injection_check.py` |
| Tests | `tests/site_builder/test_site_builder.py` (45 tests, no network, no model, no database) |
| Dependency | `jsonschema` in the dev group of `pyproject.toml` (+ `poetry.lock`) |
| Outputs (in `luran-sites`) | `fixtures/briefs/*.json`, `sites/gen-*.json`, `docs/spike/b-report.md`, `docs/spike/b-runs/<config>/<brief>.run<k>.json` + `.metrics.json` |
| Config | none new: `OPENAI_API_KEY` from the environment or the repo `.env` (never printed), `OPENAI_LLM_MODEL` for the default model, `LURAN_SITES_DIR` to point at the contract checkout |

## Verification

Measured against the live OpenAI API with fixture briefs only; every table and the per-output critique are in `docs/spike/b-report.md` in `luran-sites`. Headline (gpt-6-luna, strict, effort low, 12 runs): 12/12 valid and first-pass valid, mean $0.0034 per site, p50 27.6 s, p95 39.3 s, 0 lint errors. Across all iterations (60 runs): 60/60 valid, 58/60 first-pass; the two failures were reasoning-token stalls, now handled by dropping effort on retry. gpt-4.1-mini is about 3x the cost, slower and weaker (strict 3/3 first-pass, JSON 0/3). Injection check on the hostile brief: luna 11 of 12 clean (the one miss repeated a poisoned FAQ fact), mini 0 of 3. Unit tests (45, no network) cover blueprint loading and AA palettes, the linter, the repair loop with a fake client, the cost meter and the strict-schema rules. Locally only the new test file plus `ruff check` / `black --check` on the touched files were run; CI runs the rest. The best output per brief passes zod `validate.ts` in `luran-sites` (`sites/gen-*.json`).

## Operate / roll back

Run: `poetry run python scripts/site_builder_spike.py --brief <brief.json> --out <site.json> [--blueprint auto|retail_store|restaurant|salon_services|professional_services] [--model <id>] [--runs N] [--mode strict|json] [--effort low|medium|high] [--lint-repair] [--seed-note]`. Validate a result with `npx tsx scripts/validate.ts <site.json>` in `luran-sites`. Nothing to deploy and nothing to roll back: the package is not imported by the app. Delete `app/site_builder/`, the three scripts, the test file and the `jsonschema` dev dependency to remove it.

## Follow-ups

- Make linter **errors** publish blockers in the product (reject and regenerate, or strip), not just report them.
- A larger fallback-palette library chosen in code (seeded per tenant) so two tenants in one niche do not share a palette.
- Image strategy: real tenant photos, or generated, instead of placeholders.
- Product work not in the spike: persistence, regeneration with the owner's edits kept, credits and gating, the Paystack phase, moderation of tenant-supplied text before it reaches the model.
