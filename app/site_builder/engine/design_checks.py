"""The design bar of a freshly built site, as plain checks on the bundle.

These are not safety checks (`repair.check_bundle` is that): a site that fails them is valid and
publishable, only thinner or less polished than a site from a good agency. The build looks at them once
after the first answer and asks the model for one improvement pass; whatever is still short afterwards
is kept, and the QA gate (`qa.py`, `QA_SECTIONS_FEW`, `QA_MOBILE_NAV_MISSING`) tells the owner.
"""

from __future__ import annotations

from app.site_builder.bundle.model import Bundle
from app.site_builder.engine.motion_checks import motion_shortfalls
from app.site_builder.engine.playbooks import MIN_HOME_SECTIONS

NAV_TAG = "<luran-nav"
# The fewest inline `<svg>` drawings on the home page (the hero art plus icons, dividers or patterns).
# The model draws its own artwork, so a finished page never shows an empty picture box.
MIN_HOME_SVGS = 3


def home_section_count(bundle: Bundle) -> int:
    for page in bundle.pages:
        if page.path == "/":
            return len(page.sections)
    return 0


def has_nav_part(bundle: Bundle) -> bool:
    header = bundle.layout.header
    return header is not None and NAV_TAG in header.html.lower()


def home_svg_count(bundle: Bundle) -> int:
    for page in bundle.pages:
        if page.path == "/":
            return sum(section.html.lower().count("<svg") for section in page.sections)
    return 0


def design_shortfalls(bundle: Bundle) -> list[str]:
    """What keeps this bundle below the bar, as instructions the model can act on (empty when it
    meets it)."""
    out: list[str] = []
    count = home_section_count(bundle)
    if count < MIN_HOME_SECTIONS:
        last = next(p for p in bundle.pages if p.path == "/").sections[-1].id if count else "none"
        out.append(
            f"The home page has {count} sections; it needs at least {MIN_HOME_SECTIONS} "
            f"(add {MIN_HOME_SECTIONS - count} or more with `@@add_after page=/ after={last} id=...`, "
            "following the home page arc in the site type's playbook that you were given: the steps, "
            "the feature or gallery section, the FAQ, the closing call to action. Real structure in "
            "each, claims nothing you were not told, and new `@@css_append` rules for them)."
        )
    if not has_nav_part(bundle):
        out.append(
            "The header does not use `<luran-nav>`. Replace it (`@@header id=site-header`) so the site "
            "name is a link to `/` and all navigation links sit inside one `<luran-nav>`, and append "
            "the `--lp-nav-bg` / `--lp-nav-fg` rules on `luran-nav` with `@@css_append`."
        )
    if home_section_count(bundle) and home_svg_count(bundle) < MIN_HOME_SVGS:
        out.append(
            f"The home page has {home_svg_count(bundle)} inline <svg> drawings; it needs at least "
            f"{MIN_HOME_SVGS}. Draw them yourself, as the Artwork section of the guide and the playbook "
            "describe: a hero illustration, an icon in each feature card, and a divider or pattern. "
            "Put them in the existing sections with `@@replace` (keep the section's text) and add the "
            "CSS for them with `@@css_append`."
        )
    out.extend(motion_shortfalls(bundle.css))
    return out
