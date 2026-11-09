#!/usr/bin/env python
"""Create the six USD Flutterwave payment plans and print the settings to configure.

Operator script, run once at the dual-currency promotion with the LIVE key in the environment
(FLUTTERWAVE_SECRET_KEY). It is DRY-RUN by default: it lists what already exists and what it
would create, and creates nothing. Pass ``--apply`` to create the missing plans.

    poetry run python scripts/create_flutterwave_plans.py            # dry run
    poetry run python scripts/create_flutterwave_plans.py --apply    # create what is missing

Stdout carries only ``FLUTTERWAVE_PLAN_*=<plan id>`` lines (plan ids are not secrets); the
summary and warnings go to stderr, starting with ``mode: test|live|unknown`` (judged from the
key's prefix only). The secret key is never printed or logged.

Idempotent and non-destructive: an ACTIVE plan with the same name, amount, interval and
currency is reused. A plan with the same name but anything different is never modified or
cancelled; a new plan is created and a warning names the old plan id. Every ``KEY=id`` line is
printed (and flushed) the moment its plan is created or found, so a run that fails part way
has already shown the ids it made. Before re-running with ``--apply`` after a failure, check the
Flutterwave dashboard or run the dry run: the plans already created are found and reused.
"""

import argparse
import asyncio
import re
import sys
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))  # so `app` imports work when run as `python scripts/...`

from app.core.config import settings  # noqa: E402
from app.services.billing.providers.base import ProviderError  # noqa: E402
from app.services.billing.providers.flutterwave import FlutterwaveProvider  # noqa: E402
from app.services.plan_catalog import build_plan_rows  # noqa: E402

# Setting-name suffix for each cycle (settings say ANNUAL), and the label/interval the plan
# name and Flutterwave use (Yearly / "yearly").
_CYCLES = (
    ("MONTHLY", "Monthly", "monthly", "monthly_price_usd_cents"),
    ("ANNUAL", "Yearly", "yearly", "annual_price_usd_cents"),
)
_PAID_TIERS = ("lite", "professional", "growth")


def _desired_plans() -> list[dict]:
    rows = {row["tier"]: row for row in build_plan_rows()}
    desired = []
    for tier in _PAID_TIERS:
        row = rows[tier]
        for suffix, label, interval, price_field in _CYCLES:
            desired.append(
                {
                    "key": f"FLUTTERWAVE_PLAN_{tier.upper()}_{suffix}",
                    "name": f"Luran {row['display_name']} {label} (USD)",
                    "amount_minor": int(row[price_field]),
                    "interval": interval,
                }
            )
    return desired


def _amount_minor(value) -> int | None:
    """Provider decimal amount -> integer cents, or None when it is not a whole number of cents."""
    try:
        cents = Decimal(str(value)) * 100
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not cents.is_finite() or cents != cents.to_integral_value():
        return None
    return int(cents)


def _is_active(plan: dict) -> bool:
    return str(plan.get("status") or "").lower() == "active"


def _matches(plan: dict, want: dict) -> bool:
    return (
        _is_active(plan)
        and plan.get("name") == want["name"]
        and str(plan.get("currency") or "").upper() == "USD"
        and str(plan.get("interval") or "").lower() == want["interval"]
        and _amount_minor(plan.get("amount")) == want["amount_minor"]
    )


_PLAN_ID = re.compile(r"[0-9]{1,20}")


def _plan_id(plan: dict, name: str) -> str:
    """The id of a plan Flutterwave returned; a missing or unusable one is a clear error."""
    value = plan.get("id")
    text = str(value) if isinstance(value, int | str) and not isinstance(value, bool) else ""
    if not _PLAN_ID.fullmatch(text):
        raise ProviderError(f"existing plan {name!r} has no usable id")
    return text


def _key_mode(key: str) -> str:
    """ "test", "live" or "unknown", judged from the key's prefix only (never echoes the key)."""
    if key.startswith("FLWSECK_TEST"):
        return "test"
    if key.startswith(("FLWSECK-", "FLWSECK_")):
        return "live"
    return "unknown"


def _warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


async def ensure_plans(
    provider: FlutterwaveProvider,
    *,
    apply: bool,
    on_resolved: Callable[[str, str], None] | None = None,
) -> dict[str, str]:
    """Return ``{setting key: plan id}``, creating any missing plan when ``apply`` is true.

    ``apply`` has no default: a library caller must choose. With ``apply=False`` nothing is
    created and the result holds only plans that already exist. ``on_resolved(key, plan_id)`` is
    called as soon as each plan is created or found (the CLI prints it there, so a failure part
    way never hides the ids already made). Raises ProviderError (before any create) when the plan
    list cannot be read in full, and when a plan that matches has no usable id.
    """
    existing = await provider.list_plans()
    result: dict[str, str] = {}
    for want in _desired_plans():
        same_name = [p for p in existing if p.get("name") == want["name"] and _is_active(p)]
        reusable = [p for p in same_name if _matches(p, want)]
        if reusable:
            result[want["key"]] = _plan_id(reusable[0], want["name"])
        else:
            for stale in same_name:
                _warn(
                    f"plan {stale.get('id')} is named {want['name']!r} but has a different "
                    "amount, interval or currency; it is left untouched"
                )
            if not apply:
                continue
            result[want["key"]] = await provider.create_plan(
                want["name"], want["amount_minor"], want["interval"], "USD"
            )
        if on_resolved is not None:
            on_resolved(want["key"], result[want["key"]])
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create the six USD Flutterwave plans (dry run unless --apply is given)."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="create the missing plans")
    mode.add_argument(
        "--dry-run", action="store_true", help="list only (the default; explicit no-op alias)"
    )
    return parser


def main(
    argv: list[str] | None = None, *, transport: httpx.AsyncBaseTransport | None = None
) -> int:
    args = _parser().parse_args(argv)
    if not settings.FLUTTERWAVE_SECRET_KEY:
        print("FLUTTERWAVE_SECRET_KEY is not configured", file=sys.stderr)
        return 1
    apply = args.apply
    # Before anything is created: running against the wrong account is the costly mistake.
    print(f"mode: {_key_mode(settings.FLUTTERWAVE_SECRET_KEY)}", file=sys.stderr)
    provider = FlutterwaveProvider(None, transport=transport)

    def _emit(key: str, plan_id: str) -> None:
        print(f"{key}={plan_id}", flush=True)

    try:
        result = asyncio.run(ensure_plans(provider, apply=apply, on_resolved=_emit))
    except ProviderError as exc:
        # The provider's messages never contain the key, headers or response bodies.
        print(
            f"error: {exc}. Plans created earlier in this run may already exist at Flutterwave "
            "(their KEY=id lines are above): check the Flutterwave dashboard, or run the dry "
            "run, before applying again",
            file=sys.stderr,
        )
        return 2
    missing = [want["key"] for want in _desired_plans() if want["key"] not in result]
    if apply:
        print(f"{len(result)} plans ready; put the lines above in the environment", file=sys.stderr)
    else:
        print(f"dry run: {len(result)} of 6 plans already exist", file=sys.stderr)
        for key in missing:
            print(f"would create: {key}", file=sys.stderr)
        if missing:
            print("re-run with --apply to create them", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
