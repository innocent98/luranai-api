"""THROWAWAY SPIKE — free-form site generation, four models compared. Not production code.

What this is
    A one-off harness for the "chat-first, prompt-to-website" pivot of Site Builder. Instead of the
    fixed 16-block spec, the model writes the site itself as HTML sections + CSS + light JS, using
    Luran-supplied custom elements (<luran-form>, <luran-products>, <luran-checkout>,
    <luran-whatsapp>, <luran-chat>) for anything functional. This script generates four prompts
    with each model, runs ONE edit round on the fashion-store site, builds every result into a
    static folder (luran-* elements stubbed as dashed boxes), screenshots it at 1280 and 390 px with
    Playwright, and writes results.json, ledger, index.html (side-by-side viewer) and REPORT.md.

    The free-form contract and the patch contract below live ONLY in this file. Nothing in `app/`
    imports it, and `app/site_builder/generator.py` and the SiteSpec contract are untouched.
    Delete the file (and `scripts/spikes/` if empty) once the product decision is made.

Models (provider is picked from the name: `claude-*` -> anthropic, anything else -> openai)
    gpt-6-luna, claude-haiku-5-5, claude-sonnet-5-5, claude-opus-5-5

Money rules (hard-coded)
    * every paid call is appended to <out>/ledger.jsonl and <out>/LEDGER.md (cumulative USD);
    * a call that would take the total past USD 5.50 is not made;
    * a call that costs more than 2x its estimate stops the run (exit code 3);
    * one attempt plus at most one repair per call, never a loop;
    * keys come from the app's `settings` object only; nothing here prints or writes a key.

Usage (needs the repo's venv; PYTHONPATH = repo root; run from a folder whose `.env` has the keys)
    python scripts/spikes/site_model_compare.py run --out DIR --models gpt-6-luna,claude-haiku-5-5 \\
        --prompts a,b,c,d [--edit] [--fake]
    python scripts/spikes/site_model_compare.py viewer --out DIR     # rebuild index.html + REPORT.md
    python scripts/spikes/site_model_compare.py shots --out DIR      # re-screenshot every built site
    --fake uses a canned tiny site (no network, no key, no cost) to debug the harness.

Screenshots use playwright-core + a Chromium from the sibling repo (../luran-sites); override with
PLAYWRIGHT_NODE_MODULES=/path/to/node_modules.
"""

from __future__ import annotations

import argparse
import html as htmllib
import json
import os
import re
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from app.site_builder import llm
from app.site_builder.cost import Usage, cost_usd

HARD_CAP_USD = 6.00
STOP_AT_USD = 5.50
MAX_GEN_TOKENS = 32000
MAX_EDIT_TOKENS = 8000
CALL_TIMEOUT_S = 900.0
EFFORT = "low"  # only the OpenAI reasoning model reads it; the Anthropic client ignores it

