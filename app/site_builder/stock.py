"""Free stock photos for image slots (stream Q8).

The edit assistant can ask for a stock photo by search words (`@@slot id=hero-photo alt="..." stock="wedding
photographer at work"`). The photo comes from a `StockClient`, is recorded as a `stock` asset with the
photographer's credit (`site_assets.credit`), and fills the slot. A stock photo costs no AI picture and no credits.

Two providers behind one interface, tried in this order (a provider with no key, or switched off, is skipped):

* **Pixabay** (`PIXABAY_API_KEY`), FIRST and the only one on by default. Its API docs (read 2026-12-25) say permanent
  hotlinking is not allowed ("download them to your server first"), search results must be cached for 24 hours,
  and the limit is 100 requests a minute per key. The only credit it asks for is where its search results are
  shown to users, which this product never does, so a Pixabay photo carries no visitor-facing credit. A photo is
  downloaded to OUR server (size cap `MAX_DOWNLOAD_BYTES`, `DOWNLOAD_DEADLINE_S` in total) and stored through the
  site image uploader; the bundle gets our own Cloudinary address. Any failure leaves the slot empty with a
  plain reason, never a failed build.
* **Unsplash** (`UNSPLASH_ACCESS_KEY`), OFF unless `SITE_STOCK_UNSPLASH_ENABLED=true`. Its API guidelines (read
  2026-12-25) say every use must **hotlink** the `photo.urls` addresses the API returns (keeping the `ixid`
  parameter), must call the photo's `links.download_location` endpoint when a photo is chosen ("download
  tracking"), and must VISIBLY credit the photographer and Unsplash with links carrying
  `utm_source=<app>&utm_medium=referral`. The owner decided (2026-12-25) that visitors see no photo credit, so
  Unsplash must not be used uncredited and is switched off. The code stays; turning the flag on REQUIRES showing
  the credit again (the renderer's per-image label was removed in luran-sites PR #36 and lives in its git
  history; `public.photo_credits` still sends the data). Rate limit: 50 requests an hour for a demo app, 1000
  after Unsplash approves the app for production; each photo takes two.

Pexels was the first choice but no longer issues API keys. Freepik and any site without an open API are never
scraped. With no key at all `available()` is false and the assistant says so honestly. NOT exercised against the
real services by this repo's tests (no keys are available to sessions): the response shapes come from their docs.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlsplit, urlunsplit

import httpx
from loguru import logger

from app.core.config import settings

UNSPLASH_SEARCH = "https://api.unsplash.com/search/photos"
UNSPLASH_HOME = "https://unsplash.com/"
UNSPLASH_IMAGE_HOST = "images.unsplash.com"
UNSPLASH_API_HOST = "api.unsplash.com"
UTM = "utm_source=luran&utm_medium=referral"
PIXABAY_SEARCH = "https://pixabay.com/api/"
PIXABAY_HOME = "https://pixabay.com/"
MAX_DOWNLOAD_BYTES = 12 * 1024 * 1024
MIN_WIDTH = 1000  # a hero photo narrower than this looks soft
IMAGE_PARAMS = "w=1600&q=80"  # added to an Unsplash address (its own `ixid` is kept)
MAX_URL_CHARS = (
    200  # a slot's `ref` may hold at most this many characters (the bundle schema's limit)
)
DOWNLOAD_DEADLINE_S = 20  # a Pixabay photo that takes longer than this in total is given up on
CACHE_SECONDS = 24 * 3600  # Pixabay: "requests must be cached for 24 hours"
UNSPLASH = "unsplash"
PIXABAY = "pixabay"

NOT_CONFIGURED = "not_configured"
NO_RESULTS = "no_results"
RATE_LIMITED = "rate_limited"
PROVIDER_AUTH = "provider_auth"
PROVIDER_ERROR = "provider_error"
DOWNLOAD_FAILED = "download_failed"
UPLOAD_FAILED = "upload_failed"
TIMED_OUT = "timed_out"

# What the owner is told for each reason (never provider text).
MESSAGES = {
    NOT_CONFIGURED: "free stock photos are not set up yet (the Luran team has to add a Pixabay key)",
    NO_RESULTS: "no free photo matched those words",
    RATE_LIMITED: "the free photo allowance for this hour is used up, try again later",
    PROVIDER_AUTH: "the stock photo service refused our key (the Luran team has to check it)",
    PROVIDER_ERROR: "the stock photo service did not answer",
    DOWNLOAD_FAILED: "the photo could not be downloaded",
    UPLOAD_FAILED: "the photo could not be saved",
    TIMED_OUT: "the photo search took too long",
    "owner_photo": "that space already holds your own photo",
}
PROVIDER_NAMES = {UNSPLASH: "Unsplash", PIXABAY: "Pixabay"}


class StockError(Exception):
    """A stock photo that could not be found or fetched; `code` is a MESSAGES key."""

    def __init__(self, code: str = PROVIDER_ERROR) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class StockPhoto:
    """One chosen photo. Either `data` (bytes to store ourselves: Pixabay) or `url` (an address the page hotlinks:
    Unsplash). `track_url` is Unsplash's download-tracking endpoint."""

    provider: str
    external_id: str
    photographer: str
    photographer_url: str
    page_url: str
    alt: str = ""
    data: bytes | None = None
    url: str | None = None
    width: int | None = None
    height: int | None = None
    track_url: str | None = None

    def credit(self) -> dict[str, str]:
        return {
            "provider": self.provider,
            "photographer": self.photographer,
            "photographer_url": self.photographer_url,
            "page_url": self.page_url,
        }


