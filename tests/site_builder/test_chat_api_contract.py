"""The chat-first Site Builder API contract (stream S4, T1): models, fixtures, OpenAPI and the guide agree.

Nothing here touches a database or the network. Four things are kept in step:

* `app/schemas/site_chat.py`: the Pydantic models (the source of truth);
* `tests/site_builder/fixtures/chat_api/*.json`: placeholder bodies the dashboard builds against;
* `docs/openapi/site-chat.openapi.json`: generated from the models by `scripts/gen_site_chat_openapi.py`;
* `docs/fe-integration-guide-site-chat.md`: the prose, which must name every fixture and endpoint.

The fixtures are placeholders ("contract draft", the dashboard's mock data). The guide itself quotes the LIVE captures in
`docs/fe-integration-captures/site-chat/` (written by `scripts/capture_site_chat.py` against a running app); this module
checks that every capture agrees with the models and the placeholder of the same name, and that the guide shows each one
verbatim.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas import site_chat as models

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "chat_api"
OPENAPI = ROOT / "docs" / "openapi" / "site-chat.openapi.json"
GUIDE = ROOT / "docs" / "fe-integration-guide-site-chat.md"
LIVE_MARK = "verified live"
CAPTURES = ROOT / "docs" / "fe-integration-captures" / "site-chat"
CAPTURE_FILES = sorted(CAPTURES.glob("*.json"))

FIXTURE_FILES = sorted(FIXTURES.glob("*.json"))


def _fixture(path: Path) -> dict:
    return json.loads(path.read_text())


def _generator():
    spec = importlib.util.spec_from_file_location(
        "gen_site_chat_openapi", ROOT / "scripts" / "gen_site_chat_openapi.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _template_regex(template: str) -> re.Pattern:
    return re.compile("^" + re.sub(r"\{[^}]+\}", r"[^/]+", template) + "$")


def parse_sse(stream: str) -> list[dict]:
    """A minimal SSE parser: blocks separated by a blank line, fields `id`, `event`, `data`."""
    events = []
    for block in stream.split("\n\n"):
        if not block.strip():
            continue
        fields: dict[str, str] = {}
        for line in block.split("\n"):
            if line.startswith(":"):  # a comment (keep-alive)
                continue
            name, _, value = line.partition(": ")
            fields[name] = value
        events.append(fields)
    return events


def test_the_fixture_set_is_there():
    assert len(FIXTURE_FILES) >= 40


@pytest.mark.parametrize("path", FIXTURE_FILES, ids=[p.stem for p in FIXTURE_FILES])
def test_every_fixture_is_valid_against_its_model(path):
    fx = _fixture(path)
    assert fx["name"] == path.stem
    assert fx["contract_draft"] is True and fx["real_capture"] is False
    if fx["model"] == "SSE":
        assert fx["response"]["content_type"] == "text/event-stream"
        return
    TypeAdapter(models.CONTRACT_MODELS[fx["model"]]).validate_python(fx["response"])


@pytest.mark.parametrize("path", FIXTURE_FILES, ids=[p.stem for p in FIXTURE_FILES])
def test_every_fixture_request_body_is_valid_against_its_request_model(path):
    """A success fixture's request must be accepted by the request model; an error fixture whose
    point is a bad body (422) must be refused by it."""
    fx = _fixture(path)
    body = (fx.get("request") or {}).get("body")
    op = _operation_for(fx)
    request_body = op.get("requestBody", {}).get("content", {}).get("application/json")
    if request_body is None or body is None:
        return
    name = request_body["schema"]["$ref"].rsplit("/", 1)[1]
    model = models.REQUEST_MODELS[name]
    if fx["status"] == 422 and fx["model"] == "ValidationErrorBody":
        with pytest.raises(ValidationError):
            model.model_validate(body)
    elif fx["status"] < 400 or fx["status"] in (402, 403, 404, 409, 429, 503):
        model.model_validate(body)


@pytest.mark.parametrize(
    "path", [p for p in FIXTURE_FILES if "events" in p.stem], ids=lambda p: p.stem
)
def test_event_streams_follow_the_sse_rules(path):
    fx = _fixture(path)
    events = parse_sse(fx["response"]["stream"])
    assert events, "an event stream with no events"
    adapter = TypeAdapter(models.JobEvent)
    ids = []
    for ev in events:
        data = json.loads(ev["data"])
        adapter.validate_python(data)  # one of the seven events of plan 2.5
        assert ev["event"] == data["type"], "the SSE `event:` name must equal `data.type`"
        ids.append(tuple(int(p) for p in ev["id"].split("-")))
    assert ids == sorted(set(ids)), "ids are Redis stream ids: strictly increasing"
    last = json.loads(events[-1]["data"])["type"]
    assert last in ("done", "error"), "the stream ends after `done` or `error`"
    assert [json.loads(e["data"])["type"] for e in events[:-1]].count("done") == 0
    if last == "error":
        assert all(json.loads(e["data"])["type"] != "done" for e in events)


def test_event_types_cover_the_pinned_set():
    adapter_schema = TypeAdapter(models.JobEvent).json_schema()
    names = {
        d["properties"]["type"]["const"]
        for d in adapter_schema["$defs"].values()
        if "properties" in d
    }
    assert names == set(models.EVENT_TYPES)


# --- coverage: every endpoint and every error the task names has a fixture -----------------------


def _all_fixtures() -> list[dict]:
    return [_fixture(p) for p in FIXTURE_FILES]


def _openapi() -> dict:
    return json.loads(OPENAPI.read_text())


def _operation_for(fx: dict) -> dict:
    path = fx["path"].removeprefix("/api/v1")
    for template, item in _openapi()["paths"].items():
        if _template_regex(template).match(path) and fx["method"].lower() in item:
            return item[fx["method"].lower()]
    raise AssertionError(f"no OpenAPI operation for {fx['method']} {fx['path']}")


def test_every_operation_has_a_success_fixture():
    ok = {_operation_for(fx)["operationId"] for fx in _all_fixtures() if fx["status"] < 300}
    every = {op["operationId"] for item in _openapi()["paths"].values() for op in item.values()}
    assert every - ok == set()
    assert len(every) == 18


# status -> the error codes a fixture must demonstrate (the task's list of error shapes)
REQUIRED_ERRORS = {
    401: {None},
    402: {"credits_exhausted"},
    403: {
        "site_limit_reached",
        "feature_not_in_plan",
        "ai_images_disabled",
        "ai_image_limit_reached",
        None,
    },
    404: {
        "site_not_found",
        "thread_not_found",
        "job_not_found",
        "version_not_found",
        "slot_not_found",
    },
    409: {"site_changed", "job_in_progress", "already_current"},
    413: {"file_too_large"},
    415: {"unsupported_media_type"},
    422: {"idempotency_key_required", None},
    429: {"rate_limited"},
    503: {"site_builder_disabled"},
}


def test_every_error_shape_has_a_fixture():
    seen: dict[int, set] = {}
    for fx in _all_fixtures():
        if fx["status"] >= 400:
            body = fx["response"]
            seen.setdefault(fx["status"], set()).add(body.get("code"))
    for status, codes in REQUIRED_ERRORS.items():
        assert codes <= seen.get(
            status, set()
        ), f"{status}: missing {codes - seen.get(status, set())}"


# --- fixtures vs OpenAPI -------------------------------------------------------------------------


@pytest.mark.parametrize("path", FIXTURE_FILES, ids=[p.stem for p in FIXTURE_FILES])
def test_every_fixture_is_documented_in_the_openapi(path):
    fx = _fixture(path)
    op = _operation_for(fx)
    response = op["responses"].get(str(fx["status"]))
    assert response is not None, f"{fx['method']} {fx['path']} does not declare {fx['status']}"
    if fx["model"] == "SSE":
        assert "text/event-stream" in response["content"]
        return
    schema = response["content"]["application/json"]["schema"]
    refs = [s["$ref"] for s in schema.get("oneOf", [schema])]
    wanted = _component_name(fx["model"])
    assert f"#/components/schemas/{wanted}" in refs, f"{fx['model']} not among {refs}"


def _component_name(model_name: str) -> str:
    return re.sub(r"\[(.+)\]", r"_\1_", model_name)


def test_the_committed_openapi_is_what_the_generator_writes():
    assert OPENAPI.read_text() == _generator().render(), (
        "docs/openapi/site-chat.openapi.json is stale: run "
        "`poetry run python scripts/gen_site_chat_openapi.py`"
    )


def test_every_openapi_ref_resolves():
    doc = _openapi()
    refs = set(re.findall(r'"\$ref": "#/components/schemas/([^"]+)"', OPENAPI.read_text()))
    assert refs, "no refs at all"
    assert refs <= set(doc["components"]["schemas"])
    assert doc["openapi"].startswith("3.1")
    for template, item in doc["paths"].items():
        in_path = set(re.findall(r"\{([^}]+)\}", template))
        for op in item.values():
            declared = {p["name"] for p in op["parameters"] if p["in"] == "path"}
            assert in_path == declared, f"{template}: path params {in_path} vs declared {declared}"
            assert "401" in op["responses"] and "503" in op["responses"]


# --- the models themselves -----------------------------------------------------------------------


def test_response_models_refuse_unknown_fields():
    with pytest.raises(ValidationError):
        models.ThreadOut.model_validate(
            {
                "id": "0b0b0b0b-0000-4000-8000-000000000001",
                "site_id": "0a0a0a0a-0000-4000-8000-000000000001",
                "title": "x",
                "message_count": 0,
                "last_message_at": None,
                "created_at": "2099-01-15T09:00:00+00:00",
                "surprise": 1,
            }
        )


def test_request_models_enforce_the_limits_the_guide_states():
    ok = {"text": "hi"}
    assert models.SendMessageRequest.model_validate(ok).selected is None
    for bad in (
        {"text": ""},
        {"text": "x" * (models.MESSAGE_MAX + 1)},
        {"text": "hi", "selected": {"page": "/Admin", "id": "hero"}},
        {"text": "hi", "selected": {"page": "/", "id": "Hero"}},
        {"text": "hi", "extra": 1},
    ):
        with pytest.raises(ValidationError):
            models.SendMessageRequest.model_validate(bad)
    with pytest.raises(ValidationError):  # alt text is required to fill a slot
        models.SetSlotRequest.model_validate({"kind": "upload", "ref": "u1"})
    with pytest.raises(ValidationError):  # only upload and offering can be set by hand
        models.SetSlotRequest.model_validate({"kind": "generated", "ref": "u1", "alt": "x"})
    with pytest.raises(ValidationError):
        models.CreateProjectRequest.model_validate({"prompt": ""})


def test_the_unlimited_plan_is_representable():
    models.CreditsOut.model_validate(
        {
            "allowance": None,
            "spent": 1,
            "remaining": None,
            "resets_at": "2099-02-01T00:00:00+00:00",
            "subscription_tier": "enterprise",
            "upgrade_tier": None,
            "chat_images": {
                "enabled": True,
                "max_per_message": 4,
                "max_mb": 5,
                "types": ["image/jpeg", "image/png", "image/webp"],
            },
            "ai_images": {
                "enabled": False,
                "limit": None,
                "used": 0,
                "credits_per_image": None,
                "remaining": None,
            },
        }
    )


# --- placeholders stay obviously fake ------------------------------------------------------------

PLACEHOLDER_PREFIXES = ("0a0a0a0a", "0b0b0b0b", "0c0c0c0c", "0d0d0d0d", "0e0e0e0e", "0f0f0f0f")
UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")


@pytest.mark.parametrize("path", FIXTURE_FILES, ids=[p.stem for p in FIXTURE_FILES])
def test_fixture_values_are_clearly_placeholders(path):
    text = path.read_text()
    for found in UUID_RE.findall(text):
        assert found.startswith(PLACEHOLDER_PREFIXES), f"{found} is not a placeholder id"
    for stamp in re.findall(r'"(\d{4})-\d\d-\d\dT', text):
        assert stamp == "2099", "timestamps are placeholders in 2099"
    assert "@" not in text.replace("<placeholder", ""), "no e-mail addresses"
    assert not re.search(r"eyJ[A-Za-z0-9_-]{10,}", text), "no real-looking JWTs"


# --- the guide -----------------------------------------------------------------------------------


def test_the_guide_names_every_fixture_and_every_endpoint():
    guide = GUIDE.read_text()
    for path in FIXTURE_FILES:
        assert path.name in guide, f"{path.name} is not referenced in the guide"
    for template, item in _openapi()["paths"].items():
        for method in item:
            assert f"{method.upper()} /api/v1{template}" in guide, f"{method.upper()} {template}"


def _shown(capture: dict) -> str:
    response = capture["response"]
    if "stream" in response:
        return response["stream"].rstrip("\n")
    return json.dumps(response["body"], indent=2)


@pytest.mark.parametrize("path", CAPTURE_FILES, ids=[p.stem for p in CAPTURE_FILES])
def test_the_guide_shows_each_live_capture_verbatim(path):
    """The guide must not drift from the captures it was built from."""
    capture = json.loads(path.read_text())
    guide = GUIDE.read_text()
    if capture["response"].get("body") is None and "stream" not in capture["response"]:
        return
    assert _shown(capture) in guide, f"{path.name}: the guide's copy differs from the capture"
    assert f"`{path.stem}.json`" in guide


def test_every_endpoint_section_of_the_guide_is_marked_live():
    sections = re.split(r"\n### ", GUIDE.read_text())[1:]
    endpoint_sections = [s for s in sections if re.match(r"(GET|POST|PUT|DELETE) /", s)]
    assert len(endpoint_sections) >= 17
    for section in endpoint_sections:
        assert LIVE_MARK in section, f"section not marked: {section.splitlines()[0]}"
    assert "real captures pending" not in GUIDE.read_text()


# --- the live captures ---------------------------------------------------------------------------


def test_the_capture_set_covers_every_placeholder_fixture():
    assert {p.stem for p in FIXTURE_FILES} <= {p.stem for p in CAPTURE_FILES}


@pytest.mark.parametrize("path", CAPTURE_FILES, ids=[p.stem for p in CAPTURE_FILES])
def test_every_live_capture_agrees_with_its_model_and_its_placeholder(path):
    capture = json.loads(path.read_text())
    assert set(capture) == {"scenario", "note", "request", "response"}
    assert capture["scenario"] == path.stem
    response = capture["response"]
    placeholder_path = FIXTURES / path.name
    if (
        not placeholder_path.exists()
    ):  # extra captures (for example the stub's create call) have no mock
        return
    placeholder = _fixture(placeholder_path)
    assert response["status"] == placeholder["status"], "a live status differs from the contract"
    assert capture["request"]["method"] == placeholder["method"]
    if placeholder["model"] == "SSE":
        assert response["content_type"].startswith("text/event-stream")
        events = [e for e in parse_sse(response["stream"]) if "event" in e]
        assert events and events[-1]["event"] in {"done", "error"}
        for event in events:
            assert json.loads(event["data"])["type"] == event["event"]
        return
    TypeAdapter(models.CONTRACT_MODELS[placeholder["model"]]).validate_python(response["body"])


@pytest.mark.parametrize("path", CAPTURE_FILES, ids=[p.stem for p in CAPTURE_FILES])
def test_live_captures_carry_no_secrets(path):
    text = path.read_text()
    assert not re.search(r"eyJ[A-Za-z0-9_-]{10,}", text), "a real-looking JWT"
    assert "@" not in text, "an e-mail address"
    assert "Bearer " not in text
    for key in re.findall(r'"Cookie": "([^"]+)"', text):
        assert key == "access_token=<placeholder-jwt>"
