# CD staging smoke: make the step fail when pytest fails

**What shipped:** `Run smoke checks` (job `staging-smoke`) and `Run live API E2E suite` (job `staging-api-e2e`) in `.github/workflows/cd.yml` now fail when pytest fails. PR #225.

## Why
`poetry run pytest ... | tee log` returns tee's exit code. pytest was crashing at collection (`tests/conftest.py` imports `app.main`, which loads pydantic `Settings`; the job env had none of the required settings), but the job was green. The smoke step never tested anything (runs 42682843278, 42657289535, 42656608049). Pydantic's error text also dumped its input into the public Actions log, including a truncated prefix of a secret-named variable.

## How
- `set -o pipefail` before the pipe.
- The same inert placeholder settings `ci.yml` uses (sqlite memory DB, dummy keys; nothing from secrets). The live tests only use `requests` against `LURAN_E2E_BASE_URL`.
- `--tb=short --no-cov`.
- Rejected: `--confcutdir`/`--noconftest` to avoid importing the app (breaks when any test under `tests/e2e` imports `app`, as `test_promotional_grants_e2e.py` does); curl-only smoke (would drop the authenticated checks).

## Verification
`actionlint` clean for the changed steps. Not run live (only runs after a develop deploy); the first post-merge run is the proof, and it may now go red on a real problem.

## Operate / roll back
Revert the PR. A red `staging-smoke` job now means a real failure: read the pytest output in the job log or the `staging-smoke-logs` artifact.

## Follow-ups
Old run logs that printed the dump stay public until they expire or are deleted.
