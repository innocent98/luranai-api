#!/usr/bin/env python
"""Drive a LOCALLY RUNNING Luran API through the dual-currency billing flows and save the traffic.

Every call is made over HTTP (httpx) against ``--base-url`` and written to
``docs/fe-integration-captures/billing/NN-short-name.json`` as::

    {"description", "note"?, "request": {method, path, query, headers, body},
     "response": {status, headers, body}, "redacted": [...]}

Bodies are stored verbatim (parsed JSON; text when not JSON). The only edits are secrets: token and
cookie values and the Paystack signature become ``"<redacted>"`` (listed under ``redacted``).

NOTHING HERE TALKS TO A REAL PAYMENT PROVIDER. The script starts two tiny stdlib HTTP servers, a
FAKE Paystack and a FAKE Flutterwave, in this process; the app is started with
``PAYSTACK_BASE_URL`` / ``FLUTTERWAVE_BASE_URL`` pointing at them. Everything they answer is
SIMULATED provider behaviour (shapes follow the providers' public docs; they prove Luran's code and
wire contract, never the providers' real behaviour). Each capture's ``note`` says what was
simulated. Provider webhooks (``verif-hash`` for Flutterwave, an HMAC signature with the fake
Paystack key for Paystack) are sent by this script, not by a provider.

Steps that cannot go over HTTP are done through the project's own services against the SCRATCH
database and said so in the capture's ``note``: creating the first super admin, activating a signed
up tenant (the temporary password is only e-mailed) and back-dating or ending a subscription period
(a real period takes 30 days).

SAFETY. The script refuses to run unless DATABASE_URL names the scratch database
``billing_capture``, REDIS_URL uses logical database 5, both provider base URLs are loopback and the
database has no tenants yet (run it against a freshly migrated database). Run it with the project
venv, against an app started with the same environment::

    python scripts/capture_billing.py --base-url http://127.0.0.1:18766 \\
        [--nousd-base-url http://127.0.0.1:18767]

``--nousd-base-url`` is a second app instance started with ``BILLING_PROVIDER_USD`` blank (USD
checkout switched off): it is used for the 503 ``checkout_unavailable`` captures. Without it those
captures are skipped. All data is an obvious placeholder (``@example.com`` e-mails,
``Placeholder-Pass-123!``).
"""

import argparse
import hashlib
import hmac
import json
import os
import re
import sys
import threading
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))  # so `app` imports work when run as `python scripts/...`
DEFAULT_OUT = REPO / "docs" / "fe-integration-captures" / "billing"

SCRATCH_DB = "billing_capture"
SCRATCH_REDIS_DB = "5"

SUPER_EMAIL = "super.placeholder@example.com"
PLAIN_ADMIN_EMAIL = "admin.placeholder@example.com"
PASSWORD = "Placeholder-Pass-123!"

SIM_FW = "SIMULATED: the Flutterwave side is the capture script's fake server."
SIM_PS = "SIMULATED: the Paystack side is the capture script's fake server."

SECRET_KEYS = {"token", "access_token", "refresh_token"}
REDACTED = "<redacted>"


# --------------------------------------------------------------------------------- safety


def _guard_environment() -> None:
    from urllib.parse import urlsplit as split

    db_name = split(os.environ.get("DATABASE_URL", "")).path.rsplit("/", 1)[-1]
    redis_db = split(os.environ.get("REDIS_URL", "")).path.lstrip("/")
    if db_name != SCRATCH_DB or redis_db != SCRATCH_REDIS_DB:
        sys.exit(
            f"refusing to run: DATABASE_URL must name the scratch database '{SCRATCH_DB}' and "
            f"REDIS_URL must use logical database {SCRATCH_REDIS_DB}"
        )
    for name in ("PAYSTACK_BASE_URL", "FLUTTERWAVE_BASE_URL"):
        host = split(os.environ.get(name, "")).hostname
        if host not in ("127.0.0.1", "localhost"):
            sys.exit(f"refusing to run: {name} must point at a loopback fake server")


def _guard_base_url(url: str) -> None:
    if urlsplit(url).hostname not in ("127.0.0.1", "localhost"):
        sys.exit(f"refusing to run: {url} is not a loopback address")


# --------------------------------------------------------------------------------- cookie jar


class Jar:
    """A minimal cookie jar. httpx's own jar would refuse the Secure cookies over plain http."""

    def __init__(self) -> None:
        self._cookies: dict[str, tuple[str, str]] = {}  # name -> (value, path)

    def absorb(self, response: httpx.Response) -> None:
        for raw in response.headers.get_list("set-cookie"):
            parsed = SimpleCookie()
            parsed.load(raw)
            for name, morsel in parsed.items():
                deleted = morsel.value in ("", '""') or morsel["max-age"] == "0"
                if deleted:
                    self._cookies.pop(name, None)
                else:
                    self._cookies[name] = (morsel.value, morsel["path"] or "/")

    def _for(self, path: str) -> dict[str, str]:
        return {
            n: v for n, (v, p) in self._cookies.items() if path.startswith(p.rstrip("/") or "/")
        }

    def header(self, path: str) -> str | None:
        sent = self._for(path)
        return "; ".join(f"{n}={v}" for n, v in sent.items()) or None

    def names(self, path: str) -> list[str]:
        return sorted(self._for(path))


# --------------------------------------------------------------------------------- recording


def _redact(value, found: set[str]):
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in SECRET_KEYS and isinstance(item, str):
                found.add(f"body.{key}")
                out[key] = REDACTED
            else:
                out[key] = _redact(item, found)
        return out
    if isinstance(value, list):
        return [_redact(item, found) for item in value]
    return value


def _redact_set_cookie(raw: str) -> str:
    return re.sub(r"^([^=;]+)=[^;]*", rf"\1={REDACTED}", raw)


def _clear_rate_limits() -> None:
    """Scratch Redis only: the per-IP HTTP rate limits (signup is 3 per hour) are not under test."""
    import redis

    client = redis.Redis.from_url(os.environ["REDIS_URL"])
    for key in client.scan_iter(match="http_*", count=500):
        client.delete(key)
    client.close()


class Recorder:
    def __init__(self, base_url: str, out_dir: Path) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(timeout=60.0)
        self.out_dir = out_dir
        self.counter = 0
        self.index: list[tuple[str, str, str, int]] = []  # file, description, "METHOD path", status
        self.mismatches: list[str] = []

    def call(
        self,
        slug: str,
        description: str,
        method: str,
        path: str,
        *,
        body=None,
        raw_content: bytes | None = None,
        query: dict | None = None,
        jar: Jar | None = None,
        token: str | None = None,
        headers: dict[str, str] | None = None,
        show_headers: dict[str, str] | None = None,
        redact_request_headers: tuple[str, ...] = (),
        note: str | None = None,
        expect: int | None = None,
        quiet: bool = False,
        base: str | None = None,
    ) -> httpx.Response:
        """One HTTP call. ``quiet`` makes a setup call that is not written to a capture file.

        ``show_headers`` are sent AND recorded verbatim (placeholder values only);
        ``redact_request_headers`` are sent and recorded as ``<redacted>``.
        """
        _clear_rate_limits()
        send_headers = dict(headers or {})
        send_headers.update(show_headers or {})
        if token:
            send_headers["authorization"] = f"Bearer {token}"
        cookie_header = jar.header(path) if jar else None
        cookie_names_sent = jar.names(path) if jar else []
        if cookie_header:
            send_headers["cookie"] = cookie_header
        url = (base or self.base_url) + path
        if raw_content is not None:
            send_headers.setdefault("content-type", "application/json")
            response = self.client.request(
                method, url, params=query, content=raw_content, headers=send_headers
            )
            try:
                request_body = json.loads(raw_content)
            except ValueError:
                request_body = raw_content.decode(errors="replace")
        else:
            response = self.client.request(
                method, url, params=query, json=body, headers=send_headers
            )
            request_body = body
        if jar:
            jar.absorb(response)
        if quiet:
            if expect is not None and response.status_code != expect:
                raise RuntimeError(f"setup call {method} {path}: {response.status_code}")
            return response

        self.counter += 1
        file_name = f"{self.counter:02d}-{slug}.json"
        found: set[str] = set()
        request_headers: dict = {}
        if body is not None or raw_content is not None:
            request_headers["content-type"] = "application/json"
        if cookie_names_sent:
            request_headers["cookies_sent"] = cookie_names_sent
        for name, value in (show_headers or {}).items():
            request_headers[name] = value
        for name in redact_request_headers:
            request_headers[name] = REDACTED
            found.add(f"request.header.{name}")
        if token:
            request_headers["authorization"] = "Bearer <redacted>"
            found.add("request.header.authorization")

        try:
            response_body = response.json()
        except ValueError:
            response_body = response.text
        response_headers = {"content-type": response.headers.get("content-type")}
        set_cookies = response.headers.get_list("set-cookie")
        if set_cookies:
            response_headers["set-cookie"] = [_redact_set_cookie(c) for c in set_cookies]
            found.add("response.set-cookie values")

        record = {
            "description": description,
            "request": {
                "method": method,
                "path": path,
                "query": query or {},
                "headers": request_headers,
                "body": _redact(request_body, found),
            },
            "response": {
                "status": response.status_code,
                "headers": response_headers,
                "body": _redact(response_body, found),
            },
        }
        if note:
            record["note"] = note
        if found:
            record["redacted"] = sorted(found)
        (self.out_dir / file_name).write_text(
            json.dumps(record, indent=2, ensure_ascii=False) + "\n"
        )

        self.index.append((file_name, description, f"{method} {path}", response.status_code))
        flag = ""
        if expect is not None and response.status_code != expect:
            flag = f"  <-- EXPECTED {expect}"
            self.mismatches.append(f"{file_name}: expected {expect}, got {response.status_code}")
        print(f"{file_name:62s} {response.status_code}{flag}")
        return response


