# FE integration guide: the Free tier

Backend branch: `feature/free-tier` (local `adebayo/free-tier-acc212`), PR to `develop`, not merged. SOP: `docs/sop/free_tier.md`. Spec: `docs/superpowers/specs/2026-12-07-free-tier-design.md`.

**Every body below is copied from `docs/fe-integration-captures/free-tier/` (one file per call).** They were captured by `scripts/capture_free_tier.py` on 2026-12-07 against the real API (uvicorn on 127.0.0.1:8597) and a throwaway Postgres, migrated to head (`fr10_free_tier`) and seeded. Nothing was stubbed in the app. The script only set up state in the local database: it activated users, put a trial end date in the past, set a paid tier, seeded counted conversations and set a capability override. **The trial-to-Free move itself was done by the running app, not by the script.**

Placeholders: `<tenant-A-id>` and `<admin-A>@example.com` stand for throwaway local tenant ids and emails, and `Bearer <jwt-placeholder>` stands for the token. Other UUIDs in the captures are throwaway local values. Anything that could not be exercised live is marked **NOT LIVE** where it appears.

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
    "0 flows",
    "0 automation actions",
    "0 automation executions/month",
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
* **Three generated strings read badly on a pricing page:** `"0 flows"`, `"0 automation actions"` and `"0 automation executions/month"`. Either hide feature strings that start with `"0 "` on the Free column, or render them as "not included". (Backend follow-up: generate no `0` lines. See the SOP.)

## 3. `GET /api/v1/tenant/entitlements` on Free

