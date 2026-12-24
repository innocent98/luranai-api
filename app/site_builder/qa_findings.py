"""What the owner is told about a QA verdict: the worker's findings turned into the publish decision's text.

The QA worker (luran-sites `src/qa`) answers findings with a stable `code`, a `severity`, the `page` it
saw it on, the section and the CSS selector of the element, and a free-text `message`. That `message`
quotes the site: link text, alt text, a line of copy, a URL. The owner is the site's author, but the
text also reaches logs, support screenshots and the dashboard's error tracker, and a site is built by a
model from a customer's own messages (phone numbers, e-mail addresses). So nothing the worker typed is
sent back. The owner reads **our** sentence for the code (the table below, from the worker's own
`ownerHint` per code, `luran-sites src/qa/codes.ts`), plus the page and the element that name *where*:

* `page`: a path (`/` for the home page, `/menu`) in the bundle's page-path shape, else `/`;
* `section_id`: the bundle's own section id (`^[a-z][a-z0-9-]{1,40}$`);
* `element`: the worker's CSS selector, only if it is made of tag, `#id`, `.class`, `:nth-of-type()` and
  combinators. Anything with a quote, bracket, `=`, `@` or `<` (an attribute value, markup) is dropped.

Severity is the worker's. A code we do not know (the worker adds codes; luran-sites `docs/sop/bundle-qa.md`
says "unknown codes must degrade to the finding's own severity") gets a generic sentence of its severity, so
a new error code still blocks and a new warning still does not. An unrecognised severity word counts as a
warning (it never blocks by itself: `blocked` from the worker still does). `info` is for logs and is not
listed.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from app.site_builder.qa import QaVerdict

MAX_LISTED = 25
MAX_NOT_VERIFIED = 10

COPY: dict[str, str] = {
    "QA_PAGE_LOAD_FAILED": "This page did not load properly, so visitors would see an error.",
    "QA_OVERFLOW_X": (
        "Something on this page is wider than a phone screen, so visitors can scroll sideways. "
        "Make it narrower or let it wrap."
    ),
    "QA_EDGE_GUTTER": "A strip of blank space shows down the side of this page.",
    "QA_TEXT_OFFSCREEN": "A word or line on this page is too long for the screen and gets cut off.",
    "QA_TEXT_CLIPPED": "Part of some text on this page is hidden by its container.",
    "QA_TEXT_OVERLAP": "Two pieces of text on this page sit on top of each other.",
    "QA_CONTRAST_LOW": (
        "Some text on this page is too close in colour to its background to read comfortably."
    ),
    "QA_CONTRAST_AA": "Some text on this page is a little faint against its background.",
    "QA_CONTRAST_UNVERIFIABLE": (
        "Text over a photo or gradient on this page could not be checked automatically."
    ),
    "QA_TAP_TARGET_TINY": "Some buttons or links on this page are too small to hit with a finger.",
    "QA_TAP_TARGET_SMALL": (
        "Some buttons or links on this page are smaller than the recommended size for a finger."
    ),
    "QA_IMG_ALT_MISSING": (
        "An image on this page has no description, so screen readers cannot describe it."
    ),
    "QA_IMG_ALT_WEAK": (
        "An image's description on this page is a file name or a placeholder word, not a description."
    ),
    "QA_IMG_BROKEN": "An image on this page failed to load and shows as a broken picture.",
    "QA_IMG_OVERSIZED": "An image on this page is much larger than needed and slows the page down.",
    "QA_IMG_HUGE": "An image on this page is so large it will be very slow on mobile data.",
    "QA_LINK_BROKEN": "A link on this page points to a page that does not exist.",
    "QA_LINK_ANCHOR_MISSING": "A button on this page scrolls to a section that is not on the page.",
    "QA_LINK_EMPTY": "A link or button on this page has no destination.",
    "QA_LINK_MALFORMED": (
        "A phone, email or WhatsApp link on this page is not written correctly, so it will not open."
    ),
    "QA_LINK_EXTERNAL_UNREACHABLE": "A link to another website on this page did not answer.",
    "QA_CONSOLE_ERROR": "This page logged an error in the browser while it loaded.",
    "QA_UNFILLED_IMAGE_SLOT": (
        "A picture spot on this page has no photo yet, so a grey placeholder shows. "
        "Add a photo or remove the spot."
    ),
    "QA_CSP_VIOLATION": (
        "Something on this page (a script, style or picture from another website) was blocked "
        "for your visitors' safety, so part of the page will not work."
    ),
    "QA_PAGE_ERROR": "A script on this page crashed.",
    "QA_REQUEST_FAILED": "A file this page asked for could not be loaded.",
    "QA_CLS_HIGH": "Content on this page jumps around while it loads, which is annoying on a phone.",
    "QA_PERF_TRANSFER": "This page downloads more data than a mobile connection should have to.",
    "QA_PERF_REQUESTS": "This page makes more requests than it should.",
    "QA_PERF_LCP": "The main content of this page takes too long to appear.",
    "QA_PERF_DOM": "This page has an unusually large number of elements.",
    "QA_MOBILE_NAV_MISSING": (
        "This page has many menu links and no menu button on a phone, so the links crowd the top "
        "of the screen. Put the navigation in a menu that opens from a button."
    ),
    "QA_SECTIONS_FEW": (
        "The home page has only a few sections. A fuller page (what you offer, how it works, "
        "questions, a closing call to action) looks more trustworthy."
    ),
    "QA_MOTION_IGNORES_REDUCED": (
        "Some animations keep moving for visitors who asked their phone for less motion. "
        "They should stand still for those visitors."
    ),
    "QA_MOTION_HIDES_CONTENT": (
        "Some text or pictures never appear because an entrance animation hides them. Visitors "
        "who prefer less motion, or whose browser blocks scripts, see an empty gap."
    ),
}
A11Y_COPY = "An accessibility check flagged something on this page."  # `QA_A11Y_<axe rule>`
GENERIC = {
    "error": "A problem was found on this page that must be fixed before the site can go live.",
    "warning": "The quality check noted something on this page that could be better.",
}

_CODE = re.compile(r"^QA_[A-Z0-9_]{1,56}$")
# The bundle contract's own shapes (`app/schemas/site_chat.py`: PAGE_PATH_PATTERN, SECTION_ID_PATTERN), so a
# finding's `page` and `section_id` can be passed straight back as a chat message's `selected`.
_PAGE = re.compile(r"^/$|^/[a-z0-9-]{1,60}(/[a-z0-9-]{1,60})?$")
_SECTION = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
# tag, #id, .class, :nth-of-type(n) and the combinators the worker writes (`>`, space, `+`, `~`); the
# worker abbreviates a long chain with `...`, which is made of dots.
_SELECTOR = re.compile(r"^[A-Za-z0-9_#.:>\s()+~-]{1,160}$")


def _code(raw: Any) -> str:
    text = str(raw or "")
    return text if _CODE.match(text) else "QA_UNKNOWN"


def _severity(raw: Any) -> str:
    return raw if raw in ("error", "warning", "info") else "warning"


def _page(raw: Any) -> str:
    path = "/" + str(raw or "").strip("/")
    return path if _PAGE.match(path) else "/"


def sentence(code: str, severity: str) -> str:
    if code in COPY:
        return COPY[code]
    if code.startswith("QA_A11Y_"):
        return A11Y_COPY
    return GENERIC.get(severity, GENERIC["warning"])


def present(raw: dict[str, Any]) -> dict[str, Any] | None:
    """One finding as the owner sees it, or None for an `info` finding (not shown)."""
    severity = _severity(raw.get("severity"))
    if severity == "info":
        return None
    code = _code(raw.get("code"))
    out: dict[str, Any] = {
        "code": code,
        "severity": severity,
        "message": sentence(code, severity),
        "page": _page(raw.get("page")),
    }
    section = str(raw.get("section_id") or raw.get("sectionId") or "")
    if _SECTION.match(section):
        out["section_id"] = section
    element = str(raw.get("selector") or raw.get("element") or "").strip()
    if _SELECTOR.match(element):
        out["element"] = element
    return out


def present_all(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Errors first, then warnings (the worker's order inside each); the same problem on the same page
    and element is listed once (two blocked loads on one page read the same to the owner)."""
    shown = [p for p in (present(f) for f in findings) if p is not None]
    shown.sort(key=lambda f: 0 if f["severity"] == "error" else 1)
    seen: set[tuple[Any, ...]] = set()
    unique = []
    for f in shown:
        key = (f["code"], f["severity"], f["page"], f.get("section_id"), f.get("element"))
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique[:MAX_LISTED]


def quality_check(verdict: QaVerdict | None) -> dict[str, Any]:
    """The `quality_check` slot of a successful publish response: `not_run` when the gate was off (or
    there was nothing new to check), else `passed` with the warnings the owner should see. A blocked
    or unavailable verdict never reaches here: those are the 422 and the 503."""
    if verdict is None:
        return {"status": "not_run", "errors": 0, "warnings": 0, "findings": [], "not_verified": []}
    return {
        "status": "passed",
        "errors": verdict.errors,
        "warnings": verdict.warnings,
        "findings": [f for f in present_all(verdict.findings) if f["severity"] == "warning"],
        "not_verified": list(verdict.not_verified[:MAX_NOT_VERIFIED]),
    }
