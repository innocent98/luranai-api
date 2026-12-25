"""T1: the brief the model builds from.

`build_brief` collects what Luran already knows about the tenant (profile, catalogue, hours, the linked
WhatsApp line) and the customer's request. Every part is optional: a developer with no data gets an empty
brief and the site is built from the prompt alone. Nothing is invented to fill a gap, and the model is
told which facts it has (`whatsapp_linked`, an empty `reviews` list) so it leaves sections out instead
of faking them.

There is no tenant-level store of reviews or FAQs (`bound.py` says the same), so those lists are empty
until one exists. What the owner's published parts can draw is decided by `bound.data_on_file`, the one
place that also feeds the public payload, so what the model is told and what a visitor sees cannot
disagree: the linked WhatsApp number (`whatsapp_linked`), the company profile's hours (`hours`) and
address (`address_on_file`).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.business_profile import BusinessProfile
from app.db.models.site import Site
from app.db.models.tenant import Tenant
from app.site_builder.bound import data_on_file, offerings_bound, profile_hours
from app.site_builder.engine.types import Brief, ThreadContext

MAX_OFFERINGS_IN_BRIEF = 40
MAX_TEXT = 600
MAX_USER_MESSAGES = 12
MAX_RECENT_TURNS = 6


def _clip(value: Any, limit: int = MAX_TEXT) -> str:
    return " ".join(str(value or "").split())[:limit]


def _offering(item: dict[str, Any]) -> dict[str, Any]:
    price = item.get("price") or None
    out: dict[str, Any] = {
        "name": _clip(item.get("name"), 160),
        "description": _clip(item.get("description"), 300),
        "category": _clip(item.get("category"), 60),
        "available": bool(item.get("available", True)),
        "has_photo": bool(item.get("imageUrl")),
    }
    if isinstance(price, dict) and price.get("amount") is not None:
        out["price"] = price["amount"]
        out["currency"] = price.get("currency")
    return {k: v for k, v in out.items() if v not in ("", None)}


def _business(site: Site, tenant: Tenant | None, profile: BusinessProfile | None) -> dict[str, Any]:
    out: dict[str, Any] = {"name": site.name}
    if tenant is not None:
        out["description"] = _clip(tenant.long_description or tenant.description)
        out["tagline"] = _clip(tenant.support_headline, 160)
        out["response_time"] = _clip(tenant.support_response_time, 120)
    if profile is not None:
        out["industry"] = _clip(profile.industry, 120)
        out["summary"] = _clip(profile.summary)
        out["positioning"] = _clip(profile.positioning)
        if profile.audience:
            out["audience"] = [_clip(a, 120) for a in list(profile.audience)[:6]]
        tone = profile.tone if isinstance(profile.tone, dict) else {}
        if tone:
            out["tone"] = {k: _clip(v, 80) for k, v in list(tone.items())[:6]}
    return {k: v for k, v in out.items() if v not in ("", None, [], {})}


def build_brief(db: Session, site: Site, prompt: str, thread: ThreadContext | None = None) -> Brief:
    """Everything the engine may state as fact, for `site`'s tenant only (every query is scoped)."""
    tenant = db.get(Tenant, site.tenant_id)
    profile = db.execute(
        select(BusinessProfile).where(BusinessProfile.tenant_id == site.tenant_id)
    ).scalar_one_or_none()
    rows = offerings_bound(db, site.tenant_id, None)[:MAX_OFFERINGS_IN_BRIEF]
    offerings = [_offering(r) for r in rows]
    on_file = data_on_file(db, site.tenant_id)
    shown_hours = profile_hours(tenant)
    hours: list[dict[str, Any]] = (
        [{"text": shown_hours["display"][0]["hours"]}] if shown_hours is not None else []
    )
    messages = list(getattr(thread, "user_messages", None) or [])[-MAX_USER_MESSAGES:]
    if prompt and (not messages or messages[-1] != prompt):
        messages.append(prompt)
    return Brief(
        prompt=prompt,
        business=_business(site, tenant, profile),
        offerings=offerings,
        reviews=[],
        faqs=[],
        hours=hours,
        whatsapp_number=None,  # the number is the tenant's setting: the renderer's part supplies it
        whatsapp_available=on_file["whatsapp"],
        address_available=on_file["address"],
        photos=[{"offering": o["name"]} for o in offerings if o.get("has_photo") and o.get("name")][
            :12
        ],
        project_brief=_clip(getattr(thread, "project_brief", ""), 8000),
        user_messages=[_clip(m, 4000) for m in messages],
        recent_turns=[
            (str(role), _clip(text, 1200))
            for role, text in (getattr(thread, "recent_turns", None) or [])[-MAX_RECENT_TURNS:]
        ],
    )
