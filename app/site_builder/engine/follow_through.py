"""Q11: follow through on what the owner asked, completely, and report only what is true.

Three small deterministic pieces sit around the model so an edit does not depend on the model remembering to
be thorough or honest:

* `read_intent` reads the owner's message (and their recent ones) for the things the engine acts on without
  asking the model: "all image spaces", "free stock", "sketch them", "this is for practice".
* `stock_queries` turns a picture space into an ordered ladder of search words, from specific to broad, so one
  unlucky query ("no free photo matched those words") is never the end of a slot.
* `diff_summary` and `clean_reply` build the closing summary from the site itself (the before and after
  bundles), and strip the model's own sentences about pictures and counts, which it cannot know yet at the
  time it writes them.

Nothing here calls a model or touches the database.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.site_builder.bundle.model import Bundle, Slot, SlotNone

# -- what the owner asked ------------------------------------------------------------------------------

_PICTURE_WORDS = re.compile(
    r"\b(?:images?|pictures?|photos?|photographs?|pics?|imagery|visuals?|illustrations?)\b", re.I
)
_STOCK_WORDS = re.compile(
    r"\b(?:stock|unsplash|pexels|freepik|pixabay|shutterstock|free\s+(?:images?|photos?|pictures?))\b",
    re.I,
)
_AI_WORDS = re.compile(
    r"\b(?:sketch\w*|draw\w*|paint\w*|generat\w*|illustrat\w*|render\w*|ai\s+(?:images?|pictures?|photos?)"
    r"|(?:images?|pictures?)\s+(?:made|created)\s+by\s+ai|create\s+(?:them|the\s+(?:images?|pictures?)))\b",
    re.I,
)
# "all image spaces", "every image space", "each picture", "fill everything", "fill them all"
_ALL_WORDS = re.compile(
    r"\b(?:all|every|each|whole|entire)\b[^.!?\n]{0,30}"
    r"\b(?:images?|pictures?|photos?|pics?|spaces?|slots?|places?|spots?|boxes|frames?|gallery|galleries)\b"
    r"|\bfill\s+(?:up\s+)?(?:every\s*thing|them\s+all|all\s+of\s+them|it\s+all)\b"
    r"|\b(?:no|not\s+any)\s+(?:empty|blank)\s+(?:images?|pictures?|spaces?|slots?|places?|boxes)\b",
    re.I,
)
_PRACTICE_WORDS = re.compile(
    r"\b(?:practi[cs]e|practising|just\s+testing|testing|test\s+site|demo|dummy|placeholders?|stand[-\s]?ins?"
    r"|mock[-\s]?ups?|samples?|not\s+(?:going|gonna)\s+(?:public|live)|not\s+(?:publishing|going\s+to\s+publish)"
    r"|won'?t\s+(?:be\s+)?publish\w*|never\s+(?:going\s+)?(?:public|live)|just\s+for\s+now|temporary)\b",
    re.I,
)
# "pictures of people", "photos of the team", "portrait photos": the owner names people pictures themselves.
_PEOPLE_ASK = re.compile(
    r"\b(?:images?|pictures?|photos?|photographs?|pics?|portraits?)\s+(?:of|with|showing)\s+(?:the\s+|our\s+|some\s+)?"
    r"(?:people|persons?|faces?|team|staff|founders?|models?|couples?|brides?|families|clients?)\b"
    r"|\b(?:people|portrait|team|staff|headshot)s?\s+(?:images?|pictures?|photos?|photographs?)\b",
    re.I,
)
_CLAUSE_SPLIT = re.compile(r"[.;\n]+|\s+(?:and\s+also|also|then|plus|after\s+that)\s+", re.I)


def wants_pictures(message: str) -> bool:
    return bool(_PICTURE_WORDS.search(message or ""))


def wants_stock(message: str) -> bool:
    return bool(_STOCK_WORDS.search(message or ""))


@dataclass(frozen=True)
class Intent:
    """What the owner's words mean for the picture step. Every flag is a plain reading of the message."""

    pictures: bool = False  # the message is about pictures at all
    stock: bool = False  # free stock photos were named
    ai: bool = False  # drawn / generated / "sketched" pictures were named
    all_spaces: bool = False  # "all image spaces", "every picture"
    practice: bool = False  # "this is for practice", "not going public", "just a demo"
    people: bool = False  # people or portrait pictures were named

    @property
    def people_ok(self) -> bool:
        """People spaces are filled (as marked samples) when the owner says it is practice or asks for all
        spaces or for people pictures by name. Without that they stay the owner's own real photos.
        """
        return self.practice or self.all_spaces or self.people

    @property
    def stock_first(self) -> bool:
        """Free photos first when stock was named; otherwise AI first (pictures are on by default)."""
        return self.stock

    @property
    def ai_allowed(self) -> bool:
        """AI pictures are painted unless the owner asked ONLY for stock photos (the free route is theirs
        to choose; the reply then offers AI instead). Naming AI, asking for every space, or saying it is
        practice means any source will do."""
        return (not self.stock) or self.ai or self.all_spaces or self.practice

    @property
    def stock_fallback(self) -> bool:
        """Stock photos fill spaces the AI step could not when the owner wants every space filled."""
        return self.all_spaces or self.practice

    @property
    def multi_part(self) -> bool:
        return self.all_spaces


