# FE integration guide: the Free tier

Backend branch: `feature/free-tier` (local `adebayo/free-tier-acc212`), PR to `develop`, not merged. SOP: `docs/sop/free_tier.md`. Spec: `docs/superpowers/specs/2026-12-07-free-tier-design.md`.

**Every body below is copied from `docs/fe-integration-captures/free-tier/` (one file per call).** They were captured by `scripts/capture_free_tier.py` on 2026-12-07 (re-captured after the Task 6b fixes) against the real API (uvicorn on 127.0.0.1:8597) and a throwaway Postgres, migrated to head (`fr10_free_tier`) and seeded. Nothing was stubbed in the app. The script only set up state in the local database: it activated users, put a trial end date in the past, set a paid tier, seeded counted conversations and set a capability override. **The trial-to-Free move itself was done by the running app, not by the script.**

Placeholders: `<tenant-A-id>` (and B to H) and `<admin-A>@example.com` stand for throwaway local tenant ids and emails, and `Bearer <jwt-placeholder>` stands for the token. Other UUIDs in the captures are throwaway local values. Anything that could not be exercised live is marked **NOT LIVE** where it appears.

## 1. What Free is, in the FE's terms

* **Free is a permanent plan that costs ₦0 / $0 and never expires.** It is the lowest tier, below Trial. A Free business still gets the web widget answering visitors from a small knowledge base (2 sources, 10 MB), WhatsApp (1 number), offerings (10 items), and the features that were never gated: tickets, human handoff, lead capture and ratings collection. Answer quality is the same as on every other plan (450 response tokens, the same as Trial).
* **Its cap is 50 conversations a month, web and WhatsApp combined.** At the cap, new conversations get the same `402 conversation_limit_reached` as every other tier, with two new fields (section 5).
* **Free does not include** the Sales Agent and AI actions, flows, meeting booking and quotes, Slack and CRM notifications, screen recording, the ratings breakdown and export, analytics, URL sources, lookup chains or webhooks.
* **Nobody signs up onto Free.** New tenants still start on the 30-day Trial. **When a trial ends, the tenant drops to Free instead of being locked out.** This replaces the old "trial expired, upgrade to continue" lockout. The old `402 trial_expired` body is no longer produced (section 4).
* A tenant can only leave Free by **upgrading** (checkout). Free has nothing to cancel, and nothing to downgrade to.

## 2. Public pricing: `GET /api/v1/subscription/plans` (no auth)

Free is the **first** row (`sort_order` -1). Its `features` strings are generated from the plan values, the same way as for every other plan. Full Free row, NGN (`?currency` omitted):
```json
{
  "tier": "free",
  "display_name": "Free",
  "description": "Free forever: core AI support on your website and WhatsApp.",
  "monthly_price_kobo": 0,
  "annual_price_kobo": 0,
  "monthly_price_naira": 0.0,
  "annual_price_naira": 0.0,
  "annual_savings_naira": 0.0,
  "annual_discount_percentage": 0.0,
  "currency": "NGN",
  "monthly_price": 0,
  "annual_price": 0,
  "monthly_price_display": "₦0",
  "annual_price_display": "₦0",
  "annual_savings": 0,
  "checkout_available": true,
  "capabilities": {
    "can_access_analytics": false,
    "max_knowledge_sources": 2,
    "can_use_url_sources": false,
    "max_knowledge_mb": 10,
    "max_conversations_per_month": 50,
    "max_team_members": 1,
    "max_response_tokens": 450,
    "max_automation_actions": 0,
    "max_automation_executions_per_month": 0,
    "can_use_ai_chat_automation": false,
    "can_use_lookup_chains": false,
    "can_use_sales_close": false,
    "can_use_crm_notifications": false,
    "can_use_screen_recording": false,
    "can_export_ratings": false,
    "can_use_whatsapp": true,
    "max_whatsapp_numbers": 1,
    "max_offerings": 10,
    "max_offering_images": 4,
    "max_flows": 0,
    "max_nodes_per_flow": 0,
    "can_use_webhooks": false,
    "max_webhooks_per_flow": 0,
    "max_audit_pages_per_crawl": 10,
    "max_audits_per_month": 1,
    "max_kb_writer_turns_per_month": 20
  },
  "features": [
    "2 knowledge sources",
    "10MB storage",
    "50 conversations/month",
    "1 team member",
    "WhatsApp (beta): 1 number",
    "Offerings: up to 10 items",
    "AI support widget",
    "Community support"
  ],
  "is_popular": false
}
```
_(from `01-public-plans-ngn.json`; status 200. The order of rows in the response is `free`, `trial`, `lite`, `professional`, `growth`.)_

