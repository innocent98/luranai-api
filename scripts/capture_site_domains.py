"""Capture REAL responses of the custom-domain API against a RUNNING app.

Writes docs/fe-integration-captures/site-domains/. Everything quoted in
docs/fe-integration-guide-site-domains.md is copied from these files; re-run to re-derive.

Local, throwaway infrastructure only (never staging/prod): a Postgres migrated to head with the plans
seeded, a spare Redis db 15, and the API started with the stub below so DNS and the TLS probe come
from a JSON zone file this script edits like an owner editing their DNS:

    python -m tests.fakes.live_stub api --port 8597 --fake-dns /path/to/zone.json
    CAPTURE_API=http://127.0.0.1:8597 FAKE_DNS=/path/to/zone.json python scripts/capture_site_domains.py

with SITE_BUILDER_ENABLED=true, SITES_BASE_DOMAIN=sites.example.test, SITE_RENDERER_KEYS,
SITE_DOMAIN_CNAME_TARGET=cname.sites.example.test, SITE_DOMAIN_EDGE_IPS=203.0.113.10,
SITE_DOMAIN_ASK_KEYS and SITE_DOMAIN_CHECK_COOLDOWN_S=3. The database must hold no domains yet (the first
capture is the EMPTY certificate list). For the certificate list's "no key configured" 404, start a second API
with SITE_DOMAIN_ASK_KEYS empty and give its address in CAPTURE_API_NOKEY (skipped, and said so, without it).

NOT LIVE, and said so wherever it matters: real DNS (the zone is a file) and a real certificate (the
TLS probe answers from the same file). A claim that EXPIRES (7 days), the proof-lost grace (7 days),
the per-tenant rate limits and the periodic sweep are covered by tests, not captured here. A takedown
is applied by calling the service directly (a platform-admin action), as the public-API capture does.
All names, emails and hosts below are obviously fake placeholders.
"""

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "fe-integration-captures" / "site-domains"
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8596")
PASSWORD = "Throwaway-Passw0rd!-local"
FIXT = ROOT / "tests" / "site_builder" / "fixtures" / "generated"
S = "/api/v1/sites"
P = "/api/v1/public/sites"
KEY = os.environ.get("RENDERER_KEY", "live-renderer-key-0123456789abcdef-1")
BASE = os.environ.get("SITES_BASE_DOMAIN", "sites.example.test")

for d in (OUT,):
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*.json"):
        old.unlink()
http = httpx.Client(timeout=60)
_n = {"i": 0}


def _redact(text):
    """Keys and tokens here are throwaway local values, but nothing key-shaped is committed."""
    text = re.sub(r"pk_live_[A-Za-z0-9_-]+", "pk_live_<throwaway-local-key>", text)
    return re.sub(r"eyJ[A-Za-z0-9_.-]{20,}", "<jwt-placeholder>", text)


def _shorten(value):
    """Show a very long string as its length (the request really sent it in full)."""
    if isinstance(value, dict):
        return {k: _shorten(v) for k, v in value.items()}
    if isinstance(value, str) and len(value) > 300:
        return f"<{len(value)} characters>"
    return value


def _write(name, payload, out=None):
    _n["i"] += 1
    ((out or OUT) / f"{name}.json").write_text(
        _redact(json.dumps(payload, indent=2, ensure_ascii=False)) + "\n"
    )
    print(f"{_n['i']:02d} {name}", flush=True)


def _shown_header(name, value, path):
    if name == "X-Renderer-Key" and value:
        return "<renderer-key-placeholder>"
    if name == "X-Edge-Key":
        return "<edge-key-placeholder>"
    if name != "Authorization":
        return value
    return "Bearer <edge-key-placeholder>" if "/internal/" in path else "<jwt-placeholder>"


def record(
    name,
    method,
    path,
    *,
    token=None,
    key=None,
    body=None,
    headers=None,
    note="",
    write=True,
    out=None,
    base=None,
):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    if key is not None:
        h["X-Renderer-Key"] = key
    h.update(headers or {})
    r = http.request(method, (base or API) + path, headers=h, json=body)
    try:
        resp_body = r.json() if r.content else None
    except ValueError:
        resp_body = r.text
    if write:
        shown = {k: _shown_header(k, v, path) for k, v in h.items()}
        request = {"method": method, "path": path, "headers": shown}
        if body is not None:
            request["body"] = _shorten(body)
        keep = ("etag", "cache-control", "vary", "retry-after", "content-type")
        _write(
            name,
            {
                "scenario": name,
                "note": note,
                "request": request,
                "response": {
                    "status": r.status_code,
                    "headers": {k: v for k, v in r.headers.items() if k.lower() in keep},
                    "body": resp_body,
                },
            },
            out,
        )
    return r


