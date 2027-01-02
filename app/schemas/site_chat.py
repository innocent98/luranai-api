"""The chat-first Site Builder API contract (`/api/v1/projects`, `/threads`, `/jobs`, `/credits`).

CONTRACT DRAFT (stream S4, T1). These models are the single description of the request and response
bodies the dashboard chat builder (stream S5) builds against. The committed fixtures in
`tests/site_builder/fixtures/chat_api/` are validated against them, and the OpenAPI document in
`docs/openapi/site-chat.openapi.json` is generated from them, so the three cannot drift apart.

Conventions follow the existing Site Builder API (`app/api/v1/endpoints/sites.py`):

* success bodies are wrapped as `{"data": ...}` (lists add `"meta"`);
* errors are the flat `{"code", "message", ...extra}` body of `SiteError`; only 401, the role 403 and
  FastAPI's own 422 use `{"detail": ...}`;
* a project IS the existing `sites` row, so `ProjectOut` carries the site fields under the same names.

Response models forbid unknown fields on purpose: a fixture that grows a field nobody declared fails
the contract test instead of silently widening what the frontend can rely on. Real routers may build
plain dicts, as the existing site endpoints do; they are checked against these models in tests.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Same patterns as the bundle contract (plan section 2.1): a page path and a section or slot id.
PAGE_PATH_PATTERN = r"^/$|^/[a-z0-9-]{1,60}(/[a-z0-9-]{1,60})?$"
SECTION_ID_PATTERN = r"^[a-z][a-z0-9-]{1,40}$"

PROMPT_MAX = 4000
MESSAGE_MAX = 4000
THREAD_TITLE_MAX = 80
ALT_MAX = 160
IMAGE_PROMPT_MAX = 500

T = TypeVar("T")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- envelopes ---------------------------------------------------------------------------------


class Envelope(_Strict, Generic[T]):
    """`{"data": ...}`: every single-object success body."""

    data: T


class MessagePageMeta(_Strict):
    next_before: UUID | None = Field(
        None,
        description="A message id: pass as `before` for the next older page; null on the last.",
    )
    active_job_id: UUID | None = Field(
        None,
        description="The project's in-flight job, if any. On a reload, open "
        "`GET /jobs/{id}/events` with it to resume the live view.",
    )


class MessagePage(_Strict):
    """Messages come oldest first within a page; the first page is the newest messages."""

    data: list[MessageOut]
    meta: MessagePageMeta


class VersionPageMeta(_Strict):
    next_before: int | None = Field(
        None,
        description="A version NUMBER, as `GET /sites/{id}/versions` does; null on the last page.",
    )


class VersionPage(_Strict):
    """Newest first."""

    data: list[VersionOut]
    meta: VersionPageMeta


class ListEnvelope(_Strict, Generic[T]):
    """`{"data": [...]}`: lists that are not paged."""

    data: list[T]


# --- requests ----------------------------------------------------------------------------------


ATTACHMENTS_MAX = (
    4  # the hard ceiling; the live limit is `GET /credits` -> `chat_images.max_per_message`
)


def _need_words_or_pictures(text: str, attachment_ids: list[UUID], what: str) -> None:
    if not text and not attachment_ids:  # blank (spaces only) text is the service's 422
        raise ValueError(f"{what} needs words or at least one attached picture")


class CreateProjectRequest(_Strict):
    prompt: str = Field(..., min_length=0, max_length=PROMPT_MAX)
    attachment_ids: list[UUID] = Field(
        default_factory=list,
        max_length=ATTACHMENTS_MAX,
        description="Pictures uploaded with `POST /chat-attachments` that the builder should look at. "
        "`prompt` may be empty when there is at least one.",
    )

    @model_validator(mode="after")
    def _not_empty(self) -> CreateProjectRequest:
        _need_words_or_pictures(self.prompt, self.attachment_ids, "a prompt")
        return self


class CreateThreadRequest(_Strict):
    title: str | None = Field(
        None, min_length=1, max_length=THREAD_TITLE_MAX, description="Default: `New chat`"
    )


class SelectedSection(_Strict):
    """The section the customer clicked in the preview (`luran:select` message from the renderer)."""

    page: str = Field(..., pattern=PAGE_PATH_PATTERN)
    id: str = Field(..., pattern=SECTION_ID_PATTERN)


class SendMessageRequest(_Strict):
    text: str = Field(..., min_length=0, max_length=MESSAGE_MAX)
    attachment_ids: list[UUID] = Field(
        default_factory=list,
        max_length=ATTACHMENTS_MAX,
        description="Pictures uploaded with `POST /chat-attachments` that the builder should look at "
        "(a screenshot to rebuild, or the owner's own photo to place). `text` may be empty when there "
        "is at least one. Each picture can be sent once.",
    )
    selected: SelectedSection | None = None
    base_version_id: UUID | None = Field(
        None,
        description="The head the screen showed. If the head moved since, the request answers "
        "409 `site_changed` and nothing is spent. Omit to build on whatever the head is now.",
    )

    @model_validator(mode="after")
    def _not_empty(self) -> SendMessageRequest:
        _need_words_or_pictures(self.text, self.attachment_ids, "a message")
        return self


class SetSlotRequest(_Strict):
    kind: Literal["upload", "offering"]
    ref: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="`upload`: an `id` from `POST /projects/{id}/uploads`; `offering`: an offering id.",
    )
    alt: str = Field(..., min_length=1, max_length=ALT_MAX)


class GenerateImageRequest(_Strict):
    prompt: str = Field(..., min_length=1, max_length=IMAGE_PROMPT_MAX)
    alt: str = Field(..., min_length=1, max_length=ALT_MAX)


# --- responses ---------------------------------------------------------------------------------


class ProjectCreated(_Strict):
    """`POST /projects`. NOTE the key is `site_id`; the project object itself uses `id`."""

    site_id: UUID
    thread_id: UUID
    job_id: UUID
    message_id: UUID = Field(..., description="The saved first user message")


class PlanLapse(_Strict):
    """Set while a published site's plan lost the right to publish (same object as `/sites`)."""

    since: datetime
    offline_at: datetime
    offline: bool