# --------------------------------------------------------------------------------- fake providers


def _decimal_float(minor: int) -> float:
    return float(Decimal(minor) / 100)


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class FakeProviders:
    """FAKE Paystack and FAKE Flutterwave. Deterministic, never log URLs, headers or bodies.

    The capture script drives their state directly (it runs in the same process): ``fw_pay`` is
    "the customer paid on the hosted page", ``fw_modes`` / ``ps_modes`` switch failures on.
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        # Flutterwave
        self.fw_payments: dict[str, dict] = {}  # tx_ref -> POST /payments body
        self.fw_transactions: dict[str, dict] = {}  # transaction id -> verify `data`
        self.fw_subscriptions: dict[str, dict] = {}
        self.fw_modes: set[str] = set()  # payments_fail | verify_fail | cancel_fail
        self.fw_plan_seq = 1000100
        self.fw_sub_seq = 7000
        # Paystack
        self.ps_inits: dict[str, dict] = {}  # reference -> POST /transaction/initialize body
        self.ps_verify_status: dict[str, str] = {}
        self.ps_subscriptions: dict[str, dict] = {}  # code -> `data`
        self.ps_modes: set[str] = set()  # disable_fail
        self.ps_plan_seq = 0
        self.servers: list[ThreadingHTTPServer] = []

    # ---- state the script drives ---------------------------------------------------------

    def fw_pay(
        self,
        tx_id: str,
        tx_ref: str,
        *,
        status: str = "successful",
        amount_minor: int | None = None,
        email: str | None = None,
        create_subscription: bool = True,
    ) -> None:
        """The customer paid (or tried to) under ``tx_ref``. Defaults to exactly what was asked."""
        with self.lock:
            asked = self.fw_payments.get(tx_ref) or {}
            amount = (
                _decimal_float(amount_minor)
                if amount_minor is not None
                else float(Decimal(str(asked.get("amount", "0"))))
            )
            customer_email = email or (asked.get("customer") or {}).get("email")
            self.fw_transactions[tx_id] = {
                "id": int(tx_id),
                "tx_ref": tx_ref,
                "flw_ref": f"FLW-PLACEHOLDER-{tx_id}",
                "amount": amount,
                "charged_amount": amount,
                "currency": asked.get("currency", "USD"),
                "status": status,
                "payment_type": "card",
                "created_at": _now_iso(),
                "customer": {"id": int(tx_id) + 100, "email": customer_email},
                "card": {"first_6digits": "000000", "last_4digits": "0000", "country": "US US"},
            }
            plan = asked.get("payment_plan")
            if status == "successful" and create_subscription and plan:
                self.fw_sub_seq += 1
                sub_id = str(self.fw_sub_seq)
                self.fw_subscriptions[sub_id] = {
                    "id": int(sub_id),
                    "amount": amount,
                    "customer": {"id": int(tx_id) + 100, "customer_email": customer_email},
                    "plan": int(plan),
                    "status": "active",
                    "created_at": _now_iso(),
                }

    def fw_subscription_ids(self, email: str | None = None) -> list[str]:
        with self.lock:
            return [
                sid
                for sid, sub in self.fw_subscriptions.items()
                if email is None
                or str((sub.get("customer") or {}).get("customer_email", "")).lower()
                == email.lower()
            ]

    # ---- HTTP plumbing -------------------------------------------------------------------

    def start(self, paystack_port: int, flutterwave_port: int) -> None:
        for port, kind in ((paystack_port, "paystack"), (flutterwave_port, "flutterwave")):
            handler = self._handler(kind)
            server = ThreadingHTTPServer(("127.0.0.1", port), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.servers.append(server)

    def stop(self) -> None:
        for server in self.servers:
            server.shutdown()
            server.server_close()

    def _handler(self, kind: str):
        fakes = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # no access log: nothing in a URL is worth keeping
                pass

            def _send(self, status: int, body: dict) -> None:
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _route(self, method: str) -> None:
                parts = urlsplit(self.path)
                path = parts.path
                if kind == "flutterwave" and path.startswith("/v3/"):
                    path = path[3:]
                query = {k: v[0] for k, v in parse_qs(parts.query).items()}
                length = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else {}
                with fakes.lock:
                    handler = fakes._paystack if kind == "paystack" else fakes._flutterwave
                    status, payload = handler(method, path, query, body)
                self._send(status, payload)

            def do_GET(self):  # noqa: N802 (http.server hook name)
                self._route("GET")

            def do_POST(self):  # noqa: N802
                self._route("POST")

            def do_PUT(self):  # noqa: N802
                self._route("PUT")

        return Handler

    # ---- FAKE Flutterwave ----------------------------------------------------------------

    def _flutterwave(self, method: str, path: str, query: dict, body: dict) -> tuple[int, dict]:
        if method == "POST" and path == "/payments":
            if "payments_fail" in self.fw_modes:
                return 500, {"status": "error", "message": "fake outage"}
            self.fw_payments[body["tx_ref"]] = body
            return 200, {
                "status": "success",
                "message": "Hosted Link",
                "data": {"link": f"https://checkout.flutterwave.example/pay/{body['tx_ref']}"},
            }
        if method == "POST" and path == "/payment-plans":
            self.fw_plan_seq += 1
            return 200, {
                "status": "success",
                "message": "Payment plan created",
                "data": {
                    "id": self.fw_plan_seq,
                    "name": body.get("name"),
                    "amount": float(Decimal(str(body.get("amount", "0")))),
                    "interval": body.get("interval"),
                    "currency": body.get("currency"),
                    "status": "active",
                },
            }
        match = re.fullmatch(r"/transactions/([^/]+)/verify", path)
        if method == "GET" and match:
            if "verify_fail" in self.fw_modes:
                return 500, {"status": "error", "message": "fake outage"}
            data = self.fw_transactions.get(match.group(1))
            if data is None:
                return 404, {
                    "status": "error",
                    "message": "No transaction was found for this id",
                    "data": None,
                }
            return 200, {
                "status": "success",
                "message": "Transaction fetched successfully",
                "data": data,
            }
        if method == "GET" and path == "/subscriptions":
            rows = list(self.fw_subscriptions.values())
            if "email" in query:
                rows = [
                    s
                    for s in rows
                    if str((s["customer"]).get("customer_email", "")).lower()
                    == query["email"].lower()
                ]
            if "status" in query:
                rows = [s for s in rows if s["status"] == query["status"]]
            return 200, {
                "status": "success",
                "message": "Plan subscriptions fetched",
                "meta": {"page_info": {"total": len(rows), "current_page": 1, "total_pages": 1}},
                "data": rows,
            }
        match = re.fullmatch(r"/subscriptions/([^/]+)/cancel", path)
        if method == "PUT" and match:
            if "cancel_fail" in self.fw_modes:
                return 500, {"status": "error", "message": "fake outage"}
            sub = self.fw_subscriptions.get(match.group(1))
            if sub is None:
                return 404, {"status": "error", "message": "Subscription not found"}
            sub["status"] = "cancelled"
            return 200, {
                "status": "success",
                "message": "Subscription cancelled",
                "data": {"id": sub["id"], "status": "cancelled", "plan": sub["plan"]},
            }
        return 404, {"status": "error", "message": "not found"}

    # ---- FAKE Paystack -------------------------------------------------------------------

    def _paystack(self, method: str, path: str, query: dict, body: dict) -> tuple[int, dict]:
        if method == "GET" and path == "/plan":
            return 200, {"status": True, "message": "Plans retrieved", "data": []}
        if method == "POST" and path == "/plan":
            self.ps_plan_seq += 1
            return 200, {
                "status": True,
                "message": "Plan created",
                "data": {
                    "name": body.get("name"),
                    "amount": body.get("amount"),
                    "interval": body.get("interval"),
                    "currency": body.get("currency"),
                    "plan_code": f"PLN_placeholder{self.ps_plan_seq}",
                },
            }
        if method == "POST" and path == "/transaction/initialize":
            reference = body["reference"]
            self.ps_inits[reference] = body
            return 200, {
                "status": True,
                "message": "Authorization URL created",
                "data": {
                    "authorization_url": f"https://checkout.paystack.example/{reference}",
                    "access_code": f"AC_placeholder{len(self.ps_inits)}",
                    "reference": reference,
                },
            }
        match = re.fullmatch(r"/transaction/verify/([^/]+)", path)
        if method == "GET" and match:
            init = self.ps_inits.get(match.group(1))
            if init is None:
                return 404, {"status": False, "message": "Transaction reference not found"}
            return 200, {
                "status": True,
                "message": "Verification successful",
                "data": {
                    "reference": match.group(1),
                    "status": self.ps_verify_status.get(match.group(1), "success"),
                    "amount": init["amount"],
                    "currency": "NGN",
                    "paid_at": _now_iso(),
                    "channel": "card",
                    "customer": {"email": init["email"]},
                    "metadata": init.get("metadata", {}),
                },
            }
        match = re.fullmatch(r"/subscription/([^/]+)", path)
        if method == "GET" and match:
            data = self.ps_subscriptions.get(match.group(1))
            if data is None:
                return 404, {"status": False, "message": "Subscription not found"}
            return 200, {"status": True, "message": "Subscription retrieved", "data": data}
        if method == "POST" and path == "/subscription/disable":
            if "disable_fail" in self.ps_modes:
                return 500, {"status": False, "message": "fake outage"}
            sub = self.ps_subscriptions.get(body.get("code"))
            if sub is None:
                return 404, {"status": False, "message": "Subscription not found"}
            sub["status"] = "non-renewing"
            return 200, {"status": True, "message": "Subscription disabled successfully"}
        return 404, {"status": False, "message": "not found"}


# --------------------------------------------------------------------------------- scratch DB


def _session():
    from app.db.session import SessionLocal

    db = SessionLocal()
    db.get_bind().echo = False
    return db


def db_activate(email: str) -> uuid.UUID:
    """A signed-up admin's temporary password is only e-mailed: set a known one and activate."""
    from sqlalchemy import select

    from app.core.security import get_password_hash
    from app.db.models.user import User

    db = _session()
    try:
        user = next(u for u in db.execute(select(User)).scalars() if u.email == email)
        user.is_active = True
        if hasattr(user, "is_verified"):
            user.is_verified = True
        user.hashed_password = get_password_hash(PASSWORD)
        user.must_change_password = False
        db.commit()
        return user.tenant_id
    finally:
        db.close()


