# SDD ledger — plan: docs/superpowers/plans/2026-11-08-dual-currency-billing.md
Spec: docs/superpowers/specs/2026-11-08-dual-currency-billing-design.md (binding). Branch head pushed to origin feature/dual-currency-billing (local branch feature/dual-currency-billing-wt).

## Pre-flight scan
| Pair / task | Produces vs consumes | Finding |
|---|---|---|
| T1↔T2 | T1 adds `*_usd_cents` keys to build_plan_rows; T2 adds columns | CONFLICT: scripts/seed_data.create_subscription_plans (used by pg_engine fixture) builds SubscriptionPlan(**row); keys without columns break PG tests between T1 and T2 |
| T3↔T4 | registry imports FlutterwaveProvider; T3 ships skeleton, T4 fills | ok |
| T1/T3→T5 | tenant_currency, format_money, provider_for_currency | ok |
| T3→T7 | VerifiedCharge fields used by settle_successful_charge | ok |
| T4/T7→T8 | find_subscription_id, plan_id, settle_successful_charge, period_length | ok |
| T4/T7→T9 | verify(), settle, period_length; mapping by customer email | ok |
| T7→T10/T11 | period_length, provider.cancel | ok |
| T6↔T11 | currency.py shared (resolve_signup_currency, lock, override) | ok, sequential |
| T13 | email signature change (_get_plan_price_display takes tenant) | check callers in-task |
| each task self-consistency | tests vs code vs files | ok; T7 tests need Postgres (db_session) |

Ruling: move the catalog `_IDENTITY` USD keys and test_catalog_usd_prices from Task 1 into Task 2 — keys and columns must land together or seed/pg fixtures break — cost if wrong: none (one task later).
Ruling: tests needing Postgres run against dedicated container luran-dc10-pg on localhost:55491 (DATABASE_URL in shared env file) — never port 55432/5432 — cost if wrong: local-only.
Ruling: signup `pricing_currency` stays optional/removable; no tenant self-switch endpoint (lead 2026-11-08) — cost if wrong: small endpoint later.
Ruling: dashboard contract adopted verbatim (register fields pricing_currency/signup_country lenient; plans currency/monthly_price/annual_price) — cost if wrong: FE rename.

