# Dual-currency billing (NGN on Paystack, USD on Flutterwave) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tenants bill in a locked currency (NGN or USD); NGN keeps running on Paystack untouched, USD runs on Flutterwave, the provider per currency is configuration.

**Architecture:** A new `app/services/billing/` package holds money helpers, a `BillingProvider` interface with `PaystackProvider` (thin wrapper over the existing `PaystackService`, nothing removed) and `FlutterwaveProvider` (plain `httpx`), a provider registry driven by `BILLING_PROVIDER_NGN` / `BILLING_PROVIDER_USD`, one shared "settle a successful charge" function used by the Paystack `charge.success` path and the new Flutterwave paths, and currency rules (signup hint, lock at first payment, admin override). Subscription state stays on `tenants` (spec §13); `payment_transactions` gains `provider` and `provider_transaction_id`.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, httpx (`httpx.MockTransport` in tests, no respx), pytest (SQLite `db`/`client` fixtures; Postgres `db_session`/`pg_client` where row locks matter).

**Spec:** `docs/superpowers/specs/2026-11-08-dual-currency-billing-design.md` (§13 lead calls, §14 owner decisions are binding).

## Global Constraints

- Money is integer minor units everywhere (kobo for NGN, cents for USD). No float math on amounts; display strings are built from integers.
- USD prices (cents): lite 1500 / 15000, professional 4000 / 40000, growth 7000 / 70000 (monthly / annual; annual = 10 × monthly). Trial 0/0, enterprise 0/0 on the plan row.
- Enterprise (spec §16): 300 cents (USD) or 300_000 kobo (NGN) × members per month; annual = 10 × monthly; card payment via an on-demand custom provider plan.
- NGN prices, conversation caps, referral reward (₦5,000 NGN payout): unchanged.
- Paystack code is never deleted or rewritten; `/api/v1/webhooks/paystack` route is unchanged. Additive hooks only in `WebhookHandlerService._handle_charge_success`.
- Config: `BILLING_PROVIDER_NGN` ∈ {`paystack`,`flutterwave`}, default `paystack`. `BILLING_PROVIDER_USD` ∈ {`paystack`,`flutterwave`} or unset; unset ⇒ USD checkout disabled (HTTP 503, code `checkout_unavailable`). Invalid value ⇒ settings fail at startup.
- All Flutterwave settings are optional (`str | None = None`) so CI (which sets only `PAYSTACK_SECRET_KEY`) still imports settings.
- Secrets are never logged, printed or echoed into responses. Never read `.env*` files (except `.env.example`).
- `GET /subscription/plans` with no `currency` returns NGN (back-compat, spec §13).
- **Spec §16 (owner, 2026-11-08 ~20:05) supersedes the pricing switch and hard lock.** Currency is decided by location only. There is no `pricing_currency` input and no tenant self-switch endpoint.
- Register contract: `POST /auth/register-company` gains optional `signup_country` (ISO-2). Invalid values are ignored, never a 422. It sets the initial `billing_currency` for display: `"NG"` ⇒ NGN, any other or unknown ⇒ USD.
- **Soft lock:** `has_active_paid_subscription(tenant, now) -> bool` in `app/services/billing/currency.py`. It is true when the tier is not `trial`/`enterprise`, the status is not `trialing`/`trial_expired`, and either `subscription_ends_at > now`, or `subscription_ends_at IS NULL` with status in {`active`,`past_due`,`expiring`}. While true, checkout uses `tenant_currency(tenant)` (fixed currency and provider). While false, checkout uses the request's `country`: `"NG"` ⇒ NGN, else USD. The checkout request gains a lenient `checkout_country` field.
- `billing_currency_locked_at` is kept as "when the current currency was last confirmed by a payment" (informational). `billing_currency_locked` in API responses means `has_active_paid_subscription`.
- Legacy tenants with `billing_currency IS NULL` are treated as NGN everywhere (`tenant_currency()`).
- Commits carry no AI attribution of any kind. Push only to `feature/dual-currency-billing` (`git push origin HEAD:feature/dual-currency-billing`).
- Fast checks before push: `poetry run ruff check app/` and `poetry run black --check app/` plus tests of touched modules.
- Migration id `dc10_dual_currency_billing`, down_revision `of10offerings`; frozen literal values (no app imports); idempotent and reversible like `of10_offerings.py`.

## Review Focus

1. **Webhook replay / out-of-order delivery** — the same Flutterwave `charge.completed` delivered twice, or after the redirect-verify already settled it, must extend the period once and create one payment row. Test in Task 7 and Task 9.
2. **A charge whose amount or currency does not match what we asked for** (tampered redirect, wrong plan) must not activate a tier. Test in Task 8 (`test_verify_rejects_amount_mismatch`, `..._currency_mismatch`, `..._tx_ref_mismatch`).
3. **USD tenant whose plan lapsed (status `canceled` after a scheduled downgrade) checking out a lower tier** must be allowed; an active tenant checking out a lower tier must still be refused. Test in Task 8.
4. **Renewal webhook for a payer email that matches zero or several Flutterwave tenants** must not settle anything (logged for manual review, 200 to Flutterwave). Test in Task 9.
5. **Legacy tenant with `billing_currency = NULL`** hitting plans/checkout/my-subscription gets NGN and Paystack, byte-for-byte today's behaviour. Test in Task 5 and Task 8.

---

## File Structure

| File | Responsibility |
|---|---|
| `app/services/billing/__init__.py` | package marker |
| `app/services/billing/money.py` | `Currency`, `normalize_currency`, `format_money`, `plan_price_minor`, `tenant_currency` |
| `app/services/billing/providers/base.py` | `BillingProvider` ABC, `CheckoutSession`, `VerifiedCharge`, `ProviderError` |
| `app/services/billing/providers/paystack.py` | `PaystackProvider` wrapping `PaystackService` |
| `app/services/billing/providers/flutterwave.py` | `FlutterwaveProvider` (httpx) |
| `app/services/billing/registry.py` | `get_provider(name, db)`, `provider_for_currency(currency, db)` |
| `app/services/billing/currency.py` | `normalize_country`, `currency_for_country`, `has_active_paid_subscription`, `confirm_billing_currency`, `override_billing_currency` |
| `app/services/billing/settlement.py` | `settle_successful_charge`, `period_length`, card-country flag |
| `app/services/billing/upgrade_credit.py` | `unused_credit_minor`, `first_charge_minor` |
| `app/services/billing/flutterwave_webhooks.py` | `FlutterwaveWebhookService` (`charge.completed`, `subscription.cancelled`) |
| `app/services/billing/enterprise_usd.py` | `enterprise_usd_quote(members, billing_cycle)` |
| `app/db/models/billing_flag.py` | `BillingReviewFlag` model |
| `alembic/versions/dc10_dual_currency_billing.py` | migration |
| `scripts/create_flutterwave_plans.py` | idempotent creation of 6 USD plans |
| `scripts/capture_billing.py` | live captures for the FE guide |
| `docs/sop/dual_currency_billing.md`, `docs/fe-integration-guide-billing.md` | docs |

Tests live under `tests/billing/` (new dir, uses root conftest fixtures).

---

### Task 1: Config, money helpers, USD catalog prices