With `?currency=USD` the Free row is the same except `"currency": "USD"`, `"monthly_price_display": "$0"`, `"annual_price_display": "$0"` and `"checkout_available": false` _(from `02-public-plans-usd.json`)_.

Pricing-page instructions:
* **Render a Free column, lowest and first, from this row.** Do not hard-code its numbers.
* **`checkout_available` is about the currency, not the plan.** It means "a payment provider is configured for this currency": the Free row reads `true` in NGN and `false` in USD, the same values as Lite in the same response. **Never show a Buy or Checkout button on the Free column.** Its call to action is "Start free" (signup, which starts the Trial) or nothing.
* **No `"0 …"` lines.** A plan whose allowance is 0 simply has no line for it (Free has no flows, automation actions or automation executions, so those three lines are absent). Render `features` as given; there is nothing to filter. If the pricing table needs a "not included" row, derive it from `capabilities` (e.g. `max_flows === 0`), not from the strings.

## 3. `GET /api/v1/tenant/entitlements` on Free

Auth: any tenant user. Same endpoint and shape as before (`docs/fe-integration-guide-entitlements.md`). Free tenant (this is tenant A: this very call was its first request after the trial ended, and it moved the tenant to Free, see section 4):
```json
{
  "tier": "free",
  "subscription_status": "active",
  "features": {
    "sales_close": {
      "enabled": false,
      "min_tier": "professional"
    },
    "crm_notifications": {
      "enabled": false,
      "min_tier": "professional"
    },
    "screen_recording": {
      "enabled": false,
      "min_tier": "professional"
    },
    "ratings_export": {
      "enabled": false,
      "min_tier": "professional"
    },
    "lookup_chains": {
      "enabled": false,
      "min_tier": "professional"
    },
    "webhooks": {
      "enabled": false,
      "min_tier": "professional"
    },
    "analytics": {
      "enabled": false,
      "min_tier": "lite"
    },
    "ai_actions": {
      "enabled": false,
      "min_tier": "lite",
      "limit": 0,
      "used": 0
    },
    "whatsapp": {
      "enabled": true,
      "min_tier": "free",
      "limit": 1,
      "used": 0,
      "platform_available": false
    },
    "voice": {
      "enabled": false,
      "min_tier": null
    },
    "offerings": {
      "enabled": true,
      "min_tier": "free",
      "limit": 10,
      "used": 0
    }
  }
}
```
_(from `05-entitlements-first-call-after-trial-end-free.json`; status 200. `platform_available: false` is the local environment's WhatsApp kill switch, not something Free does.)_

### Field-nesting traps (read these)

| Trap | What the capture shows | What the FE does |
|---|---|---|
| **`min_tier: "free"` is new** | `whatsapp` and `offerings` now report `"min_tier": "free"` on **every** tier. Trial shows the same in `03-entitlements-trial-running.json`; it used to be `"trial"`. | Never render "Available on Free" or "Upgrade to Free". If `min_tier` is `"free"` and `enabled` is `false`, the feature is off **for this account** (an admin switch-off, or a lapsed account). Show "Contact support", as you would for `min_tier: null`. |
| **`min_tier` is never `"trial"`** | `"ai_actions": {"enabled": false, "min_tier": "lite", "limit": 0, "used": 0}`. Trial includes actions but **cannot be bought**, so the backend reports the lowest plan you can buy that has them. It is a resolver rule, so it holds on every tier (captured here for Free only; paid tiers are covered by `tests/entitlements/test_endpoint.py`). | Render `min_tier` as given: "Available on Lite". `min_tier` is only ever `"free"` (the floor, see the row above), a purchasable tier, or `null`. |
| `subscription_status` on Free is `"active"` | Free reuses the `active` status. `tier` is what tells Free apart from a paid plan. | Decide "Free" from `tier === "free"`, never from the status. Do not show "Active subscription" or billing UI for Free. |
| `limit: 0` vs absent | `ai_actions.limit` is `0` on Free (present, not null). `null` still means unlimited. | `limit === 0` means "none included". Lock it; do not show a meter. |

## 4. Trial end → Free (state machine)

```
trialing (trial_ends_at in the future)
   │ trial_ends_at passes
   ▼
trialing, trial_ends_at in the past   ← nothing has touched the tenant yet (DB state only)
   │ first of: GET /tenant/entitlements, GET /subscription/my-subscription,
   │           any staff request through the subscription check (e.g. GET /knowledge/writer/usage),
   │           a widget/WhatsApp/websocket conversation, or the daily sweep (09:05)
   ▼
free / active                        ← permanent; leaves only by checkout (upgrade)

legacy stored trial_expired ──(same triggers)──► free / active    (self-heal)
canceled / past_due          ── unchanged: still 402 subscription_inactive / renew flow
```

**The dashboard's first calls settle the trial themselves.** Entitlements and my-subscription both run the trial→Free move before they read, so a dashboard **loaded after** the trial ends sees the Free state from its first call, with no need to call another endpoint first. A dashboard **already open** when the trial ends can still hit the lapsed-trial window on an endpoint that does not settle: handle that as in 4.7.

### 4.1 Before: an ended trial that nothing has touched yet

The database state of tenant A after its `trial_ends_at` was put one day in the past (no request has run since):
```json
{
  "subscription_tier": "trial",
  "subscription_status": "trialing",
  "trial_ends_at_is_set": true,
  "subscription_ends_at": null,
  "max_conversations_per_month": 100,
  "can_use_ai_chat_automation": true,
  "can_use_sales_close": true,
  "can_use_whatsapp": true,
  "max_kb_writer_turns_per_month": 40,
  "subscription_history_actions": []
}
```
_(from `04-db-before-trial-ended-still-trialing.json`, read from the database, not an HTTP response)_

### 4.2 The move: entitlements as the first call

Tenant A's first request after that is `GET /api/v1/tenant/entitlements`. It returns the **Free** body shown in section 3 (`"tier": "free"`, `"subscription_status": "active"`, WhatsApp and offerings on) _(from `05-entitlements-first-call-after-trial-end-free.json`; status 200)_. Database state right after that one read:
```json
{
  "subscription_tier": "free",
  "subscription_status": "active",
  "trial_ends_at_is_set": true,
  "subscription_ends_at": null,
  "max_conversations_per_month": 50,
  "can_use_ai_chat_automation": false,
  "can_use_sales_close": false,
  "can_use_whatsapp": true,
  "max_kb_writer_turns_per_month": 20,
  "subscription_history_actions": [
    "trial_to_free"
  ]
}
```
_(from `06-db-after-moved-to-free.json`, read from the database)_

### 4.3 The move: my-subscription as the first call

Tenant F, the same setup (trial ended, status still `trialing`, nothing touched it). Its first request is `GET /api/v1/subscription/my-subscription`:
```json
{
  "tenant_id": "<tenant-F-id>",
  "tenant_name": "demo_bakery_f_e1eca4",
  "subscription_tier": "free",
  "subscription_status": "active",
  "billing_cycle": null,
  "trial_ends_at": "2026-12-06T21:20:32.166943Z",
  "subscription_starts_at": null,
  "subscription_ends_at": null,
  "next_billing_date": null,
  "can_upgrade": true,
  "can_cancel": false,
  "is_trial": false,
  "days_until_expiry": null,
  "billing_currency": "USD",
  "billing_provider": null,
  "billing_currency_locked": false,
  "checkout_available": false,
  "current_plan_price": null,
  "enterprise_offer": null
}
```
_(from `19-my-subscription-first-call-after-trial-end-free.json`; status 200. No `is_trial: true`, no negative `days_until_expiry`. The database shows the same move as tenant A: `20-db-after-my-subscription-moved-to-free.json`.)_

### 4.4 The move: a staff request as the first call (unchanged path)

Tenant H, the same setup. Its first request is `GET /api/v1/knowledge/writer/usage`, which goes through the subscription check. It returns **200** (before the Free tier it returned `402 trial_expired`). The tenant is moved inside this request, so `turns_limit` is already Free's 20 (Trial's was 40):
```json
{
  "enabled": false,
  "turns_used": 0,
  "turns_limit": 20,
  "period_start": "2026-12-01T00:00:00",
  "free_source_slots": 2
}
```
_(from `25-staff-endpoint-first-call-after-trial-end-200.json`; status 200. `enabled: false` is the local KB-writer kill switch, not Free.)_