class StockClient(Protocol):
    def find(self, query: str, exclude: frozenset[str] = frozenset()) -> StockPhoto:
        """One landscape photo for `query` whose id is not in `exclude`. Raises `StockError`."""
        ...

    def track(self, photo: StockPhoto) -> None:
        """Tell the provider the photo was chosen (Unsplash's download tracking). Best effort, never raises."""
        ...


def _trusted(url: object, *, host: str | None = None, suffix: str | None = None) -> bool:
    """An https address on exactly `host`, or on a host ending in `suffix`."""
    if not isinstance(url, str):
        return False
    parts = urlparse(url)
    name = parts.hostname or ""
    if parts.scheme != "https":
        return False
    if host is not None:
        return name == host
    return bool(suffix) and name.endswith(suffix or "")


def _with_utm(url: str) -> str:
    return f"{url}{'&' if '?' in url else '?'}{UTM}"


def hotlink(raw: str) -> str | None:
    """The address a page hotlinks: Unsplash's own `urls.raw` with only the size asked for added. Its `ixid`
    parameter (Unsplash counts views with it) is always kept; `ixlib` (the library that built the link) is
    dropped when the address would not fit a slot. None when it still does not fit."""
    url = f"{raw}{'&' if '?' in raw else '?'}{IMAGE_PARAMS}"
    if len(url) > MAX_URL_CHARS:
        parts = urlsplit(raw)
        kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "ixlib"]
        base = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), ""))
        url = f"{base}{'&' if kept else '?'}{IMAGE_PARAMS}"
    if len(url) > MAX_URL_CHARS or "ixid=" not in url:
        return None
    return url


def _check(response: httpx.Response) -> None:
    if response.status_code == 429 or (
        response.status_code == 403 and "rate" in response.text[:200].lower()
    ):
        raise StockError(RATE_LIMITED)
    if response.status_code in (400, 401, 403):
        logger.error("stock provider refused the request (HTTP {})", response.status_code)
        raise StockError(PROVIDER_AUTH)
    if response.status_code != 200:
        logger.warning("stock provider answered HTTP {}", response.status_code)
        raise StockError(PROVIDER_ERROR)


