"""Did the API store the REAL visitor address for the staging smoke's form posts? (luran-sites deploy/smoke-staging.sh, check F)

The smoke's forged-header check proves a visitor cannot choose their own address. It cannot tell the visitor's real address from the
EDGE's address: if nginx passed its own (or a Docker gateway's, or Cloudflare's) address, every visitor would share one rate-limit
bucket and the check would still pass. This script closes that gap from the database side: it hashes the address the caller says it
has (its public IPv4) the way the API does and requires every smoke entry of the last few minutes to carry exactly that hash, and
never the hash of an address that belongs to the edge.

  docker exec -i luran_staging_api python - --expect-ip <the caller's public IPv4> < scripts/check_smoke_client_ip.py

  --expect-ip IP   required: the public address the smoke ran from (curl -4 https://checkip.amazonaws.com on that machine)
  --not-ip IP      more addresses that must NOT be stored (repeatable); loopback, this container's own address and its default
                   gateway (the Docker bridge) are always checked
  --minutes N      look at entries from the last N minutes (default 30)

Exit 0 = every recent smoke entry carries the caller's hash. Prints counts and short hash prefixes, never an address, never a payload.
Read-only. Refuses anything but ENVIRONMENT=staging.
"""

from __future__ import annotations

import argparse
import ipaddress
import socket
import struct
import sys
from datetime import UTC, datetime, timedelta

TENANT_NAME = "staging_renderer_smoke"
LIVE_SLUG = "smoke-live"


def _default_gateway() -> str | None:
    """This container's default gateway from /proc/net/route (the Docker bridge address); None if unreadable."""
    try:
        with open("/proc/net/route") as fh:
            for line in list(fh)[1:]:
                parts = line.split()
                if parts[1] == "00000000":  # destination 0.0.0.0
                    return socket.inet_ntoa(struct.pack("<L", int(parts[2], 16)))
    except (OSError, ValueError, IndexError):
        return None
    return None


def _own_address() -> str | None:
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return None


def verdict(
    stored: list[str | None], expect_hash: str, forbidden: dict[str, str]
) -> tuple[bool, str]:
    """stored: the ip_hash of each recent smoke entry. forbidden: hash -> label of an address that belongs to the edge."""
    if not stored:
        return (
            False,
            "no smoke entries in the window: run deploy/smoke-staging.sh first (and check the window)",
        )
    wrong = [h for h in stored if h != expect_hash]
    hits = sorted({forbidden[h] for h in stored if h in forbidden})
    if hits:
        return False, (
            "the API stored the EDGE's address, not the visitor's ("
            + ", ".join(hits)
            + "): nginx is not passing the real client address (proxied through Cloudflare, "
            "another proxy, or Docker NAT)"
        )
    if wrong:
        return False, (
            f"{len(wrong)} of {len(stored)} entries carry an address other than the caller's "
            f"(distinct hashes: {len({h or '' for h in stored})}; first {wrong[0][:8] if wrong[0] else 'none'})"
        )
    return (
        True,
        f"all {len(stored)} recent smoke entries carry the caller's address hash ({expect_hash[:8]}...)",
    )


def _valid_ip(value: str) -> str:
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an IP address: {value!r}") from None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--expect-ip", required=True, type=_valid_ip)
    ap.add_argument("--not-ip", action="append", default=[], type=_valid_ip)
    ap.add_argument("--minutes", type=int, default=30)
    args = ap.parse_args(argv)

    from sqlalchemy import select

    from app.core.config import settings
    from app.db.models.site import Site
    from app.db.models.site_collection import SiteEntry
    from app.db.models.tenant import Tenant
    from app.db.session import SessionLocal
    from app.site_builder.collections import ip_hash

    if (settings.ENVIRONMENT or "").strip().lower() != "staging":
        print(
            f"refusing to run: ENVIRONMENT is '{settings.ENVIRONMENT}', staging only",
            file=sys.stderr,
        )
        return 2

    own = [a for a in (_own_address(), _default_gateway(), "127.0.0.1", "::1") if a]
    forbidden = {ip_hash(a): "an address of this stack" for a in own + args.not_ip}
    expect_hash = ip_hash(args.expect_ip)
    if expect_hash in forbidden:
        print(
            "the caller's address is one of the stack's own (loopback, this container, the Docker gateway, or --not-ip): "
            "run the smoke from outside the VPS, or the check proves nothing",
            file=sys.stderr,
        )
        return 2

    since = datetime.now(UTC) - timedelta(minutes=args.minutes)
    db = SessionLocal()
    try:
        rows = db.execute(
            select(SiteEntry.ip_hash)
            .join(Site, Site.id == SiteEntry.site_id)
            .join(Tenant, Tenant.id == Site.tenant_id)
            .where(
                Tenant.name == TENANT_NAME, Site.slug == LIVE_SLUG, SiteEntry.created_at >= since
            )
        ).all()
    finally:
        db.close()
    ok, message = verdict([r[0] for r in rows], expect_hash, forbidden)
    print(("PASS  " if ok else "FAIL  ") + message)
    return 0 if ok else 1


if __name__ == "__main__":  # also true for `python - ... < this file`
    sys.exit(main(sys.argv[1:]))