Auth: any tenant user. Same endpoint and shape as before (`docs/fe-integration-guide-entitlements.md`). Free tenant (this is tenant A after the app moved it to Free, see section 4):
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
      "min_tier": "trial",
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
_(from `09-entitlements-free.json`; status 200. `platform_available: false` is the local environment's WhatsApp kill switch, not something Free does.)_

### Field-nesting traps (read these)

| Trap | What the capture shows | What the FE does |
|---|---|---|
| **`min_tier: "free"` is new** | `whatsapp` and `offerings` now report `"min_tier": "free"` on **every** tier. Trial shows the same in `03-entitlements-trial-running.json`; it used to be `"trial"`. | Never render "Available on Free" or "Upgrade to Free". If `min_tier` is `"free"` and `enabled` is `false`, the feature is off **for this account** (an admin switch-off, or a lapsed account). Show "Contact support", as you would for `min_tier: null`. |
| **`ai_actions.min_tier` is `"trial"` on Free** | `"ai_actions": {"enabled": false, "min_tier": "trial", "limit": 0, "used": 0}`. Trial is the lowest tier that includes actions, but **Trial cannot be bought.** | Do not say "Upgrade to Trial". Treat `min_tier: "trial"` as **Lite**, the lowest plan you can buy (Lite also has 2 actions). The 402 `upgrade_tier` already skips Trial (section 5). **Backend did not change this; it is a known gap, see the SOP.** |
| `subscription_status` on Free is `"active"` | Free reuses the `active` status. `tier` is what tells Free apart from a paid plan. | Decide "Free" from `tier === "free"`, never from the status. Do not show "Active subscription" or billing UI for Free. |
| `limit: 0` vs absent | `ai_actions.limit` is `0` on Free (present, not null). `null` still means unlimited. | `limit === 0` means "none included". Lock it; do not show a meter. |

## 4. Trial end → Free (state machine)

```
trialing (trial_ends_at in the future)
   │ trial_ends_at passes
   ▼
trialing, trial_ends_at in the past   ← "ended but not yet moved": reads as LAPSED (see 4.1)
   │ first of: any staff request through the subscription check (e.g. GET /knowledge/writer/usage,
   │           POST /tickets, POST /knowledge/upload, POST /users, POST /whatsapp/connections),
   │           a widget/WhatsApp/websocket conversation, or the daily sweep (09:05)
   ▼
free / active                        ← permanent; leaves only by checkout (upgrade)

legacy stored trial_expired ──(same triggers)──► free / active    (self-heal)
canceled / past_due          ── unchanged: still 402 subscription_inactive / renew flow
```

### 4.1 Before the move: an ended trial that nothing has touched yet

The database state of tenant A after its `trial_ends_at` was put one day in the past:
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

**`GET /tenant/entitlements` does NOT run the move.** In this window it still says `trial` / `trialing`, and **every feature is `enabled: false`**, because the resolver treats a trial past its date as lapsed. That includes `whatsapp` and `offerings`, which Free has:
```json
{
  "tier": "trial",
  "subscription_status": "trialing",
  "features": {
    "sales_close": { "enabled": false, "min_tier": "professional" },
    "crm_notifications": { "enabled": false, "min_tier": "professional" },
    "screen_recording": { "enabled": false, "min_tier": "professional" },
    "ratings_export": { "enabled": false, "min_tier": "professional" },
    "lookup_chains": { "enabled": false, "min_tier": "professional" },
    "webhooks": { "enabled": false, "min_tier": "professional" },
    "analytics": { "enabled": false, "min_tier": "lite" },
    "ai_actions": { "enabled": false, "min_tier": "trial", "limit": 2, "used": 0 },
    "whatsapp": { "enabled": false, "min_tier": "free", "limit": 1, "used": 0, "platform_available": false },
    "voice": { "enabled": false, "min_tier": null },
    "offerings": { "enabled": false, "min_tier": "free", "limit": 25, "used": 0 }
  }
}
```
_(from `05-entitlements-trial-ended-before-any-staff-request.json`; status 200. Objects collapsed onto one line each; values are verbatim.)_

`GET /subscription/my-subscription` does not run the move either:
```json
{
  "tenant_id": "<tenant-A-id>",
  "tenant_name": "demo_bakery_a_a0790a",
  "subscription_tier": "trial",
  "subscription_status": "trialing",
  "billing_cycle": null,
  "trial_ends_at": "2026-12-06T21:06:46.644179Z",
  "subscription_starts_at": null,
  "subscription_ends_at": null,
  "next_billing_date": null,
  "can_upgrade": true,
  "can_cancel": false,
  "is_trial": true,
  "days_until_expiry": -2,
  "billing_currency": "USD",
  "billing_provider": null,
  "billing_currency_locked": false,
  "checkout_available": false,
  "current_plan_price": null,
  "enterprise_offer": null
}
```
_(from `06-my-subscription-trial-ended-before-any-staff-request.json`; status 200. The trial ended about 24 hours earlier, and `days_until_expiry` reads `-2`.)_

**Endpoints without the subscription check do not run the move.** On these, the ended trial is treated as lapsed. Example: creating an offering with a legacy stored `trial_expired` status:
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
_(from `23-offerings-create-not-yet-moved-403.json`; status 403. After the move, the same request returns 201: `26-offerings-create-free-201.json`.)_

**FE instruction for this window:** if `tier === "trial"` and either `subscription_status === "trial_expired"` or (`is_trial` and `days_until_expiry < 0`), **do not show a lockout or an upgrade wall**. The tenant is about to land on Free. Make one request that runs the move: `GET /api/v1/knowledge/writer/usage` (tenant admin) is a cheap read that does it. Then **re-fetch entitlements and my-subscription** and render the Free state. The bootstrap that runs after login is the natural place for this.

### 4.2 The move: the first request through the subscription check

`GET /api/v1/knowledge/writer/usage` on the ended trial now returns **200** (before this change it returned `402 trial_expired`). The tenant is moved inside this request, so `turns_limit` is already Free's 20 (Trial's was 40):
```json
{
  "enabled": false,
  "turns_used": 0,
  "turns_limit": 20,
  "period_start": "2026-12-01T00:00:00",
  "free_source_slots": 2
}
```
_(from `07-staff-endpoint-after-trial-end-200.json`; status 200. `enabled: false` is the local KB-writer kill switch, not Free.)_

Database state right after:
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
_(from `08-db-after-moved-to-free.json`, read from the database)_

### 4.3 After the move

Entitlements: the Free body in section 3 (`09-entitlements-free.json`).

