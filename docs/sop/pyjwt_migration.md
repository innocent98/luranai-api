# python-jose replaced by PyJWT (2026-11-12)

**What shipped:** every JWT encode/decode in `luranai-api` now uses PyJWT 2.15.1 (`pyjwt[crypto]`); `python-jose`, and with it `ecdsa`, `rsa` and `pyasn1`, are gone from `pyproject.toml` and `poetry.lock`. Branch `fix/replace-python-jose-with-pyjwt` -> `develop` (PR reference added when opened).

**Why:** Trivy flagged `python-jose` 3.5.0 (CVE-2026-85394, critical, no fixed release) and `ecdsa` 0.19.2 (CVE-2024-23342, high, no fix). The alerts were not reachable (every `decode` pins `HS256`), but every sign-in token goes through the library, and the two open alerts were the only criticals left after `dependency_vulnerability_triage_2026_11.md`.

**How:** a like-for-like swap. Same secret (`settings.SECRET_KEY`), same algorithm (`settings.ALGORITHM`, `HS256`), same claims (`exp`, `sub`, `jti`, `auth_type`, `admin_type`, ...), so tokens issued before the deploy still verify. `JWTError` became `jwt.PyJWTError` (base class of `ExpiredSignatureError`, `InvalidSignatureError`, `DecodeError`), so each `except` branch maps to the same HTTP response as before.

| Difference | python-jose | PyJWT | Effect here |
|---|---|---|---|
| `encode` return | `str` | `str` | none (`create_access_token` still wraps in `str()`) |
| `iat` in the future | accepted | rejected (`ImmatureSignatureError`) | no `iat` claim is minted by the app (only the FCM assertion, which is encode-only) |
| `sub` / `jti` type | `sub` must be str | `sub` and `jti` must be str | `create_access_token` already casts both to `str` |
| `aud` | ignored unless asked | token with `aud` and no `audience=` is rejected | no app token carries `aud`; the FCM assertion is encode-only |
| Short HS key | silent | `InsecureKeyLengthWarning` only | warning, no failure |

Alternatives rejected: `authlib` (heavier, larger surface) and keeping `python-jose` with a dismissed alert (leaves the critical open and the library unmaintained).

**What's involved:**
- Code: `app/core/security.py` (encode), `app/api/deps.py` (5 decode sites), `app/api/v1/endpoints/{auth,customer_auth,marketer_auth,platform_admin_auth,account_deletion,websocket}.py`, `app/utils/customer_credential.py`, `app/services/fcm_client.py` (RS256 encode of the Google OAuth assertion).
- Tests: the 10 test files that imported `jose` now import `jwt`; new `TestJoseTokenCompatibility` in `tests/unit/test_security.py`.
- Config: `pyproject.toml` (`python-jose` -> `pyjwt = {extras = ["crypto"], version = ">=2.10.1,<3"}`), `poetry.lock` (removed `python-jose`, `ecdsa`, `rsa`, `pyasn1`; `pyjwt` stays at 2.15.1, already locked as a transitive dependency).
- No migration, no env var, no API shape change, so no frontend guide change.

**Verification:**
- `ruff check app/` and `black --check app/` (CI commands, via `poetry run`): clean.
- Bounded tests on a scratch Postgres 15 and Redis 7 (containers removed afterwards): `tests/unit/test_security.py`, `tests/agent_caller/test_fcm_client.py`, `tests/referral/test_marketer_auth.py`, `tests/rating/test_staff_session_meta_allowlist.py`, `tests/voice/test_token_mint.py`, `tests/api/v1/test_customer_credential_hardening.py`, `tests/api/v1/test_account_deletion_api.py`, `tests/services/test_account_deletion_service.py`, `tests/api/v1/test_agent_websocket_auth.py`: 160 passed. The full suite, Trivy and the image build run in CI.
- Compatibility proof: the new test builds an HS256 token by hand (base64url + HMAC-SHA256, no JWT library, byte-for-byte the format `python-jose` emitted) and asserts PyJWT decodes it to the same claims. Same class asserts expired -> `ExpiredSignatureError`, wrong secret / garbage / `alg: none` -> `PyJWTError`.
- Independent Opus security review of the exact diff: see the PR description.
- Not verified: live sign-in against staging after deploy (do one login, one refresh and one logout per surface: dashboard, customer chat, agent app, marketer, platform admin).

**Operate / roll back:** deploy as normal; existing sessions keep working. To roll back, revert the commit (restores `python-jose` and the lock); tokens minted by PyJWT are plain HS256 JWTs and remain valid under the old library.

**Follow-ups:**
- Dismiss the two now-stale Trivy code-scanning alerts if GitHub does not close them automatically.
- Consider `options={"require": ["exp", "sub"]}` on decodes so a token missing `exp` is rejected (jose and PyJWT both accept it today; behaviour deliberately unchanged here).
