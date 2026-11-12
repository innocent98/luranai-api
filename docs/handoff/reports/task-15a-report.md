# Task 15a report: live capture script, captures, FE guide

Status: DONE_WITH_CONCERNS

## Commits (on the worktree branch, not pushed, no trailers)

| SHA | What |
|---|---|
| `ba770d0` | feat: `scripts/capture_billing.py` (first version) |
| `7cf8d8d` | docs: first captures |
| `cfa813e` | feat: script also covers the refused payment for a voided Enterprise offer |
| `3d23b4f` | docs: captures refresh |
| `dd05410` | feat: script covers cancel with no provider subscription and the dashboard summary |
| `3b81c90` | docs: **final captures (127 files + INDEX.md) from a clean end-to-end run of the final script** |
| `0a2a4bf` | docs: `docs/fe-integration-guide-billing.md` rebuilt from the captures |

Lint: `poetry run ruff check scripts/capture_billing.py` and `poetry run black --check scripts/capture_billing.py` clean.

## What was built

- `scripts/capture_billing.py`: Recorder/Jar/redaction pattern from `capture_referral.py`; starts two stdlib fake servers (FAKE Paystack on
  18791, FAKE Flutterwave on 18792) in-process; refuses to run unless `DATABASE_URL` names `billing_capture`, `REDIS_URL` uses db 5, both
  provider base URLs are loopback, `--base-url` is loopback and the database has no tenants. Seeds plan rows with the project's own
  `scripts/seed_data.create_subscription_plans`. Clears the `http_*` rate-limit keys in the scratch Redis before every call.
- 127 captures in `docs/fe-integration-captures/billing/` (+ `INDEX.md` written by the script). Every capture's `note` says what was simulated.
- Guide: DRAFT banner replaced by a STATUS block; sections 1-7 rebuilt (generated from the capture files by a scratch expander so bodies are
  verbatim; trimmed ones say so); section 8 re-pasted from the new HTTP captures (one block from the TestClient capture kept and labelled);
  section 9 is a verification table plus the unverified-on-sandbox list; the extra 8.5 fix (already-Enterprise buying a new offer) is in.

## How to repeat the run (all scratch; never 55432/5432)

Scratch dir (outside the repo): `/private/tmp/claude-501/-Users-adebayovictor-Documents-dev-luran/2db7f8ac-8335-4932-8412-91b03c808893/scratchpad/billing15a/`
holds `capture.env` (FAKE values, mode 600, never committed), `reset.sh`, `run.sh`, `guide.src.md`, `expand.py`.

1. Redis: `redis-server --port 56379 --save "" --appendonly no --daemonize yes --dir <scratch>/redis`.
2. Fresh DB on the scratch Postgres (localhost:55492): `DROP DATABASE IF EXISTS billing_capture WITH (FORCE); CREATE DATABASE billing_capture;
   ALTER DATABASE billing_capture SET timezone TO 'UTC'` (see concern 3), then `poetry run alembic upgrade head` with the capture env.
3. Two apps with the capture env (`TZ=UTC`): `uvicorn app.main:app --port 18766`, and a second on 18767 with `BILLING_PROVIDER_USD=` blank.
4. `poetry run python scripts/capture_billing.py --base-url http://127.0.0.1:18766 --nousd-base-url http://127.0.0.1:18767` (same env).
5. Stop uvicorn x2 and Redis (done); `billing_capture` was dropped.

Env file keys (values fake): the test.env set plus `DATABASE_URL`/`REDIS_URL` overrides, `ENVIRONMENT=test`, generated `ENCRYPTION_KEY`,
`BILLING_PROVIDER_NGN=paystack`, `BILLING_PROVIDER_USD=flutterwave`, `PAYSTACK_BASE_URL`/`FLUTTERWAVE_BASE_URL` to the fakes,
`FLUTTERWAVE_SECRET_KEY`, `FLUTTERWAVE_WEBHOOK_HASH=placeholder-webhook-hash`, six `FLUTTERWAVE_PLAN_*` ids (1000001..1000006). No `.env*` file
was read. A grep of captures and guide for the fake secret strings and the Fernet key found nothing; the only credential-like value in the
captures is the obvious placeholder admin password in the platform-admin login requests (same as the referral captures).

## Captures (grouped; see INDEX.md for all 127)