def db_tenant(tenant_id: str) -> dict:
    from app.db.models.tenant import Tenant

    db = _session()
    try:
        tenant = db.get(Tenant, uuid.UUID(tenant_id))
        return {
            "billing_currency": tenant.billing_currency,
            "billing_provider": tenant.billing_provider,
            "provider_subscription_id": tenant.provider_subscription_id,
            "subscription_tier": tenant.subscription_tier,
            "subscription_status": tenant.subscription_status,
        }
    finally:
        db.close()


def db_shift_period(tenant_id: str, *, started_days_ago: int, ended_days_ago: int | None) -> None:
    """Back-date a paid Flutterwave period (a real one takes 30 days to run)."""
    from app.db.models.tenant import Tenant

    db = _session()
    try:
        tenant = db.get(Tenant, uuid.UUID(tenant_id))
        now = datetime.now(UTC)
        tenant.subscription_starts_at = now - timedelta(days=started_days_ago)
        if ended_days_ago is not None:
            tenant.subscription_ends_at = now - timedelta(days=ended_days_ago)
        db.commit()
    finally:
        db.close()


# --------------------------------------------------------------------------------- the flow


def paystack_signature(body: bytes) -> str:
    """Paystack signs the raw body with HMAC-SHA512 and the account's secret key (a FAKE key)."""
    return hmac.new(os.environ["PAYSTACK_SECRET_KEY"].encode(), body, hashlib.sha512).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:18766")
    parser.add_argument("--nousd-base-url", default=None)
    parser.add_argument("--paystack-port", type=int, default=18791)
    parser.add_argument("--flutterwave-port", type=int, default=18792)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()
    _guard_environment()
    _guard_base_url(args.base_url)
    if args.nousd_base_url:
        _guard_base_url(args.nousd_base_url)

    # Imported only after the guard: these read the (scratch) environment at import time.
    from sqlalchemy import func, select

    from app.db.models.tenant import Tenant
    from app.schemas.platform_admin import PlatformAdminCreate
    from app.services.platform_admin_auth_service import PlatformAdminAuthService

    db = _session()
    if db.scalar(select(func.count()).select_from(Tenant)):
        sys.exit("refusing to run: the scratch database already has tenants (use a fresh one)")

    # The plan rows (and their USD prices) come from the project's own seed function, the same
    # one staging and production use: a freshly migrated database has only the migration's rows.
    from scripts.seed_data import create_subscription_plans

    create_subscription_plans(db)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("*.json"):
        stale.unlink()
    fakes = FakeProviders()
    fakes.start(args.paystack_port, args.flutterwave_port)
    rec = Recorder(args.base_url, out_dir)
    nousd = args.nousd_base_url
    flw_hash = os.environ["FLUTTERWAVE_WEBHOOK_HASH"]
    try:
        run_flow(rec, fakes, db, nousd, flw_hash, PlatformAdminAuthService, PlatformAdminCreate)
    finally:
        fakes.stop()

    write_index(out_dir, rec)
    if rec.mismatches:
        print("\nUnexpected statuses:")
        for line in rec.mismatches:
            print("  " + line)
        return 1
    print(f"\n{len(rec.index)} captures written to {out_dir}")
    return 0


