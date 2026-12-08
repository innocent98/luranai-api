# Dependency bumps, December 2026 (the safe part of Dependabot #269)

**What shipped:** 20 of the 24 package bumps Dependabot proposed in #269 (`chore(deps)`, monthly group), applied to `develop` on branch `chore/deps-safe-bumps`. PR: [#271](https://github.com/innocent98/luranai-api/pull/271). It supersedes #269, which is closed. Four bumps are held back on purpose (see below). There are two code changes: a `black` 26 reformat of 18 files (formatting only), and 3 tests adapted to FastAPI 0.165's route tree (test-only).

**Why:** #269 failed CI for two separate reasons, and a third break turned up while this subset was being tested:

| Package | #269 bump | Why it is held back |
|---|---|---|
| `bcrypt` | 3.2.2 → 5.0.0 | `passlib` 1.7.4 reads `bcrypt.__about__`, which bcrypt removed in 4.1. `CryptContext(schemes=["bcrypt"])` in `app/core/security.py:14` raises `AttributeError` at import, so every test errors at setup. |
| `passlib` | 1.7.4 → 1.9.5 | 1.9.x is published by a new maintainer (`notypecheck/passlib`) and is the counterpart of the bcrypt upgrade. It changes the password-hashing library, so it goes with the bcrypt migration and its review. It is not taken on its own. |
| `ruff` | 0.8.6 → 0.17.6 | 0.17 newly enforces `UP042` on the 62 `(str, Enum)` classes in `app/`, which gives 65 lint errors. |
| `sqlalchemy` | 2.0.57 → 2.1.9 | 2.1 breaks the test harness in two ways, both reproduced locally (details below). It is kept at `<2.1` and moves only to 2.0.59, a patch release in the same line. |

**How:**
- Each `pyproject.toml` constraint was widened exactly as #269 did, except the four above. Then `poetry update --lock <the 20 packages>` ran with the exact #269 versions temporarily pinned, so the lock matches #269 package for package. Without the pins, Poetry picks newer patches (e.g. openai 3.66, fastapi 0.165.2). The real constraints were then restored and `poetry lock` was run. A script comparing #269's lock with this one shows only `bcrypt`, `passlib`, `ruff` and `sqlalchemy` differ.
- `bcrypt = ">=3.2.2,<4.1"` (was `"3.2.2"`) and `sqlalchemy = ">=2.0.41,<2.1"` (unchanged) each carry a comment that points here, so the cap is not lifted by accident. `ruff = "^0.8.0"` already caps below 0.9. `passlib = "^1.7.4"` still allows 1.9.x, so a blanket `poetry update` would take it; don't run one until the hashing migration lands.
- `black` 24.10 → 26.10.1 brings its 2026 stable style. `black app/` reformatted 18 files (14 insertions, 38 deletions): mostly `text("""…""")` hugging and removed blank lines, and black guarantees the AST is unchanged. This was taken rather than pinned, because black 24.10 is flagged by two Semgrep supply-chain advisories that 26.x does not have.
- Rejected: taking #269 as is (red CI); fixing passlib in place by monkey-patching `bcrypt.__about__` (it hides the real migration); patching the test harness for SQLAlchemy 2.1 in this PR (2.1 has more behaviour changes than the two found, and it needs its own review).

**FastAPI 0.165: included routers no longer flattened (found in CI, fixed in tests).** From 0.133 to 0.165, FastAPI stopped copying an included router's routes into `app.routes`. Each `include_router` is now one private `_IncludedRouter` node, and `app.routes` shows only 7 top-level entries. Request routing is unaffected, and no app code walks `app.routes`. Three tests that inspected `app.routes` found nothing: `test_admin_currency::test_new_routes_declare_the_rate_limit` and `test_enterprise::test_offer_routes_declare_the_admin_rate_limit_and_super_admin_dependency` (`assert 0 == 3/2`), and `test_payout_endpoints::test_prepare_route_is_not_shadowed_by_the_batch_id_routes`. Fix: they now walk `fastapi.routing.iter_route_contexts(app.routes)`, FastAPI's public iterator over the effective routes (used by its own OpenAPI generator). It yields routes in match order, with include-level dependencies applied. Rule for new tests: **never iterate `app.routes` to find API routes; use `iter_route_contexts`.** CI run 48066146616 showed exactly these 3 failures (7,361 passed); all 3 pass locally after the change.

**Taken (20):** fastapi 0.133.1 → 0.165.0, uvicorn 0.54.0 → 0.55.0, pydantic 2.14.3 → 2.14.4, pydantic-settings 2.16.2 → 2.16.3, python-multipart 0.0.33 → 0.0.34, loguru 0.7.3 → 0.8.0, email-validator 2.3.0 → 2.4.0, httpx 0.28.1 → 0.29.0, gunicorn 26.2.0 → 27.0.1, openai 1.109.1 → 3.60.0, pypdf 7.0.1 → 7.2.0, playwright 1.65.1 → 1.65.2, trafilatura 2.3.1 → 2.4.0, xhtml2pdf 0.2.28 → 0.2.29, pytest 8.4.2 → 9.2.0, pytest-asyncio 1.4.1.post1 → 1.5.0, black 24.10.0 → 26.10.1, isort 6.1.0 → 9.0.2, pylint 4.1.3 → 4.1.4, ipython 9.18.1 → 9.19.1. Transitive changes match #269 exactly: new `httpx2`, `httpcore2`, `httpx2-jsfetch`, `truststore`, `opentelemetry-api`, `pytokens`, `courlan` 1.5.0; dropped `babel`, `distro`, `justext`, `lxml-html-clean`, `tld`, `tqdm`.