### 4.5 After the move

`GET /api/v1/subscription/my-subscription` (tenant A, already on Free):
```json
{
  "tenant_id": "<tenant-A-id>",
  "tenant_name": "demo_bakery_a_8b3ad6",
  "subscription_tier": "free",
  "subscription_status": "active",
  "billing_cycle": null,
  "trial_ends_at": "2026-12-06T21:20:30.954932Z",
  "subscription_starts_at": null,
  "subscription_ends_at": null,
  "next_billing_date": null,
  "can_upgrade": true,
  "can_cancel": false,
  "is_trial": false,
  "days_until_expiry": null,
  "billing_currency": "USD",
  "billing_provider": null,
  "billing_currency_locked": false,
  "checkout_available": false,
  "current_plan_price": null,
  "enterprise_offer": null
}
```
_(from `07-my-subscription-free.json`; status 200)_

| Field on Free | Value | Note |
|---|---|---|
| `can_upgrade` | `true` | Show the upgrade path. |
| `can_cancel` | `false` | **Hide the Cancel button.** It used to be `true` for this case. |
| `next_billing_date` | `null` | No billing on Free. |
| `current_plan_price` | `null` | The same as Trial. Do not render "₦0 / month" from this field; render "Free". |
| `is_trial` / `days_until_expiry` | `false` / `null` | No countdown on Free. |
| `trial_ends_at` | still set | **Kept as history.** Do not use it to decide anything on Free. Branch on `subscription_tier`. |
| `billing_currency`, `checkout_available` | `"USD"`, `false` here | These follow the buyer's country and the configured providers, not Free. Locally there is no USD provider. Free is **not** currency-locked (`billing_currency_locked: false`). |