def read_intent(message: str, earlier: list[str] | None = None) -> Intent:
    """`message` is the owner's newest message; `earlier` their previous ones (oldest first). "Practice" is
    a standing statement about the site, so it counts from the last few messages; everything else counts
    only from the newest message."""
    text = message or ""
    recent = " ".join((earlier or [])[-5:])
    return Intent(
        pictures=wants_pictures(text),
        stock=wants_stock(text),
        ai=bool(_AI_WORDS.search(text)),
        all_spaces=bool(_ALL_WORDS.search(text)),
        practice=bool(_PRACTICE_WORDS.search(text) or _PRACTICE_WORDS.search(recent)),
        people=bool(_PEOPLE_ASK.search(text)),
    )


def is_multi_part(message: str) -> bool:
    """Three or more asks in one message, or a long one: worth the model's full thinking effort."""
    text = message or ""
    clauses = [c for c in _CLAUSE_SPLIT.split(text) if len(c.split()) >= 3]
    return len(text.split()) > 45 or len(clauses) >= 3 or bool(_ALL_WORDS.search(text))


# -- stock search words --------------------------------------------------------------------------------

_STOP = frozenset(
    "a an and are as at be been being by for from has have in into is it its of on or that the their "
    "this to was were with without your you our we us my me i photo photos picture pictures image images "
    "pic pics shot shots slot space spaces showing shows show image-of photograph photographs section "
    "gallery hero home page main one two three four five six seven eight nine ten 1 2 3 4 5 6 7 8 9 10 "
    "close up closeup high quality professional website web site natural light lighting soft warm "
    "background foreground wide angle view looking looks look style styled featuring features "
    "add make put use using please just need want free unsplash stock fill filled either sketch sketched "
    "draw drawn paint generate create created get give show some any all every each also then really "
    "very more most".split()
)
_WORD = re.compile(r"[a-z][a-z'-]{2,}")


def keywords(text: str, limit: int = 6) -> list[str]:
    """The content words of `text` in order, without filler, each once."""
    out: list[str] = []
    for word in _WORD.findall((text or "").lower().replace("_", " ")):
        word = word.strip("'-")
        if word and word not in _STOP and word not in out:
            out.append(word)
        if len(out) >= limit:
            break
    return out


def _industry_words(business: dict | None, prompt: str) -> list[str]:
    business = business or {}
    for field_name in ("industry", "tagline", "summary", "description"):
        words = keywords(str(business.get(field_name) or ""), 3)
        if words:
            return words
    return keywords(prompt, 3)