**What's involved:**

| File | Change |
|---|---|
| `pyproject.toml` | constraints widened as in #269; `bcrypt` capped `<4.1`; comments on the bcrypt and sqlalchemy caps |
| `poetry.lock` | regenerated (Poetry 2.2.1) |
| 18 files under `app/` | `black` 26 reformat only |

**Verification (local, Python 3.11, Poetry 2.2.1, the venv installed from the new lock):**
- `poetry check --lock` OK; `ruff check app/`: all checks passed (ruff 0.8.6); `black --check app/`: 402 files unchanged (black 26.10.1). CI has no mypy step, so none was run.
- Installed: bcrypt 3.2.2, passlib 1.7.4, sqlalchemy 2.0.59, openai 3.60.0, fastapi 0.165.0.
- Bounded tests on Postgres 15 + Redis 7 (scratch containers, removed afterwards): the auth and security set (`test_customer_auth`, `test_customer_credential_hardening`, `test_company_registration`, `referral/test_marketer_auth`, `unit/test_security`, websocket auth), DB and migration tests (`tests/db/`, `referral/test_models_migration`, `rating/test_rating_request_concurrency`, `test_config_db_driver`), and the tests that use the OpenAI SDK (`test_openai_integration`, `test_llm_kwargs_builder`, `offerings_ai/test_reply_language`, `test_guard_flow`, `knowledge_writer/test_service`, `sales/test_chat_sales_generation`, `auditor/test_llm_seam`, `services/test_image_moderation`, `test_rag_action_routing`): **319 passed, 2 skipped, 0 errors.** The CI SQLite flow job (`test_chat_flow_router`, `test_flow_action_call_regressions`): 14 passed.
- The full suite, coverage, the Docker build and the security scan were left to CI.

**SQLAlchemy 2.1 findings (for the deferred task):**
1. A bare `postgresql://` URL now means psycopg (v3), which is not installed (we ship `psycopg2-binary`). The app is already safe: `Settings._pin_postgres_driver` (`app/core/config.py`, `normalize_postgres_driver`) rewrites the URL. But `tests/conftest.py` (`PG_DATABASE_URL`) and several tests build engines from the raw `DATABASE_URL` env var, so 59 tests failed with `ModuleNotFoundError: No module named 'psycopg'`. Fix: normalise `os.environ["DATABASE_URL"]` at the top of `tests/conftest.py` with the same helper. This was tried and it works.
2. `Enum(..., create_type=False)` on the generic `sqlalchemy.Enum` (`app/db/models/platform_admin.py:55`) is now honoured, so the test `Base.metadata.create_all` no longer creates `platform_admin_role`. Every Postgres test that builds the schema fails with `type "platform_admin_role" does not exist`. A/B on a clean schema: `tests/db/test_offering_models.py` gives 20 passed on 2.0.57 and 1 passed / 19 errors on 2.1.9. Production is not affected (migrations create the type), but the harness needs a fix: drop `create_type=False`, or create the type in the conftest bootstrap.

**Operate / roll back:** nothing to run. To roll back, revert the merge commit; the next build installs the previous lock. Note that the reformat commit and any later `app/` edits may then conflict on formatting: run `black app/` with the black version that is installed.

**Follow-ups (also in `docs/checklist/master-checklist.md` → "Dependency updates"):**
- [ ] **Password hashing off passlib 1.7.4.** Move to bcrypt ≥ 5, either with passlib 1.9.x (new maintainer: review it) or by replacing passlib with `pwdlib` or direct `bcrypt` calls. This is auth code, so it needs the security-critical review (Opus). Existing stored `$2b$` bcrypt hashes stay valid with either library. Test login with a hash created under 3.2.2. bcrypt 5.0 raises `ValueError` for passwords over 72 bytes, where 3.2 silently truncated them: check how sign-up and login cap password length.
- [ ] **ruff 0.17.** Either migrate the 62 `(str, Enum)` classes to `enum.StrEnum`, or ignore `UP042`. Check first that `str()` and f-string output are unchanged: for a `(str, Enum)` member, `str()` gives `Class.MEMBER`, while for `StrEnum` it gives the value. Any code that formats enum members into strings changes output.
- [ ] **SQLAlchemy 2.1.** Apply the two harness fixes above, then read the 2.1 migration notes for other changes and run the full suite in CI.
- [ ] Optional: have Dependabot ignore these packages (`ignore` with `update-types` or versions in `.github/dependabot.yml`) until the tasks land, so the monthly PR does not go red for the same reasons.
