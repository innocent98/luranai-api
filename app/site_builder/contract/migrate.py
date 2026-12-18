"""Spec migrations: old saved sites must always load (port of `src/spec/migrate.ts`).

    v0  the one-day spike: `version: 1`, no `schema_version`
    v1  contract v1: `schema_version: 1`, closed objects, regex URL rules

Only reshapes; does NOT validate (use `parse_site_spec` for both).
"""

from __future__ import annotations

import copy
from typing import Any

LATEST_SCHEMA_VERSION = 1


def _v0_to_v1(doc: dict[str, Any]) -> dict[str, Any]:
    rest = {k: v for k, v in doc.items() if k != "version"}
    return {"schema_version": 1, **rest}


MIGRATIONS = {0: _v0_to_v1}


def detect_schema_version(doc: dict[str, Any]) -> int | None:
    if "schema_version" in doc:
        v = doc["schema_version"]
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else None
    if doc.get("version") == 1 and not isinstance(doc.get("version"), bool):
        return 0
    return None


def migrate_to_latest(raw: Any) -> tuple[dict[str, Any] | None, int | None, dict[str, str] | None]:
    """`(doc, from_version, error)`; exactly one of `doc` and `error` is set.

    `error` is `{"code": ..., "path": ..., "message": ...}`.
    """
    if not isinstance(raw, dict):
        return (
            None,
            None,
            {"code": "not_an_object", "path": "", "message": "a site spec must be a JSON object"},
        )
    doc = copy.deepcopy(raw)
    start = detect_schema_version(doc)
    if start is None or start > LATEST_SCHEMA_VERSION:
        message = (
            "missing or unknown schema_version"
            if start is None
            else f"schema_version {start} is newer than supported ({LATEST_SCHEMA_VERSION})"
        )
        return (
            None,
            start,
            {"code": "unsupported_schema_version", "path": "schema_version", "message": message},
        )
    for version in range(start, LATEST_SCHEMA_VERSION):
        step = MIGRATIONS.get(version)
        if step is None:
            return (
                None,
                start,
                {
                    "code": "unsupported_schema_version",
                    "path": "schema_version",
                    "message": f"no migration from version {version}",
                },
            )
        doc = step(doc)
    return doc, start, None
