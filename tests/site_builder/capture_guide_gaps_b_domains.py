"""Captures what `capture_site_domains.py` could not: the failed states, the plan/account gates, the
limits and the misconfigured environment. Not collected by CI (the name does not start with `test_`):

    python -m pytest tests/site_builder/capture_guide_gaps_b_domains.py --no-cov -q

The app is real (routing, auth, Postgres, the Redis rate limiters). DNS and the TLS probe are the
in-memory fakes. Timers are forced by setting a date back in the database; the sweep is called
directly. Files land in `docs/fe-integration-captures/site-domains/gaps-*.json`.
NOTE: `scripts/capture_site_domains.py` empties that folder, so re-run this after it.
"""

import time

import pytest

from app.core.config import settings
from app.db.models.site import Site, SiteDomain
from app.db.models.tenant import Tenant, TenantStatus
from app.site_builder import dns_check, domains, tls_probe
from app.site_builder.dns_check import FakeZone
from app.site_builder.tls_probe import FakeProbe, TlsResult
from app.utils import http_rate_limiter as limiters
from tests.site_builder.capture_guide_gaps_b_common import Recorder, ago
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import KEY, KEY2, by_host, published_site

rec = Recorder("site-domains")
BASE = "sites.example.test"
TARGET = "cname.sites.example.test"
EDGE_IP = "203.0.113.10"
ASK_KEY = "edge-ask-key-one-0123456789abcdef-xyz"
ASK = "/api/v1/internal/site-domains/ask"
CERTS = "/api/v1/internal/site-domains/certificates"
WWW = "www.example-glow-salon.com"


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", BASE)
    monkeypatch.setattr(settings, "SITE_RENDERER_KEYS", f"{KEY},{KEY2}")
    monkeypatch.setattr(settings, "SITE_DOMAIN_CNAME_TARGET", TARGET)
    monkeypatch.setattr(settings, "SITE_DOMAIN_EDGE_IPS", EDGE_IP)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_COOLDOWN_S", 0)
    monkeypatch.setattr(settings, "SITE_DOMAIN_ASK_KEYS", ASK_KEY)
    for limiter in (
        limiters.site_domain_add_rate_limiter,
        limiters.site_domain_check_rate_limiter,
        limiters.site_domain_ask_rate_limiter,
    ):
        limiter._redis = None  # a new test client means a new event loop
    # the test session is one outer transaction: the sweep's error path must not roll all of it back
    monkeypatch.setattr(domains, "_undo", lambda db: db.expire_all())


@pytest.fixture
def zone():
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


def url(site, *tail):
    return "/".join([f"{URL}/{site['id']}/domains", *map(str, tail)])


