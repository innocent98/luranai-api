# SOP: expose `Retry-After` through CORS so the dashboard can show the wait on a 429, 2026-11-15

## What shipped
`expose_headers=["Retry-After"]` on the app's `CORSMiddleware` (`app/main.py`), plus `tests/utils/test_rate_limit_retry_after.py`. No limit changed.

## Why
An owner hit the upload rate limit and the dashboard said only "Failed to upload". The backend already sent `Retry-After` and `detail.retry_after_seconds` on every 429 built by `app/utils/http_rate_limiter.py`, but a browser hides every response header outside the CORS-safelisted set from JavaScript unless the server lists it in `Access-Control-Expose-Headers`. The dashboard is cross-origin to the API, so it could never read the header. The body field was still readable; the header is the standard, so the dashboard (see the dashboard SOP `docs/sop/dashboard_error_messages.md`) now reads both.

## How
| Decision | Why |
|---|---|
| Expose only `Retry-After` | It is the one non-safelisted header the client needs. Nothing sensitive. |
| Set it on the shared middleware, not per route | Every limiter (IP, identifier, kb-writer) already shares the header contract; one place covers them all. |
| Do not touch limits or the value sent | Out of scope. Note: `Retry-After` is the full window (for example 3600 s for uploads), not the time left in the window, so it is an upper bound. |

## What's involved
- `app/main.py` (CORS block).
- `tests/utils/test_rate_limit_retry_after.py`: IP limiter 429 has the header and body seconds; identifier limiter 429 has the header; CORS exposes `Retry-After` on a real 429 from a probe app wrapped in the app's CORS settings.

## Verification
`pytest tests/utils/test_rate_limit_retry_after.py` (3 passed), `ruff check`, `black --check`. Not verified against a deployed origin: after deploy, `curl -si -H "Origin: <dashboard origin>" <api>/...` on a limited route should show `access-control-expose-headers: Retry-After`.

## Operate / roll back
Revert the one line. The dashboard falls back to the body's `retry_after_seconds`, then to a generic "try again in a few minutes".

## Follow-ups
- A 429 produced by nginx (`limit_req`) before the request reaches the app has no CORS headers at all, so the browser reports a network error. If uploads ever hit an edge limit, add CORS + `Retry-After` to that nginx error response (nginx-ssl-engineer).
- Make `Retry-After` the time actually left in the window rather than the full window.