**Files:**
- Modify: `app/core/config.py` (next to `PAYSTACK_*`, ~:202-213), `.env.example`
- Create: `app/services/billing/__init__.py`, `app/services/billing/money.py`
- Modify: `app/services/plan_catalog.py` (`_IDENTITY`), add constant `ENTERPRISE_USD_CENTS_PER_MEMBER_MONTH = 300`
- Test: `tests/billing/test_money.py`, `tests/billing/test_config_providers.py`

**Interfaces:**
- Produces settings: `BILLING_PROVIDER_NGN: Literal["paystack","flutterwave"] = "paystack"`, `BILLING_PROVIDER_USD: Literal["paystack","flutterwave"] | None = None` (a `field_validator(mode="before")` maps `""` to `None`), `FLUTTERWAVE_SECRET_KEY`, `FLUTTERWAVE_PUBLIC_KEY`, `FLUTTERWAVE_ENCRYPTION_KEY`, `FLUTTERWAVE_WEBHOOK_HASH: str | None = None`, `FLUTTERWAVE_BASE_URL: str = "https://api.flutterwave.com/v3"`, `FLUTTERWAVE_PLAN_{LITE,PROFESSIONAL,GROWTH}_{MONTHLY,ANNUAL}: str | None = None`.
- Produces in `money.py`: `Currency = Literal["NGN","USD"]`; `SUPPORTED_CURRENCIES: tuple[str,...] = ("NGN","USD")`; `normalize_currency(value: object) -> Currency | None` (case/whitespace-insensitive, anything else None); `format_money(minor: int, currency: Currency) -> str`; `plan_price_minor(plan: SubscriptionPlan, currency: Currency, billing_cycle: str) -> int` (raises `ValueError` on bad cycle); `tenant_currency(tenant: Tenant) -> Currency` (NULL ⇒ "NGN").
- Produces in catalog: `_IDENTITY[tier]["monthly_price_usd_cents"]`, `["annual_price_usd_cents"]` (values in Global Constraints).

- [ ] **Step 1: Write failing tests**

```python
def test_format_money():
    assert format_money(1_500_000, "NGN") == "₦15,000"
    assert format_money(1500, "USD") == "$15"
    assert format_money(350, "USD") == "$3.50"
    assert format_money(1_500_050, "NGN") == "₦15,000.50"

def test_normalize_currency():
    assert normalize_currency(" usd ") == "USD"
    assert normalize_currency("EUR") is None and normalize_currency(None) is None and normalize_currency(5) is None

def test_catalog_usd_prices():
    rows = {r["tier"]: r for r in build_plan_rows()}
    assert (rows["lite"]["monthly_price_usd_cents"], rows["lite"]["annual_price_usd_cents"]) == (1500, 15000)
    assert (rows["professional"]["monthly_price_usd_cents"], rows["professional"]["annual_price_usd_cents"]) == (4000, 40000)
    assert (rows["growth"]["monthly_price_usd_cents"], rows["growth"]["annual_price_usd_cents"]) == (7000, 70000)
    assert rows["growth"]["monthly_price_kobo"] == 8_000_000  # NGN untouched

def test_tenant_currency_null_is_ngn(): ...  # SimpleNamespace(billing_currency=None) -> "NGN"
```
`test_config_providers.py`: `Settings(BILLING_PROVIDER_USD="")` ⇒ None; `"flutterwave"` accepted; `"stripe"` raises `ValidationError` (construct `Settings` with the CI-required env via monkeypatch).

- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_money.py tests/billing/test_config_providers.py -v` — expect FAIL (imports).
- [ ] **Step 3: Implement** settings, `money.py`, catalog values. `.env.example` gets every new key with empty values and a comment that `FLUTTERWAVE_WEBHOOK_HASH` is a secret we choose and also enter in the Flutterwave dashboard.
- [ ] **Step 4: Run** same tests — PASS. Note `build_plan_rows()` now has two extra keys; Task 2 adds the columns, so do not construct `SubscriptionPlan(**row)` in this task's tests.
- [ ] **Step 5: Commit** `feat(billing): currency config, money helpers, USD catalog prices`

---

### Task 2: Models + migration `dc10_dual_currency_billing`

**Files:**
- Modify: `app/db/models/subscription_plan.py` (columns + `PLAN_META_FIELDS` + `to_dict`), `app/db/models/tenant.py` (after `subscription_ends_at`), `app/db/models/payment.py`, `app/db/models/__init__.py`
- Create: `app/db/models/billing_flag.py`, `alembic/versions/dc10_dual_currency_billing.py`
- Test: `tests/billing/test_models.py`, `tests/migrations/test_dc10_dual_currency_billing.py` (follow the style of `tests/migrations/test_ent10_entitlements.py`)

**Interfaces (columns, all later tasks use these names):**
- `subscription_plans.monthly_price_usd_cents`, `annual_price_usd_cents`: `Integer, nullable=False, server_default="0"`. **Add both to `PLAN_META_FIELDS`** — otherwise `capability_columns()` treats them as capabilities and `tests/services/test_plan_capability_parity.py` fails.
- `tenants.billing_currency: String(3) | None`, `tenants.billing_currency_locked_at: DateTime(tz) | None`, `tenants.billing_provider: String(20) | None`, `tenants.provider_subscription_id: String(100) | None`.
- `payment_transactions.provider: String(20), nullable=False, default="paystack", server_default="paystack"`; `payment_transactions.provider_transaction_id: String(100) | None`, unique index `ux_payment_transactions_provider_txn` on (`provider`, `provider_transaction_id`).
- `BillingReviewFlag` (table `billing_review_flags`, UUIDMixin + TimestampMixin): `tenant_id` FK tenants CASCADE, indexed; `payment_id` FK payment_transactions SET NULL, nullable; `reason: String(50)` (value used: `"non_ng_card_on_naira"`); `card_country: String(8) | None`; `status: String(20)` default/server_default `"open"` (`open`|`resolved`); `reviewed_by: UUID | None`; `resolution: Text | None`; `reviewed_at: DateTime(tz) | None`. Unique on (`tenant_id`, `reason`) so a flag is raised once.

Migration upgrade (each step guarded by an inspector check, like `of10`):
1. add plan USD columns; `UPDATE subscription_plans SET monthly_price_usd_cents=..., annual_price_usd_cents=... WHERE tier=...` for lite/professional/growth (frozen literals).
2. add tenant columns; backfill `billing_currency='NGN'` for all rows; `billing_currency_locked_at = (SELECT MIN(COALESCE(paid_at, created_at)) FROM payment_transactions p WHERE p.tenant_id=tenants.id AND p.status='success')` where such a row exists; `billing_provider='paystack'` where any payment row exists.
3. add payment columns + unique index (existing rows get `provider='paystack'` from server default).
4. create `billing_review_flags`.
Downgrade reverses in the opposite order.

- [ ] **Step 1: Failing tests** — `test_models.py`: `SubscriptionPlan.capability_columns()` contains neither USD column; a `PaymentTransaction` saved without `provider` reads back `"paystack"`; two `BillingReviewFlag` rows with the same (`tenant_id`, `reason`) raise `IntegrityError`. Migration test: module `revision == "dc10_dual_currency_billing"`, `down_revision == "of10offerings"`, and the frozen USD literals equal `build_plan_rows()` values (drift guard, like ent10's test).
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_models.py tests/migrations/test_dc10_dual_currency_billing.py tests/services/test_plan_capability_parity.py -v` — FAIL.
- [ ] **Step 3: Implement** models + migration. `SubscriptionPlan.to_dict` adds the two USD fields.
- [ ] **Step 4: Run** same — PASS. Then `poetry run alembic heads` on a scratch Postgres must show one head (the controller does the up/down round trip in Task 15; implementer only checks single head if a DB is handy).
- [ ] **Step 5: Commit** `feat(billing): currency/provider columns, USD plan prices, review flags (migration dc10)`

