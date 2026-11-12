"""Customer follow and channels endpoints."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_customer, get_db
from app.schemas.customer_auth import CustomerUserResponse
from app.schemas.channel_engagement import PostEngagement, ReactionIn
from app.schemas.customer_engagement import (
    CustomerChannelPostDetail,
    CustomerFollowNotificationsUpdate,
    CustomerFollowResponse,
    CustomerFollowStatusResponse,
)
from app.services.channel_reaction_service import ChannelReactionService, PostNotVisible
from app.services.customer_engagement_service import CustomerEngagementService
from app.utils.explore_flags import require_interactions_enabled
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    explore_reactions_rate_limiter,
)

router = APIRouter()


def _require_published_at(value: datetime | None) -> datetime:
    """Narrow a published-post timestamp to non-null at the response edge.

    The service queries TenantChannelPost rows with status=PUBLISHED and
    published_at IS NOT NULL — this assertion converts that runtime invariant
    into a type narrow for the response schema, which requires a non-null
    datetime. A None here would indicate a service-level invariant break.
    """
    if value is None:
        raise RuntimeError("Published channel post is missing published_at timestamp")
    return value


async def explore_reactions_rate_limit(
    current_customer: CustomerUserResponse = Depends(get_current_customer),
) -> None:
    """60 reaction writes/min per customer (PUT and DELETE share it), keyed on the JWT id.

    Runs after the flag dependency (a dark route spends no budget) and after authentication
    (a 401 spends none either). Non-blocking and atomic.
    """
    await enforce_identifier_limit_nonblocking(
        explore_reactions_rate_limiter, str(current_customer.id)
    )


_REACTION_DEPENDENCIES = [
    Depends(require_interactions_enabled),
    Depends(explore_reactions_rate_limit),
]


@router.put(
    "/channels/{post_id}/reaction",
    response_model=PostEngagement,
    status_code=status.HTTP_200_OK,
    dependencies=_REACTION_DEPENDENCIES,
)
def put_channel_post_reaction(
    post_id: UUID,
    body: ReactionIn,
    db: Session = Depends(get_db),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
):
    try:
        return ChannelReactionService(db).set_reaction(current_customer.id, post_id, body.type)
    except PostNotVisible:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Channel post not found"
        ) from None


@router.delete(
    "/channels/{post_id}/reaction",
    response_model=PostEngagement,
    status_code=status.HTTP_200_OK,
    dependencies=_REACTION_DEPENDENCIES,
)
def delete_channel_post_reaction(
    post_id: UUID,
    db: Session = Depends(get_db),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
):
    try:
        return ChannelReactionService(db).clear_reaction(current_customer.id, post_id)
    except PostNotVisible:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Channel post not found"
        ) from None


@router.get("/follows", response_model=list[CustomerFollowResponse], status_code=status.HTTP_200_OK)
def list_customer_follows(
    db: Session = Depends(get_db),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
):
    service = CustomerEngagementService(db)
    rows = service.list_follows(current_customer.id)
    return [
        CustomerFollowResponse(
            tenant_id=tenant.id,
            business_name=tenant.display_name,
            business_slug=tenant.public_slug,
            business_logo_url=tenant.widget_logo_url,
            business_description=tenant.description,
            notifications_enabled=follow.notifications_enabled,
            followed_at=follow.created_at,
            latest_post_title=post.title if post else None,
            latest_post_published_at=post.published_at if post else None,
        )
        for follow, tenant, post in rows
    ]


@router.get(
    "/follows/{tenant_id}/status",
    response_model=CustomerFollowStatusResponse,
    status_code=status.HTTP_200_OK,
)
def get_follow_status(
    tenant_id: UUID,
    db: Session = Depends(get_db),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
):
    service = CustomerEngagementService(db)
    tenant = service.get_tenant(tenant_id)
    if not tenant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business not found")

    follow = service.get_follow(current_customer.id, tenant_id)
    return CustomerFollowStatusResponse(
        tenant_id=tenant_id,
        is_following=follow is not None,
        follower_count=service.follower_count(tenant_id),
        published_post_count=service.published_post_count(tenant_id),
        notifications_enabled=follow.notifications_enabled if follow else None,
    )


@router.post(
    "/follows/{tenant_id}",
    response_model=CustomerFollowStatusResponse,
    status_code=status.HTTP_201_CREATED,
)
def follow_business(
    tenant_id: UUID,
    db: Session = Depends(get_db),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
):
    service = CustomerEngagementService(db)
    try:
        follow = service.follow_business(current_customer.id, tenant_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return CustomerFollowStatusResponse(
        tenant_id=tenant_id,
        is_following=True,
        follower_count=service.follower_count(tenant_id),
        published_post_count=service.published_post_count(tenant_id),
        notifications_enabled=follow.notifications_enabled,
    )


@router.patch(
    "/follows/{tenant_id}/notifications",
    response_model=CustomerFollowStatusResponse,
    status_code=status.HTTP_200_OK,
)
def update_follow_notifications(
    tenant_id: UUID,
    payload: CustomerFollowNotificationsUpdate,
    db: Session = Depends(get_db),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
):
    service = CustomerEngagementService(db)
    try:
        follow = service.set_follow_notifications(
            current_customer.id, tenant_id, payload.notifications_enabled
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return CustomerFollowStatusResponse(
        tenant_id=tenant_id,
        is_following=True,
        follower_count=service.follower_count(tenant_id),
        published_post_count=service.published_post_count(tenant_id),
        notifications_enabled=follow.notifications_enabled,
    )


@router.delete(
    "/follows/{tenant_id}",
    response_model=CustomerFollowStatusResponse,
    status_code=status.HTTP_200_OK,
)
def unfollow_business(
    tenant_id: UUID,
    db: Session = Depends(get_db),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
):
    service = CustomerEngagementService(db)
    service.unfollow_business(current_customer.id, tenant_id)
    return CustomerFollowStatusResponse(
        tenant_id=tenant_id,
        is_following=False,
        follower_count=service.follower_count(tenant_id),
        published_post_count=service.published_post_count(tenant_id),
        notifications_enabled=None,
    )


@router.get("/channels", status_code=status.HTTP_200_OK)
def list_customer_channels(
    following_only: bool = Query(True),
    tenant_id: UUID | None = Query(None),
    limit: int = Query(30, ge=1, le=100),
    before: datetime | None = Query(None, description="ISO timestamp cursor for pagination"),
    search: str | None = Query(None, description="Search by business name"),
    db: Session = Depends(get_db),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
):
    service = CustomerEngagementService(db)
    rows, has_more = service.list_customer_feed(
        customer_user_id=current_customer.id,
        following_only=following_only,
        tenant_id=tenant_id,
        limit=limit,
        before=before,
        search=search,
    )
    engagement = ChannelReactionService(db).engagement_for(
        current_customer.id, [post.id for post, _, _ in rows]
    )
    return {
        "posts": [
            CustomerChannelPostDetail(
                id=post.id,
                tenant_id=post.tenant_id,
                business_name=tenant.display_name,
                business_slug=tenant.public_slug,
                business_logo_url=tenant.widget_logo_url,
                title=post.title,
                excerpt=post.excerpt,
                content=post.content,
                cover_image_url=post.cover_image_url,
                cta_label=post.cta_label,
                cta_url=post.cta_url,
                is_pinned=post.is_pinned,
                is_following=is_following,
                # Service guarantees published_at IS NOT NULL for PUBLISHED posts.
                published_at=_require_published_at(post.published_at),
                engagement=engagement[post.id],
            )
            for post, tenant, is_following in rows
        ],
        "has_more": has_more,
    }


@router.get(
    "/channels/{post_id}",
    response_model=CustomerChannelPostDetail,
    status_code=status.HTTP_200_OK,
)
def get_customer_channel_detail(
    post_id: UUID,
    db: Session = Depends(get_db),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
):
    service = CustomerEngagementService(db)
    row = service.get_customer_post(current_customer.id, post_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel post not found")

    post, tenant, is_following = row
    engagement = ChannelReactionService(db).engagement_for(current_customer.id, [post.id])
    return CustomerChannelPostDetail(
        id=post.id,
        tenant_id=post.tenant_id,
        business_name=tenant.display_name,
        business_slug=tenant.public_slug,
        business_logo_url=tenant.widget_logo_url,
        title=post.title,
        excerpt=post.excerpt,
        content=post.content,
        cover_image_url=post.cover_image_url,
        cta_label=post.cta_label,
        cta_url=post.cta_url,
        is_pinned=post.is_pinned,
        is_following=is_following,
        # Service guarantees published_at IS NOT NULL for PUBLISHED posts.
        published_at=_require_published_at(post.published_at),
        engagement=engagement[post.id],
    )
