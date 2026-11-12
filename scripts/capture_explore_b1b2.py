"""Capture REAL responses for the Explore B1 (and, appended later, B2) contract.

Writes docs/captures/explore-b1b2/NN-slug.json plus 00-index.md. Every payload, status and error
string in docs/fe-integration-guide-explore-b1b2.md is copied from these files.

Local, throwaway infrastructure only (never staging/prod): a scratch Postgres database migrated to
head, a throwaway Redis (so the 429 limiter captures are real), and a uvicorn this script starts
itself from the working tree (and restarts once with EXPLORE_EVENTS_ENABLED=false for the dark pass).
DATABASE_URL / REDIS_URL / ENCRYPTION_KEY / the dummy CI env are read from the environment.

    CAPTURE_API=http://127.0.0.1:8101 python scripts/capture_explore_b1b2.py

STAGING mode (B1 only, HTTP only, no DB/Redis/container; see capture_explore_staging.py):
    CAPTURE_MODE=staging CAPTURE_API=https://<staging host> CAPTURE_CONFIRM_HOST=<same host> \\
        python scripts/capture_explore_b1b2.py
    python scripts/capture_explore_b1b2.py --selftest   # offline guard/env checks, no request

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
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Staging mode and the offline self-check are dispatched before the local guard below, which
# would (rightly) refuse a staging host. Neither touches the local infrastructure code.
if "--selftest" in sys.argv:
    import capture_explore_staging

    capture_explore_staging.selftest()
    sys.exit(0)
if os.environ.get("CAPTURE_MODE", "local") == "staging":
    import capture_explore_staging

    capture_explore_staging.main()
    sys.exit(0)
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

# CAPTURE_PHASE=all (default) wipes the folder and runs B1 then B2. CAPTURE_PHASE=b2 keeps the
# existing B1 files, seeds a fresh database and appends the B2 captures numbered after them.
PHASE = os.environ.get("CAPTURE_PHASE", "all")
OUT.mkdir(parents=True, exist_ok=True)
if PHASE == "all":
    for old in OUT.glob("*"):
        if old.is_file():
            old.unlink()
_n = {"i": 0}
B2_FIRST = 55  # first B2 file number; B1 is 01-54 and is never touched by the b2 phase
LAST_B1_NOTE = "- flag-on-again-events-204:"
if PHASE == "b2":
    # Re-runnable: drop the previous B2 files, then resume numbering after the last B1 file.
    for old in OUT.glob("[0-9]*-*.json"):
        if int(old.name.split("-", 1)[0]) >= B2_FIRST:
            old.unlink()
    _n["i"] = max(int(f.name.split("-", 1)[0]) for f in OUT.glob("[0-9]*-*.json"))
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
    env.setdefault("CUSTOMER_FRONTEND_URL", "https://chat.example.com")  # placeholder host
    port = API.rsplit(":", 1)[1]
    log = open(SERVER_LOG, "ab")  # noqa: SIM115 - lives as long as the subprocess
    # The stub server is the real app with the model and retrieval patched out (no LLM call).
    _server["proc"] = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "capture_stub_server.py"), port],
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


def _send(method, path, *, token=None, body=None, headers=None, raw=None):
    """One request with no cookie jar, so a login never leaks into a later 'no token' call.

    `raw` sends the string as the body verbatim (for malformed JSON).
    """
    req_headers = dict(headers or {})
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    if raw is not None:
        req_headers["Content-Type"] = "application/json"
        r = httpx.request(method, API + path, headers=req_headers, content=raw, timeout=30)
    else:
        r = httpx.request(method, API + path, headers=req_headers, json=body, timeout=30)
    return r, req_headers


def record(
    name, method, path, *, token=None, body=None, headers=None, note="", write=True, raw=None
):
    r, req_headers = _send(method, path, token=token, body=body, headers=headers, raw=raw)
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
                "request": {
                    "method": method,
                    "path": path,
                    "headers": shown,
                    "body": raw if raw is not None else body,
                },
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


# ---------------------------------------------------------------- B2
CHANNELS = "/api/v1/customer/channels"
CONV_MESSAGE = "/api/v1/customer/conversations/message"
CHAT_MESSAGE = "/api/v1/chat/message"


def react_path(post_id):
    return f"{CHANNELS}/{post_id}/reaction"


def public_path(post_id):
    return f"/api/v1/public/channels/{post_id}"


def my_reaction_row(customer_id, post_id):
    rows = db(
        "SELECT reaction_type FROM channel_post_reactions "
        "WHERE post_id = :p AND customer_user_id = :c",
        p=post_id,
        c=customer_id,
    )
    return str(rows[0]["reaction_type"]) if rows else None


def reaction_total(customer_id):
    return db(
        "SELECT count(*) AS n FROM channel_post_reactions WHERE customer_user_id = :c",
        c=customer_id,
    )[0]["n"]


def clear_redis(pattern):
    import redis

    r = redis.Redis.from_url(os.environ["REDIS_URL"])
    for key in r.scan_iter(pattern):
        r.delete(key)


def ensure_chat_ready(tenant_id):
    """Give a seeded tenant the AI config + capabilities rows a chat message needs."""
    from app.db.models.tenant import Tenant, TenantAIConfig, TenantCapabilities
    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        tenant = s.get(Tenant, uuid.UUID(tenant_id))
        tenant.subscription_tier = "trial"
        tenant.subscription_status = "trialing"
        s.add(
            TenantAIConfig(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                brand_voice={},
                escalation_keywords=[],
                max_response_tokens=250,
                grounding_requirement=True,
            )
        )
        s.add(
            TenantCapabilities(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                can_create_tickets=True,
                can_access_analytics=True,
                can_upload_knowledge=True,
                max_conversations_per_month=1000,
            )
        )
        s.commit()
    finally:
        s.close()


def follow_in_db(customer_id, tenant_id):
    from app.db.models.customer_engagement import CustomerBusinessFollow
    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        s.add(
            CustomerBusinessFollow(
                customer_user_id=uuid.UUID(customer_id), tenant_id=uuid.UUID(tenant_id)
            )
        )
        s.commit()
    finally:
        s.close()


def b2_captures(ctx):
    t, p, c = ctx["t"], ctx["p"], ctx["c"]
    if "ife_new" not in p:
        add_posts(ctx)
    p["archived"] = make_post(t["ife"], "Archived post", age_hours=5, status="archived")
    p["unlisted_follow"] = make_post(t["unlisted2"], "Quiet notice", age_hours=4)
    p["suspended"] = make_post(t["suspended"], "Closed cafe post", age_hours=4)
    names = {v: k for k, v in p.items()}

    def label(post_id):
        return names.get(post_id, post_id)

    a_id, a = c["a"]
    b_id, b = c["b"]
    h_id, h = c["holdout"]
    e_id, e = c["e"]
    third_id, third = make_customer("third", variant="v1")
    neutral_id, neutral = make_customer("neutral", variant="v1")
    r1_id, r1 = make_customer("react", variant="v1")
    rl_id, rl = make_customer("react-limiter", variant="v1")
    clr_id, clr = make_customer("clear-reactions", variant="v1")
    ud_id, ud = make_customer("unlist-delete", variant="v1")
    ife_new = p["ife_new"]

    # ---- F5: each of the five types (customer R1 on a post nobody else touched)
    post = p["tailor"]
    for ty in ("upvote", "celebrate", "love", "neutral", "downvote"):
        r = record(f"reaction-put-{ty}", "PUT", react_path(post), token=r1, body={"type": ty})
        annotate(
            r,
            f"DB reaction_type stored for this customer and post: {my_reaction_row(r1_id, post)}.",
        )
    # replace love -> upvote
    record("reaction-replace-1-put-love", "PUT", react_path(post), token=r1, body={"type": "love"})
    r = record(
        "reaction-replace-2-put-upvote",
        "PUT",
        react_path(post),
        token=r1,
        body={"type": "upvote"},
        note="Same customer, same post: love is replaced by upvote (counts: love 1 -> 0, "
        "upvote 0 -> 1).",
    )
    rows = db(
        "SELECT count(*) AS n FROM channel_post_reactions WHERE post_id = :p AND customer_user_id = :c",
        p=post,
        c=r1_id,
    )[0]["n"]
    _notes.append(f"reaction replace: rows for (customer, post) after 5+2 PUTs = {rows} (unique).")
    record(
        "reaction-put-same-twice",
        "PUT",
        react_path(post),
        token=r1,
        body={"type": "upvote"},
        note="Repeating the identical PUT: 200, identical body, nothing changes.",
    )
    record("reaction-delete", "DELETE", react_path(post), token=r1)
    r = record(
        "reaction-delete-twice",
        "DELETE",
        react_path(post),
        token=r1,
        note="Second DELETE with no reaction left: still 200. DB reaction row: "
        f"{my_reaction_row(r1_id, post)}.",
    )
    record("reaction-put-no-token-401", "PUT", react_path(post), body={"type": "love"})
    record("reaction-delete-no-token-401", "DELETE", react_path(post))

    # ---- F5: 404s are identical for unknown, unlisted+unfollowed, archived, draft, suspended
    misses = [
        ("unknown-post", str(uuid.uuid4())),
        ("unlisted-tenant-unfollowed", p["unlisted"]),
        ("archived-post", p["archived"]),
        ("draft-post", p["draft"]),
        ("suspended-tenant", p["suspended"]),
    ]
    bodies = set()
    for slug, pid in misses:
        for method, body in (("PUT", {"type": "love"}), ("DELETE", None)):
            r = record(
                f"reaction-{method.lower()}-{slug}-404", method, react_path(pid), token=a, body=body
            )
            bodies.add(json.dumps(r.json(), sort_keys=True))
    _notes.append(f"reaction 404 bodies across 10 requests: {len(bodies)} distinct body/bodies.")
    record(
        "reaction-put-malformed-uuid-422",
        "PUT",
        react_path("not-a-uuid"),
        token=a,
        body={"type": "love"},
    )
    record(
        "reaction-put-422-unknown-type", "PUT", react_path(post), token=r1, body={"type": "like"}
    )
    record(
        "reaction-put-422-extra-key",
        "PUT",
        react_path(post),
        token=r1,
        body={"type": "love", "x": 1},
    )
    record("reaction-put-422-missing-type", "PUT", react_path(post), token=r1, body={})
    _notes.append(f"R1 reaction rows after the 422s: {reaction_total(r1_id)} (nothing stored).")

    # ---- F5 429: PUT and DELETE share one bucket of 60 per minute per customer
    statuses = []
    for i in range(60):
        method = "PUT" if i % 2 == 0 else "DELETE"
        r, _ = _send(
            method, react_path(post), token=rl, body={"type": "love"} if method == "PUT" else None
        )
        statuses.append(r.status_code)
    record(
        "reaction-61st-put-429",
        "PUT",
        react_path(post),
        token=rl,
        body={"type": "love"},
        note=f"Fresh customer: 30 PUT and 30 DELETE alternated first, statuses {sorted(set(statuses))}; "
        "the 61st write inside 60 s is refused.",
    )
    record(
        "reaction-62nd-delete-429",
        "DELETE",
        react_path(post),
        token=rl,
        note="The same bucket also refuses DELETE.",
    )
    _notes.append(f"reaction limiter: first 60 mixed PUT/DELETE statuses {sorted(set(statuses))}.")

    # ---- follower of an unlisted tenant: visible, share_url null
    r = _send("POST", f"/api/v1/customer/follows/{t['unlisted2']}", token=b)[0]
    if r.status_code >= 400:
        follow_in_db(b_id, t["unlisted2"])
        _notes.append(
            f"follow of unlisted tenant via API answered {r.status_code}; row inserted directly."
        )
    else:
        _notes.append(f"follow of an unlisted tenant via the API answered {r.status_code}.")
    uf = p["unlisted_follow"]
    record(
        "channels-detail-unlisted-tenant-follower-200",
        "GET",
        f"{CHANNELS}/{uf}",
        token=b,
        note="Customer B follows an UNLISTED tenant: the post stays readable and engagement.share_url is null.",
    )
    record(
        "channels-detail-unlisted-tenant-unfollowed-404",
        "GET",
        f"{CHANNELS}/{p['unlisted']}",
        token=a,
        note="Customer A does not follow the unlisted tenant: 404, as for an unknown id.",
    )
    record("channels-detail-unknown-404", "GET", f"{CHANNELS}/{uuid.uuid4()}", token=a)
    record(
        "reaction-put-unlisted-tenant-follower-200",
        "PUT",
        react_path(uf),
        token=b,
        body={"type": "celebrate"},
        note="A follower of the unlisted tenant can react; share_url is null (unlisted tenants have no public link).",
    )

    # ---- privacy proof on one post
    def column_note(r, who):
        ids = [label(x["id"]) for x in r.json()["posts"]]
        return f"{who}'s column holds: {ids}. '{label(ife_new)}' present: {ife_new in [x['id'] for x in r.json()['posts']]}."

    r = record("privacy-1-a-column-before", "GET", POSTS, token=a)
    annotate(r, "Before any reaction. " + column_note(r, "A"))
    record(
        "privacy-2-e-put-celebrate", "PUT", react_path(ife_new), token=e, body={"type": "celebrate"}
    )
    record("privacy-3-holdout-put-love", "PUT", react_path(ife_new), token=h, body={"type": "love"})
    record(
        "privacy-4-b-put-upvote",
        "PUT",
        react_path(ife_new),
        token=b,
        body={"type": "upvote"},
        note="Customer B upvotes the post. Counts now: upvote 1, celebrate 1, love 1.",
    )
    r = record(
        "privacy-5-a-put-downvote",
        "PUT",
        react_path(ife_new),
        token=a,
        body={"type": "downvote"},
        note="Customer A downvotes. The response has no downvote count and counts are unchanged; "
        "my_reaction is 'downvote' for A only.",
    )
    record(
        "privacy-6-a-detail",
        "GET",
        f"{CHANNELS}/{ife_new}",
        token=a,
        note="A's own view: my_reaction is downvote; counts have only the three positive keys.",
    )
    record(
        "privacy-7-b-detail",
        "GET",
        f"{CHANNELS}/{ife_new}",
        token=b,
        note="B's view of the same post: my_reaction is upvote; no trace of A's downvote.",
    )
    record(
        "privacy-8-third-detail",
        "GET",
        f"{CHANNELS}/{ife_new}",
        token=third,
        note="A third customer who never reacted: my_reaction is null; same counts.",
    )
    record(
        "privacy-9-a-channels-list",
        "GET",
        CHANNELS,
        token=a,
        note="GET /customer/channels (following_only default true) as A: engagement sits next to the other post fields.",
    )
    record(
        "privacy-10-b-channels-list",
        "GET",
        CHANNELS + "?following_only=false&limit=30",
        token=b,
        note="B with following_only=false: all listed tenants' posts plus followed ones; posts nobody reacted to carry zeros.",
    )
    r = record("privacy-11-a-column-after-downvote", "GET", POSTS, token=a)
    annotate(r, "After A's downvote. " + column_note(r, "A"))
    r = record("privacy-12-b-column", "GET", POSTS, token=b)
    annotate(r, "B upvoted, so nothing is hidden. " + column_note(r, "B"))
    r = record("privacy-13-third-column", "GET", POSTS, token=third)
    annotate(r, column_note(r, "The third customer"))
    r = record(
        "privacy-14-a-undo-delete-reaction",
        "DELETE",
        react_path(ife_new),
        token=a,
        note="Undo: A removes the downvote.",
    )
    r = record("privacy-15-a-column-after-undo", "GET", POSTS, token=a)
    annotate(r, "After Undo. " + column_note(r, "A"))
    r = record(
        "privacy-16-neutral-put",
        "PUT",
        react_path(ife_new),
        token=neutral,
        body={"type": "neutral"},
        note="Neutral is stored but never counted or shown to anyone.",
    )
    r = record("privacy-17-neutral-customer-column", "GET", POSTS, token=neutral)
    annotate(
        r,
        "Shape only (ranking effect not asserted live). " + column_note(r, "The neutral customer"),
    )
    record(
        "privacy-18-posts-column-engagement-sibling",
        "GET",
        POSTS + "?limit=2",
        token=b,
        note="GET /customer/explore/channel-posts with engagement.",
    )
    _notes.append(
        "privacy proof DB: A's row now "
        f"{my_reaction_row(a_id, ife_new)}; B's {my_reaction_row(b_id, ife_new)}; "
        f"neutral customer's {my_reaction_row(neutral_id, ife_new)}."
    )

    # ---- Clear activity leaves reactions
    record("clear-1-put-upvote", "PUT", react_path(p["fit"]), token=clr, body={"type": "upvote"})
    _send(
        "POST", EVENTS, token=clr, body={"events": [ev("impression", "post", p["fit"], position=0)]}
    )
    ev_before, rx_before = event_count(clr_id), reaction_total(clr_id)
    r = record("clear-2-delete-activity", "DELETE", ACTIVITY, token=clr)
    ev_after, rx_after = event_count(clr_id), reaction_total(clr_id)
    annotate(
        r,
        f"DB for this customer: events {ev_before} -> {ev_after}, reactions {rx_before} -> {rx_after} "
        "(reactions are not deleted).",
    )
    _notes.append(
        f"Clear activity: events {ev_before} -> {ev_after}, reactions {rx_before} -> {rx_after}."
    )
    record("clear-3-detail-still-shows-reaction", "GET", f"{CHANNELS}/{p['fit']}", token=clr)

    # ---- tenant unlisted after the reaction: DELETE still removes the row
    tmp_t = make_tenant("Temp Cafe", category="food_beverage")
    tmp_p = make_post(tmp_t, "Temp post", age_hours=2)
    record("unlist-1-put-love", "PUT", react_path(tmp_p), token=ud, body={"type": "love"})
    record("unlist-2-permalink-before-200", "GET", public_path(tmp_p))
    rows_before = reaction_total(ud_id)
    db("UPDATE tenants SET is_publicly_listed = false WHERE id = :t", t=tmp_t)
    record(
        "unlist-3-permalink-after-404",
        "GET",
        public_path(tmp_p),
        note="The tenant was unlisted a moment ago: the link is 404 at once (a CDN may still hold a 200 for up to 60 s).",
    )
    record("unlist-4-put-after-404", "PUT", react_path(tmp_p), token=ud, body={"type": "celebrate"})
    r = record("unlist-5-delete-after", "DELETE", react_path(tmp_p), token=ud)
    rows_after = reaction_total(ud_id)
    annotate(
        r,
        f"DB reactions for this customer: {rows_before} before, {rows_after} after. The row is removed "
        "even though the response is 404 (the post is no longer visible to this customer).",
    )
    _notes.append(f"DELETE after tenant unlisted: DB reactions {rows_before} -> {rows_after}.")

    # ---- permalink F6
    record(
        "permalink-200",
        "GET",
        public_path(ife_new),
        note="No token. Reactions at this point: upvote 1, celebrate 1, love 1 (A's downvote undone, neutral not counted).",
    )
    record(
        "permalink-200-with-token-ignored",
        "GET",
        public_path(ife_new),
        token=a,
        note="A token is ignored: no my_reaction, same body.",
    )
    pbodies = set()
    for slug, pid in (
        ("unlisted-tenant", p["unlisted"]),
        ("archived", p["archived"]),
        ("draft", p["draft"]),
        ("suspended-tenant", p["suspended"]),
        ("unknown", str(uuid.uuid4())),
    ):
        r = record(f"permalink-404-{slug}", "GET", public_path(pid))
        pbodies.add(json.dumps(r.json(), sort_keys=True))
    _notes.append(f"permalink 404 bodies across 5 requests: {len(pbodies)} distinct.")
    record("permalink-422-malformed-uuid", "GET", public_path("not-a-uuid"))
    clear_redis("*http_public_channel*")
    statuses = []
    for _ in range(120):
        r, _ = _send("GET", public_path(ife_new))
        statuses.append(r.status_code)
    record(
        "permalink-121st-request-429",
        "GET",
        public_path(ife_new),
        note=f"After clearing this IP's counter, 120 requests answered {sorted(set(statuses))}; the 121st in 60 s is refused.",
    )
    _notes.append(f"permalink limiter: first 120 requests statuses {sorted(set(statuses))}.")
    clear_redis("*http_public_channel*")

    # ---- F8 attribution (LLM stubbed in the server process)
    ensure_chat_ready(t["ife"])
    meta = {"post_id": ife_new, "position": 2, "ranked": True, "reason": "following"}

    def stored(session_id):
        rows = db(
            "SELECT source, source_meta FROM conversation_sessions WHERE id = :i", i=session_id
        )
        return rows[0] if rows else None

    def chat(name, body, *, token=None, path=CHAT_MESSAGE, note=""):
        r = record(name, "POST", path, token=token, body=body, note=note)
        sid = r.json().get("session_id") if r.status_code == 200 else None
        if sid:
            row = stored(sid)
            annotate(
                r,
                (note + " " if note else "")
                + f"Stored in conversation_sessions (direct DB read): {json.dumps(row)}",
            )
            _notes.append(f"{name}: stored {json.dumps(row)}")
        return r, sid

    guest_body = {
        "message": "Is the weekend special still on?",
        "tenant_id": t["ife"],
        "user_identifier": "guest-capture-1",
        "source": "explore_channel_post",
        "source_meta": meta,
    }
    r, guest_sid = chat(
        "attribution-guest-chat-message",
        guest_body,
        note="Guest path POST /api/v1/chat/message, no token.",
    )
    record(
        "attribution-guest-reused-session-keeps-source",
        "POST",
        CHAT_MESSAGE,
        body={
            **guest_body,
            "session_id": guest_sid,
            "source": "explore_browse",
            "source_meta": {"ranked": False},
        },
        note="Second message in the same session with a different source: ignored, the first one stays. ",
    )
    if guest_sid:
        annotate_last = OUT / _index[-1][1]
        d = json.loads(annotate_last.read_text())
        d[
            "note"
        ] += f"Stored after the second message (direct DB read): {json.dumps(stored(guest_sid))}"
        annotate_last.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
    chat(
        "attribution-customer-a-conversations-message",
        {
            "message": "Is the weekend special still on?",
            "tenant_id": t["ife"],
            "source": "explore_channel_post",
            "source_meta": meta,
        },
        token=a,
        path=CONV_MESSAGE,
        note="Signed-in customer A, the path the Explore Message flow uses.",
    )
    chat(
        "attribution-malformed-source-list-200",
        {
            "message": "hello",
            "tenant_id": t["ife"],
            "user_identifier": "guest-capture-2",
            "source": ["x"],
        },
    )
    chat(
        "attribution-malformed-source-meta-string-200",
        {
            "message": "hello",
            "tenant_id": t["ife"],
            "user_identifier": "guest-capture-3",
            "source": "explore_channel_post",
            "source_meta": "abc",
        },
    )
    chat(
        "attribution-unknown-source-200",
        {
            "message": "hello",
            "tenant_id": t["ife"],
            "user_identifier": "guest-capture-4",
            "source": "from_mars",
        },
    )
    chat(
        "attribution-bad-post-id-200",
        {
            "message": "hello",
            "tenant_id": t["ife"],
            "user_identifier": "guest-capture-5",
            "source": "explore_channel_post",
            "source_meta": {"post_id": "not-a-uuid", "position": 1},
        },
    )
    record(
        "attribution-sessions-bootstrap-exposes-source",
        "POST",
        "/api/v1/chat/sessions",
        body={
            "tenant_id": t["ife"],
            "user_identifier": "guest-capture-6",
            "source": "explore_channel_post",
            "source_meta": meta,
        },
        note="The visitor bootstrap response carries source but no source_meta.",
    )
    record(
        "attribution-customer-conversations-list-no-source",
        "GET",
        "/api/v1/customer/conversations",
        token=a,
        note="The customer's conversation list does not expose source or source_meta.",
    )

    # ---- dark pass (EXPLORE_INTERACTIONS_ENABLED=false): needs a restart
    if MANAGE_SERVER:
        start_server({"EXPLORE_INTERACTIONS_ENABLED": "false"})
        record(
            "dark-reaction-put-404",
            "PUT",
            react_path(ife_new),
            token=b,
            body={"type": "love"},
            note="Server restarted with EXPLORE_INTERACTIONS_ENABLED=false. The route is gone: plain Not Found.",
        )
        record("dark-reaction-delete-404", "DELETE", react_path(ife_new), token=b)
        record(
            "dark-reaction-put-no-token-404",
            "PUT",
            react_path(ife_new),
            body={"type": "love"},
            note="The flag check runs before authentication: 404, not 401.",
        )
        record(
            "dark-reaction-put-malformed-json-422",
            "PUT",
            react_path(ife_new),
            token=b,
            raw="{not json",
            note="TRAP: while the interactions flag is OFF, a body that is not valid JSON still answers 422 json_invalid instead of 404 (the request body is parsed before the dark route is skipped). A client should not rely on a 422 here.",
        )
        record(
            "dark-reaction-put-wrong-type-404",
            "PUT",
            react_path(ife_new),
            token=b,
            body={"type": "like"},
            note="Same dark route with a body that is valid JSON but fails validation: 404 Not Found, not 422. Only a body that is not JSON at all reaches 422 (see the previous capture).",
        )
        record("dark-permalink-404", "GET", public_path(ife_new))
        r = record(
            "dark-channels-list",
            "GET",
            CHANNELS + "?following_only=false&limit=30",
            token=b,
            note="Engagement is still present with the real counts and my_reaction; share_url is null on every post.",
        )
        record("dark-channels-detail", "GET", f"{CHANNELS}/{ife_new}", token=b)
        record("dark-explore-column", "GET", POSTS + "?limit=2", token=b)
        _notes.append(
            "dark pass: B's DB row on the post is still "
            f"{my_reaction_row(b_id, ife_new)} (the flag hides routes; it does not delete rows)."
        )
        start_server()
        record(
            "flag-on-again-reaction-put-200",
            "PUT",
            react_path(ife_new),
            token=b,
            body={"type": "upvote"},
        )
    else:
        _notes.append("dark pass skipped (CAPTURE_MANAGE_SERVER=0).")


# ---------------------------------------------------------------- index + main
def write_index():
    if PHASE == "b2":
        old = (OUT / "00-index.md").read_text()
        head, _, notes = old.partition("\n## Notes")
        # Drop the previous B2 rows and notes so a re-run replaces them instead of appending.
        head = "\n".join(
            ln
            for ln in head.split("\n")
            if not (
                ln.startswith("| ")
                and ln[2:].split(" ", 1)[0].isdigit()
                and int(ln[2:].split(" ", 1)[0]) >= B2_FIRST
            )
        )
        kept, seen = [], False
        for ln in notes.split("\n"):
            if seen:
                break
            kept.append(ln)
            seen = ln.startswith(LAST_B1_NOTE)
        notes = "\n".join(kept)
        rows = [f"| {n:02d} | `{fname}` | {scenario} |" for n, fname, scenario in _index]
        new_notes = [f"- {n}" for n in _notes]
        (OUT / "00-index.md").write_text(
            head.rstrip("\n")
            + "\n"
            + "\n".join(rows)
            + "\n\n## Notes"
            + notes.rstrip("\n")
            + "\n"
            + "\n".join(new_notes)
            + "\n"
        )
        print("00-index.md (B2 rows appended)")
        return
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
        if PHASE == "all":
            b1_captures(ctx)
        b2_captures(ctx)
    finally:
        stop_server()
    write_index()


if __name__ == "__main__":
    main()