For comparison, a paid Lite tenant shows `"can_cancel": true` and `"current_plan_price": 1500` (`27-my-subscription-lite.json`; that tenant was set up in the DB with `billing_cycle` monthly but no `subscription_starts_at`, which is why its `next_billing_date` is `null` too).

`GET /api/v1/subscription/history` records the move:
```json
[
  {
    "id": "19f71d6e-57ea-475c-ab5c-3bde30de0245",
    "tenant_id": "<tenant-A-id>",
    "action": "trial_to_free",
    "previous_tier": "trial",
    "new_tier": "free",
    "previous_status": "trialing",
    "new_status": "active",
    "changed_by_type": "system",
    "changed_by_name": "Trial expiry",
    "reason": "Trial ended; moved to the Free plan",
    "created_at": "2026-12-07T21:20:30.965167Z"
  }
]
```
_(from `08-subscription-history-free.json`; status 200; `id` is a throwaway local UUID)_

Rows written by the migration backfill (tenants that were already `trial_expired` on deploy) carry `"changed_by_name": "Free tier launch"` and the reason `"Free tier launch backfill: trial had ended; moved to the Free plan"`. **NOT LIVE**: this comes from the migration code and its scratch-DB round trip (Task 4 report). It is not an HTTP capture.

### 4.6 Legacy stored `trial_expired` self-heals

Tenant G had the old stored status `trial_expired`. Its first request, `GET /subscription/my-subscription`, already returns `"subscription_tier": "free"`, `"subscription_status": "active"`, `"is_trial": false`, `"days_until_expiry": null` _(from `24-my-subscription-first-call-stored-trial-expired-free.json`; status 200)_. Entitlements does the same (tenant B, `22-entitlements-stored-trial-expired-free.json`: the section 3 body).

### 4.7 The one remaining window: endpoints that do not settle

**Endpoints without the subscription check do not run the move.** If one of them is the very first request after the trial ended, it treats the trial as lapsed. Tenant B (stored `trial_expired`) creating an offering before any other request:
`POST /api/v1/offerings`
```json
{
  "kind": "product",
  "name": "Sourdough loaf",
  "price_mode": "fixed",
  "price": 3500,
  "availability": "in_stock"
}
```
```json
{
  "code": "feature_not_in_plan",
  "feature": "offerings",
  "min_tier": "free",
  "message": "Your account does not include the offerings catalog."
}
```
_(from `21-offerings-create-not-yet-moved-403.json`; status 403. After the entitlements read moved it, the same request returns 201: `23-offerings-create-free-201.json`.)_

**The window is not only the first request.** A trial can end while a dashboard session is already open (the page was loaded before `trial_ends_at`, and the owner keeps working past it). The startup entitlements read ran while the trial was still running, so nothing has settled the tenant yet. The next call to an endpoint that does not settle, such as `POST /api/v1/offerings`, returns the 403 above with `"min_tier": "free"`, even though the account is about to be on Free with offerings included.

_(Capture `21` is a stored `trial_expired` account, tenant B. A `trialing` account whose `trial_ends_at` passed mid-session is read as lapsed by the same gate, but that exact case was **not captured separately**.)_

