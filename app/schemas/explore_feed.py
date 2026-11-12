"""Schemas for the ranked Explore feed (More businesses)."""

from pydantic import BaseModel, Field

from app.schemas.customer_engagement import CustomerChannelPostSummary
from app.schemas.visitor import PublicBusinessDirectoryItem


class RankedBusinessItem(PublicBusinessDirectoryItem):
    """A listed business with the viewer's relationship and the reasons it was ranked here."""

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
