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

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.api_key import APIKey, APIKeyType
from app.db.models.site import Site
from app.services.api_key_service import APIKeyService


def set_chat_key_active(db: Session, site: Site, active: bool) -> None:
    """Switch the site's chat key on or off in `api_keys`. A site that is not served has no business
    holding a working key (it is public: it sits in the page source of every visitor). Flushes."""
    if not site.chat_public_key:
        return
    prefix = site.chat_public_key[:15] + "..."
    rows = (
        db.execute(
            select(APIKey).where(
                APIKey.tenant_id == site.tenant_id,
                APIKey.key_type == APIKeyType.PUBLIC,
                APIKey.key_prefix == prefix,
                APIKey.name.like("Website chat (%"),
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.is_active = active
    db.flush()


def ensure_chat_key(db: Session, site: Site) -> str:
    """The site's chat public key, minted on first use (and switched back on if it had been turned
    off by an unpublish or a suspension). Flushes; the caller commits."""
    if site.chat_public_key:
        set_chat_key_active(db, site, True)
        return site.chat_public_key
    full_key, key_prefix, key_hash = APIKeyService(db)._generate_api_key(APIKeyType.PUBLIC)
    db.add(
        APIKey(
            tenant_id=site.tenant_id,
            key_type=APIKeyType.PUBLIC,
            key_prefix=key_prefix,
            key_hash=key_hash,
            name=f"Website chat ({site.slug})"[:100],
            is_active=True,
        )
    )
    site.chat_public_key = full_key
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
