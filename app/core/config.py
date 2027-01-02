import re
from typing import Literal
from urllib.parse import urlsplit

from loguru import logger
from pydantic import EmailStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_postgres_driver(url: str) -> str:
    """Pin a bare ``postgresql://`` URL to the psycopg2 driver.

    This project ships ``psycopg2-binary``. SQLAlchemy 2.1 changed the default
    driver for a bare ``postgresql://`` URL to psycopg (v3), which is not
    installed, so a bare URL breaks under 2.1 while working under 2.0.
    Normalising to ``postgresql+psycopg2://`` keeps the driver deterministic
    across SQLAlchemy versions. Already-qualified URLs (``postgresql+<driver>://``)
    and non-Postgres URLs (sqlite, etc.) are left untouched.
    """
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


# Environments that never serve real payments: they may derive the card-fingerprint key.
_UNDEPLOYED_ENVIRONMENTS = frozenset({"test", "testing", "ci", "dev", "development", "local"})
# A deployed environment that exists to test releases: it may run the Site Builder with the publish-time QA
# gate off (the QA service is its own VM, not built on every stack). Production and anything unrecognised may not.
_STAGING_ENVIRONMENTS = frozenset({"staging", "stage"})
# What an operator may set as SITE_PARTS_HASH (the renderer itself writes 12 hex characters).
_PARTS_HASH_OVERRIDE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


