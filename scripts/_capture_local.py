"""What every `scripts/capture_site_*.py` run does to the settings before it starts its in-process API.

These scripts drive the real API on THROWAWAY local infrastructure and publish real sites through it. They
used to depend on whatever environment the shell had sourced: with a deployed one (`ENVIRONMENT=staging`,
the renderer's address, a hand-set `SITE_PARTS_HASH`) the first publish answered 503
`parts_runtime_unavailable` (no renderer is reachable from a laptop) and the run stopped right after the
chat captures, at the first publish capture; an `http` QA stub is also refused outside dev and test.
`isolate` makes a run the same wherever it is started, and makes sure it can never reach a real renderer.
"""

from __future__ import annotations

from app.core.config import _UNDEPLOYED_ENVIRONMENTS

# A placeholder in the renderer's own form (12 hex characters). Nothing serves it: no capture loads a page.
PLACEHOLDER_PARTS_HASH = "0123456789ab"


def isolate(settings) -> list[str]:
    """Force the settings a capture run needs and return what it changed (for the run's first line)."""
    changes: list[str] = []
    if settings.ENVIRONMENT.strip().lower() not in _UNDEPLOYED_ENVIRONMENTS:
        changes.append(f"ENVIRONMENT {settings.ENVIRONMENT!r} -> 'test' (local throwaway run)")
        settings.ENVIRONMENT = "test"
    if settings.SITE_PARTS_HASH != PLACEHOLDER_PARTS_HASH:
        settings.SITE_PARTS_HASH = PLACEHOLDER_PARTS_HASH
        changes.append("SITE_PARTS_HASH -> a placeholder (no renderer is asked)")
    for name in ("SITE_RENDERER_PARTS_MANIFEST_URL", "SITE_RENDERER_REVALIDATE_URL"):
        if getattr(settings, name):
            setattr(settings, name, "")
            changes.append(f"{name} -> '' (no renderer is called)")
    return changes
