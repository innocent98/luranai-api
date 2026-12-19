"""Signed, expiring preview tokens for the editor's iframe (public-api.md section 6).

The dashboard embeds `https://<slug>.<sites-domain>/<path>?preview=1&pt=<token>`. The token is a JWT
signed with Ed25519 (`alg: EdDSA`, header `typ: luran-preview` and a `kid`); the renderer holds only
the PUBLIC key. It names exactly one site and one version, lives at most 30 minutes, and carries a
unique `jti`. It is minted only for a site of the caller's own tenant and only for a version of that
site; a suspended site gets none, nor does an account that is not active, whose plan does not include
publishing, or whose version poses as a well-known brand (the same gates a publish meets).

The private key comes from `SITE_PREVIEW_PRIVATE_KEY` and is never logged or returned.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core.config import settings
from app.db.models.site import Site, SiteStatus
from app.site_builder.errors import SiteError
from app.site_builder.hosts import subdomain_host

ISSUER = "luran-api"
AUDIENCE = "luran-renderer-preview"
TOKEN_TYPE = "luran-preview"
MAX_TTL_SECONDS = 1800
MAX_PATH = 200


def _private_key() -> Ed25519PrivateKey:
    raw = (settings.SITE_PREVIEW_PRIVATE_KEY or "").strip().replace("\\n", "\n")
    if not raw:
        raise SiteError(503, "preview_not_configured", "Previews are not available yet.")
    try:
        key = serialization.load_pem_private_key(raw.encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise SiteError(503, "preview_not_configured", "Previews are not available yet.") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise SiteError(503, "preview_not_configured", "Previews are not available yet.")
    return key


def ttl_seconds() -> int:
    return max(60, min(int(settings.SITE_PREVIEW_TTL_SECONDS), MAX_TTL_SECONDS))


def clean_path(path: str | None) -> str:
    """A site-relative path for the iframe: starts with one `/`, no query, fragment, scheme,
    backslash, control or non-ASCII character (it is appended to the site's own origin)."""
    path = path or "/"
    ok = (
        path.startswith("/")
        and not path.startswith("//")
        and len(path) <= MAX_PATH
        and all(32 < ord(c) < 127 and c not in "?#\\" for c in path)
        and ".." not in path.split("/")
    )
    if not ok:
        raise SiteError(
            422, "invalid_path", "The preview path must be a path on the site, like /about."
        )
    return path


def mint(site: Site, version_id: uuid.UUID, path: str | None, now: datetime | None = None) -> dict:
    """Sign a token for (site, version) and build the iframe URL. Raises SiteError."""
    if site.status == SiteStatus.SUSPENDED:
        raise SiteError(403, "site_suspended", "This site is suspended.")
    return mint_url(site.id, site.slug, version_id, path, now)


def mint_url(
    site_id: uuid.UUID,
    slug: str,
    version_id: uuid.UUID,
    path: str | None,
    now: datetime | None = None,
) -> dict:
    """The signing and URL building behind `mint`, for a caller that holds the ids but not the row
    (the publish-time QA gate renders the exact draft it is about to publish). It does not check
    the site's status: the caller has already passed the gates `mint` documents."""
    host = subdomain_host(slug)
    if not host:
        raise SiteError(503, "preview_not_configured", "Previews are not available yet.")
    path = clean_path(path)
    key = _private_key()
    now = now or datetime.now(UTC)
    expires = now + timedelta(seconds=ttl_seconds())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": str(site_id),
        "ver": str(version_id),
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(
        claims,
        key,
        algorithm="EdDSA",
        headers={"typ": TOKEN_TYPE, "kid": settings.SITE_PREVIEW_KEY_ID},
    )
    url = f"https://{host}{quote(path, safe='/-._~!$&()*+,;=:@%')}?preview=1&pt={token}"
    return {"url": url, "expiresAt": expires.strftime("%Y-%m-%dT%H:%M:%SZ")}