class Settings(BaseSettings):
    # Project Info
    PROJECT_NAME: str = "Luran"
    VERSION: str = "0.1.0"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str

    # Server
    SERVER_HOST: str
    SERVER_PORT: int = 8000
    FRONTEND_URL: str  # Frontend application URL for email links
    CUSTOMER_FRONTEND_URL: str | None = None  # B2C/customer application URL for email links
    FRONTEND_DOC_URL: str  # Documentation/marketing site URL

    # Security
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15  # Short-lived; refresh token handles longevity
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ALGORITHM: str = "HS256"

    # Encryption at rest
    ENCRYPTION_KEY: str = ""
    ENCRYPTION_KEY_PREVIOUS: str = ""
    ENCRYPTION_MIGRATION_MODE: bool = True
    # Pepper for the card-fingerprint HMAC (payment_transactions.card_fingerprint_hash).
    # REQUIRED (>= 32 chars, `openssl rand -hex 32`) everywhere except local dev and tests, where
    # a key is derived from SECRET_KEY. Never change it once payments exist: the card signature
    # is not stored, so old fingerprints cannot be recomputed and same-card fraud flags would
    # only see cards paid after the change.
    CARD_FINGERPRINT_KEY: str = ""

    # CORS — configured exclusively via .env (comma-separated origins)
    BACKEND_CORS_ORIGINS: list[str] = []

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: str | list[str]) -> list[str] | str:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, list | str):
            return v
        raise ValueError(v)

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        """Ensure SECRET_KEY is secure."""
        dangerous_defaults = ["your_secret_key_here", "changeme", "secret"]
        if not v or v.strip() == "" or v in dangerous_defaults:
            raise ValueError("SECRET_KEY must be set. Generate using: openssl rand -hex 32")
        if len(v) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters")
        return v

    @field_validator("OPENAI_API_KEY")
    @classmethod
    def validate_openai_api_key(cls, v: str) -> str:
        """Ensure OPENAI_API_KEY is set."""
        if not v or v.strip() == "":
            raise ValueError(
                "OPENAI_API_KEY required. Get from: https://platform.openai.com/api-keys"
            )
        if not v.startswith("sk-"):
            raise ValueError("OPENAI_API_KEY must start with 'sk-'. Check your API key.")
        return v

    @field_validator("PAYSTACK_SECRET_KEY")
    @classmethod
    def validate_paystack_secret_key(cls, v: str) -> str:
        """Ensure PAYSTACK_SECRET_KEY is set."""
        if not v or v.strip() == "":
            raise ValueError(
                "PAYSTACK_SECRET_KEY required. Get from: https://dashboard.paystack.com/#/settings/developers"
            )
        if not v.startswith("sk_"):
            raise ValueError(
                "PAYSTACK_SECRET_KEY must start with 'sk_' (secret key). Use sk_test_ for testing."
            )
        return v

    @field_validator("FIRST_SUPERUSER_PASSWORD")
    @classmethod
    def validate_platform_admin_password(cls, v: str) -> str:
        """Ensure platform admin initial password meets security requirements."""
        if not v or v.strip() == "":
            raise ValueError("Platform admin password must be set")

        if len(v) < 12:
            raise ValueError("Platform admin password must be at least 12 characters")

        # Reject common weak passwords
        dangerous = [
            "admin",
            "password",
            "changeme",
            "changethis",
            "12345678",
            "admin123",
            "password123",
            "luran",
            "luran123",
        ]
        if v.lower() in dangerous:
            raise ValueError("Platform admin password is too weak. Use a strong, unique password")

        # Require complexity (3 of 4: uppercase, lowercase, digit, special)
        has_upper = any(c.isupper() for c in v)
        has_lower = any(c.islower() for c in v)
        has_digit = any(c.isdigit() for c in v)
        has_special = any(c in "!@#$%^&*()_+-=[]{}|;:,.<>?" for c in v)

        if sum([has_upper, has_lower, has_digit, has_special]) < 3:
            raise ValueError(
                "Password must contain 3 of: uppercase, lowercase, digits, special characters"
            )

        return v

    # Database
    DATABASE_URL: str
    DATABASE_POOL_SIZE: int = 20
    DATABASE_MAX_OVERFLOW: int = 40

    @field_validator("DATABASE_URL")
    @classmethod
    def _pin_postgres_driver(cls, v: str) -> str:
        return normalize_postgres_driver(v)

    # Redis
    REDIS_URL: str

    # Agent Caller — escalation push (FCM HTTP v1)
    FIREBASE_CREDENTIALS_JSON: str = ""
    AGENT_ALERT_ENABLED: bool = True
    AGENT_ALERT_WAIT_SECONDS: int = 90
    AGENT_ALERT_ANDROID_CHANNEL_ID: str = "luran_escalation"

    # Qdrant Vector Database
    QDRANT_URL: str
    QDRANT_API_KEY: str | None = None
    QDRANT_COLLECTION_NAME: str

    # OpenAI
    OPENAI_API_KEY: str
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"  # 3K RPM, $0.00002/1K tokens
    OPENAI_LLM_MODEL: str = "gpt-6-luna"  # reasoning model; $0.10/1M in, $0.50/1M out
    # reasoning_effort for gpt-6/reasoning models: none|low|medium|high|xhigh.
    # Ignored for non-reasoning models (e.g. gpt-4o-mini). Tool-routing forces "none".
    # "medium" since 2026-11-18: at "low" the model does not choose a reply language for a one-line
    # answer (docs/sop/reply_in_customer_language.md). Costs about +27% per chat call.
    OPENAI_REASONING_EFFORT: str = "medium"
    # The knowledge writer keeps "low": its 16,000-token ceiling is sized for low reasoning.
    KB_WRITER_REASONING_EFFORT: str = "low"

    EMBEDDING_DIMENSION: int = 1536  # text-embedding-3-small produces 1536-dim vectors

    # Email (optional)
    SMTP_TLS: bool = True
    SMTP_PORT: int = 587
    SMTP_HOST: str | None = None
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    EMAILS_FROM_EMAIL: EmailStr | None = None
    EMAILS_FROM_NAME: str | None = None

    # Admin
    FIRST_SUPERUSER_EMAIL: EmailStr
    FIRST_SUPERUSER_PASSWORD: str

    # Cloudinary (Image Upload Service)
    CLOUDINARY_CLOUD_NAME: str | None = None
    CLOUDINARY_API_KEY: str | None = None
    CLOUDINARY_API_SECRET: str | None = None
    CLOUDINARY_FOLDER: str = "luran/widget_logos"
    CLOUDINARY_PLATFORM_EMAIL_FOLDER: str = "luran/platform_email_images"
    CLOUDINARY_CHAT_FOLDER: str = "luran/chat_images"
    CLOUDINARY_OFFERINGS_FOLDER: str = "luran/offerings"
    CLOUDINARY_SITES_FOLDER: str = "luran/sites"

    # Chat attachment retention (screen recording spec SR-D5) + video limits (SR-D10)
    ATTACHMENT_RETENTION_DAYS: int = 30
    ATTACHMENT_RETENTION_ENABLED: bool = True

    SCREEN_RECORDING_MAX_SECONDS: int = 60
    SCREEN_RECORDING_MAX_BYTES: int = 52_428_800

    # Explore feed events (impressions/taps). Kill switch, default ON: set false + restart to disable.
    EXPLORE_EVENTS_ENABLED: bool = True
    # Explore reactions (and later interaction signals). Kill switch, default ON: false disables.
    EXPLORE_INTERACTIONS_ENABLED: bool = True

    # /chat/upload and /chat/video/* historically identified the customer by session_id
    # alone. A supplied user_identifier is always verified; flip this once every customer
    # client sends one to make it mandatory (see docs/sop/customer_credential_hardening.md).
    CHAT_MEDIA_REQUIRE_CUSTOMER_CREDENTIAL: bool = False

    # Paystack Payment Gateway
    PAYSTACK_SECRET_KEY: str
    PAYSTACK_PUBLIC_KEY: str | None = None
    PAYSTACK_PLAN_LITE_MONTHLY: str | None = None
    PAYSTACK_PLAN_LITE_ANNUAL: str | None = None
    PAYSTACK_PLAN_PROFESSIONAL_MONTHLY: str | None = None
    PAYSTACK_PLAN_PROFESSIONAL_ANNUAL: str | None = None
    PAYSTACK_PLAN_GROWTH_MONTHLY: str | None = None
    PAYSTACK_PLAN_GROWTH_ANNUAL: str | None = None
    # DEPRECATED: Paystack uses PAYSTACK_SECRET_KEY for webhook verification
    # See: https://paystack.com/docs/payments/webhooks/#verify-webhook-signature
    PAYSTACK_WEBHOOK_SECRET: str | None = None  # Not used - kept for backwards compatibility
    PAYSTACK_BASE_URL: str = "https://api.paystack.co"

    # Dual-currency billing: which provider charges each currency.
    # NGN defaults to Paystack; USD is off (None) until a provider is configured.
    BILLING_PROVIDER_NGN: Literal["paystack", "flutterwave"] = "paystack"
    BILLING_PROVIDER_USD: Literal["paystack", "flutterwave"] | None = None

    @field_validator("BILLING_PROVIDER_USD", mode="before")
    @classmethod
    def _blank_usd_provider_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    # Flutterwave (USD billing). All optional so the app boots without them.
    FLUTTERWAVE_SECRET_KEY: str | None = None
    FLUTTERWAVE_PUBLIC_KEY: str | None = None
    FLUTTERWAVE_ENCRYPTION_KEY: str | None = None
    # Secret we choose; also entered in the Flutterwave dashboard (verif-hash header).
    FLUTTERWAVE_WEBHOOK_HASH: str | None = None
    FLUTTERWAVE_BASE_URL: str = "https://api.flutterwave.com/v3"
    FLUTTERWAVE_PLAN_LITE_MONTHLY: str | None = None
    FLUTTERWAVE_PLAN_LITE_ANNUAL: str | None = None
    FLUTTERWAVE_PLAN_PROFESSIONAL_MONTHLY: str | None = None
    FLUTTERWAVE_PLAN_PROFESSIONAL_ANNUAL: str | None = None
    FLUTTERWAVE_PLAN_GROWTH_MONTHLY: str | None = None
    FLUTTERWAVE_PLAN_GROWTH_ANNUAL: str | None = None

    # Marketer referral program (see docs/superpowers/specs/2026-10-28-referral-program-design.md).
    # Reward/hold/window can be overridden at runtime by admins (referral_config table).
    # One reward per referred tenant, integer kobo (NGN).
    REFERRAL_REWARD_KOBO: int = 500_000
    # Days a reward waits after the first payment before it is payable.
    REFERRAL_HOLD_DAYS: int = 7
    # The first payment must land within this many days of signup.
    REFERRAL_COMMISSION_WINDOW_DAYS: int = 90
    # Lifetime of the first-party attribution cookie (luran_ref).
    REFERRAL_COOKIE_DAYS: int = 30
    # "manual": an admin pays outside and records the bank reference; "paystack": Paystack Transfers.
    REFERRAL_PAYOUT_PROVIDER: Literal["paystack", "manual"] = "manual"
    # Marketer links are <base>/register?ref=<code>.
    REFERRAL_LINK_BASE_URL: str = "https://luranai.com"

    # Backup Configuration (for database backups)
    ENABLE_CLOUD_BACKUP: bool = False
    CLOUD_PROVIDER: str | None = None
    GDRIVE_FOLDER: str | None = None
    RETENTION_DAYS: int = 30

    # Production Server
    API_WORKERS: int = 4
    LOG_LEVEL: str = "info"
    LOG_TO_FILE: bool = True
    LOG_FILE_PATH: str = "logs/app.log"
    LOG_FILE_ROTATION_MB: int = 10
    LOG_FILE_RETENTION_DAYS: int = 14
    LOG_FILE_COMPRESSION: str = "zip"

    # Database connection pooling enhancements
    DATABASE_POOL_RECYCLE: int = 3600
    DATABASE_POOL_PRE_PING: bool = True

    # Security Headers
    ENABLE_HSTS: bool = False

    # Rate limiter resiliency controls
    RATE_LIMIT_FAIL_OPEN: bool = True
    RATE_LIMIT_ERROR_LOG_COOLDOWN_SECONDS: int = 60

    # Quote emailed to the visitor who asked for it (see docs/sop/sales_quote_visitor_email.md).
    # The visitor typed the address into a public chat, so each send is capped. The two Redis
    # limiters read their numbers at start-up (restart to change); the DB counts read them live.
    QUOTE_VISITOR_EMAIL_ENABLED: bool = True
    QUOTE_VISITOR_EMAIL_TENANT_DAILY_CAP: int = 50
    QUOTE_VISITOR_EMAIL_RECIPIENT_CAP_24H: int = 3
    QUOTE_VISITOR_EMAIL_SESSION_CAP_24H: int = 3
    QUOTE_VISITOR_EMAIL_IP_CAP_24H: int = 10

    # Site Builder (docs/superpowers/specs/2026-12-18-site-builder-design.md). Ships dark: the
    # tenant API answers 503 `site_builder_disabled` until staging/prod switch it on in their env
    # file; switching it off again is the kill switch. `SITES_BASE_DOMAIN` is the registrable domain
    # sites are served from (decision O1, not bought yet); empty = no public URL is reported.
    SITE_BUILDER_ENABLED: bool = False
    # --- Site Builder public API (the renderer's read side) --------------------------------------
    # The renderer authenticates with `X-Renderer-Key`; up to two comma-separated keys are accepted
    # so a key can be rotated by overlap. Empty = nobody can call the public API (every call 401).
    SITE_RENDERER_KEYS: str = ""
    SITE_RENDERER_RATE_PER_MINUTE: int = 600
    # Tenant ids (comma separated) that staff have vetted to use well-known brand names in a site's
    # identity (an authorised agent, a genuine reseller). Everyone else is refused by the brand check.
    SITE_BRAND_EXEMPT_TENANTS: str = ""
    # Abuse gates. A tenant may publish this many times a day (a site cannot be flipped on and off to
    # dodge review); a visitor may file this many abuse reports an hour (and a site gets at most
    # `SITE_REPORT_PER_SITE_PER_DAY` per day, so a flood cannot drown the staff queue).
    SITE_PUBLISH_PER_DAY: int = 40
    SITE_REPORT_IP_PER_HOUR: int = 5
    SITE_REPORT_PER_SITE_PER_DAY: int = 50
    # The publish-time QA gate (luran-sites docs/qa/service.md). `off` = not consulted (the default
    # while the QA worker is not deployed); `enforce` = a publish needs a passing report, and an
    # unreachable worker refuses the publish (never "passed"). The URL and token wire the real client.
    SITE_QA_GATE: str = "off"
    # The parts-runtime build a published chat-built site is pinned to (`/_luran/parts.<hash>.js`).
    # Normally LEFT EMPTY: the API then asks the deployed renderer which build it serves
    # (`app/site_builder/parts_runtime.py`: `/parts/manifest.json` on `SITE_RENDERER_PARTS_MANIFEST_URL`,
    # or on the origin of `SITE_RENDERER_REVALIDATE_URL` when that is empty), so a renderer deploy needs
    # no env change. A value set here WINS over the renderer (an emergency pin, or a stack with no
    # reachable renderer) and keeps winning after the renderer moves on. With no value and no readable
    # renderer, a publish is refused (503 `parts_runtime_unavailable`) outside dev and test.
    SITE_PARTS_HASH: str = ""
    SITE_RENDERER_PARTS_MANIFEST_URL: str = ""
    SITE_QA_URL: str = ""
    SITE_QA_TOKEN: str = ""
    # How long one QA call may take (the worker's own job timeout is 60 s: always wait longer), and
    # how many tries a publish gets when the worker answers "queue full" (429) or "timed out" (504).
    SITE_QA_TIMEOUT_SECONDS: int = 75
    SITE_QA_MAX_ATTEMPTS: int = 3
    # Public form submits (luran-sites docs/public-api.md section 4): per hashed visitor address per
    # site (a minute and a day) and per form per day.
    SITE_FORM_IP_PER_MINUTE: int = 5
    SITE_FORM_IP_PER_DAY: int = 30
    SITE_FORM_COLLECTION_PER_DAY: int = 200
    # Site checkout (tenants' own Paystack keys). Creating a checkout calls Paystack with the tenant's
    # key, so it is limited per visitor address and per site; a site also stops taking new checkouts
    # while it has this many unpaid ones in the last 24 hours (a flood of junk orders).
    # Saving payment keys makes a call to Paystack with whatever key was typed, so it is limited per tenant
    # (otherwise a signed-in admin could use it to test stolen keys).
    SITE_PAYMENT_KEYS_PER_HOUR: int = 10
    SITE_CHECKOUT_IP_PER_MINUTE: int = 6
    SITE_CHECKOUT_SITE_PER_MINUTE: int = 30
    # The quote (the total the checkout page shows) stores nothing and calls nobody, so it is allowed
    # more often; limited because it says whether a discount code is good.
    SITE_CHECKOUT_QUOTE_IP_PER_MINUTE: int = 30
    SITE_CHECKOUT_QUOTE_SITE_PER_MINUTE: int = 300
    # Unpaid orders one visitor (hashed address) may have open on a site within the last hour. Per visitor,
    # never shop-wide: a shop-wide quota would let one abuser lock every real buyer out.
    SITE_CHECKOUT_MAX_PENDING_PER_VISITOR: int = 10
    # A high shop-wide backstop on unpaid orders in the last hour. Once past it the shop does NOT close:
    # only visitors who already hold SITE_CHECKOUT_BACKSTOP_VISITOR_CAP unpaid orders are refused, so a
    # flood of junk cannot lock real buyers out. Counted in the database, so it holds when Redis is down.
    SITE_CHECKOUT_BACKSTOP_PENDING_PER_HOUR: int = 300
    SITE_CHECKOUT_BACKSTOP_VISITOR_CAP: int = 2
    # How long the same `Idempotency-Key` returns the same order (a double-clicked cart makes one order).
    SITE_CHECKOUT_IDEMPOTENCY_HOURS: int = 24
    # The buyer's return page reads the order (and re-verifies it with Paystack at most every
    # SITE_CHECKOUT_RETURN_MIN_INTERVAL_S seconds per order, so it cannot be used to hammer the
    # tenant's Paystack account).
    SITE_CHECKOUT_RETURN_IP_PER_MINUTE: int = 30
    SITE_CHECKOUT_RETURN_MIN_INTERVAL_S: int = 5
    SITE_CHECKOUT_WEBHOOK_IP_PER_MINUTE: int = 120
    # Where Paystack sends the buyer after paying. `{host}` is the secure host the checkout was made on
    # (`app/site_builder/secure_hosts.py`), which the renderer serves at `/_luran/checkout/return`.
    SITE_CHECKOUT_CALLBACK_TEMPLATE: str = "https://{host}/_luran/checkout/return"
    # A pending order is re-verified every poll (2 minutes) for this long, then marked expired.
    SITE_CHECKOUT_PENDING_TTL_HOURS: int = 24
    # Order emails and the private tracking link (docs/sop/site_order_stages.md). How long a link works.
    SITE_ORDER_LINK_DAYS: int = 90
    # Off: order emails queue but nothing sends. Turn on only once the renderer serves `/_luran/order`.
    SITE_ORDER_EMAILS_ENABLED: bool = False
    # Emails one site may have sent in any 24 hours; the rest wait (Luran's mail server is shared).
    SITE_ORDER_EMAILS_PER_SITE_PER_DAY: int = 200
    # Buyer sign-in by emailed link on a site's secure address. Off: its routes answer
    # `sign_in_unavailable`, a site's "buyers must sign in" is ignored and nothing is sent.
    SITE_SIGN_IN_ENABLED: bool = False
    # Keys the hashes of buyers' addresses (`openssl rand -hex 32`). Required, at least 32 characters,
    # to switch sign-in on outside dev and test. Set once and NEVER change it: the hashes are how
    # accounts and orders are found.
    SITE_BUYER_EMAIL_PEPPER: str = ""
    # For addresses with no account or paid order on the site, over all sites in 24 hours: the request
    # count past which they get nothing, and the most such mails actually sent.
    SITE_SIGN_IN_PLATFORM_DAILY: int = 500
    # Sign-in requests one visitor may make for ONE site in 24 hours; over it the answer is 429.
    SITE_SIGN_IN_VISITOR_SITE_DAILY: int = 100
    # Sign-in requests one visitor (a client address, which a mobile network shares) may make in 24
    # hours, over all sites. Any address counts; over it the answer is 429.
    SITE_SIGN_IN_VISITOR_DAILY: int = 1000
    # Of those, how many may still send mail once the visitor asks for an address with no account or
    # paid order on the site; over it such an address quietly gets nothing.
    SITE_SIGN_IN_VISITOR_UNKNOWN_DAILY: int = 100
    # Sign-in mails actually sent in 24 hours, to known buyers too: the sender skips what is over.
    SITE_SIGN_IN_SITE_DAILY_SENDS: int = 500
    SITE_SIGN_IN_PLATFORM_DAILY_SENDS: int = 1500
    # One visitor may use at most this percentage of a form's daily allowance, so a rival cannot use
    # the whole day up from a handful of addresses.
    SITE_FORM_VISITOR_SHARE_PERCENT: int = 10
    # The renderer signs the moment a visitor was shown a form (`startedAt` = `<epoch seconds>.<mac>`,
    # luran-sites docs/public-api.md section 4). `monitor` (default): a valid signed value is trusted
    # for the minimum-fill-time rule, anything else keeps the old advisory behaviour and is only
    # logged. `enforce`: only a valid, fresh, signed value counts as a person; a missing, unsigned,
    # tampered, future-dated or too-old value is treated like a too-fast submit (the same silent 202).
    # Flip to `enforce` only after the renderer that signs is deployed (docs/sop/site_builder_form_signed_started_at.md).
    SITE_FORM_STARTED_AT_MODE: Literal["monitor", "enforce"] = "monitor"
    # 2 h: a signed value is reusable by any client until it expires (it is a speed bump, not a one-use
    # token), so the window is kept short. The renderer's form refreshes its value after 1 h.
    SITE_FORM_STARTED_AT_MAX_AGE_S: int = 7_200
    # Where the API purges the renderer's cache after a publish or a data change, and the shared
    # secret it sends (`Authorization: Bearer`). Empty URL = purges are skipped (the renderer's own
    # 60 s cache still self-heals).
    SITE_RENDERER_REVALIDATE_URL: str = ""
    SITE_RENDERER_REVALIDATE_SECRET: str = ""
    # Ed25519 private key (PEM, `\n` escapes allowed) that signs preview tokens, and its key id.
    # The renderer holds only the public half. Empty = preview tokens answer 503.
    SITE_PREVIEW_PRIVATE_KEY: str = ""
    SITE_PREVIEW_KEY_ID: str = "k1"
    SITE_PREVIEW_TTL_SECONDS: int = 900  # at most 1800 (30 minutes)
    # A published site stays online this long after its tenant loses the right to publish.
    SITE_PLAN_GRACE_DAYS: int = 14
    # A published site's address may be changed at any time (docs/sop/site-builder-address-rename.md). The old
    # address keeps redirecting to the new one for this many days, then is released to everyone. 0 = no redirect.
    SITE_ADDRESS_ALIAS_DAYS: int = 90
    # At most this many address changes per site in 24 hours once the site has been published.
    SITE_ADDRESS_CHANGES_PER_DAY: int = 3
    # At most this many redirecting old addresses per site; past it the oldest is released.
    SITE_ADDRESS_ALIASES_MAX: int = 5
    # --- Custom domains (docs/sop/site-custom-domains-tls.md) ---------------------------------------
    # Where a tenant's CNAME must point (a hostname under our control whose A record is the edge) and
    # the edge's addresses for an apex domain (A/AAAA, or an ALIAS that flattens to them), comma
    # separated. Empty target = the domain endpoints answer 503 `custom_domains_unavailable`.
    SITE_DOMAIN_CNAME_TARGET: str = ""
    SITE_DOMAIN_EDGE_IPS: str = ""
    # Public DNS servers asked for the proof and routing records (never the system resolver, which
    # can see internal names). Per-query timeout and the total time one check may take, in seconds.
    SITE_DOMAIN_RESOLVERS: str = "1.1.1.1,8.8.8.8,9.9.9.9"
    SITE_DOMAIN_DNS_TIMEOUT_S: float = 2.0
    SITE_DOMAIN_DNS_LIFETIME_S: float = 6.0
    # Domains we never bind for a tenant, besides the sites domain and Luran's own app hosts (comma
    # separated, each matches itself and its subdomains).
    SITE_DOMAIN_RESERVED: str = "luranai.com,luran.ai,beyrictech.com"
    # Claims: at most this many live (not removed) per tenant; an unproven claim lapses after this
    # many days; checks are limited per user per hour and per claim by a cooldown (seconds).
    SITE_DOMAIN_MAX_PER_TENANT: int = 10
    SITE_DOMAIN_CLAIM_TTL_DAYS: int = 7
    SITE_DOMAIN_ADD_PER_HOUR: int = 20
    SITE_DOMAIN_CHECK_PER_HOUR: int = 60
    SITE_DOMAIN_CHECK_COOLDOWN_S: int = 10
    # After a served domain is removed, only its former tenant may claim it again; this long (0 =
    # for good, like a published address; an explicit choice, the default is finite so a sold or
    # expired domain does not lock its next owner out for ever). A site that was taken down
    # (suspended) or had a report actioned holds the domain for everyone, with no end, until staff
    # clear the hold. A hold created because the proof lapsed always ends: after this many days, or
    # `SITE_DOMAIN_LAPSE_HOLD_DAYS` when the setting above is 0.
    SITE_DOMAIN_RETIRE_HOLD_DAYS: int = 60
    SITE_DOMAIN_LAPSE_HOLD_DAYS: int = 60
    # One check holds no database lock while it talks to DNS or the edge; this caps how long it may
    # wait for them in total (seconds), and how many a tenant may have running at once per process.
    SITE_DOMAIN_CHECK_BUDGET_S: float = 8.0
    SITE_DOMAIN_CHECKS_IN_FLIGHT_PER_TENANT: int = 2
    # The ownership proof (the TXT record) must stay in place. A domain whose proof has been missing
    # this many days stops being served (its owner may have lost the domain).
    SITE_DOMAIN_PROOF_GRACE_DAYS: int = 7
    # Shared secret(s) the edge sends to the TLS "ask" endpoint (up to two, each at least 32
    # characters, so one can be rotated by overlap). Empty = the ask endpoint answers 404 to all.
    SITE_DOMAIN_ASK_KEYS: str = ""
    # Our own edge (`host:port`) the TLS probe connects to, with the domain as SNI, to see that a
    # certificate is being served. Never the tenant's host. Empty = a verified domain stays in
    # `pending_tls` until the edge reports otherwise.
    SITE_DOMAIN_TLS_PROBE_ADDRESS: str = ""
    SITE_DOMAIN_TLS_TIMEOUT_S: float = 10.0
    # Where a brief's images may come from: Luran's own Cloudinary account (CLOUDINARY_CLOUD_NAME,
    # which is where owner uploads and offering photos live) plus these extra hosts (the
    # illustration set), comma separated. A brief image on any other host is refused: it would be a
    # tracking pixel or a hotlink on every visitor's page.
    SITE_BUILDER_IMAGE_HOSTS: str = ""
    SITES_BASE_DOMAIN: str = ""
    # Generation (B2). Model, provider and reasoning effort are chosen PER TASK here, never in code:
    # an empty model falls back to OPENAI_LLM_MODEL, so switching the whole feature to another
    # model is one env var. Providers: "openai" (live); "anthropic" is wired as a slot and refuses to
    # run until its client is enabled. Prices (USD per 1M tokens) come from SITE_BUILDER_PRICING_JSON,
    # e.g. {"model-id": [0.10, 0.50]} (input, output); a model with no price is recorded at cost 0 and
    # flagged `cost_unknown` on the job so the platform cost view cannot silently under-report.
    SITE_BUILDER_GENERATE_PROVIDER: str = "openai"
    SITE_BUILDER_GENERATE_MODEL: str = ""
    SITE_BUILDER_GENERATE_EFFORT: str = "low"
    SITE_BUILDER_REPAIR_MODEL: str = ""  # schema/lint repair turns; empty = the generate model
    SITE_BUILDER_REPAIR_EFFORT: str = "low"
    SITE_BUILDER_MAX_OUTPUT_TOKENS: int = 20000
    SITE_BUILDER_MAX_REPAIRS: int = 2
    SITE_BUILDER_PRICING_JSON: str = ""
    # Dedicated arq queue and worker (`arq app.workers.site_builder.WorkerSettings`): a slow model
    # call must never sit in front of chat or WhatsApp jobs on the default queue.
    SITE_BUILDER_QUEUE_NAME: str = "luran:site-builder"
    SITE_BUILDER_JOB_TIMEOUT_S: int = (
        960  # a build thinks first: 64k output tokens can take minutes
    )
    SITE_BUILDER_WORKER_CONCURRENCY: int = 4
    # A tenant whose generations keep failing for reasons its own brief caused (output that would not
    # validate, claims the brief does not support) is paused for the month after this many, so a
    # crafted brief cannot burn tokens in a loop. Failures that are ours (provider down, timeout) do
    # not count.
    SITE_BUILDER_MONTHLY_FAILED_JOBS_CAP: int = 10
    # A job still `running` this long after it started is declared lost (worker killed mid-run).
    SITE_BUILDER_STALLED_JOB_S: int = 1300
    # One model call may take at most this long (no automatic retry: a retry could double the spend).
    # The generator stops starting calls early enough that the last one ends before the job timeout.
    SITE_BUILDER_CALL_TIMEOUT_S: int = (
        300  # also the SDK's idle limit: Sonnet 5.6 is silent while it thinks
    )
    # AI chat edits (B3) run inside the request, so they get a short budget of their own.
    SITE_BUILDER_EDIT_MODEL: str = ""  # empty = the generate model
    SITE_BUILDER_EDIT_EFFORT: str = "low"
    SITE_BUILDER_EDIT_MAX_OUTPUT_TOKENS: int = 6000
    SITE_BUILDER_EDIT_CALL_TIMEOUT_S: int = 45
    SITE_BUILDER_EDIT_MAX_REPAIRS: int = 1
    # An AI edit holds one API thread for up to ~100 s while the model answers, so how many may run
    # at once is capped per tenant and for the whole API (the pool is 40 threads). Rows older than
    # the window are ignored (a crashed request must not block a tenant forever).
    SITE_BUILDER_EDIT_MAX_INFLIGHT_PER_TENANT: int = 2
    SITE_BUILDER_EDIT_MAX_INFLIGHT_GLOBAL: int = 12
    SITE_BUILDER_EDIT_INFLIGHT_WINDOW_S: int = 180
    # Edits that spent tokens without changing the site: failed (the model's ops could not be applied)
    # and declined (unsupported, clarify, no change). Both are free for the tenant, so both are capped.
    SITE_BUILDER_MONTHLY_FAILED_EDITS_CAP: int = 30
    SITE_BUILDER_MONTHLY_DECLINED_EDITS_CAP: int = 200
    # Chat-first builder credits: one credit is this many US dollars of measured model cost (a job
    # costs ceil(cost_usd / SITE_CREDIT_USD) credits; a failed job costs none). The per-plan monthly
    # allowances are `max_site_credits_per_month`. Set from the model comparison (owner's call).
    SITE_CREDIT_USD: float = 0.01
    # AI pictures for image slots. ON by default: a build paints its key pictures (the hero and the main
    # sections) within the plan's `max_site_ai_images_per_month` and the credit allowance, and the owner can
    # make or redo one from the editor. Set `SITE_AI_IMAGES_ENABLED=false` to switch it all off (the sites
    # then show designed fallback art). `SITE_AI_IMAGE_COST_USD` is what one picture is recorded as costing
    # (the credit price follows from it). The default model is OpenAI `gpt-image-2.6-flare`
    # (`gpt-image-1` was shut down on 2026-10-23); its price per picture is the output tokens at USD 30 per
    # million: about USD 0.034 for a medium 1536x1024 picture, so USD 0.04 covers it and the prompt.
    SITE_AI_IMAGES_ENABLED: bool = True
    SITE_AI_IMAGE_PROVIDER: str = "openai"
    SITE_AI_IMAGE_MODEL: str = "gpt-image-2.6-flare"
    SITE_AI_IMAGE_SIZE: str = "1536x1024"
    SITE_AI_IMAGE_QUALITY: str = "medium"
    SITE_AI_IMAGE_COST_USD: float = 0.04
    # Pictures made while a site is built: at most this many (hero first), never more than half of the
    # plan's monthly pictures (at least one), generated this many at a time.
    SITE_AI_BUILD_IMAGES_MAX: int = 6
    SITE_AI_BUILD_IMAGE_WORKERS: int = 3
    # Stop making pictures once the build has used this much of its time budget (seconds).
    SITE_AI_BUILD_IMAGES_TIME_BUDGET_S: int = 150
    # An edit that adds or re-describes picture slots paints the empty ones too, but fewer than a build.
    SITE_AI_EDIT_IMAGES_MAX: int = 4
    # Free stock photos: ON by default but inert until a provider key is set. Providers, tried in this
    # order: Pixabay (`PIXABAY_API_KEY`, free at pixabay.com/api/docs; its photos are downloaded to our image
    # store and need no visitor-facing credit) then Unsplash (`UNSPLASH_ACCESS_KEY`), which is OFF unless
    # `SITE_STOCK_UNSPLASH_ENABLED` is true: its API terms require a visible photographer credit and a hotlinked
    # picture, and the product shows no photo credit. Turning it on REQUIRES showing the credit again (see
    # docs/sop/site-builder-pictures-edit-stock.md). A stock photo costs no AI picture and no credits.
    SITE_STOCK_PHOTOS_ENABLED: bool = True
    SITE_STOCK_UNSPLASH_ENABLED: bool = False
    # Unsplash app credentials (all optional, empty = off). Only the access key is used: search and hotlinking
    # need no secret. `UNSPLASH_SECRET_KEY` and `UNSPLASH_APP_ID` are read into settings for the day Unsplash's
    # production approval or OAuth needs them; nothing uses them today and they are never logged.
    UNSPLASH_ACCESS_KEY: str = ""
    UNSPLASH_SECRET_KEY: str = ""
    UNSPLASH_APP_ID: str = ""
    PIXABAY_API_KEY: str = ""
    SITE_STOCK_PHOTOS_MAX_PER_EDIT: int = 6
    # Customer uploads into a project (stream S4): one file's size and how many a project may keep.
    SITE_UPLOAD_MAX_MB: int = 10
    SITE_UPLOAD_MAX_PER_PROJECT: int = 100
    # Pictures the owner attaches in the chat (the builder AI looks at them). Private: stored in our own
    # database, never on a public URL. One file's size, how many go with one message, the longest edge kept
    # (a stored copy; the model gets at most `MODEL_EDGE`), and how many a tenant may hold sent or unsent.
    SITE_CHAT_IMAGES_ENABLED: bool = True
    SITE_CHAT_IMAGE_MAX_MB: int = 5
    SITE_CHAT_IMAGES_MAX_PER_MESSAGE: int = 4
    SITE_CHAT_IMAGE_STORE_EDGE: int = 2000
    SITE_CHAT_IMAGE_MODEL_EDGE: int = 1568
    SITE_CHAT_IMAGES_MAX_PER_TENANT: int = 300
    # Pictures uploaded but never sent are deleted after this many hours.
    SITE_CHAT_IMAGE_ORPHAN_HOURS: int = 24
    ANTHROPIC_API_KEY: str | None = None

    # Chat-first bundle engine (stream S3, `app/site_builder/engine/`). The provider follows the model
    # name (`claude-*` is Anthropic, anything else OpenAI). Owner decision 2026-12-24: Sonnet 5.6 does
    # every engine task (build, edit, repair, design direction, project memory); see
    # docs/sop/site-builder-design-quality.md. Sonnet 5.6 always thinks (it cannot be turned off) and
    # thinking counts toward `max_tokens`, so the output limits below include the thinking.
    SITE_ENGINE_BUILD_MODEL: str = "claude-sonnet-5-6"
    SITE_ENGINE_EDIT_MODEL: str = ""  # empty = the build model
    SITE_ENGINE_REPAIR_MODEL: str = ""  # empty = the model of the call being repaired
    SITE_ENGINE_DIRECTION_MODEL: str = "claude-sonnet-5-6"
    SITE_ENGINE_MEMORY_MODEL: str = "claude-sonnet-5-6"
    SITE_ENGINE_BUILD_MAX_OUTPUT_TOKENS: int = 64000
    SITE_ENGINE_EDIT_MAX_OUTPUT_TOKENS: int = 32000
    SITE_ENGINE_SMALL_MAX_OUTPUT_TOKENS: int = (
        8000  # direction and project memory calls (thinking included)
    )
    # Thinking effort per task ("low", "medium", "high", "xhigh" or "max"), sent to Claude as
    # `output_config.effort`. Never "low" (owner decision 2026-12-24: low is a disadvantage). Builds run
    # at `high`; `xhigh` is one env change away (compare quality per credit on the model-compare harness
    # first). Edits, repairs, the design direction and the project memory run at `medium`, Sonnet 5.6's
    # own default. See docs/sop/site-builder-design-quality.md for the numbers.
    SITE_ENGINE_BUILD_EFFORT: str = "high"
    SITE_ENGINE_EDIT_EFFORT: str = "medium"
    SITE_ENGINE_REPAIR_EFFORT: str = "medium"
    SITE_ENGINE_SMALL_EFFORT: str = "medium"
    # After a valid first build, one cheap pass that adds missing home sections or the `<luran-nav>`
    # header (engine/design_checks.py). Off switch for cost incidents; never fails a build.
    SITE_ENGINE_IMPROVE_PASS: bool = True
    # One streamed call may take at most this long; it also bounds how long a job waits on a stalled
    # stream (the SDK's own timeout only covers a silent socket).
    SITE_ENGINE_CALL_TIMEOUT_S: int = 300
    # A whole bundle is sent with an edit when it is smaller than this many tokens (estimated at 4
    # characters per token); a larger one is sent as an outline plus the selected section and neighbours.
    SITE_ENGINE_WHOLE_BUNDLE_TOKENS: int = 25000
    SITE_ENGINE_PROJECT_BRIEF_TOKENS: int = 1500
    # What a job reserves at its start (USD of expected cost, deliberately above the measured mean).
    SITE_CREDIT_RESERVE_BUILD_USD: float = 0.25
    SITE_CREDIT_RESERVE_EDIT_USD: float = 0.15
    # Runaway backstop: a single job whose provider cost reaches this (USD) is stopped, free, with "needed
    # far more work than a single request may use". Sized well above the biggest real build (Sonnet 5.6
    # at high effort); NOT a per-request cap. The reserve above is only what a job holds while it runs;
    # neither it nor the remaining allowance stops a running job (it finishes and is charged its actual
    # cost, a small overdraft is allowed, the next request is refused before it starts).
    SITE_CREDIT_RUNAWAY_USD: float = 2.00
    # Monthly credit allowance by subscription tier, as JSON ({"lite": 1000}); a tier not listed (or an
    # empty value) is unlimited. The plan's `max_site_credits_per_month` wins.
    SITE_CREDITS_ALLOWANCE_JSON: str = ""

    # Knowledge Writer (AI interview that drafts a knowledge document). The caps are per message,
    # per request and per tenant per minute; the monthly turn caps live on the plan.
    # Ships dark: staging/prod switch it on in their own env file (spec §8).
    KB_WRITER_ENABLED: bool = False
    KB_WRITER_MAX_MESSAGE_CHARS: int = 2000
    # 62 = the dashboard's free opening message + 30 answers + 30 replies + 1 spare. The interview
    # itself is capped by USER messages (answers): at most KB_WRITER_MAX_USER_MESSAGES.
    KB_WRITER_MAX_HISTORY_MESSAGES: int = 62
    KB_WRITER_MAX_USER_MESSAGES: int = 30
    KB_WRITER_MAX_DRAFT_CHARS: int = 20000
    # Assistant history is client-supplied (untrusted), so it gets its own per-message cap, and the
    # whole prompt input (every message plus the draft) has a ceiling to bound cost per call.
    KB_WRITER_MAX_ASSISTANT_MESSAGE_CHARS: int = 4_000
    KB_WRITER_MAX_PROMPT_CHARS: int = 100_000
    KB_WRITER_MAX_CALLS_PER_MINUTE: int = 10
    # A failed call refunds its turns, so refunds are budgeted per tenant per UTC day: past this
    # the failed turn stays charged (otherwise deliberately failing calls would be free model spend).
    KB_WRITER_MAX_REFUNDS_PER_DAY: int = 20

    # Subscription/trial reminder scheduling
    # Comma-separated day offsets before expiry. Example: "14,7,3,1,0"
    TRIAL_EXPIRY_REMINDER_DAYS: str = "14,7,3,1,0"
    # Comma-separated day offsets before paid-plan auto-renewal. Example: "7,3,1"
    SUBSCRIPTION_RENEWAL_REMINDER_DAYS: str = "7,3,1"
    # Optional comma-separated extra stopwords for rerank keyword overlap.
    RAG_EXTRA_STOPWORDS: str = ""
    # Optional explicit allowlist for automation outbound hosts (comma-separated).
    # Use with caution; empty by default for safer SSRF posture.
    AUTOMATION_OUTBOUND_HOST_ALLOWLIST: str = ""
    # Widget-install tracking ignores Luran's own origins (dashboard, preview, docs). The hosts of
    # FRONTEND_URL / CUSTOMER_FRONTEND_URL / FRONTEND_DOC_URL are always ignored; list extra
    # hostnames here, comma-separated. A leading "*." matches any subdomain.
    WIDGET_SEEN_IGNORED_HOSTS: str = ""

    # Account deletion (Google Play / GDPR right-to-erasure)
    # Cancellable grace period between a verified deletion request and purge.
    ACCOUNT_DELETION_GRACE_DAYS: int = 30
    # How long an emailed public verification link stays valid.
    ACCOUNT_DELETION_VERIFICATION_TOKEN_TTL_HOURS: int = 24

    # A customer returning within this many hours of a conversation's last message continues it
    # (abandoned/resolved ones are reopened) instead of starting a new, separately counted one.
    # See docs/sop/conversation_counting.md before changing it: it moves plan-limit consumption.
    CONVERSATION_REUSE_WINDOW_HOURS: int = 6

    # AI Website Auditor (Stage 4)
    # Public teaser scan: small page budget keeps it fast + token-frugal (only
    # a score + teaser gaps are shown; the full scan runs later in-dashboard).
    # Rate-limited to 3/day/IP, so per-visitor token exposure is tightly bounded.
    AUDITOR_PUBLIC_MAX_PAGES: int = 10
    AUDITOR_DASHBOARD_DEFAULT_MAX_PAGES: int = 500
    # Ceiling for plans whose page cap is NULL (= no plan limit, e.g. Enterprise).
    # "Unlimited" cannot mean unbounded here: crawl_site takes an int, and one
    # crawl holds one of AUDITOR_MAX_CONCURRENT_CRAWLS slots for its whole run.
    # A 50k-page site at ~2s/page would occupy half the auditor's capacity for a
    # day and starve every other tenant, so unlimited is bounded generously
    # rather than infinitely.
    AUDITOR_MAX_PAGES_CEILING: int = 5000
    AUDITOR_CLAIM_STALENESS_DAYS: int = 7
    AUDITOR_UNCLAIMED_PURGE_DAYS: int = 30
    # Fail audits stranded in QUEUED/CRAWLING/ANALYZING past this many minutes (a
    # worker killed mid-crawl can't fail its own report). Above any real crawl,
    # below ARQ's 1h job_timeout.
    AUDITOR_STALL_REAP_MINUTES: int = 45
    AUDITOR_PER_PAGE_TIMEOUT_S: int = 10
    # Bot-firewall soft-block (HTTP 403/429) retries. Some sites (Vercel BotID,
    # Cloudflare) challenge a fraction of headless requests; a few retries on the
    # SAME browser session (so the clearance cookie carries) recovers most pages.
    AUDITOR_SOFT_BLOCK_RETRIES: int = 2
    AUDITOR_SOFT_BLOCK_BACKOFF_S: list[int] = [1, 3]
    AUDITOR_CRAWL_RPS: int = 1
    # Concurrent Chromium instances across all audits in one worker. Bounded by
    # WORKER_MEM_LIMIT, not CPU: a browser measured 394 MiB, the worker baseline
    # is ~160 MiB, so N crawls need 160 + 394*N MiB. Default 2 = 948 MiB, which
    # fits the 1200m ceiling; 3 would be 1342 MiB and get OOM-killed. Raise this
    # only alongside WORKER_MEM_LIMIT.
    AUDITOR_MAX_CONCURRENT_CRAWLS: int = 2
    # Best-effort per-page hydration wait for SPAs; capped low because content
    # sites never reach network-idle (ads/trackers), so the full wait is wasted.
    AUDITOR_HYDRATION_SETTLE_MS: int = 1500
    AUDITOR_THIN_MIN_CONTENT_CHARS: int = 800
    # Real desktop-Chrome UA for the crawl context — the default headless UA
    # ("HeadlessChrome") is an obvious bot tell to some firewalls.
    AUDITOR_USER_AGENT: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
    # Render backend: "http" = self-hosted HTTP-first fetch (curl_cffi, Chrome TLS)
    # with per-page headless fallback (default, dev + prod — same path everywhere).
    # "local" = headless-only (debugging / explicit override / ops fallback).
    AUDITOR_RENDER_BACKEND: Literal["http", "local"] = "http"
    # Below this many extracted chars, the HTTP fetch is treated as a thin/SPA
    # shell and the page falls back to a headless render.
    AUDITOR_HTTP_MIN_CONTENT_CHARS: int = 500
    # curl_cffi browser-impersonation target (TLS/JA3 + browser-consistent headers).
    AUDITOR_HTTP_IMPERSONATE: str = "chrome"
    AUDITOR_HTTP_TIMEOUT_S: int = 15
    AUDITOR_MODEL_PROFILE: str = "gpt-4.1-mini"
    AUDITOR_MODEL_CLASSIFY: str = "gpt-4o-mini"
    AUDITOR_MODEL_GAPS: str = "gpt-4.1-mini"

    # --- Voice chat (ElevenLabs Agents) -------------------------------------
    ELEVENLABS_API_KEY: str | None = None
    ELEVENLABS_AGENT_ID: str | None = None
    ELEVENLABS_API_BASE: str = "https://api.elevenlabs.io"
    # Shared secret ElevenLabs presents back to us on custom-LLM / tool calls.
    VOICE_SHARED_SECRET: str | None = None
    # Opaque voice-session token lifetime. Short: it is minted per call start.
    VOICE_SESSION_TOKEN_TTL_SECONDS: int = 600
    # Platform-wide simultaneous voice sessions (EL plan cap ~20 Pro / ~40 Business).
    VOICE_MAX_CONCURRENT_SESSIONS: int = 20

    # --- WhatsApp channel (linked-device sidecar) ----------------------------
    # WhatsApp access is plan-driven per tenant (`can_use_whatsapp`); this switch is the
    # global kill switch. On by default (WhatsApp is live in production): set
    # WHATSAPP_ENABLED=false to switch it off everywhere. One guard keeps local dev/CI quiet: when
    # the variable is NOT set at all and no sidecar is configured (WHATSAPP_SIDECAR_URL +
    # WHATSAPP_SIDECAR_TOKEN), the default is not applied and the switch stays off, exactly like
    # before; see `_whatsapp_default_needs_a_sidecar`. Setting it explicitly always wins.
    WHATSAPP_ENABLED: bool = True
    WHATSAPP_SIDECAR_URL: str = ""
    WHATSAPP_SIDECAR_TOKEN: str = ""
    WHATSAPP_SIDECAR_TIMEOUT_S: float = 10.0
    # Signed sidecar -> backend webhook. `_PREVIOUS` is accepted during rotation.
    WHATSAPP_WEBHOOK_SECRET: str = ""
    WHATSAPP_WEBHOOK_SECRET_PREVIOUS: str = ""
    # Pepper for the contact / phone HMAC lookup keys (NOT the unsalted
    # `hash_for_lookup`: phone numbers are low entropy and brute-forceable).
    WHATSAPP_CONTACT_PEPPER: str = ""
    # Platform-wide simultaneous linked sessions; checked before calling the
    # sidecar (the VPS is 8 GB total, per-session RAM beyond one is unmeasured).
    WHATSAPP_MAX_CONNECTIONS: int = 3
    # Operator addresses (comma separated) told when WhatsApp capacity runs low. Empty = the
    # alert is logged but nothing is sent. Never hardcode an address.
    PLATFORM_ALERT_EMAILS: str = ""
    # Alert when live connections, or the sidecar's memory, reach this percent of their limit.
    WHATSAPP_CAPACITY_ALERT_PERCENT: int = 80
    # Owner typed from the phone/WhatsApp Web: AI stays silent this long.
    WHATSAPP_OWNER_PAUSE_MINUTES: int = 120
    # Images: the only hosts an outbound image URL may point at (comma separated; the sidecar
    # enforces its own MEDIA_URL_ALLOWLIST too) and the inbound byte cap (matches web chat).
    WHATSAPP_MEDIA_URL_HOSTS: str = "res.cloudinary.com"
    WHATSAPP_MEDIA_MAX_BYTES: int = 10 * 1024 * 1024
    # An image send is serialised behind the sidecar's pause, fetch and upload (up to ~45 s), so
    # it gets a longer per-call timeout than a text; a timeout is never retried for a catalog photo.
    WHATSAPP_SIDECAR_IMAGE_TIMEOUT_S: float = 60.0
    # Catalog (Offerings) photos share the number's sidecar send budget with every chat's text, so
    # they get their own per-CONNECTION budget: a photo is skipped, never retried, past it.
    # WHATSAPP_DAILY_SEND_CAP mirrors the sidecar's DAILY_SEND_CAP (200 per session per UTC day).
    WHATSAPP_DAILY_SEND_CAP: int = 200
    WHATSAPP_CATALOG_PHOTOS_PER_MIN: int = 2
    WHATSAPP_CATALOG_PHOTO_DAILY_PCT: int = 15

    def get_trial_expiry_reminder_days(self) -> list[int]:
        """Parse and validate reminder windows from env setting."""
        try:
            values = [
                int(item.strip())
                for item in self.TRIAL_EXPIRY_REMINDER_DAYS.split(",")
                if item.strip() != ""
            ]
        except ValueError as e:
            raise ValueError(
                "TRIAL_EXPIRY_REMINDER_DAYS must be a comma-separated list of integers"
            ) from e

        if not values:
            raise ValueError("TRIAL_EXPIRY_REMINDER_DAYS cannot be empty")
        if any(day < 0 for day in values):
            raise ValueError("TRIAL_EXPIRY_REMINDER_DAYS cannot contain negative values")

        return sorted(set(values))

    def get_subscription_renewal_reminder_days(self) -> list[int]:
        """Parse and validate paid-subscription renewal reminder windows."""
        try:
            values = [
                int(item.strip())
                for item in self.SUBSCRIPTION_RENEWAL_REMINDER_DAYS.split(",")
                if item.strip() != ""
            ]
        except ValueError as e:
            raise ValueError(
                "SUBSCRIPTION_RENEWAL_REMINDER_DAYS must be a comma-separated list of integers"
            ) from e

        if not values:
            raise ValueError("SUBSCRIPTION_RENEWAL_REMINDER_DAYS cannot be empty")
        if any(day < 0 for day in values):
            raise ValueError("SUBSCRIPTION_RENEWAL_REMINDER_DAYS cannot contain negative values")

        return sorted(set(values))

    def get_automation_outbound_host_allowlist(self) -> set[str]:
        """Parse outbound automation host allowlist."""
        return {
            item.strip().lower()
            for item in self.AUTOMATION_OUTBOUND_HOST_ALLOWLIST.split(",")
            if item.strip()
        }

    def get_widget_seen_ignored_hosts(self) -> set[str]:
        """Hostnames (or `*.suffix` patterns) whose widget loads are not customer installs."""
        from urllib.parse import urlparse

        hosts = {
            item.strip().lower()
            for item in self.WIDGET_SEEN_IGNORED_HOSTS.split(",")
            if item.strip()
        }
        for url in (self.FRONTEND_URL, self.CUSTOMER_FRONTEND_URL, self.FRONTEND_DOC_URL):
            host = urlparse(url).hostname if url else None
            if host:
                hosts.add(host.lower())
        return hosts

    @model_validator(mode="after")
    def _buyer_sign_in_has_a_pepper(self) -> "Settings":
        """Without a real pepper the stored address hashes could be guessed, and changing it later
        would lose every account's orders."""
        if (
            self.SITE_SIGN_IN_ENABLED
            and self.ENVIRONMENT.strip().lower() not in _UNDEPLOYED_ENVIRONMENTS
            and len(self.SITE_BUYER_EMAIL_PEPPER) < 32
        ):
            raise ValueError(
                "SITE_SIGN_IN_ENABLED needs SITE_BUYER_EMAIL_PEPPER of at least 32 characters"
            )
        return self

    @model_validator(mode="after")
    def _renderer_settings_are_complete_in_production(self) -> "Settings":
        """A purge URL without its secret would send an empty Bearer (the renderer refuses it, so
        every purge silently fails and takedowns wait for the cache TTL), and a short renderer key
        is guessable. Both are refused at startup in production."""
        if self.ENVIRONMENT.strip().lower() not in ("production", "prod"):
            return self
        if self.SITE_RENDERER_REVALIDATE_URL.strip() and not self.SITE_RENDERER_REVALIDATE_SECRET:
            raise ValueError(
                "SITE_RENDERER_REVALIDATE_URL is set but SITE_RENDERER_REVALIDATE_SECRET is empty"
            )
        short = [k for k in self.SITE_RENDERER_KEYS.split(",") if k.strip() and len(k.strip()) < 32]
        if short:
            raise ValueError("every SITE_RENDERER_KEYS entry must be at least 32 characters")
        return self

    @model_validator(mode="after")
    def _parts_runtime_settings_are_well_formed(self) -> "Settings":
        """A malformed explicit pin or manifest URL is found at start-up, not at the first publish.
        A missing source is NOT a start-up error: a stack with no renderer is legitimate, spec sites
        publish without one, and a chat-built site's publish fails closed (503) instead. It is logged,
        once, where the builder is switched on outside dev and test."""
        pin = (self.SITE_PARTS_HASH or "").strip()
        if pin and not _PARTS_HASH_OVERRIDE.match(pin):
            raise ValueError(
                "SITE_PARTS_HASH must be 6 to 64 letters, digits, '-' or '_' (or empty: the API then "
                "asks the renderer which parts runtime it serves)"
            )
        url = (self.SITE_RENDERER_PARTS_MANIFEST_URL or "").strip()
        if url:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                raise ValueError("SITE_RENDERER_PARTS_MANIFEST_URL must be an http(s) URL")
        renderer = urlsplit((self.SITE_RENDERER_REVALIDATE_URL or "").strip())
        if (
            self.SITE_BUILDER_ENABLED
            and self.ENVIRONMENT.strip().lower() not in _UNDEPLOYED_ENVIRONMENTS
            and not pin
            and not url
            and not (renderer.scheme in ("http", "https") and renderer.netloc)
        ):
            logger.warning(
                "SITE_BUILDER_ENABLED=true but there is no parts runtime source (SITE_PARTS_HASH, "
                "SITE_RENDERER_PARTS_MANIFEST_URL or SITE_RENDERER_REVALIDATE_URL): chat-built sites "
                "cannot be published (503 parts_runtime_unavailable) until one is set"
            )
        return self

    @model_validator(mode="after")
    def _site_builder_qa_gate_settings(self) -> "Settings":
        """The publish-time QA gate is optional (it needs a server of its own). `SITE_QA_GATE=off` starts
        anywhere, with a warning outside dev and test so nobody forgets sites publish without the layout
        check. Any other value means the gate is on, and then the worker must be configured, in production
        and staging alike: otherwise every publish would be refused."""
        env = self.ENVIRONMENT.strip().lower()
        if env in _UNDEPLOYED_ENVIRONMENTS or not self.SITE_BUILDER_ENABLED:
            return self
        if (self.SITE_QA_GATE or "").strip().lower() == "off":
            logger.warning(
                "SITE_QA_GATE=off: sites publish without the layout and quality check "
                "(the safety scan and the content security policy still apply)"
            )
            return self
        url = (self.SITE_QA_URL or "").strip().lower()
        if not url.startswith("https://") or len((self.SITE_QA_TOKEN or "").strip()) < 32:
            raise ValueError(
                "SITE_QA_GATE is on outside dev and test, so it needs SITE_QA_URL (https) and a "
                "SITE_QA_TOKEN of at least 32 characters (the QA worker is called over HTTPS with a "
                "shared secret); set SITE_QA_GATE=off to publish without the check"
            )
        return self

    @model_validator(mode="after")
    def _card_fingerprint_key_required_when_deployed(self) -> "Settings":
        """Fail fast at startup: a derived key would tie every fingerprint to SECRET_KEY."""
        if self.ENVIRONMENT.strip().lower() in _UNDEPLOYED_ENVIRONMENTS:
            return self
        if len(self.CARD_FINGERPRINT_KEY) < 32:
            raise ValueError(
                "CARD_FINGERPRINT_KEY must be set (at least 32 characters) when ENVIRONMENT is "
                f"'{self.ENVIRONMENT}'. Generate one with: openssl rand -hex 32. Set it once and "
                "never change it (stored card fingerprints would stop matching)."
            )
        return self

    @model_validator(mode="after")
    def _whatsapp_default_needs_a_sidecar(self) -> "Settings":
        """The `True` default only applies where a sidecar is configured.

        With the variable unset and no sidecar URL/token (local dev, CI, a fresh checkout) there is
        nothing to talk to, so the switch stays off and nothing reaches for a sidecar that does not
        exist. An explicit WHATSAPP_ENABLED (true or false) in the environment or .env is never
        overridden: production and staging set it, and `false` is the kill switch.
        """
        if "WHATSAPP_ENABLED" not in self.model_fields_set and not (
            self.WHATSAPP_SIDECAR_URL and self.WHATSAPP_SIDECAR_TOKEN
        ):
            self.WHATSAPP_ENABLED = False
        return self

    model_config = SettingsConfigDict(
        case_sensitive=True,
        env_file=".env",
        extra="ignore",  # Ignore extra fields in .env (like POSTGRES_*, PGADMIN_*)
    )


settings = Settings()  # type: ignore[call-arg]
