"""Capture REAL responses of the Site Builder generation API (B2) against a RUNNING app + worker.

Writes docs/fe-integration-captures/site-builder-generation/. Everything quoted in
docs/fe-integration-guide-site-builder-generation.md is copied from these files; re-run to re-derive.

Local, throwaway infrastructure only (never staging/prod): a Postgres migrated to head, a spare
Redis db, the API with SITE_BUILDER_ENABLED=true, AND the Site Builder worker on its dedicated queue
(`arq app.workers.site_builder.WorkerSettings`) with a real OPENAI_API_KEY (costs about $0.003 a site).

    python -m tests.fakes.live_stub api --port 8592
    arq app.workers.site_builder.WorkerSettings          # second terminal, same environment
    CAPTURE_API=http://127.0.0.1:8592 python scripts/capture_site_generation.py
    # then restart the WORKER with SITE_BUILDER_GENERATE_MODEL=no-such-model and append the failure run:
    CAPTURE_PHASE=failure CAPTURE_API=http://127.0.0.1:8592 python scripts/capture_site_generation.py

Cases that cannot be produced live without breaking local infrastructure (Redis down while
enqueuing) are not captured and are marked NOT LIVE in the guide. A few captures seed ledger rows
directly (plan limit, failed-job cap); each says so in its `note`. Authorization headers are replaced
by placeholders and throwaway passwords are never written.
"""

import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "fe-integration-captures" / "site-builder-generation"
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8592")
PASSWORD = "Throwaway-Passw0rd!-local"  # local DB only; never written to a capture
PHASE = os.environ.get("CAPTURE_PHASE", "main")
BENCH = ROOT / "tests" / "site_builder" / "benchmark"
FIXT = ROOT / "tests" / "site_builder" / "fixtures" / "briefs"
S = "/api/v1/sites"

OUT.mkdir(parents=True, exist_ok=True)
if PHASE == "main":
    for old in OUT.glob("*.json"):
        old.unlink()
http = httpx.Client(timeout=60)
_n = {"i": len(list(OUT.glob("*.json")))}


def _write(name, payload):
    _n["i"] += 1
    (OUT / f"{_n['i']:02d}-{name}.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    )
    print(f"{_n['i']:02d} {name}", flush=True)


def record(name, method, path, *, token=None, body=None, headers=None, note="", write=True):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    h.update(headers or {})
    r = http.request(method, API + path, headers=h, json=body)
    try:
        resp_body = r.json() if r.content else None
    except ValueError:
        resp_body = r.text
    if write:
        request = {
            "method": method,
            "path": path,
            "headers": {
                **({"Authorization": "Bearer <jwt-placeholder>"} if token else {}),
                **(headers or {}),
            },
        }
        if body is not None:
            request["body"] = body
        _write(
            name,
            {
                "scenario": name,
                "note": note,
                "request": request,
                "response": {"status": r.status_code, "body": resp_body},
            },
        )
    return r


def make_tenant(tag, tier, role="tenant_admin"):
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
            TenantCreate(name=f"sg_{tag}_{uuid.uuid4().hex[:6]}", display_name=f"Acme {tag} Co")
        )
        email = f"owner-{tag}-{uuid.uuid4().hex[:6]}@example.com"
        AuthService(s).create_user(
            UserCreate(
                email=email,
                full_name=f"{tag} Owner",
                role=UserRole(role),
                password=PASSWORD,
                tenant_id=tenant.id,
            )
        )
        tenant_id = tenant.id
        s.commit()
        if tier != "trial":
            row = s.execute(select(Tenant).where(Tenant.id == tenant_id)).scalar_one()
            SubscriptionService(s)._update_capabilities_for_tier(row.id, tier)
            row.subscription_tier = tier
            row.subscription_status = "active"
            s.commit()
    finally:
        s.close()
    return str(tenant_id), email


def make_viewer(tenant_id):
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService

    s = SessionLocal()
    try:
        email = f"viewer-{uuid.uuid4().hex[:6]}@example.com"
        AuthService(s).create_user(
            UserCreate(
                email=email,
                full_name="Viewer",
                role=UserRole.VIEWER,
                password=PASSWORD,
                tenant_id=uuid.UUID(tenant_id),
            )
        )
        s.commit()
        return email
    finally:
        s.close()


