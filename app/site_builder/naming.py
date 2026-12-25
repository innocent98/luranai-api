"""The name (and so the web address) a new site starts with.

A project is created from the owner's first message, which is a request ("a bakery in Lagos that sells
puff puff"), not a name. The site's title, the business name the engine is given (`engine/brief.py`) and
the address `<slug>.<sites-domain>` all start from the BUSINESS NAME instead: the tenant's display name
(what the owner typed at registration). Only when that is unusable (empty, or no letter or digit in
it) is the first message the fallback, as before.

The address is derived from the name once, at creation, and is then the owner's: it never follows a
later change of the business name. The owner may change it at any time, published or not (a published
site's old address keeps redirecting for a while: `addresses.py`). See docs/sop/site-builder-naming-checkout.md
and docs/sop/site-builder-address-rename.md.
"""

from __future__ import annotations

import re
import unicodedata

from app.db.models.tenant import Tenant

SITE_NAME_MAX = 120  # the `sites.name` rule (SiteService.create)
PROMPT_NAME_MAX = 60  # a name cut from the first message stays short

_CONTROL = re.compile(r"[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202e\u2060-\u2064\ufeff]")


def _tidy(text: str | None) -> str:
    """One line, no control or invisible characters, single spaces."""
    return " ".join(_CONTROL.sub(" ", text or "").split())


def _has_letter_or_digit(text: str) -> bool:
    return any(unicodedata.category(ch)[0] in ("L", "N") for ch in text)


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # Back up to the last space when that keeps most of the name: never end on half a word.
    space = cut.rfind(" ")
    return (cut[:space] if space >= limit // 2 else cut).rstrip(" -,.;:")


def business_name(tenant: Tenant | None) -> str | None:
    """The tenant's business name, or None when there is no usable one."""
    if tenant is None:
        return None
    name = _tidy(tenant.display_name)
    return _clip(name, SITE_NAME_MAX) if name and _has_letter_or_digit(name) else None


def name_from_prompt(prompt: str) -> str:
    """The fallback: the opening words of the first message."""
    return _clip(_tidy(prompt), PROMPT_NAME_MAX)


def initial_site_name(tenant: Tenant | None, prompt: str) -> str:
    """Business name first, the first message only when there is no business name."""
    return business_name(tenant) or name_from_prompt(prompt) or "My website"