def stock_queries(
    slot: Slot,
    *,
    model_query: str | None = None,
    heading: str = "",
    business: dict | None = None,
    prompt: str = "",
) -> list[str]:
    """Search words for one picture space, most specific first, broader after, at most four:

    1. what the assistant asked for (if it wrote `stock=`), 2. the space's own description,
    3. its description with the section's heading, 4. the business's field with the main subject word,
    5. the business's field alone. A query that finds nothing is retried with the next one, so a slot is
    never given up on after one unlucky phrase."""
    alt = keywords(slot.alt, 5)
    name = [w for w in keywords(slot.slot.replace("-", " "), 4) if w not in alt]
    head = keywords(heading, 3)
    field_words = _industry_words(business, prompt)
    ladder: list[str] = []
    if model_query:
        ladder.append(" ".join(model_query.split())[:100])
    ladder.append(" ".join((alt or name)[:5]))
    ladder.append(" ".join(dict.fromkeys([*(alt or name)[:2], *head, *name[:1]]).keys()))
    ladder.append(" ".join(dict.fromkeys([*(alt or name)[:1], *field_words[:2]]).keys()))
    ladder.append(" ".join(field_words))
    seen: set[str] = set()
    out: list[str] = []
    for query in ladder:
        query = " ".join(query.split())
        if query and query.lower() not in seen:
            seen.add(query.lower())
            out.append(query)
    return out[:4]


# -- what an edit changed (from the site, not from the model) --------------------------------------------


@dataclass
class EditDiff:
    """What differs between two bundles, in counts."""

    sections_changed: int = 0
    sections_added: int = 0
    sections_removed: int = 0
    pages_added: int = 0
    pages_removed: int = 0
    header_changed: bool = False
    footer_changed: bool = False
    css_changed: bool = False
    js_changed: bool = False
    meta_changed: bool = False
    slots_filled: list[str] = field(default_factory=list)  # empty before, filled after
    slots_replaced: list[str] = field(default_factory=list)  # filled before, another picture after

    @property
    def kinds(self) -> int:
        return sum(
            bool(x)
            for x in (
                self.sections_changed,
                self.sections_added,
                self.sections_removed,
                self.pages_added,
                self.pages_removed,
                self.header_changed or self.footer_changed,
                self.css_changed,
                self.js_changed,
                self.slots_filled or self.slots_replaced,
            )
        )

    @property
    def anything(self) -> bool:
        return bool(self.kinds or self.meta_changed)

    def sentence(self) -> str:
        """ "Changed: 2 sections rewritten, 1 section added, the stylesheet." (empty when nothing changed)."""

        def n(count: int, word: str, verb: str) -> str:
            return f"{count} {word}{'s' * (count != 1)} {verb}"

        parts: list[str] = []
        if self.sections_changed:
            parts.append(n(self.sections_changed, "section", "rewritten"))
        if self.sections_added:
            parts.append(n(self.sections_added, "section", "added"))
        if self.sections_removed:
            parts.append(n(self.sections_removed, "section", "removed"))
        if self.pages_added:
            parts.append(n(self.pages_added, "page", "added"))
        if self.pages_removed:
            parts.append(n(self.pages_removed, "page", "removed"))
        if self.header_changed:
            parts.append("the header")
        if self.footer_changed:
            parts.append("the footer")
        if self.css_changed:
            parts.append("the styles")
        if self.js_changed:
            parts.append("the script")
        if self.meta_changed:
            parts.append("the site title or description")
        return f"Changed: {', '.join(parts)}." if parts else ""


