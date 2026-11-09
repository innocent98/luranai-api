# Task 14 report: USD Flutterwave plan creation script

Status: DONE. Commit: c5edf8028cb65b810b1dcfef446869bed0e21911 (on current branch, not pushed).

## TDD evidence
- Tests written first; first run failed at collection (script missing): `1 error during collection`.
- After implementation: `poetry run pytest tests/billing/test_create_flutterwave_plans.py tests/billing/test_flutterwave_provider.py --no-cov -q` -> 40 passed (new file has 22 tests incl. parametrized).
- `poetry run ruff check app/ scripts/create_flutterwave_plans.py tests/billing` -> all passed.
- `poetry run black --check app/ scripts/create_flutterwave_plans.py tests/billing` -> 386 files unchanged.

## What shipped
- `scripts/create_flutterwave_plans.py`: `async ensure_plans(provider, *, apply=True) -> dict[str, str]`, `main(argv, *, transport=None)`.
  - Dry-run default; `--apply` creates; `--dry-run` explicit no-op alias; the two flags are mutually exclusive.
  - Keys: `FLUTTERWAVE_PLAN_{LITE|PROFESSIONAL|GROWTH}_{MONTHLY|ANNUAL}` (ANNUAL per settings; names say Yearly, interval `yearly`). Names/amounts from `build_plan_rows()` USD cents.
  - Reuse = ACTIVE + same name + same amount (Decimal cents) + same interval + USD. A same-name active plan that differs is never touched; a new plan is created and a stderr warning names the old id.
  - Stdout only `KEY=id` lines; summary, "would create", and warnings on stderr. Missing key -> exit 1 "FLUTTERWAVE_SECRET_KEY is not configured". ProviderError -> exit 2 with the provider's safe message only.
  - `ensure_plans(apply=False)` returns only already-existing plans (missing ones are absent), so the dict has 6 keys only when everything exists or after apply.
- `app/services/billing/providers/flutterwave.py`: `list_plans` now raises `ProviderError("Payment plan list exceeds the page cap")` via for/else instead of silently truncating at 20 pages (required by ruling 3; only tests used list_plans). Covered by `test_page_cap_hit_errors_out_instead_of_creating`.

## Concerns / notes
- `ensure_plans` defaults `apply=True` (matches the brief's interface); the CLI is what defaults to dry-run.
- If a run fails midway, earlier creates are not printed; a re-run finds and reuses them (idempotent).
- A live run is untested against real Flutterwave: list-plan field names (`name`, `amount`, `interval`, `currency`, `status`="active") are assumed from the API docs/the mock; the owner should do the dry run first and check it lists existing plans correctly.
- No SOP/checklist/FE-guide edits made in this task (no existing billing SOP in docs/sop; left to the plan's closing docs pass).
