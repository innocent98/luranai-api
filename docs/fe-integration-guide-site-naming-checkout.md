# FE integration guide: site name and address, form delivery address, checkout messages (Q6)

Every body below is copied from `docs/fe-integration-captures/site-naming-checkout/` (a real run of the app against a scratch Postgres, written by `tests/site_builder/capture_site_naming_checkout.py`). Ids, times and the tenant are throwaway placeholders. What could not be run live is marked **NOT LIVE** inline and in the table at the end.

Bodies from `gaps/` were added on 2026-12-30 by `tests/site_builder/capture_guide_gaps_c_commerce.py` (same stand-ins).

## 1. A new site is named after the business

**What it is, in the FE's terms.** When the owner starts a project from the chat (`POST /api/v1/projects`), the site's **title** and its **web address** (`<slug>.<sites domain>`) are the owner's **business name** (the company name they registered with), not their request. The request text still becomes the first chat message and the chat thread's title. If the account has no usable business name, the opening words of the request are the title, as before.

No request or response shape changed. What changed is the *value* of `name` and `slug` on the site (`GET /api/v1/sites/{id}`, the project list and the project payload).

Request (the tenant's business name here is `Glow Salon & Spa`):

`POST /api/v1/projects` body `{"prompt": "A modern website for my hair salon in Lagos with booking and a gallery"}` -> **202**

```json
{
  "data": {
    "site_id": "1703d71a-7e82-480f-bc8e-dad3f0188673",
    "thread_id": "8cbcb384-0f53-4e55-8473-aede94968e70",
    "job_id": "61cf9095-027c-480c-8b38-bae70f5382da",
    "message_id": "3fb45d8b-49bd-4ad1-b508-e42b3b385f2a"
  }
}
```

The site as created:

`GET /api/v1/sites/{site_id}` -> **200**

```json
{
  "data": {
    "id": "1703d71a-7e82-480f-bc8e-dad3f0188673",
    "name": "Glow Salon & Spa",
    "slug": "glow-salon-spa",
    "status": "draft",
    "blueprint": null,
    "draft_version_id": null,
    "draft_version_no": null,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": null,
    "plan_lapse": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-25T08:05:37.428530+01:00",
    "updated_at": "2026-12-25T08:05:37.428530+01:00"
  }
}
```
A second project for the same business keeps the title and gets a numbered address:

`GET /api/v1/sites/{second_site_id}` -> **200**

```json
{
  "data": {
    "id": "932ad838-e773-4625-9f8a-8f0079d084fd",
    "name": "Glow Salon & Spa",
    "slug": "glow-salon-spa-2",
    "status": "draft",
    "blueprint": null,
    "draft_version_id": null,
    "draft_version_no": null,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": null,
    "plan_lapse": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-25T08:05:37.428530+01:00",
    "updated_at": "2026-12-25T08:05:37.428530+01:00"
  }
}
```
**Field-nesting note.** The title and address are on the site itself (`name`, `slug`), not on the 202 body of `POST /projects`, which only carries ids. Read `GET /sites/{site_id}` (or the project payload) after creating.

**UX instructions.**

* Show the generated address to the owner **before they publish** (the publish dialog already does, with the address editor). They can change it until the first publish.
* Do not assume the title equals the request text: a project list must show `name`, not the first message.
* Two sites of one business share a title. Show the address (or a creation date) beside it so they can be told apart.

## 2. The address is permanent once published

Before the first publish the owner may change the address:

`PATCH /api/v1/sites/{site_id}` -> **200**

```json
{
  "data": {
    "id": "1703d71a-7e82-480f-bc8e-dad3f0188673",
    "name": "Glow Salon & Spa",
    "slug": "glow-salon-lagos",
    "status": "draft",
    "blueprint": null,
    "draft_version_id": null,
    "draft_version_no": null,
    "published_version_id": null,
    "published_version_no": null,
    "has_unpublished_changes": false,
    "public_url": null,
    "published_at": null,
    "plan_lapse": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-25T08:05:37.428530+01:00",
    "updated_at": "2026-12-25T08:05:37.428530+01:00"
  }
}
```
A taken address is refused with suggestions (the response has no `data` wrapper):

`PATCH /api/v1/sites/{site_id}` -> **409**

```json
{
  "code": "slug_taken",
  "message": "That address is not available.",
  "suggestions": [
    "glow-salon-spa-2-2",
    "glow-salon-spa-2-3",
    "glow-salon-spa-2-4"
  ]
}
```
**SUPERSEDED 2026-12-25: the address can now change at any time and `slug_locked` no longer exists; see `fe-integration-guide-site-address-rename.md`.** The text below is what the API answered before that change:

After the first publish the address could not change, **even after an unpublish**:

`PATCH /api/v1/sites/{site_id}` -> **409**

```json
{
  "code": "slug_locked",
  "message": "The address of a site that has been published cannot change."
}
```
The **title** may still be renamed at any time (`PATCH` with `name` only), and the address is unchanged:

`PATCH /api/v1/sites/{site_id}` -> **200**

```json
{
  "data": {
    "id": "38b9ad1e-b728-4050-b252-eee569f244a0",
    "name": "Glow Salon",
    "slug": "glow-salon-spa",
    "status": "published",
    "public_url": "https://glow-salon-spa.sites.test",
    "published_at": "2026-12-25T08:05:38.466016+01:00"
  }
}
```
(Trimmed to the fields that matter; the capture file has the whole body.)

**UX instructions (superseded, see the address-rename guide: the field is always editable).** A failed `slug_check` or `slug_taken` is a normal, recoverable answer: offer the `suggestions`.

## 3. The form part: a delivery address

A generated site can draw `<luran-form name="order" fields="name,phone,address,message" ...>`. The visitor sees a **Delivery address** box (3 rows, at most 500 characters). On the owner's side nothing new is needed: publishing creates the collection with the field, the inbox shows it, the CSV export has a column for it.

The collection provisioned at publish (the field list is what the form page and the inbox use):

`GET /api/v1/sites/{site_id}/collections/order` -> **200**

```json
{
  "data": {
    "id": "c7057ea7-7261-4dcf-bb0e-cead9779d0d5",
    "site_id": "b589ef0c-f9e2-49e9-af51-12c71b7404b0",
    "key": "order",
    "kind": "form",
    "title": "Order",
    "submit_label": "Place order",
    "success_message": "Thanks, we will deliver.",
    "fields": [
      {
        "name": "name",
        "type": "text",
        "label": "Name",
        "required": false,
        "maxLength": 200
      },
      {
        "name": "phone",
        "type": "phone",
        "label": "Phone",
        "required": false,
        "maxLength": 30
      },
      {
        "name": "address",
        "type": "textarea",
        "label": "Delivery address",
        "required": false,
        "maxLength": 500
      },
      {
        "name": "message",
        "type": "textarea",
        "label": "Message",
        "required": false,
        "maxLength": 2000
      }
    ],
    "status": "active",
    "retention_days": 365,
    "entry_counts": {},
    "created_at": "2026-12-25T07:05:39.139672+00:00",
    "updated_at": "2026-12-25T07:05:39.139672+00:00"
  }
}
```
A visitor's submission (renderer-facing public API):

`POST /api/v1/public/sites/{site_id}/collections/order/entries` -> **202**

```json
{
  "status": "received",
  "message": "Thanks, we will deliver."
}
```
Over the 500 characters:

`POST /api/v1/public/sites/{site_id}/collections/order/entries` -> **422**

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Please check the highlighted fields.",
    "details": {
      "fields": {
        "address": "too_long"
      }
    }
  }
}
```
The owner's inbox (newest first; the formula-looking address is stored exactly as typed):

`GET /api/v1/sites/{site_id}/entries` -> **200**

```json
{
  "data": [
    {
      "id": "b6ff201a-d94b-4bd2-94d0-cf555195c7de",
      "collection_key": "order",
      "collection_title": "Order",
      "status": "new",
      "source": "form",
      "page": null,
      "note": null,
      "is_test": false,
      "fields": {
        "name": "Bola",
        "phone": "+2348012345679",
        "address": "=HYPERLINK(\"http://x\")"
      },
      "created_at": "2026-12-25T07:05:39.684029+00:00",
      "status_changed_at": null,
      "expires_at": "2027-12-25T07:05:39.682923+00:00"
    },
    {
      "id": "8c47d341-4816-4507-bc42-0e28dbad4cc9",
      "collection_key": "order",
      "collection_title": "Order",
      "status": "new",
      "source": "form",
      "page": null,
      "note": null,
      "is_test": false,
      "fields": {
        "name": "Ada Example",
        "phone": "+2348012345678",
        "address": "12 Example Street\nIkeja, Lagos"
      },
      "created_at": "2026-12-25T07:05:39.666249+00:00",
      "status_changed_at": null,
      "expires_at": "2027-12-25T07:05:39.663639+00:00"
    }
  ]
}
```
The CSV export. Note the **apostrophe** the export adds before a cell that would run as a spreadsheet formula (`'=HYPERLINK(...)`), and, as a side effect, before every phone number that starts with `+`:

```
id,created_at,status,source,page,note,name,phone,address,message
8c47d341-4816-4507-bc42-0e28dbad4cc9,2026-12-25T07:05:39.666249+00:00,new,form,,,Ada Example,'+2348012345678,"12 Example Street
Ikeja, Lagos",
b6ff201a-d94b-4bd2-94d0-cf555195c7de,2026-12-25T07:05:39.684029+00:00,new,form,,,Bola,'+2348012345679,"'=HYPERLINK(""http://x"")",
```

Entry ids and times in the CSV are generated; the address '=HYPERLINK(...)' is exported with a leading apostrophe.

**Field-nesting trap.** The field's name is `address` in `fields` of the entry and in the collection's field list; the **checkout** buyer's address (`buyer.address`, optional) is a different thing on a different endpoint.

**UX instructions.** Render the inbox value of an `address` field as multi-line text (it keeps line breaks), never as HTML. The CSV apostrophe is intended: tell owners it protects their spreadsheet, and do not strip it in the UI.

## 4. Checkout refusals: plain words, same codes

These are the answers of `POST /api/v1/public/sites/{host}/checkout` (renderer-facing; the renderer shows its own near-identical copy, so a dashboard FE normally does not draw them, but a preview or an order-history screen may). Codes and statuses are unchanged. Every message says what happened and what to do. Envelope: `{"error": {"code", "message", "details"?}}` (not the tenant API's flat `{code, message}`).

**Empty cart.**

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **422**

```json
{
  "error": {
    "code": "empty_cart",
    "message": "Your cart is empty. Add an item first."
  }
}
```
**Bad quantity.**

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **422**

```json
{
  "error": {
    "code": "invalid_quantity",
    "message": "Each item needs a quantity from 1 to 50. Change the quantity in your cart and try again."
  }
}
```
**Item no longer sold.**

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **422**

```json
{
  "error": {
    "code": "unknown_offering",
    "message": "One of the items in your cart is no longer for sale. Remove it, or refresh the page, and try again."
  }
}
```
**Item not available (the name is the offering's).**

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **422**

```json
{
  "error": {
    "code": "offering_unavailable",
    "message": "Silk bonnet is not available right now."
  }
}
```
**Item with no fixed price.**

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **422**

```json
{
  "error": {
    "code": "not_purchasable",
    "message": "Custom wig cannot be paid for online (it has no fixed price). Please contact the shop to order it."
  }
}
```
**Currency does not match.**

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **422**

```json
{
  "error": {
    "code": "mixed_currency",
    "message": "The prices in your cart are not in the shop's currency, or are in two currencies. Empty the cart, add your items again and try once more."
  }
}
```
**More than 40 lines.**

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **422**

```json
{
  "error": {
    "code": "too_many_items",
    "message": "Your cart has more than 40 different items. Remove some, and order the rest separately."
  }
}
```
**Paystack refused the order** (a total under its minimum, a currency the shop's account does not take): trying again cannot help. NEW: `details.reason`.

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **502**

```json
{
  "error": {
    "code": "payment_provider_error",
    "message": "The payment service did not accept this order. The total may be very small, or the shop's account may not take this currency. Please contact the shop.",
    "details": {
      "reason": "refused"
    }
  }
}
```
**Paystack could not be reached**: trying again can help.

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **502**

```json
{
  "error": {
    "code": "payment_provider_error",
    "message": "We could not reach the payment service. You have not been charged. Please try again in a minute.",
    "details": {
      "reason": "unreachable"
    }
  }
}
```
**The shop's payment key is rejected by Paystack**, **test keys in production**, **no payment account**:

`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **503**

```json
{
  "error": {
    "code": "payments_unavailable",
    "message": "This shop's payment account is not working right now, so it cannot take payments. Please contact the shop to order."
  }
}
```
`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **409**

```json
{
  "error": {
    "code": "payments_test_mode",
    "message": "This shop is not taking real payments yet. Please contact the shop to order."
  }
}
```
`POST /api/v1/public/sites/glow-salon.sites.test/checkout` -> **409**

```json
{
  "error": {
    "code": "payments_not_configured",
    "message": "This shop has not connected a payment account yet, so it cannot take payments online. Please contact the shop to order."
  }
}
```
All codes and their messages (also in `docs/sop/site-builder-naming-checkout.md`; the file `checkout-messages.json` is the live table dumped from `orders.CHECKOUT_MESSAGES`):

| Code | Status | Message |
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

The four that had not been captured with this wording (`site-naming-checkout/gaps/01` to `04`; Paystack is a mock):

`gaps-01`: **429**, `retry-after: 60`

```json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many attempts. Wait a minute, then try again.",
    "details": {
      "retryAfterSeconds": 60
    }
  }
}
```

`gaps-02`: **429**, `retry-after: 600`

```json
{
  "error": {
    "code": "checkout_busy",
    "message": "You already have unpaid orders open. Finish paying for one, or try again in about ten minutes."
  }
}
```

`gaps-03`: **422**

```json
{
  "error": {
    "code": "idempotency_key_reused",
    "message": "Your cart changed. Please try paying again."
  }
}
```

`gaps-04`: **409**, `retry-after: 2`

```json
{
  "error": {
    "code": "checkout_in_progress",
    "message": "Your payment is still being set up. One moment."
  }
}
```

**UX instructions.**

* `payment_provider_error` with `details.reason == "refused"` is **not retryable**: do not show a "Try again" button; point the buyer to the shop. With `reason == "unreachable"` (or no `details`, from an older API) offer a retry.
* `payments_not_configured`, `payments_test_mode` and `payments_unavailable` mean the shop cannot sell right now: disable the pay button, do not loop.
* `offering_unavailable` and `unknown_offering` mean a cart line must be removed: prompt to edit the cart rather than retry.
* "You have not been charged" is only said where it is true (the request failed before the buyer reached Paystack).

## 5. Verification table

| Behaviour | Verified |
|---|---|
| Project creation names the site after the tenant's business name; numbered address for a second site | **verified live** (captures 01 to 03) |
| Address editable before publish; taken address 409 with suggestions | **verified live** (04, 05) |
| ~~Address locked after publish (409 `slug_locked`)~~ superseded by the address-rename guide; title rename still allowed | **verified live** (06, 07) for the title |
| Fallback to the request text when there is no usable business name | **verified live** for a blank and an emoji-only company name (`gaps/20`, `21`: `{"name": "A bakery in Lagos that sells puff puff.", "slug": "a-bakery-in-lagos-that-sells-puff-puff"}`, then `{"name": "A bakery in Lagos that sells puff puff.", "slug": "a-bakery-in-lagos-that-sells-puff-puff-2"}`); accents and very long names: unit and API tests, not captured |
| `address` field provisioned, accepted, stored, listed in the inbox, 500-character limit | **verified live** (30 to 33) |
| CSV export neutralises a formula-looking address | **verified live** (34) |
| The model actually writes `fields="...address..."` into a generated site | **NOT LIVE**: no model call in this run; the field is in the design guide's part table |
| The renderer draws the box and posts `address` | browser test in luran-sites (`parts.browser.test.ts`), **not against a deployed renderer** |
| Each refusal code and message of checkout | **verified live** (10 to 16, 19 to 21) |
| `payment_provider_error` `refused` / `unreachable` | **NOT LIVE against Paystack**: the shape and the text are the API's own, but Paystack was a `MockTransport` (17, 18); the real refusal text and minimum amount are unknown |
| `rate_limited`, `checkout_busy`, `checkout_in_progress`, `idempotency_key_reused` messages | **verified live** (`gaps/01` to `04`; the busy cap was lowered to 1 and the in-progress state forced by hand) |