def diff_summary(before: Bundle, after: Bundle) -> EditDiff:
    out = EditDiff()
    old_secs = {s.id: s.html for p in before.pages for s in p.sections}
    new_secs = {s.id: s.html for p in after.pages for s in p.sections}
    for sid, html in new_secs.items():
        if sid not in old_secs:
            out.sections_added += 1
        elif old_secs[sid] != html:
            out.sections_changed += 1
    out.sections_removed = sum(1 for sid in old_secs if sid not in new_secs)
    old_pages = {p.path for p in before.pages}
    new_pages = {p.path for p in after.pages}
    out.pages_added = len(new_pages - old_pages)
    out.pages_removed = len(old_pages - new_pages)
    out.header_changed = before.layout.header != after.layout.header
    out.footer_changed = before.layout.footer != after.layout.footer
    out.css_changed = before.css != after.css
    out.js_changed = before.js != after.js
    out.meta_changed = before.meta != after.meta
    old_slots = {s.slot: s for s in before.assets}
    for slot in after.assets:
        was = old_slots.get(slot.slot)
        now_filled = slot.source.kind != "none"
        was_filled = was is not None and was.source.kind != "none"
        if now_filled and not was_filled:
            out.slots_filled.append(slot.slot)
        elif now_filled and was_filled and was is not None and was.source != slot.source:
            out.slots_replaced.append(slot.slot)
    return out


# -- the model's own reply, cleaned ---------------------------------------------------------------------

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_NUMBER_WORD = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|all|every)"
_PICTURE_NOUN = r"(?:photos?|pictures?|images?|pics?|photographs?|illustrations?|spaces?|slots?)"
_PICTURE_CLAIM = re.compile(
    rf"\b(?:added|add(?:ing)?|filled?|filling|painted|paint(?:ing)?|made|created?|placed?|put|generated?|"
    rf"inserted?|swapped|set|dropped|found|got|will\s+(?:be\s+)?(?:add|fill|paint|make|create)\w*|"
    rf"couldn'?t|could\s+not|cannot|can'?t|left|skipped|missing|empty|unable)\b[^.!?\n]{{0,80}}\b{_PICTURE_NOUN}\b"
    rf"|\b{_PICTURE_NOUN}\b[^.!?\n]{{0,60}}\b(?:added|filled|painted|made|created|placed|generated|"
    rf"inserted|swapped|set|missing|empty|ready|in\s+place)\b",
    re.I,
)
_PICTURE_COUNT = re.compile(rf"\b{_NUMBER_WORD}\b\s+(?:\w+\s+){{0,2}}{_PICTURE_NOUN}\b", re.I)
_SECTION_COUNT = re.compile(
    r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:\w+\s+){0,2}"
    r"(sections?|pages?)\b",
    re.I,
)
_LECTURE = re.compile(
    r"\b(?:replace|swap|change|substitute)\b[^.!?\n]{0,100}\b(?:before\s+(?:you\s+)?(?:publish\w*|going\s+(?:live|public)|launch\w*)"
    r"|when\s+you\s+publish)\b"
    r"|\bstand[-\s]?ins?\b[^.!?\n]{0,80}\b(?:publish\w*|live|public)\b"
    r"|\bbefore\s+(?:you\s+)?publish\w*\b[^.!?\n]{0,60}\b(?:pictures?|photos?|images?)\b",
    re.I,
)
_WORD_NUMBERS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}


def _as_int(token: str) -> int | None:
    token = token.lower()
    return int(token) if token.isdigit() else _WORD_NUMBERS.get(token)


def clean_reply(reply: str, *, pictures_ran: bool, diff: EditDiff | None = None) -> str:
    """The model's reply without what it cannot know when it writes it or must not repeat.

    The model writes its reply before the pictures are made and before the changes are counted, so any
    sentence of it that claims a picture outcome or a number of pictures is dropped when the picture step ran
    (Luran appends the verified line instead), a section or page count is dropped unless it matches the diff,
    and the "replace these with your own before you publish" lecture is always dropped (the publish gate
    says that itself when it matters)."""
    kept: list[str] = []
    for sentence in (s.strip() for s in _SENTENCE_SPLIT.split(reply or "")):
        if not sentence:
            continue
        if _LECTURE.search(sentence):
            continue
        if pictures_ran and (_PICTURE_CLAIM.search(sentence) or _PICTURE_COUNT.search(sentence)):
            continue
        if diff is not None and _wrong_section_count(sentence, diff):
            continue
        kept.append(sentence)
    return " ".join(kept)


