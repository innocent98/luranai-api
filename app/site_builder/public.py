"""What the renderer reads: a host (or a version) resolved to a state, a spec and bound data.

This module only BUILDS the contract's payload (luran-sites docs/public-api.md section 1); the
routes in `app/api/v1/endpoints/site_public.py` add authentication, caching headers and the error
envelope. Rules that matter for safety:

* Only a published site's spec ever leaves. `unpublished` and `suspended` answers carry
  `spec: null` and `bound: null`; a suspended site's content is never sent, whatever else is true.
* `spec.chat` is overwritten with the platform's credentials for the site's own tenant (see
  `chatkey.stamp_chat`); nothing the tenant stored there is served.
* `bound` is read for the site's tenant only.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.api_key import APIKey
from app.db.models.site import AssetSource, Site, SiteAsset, SiteStatus, SiteVersion
from app.db.models.tenant import Tenant, TenantStatus
from app.core.config import settings
from app.site_builder import brands, lapse
from app.site_builder.addresses import alias_hosts
from app.site_builder.bound import bound_data, iso, parts_in_bundle
from app.site_builder.chatkey import stamp_chat
from app.site_builder.hosts import site_hosts
from app.site_builder.spec_check import migrated_spec

REASONS = ("abuse", "plan_lapsed", "owner_paused")


def _etag(payload: dict[str, Any]) -> str:
    """A strong tag over everything the renderer would render from: any change to the spec, the
    bound data, the state or the hosts changes it."""
    body = {k: v for k, v in payload.items() if k != "etag"}
    digest = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()
    return f'"v-{str(payload["versionId"])[:8]}-{digest[:12]}"'


def _servable_spec(version: SiteVersion, site: Site) -> dict[str, Any]:
    """The version's spec at the current contract (an older stored version is upgraded in
    memory, never rewritten), with the platform's chat credentials stamped in."""
    spec, errors = migrated_spec(version.spec)
    if errors:  # the publish step guarantees this cannot happen; refuse rather than serve it
        raise ValueError(f"version {version.id} no longer validates: {errors[:1]}")
    # The platform owns the address: a version written before a rename still names the old one.
    return stamp_chat({**spec, "slug": site.slug}, site)


def _tenant_block(db: Session, site: Site) -> datetime | None:
    """When the site's tenant was taken out of service (suspended or deactivated), else None. The
    tenant's sites stop being served with it: a takedown of an account takes its sites down."""
    tenant = db.get(Tenant, site.tenant_id)
    if tenant is None:
        return datetime.now(UTC)
    if tenant.status != TenantStatus.ACTIVE:
        return tenant.updated_at or datetime.now(UTC)
    return None


def _suspension(
    site: Site, view: lapse.Lapse, tenant_blocked: datetime | None = None
) -> tuple[str, datetime] | None:
    if site.status == SiteStatus.SUSPENDED:
        return "abuse", site.suspended_at or site.updated_at or datetime.now(UTC)
    if tenant_blocked is not None:
        return "abuse", tenant_blocked
    if site.status == SiteStatus.PUBLISHED and view.offline and view.offline_at is not None:
        return "plan_lapsed", view.offline_at
    return None


def _widget(db: Session, site: Site, state: str, bundle: dict[str, Any] | None) -> dict | None:
    """The chat widget credentials of a PUBLISHED chat-built site, or None.

    Only where the site asks for chat (a page places `<luran-chat>`): a site without one loads no
    widget script at all. The key is the site's own public key (public by design); it must exist and
    be switched on, or the widget would load and then fail its config call. A draft preview never
    carries it (the renderer loads no widget in a preview, and the draft's key may not exist yet).
    The renderer narrows this further to the pages that place the part."""
    if state != "published" or bundle is None or not site.chat_public_key or not site.chat_key_id:
        return None
    if "luran-chat" not in parts_in_bundle(bundle):
        return None
    key = db.get(APIKey, site.chat_key_id)
    if key is None or not key.is_active:
        return None
    return {"tenantId": str(site.tenant_id), "publicKey": site.chat_public_key}


def _preview_block(
    site: Site, version: SiteVersion, may_publish: bool, view: lapse.Lapse, now: datetime
) -> tuple[str, datetime] | None:
    """A preview is served only under the rules a publish follows: the plan includes publishing and
    the version's identity is not a borrowed brand. (A token minted earlier must not outlive either.)
    """
    if not may_publish:
        return "plan_lapsed", view.offline_at or now
    if version.bundle is not None:
        texts, lead = brands.identity_texts_of_bundle(
            version.bundle, site_name=site.name, slug=site.slug
        )
        if brands.check_fields(texts, site.tenant_id, lead):
            return "abuse", now
        return None
    spec, _errors = migrated_spec(version.spec)
    if spec is not None:
        texts, lead = brands.identity_texts_of_spec(spec)
        if brands.check_fields(texts, site.tenant_id, lead):
            return "abuse", now
    return None


