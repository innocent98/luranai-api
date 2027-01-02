"""Site Builder tables: sites, immutable versions, domains, assets, the generation/credit ledger and abuse reports.

Design: docs/superpowers/specs/2026-12-18-site-builder-design.md (section 4).

* `sites` holds the *pointers*: `draft_version_id` is the head the editor works on, `published_version_id`
  is what the public renderer serves. Publishing moves the pointer; it never copies or edits a spec.
* `site_versions` rows are immutable (the spec, schema version, author and parent never change once
  written; enforced by a Postgres trigger in the migration and by an ORM guard here). A restore
  writes a NEW version whose spec is copied from the old one.
* `site_generation_jobs` is both the job table and the credits ledger: a plan limit is "jobs of this
  kind created this month that did not fail", so a failed job costs the tenant nothing.
* Every table carries `tenant_id` (FK to tenants, ON DELETE CASCADE) so tenant scoping and the
  account-purge completeness guard are uniform. The one exception is `site_retired_slugs`, which
  must survive an account deletion (see its docstring). Enum-typed columns are short strings guarded by named
  CHECK constraints (`native_enum=False`), like the offerings catalog.
* Column types stay SQLite-valid because the test suite builds every model on SQLite: JSON is
  `JSONB` on Postgres, plain `JSON` on SQLite; Postgres-only DDL (the trigger, the case-insensitive
  uniqueness) lives in the migration.
"""

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDMixin

SPEC_JSON = JSONB().with_variant(JSON(), "sqlite")
# For columns where Python None must be SQL NULL (not the JSON value `null`): `spec` and `bundle`
# are mutually exclusive and the `ck_site_versions_content` check tests them with IS NULL.
OPTIONAL_JSON = JSONB(none_as_null=True).with_variant(JSON(none_as_null=True), "sqlite")


class SiteStatus(str, enum.Enum):
    DRAFT = "draft"  # never published, or unpublished
    PUBLISHED = "published"  # the published pointer is live
    SUSPENDED = "suspended"  # taken down by a platform admin; the owner cannot publish


class VersionAuthor(str, enum.Enum):
    USER = "user"
    AI = "ai"
    SYSTEM = "system"


class VersionSource(str, enum.Enum):
    GENERATE = "generate"
    EDIT = "edit"
    DIRECT = "direct"  # a non-AI editor action
    RESTORE = "restore"
    IMPORT = "import"


class SiteJobKind(str, enum.Enum):
    GENERATE = "generate"
    EDIT = "edit"
    QA = "qa"
    IMAGE = "image"  # an AI picture for a slot (chat-first builder)


class SiteJobStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"


# A job in one of these states counts against the monthly allowance. A failed or cancelled job is free.
CHARGEABLE_JOB_STATUSES = (SiteJobStatus.QUEUED, SiteJobStatus.RUNNING, SiteJobStatus.SUCCEEDED)


class DomainKind(str, enum.Enum):
    SUBDOMAIN = "subdomain"
    CUSTOM = "custom"


class DomainStatus(str, enum.Enum):
    """Where a custom-domain claim stands. Only `active` is served; `pending_tls` and `active` may
    be issued a certificate (the TLS "ask" endpoint). `removed` rows are kept as tombstones."""

    PENDING_DNS = "pending_dns"  # claimed; the TXT proof has not been seen yet
    VERIFIED = "verified"  # the TXT proof holds; the CNAME/A record does not point at us yet
    PENDING_TLS = "pending_tls"  # proof and routing hold; waiting for a certificate
    ACTIVE = "active"  # serving
    FAILED = "failed"  # the claim lapsed, the proof was lost or a certificate could not be issued
    REMOVED = "removed"  # the owner removed it (tombstone)


# Statuses in which a hostname is BOUND to one tenant: at most one row per hostname may be in these
# (a partial unique index), so two tenants can never both hold a proven claim to the same name.
BOUND_DOMAIN_STATUSES = (DomainStatus.VERIFIED, DomainStatus.PENDING_TLS, DomainStatus.ACTIVE)


