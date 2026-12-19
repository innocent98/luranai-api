"""Shared builders for the custom-domain tests: a fake DNS zone, a fake TLS probe, small API helpers."""

import pytest

from app.core.config import settings
from app.site_builder import dns_check, tls_probe
from app.site_builder.dns_check import FakeZone
from app.site_builder.tls_probe import FakeProbe, TlsResult
from tests.site_builder.conftest import URL
from tests.site_builder.public_helpers import KEY, KEY2

BASE = "sites.test"
TARGET = "cname.sites.test"
EDGE_IP = "203.0.113.10"
ASK_KEY = "edge-ask-key-one-0123456789abcdef-xyz"
ASK_KEY2 = "edge-ask-key-two-0123456789abcdef-xyz"
ASK = "/api/v1/internal/site-domains/ask"
TLS_OK = TlsResult(True, "certificate_served")


@pytest.fixture(autouse=True)
def domain_settings(monkeypatch):
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", BASE)
    monkeypatch.setattr(settings, "SITE_RENDERER_KEYS", f"{KEY},{KEY2}")
    monkeypatch.setattr(settings, "SITE_DOMAIN_CNAME_TARGET", TARGET)
    monkeypatch.setattr(settings, "SITE_DOMAIN_EDGE_IPS", EDGE_IP)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_COOLDOWN_S", 0)
    monkeypatch.setattr(settings, "SITE_DOMAIN_ASK_KEYS", f"{ASK_KEY},{ASK_KEY2}")
    monkeypatch.setattr(settings, "SITE_DOMAIN_RETIRE_HOLD_DAYS", 0)


@pytest.fixture
def zone():
    """The fake DNS: our CNAME target resolves to our edge, nothing else exists yet."""
    z = FakeZone(address_records={TARGET: [EDGE_IP]})
    dns_check.set_resolver(z)
    yield z
    dns_check.set_resolver(None)


@pytest.fixture
def probe():
    p = FakeProbe()
    tls_probe.set_probe(p)
    yield p
    tls_probe.set_probe(None)


def domains_url(site_id, *tail) -> str:
    return "/".join([f"{URL}/{site_id}/domains", *map(str, tail)]).rstrip("/")


def add_domain(client, headers, site_id, hostname, expect=201):
    r = client.post(domains_url(site_id), json={"hostname": hostname}, headers=headers)
    assert r.status_code == expect, r.text
    return r.json()["data"] if expect == 201 else r.json()


def check(client, headers, site_id, domain_id, expect=200):
    r = client.post(domains_url(site_id, domain_id, "check"), headers=headers)
    assert r.status_code == expect, r.text
    return r.json()["data"] if expect == 200 else r.json()


def publish_proof(zone: FakeZone, domain: dict) -> None:
    proof = domain["records"]["proof"]
    zone.txt_records[proof["name"]] = [proof["value"]]


def point_at_us(zone: FakeZone, domain: dict) -> None:
    host = domain["hostname"]
    if domain["is_apex"]:
        zone.address_records[host] = [EDGE_IP]
    else:
        zone.cname_records[host] = [TARGET]


def make_active(client, headers, zone, probe, site_id, hostname) -> dict:
    """Add a domain and walk it all the way to `active`."""
    d = add_domain(client, headers, site_id, hostname)
    publish_proof(zone, d)
    point_at_us(zone, d)
    probe.results[d["hostname"]] = TLS_OK
    d = check(client, headers, site_id, d["id"])
    assert d["status"] == "active", d
    return d
