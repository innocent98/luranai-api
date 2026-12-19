"""Request bodies of the custom-domain endpoints."""

from pydantic import BaseModel, ConfigDict, Field


class DomainCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Whatever the owner typed. Validated and normalised by `domain_policy.clean`, which answers
    # with a specific `domain_*` code; the length cap only keeps absurd input out of the parser.
    hostname: str = Field(..., max_length=300)
