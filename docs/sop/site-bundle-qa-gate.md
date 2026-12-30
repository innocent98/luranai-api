# SOP: the publish-time QA gate on bundle sites (chat-first Site Builder, stream S7 T2)

**What shipped.** Publishing a chat-built (bundle) site now turns the QA worker's findings into the publish decision and tells the owner what it found: an **error** finding refuses the publish with a 422 `qa_blocked` that lists the findings by code, page, section, element and a plain-English sentence; **warnings** do not block and come back in a new `quality_check` object beside `data` on the 200; a worker that cannot answer refuses the publish with a **retryable** 503 `qa_unavailable`. Branch `feature/bundle-qa-gate`, PR into `develop` (not merged). No migration, no new route, no new setting. Builds on `docs/sop/site_builder_qa_service.md` (the client) and the luran-sites worker SOP `docs/sop/bundle-qa.md` (luran-sites repo; the two new finding codes).

## Why
The gate was built for the SiteSpec path. Its transport already works for bundles (it hands the worker the signed preview link of the exact draft, and the worker renders bundle drafts since luran-sites `feature/bundle-qa`), but three things did not:

1. **The owner got the worker's raw sentence.** The worker's `message` quotes the site (link text, alt text, a line of copy, a URL). For a site the model wrote from a customer's own messages that means phone numbers and e-mail addresses in a 422 body that also reaches logs and error trackers. It also changed wording whenever the worker did.
2. **Where was thrown away.** The client kept `page` and `sectionId` but dropped `selector`, so "the page scrolls sideways" could not say which element.
3. **Warnings were invisible.** A passing publish returned the plain site object, so the "unfilled picture spot" warning the FE guide promised ("Unfilled picture slots warn at publish") had nowhere to ride, and a blocked-then-fixed owner never learned what else the check saw.

When this shipped, `SITE_BUILDER_ENABLED` outside dev/test/staging needed `SITE_QA_GATE=enforce`. **Changed 2026-12-30:** the gate is optional in every environment (`docs/sop/site_builder_qa_optional.md`).

## How
| Decision | Why / alternative rejected |
|---|---|
| **The owner reads our sentence per code, never the worker's text.** `app/site_builder/qa_findings.py` has one sentence for each code the worker defines (its own `ownerHint`s, `luran-sites src/qa/codes.ts`), one for the `QA_A11Y_*` family (axe rule codes are generated), and a generic sentence per severity for a code we do not know | Nothing the worker typed can leak (tested with markup, an e-mail address, a phone number and a token in the message, the selector and the page). Rejected: scrubbing the worker's message (`pt=`/JWT scrub stays for the internal copy): a scrub list cannot recognise a phone number in a sentence |
| **Severity is the worker's.** An unknown code blocks if the worker said `error` and does not if it said `warning`; an unrecognised severity word counts as a warning; `info` is not listed. `blocked: true` from the worker, or any error finding or non-zero error count, still blocks (unchanged: a contradiction never passes) | luran-sites `bundle-qa.md`: "unknown codes must degrade to the finding's own severity". A new worker code therefore needs no backend release to be safe |
| **Where, in the bundle's own shapes.** `page` is a path (`/`, `/menu`; the worker's `""` is the home page), `section_id` matches `^[a-z][a-z0-9-]{1,40}$`, so the pair can be sent straight back as the chat message's `selected`. `element` is the worker's CSS selector, kept only if made of tag, `#id`, `.class`, `:nth-of-type()` and combinators; a selector with a quote, bracket, `=`, `@` or `<` is dropped. `section_id` and `element` are absent (not null) when there is none | A selector with an attribute value can hold text. Anything that does not fit its shape is dropped, and a bad page falls back to `/` |
| The same problem on the same page, section and element is **listed once** (two blocked loads on one page read the same), errors first, at most 25. `summary` keeps the worker's counts | The FE guide tells the dashboard the list can be shorter than the count |
| **The slot is `quality_check`, a sibling of `data`** on `POST /sites/{id}/publish`: `status` `passed` or `not_run` (gate off, or nothing new to check), `errors` (always 0 there), `warnings`, `findings` (the warnings), `not_verified` | The chat API had no verdict slot (the brief said it did; `app/schemas/site_chat.py` and the guide had none), so it is added to the existing route. Beside `data`, not inside it: `site_dict` is shared by `GET /sites`, unpublish and the chat project |
| `503 qa_unavailable` gains `retryable: true`, `retry_after_seconds` (30) and the `Retry-After` header | "Refused with a clear retryable error". The 30 s matches the breaker's cooldown. The state is still never a pass |
| A report that reached the page cap says so in `not_verified` ("Only the first 6 pages of the site were checked") | A bundle can have 12 pages; the worker is asked for at most 6 (its job timeout is 60 s and about 40 s buys 6 pages). Raising the cap needs a worker timeout change; until then a pass must not read as "the whole site". Rejected: asking for 12 and risking a 504 on every large site |
| The SiteSpec path is untouched in behaviour, and now shares the mapping | It reaches the same `require_pass`, so its 422 also gets our sentences, `element` and page paths. The old path is deleted by S8; nothing there was kept apart |
| The contract is extended in place: `PublishResult`, `QaBlockedBody`, `QaUnavailableBody` in `app/schemas/site_chat.py`, one operation `publishSite` in `scripts/gen_site_chat_openapi.py`, six fixtures and six captures (`55` to `60`) | The existing contract test already ties models, fixtures, captures, the OpenAPI file and the guide together |

