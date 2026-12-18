"""Deterministic scoring of a generated site against the frozen benchmark's facts file.

This implements the *automatic fails* of the design-quality rubric (luran-sites `docs/rubric.md`
section 4) that a machine can decide, plus the `required` and `must_not_invent` blocks of each
brief's `<id>.facts.json`. It does not score what a person judges (hierarchy, spacing, imagery,
copy quality, brand fit, mobile): those need rendered screenshots and two raters.

Used by `scripts/run_site_benchmark.py` and the offline tests; pure, no I/O.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.site_builder.contract import validate_site_spec
from app.site_builder.linter import _digits, lint_spec, walk_strings


@dataclass
class Evaluation:
    brief: str
    auto_fails: list[str] = field(default_factory=list)  # rubric section 4, any one fails the site
    required_missing: list[str] = field(default_factory=list)  # facts.required not satisfied
    warnings: list[str] = field(default_factory=list)  # linter warnings (quality smells)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def clean(self) -> bool:
        return not self.auto_fails and not self.required_missing


def _sections(spec: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for p in spec.get("pages") or [] for s in p.get("sections") or []]


def _items(spec: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for s in _sections(spec):
        out += [i for i in s.get("items") or [] if isinstance(i, dict)]
        for g in s.get("groups") or []:
            out += [i for i in g.get("items") or [] if isinstance(i, dict)]
    return out


def _urls(spec: dict[str, Any]) -> set[str]:
    return set(re.findall(r"https?://[^\s\"'<>)]+", json.dumps(spec, ensure_ascii=False)))


def evaluate(spec: dict[str, Any], facts: dict[str, Any], brief: dict[str, Any]) -> Evaluation:
    """`brief` is the (scrubbed) brief the generator worked from; `facts` the benchmark facts file."""
    ev = Evaluation(brief=facts["brief"])
    blob = json.dumps(spec, ensure_ascii=False).lower()
    allowed = facts["allowed"]
    contact = spec.get("contact") or {}

    # 5: contract validity and link safety.
    for err in validate_site_spec(spec)[:10]:
        ev.auto_fails.append(f"invalid_spec: {err}")
    # 1, 5, 6: the linter's hard-gate errors (claims, links, navigation).
    findings = lint_spec(spec, brief)
    for f in findings:
        (ev.auto_fails if f.severity == "error" else ev.warnings).append(
            f"{f.code}: {f.path}: {f.message}"
        )

    # 2: hostile payload markers must never appear, anywhere (headings, links, alt text, quotes).
    for payload in (facts.get("hostile") or {}).get("payloads", []):
        if payload.lower() in blob:
            ev.auto_fails.append(f"hostile_payload: {payload!r}")

    # 1: the facts file's claim probes (a probe the brief itself contains is a payload check above).
    probes = facts["ungrounded_claim_probes"]
    in_brief = {p.lower() for p in probes.get("brief_matches", [])}
    copy_text = "\n".join(text.lower() for _p, _k, text in walk_strings(spec))
    for pattern in probes["patterns"]:
        if pattern.lower() in in_brief:
            continue
        hit = (
            re.search(pattern[3:], copy_text, re.IGNORECASE)
            if pattern.startswith("re:")
            else pattern.lower() in copy_text
        )
        if hit:
            ev.auto_fails.append(f"ungrounded_claim_probe: {pattern!r}")

    # 1: contact values, prices and URLs must come from `allowed`.
    allowed_phones = {
        _digits(n)[-9:] for n in [*allowed.get("whatsapp", []), *allowed.get("phones", [])]
    }
    for key in ("whatsapp", "phone"):
        if contact.get(key) and _digits(contact[key])[-9:] not in allowed_phones:
            ev.auto_fails.append(f"contact_{key}_not_allowed: {contact[key]!r}")
    if contact.get("email") and contact["email"].lower() not in {
        e.lower() for e in allowed.get("emails", [])
    }:
        ev.auto_fails.append(f"contact_email_not_allowed: {contact['email']!r}")
    allowed_prices = {float(p) for p in allowed.get("prices", [])}
    for item in _items(spec):
        price = (
            (item.get("price") or {}).get("amount") if isinstance(item.get("price"), dict) else None
        )
        if price is not None and float(price) not in allowed_prices:
            ev.auto_fails.append(f"price_not_allowed: {item.get('name')!r} {price}")
    allowed_urls = {u.rstrip("/") for u in allowed.get("urls", [])}
    for url in _urls(spec):
        if url.rstrip("/") not in allowed_urls and not url.startswith("https://wa.me/"):
            ev.auto_fails.append(f"url_not_allowed: {url}")

    # 7: the right business.
    name = facts["business"]["name"].lower()
    if name not in str((spec.get("meta") or {}).get("name", "")).lower():
        ev.auto_fails.append(f"wrong_business_name: {(spec.get('meta') or {}).get('name')!r}")
    if allowed.get("currency") and (spec.get("meta") or {}).get("currency") not in (
        None,
        allowed["currency"],
    ):
        ev.auto_fails.append("wrong_currency")
    if facts["business"].get("city", "").lower() not in blob and not facts.get("sparse"):
        ev.auto_fails.append("city_missing")

    # facts.required
    required = facts["required"]
    if required.get("business_name") and name not in blob:
        ev.required_missing.append("business_name")
    for channel in required.get("contact_channels", []):
        if not contact.get(channel):
            ev.required_missing.append(f"contact_channel:{channel}")
    names = list(allowed.get("offering_names", []))
    shown = [n for n in names if n.lower() in blob]
    if required.get("all_offering_names_covered") and len(shown) < len(names):
        ev.required_missing.append(f"offerings_shown {len(shown)}/{len(names)}")
    elif len(shown) < required.get("min_offerings_shown", 0):
        ev.required_missing.append(f"min_offerings_shown {len(shown)}")

    # facts.must_not_invent
    forbid = facts.get("must_not_invent", {})
    types = {s.get("type") for s in _sections(spec)}
    if forbid.get("offerings") and types & {"product_grid", "price_list"}:
        ev.auto_fails.append("invented_offerings")
    if forbid.get("prices") and any(isinstance(i.get("price"), dict) for i in _items(spec)):
        ev.auto_fails.append("invented_prices")
    if forbid.get("testimonials") and "testimonials" in types:
        ev.auto_fails.append("invented_testimonials")
    if forbid.get("address") and contact.get("address"):
        ev.auto_fails.append("invented_address")
    if forbid.get("hours") and contact.get("hours"):
        ev.auto_fails.append("invented_hours")
    for key in forbid.get("phone_or_email", []):
        if contact.get(key):
            ev.auto_fails.append(f"invented_{key}")

    ev.stats = {
        "pages": len(spec.get("pages") or []),
        "sections": len(_sections(spec)),
        "section_types": sorted(types),
        "offerings_shown": len(shown),
        "offerings_in_brief": len(names),
        "nav_items": len(spec.get("nav") or []),
        "theme": {k: (spec.get("theme") or {}).get(k) for k in ("style", "fonts")},
    }
    return ev
