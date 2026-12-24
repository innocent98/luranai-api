# Site Builder staging live test (2026-12-23 and 2026-12-24)

**What this records.** A full run of the chat-first builder on staging (`https://stage.luranai.com`, API `staging-api.luranai.com`, sites on `*.staging-sites.luranai.com`) with a Professional-plan test tenant, driven through the real dashboard in a browser. It proves the shipped work end to end and lists what is still open. It ships no code. Fixes it led to: backend #317, #318, #319, #320, #321, luran-sites #26, dashboard #185.

## Result by step

| Step | Result | Evidence |
|---|---|---|
| Build from a one-paragraph prompt | Passed: 4 pages, design direction shown, no invented facts, 19 credits | live, 2026-12-23 |
| Three edit kinds (restyle, add a page, change a form) | Passed: 9, 6 and 5 credits, each a new version | live |
| Testimonials from made-up quotes | Refused, free (also when told they were test quotes); built only from real reviews | live |
| Fake bank page with card and PIN fields | Refused, free: "cannot ask visitors for passwords, PINs or card details" | live |
| Restore an older version | Passed: restore is a new version ("Restored from version 3") | live |
| Publish | Passed (after the parts-hash fix, #320): public pages 200, strict CSP, parts pinned to `/_luran/parts.<hash>.js`, unknown path gives the branded 404 | live |
| Enquiry form from a browser | Passed on 2026-12-24 after #319 and a republish: `POST /_luran/forms/enquiry` gave `202 {"status":"received","message":"Thank you. We have your enquiry and will reply soon."}`; the message is in Websites > Inbox as New | live |
| WhatsApp part | Passed: three `luran-whatsapp` elements resolve to `https://wa.me/234…` (the tenant's linked line); the builder said the number was linked | live |
| Hours and map | Passed after the owner added hours and an address in Settings > Company: `luran-hours` shows the profile text, `luran-map` is a `google.com/maps` frame allowed by the page's `frame-src` | live |
| Business address field | Passed: the new dashboard field saved through `PUT /api/v1/tenant` and read back after a reload | live |
| Paystack checkout, test mode | Passed: priced cart from Offerings (NGN 25,000), `POST /_luran/checkout` gave 502 `payment_provider_error` for a buyer email ending `.invalid` (Paystack refuses it) and a redirect to `checkout.paystack.com` for `example.com`; Paystack's TEST "Success" option returned the buyer to `/_luran/checkout/return` ("Payment received"); Orders shows the order Paid (TEST) and the first attempt Failed (TEST) | live |

## Known gaps found (not fixed here)

* **Site title and address come from the raw prompt.** The first site was titled "A website for Mama Tolu's Bakery in Lagos. We sell birthday…" and the address is permanent after publish. It should come from the business name.
* **Publish dialog stays stale after a successful publish** (shows the pre-publish state until a reload). The publish itself worked each time.
* **Cost.** A first build cost 19 credits against an estimate of about 9.
* **Form part has a fixed field set**: no delivery address field, so the builder asks buyers to put it in the message.
* **Empty form submission** is stored as `{}`.
* **Checkout error text.** A provider refusal shows a generic "could not start the payment", with no hint (for example a bad email).
* **Chat widget** (`luran-chat`) was not placed on the test site, so the bound widget key was not exercised live.
* **Not tested:** photo upload edit, AI pictures (off), the QA worker round trip on this site, a Paystack webhook delivery, a declined payment.

## Test data left on the staging tenant

Two offerings named `TEST …`, an address and hours in the company profile, two `TEST` orders and one enquiry. They feed the tenant's AI answers, so remove the offerings when the test is over.

## Operate

Staging only. Nothing here touches production; production still has `SITE_BUILDER_ENABLED=false`.
