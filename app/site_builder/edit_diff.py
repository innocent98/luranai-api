"""What an edit changed, derived from the two specs (never from what a model says it did).

`describe_changes(before, after)` returns a short list the editor can show next to the model's own
summary, so the owner sees the truth even if the sentence is vague:
`{"area": "section", "action": "updated", "id": "hero", "label": "Hero", "fields": ["heading"]}`.
"""

from __future__ import annotations

from typing import Any

_SITE_AREAS = ("meta", "theme", "contact", "footer", "chat", "nav", "headerCta", "commerce")
MAX_CHANGES = 30


def _label(section: dict[str, Any]) -> str:
    return str(section.get("heading") or section.get("eyebrow") or section["type"])[:60]


def _changed_keys(old: Any, new: Any) -> list[str]:
    if not isinstance(old, dict) or not isinstance(new, dict):
        return [] if old == new else ["(value)"]
    keys = [k for k in {**old, **new} if old.get(k) != new.get(k)]
    return sorted(keys)


def describe_changes(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for area in _SITE_AREAS:
        if before.get(area) != after.get(area):
            fields = _changed_keys(before.get(area), after.get(area))
            if area in ("chat",):
                fields = [f for f in fields if f not in ("tenantId", "publicKey")]
            out.append({"area": area, "action": "updated", "fields": fields})

    old_pages = {p["id"]: p for p in before["pages"]}
    new_pages = {p["id"]: p for p in after["pages"]}
    for pid, page in new_pages.items():
        if pid not in old_pages:
            out.append({"area": "page", "action": "added", "id": pid, "label": page["title"]})
    for pid, page in old_pages.items():
        if pid not in new_pages:
            out.append({"area": "page", "action": "removed", "id": pid, "label": page["title"]})
    for pid, page in new_pages.items():
        old = old_pages.get(pid)
        if old and _changed_keys(
            {k: v for k, v in old.items() if k != "sections"},
            {k: v for k, v in page.items() if k != "sections"},
        ):
            out.append(
                {
                    "area": "page",
                    "action": "updated",
                    "id": pid,
                    "label": page["title"],
                    "fields": _changed_keys(
                        {k: v for k, v in old.items() if k != "sections"},
                        {k: v for k, v in page.items() if k != "sections"},
                    ),
                }
            )

    old_sections = {
        s["id"]: (p["id"], i, s) for p in before["pages"] for i, s in enumerate(p["sections"])
    }
    new_sections = {
        s["id"]: (p["id"], i, s) for p in after["pages"] for i, s in enumerate(p["sections"])
    }
    for sid, (_page, _i, section) in new_sections.items():
        if sid not in old_sections:
            out.append({"area": "section", "action": "added", "id": sid, "label": _label(section)})
    for sid, (_page, _i, section) in old_sections.items():
        if sid not in new_sections:
            out.append(
                {"area": "section", "action": "removed", "id": sid, "label": _label(section)}
            )
    for sid, (_page_id, _index, section) in new_sections.items():
        if sid not in old_sections:
            continue
        _old_page, _old_index, old = old_sections[sid]
        fields = _changed_keys(old, section)
        if fields:
            out.append(
                {
                    "area": "section",
                    "action": "updated",
                    "id": sid,
                    "label": _label(section),
                    "fields": fields,
                }
            )
    out += _moves(before, after, old_sections, new_sections)
    return out[:MAX_CHANGES]


def _longest_increasing(seq: list[int]) -> set[int]:
    """Indices (into `seq`) of one longest increasing subsequence."""
    best: list[list[int]] = []
    for i, value in enumerate(seq):
        prev = max((b for b in best if seq[b[-1]] < value), key=len, default=[])
        best.append([*prev, i])
    return set(max(best, key=len)) if best else set()


def _moves(before, after, old_sections, new_sections) -> list[dict[str, Any]]:
    """Sections that changed page, or that left the order the others kept on their page."""
    out: list[dict[str, Any]] = []
    moved: set[str] = set()
    for sid, (page_id, _i, _s) in new_sections.items():
        if sid in old_sections and old_sections[sid][0] != page_id:
            moved.add(sid)
    for page in after["pages"]:
        same = [
            s["id"]
            for s in page["sections"]
            if s["id"] in old_sections and old_sections[s["id"]][0] == page["id"]
        ]
        old_order = [
            s["id"]
            for p in before["pages"]
            if p["id"] == page["id"]
            for s in p["sections"]
            if s["id"] in same
        ]
        ranks = [old_order.index(sid) for sid in same]
        keep = _longest_increasing(ranks)
        moved |= {sid for i, sid in enumerate(same) if i not in keep}
    for sid in moved:
        section = new_sections[sid][2]
        out.append({"area": "section", "action": "moved", "id": sid, "label": _label(section)})
    return out


_AREA_WORDS = {
    "meta": "the site details",
    "theme": "the theme",
    "contact": "the contact details",
    "footer": "the footer",
    "chat": "the chat settings",
    "nav": "the menu",
    "headerCta": "the header button",
    "commerce": "the shop settings",
}


def summarize_changes(changes: list[dict[str, Any]]) -> str:
    """One plain sentence for a version note, from the changes alone."""
    if not changes:
        return "No changes"
    parts: list[str] = []
    for c in changes[:3]:
        if c["area"] in ("section", "page"):
            what = f'{c["area"]} "{c["label"]}"'
        else:
            what = _AREA_WORDS.get(c["area"], c["area"])
        parts.append(f"{c['action'].capitalize() if not parts else c['action']} {what}")
    text = "; ".join(parts)
    if len(changes) > 3:
        text += f" and {len(changes) - 3} more"
    return text[:240]
