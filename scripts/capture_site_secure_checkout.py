"""Capture REAL responses of the secure checkout address against the app RUNNING on localhost.

Writes docs/fe-integration-captures/site-secure-checkout/. The secure-address sections of
docs/fe-integration-guide-site-payments.md are copied from these files; re-run to re-derive.

    DATABASE_URL=<empty, migrated, LOCAL database> REDIS_URL=<spare local db> \
        python scripts/capture_site_secure_checkout.py

The script starts the API itself (uvicorn, one port on 127.0.0.1) and stops it at the end.

NOT LIVE, and said so wherever it matters: Paystack (an `httpx.MockTransport` shaped like its documented
answers, `tests/site_builder/commerce_helpers.FakePaystack`: no request leaves the machine), DNS and the
certificate probe (`FakeZone` / `FakeProbe`). No renderer is called. Every name, email and key is a
placeholder, and ids, references and tokens are replaced by numbered placeholders before writing.
"""

import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

for _name in ("DATABASE_URL", "REDIS_URL"):
    if urlsplit(os.environ.get(_name, "")).hostname not in ("127.0.0.1", "localhost"):
        sys.exit(f"{_name} must point at a throwaway local server")

from app.core.config import settings  # noqa: E402
from scripts._capture_local import isolate  # noqa: E402

isolate(settings)
RENDERER_KEY = "local-capture-renderer-key-" + "0" * 16
EDGE_KEY = "local-capture-edge-key-" + "0" * 20
BASE = "sites.example.test"
TARGET = "cname.sites.example.test"
EDGE_IP = "203.0.113.10"
for _key, _value in {
    "SITE_BUILDER_ENABLED": True,
    "SITES_BASE_DOMAIN": BASE,
    "SITE_RENDERER_KEYS": RENDERER_KEY,
    "SITE_DOMAIN_CNAME_TARGET": TARGET,
    "SITE_DOMAIN_EDGE_IPS": EDGE_IP,
    "SITE_DOMAIN_ASK_KEYS": EDGE_KEY,
    "SITE_DOMAIN_CHECK_COOLDOWN_S": 0,
    "SITE_CHECKOUT_RETURN_MIN_INTERVAL_S": 0,
    "SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN": "",
}.items():
    setattr(settings, _key, _value)

import uvicorn  # noqa: E402

from app.main import app  # noqa: E402
from app.site_builder import dns_check, payments, tls_probe  # noqa: E402
from tests.site_builder.commerce_helpers import (  # noqa: E402
    BUYER,
    PUBLIC,
    SECRET,
    FakePaystack,
    make_offering,
)

OUT = ROOT / "docs" / "fe-integration-captures" / "site-secure-checkout"
FIXTURE = ROOT / "tests" / "site_builder" / "fixtures" / "generated" / "glow-salon.json"
PORT = int(os.environ.get("CAPTURE_PORT", "8611"))
API = f"http://127.0.0.1:{PORT}"
PASSWORD = "Throwaway-Passw0rd!-local"
S = "/api/v1/sites"
P = "/api/v1/public/sites"

paystack = FakePaystack()
payments.TRANSPORT = httpx.MockTransport(paystack)
zone = dns_check.FakeZone(address_records={TARGET: [EDGE_IP]})
dns_check.set_resolver(zone)
probe = tls_probe.FakeProbe()
tls_probe.set_probe(probe)
TLS_OK = tls_probe.TlsResult(True, "certificate_served")

http = httpx.Client(timeout=60, base_url=API)

# --- writing ---------------------------------------------------------------------------------------------

_PATTERNS = (
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"),
     lambda n: f"00000000-0000-4000-8000-{n:012d}"),  # fmt: skip
    (re.compile(r"\blo-[0-9a-f]{32}\b"), lambda n: f"lo-{n:032d}"),
    (re.compile(r"(?<=luran-site-verify=)[A-Za-z0-9_-]{8,}"), lambda n: f"PLACEHOLDER-TOKEN-{n}"),
    (re.compile(r"(?<=checkout\.paystack\.com/)[0-9a-z]{8}\b"), lambda n: f"mock-{n}"),
)
_seen: dict[str, str] = {}
_counts = [0] * len(_PATTERNS)


