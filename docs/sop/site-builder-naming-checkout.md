# Site Builder: name and address from the business name, form delivery address, plain checkout messages (stream Q6, 2026-12-25)

**What shipped.** Three small customer-visible fixes in the chat-first builder. (1) A new site's **title and web address** come from the **business name**, not the first prompt. (2) The enquiry/order form part gets a **Delivery address** field. (3) Every **checkout refusal** a buyer can see is plain words that say what to do. PRs: backend [luranai-api#328](https://github.com/innocent98/luranai-api/pull/328) (`fix/site-naming-checkout` into `develop`), renderer [luran-sites#32](https://github.com/innocent98/luran-sites/pull/32) (`fix/site-checkout-form-delivery` into `main`). No dashboard change: the publish dialog already shows the live address (`PublishDialog.tsx`, `live-url`) and the address editor, and the API shape did not change. Not merged by this stream.

## Why

* Before: `POST /projects` named the site with the first 60 characters of the prompt, so "A modern website for my hair salon in Lagos..." became the title, the slug (`a-modern-website-for-my-hair-salon-in-lagos`) **and the business name the engine is briefed with** (`engine/brief.py` reads `site.name`). Three things were wrong at once: an ugly address, a wrong title, and a model told that the business is called by the request text.
* The form part had no way to ask where to deliver; an order-style enquiry had to put the address in a free "message".
* The renderer showed the API's wording for several refusals, and some were technical or useless ("That currency does not match the shop's prices.", "We could not start the payment. Please try again." even when Paystack had refused the order and trying again could never work).

## How (and what was decided)

