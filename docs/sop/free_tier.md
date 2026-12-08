# Free tier: a permanent ₦0 plan, and an ended trial drops to it (2026-12-07)

**What shipped:** a permanent **Free** plan below Trial: ₦0/$0, no expiry, 50 conversations a month (web and WhatsApp combined), and the same answer quality as other plans. When a 30-day Trial ends, the tenant now **moves to Free instead of being locked out**. This also applies to tenants already stored as `trial_expired`: the migration backfills them, and any one it misses self-heals on its next request.

Branch: `feature/free-tier`, PR [#270](https://github.com/innocent98/luranai-api/pull/270) merged to `develop`, promoted to `main` in [#272](https://github.com/innocent98/luranai-api/pull/272) (`80ba195a`). **Live in prod since 2026-12-08** (see "Rollout result" under Operate).

| Commit | What |
|---|---|
| `c9a682ff` | Free plan row in `plan_catalog.py`, `TIER_ORDER` with `free` first, resolver name |
| `18f80fe8` | Free resolves to its plan and is non-lapsed; gate copy at the floor; flow tier maps and admin override accept `free` |
| `4e0993f7` | An expired trial drops to Free at the staff dependency, chat and the daily sweep; reminder email copy |
| `8639389a` | Websocket and WhatsApp move to Free lazily too; stored `trial_expired` self-heals; sweep rollback; lock release |
| `9810427c` | (Task 3b) Free is a no-paid-subscription tier in every billing and subscription path |
| `683c2c23` | Migration `fr10_free_tier`: inserts the Free row, backfills `trial_expired` → Free |
| `14884bea` | Older plan-migration tests scoped to the tiers that existed when they ran |
| `fad75445` | The 402 cap body names `subscription_tier` and `upgrade_tier` (additive) |
| `ffa94999` | Behaviour tests: KB answer with automation off, 51st conversation 402, sales_close 403, WhatsApp shares the cap |
| `e9853d54` | Live capture script and 33 captures |
| `7edcb5ac` | FE guide, SOP, checklist |
| `68a02624` | (Task 6b) Entitlements and my-subscription settle an ended trial before reading; `min_tier` never names Trial; no `0 …` feature lines |
| `e97077a5` | (Task 6b) Re-capture (32 files) and guide/SOP/checklist updates |
| `5e7b5542` | kbw10 backfill migration test scoped to the tiers it froze |
| `57ec5fae` | (final fix wave) The real-commit sweep test is scoped to its own tenants and cannot leak rows; chained `is` split |
| (this commit) | (final fix wave) FE guide: a trial ending mid-session, the cap right after the move; SOP follow-ups; checklist PR status |

Spec: `docs/superpowers/specs/2026-12-07-free-tier-design.md`. Plan: `docs/superpowers/plans/2026-12-07-free-tier.md`. Ledger and rulings: `.superpowers/sdd/2026-12-07-free-tier/progress.md`. FE guide: `docs/fe-integration-guide-free-tier.md`.

## Why
- Luran has paying plans and a near-full 30-day Trial, but almost no users. The target market is Nigerian SMBs, many of them WhatsApp-first with no website. They need a way in that does not depend on a card or a countdown.
- **Root cause of the lockout:** an ended trial flipped to `trial_expired`, which is in `LAPSED_STATUSES`. Every staff route then answered `402 trial_expired`, and WhatsApp/chat stopped. We lost the user at the exact moment they could have stayed. In prod, 10 of 13 tenants were `trial_expired` on 2026-10-30.
- Free is the "get them in the door, convert later" tier. Cost is bounded by the conversation cap, and the gates on expensive features (Sales Agent, AI actions, flows, screen recording) are unchanged.

## How
- **One plan row, data-driven.** `_CAPABILITIES["free"]` / `_IDENTITY["free"]` / `_EXTRAS["free"]` in `app/services/plan_catalog.py`, with the spec §1 table verbatim. The pricing `features` strings are generated from the values (`build_feature_strings`). The migration carries a frozen copy, and `tests/entitlements/test_plan_parity.py` keeps the catalog and the frozen copy equal.
- **Resolver order.** `TIER_ORDER = ("free", "trial", "lite", "professional", "growth", "enterprise")` (`plan_catalog.py:16`). Free is the floor, so `min_tier` for `whatsapp`/`offerings` is now `"free"`. `TIER_RANK` (`:20`) replaces four hand-written rank maps.
- **One transition helper.** `move_tenant_to_free` (`app/services/subscription_service.py:76`) does the following:
  - locks the tenant row (`FOR UPDATE`) and re-checks eligibility;
  - sets tier `free`, status `FREE_TIER_STATUS = "active"` (`:44`) and `subscription_ends_at = None`, and keeps `trial_ends_at` as history;
  - syncs the capabilities with downgrade semantics (`respect_overrides=False`);
  - writes a `trial_to_free` history row.
  It flushes but never commits. `settle_ended_trial` (`:62`) wraps it and always commits, which releases the lock even when the race was lost. `free_landing_due` (`:56`) is true for a `trialing` past its date, or for a stored `trial_expired`.
- **Where it runs** (lazy, on access, plus the sweep):
  - `app/api/deps.py:316` (`verify_subscription_active`: every staff route with the subscription check);
  - `app/api/v1/endpoints/chat.py:1343`;
  - `app/api/v1/endpoints/websocket.py:37`;
  - `app/services/whatsapp_inbound.py:276`;
  - the daily `expire_lapsed_trials` sweep (`app/workers/document_processor.py:602`), per tenant with a savepoint and a commit, so one broken tenant does not stop the run;
  - **(Task 6b)** the two dashboard reads: `GET /tenant/entitlements` (`app/api/v1/endpoints/tenant.py:54`) and `GET /subscription/my-subscription` (`app/api/v1/endpoints/subscription.py:335`). They call `settle_ended_trial` before reading, so the dashboard's first calls after login already show Free / active. Before this, an ended trial read `trial` with every feature off, `is_trial: true` and a negative `days_until_expiry` until some other request settled it.
- **Billing (Task 3b).** `NO_PAID_SUBSCRIPTION_TIERS = {"free", "trial"}` (`plan_catalog.py:26`) is used wherever "trial" used to mean "no paid subscription". Results for Free:
  - no currency soft lock;
  - checkout to any paid tier at full price with no credit and no provider cancel;
  - `can_cancel` false, `can_upgrade` true, no price and no next billing date in my-subscription;
  - cancel → 400;
  - excluded from renewal reminders, the forecast MRR, revenue by tier and the "paying customers" audiences;
  - an admin override to Free needs no billing cycle.
  Self-service downgrade **into** Free or Trial is rejected (400).
- **Purchasable `min_tier` (Task 6b).** `min_tier_for` (`app/services/entitlements.py:376`) still finds the lowest tier from which a feature stays included, but if that is a no-paid tier above the floor (Trial), it reports `upgrade_tier_for(result)` instead (`:406`): the next tier that can be bought, which the scan guarantees includes the feature. `ai_actions` therefore reports `"lite"` on every tier (was `"trial"`), and its 403 copy says "Upgrade to Lite". The floor is unchanged: Free features still report `"free"` with the "Your account does not include …" copy.
- **No zero-count feature lines (Task 6b).** `build_feature_strings` (`plan_catalog.py:245`) builds (value, line) pairs for the count lines and drops a line when its value is `0` (`:288`). Only Free has zeros: its `"0 flows"`, `"0 automation actions"` and `"0 automation executions/month"` are gone; every other tier's strings are byte-identical (diffed before/after). `fr10_free_tier`'s frozen Free `features` was updated to match (fr10 is not deployed yet).
- **Cap copy (Task 5).** The `402 conversation_limit_reached` gains `subscription_tier` and `upgrade_tier` (`upgrade_tier_for`, `plan_catalog.py:29`: the next tier up, skipping the tiers you cannot buy, and `null` at the top). `message` is unchanged.
- **Consequence: Free's cap can bite at the moment of the move.** Conversations are counted per calendar month (UTC), and the move does not reset the count. A trial that ends mid-month with 51 to 100 conversations already counted (Trial's cap is 100) is at or over Free's 50 at once, so every **new** web or WhatsApp conversation gets `402 conversation_limit_reached` until the 1st. Open conversations continue. No code change: the FE guide §7 item 5 tells the dashboard to show "X of 50 this month" on the trial-end screen. Whether to reset or grace the count at the move is an open owner decision (Follow-ups).
- **Consequence: a trial can end while the dashboard is open.** The startup entitlements read ran before the trial ended, so an endpoint without the subscription check (e.g. `POST /offerings`) can still read the account as lapsed and answer `403 feature_not_in_plan` with `min_tier: "free"` (capture `21`). The FE guide §4.7 tells the FE to re-fetch entitlements once (which settles) and retry once.
- **Migration `fr10_free_tier`** (`alembic/versions/fr10_free_tier.py`, down_revision `explore_b2_reactions`):
  - `INSERT ... ON CONFLICT (tier) DO NOTHING` for the Free row;
  - `backfill_trial_expired` (`:187`) mirrors the helper and writes history with `changed_by_name='Free tier launch'`;
  - `downgrade` (`:267`) deletes the Free row only.

