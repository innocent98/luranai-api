# SOP: `<luran-form>` on a chat-built (bundle) site accepts enquiries (stream S5/S7 follow-up, bug fix)

**What shipped.** Publishing a bundle site now creates one active `site_collections` row per distinct `<luran-form name>` on its pages (header and footer included), so the renderer's `POST /_luran/forms/<name>` reaches a form that exists and the entry shows in the owner's existing forms inbox. Publishing again (even the same version) heals a live site that went out without its rows. Branch `feature/bundle-form-intake`, PR into `develop` (not merged). No migration, no new route, no new setting. FE: `docs/fe-integration-guide-site-bundles.md` (section "Forms on a chat-built site") and the collections guide (`time` type).

## Why
Found on staging 2026-12-23. A published bundle site's `/enquiry` page drew the form; submitting it did `POST /_luran/forms/enquiry` and got `404 {"error":{"code":"form_not_found"}}`, and the visitor saw "We could not send that just now."

Root cause: the renderer's route (`luran-sites src/app/f/[host]/[key]/route.ts`) checks the host is published, then forwards to `POST /public/sites/{siteId}/collections/{key}/entries`, which answers 404 `collection_not_found` unless an **active** `site_collections` row has that key. For a SiteSpec site the setup wizard creates the row. A bundle has no wizard and nothing created it, so every `<luran-form>` on every chat-built site was a form that could never accept a submission (ship-dark: the builder is off in production).

