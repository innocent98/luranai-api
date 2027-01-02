"""Capture REAL responses of buyer sign-in against the app RUNNING on localhost.

Writes docs/fe-integration-captures/site-buyers/. docs/fe-integration-guide-site-buyers.md is copied
from these files; re-run to re-derive.

    DATABASE_URL=<empty, migrated, LOCAL database> REDIS_URL=<spare local db> \
        python scripts/capture_site_buyers.py

It reuses the setup, the in-process API and the writer of `capture_site_secure_checkout.py` (same
fakes: Paystack is an `httpx.MockTransport`, no renderer is called; ids, references, link tokens and
session tokens are replaced by numbered placeholders). A link token only ever arrives by email, so this
runs the real sender with the SMTP call faked and takes the link from the message it would have sent.

Where a state cannot be reached by waiting or by an API call, the local database or a setting is changed
directly and the capture's `note` says so.
"""

import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Importing it checks the database is local, fixes the settings and installs the fakes.
from scripts import capture_site_secure_checkout as base  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.services.email_service import EmailService  # noqa: E402
from app.workers import site_sign_in_emails  # noqa: E402

base.OUT = OUT = ROOT / "docs" / "fe-integration-captures" / "site-buyers"
base._PATTERNS += (
    (
        re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])"),
        lambda n: f"PLACEHOLDER-TOKEN-{n}",
    ),
)
base._counts.append(0)
P, BASE, BUYER, S = base.P, base.BASE, base.BUYER, base.S
rec, call, paystack = base.rec, base.call, base.paystack
CUSTOMERS = "/api/v1/site-customers"
LINK = re.compile(r"\?t=([A-Za-z0-9_-]{43})")

settings.SITE_SIGN_IN_ENABLED = True
settings.SITE_BUYER_EMAIL_PEPPER = "local-capture-pepper-placeholder-" + "0" * 16
settings.SITE_ORDER_EMAILS_ENABLED = False
outbox: list[dict] = []


def _fake_smtp(self, to_email, subject, html_content, text_content=None, **kw) -> bool:
    outbox.append({"to": to_email, "subject": subject, "text": text_content, **kw})
    return True


EmailService._send_email = _fake_smtp

_ips = iter(range(1, 250))


def visitor() -> str:
    return f"198.51.100.{next(_ips)}"


def mailed_token() -> str:
    """One run of the sender; returns the token in the last email it sent."""
    from app.db.session import SessionLocal

    with SessionLocal() as s:
        site_sign_in_emails.send_due(s)
    return LINK.search(outbox[-1]["text"]).group(1)


def raw(name, path, *, content, content_type, note=None, expect):
    """A request whose body is not the JSON the client would build."""
    response = base.http.post(
        path,
        content=content,
        headers={
            "Content-Type": content_type,
            "X-Renderer-Key": base.RENDERER_KEY,
            "X-Luran-Client-Ip": visitor(),
        },
    )
    assert response.status_code == expect, (name, response.status_code, response.text)
    doc = {
        "request": {
            "method": "POST",
            "url": path,
            "headers": {
                "Content-Type": content_type,
                "X-Renderer-Key": "<renderer key>",
                "X-Luran-Client-Ip": "<visitor ip>",
            },
            "raw_body": content,
        },
        "status": response.status_code,
        "response_headers": {
            k: v for k, v in response.headers.items() if k in ("content-type", "cache-control")
        },
        "response": response.json(),
    }
    if note:
        doc["note"] = note
    base.write(name, doc)