def add(client, headers, site, host):
    r = client.post(url(site), json={"hostname": host}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def check(client, headers, site, d):
    return client.post(url(site, d["id"], "check"), headers=headers)


def get(client, headers, site, d):
    return client.get(url(site, d["id"]), headers=headers)


def prove(zone, *claims):
    name = claims[0]["records"]["proof"]["name"]
    zone.txt_records[name] = [c["records"]["proof"]["value"] for c in claims]


def route(zone, probe, d):
    zone.cname_records[d["hostname"]] = [TARGET]
    probe.results[d["hostname"]] = TlsResult(True, "certificate_served")


def make_active(client, headers, zone, probe, site, host):
    d = add(client, headers, site, host)
    prove(zone, d)
    route(zone, probe, d)
    out = check(client, headers, site, d).json()["data"]
    assert out["status"] == "active", out
    return out


def row(db, d):
    db.expire_all()
    return db.get(SiteDomain, d["id"])


def ask(client, host):
    return client.get(ASK, params={"domain": host}, headers={"Authorization": f"Bearer {ASK_KEY}"})


def certificates(client):
    return client.get(CERTS, headers={"Authorization": f"Bearer {ASK_KEY}"})


def test_claim_expired(pg_client, db_session, zone, probe):
    _, _, h = new_tenant(db_session)
    site = create_site(pg_client, h, name="Glow Salon")
    d = add(pg_client, h, site, WWW)
    row(db_session, d).claim_expires_at = ago(minutes=1)
    db_session.commit()
    r = rec(
        "gaps-01-check-claim-expired",
        check(pg_client, h, site, d),
        "Claim expiry date set back in the database, then 'Check now'. Fake DNS.",
    )
    assert r.json()["data"]["failure"]["code"] == "claim_expired"
    r = rec(
        "gaps-02-check-again-409-claim-expired",
        check(pg_client, h, site, d),
        "A second check on the expired claim.",
    )
    assert r.status_code == 409


def test_proof_lost(pg_client, db_session, zone, probe):
    _, _, h, site = published_site(pg_client, db_session, name="Glow Salon")
    d = make_active(pg_client, h, zone, probe, site, WWW)
    name = d["records"]["proof"]["name"]

    def lose():
        zone.txt_records.pop(name, None)
        check(pg_client, h, site, d)
        row(db_session, d).proof_lost_at = ago(days=8)
        db_session.commit()
        return check(pg_client, h, site, d)

    r = rec(
        "gaps-03-check-proof-lost-after-grace",
        lose(),
        "TXT record removed, `proof_lost_at` set back 8 days in the database, then 'Check now'.",
    )
    assert r.json()["data"]["failure"]["code"] == "proof_lost"
    rec("gaps-04-renderer-after-proof-lost-404", by_host(pg_client, WWW), "Same run as gaps-03.")
    rec("gaps-05-ask-after-proof-lost-403", ask(pg_client, WWW), "Same run.", edge_key=True)
    prove(zone, d)
    r = rec(
        "gaps-06-check-proof-back-active-again",
        check(pg_client, h, site, d),
        "The TXT record is put back and the same owner presses 'Check now'.",
    )
    assert r.json()["data"]["status"] == "active"
    assert lose().json()["data"]["status"] == "failed"
    _, _, other = new_tenant(db_session)
    theirs = create_site(pg_client, other, name="Rival Salon")
    claim = add(pg_client, other, theirs, WWW)
    prove(zone, claim)
    r = rec(
        "gaps-07-rival-of-lapsed-proof-409-domain-unavailable",
        check(pg_client, other, theirs, claim),
        "Another account proves DNS control of a name whose proof lapsed: it is held.",
    )
    assert r.status_code == 409, r.text


def test_the_sweep(pg_client, db_session, zone, probe):
    _, _, a = new_tenant(db_session)
    site_a = create_site(pg_client, a, name="Glow Salon")
    d = add(pg_client, a, site_a, WWW)
    prove(zone, d)
    route(zone, probe, d)
    counts = domains.sweep(db_session)
    r = rec(
        "gaps-08-get-after-sweep-active",
        get(pg_client, a, site_a, d),
        f"Nobody pressed 'Check now': the sweep job (called directly) returned {counts}.",
    )
    assert r.json()["data"]["status"] == "active"

    _, _, b = new_tenant(db_session)
    site_b = create_site(pg_client, b, name="Rival Salon")
    shared = "shared.example-glow-salon.com"
    mine = add(pg_client, a, site_a, shared)
    prove(zone, mine)
    assert check(pg_client, a, site_a, mine).json()["data"]["status"] == "verified"
    theirs = add(pg_client, b, site_b, shared)
    prove(zone, mine, theirs)
    counts = domains.sweep(db_session)
    r = rec(
        "gaps-09-get-after-sweep-domain-in-use",
        get(pg_client, b, site_b, theirs),
        f"Another account had proved the name first; the sweep job (called directly): {counts}.",
    )
    assert r.json()["data"]["failure"]["code"] == "domain_in_use", r.text
    r = rec(
        "gaps-10-check-failed-claim-409-domain-in-use",
        check(pg_client, b, site_b, theirs),
        "'Check now' on that failed claim while the other account still holds the name.",
    )
    assert r.status_code == 409
    assert pg_client.delete(url(site_a, mine["id"]), headers=a).status_code == 204
    r = rec(
        "gaps-11-check-failed-claim-recovers",
        check(pg_client, b, site_b, theirs),
        "'Check now' again after the other account removed its never-served claim.",
    )
    assert r.status_code == 200, r.text

    served = make_active(pg_client, a, zone, probe, site_a, "held.example-glow-salon.com")
    assert pg_client.delete(url(site_a, served["id"]), headers=a).status_code == 204
    claim = add(pg_client, b, site_b, "held.example-glow-salon.com")
    prove(zone, claim)
    counts = domains.sweep(db_session)
    r = rec(
        "gaps-12-get-after-sweep-domain-unavailable",
        get(pg_client, b, site_b, claim),
        f"The name once served another account and is held; sweep job (called directly): {counts}.",
    )
    assert r.json()["data"]["failure"]["code"] == "domain_unavailable", r.text


def test_check_busy(pg_client, db_session, zone, probe, monkeypatch):
    tenant, _, h = new_tenant(db_session)
    site = create_site(pg_client, h, name="Glow Salon")
    d = add(pg_client, h, site, WWW)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECKS_IN_FLIGHT_PER_TENANT", 1)
    with domains._admission(tenant.id):
        r = rec(
            "gaps-13-check-busy-429",
            check(pg_client, h, site, d),
            "In-flight limit lowered to 1 and the one slot held by the capture script.",
        )
    assert r.status_code == 429


def test_deactivated_account(pg_client, db_session, zone, probe):
    tenant, _, h, site = published_site(pg_client, db_session, name="Glow Salon")
    d = make_active(pg_client, h, zone, probe, site, WWW)
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    note = "Account status set to suspended directly in the database."
    rec("gaps-14-check-deactivated-account", check(pg_client, h, site, d), note)
    rec(
        "gaps-15-add-deactivated-account",
        pg_client.post(url(site), json={"hostname": "new.example-glow-salon.com"}, headers=h),
        note,
    )
    rec("gaps-16-list-deactivated-account", pg_client.get(url(site), headers=h), note)
    rec("gaps-17-renderer-deactivated-account", by_host(pg_client, WWW), note)
    rec("gaps-18-ask-deactivated-account-403", ask(pg_client, WWW), note, edge_key=True)
    r = rec(
        "gaps-18a-certificates-deactivated-account", certificates(pg_client), note, edge_key=True
    )
    assert r.json() == {"hostnames": []}, r.text


def test_hourly_limits(pg_client, db_session, zone, probe):
    _, _, h = new_tenant(db_session)
    site = create_site(pg_client, h, name="Glow Salon")
    first = add(pg_client, h, site, WWW)
    for i in range(1, settings.SITE_DOMAIN_ADD_PER_HOUR):
        pg_client.post(url(site), json={"hostname": f"d{i}.example-cap-shop.com"}, headers=h)
    r = rec(
        "gaps-19-add-rate-limited-429",
        pg_client.post(url(site), json={"hostname": "late.example-cap-shop.com"}, headers=h),
        f"Request {settings.SITE_DOMAIN_ADD_PER_HOUR + 1} to add within an hour (refused ones count).",
    )
    assert r.status_code == 429, r.text
    for _ in range(settings.SITE_DOMAIN_CHECK_PER_HOUR):
        assert check(pg_client, h, site, first).status_code == 200
    r = rec(
        "gaps-20-check-rate-limited-429",
        check(pg_client, h, site, first),
        f"Check {settings.SITE_DOMAIN_CHECK_PER_HOUR + 1} within an hour (cooldown set to 0 here).",
    )
    assert r.status_code == 429, r.text


def test_not_configured(pg_client, db_session, zone, probe, monkeypatch):
    _, _, h = new_tenant(db_session)
    site = create_site(pg_client, h, name="Glow Salon")
    d = add(pg_client, h, site, WWW)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CNAME_TARGET", "")
    note = "SITE_DOMAIN_CNAME_TARGET left empty."
    rec(
        "gaps-21-add-not-configured-503",
        pg_client.post(url(site), json={"hostname": "x.example-glow-salon.com"}, headers=h),
        note,
    )
    rec("gaps-22-check-not-configured-503", check(pg_client, h, site, d), note)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CNAME_TARGET", TARGET)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    r = rec(
        "gaps-23-list-site-builder-disabled-503",
        pg_client.get(url(site), headers=h),
        "SITE_BUILDER_ENABLED=false.",
    )
    assert r.status_code == 503