| Topic | Decision | Why / alternative rejected |
|---|---|---|
| Source of the name | `app/site_builder/naming.py`: the tenant's **display name** (what the owner typed as the company name at registration, `Tenant.display_name`), tidied (one line, control and zero-width characters removed, cut at a word at most 120 characters). Used when it holds a letter or digit; otherwise the first message is the fallback, as before (cut at a word, at most 60 characters), then "My website" | Asking the model to extract a name would cost credits and could invent one. The tenant name is a fact the owner gave us. Rejected: a new "business name" field on the project (a second place to keep in step) |
| Slug | `slugs.slugify` folds accents (NFKD) and drops emoji and symbols; a name longer than 40 characters is cut **at a word** when that keeps at least half ("the-very-long-name-of-the-famous-mama", not "...-mam"), a single long word is cut at 40. `allocate_slug` tries the business name, then the first message (`fallback_name`), then a random `site-xxxxxx`. Reserved or brand-word results get `-site`. A taken slug is numbered (`glow-salon`, `glow-salon-2`...), retired addresses stay held for other tenants | The numbering and reserved/brand policy already existed; only the source and the cut changed |
| Second site of one business | Same name, numbered address (`glow-salon-spa-2`) | Rejected: renaming the title to be unique (owners with two sites can rename one) |
| ~~Permanent after publish~~ **SUPERSEDED 2026-12-25 (Q12): editable at any time, old address redirects; see `site-builder-address-rename.md`.** Was: | Already true and now documented and tested: `PATCH /sites/{id}` with another `slug` after the first publish is **409 `slug_locked`** (an unpublish does not unlock it). Before the first publish the owner may change it (`PATCH slug`, `GET slug-check`). The title may be renamed any time. Nothing derives the address again: a later change of the tenant's display name leaves existing sites alone (tested) | Published addresses live in links, search and QR codes. Rejected: a rename with redirects (needs the renderer to keep an alias table) |
| Form delivery address | New token `address` in `<luran-form fields="...">`: a **textarea field labelled "Delivery address"**, optional like all fields, at most **500 characters** (box and API agree: the collection field carries `maxLength: 500`). Browser autofill hint `street-address`. Takes no argument (`address:x` is dropped like any plain token with one). Backend: `bundle/forms.py` (`KNOWN`, `ADDRESS_MAX`), `bundle/html_rules.py` (`_FORM_FIELDS`: the safety scan refused any other token), design guide table for the model, renderer `src/parts/logic.ts` + `form.ts` | Free text, so no new field type or migration: it is a `textarea`. The CSV formula guard (#318) already covers every text cell, a delivery address included (tested) |
| Checkout messages | One table, `orders.CHECKOUT_MESSAGES`, per code; the renderer words its own copy again (`CHECKOUT_COPY` in luran-sites `src/api/checkout.ts`) because it never passes API text through except an item name. **Codes and statuses did not change.** `payment_provider_error` gains `details.reason`: `refused` (Paystack understood and said no: a total under its minimum, a currency the shop's account does not take; retrying cannot help) or `unreachable` (try again) | There is no separate "amount below minimum" code: Paystack's minimum differs by currency and is not published by the API, so a refused total is `payment_provider_error` / `refused`, whose sentence names the likely causes. Rejected: a hard-coded minimum (it would be wrong for some currency) |
| Vendored renderer contract | `scripts/sync_site_contract.py` re-run from luran-sites at `fix/site-checkout-form-delivery` (`app/site_builder/contract/SOURCE.json`). The old copy still held the removed "Built with Luran" footer in three corpus sites (law-firm, portfolio-developer, restaurant); those are gone. `tests/site_builder/bundle_corpus/valid/store-fashion.json` carries the new form | The vendored copy had not been refreshed since Q5 |

## Checkout: every code and the message the buyer reads

Status and code are the contract; the message is what the API sends (the renderer shows its own, near-identical copy, listed in luran-sites `docs/sop/site-checkout-part.md`).

| Code | Status | API message |
|---|---|---|
| `empty_cart` | 422 | Your cart is empty. Add an item first. |
| `too_many_items` | 422 | Your cart has more than 40 different items. Remove some, and order the rest separately. |
| `invalid_quantity` | 422 | Each item needs a quantity from 1 to 50. Change the quantity in your cart and try again. |
| `unknown_offering` | 422 | One of the items in your cart is no longer for sale. Remove it, or refresh the page, and try again. |
| `offering_unavailable` | 422 | `<item name>` is not available right now. (built per item; the renderer adds "Remove it from your cart, or try again later.") |
| `not_purchasable` | 422 | `<item name>` cannot be paid for online (it has no fixed price). Please contact the shop to order it. |
| `mixed_currency` | 422 | The prices in your cart are not in the shop's currency, or are in two currencies. Empty the cart, add your items again and try once more. |
| `currency_not_supported` | 422 | This shop cannot take payments in its currency online yet. Please contact the shop to order another way. |
| `order_too_large` | 422 | This order is too large to pay for online. Please order a smaller amount or contact the shop. |
| `payments_not_configured` | 409 | This shop has not connected a payment account yet, so it cannot take payments online. Please contact the shop to order. |
| `payments_test_mode` | 409 | This shop is not taking real payments yet. Please contact the shop to order. |
| `payments_unavailable` | 503 | This shop's payment account is not working right now, so it cannot take payments. Please contact the shop to order. |
| `payment_provider_error` | 502 | `details.reason` = `refused`: The payment service did not accept this order. The total may be very small, or the shop's account may not take this currency. Please contact the shop. |
| `payment_provider_error` | 502 | `details.reason` = `unreachable`: We could not reach the payment service. You have not been charged. Please try again in a minute. |
| `checkout_busy` | 429 | You already have unpaid orders open. Finish paying for one, or try again in about ten minutes. |
| `checkout_in_progress` | 409 | Your payment is still being set up. One moment. |
| `idempotency_key_reused` | 422 | Your cart changed. Please try paying again. |
| `rate_limited` | 429 | Too many attempts. Wait a minute, then try again. |
| `delivery_required` | 422 | Choose delivery or pickup for your order, then pay. |
| `unknown_delivery` | 422 | That delivery choice is no longer offered. Choose another one, then pay. |
| `invalid_discount_code` | 422 | That code is not valid or has ended. |
| `order_too_small` | 422 | This total is too small to pay for online. Remove the discount code or add another item. |
## What's involved

* Backend: `app/site_builder/naming.py` (new), `chat/service.py` (`create_project`), `service.py` (`create(..., slug_fallback)`), `slugs.py` (`slugify` cut, `allocate_slug(fallback_name)`), `bundle/forms.py`, `bundle/html_rules.py`, `engine/prompts/design_guide.md`, `orders.py` (`CHECKOUT_MESSAGES`, `payment_provider_error` details), `api/v1/endpoints/site_checkout.py` (rate-limit wording), vendored `contract/` and `tests/site_builder/bundle_corpus/` (`sync_site_contract.py`). No migration, no new setting.
* Renderer: `src/parts/logic.ts`, `form.ts`, `checkout.ts`, `pay.ts`, `src/api/checkout.ts` and `checkout-handlers.ts`, `scripts/bundle-sites/store.ts`, regenerated `fixtures/bundles/valid/store-fashion.json`, rebuilt `public/parts/`.
* Docs: this SOP, `docs/fe-integration-guide-site-naming-checkout.md` with captures in `docs/fe-integration-captures/site-naming-checkout/` (written by `tests/site_builder/capture_site_naming_checkout.py`), master checklist.

## Verification

* Backend (run locally, bounded): `ruff check app/`, `black --check app/`; `test_naming.py`, `test_slugs.py`, `test_chat_api.py` (+4 naming tests), `test_sites_api.py`, `test_bundle_form_intake.py` (+2 delivery-address tests incl. the CSV guard and the 500 limit), `test_bundle_scan_review.py`, `test_bundle_scan.py`, `test_bundle_storage.py`, `test_bundle_contract_parity.py`, `test_contract_vendoring.py`, `test_design_quality.py`, `test_site_checkout.py` (+5 message tests), `test_checkout_part.py`. CI runs the full suite.
* Renderer: lint, type-check, `checkout.test.ts`, `logic.test.ts`, `pay.test.ts`, `schema.test.ts`, and the browser tests `parts.browser.test.ts` and `checkout.browser.test.ts` (Chromium). CI runs the rest and diffs the generated files.
* Real responses from the running app are in the captures (project creation, address lock, 17 checkout refusals, the delivery-address form, inbox, CSV).
* **Not exercised:** a real Paystack refusal (the captures use a MockTransport, so Paystack's own error text and the real minimum amount are unknown); the model's use of `address` in a generated site (no model call); the renderer deployed against the new API (staging deploy is Adebayo's).

## Operate / roll back

No migration, no setting. Revert the backend PR to restore prompt-derived names (existing sites keep what they were given). The renderer and the API are compatible in either order: a renderer without `details.reason` shows the try-again wording; an API older than the renderer simply never sends `reason`. The old renderer will not draw an `address` field (it drops unknown tokens), so deploy the renderer before asking the model for the field (the design guide change ships with the backend).

## Follow-ups

* The CSV export prefixes an apostrophe to any cell starting with `+`, so every international phone number (`+234...`) in an exported inbox shows as `'+234...` (seen in capture 34). Safe, but ugly for the owner. **Fixed** in `site-builder-csv-phone-numbers.md` (a plain phone number and a plain negative number are now exported as typed).
* An owner who wants a different name for a second site must rename it by hand.
* Renaming the address after publish (with redirects) is not offered.
* The real Paystack minimum per currency could become a `order_too_small` check with its own code once known.
