"""The real publish-time QA client (`qa.HttpQaGate`): what it sends, and that every way the worker
can fail, lie or vanish ends in `unavailable` or `blocked`, never in a pass. No database, no network:
the worker is an `httpx.MockTransport`."""

import json
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from loguru import logger
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.site_builder import qa
from app.site_builder.errors import SiteError
from app.site_builder.qa import HttpQaGate, QaVerdict, _Breaker

TOKEN = "s3cr3t-" + "q" * 40
BASE = "https://qa.internal.example.test"
SITE, VERSION = uuid4(), uuid4()


@pytest.fixture(autouse=True)
def preview_key(monkeypatch):
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", pem)
    monkeypatch.setattr(settings, "SITE_PREVIEW_KEY_ID", "k-test")
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "luran.site")
    qa.set_gate(None)
    yield key
    qa.set_gate(None)


def report(blocked=False, findings=None, **extra):
    findings = findings or []
    body = {
        "id": "qa-1",
        "blocked": blocked,
        "summary": {
            "errors": sum(f["severity"] == "error" for f in findings),
            "warnings": sum(f["severity"] == "warning" for f in findings),
            "info": 0,
        },
        "findings": findings,
        "notVerified": ["External links were not probed."],
    }
    body.update(extra)
    return body


def finding(severity="error", code="QA_LINK_BROKEN", **kw):
    return {"code": code, "severity": severity, "message": f"{code} message", "page": "", **kw}


