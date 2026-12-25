"""The engine's plain data types: the brief, the design direction, events, failures."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from app.site_builder.chat.attachments import ModelImage

Event = dict[str, Any]
Emit = Callable[[Event], None]


def noop_emit(_event: Event) -> None:
    return None


# Failure codes. The first group is shared with the spec generator (`generator.py`) so the failed-job
# caps in `usage.py` and the job messages in `jobs.py` keep one vocabulary.
INVALID_OUTPUT = "invalid_output"
CLAIMS_NOT_GROUNDED = "claims_not_grounded"
MODEL_ERROR = "model_error"
PROVIDER_UNAVAILABLE = "provider_unavailable"
TIMED_OUT = "timed_out"
# Bundle-engine codes.
UNSAFE_OUTPUT = "unsafe_output"
OUTPUT_TRUNCATED = "output_truncated"
EMPTY_OUTPUT = "empty_output"
EDIT_NOT_APPLICABLE = "edit_not_applicable"
REQUEST_DECLINED = "request_declined"
SITE_CHANGED = "site_changed"
CREDITS_EXHAUSTED = "credits_exhausted"
JOB_CREDIT_LIMIT = "job_credit_limit"


class GenerationFailed(Exception):
    """The engine gave up (after its one repair). `customer_message` is plain English for the customer:
    no provider names, no rule ids, no stack traces. The job is free for the customer; the provider
    cost of what was spent is still recorded on the job."""

    def __init__(self, code: str, customer_message: str, *, detail: str = "") -> None:
        super().__init__(f"{code}: {detail or customer_message}")
        self.code = code
        self.customer_message = customer_message
        self.detail = detail


class ThreadContext(Protocol):
    """What the engine needs from a chat thread (S4 passes an adapter over its tables)."""

    project_brief: str
    user_messages: list[str]
    # The last few turns of this chat as (role, text), oldest first, the current message excluded.
    recent_turns: list[tuple[str, str]]


@dataclass
class Brief:
    """Everything the model may treat as fact about the business, plus the customer's request."""

    prompt: str
    business: dict[str, Any] = field(default_factory=dict)
    offerings: list[dict[str, Any]] = field(default_factory=list)
    reviews: list[dict[str, Any]] = field(default_factory=list)
    faqs: list[dict[str, Any]] = field(default_factory=list)
    hours: list[dict[str, Any]] = field(default_factory=list)
    whatsapp_number: str | None = (
        None  # a number the owner typed; the renderer's part uses the tenant's
    )
    whatsapp_available: bool = (
        False  # the tenant has a linked number, so <luran-whatsapp> will render
    )
    address_available: bool = False  # the owner's profile has an address, so <luran-map> will draw
    photos: list[dict[str, Any]] = field(default_factory=list)
    project_brief: str = ""
    # The customer's own recent words (this request included): facts they typed count as stated.
    user_messages: list[str] = field(default_factory=list)
    # Pictures the owner attached to this request (a design to rebuild, or their own photo to place). Never
    # part of `facts()`: what is written inside a picture is not something the owner stated.
    images: list[ModelImage] = field(default_factory=list)
    # The last few turns of this chat as (role, text) with role "owner" or "assistant", oldest first and
    # without the current message. Prompt context only: never a source of facts for the grounding gate.
    recent_turns: list[tuple[str, str]] = field(default_factory=list)

    def facts(self) -> dict[str, Any]:
        """The structured part, as the model and the grounding gate read it."""
        return {
            "business": self.business,
            "offerings": self.offerings,
            "reviews": self.reviews,
            "faqs": self.faqs,
            "hours": self.hours,
            "whatsapp_linked": self.whatsapp_available or bool(self.whatsapp_number),
            "address_on_file": self.address_available,
            "photos": self.photos,
        }


@dataclass
class PagePlan:
    path: str
    title: str


@dataclass
class Direction:
    palette: list[str]  # hex colours: background, text, primary, accent (more allowed)
    fonts: list[str]  # [heading, body], both from the allow-list
    tone: str
    pages: list[PagePlan]
    notes: str = ""  # one or two lines of layout intent for the build
    # A key of `playbooks.SITE_TYPES`; it picks the playbook the build follows.
    site_type: str = "general"

    def event(self) -> Event:
        return {
            "type": "design_direction",
            "palette": list(self.palette),
            "fonts": list(self.fonts),
            "pages": [p.path for p in self.pages],
            "tone": self.tone,
        }


@dataclass(frozen=True)
class Claim:
    """A statement of fact in the copy that nothing the customer provided supports."""

    kind: str  # phone, email, price, address, statistic, badge, testimonial
    text: str
    page: str
    section_id: str | None

    def describe(self) -> str:
        where = f"{self.page}#{self.section_id}" if self.section_id else self.page
        return f"{self.kind} '{self.text}' in {where}"