class UnsplashClient:
    """Unsplash's search API (`GET /search/photos`, `Authorization: Client-ID <access key>`).

    A new app is in Demo mode: **50 requests an hour** for the whole key until Unsplash approves production use
    (1000 an hour). So search results are cached for an hour (the same words from any customer cost one request),
    and when Unsplash reports none left (`X-Ratelimit-Remaining: 0`, or HTTP 403 "Rate Limit Exceeded") the client
    stops calling it for ten minutes and answers `rate_limited` at once, which the owner sees as a plain sentence.
    """

    CACHE_SECONDS = 3600
    BACKOFF_SECONDS = 600

    def __init__(self, key: str) -> None:
        self.key = key
        self._cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._blocked_until = 0.0
        self._lock = threading.Lock()

    def _results(self, query: str) -> list[dict[str, Any]]:
        norm = " ".join(query.lower().split())[:100]
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(norm)
            if hit and now - hit[0] < self.CACHE_SECONDS:
                return hit[1]
            if now < self._blocked_until:
                raise StockError(RATE_LIMITED)
        try:
            with httpx.Client(timeout=15, follow_redirects=False) as http:
                response = http.get(
                    UNSPLASH_SEARCH,
                    params={
                        "query": norm,
                        "orientation": "landscape",
                        "per_page": 15,
                        "content_filter": "high",
                    },
                    headers=self._headers(),
                )
        except Exception as exc:  # noqa: BLE001 - never leak provider text to the customer
            logger.warning("Unsplash lookup failed: {}", type(exc).__name__)
            raise StockError(PROVIDER_ERROR) from exc
        remaining = response.headers.get("x-ratelimit-remaining")
        try:
            _check(response)
        except StockError as err:
            if err.code == RATE_LIMITED:
                self._back_off()
            raise
        if remaining is not None and remaining.strip() == "0":
            self._back_off()  # this answer is good; the next call would not be
        results = response.json().get("results") or []
        with self._lock:
            if len(self._cache) > 200:
                self._cache.pop(next(iter(self._cache)))
            self._cache[norm] = (now, results)
        return results

    def _back_off(self) -> None:
        logger.warning(
            "Unsplash rate limit reached (demo apps get 50 requests an hour): pausing for {} s",
            self.BACKOFF_SECONDS,
        )
        with self._lock:
            self._blocked_until = time.monotonic() + self.BACKOFF_SECONDS

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Client-ID {self.key}", "Accept-Version": "v1"}

    def find(self, query: str, exclude: frozenset[str] = frozenset()) -> StockPhoto:
        results = self._results(query)
        fresh = [r for r in results if str(r.get("id")) not in exclude]
        # Wide enough first; only a photo whose address fits a slot is used (see `hotlink`).
        fresh.sort(key=lambda r: int(r.get("width") or 0) < MIN_WIDTH)
        for pick in fresh:
            photo = self._photo(pick)
            if photo is not None:
                return photo
        raise StockError(NO_RESULTS)

    @staticmethod
    def _photo(pick: dict[str, Any]) -> StockPhoto | None:
        raw = (pick.get("urls") or {}).get("raw")
        user = pick.get("user") or {}
        profile = (user.get("links") or {}).get("html")
        page = (pick.get("links") or {}).get("html")
        track = (pick.get("links") or {}).get("download_location")
        if not _trusted(raw, host=UNSPLASH_IMAGE_HOST) or not _trusted(
            profile, host="unsplash.com"
        ):
            return None
        url = hotlink(str(raw))
        if url is None:
            return None
        return StockPhoto(
            provider=UNSPLASH,
            external_id=str(pick.get("id")),
            photographer=str(user.get("name") or user.get("username") or "")[:120],
            photographer_url=_with_utm(str(profile)),
            page_url=_with_utm(str(page)) if _trusted(page, host="unsplash.com") else UNSPLASH_HOME,
            alt=str(pick.get("alt_description") or "")[:160],
            url=url,
            width=int(pick.get("width") or 0) or None,
            height=int(pick.get("height") or 0) or None,
            track_url=str(track) if _trusted(track, host=UNSPLASH_API_HOST) else None,
        )

    def track(self, photo: StockPhoto) -> None:
        if not photo.track_url:
            return
        try:
            with httpx.Client(timeout=10, follow_redirects=False) as http:
                response = http.get(photo.track_url, headers=self._headers())
            if response.status_code != 200:
                logger.warning("Unsplash download tracking answered HTTP {}", response.status_code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Unsplash download tracking failed: {}", type(exc).__name__)


class PixabayClient:
    """Pixabay's search API (`GET /api/?key=...`). Its images are downloaded and stored by us (no hotlinking)."""

    def __init__(self, key: str) -> None:
        self.key = key
        self._cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._lock = threading.Lock()

    def _hits(self, http: httpx.Client, query: str) -> list[dict[str, Any]]:
        key = " ".join(query.lower().split())
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < CACHE_SECONDS:
                return hit[1]
        response = http.get(
            PIXABAY_SEARCH,
            params={
                "key": self.key,
                "q": query[:100],
                "image_type": "photo",
                "orientation": "horizontal",
                "min_width": MIN_WIDTH,
                "per_page": 20,
                "safesearch": "true",
            },
        )
        _check(response)
        hits = response.json().get("hits") or []
        with self._lock:
            if len(self._cache) > 200:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = (now, hits)
        return hits

    def find(self, query: str, exclude: frozenset[str] = frozenset()) -> StockPhoto:
        try:
            with httpx.Client(timeout=15, follow_redirects=False) as http:
                hits = self._hits(http, query)
                pick = next((h for h in hits if str(h.get("id")) not in exclude), None)
                if pick is None:
                    raise StockError(NO_RESULTS)
                source = pick.get("largeImageURL")
                if not (
                    _trusted(source, host="pixabay.com") or _trusted(source, suffix=".pixabay.com")
                ):
                    raise StockError(PROVIDER_ERROR)
                data = self._download(http, str(source))
        except StockError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Pixabay lookup failed: {}", type(exc).__name__)
            raise StockError(PROVIDER_ERROR) from exc
        user = str(pick.get("user") or "")
        profile = f"https://pixabay.com/users/{quote(user)}-{pick.get('user_id')}/" if user else ""
        page = pick.get("pageURL")
        return StockPhoto(
            provider=PIXABAY,
            external_id=str(pick.get("id")),
            photographer=user[:120],
            photographer_url=profile,
            page_url=str(page) if _trusted(page, host="pixabay.com") else PIXABAY_HOME,
            alt=str(pick.get("tags") or "")[:160],
            data=data,
            width=int(pick.get("imageWidth") or 0) or None,
            height=int(pick.get("imageHeight") or 0) or None,
        )

    @staticmethod
    def _download(http: httpx.Client, url: str) -> bytes:
        started = time.monotonic()
        with http.stream("GET", url) as response:
            if response.status_code != 200:
                raise StockError(DOWNLOAD_FAILED)
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > MAX_DOWNLOAD_BYTES:
                raise StockError(DOWNLOAD_FAILED)
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if (
                    len(body) > MAX_DOWNLOAD_BYTES
                    or time.monotonic() - started > DOWNLOAD_DEADLINE_S
                ):
                    raise StockError(DOWNLOAD_FAILED)
        if not body:
            raise StockError(DOWNLOAD_FAILED)
        return bytes(body)

    def track(self, photo: StockPhoto) -> None:
        return None


class ChainClient:
    """The configured providers in order; the next one is tried when one has no result or is not answering."""

    def __init__(self, clients: dict[str, StockClient]) -> None:
        self.clients = clients

    def find(self, query: str, exclude: frozenset[str] = frozenset()) -> StockPhoto:
        last: StockError = StockError(NOT_CONFIGURED)
        for name, client in self.clients.items():
            try:
                return client.find(query, exclude)
            except StockError as err:
                logger.info("stock provider {} gave {} for a search", name, err.code)
                last = err
        raise last

    def track(self, photo: StockPhoto) -> None:
        client = self.clients.get(photo.provider)
        if client is not None:
            client.track(photo)


def _key(value: str | None) -> str:
    return (value or "").strip()


_client: StockClient | None = None
_chain: ChainClient | None = None


def set_stock_client(client: StockClient | None) -> None:
    """Swap the provider (tests); `None` restores the configured ones."""
    global _client
    _client = client


def _unsplash_key() -> str:
    """The Unsplash key, or "" while Unsplash is switched off (its terms need a visible credit; see the module doc)."""
    return _key(settings.UNSPLASH_ACCESS_KEY) if settings.SITE_STOCK_UNSPLASH_ENABLED else ""


def configured() -> dict[str, StockClient]:
    """The providers to try, in order: Pixabay, then Unsplash when it is switched on."""
    clients: dict[str, StockClient] = {}
    if _key(settings.PIXABAY_API_KEY):
        clients[PIXABAY] = PixabayClient(_key(settings.PIXABAY_API_KEY))
    if _unsplash_key():
        clients[UNSPLASH] = UnsplashClient(_unsplash_key())
    return clients


def available() -> bool:
    """Can a stock photo be fetched now: the switch is on and at least one provider has a key (or a test client)."""
    if not settings.SITE_STOCK_PHOTOS_ENABLED:
        return False
    return _client is not None or bool(_unsplash_key() or _key(settings.PIXABAY_API_KEY))


def get_stock_client() -> StockClient:
    global _chain
    if not available():
        raise StockError(NOT_CONFIGURED)
    if _client is not None:
        return _client
    clients = configured()
    # One chain per process: Pixabay's 24 hour result cache lives in its client. Rebuilt when the keys change.
    keys = [(n, getattr(c, "key", "")) for n, c in clients.items()]
    if _chain is None or [(n, getattr(c, "key", "")) for n, c in _chain.clients.items()] != keys:
        _chain = ChainClient(clients)
    return _chain
