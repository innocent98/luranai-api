"""Which parts-runtime build a publish pins: the one the deployed renderer actually serves.

A chat-built site loads one shared script, `/_luran/parts.<hash>.js`, and a published version records
the hash it was published with (`site_versions.parts_hash`), so a later renderer deploy never changes a
live site. The renderer image ships `public/parts/manifest.json` (`{"current": "<hash>", "hashes":
[...]}`, luran-sites `src/bundle/parts-manifest.ts`) and its Next server serves it at
`/parts/manifest.json` on its own host (the one the API's purge calls already use). So the API can ask
the renderer which runtime it serves instead of having an operator copy the hash into the env file on
every renderer deploy.

Order of authority (`resolve`):

1. `SITE_PARTS_HASH`, when set, wins. It is an explicit pin (an emergency override, or a stack with no
   reachable renderer); a value that is left set keeps winning after the renderer moves on, so leave it
   unset in normal operation.
2. Otherwise the renderer's own `current`, read from `SITE_RENDERER_PARTS_MANIFEST_URL`, or from the
   origin of `SITE_RENDERER_REVALIDATE_URL` plus `/parts/manifest.json` when that is empty. Successful
   reads are kept for `CACHE_TTL_S` seconds; a failure is never cached and never replaced by an old
   value, so a renderer that is down or answers nonsense refuses the publish (503
   `parts_runtime_unavailable`) rather than pin a site to a runtime nobody confirmed.

Nothing here runs on the public read path: a published site already carries its pin, and a draft
preview sends no hash at all (the renderer then runs its own `current`).
"""

from __future__ import annotations

import json
import re
import threading
import time
from urllib.parse import urlsplit

import httpx
from loguru import logger

from app.core.config import _PARTS_HASH_OVERRIDE, settings

MANIFEST_PATH = "/parts/manifest.json"
CACHE_TTL_S = 60.0
FETCH_TIMEOUT_S = 3.0
FETCH_TOTAL_S = 5.0
MAX_MANIFEST_BYTES = 16 * 1024
# What luran-sites writes: the first 12 hex characters of the build's sha256.
RENDERER_HASH = re.compile(r"^[0-9a-f]{12}$")
# What an operator may set by hand (looser than the renderer's own form, as before).
OVERRIDE_HASH = _PARTS_HASH_OVERRIDE

_lock = threading.Lock()
_cached: tuple[str, float] | None = None  # (hash, monotonic time it stops being fresh)


def manifest_url() -> str | None:
    """Where the renderer's manifest is read from, or None when no renderer is configured."""
    explicit = (settings.SITE_RENDERER_PARTS_MANIFEST_URL or "").strip()
    if explicit:
        return explicit
    base = urlsplit((settings.SITE_RENDERER_REVALIDATE_URL or "").strip())
    if base.scheme not in ("http", "https") or not base.netloc:
        return None
    return f"{base.scheme}://{base.netloc}{MANIFEST_PATH}"


def reset_cache() -> None:
    global _cached
    with _lock:
        _cached = None


def _parse(body: bytes) -> str | None:
    """The `current` hash of a manifest, only if it is well formed and lists that hash as served."""
    try:
        doc = json.loads(body)
    except ValueError:
        return None
    if not isinstance(doc, dict):
        return None
    current, hashes = doc.get("current"), doc.get("hashes")
    if not isinstance(current, str) or not RENDERER_HASH.match(current):
        return None
    if not isinstance(hashes, list) or current not in hashes:
        return None
    return current


def _fetch(url: str) -> tuple[int, bytes | None]:
    """GET the manifest, reading at most `MAX_MANIFEST_BYTES` of the body and giving up after
    `FETCH_TOTAL_S` in all (the per-read timeout alone would let a slow drip run on). Returns the status
    and the body, or None for the body when it is over the cap, compressed or too slow."""
    deadline = time.monotonic() + FETCH_TOTAL_S
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    with httpx.Client(timeout=FETCH_TIMEOUT_S, follow_redirects=False) as client:
        with client.stream("GET", url, headers=headers) as resp:
            if resp.status_code != 200 or resp.headers.get("content-encoding"):
                return resp.status_code, None
            chunks: list[bytes] = []
            size = 0
            for chunk in resp.iter_raw(chunk_size=4096):
                size += len(chunk)
                if size > MAX_MANIFEST_BYTES or time.monotonic() > deadline:
                    return resp.status_code, None
                chunks.append(chunk)
            return resp.status_code, b"".join(chunks)


def renderer_hash() -> str | None:
    """The runtime the deployed renderer serves now, or None (not configured, unreachable, or the
    answer is not a well-formed manifest; the reason is logged, never the response body)."""
    global _cached
    url = manifest_url()
    if url is None:
        return None
    with _lock:
        if _cached is not None and time.monotonic() < _cached[1]:
            return _cached[0]
    try:
        status, body = _fetch(url)
    except httpx.HTTPError as exc:
        logger.warning(
            "parts runtime: the renderer's manifest is unreachable ({})", type(exc).__name__
        )
        return None
    if status != 200 or body is None:
        logger.warning(
            "parts runtime: the renderer's manifest answered {} (or was larger than {} bytes)",
            status,
            MAX_MANIFEST_BYTES,
        )
        return None
    value = _parse(body)
    if value is None:
        logger.warning("parts runtime: the renderer's manifest is not a valid manifest")
        return None
    with _lock:
        _cached = (value, time.monotonic() + CACHE_TTL_S)
    return value


def resolve() -> str | None:
    """The hash to pin on a publish: the explicit setting, else the renderer's. None when neither
    gives one (the caller decides whether that is acceptable). A malformed explicit value is returned
    as it is, for the caller to refuse: it is never silently replaced by the renderer's."""
    explicit = (settings.SITE_PARTS_HASH or "").strip()
    if explicit:
        return explicit
    return renderer_hash()
