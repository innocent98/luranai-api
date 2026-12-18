"""Deterministic gates an edit must pass, whoever wrote it.

* `platform_field_errors`: what only the platform may set (the chat widget's `tenantId` and
  `publicKey`) can never change through an edit, AI or human. Without this a model (or a crafted
  request) could point a site's chat widget at another tenant.
* `ungrounded_additions`: for an AI edit, every NEW statement of fact must come from the site as it
  was or from the owner's request: no invented phone, e-mail, price, offer, statistic, award or link.
  The same rules and phrase lists as the generator's claim-grounding gate, applied to the strings
  and URLs the edit introduced (text that was already on the site is the owner's own and passes).
"""

from __future__ import annotations

import re
from typing import Any

from app.site_builder.grounding import PHONE_RUN_RE
from app.site_builder.linter import (
    Finding,
    _brief_text,
    _claim_findings,
    _digits,
    _href_findings,
    _norm_url,
    walk_actions,
    walk_strings,
)

_URL_RE = re.compile(r"https://[^\s\"'<>]+", re.IGNORECASE)
_WEB_ADDRESS = re.compile(r"^\s*(?:https?:)?//", re.IGNORECASE)
_PLATFORM_CHAT_KEYS = ("tenantId", "publicKey")


def platform_field_errors(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    old, new = before.get("chat") or {}, after.get("chat") or {}
    return [
        f"chat.{key} is set by the platform and cannot be changed"
        for key in _PLATFORM_CHAT_KEYS
        if old.get(key) != new.get(key)
    ]


def _all_strings(node: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(node, str):
        out.add(node)
    elif isinstance(node, list):
        for item in node:
            out |= _all_strings(item)
    elif isinstance(node, dict):
        for item in node.values():
            out |= _all_strings(item)
    return out


def _url_fields(node: Any, path: str = "", parent: Any = None):
    """Yield (path, key, value, parent) for every `src`, `url` and `href` string and for ANY other
    string that is itself a web address (an unknown URL field is denied by default)."""
    if isinstance(node, dict):
        for key, value in node.items():
            sub = f"{path}.{key}" if path else key
            if isinstance(value, str) and (
                key in ("src", "url", "href") or _WEB_ADDRESS.match(value)
            ):
                yield sub, key, value, node
            else:
                yield from _url_fields(value, sub, node)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _url_fields(value, f"{path}.{i}", parent)


def _price_amounts(node: Any) -> list[int | float]:
    """Every `price.amount` already on the site (a price the owner already shows is grounded)."""
    out: list[int | float] = []
    if isinstance(node, dict):
        price = node.get("price")
        if isinstance(price, dict) and isinstance(price.get("amount"), int | float):
            out.append(price["amount"])
        for value in node.values():
            out += _price_amounts(value)
    elif isinstance(node, list):
        for item in node:
            out += _price_amounts(item)
    return out


def ungrounded_additions(
    before: dict[str, Any], after: dict[str, Any], instruction: str
) -> list[Finding]:
    """Error findings for new facts that neither the old site nor the owner's request support."""
    old_strings = _all_strings(before)
    blob = "\n".join([_brief_text(before), instruction])
    contact = dict(after.get("contact") or {})
    findings: list[Finding] = []

    # Contact details may only be introduced by the owner naming them in the request.
    old_contact = before.get("contact") or {}
    # Each phone-like run in the request is matched on its own: two short numbers, or digits spread
    # across a sentence, must not add up to a number the owner never gave.
    instruction_runs = [_digits(m.group(0)) for m in PHONE_RUN_RE.finditer(instruction)]
    instruction_low = instruction.lower()
    for key in ("phone", "whatsapp"):
        value = contact.get(key)
        if value and value != old_contact.get(key):
            wanted = _digits(str(value))
            if len(wanted) < 7 or not any(
                len(run) >= 7 and wanted[-9:] in run for run in instruction_runs
            ):
                findings.append(
                    Finding(
                        "ungrounded_phone",
                        "error",
                        f"contact.{key}",
                        "a phone number the request did not give",
                    )
                )
    email = contact.get("email")
    if email and email != old_contact.get("email") and str(email).lower() not in instruction_low:
        findings.append(
            Finding(
                "ungrounded_email", "error", "contact.email", "an e-mail the request did not give"
            )
        )

    # Links and images may only go where the old site or the owner's request already sent them.
    allowed_urls = {n for s in old_strings if (n := _norm_url(s))}
    allowed_urls |= {n for m in _URL_RE.findall(instruction) if (n := _norm_url(m))}
    seen_urls = {u for s in old_strings for u in _URL_RE.findall(s)} | set(
        _URL_RE.findall(instruction)
    )
    for path, action, _cta in walk_actions(after):
        if action.get("kind") == "link" and action.get("href") not in old_strings:
            findings += _href_findings(path, action.get("href", ""), seen_urls, contact)
    for path, key, value, parent in _url_fields(after):
        # A link action's href was judged above (`_href_findings`); any other href is not an action
        # and gets no such pass.
        if value in old_strings or (key == "href" and parent.get("kind") == "link"):
            continue
        if value.startswith("/") and not value.startswith("//"):
            continue
        if not (_norm_url(value) in allowed_urls and _norm_url(value) is not None):
            findings.append(
                Finding(
                    "invented_link",
                    "error",
                    path,
                    f"a {key} the site did not have: {value[:120]!r}",
                )
            )

    # Copy: only the strings the edit introduced.
    delta = {path: text for path, _key, text in walk_strings(after) if text not in old_strings}
    # The grounding corpus of an edit is the site as it was plus what the owner just asked for,
    # presented as a brief so the same rules (folding, negation, structured facts) apply.
    pseudo = {
        "business": {"description": blob},
        "offerings": [{"price": amount} for amount in _price_amounts(before)],
        "contact": contact,
    }
    findings += _claim_findings(delta, pseudo, seen_urls)

    return [f for f in findings if f.severity == "error"]