**FE instruction:**
1. Load entitlements (or my-subscription) at startup, before rendering controls that create things. Both settle an already-ended trial.
2. On **any** `403 feature_not_in_plan` whose `min_tier` is `"free"`, re-fetch `GET /api/v1/tenant/entitlements` **once**. That read settles the trial (4.2). Re-render from the fresh body. If the feature now reads `"enabled": true`, retry the original request **once**.
3. Only if the feature still reads `"enabled": false` after that re-fetch, show the "Contact support" lock (section 3, first trap row). Do not loop: one re-fetch and one retry per failed request.
4. If the fresh body shows `"tier": "free"` for a tenant that was on Trial when the page loaded, show the trial-end screen (section 7, item 1) now; do not wait for the next page load.

This recovery sequence is the captured order for tenant B: the 403 (`21`), then the entitlements read that moved it to Free (`22`), then the same create returning 201 (`23`).

### 4.8 What the FE loses: the `trial_expired` 402

These responses are **no longer produced** for an ended trial. Remove the code that waits for them, or keep it only as dead-safe handling:
* `402 {"detail": {"error": "trial_expired", "message": "Your 30-day trial has expired. Please upgrade to continue using Luran.", ...}}`. **NOT LIVE now, because it can no longer happen.** The shape comes from the pre-change `app/api/deps.py` (base commit `48dfe387`) and the live capture in `docs/fe-integration-guide-whatsapp-connect-subscription-gate.md`.
* `402 subscription_inactive` with `"status": "trial_expired"`: a stored `trial_expired` now self-heals (4.6).

These are **still produced**: `402 subscription_inactive` for `canceled` and `past_due`, and `402 subscription_expired` for an `active` subscription whose `subscription_ends_at` has passed. Keep the renew/billing flow for those.

## 5. The conversation cap on Free (402)

Tenant A, 50 conversations already counted this month, a **new** visitor's first message:
`POST /api/v1/chat/message`
```json
{
  "message": "Hello, are you open today?",
  "tenant_id": "<tenant-A-id>",
  "user_identifier": "visitor-new-at-cap"
}
```
```json
{
  "detail": {
    "error": "conversation_limit_reached",
    "message": "Monthly conversation limit of 50 reached.",
    "definition": "A conversation is one continuous exchange between a customer and your AI or team, from their first message until they have been quiet for 6 hours. It is not counted per message: one conversation can hold any number of messages, images and replies. If the same customer comes back within 6 hours it is still the same conversation; after 6 hours it is a new one. A conversation handed to a human agent stays one conversation until it is resolved. Conversations are counted per calendar month (UTC) and the count resets on the 1st. WhatsApp follows the same rule per chat.",
    "current_count": 50,
    "limit": 50,
    "resets_at": "2027-01-01T00:00:00",
    "subscription_tier": "free",
    "upgrade_tier": "lite"
  }
}
```
_(from `17-chat-message-free-at-cap-402.json`; status 402. `POST /api/v1/chat/sessions` returns the identical body: `18-chat-create-session-free-at-cap-402.json`.)_

The two new fields are **additive**. Every other key and the `message` text are unchanged:

| Tenant | `subscription_tier` | `upgrade_tier` | Capture |
|---|---|---|---|
| Free | `"free"` | `"lite"` | `17`, `18` |
| Lite (admin-held cap of 2) | `"lite"` | `"professional"` | `30-chat-message-lite-at-cap-402.json` |
| Enterprise (admin-set cap of 1) | `"enterprise"` | **`null`** (key present) | `32-chat-message-enterprise-at-cap-402.json` |

Enterprise body, to show the present-but-null field:
```json
{
  "detail": {
    "error": "conversation_limit_reached",
    "message": "Monthly conversation limit of 1 reached.",
    "definition": "A conversation is one continuous exchange between a customer and your AI or team, from their first message until they have been quiet for 6 hours. It is not counted per message: one conversation can hold any number of messages, images and replies. If the same customer comes back within 6 hours it is still the same conversation; after 6 hours it is a new one. A conversation handed to a human agent stays one conversation until it is resolved. Conversations are counted per calendar month (UTC) and the count resets on the 1st. WhatsApp follows the same rule per chat.",
    "current_count": 1,
    "limit": 1,
    "resets_at": "2027-01-01T00:00:00",
    "subscription_tier": "enterprise",
    "upgrade_tier": null
  }
}
```
_(from `32-chat-message-enterprise-at-cap-402.json`; status 402)_

Rules:
* **`upgrade_tier` is never `"trial"`** (Trial cannot be bought). From Trial it is `"lite"`. That is backend logic (`upgrade_tier_for`), proven by tests; no trial-at-cap capture was taken.
* **`upgrade_tier: null` means there is no plan above.** Show "contact us", not an upgrade button. Check it with `== null`: the key is present.
* `subscription_tier` is the **stored** tier. During the short window after a promotional grant ends and before the nightly revert, it can name the granted tier. Do not use it as the tenant's plan of record; entitlements is that.
* Older clients that ignore unknown keys keep working.

