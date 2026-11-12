"""Customer-facing explore endpoints."""

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_customer, get_db
from app.core.geo.validation import GeoValidationError
from app.schemas.customer_auth import CustomerUserResponse
from app.schemas.explore import (
    ExplorePreferencesResponse,
    ExplorePreferencesUpdate,
    PersonalBusinessesResponse,
    TenantCategory,
)
from app.schemas.explore_feed import (
    ExploreActivityClearedResponse,
    ExploreActivityDeleted,
    ExploreEventsRequest,
    ExploreSort,
    RankedBusinessesResponse,
    RankedChannelPostsResponse,
)
from app.services.customer_explore_preferences_service import CustomerExplorePreferencesService
from app.services.customer_explore_service import CustomerExploreService
from app.services.explore_data_cleanup import delete_customer_explore_events
from app.services.explore_events_service import ExploreEventsService
from app.services.explore_feed_service import ExploreFeedService
from app.utils.geo_http import from_geo_error
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    explore_activity_rate_limiter,
    explore_events_rate_limiter,
    explore_location_rate_limiter,
)

router = APIRouter()


@router.get(
    "/personal-businesses",
    response_model=PersonalBusinessesResponse,
)
def list_personal_businesses(
    response: Response,
    current_customer: CustomerUserResponse = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> PersonalBusinessesResponse:
    """Return up to 8 followed/recently-chatted businesses for the authenticated customer."""
    response.headers["Cache-Control"] = "private, max-age=120, stale-while-revalidate=300"
    service = CustomerExploreService(db)
    return service.get_personal_businesses(customer_user_id=current_customer.id)


@router.get("/businesses", response_model=RankedBusinessesResponse)
def list_ranked_businesses(
    response: Response,
    q: str | None = Query(None, max_length=120),
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=50),
    category: TenantCategory | None = Query(None),
    sort: ExploreSort = Query("popular"),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> RankedBusinessesResponse:
    """Return listed businesses ranked for the authenticated customer, with reasons."""
    response.headers["Cache-Control"] = "private, max-age=60"
    response.headers["Vary"] = "Cookie, Authorization"
    return ExploreFeedService(db).ranked_businesses(
        current_customer.id, q=q, category=category, page=page, page_size=page_size, sort=sort
    )


@router.get("/channel-posts", response_model=RankedChannelPostsResponse)
def list_ranked_channel_posts(
    response: Response,
    limit: int = Query(6, ge=1, le=12),
    current_customer: CustomerUserResponse = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> RankedChannelPostsResponse:
    """Return recent channel posts ranked for the authenticated customer, with reasons."""
    response.headers["Cache-Control"] = "private, max-age=60"
    response.headers["Vary"] = "Cookie, Authorization"
    return ExploreFeedService(db).ranked_channel_posts(current_customer.id, limit=limit)


async def explore_location_rate_limit(
    current_customer: CustomerUserResponse = Depends(get_current_customer),
) -> None:
    """10 location writes/min per customer, keyed on the JWT customer id.

    Depending on `get_current_customer` makes authentication run first (a 401 never spends
    budget). As a route dependency it also runs before body validation, so a write the body
    check later rejects still counts. Non-blocking and atomic: writes past the limit, sequential
    or concurrent, get a 429 at once instead of sleeping on a held DB connection.
    """
    await enforce_identifier_limit_nonblocking(
        explore_location_rate_limiter, str(current_customer.id)
    )


async def explore_events_rate_limit(
    current_customer: CustomerUserResponse = Depends(get_current_customer),
) -> None:
    """30 events requests/min per customer, keyed on the JWT customer id.

    Same shape as `explore_location_rate_limit`: auth first (401 spends nothing), runs before
    body validation (a 422 batch still counts), non-blocking and atomic.
    """
    await enforce_identifier_limit_nonblocking(
        explore_events_rate_limiter, str(current_customer.id)
    )


async def explore_activity_rate_limit(
    current_customer: CustomerUserResponse = Depends(get_current_customer),
) -> None:
    """5 clear-activity requests/min per customer, keyed on the JWT customer id.

    Same shape as `explore_events_rate_limit`: auth first, non-blocking and atomic.
    """
    await enforce_identifier_limit_nonblocking(
        explore_activity_rate_limiter, str(current_customer.id)
    )


@router.post("/events", status_code=204, dependencies=[Depends(explore_events_rate_limit)])
def record_explore_events(
    payload: ExploreEventsRequest,
    current_customer: CustomerUserResponse = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> Response:
    """Record a batch of Explore events. Always 204: the client cannot tell stored from dropped."""
    ExploreEventsService(db).record(current_customer.id, payload)
    return Response(status_code=204)


@router.delete(
    "/activity",
    response_model=ExploreActivityClearedResponse,
    dependencies=[Depends(explore_activity_rate_limit)],
)
def clear_explore_activity(
    response: Response,
    current_customer: CustomerUserResponse = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> ExploreActivityClearedResponse:
    """Delete the customer's Explore event history. Events only; never gated by a flag."""
    response.headers["Cache-Control"] = "no-store"
    events = delete_customer_explore_events(db, current_customer.id)
    return ExploreActivityClearedResponse(
        deleted=ExploreActivityDeleted(events=events),
        reactions_deleted=False,
        message=(
            "Your Explore activity history was cleared. Your reactions were not removed; "
            "remove a reaction from the post itself."
        ),
    )


@router.get("/preferences", response_model=ExplorePreferencesResponse)
def get_explore_preferences(
    response: Response,
    current_customer: CustomerUserResponse = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> ExplorePreferencesResponse:
    """Return the customer's stored Explore location, choice state and personalisation switch."""
    response.headers["Cache-Control"] = "no-store"
    service = CustomerExplorePreferencesService(db)
    return service.get_preferences(customer_user_id=current_customer.id)


@router.put(
    "/preferences",
    response_model=ExplorePreferencesResponse,
    dependencies=[Depends(explore_location_rate_limit)],
)
def update_explore_preferences(
    payload: ExplorePreferencesUpdate,
    response: Response,
    current_customer: CustomerUserResponse = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> ExplorePreferencesResponse:
    """Partially update the preferences: only the keys present in the body change."""
    response.headers["Cache-Control"] = "no-store"
    service = CustomerExplorePreferencesService(db)
    try:
        return service.update_preferences(customer_user_id=current_customer.id, payload=payload)
    except GeoValidationError as e:
        raise from_geo_error(e, loc_prefix=["body", "location"]) from e
