# SOP: signed `startedAt` for public form submissions

**What shipped (2026-12-19, branch `feature/form-signed-started-at`):** the form's "started at" time is now minted and signed by the renderer, and the API checks it. A bot can no longer skip the "too fast" check by leaving `startedAt` out, backdating it, or replaying an old one. Renderer half: `innocent98/luran-sites`, branch `feature/form-signed-started-at`.

## Why
The abuse-gates work (`site_builder_abuse_gates.md`) dropped a submission that arrived less than 2 seconds after `startedAt`. But the value was an ISO time the browser made up itself, and a missing or unreadable one was never held against the visitor. So the one party the check is meant to catch controlled the evidence. The abuse-gates SOP listed this as a renderer follow-up.

## How
| Decision | Why |
|---|---|
| Wire format keeps the field name: `startedAt = "<epoch>.<22 chars>"` (33 characters; the field limit is 40) | No schema change and no new field. An **old API** cannot parse it, so its `too_fast` ignores it (not held against the visitor). The **new API** still reads the old ISO value |
| The mac is HMAC-SHA256 over `"<siteId>\n<formKey>\n<epoch>"`, cut to 128 bits, base64url, no padding | Binds the time to one site and one form: a value minted for another form or site is refused. 128 bits is plenty against guessing and keeps the value short |
| Key = `HMAC(renderer_key, "luran-form-started-at-v1")`, where `renderer_key` is the existing `SITE_RENDERER_KEYS` entry | No new secret to deploy or rotate. The derived key means the raw renderer key is never used for two purposes. Both configured keys are tried, so rotation by overlap keeps working |
| The browser fetches the time from the renderer (`GET /_luran/forms/<key>/start`) when the form appears | Pages are served from ISR, so a per-visitor signed time cannot be baked into the HTML |
| Two modes, `SITE_FORM_STARTED_AT_MODE` = `monitor` (default) or `enforce` | `monitor` is safe to deploy before the renderer: a valid signed time is trusted, everything else keeps the old advisory rule and bad values are only logged. `enforce` counts only a valid, fresh, old-enough signed time as a person |
| In `enforce`, a refused submission gets the same silent `202` as a stored one (nothing stored) | A bot learns nothing. The per-visitor rate limiter still runs first, so spam counts against the visitor |
| Verdicts: `ok`, `too_fast` (under 2 s), `expired` (over `SITE_FORM_STARTED_AT_MAX_AGE_S`, default 2 h), `future` (over 30 s ahead), `invalid` (bad mac or wrong form), `unsigned` | One function, `collections.started_at_verdict`, used by the endpoint and the tests |
| Rejected: put the time in the page HTML | Conflicts with ISR; one signed time would be shared by every visitor |
| Rejected: a one-use nonce per form load | Needs shared state in Redis on every page view. **So replay is not blocked**: one value from `/start` can be reused by any client until it expires. The value is a speed bump, not replay protection; the real defence against volume stays the rate limits (5 a minute and 30 a day per visitor, 200 a day per form, the per-visitor share of a form's day) |
| Rejected for now: binding the value to the visitor's address (IPv4 or IPv6 /64) | The address at `/start` and at submit can legitimately differ (Wi-Fi to mobile data, a dual-stack browser switching family), which would silently drop real messages; not cheap or safe enough for the gain |
| Max age 2 h (was 24 h), renderer refresh after 1 h, form waits 3 s (was 2.5 s) | Review fix: a shorter reuse window; and both ends count whole seconds, so a 2.5 s wait against the API's 2 s left about half a second of margin |

## What's involved
| Path | Change |
|---|---|
| `app/core/config.py` | `SITE_FORM_STARTED_AT_MODE` (`monitor` default), `SITE_FORM_STARTED_AT_MAX_AGE_S` (7200) |
| `app/site_builder/collections.py` | `sign_started_at`, `started_at_verdict`, the format regex, the 30 s future skew |
| `app/api/v1/endpoints/site_public.py` | `_looks_automatic` replaces `collections.too_fast` in `submit_entry` |
| `tests/site_builder/test_form_signed_started_at.py` | 33 tests: cross-language known-answer vector, every verdict, key rotation, both modes through the endpoint, no personal data in logs, idempotent retry |
| `scripts/capture_site_form_started_at.py` | the live capture script (see Verification) |
| `docs/fe-integration-captures/site-builder-form-started-at/` | the real captures, both modes |
| `docs/fe-integration-guide-site-builder-collections.md` | section 4a |

The known-answer vector (key `test-renderer-key-0123456789abcdef-vector`, site `0b6f6a1e-8a0e-4c5b-9a43-5d7f3a1c2e90`, form `enquiry`, epoch `1766142000` gives `1766142000.qtktMoqTr1D4lgbBTdy-Ly`) is pinned in both repos' tests, so the Python and JavaScript signers cannot drift apart.

## Verification
* 33 new tests pass. A mutation check (reverting `site_public.py`) makes 5 endpoint tests fail. Neighbouring suites (`test_collections`, `test_collections_review`, `test_abuse_gates_fixes`, `test_public_api`): 115 pass. `ruff check app/` clean; `black` clean on the touched files.
* **Live, both modes** (real API on a scratch Postgres and Redis, the real renderer production build, a fake edge that adds the visitor IP): 11 scenarios each, in `docs/fe-integration-captures/site-builder-form-started-at/`. Every capture records `entries_stored_by_this_request`, read from the owner's inbox, so "202" is never taken as "stored". The renderer's own JavaScript-signed time was accepted by the API's Python verifier (captures 09 to 11).
* **Not exercised:** a real browser running the form's JavaScript (the capture site had no `form` section; the client logic is unit-tested), staging, two keys rotating live (tests only), and the production edge.

## Operate / roll back
**Before flipping to `enforce`:** someone must watch the API log for `form startedAt invalid` warnings while in `monitor`. A key mismatch between renderer and API, or a site still on an old renderer image, makes real submissions arrive `invalid` or `unsigned`, and in `enforce` those entries are silently dropped with a normal 202. Flip only after the warnings have stayed at zero for real submissions. The default stays `monitor`.

**Deploy order:** (1) API with `monitor` (default; accepts both formats), (2) the renderer image with the signing route and the new form JavaScript, (3) after the renderer is live and `monitor` logs show no `invalid`, set `SITE_FORM_STARTED_AT_MODE=enforce` (env change, then restart). Enforcing before the renderer is deployed would silently drop every form entry. The smoke script `deploy/smoke-staging.sh` in luran-sites checks the whole chain.
**Watch:** warnings `form startedAt invalid|future|expired` (site and form ids only, no personal data). Bursts of `invalid` mean a bot or a key mismatch between renderer and API.
**Roll back:** set the mode back to `monitor` (immediate effect on restart). The code is additive; reverting the PR is safe too.

## Follow-ups
* Flip to `enforce` on staging, then before GA; nothing in prod yet.
* A real-browser run of a published form once a `form` section exists on a staging site.
* The renderer tag `contract-v1` predates the form block; re-tag when convenient.
