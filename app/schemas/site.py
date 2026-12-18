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


class EditRequest(BaseModel):
    """An AI chat edit: what the owner typed plus where they are looking."""

    model_config = ConfigDict(extra="forbid")

    base_version_id: UUID = Field(..., description="The draft version this edit is built on")
    instruction: str = Field(..., min_length=1, max_length=1000)
    selected_section_id: str | None = Field(None, max_length=48, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    viewing_page_slug: str | None = Field(None, max_length=40, pattern=r"^[a-z0-9-]*$")
    recent: list["RecentEdit"] = Field(default_factory=list, max_length=4)


class RecentEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instruction: str = Field(..., max_length=300)
    summary: str = Field(..., max_length=240)


EditRequest.model_rebuild()


class OpsRequest(BaseModel):
    """Direct edits: EditOps the editor's own tools produce (no AI, no allowance used)."""

    model_config = ConfigDict(extra="forbid")

    base_version_id: UUID
    ops: list[Any] = Field(..., min_length=1, max_length=12)
    label: str | None = Field(None, max_length=240, description="Shown in the version history")
    confirm_mass_delete: bool = False


class UndoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_version_id: UUID


class RedoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_version_id: UUID
    version_id: UUID = Field(..., description="The `redo_version_id` the undo returned")
