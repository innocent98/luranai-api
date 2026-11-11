"""Customer-facing explore endpoints."""

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_customer, get_db
from app.core.geo.validation import GeoValidationError
from app.schemas.customer_auth import CustomerUserResponse
from app.schemas.explore import (
    ExplorePreferencesResponse,
    ExplorePreferencesUpdate,
    PersonalBusinessesResponse,
)
from app.services.customer_explore_preferences_service import CustomerExplorePreferencesService
from app.services.customer_explore_service import CustomerExploreService
from app.utils.geo_http import from_geo_error
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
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