01 admin login; 02-06 plans (NGN, USD, default, 422, USD with checkout off); 07-10 signup (NG, US, unusable, `pricing_currency` 422);
11-14 my-subscription trial (NG, US, unusable, checkout off); 15-26 NGN checkout (invalid tier/cycle, init NG, Paystack verify before webhook,
Paystack webhooks, paid NGN, NGN lock, same tier); 27-46 USD checkout (NG overrides signup, default-to-USD, US, verify errors incl. 502 object,
pending, success, repeat, paid USD, credit+lock, upgrade verify, mismatch 409, provider 502, 503); 47-51 cancel (trial 400, USD cancel,
repeat, after-cancel state, not_found); 52-59 downgrade (errors, 502, scheduled, state, early checkout 400, after period end, verify);
60-76 Flutterwave webhook (bad/missing hash, invalid JSON, missing event, provider down 500, initial charge, duplicate, verify after webhook,
renewal before/after, renewal duplicate, cancelled, dispute mapped/unmapped, unknown event); 77-97 Enterprise (quotes, offers, errors,
my-subscription with offer, initialize, verify, refusal 409); 98-109 platform tenants/subscription details/financials/analytics;
110-115 billing flags; 116-127 currency override (403, 422, 404, trial, unchanged 400, 502, live USD, live NGN 502 then retry, after state).

## Labelled gaps (not exercised)

409 `subscription_changed` (needs a concurrent change); 500 `override_not_recorded_retry`, `settlement_failed`; NGN cancel and NGN downgrade;
Paystack Enterprise settlement via webhook, void-offer subscription disable, previous-subscription cancel, already-Enterprise buying a new offer;
offer expiry (14 days); a real card-country flag; failed/past_due/underpaid Flutterwave renewals; non-admin tenant user; 429; e-mail delivery.
Provider-side items unverified on a real sandbox are listed in guide section 9 (the controller's must-say list plus two extra: Paystack disable
answer shape, Flutterwave unknown-transaction status).

## Bugs and surprises found (app code NOT changed)

1. **Possible bug, `PaystackService.cancel_subscription` (app/services/paystack_service.py, ~line 620):** after the disable call it reads
   `result["data"]`. Paystack's documented disable answer is `{"status": true, "message": "Subscription disabled successfully"}` with no
   `data`. With that shape the call raises `KeyError('data')`, the wrapper returns 500, and `_cancel_at_provider` maps it to 502 although the
   subscription WAS disabled. Capture `125-override-live-ngn-subscription-first-attempt` (request `{"currency":"USD","reason":"Customer relocated
   abroad"}` on an NGN tenant with a live Paystack subscription, response 502 `{"detail":{"code":"provider_error","message":"Payment provider
   error"}}`); capture `126` is the retry, which succeeds because the subscription now reads `non-renewing`. The shape is the fake's (from the
   docs as I recall them); whether the real answer has `data` is unverified. The same method serves the Enterprise previous-subscription cancel
   (which would then fail closed and flag). Worth one real Paystack sandbox call. Code was written before this branch (original commit).
2. **my-subscription cannot show a scheduled USD cancel or downgrade.** After a USD cancel or scheduled downgrade `subscription_status` stays
   `active`, `can_cancel` stays true, and only `subscription_ends_at` changes (drops the 3-day grace; equals `next_billing_date`). No
   `cancel_at_period_end`, no scheduled target tier. Guide section 4 tells the FE to infer it from `ends_at == next_billing_date` and says it is
   inferred. A real field would be better (follow-up).
3. **Reports use naive `datetime.utcnow()` windows against timestamptz columns.** On my first run the scratch Postgres session timezone was
   +01:00 and every `/platform/financials/*` USD report came back zero. Setting the scratch DB timezone to UTC (as production presumably is) fixed
   it. Not a dual-currency bug; noting it because it is invisible on a UTC database.
4. `billing_currency_locked` is `false` for a paid Enterprise tenant and stays `true` after a currency override (documented in the guide as a
   trap; behaviour is as designed by `has_active_paid_subscription`).
5. `GET /subscription/plans` includes the `trial` tier; the old draft said it was excluded (guide corrected).
6. `/platform/analytics/dashboard` `growth.daily_trend` put signups made at 00:24 UTC under the previous date (naive date grouping; unrelated).

## Environment notes

Everything stopped: both uvicorn instances, Redis 56379, fake servers (threads in the script process, gone when it exits); ports 56379, 18766,
18767, 18791, 18792 have no listener. Not committed: the guide expander and `capture.env` (scratch).