class Worker:
    """A scripted worker: each call pops the next response (or raises it)."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        if isinstance(item, httpx.Response):
            return item
        status, body = item
        return (
            httpx.Response(status, json=body)
            if not isinstance(body, bytes)
            else httpx.Response(status, content=body)
        )


def gate(worker, **kw):
    sleeps = kw.pop("sleeps", [])
    return HttpQaGate(
        base_url=kw.pop("base_url", BASE),
        token=TOKEN,
        transport=httpx.MockTransport(worker),
        sleep=sleeps.append,
        **kw,
    )


def check(g):
    return g.check(site_id=SITE, slug="glow-salon", version_id=VERSION)


# --- the request ---------------------------------------------------------------------------------


def test_a_clean_report_passes_and_the_request_is_exactly_what_the_worker_documents(preview_key):
    w = Worker((200, report(findings=[finding("warning", "QA_TAP_TARGET_SMALL")])))
    verdict = check(gate(w))
    assert verdict.status == "passed" and verdict.errors == 0 and verdict.warnings == 1
    assert verdict.not_verified == ["External links were not probed."]
    (req,) = w.requests
    assert req.method == "POST" and str(req.url) == f"{BASE}/qa"
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    body = json.loads(req.content)
    assert set(body) == {"renderUrl", "viewports", "maxPages"}
    assert body["viewports"] == [360, 768, 1280] and body["maxPages"] == 6
    url = urlsplit(body["renderUrl"])
    # https on the site's own host, root path, preview flag, a signed token for exactly this draft
    assert url.scheme == "https" and url.hostname == "glow-salon.luran.site" and url.path == "/"
    q = parse_qs(url.query)
    assert q["preview"] == ["1"]
    claims = jwt.decode(
        q["pt"][0],
        preview_key.public_key(),
        algorithms=["EdDSA"],
        audience="luran-renderer-preview",
    )
    assert claims["sub"] == str(SITE) and claims["ver"] == str(VERSION)


def test_the_secret_is_only_in_the_header():
    w = Worker((200, report()))
    check(gate(w))
    (req,) = w.requests
    assert TOKEN not in str(req.url) and TOKEN.encode() not in req.content


def test_the_gate_never_prints_its_secret():
    assert TOKEN not in repr(gate(Worker((200, report()))))


# --- verdicts ------------------------------------------------------------------------------------


def test_blocked_lists_errors_first_and_scrubs_preview_tokens():
    leaky = finding("error", message="x") | {
        "message": "fetch https://a.luran.site/?preview=1&pt=eyJhbGciOi.payload.sig failed"
    }
    w = Worker((200, report(True, [finding("warning", "QA_W"), leaky, finding("info", "QA_I")])))
    v = check(gate(w))
    assert v.status == "blocked" and v.errors == 1 and v.warnings == 1
    assert [f["severity"] for f in v.findings] == ["error", "warning", "info"]
    assert "eyJ" not in v.findings[0]["message"] and "payload" not in v.findings[0]["message"]


def test_blocked_false_with_an_error_finding_is_still_blocked():
    v = check(gate(Worker((200, report(False, [finding("error")])))))
    assert v.status == "blocked"


def test_blocked_false_with_error_count_in_the_summary_is_still_blocked():
    body = report(False)
    body["summary"]["errors"] = 2
    assert check(gate(Worker((200, body)))).status == "blocked"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"blocked": "false"},
        {"blocked": 0},
        {"blocked": None},
        {"blocked": False, "findings": "none"},
        {"blocked": False, "findings": ["x"]},
        {"blocked": False, "summary": {"errors": "0"}},
        {"blocked": False, "summary": {"errors": -1}},
        {"blocked": False, "notVerified": "none"},
        [],
        "ok",
    ],
)
def test_a_report_that_is_not_a_report_is_unavailable_not_passed(body):
    assert check(gate(Worker((200, body)))).status == "unavailable"


def test_non_json_200_is_unavailable():
    assert check(gate(Worker((200, b"<html>proxy error</html>")))).status == "unavailable"


def test_a_huge_body_is_unavailable():
    assert (
        check(gate(Worker((200, b"[" + b"0," * (3 * 1024 * 1024) + b"0]")))).status == "unavailable"
    )


# --- failures: fail closed, retry only where safe --------------------------------------------------


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_client_errors_are_unavailable_and_not_retried(status):
    w = Worker((status, {"error": "x"}))
    assert check(gate(w)).status == "unavailable" and len(w.requests) == 1


def test_a_redirect_is_not_followed():
    w = Worker(httpx.Response(302, headers={"location": "http://169.254.169.254/"}))
    assert check(gate(w)).status == "unavailable" and len(w.requests) == 1


def test_queue_full_is_retried_with_backoff_then_succeeds():
    sleeps = []
    w = Worker((429, {"error": "queue full"}), (429, {"error": "queue full"}), (200, report()))
    assert check(gate(w, sleeps=sleeps)).status == "passed"
    assert len(w.requests) == 3 and sleeps == [2.0, 4.0]


def test_queue_full_forever_is_unavailable_after_max_attempts():
    w = Worker((429, {"error": "queue full"}))
    assert check(gate(w, max_attempts=3)).status == "unavailable" and len(w.requests) == 3


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_a_worker_5xx_is_retried_once(status):
    w = Worker((status, {"error": "x"}), (200, report()))
    assert check(gate(w)).status == "passed" and len(w.requests) == 2
    w = Worker((status, {"error": "x"}))
    assert check(gate(w)).status == "unavailable" and len(w.requests) == 2


def _pt(req: httpx.Request) -> str:
    return parse_qs(urlsplit(json.loads(req.content)["renderUrl"]).query)["pt"][0]


def _single_use_worker(final=None):
    """A worker in front of a renderer with PREVIEW_SINGLE_USE=1: it answers 502 `preview_unavailable`
    for a preview token it has already redeemed, and (here) for the first call whatever the token.
    """
    seen: set[str] = set()
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        pt = _pt(request)
        if pt in seen or len(calls) == 1:
            seen.add(pt)
            return httpx.Response(502, json={"error": "preview_unavailable", "reason": "x"})
        seen.add(pt)
        return httpx.Response(200, json=final or report())

    return handler, calls


def test_a_retry_after_a_5xx_carries_a_fresh_preview_token(preview_key):
    handler, calls = _single_use_worker()
    assert check(gate(handler)).status == "passed"  # the same URL again would have been refused
    assert len(calls) == 2
    first, second = (_pt(c) for c in calls)
    assert first != second
    for token in (first, second):
        claims = jwt.decode(
            token, preview_key.public_key(), algorithms=["EdDSA"], audience="luran-renderer-preview"
        )
        assert claims["sub"] == str(SITE) and claims["ver"] == str(VERSION)
    assert (
        jwt.decode(first, options={"verify_signature": False})["jti"]
        != jwt.decode(second, options={"verify_signature": False})["jti"]
    )


@pytest.mark.parametrize(
    "first", [(429, {"error": "queue full"}), httpx.ConnectError("refused"), (503, {"error": "x"})]
)
def test_every_retry_mints_a_new_link(first):
    w = Worker(first, (200, report()))
    assert check(gate(w)).status == "passed" and len(w.requests) == 2
    assert _pt(w.requests[0]) != _pt(w.requests[1])


def test_a_502_that_persists_is_still_unavailable_after_one_retry():
    w = Worker((502, {"error": "preview_unavailable"}))
    assert check(gate(w)).status == "unavailable" and len(w.requests) == 2
    assert _pt(w.requests[0]) != _pt(w.requests[1])


def test_a_retry_that_cannot_sign_a_new_link_fails_closed(monkeypatch):
    real = qa.preview.mint_url
    calls = {"n": 0}

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("key unavailable")
        return real(*a, **kw)

    monkeypatch.setattr(qa.preview, "mint_url", flaky)
    w = Worker((502, {"error": "preview_unavailable"}), (200, report()))
    assert check(gate(w)).status == "unavailable" and len(w.requests) == 1


def test_a_refused_connection_is_retried_once():
    w = Worker(httpx.ConnectError("refused"), (200, report()))
    assert check(gate(w)).status == "passed" and len(w.requests) == 2
    w = Worker(httpx.ConnectError("refused"))
    assert check(gate(w)).status == "unavailable" and len(w.requests) == 2


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ReadTimeout("slow"),
        httpx.ConnectTimeout("slow"),
        httpx.ReadError("reset"),
        httpx.RemoteProtocolError("bad"),
    ],
)
def test_a_timeout_or_broken_stream_is_unavailable_and_not_retried(exc):
    w = Worker(exc)
    assert check(gate(w)).status == "unavailable" and len(w.requests) == 1


def test_no_preview_key_means_unavailable_and_the_worker_is_not_called(monkeypatch):
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", "")
    w = Worker((200, report()))
    assert check(gate(w)).status == "unavailable" and w.requests == []


def test_no_sites_domain_means_unavailable_and_the_worker_is_not_called(monkeypatch):
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "")
    w = Worker((200, report()))
    assert check(gate(w)).status == "unavailable" and w.requests == []


# --- where the secret may be sent ----------------------------------------------------------------


@pytest.mark.parametrize(
    "base",
    [
        "http://qa.example.test",  # no TLS
        "ftp://qa.example.test",
        "https://user:pw@qa.example.test",
        "https://qa.example.test?x=1",
        "https://qa.example.test#frag",
        "https://",
        "qa.example.test",
        "",
    ],
)
def test_the_secret_is_only_sent_to_a_plain_https_url(base):
    w = Worker((200, report()))
    assert check(gate(w, base_url=base)).status == "unavailable" and w.requests == []


def test_plain_http_is_allowed_only_when_the_caller_says_the_environment_is_local():
    w = Worker((200, report()))
    assert check(gate(w, base_url="http://localhost:3120", allow_http=True)).status == "passed"
    assert str(w.requests[0].url) == "http://localhost:3120/qa"


def test_a_trailing_slash_on_the_base_url_is_fine():
    w = Worker((200, report()))
    check(gate(w, base_url=BASE + "/"))
    assert str(w.requests[0].url) == f"{BASE}/qa"


# --- logs ----------------------------------------------------------------------------------------


def test_logs_carry_neither_the_secret_nor_the_render_url():
    lines = []
    sink = logger.add(lambda m: lines.append(str(m)), level="DEBUG")
    try:
        check(gate(Worker((401, {"error": "unauthorized"}))))
        check(gate(Worker((200, report()))))
        check(gate(Worker(httpx.ReadTimeout("slow"))))
    finally:
        logger.remove(sink)
    text = "\n".join(lines)
    assert "site QA" in text
    assert (
        TOKEN not in text and "pt=" not in text and "eyJ" not in text and "glow-salon" not in text
    )


# --- circuit breaker -----------------------------------------------------------------------------


def test_the_breaker_opens_after_three_failures_and_probes_after_the_cooldown():
    now = [0.0]
    breaker = _Breaker(threshold=3, cooldown=30.0, clock=lambda: now[0])
    w = Worker(httpx.ReadTimeout("slow"))
    g = gate(w, breaker=breaker, clock=lambda: now[0])
    for _ in range(3):
        assert check(g).status == "unavailable"
    assert len(w.requests) == 3
    assert check(g).status == "unavailable" and len(w.requests) == 3  # open: not called
    now[0] = 31.0
    w.script = [(200, report())]
    assert check(g).status == "passed" and len(w.requests) == 4  # the probe
    assert check(g).status == "passed" and len(w.requests) == 5  # closed again


def test_queue_full_does_not_trip_the_breaker():
    breaker = _Breaker(threshold=2, cooldown=30.0)
    w = Worker((429, {"error": "queue full"}))
    g = gate(w, breaker=breaker, max_attempts=1)
    for _ in range(5):
        assert check(g).status == "unavailable"
    assert len(w.requests) == 5


# --- wiring: settings -> gate -> publish error ---------------------------------------------------


def test_enforce_without_a_url_or_token_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    monkeypatch.setattr(settings, "SITE_QA_URL", "")
    monkeypatch.setattr(settings, "SITE_QA_TOKEN", "")
    with pytest.raises(SiteError) as e:
        qa.require_pass(site_id=SITE, slug="glow-salon", version_id=VERSION)
    assert e.value.status_code == 503 and e.value.code == "qa_unavailable"


def test_enforce_with_a_url_and_token_builds_the_http_client_once(monkeypatch):
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    monkeypatch.setattr(settings, "SITE_QA_URL", BASE)
    monkeypatch.setattr(settings, "SITE_QA_TOKEN", TOKEN)
    first = qa._resolve_gate()
    assert isinstance(first, HttpQaGate) and qa._resolve_gate() is first
    monkeypatch.setattr(settings, "SITE_QA_TOKEN", TOKEN + "x")
    assert qa._resolve_gate() is not first  # rotated secret -> a new client, no restart needed


def test_an_explicit_gate_wins_over_the_configured_client(monkeypatch):
    class Fake:
        def check(self, **kw):
            return QaVerdict("passed")

    monkeypatch.setattr(settings, "SITE_QA_URL", BASE)
    monkeypatch.setattr(settings, "SITE_QA_TOKEN", TOKEN)
    fake = Fake()
    qa.set_gate(fake)
    assert qa._resolve_gate() is fake


def test_a_blocked_report_becomes_the_422_the_owner_sees(monkeypatch):
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    qa.set_gate(gate(Worker((200, report(True, [finding("error", "QA_OVERFLOW")])))))
    with pytest.raises(SiteError) as e:
        qa.require_pass(site_id=SITE, slug="glow-salon", version_id=VERSION)
    assert e.value.status_code == 422 and e.value.code == "qa_blocked"
    assert e.value.extra["summary"] == {"errors": 1, "warnings": 0}
    assert e.value.extra["findings"][0]["code"] == "QA_OVERFLOW"


# --- production startup check --------------------------------------------------------------------


def _production(environment="production", **over):
    base = settings.model_dump()
    base.update(ENVIRONMENT=environment, SITE_RENDERER_KEYS="k" * 40, CARD_FINGERPRINT_KEY="f" * 40)
    base.update(dict(SITE_BUILDER_ENABLED=True, SITE_QA_GATE="enforce") | over)
    return Settings(**base)


@pytest.mark.parametrize(
    "over",
    [
        {},
        {"SITE_QA_URL": "http://qa.example.test", "SITE_QA_TOKEN": "q" * 40},
        {"SITE_QA_URL": BASE, "SITE_QA_TOKEN": "short"},
        {"SITE_QA_URL": "", "SITE_QA_TOKEN": "q" * 40},
    ],
)
def test_production_site_builder_needs_an_https_qa_url_and_a_real_token(over):
    with pytest.raises(ValidationError, match="SITE_QA_URL"):
        _production(**over)


def test_production_site_builder_starts_with_url_and_token():
    assert _production(SITE_QA_URL=BASE, SITE_QA_TOKEN="q" * 40)


# --- the whole call is bounded -------------------------------------------------------------------


def test_retries_stop_when_the_time_budget_is_spent():
    now = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    def worker(request):
        now[0] += 60.0  # every answer takes 60 s: the worker's own job timeout
        return httpx.Response(504, json={"error": "qa job timed out"})

    g = HttpQaGate(
        base_url=BASE,
        token=TOKEN,
        transport=httpx.MockTransport(worker),
        sleep=sleep,
        clock=lambda: now[0],
        budget=100.0,
    )
    assert check(g).status == "unavailable"
    # 60 s + 2 s back-off leaves 38 s: a second try is allowed, but then no more
    assert now[0] <= 130.0 and sleeps == [2.0]


def test_each_attempt_gets_only_the_time_left():
    now = [0.0]
    seen = []

    def worker(request):
        seen.append(request.extensions["timeout"]["read"])
        now[0] += 60.0
        return httpx.Response(504, json={})

    g = HttpQaGate(
        base_url=BASE,
        token=TOKEN,
        timeout=75.0,
        transport=httpx.MockTransport(worker),
        sleep=lambda s: now.__setitem__(0, now[0] + s),
        clock=lambda: now[0],
        budget=100.0,
    )
    check(g)
    assert seen == [75.0, pytest.approx(38.0)]


@pytest.mark.parametrize("environment", ["prod", "Production", "live", "anything-else"])
def test_every_deployed_environment_gets_the_same_start_up_checks(environment):
    with pytest.raises(ValidationError, match="SITE_QA_GATE"):
        _production(environment, SITE_BUILDER_ENABLED=True, SITE_QA_GATE="off")
    with pytest.raises(ValidationError, match="SITE_QA_URL"):
        _production(environment)
    assert _production(environment, SITE_QA_URL=BASE, SITE_QA_TOKEN="q" * 40)


@pytest.mark.parametrize("environment", ["staging", "Staging", "stage"])
def test_staging_may_run_the_builder_with_the_gate_off_but_not_half_configured(environment):
    assert _production(environment, SITE_BUILDER_ENABLED=True, SITE_QA_GATE="off")
    # once the gate is on, staging gets the same URL and token checks as production
    with pytest.raises(ValidationError, match="SITE_QA_URL"):
        _production(environment, SITE_BUILDER_ENABLED=True, SITE_QA_GATE="enforce")
    assert _production(
        environment,
        SITE_BUILDER_ENABLED=True,
        SITE_QA_GATE="enforce",
        SITE_QA_URL=BASE,
        SITE_QA_TOKEN="q" * 40,
    )


@pytest.mark.parametrize("environment", ["test", "development", "dev", "local", "ci", "CI"])
def test_dev_and_test_may_run_the_builder_without_the_qa_service(environment):
    base = settings.model_dump()
    base.update(ENVIRONMENT=environment, SITE_BUILDER_ENABLED=True, SITE_QA_GATE="off")
    assert Settings(**base)


# --- a crashing gate is logged, and the log never carries the secret ------------------------------


def test_a_crashing_gate_is_logged_with_its_traceback_and_no_secret(monkeypatch):
    class Boom:
        def __init__(self):
            self.token = TOKEN  # a gate that holds the secret and then fails

        def check(self, **kw):
            raise RuntimeError("worker exploded")

    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    qa.set_gate(Boom())
    lines, records = [], []
    sink = logger.add(lambda m: (lines.append(str(m)), records.append(m.record)), diagnose=False)
    try:
        with pytest.raises(SiteError) as e:
            qa.require_pass(site_id=SITE, slug="glow-salon", version_id=VERSION)
    finally:
        logger.remove(sink)
    assert e.value.status_code == 503 and e.value.code == "qa_unavailable"
    text = "\n".join(lines)
    assert "the gate raised" in text and "RuntimeError: worker exploded" in text
    assert TOKEN not in text
    assert records[0]["extra"] == {"site_id": str(SITE), "version_id": str(VERSION)}
    assert all(TOKEN not in str(r["message"]) and TOKEN not in str(r["extra"]) for r in records)