def is_serving(db: Session, site: Site, now: datetime | None = None) -> bool:
    """Is this site showing to visitors right now? Only then may it take a form submission: not
    unpublished, not suspended, its account in service and its plan not lapsed past the grace."""
    if site.status != SiteStatus.PUBLISHED or site.published_version_id is None:
        return False
    if _tenant_block(db, site) is not None:
        return False
    view = lapse.view(site, lapse.tenant_may_publish(db, site.tenant_id), now or datetime.now(UTC))
    return not view.offline


def build(
    db: Session,
    site: Site,
    host: str,
    *,
    version: SiteVersion | None = None,
    now: datetime | None = None,
    with_options: bool = False,
    with_gallery: bool = False,
) -> dict[str, Any]:
    """The by-host body for `site` seen on `host`. With `version`, the draft-preview body for that
    version (state `draft`) unless the site is suspended. `with_options`: the renderer said it reads
    item options; `with_gallery`: that it reads every photo of an item (see `bound`)."""
    now = now or datetime.now(UTC)
    may_publish = lapse.tenant_may_publish(db, site.tenant_id)
    lapse.start_clock_if_needed(db, site, may_publish, now)
    view = lapse.view(site, may_publish, now)
    tenant_blocked = _tenant_block(db, site)
    suspension = _suspension(site, view, tenant_blocked)
    if version is not None and site.status != SiteStatus.SUSPENDED and tenant_blocked is None:
        suspension = _preview_block(site, version, may_publish, view, now)
    _hosts, primary = site_hosts(db, site)

    shown = version
    if shown is None and site.published_version_id and not suspension:
        shown = db.get(SiteVersion, site.published_version_id)
    # `versionId` and `schemaVersion` are always present in the contract: fall back to the draft
    # (or the site id) when a site has nothing live, so the keys are never missing.
    ref = (
        shown
        or (db.get(SiteVersion, site.published_version_id) if site.published_version_id else None)
        or (db.get(SiteVersion, site.draft_version_id) if site.draft_version_id else None)
    )

    if suspension:
        state = "suspended"
    elif version is not None:
        state = "draft"
    elif site.status == SiteStatus.PUBLISHED and shown is not None:
        state = "published"
    else:
        state = "unpublished"

    live = state in ("published", "draft") and shown is not None
    # A chat-built version carries a bundle and no spec; an old one the reverse. The renderer reads
    # `bundle` and `partsHash` (null for a spec site). A published version serves the runtime it was
    # pinned to at publish; a draft preview uses the runtime the image ships today.
    is_bundle = live and shown.bundle is not None
    spec = _servable_spec(shown, site) if live and not is_bundle else None
    bundle = resolve_slot_urls(db, site, shown.bundle) if is_bundle else None
    parts_hash = (
        (
            shown.parts_hash
            if state == "published"
            else (settings.SITE_PARTS_HASH or "").strip() or None
        )
        if is_bundle
        else None
    )
    payload: dict[str, Any] = {
        "state": state,
        "siteId": str(site.id),
        "versionId": str(ref.id) if ref else str(site.id),
        "etag": "",
        "schemaVersion": (
            int(spec["schema_version"]) if spec else (ref.schema_version if ref else 1)
        ),
        "host": host,
        "primaryHost": primary or host,
        "publishedAt": (
            iso(site.published_at) if site.published_at and state == "published" else None
        ),
        "suspended": state == "suspended",
        "suspension": (
            {"reason": suspension[0], "since": iso(suspension[1])} if suspension else None
        ),
        # The "Powered by Luran" mark is gone for every site (publishing already needs a paid plan).
        # The key stays because the renderer's contract requires it; the renderer ignores it.
        "plan": {"poweredByRequired": False},
        "spec": spec,
        "bundle": bundle,
        "partsHash": parts_hash,
        "widget": _widget(db, site, state, bundle),
        "bound": (
            bound_data(
                db,
                site.tenant_id,
                spec,
                site.id,
                bundle=bundle,
                with_options=with_options,
                with_gallery=with_gallery,
            )
            if live
            else None
        ),
    }
    # Stock photos the page shows, with the photographer credit the provider asks for (Unsplash requires it).
    # Present only when the page uses one, so the body of every other site is unchanged.
    credits = photo_credits(db, site, shown.bundle) if is_bundle else []
    if credits:
        payload["photoCredits"] = credits
    payload["etag"] = _etag(payload)
    return payload


