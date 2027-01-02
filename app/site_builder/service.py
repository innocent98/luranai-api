"""Site CRUD, immutable versions, restore and the draft / published pointers.

The one writer of `site_versions` is `SiteService.create_version`: generation, editing, restore and
publishing all go through it, so every stored spec has the same envelope check, the site's own slug
stamped on it, a monotonically increasing version number and a parent. Everything is scoped to one
tenant: a site that belongs to someone else is answered exactly like a site that does not exist.
"""

import copy
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from app.core.config import _UNDEPLOYED_ENVIRONMENTS, settings
from app.db.models.site import (
    AssetSource,
    Site,
    SiteAddressChange,
    SiteSlugAlias,
    SiteAsset,
    SiteStatus,
    SiteVersion,
    VersionAuthor,
    VersionSource,
)
from app.services.entitlements import Entitlements
from app.site_builder import (
    account_state,
    addresses,
    brands,
    buyer_signin,
    domains,
    lapse,
    orders,
    parts_runtime,
    slugs,
)
from app.site_builder.chatkey import ensure_chat_key, set_chat_key_active
from app.site_builder.cleanup import queue_asset_deletions
from app.site_builder.bundle.forms import distinct_forms
from app.site_builder.bundle.model import Bundle, bundle_size, validate_bundle
from app.site_builder.bundle.samples import require_confirmed_samples
from app.site_builder.bundle.scan import scan_bundle
from app.site_builder.form_provision import provision_bundle_forms
from app.site_builder.hosts import subdomain_host
from app.site_builder.errors import SiteChanged, SiteError, site_not_found, version_not_found
from app.site_builder.contract import LATEST_SCHEMA_VERSION
from app.site_builder.spec_check import migrated_spec, spec_errors, spec_size
from app.site_builder.usage import count_sites

# The six launch blueprints (design decision O7). A site records which one generated it.
KNOWN_BLUEPRINTS = (
    "retail_store",
    "restaurant",
    "salon_services",
    "professional_services",
    "education_training",
    "real_estate_agency",
)
MAX_VERSIONS_PER_SITE = 100  # the oldest unpinned versions are pruned past this
DEFAULT_VERSION_PAGE = 30
MAX_VERSION_PAGE = 100


def _lock_tenant(db: Session, tenant_id: UUID, scope: str) -> None:
    from app.site_builder.ledger import lock_tenant

    lock_tenant(db, tenant_id, scope)


def public_url(site: Site) -> str | None:
    base = (settings.SITES_BASE_DOMAIN or "").strip().strip(".")
    if not base or site.status != SiteStatus.PUBLISHED:
        return None
    return f"https://{site.slug}.{base}"


_UNRESOLVED: Any = object()  # "not looked up yet" (None is a real answer: nothing to pin)


@dataclass(frozen=True)
class _PublishPrecheck:
    """What a publish found out about the draft before it took the row lock (see `publish`)."""

    draft_id: UUID
    name: str | None
    slug: str | None
    error: SiteError | None
    checked: Bundle | None
    # The runtime to pin, asked of the renderer here (a network call) rather than under the row lock;
    # `pin_error` is the refusal when there is none. Both are read only when `matches` holds.
    pin: str | None = None
    pin_error: SiteError | None = None

    def matches(self, site: Site, draft: SiteVersion) -> bool:
        """Still about the same draft, under the same name and address (the identity gate reads both)."""
        return (self.draft_id, self.name, self.slug) == (draft.id, site.name, site.slug)


