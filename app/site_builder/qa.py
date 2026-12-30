"""The publish-time QA gate: a site must pass the QA worker before it goes live.

The QA worker (luran-sites `docs/qa/service.md`) renders a site and answers `blocked: true` when any
error-level finding exists. This module is the seam the publish path calls, behind an interface so
the real HTTP client can be wired later without touching the publish code, and tests use a fake.

Policy (`settings.SITE_QA_GATE`):

* `off` (default; exactly this word): the gate is not consulted. Allowed in production (owner decision
  2026-12-30: no budget for a QA server). The bundle safety scan and the renderer's CSP do not depend on it.
* `enforce` (and any other value): a publish needs a `passed` verdict. `blocked` answers 422 `qa_blocked` with the
  findings. `unavailable` (worker down, timed out, queue full, or no client wired) answers 503
  `qa_unavailable`: it is its own state and is never treated as "passed", exactly as the QA contract
  requires ("`QaUnavailable` is a separate state from failed and from passed").

What the owner is told is `qa_findings` (docs/sop/site-bundle-qa-gate.md): one sentence per finding
code, never the worker's own text; severity is the worker's, so an unknown code still blocks or warns as
the worker said. A pass is returned to the publish endpoint, which hands its warnings to the owner.

The real client is `HttpQaGate` below. It asks the QA worker (luran-sites `src/qa/server.ts`, run per
`docs/runbook/qa-service.md`) to render the exact DRAFT through a short-lived signed preview URL on
the site's own host, so the worker needs no database access and the sites domain is the only host it
is ever pointed at. With no URL or token configured, `enforce` mode answers `qa_unavailable` (fail
closed), as does every transport, auth, timeout or parse failure: only a well-formed 200 report whose
`blocked` is false is a pass.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from loguru import logger

from app.core.config import _UNDEPLOYED_ENVIRONMENTS, settings
from app.site_builder import preview, qa_findings
from app.site_builder.errors import SiteError

Status = Literal["passed", "blocked", "unavailable"]


@dataclass(frozen=True)
class QaVerdict:
    status: Status
    errors: int = 0
    warnings: int = 0
    findings: list[dict[str, Any]] = field(default_factory=list)
    not_verified: list[str] = field(default_factory=list)  # what the check could not prove: show it


class QaGate(Protocol):
    def check(self, *, site_id: UUID, slug: str, version_id: UUID) -> QaVerdict: ...


class UnwiredGate:
    """The gate in `enforce` mode with no client registered: fail closed."""

    def check(self, *, site_id: UUID, slug: str, version_id: UUID) -> QaVerdict:
        return QaVerdict("unavailable")


_gate: QaGate | None = None


_configured: tuple[tuple[Any, ...], QaGate] | None = None


def set_gate(gate: QaGate | None) -> None:
    """Register a gate explicitly (a fake in tests). None = back to the default: the HTTP client
    built from `SITE_QA_URL` / `SITE_QA_TOKEN`, or the unwired (fail-closed) gate without them."""
    global _gate, _configured
    _gate = gate
    _configured = None


def _resolve_gate() -> QaGate:
    """The registered gate, else the HTTP client from settings (built once and reused, so its circuit
    breaker keeps state between publishes; rebuilt if the settings change), else `UnwiredGate`."""
    global _configured
    if _gate is not None:
        return _gate
    url = (settings.SITE_QA_URL or "").strip()
    token = settings.SITE_QA_TOKEN or ""
    if not url or not token:
        return UnwiredGate()
    key = (url, token, settings.SITE_QA_TIMEOUT_SECONDS, settings.SITE_QA_MAX_ATTEMPTS)
    if _configured is None or _configured[0] != key:
        _configured = (
            key,
            HttpQaGate(
                base_url=url,
                token=token,
                timeout=float(settings.SITE_QA_TIMEOUT_SECONDS),
                max_attempts=settings.SITE_QA_MAX_ATTEMPTS,
                allow_http=settings.ENVIRONMENT.strip().lower() in _UNDEPLOYED_ENVIRONMENTS,
            ),
        )
    return _configured[1]


# --- the real client -----------------------------------------------------------------------------

VIEWPORTS = [360, 768, 1280]
MAX_PAGES = 6
MAX_BODY_BYTES = 2 * 1024 * 1024  # a real report is about 12 to 60 kB; more than this is not one
MAX_FINDINGS_KEPT = 50
RETRY_AFTER_SECONDS = (
    30  # what a refused publish tells the owner (the breaker's own cooldown is 30 s)
)
TOTAL_BUDGET_SECONDS = 100.0  # the whole call, retries included (the API's request limit is 120 s)
MIN_ATTEMPT_SECONDS = 10.0  # a retry with less than this left is pointless: give up instead
_TOKEN_IN_TEXT = re.compile(
    r"(pt=)[A-Za-z0-9._~%-]+|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"
)
_RETRY_AFTER_QUEUE_FULL = (2.0, 4.0, 8.0)
_RETRYABLE_STATUS = frozenset({500, 502, 503, 504})


def _scrub(text: Any, limit: int = 300) -> str:
    """Finding text goes to the site owner: never carry a preview token or a long blob into it."""
    return _TOKEN_IN_TEXT.sub(lambda m: (m.group(1) or "") + "[redacted]", str(text))[:limit]


class _Breaker:
    """After `threshold` failures in a row the worker is not called for `cooldown` seconds: a dead VM
    then costs a publish nothing instead of a full timeout each time. One probe goes through after.
    """

    def __init__(
        self,
        threshold: int = 3,
        cooldown: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._threshold, self._cooldown, self._clock = threshold, cooldown, clock
        self._failures = 0
        self._opened_at: float | None = None
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return True
            if self._clock() - self._opened_at >= self._cooldown:
                self._opened_at = self._clock()  # half-open: let one call probe, re-arm the window
                return True
            return False

    def success(self) -> None:
        with self._lock:
            self._failures, self._opened_at = 0, None

    def failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self._threshold:
                self._opened_at = self._clock()


class HttpQaGate:
    """`QaGate` over the QA worker's `POST /qa` (luran-sites docs/qa/service.md).

    Fail closed: anything but a well-formed 200 report is `unavailable`, never `passed`. The check
    is a read-only render, so retrying is safe, but a publish request is waiting on it: a "queue
    full" (429) is retried with backoff, a worker 5xx and a refused connection (nothing was sent)
    once, and a read timeout never (the job may still be running; a second one would double the
    load). The shared secret goes only in the `Authorization` header and is never logged; neither is
    the render URL, which carries a signed preview token.
    """

    def __init__(
        self,
        *,
        base_url: str,
        token: str,
        timeout: float = 75.0,
        max_attempts: int = 3,
        allow_http: bool = False,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        breaker: _Breaker | None = None,
        budget: float = TOTAL_BUDGET_SECONDS,
    ):
        self._base = base_url.strip().rstrip("/")
        self._token = token
        self._timeout = max(MIN_ATTEMPT_SECONDS, float(timeout))
        self._budget = max(self._timeout, float(budget))
        self._max_attempts = max(1, min(int(max_attempts), len(_RETRY_AFTER_QUEUE_FULL) + 1))
        self._allow_http = allow_http
        self._transport = transport
        self._sleep = sleep
        self._clock = clock
        self._breaker = breaker or _Breaker(clock=clock)

    def __repr__(self) -> str:  # the token must not appear in a traceback or a log line
        return f"HttpQaGate(base_url={self._base!r})"

    def _endpoint(self) -> str | None:
        """`<base>/qa`, or None when the base URL is not one we may send a secret to."""
        parts = urlsplit(self._base)
        https = parts.scheme == "https"
        ok = (https or (parts.scheme == "http" and self._allow_http)) and bool(parts.hostname)
        if not ok or parts.username or parts.password or parts.query or parts.fragment:
            return None
        return f"{self._base}/qa"

    def check(self, *, site_id: UUID, slug: str, version_id: UUID) -> QaVerdict:
        tag = {"site_id": str(site_id), "version_id": str(version_id)}
        endpoint = self._endpoint()
        if endpoint is None:
            logger.error("site QA: SITE_QA_URL is not an https URL; failing closed", **tag)
            return QaVerdict("unavailable")
        if not self._breaker.allow():
            logger.warning("site QA: circuit open, not calling the worker", **tag)
            return QaVerdict("unavailable")
        try:
            render_url = preview.mint_url(site_id, slug, version_id, "/")["url"]
        except (
            Exception
        ) as exc:  # noqa: BLE001 - no preview key / sites domain: cannot render the draft
            logger.error(
                "site QA: could not build the draft's preview URL ({})", type(exc).__name__, **tag
            )
            return QaVerdict("unavailable")
        # A retry needs a NEW preview link: the worker redeems the token once per call, and with the
        # renderer's PREVIEW_SINGLE_USE=1 a second redemption of the same token is always refused
        # (502 `preview_unavailable`), so re-sending the same URL can only fail again.
        verdict = self._call(
            endpoint,
            render_url,
            tag,
            remint=lambda: preview.mint_url(site_id, slug, version_id, "/")["url"],
        )
        return verdict

    def _call(
        self,
        endpoint: str,
        render_url: str,
        tag: dict[str, str],
        remint: Callable[[], str] | None = None,
    ) -> QaVerdict:
        """`render_url` is used for the first attempt; every retry asks `remint` for a fresh one."""
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "User-Agent": "luran-api-site-qa/1",
        }
        # The publish request waits on this (gunicorn and nginx cut a request at 120 s): the whole
        # call, retries included, is held to `budget`, and a retry gets only the time that is left.
        deadline = self._clock() + self._budget
        queue_retries = other_retries = 0
        outcome = "transport_error"
        for attempt in range(1, self._max_attempts + 1):
            delay = 0.0
            if attempt > 1 and remint is not None:
                try:
                    render_url = remint()
                except Exception as exc:  # noqa: BLE001 - cannot sign a new link: fail closed
                    logger.error(
                        "site QA: could not mint a fresh preview link for attempt {} ({})",
                        attempt,
                        type(exc).__name__,
                        **tag,
                    )
                    self._breaker.failure()
                    return QaVerdict("unavailable")
            body = {"renderUrl": render_url, "viewports": VIEWPORTS, "maxPages": MAX_PAGES}
            try:
                status, raw = self._post(
                    endpoint, body, headers, min(self._timeout, deadline - self._clock())
                )
            except httpx.ConnectError:
                outcome, retry = "connect_error", other_retries < 1
                other_retries += retry
                delay = 1.0
            except (httpx.TimeoutException, httpx.TransportError, _BodyTooLarge) as exc:
                outcome = type(exc).__name__  # a read timeout is not retried (see the class doc)
                self._breaker.failure()
                logger.warning("site QA: {} on attempt {}", outcome, attempt, **tag)
                return QaVerdict("unavailable")
            else:
                if status == 200:
                    verdict = _parse_report(raw)
                    if verdict is None:
                        outcome = "bad_report"
                        retry = False
                    else:
                        self._breaker.success()
                        logger.info("site QA: {} (attempt {})", verdict.status, attempt, **tag)
                        return verdict
                elif status == 429:
                    outcome = "queue_full"
                    retry = queue_retries < self._max_attempts - 1
                    queue_retries += retry
                    delay = _RETRY_AFTER_QUEUE_FULL[min(queue_retries, 3) - 1] if retry else 0.0
                elif status in _RETRYABLE_STATUS:
                    outcome = f"http_{status}"
                    retry = other_retries < 1
                    other_retries += retry
                    delay = 2.0
                else:
                    outcome, retry = (
                        f"http_{status}",
                        False,
                    )  # 400/401/404: our configuration, not luck
            if (
                not retry
                or attempt >= self._max_attempts
                or deadline - (self._clock() + delay) < MIN_ATTEMPT_SECONDS
            ):
                break
            self._sleep(delay)
        if outcome != "queue_full":
            self._breaker.failure()
        logger.warning("site QA: unavailable ({}) after {} attempt(s)", outcome, attempt, **tag)
        return QaVerdict("unavailable")

    def _post(
        self, endpoint: str, body: dict[str, Any], headers: dict[str, str], seconds: float
    ) -> tuple[int, bytes]:
        timeout = httpx.Timeout(seconds, connect=min(5.0, seconds))
        with httpx.Client(
            timeout=timeout, transport=self._transport, follow_redirects=False
        ) as client:
            with client.stream("POST", endpoint, json=body, headers=headers) as response:
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BODY_BYTES:
                        raise _BodyTooLarge
                    chunks.append(chunk)
                return response.status_code, b"".join(chunks)


class _BodyTooLarge(Exception):
    pass


def _parse_report(raw: bytes) -> QaVerdict | None:
    """The worker's `QaReport` as a verdict, or None when it is not a report we can trust.

    `blocked` must be a real boolean. A report that says `blocked: false` but carries an error-level
    finding or a non-zero error count is treated as blocked: a contradiction never becomes a pass.
    """
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("blocked"), bool):
        return None
    raw_findings = data.get("findings", [])
    if not isinstance(raw_findings, list):
        return None
    findings: list[dict[str, Any]] = []
    errors = warnings = 0
    for item in raw_findings:
        if not isinstance(item, dict):
            return None
        severity = item.get("severity")
        errors += severity == "error"
        warnings += severity == "warning"
        findings.append(
            {
                "code": _scrub(item.get("code", ""), 60),
                "severity": _scrub(severity or "", 20),
                "message": _scrub(item.get("message", "")),
                "page": _scrub(item.get("page", ""), 120),
                **({"section_id": _scrub(item["sectionId"], 80)} if item.get("sectionId") else {}),
                # Where, not what: the CSS selector of the element. `qa_findings.present` keeps it only
                # when it is made of tag/id/class and combinators (an attribute value could be text).
                **({"selector": _scrub(item["selector"], 200)} if item.get("selector") else {}),
            }
        )
    summary = data.get("summary")
    if isinstance(summary, dict):
        for name in ("errors", "warnings"):
            count = summary.get(name, 0)
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                return None
        errors, warnings = max(errors, summary.get("errors", 0)), max(
            warnings, summary.get("warnings", 0)
        )
    not_verified = data.get("notVerified", [])
    if not isinstance(not_verified, list):
        return None
    kept_nv = [_scrub(n, 300) for n in not_verified[:20] if isinstance(n, str)]
    crawled = _pages_crawled(data.get("viewports"))
    if crawled >= MAX_PAGES:
        # A bundle can have 12 pages and the worker is asked for at most MAX_PAGES (its job timeout is
        # 60 s; about 40 s for 6 pages). Say it rather than let a pass read as "the whole site".
        kept_nv.append(
            f"Only the first {MAX_PAGES} pages of the site were checked; later pages were not."
        )
    order = {"error": 0, "warning": 1}
    findings.sort(key=lambda f: order.get(f["severity"], 2))
    blocked = data["blocked"] or errors > 0
    return QaVerdict(
        "blocked" if blocked else "passed",
        errors=errors,
        warnings=warnings,
        findings=findings[:MAX_FINDINGS_KEPT],
        not_verified=kept_nv,
    )


def _pages_crawled(viewports: Any) -> int:
    """The most pages the worker reports for any viewport (0 when the report does not say)."""
    if not isinstance(viewports, list):
        return 0
    counts = [
        len(v["pages"])
        for v in viewports
        if isinstance(v, dict) and isinstance(v.get("pages"), list)
    ]
    return max(counts, default=0)


def mode() -> str:
    """`off` only when it is exactly "off"; anything else (a typo such as "enforced" or "on") is
    `enforce`, so a misspelt setting can never silently switch the gate off."""
    return "off" if (settings.SITE_QA_GATE or "").strip().lower() == "off" else "enforce"


def require_pass(*, site_id: UUID, slug: str, version_id: UUID) -> QaVerdict | None:
    """None when the gate is off; the passing verdict otherwise; raises when the site may not go live."""
    if mode() == "off":
        return None
    gate = _resolve_gate()
    try:
        verdict = gate.check(site_id=site_id, slug=slug, version_id=version_id)
    except Exception:  # noqa: BLE001 - a crashing gate is "unavailable", never "passed"
        # Logged with its traceback (the log sinks run with diagnose=False, so no variable values, and
        # `HttpQaGate` keeps its secret out of every message it builds); never silent.
        logger.exception(
            "site QA: the gate raised; answering unavailable",
            site_id=str(site_id),
            version_id=str(version_id),
        )
        verdict = QaVerdict("unavailable")
    if verdict.status == "passed":
        return verdict
    if verdict.status == "blocked":
        raise SiteError(
            422,
            "qa_blocked",
            "The quality check found problems that must be fixed before this site can go live.",
            findings=qa_findings.present_all(verdict.findings),
            summary={"errors": verdict.errors, "warnings": verdict.warnings},
            not_verified=verdict.not_verified[: qa_findings.MAX_NOT_VERIFIED],
        )
    raise SiteError(
        503,
        "qa_unavailable",
        "The quality check is not available right now, so the site was not published. Try again shortly.",
        headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
        retryable=True,
        retry_after_seconds=RETRY_AFTER_SECONDS,
    )
