"""Custom domains (tenant API): who may add, the proof, the routing, the certificate, serving."""

import threading
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.config import settings
from app.db.models.audit import AuditLog
from app.db.models.site import DomainStatus, SiteDomain
from app.db.models.user import UserRole
from app.site_builder import dns_check
from app.site_builder.tls_probe import TlsResult
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.domain_helpers import (  # noqa: F401  (fixtures)
    EDGE_IP,
    TARGET,
    TLS_OK,
    add_domain,
    check,
    domain_settings,
    domains_url,
    make_active,
    point_at_us,
    probe,
    publish_proof,
    zone,
)
from tests.site_builder.public_helpers import by_host, host_of, published_site


def _row(db, domain_id) -> SiteDomain:
    db.expire_all()
    return db.get(SiteDomain, domain_id)


# --- access ---------------------------------------------------------------------------------------------


def test_custom_domains_are_503_until_a_cname_target_is_configured(
    pg_client, zone, owner, monkeypatch
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CNAME_TARGET", "")
    body = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng", expect=503)
    assert body["code"] == "custom_domains_unavailable"


@pytest.mark.parametrize("tier", ["lite"])
def test_a_plan_without_custom_domains_cannot_add_one(pg_client, db_session, zone, tier):
    _, _, headers = new_tenant(db_session, tier)
    site = create_site(pg_client, headers)
    r = pg_client.post(
        domains_url(site["id"]), json={"hostname": "www.mamakitchen.ng"}, headers=headers
    )
    assert r.status_code in (402, 403) and r.json()["code"] == "feature_not_in_plan"


def test_the_whole_surface_needs_a_login(pg_client, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    for method, url in (
        ("get", domains_url(site["id"])),
        ("post", domains_url(site["id"])),
        ("get", domains_url(site["id"], d["id"])),
        ("post", domains_url(site["id"], d["id"], "check")),
        ("post", domains_url(site["id"], d["id"], "primary")),
        ("delete", domains_url(site["id"], d["id"])),
    ):
        assert pg_client.request(method.upper(), url).status_code in (401, 403), url


def test_staff_may_read_but_not_change(pg_client, db_session, zone):
    from tests.entitlements.helpers import make_user

    tenant, _, headers = new_tenant(db_session)
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    _staff, staff = make_user(db_session, tenant, role=UserRole.VIEWER)
    assert pg_client.get(domains_url(site["id"]), headers=staff).status_code == 200
    assert pg_client.get(domains_url(site["id"], d["id"]), headers=staff).status_code == 200
    assert (
        pg_client.post(
            domains_url(site["id"]), json={"hostname": "shop.mamakitchen.ng"}, headers=staff
        ).status_code
        == 403
    )
    assert (
        pg_client.post(domains_url(site["id"], d["id"], "check"), headers=staff).status_code == 403
    )
    assert pg_client.delete(domains_url(site["id"], d["id"]), headers=staff).status_code == 403


def test_another_tenants_site_and_domain_answer_404(pg_client, db_session, zone):
    _, _, a = new_tenant(db_session)
    _, _, b = new_tenant(db_session)
    site = create_site(pg_client, a)
    d = add_domain(pg_client, a, site["id"], "www.mamakitchen.ng")
    r = pg_client.post(domains_url(site["id"]), json={"hostname": "x.mamakitchen.ng"}, headers=b)
    assert r.status_code == 404 and r.json()["code"] == "site_not_found"
    assert pg_client.get(domains_url(site["id"]), headers=b).status_code == 404
    mine = create_site(pg_client, b, name="Other Shop")
    # B's own site id with A's domain id: the domain is not B's, so it does not exist for B
    for method, tail in (("get", ()), ("post", ("check",)), ("post", ("primary",)), ("delete", ())):
        r = getattr(pg_client, method)(domains_url(mine["id"], d["id"], *tail), headers=b)
        assert r.status_code == 404 and r.json()["code"] == "domain_not_found", (method, tail)
    assert _row(db_session, d["id"]).status == DomainStatus.PENDING_DNS


def test_a_suspended_site_cannot_get_a_domain(pg_client, db_session, zone):
    from app.site_builder import takedown

    _, _, headers, site = published_site(pg_client, db_session)
    takedown.suspend(
        db_session, site["id"], reason="phishing report", admin_id=uuid4(), admin_email="a@x.test"
    )
    r = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng", expect=409)
    assert r["code"] == "site_suspended"


# --- adding ---------------------------------------------------------------------------------------------


def test_adding_a_domain_creates_a_pending_claim_with_a_random_token(
    pg_client, db_session, zone, owner
):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "WWW.MamaKitchen.NG.")
    assert d["hostname"] == "www.mamakitchen.ng" and d["status"] == "pending_dns"
    assert (
        d["is_apex"] is False and d["is_primary"] is False and d["next_step"] == "add_proof_record"
    )
    proof = d["records"]["proof"]
    assert proof["type"] == "TXT" and proof["name"] == "_luran-verify.www.mamakitchen.ng"
    assert proof["value"].startswith("luran-site-verify=") and len(proof["value"]) >= 40
    assert d["records"]["routing"]["type"] == "CNAME" and d["records"]["routing"]["value"] == TARGET
    assert d["claim_expires_at"] and d["tls"]["status"] == "none" and d["failure"] is None
    other = add_domain(pg_client, headers, site["id"], "shop.mamakitchen.ng")
    assert other["records"]["proof"]["value"] != proof["value"]  # a token per claim
    listed = pg_client.get(domains_url(site["id"]), headers=headers).json()["data"]
    # (created_at is the transaction time in this single-transaction fixture, so order is not asserted)
    assert sorted(x["hostname"] for x in listed) == ["shop.mamakitchen.ng", "www.mamakitchen.ng"]
    assert zone.queried == []  # adding looks nothing up


def test_an_apex_gets_alias_instructions_not_a_cname(pg_client, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "mamakitchen.ng")
    routing = d["records"]["routing"]
    assert d["is_apex"] is True
    assert routing["type"] == "A or ALIAS" and routing["values"] == [EDGE_IP]
    assert routing["alias_target"] == TARGET and "www." in routing["note"]


def test_the_same_tenant_cannot_add_the_same_name_twice_but_can_after_removal(
    pg_client, zone, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    first = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    again = add_domain(pg_client, headers, site["id"], "WWW.mamakitchen.ng", expect=409)
    assert again["code"] == "domain_exists"
    assert (
        pg_client.delete(domains_url(site["id"], first["id"]), headers=headers).status_code == 204
    )
    second = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    assert second["id"] != first["id"]
    assert (
        second["records"]["proof"]["value"] != first["records"]["proof"]["value"]
    )  # a fresh token


def test_two_tenants_may_both_hold_an_unproven_claim_and_neither_learns_of_the_other(
    pg_client, db_session, zone
):
    """A stranger must not be able to squat a name, nor tell who else asked for it."""
    _, _, a = new_tenant(db_session)
    _, _, b = new_tenant(db_session)
    sa, sb = create_site(pg_client, a), create_site(pg_client, b, name="Second Shop")
    da = add_domain(pg_client, a, sa["id"], "www.mamakitchen.ng")
    db_ = add_domain(pg_client, b, sb["id"], "www.mamakitchen.ng")
    assert da["records"]["proof"]["value"] != db_["records"]["proof"]["value"]
    assert da["status"] == db_["status"] == "pending_dns"


def test_the_per_tenant_cap_counts_live_claims_only(pg_client, zone, owner, monkeypatch):
    _, _, headers = owner
    monkeypatch.setattr(settings, "SITE_DOMAIN_MAX_PER_TENANT", 2)
    site = create_site(pg_client, headers)
    one = add_domain(pg_client, headers, site["id"], "a.mamakitchen.ng")
    add_domain(pg_client, headers, site["id"], "b.mamakitchen.ng")
    full = add_domain(pg_client, headers, site["id"], "c.mamakitchen.ng", expect=409)
    assert full["code"] == "domain_limit_reached" and full["limit"] == 2
    pg_client.delete(domains_url(site["id"], one["id"]), headers=headers)
    add_domain(pg_client, headers, site["id"], "c.mamakitchen.ng")


def test_a_body_with_unknown_fields_or_no_hostname_is_a_422(pg_client, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    for body in ({}, {"hostname": "x.example.ng", "site_id": "1"}, {"hostname": 5}):
        assert (
            pg_client.post(domains_url(site["id"]), json=body, headers=headers).status_code == 422
        )


def test_add_and_check_are_rate_limited(pg_client, zone, owner, monkeypatch):
    from app.utils.http_rate_limiter import (
        site_domain_add_rate_limiter,
        site_domain_check_rate_limiter,
    )

    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")

    async def deny(identifier):
        return False

    monkeypatch.setattr(site_domain_add_rate_limiter, "try_acquire", deny)
    monkeypatch.setattr(site_domain_check_rate_limiter, "try_acquire", deny)
    r = pg_client.post(
        domains_url(site["id"]), json={"hostname": "x.mamakitchen.ng"}, headers=headers
    )
    assert (
        r.status_code == 429 and r.json()["code"] == "rate_limited" and "retry-after" in r.headers
    )
    r = pg_client.post(domains_url(site["id"], d["id"], "check"), headers=headers)
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    assert zone.queried == []  # a limited check did no lookup


def test_a_second_check_inside_the_cooldown_is_refused_before_any_lookup(
    pg_client, zone, owner, monkeypatch
):
    _, _, headers = owner
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_COOLDOWN_S", 60)
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    check(pg_client, headers, site["id"], d["id"])
    looked = len(zone.queried)
    r = check(pg_client, headers, site["id"], d["id"], expect=429)
    assert r["code"] == "check_too_soon" and r["retry_after_seconds"] >= 1
    assert len(zone.queried) == looked


# --- the proof ------------------------------------------------------------------------------------------


def test_without_the_txt_record_the_claim_stays_pending_and_says_what_was_seen(
    pg_client, zone, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    zone.txt_records[d["records"]["proof"]["name"]] = [
        "v=spf1 -all",
        "luran-site-verify=not-my-token",
    ]
    d = check(pg_client, headers, site["id"], d["id"])
    assert d["status"] == "pending_dns" and d["records"]["proof"]["status"] == "missing"
    assert (
        "v=spf1 -all" in d["seen"]["proof_values"]
        and d["check_count"] == 1
        and d["last_checked_at"]
    )


def test_another_claims_token_does_not_prove_ownership(pg_client, db_session, zone):
    """Tenant A's record is public. Tenant B copying it proves nothing: the token is per claim."""
    _, _, a = new_tenant(db_session)
    _, _, b = new_tenant(db_session)
    sa, sb = create_site(pg_client, a), create_site(pg_client, b, name="Second Shop")
    da = add_domain(pg_client, a, sa["id"], "www.mamakitchen.ng")
    db_ = add_domain(pg_client, b, sb["id"], "www.mamakitchen.ng")
    publish_proof(zone, da)  # the real owner (A) publishes A's token
    got = check(pg_client, b, sb["id"], db_["id"])
    assert got["status"] == "pending_dns" and got["records"]["proof"]["status"] == "missing"
    assert check(pg_client, a, sa["id"], da["id"])["status"] == "verified"


def test_a_stale_record_from_a_removed_claim_does_not_verify_a_new_one(pg_client, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    old = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, old)
    pg_client.delete(domains_url(site["id"], old["id"]), headers=headers)
    new = add_domain(
        pg_client, headers, site["id"], "www.mamakitchen.ng"
    )  # the old TXT is still in DNS
    assert check(pg_client, headers, site["id"], new["id"])["status"] == "pending_dns"


def test_a_dns_outage_decides_nothing(pg_client, db_session, zone, probe, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    zone.down = True
    d = check(pg_client, headers, site["id"], d["id"])
    assert d["status"] == "active" and d["records"]["proof"]["status"] == "unknown"
    assert _row(db_session, d["id"]).proof_lost_at is None


def test_the_resolver_never_looks_up_internal_or_malformed_names(monkeypatch):
    import dns.resolver

    def boom(*a, **k):
        raise AssertionError("a lookup was attempted")

    monkeypatch.setattr(dns.resolver.Resolver, "resolve", boom)
    resolver = dns_check.PublicResolver()
    for name in (
        "localhost",
        "_luran-verify.localhost",
        "169.254.169.254",
        "a b.example.ng",
        "x/y.ng",
        "",
    ):
        assert resolver.txt(name).failed and resolver.cname(name).failed


def test_only_public_resolver_addresses_are_used(monkeypatch):
    monkeypatch.setattr(
        settings,
        "SITE_DOMAIN_RESOLVERS",
        "10.0.0.2, 127.0.0.1, 169.254.169.254, not-an-ip, 9.9.9.9",
    )
    assert dns_check.public_servers() == ["9.9.9.9"]
    monkeypatch.setattr(settings, "SITE_DOMAIN_RESOLVERS", "192.168.1.1")
    assert dns_check.public_servers() == list(dns_check.DEFAULT_RESOLVERS)


def test_a_huge_dns_answer_is_capped(monkeypatch):
    import dns.resolver

    class Rec:
        def __init__(self, text):
            self.strings = [text.encode()]

    monkeypatch.setattr(dns.resolver.Resolver, "resolve", lambda *a, **k: [Rec("x" * 5000)] * 200)
    got = dns_check.PublicResolver().txt("_luran-verify.www.mamakitchen.ng")
    assert len(got.values) == dns_check.MAX_VALUES and all(
        len(v) <= dns_check.MAX_VALUE_LEN for v in got.values
    )


def test_a_resolver_error_is_unknown_and_nxdomain_is_missing(monkeypatch):
    import dns.exception
    import dns.resolver

    def timeout(*a, **k):
        raise dns.exception.Timeout()

    monkeypatch.setattr(dns.resolver.Resolver, "resolve", timeout)
    assert dns_check.PublicResolver().txt("_luran-verify.www.mamakitchen.ng").failed is True

    def nx(*a, **k):
        raise dns.resolver.NXDOMAIN()

    monkeypatch.setattr(dns.resolver.Resolver, "resolve", nx)
    got = dns_check.PublicResolver().txt("_luran-verify.www.mamakitchen.ng")
    assert got.failed is False and got.values == ()


@pytest.mark.parametrize("broken", ["A", "AAAA"])
def test_no_address_and_one_lookup_that_failed_is_unknown_not_missing(monkeypatch, broken):
    """The other family answering "none" says nothing about the one that did not answer."""
    import dns.exception
    import dns.resolver

    def resolve(_self, name, rdtype, **_kwargs):
        if rdtype == broken:
            raise dns.exception.Timeout()
        return []

    monkeypatch.setattr(dns.resolver.Resolver, "resolve", resolve)
    resolver = dns_check.PublicResolver()
    assert resolver.addresses("secure.mamakitchen.ng") == dns_check.Answer(failed=True)
    assert dns_check.routing_status("secure.mamakitchen.ng", resolver)[0] == "unknown"


def test_an_address_from_one_family_is_an_answer_even_if_the_other_failed(monkeypatch):
    import dns.exception
    import dns.resolver

    class Rec:
        address = "203.0.113.10"

    def resolve(_self, name, rdtype, **_kwargs):
        if rdtype == "AAAA":
            raise dns.exception.Timeout()
        return [Rec()]

    monkeypatch.setattr(dns.resolver.Resolver, "resolve", resolve)
    got = dns_check.PublicResolver().addresses("secure.mamakitchen.ng")
    assert got == dns_check.Answer(("203.0.113.10",))


# --- routing and the certificate --------------------------------------------------------------------------


def test_the_full_path_to_active_and_the_renderer_serves_it(pg_client, db_session, zone, probe):
    _, _, headers, site = published_site(pg_client, db_session)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    assert by_host(pg_client, "www.mamakitchen.ng").status_code == 404  # a claim serves nothing
    publish_proof(zone, d)
    d = check(pg_client, headers, site["id"], d["id"])
    assert d["status"] == "verified" and d["next_step"] == "add_routing_record"
    assert d["records"]["proof"]["status"] == "found" and d["verified_at"]
    assert by_host(pg_client, "www.mamakitchen.ng").status_code == 404
    point_at_us(zone, d)
    d = check(pg_client, headers, site["id"], d["id"])
    assert d["status"] == "pending_tls" and d["tls"] == {
        "status": "pending",
        "detail": "not_configured",
    }
    assert d["next_step"] == "wait_for_certificate" and d["seen"]["cname"] == [TARGET]
    assert by_host(pg_client, "www.mamakitchen.ng").status_code == 404  # no certificate, not served
    probe.results["www.mamakitchen.ng"] = TLS_OK
    d = check(pg_client, headers, site["id"], d["id"])
    assert d["status"] == "active" and d["is_primary"] is True and d["active_at"]
    assert d["tls"]["status"] == "active" and d["next_step"] == "none"
    served = by_host(pg_client, "www.mamakitchen.ng").json()
    assert served["siteId"] == site["id"] and served["state"] == "published"
    assert served["host"] == "www.mamakitchen.ng" and served["primaryHost"] == "www.mamakitchen.ng"
    assert by_host(pg_client, host_of(site)).json()["primaryHost"] == "www.mamakitchen.ng"


def test_one_check_walks_every_step_that_can_run(pg_client, zone, probe, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    point_at_us(zone, d)
    probe.results["www.mamakitchen.ng"] = TLS_OK
    assert check(pg_client, headers, site["id"], d["id"])["status"] == "active"


@pytest.mark.parametrize(
    "records,routed",
    [
        ({"cname": {"www.mamakitchen.ng": [TARGET]}}, True),
        (
            {
                "cname": {
                    "www.mamakitchen.ng": ["hop.dns-host.example"],
                    "hop.dns-host.example": [TARGET],
                }
            },
            True,
        ),
        ({"cname": {"www.mamakitchen.ng": ["somewhere-else.example"]}}, False),
        (
            {"cname": {"www.mamakitchen.ng": ["Cname.SITES.test"]}},
            False,
        ),  # compared as written (lower-cased by DNS)
        ({"address": {"www.mamakitchen.ng": [EDGE_IP]}}, True),
        (
            {"address": {"www.mamakitchen.ng": [EDGE_IP, "198.51.100.7"]}},
            False,
        ),  # a foreign address next to ours
        ({"address": {"www.mamakitchen.ng": ["198.51.100.7"]}}, False),
        ({}, False),
    ],
)
def test_routing_needs_every_answer_to_lead_to_our_edge(
    pg_client, zone, probe, owner, records, routed
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    zone.cname_records.update(records.get("cname", {}))
    zone.address_records.update(records.get("address", {}))
    got = check(pg_client, headers, site["id"], d["id"])
    assert got["status"] == ("pending_tls" if routed else "verified")
    assert got["records"]["routing"]["status"] == ("ok" if routed else "missing")


def test_an_apex_is_routed_by_address_and_a_flattened_alias_counts(pg_client, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "mamakitchen.ng")
    publish_proof(zone, d)
    zone.address_records["mamakitchen.ng"] = [EDGE_IP]
    assert check(pg_client, headers, site["id"], d["id"])["status"] == "pending_tls"
    zone.address_records[TARGET] = ["203.0.113.99"]  # the target moves; an ALIAS follows it
    zone.address_records["mamakitchen.ng"] = ["203.0.113.99"]
    again = add_domain(pg_client, headers, site["id"], "example.co.uk")
    publish_proof(zone, again)
    zone.address_records["example.co.uk"] = ["203.0.113.99"]
    assert check(pg_client, headers, site["id"], again["id"])["status"] == "pending_tls"


def test_a_failed_handshake_keeps_the_domain_pending_and_is_reported(pg_client, zone, probe, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    point_at_us(zone, d)
    probe.results["www.mamakitchen.ng"] = TlsResult(False, "handshake_failed")
    got = check(pg_client, headers, site["id"], d["id"])
    assert got["status"] == "pending_tls" and got["tls"]["detail"] == "handshake_failed"


# --- the claim's lifetime ---------------------------------------------------------------------------------


def test_an_unproven_claim_expires_and_must_be_added_again(pg_client, db_session, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    row = _row(db_session, d["id"])
    row.claim_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    publish_proof(zone, d)  # too late
    got = check(pg_client, headers, site["id"], d["id"])
    assert got["status"] == "failed" and got["failure"]["code"] == "claim_expired"
    assert got["next_step"] == "add_again"
    again = check(pg_client, headers, site["id"], d["id"], expect=409)
    assert again["code"] == "claim_expired"
    assert pg_client.delete(domains_url(site["id"], d["id"]), headers=headers).status_code == 204
    fresh = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    assert fresh["status"] == "pending_dns"


def test_proving_ownership_clears_the_expiry(pg_client, db_session, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    check(pg_client, headers, site["id"], d["id"])
    assert _row(db_session, d["id"]).claim_expires_at is None


# --- primary host -----------------------------------------------------------------------------------------


# --- the secure. record ---------------------------------------------------------------------------------


@pytest.mark.parametrize("hostname", ["www.mamakitchen.ng", "mamakitchen.ng"])
def test_a_new_domain_is_given_the_secure_record_to_publish(pg_client, zone, owner, hostname):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    added = add_domain(pg_client, headers, site["id"], hostname)
    assert added["records"]["secure"] == {
        "type": "CNAME",
        "name": "secure.mamakitchen.ng",
        "value": TARGET,
        "status": "not_checked",
    }


def test_the_secure_record_is_reported_but_never_holds_the_domain_back(
    pg_client, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    assert d["records"]["secure"]["status"] == "missing"

    zone.cname_records["secure.mamakitchen.ng"] = [TARGET]
    again = check(pg_client, headers, site["id"], d["id"])
    assert again["status"] == "active" and again["records"]["secure"]["status"] == "ok"

    del zone.cname_records["secure.mamakitchen.ng"]
    gone = check(pg_client, headers, site["id"], d["id"])
    assert gone["status"] == "active" and gone["records"]["secure"]["status"] == "missing"


def test_the_secure_name_is_not_looked_up_before_the_routing_is(pg_client, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    checked = check(pg_client, headers, site["id"], d["id"])  # no proof published
    assert checked["records"]["secure"]["status"] == "not_checked"
    assert not [name for _kind, name in zone.queried if name.startswith("secure.")]


@pytest.mark.parametrize("trouble", ["fails", "hangs", "raises"])
def test_a_broken_secure_lookup_is_unknown_and_decides_nothing(
    pg_client, zone, probe, owner, monkeypatch, trouble
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    released = threading.Event()
    lookup = zone.cname

    def cname(name):
        if not name.startswith("secure."):
            return lookup(name)
        if trouble == "raises":
            raise RuntimeError("resolver broke")
        if trouble == "hangs":
            released.wait(10)  # far past the check budget
        return dns_check.Answer(failed=True)

    monkeypatch.setattr(zone, "cname", cname)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_BUDGET_S", 0.5)
    try:
        d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    finally:
        released.set()
    assert d["records"]["routing"]["status"] == "ok"
    assert d["records"]["secure"]["status"] == "unknown"


def test_the_secure_address_itself_cannot_be_added(pg_client, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    body = add_domain(pg_client, headers, site["id"], "secure.mamakitchen.ng", expect=422)
    assert body["code"] == "domain_secure_reserved"
    assert body["message"] == (
        "Add your main address (for example www.yourbusiness.com). "
        "The secure. address is set up with it."
    )


def test_primary_is_the_first_domain_to_go_live_and_can_be_changed(
    pg_client, db_session, zone, probe
):
    _, _, headers, site = published_site(pg_client, db_session)
    www = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    apex = make_active(pg_client, headers, zone, probe, site["id"], "mamakitchen.ng")
    listed = {
        d["hostname"]: d
        for d in pg_client.get(domains_url(site["id"]), headers=headers).json()["data"]
    }
    assert listed["www.mamakitchen.ng"]["is_primary"] and not listed["mamakitchen.ng"]["is_primary"]
    assert by_host(pg_client, "mamakitchen.ng").json()["primaryHost"] == "www.mamakitchen.ng"
    r = pg_client.post(domains_url(site["id"], apex["id"], "primary"), headers=headers)
    assert r.status_code == 200 and r.json()["data"]["is_primary"] is True
    assert by_host(pg_client, "www.mamakitchen.ng").json()["primaryHost"] == "mamakitchen.ng"
    # removing the main address hands it to the one that is left
    assert pg_client.delete(domains_url(site["id"], apex["id"]), headers=headers).status_code == 204
    assert by_host(pg_client, "www.mamakitchen.ng").json()["primaryHost"] == "www.mamakitchen.ng"
    assert www and _row(db_session, www["id"]).is_primary


def test_only_a_working_domain_can_be_primary(pg_client, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    r = pg_client.post(domains_url(site["id"], d["id"], "primary"), headers=headers)
    assert r.status_code == 409 and r.json()["code"] == "domain_not_active"


# --- removal and audit ---------------------------------------------------------------------------------


def test_removing_an_active_domain_stops_serving_it_at_once(pg_client, db_session, zone, probe):
    _, _, headers, site = published_site(pg_client, db_session)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    assert by_host(pg_client, "www.mamakitchen.ng").status_code == 200
    assert pg_client.delete(domains_url(site["id"], d["id"]), headers=headers).status_code == 204
    assert by_host(pg_client, "www.mamakitchen.ng").status_code == 404
    assert by_host(pg_client, host_of(site)).json()["primaryHost"] == host_of(site)
    assert pg_client.get(domains_url(site["id"], d["id"]), headers=headers).status_code == 404
    assert pg_client.get(domains_url(site["id"]), headers=headers).json()["data"] == []
    row = _row(db_session, d["id"])  # a tombstone, not a hard delete
    assert row.status == DomainStatus.REMOVED and row.removed_at and row.is_primary is False
    assert pg_client.delete(domains_url(site["id"], d["id"]), headers=headers).status_code == 404


def test_every_change_of_who_can_see_what_is_audited(pg_client, db_session, zone, probe, owner):
    tenant, user, headers = owner
    site = create_site(pg_client, headers)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    pg_client.delete(domains_url(site["id"], d["id"]), headers=headers)
    db_session.expire_all()
    rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.resource_type == "site_domain", AuditLog.tenant_id == tenant.id)
        .order_by(AuditLog.created_at)
        .all()
    )
    assert [r.action for r in rows] == [
        "site_domain_added",
        "site_domain_activated",
        "site_domain_removed",
    ]
    assert all(
        r.user_id == user.id and r.changes["metadata"]["hostname"] == "www.mamakitchen.ng"
        for r in rows
    )