class PageRef(_Strict):
    """One page of the head bundle, for the preview's page picker."""

    path: str = Field(description="The page's path on the site, like `/` or `/about`.")
    title: str


class ProjectOut(_Strict):
    """A website. The site fields are exactly the `/sites` ones (flat); the last three are chat's."""

    id: UUID
    name: str
    slug: str
    status: Literal["draft", "published", "suspended"]
    draft_version_id: UUID | None
    draft_version_no: int | None
    published_version_id: UUID | None
    published_version_no: int | None
    has_unpublished_changes: bool
    public_url: str | None
    buyers_must_sign_in: bool = Field(
        False,
        description="The shop only takes orders from signed-in buyers (`PUT /sites/{id}/buyer-sign-in`).",
    )
    published_at: datetime | None
    plan_lapse: PlanLapse | None
    suspended_at: datetime | None
    suspended_reason: str | None
    created_at: datetime
    updated_at: datetime
    thread_count: int
    last_message_at: datetime | None
    active_job_id: UUID | None = Field(
        None, description="The in-flight job (build, edit or image), or null."
    )
    pages: list[PageRef] = Field(
        description="The pages of the current head, in the site's order. Empty until the first "
        "build has saved a version."
    )


class SiteOut(_Strict):
    """The existing `/sites` site object (flat): what `POST /sites/{id}/publish` returns under `data`.
    (`ProjectOut` above is the same object without `blueprint`, plus the chat fields.)"""

    id: UUID
    name: str
    slug: str
    status: Literal["draft", "published", "suspended"]
    blueprint: str | None = Field(
        description="The legacy template the site was started from; null for chat-built sites."
    )
    draft_version_id: UUID | None
    draft_version_no: int | None
    published_version_id: UUID | None
    published_version_no: int | None
    has_unpublished_changes: bool
    public_url: str | None
    buyers_must_sign_in: bool = Field(
        False,
        description="The shop only takes orders from signed-in buyers (`PUT /sites/{id}/buyer-sign-in`).",
    )
    published_at: datetime | None
    plan_lapse: PlanLapse | None
    suspended_at: datetime | None
    suspended_reason: str | None
    created_at: datetime
    updated_at: datetime


class QualityFinding(_Strict):
    """One thing the quality check found, in the owner's words. `message` is OUR sentence for the
    `code`: it never quotes the site's text. An unknown `code` still has a generic `message`."""

    code: str = Field(description="`QA_...`. Key icons and links off it; unknown codes are normal.")
    severity: Literal["error", "warning"]
    message: str
    page: str = Field(description="A path: `/` for the home page, `/menu` for another page.")
    section_id: str | None = Field(
        None,
        description="The bundle section it is in. ABSENT (not null) when the finding is page-wide.",
    )
    element: str | None = Field(
        None,
        description="A CSS selector for the element, for the AI's repair prompt and a debug view; do not "
        "show it to the owner as is. ABSENT (not null) when there is none.",
    )


