"""Free stock photos for image slots (stream Q8).

The edit assistant can ask for a stock photo by search words (`@@slot id=hero-photo alt="..." stock="wedding
photographer at work"`). The photo comes from a `StockClient` (Pexels here, a fake in tests), is downloaded to
OUR server and stored through the site image uploader as a `stock` asset, with the provider, the photographer's
name and the links kept in `site_assets.credit`. A stock photo costs no AI picture and no credits.

Why Pexels (checked 2026-12-25 against pexels.com/api/documentation): a free key for any Pexels account, 200
requests an hour and 20,000 a month by default, photos free to use, and "always credit our photographers when
possible" (we keep the credit; the dashboard shows the origin). Unsplash was rejected for now: its API terms
require hotlinking the photo URLs it returns, a download-tracking call, and an approved production app for
more than 50 requests an hour; we store our own copy. Freepik and other sites without an open API are never
scraped.

Off when `SITE_STOCK_PHOTOS_ENABLED` is false or no `PEXELS_API_KEY` is set: the assistant then says so
honestly instead of promising photos. NOT exercised against the real Pexels service by this repo's tests (no
key is available to sessions): the response shape comes from Pexels' documentation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlparse

import httpx
from loguru import logger

from app.core.config import settings

PEXELS_SEARCH = "https://api.pexels.com/v1/search"
PEXELS_PAGE = "https://www.pexels.com"
IMAGE_HOST_SUFFIX = ".pexels.com"
MAX_DOWNLOAD_BYTES = 12 * 1024 * 1024
MIN_WIDTH = 1000  # a hero photo narrower than this looks soft
PROVIDER = "pexels"

NOT_CONFIGURED = "not_configured"
NO_RESULTS = "no_results"
RATE_LIMITED = "rate_limited"
PROVIDER_AUTH = "provider_auth"
PROVIDER_ERROR = "provider_error"
DOWNLOAD_FAILED = "download_failed"
UPLOAD_FAILED = "upload_failed"

# What the owner is told for each reason (never provider text).
MESSAGES = {
    NOT_CONFIGURED: "free stock photos are not set up yet (the Luran team has to add a Pexels key)",
    NO_RESULTS: "no free photo matched those words",
    RATE_LIMITED: "the stock photo service is busy, try again in a few minutes",
    PROVIDER_AUTH: "the stock photo service refused our key (the Luran team has to check it)",
    PROVIDER_ERROR: "the stock photo service did not answer",
    DOWNLOAD_FAILED: "the photo could not be downloaded",
    UPLOAD_FAILED: "the photo could not be saved",
    "owner_photo": "that space already holds your own photo",
}


class StockError(Exception):
    """A stock photo that could not be found or fetched; `code` is a MESSAGES key."""

    def __init__(self, code: str = PROVIDER_ERROR) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class StockPhoto:
    data: bytes
    provider: str
    external_id: str
    photographer: str
    photographer_url: str
    page_url: str
    alt: str = ""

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


def _key() -> str:
    return (settings.PEXELS_API_KEY or "").strip()


def _trusted(url: object, *, host_suffix: str) -> bool:
    if not isinstance(url, str):
        return False
    parts = urlparse(url)
    return parts.scheme == "https" and (parts.hostname or "").endswith(host_suffix)


class PexelsClient:
    """Pexels' search API (`GET /v1/search`, the key sent raw in `Authorization`)."""

    def find(self, query: str, exclude: frozenset[str] = frozenset()) -> StockPhoto:
        key = _key()
        if not key:
            raise StockError(NOT_CONFIGURED)
        try:
            with httpx.Client(timeout=15, follow_redirects=False) as http:
                response = http.get(
                    PEXELS_SEARCH,
                    params={
                        "query": query[:100],
                        "orientation": "landscape",
                        "size": "large",
                        "per_page": 15,
                    },
                    headers={"Authorization": key},
                )
                if response.status_code == 429:
                    raise StockError(RATE_LIMITED)
                if response.status_code in (401, 403):
                    logger.error("Pexels refused the key (HTTP {})", response.status_code)
                    raise StockError(PROVIDER_AUTH)
                if response.status_code != 200:
                    logger.warning("Pexels search answered HTTP {}", response.status_code)
                    raise StockError(PROVIDER_ERROR)
                photos = response.json().get("photos") or []
                pick = self._pick(photos, exclude)
                if pick is None:
                    raise StockError(NO_RESULTS)
                src = (pick.get("src") or {}).get("large2x") or (pick.get("src") or {}).get("large")
                if not _trusted(src, host_suffix=IMAGE_HOST_SUFFIX):
                    raise StockError(PROVIDER_ERROR)
                data = self._download(http, src)
        except StockError:
            raise
        except Exception as exc:  # noqa: BLE001 - never leak provider text to the customer
            logger.warning("Pexels lookup failed: {}", type(exc).__name__)
            raise StockError(PROVIDER_ERROR) from exc
        page = pick.get("url") if _trusted(pick.get("url"), host_suffix=".pexels.com") else ""
        profile = pick.get("photographer_url")
        return StockPhoto(
            data=data,
            provider=PROVIDER,
            external_id=str(pick.get("id")),
            photographer=str(pick.get("photographer") or "")[:120],
            photographer_url=profile if _trusted(profile, host_suffix=".pexels.com") else "",
            page_url=page or PEXELS_PAGE,
            alt=str(pick.get("alt") or "")[:160],
        )

    @staticmethod
    def _pick(photos: list[dict], exclude: frozenset[str]) -> dict | None:
        fresh = [p for p in photos if str(p.get("id")) not in exclude]
        wide = [p for p in fresh if int(p.get("width") or 0) >= MIN_WIDTH]
        return (wide or fresh or [None])[0]

    @staticmethod
    def _download(http: httpx.Client, url: str) -> bytes:
        with http.stream("GET", url) as response:
            if response.status_code != 200:
                raise StockError(DOWNLOAD_FAILED)
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_DOWNLOAD_BYTES:
                    raise StockError(DOWNLOAD_FAILED)
        if not body:
            raise StockError(DOWNLOAD_FAILED)
        return bytes(body)


_client: StockClient | None = None


def set_stock_client(client: StockClient | None) -> None:
    """Swap the provider (tests); `None` restores the configured one."""
    global _client
    _client = client


def available() -> bool:
    """Can a stock photo be fetched now: the switch is on and there is a key (or a test client)."""
    return settings.SITE_STOCK_PHOTOS_ENABLED and (_client is not None or bool(_key()))


def get_stock_client() -> StockClient:
    if not settings.SITE_STOCK_PHOTOS_ENABLED or not available():
        raise StockError(NOT_CONFIGURED)
    return _client or PexelsClient()
