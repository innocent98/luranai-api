"""Schemas for the customer-facing explore surface (categories + attribution)."""

from datetime import datetime
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.services.explore_ranking_weights import REASON_ORDER


class TenantCategory(str, Enum):
    RETAIL_ECOMMERCE = "retail_ecommerce"
    SOFTWARE_SAAS = "software_saas"
    FOOD_BEVERAGE = "food_beverage"
    HEALTH_WELLNESS = "health_wellness"
    BEAUTY_PERSONAL_CARE = "beauty_personal_care"
    EDUCATION_COACHING = "education_coaching"
    PROFESSIONAL_SERVICES = "professional_services"
    FINANCIAL_INSURANCE = "financial_insurance"
    TRAVEL_HOSPITALITY = "travel_hospitality"
    REAL_ESTATE = "real_estate"
    MEDIA_ARTS_ENTERTAINMENT = "media_arts_entertainment"
    NONPROFIT = "nonprofit"
    OTHER = "other"


class ServiceReach(str, Enum):
    LOCAL = "local"
    NATIONWIDE = "nationwide"
    WORLDWIDE = "worldwide"


class ConversationSource(str, Enum):
    WIDGET = "widget"
    EXPLORE_PERSONAL = "explore_personal"
    EXPLORE_BROWSE = "explore_browse"
    EXPLORE_SEARCH = "explore_search"
    EXPLORE_CHANNEL_POST = "explore_channel_post"
    DIRECT = "direct"
    WHATSAPP = "whatsapp"
    UNKNOWN = "unknown"


class SourceMeta(BaseModel):
    """Optional attribution context written alongside ConversationSource."""

    model_config = ConfigDict(extra="ignore")  # forward-compat: drop unknown keys

    category_filter: TenantCategory | None = None
    search_query_present: bool | None = None
    position: int | None = None
    page: int | None = None
    channel_connection_id: str | None = None
    provider: str | None = None
    post_id: str | None = None
    ranked: bool | None = None
    reason: str | None = None

    @field_validator("provider", "channel_connection_id", mode="before")
    @classmethod
    def _short_str_or_none(cls, v: object) -> str | None:
        # Stored in JSONB on every conversation: bound the size of client-supplied text.
        return v if isinstance(v, str) and len(v) <= 64 else None

    @field_validator("position", "page", mode="before")
    @classmethod
    def _bounded_int_or_none(cls, v: object) -> int | None:
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10000:
            return None
        return v

    @field_validator("post_id", mode="before")
    @classmethod
    def _post_id_uuid_or_none(cls, v: object) -> str | None:
        if not isinstance(v, str):
            return None
        try:
            return str(UUID(v))
        except ValueError:
            return None

    @field_validator("reason", mode="before")
    @classmethod
    def _reason_known_or_none(cls, v: object) -> str | None:
        return v if isinstance(v, str) and v in REASON_ORDER else None


class PersonalBusinessRelationship(BaseModel):
    is_followed: bool
    followed_at: datetime | None = None
    last_chat_at: datetime | None = None
    last_activity_at: datetime


class PersonalBusinessItem(BaseModel):
    public_slug: str
    display_name: str
    description: str | None = None
    support_headline: str | None = None
    support_subheadline: str | None = None
    widget_logo_url: str | None = None
    is_featured: bool
    category: TenantCategory | None = None
    country_code: str | None = None
    region_slug: str | None = None
    city_slug: str | None = None
    service_reach: str | None = None
    created_at: datetime
    relationship: PersonalBusinessRelationship


class PersonalBusinessesResponse(BaseModel):
    businesses: list[PersonalBusinessItem] = Field(default_factory=list)


class CustomerLocationIn(BaseModel):
    """A place the customer picked (or a hint suggested). Replaces the stored place wholesale.

    Display names are response-only: a request carrying one is rejected (`extra_forbidden`).
    """

    model_config = ConfigDict(extra="forbid")

    country_code: str = Field(..., pattern=r"^[A-Za-z]{2}$")
    region_slug: str | None = Field(None, max_length=40)
    city_slug: str | None = Field(None, max_length=60)
    source: Literal["user", "hint"] = "user"

    @field_validator("country_code", mode="before")
    @classmethod
    def _normalize_country_code(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


class ExplorePreferencesUpdate(BaseModel):
    """Partial update: a key is applied only when the request carried it.

    Read `model_fields_set`, never the defaults: an absent `location` leaves the place alone,
    `location: null` is "Anywhere", and the `personalisation_enabled` default is never applied
    (an explicit `null` there is a 422, and only JSON true/false are accepted: this is consent data,
    so "false", 0 or "yes" are never coerced).
    """

    model_config = ConfigDict(extra="forbid")

    location: CustomerLocationIn | None = None
    personalisation_enabled: StrictBool = True


class CustomerLocationOut(BaseModel):
    country_code: str
    country_name: str | None = None
    region_slug: str | None = None
    region_name: str | None = None
    city_slug: str | None = None
    city_name: str | None = None
    source: str | None = None


class ExplorePreferencesResponse(BaseModel):
    location: CustomerLocationOut | None = None
    location_choice: Literal["unset", "anywhere", "place"]
    personalisation_enabled: bool