def make_tenant(tag, tier="professional"):
    from sqlalchemy import select

    from app.db.models.tenant import Tenant
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.schemas.tenant import TenantCreate
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService
    from app.services.subscription_service import SubscriptionService
    from app.services.tenant_service import TenantService

    s = SessionLocal()
    try:
        tenant = TenantService(s).create_tenant(
            TenantCreate(name=f"pa_{tag}_{uuid.uuid4().hex[:6]}", display_name=f"Acme {tag} Co")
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
        SubscriptionService(s)._update_capabilities_for_tier(row.id, tier)
        row.subscription_tier = tier
        row.subscription_status = "active"
        s.commit()
    finally:
        s.close()
    return str(tenant_id), email


def login(email):
    for _ in range(8):
        r = http.post(API + "/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        if r.status_code != 429:
            break
        import redis

        url = os.environ["REDIS_URL"]
        assert url.startswith("redis://localhost") and url.endswith(
            ("/1", "/15")
        ), "throwaway Redis only"
        redis.Redis.from_url(url).flushdb()
        time.sleep(1)
    r.raise_for_status()
    return r.json()["access_token"]


def flush_limits():
    import redis

    url = os.environ["REDIS_URL"]
    assert url.startswith("redis://localhost") and url.endswith(
        ("/1", "/15")
    ), "throwaway Redis only"
    # only the rate-limit keys: the worker's queue lives in the same db
    r = redis.Redis.from_url(url)
    for k in r.scan_iter("http_*"):
        r.delete(k)


def seed_draft(tenant_id, site_id):
    from sqlalchemy import select

    from app.db.models.site import VersionAuthor, VersionSource
    from app.db.models.user import User
    from app.db.session import SessionLocal
    from app.site_builder.contract import migrate_to_latest
    from app.site_builder.service import SiteService

    s = SessionLocal()
    try:
        user = (
            s.execute(
                select(User).where(User.tenant_id == uuid.UUID(tenant_id)).order_by(User.created_at)
            )
            .scalars()
            .first()
        )
        spec, _from, error = migrate_to_latest(json.loads((FIXT / "glow-salon.json").read_text()))
        assert error is None
        version = SiteService(s).create_version(
            uuid.UUID(tenant_id),
            uuid.UUID(site_id),
            spec,
            author_type=VersionAuthor.AI,
            author_user_id=user.id if user else None,
            source=VersionSource.GENERATE,
            note="Generated from your business details",
        )
        s.commit()
        return str(version.id)
    finally:
        s.close()


ZONE = Path(os.environ["FAKE_DNS"])
EDGE_IP = "203.0.113.10"
TARGET = "cname.sites.example.test"
ASK_KEY = os.environ.get("ASK_KEY", "live-edge-ask-key-0123456789abcdef-001")
ASK = "/api/v1/internal/site-domains/ask"
CERTS = "/api/v1/internal/site-domains/certificates"
D = "/domains"


def zone(**changes):
    """Edit the fake zone: zone(txt={name: [..]}) merges, zone(tls_ok=[..]) / zone(down=True) replace."""
    z = json.loads(ZONE.read_text()) if ZONE.exists() else {}
    z.setdefault("txt", {}), z.setdefault("cname", {}), z.setdefault("address", {})
    z.setdefault("tls_ok", [])
    z.setdefault("down", False)
    for key, value in changes.items():
        if isinstance(value, dict) and key in ("txt", "cname", "address"):
            z[key].update(value)
        else:
            z[key] = value
    ZONE.write_text(json.dumps(z))


zone(txt={}, cname={}, address={TARGET: [EDGE_IP]}, tls_ok=[], down=False)


def auth(t):
    return {"Authorization": f"Bearer {t}"}


def suspend_site(site_id, on=True):
    from app.db.session import SessionLocal
    from app.site_builder import takedown

    s = SessionLocal()
    try:
        fn = takedown.suspend if on else takedown.unsuspend
        fn(
            s,
            uuid.UUID(site_id),
            reason="capture: phishing report",
            admin_id=uuid.uuid4(),
            admin_email="staff@example.com",
        )
    finally:
        s.close()


def seed_published_site(tag):
    tenant_id, email = make_tenant(tag)
    flush_limits()
    token = login(email)
    site = http.post(API + S, json={"name": f"Glow Salon {tag}"}, headers=auth(token)).json()[
        "data"
    ]
    seed_draft(tenant_id, site["id"])
    published = http.post(f"{API}{S}/{site['id']}/publish", headers=auth(token)).json()["data"]
    assert published["status"] == "published", published
    return tenant_id, token, published


def by_host(name, host, **kw):
    return record(name, "GET", f"{P}/by-host?host={host}", key=KEY, **kw)


def add(name, token, sid, host, **kw):
    return record(name, "POST", f"{S}/{sid}{D}", token=token, body={"hostname": host}, **kw)


def check_rec(name, token, sid, did, **kw):
    time.sleep(3.2)  # SITE_DOMAIN_CHECK_COOLDOWN_S=3
    return record(name, "POST", f"{S}/{sid}{D}/{did}/check", token=token, **kw)


def ask(name, host, key=ASK_KEY, **kw):
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return record(name, "GET", f"{ASK}?domain={host}", headers=headers, **kw)


def certificates(name, key=ASK_KEY, **kw):
    headers = (
        {"X-Edge-Key": key} if key else {}
    )  # the header deploy/cert-sync.sh (luran-sites) sends
    return record(name, "GET", CERTS, headers=headers, **kw)


# --- scenarios ---------------------------------------------------------------------------------------------

tenant_a, tok_a, site_a = seed_published_site("a")
tenant_b, tok_b, site_b = seed_published_site("b")
tenant_l, email_l = make_tenant("lite", tier="lite")
flush_limits()
tok_l = login(email_l)
site_l = http.post(API + S, json={"name": "Lite Shop"}, headers=auth(tok_l)).json()["data"]
A = site_a["id"]
HOST = "www.example-glow-salon.com"
APEX = "example-glow-salon.com"
SECURE = f"secure.{APEX}"
SUB = site_a["public_url"]

certificates("00a-certificates-empty", note="No domain exists yet.")
certificates("00b-certificates-no-key-401", key=None)
certificates("00c-certificates-wrong-key-401", key="wrong-key-wrong-key-wrong-key-wrong-key")
if os.environ.get("CAPTURE_API_NOKEY"):
    certificates(
        "00d-certificates-no-key-configured-404",
        base=os.environ["CAPTURE_API_NOKEY"],
        note="A second API process started with SITE_DOMAIN_ASK_KEYS empty.",
    )
else:
    print("CAPTURE_API_NOKEY not set: the certificate list's 404 was NOT captured")
record("01-list-empty", "GET", f"{S}/{A}{D}", token=tok_a)
record("02-unauthenticated", "GET", f"{S}/{A}{D}")
r = add(
    "03-add-www",
    tok_a,
    A,
    HOST,
    note="An owner adds the address they want. Nothing is looked up and nothing is served yet.",
)
www = r.json()["data"]
r = add(
    "04-add-apex",
    tok_a,
    A,
    APEX,
    note="A root domain gets different routing instructions (no CNAME).",
)
apex = r.json()["data"]
add(
    "05-add-duplicate",
    tok_a,
    A,
    HOST.upper() + ".",
    note="Same name again (case and trailing dot ignored).",
)
for n, host in (
    ("06-refuse-wildcard", "*.example-glow-salon.com"),
    ("07-refuse-platform-domain", "shop.sites.example.test"),
    ("08-refuse-url", "https://www.example-glow-salon.com/home"),
    ("09-refuse-public-suffix", "co.uk"),
    ("10-refuse-internal-name", "shop.internal"),
    ("11-refuse-brand-lookalike", "kudabank-login.com"),
    ("12-refuse-mixed-alphabets", "p\u0430ypal-shop.com"),
    ("13-refuse-our-own-domain", "app.luranai.com"),
):
    add(n, tok_a, A, host)
add(
    "13a-refuse-secure-address",
    tok_a,
    A,
    "secure.example-glow-salon.com",
    note="The secure. address is set up with the main one and cannot be claimed by itself.",
)
record("14-refuse-missing-hostname", "POST", f"{S}/{A}{D}", token=tok_a, body={})
add("15-lite-plan-refused", tok_l, site_l["id"], "www.example-lite-shop.com")
add("16-other-tenants-site-404", tok_b, A, "www.example-rival.com")
record("17-other-tenants-domain-404", "GET", f"{S}/{site_b['id']}{D}/{www['id']}", token=tok_b)
record("18-list", "GET", f"{S}/{A}{D}", token=tok_a)

# the proof, then routing, then the certificate
check_rec(
    "19-check-before-any-dns",
    tok_a,
    A,
    www["id"],
    note="Nothing published yet: still pending, and what was seen is shown.",
)
record(
    "20-check-too-soon",
    "POST",
    f"{S}/{A}{D}/{www['id']}/check",
    token=tok_a,
    note="Immediately again: the cooldown answers 429 before any lookup.",
)
zone(txt={www["records"]["proof"]["name"]: [www["records"]["proof"]["value"]]})
check_rec(
    "21-check-proof-found-no-routing",
    tok_a,
    A,
    www["id"],
    note="The owner added the TXT record (written to the fake zone).",
)
by_host("22-renderer-before-active-404", HOST)
ask("23-ask-verified-not-routed-403", HOST)
zone(cname={HOST: [TARGET]})
check_rec(
    "24-check-routed-waiting-for-certificate",
    tok_a,
    A,
    www["id"],
    note="The CNAME is in place; no certificate yet (the probe is not satisfied).",
)
ask("25-ask-pending-tls-allowed", HOST)
ask("26-ask-unknown-host-403", "www.never-added-example.com")
ask("27-ask-no-key-401", HOST, key=None)
ask("28-ask-wrong-key-401", HOST, key="wrong-key-wrong-key-wrong-key-wrong-key")
certificates(
    "25a-certificates-routed-name-listed",
    note="The www domain is pending_tls (listed); the apex claim is unproven (not listed).",
)
by_host("29-renderer-pending-tls-404", HOST)
zone(tls_ok=[HOST])
check_rec(
    "30-check-active",
    tok_a,
    A,
    www["id"],
    note="The certificate is served (stood in for by the fake probe): the domain is live and is the main address.",
)
by_host("31-renderer-serves-custom-domain", HOST)
by_host(
    "32-renderer-platform-host-now-points-to-custom",
    SUB.replace("https://", "").replace("http://", "").rstrip("/"),
)
record("33-renderer-hosts-of-site", "GET", f"{P}/{A}/hosts", key=KEY)
record("34-get-domain", "GET", f"{S}/{A}{D}/{www['id']}", token=tok_a)
zone(cname={SECURE: [TARGET]})
check_rec(
    "34a-check-secure-record-published",
    tok_a,
    A,
    www["id"],
    note="The owner added the secure. CNAME too (written to the fake zone).",
)

# a second domain (apex) and the main address
zone(
    txt={apex["records"]["proof"]["name"]: [apex["records"]["proof"]["value"]]},
    address={APEX: [EDGE_IP]},
    tls_ok=[HOST, APEX],
)
check_rec(
    "35-apex-check-straight-to-active",
    tok_a,
    A,
    apex["id"],
    note="Every step that can run does: proof, address records and certificate in one check.",
)
record("36-make-apex-primary", "POST", f"{S}/{A}{D}/{apex['id']}/primary", token=tok_a)
by_host("37-renderer-www-redirects-to-apex", HOST)
record(
    "38-primary-of-pending-409",
    "POST",
    f"{S}/{A}{D}/{add('37a-add-blog-pending', tok_a, A, 'blog.example-glow-salon.com').json()['data']['id']}/primary",
    token=tok_a,
)
record("39-list-with-two-live", "GET", f"{S}/{A}{D}", token=tok_a)
certificates(
    "39a-certificates-two-live-secure-not-listed",
    note="Both live names, sorted. The secure. record is published; no secure. name is listed. "
    "The unproven blog claim is not listed.",
)

# trouble: DNS outage, the proof disappears
zone(down=True)
check_rec(
    "40-dns-outage-changes-nothing",
    tok_a,
    A,
    apex["id"],
    note="Lookups failed: the answer is `unknown`, the status is untouched.",
)
zone(down=False, txt={apex["records"]["proof"]["name"]: []})
check_rec(
    "41-proof-record-removed-grace-starts",
    tok_a,
    A,
    apex["id"],
    note="The TXT record is gone: still serving, `proof_lost_at` starts a 7-day clock. The 7 days are NOT LIVE (tests).",
)
zone(txt={apex["records"]["proof"]["name"]: [apex["records"]["proof"]["value"]]})

# takedown
suspend_site(A)
by_host("42-renderer-suspended-site-on-custom-domain", HOST)
ask("43-ask-suspended-site-403", HOST)
certificates(
    "43a-certificates-suspended-site-empty",
    note="The only site with domains is taken down: every one of its names leaves the list.",
)
suspend_site(A, on=False)
by_host("44-renderer-unsuspended", HOST)

# removal and the hold
record("45-remove-domain", "DELETE", f"{S}/{A}{D}/{www['id']}", token=tok_a)
by_host("46-renderer-after-removal-404", HOST)
ask("47-ask-after-removal-403", HOST)
certificates("47a-certificates-after-removal", note="The removed www name is gone; the apex stays.")
record("48-get-removed-404", "GET", f"{S}/{A}{D}/{www['id']}", token=tok_a)
rival = add(
    "49-rival-adds-the-removed-name",
    tok_b,
    site_b["id"],
    HOST,
    note="Adding is allowed (and tells the rival nothing about who held it).",
).json()["data"]
zone(txt={rival["records"]["proof"]["name"]: [rival["records"]["proof"]["value"]]})
check_rec(
    "50-rival-proves-dns-but-name-is-held",
    tok_b,
    site_b["id"],
    rival["id"],
    note="The rival really controls the DNS, but a once-served name is held for its former tenant.",
)
again = add("51-former-owner-adds-it-back", tok_a, A, HOST).json()["data"]
zone(
    txt={again["records"]["proof"]["name"]: [again["records"]["proof"]["value"]]},
    tls_ok=[HOST, APEX],
)
check_rec("52-former-owner-reclaims", tok_a, A, again["id"])

# two tenants prove the same name at once (both tokens in one DNS panel)
shared = "shared.example-glow-salon.com"
ra = add("53-claim-by-a", tok_a, A, shared).json()["data"]
rb = add(
    "54-claim-by-b",
    tok_b,
    site_b["id"],
    shared,
    note="Two tenants may hold an unproven claim to one name; neither can see the other's.",
).json()["data"]
zone(
    txt={
        ra["records"]["proof"]["name"]: [
            ra["records"]["proof"]["value"],
            rb["records"]["proof"]["value"],
        ]
    }
)
check_rec("55-first-proof-wins", tok_a, A, ra["id"])
check_rec("56-second-proof-is-refused-name-in-use", tok_b, site_b["id"], rb["id"])

# the per-tenant cap
tenant_c, email_c = make_tenant("cap")
flush_limits()
tok_c = login(email_c)
site_c = http.post(API + S, json={"name": "Cap Shop"}, headers=auth(tok_c)).json()["data"]
for i in range(10):
    add(f"cap-{i}", tok_c, site_c["id"], f"d{i}.example-cap-shop.com", write=False)
add("57-cap-reached", tok_c, site_c["id"], "d10.example-cap-shop.com")

# the audit trail the owner's actions left (read straight from the database)
from sqlalchemy import select
from app.db.models.audit import AuditLog
from app.db.session import SessionLocal

s = SessionLocal()
try:
    rows = (
        s.execute(
            select(AuditLog)
            .where(
                AuditLog.resource_type == "site_domain", AuditLog.tenant_id == uuid.UUID(tenant_a)
            )
            .order_by(AuditLog.created_at)
        )
        .scalars()
        .all()
    )
    _write(
        "58-audit-log-actions-seen-in-the-database",
        {
            "scenario": "audit",
            "note": "Read straight from audit_logs (no HTTP endpoint exposes it to the owner).",
            "actions": [r.action for r in rows],
        },
    )
finally:
    s.close()
print("done")
