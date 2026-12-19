"""Has our edge got a certificate for this domain? (read-only, against OUR edge, never the tenant's host)

The edge (Caddy or nginx with on-demand TLS, see docs/sop/site-custom-domains-tls.md) obtains a
certificate on the first TLS handshake for a name it is allowed to serve ("ask" endpoint). The probe
makes that handshake: it connects to `SITE_DOMAIN_TLS_PROBE_ADDRESS` (an address WE configure, so a
tenant cannot aim it anywhere) with the domain as SNI and requires a certificate that verifies for
that name. Success means the domain is ready to serve; the first probe also warms the certificate.

Nothing is sent over the connection and nothing is read from it. With no address configured the probe
reports "not configured" and a verified domain waits in `pending_tls`.
"""

from __future__ import annotations

import socket
import ssl
from dataclasses import dataclass
from typing import Protocol

from app.core.config import settings


@dataclass(frozen=True)
class TlsResult:
    ok: bool | None  # True: certificate served. False: tried and failed. None: could not try.
    detail: str


class Probe(Protocol):
    def probe(self, hostname: str) -> TlsResult: ...


def _address() -> tuple[str, int] | None:
    raw = (settings.SITE_DOMAIN_TLS_PROBE_ADDRESS or "").strip()
    if not raw:
        return None
    host, _, port = raw.rpartition(":")
    if not host or not port.isdigit():
        return None
    return host, int(port)


class EdgeProbe:
    def probe(self, hostname: str) -> TlsResult:
        address = _address()
        if address is None:
            return TlsResult(None, "not_configured")
        context = ssl.create_default_context()  # verifies the chain and the name
        timeout = float(settings.SITE_DOMAIN_TLS_TIMEOUT_S)
        try:
            with socket.create_connection(address, timeout=timeout) as sock:
                with context.wrap_socket(sock, server_hostname=hostname):
                    return TlsResult(True, "certificate_served")
        except ssl.SSLCertVerificationError:
            return TlsResult(False, "certificate_not_valid_for_host")
        except (ssl.SSLError, TimeoutError):
            return TlsResult(False, "handshake_failed")
        except OSError:
            return TlsResult(None, "edge_unreachable")


class FakeProbe:
    """For tests and the capture harness: a fixed answer per hostname (default: not configured)."""

    def __init__(
        self, results: dict[str, TlsResult] | None = None, default: TlsResult | None = None
    ):
        self.results = results or {}
        self.default = default or TlsResult(None, "not_configured")
        self.calls: list[str] = []

    def probe(self, hostname: str) -> TlsResult:
        self.calls.append(hostname)
        return self.results.get(hostname, self.default)


_probe: Probe | None = None


def get_probe() -> Probe:
    return _probe or EdgeProbe()


def set_probe(probe: Probe | None) -> None:
    global _probe
    _probe = probe
