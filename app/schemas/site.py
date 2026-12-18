"""Request bodies for the Site Builder tenant API (responses are plain dicts built by the service)."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SiteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=120)
    slug: str | None = Field(
        None, max_length=60, description="Wanted address; derived from the name if omitted"
    )
    blueprint: str | None = Field(None, max_length=40)


class SitePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=120)
    slug: str | None = Field(None, max_length=60)


class RestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: UUID


class PreviewTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: UUID | None = Field(
        None, description="Version to preview; defaults to the current draft"
    )
    path: str = Field("/", max_length=200, description="A path on the site, like /about")


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brief: dict[str, Any] = Field(
        ..., description="The business brief (contract `brief.schema.json`)"
    )
    blueprint: str = Field(
        "auto", max_length=40, description="`auto` or one of the six blueprint ids"
    )
