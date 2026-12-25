"""Sample content: placeholder the engine may draw so an unfinished draft looks like a real site.

The engine never invents customers. When a business has no reviews yet it may place clearly marked SAMPLE
testimonials (`data-luran-sample="testimonial"` on the element), so the owner sees the layout and
replaces them. The renderer tags them "Sample" in the editor preview; the quote itself is exempt from the
grounding gate (`engine/grounding.py`). This module is the other half: a site that still carries one
cannot be published (`sample_content_present`, 422), because a published page would show invented
praise as if customers had said it.

`find_samples` reads the stored bundle as plain JSON (the layout and the pages' sections), so it works on
a draft exactly as stored, before any validation.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from html.parser import HTMLParser
from typing import Any

from app.site_builder.errors import SiteError

SAMPLE_ATTR = "data-luran-sample"
DEFAULT_KIND = "content"
PHOTO_KIND = "photo"
_KIND_WORDS = {"testimonial": "testimonial", PHOTO_KIND: "picture"}
_IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
_SAMPLE_ON_TAG = re.compile(r"\s+data-luran-sample\s*=\s*(?:\"[^\"]*\"|'[^']*'|\S+)", re.I)


class _Finder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.kinds: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for key, value in attrs:
            if key.lower() == SAMPLE_ATTR:
                kind = "".join(c for c in (value or "").lower() if c.isalnum() or c == "-")
                self.kinds.append(kind[:30] or DEFAULT_KIND)


def _kinds_in(html: Any) -> list[str]:
    if not isinstance(html, str) or SAMPLE_ATTR not in html.lower():
        return []
    finder = _Finder()
    try:
        finder.feed(html)
        finder.close()
    except Exception:  # noqa: BLE001 - markup the reader cannot parse is the scan's business
        return finder.kinds
    return finder.kinds


def find_samples(bundle: Any) -> list[dict[str, Any]]:
    """Every sample element of a stored bundle (a dict or a `Bundle`), one entry per section and kind:
    `{"page": "/", "section_id": "proof", "kind": "testimonial", "count": 3}`. `page` is `layout` for the
    header and the footer. Empty when the site has none."""
    doc = bundle if isinstance(bundle, dict) else bundle.model_dump()
    found: list[dict[str, Any]] = []

    def collect(page: str, section: Any) -> None:
        if not isinstance(section, dict):
            return
        counts = Counter(_kinds_in(section.get("html")))
        for kind, count in sorted(counts.items()):
            found.append(
                {
                    "page": page,
                    "section_id": str(section.get("id") or ""),
                    "kind": kind,
                    "count": count,
                }
            )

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
    because the owner asked for every space to be filled (or said the site is practice). The site cannot be
    published while one is left, exactly like a sample testimonial."""
    wanted = set(slots)
    return _retag(bundle, wanted, mark=True) if wanted else bundle


def clear_photo_sample(bundle: Any, slot: str) -> Any:
    """The sample mark removed from `slot`: the owner gave a real picture for it."""
    if not any(item["kind"] == PHOTO_KIND for item in find_samples(bundle)):
        return bundle
    return _retag(bundle, {slot}, mark=False)


def describe(samples: list[dict[str, Any]]) -> str:
    totals: Counter[str] = Counter()
    for item in samples:
        totals[item["kind"]] += int(item.get("count") or 1)
    parts = []
    for kind, count in sorted(totals.items()):
        word = _KIND_WORDS.get(kind, "item")
        parts.append(f"{count} sample {word}{'' if count == 1 else 's'}")
    return ", ".join(parts)


def require_no_samples(bundle: Any) -> None:
    """422 `sample_content_present` while the draft still has sample content."""
    samples = find_samples(bundle)
    if not samples:
        return
    raise SiteError(
        422,
        "sample_content_present",
        f"Your site still has sample content ({describe(samples)}). "
        "Replace it with real content from your customers or remove it, then publish again.",
        samples=samples,
    )
