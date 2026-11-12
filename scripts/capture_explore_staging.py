"""STAGING mode of scripts/capture_explore_b1b2.py: the Explore B1 captures over HTTP only.

    CAPTURE_MODE=staging python scripts/capture_explore_b1b2.py
    python scripts/capture_explore_b1b2.py --selftest        # offline, no request, no env needed

No database, no Redis, no container: every datum comes through the public API of the host named in
CAPTURE_API. Credentials are read ONLY from environment variables (names listed in ENV_* below) and
are never printed, written or logged. Output: docs/captures/explore-b1b2-staging/NN-slug.json and
00-index.md.

Safety: before any request, `preflight()` (1) checks the env var NAMES (prints names only, never
values) and (2) applies the staging guard: the CAPTURE_API host, split on '.' and '-', must have a
label in STAGING_LABELS and CAPTURE_CONFIRM_HOST must equal the host exactly. Production and any
localhost are refused.

Data comes from one of: (a) tenant admin logins (the script publishes a few '[capture]' channel
posts and archives them in a `finally`), or (b) pre-created ids in CAPTURE_POST_IDS and
CAPTURE_UNLISTED_POST_ID. Publishing a post makes the API enqueue its follower notification job, so
followers of the capture tenant may receive the usual new-post email.

The 429 captures run last and burn the staging limiter budget of customer B for about 60 s.
"""

import json
import os
import re
import secrets
import statistics
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

STAGING_LABELS = frozenset({"staging", "stage", "dev", "test", "qa", "sandbox", "preview"})
PLACEHOLDER_HOST = "https://staging-api.example.com"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "captures" / "explore-b1b2-staging"

ENV_REQUIRED = (
    "CAPTURE_API",
    "CAPTURE_CONFIRM_HOST",
    "CAPTURE_CUSTOMER_A_EMAIL",
    "CAPTURE_CUSTOMER_A_PASSWORD",
    "CAPTURE_CUSTOMER_B_EMAIL",
    "CAPTURE_CUSTOMER_B_PASSWORD",
)
ENV_ONE_OF = {
    "(a) tenant admin logins": (
        "CAPTURE_TENANT_LISTED_ADMIN_EMAIL",
        "CAPTURE_TENANT_LISTED_ADMIN_PASSWORD",
        "CAPTURE_TENANT_UNLISTED_ADMIN_EMAIL",
        "CAPTURE_TENANT_UNLISTED_ADMIN_PASSWORD",
    ),
    "(b) pre-created post ids": ("CAPTURE_POST_IDS", "CAPTURE_UNLISTED_POST_ID"),
}
ENV_OPTIONAL = ("CAPTURE_CUSTOMER_C_EMAIL", "CAPTURE_CUSTOMER_C_PASSWORD")

KEEP_HEADERS = ("content-type", "cache-control", "retry-after", "vary", "www-authenticate")
PREFS = "/api/v1/customer/explore/preferences"
BIZ = "/api/v1/customer/explore/businesses"
POSTS = "/api/v1/customer/explore/channel-posts"
EVENTS = "/api/v1/customer/explore/events"
ACTIVITY = "/api/v1/customer/explore/activity"
CUSTOMER_LOGIN = "/api/v1/customer/auth/login"
TENANT_LOGIN = "/api/v1/auth/login"
TENANT_CHANNELS = "/api/v1/tenant/channels"


# ---------------------------------------------------------------- preflight (pure, testable)
def missing_env(env) -> dict:
    """Names of missing variables, grouped. Never reads a value beyond 'is it non-empty'."""

    def has(name):
        return bool((env.get(name) or "").strip())

    required = [n for n in ENV_REQUIRED if not has(n)]
    sets_ok = [all(has(n) for n in names) for names in ENV_ONE_OF.values()]
    one_of = {}
    if not any(sets_ok):
        one_of = {label: [n for n in names if not has(n)] for label, names in ENV_ONE_OF.items()}
    c_set = [has(n) for n in ENV_OPTIONAL]
    # Customer C is optional, but half a pair is a mistake worth flagging as missing.
    optional = [n for n, ok in zip(ENV_OPTIONAL, c_set, strict=True) if not ok]
    c_half = any(c_set) and not all(c_set)
    return {"required": required, "one_of": one_of, "optional": optional, "c_half": c_half}


