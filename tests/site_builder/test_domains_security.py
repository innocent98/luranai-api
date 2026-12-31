"""Custom domains: takeover, dangling records, races, holds, takedown and the TLS ask endpoint."""

import base64
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import (
    DomainKind,
    DomainStatus,
    ReportReason,
    ReportStatus,
    Site,
    SiteDomain,
    SiteReport,
    SiteRetiredDomain,
    SiteStatus,
)
from app.db.models.tenant import Tenant, TenantStatus
from app.site_builder import dns_check, domains, takedown
from app.site_builder.dns_check import FakeZone
from app.site_builder.errors import SiteError
from app.site_builder.tls_probe import TlsResult
from tests.entitlements.helpers import make_tenant
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.domain_helpers import (  # noqa: F401  (fixtures)
    ASK,
    ASK_KEY,
    ASK_KEY2,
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
from tests.site_builder.public_helpers import by_host, published_site


def _row(db, domain_id) -> SiteDomain:
    db.expire_all()
    return db.get(SiteDomain, domain_id)


def _ask(client, host, **headers):
    return client.get(ASK, params={"domain": host}, headers=headers)


def _bearer(key=ASK_KEY):
    return {"Authorization": f"Bearer {key}"}


# --- one name, one tenant -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status", [DomainStatus.VERIFIED, DomainStatus.PENDING_TLS, DomainStatus.ACTIVE]
)
def test_the_database_refuses_two_bound_rows_for_one_name(db_session, status):
    rows = []
    for _ in range(2):
        tenant = make_tenant(db_session, "professional")
        site = Site(tenant_id=tenant.id, name="S", slug=f"s-{uuid4().hex[:8]}")
        db_session.add(site)
        db_session.flush()
        rows.append((tenant, site))
    first, second = rows

    def claim(owner, state):
        return SiteDomain(
            site_id=owner[1].id,
            tenant_id=owner[0].id,
            hostname="x.mamakitchen.ng",
            kind=DomainKind.CUSTOM,
            status=state,
        )

    db_session.add(claim(first, status))
    db_session.add(claim(second, DomainStatus.PENDING_DNS))  # unproven claims coexist with it
    db_session.flush()
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.add(claim(second, status))
            db_session.flush()


def test_the_second_proof_for_a_name_loses_with_domain_in_use(pg_client, db_session, zone):
    """Both tenants can show a valid token (say, a shared DNS panel): only the first one binds."""
    _, _, a = new_tenant(db_session)
    _, _, b = new_tenant(db_session)
    sa, sb = create_site(pg_client, a), create_site(pg_client, b, name="Second Shop")
    da = add_domain(pg_client, a, sa["id"], "www.mamakitchen.ng")
    db_ = add_domain(pg_client, b, sb["id"], "www.mamakitchen.ng")
    publish_proof(zone, da)
    zone.txt_records["_luran-verify.www.mamakitchen.ng"].append(db_["records"]["proof"]["value"])
    assert check(pg_client, a, sa["id"], da["id"])["status"] == "verified"
    lost = check(pg_client, b, sb["id"], db_["id"], expect=409)
    assert lost["code"] == "domain_in_use"
    assert _row(db_session, db_["id"]).status == DomainStatus.PENDING_DNS  # still only a claim
    assert _row(db_session, da["id"]).status == DomainStatus.VERIFIED


def test_a_second_add_by_the_same_tenant_that_slips_past_the_pre_check_is_still_refused(
    pg_client, db_session, zone, owner, monkeypatch
):
    """The pre-check is a convenience; the unique index is the guarantee."""
    _, _, headers = owner
    site = create_site(pg_client, headers)
    add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    monkeypatch.setattr(domains.DomainService, "_live_claims", lambda self, tenant_id: [])
    again = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng", expect=409)
    assert again["code"] == "domain_exists"
    # and the session is still usable afterwards
    assert pg_client.get(domains_url(site["id"]), headers=headers).status_code == 200


def test_two_simultaneous_proofs_for_one_name_have_exactly_one_winner(pg_engine, monkeypatch):
    """Real concurrency on Postgres: two sessions bind the same name at the same moment."""
    setup = Session(pg_engine)
    created = []
    try:
        ids = []
        for _ in range(2):
            tenant = make_tenant(setup, "professional")
            site = Site(tenant_id=tenant.id, name="S", slug=f"race-{uuid4().hex[:8]}")
            setup.add(site)
            setup.flush()
            row = SiteDomain(
                site_id=site.id,
                tenant_id=tenant.id,
                hostname="race.mamakitchen.ng",
                kind=DomainKind.CUSTOM,
                status=DomainStatus.PENDING_DNS,
                verification_token=uuid4().hex,
                is_apex=False,
            )
            setup.add(row)
            setup.commit()
            created.append(tenant)
            ids.append((tenant.id, site.id, row.id))
        zone = FakeZone(
            txt_records={
                "_luran-verify.race.mamakitchen.ng": [
                    dns_check.proof_value(setup.get(SiteDomain, i[2]).verification_token)
                    for i in ids
                ]
            },
            address_records={TARGET: ["203.0.113.10"]},
        )
        barrier = threading.Barrier(2, timeout=10)

        class Meeting:
            """Both threads have read the proof before either tries to bind."""

            def txt(self, name):
                answer = zone.txt(name)
                barrier.wait()
                return answer

            cname = zone.cname
            addresses = zone.addresses

        dns_check.set_resolver(Meeting())
        monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "sites.test")
        monkeypatch.setattr(settings, "SITE_DOMAIN_CNAME_TARGET", TARGET)
        outcome = {}

        def run(index):
            session = Session(pg_engine)
            try:
                tenant_id, site_id, domain_id = ids[index]
                row = domains.DomainService(session).check(
                    tenant_id, site_id, domain_id, domains.Actor("system"), enforce_cooldown=False
                )
                outcome[index] = row.status.value
            except SiteError as exc:
                outcome[index] = exc.code
            finally:
                session.close()

        threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
        [t.start() for t in threads]
        [t.join(timeout=30) for t in threads]
        assert sorted(outcome.values()).count("domain_in_use") == 1, outcome
        assert sorted(v for v in outcome.values() if v != "domain_in_use") == ["verified"], outcome
        setup.expire_all()
        bound = (
            setup.query(SiteDomain)
            .filter(
                SiteDomain.hostname == "race.mamakitchen.ng",
                SiteDomain.status.in_(
                    [DomainStatus.VERIFIED, DomainStatus.PENDING_TLS, DomainStatus.ACTIVE]
                ),
            )
            .count()
        )
        assert bound == 1
    finally:
        dns_check.set_resolver(None)
        setup.rollback()
        for tenant in created:
            setup.query(Tenant).filter(Tenant.id == tenant.id).delete()
        setup.commit()
        setup.close()


# --- dangling records and a lost domain --------------------------------------------------------------


def test_dns_that_still_points_at_us_after_removal_serves_nothing_and_cannot_be_claimed_without_proof(
    pg_client, db_session, zone, probe
):
    """The dangling-CNAME case: the old owner removed the domain but left the CNAME in place."""
    _, _, a, site_a = published_site(pg_client, db_session)
    d = make_active(pg_client, a, zone, probe, site_a["id"], "www.mamakitchen.ng")
    assert pg_client.delete(domains_url(site_a["id"], d["id"]), headers=a).status_code == 204
    assert zone.cname_records["www.mamakitchen.ng"] == [TARGET]  # still dangling
    assert by_host(pg_client, "www.mamakitchen.ng").status_code == 404
    assert _ask(pg_client, "www.mamakitchen.ng", **_bearer()).status_code == 403
    # a rival adds the same name: the dangling CNAME and A's old TXT prove nothing for them
    _, _, b = new_tenant(db_session)
    sb = create_site(pg_client, b, name="Rival Shop")
    mine = add_domain(pg_client, b, sb["id"], "www.mamakitchen.ng")
    got = check(pg_client, b, sb["id"], mine["id"])
    assert got["status"] == "pending_dns" and got["records"]["proof"]["status"] == "missing"
    assert by_host(pg_client, "www.mamakitchen.ng").status_code == 404


