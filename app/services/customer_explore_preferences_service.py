"""Customer Explore preferences: stored location, its choice state, and the personalisation switch."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.geo import taxonomy
from app.core.geo.validation import Location, resolve_location
from app.db.models.customer_user import CustomerUser
from app.schemas.explore import (
    CustomerLocationOut,
    ExplorePreferencesResponse,
    ExplorePreferencesUpdate,
)


class CustomerExplorePreferencesService:
    """Reads and writes one customer's Explore preferences.

    Every call takes the customer id from the verified JWT and loads only that row, so there is
    no path to another customer's data.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_preferences(self, customer_user_id: UUID) -> ExplorePreferencesResponse:
        return self._to_response(self._load(customer_user_id))

    def update_preferences(
        self, customer_user_id: UUID, payload: ExplorePreferencesUpdate
    ) -> ExplorePreferencesResponse:
        """Apply only the keys the request carried; raises GeoValidationError on a bad place."""
        customer = self._load(customer_user_id)
        fields_set = payload.model_fields_set

        if "location" in fields_set:
            now = datetime.now(UTC)
            if payload.location is None:
                customer.location_country_code = None
                customer.location_region_slug = None
                customer.location_city_slug = None
                customer.location_source = None
                customer.explore_location_choice = "anywhere"
            else:
                place = resolve_location(
                    Location(),
                    {
                        "country_code": payload.location.country_code,
                        "region_slug": payload.location.region_slug,
                        "city_slug": payload.location.city_slug,
                    },
                )
                customer.location_country_code = place.country_code
                customer.location_region_slug = place.region_slug
                customer.location_city_slug = place.city_slug
                customer.location_source = payload.location.source
                customer.explore_location_choice = "place"
            customer.location_updated_at = now

        if "personalisation_enabled" in fields_set:
            customer.explore_personalisation_enabled = payload.personalisation_enabled

        self.db.commit()
        self.db.refresh(customer)
        return self._to_response(customer)

    def _load(self, customer_user_id: UUID) -> CustomerUser:
        customer = self.db.get(CustomerUser, customer_user_id)
        if customer is None:
            # The JWT dependency already resolved this row; only a concurrent hard delete gets here.
            raise LookupError("Customer not found")
        return customer

    @staticmethod
    def _to_response(customer: CustomerUser) -> ExplorePreferencesResponse:
        choice = customer.explore_location_choice or "unset"
        location: CustomerLocationOut | None = None
        country = customer.location_country_code
        if choice == "place" and country is not None:
            region = customer.location_region_slug
            city = customer.location_city_slug
            # A slug that has left the taxonomy keeps its stored value and renders a null name.
            location = CustomerLocationOut(
                country_code=country,
                country_name=taxonomy.country_name(country),
                region_slug=region,
                region_name=taxonomy.region_name(country, region) if region else None,
                city_slug=city,
                city_name=taxonomy.city_name(country, region, city) if region and city else None,
                source=customer.location_source,
            )
        return ExplorePreferencesResponse(
            location=location,
            location_choice=choice,
            personalisation_enabled=customer.explore_personalisation_enabled,
        )
