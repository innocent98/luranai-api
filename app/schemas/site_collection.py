"""Request bodies for the collections tenant API (the inbox) and the public submit endpoint."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class FieldDef(BaseModel):
    """One field of a form. Names are lowercase identifiers (they become the inbox column names)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=40)
    type: Literal[
        "text", "textarea", "email", "phone", "select", "checkbox", "number", "date", "time"
    ]
    label: str = Field(..., min_length=1, max_length=80)
    required: bool = False
    max_length: int | None = Field(None, alias="maxLength", ge=1, le=5000)
    choices: list[str] | None = Field(None, max_length=20)


class CollectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str | None = Field(None, max_length=40, description="Defaults to the template's key")
    template: Literal["enquiry", "quote_request", "booking_request", "order"] | None = None
    kind: Literal["form", "order"] | None = None
    title: str | None = Field(None, min_length=1, max_length=120)
    submit_label: str | None = Field(None, min_length=1, max_length=40)
    success_message: str | None = Field(None, min_length=1, max_length=240)
    fields: list[FieldDef] | None = Field(None, max_length=20)
    retention_days: int | None = Field(None, ge=7, le=3650)


class CollectionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, min_length=1, max_length=120)
    submit_label: str | None = Field(None, min_length=1, max_length=40)
    success_message: str | None = Field(None, min_length=1, max_length=240)
    fields: list[FieldDef] | None = Field(None, max_length=20)
    retention_days: int | None = Field(None, ge=7, le=3650)
    status: Literal["active", "archived"] | None = None


class EntryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["new", "read", "in_progress", "done", "spam", "archived"] | None = None
    note: str | None = Field(None, max_length=2000)


class ManualEntry(BaseModel):
    """An entry the owner records by hand (for example a WhatsApp order). Same validation as a
    visitor's, but no honeypot, timing or rate limits."""

    model_config = ConfigDict(extra="forbid")

    fields: dict[str, Any]
    source: Literal["whatsapp", "manual"] = "manual"
    note: str | None = Field(None, max_length=2000)


class PublicSubmit(BaseModel):
    """`POST /public/sites/{siteId}/collections/{key}/entries` (luran-sites docs/public-api.md 4).
    Unknown top-level keys are refused; `fields` is checked against the form's definition."""

    model_config = ConfigDict(extra="forbid")

    fields: dict[str, Any]
    hp: str | None = Field(None, max_length=500)
    started_at: str | None = Field(None, alias="startedAt", max_length=40)
    page: str | None = Field(None, max_length=200)
    turnstile_token: str | None = Field(None, alias="turnstileToken", max_length=2048)
