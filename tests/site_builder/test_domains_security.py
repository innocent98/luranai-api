"""Custom domains: takeover, dangling records, races, holds, takedown and the TLS ask endpoint."""

import base64
import threading
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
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
from tests.entitlements.helpers import make_tenant
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.domain_helpers import (  # noqa: F401  (fixtures)
    ASK,
    ASK_KEY,
    ASK_KEY2,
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
            status=ReportStatus.OPEN,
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


def test_the_sweep_is_bounded(pg_client, db_session, zone, owner, monkeypatch):
    _, _, headers = owner
    monkeypatch.setattr(settings, "SITE_DOMAIN_MAX_PER_TENANT", 20)
    site = create_site(pg_client, headers)
    for i in range(6):
        add_domain(pg_client, headers, site["id"], f"d{i}.mamakitchen.ng")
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
            status=ReportStatus.OPEN,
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
    row.last_checked_at = datetime.now(UTC) - timedelta(hours=1)  # due for the sweep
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