def test_losing_the_txt_record_stops_serving_after_the_grace_period(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    zone.txt_records.clear()  # the record is gone (the domain may have changed hands)
    d = check(pg_client, headers, site["id"], d["id"])
    assert d["status"] == "active" and d["proof_lost_at"]  # a grace period starts, nothing else yet
    assert d["next_step"] == "restore_proof_record" and d["proof_grace_ends_at"]
    assert _ask(pg_client, "www.mamakitchen.ng", **_bearer()).status_code == 200
    row = _row(db_session, d["id"])
    row.proof_lost_at = datetime.now(UTC) - timedelta(
        days=settings.SITE_DOMAIN_PROOF_GRACE_DAYS, minutes=1
    )
    db_session.commit()
    d = check(pg_client, headers, site["id"], d["id"])
    assert (
        d["status"] == "failed"
        and d["failure"]["code"] == "proof_lost"
        and d["is_primary"] is False
    )
    assert _ask(pg_client, "www.mamakitchen.ng", **_bearer()).status_code == 403
    assert by_host(pg_client, "www.mamakitchen.ng").status_code == 404
    publish_proof(zone, d)  # the owner puts the record back: it walks forward again
    assert check(pg_client, headers, site["id"], d["id"])["status"] == "active"


def test_the_record_coming_back_inside_the_grace_period_clears_the_clock(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    saved = dict(zone.txt_records)
    zone.txt_records.clear()
    check(pg_client, headers, site["id"], d["id"])
    zone.txt_records.update(saved)
    assert check(pg_client, headers, site["id"], d["id"])["proof_lost_at"] is None


# --- the hold on a removed domain --------------------------------------------------------------------


def _two_tenants_with_the_same_name(pg_client, db_session, zone, probe):
    _, _, a, site_a = published_site(pg_client, db_session)
    _, _, b = new_tenant(db_session)
    site_b = create_site(pg_client, b, name="Rival Shop")
    return a, site_a, b, site_b


def test_removing_a_served_domain_holds_it_for_its_former_tenant(
    pg_client, db_session, zone, probe
):
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    d = make_active(pg_client, a, zone, probe, site_a["id"], "www.mamakitchen.ng")
    pg_client.delete(domains_url(site_a["id"], d["id"]), headers=a)
    hold = db_session.query(SiteRetiredDomain).filter_by(hostname="www.mamakitchen.ng").one()
    assert hold.reserved_until is None and hold.abuse_hold is False
    mine = add_domain(pg_client, b, site_b["id"], "www.mamakitchen.ng")  # adding is allowed
    publish_proof(zone, mine)  # and B really controls the DNS now...
    refused = check(pg_client, b, site_b["id"], mine["id"], expect=409)
    assert refused["code"] == "domain_unavailable"  # ...but the hold applies until support lifts it
    assert _row(db_session, mine["id"]).status == DomainStatus.PENDING_DNS
    again = add_domain(
        pg_client, a, site_a["id"], "www.mamakitchen.ng"
    )  # the former tenant is fine
    publish_proof(zone, again)
    assert check(pg_client, a, site_a["id"], again["id"])["status"] in (
        "verified",
        "pending_tls",
        "active",
    )


def test_a_time_boxed_hold_ends(pg_client, db_session, zone, probe, monkeypatch):
    monkeypatch.setattr(settings, "SITE_DOMAIN_RETIRE_HOLD_DAYS", 30)
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    d = make_active(pg_client, a, zone, probe, site_a["id"], "www.mamakitchen.ng")
    pg_client.delete(domains_url(site_a["id"], d["id"]), headers=a)
    hold = db_session.query(SiteRetiredDomain).filter_by(hostname="www.mamakitchen.ng").one()
    assert hold.reserved_until is not None
    mine = add_domain(pg_client, b, site_b["id"], "www.mamakitchen.ng")
    publish_proof(zone, mine)
    assert check(pg_client, b, site_b["id"], mine["id"], expect=409)["code"] == "domain_unavailable"
    hold.reserved_until = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    assert check(pg_client, b, site_b["id"], mine["id"])["status"] in (
        "verified",
        "pending_tls",
        "active",
    )


def test_a_domain_that_never_served_is_not_held(pg_client, db_session, zone, probe):
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    d = add_domain(pg_client, a, site_a["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    check(pg_client, a, site_a["id"], d["id"])  # verified, never active (no routing)
    pg_client.delete(domains_url(site_a["id"], d["id"]), headers=a)
    assert db_session.query(SiteRetiredDomain).count() == 0
    mine = add_domain(pg_client, b, site_b["id"], "www.mamakitchen.ng")
    publish_proof(zone, mine)
    assert check(pg_client, b, site_b["id"], mine["id"])["status"] == "verified"


def test_a_domain_removed_while_its_site_had_abuse_reports_is_held_for_everyone(
    pg_client, db_session, zone, probe
):
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    d = make_active(pg_client, a, zone, probe, site_a["id"], "www.mamakitchen.ng")
    site = db_session.get(Site, site_a["id"])
    db_session.add(
        SiteReport(
            site_id=site.id,
            site_slug=site.slug,
            tenant_id=site.tenant_id,
            reason=ReportReason.PHISHING,
            status=ReportStatus.ACTIONED,
        )
    )
    db_session.commit()
    pg_client.delete(domains_url(site_a["id"], d["id"]), headers=a)
    assert db_session.query(SiteRetiredDomain).one().abuse_hold is True
    again = add_domain(pg_client, a, site_a["id"], "www.mamakitchen.ng")
    publish_proof(zone, again)
    assert (
        check(pg_client, a, site_a["id"], again["id"], expect=409)["code"] == "domain_unavailable"
    )


def test_deleting_the_site_holds_its_served_domains(pg_client, db_session, zone, probe):
    _, _, a, site = published_site(pg_client, db_session)
    make_active(pg_client, a, zone, probe, site["id"], "www.mamakitchen.ng")
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=a).status_code == 200
    assert pg_client.delete(f"{URL}/{site['id']}", headers=a).status_code == 204
    assert db_session.query(SiteRetiredDomain).filter_by(hostname="www.mamakitchen.ng").count() == 1
    assert db_session.query(SiteDomain).count() == 0  # the claim rows went with the site
    assert by_host(pg_client, "www.mamakitchen.ng").status_code == 404


def test_account_deletion_holds_served_domains_too(pg_client, db_session, zone, probe):
    tenant, _, a, site = published_site(pg_client, db_session)
    make_active(pg_client, a, zone, probe, site["id"], "www.mamakitchen.ng")
    for owned in db_session.query(Site).filter_by(tenant_id=tenant.id):
        domains.retire_site_domains(db_session, owned)
    assert (
        db_session.query(SiteRetiredDomain)
        .filter_by(hostname="www.mamakitchen.ng")
        .one()
        .former_tenant_id
        == tenant.id
    )


# --- takedown, lapse and the renderer -------------------------------------------------------------------


def test_a_suspended_site_serves_its_takedown_page_on_the_custom_domain_and_gets_no_certificate(
    pg_client, db_session, zone, probe
):
    _, _, a, site = published_site(pg_client, db_session)
    make_active(pg_client, a, zone, probe, site["id"], "www.mamakitchen.ng")
    assert _ask(pg_client, "www.mamakitchen.ng", **_bearer()).status_code == 200
    takedown.suspend(
        db_session, site["id"], reason="phishing report", admin_id=uuid4(), admin_email="a@x.test"
    )
    body = by_host(pg_client, "www.mamakitchen.ng").json()
    assert body["state"] == "suspended" and body["spec"] is None and body["bound"] is None
    assert _ask(pg_client, "www.mamakitchen.ng", **_bearer()).status_code == 403
    takedown.unsuspend(
        db_session, site["id"], reason="resolved", admin_id=uuid4(), admin_email="a@x.test"
    )
    assert by_host(pg_client, "www.mamakitchen.ng").json()["state"] == "published"
    assert _ask(pg_client, "www.mamakitchen.ng", **_bearer()).status_code == 200


def test_a_deactivated_tenant_stops_serving_and_getting_certificates(
    pg_client, db_session, zone, probe
):
    tenant, _, a, site = published_site(pg_client, db_session)
    make_active(pg_client, a, zone, probe, site["id"], "www.mamakitchen.ng")
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    assert by_host(pg_client, "www.mamakitchen.ng").json()["state"] == "suspended"
    assert _ask(pg_client, "www.mamakitchen.ng", **_bearer()).status_code == 403


def test_a_lapsed_plan_past_grace_stops_the_domain_serving_and_issuing(
    pg_client, db_session, zone, probe, monkeypatch
):
    from app.site_builder import lapse

    tenant, _, a, site = published_site(pg_client, db_session)
    make_active(pg_client, a, zone, probe, site["id"], "www.mamakitchen.ng")
    row = db_session.get(Site, site["id"])
    row.plan_lapsed_at = datetime.now(UTC) - timedelta(days=settings.SITE_PLAN_GRACE_DAYS + 1)
    db_session.commit()
    monkeypatch.setattr(lapse, "tenant_may_publish", lambda db, tenant_id: False)
    from app.site_builder import public

    monkeypatch.setattr(
        public.lapse, "tenant_may_publish", lambda db, tenant_id: False, raising=False
    )
    assert _ask(pg_client, "www.mamakitchen.ng", **_bearer()).status_code == 403


# --- the TLS ask endpoint -----------------------------------------------------------------------------


def test_ask_answers_yes_only_for_a_routed_domain_of_a_live_site(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    host = "www.mamakitchen.ng"
    assert _ask(pg_client, host, **_bearer()).status_code == 403  # a claim
    publish_proof(zone, d)
    check(pg_client, headers, site["id"], d["id"])
    assert _ask(pg_client, host, **_bearer()).status_code == 403  # verified, not yet routed to us
    point_at_us(zone, d)
    check(pg_client, headers, site["id"], d["id"])
    r = _ask(pg_client, host, **_bearer())  # pending_tls: the edge may obtain its certificate
    assert (
        r.status_code == 200
        and r.json() == {"allowed": True}
        and r.headers["cache-control"] == "no-store"
    )
    probe.results[host] = TLS_OK
    check(pg_client, headers, site["id"], d["id"])
    assert _ask(pg_client, host, **_bearer()).status_code == 200
    pg_client.delete(domains_url(site["id"], d["id"]), headers=headers)
    refused = _ask(pg_client, host, **_bearer())
    assert refused.status_code == 403 and refused.json() == {"allowed": False}


@pytest.mark.parametrize(
    "host",
    [
        None,
        "",
        "unknown.mamakitchen.ng",
        "sites.test",
        "mama.sites.test",  # a platform subdomain has the wildcard certificate, never an ask
        "cname.sites.test",
        "luranai.com",
        "localhost",
        "169.254.169.254",
        "www.mamakitchen.ng:443",
        "www.mamakitchen.ng/x",
        "*.mamakitchen.ng",
        "x" * 400 + ".ng",
    ],
)
def test_ask_refuses_everything_that_is_not_a_bound_custom_domain(pg_client, host):
    params = {} if host is None else {"domain": host}
    r = pg_client.get(ASK, params=params, headers=_bearer())
    assert r.status_code in (403, 422) and r.json().get("allowed", False) is False


def test_ask_authentication(pg_client, db_session, zone, probe, owner, monkeypatch):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    host = "www.mamakitchen.ng"
    assert _ask(pg_client, host).status_code == 401
    assert (
        _ask(
            pg_client, host, Authorization="Bearer wrong-key-wrong-key-wrong-key-wrong-key"
        ).status_code
        == 401
    )
    assert (
        _ask(
            pg_client, host, **{"X-Edge-Key": "wrong-key-wrong-key-wrong-key-wrong-key"}
        ).status_code
        == 401
    )
    assert _ask(pg_client, host, **_bearer(ASK_KEY)).status_code == 200
    assert _ask(pg_client, host, **_bearer(ASK_KEY2)).status_code == 200  # rotation by overlap
    assert _ask(pg_client, host, **{"X-Edge-Key": ASK_KEY}).status_code == 200
    basic = base64.b64encode(
        f"edge:{ASK_KEY}".encode()
    ).decode()  # http://edge:<key>@api/... (Caddy)
    assert _ask(pg_client, host, Authorization=f"Basic {basic}").status_code == 200
    assert _ask(pg_client, host, Authorization="Basic !!!not-base64").status_code == 401
    # the renderer's key is not an edge key
    from tests.site_builder.public_helpers import KEY

    assert _ask(pg_client, host, **_bearer(KEY)).status_code == 401
    assert (
        pg_client.get(f"{ASK}?domain={host}", headers={"Authorization": "Bearer"}).status_code
        == 401
    )


def test_ask_does_not_exist_until_a_key_is_configured_and_ignores_short_keys(
    pg_client, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_DOMAIN_ASK_KEYS", "")
    assert _ask(pg_client, "www.mamakitchen.ng", **_bearer()).status_code == 404
    monkeypatch.setattr(settings, "SITE_DOMAIN_ASK_KEYS", "short-key")
    assert (
        _ask(pg_client, "www.mamakitchen.ng", **{"Authorization": "Bearer short-key"}).status_code
        == 404
    )


def test_repeated_wrong_keys_from_one_address_are_throttled(pg_client, monkeypatch):
    from app.utils import http_rate_limiter as limiters

    async def full(identifier):
        return False

    monkeypatch.setattr(limiters.site_public_auth_fail_limiter, "try_acquire", full)
    r = _ask(
        pg_client, "www.mamakitchen.ng", Authorization="Bearer nope-nope-nope-nope-nope-nope-nope"
    )
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


def test_ask_is_rate_limited_per_caller(pg_client, monkeypatch):
    from app.utils import http_rate_limiter as limiters

    async def full(identifier):
        return False

    monkeypatch.setattr(limiters.site_domain_ask_rate_limiter, "try_acquire", full)
    r = _ask(pg_client, "www.mamakitchen.ng", **_bearer())
    assert r.status_code == 429


# --- the names the edge may hold certificates for -------------------------------------------------------
# The script on the server DELETES the certificate of any name this list stops naming.


CERTIFICATES = "/api/v1/internal/site-domains/certificates"


def _certificates(client, key=ASK_KEY):
    r = client.get(CERTIFICATES, headers=_bearer(key))
    assert r.status_code == 200, r.text
    return r.json()


def test_certificates_does_not_exist_until_a_key_is_configured(pg_client, monkeypatch):
    monkeypatch.setattr(settings, "SITE_DOMAIN_ASK_KEYS", "")
    assert pg_client.get(CERTIFICATES).status_code == 404
    assert pg_client.get(CERTIFICATES, headers=_bearer()).status_code == 404
    monkeypatch.setattr(settings, "SITE_DOMAIN_ASK_KEYS", "short-key")
    assert pg_client.get(CERTIFICATES, headers=_bearer("short-key")).status_code == 404


def test_certificates_needs_the_edge_key(pg_client):
    from tests.site_builder.public_helpers import KEY

    assert pg_client.get(CERTIFICATES).status_code == 401
    wrong = _bearer("wrong-key-wrong-key-wrong-key-wrong-key")
    refused = pg_client.get(CERTIFICATES, headers=wrong)
    assert refused.status_code == 401 and "hostnames" not in refused.json()
    assert pg_client.get(CERTIFICATES, headers=_bearer(KEY)).status_code == 401  # renderer's key
    for key in (ASK_KEY, ASK_KEY2):
        r = pg_client.get(CERTIFICATES, headers=_bearer(key))
        assert r.status_code == 200 and r.json() == {"hostnames": []}
        assert r.headers["cache-control"] == "no-store"


def test_certificates_is_rate_limited_like_ask(pg_client, monkeypatch):
    from app.utils import http_rate_limiter as limiters

    async def full(identifier):
        return False

    monkeypatch.setattr(limiters.site_domain_ask_rate_limiter, "try_acquire", full)
    r = pg_client.get(CERTIFICATES, headers=_bearer())
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


def test_certificates_lists_only_routed_and_serving_names_in_order(
    pg_client, db_session, zone, probe, owner, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_DOMAIN_MAX_PER_TENANT", 20)
    _, _, headers = owner
    site = create_site(pg_client, headers)

    def claim(host):
        return add_domain(pg_client, headers, site["id"], host)

    make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    routed = claim("shop.mamakitchen.ng")  # pending_tls
    publish_proof(zone, routed)
    point_at_us(zone, routed)
    zone.cname_records["secure.mamakitchen.ng"] = [TARGET]  # www is not checked again: not yet seen
    check(pg_client, headers, site["id"], routed["id"])
    claim("claimed.mamakitchen.ng")  # pending_dns
    proven = claim("proven.mamakitchen.ng")  # verified
    publish_proof(zone, proven)
    check(pg_client, headers, site["id"], proven["id"])
    gone = make_active(pg_client, headers, zone, probe, site["id"], "gone.mamakitchen.ng")
    assert "gone.mamakitchen.ng" in _certificates(pg_client)["hostnames"]
    pg_client.delete(domains_url(site["id"], gone["id"]), headers=headers)  # removed

    assert _row(db_session, routed["id"]).status == DomainStatus.PENDING_TLS
    assert _row(db_session, proven["id"]).status == DomainStatus.VERIFIED
    assert _certificates(pg_client) == {"hostnames": ["shop.mamakitchen.ng", "www.mamakitchen.ng"]}


def test_certificates_drops_a_suspended_site_and_a_deactivated_tenant(
    pg_client, db_session, zone, probe
):
    tenant, _, a, site = published_site(pg_client, db_session)
    make_active(pg_client, a, zone, probe, site["id"], "www.mamakitchen.ng")
    takedown.suspend(
        db_session, site["id"], reason="phishing report", admin_id=uuid4(), admin_email="a@x.test"
    )
    assert _certificates(pg_client) == {"hostnames": []}
    takedown.unsuspend(
        db_session, site["id"], reason="resolved", admin_id=uuid4(), admin_email="a@x.test"
    )
    assert _certificates(pg_client) == {"hostnames": ["www.mamakitchen.ng"]}
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    assert _certificates(pg_client) == {"hostnames": []}


def test_certificates_keeps_a_served_name_but_not_a_waiting_one_when_the_plan_is_lost(
    pg_client, db_session, zone, probe, owner
):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    waiting = add_domain(pg_client, headers, site["id"], "shop.mamakitchen.ng")
    publish_proof(zone, waiting)
    point_at_us(zone, waiting)
    check(pg_client, headers, site["id"], waiting["id"])
    assert _certificates(pg_client) == {"hostnames": ["shop.mamakitchen.ng", "www.mamakitchen.ng"]}
    _lose_the_plan(db_session, tenant)
    assert _certificates(pg_client) == {"hostnames": ["www.mamakitchen.ng"]}


def test_certificates_and_may_issue_certificate_agree_in_every_state(pg_client, db_session):
    """Every domain status, on every kind of site, for every kind of tenant. The expected names are
    spelled out here too, so the list and the predicate cannot drift together unnoticed."""
    long_ago = datetime.now(UTC) - timedelta(days=settings.SITE_PLAN_GRACE_DAYS + 1)
    sites = {
        "draft": {"status": SiteStatus.DRAFT},
        "published": {"status": SiteStatus.PUBLISHED},
        "in-grace": {"status": SiteStatus.PUBLISHED, "plan_lapsed_at": datetime.now(UTC)},
        "offline": {"status": SiteStatus.PUBLISHED, "plan_lapsed_at": long_ago},
        "suspended": {"status": SiteStatus.SUSPENDED},
    }
    hosts, expected = [], []
    for tier in ("professional", "lite"):
        for tenant_status in (TenantStatus.ACTIVE, TenantStatus.SUSPENDED):
            tenant = make_tenant(db_session, tier)
            tenant.status = tenant_status
            for kind, values in sites.items():
                site = Site(tenant_id=tenant.id, name="S", slug=f"s-{uuid4().hex[:8]}", **values)
                db_session.add(site)
                db_session.flush()
                for state in DomainStatus:
                    host = (
                        f"{state.value}.{kind}.{tier}.{tenant_status.value}.mamakitchen.ng"
                    ).replace("_", "-")
                    db_session.add(
                        SiteDomain(
                            site_id=site.id,
                            tenant_id=tenant.id,
                            hostname=host,
                            kind=DomainKind.CUSTOM,
                            status=state,
                        )
                    )
                    hosts.append(host)
                    if (
                        tenant_status == TenantStatus.ACTIVE
                        and kind not in ("offline", "suspended")
                        and (
                            state == DomainStatus.ACTIVE
                            or (state == DomainStatus.PENDING_TLS and tier == "professional")
                        )
                    ):
                        expected.append(host)
    # a platform name is never listed, whatever its row says
    db_session.add(
        SiteDomain(
            site_id=site.id,
            tenant_id=tenant.id,
            hostname="mama.sites.test",
            kind=DomainKind.CUSTOM,
            status=DomainStatus.ACTIVE,
        )
    )
    hosts.append("mama.sites.test")
    db_session.commit()
    listed = _certificates(pg_client)["hostnames"]
    assert expected and listed == sorted(expected)
    assert listed == sorted(h for h in hosts if domains.may_issue_certificate(db_session, h))


def test_certificates_is_never_a_short_or_empty_200_when_a_lookup_fails(
    pg_client, db_session, zone, probe, owner, monkeypatch
):
    """The edge would delete the certificates of every name missing from the answer."""
    _, _, headers = owner
    site = create_site(pg_client, headers)
    make_active(pg_client, headers, zone, probe, site["id"], "a.mamakitchen.ng")
    make_active(pg_client, headers, zone, probe, site["id"], "b.mamakitchen.ng")
    real = domains.may_issue_certificate

    def broken(db, host):
        if host == "b.mamakitchen.ng":
            raise RuntimeError("the database went away")
        return real(db, host)

    monkeypatch.setattr(domains, "may_issue_certificate", broken)
    client = TestClient(pg_client.app, raise_server_exceptions=False)
    r = client.get(CERTIFICATES, headers=_bearer())
    assert r.status_code == 500 and "hostnames" not in r.text


# --- the secure. name: its certificate and its check ----------------------------------------------------

WWW, SECURE = "www.mamakitchen.ng", "secure.mamakitchen.ng"


def _secured(client, headers, zone, probe, site_id, *, tls=TLS_OK):
    """`www.` active with the `secure.` record published and seen; `tls` is what the edge answers."""
    domain = make_active(client, headers, zone, probe, site_id, WWW)
    zone.cname_records[SECURE] = [TARGET]
    probe.results[SECURE] = tls
    check(client, headers, site_id, domain["id"])
    return domain


def _due_in(row) -> timedelta:
    due = row.next_check_at
    return (due if due.tzinfo else due.replace(tzinfo=UTC)) - datetime.now(UTC)


def _about(value: timedelta, expected: timedelta) -> bool:
    return abs(value - expected) < timedelta(minutes=1)


def test_the_secure_name_is_listed_only_once_its_record_is_seen(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = make_active(pg_client, headers, zone, probe, site["id"], WWW)
    assert _certificates(pg_client) == {"hostnames": [WWW]}
    assert _ask(pg_client, SECURE, **_bearer()).status_code == 403
    zone.cname_records[SECURE] = [TARGET]
    check(pg_client, headers, site["id"], domain["id"])
    assert _certificates(pg_client) == {"hostnames": [SECURE, WWW]}
    assert _ask(pg_client, SECURE, **_bearer()).status_code == 200
    del zone.cname_records[SECURE]
    check(pg_client, headers, site["id"], domain["id"])
    assert _certificates(pg_client) == {"hostnames": [WWW]}


def test_a_domain_not_yet_active_has_no_certificate_for_its_secure_name(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = add_domain(pg_client, headers, site["id"], WWW)
    publish_proof(zone, domain)
    point_at_us(zone, domain)
    zone.cname_records[SECURE] = [TARGET]
    check(pg_client, headers, site["id"], domain["id"])
    assert _row(db_session, domain["id"]).status == DomainStatus.PENDING_TLS
    assert _certificates(pg_client) == {"hostnames": [WWW]}
    assert not domains.may_issue_certificate(db_session, SECURE)
    assert SECURE not in probe.calls


def test_the_secure_name_stops_with_the_site_and_the_account(pg_client, db_session, zone, probe):
    tenant, _, headers, site = published_site(pg_client, db_session)
    _secured(pg_client, headers, zone, probe, site["id"])
    assert _certificates(pg_client) == {"hostnames": [SECURE, WWW]}
    takedown.suspend(
        db_session, site["id"], reason="phishing report", admin_id=uuid4(), admin_email="a@x.test"
    )
    assert _certificates(pg_client) == {"hostnames": []}
    assert not domains.may_issue_certificate(db_session, SECURE)
    takedown.unsuspend(
        db_session, site["id"], reason="resolved", admin_id=uuid4(), admin_email="a@x.test"
    )
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    assert _certificates(pg_client) == {"hostnames": []}


def test_a_served_secure_name_is_kept_when_the_plan_is_lost(
    pg_client, db_session, zone, probe, owner
):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    _secured(pg_client, headers, zone, probe, site["id"])
    _lose_the_plan(db_session, tenant)
    assert _certificates(pg_client) == {"hostnames": [SECURE, WWW]}


def test_a_secure_name_shared_by_two_sites_follows_the_bare_domains_site(db_session):
    """The certificate answers for the shop the name resolves to, not for whichever row is kindest."""
    rows = {}
    for name, status in (("mamakitchen.ng", SiteStatus.SUSPENDED), (WWW, SiteStatus.PUBLISHED)):
        tenant = make_tenant(db_session, "professional")
        site = Site(tenant_id=tenant.id, name="S", slug=f"s-{uuid4().hex[:8]}", status=status)
        db_session.add(site)
        db_session.flush()
        rows[name] = SiteDomain(
            site_id=site.id,
            tenant_id=tenant.id,
            hostname=name,
            kind=DomainKind.CUSTOM,
            status=DomainStatus.ACTIVE,
            dns_report={"secure": "ok"},
        )
        db_session.add(rows[name])
    db_session.commit()
    assert not domains.may_issue_certificate(db_session, SECURE)
    assert domains.certificate_hostnames(db_session) == [WWW]


def test_the_secure_certificate_is_probed_and_recorded(pg_client, db_session, zone, probe, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(pg_client, headers, zone, probe, site["id"])
    row = _row(db_session, domain["id"])
    assert row.dns_report["secure"] == "ok" and row.dns_report["secure_tls"] == "ok"
    assert probe.calls.count(SECURE) == 1
    assert _about(_due_in(row), timedelta(hours=1))


@pytest.mark.parametrize(
    "answer",
    [
        TlsResult(False, "handshake_failed"),
        TlsResult(False, "certificate_not_valid_for_host"),
        TlsResult(None, "edge_unreachable"),
    ],
)
def test_until_the_secure_certificate_is_served_the_next_check_is_in_five_minutes(
    pg_client, db_session, zone, probe, owner, answer
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(pg_client, headers, zone, probe, site["id"], tls=answer)
    row = _row(db_session, domain["id"])
    assert row.status == DomainStatus.ACTIVE and row.dns_report["secure_tls"] != "ok"
    assert _about(_due_in(row), timedelta(minutes=5))
    assert _certificates(pg_client) == {"hostnames": [SECURE, WWW]}  # the edge must try for it
    probe.results[SECURE] = TLS_OK
    counts = domains.sweep(db_session, now=datetime.now(UTC) + timedelta(minutes=6))
    assert counts["checked"] == 1
    row = _row(db_session, domain["id"])
    assert row.dns_report["secure_tls"] == "ok"
    assert _about(_due_in(row), timedelta(hours=1, minutes=6))  # an hour after that sweep


def test_a_deleted_secure_record_is_noticed_within_the_hour(
    pg_client, db_session, zone, probe, owner
):
    """Carts are sent to the `secure.` name: a day is too long to send them nowhere."""
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(pg_client, headers, zone, probe, site["id"])
    del zone.cname_records[SECURE]
    counts = domains.sweep(db_session, now=datetime.now(UTC) + timedelta(minutes=61))
    assert counts["checked"] == 1
    # one "no record" answer is not believed yet: the certificate stays, and we look again soon
    row = _row(db_session, domain["id"])
    assert row.dns_report["secure"] == "ok" and row.dns_report["secure_tls"] == "ok"
    assert _certificates(pg_client) == {"hostnames": [SECURE, WWW]}
    assert _about(_due_in(row), timedelta(minutes=66))  # five minutes after that sweep
    domains.sweep(db_session, now=datetime.now(UTC) + timedelta(minutes=67))
    row = _row(db_session, domain["id"])
    assert row.dns_report["secure"] == "missing" and "secure_tls" not in row.dns_report
    assert "secure_missed_at" not in row.dns_report
    assert _certificates(pg_client) == {"hostnames": [WWW]}
    assert _about(_due_in(row), timedelta(hours=24, minutes=67))  # a day after that sweep


def test_a_ready_secure_name_whose_check_breaks_backs_off_from_an_hour(
    pg_client, db_session, zone, probe, owner, monkeypatch
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(pg_client, headers, zone, probe, site["id"])

    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(domains, "gather_bounded", broken)
    monkeypatch.setattr(domains, "_undo", lambda db: db.expire_all())
    domains.sweep(db_session, now=datetime.now(UTC) + timedelta(minutes=61))
    row = _row(db_session, domain["id"])
    assert row.check_failures == 1
    assert _about(_due_in(row), timedelta(hours=2, minutes=61))  # two hours after that sweep


def test_a_missing_secure_record_is_not_probed_and_not_hurried(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = make_active(pg_client, headers, zone, probe, site["id"], WWW)
    row = _row(db_session, domain["id"])
    assert row.dns_report["secure"] == "missing" and "secure_tls" not in row.dns_report
    assert SECURE not in probe.calls
    assert _about(_due_in(row), timedelta(hours=24))


def test_removing_the_record_forgets_the_certificate_answer(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(pg_client, headers, zone, probe, site["id"])
    del zone.cname_records[SECURE]
    check(pg_client, headers, site["id"], domain["id"])
    domains.sweep(db_session, now=datetime.now(UTC) + timedelta(minutes=6))
    assert "secure_tls" not in _row(db_session, domain["id"]).dns_report


def test_pressing_check_twice_does_not_count_as_two_misses(
    pg_client, db_session, zone, probe, owner
):
    """An owner moving DNS presses the button again and again: the second look must be later."""
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(pg_client, headers, zone, probe, site["id"])
    del zone.cname_records[SECURE]
    check(pg_client, headers, site["id"], domain["id"])
    first = _row(db_session, domain["id"]).dns_report["secure_missed_at"]
    check(pg_client, headers, site["id"], domain["id"])
    row = _row(db_session, domain["id"])
    assert row.dns_report["secure"] == "ok" and row.dns_report["secure_tls"] == "ok"
    assert row.dns_report["secure_missed_at"] == first
    assert _about(_due_in(row), timedelta(minutes=5))


def test_a_good_answer_forgets_the_earlier_miss(pg_client, db_session, zone, probe, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(pg_client, headers, zone, probe, site["id"])
    del zone.cname_records[SECURE]
    check(pg_client, headers, site["id"], domain["id"])
    assert "secure_missed_at" in _row(db_session, domain["id"]).dns_report
    zone.cname_records[SECURE] = [TARGET]
    check(pg_client, headers, site["id"], domain["id"])
    row = _row(db_session, domain["id"])
    assert "secure_missed_at" not in row.dns_report
    assert _about(_due_in(row), timedelta(hours=1))
    del zone.cname_records[SECURE]
    domains.sweep(db_session, now=datetime.now(UTC) + timedelta(minutes=61))
    assert _row(db_session, domain["id"]).dns_report["secure"] == "ok"  # a first miss again


def test_unbinding_forgets_the_earlier_miss(pg_client, db_session, zone, probe, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(pg_client, headers, zone, probe, site["id"])
    del zone.cname_records[SECURE]
    check(pg_client, headers, site["id"], domain["id"])
    row = _row(db_session, domain["id"])
    assert "secure_missed_at" in row.dns_report
    row.proof_lost_at = datetime.now(UTC) - timedelta(days=30)
    db_session.commit()
    zone.txt_records.clear()
    check(pg_client, headers, site["id"], domain["id"])
    row = _row(db_session, domain["id"])
    assert row.status == DomainStatus.FAILED
    assert not {"secure", "secure_tls", "secure_missed_at"} & set(row.dns_report)


def test_a_secure_name_without_a_certificate_is_dropped_at_the_first_miss(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(
        pg_client, headers, zone, probe, site["id"], tls=TlsResult(False, "handshake_failed")
    )
    del zone.cname_records[SECURE]
    check(pg_client, headers, site["id"], domain["id"])
    row = _row(db_session, domain["id"])
    assert row.dns_report["secure"] == "missing" and "secure_missed_at" not in row.dns_report
    assert _certificates(pg_client) == {"hostnames": [WWW]}


# --- a `secure.` name pointed by address records while our own target cannot be looked up ---------------


class _TargetTrouble(FakeZone):
    """A zone where looking up OUR target fails, wholly or for one address family."""

    def __init__(self, answer, **kwargs):
        super().__init__(**kwargs)
        self.answer = answer

    def addresses(self, name):
        return self.answer if name == TARGET else super().addresses(name)


@pytest.mark.parametrize(
    "target",
    [
        dns_check.Answer(failed=True),
        dns_check.Answer((EDGE_IP,), partial=True),  # one family answered
    ],
)
def test_an_address_we_cannot_compare_is_unknown_not_missing(target):
    zone = _TargetTrouble(target, address_records={SECURE: ["203.0.113.99"]})
    assert dns_check.routing_status(SECURE, zone)[0] == "unknown"
    zone.address_records[SECURE] = [EDGE_IP]  # one of our configured addresses: no doubt
    assert dns_check.routing_status(SECURE, zone)[0] == "ok"
    del zone.address_records[SECURE]  # no record at all is a definite answer whatever our side says
    assert dns_check.routing_status(SECURE, zone)[0] == "missing"


def test_an_address_elsewhere_is_missing_when_the_target_lookup_is_whole():
    zone = _TargetTrouble(dns_check.Answer((EDGE_IP,)), address_records={SECURE: ["203.0.113.99"]})
    assert dns_check.routing_status(SECURE, zone)[0] == "missing"


@pytest.mark.parametrize("broken", ["A", "AAAA"])
def test_the_resolver_says_when_one_address_family_did_not_answer(monkeypatch, broken):
    def lookup(self, name, rdtype):
        if rdtype == broken:
            return dns_check.Answer(failed=True)
        return dns_check.Answer((EDGE_IP,))

    monkeypatch.setattr(dns_check.PublicResolver, "_lookup", lookup)
    answer = dns_check.PublicResolver().addresses(TARGET)
    assert answer.values == (EDGE_IP,) and answer.partial and not answer.failed


def test_a_dns_outage_does_not_take_the_secure_certificate_away(
    pg_client, db_session, zone, probe, owner
):
    """The edge DELETES the certificate of a name the list stops naming: a lookup that failed is not
    evidence that the record is gone."""
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(pg_client, headers, zone, probe, site["id"])
    zone.down = True
    check(pg_client, headers, site["id"], domain["id"])
    row = _row(db_session, domain["id"])
    assert row.dns_report["secure"] == "ok" and row.dns_report["secure_tls"] == "ok"
    assert _certificates(pg_client) == {"hostnames": [SECURE, WWW]}


def test_a_hanging_secure_probe_costs_neither_the_check_nor_the_record(
    pg_client, db_session, zone, probe, owner, monkeypatch
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    released = threading.Event()
    answer = probe.probe

    def slow(host):
        if host == SECURE:
            released.wait(10)  # far past the check budget
        return answer(host)

    monkeypatch.setattr(probe, "probe", slow)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_BUDGET_S", 0.5)
    try:
        domain = _secured(pg_client, headers, zone, probe, site["id"])
    finally:
        released.set()
    row = _row(db_session, domain["id"])
    assert row.status == DomainStatus.ACTIVE and row.check_failures == 0
    assert row.dns_report["secure"] == "ok" and row.dns_report.get("secure_tls") != "ok"
    assert _about(_due_in(row), timedelta(minutes=5))


# --- the periodic sweep ---------------------------------------------------------------------------------


def test_the_sweep_walks_waiting_claims_forward_without_a_click(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    point_at_us(zone, d)
    probe.results["www.mamakitchen.ng"] = TLS_OK
    counts = domains.sweep(db_session)
    assert counts["checked"] == 1 and counts["activated"] == 1
    assert _row(db_session, d["id"]).status == DomainStatus.ACTIVE
    assert domains.sweep(db_session)["checked"] == 0  # checked a moment ago: not due


def test_the_sweep_expires_old_claims_and_does_nothing_in_a_dns_outage(
    pg_client, db_session, zone, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    old = add_domain(pg_client, headers, site["id"], "old.mamakitchen.ng")
    row = _row(db_session, old["id"])
    row.claim_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    live = add_domain(pg_client, headers, site["id"], "live.mamakitchen.ng")
    zone.down = True
    counts = domains.sweep(db_session)
    assert counts["expired"] == 1
    assert _row(db_session, old["id"]).failure_code == "claim_expired"
    assert _row(db_session, live["id"]).status == DomainStatus.PENDING_DNS  # outage: no verdict


def test_the_sweep_stops_serving_a_domain_whose_proof_is_gone(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    zone.txt_records.clear()
    day = timedelta(hours=25)
    later = datetime.now(UTC) + day
    domains.sweep(db_session, now=later)  # the proof goes missing: the clock starts
    assert _row(db_session, d["id"]).proof_lost_at is not None
    domains.sweep(
        db_session, now=later + timedelta(days=settings.SITE_DOMAIN_PROOF_GRACE_DAYS, hours=2)
    )
    assert _row(db_session, d["id"]).status == DomainStatus.FAILED


def test_the_sweep_is_bounded(pg_client, db_session, zone, owner):
    for tenant_no, headers in enumerate((owner[2], new_tenant(db_session)[2])):
        site = create_site(pg_client, headers, name=f"Shop {tenant_no}")
        for i in range(3):
            add_domain(pg_client, headers, site["id"], f"d{tenant_no}-{i}.mamakitchen.ng")
    assert domains.sweep(db_session, batch=4)["checked"] == 4
    assert (
        domains.sweep(db_session, batch=4)["checked"] == 2
    )  # the two not yet visited, oldest first


def test_the_sweep_does_nothing_without_a_cname_target(db_session, monkeypatch):
    monkeypatch.setattr(settings, "SITE_DOMAIN_CNAME_TARGET", "")
    assert domains.sweep(db_session) == {"checked": 0}


# --- the TLS probe -----------------------------------------------------------------------------------


def test_the_tls_probe_only_ever_targets_our_configured_edge(monkeypatch):
    from app.site_builder import tls_probe

    monkeypatch.setattr(settings, "SITE_DOMAIN_TLS_PROBE_ADDRESS", "")
    assert tls_probe.EdgeProbe().probe("www.mamakitchen.ng") == tls_probe.TlsResult(
        None, "not_configured"
    )
    monkeypatch.setattr(settings, "SITE_DOMAIN_TLS_PROBE_ADDRESS", "not-an-address")
    assert tls_probe.EdgeProbe().probe("www.mamakitchen.ng").ok is None
    seen = []
    import socket

    def refuse(address, timeout=None):
        seen.append(address)
        raise ConnectionRefusedError()

    monkeypatch.setattr(settings, "SITE_DOMAIN_TLS_PROBE_ADDRESS", "edge.internal.example:443")
    monkeypatch.setattr(socket, "create_connection", refuse)
    result = tls_probe.EdgeProbe().probe("evil.mamakitchen.ng")
    assert seen == [
        ("edge.internal.example", 443)
    ]  # the tenant's name is only the SNI, never the address
    assert result == tls_probe.TlsResult(None, "edge_unreachable")


# --- review fixes: holds on a lapsed proof, a hold written during a bind, a plan that was lost -------


def _lapse_the_proof(db_session, zone, domain_id):
    zone.txt_records.clear()
    row = _row(db_session, domain_id)
    row.proof_lost_at = datetime.now(UTC) - timedelta(
        days=settings.SITE_DOMAIN_PROOF_GRACE_DAYS, minutes=1
    )
    db_session.commit()


def test_a_domain_that_stops_serving_because_its_proof_lapsed_is_held_like_a_removed_one(
    pg_client, db_session, zone, probe
):
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    d = make_active(pg_client, a, zone, probe, site_a["id"], "www.mamakitchen.ng")
    saved = dict(zone.txt_records)
    zone.txt_records.clear()
    check(pg_client, a, site_a["id"], d["id"])  # the grace period starts
    _lapse_the_proof(db_session, zone, d["id"])
    assert check(pg_client, a, site_a["id"], d["id"])["status"] == "failed"
    hold = db_session.query(SiteRetiredDomain).filter_by(hostname="www.mamakitchen.ng").one()
    assert hold.former_tenant_id == db_session.get(SiteDomain, d["id"]).tenant_id
    # a rival that controls the DNS now cannot take the name over (support decides)
    mine = add_domain(pg_client, b, site_b["id"], "www.mamakitchen.ng")
    publish_proof(zone, mine)
    assert check(pg_client, b, site_b["id"], mine["id"], expect=409)["code"] == "domain_unavailable"
    # the former tenant can come back with its own proof
    zone.txt_records.update(saved)
    assert check(pg_client, a, site_a["id"], d["id"])["status"] == "active"


def test_a_lapsed_proof_on_a_reported_site_is_an_abuse_hold_for_everyone(
    pg_client, db_session, zone, probe
):
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    d = make_active(pg_client, a, zone, probe, site_a["id"], "www.mamakitchen.ng")
    site = db_session.get(Site, site_a["id"])
    db_session.add(
        SiteReport(
            site_id=site.id,
            site_slug=site.slug,
            tenant_id=site.tenant_id,
            reason=ReportReason.PHISHING,
            status=ReportStatus.ACTIONED,
        )
    )
    db_session.commit()
    zone.txt_records.clear()
    check(pg_client, a, site_a["id"], d["id"])
    _lapse_the_proof(db_session, zone, d["id"])
    assert check(pg_client, a, site_a["id"], d["id"])["status"] == "failed"
    assert db_session.query(SiteRetiredDomain).one().abuse_hold is True
    mine = add_domain(pg_client, b, site_b["id"], "www.mamakitchen.ng")
    publish_proof(zone, mine)
    assert check(pg_client, b, site_b["id"], mine["id"], expect=409)["code"] == "domain_unavailable"


def test_a_hold_that_appears_while_the_name_is_being_bound_still_wins(
    pg_client, db_session, zone, probe, monkeypatch
):
    """The removal that frees a name writes its hold in the same transaction, so a rival's bind can
    pass the first hold check, wait on the unique index, and only then see the hold."""
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    d = make_active(pg_client, a, zone, probe, site_a["id"], "www.mamakitchen.ng")
    pg_client.delete(domains_url(site_a["id"], d["id"]), headers=a)
    hold = db_session.query(SiteRetiredDomain).filter_by(hostname="www.mamakitchen.ng").one()
    db_session.delete(hold)  # as if the hold were not committed yet when the first check ran
    db_session.commit()
    real = domains.DomainService._refuse_if_held
    calls = []

    def stale_first_check(self, row, now):
        calls.append(1)
        if len(calls) == 1:
            db_session.add(
                SiteRetiredDomain(hostname=row.hostname, former_tenant_id=uuid4(), abuse_hold=False)
            )
            db_session.flush()
            return None  # the pre-check saw nothing
        return real(self, row, now)

    monkeypatch.setattr(domains.DomainService, "_refuse_if_held", stale_first_check)
    mine = add_domain(pg_client, b, site_b["id"], "www.mamakitchen.ng")
    publish_proof(zone, mine)
    assert check(pg_client, b, site_b["id"], mine["id"], expect=409)["code"] == "domain_unavailable"
    assert len(calls) == 2
    assert _row(db_session, mine["id"]).status == DomainStatus.PENDING_DNS


def _lose_the_plan(db_session, owner_tenant):
    owner_tenant.subscription_tier = "lite"  # a downgrade: Lite has no custom domains
    db_session.commit()


def test_a_tenant_that_lost_the_plan_cannot_finish_connecting_a_domain(
    pg_client, db_session, zone, probe, owner
):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    point_at_us(zone, d)
    _lose_the_plan(db_session, tenant)
    r = pg_client.post(domains_url(site["id"], d["id"], "check"), headers=headers)
    assert r.status_code in (402, 403) and r.json()["code"] == "feature_not_in_plan"
    assert _row(db_session, d["id"]).status == DomainStatus.PENDING_DNS
    assert domains.sweep(db_session)["checked"] == 0  # the sweep leaves it alone too


def test_a_tenant_that_lost_the_plan_gets_no_new_certificate_but_a_served_domain_stays(
    pg_client, db_session, zone, probe, owner
):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    served = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    waiting = add_domain(pg_client, headers, site["id"], "shop.mamakitchen.ng")
    publish_proof(zone, waiting)
    point_at_us(zone, waiting)
    check(pg_client, headers, site["id"], waiting["id"])
    assert _row(db_session, waiting["id"]).status == DomainStatus.PENDING_TLS
    assert _ask(pg_client, "shop.mamakitchen.ng", **_bearer()).status_code == 200
    _lose_the_plan(db_session, tenant)
    assert _ask(pg_client, "shop.mamakitchen.ng", **_bearer()).status_code == 403
    assert _ask(pg_client, served["hostname"], **_bearer()).status_code == 200


def test_without_the_plan_claims_still_expire_and_a_bound_name_whose_proof_is_gone_is_released(
    pg_client, db_session, zone, probe, owner
):
    """Only the forward steps need the plan. A downgraded tenant must not be able to park a name:
    an unproven claim still expires and a bound (verified) name whose proof stays gone is let go."""
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    old = add_domain(pg_client, headers, site["id"], "old.mamakitchen.ng")
    bound = add_domain(pg_client, headers, site["id"], "bound.mamakitchen.ng")
    publish_proof(zone, bound)
    check(pg_client, headers, site["id"], bound["id"])  # verified: the name is bound to this tenant
    assert _row(db_session, bound["id"]).status == DomainStatus.VERIFIED
    _lose_the_plan(db_session, tenant)
    row = _row(db_session, old["id"])
    row.claim_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    zone.txt_records.pop(bound["records"]["proof"]["name"])
    row = _row(db_session, bound["id"])
    row.next_check_at = datetime.now(UTC) - timedelta(hours=1)  # due for the sweep
    row.proof_lost_at = datetime.now(UTC) - timedelta(
        days=settings.SITE_DOMAIN_PROOF_GRACE_DAYS, minutes=1
    )
    db_session.commit()
    counts = domains.sweep(db_session)
    assert counts["expired"] == 1 and counts["failed"] == 1
    assert _row(db_session, old["id"]).failure_code == "claim_expired"
    assert _row(db_session, bound["id"]).failure_code == "proof_lost"


def test_without_the_plan_a_proven_claim_is_not_bound_by_the_sweep_or_a_check(
    pg_client, db_session, zone, probe, owner
):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    point_at_us(zone, d)
    _lose_the_plan(db_session, tenant)
    domains.sweep(db_session)
    r = pg_client.post(domains_url(site["id"], d["id"], "check"), headers=headers)
    assert r.status_code in (402, 403)
    assert _row(db_session, d["id"]).status == DomainStatus.PENDING_DNS  # never bound
    assert probe.calls == []


# --- second review: sweep starvation, abuse holds, finite holds, lock-free checks, small fixes ---------


@pytest.fixture
def soft_undo(monkeypatch, db_session):
    """The test session wraps everything in one outer transaction, so a real rollback would wipe the
    fixtures; the sweep's error path only needs the pending changes dropped."""
    monkeypatch.setattr(domains, "_undo", lambda db: db.expire_all())


def _rival_claim(db, tenant, site, hostname, token) -> SiteDomain:
    row = SiteDomain(
        site_id=site.id,
        tenant_id=tenant.id,
        hostname=hostname,
        kind=DomainKind.CUSTOM,
        status=DomainStatus.PENDING_DNS,
        verification_token=token,
        is_apex=False,
        claim_expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    db.add(row)
    return row


def test_rows_the_name_is_refused_for_cannot_starve_the_sweep(
    pg_client, db_session, zone, probe, owner, soft_undo
):
    """60 claims whose names another account already holds, plus one good claim: the failing rows
    leave the queue (failed / domain_in_use) instead of sitting at its head for ever."""
    tenant, _, headers = owner
    holder, _, _ = new_tenant(db_session)
    site = db_session.query(Site).filter_by(tenant_id=holder.id).first()
    if site is None:
        site = Site(tenant_id=holder.id, name="H", slug=f"holder-{uuid4().hex[:8]}")
        db_session.add(site)
        db_session.flush()
    rival_site = Site(tenant_id=tenant.id, name="R", slug=f"rival-{uuid4().hex[:8]}")
    db_session.add(rival_site)
    db_session.flush()
    good = add_domain(pg_client, headers, rival_site.id, "good.mamakitchen.ng")
    publish_proof(zone, good)
    point_at_us(zone, good)
    probe.results[good["hostname"]] = TLS_OK
    tokens = []
    for i in range(60):
        host = f"n{i}.mamakitchen.ng"
        held = _rival_claim(db_session, holder, site, host, f"holder-token-{i}")
        held.status = DomainStatus.VERIFIED  # the name is bound to the holder
        token = f"rival-token-{i:02d}-{uuid4().hex}"
        _rival_claim(db_session, tenant, rival_site, host, token)
        zone.txt_records[dns_check.proof_name(host)] = [dns_check.proof_value(token)]
        tokens.append(token)
    db_session.commit()
    for _ in range(21):  # 61 claims of one account, 3 a run
        domains.sweep(db_session)
    assert _row(db_session, good["id"]).status == DomainStatus.ACTIVE
    failed = (
        db_session.query(SiteDomain)
        .filter(SiteDomain.tenant_id == tenant.id, SiteDomain.status == DomainStatus.FAILED)
        .all()
    )
    assert len(failed) == 60 and {r.failure_code for r in failed} == {"domain_in_use"}
    view = domains.view(failed[0])
    assert view["next_step"] == "contact_support" and view["failure"]["code"] == "domain_in_use"


def test_a_row_that_keeps_erroring_is_pushed_back_and_does_not_block_the_next(
    pg_client, db_session, zone, probe, owner, monkeypatch, soft_undo
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    bad = add_domain(pg_client, headers, site["id"], "bad.mamakitchen.ng")
    good = add_domain(pg_client, headers, site["id"], "good.mamakitchen.ng")
    publish_proof(zone, good)
    real = domains.DomainService._advance

    def broken(self, row, *a, **kw):
        if row.hostname == "bad.mamakitchen.ng":
            raise RuntimeError("boom")
        return real(self, row, *a, **kw)

    monkeypatch.setattr(domains.DomainService, "_advance", broken)
    before = datetime.now(UTC)
    counts = domains.sweep(db_session)
    assert counts["errors"] == 1 and counts["checked"] == 1
    row = _row(db_session, bad["id"])
    assert row.check_failures == 1
    assert before + 2 * SOON <= _aware_utc(row.next_check_at) <= datetime.now(UTC) + 2 * SOON
    assert _row(db_session, good["id"]).status == DomainStatus.VERIFIED
    assert domains.sweep(db_session)["errors"] == 0  # not due again yet


def _aware_utc(value):
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def test_a_check_that_is_refused_still_counts_for_the_cooldown(
    pg_client, db_session, zone, probe, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_COOLDOWN_S", 60)
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    d = make_active(pg_client, a, zone, probe, site_a["id"], "www.mamakitchen.ng")
    pg_client.delete(domains_url(site_a["id"], d["id"]), headers=a)
    mine = add_domain(pg_client, b, site_b["id"], "www.mamakitchen.ng")
    publish_proof(zone, mine)
    assert check(pg_client, b, site_b["id"], mine["id"], expect=409)["code"] == "domain_unavailable"
    assert check(pg_client, b, site_b["id"], mine["id"], expect=429)["code"] == "check_too_soon"


# abuse and finite holds


def test_an_open_report_alone_does_not_lock_the_owner_out_of_its_own_domain(
    pg_client, db_session, zone, probe
):
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    d = make_active(pg_client, a, zone, probe, site_a["id"], "www.mamakitchen.ng")
    site = db_session.get(Site, site_a["id"])
    db_session.add(
        SiteReport(
            site_id=site.id,
            site_slug=site.slug,
            tenant_id=site.tenant_id,
            reason=ReportReason.PHISHING,
            status=ReportStatus.OPEN,  # anyone can file one
        )
    )
    db_session.commit()
    pg_client.delete(domains_url(site_a["id"], d["id"]), headers=a)
    hold = db_session.query(SiteRetiredDomain).one()
    assert hold.abuse_hold is False  # the ordinary former-tenant hold
    again = add_domain(pg_client, a, site_a["id"], "www.mamakitchen.ng")
    publish_proof(zone, again)
    assert check(pg_client, a, site_a["id"], again["id"])["status"] in (
        "verified",
        "pending_tls",
        "active",
    )
    mine = add_domain(pg_client, b, site_b["id"], "www.mamakitchen.ng")
    publish_proof(zone, mine)  # a rival is still refused
    assert check(pg_client, b, site_b["id"], mine["id"], expect=409)["code"] in (
        "domain_unavailable",
        "domain_in_use",
    )


def test_a_bare_suspension_is_not_an_abuse_hold_but_an_actioned_report_is(
    pg_client, db_session, zone, probe
):
    """A suspension carries only a free-text audit reason (it cannot tell abuse from a non-abuse
    takedown), so by itself it must not lock the owner out of its own name."""
    _, _, a, site = published_site(pg_client, db_session)
    d = make_active(pg_client, a, zone, probe, site["id"], "www.mamakitchen.ng")
    takedown.suspend(
        db_session, site["id"], reason="paused for review", admin_id=uuid4(), admin_email="a@x.test"
    )
    pg_client.delete(domains_url(site["id"], d["id"]), headers=a)
    assert db_session.query(SiteRetiredDomain).one().abuse_hold is False


def test_a_suspension_caused_by_an_actioned_report_is_an_abuse_hold(
    pg_client, db_session, zone, probe
):
    _, _, a, site = published_site(pg_client, db_session)
    d = make_active(pg_client, a, zone, probe, site["id"], "www.mamakitchen.ng")
    row = db_session.get(Site, site["id"])
    db_session.add(
        SiteReport(
            site_id=row.id,
            site_slug=row.slug,
            tenant_id=row.tenant_id,
            reason=ReportReason.PHISHING,
            status=ReportStatus.ACTIONED,
        )
    )
    takedown.suspend(
        db_session, site["id"], reason="phishing report", admin_id=uuid4(), admin_email="a@x.test"
    )
    db_session.commit()
    pg_client.delete(domains_url(site["id"], d["id"]), headers=a)
    assert db_session.query(SiteRetiredDomain).one().abuse_hold is True


def test_the_default_hold_is_finite_and_a_lapsed_proof_hold_ends_even_when_removals_are_permanent():
    assert type(settings).model_fields["SITE_DOMAIN_RETIRE_HOLD_DAYS"].default == 60
    assert type(settings).model_fields["SITE_DOMAIN_LAPSE_HOLD_DAYS"].default == 60


def test_a_lapsed_proof_hold_always_has_an_end_but_a_removal_hold_can_be_permanent(
    pg_client, db_session, zone, probe
):
    a, site_a, b, site_b = _two_tenants_with_the_same_name(pg_client, db_session, zone, probe)
    lapsed = make_active(pg_client, a, zone, probe, site_a["id"], "lapsed.mamakitchen.ng")
    removed = make_active(pg_client, a, zone, probe, site_a["id"], "removed.mamakitchen.ng")
    pg_client.delete(domains_url(site_a["id"], removed["id"]), headers=a)
    zone.txt_records.pop(lapsed["records"]["proof"]["name"])
    check(pg_client, a, site_a["id"], lapsed["id"])
    _lapse_the_proof(db_session, zone, lapsed["id"])
    check(pg_client, a, site_a["id"], lapsed["id"])
    holds = {h.hostname: h for h in db_session.query(SiteRetiredDomain).all()}
    assert holds["removed.mamakitchen.ng"].reserved_until is None  # RETIRE_HOLD_DAYS=0: for good
    until = holds["lapsed.mamakitchen.ng"].reserved_until
    assert until is not None  # the lapse hold ends
    assert _aware_utc(until) > datetime.now(UTC) + timedelta(
        days=settings.SITE_DOMAIN_LAPSE_HOLD_DAYS - 1
    )
    # once it has ended, the next owner can take the name
    holds["lapsed.mamakitchen.ng"].reserved_until = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    mine = add_domain(pg_client, b, site_b["id"], "lapsed.mamakitchen.ng")
    publish_proof(zone, mine)
    assert check(pg_client, b, site_b["id"], mine["id"])["status"] in (
        "verified",
        "pending_tls",
        "active",
    )


def test_two_retirements_of_one_name_merge_instead_of_colliding(pg_client, db_session, zone, probe):
    _, _, a, site = published_site(pg_client, db_session)
    d = make_active(pg_client, a, zone, probe, site["id"], "www.mamakitchen.ng")
    row = _row(db_session, d["id"])
    domains.retire_domain(db_session, row, reported=False)
    domains.retire_domain(db_session, row, reported=True)  # no unique violation
    domains.retire_domain(db_session, row, reported=False)  # and it never gets weaker
    hold = db_session.query(SiteRetiredDomain).populate_existing().one()
    assert hold.abuse_hold is True and hold.reserved_until is None


# checks without locks


class _SlowZone(FakeZone):
    def __init__(self, delay, on_txt=None, **kw):
        super().__init__(**kw)
        self.delay, self.on_txt = delay, on_txt

    def txt(self, name):
        if self.on_txt:
            self.on_txt()
        import time

        time.sleep(self.delay)
        return super().txt(name)


def test_a_slow_resolver_cannot_hold_a_check_past_its_budget(
    pg_client, db_session, owner, monkeypatch
):
    import time

    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_BUDGET_S", 0.5)
    dns_check.set_resolver(_SlowZone(4, address_records={TARGET: [EDGE_IP]}))
    try:
        started = time.monotonic()
        out = check(pg_client, headers, site["id"], d["id"])
        elapsed = time.monotonic() - started
    finally:
        dns_check.set_resolver(None)
    assert elapsed < 3, elapsed
    assert out["status"] == "pending_dns" and out["records"]["proof"]["status"] == "unknown"


def test_a_check_holds_no_row_lock_while_it_waits_for_dns(pg_engine, monkeypatch):
    """Real connections: while the (slow) lookup runs, another connection can lock the same row."""
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    setup = Session(pg_engine)
    tenant = make_tenant(setup, "professional")
    site = Site(tenant_id=tenant.id, name="S", slug=f"nolock-{uuid4().hex[:8]}")
    setup.add(site)
    setup.flush()
    row = SiteDomain(
        site_id=site.id,
        tenant_id=tenant.id,
        hostname="nolock.mamakitchen.ng",
        kind=DomainKind.CUSTOM,
        status=DomainStatus.PENDING_DNS,
        verification_token=uuid4().hex,
        is_apex=False,
        claim_expires_at=datetime.now(UTC) + timedelta(days=3),
    )
    setup.add(row)
    setup.commit()
    ids = (tenant.id, site.id, row.id)
    seen = {}

    def try_to_lock():
        other = Session(pg_engine)
        try:
            other.execute(
                text("SELECT id FROM site_domains WHERE id = :i FOR UPDATE NOWAIT"), {"i": ids[2]}
            )
            seen["lock"] = "free"
        except OperationalError:
            seen["lock"] = "held"
        finally:
            other.rollback()
            other.close()

    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "sites.test")
    monkeypatch.setattr(settings, "SITE_DOMAIN_CNAME_TARGET", TARGET)
    dns_check.set_resolver(_SlowZone(0.2, on_txt=try_to_lock, address_records={TARGET: [EDGE_IP]}))
    session = Session(pg_engine)
    try:
        domains.DomainService(session).check(
            ids[0], ids[1], ids[2], domains.Actor("system"), enforce_cooldown=False
        )
    finally:
        dns_check.set_resolver(None)
        session.close()
        setup.rollback()
        setup.query(Tenant).filter(Tenant.id == tenant.id).delete()
        setup.commit()
        setup.close()
    assert seen["lock"] == "free"


def test_one_tenant_cannot_have_more_checks_in_flight_than_the_limit(
    pg_client, db_session, zone, owner, monkeypatch
):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECKS_IN_FLIGHT_PER_TENANT", 1)
    with domains._admission(tenant.id):
        busy = check(pg_client, headers, site["id"], d["id"], expect=429)
        assert busy["code"] == "check_busy"
    assert check(pg_client, headers, site["id"], d["id"])["status"] == "pending_dns"  # released


def test_a_deactivated_account_cannot_run_a_check(pg_client, db_session, zone, owner):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    r = pg_client.post(domains_url(site["id"], d["id"], "check"), headers=headers)
    assert r.status_code in (401, 402, 403)


def test_the_hostname_check_constraint_refuses_a_trailing_dot_and_stray_characters(
    pg_client, db_session, owner
):
    from sqlalchemy.exc import IntegrityError

    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    for bad in ("www.mamakitchen.ng.", "www.mama kitchen.ng", "-www.mamakitchen.ng", "ww_w.x.ng"):
        with pytest.raises(IntegrityError):
            with db_session.begin_nested():
                db_session.add(
                    SiteDomain(
                        site_id=site["id"],
                        tenant_id=tenant.id,
                        hostname=bad,
                        kind=DomainKind.CUSTOM,
                        status=DomainStatus.PENDING_DNS,
                        verification_token="t",
                    )
                )
                db_session.flush()


def test_the_per_tenant_cap_serialises_on_the_tenant_row(pg_client, db_session, owner, monkeypatch):
    """The add path takes the tenant's row lock before it counts, so parallel adds cannot pass the cap."""
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    statements = []
    from sqlalchemy import event

    engine = db_session.get_bind()

    def spy(conn, cursor, statement, *a):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", spy)
    try:
        add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    finally:
        event.remove(engine, "before_cursor_execute", spy)
    locks = [
        i for i, q in enumerate(statements) if "FROM tenants" in q and "UPDATE" in q and "FOR" in q
    ]
    counts = [i for i, q in enumerate(statements) if "FROM site_domains" in q and "hostname" in q]
    assert locks and counts and min(locks) < min(counts)


# --- third review: timeouts back off, next look follows the new state, lock mode, stale-row race --------


def test_a_check_that_ran_out_of_time_counts_as_a_failure_and_backs_off(
    pg_client, db_session, owner, monkeypatch
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_COOLDOWN_S", 0)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_BUDGET_S", 0.5)
    dns_check.set_resolver(_SlowZone(3))
    try:
        check(pg_client, headers, site["id"], d["id"])
        first = _row(db_session, d["id"])
        assert first.check_failures == 1
        wait_1 = _aware_utc(first.next_check_at) - datetime.now(UTC)
        check(pg_client, headers, site["id"], d["id"])
        second = _row(db_session, d["id"])
        assert second.check_failures == 2
        assert _aware_utc(second.next_check_at) - datetime.now(UTC) > wait_1  # a longer wait
    finally:
        dns_check.set_resolver(None)


def test_a_check_that_runs_to_the_end_resets_the_streak(pg_client, db_session, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    row = _row(db_session, d["id"])
    row.check_failures = 4
    db_session.commit()
    check(pg_client, headers, site["id"], d["id"])
    assert _row(db_session, d["id"]).check_failures == 0


def test_the_next_look_follows_the_state_the_row_moved_to(pg_client, db_session, zone, owner):
    """A claim that has just been verified is polled about once a minute (it is waiting for the
    routing record), not at the slower pace of the state it left."""
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    _age(db_session, d["id"], created=timedelta(hours=3))  # pending_dns: every 10 minutes by now
    publish_proof(zone, d)
    before = datetime.now(UTC)
    out = check(pg_client, headers, site["id"], d["id"])
    assert out["status"] == "verified"
    due = _aware_utc(_row(db_session, d["id"]).next_check_at)
    assert before + SOON <= due <= datetime.now(UTC) + SOON


def test_a_failed_claim_leaves_the_sweep_queue(pg_client, db_session, zone, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    row = _row(db_session, d["id"])
    row.claim_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    domains.sweep(db_session)
    row = _row(db_session, d["id"])
    assert row.status == DomainStatus.FAILED and row.next_check_at is None


def test_the_tenant_cap_lock_does_not_block_unrelated_child_inserts(pg_client, db_session, owner):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    statements = []
    from sqlalchemy import event

    engine = db_session.get_bind()

    def spy(conn, cursor, statement, *a):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", spy)
    try:
        add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    finally:
        event.remove(engine, "before_cursor_execute", spy)
    locks = [q for q in statements if "FROM tenants" in q and "FOR" in q and "UPDATE" in q]
    assert locks and all("FOR NO KEY UPDATE" in q for q in locks), locks


def test_a_row_that_failed_since_the_unlocked_read_does_not_get_the_serving_pass(
    pg_client, db_session, zone, probe, owner, monkeypatch
):
    """The plan gate must use the status of the row as it is LOCKED. Here the unlocked read still
    shows an active domain, but by the time the row is locked it has failed: without the plan it
    must not be re-bound."""
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    _lose_the_plan(db_session, tenant)
    real_get = domains.DomainService.get
    flipped = {}

    def get_then_fail(self, tenant_id, site_id, domain_id, *, for_update=False):
        row = real_get(self, tenant_id, site_id, domain_id, for_update=for_update)
        if not for_update and not flipped:
            flipped["done"] = True
            assert row.status == DomainStatus.ACTIVE  # what the unlocked read saw...
            self.db.execute(
                SiteDomain.__table__.update()
                .where(SiteDomain.id == row.id)
                .values(status=DomainStatus.FAILED, failure_code="proof_lost", is_primary=False)
            )  # ...and a concurrent request failed it before we locked
            self.db.commit()
            self.db.expire_all()
        return row

    monkeypatch.setattr(domains.DomainService, "get", get_then_fail)
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_COOLDOWN_S", 0)
    publish_proof(zone, d)  # the proof is back: a stale "active" view would re-bind it
    point_at_us(zone, d)
    r = pg_client.post(domains_url(site["id"], d["id"], "check"), headers=headers)
    assert r.status_code in (402, 403), r.text
    assert _row(db_session, d["id"]).status == DomainStatus.FAILED  # not re-bound without the plan


# --- how soon the sweep looks again: quick while a claim is new, slower as it ages -----------------------

SOON = timedelta(seconds=50)  # "every minute": short of 60 s, so a once-a-minute cron never skips
MINUTES = {n: timedelta(minutes=n) for n in (5, 10, 30)}


def _claim_aged(now, status, *, created, verified=None, failures=0, report=None) -> SiteDomain:
    return SiteDomain(
        status=status,
        created_at=now - created,
        verified_at=None if verified is None else now - verified,
        check_failures=failures,
        dns_report=report,
    )


def _wait(status, **kwargs) -> timedelta:
    now = datetime.now(UTC)
    return domains._next_check(_claim_aged(now, status, **kwargs), now) - now


def _age(db, domain_id, *, created=None, verified=None) -> None:
    row = _row(db, domain_id)
    if created is not None:
        row.created_at = datetime.now(UTC) - created
    if verified is not None:
        row.verified_at = datetime.now(UTC) - verified
    db.commit()


@pytest.mark.parametrize(
    "age, wait",
    [
        (timedelta(0), SOON),
        (timedelta(minutes=29, seconds=59), SOON),
        (timedelta(minutes=30), MINUTES[5]),
        (timedelta(hours=1, minutes=59), MINUTES[5]),
        (timedelta(hours=2), MINUTES[10]),
        (timedelta(hours=23, minutes=59), MINUTES[10]),
        (timedelta(hours=24), MINUTES[30]),
        (timedelta(days=6), MINUTES[30]),
    ],
)
def test_an_unproven_claim_is_looked_at_less_often_as_it_ages(age, wait):
    assert _wait(DomainStatus.PENDING_DNS, created=age) == wait


@pytest.mark.parametrize("status", [DomainStatus.VERIFIED, DomainStatus.PENDING_TLS])
@pytest.mark.parametrize(
    "age, wait",
    [
        (timedelta(0), SOON),
        (timedelta(minutes=29, seconds=59), SOON),
        (timedelta(minutes=30), MINUTES[5]),
        (timedelta(days=30), MINUTES[5]),
    ],
)
def test_a_proven_claim_ages_from_the_proof_not_from_when_it_was_added(status, age, wait):
    assert _wait(status, created=timedelta(days=60), verified=age) == wait
    assert _wait(status, created=age) == wait  # no `verified_at`: the claim's own age


def test_a_young_claim_that_keeps_failing_still_doubles_up_to_a_day():
    young = {"created": timedelta(minutes=1)}
    for failures in (1, 2, 3):
        assert _wait(DomainStatus.PENDING_DNS, failures=failures, **young) == SOON * 2**failures
    old = {"created": timedelta(days=3)}
    assert _wait(DomainStatus.PENDING_DNS, failures=1, **old) == timedelta(hours=1)
    assert _wait(DomainStatus.PENDING_DNS, failures=20, **old) == timedelta(days=1)


@pytest.mark.parametrize("age", [timedelta(0), timedelta(days=90)])
def test_how_often_an_active_domain_is_looked_at_does_not_depend_on_its_age(age):
    assert _wait(DomainStatus.ACTIVE, created=age, verified=age) == timedelta(hours=24)
    ready = {"secure": "ok", "secure_tls": "ok"}
    assert _wait(DomainStatus.ACTIVE, created=age, report=ready) == timedelta(hours=1)
    assert domains._next_check(SiteDomain(status=DomainStatus.FAILED), datetime.now(UTC)) is None


@pytest.fixture
def aged_claim(pg_client, db_session, zone, owner):
    """An unproven claim added three hours ago: looked at every 10 minutes."""
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    _age(db_session, d["id"], created=timedelta(hours=3))
    return SimpleNamespace(id=d["id"], ids=(tenant.id, site["id"], d["id"]))


def test_a_check_paces_the_next_look_by_age_before_and_after_the_lookups(
    db_session, aged_claim, monkeypatch
):
    real, stamped = domains.gather_bounded, []
    now = datetime.now(UTC)

    def spy(slot, forward):
        stamped.append(_aware_utc(_row(db_session, aged_claim.id).next_check_at))
        return real(slot, forward)

    monkeypatch.setattr(domains, "gather_bounded", spy)
    domains.DomainService(db_session).check(
        *aged_claim.ids, domains.Actor("system"), now=now, enforce_cooldown=False
    )
    assert stamped == [now + MINUTES[10]]
    assert _aware_utc(_row(db_session, aged_claim.id).next_check_at) == now + MINUTES[10]


def test_the_sweep_paces_the_next_look_by_age_before_and_after_the_lookups(
    db_session, aged_claim, monkeypatch
):
    real, stamped = domains.gather_bounded, []
    now = datetime.now(UTC)

    def spy(slot, forward):
        stamped.append(_aware_utc(_row(db_session, aged_claim.id).next_check_at))
        return real(slot, forward)

    monkeypatch.setattr(domains, "gather_bounded", spy)
    assert domains.sweep(db_session, now=now)["checked"] == 1
    assert stamped == [now + MINUTES[10]]
    assert _aware_utc(_row(db_session, aged_claim.id).next_check_at) == now + MINUTES[10]


def test_the_sweep_back_off_doubles_the_interval_for_the_age(
    db_session, aged_claim, monkeypatch, soft_undo
):
    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(domains, "gather_bounded", broken)
    now = datetime.now(UTC)
    assert domains.sweep(db_session, now=now)["errors"] == 1
    assert _aware_utc(_row(db_session, aged_claim.id).next_check_at) == now + 2 * MINUTES[10]


def test_a_sweep_out_of_time_leaves_the_rest_due_and_untouched(
    pg_client, db_session, zone, owner, monkeypatch
):
    ids = []  # two accounts, so the per-account limit is not what stops the run
    for tenant_no, (headers, claims) in enumerate(((owner[2], 3), (new_tenant(db_session)[2], 2))):
        site = create_site(pg_client, headers, name=f"Shop {tenant_no}")
        ids += [
            add_domain(pg_client, headers, site["id"], f"d{tenant_no}-{i}.mamakitchen.ng")["id"]
            for i in range(claims)
        ]
    clock = {"now": 1000.0}
    real = domains.gather_bounded

    def fifteen_seconds(slot, forward):
        clock["now"] += 15
        return real(slot, forward)

    monkeypatch.setattr(domains, "time", SimpleNamespace(monotonic=lambda: clock["now"]))
    monkeypatch.setattr(domains, "gather_bounded", fifteen_seconds)
    assert domains.sweep(db_session)["checked"] == 3  # started at 0 s, 15 s and 30 s; not at 45 s
    left = [r for r in (_row(db_session, i) for i in ids) if r.last_checked_at is None]
    assert len(left) == 2
    for i in (r.id for r in left):
        row = _row(db_session, i)
        assert row.next_check_at is None and not row.check_count and not row.check_failures
    assert domains.sweep(db_session)["checked"] == 2  # the next run takes exactly those
    assert [_row(db_session, i).check_count for i in ids] == [1] * 5


def test_the_domain_sweep_runs_every_minute():
    from app.workers.site_builder import WorkerSettings

    (job,) = [j for j in WorkerSettings.cron_jobs if j.name == "cron:sweep_site_domains"]
    assert job.minute == set(range(60)) and job.second == 0


def test_a_look_by_the_sweep_starts_the_check_cooldown(db_session, aged_claim, monkeypatch):
    """The sweep stamps `last_checked_at` too, so "Check now" just after it is told to wait."""
    monkeypatch.setattr(settings, "SITE_DOMAIN_CHECK_COOLDOWN_S", 10)
    assert domains.sweep(db_session)["checked"] == 1
    with pytest.raises(SiteError) as refused:
        domains.DomainService(db_session).check(*aged_claim.ids, domains.Actor("system"))
    assert refused.value.code == "check_too_soon"


# --- the securing wait is paced from the routing record, however late it was added --------------------


@pytest.mark.parametrize(
    "routed, wait",
    [(timedelta(minutes=29), SOON), (timedelta(minutes=30), MINUTES[5])],
)
def test_the_certificate_wait_ages_from_when_the_name_was_routed(routed, wait):
    report = {"routed_at": (datetime.now(UTC) - routed).isoformat()}
    old = {"created": timedelta(days=9), "verified": timedelta(days=8)}
    assert _wait(DomainStatus.PENDING_TLS, report=report, **old) == wait


def test_only_the_certificate_wait_is_paced_from_the_routing_record():
    report = {"routed_at": datetime.now(UTC).isoformat()}
    old = {"created": timedelta(days=9), "verified": timedelta(days=8)}
    assert _wait(DomainStatus.VERIFIED, report=report, **old) == MINUTES[5]
    assert _wait(DomainStatus.PENDING_DNS, report=report, **old) == MINUTES[30]


def test_a_routing_record_added_late_is_still_followed_every_minute(
    pg_client, db_session, zone, probe, owner
):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    out = check(pg_client, headers, site["id"], d["id"])
    assert out["status"] == "verified" and out["routed_at"] is None
    _age(db_session, d["id"], created=timedelta(days=2), verified=timedelta(days=2))

    point_at_us(zone, d)  # the certificate is not there yet
    routed = datetime.now(UTC)
    assert domains.sweep(db_session, now=routed + timedelta(minutes=6))["checked"] == 1
    row = _row(db_session, d["id"])
    assert row.status == DomainStatus.PENDING_TLS
    assert datetime.fromisoformat(row.dns_report["routed_at"]) == routed + timedelta(minutes=6)
    assert _aware_utc(row.next_check_at) == routed + timedelta(minutes=6) + SOON

    later = routed + timedelta(minutes=7)
    domains.sweep(db_session, now=later)  # still waiting: the moment is not moved
    row = _row(db_session, d["id"])
    assert datetime.fromisoformat(row.dns_report["routed_at"]) == routed + timedelta(minutes=6)
    assert _aware_utc(row.next_check_at) == later + SOON
    assert domains.view(row)["routed_at"] == row.dns_report["routed_at"]

    probe.results[d["hostname"]] = TLS_OK
    served = domains.DomainService(db_session).check(
        tenant.id,
        site["id"],
        d["id"],
        domains.Actor("system"),
        now=later + timedelta(minutes=1),
        enforce_cooldown=False,
    )
    assert served.status == DomainStatus.ACTIVE
    assert datetime.fromisoformat(domains.view(served)["routed_at"]) == routed + timedelta(
        minutes=6
    )


def test_the_routing_moment_is_forgotten_with_the_binding_and_recorded_afresh(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    first = d["routed_at"]  # straight to active in one check: recorded on the way
    assert first is not None
    row = _row(db_session, d["id"])
    row.proof_lost_at = datetime.now(UTC) - timedelta(days=30)
    db_session.commit()
    zone.txt_records.clear()
    out = check(pg_client, headers, site["id"], d["id"])
    assert out["status"] == "failed" and out["routed_at"] is None
    assert "routed_at" not in _row(db_session, d["id"]).dns_report

    publish_proof(zone, d)
    probe.results.clear()
    out = check(pg_client, headers, site["id"], d["id"])
    assert out["status"] == "pending_tls"
    assert datetime.fromisoformat(out["routed_at"]) > datetime.fromisoformat(first)


@pytest.mark.parametrize(
    "status, shown",
    [
        (DomainStatus.PENDING_DNS, False),
        (DomainStatus.VERIFIED, False),
        (DomainStatus.PENDING_TLS, True),
        (DomainStatus.ACTIVE, True),
        (DomainStatus.FAILED, False),
    ],
)
def test_routed_at_is_shown_only_while_it_means_something(status, shown):
    moment = "2026-12-31T12:00:00+00:00"
    row = SiteDomain(
        hostname="www.mamakitchen.ng",
        status=status,
        is_apex=False,
        dns_report={"routed_at": moment},
    )
    assert domains.view(row)["routed_at"] == (moment if shown else None)


# --- a lookup nobody answers must back off, and one account must not use up a run --------------------


class _SilentProof(FakeZone):
    """The proof lookup goes unanswered (within the check's budget); everything else answers."""

    def txt(self, name):
        return dns_check.Answer(failed=True)


def test_an_unanswered_proof_lookup_backs_off_and_decides_nothing(
    pg_client, db_session, zone, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    dns_check.set_resolver(_SilentProof(address_records={TARGET: [EDGE_IP]}))
    for failures in (1, 2):
        before = datetime.now(UTC)
        out = check(pg_client, headers, site["id"], d["id"])
        row = _row(db_session, d["id"])
        assert out["status"] == "pending_dns" and out["records"]["proof"]["status"] == "unknown"
        assert row.check_failures == failures and row.proof_lost_at is None
        assert _aware_utc(row.next_check_at) >= before + SOON * 2**failures
    dns_check.set_resolver(zone)
    check(pg_client, headers, site["id"], d["id"])
    assert _row(db_session, d["id"]).check_failures == 0  # answered again


def test_an_unanswered_proof_lookup_backs_off_a_proven_claim_too(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    point_at_us(zone, d)
    check(pg_client, headers, site["id"], d["id"])
    silent = _SilentProof(address_records={TARGET: [EDGE_IP]}, cname_records=zone.cname_records)
    dns_check.set_resolver(silent)
    out = check(pg_client, headers, site["id"], d["id"])
    assert out["status"] == "pending_tls"
    assert _row(db_session, d["id"]).check_failures == 1

    probe.results[d["hostname"]] = TLS_OK  # it can still finish: then it keeps a serving pace
    out = check(pg_client, headers, site["id"], d["id"])
    assert out["status"] == "active" and _row(db_session, d["id"]).check_failures == 0


def test_an_unanswered_proof_lookup_does_not_put_off_a_serving_secure_name(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    domain = _secured(
        pg_client, headers, zone, probe, site["id"], tls=TlsResult(False, "handshake_failed")
    )
    dns_check.set_resolver(
        _SilentProof(address_records={TARGET: [EDGE_IP]}, cname_records=zone.cname_records)
    )
    check(pg_client, headers, site["id"], domain["id"])
    row = _row(db_session, domain["id"])
    assert row.status == DomainStatus.ACTIVE and row.check_failures == 0
    assert _about(_due_in(row), timedelta(minutes=5))


def test_one_account_gets_three_rows_a_run_and_does_not_crowd_out_the_others(
    pg_client, db_session, zone, owner
):
    now = datetime.now(UTC)
    claims = []
    for tenant_no, (headers, count, overdue) in enumerate(
        ((owner[2], 5, 10), (new_tenant(db_session)[2], 2, 1))
    ):
        site = create_site(pg_client, headers, name=f"Shop {tenant_no}")
        ids = []
        for i in range(count):
            host = f"d{tenant_no}-{i}.mamakitchen.ng"
            ids.append(add_domain(pg_client, headers, site["id"], host)["id"])
            row = _row(db_session, ids[-1])
            row.next_check_at = now - timedelta(minutes=overdue)
            db_session.commit()
        claims.append(ids)
    many, few = claims

    # the first account's rows are all the longest overdue, and 4 of them would fill this batch
    assert domains.sweep(db_session, now=now, batch=4)["checked"] == 4
    skipped = [r for r in (_row(db_session, i) for i in many) if r.last_checked_at is None]
    assert len(skipped) == 2
    for row in skipped:
        assert not row.check_count and not row.check_failures
        assert _aware_utc(row.next_check_at) == now - timedelta(minutes=10)
    assert sum(_row(db_session, i).check_count or 0 for i in few) == 1
    assert domains.sweep(db_session, now=now)["checked"] == 3  # the 2 skipped and the other 1


class _SilentRouting(FakeZone):
    """The proof answers; the lookups of the owner's own name go unanswered."""

    def cname(self, name):
        return super().cname(name) if name == TARGET else dns_check.Answer(failed=True)

    def addresses(self, name):
        return super().addresses(name) if name == TARGET else dns_check.Answer(failed=True)


def _silent_routing(zone) -> None:
    dns_check.set_resolver(
        _SilentRouting(txt_records=zone.txt_records, address_records={TARGET: [EDGE_IP]})
    )


def test_an_unanswered_routing_lookup_backs_off_a_claim_and_decides_nothing(
    pg_client, db_session, zone, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = add_domain(pg_client, headers, site["id"], "www.mamakitchen.ng")
    publish_proof(zone, d)
    _silent_routing(zone)
    for failures in (1, 2):
        before = datetime.now(UTC)
        out = check(pg_client, headers, site["id"], d["id"])
        row = _row(db_session, d["id"])
        assert out["status"] == "verified" and out["records"]["routing"]["status"] == "unknown"
        assert row.check_failures == failures and out["routed_at"] is None
        assert _aware_utc(row.next_check_at) >= before + SOON * 2**failures
    dns_check.set_resolver(zone)
    check(pg_client, headers, site["id"], d["id"])  # "no record" is an answer
    assert _row(db_session, d["id"]).check_failures == 0


def test_an_unanswered_routing_lookup_leaves_a_serving_domain_as_it_was(
    pg_client, db_session, zone, probe, owner
):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    d = make_active(pg_client, headers, zone, probe, site["id"], "www.mamakitchen.ng")
    _silent_routing(zone)
    out = check(pg_client, headers, site["id"], d["id"])
    row = _row(db_session, d["id"])
    assert out["status"] == "active" and out["records"]["routing"]["status"] == "unknown"
    assert row.check_failures == 0 and _about(_due_in(row), timedelta(hours=24))
