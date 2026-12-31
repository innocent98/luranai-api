"""DNS lookups for the domain proof and the routing check: public resolvers only, bounded, read-only.

Why this is its own module. The names we look up are chosen by tenants, so the lookup is an SSRF
surface. The rules that keep it safe:

* Only well-formed public hostnames are queried (`hosts.normalise_host`: valid labels, no address,
  no port, no path) and reserved/internal names were refused earlier (`domain_policy.clean`).
* Queries go to explicitly configured PUBLIC DNS servers (`SITE_DOMAIN_RESOLVERS`, default
  1.1.1.1 / 8.8.8.8 / 9.9.9.9), never the system resolver, which can see internal zones and
  `/etc/hosts`. A configured server that is not a global address is ignored.
* We only READ records. Nothing is ever fetched from, or connected to, an address a tenant's DNS
  returned: the TXT value is compared as a string, a CNAME target is compared as a string, and an A
  record is compared with our own edge addresses.
* Hard limits: a per-query timeout and a total lifetime, at most `MAX_VALUES` records of at most
  `MAX_VALUE_LEN` characters kept per answer, and a CNAME chain of at most `MAX_CHAIN` hops.
* A resolver failure (timeout, SERVFAIL, no server reachable) is reported as `failed`, never as
  "the record is missing": a DNS outage must not read as proof that the record is gone.

Tests and the capture harness replace the resolver with `set_resolver` (a fake zone).
"""

from __future__ import annotations

import hmac
import ipaddress
from dataclasses import dataclass, field
from typing import Protocol

from loguru import logger

from app.core.config import settings
from app.site_builder.hosts import normalise_host

PROOF_LABEL = "_luran-verify"
PROOF_PREFIX = "luran-site-verify="
MAX_VALUES = 20
MAX_VALUE_LEN = 512
MAX_CHAIN = 5
DEFAULT_RESOLVERS = ("1.1.1.1", "8.8.8.8", "9.9.9.9")


@dataclass(frozen=True)
class Answer:
    """What one lookup found. `failed` means the lookup itself did not complete (we know nothing)."""

    values: tuple[str, ...] = ()
    failed: bool = False
    # one of A / AAAA did not answer, so `values` may be short
    partial: bool = field(default=False, compare=False)


class Resolver(Protocol):
    def txt(self, name: str) -> Answer: ...
    def cname(self, name: str) -> Answer: ...
    def addresses(self, name: str) -> Answer: ...


def proof_name(host: str) -> str:
    return f"{PROOF_LABEL}.{host}"


def proof_value(token: str) -> str:
    return f"{PROOF_PREFIX}{token}"


def _clean_name(name: str) -> str | None:
    """A name we may query: `_luran-verify.<host>` or a plain host, nothing else."""
    host = name[len(PROOF_LABEL) + 1 :] if name.startswith(PROOF_LABEL + ".") else name
    return host if normalise_host(host) == host else None


def public_servers() -> list[str]:
    configured = [s.strip() for s in (settings.SITE_DOMAIN_RESOLVERS or "").split(",") if s.strip()]
    servers: list[str] = []
    for item in configured:
        try:
            ip = ipaddress.ip_address(item)
        except ValueError:
            continue
        if ip.is_global:
            servers.append(str(ip))
    return servers or list(DEFAULT_RESOLVERS)


class PublicResolver:
    """dnspython against the configured public servers."""

    def _lookup(self, name: str, rdtype: str) -> Answer:
        import dns.exception
        import dns.resolver

        if _clean_name(name) is None:
            return Answer(failed=True)
        resolver = dns.resolver.Resolver(configure=False)  # never /etc/resolv.conf or /etc/hosts
        resolver.nameservers = public_servers()
        resolver.timeout = float(settings.SITE_DOMAIN_DNS_TIMEOUT_S)
        resolver.lifetime = float(settings.SITE_DOMAIN_DNS_LIFETIME_S)
        try:
            response = resolver.resolve(name, rdtype, raise_on_no_answer=False)
        except dns.resolver.NXDOMAIN:
            return Answer()  # the name does not exist: a definite "no record"
        except dns.exception.DNSException:
            return Answer(failed=True)  # timeout, SERVFAIL, no server answered
        except Exception:  # noqa: BLE001 - never let a lookup take a request down
            logger.exception("unexpected DNS error looking up {} {}", rdtype, name)
            return Answer(failed=True)
        values: list[str] = []
        for record in response or []:
            if rdtype == "TXT":
                text = b"".join(record.strings).decode("utf-8", "replace")
            elif rdtype == "CNAME":
                text = record.target.to_text().rstrip(".").lower()
            else:
                text = record.address.lower()
            values.append(text[:MAX_VALUE_LEN])
            if len(values) >= MAX_VALUES:
                break
        return Answer(tuple(values))

    def txt(self, name: str) -> Answer:
        return self._lookup(name, "TXT")

    def cname(self, name: str) -> Answer:
        return self._lookup(name, "CNAME")

    def addresses(self, name: str) -> Answer:
        v4, v6 = self._lookup(name, "A"), self._lookup(name, "AAAA")
        values = (*v4.values, *v6.values)
        # "none" from one family says nothing about the one that did not answer
        partial = v4.failed or v6.failed
        return Answer(values, failed=not values and partial, partial=partial)


