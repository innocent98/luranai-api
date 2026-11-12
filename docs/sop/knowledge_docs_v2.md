# SOP: Knowledge base v2 (`luran-knowledge-docs/`, 2026-11-12)

## What shipped
A complete rewrite and extension of the tenant-facing knowledge base: 32 files, about 54,000 words (the 2026-11-09 refresh had 17 files and 10.6k words), plus a held-back folder `docs/hold/knowledge-docs-pending/`. Branch `docs/knowledge-docs-v2` -> `develop` (PR is on GitHub; **not merged**; the lead merges after the owner's word). No app code changed. Supersedes `docs/sop/knowledge_docs_refresh_2026-11-09.md` for the file list, and that SOP's "USD file is held" decision is closed (USD billing is live, the file is now in the main set).

## Why
The owner uploads this folder by hand to a Luran tenant knowledge base so Luran's own AI can answer questions about Luran. The refresh of 2026-11-09 was accurate but thin: nothing on Knowledge Writer, Explore, USD pricing, referrals, channels; the auditor and automations were one-liners. Goal: a tenant's question about any live feature is answered from this folder. Nothing in the repo reads the folder at runtime (see the refresh SOP); the only code reference is `tests/conversation_counting/test_definition_copy.py`, which pins the conversation definition in three files and the FAQ heading "What counts as a conversation?" (both checked after the rewrite).

## How (decisions)
| Decision | Why |
|---|---|
| Live-only, with the owner's relaxation of 2026-11-12 12:11 WAT | Knowledge Writer is live (owner enabled it) and is documented fully. Tested, working staging features are allowed with evidence. Not built or unconfirmed goes to `docs/hold/knowledge-docs-pending/`. |
| Explore location chip, voice chat held back | The chip is in luran-chat main (#49, 2026-11-12) behind a build flag whose production value nobody confirmed; voice grants are deliberately off. Tenant-side location fields (Settings > Company Profile) are live and documented. Explore ranking, reactions, channel post shares: not built, no file. |
| Money as `NGN 15,000` / `USD 15`; banned words as in the dashboard `copy-rules.ts`; iOS "coming soon"; WhatsApp never "Unlimited" | Carried over from the refresh SOP (owner copy rules). |
| Plan numbers only from the saved production plans responses (`/subscription/plans`, `?currency=USD`, 2026-11-12) | No invented limits. Enterprise is not in the catalog: "arranged with our team"; the public per-member price (NGN 3,000 / USD 3) is stated as shown on the public pricing page. |
| Steps per flow quoted as plan numbers only | `app/services/flow_service.py` only checks the step count for flows that contain a webhook step, so the Trial "0 steps" and Lite "20" are not enforced in general. The KB never claims the Trial cannot build flows. Follow-up below. |
| Files stay `.txt` (FAQ `.md`), one topic each, question-style headings | Retrieval works per file. |
| Three writers by area, then one independent Opus read-only claims auditor over the whole set, then a fixer pass | The previous audit found real wrong claims. |

## What's involved (files, with the main sources)
Paths: BE = this repo (origin/main `eb89761` = develop); DB = `luran-dashboard` origin/main `5e7daa8`; CH = `luran-chat` origin/main (`d1c65ab` by the end); AG = `luran_agent` origin/main.

| File | Status | Main sources |
|---|---|---|
| `README_index.txt` | new | every file; questions answered |
| `getting_started_walkthrough.txt` | rewritten | DB register/verify/onboarding checklist, BE `company_registration_service.py`, plans JSON |
| `dashboard_navigation_user_journey.txt` | rewritten | DB `B2BDashShell`, settings/support/analytics layouts |
| `widget_integration_guide.txt` | rewritten | BE `widget.py`, `luran-widget` loader, DB widget pages |
| `cors_configuration_guide.txt` | rewritten | BE `app/main.py`, config |
| `ai_support_operations_playbook.txt` | rewritten | DB settings/ai, BE `rag_service`, `first_responder`, SOP n3 |
| `customer_chat_features.txt` | rewritten | CH components, SOPs images, screen recording, presence, reply-to |
| `file_upload_and_storage_limits.txt` | rewritten | BE `knowledge_upload.py`, `knowledge_failures.py`, url scraper; DB knowledge pages |
| `knowledge_writer_guide.txt` | new | DB `kb-writer.ts`, Writer components; BE `kb_writer_service.py`; `docs/sop/knowledge_writer.md`; FE guide |
| `team_and_roles_guide.txt` | new | BE users, `deps.py`; DB team components |
| `analytics_and_reporting_guide.txt` | new | BE `analytics_service.py`; DB analytics pages |
| `security_privacy_and_data_handling.txt` | new | public /privacy and /security pages, BE encryption/security code, SOPs |
| `account_deletion_guide.txt` | rewritten | BE `account_deletion_service`, `account_purge_service`; DB account and delete-account pages |
| `luran_agent_app_guide.txt` | rewritten | AG pages; DB `AGENT_APP` fact |
| `whatsapp_channel_guide.txt` | rewritten | DB whatsapp components; FE guides whatsapp-*; BE `whatsapp_inbound.py` |
| `offerings_catalog_guide.txt` | rewritten | DB offerings components; FE guides offerings*; SOPs |
| `sales_agent_and_leads_guide.txt` | rewritten | DB SalesConfigForm, Leads; BE `scoring.py`, notifications; quote SOPs |
| `website_auditor_guide.txt` | new | BE `app/auditor`, `scan_quality.py`; DB auditor pages, `scanQuality.ts`; SOPs |
| `automations_and_ai_actions_guide.txt` | new | DB automation page and in-app Docs; BE `automation_service`, orchestrator, `action_success`; contract docs (code wins) |
| `flows_support_team_workflow_guide.txt` | rewritten | DB flows components; BE `flow_engine`, `flow_service`, `seed_flow_templates.py`; FE guide flow-templates |
| `tickets_and_inbox_guide.txt` | new (split from flows) | DB support/tickets; BE `chat.py` takeover; SOPs missed ticket, who answers first; FE guides ticket-followups, tickets-search |
| `subscription_plans_and_pricing.txt` | rewritten | plans NGN and USD JSON, `plan_catalog.py`, DB `pricing/plans.ts` |
| `billing_and_payments.txt` | rewritten | DB subscription pages and components, BE `subscription.py`, email templates, FE guide billing, SOP dual_currency_billing |
| `usd_pricing_and_international_billing.txt` | promoted from `docs/hold/usd-knowledge-docs/` (removed) | plans USD JSON, same billing sources |
| `referral_program_guide.txt` | new | DB `app/marketer` portal, BE referral SOP and FE guide, config defaults |
| `customer_app_and_explore_guide.txt` | new | CH account/explore/following pages; DB Settings > Company Profile; BE `explore_b0_location.md`, FE guide explore-b0 |
| `channels_and_posts_for_tenants.txt` | new | DB `channels/page.tsx` (sidebar label "Newsletter"); BE `tenant_channels.py` |
| `LURAN_FAQ.md`, `luran_platform_knowledge.txt` | rewritten | the other files in this table; the conversation definition is the pinned `CANONICAL` text |
| `glossary.txt`, `troubleshooting_guide.txt` | new | the other files in this table |
| `video_tutorials_index.txt` | new | the owner's eight YouTube guides; titles fetched from YouTube oEmbed 2026-11-12 (channel "Luran AI"); no description of video content beyond the titles |
| `docs/hold/knowledge-docs-pending/` | new | `explore_location_chip_customer_app.txt`, `voice_chat_pending.txt`, `_conditions.txt`, `README.md` (what must be confirmed before upload) |

## Verification
- Independent Opus read-only claims audit over all 32 main files and the pending folder: ~1,100 claims checked, 44 entries (25 wrong, 1 overpromise, 5 unsupported, 13 style). All plan numbers, both currency price tables, the conversation definition (8 files), and the eight video titles and ids matched. Wrong claims included: customer verification link 30 minutes (really 24 hours) and reset link 30 minutes (really 15), billing buttons visible only to Tenant Admins (visible to all, actions refused), a "Support link" that opens the tenant's own inbox, a mid-period USD credit example, a 0.7 confidence threshold the backend does not have, a profile Share button that does nothing, several ticket/flow labels, an empty-greeting claim, an HSTS claim and the unenforced step limits. All were fixed in a fixer pass, then re-scanned. Log: kept in the session scratchpad, not in the repo.
- Mechanical scans on every file: banned words (copy-rules list), non-ASCII, emails (only public addresses and one placeholder), internal hosts, env names, secret-shaped strings; the pinned conversation definition present byte-for-byte in the three pinned files; FAQ heading present.
- Settled with evidence: Missed wait 90 s, renewal reminders 7/3/1 days and 30-day attachment retention are real code defaults; Knowledge Writer costs 1 per message and 3 per rewrite; Support > Conversations is Tenant Admin only; takeover is Tenant Admin and Support Agent.
- Not verified: production values of build/env flags (Explore location chip), no logged-in browser check of any screen (labels come from source), nothing exercised on a real provider for USD renewal/cancel/downgrade or Enterprise first charge.
- Locally: no tests, builds or heavy jobs run (docs only; CI runs on the PR).

## Operate / roll back
Docs only. Upload by hand: all of `luran-knowledge-docs/` (the owner decides whether to include `README_index.txt`, `glossary.txt` and `video_tutorials_index.txt`; all are written to be uploaded). Never upload `docs/hold/knowledge-docs-pending/` until its README conditions are met. Revert = revert the PR.

## Follow-ups
- Confirm the production value of the location chip flag; then move `explore_location_chip_customer_app.txt` into the main set and update the index.
- Decide whether to enforce the per-flow step limit in `flow_service.py` (today only webhook flows are checked), or change the plan numbers.
- Product copy bugs found by the audit (not KB): customer-app forgot-password page says the link lasts 30 minutes (it is 15); dashboard Explore "Featured" count reads "verified" (banned word); Overview copy "so nearby customers see your business first" implies ranking that is not built; Lead detail shows a stored quote as raw JSON; the regenerate-password dialog claims an email is sent (it is not); URL-source upsell says "keep in sync automatically" (no re-scrape exists); the Share button on a business profile does nothing.
- Per-member Enterprise price is quoted from the public pricing page; remove it from the KB if the owner prefers "contact us" only.
- Analytics shows placeholder values (Avg confidence, Knowledge usage, Avg response time); the analytics guide says so, revisit when they are real.
- Refresh again after the next promotion (Explore B1/B2, anything new); the table above is the source map.
