# SOP: Refresh of `luran-knowledge-docs/` (2026-11-09)

## What shipped
Every file in `luran-knowledge-docs/` was audited claim by claim and rewritten from our own data (code, the live plans endpoints, SOPs, FE guides, the dashboard source). Seven topical files were added to the folder, and one held-back file under `docs/hold/`. Branch `docs/refresh-platform-knowledge` -> `develop` (PR number is on the PR; **not merged**, the lead merges after the owner's word). No app code changed.

## How the files are consumed (checked, not assumed)
Nothing in this repo, its scripts, workflows, Docker files or the sibling repos reads the folder at runtime. The only code reference is `tests/conversation_counting/test_definition_copy.py`, which pins the conversation definition in three files (`subscription_plans_and_pricing.txt`, `LURAN_FAQ.md`, `luran_platform_knowledge.txt`) and the FAQ heading "What counts as a conversation?". The folder is therefore **source material for a human to upload** (a business-style knowledge base) to a Luran knowledge base; the upload step and which workspace holds it are not recorded anywhere in the repo. Retrieval works on plain text per file, so each file is small and about one topic.

## Why
The Feb 2026 files predated WhatsApp, Offerings, the Agent App, the Sales Agent quotes, dual-currency billing and the current plan numbers, and several claims were wrong: Growth "50 knowledge sources" (live: 100), Lite "2 flows" (live: 3), Trial "0 flows", a minimum of "10 characters", a widget snippet that is not the one the app generates, a "Greeting style" effect the prompt never uses, and the 'Overview prompt' for Custom Instructions that no dashboard code shows. Owner ruling 2026-11-09: rewrite from real values.

## How (decisions)
| Decision | Why |
|---|---|
| Money is written as `NGN 15,000` and `USD 15`, no currency symbols | Owner asked for ASCII-friendly text. |
| USD and per-member Enterprise pricing live **only** in `docs/hold/usd-knowledge-docs/usd_pricing_and_international_billing.txt`, outside `luran-knowledge-docs/` so the folder is never ingested with it | Dual-currency billing is on staging only; prod serves NGN only until the next promotion. Move that one file into `luran-knowledge-docs/` and upload it with the promotion (see its README). The other files make no USD claim. |
| Enterprise in the plans file says "arranged with our team", with limits as `Custom` (WhatsApp) or `Unlimited` (the other plan-catalog `None` values) | Owner: WhatsApp is never "Unlimited" (internal capacity ceiling). The public pricing page says Offerings items are unlimited for Enterprise. |
| Voice chat and the referral program are not mentioned | Voice is off by default (platform grant `can_use_voice` false, not in the plan catalog). Referral is marketer-only and backend-only, prod untouched. |
| No "beta", "verified", "unofficial", "limited availability", "in review" | Owner copy rules; same list as `BANNED_PUBLIC_PHRASES` in the dashboard. |
| iOS: "coming soon" only | Owner rule. |
| Dropped the `exclude_from_router` flow-menu claim and the "widget restores session after refresh" claim | The first exists only in a flow's `trigger_config` (not shown to be tenant-editable); the second was not found in code. |

## What's involved
| File | Status | Main changes |
|---|---|---|
| `subscription_plans_and_pricing.txt` | rewritten (NGN only) | live numbers; Growth 100 sources; Lite 3 flows; Trial extras (quotes, Slack/CRM, screen recording, ratings export); node limits; offerings and WhatsApp caps; 30-day Trial (not per month) |
| `LURAN_FAQ.md` | rewritten | 29 Q&A; added WhatsApp, Offerings, Agent App, Sales Agent, screen recording, deletion, "Why is the AI not replying" |
| `luran_platform_knowledge.txt` | rewritten | channels, Offerings, who answers first, escalation incl. Missed |
| `ai_support_operations_playbook.txt` | rewritten | real AI Configuration labels; removed Greeting style |
| `cors_configuration_guide.txt` | rewritten | CORS origins are a platform list the tenant cannot edit |
| `dashboard_navigation_user_journey.txt` | rewritten | real sidebar groups, Settings tabs, Widget tabs "Configuration" and "Installation" |
| `file_upload_and_storage_limits.txt` | rewritten | real minimums, URL rules, plan limits |
| `flows_support_team_workflow_guide.txt` | rewritten | ticket statuses incl. Missed, role rules, plan limits |
| `getting_started_walkthrough.txt` | rewritten | new workspaces start on Human only; onboarding checklist; real snippet |
| `widget_integration_guide.txt` | rewritten | snippet is `Luran.init(...)` with no async or defer |
| `whatsapp_channel_guide.txt` | new | link flow, pause, ignore list, photos, rating |
| `offerings_catalog_guide.txt` | new | fields, daily upkeep, AI rules, limits |
| `luran_agent_app_guide.txt` | new | Play link from `site-facts.ts` `AGENT_APP`, no invented listing title |
| `sales_agent_and_leads_guide.txt` | new | |
| `billing_and_payments.txt` | new (NGN) | subscribe, cancel, downgrade |
| `docs/hold/usd-knowledge-docs/usd_pricing_and_international_billing.txt` | new, **held back, outside the folder** | USD prices, currency by location, per-member Enterprise |
| `customer_chat_features.txt` | new | customer photos, screen recording, presence, ratings |
| `account_deletion_guide.txt` | new | 30-day grace |

## Source table (so the next refresh is mechanical)
Paths: BE = this repo; DB = `/Users/adebayovictor/Documents/dev/luran/luran-dashboard`. Verified 2026-11-09 unless stated. "Live" = `GET /api/v1/subscription/plans` on staging (`?currency=USD` for USD) and on prod (NGN only, no `currency` field yet).

| File | Claim group | Where verified |
|---|---|---|
| plans, FAQ, platform | NGN prices 15,000 / 40,000 / 80,000 (yearly 150,000 / 400,000 / 800,000, discount 16.7 percent) | Live prod and staging; `BE app/services/plan_catalog.py` |
| plans, billing | Trial 30 days | `BE app/services/company_registration_service.py:104-105`; the Trial is a hard-coded `timedelta(days=30)` |
| plans, FAQ | Conversations 100 / 1,000 / 5,000 / 10,000, Enterprise custom from 10,001 | Live; `BE docs/sop/conversation_limit_numbers.md`; plan_catalog Enterprise description |
| plans, 3 files | Conversation definition | Byte-identical to `CANONICAL` in `BE tests/conversation_counting/test_definition_copy.py` (test run, 12 passed) |
| plans | Sources, MB, team, flows, nodes, webhooks, automation actions per tier (the Automation page and the API both say automation) | Live capabilities (prod and staging match) |
| plans, flows | Trial `max_nodes_per_flow = 0` with `max_flows = 1` | Live; node check at `BE app/services/flow_service.py:525-532` (a limit of 0 rejects any flow with nodes) |
| plans, WhatsApp, Offerings | WhatsApp numbers 1/1/2/5, Offerings items 25/100/500/2,000, photos 4/4/8/8/8 | Live; DB `app/lib/__fixtures__/plans-2026-11-03.json`; DB `docs/sop/public_site_refresh.md` S3 |
| plans, billing | Enterprise contact `sales@luranai.com` | DB `app/(dashboard)/dashboard/settings/subscription/upgrade/page.tsx` (mailto) |
| plans, billing | Limits and block behaviour (new conversations refused until the 1st, 402) | `BE docs/sop/conversation_limit_numbers.md` (owner-reviewed 2026-10-29 text kept) |
| billing | Paystack for NGN, `BILLING_PROVIDER_NGN` default `paystack` | `BE docs/sop/dual_currency_billing.md`; `app/core/config.py` |
| billing | Tenant Admin only; cancel to period end with no refund; downgrade blocked by usage; View history; Monthly/Annual toggle | DB subscription pages (`settings/subscription/**`); `BE app/api/v1/endpoints/subscription.py:346-535` |
| billing | Blocking statuses `trial_expired`, `canceled`, `past_due` | `BE app/api/deps.py:312-363` |
| billing, FAQ | Trial reminder emails | `BE app/core/config.py:291,293` (days 14, 7, 3, 1, 0) |
| usd (hold back) | USD 15 / 40 / 70, yearly 10x | Staging live `?currency=USD`; `BE docs/fe-integration-guide-billing.md` section 3 |
| usd (hold back) | Currency by location, soft lock, default USD, no refunds, USD cancel and downgrade at period end, upgrade credit minimum 1.00 | `BE docs/fe-integration-guide-billing.md` sections 0, 1, 6; SOP `dual_currency_billing.md`. **Captured against fake providers; no real Flutterwave round trip yet** |
| usd (hold back) | Enterprise NGN 3,000 / USD 3 per member per month, yearly 10x, offer valid 14 days, paid once, by card | `BE docs/fe-integration-guide-billing.md` section 8; `app/services/plan_catalog.py:248-249` |
| getting started, widget, FAQ | Install snippet and script URL | `BE app/api/v1/endpoints/widget.py:322-328` |
| widget | Widget Configuration fields, logo 5 MB types, greeting 500 chars, positions, unread badge | DB `app/(dashboard)/dashboard/widget/setup/page.tsx`; `BE app/utils/cloudinary_client.py` |
| widget | 401 / 403 / 404 on config | `BE app/api/v1/endpoints/widget.py:399-428` |
| file upload | .txt .md .pdf .docx, 10 MB, status values, delete behaviour, URL rules, Lite and up for URL | `BE app/api/v1/endpoints/knowledge_upload.py:33-40`; `app/db/models/knowledge.py:24-30`; `app/services/url_scraper_service.py:50-57`; plan_catalog |
| dashboard nav | Sidebar groups and labels, Settings tabs, Support tabs, Analytics cards, Analytics locked on Trial | DB `app/components/luran/dashboard/B2BDashShell.tsx`, `settings/layout.tsx`, `support/layout.tsx`, `analytics/layout.tsx` |
| dashboard nav | Audits per month 2/5/15/30 | Live capabilities `max_audits_per_month` |
| getting started, playbook | Onboarding checklist, blocker banner, "Let AI answer first", new tenants start on `human` | DB `docs/sop/activation_onboarding_dashboard.md`; `BE app/services/company_registration_service.py:142`, `onboarding_service.py:106-126` |
| playbook | Tone, Formality, grounding mode, actions (default clarify), topic controls, collect and require name/email, custom instructions 500 chars, no emojis and concise style | DB `settings/ai/page.tsx`; `BE app/schemas/tenant.py`; `app/services/rag_service.py:168-181` |
| flows, playbook | Flow states, ticket statuses incl. `missed`, priorities, roles, invite only Support Agent or Viewer, who can resolve and close | `BE app/db/models/flow.py:15-21`, `conversation.py:37-53`, `user.py:16-21`; `docs/sop/missed_ticket_lifecycle.md`; `app/api/v1/endpoints/users.py:20-32` |
| flows, nav | Plan AI-action counts 2/2/15/40; Automation description | Live capabilities; DB `site-facts.ts` route text for `/solutions/automation` |
| flows, playbook | Agent alert, first to tap takes over, Missed after the wait, who answers first | `BE docs/sop/agent_caller_escalation_push.md`, `n3_who_answers_first.md`, `missed_ticket_lifecycle.md`; DB `docs/superpowers/specs/2026-11-03-public-site-refresh-design.md` section 6 (full-screen wording) |
| WhatsApp | Link steps, 8-character code, pause two hours, ignore list 5,000, join line, rating 1 to 5, text and image only, 402 gate, capacity message | DB `components/whatsapp/*` and `public_site_refresh.md`; `BE app/core/config.py:404`, `app/services/whatsapp_exclusion.py:22`, `docs/sop/whatsapp_media_and_rating.md`, `whatsapp_connect_requires_active_subscription.md`, `whatsapp_default_on.md` |
| WhatsApp, Offerings | Photo wording, no outreach, no checkout, no automatic stock updates, quotes on Professional and above | DB spec section 6 ("Can say" and "Must not say"), DB `solutions/*/faq.ts` |
| Offerings | Fields, availability labels, bulk add, Not found, archive, price rule, 3 cover photos on WhatsApp | DB `docs/sop/offerings_dashboard.md`, `components/offerings/*`; `BE docs/sop/offerings_whatsapp_photos.md`, `offerings_backend_core.md` |
| Agent App | Feature list, Android on Google Play, iOS "coming soon" | DB `solutions/agent-app/faq.ts`, `site-facts.ts` `AGENT_APP` |
| Sales | Tiers, score kept at peak, alerts, quote totals in code, PDF, visitor email, plan gates | `BE docs/sop/sales_agent_smoke_2026-10-30.md`, `sales_quote_visitor_email.md`, `sales_quote_pdf_score_link_fixes.md`, `app/sales/scoring.py:22-40`; plan_catalog gates; DB `grow/leads/*`, `SalesConfigForm.tsx` |
| customer chat | Image 10 MB, 3 per message, 30-day deletion, moderation | `BE app/api/v1/endpoints/chat.py:214-227`, `app/schemas/conversation.py:15`, `docs/sop/attachment_retention.md`; DB `WidgetAttachmentSettings.tsx` |
| customer chat | Screen recording 60 s, 50 MB, formats, plan gate, skips the AI | `BE docs/sop/screen_recording_backend.md`; `app/services/screen_recording/gating.py` |
| customer chat | Presence states, ratings 1 to 5, 500-char comment, 7-day request, visibility | `BE docs/sop/customer_presence_backend.md`, `n4_agent_rating_backend.md`; DB `PresenceBadge.tsx`, `analytics/ratings/page.tsx` |
| account deletion | 30-day grace, cancel from the email, last admin, workspace deletion | `BE app/core/config.py:306,308`; DB `settings/account/page.tsx` |
| CORS | Platform-wide `BACKEND_CORS_ORIGINS`, no per-tenant list | `BE app/core/config.py:47-56`, `app/main.py:83-98`; grep for per-tenant origins found nothing |
| nav, FAQ | Legal links `https://www.luranai.com/privacy` and `/terms` | HTTP 200 on 2026-11-09 (the old `docs.luranai.com/*.html` links 308-redirect) |

## Removed or changed as unverifiable or wrong
| Old claim | Action |
|---|---|
| "Growth: 50 knowledge sources", "Lite: 2 flows", "Trial: 0 flows" | Replaced by live values (100, 3, and the Trial note above) |
| "Files with less than 10 extracted characters are rejected" | Code only rejects files with no alphanumeric text; URL pages under 100 characters are rejected |
| Brand voice "Greeting style" options | Left out: the field is stored but no code reads it into the prompt (`rag_service.py:548-553`) |
| "Overview prompt for Custom Instructions" | Not found in the dashboard; removed |
| "Internal flows can be excluded from the customer menu" (FAQ 15) | Removed (see above) |
| "Chat restores recent session from browser storage" (FAQ 16) | Removed, not verified |
| Widget "company name and description" customization | Not in the Widget Configuration page; removed |
| Old snippet `window.luranSettings` with `async defer` | Replaced by the code-generated `Luran.init` snippet |
| "Closed or resolved conversation states restrict chat handling" | Removed, not verified |
| Enterprise strings "SLA guarantees", "24/7 premium support", "dedicated account manager" | Not repeated: operational promises with no source beyond a catalog string |
| "Newsletter" sidebar item | Present in the sidebar but its purpose was not verified; not described |

## Owner decisions needed / conflicts found
1. **WhatsApp in production.** `WHATSAPP_ENABLED` defaults to `false` in code and the 2026-10-29 SOPs say prod is dark. But the encrypted production env was changed on 2026-10-30 (commit `7c388b5`, "enable WhatsApp in production", ceiling 10) and that commit is on `main` (promotion #215, 2026-11-02); the prod API serves `/api/v1/whatsapp/connections` (401 unauthenticated, same as staging). I could not read the encrypted env or authenticate, so the live state is **not confirmed**. The WhatsApp file follows the owner-approved public wording (connectable). Owner: confirm the running flag.
2. **"Beta" wording in our own data.** The live plan `features` strings say "WhatsApp (beta): N" and the dashboard WhatsApp page shows a "Beta" pill. The knowledge files do not say beta (owner rule). Decide whether to change those two sources.
3. **Downgrade timing.** The dashboard says changes take effect at the start of the next billing cycle; the backend docstring says the tier changes immediately for NGN. The billing file only says downgrade is blocked by usage and not refunded.
4. **Trial and flows.** The plan lists 1 flow but `max_nodes_per_flow` is 0, so a Trial flow cannot hold steps. Decide whether Trial should get a node limit above 0.
5. **Retention flag.** `ATTACHMENT_RETENTION_ENABLED` defaults to true in code but two SOPs say prod must keep it false until the players ship. The files say images and recordings are deleted after 30 days (also shown in the dashboard). Confirm prod.
6. **Agent rating and presence in prod.** Their SOPs said "not safe for prod yet" / "not merged" at the time. Both are in the dashboard source, so the files describe them; confirm they are live in prod.
7. **Failed-payment grace.** The failed-payment email says a 7-day grace, nothing enforces it, and `past_due` blocks at once. The files make no grace claim.
8. **Where the files are uploaded.** Nothing in the repo records it. Owner: confirm the workspace, and re-upload the changed files (and remove retired ones).

## Audit fixes (2026-11-09, second commit)
| Fix | Source re-checked |
|---|---|
| Deletion: dashboard path goes straight into the 30-day grace, signs the user out and emails a cancel link; the 24-hour verification link is only for the public website form | `BE app/services/account_deletion_service.py` `request_self`, `request_public`, `_enter_grace`; `app/core/config.py:308`; `app/api/v1/endpoints/account_deletion.py:117-135` |
| Team size counts all active users including the admin, so invitable = limit minus current members | `BE app/services/user_management_service.py:405-419` |
| Downgrade from Professional/Growth to Lite is blocked until meeting booking, quotes and Slack/CRM are off; blocker list completed (URL sources, automation actions, sales options); naira downgrade is immediate, USD timing only in the held-back file | `BE app/services/subscription_validation_service.py:63-95,317-356`; `app/services/subscription_service.py:625-640,698-712` |
| WhatsApp link path: Settings > Linked devices > Link a device > "Link with phone number instead"; cancel reason optional | DB `PairingCodePanel.tsx:10-12`; `cancel/page.tsx:51` |
| Navigation: added Newsletter, Settings > Automation, Settings > Voice Chat. **Owner flag:** one neutral line says "Voice Chat: not available yet" (owner decision: voice is deliberately not rolled out) | DB `B2BDashShell.tsx:67`, `settings/layout.tsx:40,84`, `channels/page.tsx:250` |
| Verified, unchanged: "changes apply instantly" (widget page text) and escalation keywords ignore case (`rag_service.py:782-784`, `keyword.lower()`) | DB `widget/setup/page.tsx:489`; BE |

## Verification
- `tests/conversation_counting/test_definition_copy.py`: 12 passed (2026-11-09). The project venv for this worktree was not built (`poetry run` made a py3.14 venv, which is wrong; CI is 3.11), so the test ran with an existing py3.11 venv from a sibling checkout with the CI env vars, `PYTHONPATH=.`.
- Wording scan over the folder: no match for `beta`, `verified`, `unofficial`, `limited availability`, `in review`, `ban`, `referral`; no non-ASCII characters.
- Live plans captured 2026-11-09 14:27 UTC (staging NGN, staging USD, prod). Prod has no `currency` field yet; capabilities are identical to staging.
- Not verified live: any logged-in dashboard screen (labels come from source, not a browser), the WhatsApp prod state, a real Flutterwave payment, retention and rating in prod.

## Operate / roll back
Docs only. Upload the changed files to the knowledge base, but keep `docs/hold/usd-knowledge-docs/usd_pricing_and_international_billing.txt` out of the folder until the dual-currency promotion. Roll back with `git revert` of the merge. CI has no docs check; the only gate is the guard test above.

## Follow-ups
- Re-run this refresh after the dual-currency promotion (then fold the USD file into the pricing file or upload it) and after any plan change.
- Upload helper: none exists; consider a script that lists the folder and flags files changed since the last upload.
- Overview page and Newsletter page contents were not inspected; add them to the navigation file once checked.
