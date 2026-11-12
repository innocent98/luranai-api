"""Schemas for the ranked Explore feed (More businesses)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.customer_engagement import CustomerChannelPostSummary
from app.schemas.visitor import PublicBusinessDirectoryItem


ExploreSort = Literal["popular", "newest", "az"]


class RankedBusinessItem(PublicBusinessDirectoryItem):
    """A listed business with the viewer's relationship and the reasons it was ranked here."""

    # Tenant's self-authored reply-time note (Company settings); null when unset.
    support_response_time: str | None = None
    is_followed: bool = False
    reasons: list[str] = Field(default_factory=list)


class RankedBusinessesResponse(BaseModel):
    """One page of ranked businesses."""

    businesses: list[RankedBusinessItem] = Field(default_factory=list)
    total: int
    page: int
    page_size: int
    total_pages: int
    ranking_variant: str


class RankedPostItem(CustomerChannelPostSummary):
    """A channel post with the reasons its business was ranked for this viewer."""

    reasons: list[str] = Field(default_factory=list)


class RankedChannelPostsResponse(BaseModel):
    """The Explore posts column."""

    posts: list[RankedPostItem] = Field(default_factory=list)
    ranking_variant: str


class ExploreEventIn(BaseModel):
    """One Explore interaction reported by the client (contract F3)."""

    model_config = ConfigDict(extra="ignore")

    type: Literal["visit", "impression", "tap", "message_start", "share", "hide"]
    subject_type: Literal["post", "business", "page"]
    subject_id: UUID | None = None
    surface: Literal["explore_posts", "explore_businesses", "channels_page", "post_detail"]
    position: int | None = Field(None, ge=0, le=999)
    method: Literal["native", "copy"] | None = None
    # Accepted for forward compatibility only; the server clock is always what is stored.
    occurred_at: datetime | None = None

    @model_validator(mode="after")
    def _check_matrix(self) -> "ExploreEventIn":
        if self.type == "visit" and self.subject_type != "page":
            raise ValueError("visit events must use the page subject")
        if self.type == "share" and self.subject_type != "post":
            raise ValueError("share events must use the post subject")
        if self.subject_type == "page" and self.type != "visit":
            raise ValueError("page subjects only support visit events")
        if self.subject_type == "page":
            if self.subject_id is not None:
                raise ValueError("subject_id must be omitted for page subjects")
        elif self.subject_id is None:
            raise ValueError("subject_id is required for post and business subjects")
        if self.type == "share" and self.method is None:
            raise ValueError("method is required for share events")
        if self.type != "share" and self.method is not None:
            raise ValueError("method is only valid for share events")
        return self


class ExploreEventsRequest(BaseModel):
    """A batch of events. `ranking_variant` is advisory: the server derives the real one."""

    model_config = ConfigDict(extra="ignore")

    ranking_variant: str | None = Field(None, max_length=16)
    events: list[ExploreEventIn] = Field(..., min_length=1, max_length=50)


class ExploreActivityDeleted(BaseModel):
    events: int


class ExploreActivityClearedResponse(BaseModel):
    """Body of DELETE /customer/explore/activity (contract F4)."""

    deleted: ExploreActivityDeleted
    reactions_deleted: bool = False
    message: str