class QualityCheck(_Strict):
    """The `quality_check` of a publish that went through (a sibling of `data`, not a field of it)."""

    status: Literal["passed", "not_run"] = Field(
        description="`not_run`: no check was made (the server's gate is off, or there was nothing new "
        "to publish). `passed`: the worker looked at this exact draft and found no error."
    )
    errors: int = Field(
        description="Always 0 here: an error blocks the publish (422 `qa_blocked`)."
    )
    warnings: int = Field(
        description="The worker's count; `findings` lists each distinct problem once per page."
    )
    findings: list[QualityFinding] = Field(
        description="The WARNINGS (at most 25). Show them next to the live site, with a fix for each."
    )
    not_verified: list[str] = Field(
        description="What the check could not prove. Show it; never imply a clean pass beyond it."
    )


class PublishResult(_Strict):
    """`POST /sites/{id}/publish` (existing route): `data` is unchanged, `quality_check` is new."""

    data: SiteOut
    quality_check: QualityCheck


class ThreadOut(_Strict):
    id: UUID
    site_id: UUID
    title: str
    message_count: int
    last_message_at: datetime | None
    created_at: datetime


class AttachmentOut(_Strict):
    id: UUID
    url: str = Field(
        ...,
        description="Path on the API (add the API origin). Private: needs the owner's session; "
        "`<img src>` works with the session cookie, otherwise fetch it with the bearer token.",
    )
    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    width: int
    height: int
    bytes: int


class MessageOut(_Strict):
    id: UUID
    thread_id: UUID
    role: Literal["user", "assistant"]
    text: str
    selected: SelectedSection | None
    version_id: UUID | None = Field(
        None,
        description="The version this message produced (assistant) or was made against (user).",
    )
    version_no: int | None
    job_id: UUID | None
    error_code: str | None = Field(
        None, description="Set on an assistant message that reports a failed job (`text` says why)."
    )
    attachments: list[AttachmentOut] = Field(
        default_factory=list, description="Pictures the owner attached (user messages only)."
    )
    created_at: datetime


class MessageAccepted(_Strict):
    job_id: UUID
    message_id: UUID = Field(..., description="The saved user message")


class JobError(_Strict):
    code: str
    message: str


class PictureFailure(_Strict):
    slot: str
    code: str = Field(
        ..., description="e.g. image_org_unverified, image_model_unavailable, no_results"
    )
    message: str


class PicturesDetail(_Strict):
    generated: list[str] = Field(..., description="Slots filled with an AI picture")
    stock: list[str] = Field(..., description="Slots filled with a free stock photo")
    failed: list[PictureFailure]
    left_empty_for_people: list[str]
    not_tried: int
    reason: str | None = Field(None, description="Why nothing was tried, when nothing was")
    stock_available: bool
    notice: bool = Field(
        ..., description="True once per site: the stand-in notice was added to the reply"
    )


class JobOut(_Strict):
    """The polling view of a job: the fallback when SSE is unavailable."""

    id: UUID
    kind: Literal["generate", "edit", "image"]
    status: Literal["queued", "running", "succeeded", "failed", "canceled"]
    site_id: UUID
    thread_id: UUID | None
    result_version_id: UUID | None
    result_version_no: int | None
    error: JobError | None
    duration_ms: int | None
    pictures: PicturesDetail | None = Field(
        None,
        description="What the picture step of a build or edit did (null for other jobs and for jobs "
        "that did not try any picture).",
    )
    poll_after_ms: int | None = Field(None, description="2000 while queued or running, else null")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class VersionOut(_Strict):
    id: UUID
    version_no: int
    author_type: Literal["user", "ai", "system"]
    source: Literal["generate", "edit", "direct", "restore", "import"]
    parent_version_id: UUID | None
    message_id: UUID | None
    note: str | None
    summary: str | None
    is_draft: bool = Field(..., description="True for the head of the linear history")
    is_published: bool
    created_at: datetime


class RestoreResult(_Strict):
    version: VersionOut
    project: ProjectOut


class StockCredit(_Strict):
    provider: str
    photographer: str
    photographer_url: str
    page_url: str