## What's involved
| Path | Change |
|---|---|
| `app/site_builder/qa_findings.py` (new) | the sentences, `present`, `present_all`, `quality_check` |
| `app/site_builder/qa.py` | `_parse_report` keeps `selector` and notes a hit page cap; `require_pass` builds the 422 from `qa_findings`, the 503 carries `retryable`; docstring |
| `app/api/v1/endpoints/sites.py` (`publish_site`) | returns `quality_check` beside `data` |
| `app/schemas/site_chat.py`, `scripts/gen_site_chat_openapi.py`, `docs/openapi/site-chat.openapi.json` | the new models and operation (additions only) |
| `tests/site_builder/test_bundle_qa_gate.py` (new, 29 tests), `tests/site_builder/fixtures/qa_worker/` (3 real worker reports), `tests/site_builder/fixtures/chat_api/55..60`, `test_chat_api_contract.py` (17 operations) | tests |
| `scripts/capture_site_qa_gate.py`, `docs/fe-integration-captures/site-chat/55..60` | the live capture |
| `docs/fe-integration-guide-site-chat.md` | section 4 `POST /sites/{site_id}/publish`, traps 11 to 13, errors, UX 10 to 13, verification rows |

## Verification
* **Unit and API tests** (`test_bundle_qa_gate.py`, a real Postgres, the worker an `httpx.MockTransport` replaying the worker's real reports for bundle sites): error blocks (CSP, overflow with element and section); warnings pass and come back; an unknown error code blocks by its severity and an unknown warning does not; an unknown severity word is a warning; info is not listed; `blocked` with no error finding still blocks; the page cap is said; hostile worker text (markup, e-mail, phone, token, attribute selector, bad page and section) never reaches the 422; six worker failures (timeout, refused connection, 503, 502 `preview_unavailable`, 401, garbage) each give the retryable 503 and publish nothing; the gate off runs no check and says `not_run`; tenant B publishing tenant A's site is 404 and the worker is never called; each publish renders its own slug and version (signed link claims); responses validate against the contract models. Mutation checks: echoing the worker message, listing info and counting an unknown severity as an error, and `retryable=False` each fail the suite.
* Also run: `test_qa_client.py`, `test_abuse_gates.py`, `test_abuse_gates_review.py`, `test_abuse_gates_fixes.py`, `test_chat_api_contract.py` (427 tests), `test_sites_api.py`, `test_revalidation.py`: 752 passed together.
* **Live capture** (`scripts/capture_site_qa_gate.py`, the real API over HTTP, the real `HttpQaGate` over a real socket): 55 to 61 (61 added 2026-12-23: `503 parts_runtime_unavailable`; 55 and 59 regenerated then: a publish now writes the pinned system version, so they show version 2). **The QA worker was a local stub** serving the worker's own reports (luran-sites `docs/evidence/bundle-qa/`), not a worker that rendered anything.
* **Not verified:** the real worker rendering a real renderer draft through our preview link, from this API (the luran-sites `qa-draft-live` run, or a staging round trip once the QA VM exists); a read timeout against a live socket (unit-tested); a bundle of more than 6 pages end to end.

## Operate / roll back
Nothing to deploy beyond the API. `SITE_QA_GATE` (`off` or `enforce`), `SITE_QA_URL`, `SITE_QA_TOKEN` are unchanged; staging may keep the gate `off` until the QA VM exists (the response then carries `quality_check.status: "not_run"`). Roll back by reverting the PR: the publish response loses `quality_check`, the 422 goes back to the worker's own sentences.

## Follow-ups
* **Contract gap with the luran-sites worker:** none in shape (request and report are unchanged). Open: the draft check needs the renderer's preview bridge and cookie rules (luran-sites `bundle-qa.md`, "Not run live: the draft route"); nothing here proves it.
* Raise the page cap above 6 once the worker's job timeout allows (the worker accepts 12).
* `docs/fe-integration-captures/site-builder-qa/92-qa-blocked.json` (SiteSpec era) shows the older worker wording; it is kept as history.
* S8 deletes the SiteSpec path; the gate's tests for it go with it.
* The dashboard's publish panel (S5b/S5c) must show the progress state, the findings and the warnings (guide section 10, items 10 to 13).