def test_plan_lost(pg_client, db_session, zone, probe):
    tenant, _, h, site = published_site(pg_client, db_session, name="Glow Salon")
    served = make_active(pg_client, h, zone, probe, site, WWW)
    shop = add(pg_client, h, site, "shop.example-glow-salon.com")
    prove(zone, shop)
    zone.cname_records[shop["hostname"]] = [TARGET]
    assert check(pg_client, h, site, shop).json()["data"]["status"] == "pending_tls"
    blog = add(pg_client, h, site, "blog.example-glow-salon.com")
    tenant.subscription_tier = "lite"
    db_session.commit()
    note = "The account was moved to Lite (no custom domains) directly in the database."
    r = rec("gaps-24-check-unfinished-claim-without-plan", check(pg_client, h, site, shop), note)
    assert r.json()["code"] == "feature_not_in_plan", r.text
    rec(
        "gaps-25-add-without-plan",
        pg_client.post(url(site), json={"hostname": "y.example-glow-salon.com"}, headers=h),
        note,
    )
    rec(
        "gaps-26-ask-unfinished-claim-without-plan-403",
        ask(pg_client, shop["hostname"]),
        note,
        edge_key=True,
    )
    r = rec(
        "gaps-27-ask-active-domain-without-plan-200",
        ask(pg_client, served["hostname"]),
        note,
        edge_key=True,
    )
    assert r.status_code == 200
    r = rec(
        "gaps-27a-certificates-without-plan",
        certificates(pg_client),
        note + " The active name stays listed; the pending_tls one does not.",
        edge_key=True,
    )
    assert r.json() == {"hostnames": [served["hostname"]]}, r.text
    prove(zone, blog)
    row(db_session, blog).next_check_at = ago(hours=1)
    db_session.commit()
    counts = domains.sweep(db_session)
    r = rec(
        "gaps-28-get-after-sweep-without-plan",
        get(pg_client, h, site, blog),
        f"Proof published, claim due, sweep job called directly ({counts}): it does not advance.",
    )
    assert r.json()["data"]["status"] == "pending_dns"
    r = rec("gaps-29-check-active-domain-without-plan", check(pg_client, h, site, served), note)
    assert r.status_code == 200