class SiteService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # --- reads -------------------------------------------------------------------------------

    def get(self, tenant_id: UUID, site_id: UUID, *, for_update: bool = False) -> Site:
        stmt = select(Site).where(Site.id == site_id, Site.tenant_id == tenant_id)
        if for_update:
            # populate_existing: a row this session already holds (an earlier unlocked `get`) is
            # refreshed from what the lock now sees, not served stale from the identity map.
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        site = self.db.execute(stmt).scalar_one_or_none()
        if site is None:
            raise site_not_found()
        return site

    def list_sites(self, tenant_id: UUID, status: SiteStatus | None = None) -> list[Site]:
        stmt = select(Site).where(Site.tenant_id == tenant_id).order_by(Site.created_at, Site.id)
        if status is not None:
            stmt = stmt.where(Site.status == status)
        return list(self.db.execute(stmt).scalars())

    def slug_check(self, tenant_id: UUID, slug: str, site_id: UUID | None = None) -> dict:
        """With `site_id` (the site being renamed) its own redirecting old address counts as free."""
        slug = (slug or "").strip().lower()
        if site_id is not None:
            self.get(tenant_id, site_id)  # 404 for a site that is not the caller's
        reason = slugs.validate_slug(slug)
        if reason is None and slugs.is_taken(self.db, slug, tenant_id, site_id):
            reason = "unavailable"
        if reason == "reserved":
            reason = "unavailable"  # "in use", "held back" and "not allowed" are indistinguishable
        out: dict = {"slug": slug, "available": reason is None, "reason": reason}
        words = slugs.brand_words(slug) if reason == "unavailable" else []
        if (
            words
        ):  # a brand word is public policy: say which word to change, and that the name is fine
            out["brand_word"] = words[0]
            out["message"] = slugs.brand_message(words)
        if reason is not None:
            out["suggestions"] = slugs.suggestions(
                self.db, slug, tenant_id=tenant_id, site_id=site_id
            )
        return out

    @staticmethod
    def require_clean_identity(tenant_id: UUID, spec: dict) -> None:
        """A site may not pose as a bank, a payment app or a government body: 422 `brand_not_allowed`.
        Publishing and minting a preview link both go through this one check."""
        texts, lead = brands.identity_texts_of_spec(spec)
        brand_hits = brands.check_fields(texts, tenant_id, lead)
        if brand_hits:
            raise SiteError(
                422,
                "brand_not_allowed",
                brands.message_for(brand_hits),
                where=sorted({h.where for h in brand_hits})[:10],
            )

    @staticmethod
    def require_clean_bundle_identity(tenant_id: UUID, site: Site, bundle: dict) -> None:
        """The same gate for a chat-built site, read from its visible text (`brands.identity_texts_of_bundle`):
        422 `brand_not_allowed`, the same code and shape as the spec path."""
        texts, lead = brands.identity_texts_of_bundle(bundle, site_name=site.name, slug=site.slug)
        brand_hits = brands.check_fields(texts, tenant_id, lead)
        if brand_hits:
            raise SiteError(
                422,
                "brand_not_allowed",
                brands.message_for(brand_hits),
                where=sorted({h.where for h in brand_hits})[:10],
            )

    def require_clean_version_identity(
        self, tenant_id: UUID, site: Site, version: SiteVersion
    ) -> None:
        """The identity gate for whichever shape a version has (spec or bundle)."""
        if version.bundle is not None:
            self.require_clean_bundle_identity(tenant_id, site, version.bundle)
            return
        spec, _errors = migrated_spec(version.spec)
        if spec is not None:
            self.require_clean_identity(tenant_id, spec)

    def version_numbers(self, ids: set[UUID | None]) -> dict[UUID, int]:
        ids = {i for i in ids if i is not None}
        if not ids:
            return {}
        rows = self.db.execute(
            select(SiteVersion.id, SiteVersion.version_no).where(SiteVersion.id.in_(ids))
        ).all()
        return {r[0]: r[1] for r in rows}

    # --- site lifecycle ----------------------------------------------------------------------

    def create(
        self,
        tenant_id: UUID,
        user_id: UUID | None,
        entitlements: Entitlements,
        *,
        name: str,
        slug: str | None = None,
        blueprint: str | None = None,
        slug_fallback: str | None = None,
    ) -> Site:
        name = (name or "").strip()
        if not 1 <= len(name) <= 120:
            raise SiteError(422, "name_invalid", "A site name must be 1 to 120 characters.")
        if blueprint is not None and blueprint not in KNOWN_BLUEPRINTS:
            raise SiteError(
                422, "blueprint_invalid", "Unknown blueprint.", allowed=KNOWN_BLUEPRINTS
            )

        entitlements.require("sites")  # lapsed account, or a plan with 0 sites
        _lock_tenant(self.db, tenant_id, "sites")
        limit = entitlements.limit("sites")
        used = count_sites(self.db, tenant_id)
        if limit is not None and used >= limit:
            raise SiteError(
                403,
                "site_limit_reached",
                "You have reached the number of websites your plan includes.",
                limit=limit,
                used=used,
            )

        for attempt in range(4):
            chosen = slugs.allocate_slug(
                self.db, slug, name, tenant_id, fallback_name=slug_fallback
            )
            # `chosen` is free, so a row for it is an expired old address of some other site: drop it, it is dead
            self.db.execute(delete(SiteSlugAlias).where(SiteSlugAlias.slug == chosen))
            site = Site(
                tenant_id=tenant_id,
                name=name,
                slug=chosen,
                status=SiteStatus.DRAFT,
                blueprint=blueprint,
                created_by_user_id=user_id,
            )
            try:
                with self.db.begin_nested():
                    self.db.add(site)
                    self.db.flush()
                return site
            except IntegrityError as exc:
                if not slugs.is_unique_violation(exc):
                    raise
                if slug is not None:  # an explicit address someone else just took
                    raise SiteError(
                        409,
                        "slug_taken",
                        "That address is already in use.",
                        suggestions=slugs.suggestions(self.db, chosen, tenant_id=tenant_id),
                    ) from exc
                logger.info("site slug race on {}; retrying (attempt {})", chosen, attempt + 1)
        raise SiteError(409, "slug_taken", "Could not allocate an address; please try again.")

    def update(
        self,
        tenant_id: UUID,
        site_id: UUID,
        *,
        name: str | None = None,
        slug: str | None = None,
        changed_by: UUID | None = None,
    ) -> Site:
        """Rename the site and/or change its address. The address may change at any time, published
        or not (`addresses.rename`: a published site's old address keeps redirecting for a while).
        """
        site = self.get(tenant_id, site_id, for_update=True)
        if name is not None:
            name = name.strip()
            if not 1 <= len(name) <= 120:
                raise SiteError(422, "name_invalid", "A site name must be 1 to 120 characters.")
            site.name = name
        if slug is not None and slug.strip().lower() != site.slug:
            if site.status == SiteStatus.SUSPENDED:
                raise SiteError(409, "site_suspended", "This site is suspended.")
            if site.published_at is not None:
                addresses.require_rate(self.db, site)
            new = slugs.allocate_slug(self.db, slug, site.name, tenant_id, site_id=site.id)
            self._require_clean_rename(tenant_id, site, new)
            try:
                with self.db.begin_nested():
                    addresses.rename(self.db, site, new, changed_by=changed_by)
            except IntegrityError as exc:
                raise SiteError(
                    409,
                    "slug_taken",
                    "That address is not available.",
                    suggestions=slugs.suggestions(
                        self.db, new, tenant_id=tenant_id, site_id=site.id
                    ),
                ) from exc
        self.db.flush()
        return site

    def _require_clean_rename(self, tenant_id: UUID, site: Site, new: str) -> None:
        """A live site keeps passing the publish identity gate under its new address (and name): the address
        is part of what visitors read as the site's identity (`brands.identity_texts_of_*`). 422
        `brand_not_allowed`, as at publish. A site that is not live is checked when it is published.
        """
        if site.published_version_id is None:
            return
        version = self.db.get(SiteVersion, site.published_version_id)
        if version is None:
            return
        if version.bundle is not None:
            texts, lead = brands.identity_texts_of_bundle(
                version.bundle, site_name=site.name, slug=new
            )
        else:
            spec, _errors = migrated_spec(version.spec)
            if spec is None:
                return
            texts, lead = brands.identity_texts_of_spec({**spec, "slug": new})
        hits = brands.check_fields(texts, tenant_id, lead)
        if hits:
            raise SiteError(
                422,
                "brand_not_allowed",
                brands.message_for(hits),
                where=sorted({h.where for h in hits})[:10],
            )

    def address_info(self, site: Site) -> dict:
        """What the address editor needs: the live address, the old ones still redirecting and the
        limits (all numbers are the configured ones)."""
        now = datetime.now(UTC)
        limit = int(settings.SITE_ADDRESS_CHANGES_PER_DAY)
        used = (
            self.db.execute(
                select(func.count())
                .select_from(SiteAddressChange)
                .where(
                    SiteAddressChange.site_id == site.id,
                    SiteAddressChange.was_published.is_(True),
                    SiteAddressChange.changed_at > now - addresses.RATE_WINDOW,
                )
            ).scalar_one()
            if site.published_at is not None
            else 0
        )
        return {
            "slug": site.slug,
            "url": f"https://{host}" if (host := subdomain_host(site.slug)) else None,
            "live": site.status == SiteStatus.PUBLISHED,
            "aliases": [addresses.alias_dict(a) for a in addresses.active_aliases(self.db, site)],
            "alias_days": addresses.alias_days(),
            "changes_per_day": limit,
            "changes_used_24h": used,
        }

    def delete(self, tenant_id: UUID, site_id: UUID) -> None:
        """Delete a site. Uploaded images are queued in the same transaction
        (`cleanup.queue_asset_deletions`); the caller commits, then runs `cleanup.flush_pending`.
        Refused while an order holds money (`orders.holds_money`): orders cascade from the site."""
        site = self.get(tenant_id, site_id, for_update=True)
        if site.status == SiteStatus.PUBLISHED:
            raise SiteError(409, "site_published", "Unpublish the site before deleting it.")
        if site.status == SiteStatus.SUSPENDED:
            raise SiteError(409, "site_suspended", "A suspended site cannot be deleted.")
        if orders.holds_money(self.db, site.id):  # after the site lock: no checkout can slip in
            raise SiteError(
                409,
                "site_has_orders",
                "This site has orders with a payment made, in progress or recently attempted, so it "
                "cannot be deleted. You can keep it unpublished.",
            )
        buyer_signin.forget_site(self.db, site.id)  # no foreign key would do it
        set_chat_key_active(self.db, site, False)
        uploads = [
            u
            for u in self.db.execute(
                select(SiteAsset.cloudinary_public_id).where(
                    SiteAsset.site_id == site.id,
                    SiteAsset.source == AssetSource.UPLOAD,
                    SiteAsset.cloudinary_public_id.is_not(None),
                )
            ).scalars()
            if u
        ]
        queue_asset_deletions(self.db, uploads)
        # The address stays reserved (its links and QR codes live on): see SiteRetiredSlug.
        slugs.retire_slug(self.db, site)
        domains.retire_site_domains(self.db, site)  # a served custom domain is held the same way
        # Both pointers first: the cascade then removes versions without touching live pointers.
        site.draft_version_id = None
        site.published_version_id = None
        self.db.flush()
        self.db.execute(delete(Site).where(Site.id == site.id, Site.tenant_id == tenant_id))
        self.db.flush()

    # --- versions ----------------------------------------------------------------------------

    def create_version(
        self,
        tenant_id: UUID,
        site_id: UUID,
        spec: dict,
        *,
        author_type: VersionAuthor,
        source: VersionSource,
        author_user_id: UUID | None = None,
        note: str | None = None,
        summary: str | None = None,
        parent_version_id: UUID | None = None,
        make_draft: bool = True,
    ) -> SiteVersion:
        """Store a new immutable version and (by default) make it the draft head."""
        site = self.get(tenant_id, site_id, for_update=True)
        spec = copy.deepcopy(spec) if isinstance(spec, dict) else spec
        if isinstance(spec, dict):
            spec["slug"] = site.slug  # the platform, not the model, owns the address
        errors = spec_errors(spec)
        if errors:
            raise SiteError(422, "invalid_spec", "The site content is not valid.", errors=errors)

        site.last_version_no = (site.last_version_no or 0) + 1
        version = SiteVersion(
            site_id=site.id,
            tenant_id=tenant_id,
            version_no=site.last_version_no,
            spec=spec,
            schema_version=int(spec["schema_version"]),
            spec_bytes=spec_size(spec),
            author_type=author_type,
            author_user_id=author_user_id,
            source=source,
            parent_version_id=(
                parent_version_id if parent_version_id is not None else site.draft_version_id
            ),
            note=note[:240] if note else None,
            summary=summary,
        )
        self.db.add(version)
        self.db.flush()
        if make_draft:
            site.draft_version_id = version.id
        self.db.flush()
        self._prune(site)
        return version

    # --- bundle versions (the chat-first builder) ----------------------------------------------

    @staticmethod
    def _bundle_problems(raw: dict | Bundle) -> list[dict]:
        """Why `raw` may not be stored under today's rules: contract errors, else scan findings.
        Empty means it may."""
        doc = raw.model_dump(mode="json") if isinstance(raw, Bundle) else raw
        bundle, errors = validate_bundle(doc)
        if bundle is None:
            return [{"code": e.code, "path": e.path} for e in errors[:25]]
        return [
            {"rule": f.rule, "page": f.page, "section_id": f.section_id, "message": f.message}
            for f in scan_bundle(bundle)[:25]
        ]

    def _checked_bundle(self, raw: dict | Bundle) -> Bundle:
        """The bundle, re-validated and re-scanned (never trust a caller's `Bundle`: it may have been
        built without validation). 422 `invalid_bundle` or `unsafe_bundle` otherwise."""
        doc = raw.model_dump(mode="json") if isinstance(raw, Bundle) else raw
        bundle, errors = validate_bundle(doc)
        if bundle is None:
            raise SiteError(
                422,
                "invalid_bundle",
                "The site content is not valid.",
                errors=[{"code": e.code, "path": e.path} for e in errors[:25]],
            )
        findings = scan_bundle(bundle)
        if findings:
            raise SiteError(
                422,
                "unsafe_bundle",
                "The site content did not pass the safety check.",
                findings=[
                    {
                        "rule": f.rule,
                        "page": f.page,
                        "section_id": f.section_id,
                        "message": f.message,
                    }
                    for f in findings[:25]
                ],
            )
        return bundle

    def _insert_bundle_version(
        self,
        site: Site,
        bundle: Bundle,
        *,
        author_type: VersionAuthor,
        source: VersionSource,
        base_version_id: UUID | None,
        author_user_id: UUID | None = None,
        note: str | None = None,
        summary: str | None = None,
        message_id: UUID | None = None,
        parts_hash: str | None = None,
        parent_version_id: UUID | None = None,
    ) -> SiteVersion:
        site.last_version_no = (site.last_version_no or 0) + 1
        version = SiteVersion(
            site_id=site.id,
            tenant_id=site.tenant_id,
            version_no=site.last_version_no,
            spec=None,
            bundle=bundle.model_dump(mode="json"),
            parts_hash=parts_hash,
            base_version_id=base_version_id,
            message_id=message_id,
            schema_version=bundle.version,
            spec_bytes=bundle_size(bundle),
            author_type=author_type,
            author_user_id=author_user_id,
            source=source,
            parent_version_id=(
                parent_version_id if parent_version_id is not None else site.draft_version_id
            ),
            note=note[:240] if note else None,
            summary=summary,
        )
        self.db.add(version)
        self.db.flush()
        site.draft_version_id = version.id
        self.db.flush()
        self._prune(site)
        return version

    def save_bundle_version(
        self,
        tenant_id: UUID,
        site_id: UUID,
        bundle: Bundle | dict,
        *,
        author_type: VersionAuthor,
        source: VersionSource,
        base_version_id: UUID | None,
        author_user_id: UUID | None = None,
        note: str | None = None,
        summary: str | None = None,
        message_id: UUID | None = None,
    ) -> SiteVersion:
        """Store a chat-built version and make it the draft head.

        `base_version_id` is the head the edit was made on (None for the first version). If the head
        has moved, nothing is stored: `SiteChanged` (409 `site_changed`). The bundle is re-validated
        and re-scanned here, whoever built it; a failure stores nothing (422)."""
        self.get(tenant_id, site_id)  # an unknown site is a 404 before any scanning
        checked = self._checked_bundle(bundle)  # may take seconds: done before the row is locked
        site = self.get(tenant_id, site_id, for_update=True)
        if base_version_id != site.draft_version_id:
            raise SiteChanged(site.draft_version_id)
        return self._insert_bundle_version(
            site,
            checked,
            author_type=author_type,
            source=source,
            base_version_id=base_version_id,
            author_user_id=author_user_id,
            note=note,
            summary=summary,
            message_id=message_id,
        )

    def _precheck_bundle_publish(self, tenant_id: UUID, site_id: UUID) -> "_PublishPrecheck | None":
        """The checks a publish makes of a chat-built draft, run without the row lock: the identity gate
        and the scan, as an error to raise or the checked bundle. None for a site with no bundle draft.
        """
        site = self.get(tenant_id, site_id)
        if site.draft_version_id is None:
            return None
        draft = self.db.get(SiteVersion, site.draft_version_id)
        if draft is None or draft.site_id != site.id or draft.bundle is None:
            return None
        error: SiteError | None = None
        checked: Bundle | None = None
        try:
            self.require_clean_bundle_identity(tenant_id, site, draft.bundle)
            checked = self._checked_bundle(draft.bundle)
        except SiteError as err:
            error = err
        pin: str | None = None
        pin_error: SiteError | None = None
        try:
            pin = self._parts_hash_for_publish()
        except SiteError as err:
            pin_error = err
        return _PublishPrecheck(draft.id, site.name, site.slug, error, checked, pin, pin_error)

    def require_scanned_version(self, version: SiteVersion) -> None:
        """A chat-built version is shown (previewed) only if it passes TODAY's contract and scan: one
        stored under looser rules is not served. 422 `invalid_bundle` / `unsafe_bundle`. A spec
        version has nothing to scan here."""
        if version.bundle is not None:
            self._checked_bundle(version.bundle)

    def _restorable_bundle(self, target: SiteVersion) -> Bundle:
        """The old bundle, checked against TODAY's contract and scan: one stored under looser rules is
        not brought back. Run before the site row is locked (a scan can take a while)."""
        try:
            return self._checked_bundle(target.bundle)
        except SiteError as err:
            raise SiteError(
                422,
                "version_not_restorable",
                "That version no longer meets the current site rules.",
                **err.extra,
            ) from err

    def _restore_bundle(
        self, site: Site, target: SiteVersion, user_id: UUID | None, checked: Bundle
    ) -> SiteVersion:
        """A new head that copies an old bundle (history is never rewritten); `checked` is the result of
        `_restorable_bundle`."""
        return self._insert_bundle_version(
            site,
            checked,
            author_type=VersionAuthor.USER,
            source=VersionSource.RESTORE,
            base_version_id=site.draft_version_id,
            author_user_id=user_id,
            note=f"Restored from version {target.version_no}",
        )

    @staticmethod
    def _parts_hash_for_publish() -> str | None:
        """The runtime build to pin on a published version: `SITE_PARTS_HASH` when set, else the one
        the renderer says it serves (`parts_runtime`). Nothing known is allowed only in dev and test
        (then nothing is pinned); anywhere else, or a malformed value, refuses the publish rather than
        ship a site that cannot say which runtime it needs."""
        value = parts_runtime.resolve() or ""
        if not value and settings.ENVIRONMENT.strip().lower() in _UNDEPLOYED_ENVIRONMENTS:
            return None
        if not parts_runtime.OVERRIDE_HASH.match(value):
            logger.error(
                "no usable parts runtime hash (SITE_PARTS_HASH is unset or malformed and the "
                "renderer's manifest could not be read): refusing to publish a bundle site"
            )
            raise SiteError(
                503,
                "parts_runtime_unavailable",
                "Publishing is unavailable right now. Please try again later.",
            )
        return value

    def _pin_bundle_for_publish(
        self,
        site: Site,
        draft: SiteVersion,
        checked: Bundle | None = None,
        pin: str | None = _UNRESOLVED,
    ) -> SiteVersion:
        """The version to publish: the draft itself when it already carries the current runtime pin,
        else a new system version copying its bundle with the pin set (history stays immutable; the
        pin is part of the published version, so it never changes after the setting does). `checked`
        is the draft's bundle when it was already checked (before the row was locked); `pin` is the
        runtime already resolved before the lock (left out: resolved here)."""
        if checked is None:
            checked = self._checked_bundle(draft.bundle)
        if pin is _UNRESOLVED:
            pin = self._parts_hash_for_publish()
        if draft.parts_hash == pin:
            return draft
        return self._insert_bundle_version(
            site,
            checked,
            author_type=VersionAuthor.SYSTEM,
            source=VersionSource.DIRECT,
            base_version_id=draft.id,
            note="Published",
            parts_hash=pin,
            parent_version_id=draft.id,
        )

    def _prune(self, site: Site) -> None:
        """Keep the newest MAX_VERSIONS_PER_SITE versions; the draft and published heads are never pruned."""
        total = int(
            self.db.execute(
                select(func.count()).select_from(SiteVersion).where(SiteVersion.site_id == site.id)
            ).scalar_one()
        )
        excess = total - MAX_VERSIONS_PER_SITE
        if excess <= 0:
            return
        pinned = {site.draft_version_id, site.published_version_id} - {None}
        victims = (
            self.db.execute(
                select(SiteVersion.id)
                .where(
                    SiteVersion.site_id == site.id, SiteVersion.id.not_in(pinned or {UUID(int=0)})
                )
                .order_by(SiteVersion.version_no)
                .limit(excess)
            )
            .scalars()
            .all()
        )
        if victims:
            self.db.execute(delete(SiteVersion).where(SiteVersion.id.in_(victims)))
            self.db.flush()

    def list_versions(
        self,
        tenant_id: UUID,
        site_id: UUID,
        *,
        limit: int = DEFAULT_VERSION_PAGE,
        before: int | None = None,
    ) -> tuple[list[SiteVersion], int | None]:
        site = self.get(tenant_id, site_id)
        limit = max(1, min(limit, MAX_VERSION_PAGE))
        stmt = (
            select(SiteVersion)
            .options(defer(SiteVersion.spec), defer(SiteVersion.bundle))
            .where(SiteVersion.site_id == site.id, SiteVersion.tenant_id == tenant_id)
            .order_by(SiteVersion.version_no.desc())
            .limit(limit + 1)
        )
        if before is not None:
            stmt = stmt.where(SiteVersion.version_no < before)
        rows = list(self.db.execute(stmt).scalars())
        next_before = rows[limit - 1].version_no if len(rows) > limit else None
        return rows[:limit], next_before

    def get_version(self, tenant_id: UUID, site_id: UUID, version_id: UUID) -> SiteVersion:
        site = self.get(tenant_id, site_id)
        version = self.db.execute(
            select(SiteVersion).where(
                SiteVersion.id == version_id,
                SiteVersion.site_id == site.id,
                SiteVersion.tenant_id == tenant_id,
            )
        ).scalar_one_or_none()
        if version is None:
            raise version_not_found()
        return version

    def restore(
        self, tenant_id: UUID, site_id: UUID, version_id: UUID, user_id: UUID | None
    ) -> SiteVersion:
        """Make an old version the draft again by writing a new version that copies its spec.

        The old spec is checked against TODAY's contract (and upgraded if it predates the latest
        schema version): a version stored under looser rules cannot be brought back unchecked.
        """
        # The scan of an old bundle runs BEFORE the row is locked, then the head is checked again
        # under the lock (a version is immutable, so what was scanned is still what is restored).
        site = self.get(tenant_id, site_id)
        target = self.get_version(tenant_id, site_id, version_id)
        if target.id == site.draft_version_id:
            raise SiteError(409, "already_current", "That version is already the current draft.")
        checked = self._restorable_bundle(target) if target.bundle is not None else None
        site = self.get(tenant_id, site_id, for_update=True)
        if target.id == site.draft_version_id:
            raise SiteError(409, "already_current", "That version is already the current draft.")
        if checked is not None:
            return self._restore_bundle(site, target, user_id, checked)
        spec, errors = migrated_spec(target.spec)
        if errors:
            raise SiteError(
                422,
                "version_not_restorable",
                "That version no longer meets the current site rules.",
                errors=errors,
            )
        return self.create_version(
            tenant_id,
            site_id,
            spec,
            author_type=VersionAuthor.USER,
            author_user_id=user_id,
            source=VersionSource.RESTORE,
            note=f"Restored from version {target.version_no}",
        )

    def move_draft(
        self, tenant_id: UUID, site_id: UUID, target_id: UUID, *, expected_current: UUID
    ) -> Site:
        """Point the draft at an existing version of this site (undo and redo). No version is
        written: history stays as it was. `expected_current` makes it safe against a concurrent
        edit: the move happens only if the draft is still the version the caller saw."""
        stale = SiteError(
            409,
            "stale_draft",
            "The site changed since you loaded it. Reload and try again.",
        )

        def stale_for(row: Site) -> SiteError | None:
            if row.draft_version_id == expected_current:
                return None
            return SiteError(
                409,
                stale.code,
                "The site changed since you loaded it. Reload and try again.",
                current_version_id=str(row.draft_version_id) if row.draft_version_id else None,
            )

        # The target is checked (a bundle is scanned) BEFORE the row is locked; the stale check is
        # made again under the lock, and only the move itself happens inside it.
        site = self.get(tenant_id, site_id)
        if (err := stale_for(site)) is not None:
            raise err
        target = self.get_version(tenant_id, site_id, target_id)
        if target.bundle is not None:
            _spec, errors = None, self._bundle_problems(target.bundle)
            current = not errors
        else:
            _spec, errors = migrated_spec(target.spec)
            current = not errors and int(target.schema_version) == LATEST_SCHEMA_VERSION
        site = self.get(tenant_id, site_id, for_update=True)
        if (err := stale_for(site)) is not None:
            raise err
        if not current:
            raise SiteError(
                422,
                "version_not_restorable",
                "That version no longer meets the current site rules.",
                errors=errors,
            )
        site.draft_version_id = target.id
        self.db.flush()
        return site

    # --- publish -----------------------------------------------------------------------------

    def require_sample_content_confirmed(
        self, tenant_id: UUID, site_id: UUID, confirmed_for: UUID | None = None
    ) -> None:
        """409 `sample_content_confirmation_required` while the chat-built draft still has sample content
        and the owner has not confirmed THIS draft's list (`confirmed_for` is the draft id the 409 gave
        them); `sample_content_changed` when they confirmed an older draft. The publish endpoint asks this
        first, so the owner is not made to wait for the quality check; `publish` asks it again under the
        row lock, against the draft it publishes."""
        site = self.get(tenant_id, site_id)
        if site.draft_version_id is None:
            return
        draft = self.db.get(SiteVersion, site.draft_version_id)
        if draft is not None and draft.site_id == site.id and draft.bundle is not None:
            require_confirmed_samples(draft.bundle, draft.id, confirmed_for)

    def publish(
        self,
        tenant_id: UUID,
        site_id: UUID,
        entitlements: Entitlements,
        expected_version_id: UUID | None = None,
        confirm_samples: UUID | None = None,
    ) -> Site:
        """Point the public site at the current draft. Atomic: any failure leaves the live site alone.

        `expected_version_id` is the draft a pre-publish check (the QA gate) looked at: if the draft
        changed in between, nothing is published (409 `draft_changed`), so an unchecked draft can
        never go live on the strength of another one's verdict.

        A chat-built draft is scanned and read by the identity gate BEFORE the site row is locked (both
        can take a while); under the lock the draft and the site's name and address are compared with
        what was checked, and a change means the checks run again."""
        precheck = self._precheck_bundle_publish(tenant_id, site_id)
        site = self.get(tenant_id, site_id, for_update=True)
        if site.status == SiteStatus.SUSPENDED:
            raise SiteError(
                403, "site_suspended", "This site is suspended and cannot be published."
            )
        entitlements.require("site_publish")
        account_state.require_active(self.db, tenant_id)
        if site.draft_version_id is None:
            raise SiteError(409, "no_draft_version", "There is nothing to publish yet.")
        if expected_version_id is not None and site.draft_version_id != expected_version_id:
            raise SiteError(
                409,
                "draft_changed",
                "The site was edited while it was being checked. Publish again.",
            )
        draft = self.db.get(SiteVersion, site.draft_version_id)
        if draft is None or draft.site_id != site.id:  # pragma: no cover - FK guarantees it
            raise SiteError(409, "no_draft_version", "There is nothing to publish yet.")
        forms = None
        if draft.bundle is not None:
            # Sample content (stand-in pictures, placeholder testimonials) goes live only when the owner
            # has been shown the list and confirmed it for THIS draft (`confirm_samples` is its id); the
            # marks stay in the data.
            require_confirmed_samples(draft.bundle, draft.id, confirm_samples)
            # A chat-built site: re-checked against today's contract and scan, then pinned to the
            # parts runtime the renderer image ships (see `_pin_bundle_for_publish`).
            checked = None
            pin = _UNRESOLVED
            if precheck is not None and precheck.matches(site, draft):
                if precheck.error is not None:
                    raise precheck.error
                if precheck.pin_error is not None:
                    raise precheck.pin_error
                checked, pin = precheck.checked, precheck.pin
            else:
                self.require_clean_bundle_identity(tenant_id, site, draft.bundle)
            draft = self._pin_bundle_for_publish(site, draft, checked, pin)
            # The forms the pages draw must agree with each other (422; nothing of the publish is kept).
            forms = distinct_forms(draft.bundle)
        else:
            # Re-checked against the CURRENT rules: a draft stored under older or looser rules (or an
            # older schema version) never goes live unchecked.
            spec, errors = migrated_spec(draft.spec)
            if errors:
                raise SiteError(
                    422, "invalid_spec", "The site content is not valid.", errors=errors
                )
            self.require_clean_identity(tenant_id, spec)
            if spec.get("slug") != site.slug or draft.schema_version != spec["schema_version"]:
                # The address was changed (or the contract moved on) after this draft was written:
                # write the fixed-up spec as a new system version (history stays immutable) and
                # publish that one.
                draft = self.create_version(
                    tenant_id,
                    site_id,
                    spec,
                    author_type=VersionAuthor.SYSTEM,
                    source=VersionSource.DIRECT,
                    note=(
                        "Address updated before publishing"
                        if spec.get("slug") != site.slug
                        else "Upgraded to the current site format before publishing"
                    ),
                )
        if forms is not None:
            # Before the "already live" return below, so publishing again heals a site that went live
            # without its forms. Same transaction and site lock as the publish itself.
            provision_bundle_forms(self.db, tenant_id, site, forms)
        # The widget credentials the served site carries. Before the "already live" return, like the
        # forms above: publishing again mints a key that is missing and switches one back on, so a
        # site published before this ran (or whose key row was lost) heals on the next publish.
        ensure_chat_key(self.db, site)
        if site.status == SiteStatus.PUBLISHED and site.published_version_id == draft.id:
            self.db.flush()
            return site  # already live with exactly this version
        site.published_version_id = draft.id
        site.status = SiteStatus.PUBLISHED
        site.published_at = datetime.now(UTC)
        site.plan_lapsed_at = None  # publishing needs the right, so any grace clock is over
        site.plan_offline_notified_at = None
        self.db.flush()
        return site

    def unpublish(self, tenant_id: UUID, site_id: UUID) -> Site:
        site = self.get(tenant_id, site_id, for_update=True)
        if site.status != SiteStatus.PUBLISHED:
            raise SiteError(409, "not_published", "This site is not published.")
        site.status = SiteStatus.DRAFT
        site.published_version_id = None
        set_chat_key_active(self.db, site, False)
        self.db.flush()
        return site

    # --- serialisation -----------------------------------------------------------------------

    def site_dict(self, site: Site, numbers: dict[UUID, int] | None = None) -> dict:
        numbers = (
            numbers
            if numbers is not None
            else self.version_numbers({site.draft_version_id, site.published_version_id})
        )
        return {
            "id": str(site.id),
            "name": site.name,
            "slug": site.slug,
            "status": site.status.value,
            "blueprint": site.blueprint,
            "draft_version_id": str(site.draft_version_id) if site.draft_version_id else None,
            "draft_version_no": (
                numbers.get(site.draft_version_id) if site.draft_version_id else None
            ),
            "published_version_id": (
                str(site.published_version_id) if site.published_version_id else None
            ),
            "published_version_no": (
                numbers.get(site.published_version_id) if site.published_version_id else None
            ),
            "has_unpublished_changes": bool(
                site.status == SiteStatus.PUBLISHED
                and site.draft_version_id != site.published_version_id
            ),
            "public_url": public_url(site),
            "buyers_must_sign_in": site.buyers_must_sign_in,
            "published_at": site.published_at.isoformat() if site.published_at else None,
            "plan_lapse": self._plan_lapse(site),
            "suspended_at": site.suspended_at.isoformat() if site.suspended_at else None,
            "suspended_reason": site.suspended_reason,
            "created_at": site.created_at.isoformat() if site.created_at else None,
            "updated_at": site.updated_at.isoformat() if site.updated_at else None,
        }

    @staticmethod
    def _plan_lapse(site: Site) -> dict | None:
        """Set while a published site's tenant has lost the right to publish: the date the site
        goes offline (14 days after the lapse was noticed) and whether it already has. Null when
        the plan is fine."""
        if site.status != SiteStatus.PUBLISHED:
            return None
        view = lapse.stored_view(site)
        if not view.lapsed or view.since is None or view.offline_at is None:
            return None
        return {
            "since": view.since.isoformat(),
            "offline_at": view.offline_at.isoformat(),
            "offline": view.offline,
        }

    def version_dict(self, version: SiteVersion, site: Site, *, with_spec: bool = False) -> dict:
        out = {
            "id": str(version.id),
            "version_no": version.version_no,
            "author_type": version.author_type.value,
            "author_user_id": str(version.author_user_id) if version.author_user_id else None,
            "source": version.source.value,
            "parent_version_id": (
                str(version.parent_version_id) if version.parent_version_id else None
            ),
            "note": version.note,
            "summary": version.summary,
            "schema_version": version.schema_version,
            "spec_bytes": version.spec_bytes,
            "base_version_id": str(version.base_version_id) if version.base_version_id else None,
            "parts_hash": version.parts_hash,
            "is_draft": version.id == site.draft_version_id,
            "is_published": version.id == site.published_version_id,
            "created_at": version.created_at.isoformat() if version.created_at else None,
        }
        if with_spec:
            out["spec"] = version.spec
            out["bundle"] = version.bundle
        return out
