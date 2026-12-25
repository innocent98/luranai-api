"""Motion that is safe to ship: static checks on a bundle's stylesheet.

The design guide gives the model a motion vocabulary (scroll reveals, hero entrance, drifting gradient
backgrounds, marquee, SVG line drawing, count-ups). Motion is only an enhancement, so three things must
hold whatever the model wrote, and each is judged from the CSS alone (deterministic, no browser):

1. Reduced motion: a stylesheet that animates must have a `prefers-reduced-motion: reduce` block.
2. No content hidden by motion when the script fails: a rule that starts something at `opacity: 0` or
   `visibility: hidden` must sit behind the `js` class the page script adds to `<html>`, or behind a state
   (hover, open, a menu or dialog). Otherwise a visitor whose script did not run sees an empty page.
3. Compositor-only: animations and transitions change `transform`, `opacity`, `filter`, `clip-path` and the
   SVG stroke, never a property that moves the layout (`width`, `top`, `margin`, ...): those cause layout
   shift and janky frames on a phone.

Like `design_checks`, these are quality instructions for the single improvement call, not safety checks.
The QA worker repeats (1) and (2) in a real browser (`QA_MOTION_IGNORES_REDUCED`, `QA_MOTION_HIDES_CONTENT`).
"""

from __future__ import annotations

import re

_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_HIDDEN = re.compile(r"(?<![\w-])(?:opacity\s*:\s*0(?![\d.])|visibility\s*:\s*hidden)")
_ANIMATES = re.compile(r"@keyframes|(?<![\w-])(?:animation|transition)\s*:")
# A selector containing one of these is allowed to start hidden: it is gated behind the page script's
# `js` class, or it is a state (hover, open, target), a decorative pseudo-element, or a hidden-by-design UI.
_GATED = re.compile(
    r"\.(?:js|has-js|js-[\w-]+)(?![\w-])"
    r"|:hover|:focus|:active|:checked|:target|:not\(|\[open\]|\[hidden\]|\[aria-"
    r"|::|:before|:after|luran-nav|dialog"
    r"|\.(?:is-[\w-]+|open|opened|active|sr-only|visually-hidden|skip[\w-]*)(?![\w-])"
    r"|tooltip|modal|dropdown|drawer|overlay|lightbox|popup|popover",
    re.I,
)
# Layout properties: animating them shifts the page.
_LAYOUT = re.compile(
    r"^(?:width|height|min-width|min-height|max-width|max-height|top|left|right|bottom|inset[\w-]*"
    r"|margin[\w-]*|padding[\w-]*|font-size|line-height|letter-spacing|border-width|flex[\w-]*"
    r"|grid-template[\w-]*|gap|row-gap|column-gap)$"
)


def _matching(text: str, start: int) -> int:
    """Index of the `}` that closes the `{` at `start` (end of text when unbalanced)."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def rules(css: str) -> list[tuple[tuple[str, ...], str, str]]:
    """(enclosing at-rules, selector or at-rule prelude, body) for every style rule, flattened. A rule
    inside `@media` or `@supports` carries those preludes; the declarations of an `@keyframes` block come
    out as one rule per keyframe step inside the `@keyframes` context."""
    out: list[tuple[tuple[str, ...], str, str]] = []

    def walk(text: str, ctx: tuple[str, ...]) -> None:
        pos = 0
        while True:
            brace = text.find("{", pos)
            if brace < 0:
                return
            prelude = text[pos:brace].strip()
            prelude = prelude.rsplit(";", 1)[-1].strip()
            end = _matching(text, brace)
            body = text[brace + 1 : end]
            if prelude.startswith("@"):
                walk(body, (*ctx, prelude))
            else:
                out.append((ctx, prelude, body))
            pos = end + 1

    walk(_COMMENT.sub("", css or ""), ())
    return out


def _in_keyframes(ctx: tuple[str, ...]) -> bool:
    return any(c.lower().startswith("@keyframes") or "-keyframes" in c.lower() for c in ctx)


def _declarations(body: str) -> list[tuple[str, str]]:
    pairs = []
    for part in body.split(";"):
        name, sep, value = part.partition(":")
        if sep and name.strip():
            pairs.append((name.strip().lower(), value.strip()))
    return pairs


def has_reduced_motion_block(css: str) -> bool:
    return any(
        "prefers-reduced-motion" in c.lower() and "reduce" in c.lower()
        for ctx, _, _ in rules(css)
        for c in ctx
    )


def animates(css: str) -> bool:
    return bool(_ANIMATES.search(_COMMENT.sub("", css or "")))


def unguarded_hidden(css: str) -> list[str]:
    """Selectors that start hidden (`opacity: 0`, `visibility: hidden`) with nothing gating them."""
    found: list[str] = []
    for ctx, selector, body in rules(css):
        if _in_keyframes(ctx) or any("prefers-reduced-motion" in c.lower() for c in ctx):
            continue
        if not _HIDDEN.search(body):
            continue
        for part in selector.split(","):
            part = part.strip()
            if part and not _GATED.search(part) and part not in found:
                found.append(part)
    return found


def layout_animations(css: str) -> list[str]:
    """Layout properties animated in `@keyframes` or listed in `transition`, as "name (where)"."""
    found: list[str] = []
    for ctx, selector, body in rules(css):
        keyframes = _in_keyframes(ctx)
        for name, value in _declarations(body):
            hit: list[str] = []
            if keyframes and _LAYOUT.match(name):
                hit.append(name)
            elif name in ("transition", "transition-property"):
                for item in value.split(","):
                    token = item.strip().split(" ")[0].lower()
                    if _LAYOUT.match(token):
                        hit.append(token)
            for prop in hit:
                where = next(
                    (c.split(None, 1)[-1] for c in ctx if c.lower().startswith("@keyframes")), None
                )
                label = f"{prop} ({where or selector.strip()[:40]})"
                if label not in found:
                    found.append(label)
    return found


def motion_shortfalls(css: str) -> list[str]:
    """What keeps this stylesheet's motion below the bar, as instructions the model can act on."""
    out: list[str] = []
    if animates(css) and not has_reduced_motion_block(css):
        out.append(
            "The stylesheet animates but has no `@media (prefers-reduced-motion: reduce)` block. Append "
            "one with `@media (prefers-reduced-motion: reduce){*,*::before,*::after{animation:none!important;"
            "transition:none!important}html{scroll-behavior:auto}}` plus the rules that put every "
            "revealed or drawn thing in its final, visible state (`opacity:1;transform:none`, "
            "`stroke-dashoffset:0`, no duplicated marquee items)."
        )
    hidden = unguarded_hidden(css)
    if hidden:
        listed = ", ".join(f"`{s}`" for s in hidden[:3])
        out.append(
            f"These rules start content hidden (`opacity:0` or `visibility:hidden`) with nothing gating "
            f"them: {listed}. If the script fails, that content never shows. Put the hidden start state "
            "behind the `js` class the script adds to `<html>` as its first line (`.js .rv{opacity:0}`), "
            "or use a CSS entrance animation with `both` fill, and make sure `document.documentElement"
            ".classList.add('js')` is the first statement of the script."
        )
    heavy = layout_animations(css)
    if heavy:
        listed = ", ".join(heavy[:3])
        out.append(
            f"These animate a layout property, which shifts the page and janks on phones: {listed}. "
            "Animate only `transform`, `opacity`, `filter`, `clip-path` or an SVG `stroke-dashoffset`."
        )
    return out
