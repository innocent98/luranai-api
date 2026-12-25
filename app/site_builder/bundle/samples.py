"""Sample content: placeholder the engine may draw so an unfinished draft looks like a real site.

The engine never invents customers. When a business has no reviews yet it may place clearly marked SAMPLE
testimonials (`data-luran-sample="testimonial"` on the element), so the owner sees the layout and
replaces them. The renderer tags them "Sample" in the editor preview; the quote itself is exempt from the
grounding gate (`engine/grounding.py`). This module is the other half: a site that still carries one
is not published until the owner has seen the list of what is sample content and confirmed it
(`sample_content_confirmation_required`, 409; publishing again with `confirm_samples=<draft id>`, the id the 409 returned, goes through),
because a published page would show invented praise as if customers had said it. The marks stay in the
site's data after publishing.

`find_samples` reads the stored bundle as plain JSON (the layout and the pages' sections), so it works on
a draft exactly as stored, before any validation.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from html.parser import HTMLParser
from typing import Any
from uuid import UUID

from app.site_builder.errors import SiteError

SAMPLE_ATTR = "data-luran-sample"
DEFAULT_KIND = "content"
PHOTO_KIND = "photo"
_KIND_WORDS = {"testimonial": "testimonial", PHOTO_KIND: "picture"}
# Quote-aware: a ">" inside an attribute value does not end the tag.
_IMG_TAG = re.compile(r"<img\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*>", re.I)
_SAMPLE_ON_TAG = re.compile(r"\s+data-luran-sample\s*=\s*(?:\"[^\"]*\"|'[^']*'|\S+)", re.I)


class _Finder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.kinds: list[str] = []
        self.slots: list[str] = []  # the picture spaces of the sample pictures, in order

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        names = {k.lower(): v for k, v in attrs}
        if SAMPLE_ATTR in names:
            value = names[SAMPLE_ATTR]
            kind = "".join(c for c in (value or "").lower() if c.isalnum() or c == "-")
            self.kinds.append(kind[:30] or DEFAULT_KIND)
            if kind == PHOTO_KIND and names.get("data-slot"):
                self.slots.append(str(names["data-slot"]))


def _read(html: Any) -> _Finder:
    finder = _Finder()
    if not isinstance(html, str) or SAMPLE_ATTR not in html.lower():
        return finder
    try:
        finder.feed(html)
        finder.close()
    except Exception:  # noqa: BLE001 - markup the reader cannot parse is the scan's business
        pass
    return finder


def _kinds_in(html: Any) -> list[str]:
    return _read(html).kinds


def find_samples(bundle: Any) -> list[dict[str, Any]]:
    """Every sample element of a stored bundle (a dict or a `Bundle`), one entry per section and kind:
    `{"page": "/", "section_id": "proof", "kind": "testimonial", "count": 3}`. `page` is `layout` for the
    header and the footer. Empty when the site has none."""
    doc = bundle if isinstance(bundle, dict) else bundle.model_dump()
    found: list[dict[str, Any]] = []

    def collect(page: str, section: Any) -> None:
        if not isinstance(section, dict):
            return
        read = _read(section.get("html"))
        counts = Counter(read.kinds)
        for kind, count in sorted(counts.items()):
            entry: dict[str, Any] = {
                "page": page,
                "section_id": str(section.get("id") or ""),
                "kind": kind,
                "count": count,
            }
            if kind == PHOTO_KIND and read.slots:
                entry["slots"] = sorted(
                    set(read.slots)
                )  # the picture spaces, so a picture shown twice counts once
            found.append(entry)

    layout = doc.get("layout") or {}
    collect("layout", layout.get("header"))
    for page in doc.get("pages") or []:
        for section in (page or {}).get("sections") or []:
            collect(str(page.get("path") or "/"), section)
    collect("layout", layout.get("footer"))
    return found


def _slot_name(tag: str) -> str | None:
    found = re.search(r"""data-slot\s*=\s*["']([a-z][a-z0-9-]{1,40})["']""", tag, re.I)
    return found.group(1) if found else None


def _retag(bundle: Any, wanted: set[str], *, mark: bool) -> Any:
    """`bundle` with the sample mark added to (or removed from) the `<img data-slot>` tags of `wanted`."""
    doc = bundle.model_dump(mode="json")

    def fix(html: str) -> str:
        def one(match: re.Match[str]) -> str:
            tag = match.group(0)
            if _slot_name(tag) not in wanted:
                return tag
            clean = _SAMPLE_ON_TAG.sub("", tag)
            if not mark:
                return clean
            end = clean.rstrip().endswith("/>")
            body = clean.rstrip()[: -2 if end else -1].rstrip()
            return f'{body} {SAMPLE_ATTR}="{PHOTO_KIND}"{" /" if end else ""}>'

        return _IMG_TAG.sub(one, html)

    layout = doc.get("layout") or {}
    for part in (layout.get("header"), layout.get("footer")):
        if isinstance(part, dict) and isinstance(part.get("html"), str):
            part["html"] = fix(part["html"])
    for page in doc.get("pages") or []:
        for section in page.get("sections") or []:
            if isinstance(section.get("html"), str):
                section["html"] = fix(section["html"])
    return type(bundle).model_validate(doc)


def mark_photo_samples(bundle: Any, slots: Iterable[str]) -> Any:
    """Mark the pictures of `slots` as SAMPLE content: a stand-in picture of a person that Luran put there
    because the owner asked for every space to be filled (or said the site is practice). It is listed
    (and must be confirmed) when the owner publishes, exactly like a sample testimonial."""
    wanted = set(slots)
    return _retag(bundle, wanted, mark=True) if wanted else bundle


def clear_photo_sample(bundle: Any, slot: str) -> Any:
    """The sample mark removed from `slot`: the owner gave a real picture for it."""
    if not any(item["kind"] == PHOTO_KIND for item in find_samples(bundle)):
        return bundle
    return _retag(bundle, {slot}, mark=False)


def sample_counts(samples: list[dict[str, Any]]) -> dict[str, int]:
    """Items per kind. A sample picture is counted once per picture space, however many sections show it."""
    totals: Counter[str] = Counter()
    photo_slots: set[str] = set()
    for item in samples:
        if item["kind"] == PHOTO_KIND and item.get("slots"):
            photo_slots.update(item["slots"])
        else:
            totals[item["kind"]] += int(item.get("count") or 1)
    if photo_slots:
        totals[PHOTO_KIND] += len(photo_slots)
    return dict(sorted(totals.items()))


def describe(samples: list[dict[str, Any]]) -> str:
    parts = []
    for kind, count in sample_counts(samples).items():
        word = _KIND_WORDS.get(kind, "item")
        parts.append(f"{count} sample {word}{'' if count == 1 else 's'}")
    return ", ".join(parts)


def parse_confirmation(value: str | None) -> UUID | None:
    """The draft id a `confirm_samples` value names, or None when it names none (absent, `true`, anything
    that is not a draft id). A value that names no draft is not a confirmation of anything."""
    try:
        return UUID(str(value).strip()) if value else None
    except ValueError:
        return None


def require_confirmed_samples(
    bundle: Any, draft_id: UUID | None = None, confirmed_for: UUID | None = None
) -> None:
    """409 while the draft still has sample content and the owner has not confirmed THIS draft's list.

    `draft_id` is the draft being published; `confirmed_for` is the draft id the owner sent back as
    `confirm_samples`, which the 409 handed out with the list. A confirmation is for the draft the owner
    looked at: if the draft changed since, nothing is published and the owner is shown the new list
    (`sample_content_changed`), because the edit may have added samples they never saw.

    Nothing is published by a refused request; the body lists the samples (`samples`: page, section id,
    kind, count; `counts`: per kind), the draft they are for (`draft_version_id`) and how to confirm
    (`confirm_with`). Sample testimonials get firmer wording: invented customer quotes can breach
    advertising and consumer-protection rules, and the owner answers for what goes live."""
    samples = find_samples(bundle)
    if not samples or (draft_id is not None and confirmed_for == draft_id):
        return
    counts = sample_counts(samples)
    changed = confirmed_for is not None
    message = ""
    if changed:
        message = "The site changed after you looked at its sample content. "
    message += f"Your site still has sample content ({describe(samples)}). "
    if "testimonial" in counts:
        message += (
            "Sample testimonials are invented quotes, not things customers said. Publishing them as if "
            "they were real can breach advertising and consumer-protection rules, and you are responsible "
            "for everything that goes live. Replace them with real quotes or remove them. "
        )
    else:
        message += "These are stand-ins, not your own content. "
    message += (
        "Look at this list again, then confirm to publish anyway."
        if changed
        else "To publish anyway, confirm that you have seen this list."
    )
    raise SiteError(
        409,
        "sample_content_changed" if changed else "sample_content_confirmation_required",
        message,
        samples=samples,
        counts=counts,
        draft_version_id=str(draft_id) if draft_id else None,
        confirm_with=(
            f"confirm_samples={draft_id}" if draft_id else "confirm_samples=<draft_version_id>"
        ),
    )