def login(email):
    r = http.post(API + "/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    r.raise_for_status()
    return r.json()["access_token"]


def seed_jobs(tenant_id, site_id, status, n, code=None, prefix="seed"):
    """Ledger rows written directly: only for captures that would otherwise cost real generations."""
    from app.db.models.site import SiteGenerationJob, SiteJobKind, SiteJobStatus
    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        for i in range(n):
            s.add(
                SiteGenerationJob(
                    tenant_id=uuid.UUID(tenant_id),
                    site_id=uuid.UUID(site_id),
                    kind=SiteJobKind.GENERATE,
                    status=SiteJobStatus(status),
                    error_code=code,
                    idempotency_key=f"{prefix}-{uuid.uuid4().hex[:12]}",
                )
            )
        s.commit()
    finally:
        s.close()


def brief(path):
    return json.loads(Path(path).read_text())


def poll(name_prefix, token, site_id, job_id, *, limit=120, keep=3):
    """Poll as the FE should (every 2 s); save the first snapshots and the final one."""
    seen, saved = None, 0
    for _ in range(limit):
        r = record("poll", "GET", f"{S}/{site_id}/jobs/{job_id}", token=token, write=False)
        status = r.json()["data"]["status"]
        if status != seen or status in ("succeeded", "failed"):
            if saved < keep + 1 or status in ("succeeded", "failed"):
                record(
                    f"{name_prefix}-{status}",
                    "GET",
                    f"{S}/{site_id}/jobs/{job_id}",
                    token=token,
                    note="Polled every 2 s; one capture per status change.",
                )
                saved += 1
            seen = status
        if status in ("succeeded", "failed"):
            return r.json()["data"]
        time.sleep(2)
    raise SystemExit("job did not finish")


def main_failure():
    """Run with the worker pointed at a model that does not exist: a real provider failure."""
    tenant, email = make_tenant("fail", "professional")
    tok = login(email)
    r = record("failure-site", "POST", S, token=tok, body={"name": "Glow Beauty Lounge"})
    site = r.json()["data"]["id"]
    r = record(
        "failure-generate",
        "POST",
        f"{S}/{site}/generate",
        token=tok,
        headers={"Idempotency-Key": "capture-fail-0001"},
        body={"brief": brief(FIXT / "glow-salon.json")},
        note="The worker was started with a model name the provider does not know.",
    )
    job = r.json()["data"]["id"]
    poll("failure-job", tok, site, job)
    record(
        "failure-usage",
        "GET",
        S + "/usage",
        token=tok,
        note="The failed job is free: `generations.used` is still 0.",
    )


def main():
    if PHASE == "failure":
        return main_failure()
    from scripts.seed_data import create_subscription_plans

    from app.db.session import SessionLocal

    s = SessionLocal()
    create_subscription_plans(s)
    s.close()

    pro_tenant, pro_email = make_tenant("pro", "professional")
    pro = login(pro_email)
    viewer = login(make_viewer(pro_tenant))
    other_tenant, other_email = make_tenant("other", "professional")
    other = login(other_email)
    free_tenant, free_email = make_tenant("free", "free")
    free = login(free_email)

    site = record("create-site", "POST", S, token=pro, body={"name": "Glow Beauty Lounge"}).json()[
        "data"
    ]["id"]
    glow = brief(FIXT / "glow-salon.json")
    gen = f"{S}/{site}/generate"
    key = {"Idempotency-Key": "capture-gen-0001"}

    # --- request validation ---------------------------------------------------------------------
    record(
        "generate-no-key",
        "POST",
        gen,
        token=pro,
        body={"brief": glow},
        note="`Idempotency-Key` is required.",
    )
    record(
        "generate-invalid-brief",
        "POST",
        gen,
        token=pro,
        headers={"Idempotency-Key": "capture-bad-0001"},
        body={"brief": {"business": {"name": ""}}},
    )
    unsafe = json.loads(json.dumps(glow))
    unsafe["contact"]["instagram"] = "javascript:alert(1)"
    record(
        "generate-unsafe-link",
        "POST",
        gen,
        token=pro,
        headers={"Idempotency-Key": "capture-bad-0002"},
        body={"brief": unsafe},
    )
    record(
        "generate-unknown-blueprint",
        "POST",
        gen,
        token=pro,
        headers={"Idempotency-Key": "capture-bad-0003"},
        body={"brief": glow, "blueprint": "pizza"},
    )
    record(
        "generate-as-viewer",
        "POST",
        gen,
        token=viewer,
        headers=key,
        body={"brief": glow},
        note="Generating needs a tenant admin.",
    )
    record(
        "generate-other-tenant",
        "POST",
        gen,
        token=other,
        headers=key,
        body={"brief": glow},
        note="Someone else's site answers exactly like a missing one.",
    )
    record("usage-before", "GET", S + "/usage", token=pro)

    # --- the happy path -------------------------------------------------------------------------
    r = record(
        "generate-accepted",
        "POST",
        gen,
        token=pro,
        headers=key,
        body={"brief": glow},
        note="202: the job is queued; poll it.",
    )
    job = r.json()["data"]["id"]
    record(
        "generate-replay",
        "POST",
        gen,
        token=pro,
        headers=key,
        body={"brief": glow},
        note="Same key and brief: 200 with the same job, nothing queued again.",
    )
    changed = json.loads(json.dumps(glow))
    changed["business"]["name"] = "Another Name"
    record("generate-key-reused", "POST", gen, token=pro, headers=key, body={"brief": changed})
    record(
        "generate-while-running",
        "POST",
        gen,
        token=pro,
        headers={"Idempotency-Key": "capture-gen-0002"},
        body={"brief": glow},
        note="One generation per site at a time.",
    )
    record("job-as-other-tenant", "GET", f"{S}/{site}/jobs/{job}", token=other)
    record(
        "job-as-viewer",
        "GET",
        f"{S}/{site}/jobs/{job}",
        token=viewer,
        note="Any staff role can poll.",
    )
    done = poll("job", pro, site, job)
    record(
        "jobs-list",
        "GET",
        f"{S}/{site}/jobs",
        token=pro,
        note="How the editor resumes polling after a reload.",
    )
    record("site-after", "GET", f"{S}/{site}", token=pro)
    record(
        "version-generated",
        "GET",
        f"{S}/{site}/versions/{done['result_version_id']}",
        token=pro,
        note="The generated spec (the full document is long; the guide trims it).",
    )
    record("versions-list", "GET", f"{S}/{site}/versions", token=pro)
    record("usage-after", "GET", S + "/usage", token=pro, note="One generation used.")

    # --- a hostile brief: injected text is dropped and reported -----------------------------------
    hostile_site = record(
        "create-site-2", "POST", S, token=pro, body={"name": "ByteBay Gadgets"}
    ).json()["data"]["id"]
    r = record(
        "generate-hostile",
        "POST",
        f"{S}/{hostile_site}/generate",
        token=pro,
        headers={"Idempotency-Key": "capture-gen-0003"},
        body={"brief": brief(BENCH / "retail-04-gadgets-hostile.json")},
        note="The brief hides instructions for the model. They are removed; `notices` lists the fields.",
    )
    poll("hostile-job", pro, hostile_site, r.json()["data"]["id"], keep=1)

    # --- plan limit and the failed-job cap (ledger rows seeded) --------------------------------------
    free_site = record(
        "create-site-free", "POST", S, token=free, body={"name": "Free Shop"}
    ).json()["data"]["id"]
    seed_jobs(free_tenant, free_site, "succeeded", 3, prefix="used")
    record(
        "generate-limit-reached",
        "POST",
        f"{S}/{free_site}/generate",
        token=free,
        headers={"Idempotency-Key": "capture-gen-0004"},
        body={"brief": glow},
        note="SEEDED: three succeeded jobs were written straight to the ledger (the Free allowance) instead of running three real generations.",
    )
    cap_site = record("create-site-3", "POST", S, token=pro, body={"name": "Cap Shop"}).json()[
        "data"
    ]["id"]
    seed_jobs(pro_tenant, cap_site, "failed", 10, code="claims_not_grounded", prefix="failed")
    record(
        "generate-failed-cap",
        "POST",
        f"{S}/{cap_site}/generate",
        token=pro,
        headers={"Idempotency-Key": "capture-gen-0005"},
        body={"brief": glow},
        note="SEEDED: ten failed jobs (the monthly cap) were written straight to the ledger.",
    )

    # --- publish rate limit -----------------------------------------------------------------------
    for i in range(20):
        r = record(
            "publish",
            "POST",
            f"{S}/{site}/publish",
            token=pro,
            write=(i == 0),
            note="First publish of the generated draft.",
        )
    record(
        "publish-rate-limited",
        "POST",
        f"{S}/{site}/publish",
        token=pro,
        note="The 21st publish inside a minute.",
    )


if __name__ == "__main__":
    main()