## How
| Decision | Why / alternative rejected |
|---|---|
| **Provision at publish, inside `SiteService.publish`, under the site row lock, before the "already live with exactly this version" early return** (`app/site_builder/service.py`) | One transaction with the publish (a refusal leaves nothing behind), and a second publish of the live version heals sites published before this fix. Rejected: provisioning when a version is saved: a draft would then own live collections and the preview could take entries; provisioning in the renderer's first request: a visitor-triggered write |
| **Read the form the way the renderer reads it** (`app/site_builder/bundle/forms.py`, a port of luran-sites `src/parts/logic.ts` `parseFields`/`safeFormName`) | What the visitor sees must be what the API accepts and nothing else. Same defaults (`name,phone,message`), `select:a\|b\|c` is one field `choice`, unknown tokens dropped, secret-like tokens draw no form, 12 fields. Rejected: deriving fields from the HTML inputs (the part draws them at run time; the markup holds only the attribute) |
| **Same name, different fields: 422 `form_fields_conflict` at publish** (not the bundle validator) | The union would accept fields that one of the two forms never shows. The check is the same function as provisioning, runs on the exact bundle being published, and the message names the form and both places. Rejected for now: a validator rule in `scan_bundle` (earlier feedback to the chat model, but a cross-page rule in a per-section scan, with its own parity corpus). The same fields on several pages (a footer form) is one collection |
| **A name that cannot be posted to is refused by the safety scan, and never gets a row.** `_FORM_NAME` is now `^[a-z][a-z0-9-]{0,39}$` (`bundle/html_rules.py`) | The collection key and the renderer's route both start with a letter; "2024" drew a form that could never submit. Refused while the owner is still chatting (422 `unsafe_bundle`). `forms_in_bundle` also skips such names (and secret-field or empty forms) as defence in depth |
| **Defaults and creation reuse `CollectionService.create`** (`app/site_builder/form_provision.py`): `kind` form, `retention_days` 365, the same field normaliser, 10 forms per site, the same savepoint on a key clash | No second definition model. Nothing is required (the part draws no required marker); the limit is checked before any row is written (409 `collection_limit`) |
| **Idempotent and additive.** An existing row keeps the owner's label, `required` and length on fields still on the page; `choice` options follow the page; new fields are added; a dropped field is removed only if the form has **no entries** (otherwise kept, optional, so the inbox and the CSV keep the column). A form leaving the page keeps its row and entries; nothing is ever deleted. An **archived** form still on the page is made active | Never drop stored data. `payload` is one encrypted JSON blob so removing a definition does not delete values, but the export builds its columns from the definition, so dropping it would hide data. Reactivating overrides the owner's archive: the page draws the form, so a dead form is the bug being fixed; the owner removes it from the page to retire it |
| **`submit` and `success` from the page win when the page gives them** | An edit in chat must show: the API's `success_message` is what the renderer shows after a 202. Blank on the page leaves what the owner set |
| **New collection field type `time`** (`HH:MM`, 24-hour; `validate_submission`, the owner API's `FieldDef`, exempt from the card check; code `invalid_time`) | `<luran-form fields="time">` is part of the parts contract and had no collection type, so it would have been silently dropped. Rejected: mapping it to free text (accepts anything) |

## What's involved
| Path | Change |
|---|---|
| `app/site_builder/bundle/forms.py` (new) | `parse_fields`, `forms_in_bundle`, `distinct_forms` (the 422 conflict), `FORM_KEY` |
| `app/site_builder/form_provision.py` (new) | `provision_bundle_forms`: create, merge fields, reactivate, limit check |
| `app/site_builder/service.py` (`publish`) | reads the forms after the bundle checks and pin, provisions before the early return |
| `app/site_builder/bundle/html_rules.py` | `_FORM_NAME` must start with a letter |
| `app/site_builder/collections.py`, `app/schemas/site_collection.py` | the `time` type |
| `tests/site_builder/test_bundle_form_intake.py` (new, 28 tests), `tests/site_builder/capture_bundle_form_intake.py` (new, not collected) | tests and the live capture |
| `docs/fe-integration-guide-site-bundles.md`, `docs/fe-integration-guide-site-builder-collections.md`, `docs/fe-integration-captures/site-bundle-forms/` (01 to 09) | FE guide and real bodies |

## Verification
* `test_bundle_form_intake.py` (real Postgres and Redis, the real ASGI app, no mocks): publish, renderer-style submit (renderer key and host headers) answers 202 `{"status":"received",...}` and the entry is read back through `GET /sites/{id}/entries` and the CSV export; 422 `validation_failed` names the failing fields (`unknown_field`, `invalid_time`, `invalid_choice`) and stores nothing; default fields; a footer form; publishing twice (and with a new version) leaves one row; deleting the row and publishing the same version heals it; field add keeps the owner's `required` and label; a dropped field goes with no entries and stays with entries; a form leaving the page keeps its row and entry; an archived form comes back; same name with different fields is 422 `form_fields_conflict` and publishes nothing; the same fields twice is one row; 11 forms is 409 `collection_limit` with no row written; four invalid names are refused at save; a draft and an unpublished site take nothing (404), and a form added to the draft is 404 until the next publish; honeypot still silent.
* Also run, bounded: `test_collections.py`, `test_collections_review.py`, `test_card_backstop.py`, `test_form_section.py`, `test_bundle_publish_gates.py`, `test_bundle_qa_gate.py`, `test_bundle_scan*.py`, `test_bundle_contract_parity.py`: 963 passed. `ruff check app/` and `black --check app/` clean; `alembic heads` one head (`sb27_site_chat`), no migration.
* **Live capture** (`capture_bundle_form_intake.py`, the real API on a scratch Postgres 15 and Redis 7): `docs/fe-integration-captures/site-bundle-forms/01..09`.
* **Not verified:** the real renderer (luran-sites) posting from a browser to this API: its route and part were read, not run; a staging round trip after deploy (publish the Mama Tolu site again, which heals it, then submit `/enquiry`).

## Operate / roll back
Deploy the API; **republish each already-live bundle site** (or wait for the owner's next publish) to create its forms. The staging site `a-website-for-mama-tolus-bakery-in-lagos` needs one publish call. Roll back by reverting the PR: rows already created stay (they are ordinary collections, visible and deletable in the forms list); nothing else changes. Without the fix a form 404s as before.

## Other parts: same class of bug? (read, not widened)
| Part | Backend dependency | Verdict |
|---|---|---|
| `luran-products` | `bound.offerings`, the tenant's live catalogue (no per-site row); empty unless the catalogue switch is on | fine; draws nothing without a catalogue |
| `luran-checkout` | `/_luran/checkout*` to `site_checkout.py`, which needs the owner's payment settings | not a publish row: `enabled:false` until the owner connects payments; by design |
| `luran-reviews` | `bound.reviews`, hard-coded `{summary:null, items:[]}` (`app/site_builder/bound.py:136`) | **gap**: no data source for a bundle (there is no spec to fall back to), so it always draws nothing |
| `luran-hours` | `bound.hours`, hard-coded `null` | **gap**: same |
| `luran-map` | `bound.contact.address` / `geo`, hard-coded `null` | **gap**: same |
| `luran-whatsapp` | `bound.contact.whatsapp`, hard-coded `null` (the engine brief says "the renderer's part supplies it") | **gap**: the link never draws; the tenant's linked number is never served |
| `luran-chat` | the by-host `widget` `{tenantId, publicKey}` (contract `public-api-by-host`): `public.build` never sets it for a bundle, although `ensure_chat_key` mints the key at publish | **gap**: no widget loads, and the button's fallback (WhatsApp) is also empty. A product call (load the widget on every page, or only when `<luran-chat>` is present) and the key is minted after the early return, so it was not a one-line fix; left alone |

## Follow-ups
* Fill `bound.reviews`, `hours`, `contact` and the by-host `widget` for bundle sites (the four gaps above): one stream, the data sources decided first.
* A submission with every field blank is stored (`{}`): all fields are optional because the part draws no required marker. Decide whether the public endpoint should refuse an empty entry.
* The CSV guard writes a phone number starting with `+` as `'+234...` (PR #318's formula guard); consider exempting phone-typed fields.
* The renderer's error table has no text for `invalid_time` (shows "Please check this."); add one in luran-sites.
* An owner-added field in the forms list that is not on the page is dropped at the next publish while the form has no entries (the page cannot draw it).
