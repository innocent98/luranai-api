"""The safety scan every bundle write goes through (plan S1 T2).

`scan_bundle(bundle)` returns every `Finding`; an empty list means the bundle may be stored. A
finding names the rule, where it is (a page path, `layout`, `css`, `js` or `bundle`), the section id
when there is one, and a message the model can act on in its one repair turn. Nothing here talks to
the network or the database, and nothing here raises on hostile input.

The scan is the early, explainable gate. The renderer's CSP is the enforcement that holds even if a
rule here has a gap (see SOP `docs/sop/site-bundles.md`, "what the scan does not prove").
"""

from __future__ import annotations

from dataclasses import dataclass

from app.site_builder.bundle.css_rules import scan_css
from app.site_builder.bundle.html_rules import MAX_NESTING, scan_html
from app.site_builder.bundle.js_rules import scan_js, scan_miner
from app.site_builder.bundle.model import (
    MAX_BUNDLE_BYTES,
    MAX_CSS_BYTES,
    MAX_JS_BYTES,
    MAX_SECTION_HTML_BYTES,
    Bundle,
    Section,
    bundle_size,
)

RULES = (
    "password-input",
    "card-input",
    "secret-field-name",
    "inline-script",
    "external-script",
    "event-handler-attr",
    "external-iframe",
    "form-action-external",
    "meta-refresh",
    "javascript-url",
    "data-url",
    "svg-use-external",
    "unknown-luran-element",
    "css-import",
    "css-url-external",
    "js-forbidden",
    "crypto-miner",
    "size-limit",
    "nesting-depth",
    # additions to the plan's list (documented in the SOP)
    "forbidden-element",
    "external-resource",
    "unsafe-url-scheme",
    "css-legacy-script",
)
MAX_FINDINGS = 200
# Anything this far over the cap is refused on size alone and not parsed (a 5 MB section must not
# cost 5 MB of parsing to be told no).
_SKIP_PARSING_ABOVE = 2 * MAX_SECTION_HTML_BYTES


@dataclass(frozen=True)
class Finding:
    rule: str
    page: str  # a page path, "layout", "css", "js" or "bundle"
    section_id: str | None
    message: str


def scan_bundle(bundle: Bundle) -> list[Finding]:
    found: list[Finding] = []

    def add(rule: str, page: str, section_id: str | None, message: str) -> None:
        item = Finding(rule, page, section_id, message)
        if item not in found and len(found) < MAX_FINDINGS:
            found.append(item)

    def section(page: str, sec: Section) -> None:
        size = len(sec.html.encode("utf-8"))
        if size > MAX_SECTION_HTML_BYTES:
            add(
                "size-limit",
                page,
                sec.id,
                f"section html is {size} bytes; the limit is {MAX_SECTION_HTML_BYTES}",
            )
            if size > _SKIP_PARSING_ABOVE:
                return
        for rule, message in [*scan_html(sec.html), *scan_miner(sec.html)]:
            add(rule, page, sec.id, message)

    if bundle.layout.header is not None:
        section("layout", bundle.layout.header)
    if bundle.layout.footer is not None:
        section("layout", bundle.layout.footer)
    for pg in bundle.pages:
        for sec in pg.sections:
            section(pg.path, sec)

    css_size = len(bundle.css.encode("utf-8"))
    if css_size > MAX_CSS_BYTES:
        add(
            "size-limit",
            "css",
            None,
            f"stylesheet is {css_size} bytes; the limit is {MAX_CSS_BYTES}",
        )
    if css_size <= 2 * MAX_CSS_BYTES:
        for rule, message in [*scan_css(bundle.css), *scan_miner(bundle.css)]:
            add(rule, "css", None, message)

    js_size = len(bundle.js.encode("utf-8"))
    if js_size > MAX_JS_BYTES:
        add("size-limit", "js", None, f"script is {js_size} bytes; the limit is {MAX_JS_BYTES}")
    if js_size <= 2 * MAX_JS_BYTES:
        for rule, message in scan_js(bundle.js):
            add(rule, "js", None, message)

    total = bundle_size(bundle)
    if total > MAX_BUNDLE_BYTES:
        add(
            "size-limit",
            "bundle",
            None,
            f"bundle is {total} bytes; the limit is {MAX_BUNDLE_BYTES}",
        )
    return found


__all__ = ["MAX_NESTING", "RULES", "Finding", "scan_bundle"]