class AssetSource(str, enum.Enum):
    UPLOAD = "upload"
    OFFERING = "offering"
    ILLUSTRATION = "illustration"
    GENERATED = "generated"  # an AI picture (chat-first builder)
    STOCK = "stock"  # a free stock photo (Unsplash hotlinked, or Pixabay stored by us), with the photographer's credit in `credit`


class ReportReason(str, enum.Enum):
    PHISHING = "phishing"
    IMPERSONATION = "impersonation"
    ILLEGAL = "illegal"
    SPAM = "spam"
    OTHER = "other"


class ReportStatus(str, enum.Enum):
    OPEN = "open"
    DISMISSED = "dismissed"
    ACTIONED = "actioned"


def _str_enum(enum_cls: type[enum.Enum], name: str) -> SQLEnum:
    """VARCHAR + a named CHECK constraint holding the enum's values."""
    return SQLEnum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda x: [e.value for e in x],
    )


class Site(Base, UUIDMixin, TimestampMixin):
    """One website. The slug is the platform-wide subdomain label and never changes once published."""

    __tablename__ = "sites"
    __table_args__ = (
        CheckConstraint("slug = lower(slug)", name="ck_sites_slug_lower"),
        CheckConstraint("length(slug) >= 3 AND length(slug) <= 40", name="ck_sites_slug_length"),
        Index("ix_sites_tenant_status", "tenant_id", "status"),
        Index("ix_sites_slug", "slug", unique=True),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[SiteStatus] = mapped_column(
        _str_enum(SiteStatus, "ck_sites_status"),
        nullable=False,
        default=SiteStatus.DRAFT,
        server_default=SiteStatus.DRAFT.value,
    )
    blueprint: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Pointers into site_versions. use_alter: the two tables reference each other.
    draft_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "site_versions.id", ondelete="SET NULL", use_alter=True, name="fk_sites_draft_version"
        ),
        nullable=True,
    )
    published_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "site_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_sites_published_version",
        ),
        nullable=True,
    )
    # Highest version number handed out so far; the next version is this + 1 (never reused).
    last_version_no: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # When the tenant lost the right to publish while this site was live (the grace clock starts
    # here and is cleared again if the plan comes back). Maintained by the lapse sweep.
    plan_lapsed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the sweep told the renderer the grace period had ended (so it does so once).
    plan_offline_notified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The chat widget's public key (`pk_live_...`, public by design) minted for this site at its
    # first publish. The platform stamps it into the served spec; no tenant input ever reaches it.
    chat_public_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # The `api_keys` row behind that key. Switching, ownership checks and the widget's "is this site
    # live?" test all go by this id, never by name (a tenant can rename a key).
    chat_key_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("api_keys.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Checkout asks for a signed-in buyer (only while buyer sign-in is switched on).
    buyers_must_sign_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


class SiteVersion(Base, UUIDMixin):
    """An immutable spec snapshot. Only `note` and `summary` may be edited after creation."""

    __tablename__ = "site_versions"
    __table_args__ = (
        UniqueConstraint("site_id", "version_no", name="uq_site_versions_site_no"),
        Index("ix_site_versions_site_created", "site_id", "created_at"),
        CheckConstraint("(spec IS NULL) <> (bundle IS NULL)", name="ck_site_versions_content"),
    )

    site_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), index=True, nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # Exactly one of `spec` (the old wizard builder) and `bundle` (the chat-first builder) is set; the
    # `ck_site_versions_content` check enforces it. `spec` goes away with the old path (stream S8).
    spec: Mapped[dict | None] = mapped_column(OPTIONAL_JSON, nullable=True)
    bundle: Mapped[dict | None] = mapped_column(OPTIONAL_JSON, nullable=True)
    # The parts-runtime build a PUBLISHED bundle version loads; NULL on drafts.
    parts_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The head this version was made on (the stale-edit check); `message_id` is the chat message that
    # caused it (the chat API fills it). It carries NO ForeignKey in the model on purpose: the FK to
    # `site_messages` (ON DELETE SET NULL) is added by migration sb27_site_chat, and declaring it here
    # made `create_all` of `site_versions` alone (older migration tests do that) fail on a missing table.
    base_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("site_versions.id", ondelete="SET NULL"), nullable=True
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    spec_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    author_type: Mapped[VersionAuthor] = mapped_column(
        _str_enum(VersionAuthor, "ck_site_versions_author")
    )
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    source: Mapped[VersionSource] = mapped_column(
        _str_enum(VersionSource, "ck_site_versions_source")
    )
    parent_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("site_versions.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(String(240), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# What can never change on a stored version. The migration adds the same rule as a Postgres trigger
# (belt and braces: the trigger also stops raw SQL, this guard gives the ORM a clear error).
IMMUTABLE_VERSION_FIELDS = (
    "site_id",
    "tenant_id",
    "version_no",
    "spec",
    "bundle",
    "parts_hash",
    "base_version_id",
    "schema_version",
    "spec_bytes",
    "author_type",
    "author_user_id",
    "source",
    "parent_version_id",
    "created_at",
)


class SiteVersionImmutable(Exception):
    """Raised when code tries to change a stored version's spec or provenance."""


@event.listens_for(SiteVersion, "before_update")
def _guard_version_immutable(mapper, connection, target: SiteVersion) -> None:
    from sqlalchemy import inspect as sa_inspect

    state = sa_inspect(target)
    changed = [f for f in IMMUTABLE_VERSION_FIELDS if state.attrs[f].history.has_changes()]
    if changed:
        raise SiteVersionImmutable(f"site_versions are immutable; tried to change {changed}")


_BOUND_SQL = "status IN ('verified', 'pending_tls', 'active')"
_LIVE_SQL = "status <> 'removed'"


class SiteDomain(Base, UUIDMixin, TimestampMixin):
    """A hostname that serves a site: its platform subdomain, or a custom domain the owner points at us.

    A custom domain is a CLAIM first. Adding one writes a `pending_dns` row holding a random
    `verification_token`; the owner proves they control the name by publishing it in a TXT record.
    Claims by different tenants may coexist while unproven (so nobody can squat a name they do not
    control), but once proven a name is bound to exactly one tenant: the partial unique index
    `uq_site_domains_bound_hostname` makes that race-safe at the database. Only `active` rows serve.
    """

    __tablename__ = "site_domains"
    __table_args__ = (
        CheckConstraint("hostname = lower(hostname)", name="ck_site_domains_lower"),
        # no trailing dot, no stray characters (a defence in depth below the application's rules)
        CheckConstraint(
            r"hostname ~ '^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$'", name="ck_site_domains_hostname_shape"
        ).ddl_if(dialect="postgresql"),
        Index("ix_site_domains_hostname", "hostname"),
        Index("ix_site_domains_next_check", "next_check_at"),
        Index("ix_site_domains_site", "site_id"),
        Index(
            "uq_site_domains_bound_hostname",
            "hostname",
            unique=True,
            postgresql_where=text(_BOUND_SQL),
            sqlite_where=text(_BOUND_SQL),
        ),
        Index(
            "uq_site_domains_tenant_hostname_live",
            "tenant_id",
            "hostname",
            unique=True,
            postgresql_where=text(_LIVE_SQL),
            sqlite_where=text(_LIVE_SQL),
        ),
    )

    site_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    hostname: Mapped[str] = mapped_column(String(253), nullable=False)
    kind: Mapped[DomainKind] = mapped_column(_str_enum(DomainKind, "ck_site_domains_kind"))
    status: Mapped[DomainStatus] = mapped_column(
        _str_enum(DomainStatus, "ck_site_domains_status"),
        nullable=False,
        default=DomainStatus.PENDING_DNS,
        server_default=DomainStatus.PENDING_DNS.value,
    )
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The challenge: the owner publishes `luran-site-verify=<token>` at `_luran-verify.<hostname>`.
    verification_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # An apex (registrable) name cannot carry a CNAME, so it is routed by A/AAAA or an ALIAS.
    is_apex: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # none -> pending -> active | failed
    tls_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="none", server_default="none"
    )
    active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A claim nobody proved lapses (`failed`) at this time.
    claim_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Since when the TXT proof has been missing from DNS (None while it holds).
    proof_lost_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # The background sweep looks at a row when this has passed (NULL = now). It is written BEFORE a
    # check runs, so a row that keeps failing cannot sit at the head of the queue and starve the rest.
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    failure_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    # What the last check saw (for the owner's screen): {"proof": bool, "routing": bool, ...}.
    dns_report: Mapped[dict | None] = mapped_column(SPEC_JSON, nullable=True)


