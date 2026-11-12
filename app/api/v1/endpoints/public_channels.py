"""Public (no-auth) channel post permalink, for shared links."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.channel_engagement import PublicChannelPost
from app.services.channel_permalink_service import ChannelPermalinkService
from app.utils.explore_flags import require_interactions_enabled
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    public_channel_rate_limiter,
)

router = APIRouter()


async def public_channel_rate_limit(request: Request) -> None:
    """Per-IP budget; the flag dependency runs first so a dark route spends none."""
    identifier = request.client.host if request.client else "unknown"
    await enforce_identifier_limit_nonblocking(public_channel_rate_limiter, identifier)


@router.get(
    "/channels/{post_id}",
    response_model=PublicChannelPost,
    dependencies=[Depends(require_interactions_enabled), Depends(public_channel_rate_limit)],
)
def get_public_channel_post(
    post_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicChannelPost:
    post = ChannelPermalinkService(db).get(post_id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel post not found")
    response.headers["Cache-Control"] = "public, max-age=60"
    return post
