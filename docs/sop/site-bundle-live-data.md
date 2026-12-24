# SOP: the parts of a chat-built site draw real data (WhatsApp, hours, map, chat; reviews stay empty)

**What shipped.** A published bundle site now gets, in the by-host payload the renderer reads, the tenant's linked WhatsApp number (`bound.contact.whatsapp`), opening hours (`bound.hours`), address (`bound.contact.address`) and the chat widget credentials (`widget`); the generator is told which of these the owner has, so it only places a part that will draw something. Re-publishing now heals a missing or switched-off chat key. One migration (`sb30_tenant_business_address`, a nullable column). PR into `develop` (branch `feature/bundle-bound-data`, not merged). Follows `docs/sop/site-bundle-form-intake.md`, whose "Other parts" audit found these four parts and the widget dark.

## Why
Staging, 2026-12-23: `<luran-whatsapp>`, `<luran-hours>`, `<luran-map>`, `<luran-reviews>` read `bound` fields that `bound_data` hard-coded empty (a SiteSpec site falls back to its spec; a bundle has none), and `public.build` never set the by-host `widget` although `ensure_chat_key` mints the key at publish. The owner's first requirements for the builder were the enquiry form (fixed in the form-intake SOP), WhatsApp ordering and chat, so a button that never draws is the product not working.

## How: where each fact comes from
Only owner-confirmed data; nothing is defaulted or guessed. A fact leaves the platform **only when a page of the site places the part that reads it** (`parts_in_bundle`), so a site with no `<luran-whatsapp>` or `<luran-chat>` never serves the linked number from `/_luran/data/contact`.

| Datum | Source (precedence) | Served when | Absent means |
|---|---|---|---|
| `bound.contact.whatsapp` | `whatsapp_connections`: the tenant's **connected** lines, first linked wins, digits only, 8 to 15 of them (what `waLink` accepts). Same table the old brief used for `whatsapp_linked` | a page places `luran-whatsapp` or `luran-chat` (chat falls back to WhatsApp) | `null`: the part draws nothing |
| `bound.hours` | `tenants.support_hours` (company profile, free text, 120). Served as `{timezone:"UTC", weekly:[], display:[{days:"Opening hours", hours:<text>}]}`. `weekly` stays empty, so the part never claims "open now" from prose; `timezone` is required by the contract and unused while `weekly` is empty | a page places `luran-hours` | `null` |
| `bound.contact.address` | **new** `tenants.business_address` (String 255), set with the existing `PUT /api/v1/tenant`; one line, clipped to 200 | a page places `luran-map` | `null` |
| `bound.contact.geo`, `phone`, `email`, `social` | not served: no part reads them, and the owner's private phone and email are never published | never | `null` / `[]` |
| `bound.reviews` | **always empty**. The only review data on the platform is `session_ratings`: the private, anonymous satisfaction score a customer gives a support chat (comment encrypted at rest, no name, no consent to be quoted, no moderation flag). Publishing it would be wrong, and the contract promises "moderated and approved only". An owner-approved testimonial store is the follow-up | n/a | `{summary:null, items:[]}`; the generator is told there are none |
| `widget` | the site's own chat key (`sites.chat_public_key`, key row active), `{tenantId, publicKey}` | state `published`, a bundle, and a page places `luran-chat` | `null`. Never in a draft preview |

The profile text is **brand-checked when served** (`brands.check_fields`, the same check `bound.py` runs on offerings, which are also live): hours and address are checked in one call (a brand in one and "OTP" or "verify" in the other is a hit only together), and when they pose as a bank or payment brand with an impersonation word both are withheld from the public site and from the brief (`data_on_file` uses the same functions), and a warning is logged; the owner still sees them in the profile.

Why the owner's chat does not set structured facts: `site_briefs` is the AI's free-text summary of the chat, which the summariser is told never to put phone numbers in; it is not a source a public page may read. So the address needed a column, and hours reuse the profile field the public support page already shows.

