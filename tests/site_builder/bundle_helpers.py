"""Hand-built bundle documents for the bundle tests (the shape pinned in the S1 plan, section 2.1)."""

import copy
from typing import Any


def section(sid: str = "hero", html: str = "<h1>Hello</h1>") -> dict[str, Any]:
    return {"id": sid, "html": html}


def page(path: str = "/", sections: list[dict] | None = None, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "path": path,
        "title": "Home" if path == "/" else path.strip("/").title(),
        "description": "A page.",
        "sections": sections if sections is not None else [section()],
    }
    out.update(extra)
    return out


def bundle(**changes: Any) -> dict[str, Any]:
    """A small valid bundle; keyword arguments replace top-level keys."""
    doc: dict[str, Any] = {
        "version": 1,
        "meta": {"title": "Ada's Kitchen", "description": "Home cooking in Lagos.", "lang": "en"},
        "layout": {
            "header": section("site-header", '<nav><a href="/">Home</a></nav>'),
            "footer": section("site-footer", "<p>Thanks for visiting.</p>"),
        },
        "pages": [page("/", [section("hero"), section("menu", "<h2>Menu</h2>")])],
        "css": "body{margin:0}",
        "js": "",
        "assets": [],
    }
    doc.update(copy.deepcopy(changes))
    return doc


def unchecked(doc: dict[str, Any]):
    """A `Bundle` built WITHOUT validation, for documents the contract itself refuses (a `<script>` in
    a section is a contract error), so the scan can be shown to refuse them as well (defence in depth).
    """
    from app.site_builder.bundle.model import Bundle, Layout, Meta, Page, Section, Slot

    def sec(raw):
        return None if raw is None else Section.model_construct(**raw)

    return Bundle.model_construct(
        version=doc["version"],
        meta=Meta.model_construct(**doc["meta"]),
        layout=Layout.model_construct(
            header=sec(doc["layout"]["header"]), footer=sec(doc["layout"]["footer"])
        ),
        pages=[
            Page.model_construct(**{**p, "sections": [sec(s) for s in p["sections"]]})
            for p in doc["pages"]
        ],
        css=doc["css"],
        js=doc["js"],
        assets=[Slot.model_construct(**a) for a in doc["assets"]],
    )