def _scrub(text: str) -> str:
    for index, (pattern, shown) in enumerate(_PATTERNS):

        def swap(match, index=index, shown=shown):
            real = match.group(0)
            if real not in _seen:
                _counts[index] += 1
                _seen[real] = shown(_counts[index])
            return _seen[real]

        text = pattern.sub(swap, text)
    return text


def write(name: str, doc: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    text = _scrub(json.dumps(doc, indent=2, ensure_ascii=False))
    (OUT / f"{name}.json").write_text(text + "\n")
    print(name, doc.get("status", ""), flush=True)


def call(method, path, *, host=None, token=None, ip=None, edge=False, body=None, extra=None):
    """One request to the running app. Returns the response and the request as it is to be shown."""
    headers, shown = {}, {}
    if token:
        headers["Authorization"], shown["Authorization"] = (
            f"Bearer {token}",
            "Bearer <tenant admin token>",
        )
    if ip:
        headers |= {"X-Renderer-Key": RENDERER_KEY, "X-Luran-Client-Ip": ip}
        shown |= {"X-Renderer-Key": "<renderer key>", "X-Luran-Client-Ip": "<visitor ip>"}
    if edge:
        headers["X-Edge-Key"], shown["X-Edge-Key"] = EDGE_KEY, "<edge key>"
    for key, value in (extra or {}).items():
        headers[key] = value
        shown[key] = "<a fresh UUID per cart>" if key == "Idempotency-Key" else value
    response = http.request(method, path, headers=headers, json=body)
    return response, {"method": method, "url": path, "headers": shown, "body": body}


def rec(name, method, path, *, note=None, expect=None, trim=None, **kw):
    response, request = call(method, path, **kw)
    if expect is not None:
        assert response.status_code == expect, (name, response.status_code, response.text)
    try:
        payload = response.json() if response.content else None
    except ValueError:
        payload = response.text
    keep = ("content-type", "cache-control", "retry-after", "idempotent-replayed")
    doc = {
        "request": request,
        "status": response.status_code,
        "response_headers": {k: v for k, v in response.headers.items() if k in keep},
        "response": trim(payload) if trim else payload,
    }
    if note:
        doc["note"] = note
    write(name, doc)
    return response


_ip = [20]


def visitor() -> str:
    _ip[0] += 1
    return f"203.0.113.{_ip[0]}"


def callback(name: str) -> None:
    """What the backend sent the (mock) Paystack as the place to return the buyer to."""
    sent = paystack.calls_to("/transaction/initialize")[-1]["json"]
    write(
        name,
        {
            "note": "Read from the request the backend sent to the MOCK Paystack; cut to callback_url "
            "and currency. The redirect by the real Paystack is NOT LIVE.",
            "paystack_initialize_request": {
                "callback_url": sent["callback_url"],
                "amount": sent["amount"],
                "currency": sent["currency"],
            },
        },
    )


def age_first_miss(domain_id: str) -> None:
    """Stand in for the wait: move the first "no record" answer back past the gap a second needs."""
    from app.db.models.site import SiteDomain
    from app.db.session import SessionLocal
    from app.site_builder.domains import SECURE_TLS_RECHECK

    with SessionLocal() as s:
        row = s.get(SiteDomain, uuid.UUID(domain_id))
        first = datetime.fromisoformat(row.dns_report["secure_missed_at"])
        earlier = first - SECURE_TLS_RECHECK - timedelta(minutes=1)
        row.dns_report = {**row.dns_report, "secure_missed_at": earlier.isoformat()}
        s.commit()


# --- setting up ------------------------------------------------------------------------------------------


def flush_limits() -> None:
    """Only the HTTP rate-limit keys of the local Redis, so a rerun is not refused."""
    import redis

    client = redis.Redis.from_url(os.environ["REDIS_URL"])
    for key in client.scan_iter("http_*"):
        client.delete(key)


def make_tenant(tag: str):
    from sqlalchemy import select

    from app.db.models.tenant import Tenant
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.schemas.tenant import TenantCreate
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService
    from app.services.subscription_service import SubscriptionService
    from app.services.tenant_service import TenantService

    with SessionLocal() as s:
        tenant = TenantService(s).create_tenant(
            TenantCreate(name=f"sc_{tag}_{uuid.uuid4().hex[:6]}", display_name=f"Acme {tag} Co")
        )
        email = f"owner-{tag}-{uuid.uuid4().hex[:6]}@example.com"
        AuthService(s).create_user(
            UserCreate(
                email=email,
                full_name=f"{tag} Owner",
                role=UserRole.TENANT_ADMIN,
                password=PASSWORD,
                tenant_id=tenant.id,
            )
        )
        tenant_id = tenant.id
        s.commit()
        row = s.execute(select(Tenant).where(Tenant.id == tenant_id)).scalar_one()
        SubscriptionService(s)._update_capabilities_for_tier(row.id, "professional")
        row.subscription_tier = "professional"
        row.subscription_status = "active"
        s.commit()
    flush_limits()
    login = http.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    login.raise_for_status()
    return tenant_id, login.json()["access_token"]


def create_site(token: str, name: str) -> dict:
    r = http.post(S, json={"name": name}, headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return r.json()["data"]


def publish(tenant_id, token: str, name: str) -> dict:
    from app.db.models.site import VersionAuthor, VersionSource
    from app.db.session import SessionLocal
    from app.site_builder.contract import migrate_to_latest
    from app.site_builder.service import SiteService

    site = create_site(token, name)
    spec, _from, error = migrate_to_latest(json.loads(FIXTURE.read_text()))
    assert error is None
    with SessionLocal() as s:
        SiteService(s).create_version(
            tenant_id,
            uuid.UUID(site["id"]),
            spec,
            author_type=VersionAuthor.AI,
            source=VersionSource.GENERATE,
        )
        s.commit()
    r = http.post(f"{S}/{site['id']}/publish", headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return r.json()["data"]


def offering(tenant_id, name: str, price: int):
    from app.db.session import SessionLocal

    with SessionLocal() as s:
        return str(make_offering(s, type("T", (), {"id": tenant_id}), name=name, price=price).id)


def set_price(offering_id: str, price: int) -> None:
    from app.db.models.offering import Offering
    from app.db.session import SessionLocal

    with SessionLocal() as s:
        s.get(Offering, uuid.UUID(offering_id)).price = price
        s.commit()


def seed_plans() -> None:
    from app.db.session import SessionLocal
    from scripts.seed_data import create_subscription_plans

    with SessionLocal() as s:
        create_subscription_plans(s)
        s.commit()


def keys(token: str) -> None:
    r = http.put(
        "/api/v1/site-payments",
        json={"public_key": PUBLIC, "secret_key": SECRET},
        headers={"Authorization": f"Bearer {token}"},
    )
    r.raise_for_status()


def cart(offering_id: str, qty: int = 2, **expected) -> dict:
    return {"items": [{"offering_id": offering_id, "qty": qty}], "buyer": BUYER, **expected}


def secure_record(domain_reply: httpx.Response) -> dict:
    return domain_reply.json()["data"]["records"]["secure"]


def add_domain(token, site_id, hostname) -> dict:
    r = http.post(
        f"{S}/{site_id}/domains",
        json={"hostname": hostname},
        headers={"Authorization": f"Bearer {token}"},
    )
    r.raise_for_status()
    return r.json()["data"]


def check_domain(token, site_id, domain_id) -> dict:
    r = http.post(
        f"{S}/{site_id}/domains/{domain_id}/check", headers={"Authorization": f"Bearer {token}"}
    )
    r.raise_for_status()
    return r.json()["data"]


def prove(domain: dict) -> None:
    proof = domain["records"]["proof"]
    zone.txt_records.setdefault(proof["name"], []).append(proof["value"])


# --- scenarios -------------------------------------------------------------------------------------------


def checkout_scenarios(tenant, token, site, rice) -> str:
    """Config, secure-host lookup, checkout, the price check and the return page. Returns a reference."""
    public = f"{site['slug']}.{BASE}"
    secure = f"{site['slug']}--secure.{BASE}"
    config, checkout = f"{P}/{public}/checkout/config", f"{P}/{secure}/checkout"

    rec("01-config-no-keys", "GET", config, ip=visitor(), expect=200)
    keys(token)
    rec("02-config-enabled", "GET", config, ip=visitor(), expect=200)
    rec(
        "03-config-asked-for-the-secure-host-404",
        "GET",
        f"{P}/{secure}/checkout/config",
        ip=visitor(),
        expect=404,
    )

    lookup = f"{P}/secure-host?host="
    rec("04-secure-host-published", "GET", lookup + secure, ip=visitor(), expect=200)
    draft = create_site(token, "Mama Nkechi Events")
    rec(
        "05-secure-host-offline",
        "GET",
        f"{lookup}{draft['slug']}--secure.{BASE}",
        ip=visitor(),
        expect=200,
        note="A site that was never published.",
    )
    rec("06-secure-host-of-a-public-host-404", "GET", lookup + public, ip=visitor(), expect=404)
    rec(
        "07-checkout-on-an-unpublished-site-404",
        "POST",
        f"{P}/{draft['slug']}--secure.{BASE}/checkout",
        body=cart(rice),
        ip=visitor(),
        expect=404,
    )

    seen = {"expected_total_minor": 500000, "expected_currency": "NGN"}
    ok = rec(
        "10-checkout-201",
        "POST",
        checkout,
        body=cart(rice, **seen),
        ip=visitor(),
        expect=201,
        note="Paystack is a mock: the authorization_url is a placeholder.",
    )
    callback("10a-callback-url-platform-secure-host")
    reference = ok.json()["reference"]
    rec(
        "11-checkout-on-the-public-host-404",
        "POST",
        f"{P}/{public}/checkout",
        body=cart(rice),
        ip=visitor(),
        expect=404,
    )

    set_price(rice, 3000)
    rec(
        "12-price-changed-total-409",
        "POST",
        checkout,
        body=cart(rice, **seen),
        ip=visitor(),
        expect=409,
        note="The owner raised the price from 2,500 to 3,000 after the buyer's page was drawn.",
    )
    set_price(rice, 2500)
    rec(
        "13-price-changed-currency-409",
        "POST",
        checkout,
        body=cart(rice, expected_total_minor=500000, expected_currency="USD"),
        ip=visitor(),
        expect=409,
    )
    rec(
        "14-expected-fields-null-422",
        "POST",
        checkout,
        body=cart(rice, expected_total_minor=None, expected_currency=None),
        ip=visitor(),
        expect=422,
    )
    rec(
        "15-expected-total-not-a-whole-number-422",
        "POST",
        checkout,
        body=cart(rice, expected_total_minor="500000"),
        ip=visitor(),
        expect=422,
    )

    ip, key = visitor(), {"Idempotency-Key": str(uuid.uuid4())}
    call("POST", checkout, body=cart(rice, **seen), ip=ip, extra=key)
    set_price(rice, 3000)
    rec(
        "16-replay-after-a-price-change-201",
        "POST",
        checkout,
        body=cart(rice, **seen),
        ip=ip,
        extra=key,
        expect=201,
        note="The same key as an order made before the price changed: the first order is answered.",
    )
    set_price(rice, 2500)

    back = f"/checkout/return?reference={reference}"
    rec("20-return-pending", "GET", f"{P}/{secure}{back}", ip=visitor(), expect=200)
    paystack.set_paid(reference, 500000)
    rec("21-return-paid", "GET", f"{P}/{secure}{back}", ip=visitor(), expect=200)
    rec("22-return-on-the-public-host-200", "GET", f"{P}/{public}{back}", ip=visitor(), expect=200)
    return reference


def address_scenarios(tenant_b, token_b, reference_a) -> None:
    """Another shop's host, a rename, abuse reports and the refused addresses."""
    other = publish(tenant_b, token_b, "Kola Bakes")
    keys(token_b)
    bread = offering(tenant_b, "Agege bread", 1500)
    old = f"{other['slug']}--secure.{BASE}"
    rec(
        "23-return-on-another-shops-host-404",
        "GET",
        f"{P}/{old}/checkout/return?reference={reference_a}",
        ip=visitor(),
        expect=404,
    )
    r, _ = call("POST", f"{P}/{old}/checkout", body=cart(bread), ip=visitor())
    reference = r.json()["reference"]
    renamed = http.patch(
        f"{S}/{other['id']}",
        json={"slug": "kola-bakes-lagos"},
        headers={"Authorization": f"Bearer {token_b}"},
    )
    renamed.raise_for_status()
    rec(
        "24-secure-host-of-the-old-address-after-a-rename",
        "GET",
        f"{P}/secure-host?host={old}",
        ip=visitor(),
        expect=200,
        note="The site was renamed from kola-bakes to kola-bakes-lagos.",
    )
    rec(
        "25-return-on-the-old-secure-host-after-a-rename",
        "GET",
        f"{P}/{old}/checkout/return?reference={reference}",
        ip=visitor(),
        expect=200,
    )
    rec(
        "26-config-after-a-rename",
        "GET",
        f"{P}/kola-bakes-lagos.{BASE}/checkout/config",
        ip=visitor(),
        expect=200,
    )
    rec(
        "27-report-a-secure-address-202",
        "POST",
        "/api/v1/public/site-reports",
        body={"site": f"https://{old}/_luran/checkout", "reason": "phishing"},
        expect=202,
        note="The answer never says whether the address exists; that the report was stored for this "
        "site is proven by tests/site_builder/test_abuse_gates.py.",
    )

    for n, slug in (
        ("40", "secure"),
        ("41", "mama-nkechi-secure"),
        ("42", "secure-mama-nkechi"),
    ):
        rec(f"{n}-slug-check-{slug}", "GET", f"{S}/slug-check?slug={slug}", token=token_b)
    rec(
        "43-rename-to-a-secure-name-409",
        "PATCH",
        f"{S}/{other['id']}",
        body={"slug": "kola-bakes-secure"},
        token=token_b,
        expect=409,
    )
    named = create_site(token_b, "Acme Secure")
    rec(
        "44-site-named-acme-secure",
        "GET",
        f"{S}/{named['id']}",
        token=token_b,
        expect=200,
        trim=lambda body: {"data": {k: body["data"][k] for k in ("name", "slug")}},
        note="Created with POST /api/v1/sites {'name': 'Acme Secure'}; cut to name and slug.",
    )


def domain_scenarios(tenant_a, token_a, site, rice, tenant_c, token_c) -> None:
    """`secure.<domain>`: the record, the certificate, where checkout goes, and losing the record."""
    sid = site["id"]
    public = f"{site['slug']}.{BASE}"
    config = f"{P}/{public}/checkout/config"
    host, secure = "www.example-glow-salon.com", "secure.example-glow-salon.com"
    domains = f"{S}/{sid}/domains"

    rec(
        "30-domain-added",
        "POST",
        domains,
        body={"hostname": host},
        token=token_a,
        expect=201,
    )
    domain = http.get(domains, headers={"Authorization": f"Bearer {token_a}"}).json()["data"][0]
    check = f"{domains}/{domain['id']}/check"
    certificates = "/api/v1/internal/site-domains/certificates"
    prove(domain)
    zone.cname_records[host] = [TARGET]
    probe.results[host] = TLS_OK
    r = rec("31-check-active-without-the-secure-record", "POST", check, token=token_a, expect=200)
    assert secure_record(r)["status"] == "missing", r.text
    rec("32-config-without-the-secure-record", "GET", config, ip=visitor(), expect=200)
    rec("33-certificates-without-the-secure-record", "GET", certificates, edge=True, expect=200)

    zone.cname_records[secure] = [TARGET]
    r = rec(
        "34-check-secure-record-there-certificate-not-yet",
        "POST",
        check,
        token=token_a,
        expect=200,
        note="The secure. CNAME is published; the (fake) certificate probe is not satisfied yet.",
    )
    assert secure_record(r)["status"] == "ok", r.text
    rec("35-config-before-the-certificate", "GET", config, ip=visitor(), expect=200)
    rec("36-certificates-with-the-secure-name", "GET", certificates, edge=True, expect=200)
    probe.results[secure] = TLS_OK
    rec(
        "38-check-secure-certificate-served",
        "POST",
        check,
        token=token_a,
        expect=200,
        note="The reading has no field for the secure. certificate: it looks the same as capture 34.",
    )
    rec("39-config-on-the-shops-own-secure-name", "GET", config, ip=visitor(), expect=200)
    rec(
        "39a-secure-host-of-the-custom-domain",
        "GET",
        f"{P}/secure-host?host={secure}",
        ip=visitor(),
        expect=200,
    )
    rec(
        "39b-checkout-on-the-custom-secure-name-201",
        "POST",
        f"{P}/{secure}/checkout",
        body=cart(rice),
        ip=visitor(),
        expect=201,
        note="Paystack is a mock: the authorization_url is a placeholder.",
    )
    callback("39c-callback-url-custom-secure-name")

    zone.down = True
    r = rec(
        "50-check-during-a-dns-outage",
        "POST",
        check,
        token=token_a,
        expect=200,
        note="Every lookup failed: the secure record stays `ok` (routing and proof read `unknown`).",
    )
    zone.down = False
    del zone.cname_records[secure]
    r = rec(
        "51-check-first-miss-of-the-deleted-secure-record",
        "POST",
        check,
        token=token_a,
        expect=200,
        note="The secure. CNAME is gone. One missed lookup of a serving name is not believed: still `ok`.",
    )
    assert secure_record(r)["status"] == "ok", r.text
    r = rec("52-config-after-the-first-miss", "GET", config, ip=visitor(), expect=200)
    assert r.json()["checkout_url"] == f"https://{secure}/_luran/checkout", r.text
    r = rec("53-certificates-after-the-first-miss", "GET", certificates, edge=True, expect=200)
    assert secure in r.json()["hostnames"], r.text

    age_first_miss(domain["id"])
    r = rec(
        "51a-check-second-miss-5-minutes-later",
        "POST",
        check,
        token=token_a,
        expect=200,
        note="The wait is not real: the stored time of the first miss was moved back in the local database.",
    )
    assert secure_record(r)["status"] == "missing", r.text
    r = rec("52a-config-after-the-second-miss", "GET", config, ip=visitor(), expect=200)
    assert r.json()["checkout_url"] != f"https://{secure}/_luran/checkout", r.text
    r = rec("53a-certificates-after-the-second-miss", "GET", certificates, edge=True, expect=200)
    assert secure not in r.json()["hostnames"], r.text

    for n, name in (("54", "shop--secure.example-mybiz.com"), ("55", secure)):
        rec(
            f"{n}-refuse-domain-{name.split('.')[0]}-422",
            "POST",
            domains,
            body={"hostname": name},
            token=token_a,
            expect=422,
        )

    # one tenant has the bare domain, another proved only `www.`: the bare one owns `secure.`
    bare = "example-two-owners.com"
    theirs = publish(tenant_c, token_c, "Bare Domain Shop")
    mine = add_domain(token_a, sid, f"www.{bare}")
    yours = add_domain(token_c, theirs["id"], bare)
    prove(mine)
    prove(yours)
    zone.cname_records[f"www.{bare}"] = [TARGET]
    zone.address_records[bare] = [EDGE_IP]
    zone.cname_records[f"secure.{bare}"] = [TARGET]
    for name in (bare, f"www.{bare}", f"secure.{bare}"):
        probe.results[name] = TLS_OK
    check_domain(token_c, theirs["id"], yours["id"])
    check_domain(token_a, sid, mine["id"])
    primary = f"{domains}/{mine['id']}/primary"
    call("POST", primary, token=token_a)
    rec(
        "56-www-whose-bare-domain-is-another-tenants",
        "GET",
        f"{domains}/{mine['id']}",
        token=token_a,
        expect=200,
        note="records.secure says ok, but the secure. name belongs to the tenant of the bare domain.",
    )
    rec("57-config-for-that-www-shop", "GET", config, ip=visitor(), expect=200)


def main() -> None:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        assert server.started and thread.is_alive(), "the API did not start (is the port free?)"
        for old in OUT.glob("*.json"):
            old.unlink()
        seed_plans()
        tenant_a, token_a = make_tenant("a")
        tenant_b, token_b = make_tenant("b")
        tenant_c, token_c = make_tenant("c")
        site = publish(tenant_a, token_a, "Mama Nkechi Kitchen")
        rice = offering(tenant_a, "Jollof rice (family pack)", 2500)
        reference = checkout_scenarios(tenant_a, token_a, site, rice)
        address_scenarios(tenant_b, token_b, reference)
        domain_scenarios(tenant_a, token_a, site, rice, tenant_c, token_c)
    finally:
        server.should_exit = True
        thread.join(timeout=15)


if __name__ == "__main__":
    main()