## 6. Errors a Free tenant can hit

### 6.1 Gated feature: HTTP 403, flat body (not 402)

`PATCH /api/v1/sales/config` `{"meeting_booking_enabled": true}`:
```json
{
  "code": "feature_not_in_plan",
  "feature": "sales_close",
  "min_tier": "professional",
  "message": "Your plan does not include meeting booking and quotes. Upgrade to Professional to use it."
}
```
_(from `09-sales-config-free-enable-booking-403.json`; status 403)_

`PATCH /api/v1/sales/config` `{"slack_webhook_url": "https://hooks.slack.com/services/T000/B000/placeholder"}`:
```json
{
  "code": "feature_not_in_plan",
  "feature": "crm_notifications",
  "min_tier": "professional",
  "message": "Your plan does not include Slack and CRM notifications. Upgrade to Professional to use it."
}
```
_(from `10-sales-config-free-enable-slack-403.json`; status 403)_

Ungated fields still save on Free (`{"notification_email": "sales@example.com"}` returns 200 with the full config: `11-sales-config-free-ungated-save-200.json`).

When `min_tier` is the floor (`"free"`), the copy has no upgrade wording: `"Your account does not include the offerings catalog."` (section 4.7, capture `21`).

### 6.2 Cancel on Free: 400

`POST /api/v1/subscription/cancel` `{"reason": "testing", "immediate": true}`:
```json
{
  "detail": "You are on the Free plan. There is no paid subscription to cancel."
}
```
_(from `12-cancel-free-400.json`; status 400. `{"immediate": false}` gives the same body: `13-cancel-free-end-of-period-400.json`.)_

### 6.3 Downgrade

| Who | Request | Status | Body | Capture |
|---|---|---|---|---|
| Free tenant | `{"tier": "lite"}` | **402** | `{"detail": "You are on the Free plan, the lowest plan. Upgrade to change plans."}` | `14-downgrade-from-free-402.json` |
| Running Trial tenant | `{"tier": "lite"}` | **402** (was surfacing as **500**) | `{"detail": "Cannot downgrade from trial. Please upgrade first."}` | `26-downgrade-from-trial-402.json` |
| Paid Lite, active | `{"tier": "free"}` | **400** | `{"detail": "Free and Trial are not downgrade targets. Choose a paid plan, or cancel your subscription."}` | `28-downgrade-lite-to-free-400.json` |
| Paid Lite, active | `{"tier": "trial"}` | **400** | `{"detail": "Free and Trial are not downgrade targets. Choose a paid plan, or cancel your subscription."}` | `29-downgrade-lite-to-trial-400.json` |
| Paid Lite, `past_due` | `{"tier": "free"}` | **402** (was surfacing as **500**) | `{"detail": "Subscription past_due. Cannot downgrade inactive subscriptions."}` | `31-downgrade-past-due-lite-402.json` |

The "was 500" rows: before Task 3b, a catch-all in the endpoint turned its own 402 and 404 guards into `500 "Failed to downgrade subscription: 402: ..."` (Task 3b report). The "was" status comes from that report and the old code; it is not a capture.

**Do not offer "Downgrade to Free" in the plan picker.** There is no self-service path from a paid plan to Free in v1. A paid tenant who wants out cancels, which lands on `canceled`, not Free. That is a spec follow-up.

### 6.4 Checkout from Free

`POST /api/v1/subscription/upgrade/initialize` with `{"tier": "free", "billing_cycle": "monthly", "checkout_country": "US"}`:
```json
{
  "detail": "Invalid tier. Choose 'lite', 'professional', or 'growth'. For Enterprise, contact sales."
}
```
_(from `15-checkout-initialize-tier-free-400.json`; status 400. Rejected before any provider is chosen.)_

Free → Lite with a US buyer, `{"tier": "lite", "billing_cycle": "monthly", "checkout_country": "US"}`:
```json
{
  "detail": {
    "code": "checkout_unavailable",
    "message": "Card checkout in this currency is not available yet. Please contact us."
  }
}
```
_(from `16-checkout-initialize-free-to-lite-usd-503.json`; status 503)_

This capture proves one thing: a Free tenant is **not** currency-locked, so the buyer's country chose USD. The 503 is only there because no USD provider is configured locally. **It is not the success path.**