class SlotSource(_Strict):
    kind: Literal["none", "upload", "offering", "generated"]
    ref: str | None
    url: str | None = Field(None, description="A displayable image URL; null while `kind` is none.")
    origin: Literal["upload", "generated", "stock", "offering"] | None = Field(
        None,
        description="Where the picture really came from (a stock photo has `kind` upload); null while "
        "`kind` is none.",
    )
    credit: StockCredit | None = Field(
        None, description="The photographer's credit of a stock photo; null for every other origin."
    )


class SlotOut(_Strict):
    slot: str = Field(..., pattern=SECTION_ID_PATTERN)
    alt: str
    source: SlotSource


class VersionRef(_Strict):
    id: UUID
    version_no: int


class SlotSet(_Strict):
    slot: SlotOut
    version: VersionRef


class UploadOut(_Strict):
    id: str = Field(..., description="Pass as `ref` with `kind: upload`")
    url: str
    content_type: str
    width: int
    height: int
    bytes: int


class ImageJobAccepted(_Strict):
    job_id: UUID


class AiImagesOut(_Strict):
    """`enabled` is the platform switch (`SITE_AI_IMAGES_ENABLED`). Hide the button when false."""

    enabled: bool
    limit: int | None = Field(None, description="Images per month on this plan; null = unlimited")
    used: int
    credits_per_image: int | None = Field(
        None, description="Typical cost shown before generating; the real cost is metered."
    )
    remaining: int | None = Field(
        None,
        description="Pictures left this month on this plan (limit - used); null = unlimited.",
    )


class ChatImagesOut(_Strict):
    """What the composer may attach. Hide the attach button when `enabled` is false."""

    enabled: bool
    max_per_message: int
    max_mb: int
    types: list[str]


class CreditsOut(_Strict):
    """`allowance` and `remaining` are null on an unlimited plan: never render null as 0."""

    allowance: int | None
    spent: int
    remaining: int | None
    resets_at: datetime
    subscription_tier: str
    upgrade_tier: str | None
    ai_images: AiImagesOut
    chat_images: ChatImagesOut


# --- errors (flat bodies; see the guide for which status each one rides on) --------------------


class ErrorBody(_Strict):
    code: str
    message: str


class QaSummary(_Strict):
    errors: int = Field(description="The worker's count of error findings (one per blocked load).")
    warnings: int


class QaBlockedBody(ErrorBody):
    """422 `qa_blocked`: the quality check found an error. Nothing was published."""

    findings: list[QualityFinding] = Field(
        description="Errors first, then warnings; at most 25; the same problem on the same page once."
    )
    summary: QaSummary
    not_verified: list[str]


class QaUnavailableBody(ErrorBody):
    """503 `qa_unavailable`: the worker is down, slow or refused. Nothing was published. Also sent as
    the `Retry-After` header."""

    retryable: Literal[True]
    retry_after_seconds: int


class SiteLimitReachedBody(ErrorBody):
    """403 `site_limit_reached`: the plan's project count (existing code and fields)."""

    limit: int
    used: int


class FeatureNotInPlanBody(_Strict):
    """403 `feature_not_in_plan`: the plan has no website builder (lapsed account or 0 allowance)."""

    code: Literal["feature_not_in_plan"]
    feature: str
    min_tier: str | None
    message: str


class CreditsExhaustedBody(ErrorBody):
    """402 `credits_exhausted`. Show the upgrade or top-up prompt; the customer never sees a silent stop."""

    allowance: int
    spent: int
    remaining: int
    resets_at: datetime
    subscription_tier: str
    upgrade_tier: str | None
    upgrade_url: str


class SiteChangedBody(ErrorBody):
    """409 `site_changed`: the head moved since `base_version_id`. Reload, then ask again."""

    head_version_id: UUID
    head_version_no: int


class JobInProgressBody(ErrorBody):
    """409 `job_in_progress`: one build, edit or image job per project at a time."""

    job_id: UUID


class AlreadyCurrentBody(ErrorBody):
    """409 `already_current` (existing code): restoring the head version is refused."""


class AiImageLimitBody(ErrorBody):
    """403 `ai_image_limit_reached`: the plan's monthly image cap (shape of `generation_limit_reached`)."""

    limit: int
    used: int
    resets_at: datetime


class RateLimitedBody(ErrorBody):
    retry_after_seconds: int


