"""The chat widget credentials of a published site (`spec.chat.tenantId` / `publicKey`).

Never tenant-editable: the generator and the edit guard refuse to write them, and whatever a stored
spec holds there is overwritten when the spec is served. `ensure_chat_key` mints the site's public
key (`pk_live_...`, public by design) once, at its first publish; the key is stored hashed in
`api_keys` like every other key (so the widget API authenticates it the usual way) and in
plaintext on the site row, because the platform must put it into the served spec on every request.
"""

from __future__ import annotations

import copy
from typing import Any

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.api_key import APIKey, APIKeyType
from app.db.models.site import Site, SiteStatus
from app.db.models.tenant import Tenant, TenantStatus
from app.services.api_key_service import APIKeyService


def owning_site(db: Session, key_id: UUID) -> Site | None:
    """The site that owns this `api_keys` row as its chat key, if any."""
    return db.execute(select(Site).where(Site.chat_key_id == key_id)).scalar_one_or_none()


def set_chat_key_active(db: Session, site: Site, active: bool) -> None:
    """Switch the site's chat key on or off, by id. A site that is not served has no business holding
    a working key (it is public: it sits in the page source of every visitor).

    Switching ON needs the tenant to be ACTIVE: publishing or lifting a suspension never revives a
    key of a suspended or deactivated account. Note that publish and unsuspend DO switch the key on
    again even if the owner had switched it off by hand; site keys are managed with the site and the
    tenant API refuses to change them. Flushes."""
    if not site.chat_key_id:
        return
    key = db.get(APIKey, site.chat_key_id)
    if key is None:
        return
    if active:
        tenant = db.get(Tenant, site.tenant_id)
        if tenant is None or tenant.status != TenantStatus.ACTIVE:
            return
    key.is_active = active
    db.flush()


def key_is_servable(db: Session, key: APIKey) -> bool:
    """Widget authentication for a site's chat key: only while the site is published and its tenant is
    active. (Defence in depth: the switch above already turns the key off on takedown; this refuses
    it even if something turned it back on.) Keys that belong to no site are not affected."""
    site = owning_site(db, key.id)
    if site is None:
        return True
    if site.status != SiteStatus.PUBLISHED:
        return False
    tenant = db.get(Tenant, site.tenant_id)
    return tenant is not None and tenant.status == TenantStatus.ACTIVE


def ensure_chat_key(db: Session, site: Site) -> str:
    """The site's chat public key, minted on first use (and switched back on if an unpublish or a
    suspension had turned it off). If the key row is gone, a new one is minted. Flushes; the caller
    commits."""
    if site.chat_public_key and site.chat_key_id and db.get(APIKey, site.chat_key_id) is not None:
        set_chat_key_active(db, site, True)
        return site.chat_public_key
    full_key, key_prefix, key_hash = APIKeyService(db)._generate_api_key(APIKeyType.PUBLIC)
    row = APIKey(
        tenant_id=site.tenant_id,
        key_type=APIKeyType.PUBLIC,
        key_prefix=key_prefix,
        key_hash=key_hash,
        name=f"Website chat ({site.slug})"[:100],
        is_active=True,
    )
    db.add(row)
    db.flush()
    site.chat_public_key = full_key
    site.chat_key_id = row.id
    db.flush()
    return full_key


def stamp_chat(spec: dict[str, Any], site: Site) -> dict[str, Any]:
    """A copy of `spec` whose `chat` carries the platform's credentials for this site's tenant.

    Whatever the stored spec says about `tenantId` / `publicKey` is discarded. When chat is off, or
    the site has no key yet, both are removed, so the renderer (which loads the widget only when
    `enabled` and both values are present) shows no chat rather than someone else's.
    """
    out = copy.deepcopy(spec)
    chat = out.get("chat")
    if not isinstance(chat, dict):
        return out
    chat.pop("tenantId", None)
    chat.pop("publicKey", None)
    if chat.get("enabled") and site.chat_public_key:
        chat["tenantId"] = str(site.tenant_id)
        chat["publicKey"] = site.chat_public_key
    return out
