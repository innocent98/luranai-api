# Dependency lock file and monthly updates

**What shipped:** `poetry.lock` is now tracked in git (it was git-ignored), `.github/dependabot.yml` opens one grouped dependency PR a month, and the Dockerfile requires the lock (`COPY pyproject.toml poetry.lock ./`). Branch `chore/lock-dependencies`; PR reference is added when the PR is opened.

**Why:** the API image runs `poetry install` and the lock was not tracked, so every fresh (no cache) build resolved the newest versions allowed by `pyproject.toml` (most constraints are `^x.y` or `>=x`). On 2026-11-10 that pulled `playwright 1.65.0` over the previous good `1.64.1` and broke the staging CD (see `cd_playwright_libatomic.md`; fixed there by installing `libatomic1`). Builds were not reproducible, and a PR could pass CI on cached layers and still fail the CD.

**How:**
- `poetry.lock` generated with Poetry 2.2.1 (the version pinned in `Dockerfile` and CI) for the unchanged `pyproject.toml`. No constraint was edited, so the lock records what a fresh build resolves today (165 packages, lock-version 2.1, python `^3.11`). Notable pins: playwright 1.65.0, fastapi 0.115.14, pydantic 2.14.3, openai 1.109.1, sqlalchemy 2.0.57, cryptography 44.0.3, curl-cffi 0.16.3, qdrant-client 1.20.0, black 24.10.0, ruff 0.8.6.
- `poetry install` (Docker, CI, CD) now installs exactly these versions. Updates become a deliberate, reviewed change to `poetry.lock`.
- Dependabot, `pip` ecosystem (it handles Poetry projects), directory `/`, monthly, one group `python-dependencies` matching every package, `open-pull-requests-limit: 2`, commit prefix `chore(deps)`.
- Rejected: pinning only `playwright` (fixes one package, leaves the other 160 floating); weekly Dependabot (noise, and every update risks a CD surprise).

**What's involved:**

| File | Change |
|---|---|
| `poetry.lock` | new, tracked |
| `.gitignore` | removed the `poetry.lock` entry |
| `Dockerfile` | `COPY pyproject.toml poetry.lock ./` (was `poetry.lock*`, which silently built without a lock if it went missing); libatomic comment updated |
| `.github/dependabot.yml` | new |
| `docs/sop/cd_playwright_libatomic.md`, `docs/sop/referral_program_backend.md` | stale "lock not tracked" notes updated |

CI and CD needed no change: every Poetry step is plain `poetry install --no-root --with dev` (works with a lock), and the three venv cache keys are `hashFiles('**/poetry.lock')`. Before this change that hash was empty, so the key was constant and the cached venv never refreshed; now the cache invalidates exactly when the lock changes. `.dockerignore` does not exclude the lock.

**Verification:**
- `poetry check --lock` exits 0 (only the existing `[tool.poetry]` deprecation warnings); the lock `content-hash` (`72108415...ea0`) is the one Poetry computed for this `pyproject.toml`.
- `poetry install --dry-run --no-root --only main` in a clean environment printed "Installing dependencies from lock file" and 113 installs, including `playwright (1.65.0)`: the lock is the source of truth.
- NOT verified locally: the Docker image build and the CI run (the "Build Docker Images" job and the Lint/Test jobs are the proof). Not run: any test suite (no code changed).

## Dependency updates (routine)

| Situation | What to do |
|---|---|
| Monthly | Dependabot opens one grouped PR (`chore(deps): ...`). Check CI is green (Lint, Tests, Security Scan, Build Docker Images), read the changelog of any major bump (playwright, openai, sqlalchemy, pydantic), merge to `develop`. The next CD run proves the fresh image build. Merge or close it before the next one: the limit is 2 open PRs. |
| By hand | `poetry update` (all) or `poetry update <pkg>`, commit `poetry.lock` (and `pyproject.toml` if a constraint moved), push, CI. |
| Out of cycle | A security alert (CI Security Scan / Trivy, GitHub alert): `poetry update <vulnerable-pkg>`, CI, merge without waiting for the monthly PR. |
| Changing `pyproject.toml` | Run `poetry lock` in the same commit. A lock whose `content-hash` does not match `pyproject.toml` makes `poetry install` fail in CI and Docker (intended: it catches forgotten lock updates). |

**Operate / roll back:** to undo an update that broke something, revert the commit that changed `poetry.lock`; the next build installs the previous versions. To undo this whole change, revert the shipment commits (builds float again, the libatomic fix stays). Developers who kept a local ignored `poetry.lock` in their checkout: the tracked file replaces it on the next pull; run `poetry install` to sync your venv.

**Follow-ups:** the `[tool.poetry]` metadata triggers Poetry 2 deprecation warnings (migrate to `[project]`, separate change); consider a CI step `poetry check --lock` for a clearer error than the install failure; decide whether `playwright` should get a tighter upper bound (its driver changes have broken builds twice).