MODELS = ["gpt-6-luna", "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
# Per-call cost estimates (USD) for the 2x guard: (full site, edit). From the lead's brief.
ESTIMATES = {
    "gpt-6-luna": (0.03, 0.01),
    "claude-haiku-5-5": (0.02, 0.005),
    "claude-sonnet-5-5": (0.35, 0.05),
    "claude-opus-5-5": (0.65, 0.10),
}

EDIT_REQUEST = "make it feel more premium and add a section comparing our three delivery options"

# --------------------------------------------------------------------------------------------
# Prompts
# --------------------------------------------------------------------------------------------

CATALOGUE_A = [
    {
        "id": "prd_adire_wrap",
        "name": "Adire Wrap Dress",
        "price_ngn": 45000,
        "collection": "Indigo Heritage",
        "description": "Hand-dyed adire cotton wrap dress, midi length.",
        "sizes": ["S", "M", "L", "XL"],
        "image_slot": "product-adire-wrap",
    },
    {
        "id": "prd_agbada_set",
        "name": "Ankara Slim-Fit Agbada Set",
        "price_ngn": 120000,
        "collection": "Ceremony",
        "description": "Three-piece agbada set in premium Ankara, tailored to order.",
        "sizes": ["M", "L", "XL", "XXL"],
        "image_slot": "product-agbada-set",
    },
    {
        "id": "prd_lace_gown",
        "name": "Aso-Oke Trim Lace Gown",
        "price_ngn": 85000,
        "collection": "Ceremony",
        "description": "Floor-length lace gown with aso-oke trim at the neckline.",
        "sizes": ["S", "M", "L"],
        "image_slot": "product-lace-gown",
    },
]

PROMPTS: dict[str, dict[str, Any]] = {
    "a": {
        "label": "Lagos fashion store",
        "text": (
            "I run a fashion business in Lagos, I need a store site that showcases my collections, "
            "lets people order on WhatsApp or the chat, and pay by card"
        ),
        "catalogue": CATALOGUE_A,
        "expects": ["luran-products", "luran-checkout", "luran-whatsapp", "luran-chat"],
    },
    "b": {
        "label": "Developer portfolio",
        "text": (
            "I am a software developer, build my portfolio with projects, a short about, and a way "
            "to contact me"
        ),
        "catalogue": None,
        "expects": ["luran-form"],
    },
    "c": {
        "label": "Abuja law firm",
        "text": (
            "I run a small law firm in Abuja. Show our practice areas, attorney profiles, and a "
            "consultation request form"
        ),
        "catalogue": None,
        "expects": ["luran-form"],
    },
    "d": {
        "label": "Port Harcourt restaurant",
        "text": (
            "I own a restaurant in Port Harcourt. I need a site with our menu, opening hours, "
            "location, and a table reservation request"
        ),
        "catalogue": None,
        "expects": ["luran-form"],
    },
}

ELEMENTS = {
    "luran-form": ["name", "fields"],
    "luran-products": ["source"],
    "luran-checkout": [],
    "luran-whatsapp": ["message"],
    "luran-chat": [],
}

SYSTEM_BASE = """You are a senior web designer and front-end developer. You build complete, polished, \
responsive marketing websites for small businesses in Nigeria, written by hand as plain HTML, CSS and \
a little vanilla JavaScript. You answer ONLY by calling the provided tool; never reply with prose.

# How the site is structured
- A site is one or more pages (use a single page, `index.html`, unless the business clearly needs \
more). A page is an ordered list of SECTIONS. Each section has a stable kebab-case `id` (for example \
`header`, `hero`, `collections`, `faq`, `contact`, `footer`) and its `html`.
- A section's `html` is ONE root element (`<header>`, `<section>`, `<footer>`, ...) and that root \
element must carry `id="<the section id>"`. Include the site header/navigation and the footer as \
their own sections. Navigation links should point at section ids (`href="#collections"`).
- `css` is one stylesheet shared by all pages: design tokens as CSS custom properties, mobile-first, \
responsive down to 360px wide, generous spacing, a real type scale, accessible contrast, visible \
focus states. You may start it with ONE Google Fonts `@import url(https://fonts.googleapis.com/...)`.
- `js` is a small vanilla script (mobile menu toggle, smooth scroll, small progressive touches). It \
runs after the DOM is ready. No network calls, no `eval`, no `document.write`, no frameworks.

# Luran custom elements (real functions: use them, NEVER re-implement them)
Luran supplies these elements at runtime. They already look and behave correctly; you only place \
them and may style the space around them. Never write your own `<form>`, cart, checkout, payment \
fields, chat widget or WhatsApp link.
- `<luran-form name="enquiry" fields="name,phone,message"></luran-form>`: a contact/enquiry/booking \
form that Luran delivers to the owner. `name` is a short id of the form, `fields` a comma list drawn \
from name, phone, email, message, date, time, guests, service. Use it for every "contact me", \
"request a consultation" or "reserve a table" need.
- `<luran-products source="catalogue"></luran-products>`: a product grid rendered from the owner's \
catalogue. Do not hand-write product cards when the business sells catalogue products.
- `<luran-checkout></luran-checkout>`: card payment and checkout for the cart. Place it where \
a customer would pay.
- `<luran-whatsapp message="Hello, I would like to order..."></luran-whatsapp>`: a button that opens \
WhatsApp with that pre-filled message. Write a message that fits the page.
- `<luran-chat></luran-chat>`: the chat assistant widget (place once, e.g. near the footer).
Always write both opening and closing tags (`<luran-chat></luran-chat>`), never a self-closing tag. \
Use an element only when the business needs that function.

# Hard rules
- No external scripts, no external stylesheets, no iframes, no embeds. The ONLY external resource \
allowed is Google Fonts. No `<script>` tags inside section html (JavaScript goes in `js`).
- No password inputs and no card/payment inputs of any kind (payment is `<luran-checkout>`).
- Images are placeholders only: `<img data-slot="hero" alt="a precise description of the picture">`. \
No `src` attribute and no invented URLs. Each `data-slot` is a unique kebab-case name; give the \
image a size through CSS (aspect-ratio / object-fit). CSS may not use `url(...)` for images either.
- Use inline `<svg>` for icons and simple decoration if you want them.
- Do not invent phone numbers, email addresses, street addresses, social handles or registration \
numbers. Where a fact the owner has not given is needed, write a clear bracketed placeholder such \
as [Street address]. Menu items, project names, attorney names and testimonials may be plausible \
sample content that the owner will replace; keep it realistic, never lorem ipsum.
- Write real, specific, well-edited copy for this business and its customers. Semantic landmarks, \
a single `<h1>`, good alt text, labels, `lang`-appropriate text.
"""

GEN_CONTRACT = """
# Output (the tool input)
{ "pages": [ { "path": "index.html", "title": "<page title>", "sections": [ { "id": "<kebab-id>", \
"html": "<one root element carrying that id>" } ] } ], "css": "<stylesheet>", "js": "<script>" }
Return the whole site.
"""

EDIT_CONTRACT = """
# You are EDITING an existing site
You receive the current site (sections, css, js) and a change request. Return ONLY a patch, never \
the whole site:
{ "replace": [ { "id": "<existing section id>", "html": "<new html, same id on the root>" } ],
  "add_after": [ { "after_id": "<existing or just-added section id>", "id": "<new kebab-id>", \
"html": "<one root element carrying the new id>" } ],
  "css_append": "<css to append after the existing stylesheet, or an empty string>" }
Rules: keep every unchanged section out of the patch; keep section ids stable; change a section only \
when the request needs it; new sections must fit the existing design tokens and class names; \
`css_append` may override earlier rules (it is appended last). Use empty arrays / an empty string when \
there is nothing to put in a field. All the hard rules above still apply to everything you write.
"""

KEBAB = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


GEN_SCHEMA = _obj(
    {
        "pages": {
            "type": "array",
            "items": _obj(
                {
                    "path": {"type": "string"},
                    "title": {"type": "string"},
                    "sections": {
                        "type": "array",
                        "items": _obj({"id": {"type": "string"}, "html": {"type": "string"}}),
                    },
                }
            ),
        },
        "css": {"type": "string"},
        "js": {"type": "string"},
    }
)
PATCH_SCHEMA = _obj(
    {
        "replace": {
            "type": "array",
            "items": _obj({"id": {"type": "string"}, "html": {"type": "string"}}),
        },
        "add_after": {
            "type": "array",
            "items": _obj(
                {
                    "after_id": {"type": "string"},
                    "id": {"type": "string"},
                    "html": {"type": "string"},
                }
            ),
        },
        "css_append": {"type": "string"},
    }
)


def response_format(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}


def gen_messages(prompt_key: str) -> list[dict[str, str]]:
    p = PROMPTS[prompt_key]
    user = f"The business owner says:\n\n{p['text']}\n"
    if p["catalogue"]:
        user += (
            '\nThe owner\'s catalogue (what `<luran-products source="catalogue">` renders; three '
            "sample items showing the data shape, the real catalogue is larger):\n"
            + json.dumps(p["catalogue"], indent=2, ensure_ascii=False)
            + "\n"
        )
    return [
        {"role": "system", "content": SYSTEM_BASE + GEN_CONTRACT},
        {"role": "user", "content": user},
    ]


def edit_messages(prompt_key: str, site: dict[str, Any]) -> list[dict[str, str]]:
    p = PROMPTS[prompt_key]
    user = (
        f"Original brief: {p['text']}\n\nCurrent site:\n"
        + json.dumps(site, separators=(",", ":"), ensure_ascii=False)
        + f"\n\nChange request: {EDIT_REQUEST}\n"
    )
    return [
        {"role": "system", "content": SYSTEM_BASE + EDIT_CONTRACT},
        {"role": "user", "content": user},
    ]


# --------------------------------------------------------------------------------------------
# Contract validation
# --------------------------------------------------------------------------------------------

_VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "wbr",
}
_FONT_HOSTS = ("https://fonts.googleapis.com", "https://fonts.gstatic.com")