def format_missing(m: dict) -> str:
    lines = []
    if m["required"]:
        lines.append("REQUIRED (missing):")
        lines += [f"  - {n}" for n in m["required"]]
    if m["one_of"]:
        lines.append("ONE OF these two data paths must be complete (missing names shown):")
        for label, names in m["one_of"].items():
            lines.append(f"  {label}:")
            lines += [f"    - {n}" for n in names]
    if m["c_half"]:
        lines.append("CUSTOMER C is half set; set both or neither (missing):")
        lines += [f"  - {n}" for n in m["optional"]]
    elif m["optional"] and (m["required"] or m["one_of"]):
        lines.append("OPTIONAL (not set, fine to skip):")
        lines += [f"  - {n}" for n in m["optional"]]
    return "\n".join(lines)


def env_ok(m: dict) -> bool:
    return not (m["required"] or m["one_of"] or m["c_half"])


def check_staging_guard(api: str | None, confirm_host: str | None) -> tuple[bool, str, str | None]:
    """(ok, reason, host). Reason never contains the confirm value."""
    if not api:
        return False, "CAPTURE_API is not set", None
    try:
        parsed = urlparse(api)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return False, "CAPTURE_API is not a valid URL", None
    if parsed.scheme != "https":
        return False, "CAPTURE_API must be https", host or None
    if not host:
        return False, "CAPTURE_API has no host", None
    if host == "localhost" or host.endswith(".localhost") or host.replace(".", "").isdigit():
        return False, "staging mode refuses localhost and IP addresses", host
    if ":" in host:  # bare IPv6
        return False, "staging mode refuses IP addresses", host
    labels = set(re.split(r"[.-]", host))
    if not labels & STAGING_LABELS:
        return False, f"host {host!r} has no staging label {sorted(STAGING_LABELS)}", host
    if not confirm_host or confirm_host != host:
        return False, "CAPTURE_CONFIRM_HOST does not equal the CAPTURE_API host exactly", host
    return True, "ok", host


def preflight(env=None) -> str:
    """Exit non-zero (no request made) unless env names and the guard pass. Returns the API URL."""
    env = os.environ if env is None else env
    m = missing_env(env)
    if not env_ok(m):
        sys.exit("capture (staging) cannot start; env var NAMES missing:\n" + format_missing(m))
    ok, reason, _ = check_staging_guard(env.get("CAPTURE_API"), env.get("CAPTURE_CONFIRM_HOST"))
    if not ok:
        sys.exit(f"capture (staging) refuses to run: {reason}")
    return env["CAPTURE_API"].rstrip("/")