def resolve_slot_urls(db: Session, site: Site, bundle: dict[str, Any]) -> dict[str, Any]:
    """The bundle as the renderer reads it: a picture slot's `ref` is the picture's address, not our asset id.

    A slot filled from the editor, a build or an edit stores the id of its `site_assets` row (so the owner's
    pictures stay ours to manage), but the renderer draws `source.ref` of an `upload` or `generated` slot as
    the image URL and shows designed fallback art for anything that is not an https Cloudinary address. This
    swaps each id for the asset's URL on the way out (a copy: the stored version is never changed). A slot
    whose asset is gone, or whose ref is already an address, is left as it is."""
    assets = bundle.get("assets")
    if not isinstance(assets, list):
        return bundle
    wanted: dict[UUID, None] = {}
    for slot in assets:
        source = slot.get("source") if isinstance(slot, dict) else None
        if isinstance(source, dict) and source.get("kind") in ("upload", "generated"):
            try:
                wanted[UUID(str(source.get("ref")))] = None
            except ValueError:
                continue
    if not wanted:
        return bundle
    urls = {
        row.id: row.url
        for row in db.execute(
            select(SiteAsset.id, SiteAsset.url).where(
                SiteAsset.id.in_(list(wanted)),
                SiteAsset.site_id == site.id,
                SiteAsset.tenant_id == site.tenant_id,
            )
        ).all()
    }
    resolved = []
    for slot in assets:
        source = slot.get("source") if isinstance(slot, dict) else None
        if isinstance(source, dict) and source.get("kind") in ("upload", "generated"):
            try:
                url = urls.get(UUID(str(source.get("ref"))))
            except ValueError:
                url = None
            if url:
                slot = {**slot, "source": {**source, "ref": url}}
        resolved.append(slot)
    return {**bundle, "assets": resolved}


def photo_credits(db: Session, site: Site, bundle: dict[str, Any]) -> list[dict[str, Any]]:
    """The photographer credits of the stock photos the bundle shows, one per photographer, in page order, each
    with the `slots` it appears in. The renderer prints them in a line at the foot of the pages that show
    those slots ("Photo by X on Unsplash")."""
    assets = bundle.get("assets")
    if not isinstance(assets, list):
        return []
    order: list[UUID] = []
    names: dict[UUID, list[str]] = {}
    for slot in assets:
        source = slot.get("source") if isinstance(slot, dict) else None
        if isinstance(source, dict) and source.get("kind") in ("upload", "generated"):
            try:
                ident = UUID(str(source.get("ref")))
            except ValueError:
                continue
            if ident not in order:
                order.append(ident)
            names.setdefault(ident, []).append(str(slot.get("slot")))
    if not order:
        return []
    rows = {
        row.id: row.credit
        for row in db.execute(
            select(SiteAsset.id, SiteAsset.credit).where(
                SiteAsset.id.in_(order),
                SiteAsset.site_id == site.id,
                SiteAsset.tenant_id == site.tenant_id,
                SiteAsset.source == AssetSource.STOCK,
            )
        ).all()
    }
    out: list[dict[str, Any]] = []
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for ident in order:
        credit = rows.get(ident)
        if not isinstance(credit, dict):
            continue
        entry: dict[str, Any] = {
            "provider": str(credit.get("provider") or ""),
            "photographer": str(credit.get("photographer") or ""),
            "photographerUrl": str(credit.get("photographer_url") or ""),
            "pageUrl": str(credit.get("page_url") or ""),
            "slots": list(names.get(ident, [])),
        }
        key = (entry["provider"], entry["photographer"])
        if not (entry["provider"] and entry["photographer"]):
            continue
        if key in by_key:  # one photographer, several photos: one credit that names every slot
            by_key[key]["slots"].extend(entry["slots"])
            continue
        by_key[key] = entry
        out.append(entry)
    return out


def hosts_body(db: Session, site: Site) -> dict[str, Any]:
    """Every host to purge for the site: the ones that serve it and, last, its redirecting old
    addresses (so a publish or takedown reaches them too). `primaryHost` is where they all end up.
    """
    hosts, primary = site_hosts(db, site)
    return {
        "siteId": str(site.id),
        "hosts": [*hosts, *[h for h in alias_hosts(db, site) if h not in hosts]],
        "primaryHost": primary,
    }


def matches_etag(header: str | None, etag: str) -> bool:
    """`If-None-Match` handling: a list of tags, weak or strong, or `*`."""
    if not header:
        return False
    if header.strip() == "*":
        return True
    wanted = etag.removeprefix("W/")
    return any(part.strip().removeprefix("W/") == wanted for part in header.split(","))


def site_by_id(db: Session, site_id: UUID) -> Site | None:
    return db.get(Site, site_id)