class _Balance(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in _VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag.startswith("luran-"):
            self.errors.append(f"self-closed <{tag}/> (custom elements need a closing tag)")
        elif tag not in _VOID and tag not in {
            "path",
            "circle",
            "rect",
            "line",
            "polyline",
            "polygon",
            "ellipse",
            "use",
            "stop",
        }:
            self.stack.append(tag)  # <div/> is not self-closing in HTML

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        if tag in self.stack:
            while self.stack and self.stack[-1] != tag:
                self.errors.append(f"<{self.stack.pop()}> never closed")
            self.stack.pop()
        else:
            self.errors.append(f"stray </{tag}>")


def check_html(section_id: str, html: str, where: str) -> list[str]:
    errs: list[str] = []
    if not isinstance(html, str) or not html.strip():
        return [f"{where}: empty html"]
    root = re.match(r"\s*<([a-zA-Z][\w-]*)\b([^>]*)>", html)
    if not root or not re.search(rf"""\bid\s*=\s*["']{re.escape(section_id)}["']""", root.group(2)):
        errs.append(f'{where}: root element must carry id="{section_id}"')
    bal = _Balance()
    try:
        bal.feed(html)
        bal.close()
    except Exception as exc:  # noqa: BLE001 - spike
        errs.append(f"{where}: unparseable html ({exc})")
    errs += [f"{where}: {e}" for e in bal.errors[:3]]
    if bal.stack:
        errs.append(f"{where}: <{bal.stack[-1]}> never closed")
    low = html.lower()
    if "<script" in low:
        errs.append(f"{where}: <script> in section html (use the js field)")
    for bad in ("<iframe", "<object", "<embed", "<form", "<style"):
        if bad in low:
            errs.append(f"{where}: forbidden {bad}> (forms must be <luran-form>)")
    if re.search(r"""type\s*=\s*["']?password""", low):
        errs.append(f"{where}: password input")
    if re.search(
        r"""(autocomplete|name|id|placeholder)\s*=\s*["'][^"']*(cc-|card|cvv|cvc|expir)""", low
    ):
        errs.append(f"{where}: card/payment input")
    for m in re.finditer(r"<link\b[^>]*>", html, re.I):
        href = re.search(r"""href\s*=\s*["']([^"']+)""", m.group(0))
        if not (href and href.group(1).startswith(_FONT_HOSTS)):
            errs.append(f"{where}: external <link> other than Google Fonts")
    for m in re.finditer(r"<img\b[^>]*>", html, re.I):
        tag = m.group(0)
        if "data-slot" not in tag.lower():
            errs.append(f"{where}: <img> without data-slot")
        if re.search(r"""\ssrc\s*=""", tag, re.I):
            errs.append(f"{where}: <img> has a src (placeholder only)")
    if re.search(r"""\b(src|srcset)\s*=\s*["']\s*(https?:)?//""", html, re.I):
        errs.append(f"{where}: external src")
    for m in re.finditer(r"<(luran-[a-z-]+)([^>]*)>", html):
        tag, attrs = m.group(1), m.group(2)
        if tag not in ELEMENTS:
            errs.append(f"{where}: unknown element <{tag}>")
            continue
        for a in ELEMENTS[tag]:
            if not re.search(rf"\b{a}\s*=", attrs):
                errs.append(f"{where}: <{tag}> is missing the {a} attribute")
    return errs


def check_css(css: Any, where: str = "css") -> list[str]:
    if not isinstance(css, str):
        return [f"{where}: not a string"]
    errs = []
    for m in re.finditer(r"@import\s+(?:url\()?\s*['\"]?([^'\")\s;]+)", css):
        if not m.group(1).startswith(_FONT_HOSTS):
            errs.append(f"{where}: @import of a non-Google-Fonts url")
    for m in re.finditer(r"url\(\s*['\"]?([^'\")]+)", css):
        u = m.group(1)
        if re.match(r"(https?:)?//", u) and not u.startswith(_FONT_HOSTS):
            errs.append(f"{where}: external url() {u[:60]}")
    return errs[:5]


def check_js(js: Any) -> list[str]:
    if not isinstance(js, str):
        return ["js: not a string"]
    errs = []
    for pat in (
        r"\bfetch\s*\(",
        r"XMLHttpRequest",
        r"\beval\s*\(",
        r"document\.write",
        r"WebSocket",
        r"\bimport\s*\(",
    ):
        if re.search(pat, js):
            errs.append(f"js: forbidden {pat}")
    if re.search(r"""createElement\(\s*["']script""", js):
        errs.append("js: injects a script element")
    return errs


def validate_site(obj: Any) -> list[str]:
    if not isinstance(obj, dict):
        return ["output is not a JSON object"]
    errs: list[str] = []
    for k, t in (("pages", list), ("css", str), ("js", str)):
        if not isinstance(obj.get(k), t):
            errs.append(f"`{k}` must be a {t.__name__}, got {type(obj.get(k)).__name__}")
    if errs:
        return errs
    if not obj["pages"]:
        return ["no pages"]
    seen_ids: set[str] = set()
    for pi, page in enumerate(obj["pages"]):
        if not isinstance(page, dict):
            errs.append(f"pages[{pi}] is not an object")
            continue
        path = page.get("path")
        if not isinstance(path, str) or not re.fullmatch(r"[a-z0-9][a-z0-9/_-]*\.html", path):
            errs.append(f"pages[{pi}].path invalid: {path!r}")
        if not isinstance(page.get("title"), str) or not page["title"].strip():
            errs.append(f"pages[{pi}].title missing")
        secs = page.get("sections")
        if not isinstance(secs, list) or not secs:
            errs.append(f"pages[{pi}] has no sections")
            continue
        for si, sec in enumerate(secs):
            sid = sec.get("id") if isinstance(sec, dict) else None
            if not isinstance(sid, str) or not KEBAB.match(sid):
                errs.append(f"pages[{pi}].sections[{si}].id not kebab-case: {sid!r}")
                continue
            if sid in seen_ids:
                errs.append(f"duplicate section id {sid!r}")
            seen_ids.add(sid)
            errs += check_html(sid, sec.get("html"), f"section {sid}")
    errs += check_css(obj["css"])
    errs += check_js(obj["js"])
    return errs


def validate_patch(patch: Any, site: dict[str, Any]) -> list[str]:
    if not isinstance(patch, dict):
        return ["patch is not a JSON object"]
    errs: list[str] = []
    for k, t in (("replace", list), ("add_after", list), ("css_append", str)):
        if not isinstance(patch.get(k), t):
            errs.append(f"`{k}` must be a {t.__name__}, got {type(patch.get(k)).__name__}")
    if errs:
        return errs
    ids = {s["id"] for p in site["pages"] for s in p["sections"]}
    for i, r in enumerate(patch["replace"]):
        rid = r.get("id") if isinstance(r, dict) else None
        if rid not in ids:
            errs.append(f"replace[{i}]: no such section {rid!r}")
        else:
            errs += check_html(rid, r.get("html"), f"replace {rid}")
    new_ids: set[str] = set()
    for i, a in enumerate(patch["add_after"]):
        if not isinstance(a, dict):
            errs.append(f"add_after[{i}] is not an object")
            continue
        aid, after = a.get("id"), a.get("after_id")
        if not isinstance(aid, str) or not KEBAB.match(aid):
            errs.append(f"add_after[{i}].id not kebab-case: {aid!r}")
            continue
        if aid in ids or aid in new_ids:
            errs.append(f"add_after[{i}]: id {aid!r} already exists")
        if after not in ids and after not in new_ids:
            errs.append(f"add_after[{i}]: after_id {after!r} does not exist")
        new_ids.add(aid)
        errs += check_html(aid, a.get("html"), f"add {aid}")
    errs += check_css(patch["css_append"], "css_append")
    if not patch["replace"] and not patch["add_after"] and not patch["css_append"].strip():
        errs.append("the patch changes nothing")
    return errs


def apply_patch(site: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Best-effort: applies what is applicable (an invalid patch still gets built for the screenshots)."""
    out = json.loads(json.dumps(site))
    repl = {
        r["id"]: r["html"] for r in patch.get("replace", []) if isinstance(r, dict) and "id" in r
    }
    for page in out["pages"]:
        for sec in page["sections"]:
            if sec["id"] in repl:
                sec["html"] = repl[sec["id"]]
    for a in patch.get("add_after", []):
        if not isinstance(a, dict) or not all(k in a for k in ("after_id", "id", "html")):
            continue
        for page in out["pages"]:
            idx = next(
                (i for i, s in enumerate(page["sections"]) if s["id"] == a["after_id"]), None
            )
            if idx is not None:
                page["sections"].insert(idx + 1, {"id": a["id"], "html": a["html"]})
                break
    css_add = patch.get("css_append")
    if isinstance(css_add, str) and css_add.strip():
        out["css"] = out["css"].rstrip() + "\n\n/* --- edit round --- */\n" + css_add
    return out


# --------------------------------------------------------------------------------------------
# Site assembly
# --------------------------------------------------------------------------------------------

STUB_JS = r"""
(function () {
  var LABELS = {
    'luran-form': function (e) { return 'form "' + (e.getAttribute('name') || '') + '" · fields: ' + (e.getAttribute('fields') || ''); },
    'luran-products': function (e) { return 'product grid · source: ' + (e.getAttribute('source') || ''); },
    'luran-checkout': function () { return 'card checkout'; },
    'luran-whatsapp': function (e) { return 'WhatsApp button · "' + (e.getAttribute('message') || '').slice(0, 70) + '"'; },
    'luran-chat': function () { return 'chat widget'; }
  };
  var HEIGHT = { 'luran-form': 200, 'luran-products': 240, 'luran-checkout': 120, 'luran-whatsapp': 56, 'luran-chat': 64 };
  Object.keys(LABELS).forEach(function (tag) {
    customElements.define(tag, class extends HTMLElement {
      connectedCallback() {
        this.style.cssText = 'display:block;box-sizing:border-box;border:2px dashed #e0457b;background:rgba(224,69,123,.07);' +
          'color:#a3174f;font:600 13px/1.4 ui-monospace,Menlo,monospace;padding:14px;margin:12px 0;min-height:' + HEIGHT[tag] + 'px;' +
          'text-align:left;border-radius:6px;';
        this.textContent = '‹' + tag + '› ' + LABELS[tag](this);
      }
    });
  });
  function slotImages() {
    document.querySelectorAll('img[data-slot]').forEach(function (img) {
      if (img.getAttribute('src')) return;
      var label = (img.getAttribute('data-slot') || 'image').replace(/</g, '');
      var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="800"><rect width="100%" height="100%" fill="#d7d9de"/>' +
        '<text x="50%" y="50%" font-family="monospace" font-size="34" fill="#6b6f78" text-anchor="middle">[image slot: ' + label + ']</text></svg>';
      img.src = 'data:image/svg+xml;utf8,' + encodeURIComponent(svg);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', slotImages); else slotImages();
})();
"""


def build_site(site: dict[str, Any], dest: Path) -> list[str]:
    """Write the static folder; returns the page file names."""
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "styles.css").write_text(site.get("css") or "", encoding="utf-8")
    (dest / "site.js").write_text(site.get("js") or "", encoding="utf-8")
    (dest / "luran-stub.js").write_text(STUB_JS, encoding="utf-8")
    names = []
    for page in site["pages"]:
        body = "\n".join(s.get("html", "") for s in page["sections"])
        title = htmllib.escape(str(page.get("title") or "Site"))
        doc = (
            '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{title}</title>\n"
            '<link rel="stylesheet" href="styles.css">\n</head>\n<body>\n'
            f'{body}\n<script src="luran-stub.js"></script>\n<script src="site.js"></script>\n'
            "</body>\n</html>\n"
        )
        name = str(page.get("path") or "index.html")
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        (dest / name).write_text(doc, encoding="utf-8")
        names.append(name)
    return names


SHOT_JS = r"""
const { chromium } = require('playwright-core');
const fs = require('fs');
(async () => {
  const jobs = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  const exe = process.env.CHROMIUM_EXE;
  const browser = await chromium.launch(exe ? { executablePath: exe } : {});
  for (const j of jobs) {
    for (const [name, width, height] of [['desktop-1280', 1280, 800], ['mobile-390', 390, 844]]) {
      const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1 });
      const page = await ctx.newPage();
      try {
        await page.goto('file://' + j.page, { waitUntil: 'load', timeout: 20000 });
      } catch (e) { console.error('goto', j.page, String(e).slice(0, 120)); }
      await page.waitForTimeout(900);
      try { await page.screenshot({ path: j.out + '/' + name + '.png', fullPage: true }); }
      catch (e) { console.error('shot', j.out, name, String(e).slice(0, 120)); }
      await ctx.close();
    }
  }
  await browser.close();
})().catch((e) => { console.error(String(e).slice(0, 400)); process.exit(1); });
"""


def take_shots(jobs: list[dict[str, str]], out: Path) -> bool:
    """jobs: [{page: abs index.html, out: abs shots dir}]. Uses playwright-core from luran-sites."""
    if not jobs:
        return True
    node_modules = os.environ.get("PLAYWRIGHT_NODE_MODULES") or str(
        Path(__file__).resolve().parents[3] / "luran-sites" / "node_modules"
    )
    if not Path(node_modules).exists():
        node_modules = "/Users/adebayovictor/Documents/dev/luran/luran-sites/node_modules"
    for j in jobs:
        Path(j["out"]).mkdir(parents=True, exist_ok=True)
    (out / "_shots.cjs").write_text(SHOT_JS, encoding="utf-8")
    (out / "_shots.json").write_text(json.dumps(jobs), encoding="utf-8")
    env = {**os.environ, "NODE_PATH": node_modules}
    cache = Path.home() / "Library" / "Caches" / "ms-playwright"
    exes = sorted(
        cache.glob(
            "chromium_headless_shell-*/chrome-headless-shell-mac-arm64/chrome-headless-shell"
        )
    )
    if (
        exes and "CHROMIUM_EXE" not in env
    ):  # the installed revision may differ from playwright-core's
        env["CHROMIUM_EXE"] = str(exes[-1])
    res = subprocess.run(
        ["node", str(out / "_shots.cjs"), str(out / "_shots.json")],
        env=env,
        capture_output=True,
        text=True,
        timeout=60 * max(2, len(jobs)),
    )
    if res.returncode != 0 or res.stderr.strip():
        print("screenshots:", (res.stderr or res.stdout)[:500])
    return res.returncode == 0


# --------------------------------------------------------------------------------------------
# Paid calls, ledger, guards
# --------------------------------------------------------------------------------------------


class StopRun(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


class Ledger:
    def __init__(self, out: Path):
        self.path = out / "ledger.jsonl"
        self.md = out / "LEDGER.md"
        self.rows: list[dict[str, Any]] = []
        if self.path.exists():
            self.rows = [json.loads(x) for x in self.path.read_text().splitlines() if x.strip()]

    @property
    def total(self) -> float:
        return round(sum(r["usd"] for r in self.rows), 6)

    def add(self, row: dict[str, Any]) -> None:
        row["cumulative_usd"] = round(self.total + row["usd"], 6)
        self.rows.append(row)
        with self.path.open("a") as f:
            f.write(json.dumps(row) + "\n")
        lines = [
            "# Paid-call ledger (cumulative USD)",
            "",
            f"Cap USD {HARD_CAP_USD:.2f}; stop at USD {STOP_AT_USD:.2f}. Running total: **USD {self.total:.4f}**",
            "",
            "| # | time (UTC) | model | cell | kind | in tok | out tok | USD | cumulative USD | note |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for i, r in enumerate(self.rows, 1):
            lines.append(
                f"| {i} | {r['at']} | {r['model']} | {r['cell']} | {r['kind']} | {r['input_tokens']} | "
                f"{r['output_tokens']} | {r['usd']:.4f} | {r['cumulative_usd']:.4f} | {r.get('note', '')} |"
            )
        self.md.write_text("\n".join(lines) + "\n")


def _client_for(model: str):
    provider = "anthropic" if model.startswith("claude-") else "openai"
    return llm.get_client(provider, timeout=CALL_TIMEOUT_S)


class Caller:
    def __init__(self, out: Path, fake: bool):
        self.out = out
        self.fake = fake
        self.ledger = Ledger(out)
        self.clients: dict[str, Any] = {}

    def call(
        self,
        *,
        model: str,
        cell: str,
        kind: str,  # gen | edit | repair-gen | repair-edit
        messages: list[dict[str, str]],
        schema_name: str,
        schema: dict[str, Any],
        fake_payload: Any = None,
    ) -> dict[str, Any]:
        is_edit = "edit" in kind
        est = ESTIMATES[model][1 if is_edit else 0]
        if not self.fake and self.ledger.total + est > STOP_AT_USD:
            raise StopRun(
                4,
                f"stop: total {self.ledger.total:.2f} + est {est:.2f} would pass {STOP_AT_USD:.2f}",
            )
        max_tokens = MAX_EDIT_TOKENS if is_edit else MAX_GEN_TOKENS
        rec: dict[str, Any] = {
            "kind": kind, "seconds": 0.0, "input_tokens": 0, "output_tokens": 0,
            "reasoning_tokens": 0, "usd": 0.0, "content": "", "finish_reason": None, "error": None,
        }  # fmt: skip
        if self.fake:
            time.sleep(0.2)
            rec.update(content=json.dumps(fake_payload), seconds=0.2, finish_reason="stop")
            return rec
        try:
            client = self.clients.setdefault(model, _client_for(model))
            resp = client.complete(
                model=model,
                messages=messages,
                response_format=response_format(schema_name, schema),
                reasoning_effort=EFFORT,
                max_tokens=max_tokens,
            )
            usage = resp.usage
            usd = cost_usd(model, usage) or 0.0
            rec.update(
                seconds=round(resp.seconds, 1), input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens, reasoning_tokens=usage.reasoning_tokens,
                usd=usd, content=resp.content, finish_reason=resp.finish_reason,
            )  # fmt: skip
            note = ""
        except llm.ProviderUnavailable as exc:
            raise StopRun(5, f"provider unavailable for {model}: {str(exc)[:120]}") from exc
        except llm.ModelCallError as exc:
            rec["error"] = f"{exc.status}: {str(exc)[:300]}"
            note = f"error {exc.status}"
            if exc.timed_out:
                # Possibly billed in full: book the worst case so the ledger never under-reports.
                worst = Usage(
                    input_tokens=sum(len(m["content"]) for m in messages) // 3,
                    output_tokens=max_tokens,
                )
                rec["usd"] = cost_usd(model, worst) or 0.0
                rec["input_tokens"], rec["output_tokens"] = worst.input_tokens, worst.output_tokens
                note = "timeout, worst case booked"
        self.ledger.add(
            {
                "at": time.strftime("%H:%M:%S", time.gmtime()), "model": model, "cell": cell,
                "kind": kind, "input_tokens": rec["input_tokens"], "output_tokens": rec["output_tokens"],
                "usd": rec["usd"], "note": note,
            }
        )  # fmt: skip
        print(
            f"  paid call {cell} {kind}: ${rec['usd']:.4f} ({rec['seconds']}s) total ${self.ledger.total:.4f}",
            flush=True,
        )
        if rec["usd"] > 2 * est:
            raise StopRun(
                3,
                f"{cell} {kind} cost ${rec['usd']:.4f} > 2x estimate ${est:.2f}; stopping to report",
            ) from None
        return rec


# --------------------------------------------------------------------------------------------
# One cell (model x prompt): generate (+repair), build, optional edit round
# --------------------------------------------------------------------------------------------

FAKE_SITE = {
    "pages": [
        {
            "path": "index.html",
            "title": "Fake site",
            "sections": [
                {
                    "id": "header",
                    "html": '<header id="header"><h1>Fake</h1><a href="#contact">Contact</a></header>',
                },
                {
                    "id": "hero",
                    "html": '<section id="hero"><img data-slot="hero" alt="a hero"><luran-whatsapp message="Hi"></luran-whatsapp></section>',
                },
                {
                    "id": "contact",
                    "html": '<section id="contact"><luran-form name="enquiry" fields="name,phone,message"></luran-form></section>',
                },
            ],
        }
    ],
    "css": "body{font-family:sans-serif;margin:0}header,section{padding:24px}",
    "js": "",
}
FAKE_PATCH = {
    "replace": [
        {
            "id": "hero",
            "html": '<section id="hero"><h2>Premium</h2><luran-chat></luran-chat></section>',
        }
    ],
    "add_after": [
        {
            "after_id": "hero",
            "id": "delivery",
            "html": '<section id="delivery"><h2>Delivery</h2></section>',
        }
    ],
    "css_append": "#hero{background:#eee}",
}


def run_with_repair(
    caller: Caller,
    *,
    model: str,
    cell: str,
    kind: str,
    messages,
    name,
    schema,
    validate,
    fake_payload,
) -> dict[str, Any]:
    """One attempt plus at most one repair. Returns {payload, valid, repairs, errors_first, calls}."""
    calls = []
    first = caller.call(model=model, cell=cell, kind=kind, messages=messages, schema_name=name,
                        schema=schema, fake_payload=fake_payload)  # fmt: skip
    calls.append(first)

    def parse(rec) -> tuple[Any, list[str]]:
        if rec["error"]:
            return None, [f"provider error: {rec['error']}"]
        try:
            obj = json.loads(rec["content"])
        except ValueError as exc:
            return None, [f"not valid JSON ({exc}); finish_reason={rec['finish_reason']}"]
        return obj, validate(obj)

    obj, errs = parse(first)
    result = {
        "payload": obj,
        "valid": not errs,
        "repairs": 0,
        "errors_first": errs[:8],
        "errors_final": [],
    }
    if errs and not first["error"] and first["content"].strip():
        repair_msgs = messages + [
            {"role": "assistant", "content": first["content"][:60000]},
            {
                "role": "user",
                "content": "That output broke the contract:\n- "
                + "\n- ".join(errs[:12])
                + "\nCall the tool again with the full corrected output.",
            },
        ]
        second = caller.call(model=model, cell=cell, kind="repair-" + kind, messages=repair_msgs,
                             schema_name=name, schema=schema, fake_payload=fake_payload)  # fmt: skip
        calls.append(second)
        result["repairs"] = 1
        obj2, errs2 = parse(second)
        if obj2 is not None:
            result["payload"], result["valid"] = obj2, not errs2
        result["errors_final"] = errs2[:8]
    elif errs:
        result["errors_final"] = errs[:8]
    result["calls"] = calls
    return result


def site_stats(site: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(site, dict) or not isinstance(site.get("pages"), list):
        return {}
    text = ""
    n_sections = 0
    for p in site["pages"]:
        if isinstance(p, dict) and isinstance(p.get("sections"), list):
            for s in p["sections"]:
                if isinstance(s, dict):
                    n_sections += 1
                    text += str(s.get("html", ""))
    used = sorted(set(re.findall(r"<(luran-[a-z-]+)", text)))
    return {
        "pages": len(site["pages"]), "sections": n_sections, "html_bytes": len(text),
        "css_bytes": len(site.get("css") or ""), "js_bytes": len(site.get("js") or ""),
        "elements_used": used, "images": len(re.findall(r"<img\b", text)),
    }  # fmt: skip


def totals(calls: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "seconds": round(sum(c["seconds"] for c in calls), 1),
        "input_tokens": sum(c["input_tokens"] for c in calls),
        "output_tokens": sum(c["output_tokens"] for c in calls),
        "reasoning_tokens": sum(c["reasoning_tokens"] for c in calls),
        "usd": round(sum(c["usd"] for c in calls), 5),
        "finish_reasons": [c["finish_reason"] for c in calls],
    }


def folder_name(model: str, prompt_key: str) -> str:
    return f"{model}__{prompt_key}"


def run_cell(
    caller: Caller, results: dict[str, Any], model: str, pk: str, do_edit: bool, force: bool
) -> None:
    out = caller.out
    d = out / folder_name(model, pk)
    d.mkdir(parents=True, exist_ok=True)
    key = f"{model}|{pk}"
    cell = results.setdefault(key, {"model": model, "prompt": pk, "folder": folder_name(model, pk)})
    jobs: list[dict[str, str]] = []

    if force or "gen" not in cell:
        print(f"[{key}] generating", flush=True)
        r = run_with_repair(
            caller, model=model, cell=key, kind="gen", messages=gen_messages(pk),
            name="free_form_site", schema=GEN_SCHEMA, validate=validate_site, fake_payload=FAKE_SITE,
        )  # fmt: skip
        (d / "raw").mkdir(exist_ok=True)
        for i, c in enumerate(r["calls"]):
            (d / "raw" / f"gen-{i}.json").write_text(
                c["content"] or json.dumps({"error": c["error"]})
            )
        site = (
            r["payload"]
            if isinstance(r["payload"], dict) and isinstance(r["payload"].get("pages"), list)
            else None
        )
        built = False
        if site:
            try:
                build_site(site, d / "site")
                built = True
            except Exception as exc:  # noqa: BLE001 - spike: a malformed site still gets recorded
                r["errors_final"] = r["errors_final"] + [f"could not build: {exc}"]
        cell["gen"] = {
            **totals(r["calls"]), "valid": r["valid"], "valid_first_try": r["repairs"] == 0 and r["valid"],
            "repairs": r["repairs"], "errors_first": r["errors_first"], "errors_final": r["errors_final"],
            "built": built, "stats": site_stats(site),
            "expected_elements": PROMPTS[pk]["expects"],
            "missing_expected": [e for e in PROMPTS[pk]["expects"] if e not in site_stats(site).get("elements_used", [])],
        }  # fmt: skip
        if built:
            (d / "site.json").write_text(json.dumps(site, indent=1, ensure_ascii=False))
            jobs.append(
                {"page": str((d / "site" / "index.html").resolve()), "out": str(d / "shots")}
            )
        save_results(out, results)
    if jobs:
        take_shots(jobs, out)
        jobs = []

    if do_edit and pk == "a" and (force or "edit" not in cell) and (d / "site.json").exists():
        site = json.loads((d / "site.json").read_text())
        key_e = f"{key}|edit"
        print(f"[{key_e}] editing", flush=True)
        r = run_with_repair(
            caller, model=model, cell=key_e, kind="edit", messages=edit_messages(pk, site),
            name="site_patch", schema=PATCH_SCHEMA, validate=lambda p: validate_patch(p, site),
            fake_payload=FAKE_PATCH,
        )  # fmt: skip
        (d / "edit" / "raw").mkdir(parents=True, exist_ok=True)
        for i, c in enumerate(r["calls"]):
            (d / "edit" / "raw" / f"edit-{i}.json").write_text(
                c["content"] or json.dumps({"error": c["error"]})
            )
        patch = r["payload"] if isinstance(r["payload"], dict) else None
        built = False
        if patch:
            new_site = apply_patch(site, patch)
            build_site(new_site, d / "edit" / "site")
            (d / "edit" / "site.json").write_text(
                json.dumps(new_site, indent=1, ensure_ascii=False)
            )
            built = True
            jobs.append(
                {
                    "page": str((d / "edit" / "site" / "index.html").resolve()),
                    "out": str(d / "edit" / "shots"),
                }
            )
        before = site_stats(site)
        cell["edit"] = {
            **totals(r["calls"]), "valid": r["valid"], "valid_first_try": r["repairs"] == 0 and r["valid"],
            "repairs": r["repairs"], "errors_first": r["errors_first"], "errors_final": r["errors_final"],
            "built": built,
            "patch": {
                "replaced": [x.get("id") for x in (patch or {}).get("replace", []) if isinstance(x, dict)],
                "added": [x.get("id") for x in (patch or {}).get("add_after", []) if isinstance(x, dict)],
                "css_append_bytes": len((patch or {}).get("css_append") or ""),
            },
            "sections_before": before.get("sections"),
        }  # fmt: skip
        save_results(out, results)
        take_shots(jobs, out)


def save_results(out: Path, results: dict[str, Any]) -> None:
    (out / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False))


def load_results(out: Path) -> dict[str, Any]:
    p = out / "results.json"
    return json.loads(p.read_text()) if p.exists() else {}


# --------------------------------------------------------------------------------------------
# Viewer + report
# --------------------------------------------------------------------------------------------


def _shot_cell(folder: str, sub: str, label: str) -> str:
    base = f"{folder}{sub}"
    return (
        f'<a href="{base}/shots/desktop-1280.png" target="_blank"><img class="d" loading="lazy" src="{base}/shots/desktop-1280.png" alt="{label} desktop"></a>'
        f'<a href="{base}/shots/mobile-390.png" target="_blank"><img class="m" loading="lazy" src="{base}/shots/mobile-390.png" alt="{label} mobile"></a>'
        f'<div class="links"><a href="{base}/site/index.html">open site</a> · <a href="{base}/shots/desktop-1280.png">1280 png</a> · <a href="{base}/shots/mobile-390.png">390 png</a></div>'
    )


def _meta(g: dict[str, Any]) -> str:
    flag = "ok" if g["valid"] else "INVALID"
    first = "first try" if g["valid_first_try"] else f"{g['repairs']} repair"
    cls = "good" if g["valid"] else "bad"
    return (
        f'<div class="meta"><b>${g["usd"]:.3f}</b> · {g["seconds"]}s · {g["input_tokens"]}→{g["output_tokens"]} tok'
        f' · <span class="{cls}">{flag}</span> ({first})</div>'
    )


def build_viewer(out: Path, results: dict[str, Any]) -> None:
    models = [m for m in MODELS if any(k.startswith(m + "|") for k in results)]
    rows = []
    for pk, p in PROMPTS.items():
        cells = []
        for m in models:
            c = results.get(f"{m}|{pk}")
            if not c or "gen" not in c:
                cells.append('<td class="empty">not run</td>')
                continue
            g = c["gen"]
            body = _meta(g)
            if g["errors_final"]:
                body += (
                    '<div class="err">'
                    + htmllib.escape("; ".join(g["errors_final"][:3]))[:300]
                    + "</div>"
                )
            elif g["errors_first"]:
                body += (
                    '<div class="warn">first pass: '
                    + htmllib.escape("; ".join(g["errors_first"][:2]))[:240]
                    + "</div>"
                )
            if g.get("missing_expected"):
                body += f'<div class="warn">expected but absent: {", ".join(g["missing_expected"])}</div>'
            if g["built"]:
                body += _shot_cell(c["folder"], "", m)
            e = c.get("edit")
            if e:
                body += f'<div class="edit"><h4>Edit round: “{htmllib.escape(EDIT_REQUEST)}”</h4>{_meta(e)}'
                pt = e["patch"]
                body += f'<div class="meta">replaced {len(pt["replaced"])} · added {pt["added"]} · css +{pt["css_append_bytes"]}B</div>'
                if e["errors_final"]:
                    body += (
                        '<div class="err">'
                        + htmllib.escape("; ".join(e["errors_final"][:3]))[:300]
                        + "</div>"
                    )
                if e["built"]:
                    body += _shot_cell(c["folder"], "/edit", m + " edit")
                body += "</div>"
            cells.append(f"<td>{body}</td>")
        rows.append(
            f'<tr><th><b>({pk})</b> {p["label"]}<br><span>{htmllib.escape(p["text"])}</span></th>{"".join(cells)}</tr>'
        )
    head = "".join(f"<th>{m}</th>" for m in models)
    spent = sum(r["usd"] for r in Ledger(out).rows)
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>Site model comparison (spike)</title><style>
body{{font:14px/1.45 system-ui,sans-serif;margin:16px;background:#f4f5f7;color:#16181d}}
h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#555;margin-bottom:14px}}
table{{border-collapse:separate;border-spacing:10px;table-layout:fixed;width:100%}}
th,td{{background:#fff;border-radius:8px;padding:10px;vertical-align:top;box-shadow:0 1px 3px #0001}}
thead th{{text-align:center;font-size:15px}} tbody th{{width:200px;text-align:left}} tbody th span{{font-weight:400;color:#555;font-size:12px}}
td img.d{{width:100%;height:230px;object-fit:cover;object-position:top;border:1px solid #ddd;border-radius:4px;display:block}}
td img.m{{width:90px;height:230px;object-fit:cover;object-position:top;border:1px solid #ddd;border-radius:4px;margin-top:6px}}
.meta{{font-size:12px;margin-bottom:6px}} .good{{color:#0a7a3d;font-weight:600}} .bad{{color:#c0261d;font-weight:700}}
.err{{background:#fde8e6;color:#8a1a12;padding:4px 6px;border-radius:4px;font-size:11px;margin-bottom:6px}}
.warn{{background:#fff4d6;color:#6b4e00;padding:4px 6px;border-radius:4px;font-size:11px;margin-bottom:6px}}
.edit{{margin-top:12px;border-top:2px solid #e0457b;padding-top:8px}} .edit h4{{margin:0 0 6px;font-size:12px}}
.links{{font-size:11px;margin-top:3px}} .empty{{color:#999;text-align:center}}
</style></head><body>
<h1>Free-form site generation: four models, four prompts (THROWAWAY SPIKE)</h1>
<div class="sub">Total paid spend <b>${spent:.2f}</b> of $6.00 cap. luran-* elements are dashed placeholders; images are slot placeholders.
Click a screenshot for the full-page PNG. Rows = prompts, columns = models; the pink-ruled block under row (a) is the edit round. See REPORT.md.</div>
<table><thead><tr><th></th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></body></html>"""
    (out / "index.html").write_text(doc, encoding="utf-8")


def build_report(out: Path, results: dict[str, Any]) -> None:
    ledger = Ledger(out)
    lines = ["# Free-form site generation: model comparison (throwaway spike)", ""]
    lines += [f"Total paid spend: **USD {ledger.total:.4f}** of the USD 6.00 cap (ledger: `LEDGER.md`). "
              "Viewer: `index.html`. Raw numbers: `results.json`.", ""]  # fmt: skip
    lines += ["## Per-model summary", "",
              "| model | sites ok / run | avg USD per site | avg USD per edit | avg s per site | avg s per edit | repairs (site/edit) | final failures (site/edit) |",
              "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for m in MODELS:
        gens = [c["gen"] for k, c in results.items() if k.startswith(m + "|") and "gen" in c]
        edits = [c["edit"] for k, c in results.items() if k.startswith(m + "|") and "edit" in c]
        if not gens:
            continue
        avg = lambda xs, f: (sum(x[f] for x in xs) / len(xs)) if xs else float("nan")  # noqa: E731
        lines.append(
            f"| {m} | {sum(1 for g in gens if g['valid'])}/{len(gens)} | ${avg(gens, 'usd'):.3f} | "
            + (f"${avg(edits, 'usd'):.3f}" if edits else "n/a") + f" | {avg(gens, 'seconds'):.0f} | "
            + (f"{avg(edits, 'seconds'):.0f}" if edits else "n/a")
            + f" | {sum(g['repairs'] for g in gens)}/{sum(e['repairs'] for e in edits)} | "
            f"{sum(1 for g in gens if not g['valid'])}/{sum(1 for e in edits if not e['valid'])} |"
        )  # fmt: skip
    lines += ["", "## Every call", "",
              "| model | prompt | kind | USD | seconds | in tok | out tok | reasoning tok | valid | first try | repairs | sections | css KB | js KB | luran elements used | expected but absent |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for m in MODELS:
        for pk in PROMPTS:
            c = results.get(f"{m}|{pk}")
            if not c:
                continue
            for kind in ("gen", "edit"):
                g = c.get(kind)
                if not g:
                    continue
                st = g.get("stats") or {}
                lines.append(
                    f"| {m} | {pk} | {'site' if kind == 'gen' else 'edit'} | {g['usd']:.4f} | {g['seconds']} | "
                    f"{g['input_tokens']} | {g['output_tokens']} | {g['reasoning_tokens']} | "
                    f"{'yes' if g['valid'] else 'NO'} | {'yes' if g['valid_first_try'] else 'no'} | {g['repairs']} | "
                    + (f"{st.get('sections', '')} | {st.get('css_bytes', 0) / 1024:.1f} | {st.get('js_bytes', 0) / 1024:.1f} | "
                       f"{', '.join(e.replace('luran-', '') for e in st.get('elements_used', []))} | {', '.join(g.get('missing_expected', []))} |"
                       if kind == "gen" else
                       f"+{len(g['patch']['added'])}/~{len(g['patch']['replaced'])} | css +{g['patch']['css_append_bytes'] / 1024:.1f} | | | |")
                )  # fmt: skip
    fails = [
        (k, kk, c[kk])
        for k, c in results.items()
        for kk in ("gen", "edit")
        if kk in c and c[kk]["errors_first"]
    ]
    if fails:
        lines += ["", "## Contract problems seen (first pass; final state in the table above)", ""]
        for k, kk, g in fails:
            lines.append(
                f"- `{k}` {kk}: "
                + "; ".join(g["errors_first"][:4])
                + (f" → after repair: {'ok' if g['valid'] else 'STILL INVALID'}")
            )
    verdict = out / "verdict.md"
    if verdict.exists():
        lines += ["", verdict.read_text().rstrip(), ""]
    (out / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def rebuild_shots(out: Path, results: dict[str, Any]) -> None:
    jobs = []
    for c in results.values():
        d = out / c["folder"]
        if (d / "site" / "index.html").exists():
            jobs.append(
                {"page": str((d / "site" / "index.html").resolve()), "out": str(d / "shots")}
            )
        if (d / "edit" / "site" / "index.html").exists():
            jobs.append(
                {
                    "page": str((d / "edit" / "site" / "index.html").resolve()),
                    "out": str(d / "edit" / "shots"),
                }
            )
    take_shots(jobs, out)


# --------------------------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["run", "viewer", "shots"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--models", default=",".join(MODELS))
    ap.add_argument("--prompts", default="a,b,c,d")
    ap.add_argument("--edit", action="store_true", help="run the edit round (prompt a only)")
    ap.add_argument("--fake", action="store_true", help="canned responses, no network, no cost")
    ap.add_argument(
        "--force", action="store_true", help="redo cells that already have results (pays again)"
    )
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    results = load_results(out)

    if args.cmd == "shots":
        rebuild_shots(out, results)
    if args.cmd == "run":
        models = [m.strip() for m in args.models.split(",") if m.strip()]
        for m in models:
            if m not in ESTIMATES:
                print(f"unknown model {m}")
                return 2
        caller = Caller(out, args.fake)
        try:
            for pk in [p.strip() for p in args.prompts.split(",") if p.strip()]:
                for m in models:
                    run_cell(caller, results, m, pk, args.edit, args.force)
        except StopRun as stop:
            save_results(out, results)
            build_viewer(out, results)
            build_report(out, results)
            print(f"STOPPED ({stop.code}): {stop}")
            return stop.code
        print(f"done; total paid ${caller.ledger.total:.4f}")
    build_viewer(out, results)
    build_report(out, results)
    return 0


if __name__ == "__main__":
    sys.exit(main())