def run_flow(rec, fakes, db, nousd, flw_hash, auth_service_cls, admin_create_cls) -> None:
    from app.db.models.platform_admin import PlatformAdminRole

    admin_jar, plain_jar = Jar(), Jar()

    # --- 0. first super admin: the API has no bootstrap endpoint, so use the project's service
    auth_service_cls(db).create_admin(
        admin_create_cls(
            email=SUPER_EMAIL,
            password=PASSWORD,
            full_name="Sam Placeholder",
            role=PlatformAdminRole.SUPER_ADMIN,
        )
    )
    db.commit()
    rec.call(
        "platform-admin-login",
        "Platform super admin signs in (cookies set; the body also carries the access token).",
        "POST",
        "/api/v1/platform/auth/login",
        body={"email": SUPER_EMAIL, "password": PASSWORD},
        jar=admin_jar,
        note="The super admin row was created beforehand with PlatformAdminAuthService.create_admin "
        "against the scratch database (there is no bootstrap endpoint).",
        expect=200,
    )

    # ============================================================== 1. public plans
    rec.call(
        "plans-ngn",
        "Public plans in NGN (no auth). Legacy *_kobo / *_naira fields are always NGN.",
        "GET",
        "/api/v1/subscription/plans",
        query={"currency": "NGN"},
        expect=200,
    )
    rec.call(
        "plans-usd",
        "Public plans in USD: monthly_price / annual_price are cents. The legacy *_kobo / *_naira "
        "fields STILL carry NGN values on this response.",
        "GET",
        "/api/v1/subscription/plans",
        query={"currency": "USD"},
        expect=200,
    )
    rec.call(
        "plans-default-no-currency",
        "No currency query: the response is NGN (backward compatibility).",
        "GET",
        "/api/v1/subscription/plans",
        expect=200,
    )
    rec.call(
        "plans-invalid-currency",
        "An unsupported currency is a 422 (FastAPI validation shape).",
        "GET",
        "/api/v1/subscription/plans",
        query={"currency": "EUR"},
        expect=422,
    )
    if nousd:
        rec.call(
            "plans-usd-checkout-unavailable",
            "USD plans while USD card checkout is switched off (BILLING_PROVIDER_USD blank): "
            "checkout_available is false on every plan.",
            "GET",
            "/api/v1/subscription/plans",
            query={"currency": "USD"},
            base=nousd,
            note="Served by a second app instance started with BILLING_PROVIDER_USD blank.",
            expect=200,
        )

    # ============================================================== 2. signup
    def signup(slug, description, company, email, extra, *, expect=201, note=None, quiet=False):
        body = {"company_name": company, "admin_full_name": "Pat Placeholder", "admin_email": email}
        body.update(extra)
        return rec.call(
            slug,
            description,
            "POST",
            "/api/v1/auth/register-company",
            body=body,
            note=note,
            expect=expect,
            quiet=quiet,
        )

    def onboard(email: str) -> tuple[str, str]:
        """Activate the signed-up admin (scratch DB) and sign in over HTTP. -> (tenant_id, token)."""
        tenant_id = str(db_activate(email))
        login = rec.call(
            "setup-login",
            "setup",
            "POST",
            "/api/v1/auth/login",
            body={"email": email, "password": PASSWORD},
            quiet=True,
            expect=200,
        )
        return tenant_id, login.json()["access_token"]

    emails = {
        k: f"{k}.placeholder@example.com"
        for k in ("ng", "us", "bad", "dg", "wh", "eu", "en", "ng2", "nf")
    }
    signup_note = (
        "The admin's temporary password is only e-mailed, so the script activated this user and "
        "set a known password through the project's own code on the scratch database, then "
        "signed in over HTTP (setup calls, not captured)."
    )
    signup(
        "signup-ng",
        "Signup with signup_country NG: the tenant starts with billing_currency NGN.",
        "Placeholder NG Ltd",
        emails["ng"],
        {"signup_country": "NG"},
        note=signup_note,
        expect=201,
    )
    signup(
        "signup-us",
        "Signup with signup_country US: the tenant starts with billing_currency USD.",
        "Placeholder US Inc",
        emails["us"],
        {"signup_country": "US"},
        expect=201,
    )
    signup(
        "signup-invalid-country",
        "Signup with an unusable signup_country: ignored, never a 422; the tenant is USD (a "
        "missing or unusable country means USD).",
        "Placeholder Invalid Country Ltd",
        emails["bad"],
        {"signup_country": "ZZZ"},
        expect=201,
    )
    signup(
        "signup-pricing-currency-rejected",
        "The retired pricing_currency field is rejected: the body forbids unknown fields (422).",
        "Placeholder Rejected Ltd",
        "rejected.placeholder@example.com",
        {"signup_country": "NG", "pricing_currency": "NGN"},
        expect=422,
    )
    for key, company, country in (
        ("dg", "Placeholder Downgrade Inc", "US"),
        ("wh", "Placeholder Webhook Inc", "US"),
        ("eu", "Placeholder Enterprise US Inc", "US"),
        ("en", "Placeholder Enterprise NG Ltd", "NG"),
        ("ng2", "Placeholder NG Two Ltd", "NG"),
        ("nf", "Placeholder No Subscription Inc", "US"),
    ):
        signup(
            f"setup-{key}",
            "setup",
            company,
            emails[key],
            {"signup_country": country},
            quiet=True,
        )
    tenants: dict[str, str] = {}
    tokens: dict[str, str] = {}
    for key in ("ng", "us", "bad", "dg", "wh", "eu", "en", "ng2", "nf"):
        tenants[key], tokens[key] = onboard(emails[key])

    # ============================================================== 3. my-subscription (trial)
    for key, slug, text in (
        ("ng", "my-subscription-trial-ng", "Trial tenant that signed up from NG: NGN."),
        ("us", "my-subscription-trial-us", "Trial tenant that signed up from US: USD."),
        ("bad", "my-subscription-trial-invalid-country", "Trial tenant, signup country unusable."),
    ):
        rec.call(
            slug,
            text + " billing_currency_locked is false (no active paid subscription).",
            "GET",
            "/api/v1/subscription/my-subscription",
            token=tokens[key],
            expect=200,
        )
    if nousd:
        rec.call(
            "my-subscription-usd-checkout-unavailable",
            "A USD tenant while USD card checkout is switched off: checkout_available is false.",
            "GET",
            "/api/v1/subscription/my-subscription",
            token=tokens["us"],
            base=nousd,
            note="Served by a second app instance started with BILLING_PROVIDER_USD blank.",
            expect=200,
        )

    # ============================================================== 4a. NGN checkout (Paystack)
    init = "/api/v1/subscription/upgrade/initialize"
    verify = "/api/v1/subscription/upgrade/verify"
    rec.call(
        "init-invalid-tier",
        "Error: an unknown tier (a plain string detail).",
        "POST",
        init,
        body={"tier": "platinum", "billing_cycle": "monthly"},
        token=tokens["ng"],
        expect=400,
    )
    rec.call(
        "init-invalid-cycle",
        "Error: an unknown billing cycle (a plain string detail).",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "weekly"},
        token=tokens["ng"],
        expect=400,
    )
    r = rec.call(
        "init-ngn-checkout-country-ng",
        "Start checkout from Nigeria: NGN on Paystack. access_code is set; amount is kobo.",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "NG"},
        token=tokens["ng"],
        note=SIM_PS + " The authorization_url and access_code are the fake's.",
        expect=200,
    )
    ng_ref, ng_amount = r.json()["reference"], r.json()["amount"]
    rec.call(
        "verify-paystack-before-webhook",
        "Paystack verify right after the redirect. Paystack's own view says success, but the "
        "webhook has NOT settled yet.",
        "POST",
        verify,
        body={"reference": ng_ref},
        token=tokens["ng"],
        note=SIM_PS + " The fake answers success for any initialised reference.",
        expect=200,
    )
    rec.call(
        "my-subscription-ng-before-webhook",
        "my-subscription is the authority: the tenant is still on trial although verify said "
        "success (the Paystack webhook settles).",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["ng"],
        expect=200,
    )

    def paystack_event(slug, description, event, data, *, expect=200, bad_signature=False):
        raw = json.dumps({"event": event, "data": data}).encode()
        signature = "0" * 128 if bad_signature else paystack_signature(raw)
        return rec.call(
            slug,
            description,
            "POST",
            "/api/v1/webhooks/paystack",
            raw_content=raw,
            show_headers={"content-type": "application/json"},
            redact_request_headers=("x-paystack-signature",),
            headers={"x-paystack-signature": signature},
            note="SIMULATED provider event: sent by the capture script, signed with the app's "
            "(fake) Paystack secret key. Not a captured Paystack delivery.",
            expect=expect,
        )

    customer = {"email": emails["ng"], "customer_code": "CUS_placeholder1"}
    charge = {
        "reference": ng_ref,
        "amount": ng_amount,
        "currency": "NGN",
        "channel": "card",
        "status": "success",
        "customer": customer,
        "authorization": {"authorization_code": "AUTH_placeholder1", "country_code": "US"},
    }
    paystack_event(
        "webhook-paystack-bad-signature",
        "Paystack webhook with a wrong signature: 400.",
        "charge.success",
        charge,
        expect=400,
        bad_signature=True,
    )
    paystack_event(
        "webhook-paystack-charge-success",
        "Paystack charge.success settles the NGN checkout (card country US: raises the "
        "non_ng_card_on_naira review flag, the payment stands).",
        "charge.success",
        charge,
        expect=200,
    )
    paystack_event(
        "webhook-paystack-charge-success-replay",
        "The same event again: already_processed.",
        "charge.success",
        charge,
        expect=200,
    )
    fakes.ps_subscriptions["SUB_placeholder1"] = {
        "id": 1,
        "subscription_code": "SUB_placeholder1",
        "email_token": "tok_placeholder1",
        "status": "active",
        "next_payment_date": (datetime.now(UTC) + timedelta(days=30)).strftime(
            "%Y-%m-%dT%H:%M:%S.000Z"
        ),
        "customer": {"customer_code": "CUS_placeholder1"},
        "plan": {"plan_code": "PLN_placeholder_lite_monthly"},
    }
    paystack_event(
        "webhook-paystack-subscription-create",
        "Paystack subscription.create stores the subscription code on the payment row.",
        "subscription.create",
        {
            "subscription_code": "SUB_placeholder1",
            "email_token": "tok_placeholder1",
            "customer": {"customer_code": "CUS_placeholder1"},
            "plan": {"plan_code": "PLN_placeholder_lite_monthly"},
        },
        expect=200,
    )
    rec.call(
        "my-subscription-paid-ngn",
        "Paid NGN tenant: billing_provider paystack, billing_currency_locked true, "
        "current_plan_price in kobo.",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["ng"],
        expect=200,
    )
    rec.call(
        "init-ngn-lock-ignores-checkout-country",
        "The soft lock: a paid NGN tenant upgrading with checkout_country US stays NGN/Paystack.",
        "POST",
        init,
        body={"tier": "professional", "billing_cycle": "monthly", "checkout_country": "US"},
        token=tokens["ng"],
        note=SIM_PS,
        expect=200,
    )
    rec.call(
        "init-ngn-same-tier-400",
        "Error: an active tenant cannot initialise a lower or equal tier (a plain string detail; "
        "use the downgrade flow for a lower one).",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "NG"},
        token=tokens["ng"],
        expect=400,
    )

    # ============================================================== 4b. USD checkout (Flutterwave)
    rec.call(
        "init-checkout-country-ng-overrides-signup-currency",
        "A trial tenant that signed up from the US starts checkout from Nigeria: the request "
        "country wins, so this checkout is NGN on Paystack.",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "NG"},
        token=tokens["us"],
        note=SIM_PS,
        expect=200,
    )
    rec.call(
        "init-usd-default-no-country",
        "No checkout_country at all: the answer is USD on Flutterwave (default to USD), "
        "even for a tenant whose signup country was unusable. access_code is null.",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "monthly"},
        token=tokens["bad"],
        note=SIM_FW,
        expect=200,
    )
    r = rec.call(
        "init-usd-checkout-country-us",
        "Start checkout from the US: USD on Flutterwave. amount is cents; access_code is null.",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "US"},
        token=tokens["us"],
        note=SIM_FW + " The authorization_url is the fake's.",
        expect=200,
    )
    us_ref = r.json()["reference"]
    rec.call(
        "verify-usd-missing-transaction-id",
        "Error: Flutterwave needs transaction_id; without it the call is a 400 invalid_transaction.",
        "POST",
        verify,
        body={"reference": us_ref},
        token=tokens["us"],
        expect=400,
    )
    rec.call(
        "verify-usd-malformed-transaction-id",
        "Error: a transaction_id that is not digits is a 400 invalid_transaction.",
        "POST",
        verify,
        body={"reference": us_ref, "transaction_id": "abc"},
        token=tokens["us"],
        expect=400,
    )
    rec.call(
        "verify-unknown-reference",
        "Error: a reference that does not exist: 404 with a plain string detail.",
        "POST",
        verify,
        body={"reference": "luran_usd_unknown_000000000000", "transaction_id": "9001"},
        token=tokens["us"],
        expect=404,
    )
    rec.call(
        "verify-other-tenants-reference",
        "Error: another tenant's reference: 403 with a plain string detail.",
        "POST",
        verify,
        body={"reference": ng_ref},
        token=tokens["us"],
        expect=403,
    )
    rec.call(
        "verify-usd-provider-does-not-know-transaction",
        "Provider failure on verify: 502 and detail is an OBJECT {code, message}. Here the fake "
        "Flutterwave answers 404 for a transaction id it has never seen; any provider error "
        "ends in the same body.",
        "POST",
        verify,
        body={"reference": us_ref, "transaction_id": "9001"},
        token=tokens["us"],
        note=SIM_FW + " The 404 is the fake's invention; the real provider's error shape is "
        "unverified, but the app maps every provider failure to this same 502 body.",
        expect=502,
    )
    fakes.fw_pay("9001", us_ref, status="pending")
    rec.call(
        "verify-usd-pending",
        "The provider says the charge is still pending: 200 with status pending. Poll again; "
        "do not show a result yet.",
        "POST",
        verify,
        body={"reference": us_ref, "transaction_id": "9001"},
        token=tokens["us"],
        note=SIM_FW,
        expect=200,
    )
    fakes.fw_pay("9001", us_ref, status="successful")
    rec.call(
        "verify-usd-success",
        "The charge succeeded: Luran re-verifies it with the provider and activates the plan "
        "immediately. subscription_code is null for Flutterwave.",
        "POST",
        verify,
        body={"reference": us_ref, "transaction_id": "9001"},
        token=tokens["us"],
        note=SIM_FW + " The charge, its amount and the subscription are the fake's.",
        expect=200,
    )
    rec.call(
        "verify-usd-success-repeat",
        "Verify is idempotent: calling it again (or after the webhook) returns the same success.",
        "POST",
        verify,
        body={"reference": us_ref, "transaction_id": "9001"},
        token=tokens["us"],
        expect=200,
    )
    rec.call(
        "my-subscription-paid-usd",
        "Paid USD tenant: billing_provider flutterwave, billing_currency_locked true, "
        "current_plan_price in cents, subscription_ends_at includes a 3-day grace.",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["us"],
        expect=200,
    )

    # upgrade with credit + lock, on a period that is 10 days in
    db_shift_period(tenants["us"], started_days_ago=10, ended_days_ago=None)
    r = rec.call(
        "init-usd-upgrade-credit-and-lock",
        "A paid USD tenant upgrades mid-period AND sends checkout_country NG. The lock ignores "
        "the country (still USD/Flutterwave), and amount is LOWER than the professional "
        "price (4000): the unused part of the lite period is credited.",
        "POST",
        init,
        body={"tier": "professional", "billing_cycle": "monthly", "checkout_country": "NG"},
        token=tokens["us"],
        note=SIM_FW + " The period start was back-dated 10 days through the scratch database "
        "(a real period takes 30 days), so the credit is about 20/30 of the lite price.",
        expect=200,
    )
    up_ref = r.json()["reference"]
    fakes.fw_pay("9002", up_ref)
    rec.call(
        "verify-usd-upgrade-success",
        "Verify settles the credited upgrade: amount is the credited first charge, tier is "
        "professional.",
        "POST",
        verify,
        body={"reference": up_ref, "transaction_id": "9002"},
        token=tokens["us"],
        note=SIM_FW,
        expect=200,
    )
    rec.call(
        "my-subscription-usd-after-upgrade",
        "After the upgrade: professional, active, the period restarted.",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["us"],
        expect=200,
    )
    rec.call(
        "init-usd-lower-tier-400",
        "Error: an active USD tenant cannot initialise a lower tier (plain string detail).",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "monthly"},
        token=tokens["us"],
        expect=400,
    )
    r = rec.call(
        "init-usd-for-mismatch",
        "Start a growth checkout (used next to show a payment that does not match).",
        "POST",
        init,
        body={"tier": "growth", "billing_cycle": "monthly"},
        token=tokens["us"],
        note=SIM_FW,
        expect=200,
    )
    mm_ref = r.json()["reference"]
    fakes.fw_pay("9003", mm_ref, amount_minor=100)
    rec.call(
        "verify-usd-payment-mismatch",
        "The provider's charge (1.00 USD) does not match the checkout: 409 payment_mismatch, "
        "nothing is activated, the row is marked failed. If the customer really paid, this is "
        "a manual refund: show the support message.",
        "POST",
        verify,
        body={"reference": mm_ref, "transaction_id": "9003"},
        token=tokens["us"],
        note=SIM_FW + " The mismatching amount is the capture script's.",
        expect=409,
    )
    fakes.fw_modes.add("payments_fail")
    rec.call(
        "init-usd-provider-error",
        "Provider failure on initialize: 502 and detail is an OBJECT {code, message} (not a "
        "string). Render detail.message when detail is an object.",
        "POST",
        init,
        body={"tier": "growth", "billing_cycle": "monthly"},
        token=tokens["us"],
        note=SIM_FW + " The fake answers 500 to POST /payments.",
        expect=502,
    )
    fakes.fw_modes.discard("payments_fail")
    if nousd:
        rec.call(
            "init-usd-checkout-unavailable",
            "USD card checkout switched off: 503 and detail is an OBJECT with code "
            "checkout_unavailable. Show 'Contact us' instead of a checkout button.",
            "POST",
            init,
            body={"tier": "growth", "billing_cycle": "monthly"},
            token=tokens["us"],
            base=nousd,
            note="Served by a second app instance started with BILLING_PROVIDER_USD blank.",
            expect=503,
        )

    # ============================================================== 5. cancel (USD)
    rec.call(
        "cancel-trial-400",
        "Error: a trial cannot be cancelled (plain string detail).",
        "POST",
        "/api/v1/subscription/cancel",
        body={"reason": "testing", "immediate": False},
        token=tokens["bad"],
        expect=400,
    )
    rec.call(
        "cancel-usd",
        "USD cancel: always end of period (immediate is ignored). Renewals stop at the provider, "
        "access continues to ends_at, refund_eligible false. can_reactivate_until is returned "
        "but there is NO reactivation endpoint.",
        "POST",
        "/api/v1/subscription/cancel",
        body={"reason": "Closing the account", "immediate": True},
        token=tokens["us"],
        note=SIM_FW + " `immediate: true` was sent on purpose: it is ignored for USD.",
        expect=200,
    )
    rec.call(
        "cancel-usd-repeat",
        "A repeated cancel is harmless: the same outcome, no second provider call.",
        "POST",
        "/api/v1/subscription/cancel",
        body={"reason": "Closing the account", "immediate": False},
        token=tokens["us"],
        expect=200,
    )
    rec.call(
        "my-subscription-usd-after-cancel",
        "After a USD cancel the status is STILL active; only subscription_ends_at moved (to "
        "the end of the paid period, without the 3-day grace).",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["us"],
        expect=200,
    )

    # a paid USD tenant whose provider subscription cannot be found (no subscription was created)
    r = rec.call(
        "setup-nf-init",
        "setup",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "US"},
        token=tokens["nf"],
        quiet=True,
        expect=200,
    )
    nf_ref = r.json()["reference"]
    fakes.fw_pay("9005", nf_ref, create_subscription=False)
    rec.call(
        "setup-nf-verify",
        "setup",
        "POST",
        verify,
        body={"reference": nf_ref, "transaction_id": "9005"},
        token=tokens["nf"],
        quiet=True,
        expect=200,
    )
    rec.call(
        "cancel-usd-subscription-not-found",
        "USD cancel when no provider subscription can be found: still 200 and access runs to "
        "the period end, but provider_cancel is not_found and message ends with a notice. Show "
        "message to the customer: renewals may have to be stopped by support.",
        "POST",
        "/api/v1/subscription/cancel",
        body={"reason": "Closing the account", "immediate": False},
        token=tokens["nf"],
        note=SIM_FW + " The fake created no subscription for this charge (the script chose "
        "that), so the e-mail lookup finds nothing.",
        expect=200,
    )

    # ============================================================== 5b. downgrade (USD)
    r = rec.call(
        "setup-dg-init",
        "setup",
        "POST",
        init,
        body={"tier": "growth", "billing_cycle": "monthly", "checkout_country": "US"},
        token=tokens["dg"],
        quiet=True,
        expect=200,
    )
    dg_ref = r.json()["reference"]
    fakes.fw_pay("9010", dg_ref)
    rec.call(
        "setup-dg-verify",
        "setup",
        "POST",
        verify,
        body={"reference": dg_ref, "transaction_id": "9010"},
        token=tokens["dg"],
        quiet=True,
        expect=200,
    )
    down = "/api/v1/subscription/downgrade"
    rec.call(
        "downgrade-usd-same-tier-400",
        "Error: downgrading to the current tier (a plain string detail).",
        "POST",
        down,
        body={"tier": "growth", "reason": "test"},
        token=tokens["dg"],
        expect=400,
    )
    rec.call(
        "downgrade-usd-invalid-target-400",
        "Error: a USD downgrade target must be lite, professional or growth (plain string).",
        "POST",
        down,
        body={"tier": "trial", "reason": "test"},
        token=tokens["dg"],
        expect=400,
    )
    fakes.fw_modes.add("cancel_fail")
    rec.call(
        "downgrade-usd-provider-error",
        "Provider failure while stopping renewals: 502 and detail is an OBJECT; nothing changed.",
        "POST",
        down,
        body={"tier": "lite", "reason": "Too expensive"},
        token=tokens["dg"],
        note=SIM_FW + " The fake answers 500 to the cancel call.",
        expect=502,
    )
    fakes.fw_modes.discard("cancel_fail")
    rec.call(
        "downgrade-usd",
        "USD downgrade is SCHEDULED for the period end: the tier stays growth until effective_at; "
        "checkout_required is true; next_billing_amount / next_billing_currency are the new "
        "plan's price.",
        "POST",
        down,
        body={"tier": "lite", "reason": "Too expensive"},
        token=tokens["dg"],
        note=SIM_FW,
        expect=200,
    )
    rec.call(
        "my-subscription-usd-downgrade-scheduled",
        "After scheduling the downgrade the tenant is still growth/active.",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["dg"],
        expect=200,
    )
    rec.call(
        "init-usd-after-downgrade-before-period-end",
        "Before the period ends the tenant cannot buy the smaller plan: 400 (plain string).",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "monthly"},
        token=tokens["dg"],
        expect=400,
    )
    db_shift_period(tenants["dg"], started_days_ago=31, ended_days_ago=1)
    r = rec.call(
        "init-usd-after-period-end-smaller-plan",
        "After the period ended the tenant checks out on the smaller plan at the full price (no "
        "credit).",
        "POST",
        init,
        body={"tier": "lite", "billing_cycle": "monthly"},
        token=tokens["dg"],
        note=SIM_FW + " The period was ended through the scratch database (a real one takes 30 "
        "days); the job that flips an ended period's status has not run, the status is still "
        "active.",
        expect=200,
    )
    lite_ref = r.json()["reference"]
    fakes.fw_pay("9011", lite_ref)
    rec.call(
        "verify-usd-smaller-plan-success",
        "Verify settles the smaller plan.",
        "POST",
        verify,
        body={"reference": lite_ref, "transaction_id": "9011"},
        token=tokens["dg"],
        note=SIM_FW,
        expect=200,
    )

    # ============================================================== 6. Flutterwave webhook
    hook = "/api/v1/webhooks/flutterwave"
    r = rec.call(
        "setup-wh-init",
        "setup",
        "POST",
        init,
        body={"tier": "professional", "billing_cycle": "monthly", "checkout_country": "US"},
        token=tokens["wh"],
        quiet=True,
        expect=200,
    )
    wh_ref = r.json()["reference"]

    def fw_event(slug, description, event, data, *, hash_value=None, expect=200, note=None):
        raw = json.dumps({"event": event, "data": data}).encode()
        sent = {} if hash_value is None else {"verif-hash": hash_value}
        return rec.call(
            slug,
            description,
            "POST",
            hook,
            raw_content=raw,
            show_headers=sent,
            note=note
            or "SIMULATED provider event: sent by the capture script with the placeholder "
            "verif-hash. The payload shape comes from the code's reading of Flutterwave's docs, "
            "not from a captured delivery.",
            expect=expect,
        )

    fw_event(
        "webhook-flutterwave-bad-hash",
        "Wrong verif-hash: 401 and a {error} body (not {detail}).",
        "charge.completed",
        {"id": 9020},
        hash_value="wrong-placeholder-hash",
        expect=401,
    )
    fw_event(
        "webhook-flutterwave-missing-hash",
        "No verif-hash header at all: the same 401.",
        "charge.completed",
        {"id": 9020},
        expect=401,
    )
    rec.call(
        "webhook-flutterwave-invalid-json",
        "A body that is not JSON (with a valid hash): 400.",
        "POST",
        hook,
        raw_content=b"not json",
        show_headers={"verif-hash": flw_hash},
        expect=400,
    )
    fw_event(
        "webhook-flutterwave-missing-event",
        "A JSON body without an event name (valid hash): 400.",
        "",
        {},
        hash_value=flw_hash,
        expect=400,
    )
    fakes.fw_pay("9020", wh_ref)
    fakes.fw_modes.add("verify_fail")
    fw_event(
        "webhook-flutterwave-provider-down",
        "The provider cannot be reached to re-verify the charge: 500 so Flutterwave retries.",
        "charge.completed",
        {"id": 9020, "tx_ref": wh_ref, "status": "successful"},
        hash_value=flw_hash,
        expect=500,
        note=SIM_FW + " The fake answers 500 to the verify call.",
    )
    fakes.fw_modes.discard("verify_fail")
    fw_event(
        "webhook-flutterwave-initial-charge",
        "charge.completed for a checkout we know: re-verified with the provider, then settled "
        "(the webhook can land before the customer's redirect verify).",
        "charge.completed",
        {"id": 9020, "tx_ref": wh_ref, "status": "successful", "amount": 40, "currency": "USD"},
        hash_value=flw_hash,
        expect=200,
        note=SIM_FW + " Event simulated by the script; the re-verify answer is the fake's.",
    )
    fw_event(
        "webhook-flutterwave-duplicate-delivery",
        "The same event again: already_processed (Flutterwave redelivers).",
        "charge.completed",
        {"id": 9020, "tx_ref": wh_ref, "status": "successful", "amount": 40, "currency": "USD"},
        hash_value=flw_hash,
        expect=200,
        note=SIM_FW,
    )
    rec.call(
        "verify-usd-after-webhook",
        "The customer's redirect verify after the webhook already settled: still 200 success.",
        "POST",
        verify,
        body={"reference": wh_ref, "transaction_id": "9020"},
        token=tokens["wh"],
        note=SIM_FW,
        expect=200,
    )
    # a renewal: a charge whose tx_ref is not one of our checkouts, mapped by the payer e-mail
    db_shift_period(tenants["wh"], started_days_ago=30, ended_days_ago=-3)
    rec.call(
        "my-subscription-wh-before-renewal",
        "Before the renewal webhook (the period was back-dated 30 days through the scratch DB: it "
        "started 30 days ago and its 3-day grace ends in 3 days).",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["wh"],
        expect=200,
    )
    renewal_ref = "placeholder-renewal-tx-ref"
    fakes.fw_pay("9021", renewal_ref, amount_minor=4000, email=emails["wh"])
    fw_event(
        "webhook-flutterwave-renewal",
        "A renewal charge (a tx_ref that is not one of our checkouts) is mapped to the tenant by "
        "the payer e-mail and moves the period forward.",
        "charge.completed",
        {"id": 9021, "tx_ref": renewal_ref, "status": "successful"},
        hash_value=flw_hash,
        expect=200,
        note=SIM_FW + " UNVERIFIED on the sandbox: the real renewal tx_ref shape.",
    )
    rec.call(
        "my-subscription-wh-after-renewal",
        "After the renewal webhook: subscription_starts_at / subscription_ends_at moved forward.",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["wh"],
        expect=200,
    )
    fw_event(
        "webhook-flutterwave-renewal-duplicate",
        "The renewal event again: already_processed.",
        "charge.completed",
        {"id": 9021, "tx_ref": renewal_ref, "status": "successful"},
        hash_value=flw_hash,
        expect=200,
        note=SIM_FW,
    )
    sub_id = db_tenant(tenants["wh"])["provider_subscription_id"]
    fw_event(
        "webhook-flutterwave-subscription-cancelled",
        "subscription.cancelled for the tenant's recorded subscription: access continues to the "
        "end of the period.",
        "subscription.cancelled",
        {"id": int(sub_id), "customer": {"email": emails["wh"]}, "status": "cancelled"},
        hash_value=flw_hash,
        expect=200,
        note="SIMULATED provider event. UNVERIFIED on the sandbox: the real subscription.cancelled "
        "payload shape (this one is what the code reads).",
    )
    rec.call(
        "my-subscription-wh-after-cancel-event",
        "After the cancel event: subscription_ends_at is the end of the paid period.",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["wh"],
        expect=200,
    )
    fw_event(
        "webhook-flutterwave-dispute-mapped",
        "A dispute event naming one of our transactions: processed (holds the tenant's referral "
        "reward).",
        "charge.dispute.create",
        {"transaction_id": 9020, "tx_ref": wh_ref},
        hash_value=flw_hash,
        expect=200,
        note="SIMULATED provider event. UNVERIFIED on the sandbox: the real dispute payload shape.",
    )
    fw_event(
        "webhook-flutterwave-dispute-unmapped",
        "A dispute event that names none of our transactions: skipped, nothing held.",
        "charge.dispute.create",
        {"id": 123456},
        hash_value=flw_hash,
        expect=200,
        note="SIMULATED provider event. UNVERIFIED on the sandbox: the real dispute payload shape.",
    )
    fw_event(
        "webhook-flutterwave-unknown-event",
        "Any other event name is acknowledged and ignored.",
        "transfer.completed",
        {"id": 1},
        hash_value=flw_hash,
        expect=200,
    )

    # ============================================================== 7. enterprise (platform admin)
    calc = "/api/v1/platform/pricing/enterprise/calculate"
    rec.call(
        "enterprise-quote-usd-monthly",
        "Quote, USD 25 members monthly (super admin).",
        "POST",
        calc,
        body={"members": 25, "billing_cycle": "monthly", "currency": "USD"},
        jar=admin_jar,
        expect=200,
    )
    rec.call(
        "enterprise-quote-ngn-annual",
        "Quote, NGN 25 members annual (annual is 10 x monthly).",
        "POST",
        calc,
        body={"members": 25, "billing_cycle": "annual", "currency": "NGN"},
        jar=admin_jar,
        expect=200,
    )
    rec.call(
        "enterprise-quote-old-conversations-body",
        "The retired {conversations} body is a 422.",
        "POST",
        calc,
        body={"conversations": 50000},
        jar=admin_jar,
        expect=422,
    )

    def offer_path(key: str) -> str:
        return f"/api/v1/platform/subscriptions/{tenants[key]}/enterprise-offer"

    rec.call(
        "enterprise-offer-get-404",
        "GET the open offer when there is none: 404 offer_not_found.",
        "GET",
        offer_path("eu"),
        jar=admin_jar,
        expect=404,
    )
    rec.call(
        "enterprise-offer-create-tenant-token-401",
        "A tenant token on the platform endpoint: 401 (it fails the platform-admin check first).",
        "POST",
        offer_path("eu"),
        body={"members": 5, "billing_cycle": "monthly", "reason": "five seats"},
        token=tokens["eu"],
        expect=401,
    )
    rec.call(
        "enterprise-offer-create-usd",
        "Create an offer for a USD tenant: a custom Flutterwave plan; 200 (not 201).",
        "POST",
        offer_path("eu"),
        body={"members": 25, "billing_cycle": "monthly", "reason": "Signed 25 seat deal"},
        jar=admin_jar,
        note=SIM_FW + " The custom plan is created on the fake.",
        expect=200,
    )
    rec.call(
        "enterprise-offer-get-200",
        "GET the open offer (the shape adds provider and status to my-subscription's).",
        "GET",
        offer_path("eu"),
        jar=admin_jar,
        expect=200,
    )
    rec.call(
        "enterprise-offer-create-second-voids-first",
        "A second offer for the same tenant voids the first and becomes the open one.",
        "POST",
        offer_path("eu"),
        body={"members": 40, "billing_cycle": "annual", "reason": "Signed 40 seat deal"},
        jar=admin_jar,
        note=SIM_FW,
        expect=200,
    )
    rec.call(
        "enterprise-offer-create-members-too-large",
        "Error: members above the largest price that can be charged online: 422 members_too_large "
        "(annual NGN allows at most 666 members).",
        "POST",
        offer_path("en"),
        body={"members": 667, "billing_cycle": "annual", "reason": "Too big"},
        jar=admin_jar,
        expect=422,
    )
    rec.call(
        "enterprise-offer-create-ngn",
        "Create an offer for an NGN tenant: a custom Paystack plan, amount in kobo.",
        "POST",
        offer_path("en"),
        body={"members": 25, "billing_cycle": "monthly", "reason": "Signed 25 seat deal"},
        jar=admin_jar,
        note=SIM_PS + " The custom plan is created on the fake.",
        expect=200,
    )
    if nousd:
        rec.call(
            "enterprise-offer-create-checkout-unavailable",
            "Error: no card provider configured for the tenant's currency: 503.",
            "POST",
            offer_path("bad"),
            body={"members": 25, "billing_cycle": "monthly", "reason": "Signed 25 seat deal"},
            jar=admin_jar,
            base=nousd,
            note="Served by a second app instance started with BILLING_PROVIDER_USD blank.",
            expect=503,
        )
    rec.call(
        "my-subscription-with-enterprise-offer",
        "A tenant with an open offer: enterprise_offer is {offer_id, currency, members, "
        "billing_cycle, amount, amount_display} (no provider/status).",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["eu"],
        expect=200,
    )
    rec.call(
        "init-enterprise-without-offer-400",
        "Error: enterprise checkout without an offer (a plain string detail).",
        "POST",
        init,
        body={"tier": "enterprise", "billing_cycle": "monthly"},
        token=tokens["bad"],
        expect=400,
    )
    rec.call(
        "init-enterprise-wrong-cycle-400",
        "Error: the billing_cycle must equal the offer's (plain string detail).",
        "POST",
        init,
        body={"tier": "enterprise", "billing_cycle": "monthly"},
        token=tokens["eu"],
        expect=400,
    )
    r = rec.call(
        "init-enterprise-usd",
        "Enterprise checkout for a USD offer: currency, provider, plan and amount come from the "
        "offer; checkout_country is ignored.",
        "POST",
        init,
        body={"tier": "enterprise", "billing_cycle": "annual", "checkout_country": "NG"},
        token=tokens["eu"],
        note=SIM_FW,
        expect=200,
    )
    ent_ref = r.json()["reference"]
    rec.call(
        "init-enterprise-ngn",
        "Enterprise checkout for an NGN offer: Paystack, access_code set, reference starts "
        "luran_ent_.",
        "POST",
        init,
        body={"tier": "enterprise", "billing_cycle": "monthly"},
        token=tokens["en"],
        note=SIM_PS,
        expect=200,
    )
    fakes.fw_pay("9030", ent_ref)
    rec.call(
        "verify-enterprise-usd-success",
        "Verify settles the Enterprise offer (Flutterwave).",
        "POST",
        verify,
        body={"reference": ent_ref, "transaction_id": "9030"},
        token=tokens["eu"],
        note=SIM_FW,
        expect=200,
    )
    rec.call(
        "my-subscription-enterprise-after-payment",
        "After settlement: tier enterprise, enterprise_offer null (the offer is paid).",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["eu"],
        expect=200,
    )

    # --- an offer that is voided while its checkout is pending: the payment is refused
    rec.call(
        "setup-refusal-offer-a",
        "setup",
        "POST",
        offer_path("bad"),
        body={"members": 10, "billing_cycle": "monthly", "reason": "First offer"},
        jar=admin_jar,
        quiet=True,
        expect=200,
    )
    r = rec.call(
        "setup-refusal-init",
        "setup",
        "POST",
        init,
        body={"tier": "enterprise", "billing_cycle": "monthly"},
        token=tokens["bad"],
        quiet=True,
        expect=200,
    )
    void_ref = r.json()["reference"]
    rec.call(
        "enterprise-offer-create-replaces-pending-checkout",
        "A newer offer for the tenant whose checkout for the OLD offer is still open: the old "
        "offer becomes void.",
        "POST",
        offer_path("bad"),
        body={"members": 12, "billing_cycle": "monthly", "reason": "Replacement offer"},
        jar=admin_jar,
        note=SIM_FW,
        expect=200,
    )
    fakes.fw_pay("9031", void_ref)
    rec.call(
        "verify-enterprise-usd-refused-409",
        "The customer paid the checkout of the voided offer: Luran refuses it. 409 "
        "payment_mismatch, the row is marked failed, the tenant is not upgraded. A paid charge "
        "that is refused needs a manual refund: show the support message.",
        "POST",
        verify,
        body={"reference": void_ref, "transaction_id": "9031"},
        token=tokens["bad"],
        note=SIM_FW,
        expect=409,
    )
    rec.call(
        "my-subscription-after-refused-enterprise-payment",
        "After the refusal the tenant is unchanged (still trial) and shows the replacement offer.",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["bad"],
        expect=200,
    )

    # ============================================================== 8. platform admin
    rec.call(
        "platform-tenants-list",
        "Tenants list: billing_currency (never null) and billing_provider on every row.",
        "GET",
        "/api/v1/platform/tenants",
        query={"limit": 20},
        jar=admin_jar,
        expect=200,
    )
    rec.call(
        "platform-tenant-detail",
        "Tenant detail: billing_currency and billing_provider.",
        "GET",
        f"/api/v1/platform/tenants/{tenants['us']}",
        jar=admin_jar,
        expect=200,
    )
    rec.call(
        "platform-subscription-details-usd",
        "Subscription details of a USD tenant: billing_currency_locked, revenue_by_currency "
        "(minor units) and total_revenue_naira (NGN payments only).",
        "GET",
        f"/api/v1/platform/subscriptions/{tenants['us']}",
        jar=admin_jar,
        expect=200,
    )
    rec.call(
        "platform-subscription-details-ngn",
        "Subscription details of an NGN tenant.",
        "GET",
        f"/api/v1/platform/subscriptions/{tenants['ng']}",
        jar=admin_jar,
        expect=200,
    )
    fin = "/api/v1/platform/financials"
    for slug, path, text in (
        ("financials-revenue-breakdown-usd", "revenue-breakdown", "Revenue breakdown in USD."),
        ("financials-payment-analytics-usd", "payment-analytics", "Payment analytics in USD."),
        ("financials-summary-usd", "summary", "Financial summary in USD."),
        ("financials-forecast-usd", "forecast", "Forecast in USD."),
    ):
        rec.call(
            slug,
            text + " Money is a major-unit float in the requested currency; available_currencies "
            "lists the currencies that have payments.",
            "GET",
            f"{fin}/{path}",
            query={"currency": "USD"},
            jar=admin_jar,
            expect=200,
        )
    rec.call(
        "financials-summary-ngn-default",
        "Financial summary with no currency: NGN.",
        "GET",
        f"{fin}/summary",
        jar=admin_jar,
        expect=200,
    )
    rec.call(
        "financials-invalid-currency",
        "An unsupported report currency is a 422.",
        "GET",
        f"{fin}/summary",
        query={"currency": "EUR"},
        jar=admin_jar,
        expect=422,
    )
    rec.call(
        "analytics-revenue-mrr-by-currency",
        "Revenue metrics: the legacy mrr / arr are NGN tenants only; mrr_by_currency has every "
        "currency in minor units.",
        "GET",
        "/api/v1/platform/analytics/revenue",
        jar=admin_jar,
        expect=200,
    )

    rec.call(
        "analytics-dashboard-summary",
        "The platform dashboard summary: its revenue block carries the legacy NGN-only mrr plus "
        "mrr_by_currency.",
        "GET",
        "/api/v1/platform/analytics/dashboard",
        jar=admin_jar,
        expect=200,
    )

    flags = "/api/v1/platform/subscriptions/billing-flags"
    r = rec.call(
        "billing-flags-list-open",
        "Open review flags: the NGN tenant paid its first charge with a non-NG card.",
        "GET",
        flags,
        jar=admin_jar,
        expect=200,
    )
    flag_id = r.json()[0]["id"]
    rec.call(
        "billing-flags-list-invalid-status",
        "An unknown status filter is a 422.",
        "GET",
        flags,
        query={"status": "bogus"},
        jar=admin_jar,
        expect=422,
    )
    rec.call(
        "billing-flag-resolve",
        "Resolve a flag: reviewed_by / reviewed_at / resolution (not resolved_*).",
        "POST",
        f"{flags}/{flag_id}/resolve",
        body={"resolution": "Checked: a travelling customer, payment accepted"},
        jar=admin_jar,
        expect=200,
    )
    rec.call(
        "billing-flag-resolve-again",
        "Resolving a resolved flag: 409 already_resolved.",
        "POST",
        f"{flags}/{flag_id}/resolve",
        body={"resolution": "again"},
        jar=admin_jar,
        expect=409,
    )
    rec.call(
        "billing-flag-resolve-unknown",
        "Resolving an unknown flag: 404 flag_not_found.",
        "POST",
        f"{flags}/11111111-1111-4111-8111-111111111111/resolve",
        body={"resolution": "nothing here"},
        jar=admin_jar,
        expect=404,
    )
    rec.call(
        "billing-flags-list-all",
        "All flags (status=all), including the resolved one.",
        "GET",
        flags,
        query={"status": "all"},
        jar=admin_jar,
        expect=200,
    )

    # --- currency override
    def override_path(key_or_id: str) -> str:
        return (
            f"/api/v1/platform/subscriptions/{tenants.get(key_or_id, key_or_id)}/billing-currency"
        )

    rec.call(
        "platform-create-plain-admin",
        "Super admin creates a plain ADMIN (used to show the 403).",
        "POST",
        "/api/v1/platform/auth/admins",
        body={
            "email": PLAIN_ADMIN_EMAIL,
            "password": PASSWORD,
            "full_name": "Pat Admin",
            "role": "ADMIN",
        },
        jar=admin_jar,
        expect=201,
    )
    rec.call(
        "platform-plain-admin-login",
        "The plain ADMIN signs in.",
        "POST",
        "/api/v1/platform/auth/login",
        body={"email": PLAIN_ADMIN_EMAIL, "password": PASSWORD},
        jar=plain_jar,
        expect=200,
    )
    rec.call(
        "override-plain-admin-403",
        "Only a super admin may override: a plain ADMIN gets 403.",
        "POST",
        override_path("bad"),
        body={"currency": "NGN", "reason": "Customer moved to Lagos"},
        jar=plain_jar,
        expect=403,
    )
    rec.call(
        "override-invalid-currency-422",
        "An unsupported currency is a 422.",
        "POST",
        override_path("bad"),
        body={"currency": "EUR", "reason": "Customer moved"},
        jar=admin_jar,
        expect=422,
    )
    rec.call(
        "override-unknown-tenant-404",
        "Unknown tenant: 404 tenant_not_found.",
        "POST",
        override_path("11111111-1111-4111-8111-111111111111"),
        body={"currency": "NGN", "reason": "Customer moved to Lagos"},
        jar=admin_jar,
        expect=404,
    )
    rec.call(
        "override-trial-tenant",
        "Override a tenant with no live subscription (a trial): 200, cancelled_subscription "
        "false, subscription_ends_at null.",
        "POST",
        override_path("bad"),
        body={"currency": "NGN", "reason": "Customer moved to Lagos"},
        jar=admin_jar,
        expect=200,
    )
    rec.call(
        "override-currency-unchanged-400",
        "The tenant already bills in that currency: 400 currency_unchanged.",
        "POST",
        override_path("bad"),
        body={"currency": "NGN", "reason": "Customer moved to Lagos"},
        jar=admin_jar,
        expect=400,
    )
    fakes.fw_modes.add("cancel_fail")
    rec.call(
        "override-provider-error-502",
        "A live USD subscription whose provider cancel fails: 502 provider_error, nothing "
        "changed (detail is an object).",
        "POST",
        override_path("dg"),
        body={"currency": "NGN", "reason": "Customer moved to Lagos"},
        jar=admin_jar,
        note=SIM_FW + " The fake answers 500 to the cancel call.",
        expect=502,
    )
    fakes.fw_modes.discard("cancel_fail")
    rec.call(
        "override-live-usd-subscription",
        "A live USD subscription is cancelled at the provider and runs to the period end; the "
        "tenant re-subscribes in the new currency. cancelled_subscription true.",
        "POST",
        override_path("dg"),
        body={"currency": "NGN", "reason": "Customer moved to Lagos"},
        jar=admin_jar,
        note=SIM_FW,
        expect=200,
    )
    rec.call(
        "override-live-ngn-subscription-first-attempt",
        "A live NGN (Paystack) subscription, first attempt: the code is read from our payment "
        "row, the e-mail token comes from Paystack, and the disable call is made. The answer is "
        "502 provider_error although the (simulated) subscription WAS disabled.",
        "POST",
        override_path("ng"),
        body={"currency": "USD", "reason": "Customer relocated abroad"},
        jar=admin_jar,
        note=SIM_PS
        + " POSSIBLE BUG, not changed here: the fake's disable answer is Paystack's documented "
        "{status, message} with no data field; PaystackService.cancel_subscription reads "
        "result['data'] after the disable and raises KeyError, so the app reports a provider "
        "error although Paystack already disabled the subscription. UNVERIFIED on the sandbox: "
        "whether the real disable answer carries data, and Paystack's get-subscription fields "
        "(email_token, next_payment_date, customer code, status words).",
        expect=502,
    )
    rec.call(
        "override-live-ngn-subscription-retry",
        "The same override again: Paystack now reports the subscription as non-renewing, which "
        "counts as already stopped, so the override completes (cancelled_subscription true).",
        "POST",
        override_path("ng"),
        body={"currency": "USD", "reason": "Customer relocated abroad"},
        jar=admin_jar,
        note=SIM_PS + " The fake's subscription status is non-renewing after the first attempt.",
        expect=200,
    )
    rec.call(
        "my-subscription-after-override",
        "After the override the tenant's billing_currency is the new one, but it is still locked "
        "to the paid period that was running.",
        "GET",
        "/api/v1/subscription/my-subscription",
        token=tokens["dg"],
        expect=200,
    )