def test_lapsed_past_grace(pg_client, db_session, zone, probe):
    tenant, _, h, site = published_site(pg_client, db_session, name="Glow Salon")
    make_active(pg_client, h, zone, probe, site, WWW)
    tenant.subscription_status = "canceled"
    db_session.get(Site, site["id"]).plan_lapsed_at = ago(days=settings.SITE_PLAN_GRACE_DAYS + 1)
    db_session.commit()
    note = "Subscription cancelled and the grace clock set back 15 days in the database."
    r = rec("gaps-30-renderer-plan-lapsed-offline", by_host(pg_client, WWW), note)
    assert r.json()["suspension"]["reason"] == "plan_lapsed", r.text
    r = rec("gaps-31-ask-plan-lapsed-403", ask(pg_client, WWW), note, edge_key=True)
    assert r.status_code == 403
    r = rec("gaps-31a-certificates-plan-lapsed", certificates(pg_client), note, edge_key=True)
    assert r.json() == {"hostnames": []}, r.text


class _SlowZone(FakeZone):
    def txt(self, name):
        time.sleep(settings.SITE_DOMAIN_CHECK_BUDGET_S + 2)
        return super().txt(name)


def test_slow_dns(pg_client, db_session, probe):
    _, _, h = new_tenant(db_session)
    site = create_site(pg_client, h, name="Glow Salon")
    d = add(pg_client, h, site, WWW)
    dns_check.set_resolver(_SlowZone(address_records={TARGET: [EDGE_IP]}))
    try:
        started = time.monotonic()
        r = check(pg_client, h, site, d)
        took = time.monotonic() - started
    finally:
        dns_check.set_resolver(None)
    rec(
        "gaps-32-check-dns-too-slow-unknown",
        r,
        f"Fake resolver that never answers in time; the request took {took:.1f} s "
        f"(budget {settings.SITE_DOMAIN_CHECK_BUDGET_S} s).",
    )
    assert r.json()["data"]["records"]["proof"]["status"] == "unknown"


def test_suspended_site(pg_client, db_session, zone, probe, super_admin_token):
    _, _, h, site = published_site(pg_client, db_session, name="Glow Salon")
    d = add(pg_client, h, site, WWW)
    assert (
        pg_client.post(
            f"/api/v1/platform/site-builder/sites/{site['id']}/suspend",
            json={"reason": "capture: phishing report"},
            headers={"Authorization": f"Bearer {super_admin_token}"},
        ).status_code
        == 200
    )
    note = "The site was suspended with the platform takedown endpoint first."
    r = rec(
        "gaps-33-add-suspended-site-409",
        pg_client.post(url(site), json={"hostname": "x.example-glow-salon.com"}, headers=h),
        note,
    )
    assert r.json()["code"] == "site_suspended"
    rec("gaps-34-check-suspended-site", check(pg_client, h, site, d), note)