**NOT LIVE: the successful Free → Lite checkout (NGN on Paystack, USD on Flutterwave).** Calling it would reach the real payment provider, so it was not exercised. Expected shape: Free goes through the same code path as Trial → paid. `has_active_paid_subscription` is false for Free, so there is no currency lock. `_upgrade_credit` returns 0 for Free, so the full price is charged. Verification does not cancel any provider subscription. The response is the `200 {authorization_url, access_code, reference, amount, currency, provider}` documented with real captures in `docs/fe-integration-guide-billing.md` §5.1, and the verify step is in §5.2. Backed by `tests/billing/test_free_tier_billing.py`: Free → Lite USD at full price with no credit, Free → Lite NGN allowed, and Free → Lite verify settling with no provider cancel.

## 7. UX consequences the FE must surface (do these)

1. **Trial-end screen.** Replace "Your trial has expired. Upgrade to continue" with **"Your trial has ended. You're on the Free plan now."** Follow it with what changed and an upgrade CTA. Show it once, on the first load where `tier === "free"` and `trial_ends_at` is set (a tenant that came from a trial), then keep a dismissible banner. What changed (read the numbers from the plans endpoint, never hard-code them):
   * Conversations go from 100 to 50 a month.
   * The Sales Agent, AI actions and flows stop.
   * Meeting booking, quotes, Slack/CRM, screen recording and the ratings breakdown are off.
   * The website widget and WhatsApp **keep answering**.
   * The knowledge base and data stay.
2. **Never lock a Free tenant out.** Free is a working plan. Remove any "account locked" redirect keyed on the old 402 `trial_expired`, or on `tier === "trial" && expired`. Entitlements and my-subscription already return the Free state for an ended trial (4.2, 4.3), so a fresh page load has nothing to wait for. The one exception is a trial that ends **while the dashboard is open**: a `403` with `"min_tier": "free"` means "re-fetch entitlements once, then retry" (4.7), not "locked".
3. **403 vs 402 routing stays separate.**
   * `403 feature_not_in_plan` (flat body, `code` at the top level): an **inline** lock on that control, with "Available on {min_tier}". `min_tier` is always a tier the user can buy, except `"free"` or `null`: for those, say "Contact support".
   * `402 conversation_limit_reached` (body under `detail`): the **cap/upgrade** flow in the dashboard. Use `upgrade_tier` for the CTA. When it is `null`, say "contact us".
4. **Never tell a website visitor to upgrade.** The widget, `luran-chat` and WhatsApp see the same 402. A visitor is not the business owner. In the widget, show a neutral "This chat isn't available right now; please try again later or contact the business another way", or use the ticket/contact path. Do **not** show `upgrade_tier`, prices or "upgrade" copy there. The backend left `message` tier-free for exactly this reason. `upgrade_tier` is for the dashboard only.
5. **The cap can bite the moment the trial ends.** Conversations are counted per calendar month (UTC), and the count is **not** reset when the tenant moves from Trial (100 a month) to Free (50 a month). A trial that ends mid-month with 51 to 100 conversations already counted is at or over Free's 50 at once. Every **new** website or WhatsApp conversation then gets the `402 conversation_limit_reached` (section 5, capture `17`) until the 1st (UTC). Open conversations continue. What the FE does:
   * On the trial-end / "You're on the Free plan now" screen (item 1), show **"You've used X of 50 conversations this month on Free."** When X is at or above 50, add the item 6 paused-until-the-1st notice and the Lite upgrade CTA on that same screen, so the owner is not surprised by visitors being turned away.
   * Read the limit (50) from the plans endpoint (section 2) or the capabilities the dashboard already loads, never hard-coded. _(The capabilities read, `GET /api/v1/tenant/capabilities`, was **not captured** in this guide; its `max_conversations_per_month` field name comes from the schema. The stored value after the move is 50: `06`, a database read.)_ **Not captured in this guide:** an endpoint that returns this month's **used** count to a Free tenant. Entitlements (`05`) has no conversation field, and analytics is locked on Free (`"analytics": {"enabled": false, "min_tier": "lite"}` in `05`). Use the count source the dashboard's usage meter already reads; if it has none on Free, show the 50 limit without X and raise it with the backend (SOP follow-up).
   * A `402` here goes to the **cap/upgrade** flow in the dashboard (item 3) and to the neutral visitor message in the widget and WhatsApp (item 4). It is not a trial lock and not a 403.
   * In that 402, `current_count` can be **above** `limit` for such a tenant. Do not assume they are equal. _(Capture `17` shows `"current_count": 50, "limit": 50`; a tenant moved to Free with more than 50 already counted was **not captured**.)_
