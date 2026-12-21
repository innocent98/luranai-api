"""The Google Fonts a site may use: the renderer's own allow-list (luran-sites `src/bundle/fonts.ts`).

A bundle has no font field and its css may not `@import`: the renderer reads the family names the css
uses and links the ones on this list. A family that is not here simply falls back to the generic family
written after it, so the design direction only ever offers these. Re-copy the names when luran-sites
changes its list.
"""

from __future__ import annotations

FONT_ALLOW_LIST: tuple[str, ...] = (
    "Anton",
    "Archivo",
    "Bebas Neue",
    "Bodoni Moda",
    "Cabin",
    "Caveat",
    "Cormorant Garamond",
    "DM Sans",
    "DM Serif Display",
    "Dancing Script",
    "Figtree",
    "Fraunces",
    "Fredoka",
    "IBM Plex Sans",
    "Instrument Sans",
    "Instrument Serif",
    "Inter",
    "Inter Tight",
    "JetBrains Mono",
    "Jost",
    "Karla",
    "Lato",
    "Libre Baskerville",
    "Libre Franklin",
    "Lora",
    "Manrope",
    "Merriweather",
    "Montserrat",
    "Mulish",
    "Nunito",
    "Open Sans",
    "Oswald",
    "Outfit",
    "Pacifico",
    "Playfair Display",
    "Plus Jakarta Sans",
    "Poppins",
    "Quicksand",
    "Raleway",
    "Roboto",
    "Roboto Slab",
    "Rubik",
    "Source Sans 3",
    "Source Serif 4",
    "Space Grotesk",
    "Space Mono",
    "Syne",
    "Work Sans",
)

_BY_LOWER = {name.lower(): name for name in FONT_ALLOW_LIST}
FALLBACK_FONTS = ("Inter", "Lora")  # heading, body when a direction names nothing usable


def canonical_font(name: str) -> str | None:
    """The allow-list spelling of `name`, or None when the renderer would not load it."""
    return _BY_LOWER.get((name or "").strip().lower())