class SiteRetiredSlug(Base, UUIDMixin):
    """An address whose site was deleted, held back so nobody else can inherit its traffic.

    Links, search results and QR codes keep pointing at a published address after the site is gone;
    handing it straight to another tenant would let them receive that traffic (subdomain takeover).
    An address that was ever published is reserved for good (`reserved_until` NULL); one that never
    went live is quarantined for a short while. Only the tenant that held it (`former_tenant_id`) may
    claim it again. Deliberately NOT a foreign key to tenants: the hold must outlive an account deletion.
    """

    __tablename__ = "site_retired_slugs"
    __table_args__ = (
        CheckConstraint("slug = lower(slug)", name="ck_site_retired_slugs_lower"),
        Index("ix_site_retired_slugs_slug", "slug", unique=True),
    )

    slug: Mapped[str] = mapped_column(String(40), nullable=False)
    former_tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    ever_published: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    retired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reserved_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The site was deleted while it had open or actioned abuse reports: nobody, its former tenant
    # included, may take the address again (staff lift the hold by clearing the flag).
    abuse_hold: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


class SiteSlugAlias(Base, UUIDMixin):
    """A published site's PREVIOUS address, kept as a redirect to the site's current one.

    A published address lives on in links, search results and QR codes. When the owner renames it
    the old address keeps answering (the renderer 308-redirects it to the same path on the new one)
    until `expires_at` or until the owner releases it. While it lasts the slug is unavailable to
    everybody except THIS site (which may take it back); an alias row can never share a slug with a
    live site (`slugs.is_taken` and `addresses.rename` keep the two tables disjoint). The slug
    is unique across all tenants. Cascades with the site; `slugs.retire_slug` turns a deleted site's
    live aliases into retired-slug holds first, so a deleted site's links are not inherited either.
    """

    __tablename__ = "site_slug_aliases"
    __table_args__ = (
        CheckConstraint("slug = lower(slug)", name="ck_site_slug_aliases_lower"),
        Index("ix_site_slug_aliases_slug", "slug", unique=True),
        Index("ix_site_slug_aliases_site", "site_id"),
    )

    slug: Mapped[str] = mapped_column(String(40), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SiteAddressChange(Base, UUIDMixin):
    """The ledger of address changes: one row per rename, old and new address, who and when.

    Doubles as the rename rate limit's counter (`addresses.require_rate`, published sites only). `site_id` is set NULL
    when the site is deleted, so the history of an address outlives its site for abuse reviews
    until the account itself is purged.
    """

    __tablename__ = "site_address_changes"
    __table_args__ = (Index("ix_site_address_changes_site_time", "site_id", "changed_at"),)

    site_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL"), nullable=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    old_slug: Mapped[str] = mapped_column(String(40), nullable=False)
    new_slug: Mapped[str] = mapped_column(String(40), nullable=False)
    changed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # The site had been published when it changed: only these count toward the daily limit (changing
    # a draft's address as often as you like is harmless: nothing links to it).
    was_published: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SiteRetiredDomain(Base, UUIDMixin):
    """A custom domain that was served and then removed, held back so nobody else inherits its traffic.

    The same idea as `SiteRetiredSlug`: links, search results and a dangling CNAME keep pointing at a
    removed domain, so while the hold lasts only the tenant that held it may claim it again.
    `reserved_until` NULL = held for good; `abuse_hold` = the site had open or actioned abuse reports
    when the domain was removed, so nobody (its former tenant included) may claim it until staff clear
    the flag. Not a foreign key to tenants: the hold must outlive an account deletion.
    """

    __tablename__ = "site_retired_domains"
    __table_args__ = (
        CheckConstraint("hostname = lower(hostname)", name="ck_site_retired_domains_lower"),
        Index("ix_site_retired_domains_hostname", "hostname", unique=True),
    )

    hostname: Mapped[str] = mapped_column(String(253), nullable=False)
    former_tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    retired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reserved_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    abuse_hold: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


class SitePendingAssetDeletion(Base, UUIDMixin):
    """A Cloudinary image that must be destroyed after a site or account was deleted.

    Written in the same transaction as the delete and removed once Cloudinary confirms, so a failed
    or interrupted destroy is retried instead of leaving a tenant's image behind. Not tenant-linked:
    it has to outlive the tenant.
    """

    __tablename__ = "site_pending_asset_deletions"
    __table_args__ = (Index("ix_site_pending_asset_deletions_public_id", "public_id", unique=True),)

    public_id: Mapped[str] = mapped_column(String(255), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SiteAsset(Base, UUIDMixin):
    """An image a site uses: an upload (Cloudinary), an offering photo reference or a bundled illustration."""

    __tablename__ = "site_assets"
    __table_args__ = (Index("ix_site_assets_site", "site_id"),)

    site_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source: Mapped[AssetSource] = mapped_column(_str_enum(AssetSource, "ck_site_assets_source"))
    url: Mapped[str] = mapped_column(Text, nullable=False)
    cloudinary_public_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    alt: Mapped[str | None] = mapped_column(String(300), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Where a stock photo came from: {"provider", "photographer", "photographer_url", "page_url"}.
    credit: Mapped[dict | None] = mapped_column(SPEC_JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SiteGenerationJob(Base, UUIDMixin):
    """A generate / edit / QA job. Doubles as the credits ledger and the cost record."""

    __tablename__ = "site_generation_jobs"
    __table_args__ = (
        # NULL keys never collide, so this is "unique where an idempotency key was sent".
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_site_jobs_tenant_idem"),
        Index("ix_site_jobs_tenant_kind_created", "tenant_id", "kind", "created_at"),
        Index("ix_site_jobs_status", "status"),
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND reasoning_tokens >= 0 AND cost_usd >= 0",
            name="ck_site_jobs_nonnegative",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    # SET NULL: the ledger outlives a deleted site (the tenant still spent the credit).
    site_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL"), index=True, nullable=True
    )
    kind: Mapped[SiteJobKind] = mapped_column(_str_enum(SiteJobKind, "ck_site_jobs_kind"))
    status: Mapped[SiteJobStatus] = mapped_column(
        _str_enum(SiteJobStatus, "ck_site_jobs_status"),
        nullable=False,
        default=SiteJobStatus.QUEUED,
        server_default=SiteJobStatus.QUEUED.value,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    provider: Mapped[str | None] = mapped_column(String(30), nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    reasoning_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # What the job was asked to do (a request digest, never customer PII beyond the brief the tenant
    # already owns). Free-form per kind; B2/B3 define the shapes.
    request: Mapped[dict | None] = mapped_column(SPEC_JSON, nullable=True)
    result_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("site_versions.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SiteReport(Base, UUIDMixin):
    """An abuse report ("Report this site") and the admin's decision on it."""

    __tablename__ = "site_reports"
    __table_args__ = (Index("ix_site_reports_status_created", "status", "created_at"),)

    # SET NULL, not CASCADE: a report is evidence and must outlive the site it is about (an owner
    # could otherwise delete the site to wipe the reports, then take the address again). The address
    # is copied into `site_slug` for the same reason.
    site_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL"), index=True, nullable=True
    )
    site_slug: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    reason: Mapped[ReportReason] = mapped_column(_str_enum(ReportReason, "ck_site_reports_reason"))
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    reporter_ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[ReportStatus] = mapped_column(
        _str_enum(ReportStatus, "ck_site_reports_status"),
        nullable=False,
        default=ReportStatus.OPEN,
        server_default=ReportStatus.OPEN.value,
    )
    handled_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_admins.id", ondelete="SET NULL"), nullable=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Reports about this site that were dropped because its daily allowance was used up, counted on
    # its newest open report so staff can see the queue understates the volume.
    overflow_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