def scenarios() -> None:
    from sqlalchemy import delete

    from app.db.models.site_commerce import SiteLoginLink
    from app.db.models.tenant import Tenant
    from app.db.session import SessionLocal

    def forget_asks() -> None:
        """Stand in for waiting out the send limits."""
        with SessionLocal() as s:
            s.execute(delete(SiteLoginLink))
            s.commit()
        base.flush_limits()

    base.seed_plans()
    tenant, token = base.make_tenant("a")
    tenant_b, token_b = base.make_tenant("b")
    site = base.publish(tenant, token, "Mama Nkechi Kitchen")
    other = base.publish(tenant_b, token_b, "Second Shop")
    rice = base.offering(tenant, "Jollof rice (family pack)", 2500)
    base.keys(token)

    secure = f"{site['slug']}--secure.{BASE}"
    public = f"{site['slug']}.{BASE}"
    account = f"{P}/{secure}/account"
    no_shop = f"{P}/{other['slug']}--secure.{BASE}/account"  # published, no payment keys
    email = BUYER["email"]
    cart = {"items": [{"offering_id": rice, "qty": 2}], "buyer": BUYER}
    secure_host = f"{P}/secure-host?host={secure}"
    sign_in_url = f"{S}/{site['id']}/buyer-sign-in"

    def public_call(name, method, url, status, body=None, session=None, **kw):
        extra = {"X-Luran-Session": session} if session is not None else None
        return rec(name, method, url, expect=status, body=body, ip=visitor(), extra=extra, **kw)

    # an order placed as a guest, before there is an account
    r, _ = call("POST", f"{P}/{secure}/checkout", body=cart, ip=visitor())
    assert r.status_code == 201, r.text
    first = r.json()["reference"]
    paystack.set_paid(first, 500000)
    call("GET", f"{P}/{secure}/checkout/return?reference={first}", ip=visitor())

    public_call("01-secure-host-sign-in-offered", "GET", secure_host, 200)
    public_call("02-config-account-url", "GET", f"{P}/{public}/checkout/config", 200)

    # --- asking for a link ---------------------------------------------------------------------------
    ask = f"{account}/link"
    public_call("10-link-202", "POST", ask, 202, {"email": email})
    link_token = mailed_token()
    public_call(
        "11-link-202-unknown-address",
        "POST",
        ask,
        202,
        {"email": "nobody@example.com"},
        note="The same answer for an address with no account and no order.",
    )
    public_call("12-link-422-missing-email", "POST", ask, 422, {})
    public_call("13-link-422-invalid-email", "POST", ask, 422, {"email": "ada@localhost"})
    public_call("14-link-404-not-a-shop", "POST", f"{no_shop}/link", 404, {"email": email})
    public_call(
        "15-link-404-public-host", "POST", f"{P}/{public}/account/link", 404, {"email": email}
    )
    public_call("16-link-400-invalid-host", "POST", f"{P}/bad_host!/account/link", 400, {})
    rec("17-link-401-no-renderer-key", "POST", ask, body={"email": email}, expect=401)
    raw(
        "18-link-415-not-json",
        ask,
        content=f"email={email}",
        content_type="application/x-www-form-urlencoded",
        expect=415,
    )
    raw("19-link-422-bad-json", ask, content="{", content_type="application/json", expect=422)

    # --- confirming it -------------------------------------------------------------------------------
    public_call("20-peek-200", "POST", f"{ask}/peek", 200, {"token": link_token})
    public_call("21-peek-404-link-invalid", "POST", f"{ask}/peek", 404, {"token": "A" * 43})
    r = public_call("22-consume-200", "POST", f"{ask}/consume", 200, {"token": link_token})
    session = r.json()["session"]
    public_call(
        "23-consume-404-used",
        "POST",
        f"{ask}/consume",
        404,
        {"token": link_token},
        note="The link was used by 22. The same body answers a malformed, unknown or expired link and "
        "another site's.",
    )

    forget_asks()
    call("POST", ask, body={"email": "ada@gm\u0430il.com"}, ip=visitor())  # a Cyrillic a
    public_call(
        "24-peek-200-look-alike-domain",
        "POST",
        f"{ask}/peek",
        200,
        {"token": mailed_token()},
        note="Asked for with a Cyrillic letter in the domain. The API answers the ASCII form.",
    )

    # --- the account ---------------------------------------------------------------------------------
    public_call(
        "30-account-200",
        "GET",
        account,
        200,
        session=session,
        note="The order was placed as a guest before the account existed. No buyer field of it is "
        "returned, and nothing on the account is filled from it.",
    )
    public_call("31-account-401-no-session", "GET", account, 401)
    details = {
        "name": "Ada Obi",
        "phone": "+2348012345678",
        "addresses": ["12 Allen Avenue, Ikeja"],
    }
    public_call("32-account-put-200", "PUT", account, 200, details, session=session)
    public_call(
        "33-account-put-422",
        "PUT",
        account,
        422,
        {"name": "x" * 121, "phone": "call me", "addresses": ["a"] * 6},
        session=session,
    )

    # --- checkout --------------------------------------------------------------------------------------
    signed_cart = {**cart, "buyer": {k: v for k, v in BUYER.items() if k != "email"}}
    public_call(
        "40-checkout-201-with-session",
        "POST",
        f"{P}/{secure}/checkout",
        201,
        signed_cart,
        session=session,
        note="No buyer.email in the body: the account's address is used. One sent would be replaced.",
    )
    public_call(
        "41-checkout-401-session-expired",
        "POST",
        f"{P}/{secure}/checkout",
        401,
        cart,
        session="A" * 43,
    )

    # --- the owner's switch --------------------------------------------------------------------------
    rec("50-switch-on-200", "PUT", sign_in_url, token=token, body={"required": True}, expect=200)
    public_call("51-secure-host-required", "GET", secure_host, 200)
    public_call("52-checkout-401-sign-in-required", "POST", f"{P}/{secure}/checkout", 401, cart)
    rec(
        "53-site-get-carries-the-setting",
        "GET",
        f"{S}/{site['id']}",
        token=token,
        expect=200,
        trim=lambda body: {"data": {k: body["data"][k] for k in ("id", "buyers_must_sign_in")}},
        note="The response is the whole site; only two of its fields are kept here.",
    )
    rec("54-switch-off-200", "PUT", sign_in_url, token=token, body={"required": False}, expect=200)
    rec(
        "54b-switch-on-200-not-a-shop",
        "PUT",
        f"{S}/{other['id']}/buyer-sign-in",
        token=token_b,
        body={"required": True},
        expect=200,
        note="A published site with no payment keys: the setting is saved, sign-in does not work there.",
    )
    call("PUT", f"{S}/{other['id']}/buyer-sign-in", token=token_b, body={"required": False})
    rec(
        "55-switch-404-another-tenants-site",
        "PUT",
        sign_in_url,
        token=token_b,
        body={"required": True},
        expect=404,
    )
    rec("56-switch-422", "PUT", sign_in_url, token=token, body={"required": "yes"}, expect=422)
    settings.SITE_SIGN_IN_ENABLED = False
    note = "SITE_SIGN_IN_ENABLED was set to false for this request."
    rec(
        "57-switch-409-not-switched-on",
        "PUT",
        sign_in_url,
        token=token,
        body={"required": True},
        expect=409,
        note=note,
    )
    public_call("58-link-404-switched-off", "POST", ask, 404, {"email": email}, note=note)
    public_call("59-secure-host-switched-off", "GET", secure_host, 200, note=note)
    settings.SITE_SIGN_IN_ENABLED = True
    with SessionLocal() as s:
        row = s.get(Tenant, tenant_b)
        row.subscription_tier, row.capabilities.can_publish_site = "free", False
        s.commit()
    rec(
        "60-switch-403-plan",
        "PUT",
        f"{S}/{other['id']}/buyer-sign-in",
        token=token_b,
        body={"required": True},
        expect=403,
        note="The tenant's plan was set to free in the local database.",
    )

    # --- the owner's customer list -------------------------------------------------------------------
    forget_asks()
    call("POST", ask, body={"email": "bola@example.com"}, ip=visitor())
    call("POST", f"{ask}/consume", body={"token": mailed_token()}, ip=visitor())
    rec("70-customers-200", "GET", CUSTOMERS, token=token, expect=200)
    rec(
        "71-customers-by-site-page-of-1",
        "GET",
        f"{CUSTOMERS}?site_id={site['id']}&limit=1",
        token=token,
        expect=200,
    )
    rec(
        "72-customers-export-csv",
        "GET",
        f"{CUSTOMERS}/export.csv?site_id={site['id']}",
        token=token,
        expect=200,
        trim=lambda body: body.splitlines(),
        note="The CSV body, one list entry per line.",
    )
    rec("73-customers-404-another-tenants-site", "GET", f"{CUSTOMERS}?site_id={site['id']}",
        token=token_b, expect=404)  # fmt: skip
    rec("74-customers-422-cursor", "GET", f"{CUSTOMERS}?cursor=nonsense", token=token, expect=422)
    rec("75-customers-no-token", "GET", CUSTOMERS)

    # --- signing out and deleting --------------------------------------------------------------------
    forget_asks()
    call("POST", ask, body={"email": email}, ip=visitor())
    r, _ = call("POST", f"{ask}/consume", body={"token": mailed_token()}, ip=visitor())
    second = r.json()["session"]
    out = f"{account}/sign-out"
    public_call("80-sign-out-204", "POST", out, 204, {"everywhere": False}, session=session)
    public_call("81-account-401-after-sign-out", "GET", account, 401, session=session)
    public_call("82-sign-out-422", "POST", out, 422, {"everywhere": "yes"}, session=second)
    public_call("83-delete-204", "POST", f"{account}/delete", 204, {}, session=second)
    public_call("84-account-401-after-delete", "GET", account, 401, session=second)

    # --- limits --------------------------------------------------------------------------------------
    forget_asks()
    ip = visitor()
    for i in range(20):
        assert call("POST", ask, body={"email": f"g{i}@example.com"}, ip=ip)[0].status_code == 202
    rec("90-link-429-per-minute", "POST", ask, body={"email": email}, ip=ip, expect=429,
        note="The per-minute gate: 20 link requests from one visitor.")  # fmt: skip
    base.flush_limits()
    for i in range(10):
        assert call("POST", ask, body={"email": f"h{i}@example.com"}, ip=ip)[0].status_code == 202
    rec("91-link-429-per-hour", "POST", ask, body={"email": email}, ip=ip, expect=429,
        note="The hourly limit: 30 link requests from one visitor on one site. The per-minute keys "
        "were cleared in the local Redis to reach it.")  # fmt: skip

    base.write(
        "95-email-as-sent",
        {
            "note": "NOT LIVE: the SMTP call was faked. Subject, sender name and plain-text body of "
            "what the sender handed to it (it also has an HTML part).",
            "emails": [{k: outbox[0][k] for k in ("to", "from_name", "subject", "text")}],
        },
    )


def main() -> None:
    server = base.uvicorn.Server(
        base.uvicorn.Config(base.app, host="127.0.0.1", port=base.PORT, log_level="warning")
    )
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
        scenarios()
    finally:
        server.should_exit = True
        thread.join(timeout=15)


if __name__ == "__main__":
    main()