---

### Task 3: `BillingProvider` interface, `PaystackProvider`, registry

**Files:**
- Create: `app/services/billing/providers/__init__.py`, `base.py`, `paystack.py`, `app/services/billing/registry.py`
- Test: `tests/billing/test_registry.py`, `tests/billing/test_paystack_provider.py`

**Interfaces:**
```python
@dataclass(frozen=True)
class CheckoutSession:
    provider: str            # "paystack" | "flutterwave"
    authorization_url: str
    reference: str           # our reference (Paystack reference / Flutterwave tx_ref)
    amount: int              # minor units actually charged first
    currency: str
    access_code: str | None = None

@dataclass(frozen=True)
class VerifiedCharge:
    provider: str
    transaction_id: str      # provider's id as string (Paystack: reference)
    reference: str           # our reference / tx_ref
    status: str              # "success" | "failed" | "pending"
    amount: int              # minor units
    currency: str
    customer_email: str | None
    card_country: str | None # ISO-2 upper, or None
    paid_at: datetime | None
    raw: dict                # never logged

class ProviderError(Exception): ...  # message safe to show; never contains secrets

class BillingProvider(ABC):
    name: str
    async def initialize_subscription(self, *, tenant_id: str, email: str, tier: str, billing_cycle: str,
                                      currency: str, amount_minor: int | None, reference: str,
                                      callback_url: str) -> CheckoutSession
    async def verify(self, transaction_ref: str) -> VerifiedCharge
    async def cancel(self, subscription_id: str, *, email_token: str | None = None) -> None
    async def get_subscription(self, subscription_id: str) -> dict
    def verify_webhook(self, body: bytes, headers: Mapping[str, str]) -> bool
```
`amount_minor=None` means "the plan's standard price"; a value means a custom first charge (USD upgrade credit).

- `PaystackProvider(db)` delegates: `initialize_subscription` → `PaystackService.initialize_subscription(email, tier, billing_cycle, tenant_id, callback_url)` (rejects `currency != "NGN"` and non-None `amount_minor` with `ProviderError`; the reference is Paystack-generated as today, so `reference` arg is ignored and the returned one is used), `verify` → `verify_transaction` (map `paid_at` string→datetime, `card_country` from `raw["authorization"]["country_code"]` when present), `cancel` → `cancel_subscription(code, email_token)`, `get_subscription`, `verify_webhook` → `verify_webhook_signature(body, headers.get("x-paystack-signature",""))`.
- `registry.get_provider(name: str, db: Session) -> BillingProvider` (unknown ⇒ `ValueError`); `registry.provider_for_currency(currency: Currency, db) -> BillingProvider | None` reads `settings.BILLING_PROVIDER_<CUR>`; `None` when unset, also `None` when it resolves to `flutterwave` but `FLUTTERWAVE_SECRET_KEY` is empty (log a warning once, never the key).

