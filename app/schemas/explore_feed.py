"""Schemas for the ranked Explore feed (More businesses)."""

from pydantic import BaseModel, Field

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
