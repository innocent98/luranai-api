# Widget works on any customer website (public CORS) — 2026-11-28

**What shipped:** the public widget route (`/api/v1/widget/public/…`) now accepts calls from any website, without credentials. A business can paste the install snippet on its own site and the chat starts. We no longer add each customer's domain to server config. Branch `fix/widget-public-cors` → `develop`.

## Why
- The widget loader (`luran-widget/src/widget-loader.js`, served from cdn.luranai.com) runs **on the business's own website**. Its first call is `GET /api/v1/widget/public/config/{tenant_id}` with an `X-API-Key` header.
- That custom header makes the browser send a CORS preflight. The API answered preflights only for origins in `BACKEND_CORS_ORIGINS`, a fixed server env list (`CORSMiddleware` in `app/main.py`).
- Live probe 2026-11-28 against api.luranai.com: a preflight from `https://example-customer-site.com` got **400 with no `Access-Control-Allow-Origin`**; from `https://www.luranai.com` it got 200. So on any site not in that list, the config request failed and the widget never started. The only workaround was editing server config per business, which doesn't scale (owner: "if we're attending to 1,000 businesses…").
- A partner was told to "add our site addresses as allowed origins in the Luran dashboard". No such setting exists.

## How
- New `app/core/public_cors.py` with `PublicWidgetCORSMiddleware`. It is pure ASGI and only acts on paths that start with `/api/v1/widget/public/`. The trailing slash means look-alikes like `/widget/publicity` don't match.
  - **Preflight:** it answers itself with 200, `Access-Control-Allow-Origin: *`, methods `GET, POST, OPTIONS`, headers `Content-Type, X-API-Key, X-Visitor-Id`, and max-age 600.
  - **Responses** (including errors such as 401): it replaces any CORS headers with `Access-Control-Allow-Origin: *`. It **never** sends `Allow-Credentials`, so browsers won't send cookies.
- It is registered **last** in `app/main.py`, which makes it the outermost middleware. That way it answers before `CORSMiddleware` can reject the origin.
- **Security:** the route is protected by the business's public key (checked against the tenant) and never by cookies. `*` without credentials is the standard setup for public, key-protected embed APIs. Every other route keeps the strict, credentialed allowlist, and a test covers that.
- **Rejected alternatives:** a per-business "allowed sites" setting in the dashboard means more work for every customer and a migration. `allow_origin_regex=".*"` on the global middleware would have opened the credentialed dashboard routes too.

## Files
| Path | Change |
|---|---|
| `app/core/public_cors.py` | New middleware and `PUBLIC_CORS_PREFIXES` |
| `app/main.py` | Import, and `app.add_middleware(PublicWidgetCORSMiddleware)` after the others |
| `tests/api/v1/test_widget_public_cors.py` | 6 tests: any-site preflight, readable 200 and 401, allowlisted origin also gets `*`, private routes still 400, look-alike path not matched |

## Verification
- The new tests failed before the fix (4 of 6) and all pass after it. With the existing widget tests, 32 pass (`test_widget_public_config_first_responder`, `onboarding/test_widget_seen`).
- ruff, black and mypy are clean on the touched files.
- The only route under `/api/v1/widget/public/` is `GET /config/{tenant_id}` (route table checked), and it reads no cookies.
- **After deploy:** repeat the probe against staging-api, then api, from a made-up origin. It must return 200 with `access-control-allow-origin: *`:
  `curl -si -X OPTIONS https://api.luranai.com/api/v1/widget/public/config/<tenant-uuid> -H 'Origin: https://any-site.example' -H 'Access-Control-Request-Method: GET' -H 'Access-Control-Request-Headers: x-api-key,content-type'`

## Roll back
Revert the merge commit. No migration or env change.

## Follow-ups
- After this, the chat iframe (chat.luranai.com) calls the API from our own origin, which is already in the list. If a future public route is called directly from customers' sites, add its prefix to `PUBLIC_CORS_PREFIXES` with a test.
- Tell the partner the correct instructions: paste the snippet; nothing to configure.