def _wrong_section_count(sentence: str, diff: EditDiff) -> bool:
    for match in _SECTION_COUNT.finditer(sentence):
        said = _as_int(match.group(1))
        noun = match.group(2).lower()
        if said is None:
            continue
        real = (
            diff.sections_changed + diff.sections_added + diff.sections_removed
            if noun.startswith("section")
            else diff.pages_added + diff.pages_removed
        )
        if said != real:
            return True
    return False


# -- picture spaces --------------------------------------------------------------------------------------

# Slot names and descriptions that mean a person or a brand mark. Luran does not invent a face or a logo
# for them on its own; a person space is filled (as a marked sample) only when the owner asks for it (see
# `Intent.people_ok`); a brand mark is never painted.
PERSON_WORDS = (
    "team",
    "staff",
    "founder",
    "owner",
    "avatar",
    "headshot",
    "portrait",
    "testimonial",
    "customer",
    "client",
    "author",
    "speaker",
)
MARK_WORDS = ("logo", "icon", "favicon", "badge")
_SLOT_MARK = re.compile(r"""data-slot\s*=\s*["']([a-z][a-z0-9-]{1,40})["']""")
_HEADING = re.compile(r"<h[1-3]\b[^>]*>(.*?)</h[1-3]>", re.I | re.S)
_TAGS = re.compile(r"<[^>]+>")


def _words_of(slot: Slot) -> set[str]:
    text = f"{slot.slot} {slot.alt}".lower().replace("-", " ")
    words = {w.strip(".,;:!?()\"'") for w in text.split()}
    return words | {
        w[:-1] for w in words if w.endswith("s")
    }  # team-members -> member, owners -> owner


def is_person(slot: Slot) -> bool:
    return any(w in _words_of(slot) for w in PERSON_WORDS)


def is_mark(slot: Slot) -> bool:
    return any(w in _words_of(slot) for w in MARK_WORDS)


def is_person_or_mark(slot: Slot) -> bool:
    return is_person(slot) or is_mark(slot)


def slot_locations(bundle: Bundle) -> dict[str, int]:
    """Slot name -> index of the first page section that uses it (the home page first), for ordering.
    Slots used only in the header or footer, or not at all in a section, are left out."""
    pages = sorted(bundle.pages, key=lambda p: (p.path != "/", 0))
    where: dict[str, int] = {}
    index = 0
    for page in pages:
        for section in page.sections:
            for name in _SLOT_MARK.findall(section.html):
                where.setdefault(name, index)
            index += 1
    return where


def slot_headings(bundle: Bundle) -> dict[str, str]:
    """Slot name -> the first heading of the section it sits in (a hint for a stock search)."""
    out: dict[str, str] = {}
    for page in bundle.pages:
        for section in page.sections:
            names = _SLOT_MARK.findall(section.html)
            if not names:
                continue
            found = _HEADING.search(section.html)
            heading = " ".join(_TAGS.sub(" ", found.group(1)).split())[:80] if found else ""
            for name in names:
                out.setdefault(name, heading)
    return out


def spaces_listing(bundle: Bundle) -> str:
    """The picture spaces of the site for the model: id, state, and whether Luran treats it as a people
    space. The model reads "all image spaces" off this list, not off its memory of the markup."""
    where = slot_locations(bundle)
    rows: list[str] = []
    for slot in sorted(bundle.assets, key=lambda s: where.get(s.slot, 10_000)):
        if slot.slot not in where:
            continue
        state = "empty" if isinstance(slot.source, SlotNone) else "filled"
        tag = ", people space" if is_person_or_mark(slot) else ""
        alt = slot.alt.replace('"', "'")[:70]
        rows.append(f'- {slot.slot} ({state}{tag}): "{alt}"')
    if not rows:
        return ""
    empty = sum(1 for r in rows if "(empty" in r)
    return f"Picture spaces on this site ({empty} empty of {len(rows)}):\n" + "\n".join(rows[:30])