- [ ] **Step 1: Failing tests** — registry: NGN default ⇒ `PaystackProvider`; USD unset ⇒ `None`; USD=`flutterwave` + key set ⇒ `FlutterwaveProvider` (import may be a stub until Task 4: put Task 4's class skeleton in place, raising `NotImplementedError`); USD=`flutterwave` + no key ⇒ `None`. Paystack provider: monkeypatch `PaystackService.initialize_subscription` to return today's dict ⇒ `CheckoutSession(provider="paystack", currency="NGN", access_code=...)`; `currency="USD"` ⇒ `ProviderError`.
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_registry.py tests/billing/test_paystack_provider.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS. Also `poetry run pytest tests/services/test_webhook_charge_success_idempotent.py -q` stays green (nothing in Paystack changed).
- [ ] **Step 5: Commit** `feat(billing): BillingProvider interface, PaystackProvider wrapper, currency→provider registry`

---

### Task 4: `FlutterwaveProvider` (Opus review: money path)

**Files:**
- Modify: `app/services/billing/providers/flutterwave.py`
- Test: `tests/billing/test_flutterwave_provider.py` (all HTTP via `httpx.MockTransport`)

**Interfaces:** `FlutterwaveProvider(db: Session, transport: httpx.AsyncBaseTransport | None = None)`; `name = "flutterwave"`; extra methods used by later tasks:
- `plan_id(tier: str, billing_cycle: str) -> str` from `FLUTTERWAVE_PLAN_<TIER>_<CYCLE>`; missing ⇒ `ProviderError("checkout_unavailable")`.
- `async find_subscription_id(email: str, plan_id: str) -> str | None` — `GET /subscriptions?email=<email>&status=active`, newest whose `plan` == plan_id.
- `async create_plan(name: str, amount_minor: int, interval: str) -> str`, `async list_plans() -> list[dict]` (used by the script, Task 14).

Behaviour pinned:
- Auth header `Authorization: Bearer <FLUTTERWAVE_SECRET_KEY>`; timeouts `httpx.Timeout(connect=5, read=20, write=10, pool=5)`; one retry on connect error / 5xx for GETs only (never retry POST /payments).
- `initialize_subscription`: `POST /payments` JSON `{tx_ref: reference, amount: (amount_minor if given else plan price) / 100 as a decimal string built from integers e.g. "15.00", currency: "USD", redirect_url: callback_url, payment_plan: plan_id, payment_options: "card", customer: {email}, meta: {tenant_id, tier, billing_cycle}, customizations: {title: "Luran"}}` ⇒ `CheckoutSession(provider="flutterwave", authorization_url=data.link, reference=reference, amount=..., currency="USD", access_code=None)`. Currency other than USD ⇒ `ProviderError`.
- `verify(transaction_id)`: `GET /transactions/{id}/verify`; `status "successful"` ⇒ `"success"`, `"failed"` ⇒ `"failed"`, else `"pending"`; amount: convert the decimal amount to cents via `Decimal(str(x)) * 100` and require integral (else `ProviderError`); `card_country` = last whitespace token of `data.card.country` upper-cased when it is 2 letters (sample value `"NIGERIA NG"` ⇒ `"NG"`); `reference = data.tx_ref`; `transaction_id = str(data.id)`.
- `cancel(id)`: `PUT /subscriptions/{id}/cancel`.
- `verify_webhook`: `hmac.compare_digest(headers["verif-hash"], settings.FLUTTERWAVE_WEBHOOK_HASH)`; missing header **or unset hash ⇒ False**.
- Errors: non-2xx ⇒ `ProviderError` with a fixed message (`"Payment provider error"`), status code kept as attribute; the response body, headers and key never go into the message or logs.

- [ ] **Step 1: Failing tests** (names + key assertions):
  - `test_initialize_posts_plan_and_returns_link`: captured request JSON has `payment_plan == "111"`, `currency == "USD"`, `amount == "15.00"`, `tx_ref == ref`, `payment_options == "card"`; result `.authorization_url == "https://checkout.example/abc"`.
  - `test_initialize_custom_first_amount`: `amount_minor=1234` ⇒ request `amount == "12.34"`.
  - `test_verify_maps_success_and_card_country`: payload `amount: 40, currency "USD", card.country "UNITED STATES US"` ⇒ `amount == 4000`, `card_country == "US"`, `status == "success"`.
  - `test_verify_rejects_fractional_cents`: `amount: 40.005` ⇒ `ProviderError`.
  - `test_verify_webhook_constant_time_and_unset_hash`: correct hash ⇒ True; wrong ⇒ False; `FLUTTERWAVE_WEBHOOK_HASH=None` ⇒ False even if header equals `""`.
  - `test_error_message_never_contains_secret`: 401 response whose body echoes the key ⇒ `str(exc)` lacks the key.
  - `test_find_subscription_id_picks_matching_plan`.
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_flutterwave_provider.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(billing): Flutterwave provider (payment plans, standard checkout, verify, cancel, verif-hash)`

---

### Task 5: Plans by currency + my-subscription billing fields

**Files:**
- Modify: `app/schemas/platform_subscription.py` (`PricingPlanResponse`), `app/services/platform_subscription_service.py:514` (`get_pricing_plans(currency: Currency = "NGN")`), `app/api/v1/endpoints/subscription.py` (`/plans`, `/my-subscription`), `app/schemas/subscription.py` (`MySubscriptionResponse`), `app/services/subscription_service.py` (`get_my_subscription`)
- Test: `tests/billing/test_plans_endpoint.py`

**Interfaces / contract (the dashboard reads these exact names):**
- `GET /api/v1/subscription/plans?currency=NGN|USD` — query typed `Literal["NGN","USD"] | None = None`; missing ⇒ NGN; other value ⇒ 422 (FastAPI default).
- `PricingPlanResponse` adds: `currency: str`, `monthly_price: int`, `annual_price: int` (minor units of `currency`), `monthly_price_display: str`, `annual_price_display: str` (via `format_money`), `annual_savings: int` (minor), `checkout_available: bool` (`provider_for_currency(currency) is not None`). Existing `*_kobo`, `*_naira`, `annual_savings_naira`, `annual_discount_percentage` stay and **always carry the NGN values** (old clients); `annual_discount_percentage` is computed from the requested currency (both 16.7).
- `MySubscriptionResponse` adds: `billing_currency: str` (via `tenant_currency`), `billing_provider: str | None`, `billing_currency_locked: bool`, `checkout_available: bool`, `current_plan_price: int | None` (minor, tenant currency, `None` on trial/enterprise).

- [ ] **Step 1: Failing tests** (SQLite `client`; seed plans from `build_plan_rows()`):
  - `test_plans_default_is_ngn`: no param ⇒ every row `currency == "NGN"`, lite `monthly_price == 1_500_000`, `monthly_price_display == "₦15,000"`.
  - `test_plans_usd`: `?currency=USD` ⇒ lite `monthly_price == 1500`, `annual_price == 15000`, growth `monthly_price == 7000`, `monthly_price_display == "$70"`, and lite `monthly_price_kobo == 1_500_000` (NGN field kept).
  - `test_plans_usd_checkout_unavailable_when_unset`: `BILLING_PROVIDER_USD=None` ⇒ `checkout_available is False`; NGN ⇒ True.
  - `test_plans_invalid_currency_422`.
  - `test_my_subscription_legacy_null_currency_is_ngn` (Review Focus 5): tenant with `billing_currency=None` ⇒ `billing_currency == "NGN"`, `billing_currency_locked is False`.
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_plans_endpoint.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS, plus `poetry run pytest tests/api -q -k "subscription or plans"`.
- [ ] **Step 5: Commit** `feat(billing): plans and my-subscription in the tenant's currency`
- [ ] **Step 6 (controller, not implementer):** write the draft contract for plans + checkout into `docs/fe-integration-guide-billing.md` marked "draft — not yet live-captured" and push (early hand-off to the dashboard session).

---

### Task 6: Signup currency hint

**Files:**
- Modify: `app/schemas/auth.py` (`CompanyRegistrationRequest`), `app/services/company_registration_service.py:~114`
- Create: `app/services/billing/currency.py` (`normalize_country`, `currency_for_country`, `has_active_paid_subscription` in this task)
- Test: `tests/billing/test_signup_currency.py`

**Interfaces:**
- Request field `signup_country: str | None = None` with a `field_validator(mode="before")` that normalizes to 2 upper-case ASCII letters, or returns `None` for anything unusable (never raises), mirroring `referral_code`'s leniency. No `pricing_currency` (spec §16). Put the normalizer in `currency.py` as `normalize_country(value: object) -> str | None` so Task 8 reuses it.
- `currency_for_country(country: str | None) -> Currency` — `"NG"` ⇒ NGN, else USD. (Replaces `resolve_signup_currency`; used by signup and by checkout in Task 8.)
- Also in this task: `has_active_paid_subscription(tenant, now) -> bool` (rule in Global Constraints), unit-tested with SimpleNamespace tenants: trial ⇒ False; active lite with ends_at None ⇒ True; active lite cancelled with ends_at in the future ⇒ True; canceled with ends_at in the past ⇒ False; trial_expired ⇒ False; past_due with ends_at None ⇒ True.
- Tenant creation sets `billing_currency=currency_for_country(signup_country)`, `billing_currency_locked_at=None`. The other `Tenant(` creators (`tenant_service.py:115`, platform `test_fixtures.py:98`) are left NULL ⇒ treated as NGN (documented).

- [ ] **Step 1: Failing tests:** `currency_for_country`: `None→USD`, `"NG"→NGN`, `"GB"→USD`. `normalize_country`: `" ng "→"NG"`, `"Nigeria"→None`, `5→None`. The `has_active_paid_subscription` table above. Endpoint (`client`, monkeypatch email sending as the existing registration tests do): registering with `signup_country="ng"` ⇒ tenant `billing_currency == "NGN"`. Registering with `signup_country="Nigeria"` ⇒ same success code as today, and `billing_currency == "USD"`. A request containing `pricing_currency` is rejected by `extra="forbid"` (422), which proves the field does not exist.
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_signup_currency.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS, plus existing registration tests `poetry run pytest tests -q -k register_company`.
- [ ] **Step 5: Commit** `feat(billing): initial billing currency from signup country; soft-lock helper`

---

### Task 7: Settlement core + Paystack hooks (Opus review: money path)

**Files:**
- Create: `app/services/billing/settlement.py`; extend `app/services/billing/currency.py` with `confirm_billing_currency`
- Modify (additive only): `app/services/webhook_handler_service.py` `_handle_charge_success` and `create_transaction` (accept `currency="NGN"`, `provider="paystack"` kwargs, defaults keep today's behaviour)
- Test: `tests/billing/test_settlement.py` (Postgres `db_session`, because of `with_for_update`)

**Interfaces:**
- `period_length(billing_cycle: str) -> timedelta` — monthly 30 days, annual 365 days (matches existing code).
- `USD_GRACE = timedelta(days=3)`.
- `confirm_billing_currency(tenant: Tenant, currency: Currency, now: datetime) -> None` (in `currency.py`) — sets `billing_currency = currency` and `billing_currency_locked_at = now` on every successful charge. The paid charge is the authority (spec §16 soft lock): a lapsed tenant who re-subscribes from abroad moves to USD here.
- `settle_successful_charge(db: Session, transaction: PaymentTransaction, charge: VerifiedCharge, *, actor_name: str) -> UUID | None` — caller holds the row lock and has checked `transaction.status != "success"`. It: sets transaction `status="success"`, `paid_at=charge.paid_at or now`, `customer_email`, `provider_transaction_id=charge.transaction_id`, `channel`; calls `SubscriptionService.upgrade_subscription(tenant_id, tier, billing_cycle)`; for `provider == "flutterwave"` additionally sets `tenant.subscription_starts_at = paid_at` and `tenant.subscription_ends_at = paid_at + period_length + USD_GRACE`; sets `tenant.billing_provider = transaction.provider`; `confirm_billing_currency(tenant, transaction.currency, paid_at)`; adds the `SubscriptionHistory` row (same shape as Paystack's, `changed_by_name=actor_name`); marks promotional grant converted (same try/except as today); creates the referral reward via the existing SAVEPOINT pattern (move `_create_referral_reward`'s body into `settlement.create_referral_reward(db, transaction) -> UUID | None` and have the handler method call it); calls `flag_foreign_card_on_first_naira_charge`. Returns the new reward id; does **not** commit (caller commits then sends `referral_notifications.send_conversion_notices`).
- `flag_foreign_card_on_first_naira_charge(db, tenant_id, transaction, card_country: str | None) -> BillingReviewFlag | None` — only when `transaction.currency == "NGN"`, this is the tenant's earliest successful payment, and `card_country` is a value other than `"NG"`. Insert inside a SAVEPOINT; unique violation ⇒ return None.
- Paystack `_handle_charge_success`: after its existing upgrade, set `tenant.billing_provider = "paystack"`, `confirm_billing_currency(tenant, "NGN", paid_at)`, and the card-country flag with `data.get("authorization", {}).get("country_code")`. Its existing flow, idempotency, history row and referral call stay as they are.

- [ ] **Step 1: Failing tests:**
  - `test_settle_usd_extends_period_and_locks`: flutterwave USD lite monthly, paid_at T ⇒ tenant `subscription_tier "lite"`, `status "active"`, `subscription_ends_at == T + 33 days`, `billing_currency "USD"`, `billing_currency_locked_at == T`, `billing_provider "flutterwave"`, one history row.
  - `test_settlement_moves_lapsed_ngn_tenant_to_usd` (soft lock: an NGN tenant whose plan lapsed pays in USD ⇒ `billing_currency "USD"`, provider `flutterwave`).
  - `test_paystack_first_charge_foreign_card_flags_once`: charge.success with `authorization.country_code "GB"` ⇒ one open flag `card_country "GB"`; a second charge (renewal) ⇒ still one flag; tenant still upgraded (money taken, no cancel).
  - `test_paystack_ng_card_no_flag`, `test_paystack_charge_locks_ngn_and_sets_provider`.
  - `test_referral_reward_from_usd_settlement`: attributed tenant + USD settlement ⇒ `create_reward_for_first_payment` called with the transaction reference (monkeypatch spy), reward is the fixed NGN amount.
  - Existing `tests/services/test_webhook_charge_success_idempotent.py` stays green.
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_settlement.py tests/services/test_webhook_charge_success_idempotent.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS, plus `poetry run pytest tests/referral -q`.
- [ ] **Step 5: Commit** `feat(billing): shared charge settlement, currency lock, foreign-card review flag`

---

### Task 8: Checkout initialize/verify through the provider + USD upgrade credit (Opus review: money path)

**Files:**
- Create: `app/services/billing/upgrade_credit.py`, `app/services/billing/checkout.py`
- Modify: `app/api/v1/endpoints/subscription.py` (`/upgrade/initialize`, `/upgrade/verify`), `app/schemas/payment.py`
- Test: `tests/billing/test_upgrade_credit.py`, `tests/billing/test_checkout_endpoints.py`

**Interfaces:**
- `unused_credit_minor(old_price_minor: int, period_start: datetime, period_end: datetime, now: datetime) -> int` — `old_price_minor * remaining_seconds // total_seconds`, clamped to `[0, old_price_minor]`, integer only.
- `MIN_FIRST_CHARGE_CENTS = 100`; `first_charge_minor(new_price_minor: int, credit_minor: int) -> int = max(new_price_minor - credit_minor, MIN_FIRST_CHARGE_CENTS)`.
- `checkout.start_checkout(db, tenant, user_email, tier, billing_cycle, callback_url, checkout_country: str | None) -> CheckoutSession` — currency (spec §16 soft lock) = `tenant_currency(tenant)` if `has_active_paid_subscription(tenant, now)`, else `currency_for_country(checkout_country)`; provider = `provider_for_currency` (None ⇒ raise `CheckoutUnavailable`); NGN path calls the provider exactly like today (amount from `PaystackService`); USD path builds `reference = f"luran_usd_{tenant_id.hex[:8]}_{uuid4().hex[:12]}"`, and when the tenant is USD + `status == "active"` + a paid tier + `billing_provider == "flutterwave"`, applies `first_charge_minor(new_price, unused_credit_minor(old_price, subscription_starts_at, subscription_starts_at + period_length(cycle), now))`. Persists the pending `PaymentTransaction(currency, provider, amount=session.amount, tier, billing_cycle, customer_email)` via `WebhookHandlerService.create_transaction`. History metadata of the eventual settlement includes `upgrade_credit_minor`.
- `PaymentInitializeRequest` gains `checkout_country: str | None = None` (name agreed with the dashboard) (lenient via `normalize_country`; the dashboard forwards `x-vercel-ip-country` server-side; absent ⇒ USD for a tenant without an active paid subscription). Tests: `test_initialize_trial_ng_country_uses_ngn_paystack`, `test_initialize_trial_no_country_uses_usd`, `test_initialize_active_ngn_tenant_abroad_stays_ngn` (country="GB" ignored while active), `test_initialize_lapsed_ngn_tenant_abroad_gets_usd`.
- Tier rule: keep today's "lower or equal tier ⇒ 400" for active tenants; **allow any paid tier when `subscription_status` is `canceled`/`expired`/`past_due`** (Review Focus 3). Enterprise is refused in this task; Task 12 opens it for tenants with an open enterprise offer.
- `checkout.complete_checkout(db, tenant_id, reference: str, transaction_id: str | None) -> PaymentTransaction` — NGN/Paystack: today's behaviour (verify for UI, webhook settles; do not settle here). Flutterwave: requires `transaction_id`; lock the pending row `with_for_update`; if already success ⇒ return it (idempotent); `provider.verify(transaction_id)`; reject unless `charge.status == "success"`, `charge.reference == reference`, `charge.currency == transaction.currency`, `charge.amount == transaction.amount` ⇒ mark row `failed` with `error_message` (fixed text) and raise `CheckoutMismatch`; else `settle_successful_charge(..., actor_name="Flutterwave checkout")`; then, if the tenant had an older `provider_subscription_id`, `provider.cancel(old_id)` (failure logged, not raised; history notes it) and set `provider_subscription_id = await provider.find_subscription_id(email, plan_id)` (None tolerated; webhook/cancel will look it up later); commit; send referral notices.
- Schemas: `PaymentInitializeResponse.access_code: str | None = None`; add `provider: str`; `amount` doc = minor units of `currency`. `PaymentVerificationRequest` adds `transaction_id: str | None = None` (Flutterwave redirect gives `transaction_id` and `tx_ref`; FE sends `reference=tx_ref`). `PaymentVerificationResponse` adds `provider: str`, `tier: str`, `billing_cycle: str`.
- Errors (`detail` as dict so the FE can switch on `code`): 503 `{"code":"checkout_unavailable","message":"Card checkout in this currency is not available yet. Please contact us."}`; 409 `{"code":"payment_mismatch","message":"This payment does not match the checkout. You have not been upgraded; contact support if you were charged."}`; 502 `{"code":"provider_error","message":"Payment provider error"}`.

- [ ] **Step 1: Failing tests:**
  - credit: half of a 30-day period remaining on 4000 ⇒ 2000; now past end ⇒ 0; now before start ⇒ 4000; `first_charge_minor(7000, 6950) == 100`.
  - `test_initialize_ngn_unchanged`: legacy NULL-currency tenant ⇒ response `currency "NGN"`, `provider "paystack"`, amount 1_500_000 (Paystack mocked at `PaystackService.initialize_subscription`).
  - `test_initialize_usd_disabled_503` (USD unset).
  - `test_initialize_usd_trial_full_price`: request JSON sent to the fake FW transport has `amount "15.00"`, pending row `currency "USD"`, `provider "flutterwave"`, `amount 1500`.
  - `test_initialize_usd_upgrade_applies_credit`: active USD lite monthly started 15 days ago ⇒ professional first charge `4000 - 750 == 3250`.
  - `test_initialize_lower_tier_active_refused`, `test_initialize_lower_tier_after_lapse_allowed`.
  - `test_verify_flutterwave_settles_once`: verify twice ⇒ one history row, tier upgraded, second call returns `status "success"`.
  - `test_verify_rejects_amount_mismatch`, `test_verify_rejects_currency_mismatch`, `test_verify_rejects_tx_ref_mismatch` ⇒ 409 `payment_mismatch`, tier unchanged, row `failed`.
  - `test_verify_other_tenants_reference_403`.
  - `test_upgrade_cancels_old_flutterwave_subscription_after_verify` (cancel called with old id only after successful verify).
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_upgrade_credit.py tests/billing/test_checkout_endpoints.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS, plus `poetry run pytest tests/api/v1/test_subscription_upgrade_direct_removed.py -q`.
- [ ] **Step 5: Commit** `feat(billing): provider-routed checkout, server-side Flutterwave verify, USD upgrade credit`

---

### Task 9: Flutterwave webhook (Opus review: money path)

**Files:**
- Create: `app/services/billing/flutterwave_webhooks.py`
- Modify: `app/api/v1/endpoints/webhooks.py` (new route only; Paystack route untouched)
- Test: `tests/billing/test_flutterwave_webhook.py` (Postgres `pg_client`)

**Interfaces:**
- `POST /api/v1/webhooks/flutterwave`, `dependencies=[Depends(webhook_rate_limit)]`. Header `verif-hash` checked via `FlutterwaveProvider.verify_webhook`; bad/missing ⇒ 401 `{"error":"Invalid signature"}` (no body parsing first). Bad JSON ⇒ 400. Unknown event ⇒ 200 `{"status":"ignored"}`. Processing failure ⇒ rollback and 500 (Flutterwave retries; all handlers idempotent). Response body never echoes payload data.
- `FlutterwaveWebhookService(db, provider)`:
  - `handle(event: str, data: dict) -> dict`.
  - `charge.completed`: take `data.id`; **always** `provider.verify(id)` and use only the verified charge. Idempotency: if a `PaymentTransaction` with (`provider="flutterwave"`, `provider_transaction_id=id`) is `success` ⇒ `already_processed`. Mapping: pending row by `reference == charge.reference` (initial checkout) ⇒ amount/currency checks as in Task 8 then `settle_successful_charge`; else **renewal**: candidate tenants = `billing_provider == "flutterwave"` whose latest successful flutterwave payment `customer_email` equals `charge.customer_email` (case-insensitive); exactly one ⇒ create a new row `reference=f"flw_{id}"`, tier/cycle = tenant's current, `amount=charge.amount`, `currency`, `provider="flutterwave"`, then settle (extends period from this `paid_at`); amount ≠ plan price ⇒ still settle, `logger.error` with tenant id + ids only; zero or several ⇒ `{"status":"skipped"}` + `logger.error` (Review Focus 4). Non-USD currency ⇒ skipped + error. Verified `status == "failed"` on a renewal ⇒ tenant `subscription_status = "past_due"` and `EmailNotificationService.send_payment_failure_notification` (same as Paystack's path; wrap in try/except).
  - `subscription.cancelled`: tenant by `data.customer.email` (same mapping) and `billing_provider == "flutterwave"`; set `subscription_ends_at = subscription_starts_at + period_length(cycle)` if that is in the future, else now; status stays `active` until the lazy expiry in `app/api/deps.py:332` flips it; clear `provider_subscription_id`; history `action="cancellation"`, `changed_by_type="webhook"`, `changed_by_name="Flutterwave Webhook"`. Replay ⇒ no second history row (skip when `provider_subscription_id` already NULL and `subscription_ends_at` set).
  - Event names starting with `chargeback` or `charge.dispute` ⇒ `referral_rewards.record_dispute(db, tenant_id)` for the tenant owning the referenced transaction (mapped by `provider_transaction_id` or `tx_ref`); commit. (Not live-verifiable in sandbox; mark in FE guide/SOP.)

- [ ] **Step 1: Failing tests:** `test_bad_hash_401`, `test_missing_hash_401`, `test_hash_unset_rejects_everything`; `test_initial_charge_settles_and_replay_is_noop` (two deliveries ⇒ one history row, one payment row); `test_webhook_after_redirect_verify_is_noop`; `test_payload_amount_is_ignored_verified_amount_used` (payload says 15, verify says 40 ⇒ mismatch vs pending 1500 ⇒ not settled); `test_renewal_creates_row_and_extends_period`; `test_renewal_ambiguous_email_skipped`; `test_renewal_unknown_email_skipped`; `test_failed_renewal_sets_past_due`; `test_subscription_cancelled_sets_end_of_period_once`; `test_paystack_route_unchanged` (bad Paystack signature still 400).
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_flutterwave_webhook.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(billing): Flutterwave webhook (verif-hash, verified charge.completed, subscription.cancelled)`

---

### Task 10: USD cancel + end-of-period downgrade

**Files:**
- Modify: `app/services/subscription_service.py` (`cancel_subscription`, `downgrade_subscription` — branch at the top for `billing_provider == "flutterwave"`; NGN code below unchanged), `app/api/v1/endpoints/subscription.py`, `app/schemas/subscription.py`
- Test: `tests/billing/test_usd_cancel_downgrade.py`

**Interfaces:**
- `SubscriptionService.cancel_subscription` (already sync) cannot await; add `async def cancel_usd_subscription(self, tenant, reason, user_id, user_email) -> dict` and call it from the endpoint when `tenant.billing_provider == "flutterwave"`. It: resolves the subscription id (`provider_subscription_id` or `find_subscription_id(latest payer email, plan_id)`), calls `provider.cancel`, sets `subscription_ends_at = subscription_starts_at + period_length(cycle)`, keeps status `active`, clears `provider_subscription_id`, writes history (`event_metadata.provider = "flutterwave"`). `immediate` is ignored for USD (always end of period, `refund_eligible=False`). Provider failure ⇒ 502 `provider_error`, nothing changed.
- Downgrade for USD: data-limit validation as today, then `cancel_usd_subscription`, **tier stays** until period end, history `action="downgrade_scheduled"`, `event_metadata.target_tier`. Response (`SubscriptionDowngradeResponse`) adds `effective_at: datetime | None` and `checkout_required: bool` (True for USD: at period end the tenant checks out on the smaller plan); `new_tier` = target; `next_billing_amount` = target price in minor units with new `next_billing_currency: str` (keep `next_billing_amount_kobo` for NGN, `None` for USD).

- [ ] **Step 1: Failing tests:** `test_usd_cancel_calls_provider_and_keeps_access` (ends_at = start+30d, status active, cancel called with id); `test_usd_cancel_provider_error_changes_nothing`; `test_usd_downgrade_is_end_of_period` (tier unchanged, `checkout_required True`, `effective_at` = period end); `test_ngn_downgrade_unchanged` (monkeypatched Paystack; tier changes immediately as today).
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_usd_cancel_downgrade.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(billing): USD cancel stops Flutterwave renewals; USD downgrade at period end`

---

### Task 11: Admin currency override + review flags (Opus review: currency lock/override)

**Files:**
- Modify: `app/services/billing/currency.py` (`override_billing_currency`), `app/api/v1/endpoints/platform/subscriptions.py`, `app/schemas/platform_subscription.py`
- Test: `tests/billing/test_admin_currency.py`

**Interfaces:**
- `async override_billing_currency(db, tenant_id: UUID, new_currency: Currency, reason: str, admin_id: UUID, admin_name: str) -> dict` — same currency ⇒ `ValueError("already")`. If the tenant has a live subscription on a provider of the *other* currency: Paystack ⇒ fetch `email_token` via `get_subscription(code)` and `cancel(code, email_token=...)`; Flutterwave ⇒ `cancel(id)`; then `subscription_ends_at = period end`, status stays active (spec §13: re-subscribe in the new currency at period end). Sets `billing_currency=new`, `billing_currency_locked_at=now` (admin choice is a lock), `billing_provider=None` once the old subscription is cancelled. Writes `SubscriptionHistory(action="currency_override", changed_by_type="platform_admin", reason, event_metadata={"from","to","cancelled_subscription"})` and `EnhancedAuditService.log_action(action_type="billing_currency_override", performed_by_type="platform_admin", ..., target_type="tenant", target_id=tenant_id, metadata={"from","to","reason"})`. Provider failure ⇒ nothing changed, raise.
- Endpoints (super admin, `platform_admin_rate_limit`):
  - `POST /api/v1/platform/subscriptions/{tenant_id}/billing-currency` body `{"currency":"USD","reason":"..."}` (`reason` 3–500 chars) ⇒ 200 `{"tenant_id","billing_currency","billing_currency_locked_at","cancelled_subscription": bool,"subscription_ends_at"}`; 400 `{"code":"currency_unchanged"}`; 502 `provider_error`.
  - `GET /api/v1/platform/subscriptions/billing-flags?status=open|resolved|all` ⇒ list `{id, tenant_id, tenant_name, reason, card_country, status, payment_reference, created_at, reviewed_by, reviewed_at, resolution}`.
  - `POST /api/v1/platform/subscriptions/billing-flags/{flag_id}/resolve` body `{"resolution":"..."}` ⇒ resolved flag; already resolved ⇒ 409.
  - `GET /platform/subscriptions/payments/all` rows gain `provider`.
  - Admin shapes pinned with the dashboard (2026-11-08): `GET /platform/tenants` rows (`TenantListResponse`) and `GET /platform/tenants/{id}` (`TenantResponse`) gain `billing_currency` (via `tenant_currency`, never null) and `billing_provider` (nullable). `GET /platform/subscriptions/{tenant_id}` (`TenantSubscriptionDetailResponse`) gains `billing_currency`, `billing_provider`, `billing_currency_locked` (= `has_active_paid_subscription`) and `revenue_by_currency: dict[str, int]` (minor units of success payments per currency, e.g. `{"NGN": 4500000, "USD": 1500}`). `total_revenue_naira` becomes NGN-only (it summed every currency before). Tests: `test_subscription_details_revenue_by_currency_never_mixed`, `test_tenant_list_has_billing_currency`.

- [ ] **Step 1: Failing tests:** `test_override_requires_super_admin` (tenant token ⇒ 401/403); `test_override_ngn_to_usd_cancels_paystack_end_of_period` (get_subscription + cancel spies, audit row + history row exist); `test_override_without_live_subscription`; `test_override_same_currency_400`; `test_override_provider_failure_changes_nothing`; `test_flags_list_and_resolve`; `test_resolve_twice_409`.
- [ ] **Step 2: Run** `poetry run pytest tests/billing/test_admin_currency.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(billing): admin billing-currency override with audit; non-NG card review flags`

---

### Task 12: Enterprise by member count, on-demand custom plan, card checkout (Opus review: money path)

Owner decision 2026-11-08 ~20:06 (spec §16): NGN enterprise = ₦3,000 (300_000 kobo) per member per month; USD = $3 (300 cents) per member per month; yearly = 10 × monthly in both. Enterprise pays by **card** in both currencies through a **custom provider plan the admin creates on demand in the tenant's currency**. No invoice/transfer flow. The conversation-based NGN calculator is retired from `/enterprise/calculate`; `EnterprisePricingCalculator` code and the `/enterprise/tiers` + `/enterprise/compare` endpoints stay untouched (legacy, unused by the new dashboard).

**Files:**
- Create: `app/services/billing/enterprise.py`, `app/db/models/enterprise_offer.py`
- Modify: `alembic/versions/dc10_dual_currency_billing.py` (unreleased: add the table there, guarded, dropped first on downgrade), `app/db/models/__init__.py`, `app/services/plan_catalog.py` (`ENTERPRISE_NGN_KOBO_PER_MEMBER_MONTH = 300_000`), `app/schemas/pricing.py`, `app/api/v1/endpoints/platform/pricing.py:247`, `app/api/v1/endpoints/platform/subscriptions.py`, `app/services/billing/providers/{base,paystack,flutterwave}.py`, `app/services/billing/checkout.py`
- Test: `tests/billing/test_enterprise.py`

**Interfaces:**
- `enterprise_quote(currency: Currency, members: int, billing_cycle: str) -> dict` ⇒ `{"currency","members","billing_cycle","per_member_monthly": 300_000 | 300,"monthly_total","total": monthly_total if monthly else 10*monthly_total,"total_display": format_money(total, currency)}`.
- `POST /platform/pricing/enterprise/calculate` body `{"members": int>=1, "billing_cycle": "monthly"|"annual", "currency": "NGN"|"USD"}` ⇒ `EnterpriseQuoteResponse`. The old `conversations` body ⇒ 422 (retired).
- `EnterpriseOffer` (table `enterprise_offers`, UUIDMixin+TimestampMixin): `tenant_id` FK CASCADE indexed; `currency String(3)`; `members Integer`; `billing_cycle String(20)`; `amount_minor Integer`; `provider String(20)`; `provider_plan_id String(100)`; `status String(20)` default `"open"` (`open`|`paid`|`void`); `created_by UUID`; `paid_reference String(100) | None`. At most one `open` offer per tenant (creating a new one voids the previous open one).
- `BillingProvider.create_plan(name: str, amount_minor: int, interval: str, currency: Currency) -> str` (abstract; `interval` ∈ monthly/annual). Paystack: `POST /plan {name, amount, interval: "monthly"|"annually", currency: "NGN"}` ⇒ `data.plan_code` (new httpx call inside `PaystackProvider`; `PaystackService` untouched). Flutterwave: existing `create_plan` with `interval` mapped annual⇒`yearly`, USD only.
- `BillingProvider.initialize_subscription` gains optional `plan_id: str | None = None`: when given, the provider charges that plan instead of the tier's configured plan. Paystack with `plan_id`: new direct `POST /transaction/initialize {email, amount, plan: plan_id, reference, callback_url, metadata}` in `PaystackProvider` (reference generated by us, `luran_ent_...`).
- `POST /platform/subscriptions/{tenant_id}/enterprise-offer` (super admin) body `{"members": int>=1, "billing_cycle": "monthly"|"annual", "reason": str}` ⇒ creates the provider plan in `tenant_currency(tenant)` (provider via `provider_for_currency`; None ⇒ 503 `checkout_unavailable`), stores the offer, audit + history (`action="enterprise_offer"`). Response `{offer_id, currency, members, billing_cycle, amount, amount_display, provider, status}`. `GET` same path ⇒ the open offer or 404.
- Checkout: `tier="enterprise"` in `/upgrade/initialize` is allowed **only** when the tenant has an open offer; currency/provider/amount/plan come from the offer (not from `checkout_country`). Settlement (Task 7 function) marks the offer `paid` with `paid_reference` and sets tier `enterprise`. Verify/webhook amount checks compare against the offer amount (pending row carries it).
- `GET /subscription/my-subscription` adds `enterprise_offer: {offer_id, currency, members, billing_cycle, amount, amount_display} | null` so the billing page can show "Pay for your Enterprise plan".

- [ ] **Step 1: Failing tests:** quotes — NGN 25 members monthly ⇒ `total 7_500_000`, display `"₦75,000"`; annual ⇒ `75_000_000`; USD 25 monthly ⇒ `7500`, `"$75"`; annual `75000`; `conversations` body ⇒ 422. Offer — USD tenant ⇒ Flutterwave `create_plan` called with amount 7500 / interval yearly for annual; NGN tenant ⇒ Paystack `/plan` called with amount 7_500_000 interval `annually`; second offer voids the first; non-admin ⇒ 401/403. Checkout — enterprise without offer ⇒ 400; with offer ⇒ pending row amount = offer amount, provider plan id from the offer; settlement marks offer paid and tier enterprise.
- [ ] **Step 2–4:** run `poetry run pytest tests/billing/test_enterprise.py -v` FAIL → implement → PASS; re-run `tests/billing/test_checkout_endpoints.py` and `tests/migrations/test_dc10_dual_currency_billing.py`.
- [ ] **Step 5: Commit** `feat(billing): enterprise by member count in both currencies, on-demand custom plan, card checkout`

---

### Task 13: Revenue and emails grouped by currency

**Files:**
- Modify: `app/services/financial_reporting_service.py`, `app/api/v1/endpoints/platform/financials.py`, `app/services/platform_analytics_service.py:37-127`, `app/services/email_notification_service.py` (:163, :177, :385-443, :512-572)
- Test: `tests/billing/test_revenue_by_currency.py`, `tests/billing/test_email_amounts.py`

**Interfaces:**
- Financial endpoints (`/revenue-breakdown`, `/payment-analytics`, `/financial-summary`, `/subscription-forecast`) take `currency: Literal["NGN","USD"] = "NGN"` and filter payments by `PaymentTransaction.currency` (forecast/MRR: tenants by `tenant_currency` with the matching price column); response `"currency"` echoes the param instead of the hardcoded `"NGN"`. Each also returns `available_currencies: list[str]` (distinct currencies with success payments). Naira and dollars are never summed together.
- `get_revenue_metrics` returns `mrr_by_currency: {"NGN": int_minor, "USD": int_minor}` alongside today's (NGN-only) fields.
- Emails: amounts via `format_money(payment.amount, payment.currency)` in confirmation and payment-failed (this also fixes the kobo-shown-as-naira bug the explorer found: `f"{payment.amount:,.2f}"` printed kobo); templates print `{{ amount }}` only (drop the separate `{{ currency }}` prefix). `_get_plan_price_display` / `_get_plan_renewal_amount_display` take the tenant and use `tenant_currency` + `plan_price_minor`.

- [ ] **Step 1: Failing tests:** one NGN 1_500_000 + one USD 1500 success payment ⇒ `?currency=NGN` total 15,000 naira-equivalent field unchanged in shape, `?currency=USD` total reflects 1500 only, `available_currencies == ["NGN","USD"]`; MRR by currency; rendered confirmation for a USD payment contains `"$15"` and not `"₦"`; NGN 1_500_000 renders `"₦15,000"`.
- [ ] **Step 2–4:** `poetry run pytest tests/billing/test_revenue_by_currency.py tests/billing/test_email_amounts.py -v` FAIL → implement → PASS; then `poetry run pytest tests -q -k "financial or email_notification or analytics"`.
- [ ] **Step 5: Commit** `feat(billing): revenue, MRR and billing emails per currency`

---

### Task 14: Flutterwave plan creation script

**Files:** Create `scripts/create_flutterwave_plans.py`; Test `tests/billing/test_create_flutterwave_plans.py`

**Interfaces:** `async ensure_plans(provider: FlutterwaveProvider) -> dict[str, str]` returning `{"FLUTTERWAVE_PLAN_LITE_MONTHLY": "<id>", ...}` (6 keys). Plan name `"Luran {Display} {Monthly|Yearly} (USD)"`, interval `monthly`/`yearly`, amounts from `build_plan_rows()` USD cents. Existing active plan with the same name, amount and currency ⇒ reused (idempotent); `main()` prints only `KEY=id` lines (plan ids are not secrets), `--dry-run` lists without creating. Reads the key from settings; never prints it.

- [ ] **Step 1:** tests with MockTransport: empty list ⇒ 6 creates; all existing ⇒ 0 creates; one with a different amount ⇒ a new plan created (never mutate an existing plan).
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5: Commit** `chore(billing): idempotent script to create the six USD Flutterwave plans`

---

### Task 15 (controller): migration round trip, live captures, docs, PR

- [ ] Scratch Postgres on a dedicated port (`docker run -d --name luran-dc10-pg -p 55491:5432 -e POSTGRES_PASSWORD=pw -e POSTGRES_DB=dc10 postgres:15`), `alembic upgrade head` → `alembic downgrade of10offerings` → `alembic upgrade head`; `alembic heads` shows one head; spot-check backfill on a seeded tenant with a success payment.
- [ ] `scripts/capture_billing.py` (pattern of `scripts/capture_referral.py`, captures to `docs/fe-integration-captures/billing/`): plans NGN/USD/no-param/invalid, register with `signup_country`, my-subscription, initialize NGN (Paystack sandbox reachable? else fake transport, labelled), initialize USD against the **Flutterwave sandbox** when keys are configured in the running app's env, verify mismatch, Flutterwave webhook bad hash / good hash with a fake provider, admin override, flags, enterprise USD calc, errors (503/409/422). Anything not live-captured is marked inline with why.
- [ ] `docs/fe-integration-guide-billing.md`, `docs/sop/dual_currency_billing.md`, master checklist section; fast checks; push `HEAD:feature/dual-currency-billing`; final Opus review of the branch; PR to `develop` (no attribution); CI green.

## Deferred (not in this plan)

- Tenant currency self-switch: dropped by the owner (spec §16).