## Tasks
Task 1: dispatched (base 64e1ff8, sonnet)
Note: parity test path is tests/entitlements/test_plan_parity.py (plan said tests/services/test_plan_capability_parity.py)
Task 1: implementer DONE 624d80d; review dispatched (sonnet)
Ruling: Task 2 dispatched while Task 1 review runs (reviewer is read-only; files disjoint except none) — saves wall-clock — cost if wrong: a Task 1 fix lands after Task 2 commits (still reviewed)
Task 2: dispatched (base 624d80d, sonnet)
Task 1: complete (commits 64e1ff8..624d80d, review clean)
Task 1: minor (deferred): format_money negative path untested; plan_price_minor treats unknown currency as NGN (consider ValueError); test fixture name ci_env
Task 2: implementer DONE 0dd13db (migration round trip ok on dc10_mig, single head); review dispatched (sonnet)
Draft FE guide pushed 219d6a3 to origin feature/dual-currency-billing; dashboard session notified
Task 3: dispatched (base 219d6a3, sonnet)
Task 2: complete (commits 624d80d..0dd13db, review clean; implementer reported live PG round trip upgrade/downgrade/upgrade + single head on dc10_mig)
Task 2: minor (deferred): models/__init__ import order; dc10 USD UPDATE overwrites on rerun (guard WHERE =0?); no test for NULL provider_transaction_id duplicates
Task 3: implementer DONE 8151c5a; review dispatched (sonnet). Task 4: dispatched (base 8151c5a, sonnet)
Task 3: review Needs fixes (2 Important: 5xx translation; raw detail in ProviderError). fix round 1 dispatched (resume implementer)
Ruling: owner §16 (soft lock, location-only, checkout country) applied to plan Tasks 5-8 before dispatch — owner decision — cost if wrong: n/a
Task 4: implementer DONE_WITH_CONCERNS f602755 (concurrent-worktree collision handled by soft reset); Opus review dispatched
Ruling: no more concurrent implementers in the worktree (index collisions seen) — reviewers may still overlap — cost: some wall-clock
Task 3: fix round 1/5 done 7af5964; re-review dispatched. Task 4: Opus review dispatched (+security scan finding: path injection on ids). Task 5: dispatched (base 392c4cf, sonnet). global-constraints.md regenerated after §16
Task 3: fix round 1/5 (2 addressed, 0 open; commits 00f1f42..7af5964)
Task 3: complete (commits 219d6a3..7af5964, review clean)
Task 3: minor (deferred): 4xx pass-through tested only for initialize; registry NGN-else-USD fallthrough; tests construct PaystackProvider(None); un-awaited coroutine warning risk in 5xx test
Task 4: Opus review Needs fixes (Important: path injection on verify/cancel ids confirmed; missing id -> 'None'); fix round 1 dispatched (resume implementer; concurrent with Task 5, explicit staging)
Task 4: minor (deferred): get_subscription scans max 5 pages (false 404 beyond); first-charge amount override assumption must be confirmed on sandbox
Task 5: implementer DONE 59c91fb (currency.py has_active_paid_subscription created here); review dispatched. Task 6 dispatched (base 59c91fb)
Task 4: fix round 1/5 (2 addressed + minors, 0 open; commits f602755..cb2960d)
Task 4: complete (commits 8151c5a..cb2960d, review clean)
Task 4: minor (carry to Task 8): _DIGITS regex is Unicode-aware; use [0-9]{1,20}; callers must pass str ids
Task 5: complete (commits cb2960d..59c91fb, review clean)
Task 5: minor (deferred): PricingPlanResponse new fields have unused defaults (make required); plan lookup ignores is_active
Task 6: implementer DONE a3cd936; review dispatched. Task 7 dispatched (base a3cd936)
Ruling: security scan 'client-controlled signup_country/checkout_country' acknowledged, no change — spec §6/§13: country is a hint; naira needs NG card (Paystack intl off) + first-naira-charge card-country flag — cost if wrong: some abroad users pay naira; flagged for review. Record in SOP.
Task 6: complete (commits 59c91fb..a3cd936, review clean)
Task 6: minor (carry to Task 8): normalize_country upper() before ASCII check ('ß'->'SS'); leftover print() in test_register_with_ng_sets_ngn
Task 7: implementer DONE b4cf1b7 (concerns: upgrade failure propagates from settle; 19 failures in tests/referral+billing run, likely Redis); Opus review dispatched
Task 7: security-scan finding queued for fix round: Paystack charge.success must skip unless transaction.provider=='paystack' and data.currency==transaction.currency; confirm with transaction.currency (not hardcoded NGN). Amount check = pre-existing legacy gap (note in SOP follow-ups)
Ruling: 19 local failures in tests/referral (marketer_auth tokens, rate limits, invites) are Redis-dependent; no Redis locally; not caused by billing — CI (Redis 7) is the authority — cost if wrong: CI red, fix then
Task 7: Opus review Needs fixes (Important: non-atomic settle via upgrade_subscription internal commit; doc failure contract). Ruling: flag on first NAIRA charge per spec §6/§13 (brief said first charge) — spec binding — cost: none. Ruling: add commit=False kwarg to upgrade_subscription/_update_capabilities_for_tier (defaults unchanged) — smallest atomic fix — cost if wrong: hidden callers relying on commit (defaults keep them). fix round 1 dispatched incl. security-scan provider guard
Task 7: fix round 1 done c134177; Opus re-review dispatched. Task 8 dispatched (base c134177, sonnet)
Task 7: fix round 1/5 (6 addressed, 0 open; commits b4cf1b7..c134177)
Task 7: complete (commits 1f8ddf0..c134177, review clean)
Task 7: minor (deferred): Paystack charge.success hooks still post-commit (pre-existing non-atomic Paystack path; billing_provider/currency confirm could be lost on final-commit failure); currency-mismatch skip message says 'Not a Paystack transaction'
Task 8: implementer DONE cc00835 (not reviewed). PAUSED by owner via lead 20:47: handoff written docs/handoff/billing-be-handoff.md
