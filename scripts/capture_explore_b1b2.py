"""Capture REAL responses for the Explore B1 (and, appended later, B2) contract.

Writes docs/captures/explore-b1b2/NN-slug.json plus 00-index.md. Every payload, status and error
string in docs/fe-integration-guide-explore-b1b2.md is copied from these files.

Local, throwaway infrastructure only (never staging/prod): a scratch Postgres database migrated to
head, a throwaway Redis (so the 429 limiter captures are real), and a uvicorn this script starts
itself from the working tree (and restarts once with EXPLORE_EVENTS_ENABLED=false for the dark pass).
DATABASE_URL / REDIS_URL / ENCRYPTION_KEY / the dummy CI env are read from the environment.

    CAPTURE_API=http://127.0.0.1:8101 python scripts/capture_explore_b1b2.py

Set CAPTURE_MANAGE_SERVER=0 to skip starting uvicorn (B1 flag-off pass is then skipped).
Bearer tokens are written as placeholders, emails are *@example.com, passwords are never written.
Seeding goes through the app's models; customers are logged in through the real
POST /api/v1/customer/auth/login (token = HttpOnly cookie value, sent back as a Bearer). The login
limiter counter (`*http_auth*`) is cleared in the throwaway Redis before each login.

To add B2: write `b2_captures(ctx)` below (it is already called after `b1_captures`); reuse
`record`, `annotate`, `db`, `make_customer` and the `ctx` dict from `seed()`.
"""

import json
import os
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "captures" / "explore-b1b2"
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8101")
MANAGE_SERVER = os.environ.get("CAPTURE_MANAGE_SERVER", "1") == "1"
SERVER_LOG = os.environ.get("CAPTURE_SERVER_LOG", "/tmp/explore_capture_uvicorn.log")
PASSWORD = "Throwaway-Passw0rd!-local"  # local DB only; never written to a capture
KEEP_HEADERS = (
    "content-type",
    "cache-control",
    "retry-after",
    "vary",
    "www-authenticate",
)


def _assert_local_infrastructure():
    """Abort before anything is seeded or deleted unless every target is local."""
    from urllib.parse import urlparse

    local_hosts = {"localhost", "127.0.0.1", "::1"}
    targets = {
        "DATABASE_URL": os.environ.get("DATABASE_URL"),
        "REDIS_URL": os.environ.get("REDIS_URL"),
        "CAPTURE_API": API,
    }
    problems = []
    for name, value in targets.items():
        if not value:
            problems.append(f"{name} is not set")
            continue
        try:
            host = urlparse(value).hostname
        except ValueError:
            host = None
        if host not in local_hosts:
            problems.append(f"{name} host is {host!r}, not localhost/127.0.0.1/[::1]")
    if ":55432/" in (os.environ.get("DATABASE_URL") or ""):
        problems.append("DATABASE_URL uses the shared port 55432")
    if problems:
        sys.exit(
            "capture_explore_b1b2.py refuses to run: it seeds rows and clears Redis counters and "
            "must only target local throwaway infrastructure.\n  - " + "\n  - ".join(problems)
        )


_assert_local_infrastructure()

OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob("*"):
    if old.is_file():
        old.unlink()
_n = {"i": 0}
_index: list[tuple[int, str, str]] = []  # (number, filename, scenario)
_notes: list[str] = []
_server: dict = {"proc": None}


