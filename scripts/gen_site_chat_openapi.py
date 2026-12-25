"""Build `docs/openapi/site-chat.openapi.json`, the OpenAPI 3.1 contract of the chat-first Site Builder.

Schemas come from `app/schemas/site_chat.py` (the single source of truth); the endpoint table below is
the hand-written part. `tests/site_builder/test_chat_api_contract.py` rebuilds the document and fails
when the committed file is stale, so run this after changing either side:

    poetry run python scripts/gen_site_chat_openapi.py
"""

import importlib.util
import json
import sys
from pathlib import Path

from pydantic import TypeAdapter
from pydantic.json_schema import models_json_schema

ROOT = Path(__file__).resolve().parents[1]


def _load_models():
    """Load the schema module by path: it needs only pydantic, while importing `app.schemas` would
    pull in the whole settings object and its required environment."""
    spec = importlib.util.spec_from_file_location(
        "site_chat", ROOT / "app" / "schemas" / "site_chat.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["site_chat"] = module  # pydantic resolves forward references through sys.modules
    spec.loader.exec_module(module)
    return module


_models = _load_models()
CONTRACT_MODELS, REQUEST_MODELS, JobEvent = (
    _models.CONTRACT_MODELS,
    _models.REQUEST_MODELS,
    _models.JobEvent,
)

OUT = ROOT / "docs" / "openapi" / "site-chat.openapi.json"
REF = "#/components/schemas/{model}"

PROJECT = ("site_id", "The project (site) id")
THREAD = ("thread_id", "The thread id")
JOB = ("job_id", "The job id")

NOT_ADMIN = (403, "DetailErrorBody", "not a tenant admin (writes only)")
BAD_BODY = (422, "ValidationErrorBody", "malformed body or path")
CREDITS = (402, "CreditsExhaustedBody", "credits_exhausted")
BUSY = (409, "JobInProgressBody", "job_in_progress")
IDEMPOTENCY = (422, "ErrorBody", "idempotency_key_required")
NOT_FOUND = (404, "ErrorBody", "site_not_found (also another tenant's project)")

# method, path, id, summary, auth ("read" any staff role | "admin"), path params, request model,
# query params, success [(status, model)], errors [(status, model, note)]
ENDPOINTS = [
    (
        "post",
        "/projects",
        "createProject",
        "Start a project from a prompt and build it",
        "admin",
        [],
        "CreateProjectRequest",
        [],
        [(202, "Envelope[ProjectCreated]"), (200, "Envelope[ProjectCreated]")],
        [
            IDEMPOTENCY,
            CREDITS,
            (403, "SiteLimitReachedBody", "site_limit_reached"),
            (403, "FeatureNotInPlanBody", "feature_not_in_plan"),
            BAD_BODY,
        ],
        True,
    ),
    (
        "get",
        "/projects",
        "listProjects",
        "List the tenant's projects",
        "read",
        [],
        None,
        [],
        [(200, "ListEnvelope[ProjectOut]")],
        [],
        False,
    ),
    (
        "get",
        "/projects/{site_id}",
        "getProject",
        "One project",
        "read",
        [PROJECT],
        None,
        [],
        [(200, "Envelope[ProjectOut]")],
        [NOT_FOUND],
        False,
    ),
    (
        "get",
        "/projects/{site_id}/threads",
        "listThreads",
        "A project's chat threads",
        "read",
        [PROJECT],
        None,
        [],
        [(200, "ListEnvelope[ThreadOut]")],
        [NOT_FOUND],
        False,
    ),
    (
        "post",
        "/projects/{site_id}/threads",
        "createThread",
        "Start another chat thread",
        "admin",
        [PROJECT],
        "CreateThreadRequest",
        [],
        [(201, "Envelope[ThreadOut]")],
        [NOT_FOUND, BAD_BODY],
        False,
    ),
    (
        "get",
        "/threads/{thread_id}/messages",
        "listMessages",
        "A thread's messages, newest page first",
        "read",
        [THREAD],
        None,
        [("limit", "integer", "1 to 100, default 50"), ("before", "string", "A message id")],
        [(200, "MessagePage")],
        [(404, "ErrorBody", "thread_not_found (also another tenant's thread)"), BAD_BODY],
        False,
    ),
    (
        "post",
        "/threads/{thread_id}/messages",
        "sendMessage",
        "Say something: starts an edit job",
        "admin",
        [THREAD],
        "SendMessageRequest",
        [],
        [(202, "Envelope[MessageAccepted]")],
        [
            IDEMPOTENCY,
            CREDITS,
            BUSY,
            (409, "SiteChangedBody", "site_changed"),
            (404, "ErrorBody", "thread_not_found"),
            (429, "RateLimitedBody", "rate_limited"),
            BAD_BODY,
        ],
        True,
    ),
    (
        "get",
        "/jobs/{job_id}/status",
        "getJob",
        "Poll a job (fallback to the event stream)",
        "read",
        [JOB],
        None,
        [],
        [(200, "Envelope[JobOut]")],
        [(404, "ErrorBody", "job_not_found (also another tenant's job)")],
        False,
    ),
    (
        "get",
        "/jobs/{job_id}/events",
        "streamJobEvents",
        "Server-sent events of a job; resume with Last-Event-ID",
        "read",
        [JOB],
        None,
        [],
        [(200, "SSE")],
        [(404, "ErrorBody", "job_not_found (also another tenant's job)")],
        False,
    ),
    (
        "get",
        "/projects/{site_id}/versions",
        "listVersions",
        "Linear version history, newest first",
        "read",
        [PROJECT],
        None,
        [("limit", "integer", "1 to 100"), ("before", "integer", "A version number")],
        [(200, "VersionPage")],
        [NOT_FOUND, BAD_BODY],
        False,
    ),
    (
        "post",
        "/projects/{site_id}/versions/{version_id}/restore",
        "restoreVersion",
        "Restore an older version as a NEW head",
        "admin",
        [PROJECT, ("version_id", "The version to copy")],
        None,
        [],
        [(201, "Envelope[RestoreResult]")],
        [
            BUSY,
            (409, "AlreadyCurrentBody", "already_current"),
            (404, "ErrorBody", "site_not_found or version_not_found"),
        ],
        False,
    ),
    (
        "get",
        "/projects/{site_id}/slots",
        "listSlots",
        "Picture slots of the current head",
        "read",
        [PROJECT],
        None,
        [],
        [(200, "ListEnvelope[SlotOut]")],
        [NOT_FOUND],
        False,
    ),
    (
        "post",
        "/projects/{site_id}/uploads",
        "uploadImage",
        "Upload an image (multipart `file`)",
        "admin",
        [PROJECT],
        None,
        [],
        [(201, "Envelope[UploadOut]")],
        [
            (413, "ErrorBody", "file_too_large"),
            (415, "ErrorBody", "unsupported_media_type"),
            NOT_FOUND,
            BAD_BODY,
        ],
        False,
    ),
    (
        "post",
        "/chat-attachments",
        "uploadChatAttachment",
        "Attach a picture to a chat message (multipart `file`; private). Also `GET /chat-attachments/{id}/content` "
        "(the bytes) and `DELETE /chat-attachments/{id}` (an unsent picture): see the FE guide",
        "admin",
        [],
        None,
        [],
        [(201, "Envelope[AttachmentOut]")],
        [
            (403, "ErrorBody", "chat_images_disabled"),
            (409, "ErrorBody", "attachment_limit_reached"),
            (413, "ErrorBody", "file_too_large"),
            (415, "ErrorBody", "unsupported_media_type"),
            (422, "ErrorBody", "image_too_large_dimensions"),
            BAD_BODY,
        ],
        False,
    ),
    (
        "put",
        "/projects/{site_id}/slots/{slot}",
        "setSlot",
        "Fill a picture slot (saves a new head)",
        "admin",
        [PROJECT, ("slot", "The slot id")],
        "SetSlotRequest",
        [],
        [(200, "Envelope[SlotSet]")],
        [
            BUSY,
            (
                404,
                "ErrorBody",
                "site_not_found, slot_not_found, upload_not_found or offering_not_found",
            ),
            BAD_BODY,
        ],
        False,
    ),
    (
        "post",
        "/projects/{site_id}/slots/{slot}/generate",
        "generateImage",
        "Generate a picture with AI for a slot (a job)",
        "admin",
        [PROJECT, ("slot", "The slot id")],
        "GenerateImageRequest",
        [],
        [(202, "Envelope[ImageJobAccepted]")],
        [
            IDEMPOTENCY,
            CREDITS,
            BUSY,
            (403, "AiImageLimitBody", "ai_image_limit_reached"),
            (403, "ErrorBody", "ai_images_disabled"),
            (404, "ErrorBody", "site_not_found or slot_not_found"),
            BAD_BODY,
        ],
        True,
    ),
    (
        "get",
        "/credits",
        "getCredits",
        "Monthly credits and whether AI pictures are on",
        "read",
        [],
        None,
        [],
        [(200, "Envelope[CreditsOut]")],
        [],
        False,
    ),
    (
        "post",
        "/sites/{site_id}/publish",
        "publishSite",
        "Publish the current draft (the existing route; runs the quality check first)",
        "admin",
        [PROJECT],
        None,
        [],
        [(200, "PublishResult")],
        [
            NOT_FOUND,
            (
                409,
                "ErrorBody",
                "draft_changed (the draft moved during the check: publish again) or no_draft_version",
            ),
            (422, "QaBlockedBody", "qa_blocked: an error finding; nothing published"),
            (
                422,
                "ErrorBody",
                "brand_not_allowed or invalid_spec: a refusal of the draft itself",
            ),
            (429, "RateLimitedBody", "rate_limited or publish_limit_reached"),
            (
                503,
                "QaUnavailableBody",
                "qa_unavailable: the worker could not answer; nothing published; retry",
            ),
        ],
        False,
    ),
]


def build() -> dict:
    names = list(CONTRACT_MODELS) + list(REQUEST_MODELS)
    objs = {**CONTRACT_MODELS, **REQUEST_MODELS}
    pairs = [(objs[n], "validation") for n in names]
    mapping, defs = models_json_schema(pairs, ref_template=REF)
    schemas = dict(defs.get("$defs", {}))
    key = {n: mapping[(objs[n], "validation")] for n in names}  # name -> {"$ref": ...}
    schemas["JobEvent"] = TypeAdapter(JobEvent).json_schema(ref_template=REF)
    for sub in schemas["JobEvent"].pop("$defs", {}).items():
        schemas.setdefault(*sub)

    def ref(name: str) -> dict:
        return key[name]

    paths: dict = {}
    for method, path, op_id, summary, auth, params, req, query, ok, errors, idem in ENDPOINTS:
        parameters = [
            {
                "name": n,
                "in": "path",
                "required": True,
                "description": d,
                "schema": {"type": "string"},
            }
            for n, d in params
        ]
        parameters += [
            {"name": n, "in": "query", "required": False, "description": d, "schema": {"type": t}}
            for n, t, d in query
        ]
        if idem:
            parameters.append(
                {
                    "name": "Idempotency-Key",
                    "in": "header",
                    "required": True,
                    "description": "8 to 80 letters, digits or - _ . :. A retry with the same key and body "
                    "returns the same job (200) and never spends twice.",
                    "schema": {"type": "string", "pattern": "^[A-Za-z0-9_.:-]{8,80}$"},
                }
            )
        if op_id == "streamJobEvents":
            parameters.append(
                {
                    "name": "Last-Event-ID",
                    "in": "header",
                    "required": False,
                    "description": "The last SSE `id` received; only later events are sent.",
                    "schema": {"type": "string"},
                }
            )
        responses: dict = {}
        for status, model in ok:
            if model == "SSE":
                responses[str(status)] = {
                    "description": "An SSE stream; each `data:` line is a `JobEvent` JSON object.",
                    "content": {
                        "text/event-stream": {
                            "schema": {"type": "string"},
                            "x-event-schema": {"$ref": "#/components/schemas/JobEvent"},
                        }
                    },
                }
            else:
                responses[str(status)] = {
                    "description": (
                        "Success"
                        if status != 200 or len(ok) == 1
                        else "Replay of an earlier identical request"
                    ),
                    "content": {"application/json": {"schema": ref(model)}},
                }
        extra = [
            (401, "DetailErrorBody", "not signed in"),
            (503, "ErrorBody", "site_builder_disabled"),
        ]
        if auth == "admin":
            extra.append(NOT_ADMIN)
        by_status: dict[int, list[tuple[str, str]]] = {}
        for status, model, note in [*errors, *extra]:
            by_status.setdefault(status, [])
            if (model, note) not in by_status[status]:
                by_status[status].append((model, note))
        for status, items in sorted(by_status.items()):
            schema_options = []
            for model, _ in items:
                if ref(model) not in schema_options:
                    schema_options.append(ref(model))
            schema = schema_options[0] if len(schema_options) == 1 else {"oneOf": schema_options}
            responses[str(status)] = {
                "description": "; ".join(sorted({n for _, n in items})),
                "content": {"application/json": {"schema": schema}},
            }
        op: dict = {
            "operationId": op_id,
            "summary": summary,
            "tags": ["site-chat"],
            "x-auth": "any staff role" if auth == "read" else "tenant admin",
            "parameters": parameters,
            "responses": responses,
        }
        if req:
            op["requestBody"] = {
                "required": True,
                "content": {"application/json": {"schema": ref(req)}},
            }
        if op_id == "uploadImage":
            op["requestBody"] = {
                "required": True,
                "content": {
                    "multipart/form-data": {
                        "schema": {
                            "type": "object",
                            "required": ["file"],
                            "properties": {"file": {"type": "string", "format": "binary"}},
                        }
                    }
                },
            }
        paths.setdefault(path, {})[method] = op

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Luran Site Builder chat API (contract draft)",
            "version": "0.1.0-draft",
            "description": "CONTRACT DRAFT: shapes are final intent, bodies in the fixtures are "
            "placeholders until real captures replace them (docs/fe-integration-guide-site-chat.md).",
        },
        "servers": [{"url": "/api/v1"}],
        "paths": paths,
        "components": {"schemas": schemas},
    }


def render() -> str:
    return json.dumps(build(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.write_text(render())
    print(f"wrote {OUT.relative_to(ROOT)}")