6. **Owner-side cap notice on Free.** In the dashboard, when usage reaches 50 of 50 (or is above it, see item 5), say: "New conversations are paused until the 1st (UTC). Open conversations continue. Upgrade to Lite for 1,000 a month." Read both numbers from the plans endpoint. The usage meter on Free should show the 50 limit from capabilities (entitlements has no conversation field: capture `05`).
7. **Billing page on Free.** No Cancel button (`can_cancel: false`). No next billing date. No "₦0/month" price line; render "Free". No "Downgrade" option. Show only the upgrade options above Free.
8. **Pricing page.** Show the Free column first, with no checkout button (section 2). Its `features` list has no `0 …` lines; render it as given.

## 8. Verification table

| Behaviour | Status |
|---|---|
| Public plans list Free first with generated feature strings, no `0 …` lines (NGN and USD) | **verified live** (`01`, `02`) |
| Entitlements on Free: `min_tier "free"` on whatsapp/offerings, gated features at their real `min_tier`, `ai_actions` limit 0 with `min_tier "lite"` (never `"trial"`) | **verified live** (`05`, `22`) |
| Entitlements as the FIRST call after a trial ended settles it: free/active, caps synced, history row | **verified live** (`04`, `05`, `06`, `08`) |
| my-subscription as the FIRST call after a trial ended settles it: free/active, `is_trial` false, `days_until_expiry` null | **verified live** (`19`, `20`) |
| Staff request as the FIRST call after trial end returns 200 (no 402) and moves the tenant | **verified live** (`25`) |
| Stored `trial_expired` self-heals to Free on entitlements and on my-subscription | **verified live** (`22`, `24`) |
| Offerings create as the very first request on an unsettled account returns 403 with floor copy; 201 after the move | **verified live** (`21`, `23`) |
| Recovery: 403 `min_tier "free"` → re-fetch entitlements (moves to Free) → retry returns 201 | **verified live** as a sequence for a stored `trial_expired` account (`21`, `22`, `23`). A trial that ends mid-session (`trialing` past its end) was **not captured separately**. |
| Trial ending mid-month with more than 50 counted is at Free's cap at once (count not reset at the move) | **NOT LIVE**: from the counting rule (per calendar month, no reset at the move). The 402 shape is capture `17`; a `current_count` above `limit` was not captured. |
| my-subscription on Free: `can_upgrade` true, `can_cancel` false, price/next billing null | **verified live** (`07`, `19`, `24`) |
| Gated sales config saves return 403 on Free; ungated save 200 | **verified live** (`09`, `10`, `11`) |
| Cancel on Free returns 400 | **verified live** (`12`, `13`) |
| Downgrade: Free 402, Trial 402, paid→free/trial 400, past_due 402 | **verified live** (`14`, `26`, `28`, `29`, `31`) |
| 402 at 50 on Free with `subscription_tier`/`upgrade_tier` (`/chat/message` and `/chat/sessions`) | **verified live** (`17`, `18`) |
| `upgrade_tier` professional for Lite; present-but-null for Enterprise | **verified live** (`30`, `32`) |
| Checkout rejects tier `free`; Free is not currency-locked (country picks USD) | **verified live** (`15`, `16`) |
| `min_tier` never names Trial on paid tiers (e.g. Lite `ai_actions` → `"lite"`) | tests only (`tests/entitlements/test_endpoint.py`, `tests/entitlements/test_free_plan.py`) |
| Successful Free → Lite checkout and verify (Paystack / Flutterwave) | **NOT LIVE** (would reach a real provider). Tests only: `tests/billing/test_free_tier_billing.py` |
| Widget/WhatsApp/websocket conversation moves an ended trial to Free | **NOT LIVE**: needs a real LLM reply, a sidecar or a websocket client. Tests only: `tests/services/test_trial_to_free.py` |
| Daily 09:05 sweep moves ended trials | **NOT LIVE** (worker timer). Tests only: `tests/services/test_trial_to_free.py` |
| Migration backfill of existing `trial_expired` tenants (history `"Free tier launch"`) | **NOT LIVE over HTTP**: scratch-DB round trip in the Task 4 report and `tests/migrations/test_fr10_free_tier.py` |
| A Free tenant gets a KB-grounded answer with automation off; the 51st conversation over HTTP 402s; WhatsApp shares the 50 | **NOT LIVE** here (needs an LLM). Tests with the model stubbed: `tests/api/test_free_tier_behaviour.py` |
| `upgrade_tier` from Trial is `lite` | tests only (`tests/conversation_counting/test_counting_service.py`) |
| Old `trial_expired` 402 body | historical shape only (old code and the WhatsApp connect-gate guide); no longer produced |