# ---------------------------------------------------------------- server management
def start_server(extra_env: dict | None = None):
    if not MANAGE_SERVER:
        return
    stop_server()
    env = dict(os.environ)
    env.update(extra_env or {})
    port = API.rsplit(":", 1)[1]
    log = open(SERVER_LOG, "ab")  # noqa: SIM115 - lives as long as the subprocess
    _server["proc"] = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", port],
        cwd=ROOT,
        env=env,
        stdout=log,
        stderr=log,
    )
    for _ in range(120):
        try:
            if httpx.get(API + "/api/v1/geo/countries", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit("uvicorn did not become ready; see " + SERVER_LOG)


def stop_server():
    proc = _server.get("proc")
    if proc is not None:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        _server["proc"] = None


# ---------------------------------------------------------------- recording
def _write(name, payload):
    _n["i"] += 1
    fname = f"{_n['i']:02d}-{name}.json"
    (OUT / fname).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    _index.append((_n["i"], fname, name))
    return fname


def _send(method, path, *, token=None, body=None, headers=None):
    """One request with no cookie jar, so a login never leaks into a later 'no token' call."""
    req_headers = dict(headers or {})
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    r = httpx.request(method, API + path, headers=req_headers, json=body, timeout=30)
    return r, req_headers


def record(name, method, path, *, token=None, body=None, headers=None, note="", write=True):
    r, req_headers = _send(method, path, token=token, body=body, headers=headers)
    try:
        resp_body = r.json() if r.content else None
    except ValueError:
        resp_body = r.text
    shown = {
        k: ("Bearer <jwt-placeholder>" if k.lower() == "authorization" else v)
        for k, v in req_headers.items()
    }
    resp_headers = {k: v for k, v in r.headers.items() if k.lower() in KEEP_HEADERS}
    r.capture_file = None
    if write:
        r.capture_file = _write(
            name,
            {
                "scenario": name,
                "note": note,
                "request": {"method": method, "path": path, "headers": shown, "body": body},
                "response": {"status": r.status_code, "headers": resp_headers, "body": resp_body},
            },
        )
        print(f"{r.capture_file}: {r.status_code}")
    return r


def annotate(r, note):
    """Set the note of an already-written capture (for facts known only after the request)."""
    path = OUT / r.capture_file
    data = json.loads(path.read_text())
    data["note"] = note
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def trim_422_input(r, *, keep, request_keep):
    """Shorten a 51-item echo by dropping array items only (never altering a field)."""
    path = OUT / r.capture_file
    data = json.loads(path.read_text())
    for d in data["response"]["body"]["detail"]:
        if isinstance(d.get("input"), list):
            total = len(d["input"])
            d["input"] = d["input"][:keep]
            data["note"] = (
                f"Trimmed for the capture: the server echoes all {total} events in "
                f"detail[0].input; only the first {keep} are kept here."
            )
    body = data["request"]["body"]
    sent = len(body["events"])
    body["events"] = body["events"][:request_keep]
    data["note"] += f" Request trimmed the same way: {sent} identical events were sent."
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def save(name, payload, note=""):
    fname = _write(name, {"scenario": name, "note": note, **payload})
    print(fname)


def db(sql, **params):
    from sqlalchemy import text

    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        rows = s.execute(text(sql), params)
        if rows.returns_rows:
            return [dict(r._mapping) for r in rows]
        s.commit()
        return []
    finally:
        s.close()


def event_count(customer_id):
    return db(
        "SELECT count(*) AS n FROM explore_events WHERE customer_user_id = :c", c=customer_id
    )[0]["n"]


def reset_login_counter():
    import redis

    r = redis.Redis.from_url(os.environ["REDIS_URL"])
    for key in r.scan_iter("*http_auth*"):
        r.delete(key)


# ---------------------------------------------------------------- seeding
def make_tenant(name, **kwargs):
    from app.db.models.tenant import Tenant

    from app.db.session import SessionLocal

    values = {
        "name": f"b1_{name.lower().replace(' ', '_')}_{uuid.uuid4().hex[:6]}",
        "display_name": name,
        "api_key_hash": f"hash_{uuid.uuid4().hex}",
        "public_slug": name.lower().replace(" ", "-"),
        "is_publicly_listed": True,
    }
    values.update(kwargs)
    s = SessionLocal()
    try:
        t = Tenant(**values)
        s.add(t)
        s.commit()
        return str(t.id)
    finally:
        s.close()


def make_post(tenant_id, title, *, age_hours=2, pinned=False, status="published"):
    from app.db.models.customer_engagement import ChannelPostStatus, TenantChannelPost

    from app.db.session import SessionLocal
    from app.utils.datetime import utcnow_aware

    s = SessionLocal()
    try:
        p = TenantChannelPost(
            tenant_id=uuid.UUID(tenant_id),
            title=title,
            excerpt=f"{title}: a short preview of the update.",
            content=f"{title}. Full content of the update, long enough to be valid.",
            status=ChannelPostStatus(status),
            is_pinned=pinned,
            published_at=utcnow_aware() - timedelta(hours=age_hours),
        )
        s.add(p)
        s.commit()
        return str(p.id)
    finally:
        s.close()


def make_customer(tag, *, variant=None):
    """Active CustomerUser via the app's models, then the real customer login: (id, token).

    `variant` ('v1' or 'default') picks a random uuid4 whose offline ranking_variant_for matches.
    """
    from app.core.encryption import hash_for_lookup
    from app.core.security import get_password_hash
    from app.db.models.customer_user import CustomerUser
    from app.db.session import SessionLocal
    from app.services.explore_ranking import ranking_variant_for

    cid = uuid.uuid4()
    if variant is not None:
        while ranking_variant_for(cid) != variant:
            cid = uuid.uuid4()
    email = f"customer-{tag}@example.com"
    s = SessionLocal()
    try:
        customer = CustomerUser(
            id=cid,
            full_name=f"Customer {tag}",
            email=email,
            email_hash=hash_for_lookup(email),
            hashed_password=get_password_hash(PASSWORD),
            is_active=True,
            email_verified_at=datetime.now(UTC),
        )
        s.add(customer)
        s.commit()
    finally:
        s.close()
    reset_login_counter()
    r = httpx.post(
        API + "/api/v1/customer/auth/login", json={"email": email, "password": PASSWORD}, timeout=30
    )
    r.raise_for_status()
    token = r.cookies.get("customer_access_token")
    assert token, "customer login did not set the access cookie"
    return str(cid), token


PREFS = "/api/v1/customer/explore/preferences"
BIZ = "/api/v1/customer/explore/businesses"
POSTS = "/api/v1/customer/explore/channel-posts"
EVENTS = "/api/v1/customer/explore/events"
ACTIVITY = "/api/v1/customer/explore/activity"


def seed():
    """Tenants, customers, preferences, follows. Posts are added later (empty-column capture)."""
    from app.db.models.tenant import TenantStatus
    from app.services.explore_ranking import ranking_variant_for  # noqa: F401 - import check

    ctx: dict = {"t": {}, "p": {}, "c": {}}
    t = ctx["t"]
    old = datetime.now(UTC) - timedelta(days=200)
    t["ife"] = make_tenant(
        "Ife Bakes",
        category="food_beverage",
        country_code="NG",
        region_slug="lagos",
        city_slug="ikeja",
        service_reach="local",
        is_featured=True,
        description="Fresh pastries baked in Ikeja.",
        created_at=old,
    )
    t["fit"] = make_tenant(
        "Lagos Fit Club",
        category="health_wellness",
        country_code="NG",
        region_slug="lagos",
        service_reach="local",
        created_at=old,
    )
    t["tailor"] = make_tenant(
        "Ibadan Tailors",
        category="retail_ecommerce",
        country_code="NG",
        region_slug="oyo",
        city_slug="ibadan",
        service_reach="local",
        created_at=old,
    )
    t["kano"] = make_tenant(
        "Kano Grains",
        category="food_beverage",
        country_code="NG",
        region_slug="kano",
        city_slug="kano-city",
        service_reach="nationwide",
        created_at=old,
    )
    t["saas"] = make_tenant(
        "Naija Ledger",
        category="software_saas",
        country_code="NG",
        service_reach="nationwide",
    )
    t["global"] = make_tenant(
        "Global Pixels",
        category="media_arts_entertainment",
        country_code="GB",
        service_reach="worldwide",
        created_at=old,
    )
    t["unlisted"] = make_tenant(
        "Hidden Studio", category="other", is_publicly_listed=False, created_at=old
    )
    t["unlisted2"] = make_tenant(
        "Quiet Clinic", category="health_wellness", is_publicly_listed=False, created_at=old
    )
    t["suspended"] = make_tenant(
        "Closed Cafe", category="food_beverage", status=TenantStatus.SUSPENDED, created_at=old
    )

    c = ctx["c"]
    # A: the main actor (ranked variant), Lagos/Ikeja, follows Ife Bakes.
    c["a"] = make_customer("a", variant="v1")
    # B: ranked, Ibadan.
    c["b"] = make_customer("b", variant="v1")
    # D: a customer in the 'default' holdout (computed offline over uuid4()).
    c["holdout"] = make_customer("holdout", variant="default")
    # C: personalisation off.
    c["off"] = make_customer("off", variant="v1")
    # E: sees the empty column (captured before any post exists), also used for the 429s.
    c["e"] = make_customer("e", variant="v1")
    # F/G/H: fresh customers for the limiter and the flag-off pass.
    c["limiter"] = make_customer("limiter", variant="v1")
    c["clear_limiter"] = make_customer("clear-limiter", variant="v1")
    c["flagoff"] = make_customer("flag-off", variant="v1")

    def put(who, body):
        r, _ = _send("PUT", PREFS, token=c[who][1], body=body)
        r.raise_for_status()

    put("a", {"location": {"country_code": "NG", "region_slug": "lagos", "city_slug": "ikeja"}})
    put("b", {"location": {"country_code": "NG", "region_slug": "oyo", "city_slug": "ibadan"}})
    put("holdout", {"location": {"country_code": "NG", "region_slug": "lagos"}})
    put("off", {"personalisation_enabled": False})
    for who, key in (("a", "ife"), ("a", "saas"), ("b", "tailor"), ("holdout", "ife")):
        r, _ = _send("POST", f"/api/v1/customer/follows/{t[key]}", token=c[who][1])
        r.raise_for_status()
    return ctx


def add_posts(ctx):
    t, p = ctx["t"], ctx["p"]
    p["ife_pinned"] = make_post(t["ife"], "New menu", age_hours=30, pinned=True)
    p["ife_new"] = make_post(t["ife"], "Weekend special", age_hours=3)
    p["fit"] = make_post(t["fit"], "Morning classes", age_hours=6)
    p["tailor"] = make_post(t["tailor"], "Ankara collection", age_hours=12)
    p["kano"] = make_post(t["kano"], "Harvest prices", age_hours=48)
    p["global"] = make_post(t["global"], "Photo contest", age_hours=60)
    p["old"] = make_post(t["saas"], "Old changelog", age_hours=24 * 40)  # > 30 days: not eligible
    p["unlisted"] = make_post(t["unlisted"], "Unlisted tenant post", age_hours=2)
    p["draft"] = make_post(t["fit"], "Draft post", age_hours=2, status="draft")


# ---------------------------------------------------------------- B1
def ev(type_, subject_type, subject_id=None, surface="explore_posts", **extra):
    out = {"type": type_, "subject_type": subject_type, "surface": surface, **extra}
    if subject_id is not None:
        out["subject_id"] = subject_id
    return out


def b1_captures(ctx):
    from app.services.explore_ranking import ranking_variant_for

    t, p, c = ctx["t"], ctx["p"], ctx["c"]
    a_id, a = c["a"]
    b_id, b = c["b"]
    h_id, h = c["holdout"]
    off_id, off = c["off"]
    e_id, e = c["e"]

    # ---- F2 empty column first (no post exists yet)
    r = record(
        "posts-empty-column",
        "GET",
        POSTS,
        token=e,
        note="Captured before any channel post was seeded: nothing eligible. Before B2 nothing "
        "else hides a post from one customer, so an empty column only happens when no listed "
        "ACTIVE tenant has a published post in the last 30 days.",
    )
    add_posts(ctx)

    # ---- F1 businesses
    record(
        "businesses-default",
        "GET",
        BIZ,
        token=a,
        note="Customer A: ranked variant, Lagos/Ikeja, follows Ife Bakes and Naija Ledger. "
        "Unlisted and suspended tenants are absent.",
    )
    record("businesses-q", "GET", BIZ + "?q=lagos", token=a)
    record("businesses-category", "GET", BIZ + "?category=food_beverage", token=a)
    record("businesses-page-2", "GET", BIZ + "?page_size=3&page=2", token=a)
    record(
        "businesses-page-past-end",
        "GET",
        BIZ + "?page_size=3&page=9",
        token=a,
        note="200 with an empty list; total/total_pages still describe the whole result.",
    )
    record(
        "businesses-customer-b",
        "GET",
        BIZ,
        token=b,
        note="Customer B (Ibadan, follows Ibadan Tailors): same endpoint, different order/reasons.",
    )
    record("businesses-bad-category-422", "GET", BIZ + "?category=nonsense", token=a)
    record("businesses-page-size-51-422", "GET", BIZ + "?page_size=51", token=a)
    record("businesses-page-0-422", "GET", BIZ + "?page=0", token=a)
    record("businesses-q-too-long-422", "GET", BIZ + "?q=" + "x" * 121, token=a)
    record("businesses-no-token-401", "GET", BIZ)
    record(
        "businesses-personalisation-off",
        "GET",
        BIZ,
        token=off,
        note="Customer with Personalise switched off: identical shape to the default capture.",
    )
    record(
        "businesses-holdout",
        "GET",
        BIZ,
        token=h,
        note=f"Customer in the holdout, computed offline: ranking_variant_for(id) == "
        f"{ranking_variant_for(uuid.UUID(h_id))!r}. ranking_variant on the response is 'default'.",
    )

    # ---- F2 channel posts
    record(
        "posts-default",
        "GET",
        POSTS,
        token=a,
        note="Customer A. The >30-day post, the draft and the unlisted tenant's post are absent; "
        "the pinned post is present.",
    )
    record("posts-limit-2", "GET", POSTS + "?limit=2", token=a)
    record("posts-limit-13-422", "GET", POSTS + "?limit=13", token=a)
    record("posts-limit-0-422", "GET", POSTS + "?limit=0", token=a)
    record("posts-no-token-401", "GET", POSTS)
    record("posts-personalisation-off", "GET", POSTS, token=off)
    record(
        "posts-holdout",
        "GET",
        POSTS,
        token=h,
        note="Holdout customer: pinned first, then newest first, no diversity cap.",
    )

    # ---- F3 events: valid batch + DB verification
    post_id = p["ife_new"]
    pinned_id = p["ife_pinned"]
    before = event_count(a_id)
    batch = {
        "ranking_variant": "v1",
        "events": [
            ev("impression", "post", post_id, position=2, occurred_at="2026-11-12T12:00:00Z"),
            ev("share", "post", post_id, surface="post_detail", method="copy"),
            ev("visit", "page", surface="explore_businesses"),
            ev("tap", "business", t["tailor"], surface="explore_businesses", position=1),
        ],
    }
    r = record("events-valid-batch-204", "POST", EVENTS, token=a, body=batch)
    after = event_count(a_id)
    annotate(
        r,
        f"Direct DB count of explore_events rows for customer A: {before} before, {after} after "
        "(4 events sent, all 4 stored).",
    )
    _notes.append(f"events-valid-batch-204: DB rows for A {before} -> {after} (4 events sent).")

    # duplicate impression collapse (same subject/surface/UTC hour)
    before = event_count(a_id)
    dup = {
        "events": [
            ev("impression", "post", pinned_id, position=0),
            ev("impression", "post", pinned_id, position=0),
            ev("impression", "post", pinned_id, position=5),
        ]
    }
    r = record("events-duplicate-impression-204", "POST", EVENTS, token=a, body=dup)
    after = event_count(a_id)
    annotate(
        r,
        f"Three identical impressions (same customer, post, surface, UTC hour) in one batch. "
        f"DB rows for A: {before} before, {after} after, so {after - before} stored. "
        "The response is 204 either way.",
    )
    _notes.append(f"events-duplicate-impression-204: 3 sent, {after - before} stored.")

    # unknown/invisible subject: 204, nothing stored
    before = event_count(a_id)
    r = record(
        "events-invisible-subject-204",
        "POST",
        EVENTS,
        token=a,
        body={"events": [ev("impression", "post", p["unlisted"], position=0)]},
    )
    after = event_count(a_id)
    annotate(
        r,
        f"Impression on a post of an unlisted tenant: 204, DB rows for A {before} before, "
        f"{after} after (nothing stored; the client cannot tell).",
    )
    _notes.append(f"events-invisible-subject-204: DB rows {before} -> {after}.")

    # the 7 matrix messages
    rid = post_id
    matrix = [
        ("subject-id-required", ev("impression", "post")),
        ("subject-id-forbidden-on-page", ev("visit", "page", rid, surface="explore_businesses")),
        ("visit-must-use-page", ev("visit", "post", rid)),
        ("share-must-use-post", ev("share", "business", t["ife"], method="copy")),
        ("method-required-for-share", ev("share", "post", rid)),
        ("method-only-for-share", ev("tap", "post", rid, method="copy")),
        ("page-only-visit", ev("impression", "page", surface="explore_businesses")),
    ]
    for slug, event in matrix:
        record(f"events-422-{slug}", "POST", EVENTS, token=a, body={"events": [event]})
    record(
        "events-422-unknown-type",
        "POST",
        EVENTS,
        token=a,
        body={"events": [ev("like", "post", rid)]},
    )
    record(
        "events-422-unknown-surface",
        "POST",
        EVENTS,
        token=a,
        body={"events": [ev("tap", "post", rid, surface="settings")]},
    )
    r = record(
        "events-422-51-events",
        "POST",
        EVENTS,
        token=a,
        body={"events": [ev("tap", "post", rid) for _ in range(51)]},
    )
    trim_422_input(r, keep=2, request_keep=2)
    record("events-422-zero-events", "POST", EVENTS, token=a, body={"events": []})
    record("events-422-missing-events", "POST", EVENTS, token=a, body={})
    record(
        "events-422-position-1000",
        "POST",
        EVENTS,
        token=a,
        body={"events": [ev("tap", "post", rid, position=1000)]},
    )
    record(
        "events-unknown-extra-keys-ignored-204",
        "POST",
        EVENTS,
        token=a,
        body={"future": 1, "events": [{**ev("tap", "post", rid), "surprise": "ignored"}]},
        note="Unknown keys are ignored at the batch level and per event.",
    )
    record(
        "events-no-token-401",
        "POST",
        EVENTS,
        body={"events": [ev("visit", "page", surface="explore_businesses")]},
    )

    # ---- personalisation off: 204, nothing stored; then on again
    before = event_count(off_id)
    r = record(
        "events-personalisation-off-204",
        "POST",
        EVENTS,
        token=off,
        body={"events": [ev("impression", "post", rid, position=0)]},
    )
    after = event_count(off_id)
    annotate(
        r,
        f"Customer with Personalise OFF. 204, DB rows for that customer {before} before, "
        f"{after} after (nothing stored).",
    )
    _notes.append(f"events-personalisation-off-204: DB rows {before} -> {after}.")
    record(
        "preferences-turn-personalisation-on",
        "PUT",
        PREFS,
        token=off,
        body={"personalisation_enabled": True},
        note="Same customer switches Personalise back on.",
    )
    before = event_count(off_id)
    r = record(
        "events-personalisation-on-again-204",
        "POST",
        EVENTS,
        token=off,
        body={"events": [ev("impression", "post", rid, position=0)]},
    )
    after = event_count(off_id)
    annotate(r, f"After switching Personalise on again: DB rows {before} before, {after} after.")
    _notes.append(f"events-personalisation-on-again-204: DB rows {before} -> {after}.")
    record(
        "preferences-turn-personalisation-off-again",
        "PUT",
        PREFS,
        token=off,
        body={"personalisation_enabled": False},
    )

    # ---- 429 on events: 30 allowed per 60 s, the 31st is refused
    lim_id, lim = c["limiter"]
    statuses = []
    one = {"events": [ev("visit", "page", surface="explore_businesses")]}
    for _ in range(30):
        r, _ = _send("POST", EVENTS, token=lim, body=one)
        statuses.append(r.status_code)
    r = record(
        "events-31st-request-429",
        "POST",
        EVENTS,
        token=lim,
        body=one,
        note=f"Fresh customer, request number 31 inside 60 s. The first 30 answered "
        f"{sorted(set(statuses))} ({statuses.count(204)} x 204).",
    )
    _notes.append(f"events limiter: first 30 requests statuses {sorted(set(statuses))}.")

    # ---- F4 clear activity
    before = event_count(a_id)
    r = record("activity-delete-200", "DELETE", ACTIVITY, token=a)
    after = event_count(a_id)
    annotate(
        r,
        f"Customer A had {before} stored events; DB rows after: {after}. Reactions are not "
        "touched (reactions_deleted is always false).",
    )
    _notes.append(f"activity-delete-200: DB rows for A {before} -> {after}.")
    record(
        "activity-delete-again-200",
        "DELETE",
        ACTIVITY,
        token=a,
        note="Second call: nothing left, still 200 with events 0.",
    )
    record("activity-no-token-401", "DELETE", ACTIVITY)
    cl_id, cl = c["clear_limiter"]
    statuses = []
    for _ in range(5):
        r, _ = _send("DELETE", ACTIVITY, token=cl)
        statuses.append(r.status_code)
    record(
        "activity-6th-request-429",
        "DELETE",
        ACTIVITY,
        token=cl,
        note=f"Fresh customer, request number 6 inside 60 s. The first 5 answered "
        f"{sorted(set(statuses))}.",
    )
    _notes.append(f"activity limiter: first 5 requests statuses {sorted(set(statuses))}.")

    # ---- F9: preferences unchanged shape, personalisation honoured
    record("preferences-get-customer-a", "GET", PREFS, token=a)
    record("preferences-get-personalisation-off", "GET", PREFS, token=off)

    # ---- flag OFF pass (EXPLORE_EVENTS_ENABLED=false): needs a server restart
    fo_id, fo = c["flagoff"]
    r, _ = _send("POST", EVENTS, token=fo, body={"events": [ev("impression", "post", rid)]})
    seeded = event_count(fo_id)
    _notes.append(f"flag-off pass: customer had {seeded} stored event(s) while the flag was ON.")
    if MANAGE_SERVER:
        start_server({"EXPLORE_EVENTS_ENABLED": "false"})
        before = event_count(fo_id)
        r = record(
            "flag-off-events-204",
            "POST",
            EVENTS,
            token=fo,
            body={
                "events": [
                    ev("impression", "post", pinned_id, position=0),
                    ev("visit", "page", surface="explore_businesses"),
                ]
            },
        )
        after = event_count(fo_id)
        annotate(
            r,
            "Server restarted with EXPLORE_EVENTS_ENABLED=false. 204 as always; DB rows for this "
            f"customer {before} before, {after} after (nothing stored; the client cannot tell).",
        )
        _notes.append(f"flag-off-events-204: DB rows {before} -> {after}.")
        r = record("flag-off-activity-delete-200", "DELETE", ACTIVITY, token=fo)
        annotate(
            r,
            f"Clear is never gated by the flag: it deleted the {before} row(s) stored while the "
            f"flag was ON. DB rows after: {event_count(fo_id)}.",
        )
        record(
            "flag-off-businesses-still-200",
            "GET",
            BIZ + "?page_size=2",
            token=fo,
            note="Ranked reads are not affected by the events flag.",
        )
        start_server()  # back to the default (ON)
        record(
            "flag-on-again-events-204",
            "POST",
            EVENTS,
            token=fo,
            body={"events": [ev("impression", "post", pinned_id, position=0)]},
        )
        _notes.append(
            f"flag-on-again-events-204: DB rows for that customer now {event_count(fo_id)}."
        )
    else:
        _notes.append("flag-off pass skipped (CAPTURE_MANAGE_SERVER=0).")


# ---------------------------------------------------------------- B2 (appended later)
def b2_captures(ctx):  # noqa: ARG001
    """B2 sections (reactions, engagement, permalink, attribution) are added here."""
    return


# ---------------------------------------------------------------- index + main
def write_index():
    lines = [
        "# Explore B1 (and B2) live captures",
        "",
        "Real responses from the app run LOCALLY from the feature branch (throwaway Postgres "
        "database + throwaway Redis, uvicorn on :8101). NOT staging; a staging recapture follows "
        "after merge. Regenerate with `python scripts/capture_explore_b1b2.py`. Bearer tokens are "
        "placeholders; emails are `*@example.com`; ids and slugs are throwaway local values.",
        "",
        "| # | File | Scenario |",
        "|---|---|---|",
    ]
    for n, fname, scenario in _index:
        lines.append(f"| {n:02d} | `{fname}` | {scenario} |")
    lines += ["", "## Notes (DB row counts and limiter statuses)", ""]
    lines += [f"- {n}" for n in _notes]
    (OUT / "00-index.md").write_text("\n".join(lines) + "\n")
    print("00-index.md")


def main():
    try:
        start_server()
        ctx = seed()
        b1_captures(ctx)
        b2_captures(ctx)
    finally:
        stop_server()
    write_index()


if __name__ == "__main__":
    main()