Decisions and rejected alternatives:
* **Widget on pages with `<luran-chat>`, not every page.** The backend serves `widget` only for a site that places the part somewhere; the renderer narrows to the page (luran-sites PR `feature/widget-only-with-chat-part`, see Operate). Rejected: serve it always and let the renderer decide (every bundle site, including ones with no chat part, would carry a public key and load a script).
* **Key minted before the "already live" return** in `SiteService.publish` (`service.py`), like the forms: publishing the same version again mints a missing key and switches a deactivated one back on.
* **Preview shows the same facts as live** (owner-only token), so the owner can see the button work before publishing; the widget is never in a preview.
* **The model is told which facts exist, never their values** (`Brief.facts()`: `whatsapp_linked`, `address_on_file`, `hours`, `reviews`; one function, `bound.data_on_file`, feeds both that and the public payload, so they cannot disagree). The design guide (`engine/prompts/design_guide.md`) says to leave a part out when its fact is missing and to say in `@@reply` how to add it. Rejected: a hard gate that refuses a bundle with an unfed part (the owner may place the button first and link the number later; it then simply starts working).
* Rejected: a structured-facts directive (`@@facts`) so the chat can store an address. Bigger engine change; the company profile is where the owner already keeps their details.

## What's involved
`app/site_builder/bound.py` (`parts_in_bundle`, `whatsapp_number`, `profile_hours`, `profile_address`, `data_on_file`, `bound_data(..., bundle=)`), `public.py` (`_widget`, `widget` key, bundle passed to `bound_data`), `service.py` (`ensure_chat_key` before the early return), `engine/brief.py` + `engine/types.py` + `engine/prompts/design_guide.md`, `db/models/tenant.py` + `schemas/tenant.py` + `services/account_purge_service.py` (`business_address`), `alembic/versions/sb30_tenant_business_address.py`. A SiteSpec (legacy) site is untouched: `bound` stays empty and `widget` is `null` (its credentials are in `spec.chat`).

## Verification
* `tests/site_builder/test_bundle_live_data.py` (26 tests, Postgres): each source; gating by placed part; other tenants never leak; by-host payload validates against the contract schema `public-api-by-host`; fact changed after publish is live without a republish and changes the etag; widget only with `luran-chat`, off when unpublished or the key is off; republish heals a lost key and a switched-off key; draft preview carries the facts and no widget; legacy site untouched; `PUT /tenant` sets the address; purge clears it; the engine brief and a scripted model that obeys the guide (no `luran-whatsapp` and a reply asking for the number when none is linked; placed once linked).
* Bounded neighbours: `test_public_api`, `test_public_review_fixes`, `test_bundle_form_intake`, `test_bundle_publish_gates`, `test_bundle_storage`, `test_engine_*`, `test_chat_runner`, grounding tests, `test_collections`, `test_account_purge_service`: 545 passed. `ruff check app/` and `black --check app/` clean. One alembic head (`sb30_tenant_business_address`); upgrade, downgrade, upgrade round trip clean on a scratch Postgres 15.
* Live capture on a real API and Postgres: `docs/fe-integration-captures/site-bundle-live-data/01..06` (`tests/site_builder/capture_bundle_live_data.py`).
* **Not verified:** the real renderer drawing the link, hours, map and chat from these bodies in a browser (its parts read, not run); a real WhatsApp pairing (the pairing is a row written the way the sidecar writes it); staging after deploy.

## Operate / roll back
Deploy the API (the migration adds a nullable column, nothing to backfill). Then, for the existing staging site: publish again (heals the chat key), link a WhatsApp number in the dashboard, set the company profile's hours and address. **Order with the renderer:** either order is safe. Backend first: the widget loads on every page of a site that places `<luran-chat>` somewhere (a superset of the goal). Renderer first: it keeps loading the widget wherever `widget` is present. Roll back by reverting the PR (the column can stay; `alembic downgrade -1` drops it and the address with it). Without the revert the only visible risk is a number or address shown that the owner did not mean to publish: both come from the owner's own profile and WhatsApp link.

## Follow-ups
* **Owner action:** the dashboard's company profile form needs a `business_address` field (the API accepts and returns it now). Until then only API clients can set it, and the generator's reply ("add your address to your company profile") points at a field the dashboard does not show.
* An owner-approved testimonial store (the only way `luran-reviews` can ever draw). Needs a product decision on consent and moderation.
* Structured hours (`weekly`) would enable "open now"; the profile holds one line today.
* Letting the chat save an address or hours the owner types (an `@@facts` block, grounded on the owner's own words) so they never leave the chat.
* `geo` for the map is not served; the part builds its URL from the address text.