@dataclass
class FakeZone:
    """An in-memory zone for tests and the capture harness: name -> values per record type."""

    txt_records: dict[str, list[str]] = field(default_factory=dict)
    cname_records: dict[str, list[str]] = field(default_factory=dict)
    address_records: dict[str, list[str]] = field(default_factory=dict)
    down: bool = False  # every lookup fails (a DNS outage)
    queried: list[tuple[str, str]] = field(default_factory=list)

    def _get(self, kind: str, table: dict[str, list[str]], name: str) -> Answer:
        self.queried.append((kind, name))
        if self.down:
            return Answer(failed=True)
        return Answer(tuple(table.get(name, ())))

    def txt(self, name: str) -> Answer:
        return self._get("TXT", self.txt_records, name)

    def cname(self, name: str) -> Answer:
        return self._get("CNAME", self.cname_records, name)

    def addresses(self, name: str) -> Answer:
        return self._get("A", self.address_records, name)


_resolver: Resolver | None = None


def get_resolver() -> Resolver:
    return _resolver or PublicResolver()


def set_resolver(resolver: Resolver | None) -> None:
    """Swap the resolver (tests, the capture harness). `None` restores the public resolver."""
    global _resolver
    _resolver = resolver


# --- the two questions a check asks -----------------------------------------------------------------


def proof_status(host: str, token: str, resolver: Resolver | None = None) -> tuple[str, list[str]]:
    """Is `luran-site-verify=<token>` published at `_luran-verify.<host>`?

    Returns ("found" | "missing" | "unknown", the (shortened) values seen). `unknown` means the lookup
    failed: the caller keeps its previous belief instead of deciding anything from a DNS outage.
    """
    answer = (resolver or get_resolver()).txt(proof_name(host))
    seen = [v[:80] for v in answer.values]
    if answer.failed:
        return "unknown", seen
    want = proof_value(token)
    found = False
    for value in answer.values:
        found |= hmac.compare_digest(value.strip().encode(), want.encode())  # no early exit
    return ("found" if found else "missing"), seen


def target_host() -> str:
    return (settings.SITE_DOMAIN_CNAME_TARGET or "").strip().strip(".").lower()


def edge_ips() -> set[str]:
    out: set[str] = set()
    for item in (settings.SITE_DOMAIN_EDGE_IPS or "").split(","):
        try:
            out.add(str(ipaddress.ip_address(item.strip())))
        except ValueError:
            continue
    return out


def routing_status(host: str, resolver: Resolver | None = None) -> tuple[str, dict]:
    """Does `host` lead to our edge? ("ok" | "missing" | "unknown", what was seen).

    Routed when its CNAME chain reaches `SITE_DOMAIN_CNAME_TARGET`, or when every address it resolves
    to is one of our edge addresses (the apex case: A/AAAA records or an ALIAS flattened by the DNS
    host). An address outside that set, even next to ours, is a mismatch: records for another server
    would send part of the traffic (and a certificate challenge) elsewhere. When the lookup of our own
    target did not fully answer, that set may be short, so an address outside it is `unknown`.
    """
    resolver = resolver or get_resolver()
    target = target_host()
    seen: dict = {"cname": [], "addresses": []}
    name = host
    for _ in range(MAX_CHAIN):
        step = resolver.cname(name)
        if step.failed:
            return "unknown", seen
        if not step.values:
            break
        name = step.values[0]
        seen["cname"].append(name)
        if name == target:
            return "ok", seen
    allowed = edge_ips()
    short = False
    if target:
        targets = resolver.addresses(target)
        short = targets.failed or targets.partial
        allowed |= set(targets.values)
    result = resolver.addresses(host)
    if result.failed:
        return "unknown", seen
    seen["addresses"] = list(result.values)[:10]
    if result.values and allowed and set(result.values) <= allowed:
        return "ok", seen
    return ("unknown" if result.values and short else "missing"), seen