class DetailErrorBody(_Strict):
    """401 and the role 403 are FastAPI `HTTPException`s: `{"detail": "..."}`, no `code`."""

    detail: str


class ValidationItem(BaseModel):
    """One FastAPI validation entry. Loose on purpose: FastAPI owns this shape (`ctx` varies)."""

    model_config = ConfigDict(extra="allow")

    type: str
    loc: list[str | int]
    msg: str


class ValidationErrorBody(_Strict):
    """422 from a malformed body or path: FastAPI's own `{"detail": [...]}`, no `code`."""

    detail: list[ValidationItem]


# --- generation events (plan section 2.5; the SSE `data:` line is one of these) ----------------


class DesignDirection(_Strict):
    type: Literal["design_direction"]
    palette: list[str]
    fonts: list[str]
    pages: list[str]
    tone: str


class MessageDelta(_Strict):
    type: Literal["message_delta"]
    text: str


class SectionReady(_Strict):
    type: Literal["section_ready"]
    page: str = Field(..., pattern=PAGE_PATH_PATTERN)
    id: str = Field(..., pattern=SECTION_ID_PATTERN)


class VersionSaved(_Strict):
    type: Literal["version_saved"]
    version_id: UUID
    number: int


class CreditsEvent(_Strict):
    type: Literal["credits"]
    spent: int
    remaining: int | None


class ErrorEvent(_Strict):
    type: Literal["error"]
    code: str
    message: str


class DoneEvent(_Strict):
    type: Literal["done"]


JobEvent = Annotated[
    DesignDirection
    | MessageDelta
    | SectionReady
    | VersionSaved
    | CreditsEvent
    | ErrorEvent
    | DoneEvent,
    Field(discriminator="type"),
]

EVENT_TYPES = (
    "design_direction",
    "message_delta",
    "section_ready",
    "version_saved",
    "credits",
    "error",
    "done",
)

MessagePage.model_rebuild()
VersionPage.model_rebuild()

# Every response model a fixture or an OpenAPI response can name. The contract test and
# `scripts/gen_site_chat_openapi.py` both read this registry, so a model is added in one place.
CONTRACT_MODELS: dict[str, object] = {
    "Envelope[ProjectCreated]": Envelope[ProjectCreated],
    "Envelope[ProjectOut]": Envelope[ProjectOut],
    "ListEnvelope[ProjectOut]": ListEnvelope[ProjectOut],
    "ListEnvelope[ThreadOut]": ListEnvelope[ThreadOut],
    "Envelope[ThreadOut]": Envelope[ThreadOut],
    "MessagePage": MessagePage,
    "Envelope[MessageAccepted]": Envelope[MessageAccepted],
    "Envelope[JobOut]": Envelope[JobOut],
    "VersionPage": VersionPage,
    "Envelope[RestoreResult]": Envelope[RestoreResult],
    "ListEnvelope[SlotOut]": ListEnvelope[SlotOut],
    "Envelope[UploadOut]": Envelope[UploadOut],
    "Envelope[AttachmentOut]": Envelope[AttachmentOut],
    "Envelope[SlotSet]": Envelope[SlotSet],
    "Envelope[ImageJobAccepted]": Envelope[ImageJobAccepted],
    "Envelope[CreditsOut]": Envelope[CreditsOut],
    "PublishResult": PublishResult,
    "QaBlockedBody": QaBlockedBody,
    "QaUnavailableBody": QaUnavailableBody,
    "ErrorBody": ErrorBody,
    "SiteLimitReachedBody": SiteLimitReachedBody,
    "FeatureNotInPlanBody": FeatureNotInPlanBody,
    "CreditsExhaustedBody": CreditsExhaustedBody,
    "SiteChangedBody": SiteChangedBody,
    "JobInProgressBody": JobInProgressBody,
    "AlreadyCurrentBody": AlreadyCurrentBody,
    "AiImageLimitBody": AiImageLimitBody,
    "RateLimitedBody": RateLimitedBody,
    "DetailErrorBody": DetailErrorBody,
    "ValidationErrorBody": ValidationErrorBody,
}

REQUEST_MODELS: dict[str, type[BaseModel]] = {
    "CreateProjectRequest": CreateProjectRequest,
    "CreateThreadRequest": CreateThreadRequest,
    "SendMessageRequest": SendMessageRequest,
    "SetSlotRequest": SetSlotRequest,
    "GenerateImageRequest": GenerateImageRequest,
}
