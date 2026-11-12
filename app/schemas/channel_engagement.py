"""Reaction and engagement contract for channel posts."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

ReactionType = Literal["upvote", "celebrate", "love", "neutral", "downvote"]
POSITIVE_REACTIONS = ("upvote", "celebrate", "love")


class ReactionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: ReactionType


class EngagementCounts(BaseModel):
    """Only positive reactions are ever counted; neutral and downvote are never public."""

    upvote: int = 0
    celebrate: int = 0
    love: int = 0


class PostEngagement(BaseModel):
    counts: EngagementCounts
    my_reaction: ReactionType | None
    share_url: str | None


class PublicChannelPost(BaseModel):
    """The whole public permalink body; an allow-list, so nothing else can leak by accident."""

    id: UUID
    title: str
    excerpt: str
    cover_image_url: str | None
    business_name: str
    business_slug: str | None
    business_logo_url: str | None
    published_at: datetime
    counts: EngagementCounts
