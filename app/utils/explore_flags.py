"""Kill switches for Explore features, read at call time so flipping a setting takes effect."""

from fastapi import HTTPException, status

from app.core.config import settings


def interactions_enabled() -> bool:
    return bool(settings.EXPLORE_INTERACTIONS_ENABLED)


async def require_interactions_enabled() -> None:
    """Route dependency: a dark feature is a plain 404, before auth or any rate-limit budget."""
    if not interactions_enabled():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