### Key decisions (rulings from the ledger)
| Decision | Why | Alternative rejected |
|---|---|---|
| Free reuses status `active` (spec Decision 4), isolated in `FREE_TIER_STATUS` | Simplest. A dedicated `"free"` status later is a one-place change | New `"free"` status: touches every status filter now |
| An ended trial does **not** 402 at deps/chat; the request continues on Free | Spec §3: "the tenant keeps working" | Move and still 402 once: the FE gets a trial-ended signal, but the user sees an error |
| Websocket and WhatsApp inbound also move lazily | Spec anti-goal "never lock out". WhatsApp is Free's wedge. Without this, up to 24 h blocked until the sweep | Leave them on the daily sweep |
| A stored `trial_expired` self-heals to Free on access | Catches anything the backfill missed or that was written by old code during the rollout | Backfill only |
| Capability sync with `respect_overrides=False` (downgrade semantics), in the helper and the backfill | A manually raised trial limit on a ₦0 plan is cost leakage. The WhatsApp revocation is still kept | Respect overrides: an admin's trial grant would live on forever on Free |
| `trial_ends_at` kept; `subscription_ends_at` cleared | Cohort analytics and the win-back anchor. `is_lapsed` only reads `trial_ends_at` on trial statuses | Clear both |
| Task 3b added (not in the plan) | Billing treated only "trial" as no-paid. A Free tenant could "cancel" itself into lockout, or checkout could compute credit and cancel a non-existent provider subscription (money path) | Leave billing as is |
| Self-service paid → Free/Trial downgrade rejected 400 | The provider subscription would keep renewing at the old price. "Paid cancellation lands on Free" is a spec follow-up | Allow it (silent money hole, already present for `trial`) |
| Downgrade endpoint: `except HTTPException: raise` | Its own 402/404 guards were surfacing as 500 | — |
| The 402 `message` stays unchanged; `subscription_tier` + `upgrade_tier` are added | The 402 reaches website visitors (widget/WhatsApp), where "upgrade" copy is wrong. The dashboard renders Free copy from the fields | Put "upgrade to Lite" in `message` (spec §5's wording) |
| `upgrade_tier` skips `NO_PAID_SUBSCRIPTION_TIERS` (free → lite, not trial) | Trial cannot be bought | Next tier in `TIER_ORDER` |
| Free `max_team_members=1`, `sort_order=-1` | Spec silent. Trial's value; first without renumbering | free=0 and shift the rest |
| Gate copy at the floor: "Your account does not include {label}." | "Upgrade to Free" is nonsense | — |
| Migration downgrade removes the row and leaves tenants alone | Spec §Verification. Accepted risk, see Roll back | Re-flag tenants in the downgrade |
| `promotional_grant_service` revert (synthetic `trial_expired` at grant end) out of v1 | Spec names exactly three spots plus the backfill. The self-heal covers it on the next access | Change it now |
| (6b) Settle inline in the two endpoints, not in a shared dependency | Both use `get_current_user`, which nearly every endpoint uses; settling there would add a row lock and a commit to every authenticated request. No narrower shared dep exists | Settle in `get_current_user`; settle inside `SubscriptionService.get_my_subscription` (the brief asked for the endpoints) |
| (6b) my-subscription settles outside its `try` | A missing Free plan row then surfaces as a loud 500, not as the endpoint's `ValueError` → 404 "Tenant not found" mapping | Inside the try |
| (6b) `min_tier` reuses `upgrade_tier_for` when the scan lands on Trial | One rule for "the next tier you can buy", from the catalog constants | A new literal list of purchasable tiers |
| (6b) Zero allowances are omitted, not reworded | A plan simply does not list what it does not include, like the flag lines already do | "No flows" / "not included" strings |
| Approaches (spec): a DB plan row + resolver order + trial-end change | Uses the system as built | A hard-coded "free mode" flag on the tenant (duplicates the model); an indefinite Trial (gives the premium away) |

## What's involved
| Area | Paths |
|---|---|
| Plan catalog | `app/services/plan_catalog.py` (Free row, `TIER_ORDER`, `TIER_RANK`, `NO_PAID_SUBSCRIPTION_TIERS`, `upgrade_tier_for`, `build_feature_strings` zero-line rule); `app/services/entitlements.py` (`_TIER_NAMES`, `_gate_message`, `min_tier_for`) |
| Dashboard reads (6b) | `app/api/v1/endpoints/tenant.py` (`get_my_entitlements`), `app/api/v1/endpoints/subscription.py` (`get_my_subscription`) |
| Transition | `app/services/subscription_service.py` (helper, settle, downgrade guard, my-subscription, cancel); `app/api/deps.py`; `app/api/v1/endpoints/chat.py`; `app/api/v1/endpoints/websocket.py`; `app/services/whatsapp_inbound.py`; `app/workers/document_processor.py` |
| Billing / reporting (3b) | `app/services/billing/currency.py`, `app/services/billing/checkout.py`, `app/api/v1/endpoints/subscription.py`, `app/services/webhook_handler_service.py`, `app/services/email_notification_service.py`, `app/services/financial_reporting_service.py`, `app/services/platform_analytics_service.py`, `app/services/platform_email_campaign_service.py`, `app/services/platform_subscription_service.py` |
| Tier lists | `app/api/v1/endpoints/flows.py`, `app/services/flow_template_service.py` (from `TIER_RANK`), `app/schemas/platform_subscription.py` (override Literal accepts `free`) |
| Cap body | `app/services/conversation_counting.py` |
| Email | `app/templates/emails/trial_expiring.html`, the day-0 subject in `email_notification_service.py` |
| Migration | `alembic/versions/fr10_free_tier.py` (revision `fr10_free_tier`, single head) |
| Tests | `tests/entitlements/test_free_plan.py` (19), `tests/services/test_trial_to_free.py` (23 functions, 30 cases with params), `tests/billing/test_free_tier_billing.py` (22), `tests/migrations/test_fr10_free_tier.py` (14), `tests/api/test_free_tier_behaviour.py` (5); updated: `tests/entitlements/{helpers,test_endpoint,test_resolver,test_offerings_limits,test_plan_parity}.py`, `tests/conversation_counting/{test_counting_service,test_chat_flows}.py`, `tests/whatsapp/test_connections_api.py`, `tests/knowledge/test_text_upload_guards.py`, `tests/migrations/test_{wa30,of10,cl10}_*.py` |
| Docs | `docs/fe-integration-guide-free-tier.md` (new); `docs/fe-integration-guide-entitlements.md`, `docs/fe-integration-guide-conversation-counting.md`, `docs/fe-integration-guide-whatsapp-connect-subscription-gate.md`, `docs/fe-integration-guide-knowledge-writer.md` (dated notes); `scripts/capture_free_tier.py`; `docs/fe-integration-captures/free-tier/` |

No new env vars. No new endpoints. No provider (Paystack/Flutterwave) plan work: Free is ₦0.

## Verification
- **Tests** (bounded local runs per the house rules; CI runs the full suite):
  - `tests/entitlements/`: 178 passed at T2;
  - the T3 bounded set: 376 passed;
  - the 3b bounded billing sets: 475 + 344 passed;
  - fr10 + entitlements + trial-to-free: 217 passed;
  - the 15-file tier-dependent extra set: 465 passed at `14884bea`;
  - the T5 bounded set: 318 passed;
  - the 6b bounded set (`tests/entitlements/`, `test_trial_to_free.py`, `test_free_tier_billing.py`, `test_plans_endpoint.py`, migration tests fr10/pf10/cl10/wa30/of10/ent10): 363 passed, plus the 7 my-subscription tests in `test_enterprise.py`.
  - the final fix wave: `test_trial_to_free.py` + `test_plan_parity.py`: 46 passed. The scoped sweep test was proven three ways: a committed decoy expired trial outside the test stayed `trial`/`trialing`; it goes red when the sweep commits once after the loop (the failure undoes the earlier tenant) and when the loop stops at the broken tenant; a simulated setup failure left 0 rows behind.
  Mutation checks (T5) showed the automation gate, the renewal filter and the forecast filter tests go red when their guard is removed. `ruff check app/` and `black --check app/` are clean at every commit.
- **Migration round trip** on scratch Postgres (T4): one head; upgrade moved 3 `trial_expired` tenants and left `canceled`/`past_due` alone; the tenant without caps was named in the WARNING; downgrade removed the row and warned about 3 tenants on `free`; re-upgrade was idempotent.
- **Live captures** (`scripts/capture_free_tier.py`, re-run in Task 6b: 32 files in `docs/fe-integration-captures/free-tier/`), run against the real API on a throwaway Postgres migrated to `fr10_free_tier` and seeded. They show:
  - the Free plan row, with no `0 …` feature lines;
  - Free entitlements, `ai_actions.min_tier` `"lite"`;
  - an ended trial moving to free/active when the **first** call is entitlements (`05`, DB before/after `04`/`06`), my-subscription (`19`, `20`), or a staff route that returns **200** (`25`);
  - a stored `trial_expired` self-healing on entitlements (`22`) and on my-subscription (`24`);
  - the 403 gates;
  - cancel 400;
  - downgrade 402/400/402;
  - the 402 cap at 50 with `upgrade_tier` `lite` (Lite → `professional`, Enterprise → `null`);
  - checkout rejecting tier `free`, and the country deciding the currency for Free.
- **Not live:** the successful Paystack/Flutterwave checkout from Free, the websocket/WhatsApp/chat lazy move, the daily sweep, and the base-Q&A answer (needs an LLM). All are covered by tests. See the FE guide's verification table.

## Operate / roll back
**Rollout result (2026-12-08):**

| Env | Release | fr10 result | Check |
|---|---|---|---|
| Staging | `develop` `07576b50` | moved 1 `trial_expired` tenant | post-deploy smoke green |
| Prod | `main` `80ba195a` (#272), CD run `48091380489` | moved **14** `trial_expired` tenants; no `WARNING:` line (every one had a caps row) | API healthy; `GET /api/v1/subscription/plans` lists `free` first (₦0/$0, 50 conversations/month, 450 tokens, 2 sources / 10 MB, 1 WhatsApp number) |
| Dashboard prod | `luran-dashboard` `main` `0016001e` (#173) | n/a | Vercel prod green; www.luranai.com/pricing shows the Free card |

The runbook below is kept for reference and for any rollback.
1. **Tasks 3 and 4 ship together, in one release.** The transition helper raises `ValueError` when the Free plan row is missing. Without the migration, every ended trial would get a 500 on staff and chat routes, and the sweep would report `partial`.
2. **Before deploy, count the prod tenants that are `trial_expired`, and check that each has a capabilities row** (read-only):
   `SELECT count(*) FILTER (WHERE c.id IS NULL) AS no_caps, count(*) AS total FROM tenants t LEFT JOIN tenant_capabilities c ON c.tenant_id = t.id WHERE t.subscription_status = 'trial_expired';`
   - **Row locks:** the backfill updates those tenants row by row and holds `FOR UPDATE` on all of them until the upgrade commits. With a small count (10 on 2026-10-30) this is fine. With thousands, run it in a quiet window.
   - **Tenants with no caps row** are moved but not synced, and are named in a `WARNING:` line. Read that line in the deploy log. At runtime the same state raises a 500 (a deferred minor).
3. **`SET LOCAL lock_timeout = '5s'` spans the whole alembic run**, not just fr10 (the same as ent10). If a request holds a tenant row for more than 5 s, the migration fails fast. It is safe to re-run.
4. Run `scripts/seed_data.py` as usual after the migration. It upserts the Free row from the catalog, and the values are identical.
5. **Roll back = `alembic downgrade -1`, then revert the code.** The downgrade **deletes the Free plan row but leaves every tenant on tier `free` / `active`** with Free caps and no plan row. It prints a WARNING with the count. **Before you downgrade, the operator must move those tenants**, for example back to `trial` / `trial_expired` (the old lockout) or to a paid tier, with a platform override or SQL. Otherwise the old code sees an unknown tier. `trial_to_free` history rows stay.
6. After deploy, watch for:
   - the `trial_to_free` history rows (the new signal for an ended trial);
   - the sweep's `failed` count;
   - analytics counts that move (see Follow-ups).

## Follow-ups
**From the spec (not v1):**
- [ ] Graceful ticket fallback at the cap instead of the hard 402.
- [ ] Paid cancellation lands on Free (retention) rather than `canceled`. Until then, no self-service paid → Free path exists.
- [ ] A "start Free, skip the trial" signup entry.
- [ ] Free-specific abuse limits beyond the conversation cap, if abuse shows up.
- [x] Dashboard stream (`luran-dashboard` #172/#173, live 2026-12-08): Free pricing column, the "you're on Free now" trial-end screen, Free upgrade copy on the 402.
- [ ] Widget/chat (`luran-widget`, `luran-chat`): polish the 402 copy so visitors see no upgrade copy. Built against `docs/fe-integration-guide-free-tier.md`.

**Open product decision (owner):**
- [ ] **Reset or grace the monthly conversation count at the Trial → Free move?** Today a trial ending mid-month with 51 to 100 conversations counted is at Free's cap at once, and new conversations 402 until the 1st (see How, "Consequence"). Options: keep it (documented for the FE, guide §7 item 5), reset the count at the move, or give a grace allowance for the rest of that month. Owner decision; no code changed.
- [ ] Related: confirm the dashboard has a source for this month's **used** conversation count on Free. Entitlements has no conversation field and analytics is locked on Free (capture `05`), so the "X of 50" line in guide §7 item 5 may have nothing to read.

**From the ledger (rulings, notes and deferred minors):**
- [ ] `promotional_grant_service` revert (synthetic `trial_expired` at grant end, ~line 83) is unchanged. A grant-ended tenant reads lapsed until its next request self-heals it to Free.
- [ ] Analytics: `trial_expired`-based outcomes in `platform_analytics_service` go to about 0 after this ships. Use `trial_to_free` history rows instead. Cohort retention counts ex-trial Free tenants as retained. The "active", "converted" and "upgrades" counts include Free tenants (the status reuse, spec Decision 4).
- [ ] Email audiences: promo-grant default statuses and the `trial_expired_tenant_admins` campaign audience no longer reach ex-trial tenants.
- [ ] Admin override paid → Free does not stop provider renewals (the same as the existing paid → trial path). Require a cancel first, or add a review flag. In the same area: the currency override no longer cancels a leftover provider subscription for an admin-moved paid → Free tenant, and the webhook `subscription.create` backstop could lift an admin-moved Free tenant back to its old tier.
- [ ] T3 minor: a missing caps row now gives a 500 on staff/chat routes (it used to be a 402). Check prod before deploy (Operate step 2).
- [ ] T3 minor: the chat.py `tenant_response` shows a stale tier on the first request after the transition (cosmetic).
- [ ] T3 minor: the `trial_expiring.html` title "Expiring Soon" and the button "Upgrade Now and Keep Your Data" slightly contradict the Free copy.
- [x] T3 minor: the FE loses the `trial_expired` 402 shape. Done: it is documented in the FE guide §4.8.
- [x] T3 minor: `test_one_broken_tenant_does_not_stop_the_sweep...` could leak committed rows if setup failed, and it ran the real sweep over **every** expired trial committed in `DATABASE_URL` (dangerous on a dev DB). Done in the final fix wave (`57ec5fae`): the sweep's selection query is scoped to the test's own tenant ids by a session subclass in the test (no production parameter), the `try/finally` opens before setup, and every tenant the setup session flushes is tracked for cleanup.
- [ ] T3 minor: `settle_ended_trial` re-raises without a rollback when the Free row or caps are missing (misconfig only). Websocket/WhatsApp then raise instead of blocking cleanly.
- [ ] Final review minor: in WhatsApp inbound, settle runs (`_plan_blocks_conversation`, `app/services/whatsapp_inbound.py:276`) after `_record_message_id` has committed the dedupe row (`:323-325`). If settle raises (Free row or caps missing, a misconfiguration), the message is at risk. The review's concern was that the arq retry then sees a duplicate and drops it. On re-reading at the fix wave, every settle call in `handle_inbound` sits inside the `try` whose `except` calls `_forget_message_id` (`:431-434`), which rolls back and deletes the dedupe row before re-raising, so the retry is **not** skipped as a duplicate. The remaining risk: with a lasting misconfiguration every retry fails the same way, and once arq stops retrying the message is never stored or answered. Deploy order (Operate step 1) prevents it; worth a test that pins the forget-on-settle-failure path.
- [ ] Final review minor: the platform-admin **extend trial** action (`POST /platform/subscriptions/{tenant_id}/trial/extend`, `app/services/platform_subscription_service.py:174`) now returns **400 "Can only extend trial tier subscriptions"** (string from the code, not a live capture) for an ex-trial tenant, because it is on tier `free`. Workaround: an admin override to tier `trial` first, then extend. Decide whether extend should accept an ex-trial Free tenant (one with `trial_ends_at` set and a `trial_to_free` history row).
- [ ] T3 minor (pre-existing): chat.py creates and counts a session before the 402 subscription check.
- [x] 3b minor: the downgrade endpoint's status codes changed from 500 to 402/404 for non-active paid tenants and a missing tenant. Done: documented in the FE guide §6.3.
- [x] 3b → T5 carried: direct tests for the forecast MRR filter and the worker renewal query. Done in T5.
- [ ] T4 minor: the backfill holds `FOR UPDATE` on all `trial_expired` tenants until the upgrade commits. Count them before deploy (Operate step 2).
- [ ] T4 minor: `SET LOCAL lock_timeout 5s` spans the whole alembic run (Operate step 3).
- [x] T4 minor: split the chained `is` in `tests/entitlements/test_plan_parity.py` (it was at `:252`). Done in the final fix wave (`57ec5fae`).
- [ ] T5 minor: the 402 `subscription_tier` is the stored tier, not `effective_tier()` (gap after a promo grant ends).
- [ ] T5 minor: `conversation_counting.conversation_limit()` duplicates the cap query of the new join.

**Found during the Task 6 live capture:**
- [x] Entitlements and my-subscription did not run the move. Fixed in Task 6b (`68a02624`, see How). The FE "call another endpoint first, then re-fetch" workaround is removed from the guide.
- [x] `ai_actions.min_tier` was `"trial"` (not for sale). Fixed in Task 6b: it is `"lite"`. The FE "map Trial to Lite" workaround is removed.
- [x] Free's generated feature strings advertised `"0 …"` allowances. Fixed in Task 6b: zero lines are omitted; fr10's frozen copy matches.
- [ ] `POST /offerings` (no subscription dependency) still treats an unsettled ended trial as lapsed (`403 "Your account does not include the offerings catalog."`, capture `21`). The dashboard's startup read of entitlements/my-subscription settles an already-ended trial, but a trial that ends **while the dashboard is open** reaches this window on the next such call. Any other route without the subscription check has the same window. Handled on the FE side: guide §4.7 (on a 403 with `min_tier: "free"`, re-fetch entitlements once, then retry once). A backend fix would settle in those routes too.
- [ ] `days_until_expiry` reads `-2` for a trial that ended about 24 h earlier (pre-existing rounding).
