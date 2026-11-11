# CD fix: API image build failed on `playwright install` (libatomic.so.1)

**What shipped:** one line in `Dockerfile`: `libatomic1` in the runtime stage's apt install.

**Why:** the staging CD run after the Knowledge Writer env merge (run `42909903982`, develop `7b01922`) failed in `Deploy staging stack` > `Build and save API image` at `RUN playwright install --with-deps chromium`: `playwright/driver/node: error while loading shared libraries: libatomic.so.1` (exit 127). Root cause is dependency drift, not a code change: `pyproject.toml` has `playwright = ">=1.44"` and `poetry.lock` is not tracked, so a fresh (no cache) image build resolves the newest wheel. The previous good deploy (run `42682843278`, 2026-11-09) installed `playwright 1.64.1`; this one resolved `1.65.0`, whose bundled Node driver needs `libatomic.so.1`, which `python:3.11-slim` does not ship. The driver cannot start, so `--with-deps` never gets to install anything. Pull-request CI's "Build Docker Images" passed on the commits before this fix, most likely because it reused cached builder layers from the older resolve (not provable from the logs), so only the CD's fresh build caught it. The same failure would have hit the production deploy.

**How:** install `libatomic1` before `playwright install`. Harmless for older wheels (`--with-deps` already installs `libatomic1` into the final image once it can run, so runtime availability never depended on this line; the line only lets the installer start). Alternatives not taken: pinning `playwright` below 1.65 (hides the drift, still unlocked) and adding a lockfile (bigger change, separate decision).

**Files:** `Dockerfile` (runtime stage apt line).

**Verification:** an independent review confirmed the package name (Debian trixie), the stage and layer order, and that the PR's own "Build Docker Images" job passed `playwright install --with-deps chromium` on this head (run 42912748300; the resolved Playwright version in that job was not visible, so it is not proof the 1.65 case is fixed). The proof is the next CD run on develop: `Build and save API image` must pass, the post-deploy steps must run, and the auditor should launch Chromium in the running container. Not built locally.

**Operate / roll back:** revert the commit; the build then fails again on any fresh resolve of playwright >= 1.65 unless playwright is pinned below it.

**Follow-ups:** ~~track `poetry.lock` so builds stop floating~~ done in `docs/sop/dependency_lock_and_updates.md` (lock committed, monthly Dependabot).