`GET /api/v1/subscription/my-subscription`:
```json
{
  "tenant_id": "<tenant-A-id>",
  "tenant_name": "demo_bakery_a_a0790a",
  "subscription_tier": "free",
  "subscription_status": "active",
  "billing_cycle": null,
  "trial_ends_at": "2026-12-06T21:06:46.644179Z",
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
_(from `10-my-subscription-free.json`; status 200)_

| Field on Free | Value | Note |
|---|---|---|
| `can_upgrade` | `true` | Show the upgrade path. |
| `can_cancel` | `false` | **Hide the Cancel button.** It used to be `true` for this case. |
| `next_billing_date` | `null` | No billing on Free. |
| `current_plan_price` | `null` | The same as Trial. Do not render "₦0 / month" from this field; render "Free". |
| `is_trial` / `days_until_expiry` | `false` / `null` | No countdown on Free. |
| `trial_ends_at` | still set | **Kept as history.** Do not use it to decide anything on Free. Branch on `subscription_tier`. |
| `billing_currency`, `checkout_available` | `"USD"`, `false` here | These follow the buyer's country and the configured providers, not Free. Locally there is no USD provider. Free is **not** currency-locked (`billing_currency_locked: false`). |

For comparison, a paid Lite tenant shows `"can_cancel": true` and `"current_plan_price": 1500` (`28-my-subscription-lite.json`; that tenant was set up in the DB with `billing_cycle` monthly but no `subscription_starts_at`, which is why its `next_billing_date` is `null` too).

`GET /api/v1/subscription/history` records the move:
```json
[
  {
    "id": "a36bc87d-06ad-47d6-a14d-fbfd7d8f4cb2",
    "tenant_id": "<tenant-A-id>",
    "action": "trial_to_free",
    "previous_tier": "trial",
    "new_tier": "free",
    "previous_status": "trialing",
    "new_status": "active",
    "changed_by_type": "system",
    "changed_by_name": "Trial expiry",
    "reason": "Trial ended; moved to the Free plan",
    "created_at": "2026-12-07T21:06:46.697603Z"
  }
]
```
_(from `11-subscription-history-free.json`; status 200; `id` is a throwaway local UUID)_

Rows written by the migration backfill (tenants that were already `trial_expired` on deploy) carry `"changed_by_name": "Free tier launch"` and the reason `"Free tier launch backfill: trial had ended; moved to the Free plan"`. **NOT LIVE**: this comes from the migration code and its scratch-DB round trip (Task 4 report). It is not an HTTP capture.

### 4.4 Legacy stored `trial_expired` self-heals

Tenant B had the old stored status `trial_expired`. Before (`22-entitlements-stored-trial-expired-before.json`): `"tier": "trial"`, `"subscription_status": "trial_expired"`, every feature `enabled: false`. A staff request then returns **200**. It used to return `402 subscription_inactive`:
```json
{
  "enabled": false,
  "turns_used": 0,
  "turns_limit": 20,
  "period_start": "2026-12-01T00:00:00",
  "free_source_slots": 2
}
```
_(from `24-staff-endpoint-stored-trial-expired-200.json`; status 200)_

After: `"tier": "free"`, `"subscription_status": "active"`, the same features as section 3 (`25-entitlements-stored-trial-expired-after.json`).

### 4.5 What the FE loses: the `trial_expired` 402

These responses are **no longer produced** for an ended trial. Remove the code that waits for them, or keep it only as dead-safe handling:
* `402 {"detail": {"error": "trial_expired", "message": "Your 30-day trial has expired. Please upgrade to continue using Luran.", ...}}`. **NOT LIVE now, because it can no longer happen.** The shape comes from the pre-change `app/api/deps.py` (base commit `48dfe387`) and the live capture in `docs/fe-integration-guide-whatsapp-connect-subscription-gate.md`.
* `402 subscription_inactive` with `"status": "trial_expired"`: a stored `trial_expired` now self-heals (4.4).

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
_(from `20-chat-message-free-at-cap-402.json`; status 402. `POST /api/v1/chat/sessions` returns the identical body: `21-chat-create-session-free-at-cap-402.json`.)_

The two new fields are **additive**. Every other key and the `message` text are unchanged:

| Tenant | `subscription_tier` | `upgrade_tier` | Capture |
|---|---|---|---|
| Free | `"free"` | `"lite"` | `20`, `21` |
| Lite (admin-held cap of 2) | `"lite"` | `"professional"` | `29-chat-message-lite-at-cap-402.json` |
| Enterprise (admin-set cap of 1) | `"enterprise"` | **`null`** (key present) | `33-chat-message-enterprise-at-cap-402.json` |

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
_(from `33-chat-message-enterprise-at-cap-402.json`; status 402)_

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
_(from `12-sales-config-free-enable-booking-403.json`; status 403)_

`PATCH /api/v1/sales/config` `{"slack_webhook_url": "https://hooks.slack.com/services/T000/B000/placeholder"}`:
```json
{
  "code": "feature_not_in_plan",
  "feature": "crm_notifications",
  "min_tier": "professional",
  "message": "Your plan does not include Slack and CRM notifications. Upgrade to Professional to use it."
}
```
_(from `13-sales-config-free-enable-slack-403.json`; status 403)_

Ungated fields still save on Free (`{"notification_email": "sales@example.com"}` returns 200 with the full config: `14-sales-config-free-ungated-save-200.json`).

When `min_tier` is the floor (`"free"`), the copy has no upgrade wording: `"Your account does not include the offerings catalog."` (section 4.1, capture `23`).

### 6.2 Cancel on Free: 400

`POST /api/v1/subscription/cancel` `{"reason": "testing", "immediate": true}`:
```json
{
  "detail": "You are on the Free plan. There is no paid subscription to cancel."
}
```
_(from `15-cancel-free-400.json`; status 400. `{"immediate": false}` gives the same body: `16-cancel-free-end-of-period-400.json`.)_

### 6.3 Downgrade

| Who | Request | Status | Body | Capture |
|---|---|---|---|---|
| Free tenant | `{"tier": "lite"}` | **402** | `{"detail": "You are on the Free plan, the lowest plan. Upgrade to change plans."}` | `17-downgrade-from-free-402.json` |
| Running Trial tenant | `{"tier": "lite"}` | **402** (was surfacing as **500**) | `{"detail": "Cannot downgrade from trial. Please upgrade first."}` | `27-downgrade-from-trial-402.json` |
| Paid Lite, active | `{"tier": "free"}` | **400** | `{"detail": "Free and Trial are not downgrade targets. Choose a paid plan, or cancel your subscription."}` | `29-downgrade-lite-to-free-400.json` |
| Paid Lite, active | `{"tier": "trial"}` | **400** | `{"detail": "Free and Trial are not downgrade targets. Choose a paid plan, or cancel your subscription."}` | `30-downgrade-lite-to-trial-400.json` |
| Paid Lite, `past_due` | `{"tier": "free"}` | **402** (was surfacing as **500**) | `{"detail": "Subscription past_due. Cannot downgrade inactive subscriptions."}` | `32-downgrade-past-due-lite-402.json` |

The "was 500" rows: before Task 3b, a catch-all in the endpoint turned its own 402 and 404 guards into `500 "Failed to downgrade subscription: 402: ..."` (Task 3b report). The "was" status comes from that report and the old code; it is not a capture.

**Do not offer "Downgrade to Free" in the plan picker.** There is no self-service path from a paid plan to Free in v1. A paid tenant who wants out cancels, which lands on `canceled`, not Free. That is a spec follow-up.

### 6.4 Checkout from Free

`POST /api/v1/subscription/upgrade/initialize` with `{"tier": "free", "billing_cycle": "monthly", "checkout_country": "US"}`:
```json
{
  "detail": "Invalid tier. Choose 'lite', 'professional', or 'growth'. For Enterprise, contact sales."
}
```
_(from `18-checkout-initialize-tier-free-400.json`; status 400. Rejected before any provider is chosen.)_

Free → Lite with a US buyer, `{"tier": "lite", "billing_cycle": "monthly", "checkout_country": "US"}`:
```json
{
  "detail": {
    "code": "checkout_unavailable",
    "message": "Card checkout in this currency is not available yet. Please contact us."
  }
}
```
_(from `19-checkout-initialize-free-to-lite-usd-503.json`; status 503)_

This capture proves one thing: a Free tenant is **not** currency-locked, so the buyer's country chose USD. The 503 is only there because no USD provider is configured locally. **It is not the success path.**

**NOT LIVE: the successful Free → Lite checkout (NGN on Paystack, USD on Flutterwave).** Calling it would reach the real payment provider, so it was not exercised. Expected shape: Free goes through the same code path as Trial → paid. `has_active_paid_subscription` is false for Free, so there is no currency lock. `_upgrade_credit` returns 0 for Free, so the full price is charged. Verification does not cancel any provider subscription. The response is the `200 {authorization_url, access_code, reference, amount, currency, provider}` documented with real captures in `docs/fe-integration-guide-billing.md` §5.1, and the verify step is in §5.2. Backed by `tests/billing/test_free_tier_billing.py`: Free → Lite USD at full price with no credit, Free → Lite NGN allowed, and Free → Lite verify settling with no provider cancel.

## 7. UX consequences the FE must surface (do these)

1. **Trial-end screen.** Replace "Your trial has expired. Upgrade to continue" with **"Your trial has ended. You're on the Free plan now."** Follow it with what changed and an upgrade CTA. Show it once, on the first load where `tier === "free"` and `trial_ends_at` is set (a tenant that came from a trial), then keep a dismissible banner. What changed (read the numbers from the plans endpoint, never hard-code them):
   * Conversations go from 100 to 50 a month.
   * The Sales Agent, AI actions and flows stop.
   * Meeting booking, quotes, Slack/CRM, screen recording and the ratings breakdown are off.
   * The website widget and WhatsApp **keep answering**.
   * The knowledge base and data stay.
2. **Never lock a Free tenant out.** Free is a working plan. Remove any "account locked" redirect keyed on the old 402 `trial_expired`, or on `tier === "trial" && expired`. Run the move first (4.1).
3. **403 vs 402 routing stays separate.**
   * `403 feature_not_in_plan` (flat body, `code` at the top level): an **inline** lock on that control, with "Available on {min_tier}". Map `"trial"` to Lite. For `"free"` or `null`, say "Contact support".
   * `402 conversation_limit_reached` (body under `detail`): the **cap/upgrade** flow in the dashboard. Use `upgrade_tier` for the CTA. When it is `null`, say "contact us".
4. **Never tell a website visitor to upgrade.** The widget, `luran-chat` and WhatsApp see the same 402. A visitor is not the business owner. In the widget, show a neutral "This chat isn't available right now; please try again later or contact the business another way", or use the ticket/contact path. Do **not** show `upgrade_tier`, prices or "upgrade" copy there. The backend left `message` tier-free for exactly this reason. `upgrade_tier` is for the dashboard only.
5. **Owner-side cap notice on Free.** In the dashboard, when usage reaches 50 of 50, say: "New conversations are paused until the 1st (UTC). Open conversations continue. Upgrade to Lite for 1,000 a month." Read both numbers from the plans endpoint. The usage meter on Free should show the 50 limit from entitlements or capabilities.
6. **Billing page on Free.** No Cancel button (`can_cancel: false`). No next billing date. No "₦0/month" price line; render "Free". No "Downgrade" option. Show only the upgrade options above Free.
7. **Pricing page.** Show the Free column first, with no checkout button (section 2) and the `0 …` feature lines hidden.

## 8. Verification table

| Behaviour | Status |
|---|---|
| Public plans list Free first with generated feature strings (NGN and USD) | **verified live** (`01`, `02`) |
| Entitlements on Free: `min_tier "free"` on whatsapp/offerings, gated features at their real `min_tier`, `ai_actions` limit 0 | **verified live** (`09`, `25`) |
| Ended trial before the move: entitlements and my-subscription unchanged, everything reads lapsed | **verified live** (`05`, `06`) |
| Staff request after trial end returns 200 (no 402), tenant moved to free/active, caps synced, history row written | **verified live** (`07`, `08`, `11`) |
| Stored `trial_expired` self-heals to Free on a staff request | **verified live** (`22`, `24`, `25`) |
| Offerings create on a not-yet-moved account returns 403 with floor copy; 201 after the move | **verified live** (`23`, `26`) |
| my-subscription on Free: `can_upgrade` true, `can_cancel` false, price/next billing null | **verified live** (`10`) |
| Gated sales config saves return 403 on Free; ungated save 200 | **verified live** (`12`, `13`, `14`) |
| Cancel on Free returns 400 | **verified live** (`15`, `16`) |
| Downgrade: Free 402, Trial 402, paid→free/trial 400, past_due 402 | **verified live** (`17`, `27`, `29`, `30`, `32`) |
| 402 at 50 on Free with `subscription_tier`/`upgrade_tier` (`/chat/message` and `/chat/sessions`) | **verified live** (`20`, `21`) |
| `upgrade_tier` professional for Lite; present-but-null for Enterprise | **verified live** (`29`, `33`) |
| Checkout rejects tier `free`; Free is not currency-locked (country picks USD) | **verified live** (`18`, `19`) |
| Successful Free → Lite checkout and verify (Paystack / Flutterwave) | **NOT LIVE** (would reach a real provider). Tests only: `tests/billing/test_free_tier_billing.py` |
| Widget/WhatsApp/websocket conversation moves an ended trial to Free | **NOT LIVE**: needs a real LLM reply, a sidecar or a websocket client. Tests only: `tests/services/test_trial_to_free.py` |
| Daily 09:05 sweep moves ended trials | **NOT LIVE** (worker timer). Tests only: `tests/services/test_trial_to_free.py` |
| Migration backfill of existing `trial_expired` tenants (history `"Free tier launch"`) | **NOT LIVE over HTTP**: scratch-DB round trip in the Task 4 report and `tests/migrations/test_fr10_free_tier.py` |
| A Free tenant gets a KB-grounded answer with automation off; the 51st conversation over HTTP 402s; WhatsApp shares the 50 | **NOT LIVE** here (needs an LLM). Tests with the model stubbed: `tests/api/test_free_tier_behaviour.py` |
| `upgrade_tier` from Trial is `lite` | tests only (`tests/conversation_counting/test_counting_service.py`) |
| Old `trial_expired` 402 body | historical shape only (old code and the WhatsApp connect-gate guide); no longer produced |