# ---------------------------------------------------------------- selftest
def selftest() -> None:
    g = check_staging_guard
    assert g("https://staging-api.luranai.com", "staging-api.luranai.com")[0]
    assert g("https://staging-api.luranai.com/", "staging-api.luranai.com")[0]
    assert g("https://api.staging.luranai.com", "api.staging.luranai.com")[0]
    assert g("https://qa.example.org", "qa.example.org")[0]
    assert not g("https://api.luranai.com", "api.luranai.com")[0]  # production
    assert not g("https://luranai.com", "luranai.com")[0]
    assert not g("https://staging-api.luranai.com", "api.luranai.com")[0]  # confirm mismatch
    assert not g("https://staging-api.luranai.com", None)[0]
    assert not g("https://staging-api.luranai.com", "")[0]
    assert not g("https://staging-api.luranai.com", "Staging-API.luranai.com")[0]
    assert not g("http://localhost:8101", "localhost")[0]
    assert not g("http://staging.localhost", "staging.localhost")[0]
    assert not g("https://dev.localhost", "dev.localhost")[0]
    assert not g("http://127.0.0.1:8101", "127.0.0.1")[0]
    assert not g("http://staging-api.luranai.com", "staging-api.luranai.com")[0]  # not https
    assert not g("https://[::1]", "::1")[0]
    assert not g(None, "x")[0]
    assert not g("https://mystagingapi.luranai.com", "mystagingapi.luranai.com")[0]  # not a label

    full = {n: "x" for n in ENV_REQUIRED}
    full.update({n: "x" for n in ENV_ONE_OF["(b) pre-created post ids"]})
    assert env_ok(missing_env(full))
    a_only = {n: "x" for n in ENV_REQUIRED}
    a_only.update({n: "x" for n in ENV_ONE_OF["(a) tenant admin logins"]})
    assert env_ok(missing_env(a_only))
    m = missing_env({})
    assert m["required"] == list(ENV_REQUIRED) and not env_ok(m)
    assert set(m["one_of"]) == set(ENV_ONE_OF)
    assert "CAPTURE_POST_IDS" in format_missing(m)
    half = dict(full, CAPTURE_CUSTOMER_C_EMAIL="x")
    mh = missing_env(half)
    assert mh["c_half"] and not env_ok(mh)
    # Names only: a value must never reach the message.
    secret = "selftest-" + secrets.token_urlsafe(
        16
    )  # generated at runtime: no literal secret-shaped string
    msg = format_missing(missing_env({"CAPTURE_CUSTOMER_A_PASSWORD": secret}))
    assert secret not in msg and "CAPTURE_CUSTOMER_A_PASSWORD" not in msg
    assert "CAPTURE_CUSTOMER_A_EMAIL" in msg
    # preflight exits (non-zero string exit) before any request on a bad env.
    for bad in ({}, dict(full, CAPTURE_API="https://api.luranai.com")):
        try:
            preflight(bad)
        except SystemExit as exc:
            assert exc.code, "preflight must exit non-zero"
        else:
            raise AssertionError("preflight accepted a bad env")
    good = dict(
        full,
        CAPTURE_API="https://staging-api.luranai.com",
        CAPTURE_CONFIRM_HOST="staging-api.luranai.com",
    )
    assert preflight(good) == "https://staging-api.luranai.com"
    # Sanitiser keeps structure and replaces only identifying values.
    cap = [
        {
            "request": {"path": "/x", "body": {"subject_id": "T1"}},
            "response": {
                "body": {
                    "businesses": [
                        {
                            "tenant_id": "T1",
                            "public_slug": "real-slug",
                            "display_name": "Real Name",
                            "description": "d",
                            "is_followed": True,
                        }
                    ]
                }
            },
        }
    ]
    mapping = build_placeholder_map(cap)
    out = apply_placeholders(json.dumps(cap), mapping)
    assert "T1" not in out and "real-slug" not in out and "Real Name" not in out
    assert '"is_followed": true' in out
    print("selftest ok")


# ---------------------------------------------------------------- placeholders
IDENTIFYING = {
    "tenant_id": "tenant",
    "public_slug": "slug",
    "business_slug": "slug",
    "display_name": "name",
    "business_name": "name",
}
URL_KEYS = ("widget_logo_url", "business_logo_url", "cover_image_url", "cta_url")
FREE_TEXT_KEYS = ("description", "support_headline", "support_subheadline")


def build_placeholder_map(captures: list) -> dict[str, str]:
    """Real value -> placeholder, for fields that identify a real business."""
    mapping: dict[str, str] = {}
    counts = {"tenant": 0, "slug": 0, "name": 0, "text": 0, "url": 0, "post": 0}

    def put(kind, value, make):
        if isinstance(value, str) and value and value not in mapping:
            counts[kind] += 1
            mapping[value] = make(counts[kind])

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in IDENTIFYING:
                    kind = IDENTIFYING[k]
                    makers = {
                        "tenant": lambda n: f"00000000-0000-4000-8000-{n:012d}",
                        "slug": lambda n: f"business-{n}",
                        "name": lambda n: f"Business {n}",
                    }
                    put(kind, v, makers[kind])
                elif k in FREE_TEXT_KEYS:
                    put("text", v, lambda n: f"Placeholder business text {n}")
                elif k in URL_KEYS:
                    put("url", v, lambda n: f"https://cdn.example.com/placeholder-{n}.png")
                elif k in ("title", "excerpt") and isinstance(v, str) and "[capture]" not in v:
                    put("post", v, lambda n: f"Placeholder post text {n}")
                walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(captures)
    return mapping


def apply_placeholders(text: str, mapping: dict[str, str]) -> str:
    """Replace whole JSON string values (quoted), longest first, never substrings."""
    for real in sorted(mapping, key=len, reverse=True):
        text = text.replace(json.dumps(real, ensure_ascii=False), json.dumps(mapping[real]))
        text = text.replace(json.dumps(real), json.dumps(mapping[real]))
    return text


