"""Prompt text for the engine: the design guide (a markdown file next to this module) and the pieces
each call adds to it. Brief and request text is untrusted: it is delimited with a per-request nonce
and the guide says everything between the markers is data."""

from __future__ import annotations

import json
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.site_builder.engine.fonts import FONT_ALLOW_LIST
from app.site_builder.engine.playbooks import playbook_text
from app.site_builder.engine.types import Brief, Direction

_GUIDE = Path(__file__).with_name("design_guide.md")

EDIT_FORMAT = """\
# Editing a site that already exists

You are given the current site (written in the same block format as above) and the owner's request. Answer with the SMALLEST set of blocks that makes the change. Everything you do not mention stays exactly as it is. Each block starts with an `@@` line:

- `@@replace page=/ id=hero` : the body is the complete new inner markup of that section.
- `@@add_after page=/ after=hero id=new-id` : a new section after `hero` (`after=none` puts it first).
- `@@remove page=/ id=old-id`
- `@@reorder page=/ ids=a,b,c` : every section id of that page, in the new order.
- `@@add_page path=/faq title="FAQ" description="..."` followed by one or more `@@section id=...` blocks.
- `@@remove_page path=/old`
- `@@header id=site-header` / `@@footer id=site-footer` : the body replaces it. `@@remove_header` / `@@remove_footer` remove it.
- `@@css_append` : CSS added at the end of the stylesheet. This is the best way to change the look ("darker", "more premium", new fonts, new colours): append overrides (new `:root` variables, new rules) and replace only the sections whose markup must change.
- `@@css_replace` : the whole stylesheet; only when appending cannot do it.
- `@@js_replace` : the whole script. It must keep every existing behaviour and add the new one.
- `@@meta` : a JSON object with only the fields that change.
- `@@slot id=hero-photo alt="what the picture shows" stock="search words"` : describe a picture space. The alt text is the brief for the AI painter; Luran paints new or re-described EMPTY spaces itself after your edit, so write good alt text and do NOT promise pictures. Add `stock="..."` (two to five plain search words, such as `stock="wedding photographer at work"`) only when the owner asks for free stock photos and the request says stock photos are available. A `@@slot` block never removes a picture that is already there.
- `@@reply` : one to four plain sentences to the owner saying what you changed or why you did not.
- `@@end`

Rules for edits:
- Section ids stay unique across the whole site. A new section gets a new id. `page` is the page path as written in the site.
- Do what was asked and nothing else: keep the owner's wording, pictures (`<img data-slot>` slots keep their ids) and facts. Remove content only if asked.
- Pictures: you cannot browse Unsplash, Freepik or any other website, and you never write an image address. Luran fills picture spaces with AI pictures it paints, with free stock photos from Unsplash or Pixabay (when the request says they are available), or with the owner's own uploads. Never say a picture was added, will be added or is missing: Luran adds a line about what it actually made after your reply. Never tell the owner to replace pictures before publishing: Luran says that once itself. If the owner asks for free stock photos and the request says they are NOT available, say so plainly in one sentence (Luran needs an Unsplash or Pixabay key that its team has to set up) and offer AI pictures or an upload. Freepik and other sites have no open service Luran can use.
- If the owner points at a section ("this section"), change that section and, if the look must stay consistent, the CSS; leave the other sections alone.
- All the rules above about facts, parts, images, responsiveness and the JavaScript subset apply to every edit. A new behaviour that needs script goes in `@@js_replace`; state is driven through `classList` and `data-*`, styled in CSS.
- If the request is unclear, impossible with these tools, or asks for something you must not build (collecting passwords or card details, impersonating a bank or another company), change nothing: answer with only `@@reply` (a plain explanation, or ONE clarifying question) and `@@end`.
"""

REPAIR_NOTE = """\
Your previous answer had problems, listed below. Fix every one of them. {how}
Keep everything else exactly as it was, and keep the same facts: do not add anything invented to fix a problem, remove the offending part instead.
"""

IMPROVE_NOTE = """\
Your site is valid, but it is below the quality bar in these points. Improve each one. {how}
Keep everything else exactly as it is. All the rules about facts still apply: add nothing invented, and use only clearly marked SAMPLE testimonials for social proof when you have no real reviews.
"""

REPAIR_OPS = (
    "Answer with edit blocks only (`@@replace`, `@@css_replace`, `@@js_replace`, `@@remove`, and so on, "
    "as in the editing rules), one block per fix, then `@@end`. Do not repeat the parts that were fine."
)
REPAIR_FULL = (
    "Write the COMPLETE answer again from `@@meta` to `@@end`, in the same block format as before."
    " If it was cut off, write a tighter site: fewer sections, shorter CSS, so it fits."
)


@lru_cache(maxsize=1)
def design_guide() -> str:
    return _GUIDE.read_text(encoding="utf-8").replace("{FONTS}", ", ".join(FONT_ALLOW_LIST))


def build_system_prompt() -> str:
    return design_guide()


def edit_system_prompt() -> str:
    return design_guide() + "\n\n" + EDIT_FORMAT


def new_nonce() -> str:
    return secrets.token_hex(6)


def _facts_json(brief: Brief) -> str:
    return json.dumps(brief.facts(), ensure_ascii=False, indent=1)


def brief_block(brief: Brief, nonce: str) -> str:
    """The business data, delimited, plus the project memory (the owner's earlier decisions)."""
    parts = [f"<<<BRIEF-{nonce}", "Business facts known to Luran (JSON):", _facts_json(brief)]
    if brief.project_brief:
        parts += ["", "What this project has settled so far:", brief.project_brief]
    parts.append(f"BRIEF-{nonce}>>>")
    return "\n".join(parts)


def request_block(text: str, nonce: str) -> str:
    return f"<<<REQUEST-{nonce}\n{text}\nREQUEST-{nonce}>>>"


def direction_text(direction: Direction) -> str:
    pages = ", ".join(f"{p.path} ({p.title})" for p in direction.pages)
    lines = [
        "Design direction already decided for this site (follow it):",
        f"- palette: {', '.join(direction.palette)}",
        f"- fonts: heading {direction.fonts[0]}, body {direction.fonts[-1]}",
        f"- tone: {direction.tone}",
        f"- pages: {pages}",
    ]
    if direction.notes:
        lines.append(f"- notes: {direction.notes}")
    return "\n".join(lines)


def build_user_message(brief: Brief, direction: Direction, nonce: str) -> str:
    return "\n\n".join(
        [
            brief_block(brief, nonce),
            direction_text(direction),
            playbook_text(direction.site_type),
            request_block(brief.prompt, nonce),
            "Build the complete site now, in the block format, ending with @@reply and @@end.",
        ]
    )


def repair_message(problems: list[str], *, whole: bool) -> str:
    listed = "\n".join(f"- {p}" for p in problems)
    return f"{REPAIR_NOTE.format(how=REPAIR_FULL if whole else REPAIR_OPS)}\nProblems:\n{listed}"


def improve_message(shortfalls: list[str]) -> str:
    listed = "\n".join(f"- {p}" for p in shortfalls)
    return f"{IMPROVE_NOTE.format(how=REPAIR_OPS)}\nPoints:\n{listed}"


def as_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1)