# --------------------------------------------------------------------------------- INDEX.md

HOW_RUN = """\
## How the app was run

A scratch Postgres database (`billing_capture`, migrated with `alembic upgrade head`; the script
then seeds the plan rows with the project's own `scripts/seed_data.create_subscription_plans`) and Redis
logical database 5 on a private port; uvicorn on 127.0.0.1:18766 started by hand with an
environment file of FAKE values (a throwaway Fernet `ENCRYPTION_KEY`, `ENVIRONMENT=test`,
`BILLING_PROVIDER_NGN=paystack`, `BILLING_PROVIDER_USD=flutterwave`, placeholder Flutterwave plan
ids and webhook hash). A second instance on 127.0.0.1:18767 had `BILLING_PROVIDER_USD` blank (USD
checkout off) for the `checkout_unavailable` captures. `PAYSTACK_BASE_URL` and
`FLUTTERWAVE_BASE_URL` pointed at the capture script's fake provider servers, so no real network
call was made. The per-IP HTTP rate-limit counters in the scratch Redis were cleared before every
call (signup alone allows 3 an hour); the 429 shape is not captured here. SMTP was not configured:
no e-mail left the machine.

## Simulated (everything a provider says)

Every provider answer in these captures comes from the script's fake Paystack / Flutterwave:
checkout links, hosted-payment results, transaction verification, subscription lists and cancels,
custom plan creation, and every provider webhook (`verif-hash` for Flutterwave, an HMAC with the
fake key for Paystack). The captures prove Luran's own request/response contract, not the
providers' real behaviour. Steps done through the project's code on the scratch database instead of
HTTP are named in each capture's `note` (first super admin, activating signed-up users, back-dating
or ending a paid period).

## Not exercised

- A real Paystack or Flutterwave sandbox round trip (see the frontend guide's verification table
  for the list of shapes that are still unverified there).
- `409 subscription_changed` (needs a concurrent change during a provider call).
- A real card-country flag from a real charge (the flag here comes from a simulated
  `charge.success` carrying `country_code: "US"`).
- The 429 rate-limit shape, e-mail delivery, and the browser.
"""


def write_index(out_dir: Path, rec: Recorder) -> None:
    lines = [
        "# Dual-currency billing: live captures",
        "",
        "Real requests and responses from the billing backend, recorded by "
        "`scripts/capture_billing.py` against a locally running app on a scratch Postgres "
        "database and Redis, with FAKE provider servers (nothing real: no production, no "
        "Paystack, no Flutterwave, no e-mail).",
        "",
        "Each file is `{description, note?, request, response, redacted?}`. Bodies are verbatim. "
        'Only secrets are replaced with `"<redacted>"` (token and cookie values, the Paystack '
        "signature, the bearer token); placeholder values (the Flutterwave `verif-hash`, e-mails "
        "at example.com) are kept. IDs, references and timestamps are the scratch database's "
        "own, i.e. placeholders.",
        "",
        "## Captures",
        "",
        "| File | Call | Status | What it shows |",
        "|---|---|---|---|",
    ]
    for file_name, description, call, status in rec.index:
        lines.append(f"| `{file_name}` | `{call}` | {status} | {description} |")
    lines += ["", HOW_RUN]
    (out_dir / "INDEX.md").write_text("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