# ---------------------------------------------------------------- the run
class Run:
    def __init__(self, api: str, env) -> None:
        import httpx

        self.httpx = httpx
        self.api = api
        self.env = env
        self.captures: list[dict] = []
        self.notes: list[str] = []
        self.secrets: list[str] = []  # tokens, passwords, real emails: scrubbed from every output
        self.email_map: dict[str, str] = {}
        self.cleanup: list = []

    # -- plumbing
    def request(self, method, path, *, token=None, body=None, raw=None):
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        t0 = time.perf_counter()
        if raw is not None:
            headers["Content-Type"] = "application/json"
            r = self.httpx.request(
                method, self.api + path, headers=headers, content=raw, timeout=30
            )
        else:
            r = self.httpx.request(method, self.api + path, headers=headers, json=body, timeout=30)
        r.elapsed_ms = (time.perf_counter() - t0) * 1000
        return r, headers

    def record(self, name, method, path, *, token=None, body=None, note=""):
        r, headers = self.request(method, path, token=token, body=body)
        try:
            resp_body = r.json() if r.content else None
        except ValueError:
            resp_body = r.text
        shown = {
            k: ("Bearer <jwt-placeholder>" if k.lower() == "authorization" else v)
            for k, v in headers.items()
        }
        self.captures.append(
            {
                "scenario": name,
                "note": note,
                "request": {"method": method, "path": path, "headers": shown, "body": body},
                "response": {
                    "status": r.status_code,
                    "headers": {k: v for k, v in r.headers.items() if k.lower() in KEEP_HEADERS},
                    "body": resp_body,
                },
            }
        )
        print(f"{len(self.captures):02d}-{name}: {r.status_code}")
        return r

    def annotate(self, note):
        self.captures[-1]["note"] = note

    # -- logins
    def login_customer(self, email, password):
        r = self.httpx.post(
            self.api + CUSTOMER_LOGIN, json={"email": email, "password": password}, timeout=30
        )
        if r.status_code != 200:
            sys.exit(f"customer login failed with HTTP {r.status_code}; check the CAPTURE_* inputs")
        token = r.cookies.get("customer_access_token")
        if not token:
            for line in r.headers.get_list("set-cookie"):
                if line.startswith("customer_access_token="):
                    token = line.split("=", 1)[1].split(";", 1)[0]
        if not token:
            sys.exit("customer login did not return the access cookie")
        self.secrets.append(token)
        return token

    def login_admin(self, email, password):
        r = self.httpx.post(
            self.api + TENANT_LOGIN, json={"email": email, "password": password}, timeout=30
        )
        if r.status_code != 200:
            sys.exit(f"tenant admin login failed with HTTP {r.status_code}")
        token = r.json()["access_token"]
        self.secrets.append(token)
        return token

    # -- data
    def make_data(self):
        """(visible_post_ids, unlisted_post_id). Registers archive cleanup for created posts."""
        env = self.env
        if env.get("CAPTURE_POST_IDS"):
            ids = [p.strip() for p in env["CAPTURE_POST_IDS"].split(",") if p.strip()]
            return ids, env["CAPTURE_UNLISTED_POST_ID"].strip()
        listed = self.login_admin(
            env["CAPTURE_TENANT_LISTED_ADMIN_EMAIL"], env["CAPTURE_TENANT_LISTED_ADMIN_PASSWORD"]
        )
        unlisted = self.login_admin(
            env["CAPTURE_TENANT_UNLISTED_ADMIN_EMAIL"],
            env["CAPTURE_TENANT_UNLISTED_ADMIN_PASSWORD"],
        )

        def publish(token, title, pinned=False):
            r, _ = self.request(
                "POST",
                TENANT_CHANNELS,
                token=token,
                body={
                    "title": title,
                    "excerpt": f"{title} (temporary capture post, archived at the end)",
                    "content": f"{title}. Temporary post written by the capture script.",
                    "is_pinned": pinned,
                    "publish_now": True,
                },
            )
            if r.status_code != 201:
                sys.exit(f"creating a capture post failed with HTTP {r.status_code}")
            pid = r.json()["id"]
            self.cleanup.append((token, pid))
            return pid

        ids = [
            publish(listed, "[capture] Pinned update", pinned=True),
            publish(listed, "[capture] Second update"),
            publish(listed, "[capture] Third update"),
            publish(listed, "[capture] Fourth update"),
        ]
        return ids, publish(unlisted, "[capture] Unlisted tenant update")

    def archive_created(self):
        for token, pid in self.cleanup:
            try:
                r, _ = self.request("POST", f"{TENANT_CHANNELS}/{pid}/archive", token=token)
                print(f"archive capture post: {r.status_code}")
            except Exception as exc:  # noqa: BLE001 - keep archiving the rest, report below
                print(f"archive capture post failed: {type(exc).__name__}", file=sys.stderr)

    # -- the captures
    def run(self):
        env = self.env
        a_email, b_email = env["CAPTURE_CUSTOMER_A_EMAIL"], env["CAPTURE_CUSTOMER_B_EMAIL"]
        self.email_map = {a_email: "customer-a@example.com", b_email: "customer-b@example.com"}
        self.secrets += [env["CAPTURE_CUSTOMER_A_PASSWORD"], env["CAPTURE_CUSTOMER_B_PASSWORD"]]
        has_c = bool(env.get("CAPTURE_CUSTOMER_C_EMAIL"))
        if has_c:
            self.email_map[env["CAPTURE_CUSTOMER_C_EMAIL"]] = "customer-c@example.com"
            self.secrets.append(env["CAPTURE_CUSTOMER_C_PASSWORD"])
        a = self.login_customer(a_email, env["CAPTURE_CUSTOMER_A_PASSWORD"])
        b = self.login_customer(b_email, env["CAPTURE_CUSTOMER_B_PASSWORD"])
        c = (
            self.login_customer(env["CAPTURE_CUSTOMER_C_EMAIL"], env["CAPTURE_CUSTOMER_C_PASSWORD"])
            if has_c
            else None
        )
        a_prefs, _ = self.request("GET", PREFS, token=a)
        a_was_on = bool(a_prefs.json().get("personalisation_enabled", True))
        try:
            visible_ids, unlisted_id = self.make_data()
            if not a_was_on:
                self.request("PUT", PREFS, token=a, body={"personalisation_enabled": True})
            self.b1(a, b, c, visible_ids, unlisted_id)
        finally:
            try:
                self.request("PUT", PREFS, token=a, body={"personalisation_enabled": a_was_on})
                self.request("DELETE", ACTIVITY, token=a)
            except Exception as exc:  # noqa: BLE001 - cleanup must not mask the real error
                print(f"cleanup of customer A failed: {type(exc).__name__}", file=sys.stderr)
            self.archive_created()
            self.finish()

    def b1(self, a, b, c, visible_ids, unlisted_id):
        from_ev = _ev
        # F1 businesses
        first = self.record(
            "businesses-default",
            "GET",
            BIZ,
            token=a,
            note="Customer A, staging data. Unlisted and suspended tenants are absent.",
        )
        items = first.json().get("businesses", []) if first.status_code == 200 else []
        tenant_id = items[0]["tenant_id"] if items else str(uuid.uuid4())
        q = items[0]["display_name"].split()[0].lower() if items else "a"
        category = next((i["category"] for i in items if i.get("category")), "food_beverage")
        variants = {"A": first.json().get("ranking_variant") if items else None}
        self.record("businesses-q", "GET", f"{BIZ}?q={q}", token=a)
        self.record("businesses-category", "GET", f"{BIZ}?category={category}", token=a)
        self.record("businesses-page-2", "GET", f"{BIZ}?page_size=3&page=2", token=a)
        self.record(
            "businesses-page-past-end",
            "GET",
            f"{BIZ}?page_size=3&page=9999",
            token=a,
            note="200 with an empty list; total/total_pages still describe the whole result.",
        )
        rb = self.record("businesses-customer-b", "GET", BIZ, token=b)
        variants["B"] = rb.json().get("ranking_variant") if rb.status_code == 200 else None
        if c:
            rc = self.record("businesses-customer-c", "GET", BIZ, token=c)
            variants["C"] = rc.json().get("ranking_variant") if rc.status_code == 200 else None
        self.notes.append(f"ranking_variant observed per account: {variants}.")
        if "default" in variants.values():
            self.notes.append(
                "holdout shape: the account(s) whose variant is 'default' above are the holdout "
                "captures (businesses-customer-b / -c)."
            )
        else:
            self.notes.append(
                "holdout shape: no captured account is in the holdout, not verified live."
            )
        self.record("businesses-bad-category-422", "GET", f"{BIZ}?category=nonsense", token=a)
        self.record("businesses-page-size-51-422", "GET", f"{BIZ}?page_size=51", token=a)
        self.record("businesses-page-0-422", "GET", f"{BIZ}?page=0", token=a)
        self.record("businesses-q-too-long-422", "GET", f"{BIZ}?q={'x' * 121}", token=a)
        self.record("businesses-no-token-401", "GET", BIZ)

        # F2 posts
        posts = self.record("posts-default", "GET", POSTS, token=a)
        self.record("posts-limit-2", "GET", f"{POSTS}?limit=2", token=a)
        self.record("posts-limit-13-422", "GET", f"{POSTS}?limit=13", token=a)
        self.record("posts-limit-0-422", "GET", f"{POSTS}?limit=0", token=a)
        self.record("posts-no-token-401", "GET", POSTS)
        listed = posts.json().get("posts", []) if posts.status_code == 200 else []
        post_id = listed[0]["id"] if listed else visible_ids[0]

        # F3 events
        batch = {
            "ranking_variant": variants.get("A") or "v1",
            "events": [
                from_ev(
                    "impression", "post", post_id, position=2, occurred_at="2026-11-12T12:00:00Z"
                ),
                from_ev("share", "post", post_id, surface="post_detail", method="copy"),
                from_ev("visit", "page", surface="explore_businesses"),
                from_ev("tap", "business", tenant_id, surface="explore_businesses", position=1),
            ],
        }
        self.record("events-valid-batch-204", "POST", EVENTS, token=a, body=batch)
        self.annotate(
            "Stored-row counts are not checked on staging (no DB access); verified locally only, "
            "see local captures 22-24."
        )
        self.record(
            "events-duplicate-impression-204",
            "POST",
            EVENTS,
            token=a,
            body={"events": [from_ev("impression", "post", post_id, position=0)] * 3},
            note="Three identical impressions in one batch. Collapse to one stored row is "
            "verified locally only (local capture 23); the response is 204 either way.",
        )
        self.record(
            "events-invisible-subject-204",
            "POST",
            EVENTS,
            token=a,
            body={"events": [from_ev("impression", "post", unlisted_id, position=0)]},
            note="Impression on a post of an unlisted tenant: 204, nothing stored (verified "
            "locally only, local capture 24).",
        )
        matrix = [
            ("subject-id-required", from_ev("impression", "post")),
            (
                "subject-id-forbidden-on-page",
                from_ev("visit", "page", post_id, surface="explore_businesses"),
            ),
            ("visit-must-use-page", from_ev("visit", "post", post_id)),
            ("share-must-use-post", from_ev("share", "business", tenant_id, method="copy")),
            ("method-required-for-share", from_ev("share", "post", post_id)),
            ("method-only-for-share", from_ev("tap", "post", post_id, method="copy")),
            ("page-only-visit", from_ev("impression", "page", surface="explore_businesses")),
        ]
        for slug, event in matrix:
            self.record(f"events-422-{slug}", "POST", EVENTS, token=a, body={"events": [event]})
        self.record(
            "events-422-unknown-type",
            "POST",
            EVENTS,
            token=a,
            body={"events": [from_ev("like", "post", post_id)]},
        )
        self.record(
            "events-422-unknown-surface",
            "POST",
            EVENTS,
            token=a,
            body={"events": [from_ev("tap", "post", post_id, surface="settings")]},
        )
        self.record(
            "events-422-51-events",
            "POST",
            EVENTS,
            token=a,
            body={"events": [from_ev("tap", "post", post_id) for _ in range(51)]},
        )
        self._trim_last_51()
        self.record("events-422-zero-events", "POST", EVENTS, token=a, body={"events": []})
        self.record("events-422-missing-events", "POST", EVENTS, token=a, body={})
        self.record(
            "events-422-position-1000",
            "POST",
            EVENTS,
            token=a,
            body={"events": [from_ev("tap", "post", post_id, position=1000)]},
        )
        self.record(
            "events-unknown-extra-keys-ignored-204",
            "POST",
            EVENTS,
            token=a,
            body={
                "future": 1,
                "events": [{**from_ev("tap", "post", post_id), "surprise": "ignored"}],
            },
            note="Unknown keys are ignored at the batch level and per event.",
        )
        self.record(
            "events-no-token-401",
            "POST",
            EVENTS,
            body={"events": [from_ev("visit", "page", surface="explore_businesses")]},
        )

        # personalisation off then back on (same account A; restored in the finally as well)
        self.record(
            "preferences-turn-personalisation-off",
            "PUT",
            PREFS,
            token=a,
            body={"personalisation_enabled": False},
        )
        self.record(
            "businesses-personalisation-off",
            "GET",
            BIZ,
            token=a,
            note="Customer A with Personalise switched off: same shape as businesses-default.",
        )
        self.record("posts-personalisation-off", "GET", POSTS, token=a)
        self.record(
            "events-personalisation-off-204",
            "POST",
            EVENTS,
            token=a,
            body={"events": [from_ev("impression", "post", post_id, position=0)]},
            note="Personalise OFF: 204. 'Writes nothing' needs a DB count; verified locally only, "
            "see local capture 40.",
        )
        self.record(
            "preferences-turn-personalisation-on",
            "PUT",
            PREFS,
            token=a,
            body={"personalisation_enabled": True},
        )
        self.record(
            "events-personalisation-on-again-204",
            "POST",
            EVENTS,
            token=a,
            body={"events": [from_ev("impression", "post", post_id, position=0)]},
            note="Verified locally only (local capture 42) that this one is stored.",
        )
        self.record("preferences-get-customer-a", "GET", PREFS, token=a)

        # F4 Clear x2
        self.record("activity-delete-200", "DELETE", ACTIVITY, token=a)
        self.record(
            "activity-delete-again-200",
            "DELETE",
            ACTIVITY,
            token=a,
            note="Second call: nothing left, still 200.",
        )
        self.record("activity-no-token-401", "DELETE", ACTIVITY)

        # timing, informational only
        self.timing(a)

        # 429s last. They burn customer B's limiter budget for ~60 s.
        self.notes.append(
            "429 captures use customer B and ran last; B's budget was spent for ~60 s."
        )
        statuses = []
        one = {"events": [from_ev("visit", "page", surface="explore_businesses")]}
        for _ in range(30):
            r, _h = self.request("POST", EVENTS, token=b, body=one)
            statuses.append(r.status_code)
        self.record(
            "events-31st-request-429",
            "POST",
            EVENTS,
            token=b,
            body=one,
            note=f"Customer B, request 31 inside 60 s. The first 30 answered "
            f"{sorted(set(statuses))} ({statuses.count(204)} x 204). If B had other events "
            "requests in the same minute the count is approximate.",
        )
        self.notes.append(f"events limiter: first 30 requests statuses {sorted(set(statuses))}.")
        statuses = []
        for _ in range(5):
            r, _h = self.request("DELETE", ACTIVITY, token=b)
            statuses.append(r.status_code)
        self.record(
            "activity-6th-request-429",
            "DELETE",
            ACTIVITY,
            token=b,
            note=f"Customer B, request 6 inside 60 s. The first 5 answered {sorted(set(statuses))}.",
        )
        self.notes.append(f"activity limiter: first 5 requests statuses {sorted(set(statuses))}.")
        print("waiting 65 s for the limiter window before cleaning customer B ...")
        time.sleep(65)
        for token in (b, c):
            if token:
                self.request("DELETE", ACTIVITY, token=token)
        self.notes.append(
            "cleanup: Clear my Explore activity run for B (and C) after the 429 tests."
        )

    def _trim_last_51(self):
        cap = self.captures[-1]
        for d in (cap["response"]["body"] or {}).get("detail", []):
            if isinstance(d.get("input"), list):
                total = len(d["input"])
                d["input"] = d["input"][:2]
                cap["note"] = (
                    f"Trimmed: the server echoes all {total} events in detail[0].input; only the "
                    "first 2 are kept here."
                )
        sent = len(cap["request"]["body"]["events"])
        cap["request"]["body"]["events"] = cap["request"]["body"]["events"][:2]
        cap["note"] += f" Request trimmed the same way: {sent} identical events were sent."

    def timing(self, token):
        result = {}
        for label, path in (("businesses-default", BIZ), ("channel-posts-default", POSTS)):
            ms = []
            for _ in range(20):
                r, _h = self.request("GET", path, token=token)
                if r.status_code == 200:
                    ms.append(r.elapsed_ms)
            if ms:
                ms.sort()
                result[label] = {
                    "calls": len(ms),
                    "min_ms": round(ms[0], 1),
                    "median_ms": round(statistics.median(ms), 1),
                    "max_ms": round(ms[-1], 1),
                }
        self.captures.append(
            {
                "scenario": "timing-staging",
                "note": "Informational only: 20 sequential calls each from one workstation to "
                "STAGING hardware. Not a p95 claim and not production latency.",
                "request": {"method": "GET", "path": "(businesses default, channel-posts default)"},
                "response": {"status": None, "headers": {}, "body": result},
            }
        )
        print(f"{len(self.captures):02d}-timing-staging")

    # -- output
    def finish(self):
        OUT.mkdir(parents=True, exist_ok=True)
        for old in OUT.glob("*"):
            if old.is_file():
                old.unlink()
        mapping = build_placeholder_map(self.captures)
        self.notes.append(f"placeholders applied: {len(mapping)} identifying values replaced.")
        today = datetime.now(UTC).date().isoformat()
        rows = []
        for i, cap in enumerate(self.captures, 1):
            text = apply_placeholders(json.dumps(cap, indent=2, ensure_ascii=False), mapping)
            for real, fake in self.email_map.items():
                text = text.replace(real, fake)
            text = text.replace(self.api, PLACEHOLDER_HOST)
            fname = f"{i:02d}-{cap['scenario']}.json"
            self._assert_clean(text, fname)
            (OUT / fname).write_text(text + "\n")
            rows.append(f"| {i:02d} | `{fname}` | {cap['scenario']} |")
        lines = [
            "# Explore B1 live captures (STAGING)",
            "",
            f"Captured {today} against the staging API, shown as `{PLACEHOLDER_HOST}`. These are "
            "STAGING responses (staging data and hardware); the earlier local set is in "
            "`docs/captures/explore-b1b2/`. Bearer tokens are `<jwt-placeholder>`, emails are "
            "`customer-a@example.com` etc., and real tenant ids, slugs, names, descriptions and "
            "image urls are replaced by placeholders (structure and every other value verbatim). "
            "Regenerate with `CAPTURE_MODE=staging python scripts/capture_explore_b1b2.py`.",
            "",
            "| # | File | Scenario |",
            "|---|---|---|",
            *rows,
            "",
            "## Not exercised on staging",
            "",
            "- Flag-OFF pass (`EXPLORE_EVENTS_ENABLED` off): not run, flags are not flipped on "
            "staging. 'Flag OFF writes nothing' is verified locally only (local captures 51-54).",
            "- 'Personalise off writes nothing' and the duplicate-impression collapse, "
            "invisible-subject drop: no DB access, so stored-row counts are verified locally only "
            "(local captures 22-24, 40, 42).",
            "- Reactions, permalink, attribution (B2): out of scope for this run.",
            "- Retention cron, account deletion cascade, Redis fail-open: cannot be exercised live.",
            "",
            "## Notes",
            "",
            *[f"- {n}" for n in self.notes],
        ]
        (OUT / "00-index.md").write_text("\n".join(lines) + "\n")
        print(f"wrote {len(self.captures)} captures and 00-index.md to {OUT}")

    def _assert_clean(self, text, fname):
        for secret in self.secrets:
            if secret and secret in text:
                sys.exit(f"refusing to write {fname}: a credential value would appear in it")
        for real in self.email_map:
            if real in text:
                sys.exit(f"refusing to write {fname}: an email would appear in it")


def _ev(type_, subject_type, subject_id=None, surface="explore_posts", **extra):
    out = {"type": type_, "subject_type": subject_type, "surface": surface, **extra}
    if subject_id is not None:
        out["subject_id"] = subject_id
    return out


def main() -> None:
    api = preflight()
    Run(api, dict(os.environ)).run()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        main()
