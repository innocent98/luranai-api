"""Generation events (plan 2.5) and where they go.

`emit(event)` is the only thing the engine knows. In a job it is a `RedisStreamEmitter` that appends
each event to the Redis stream `site-job:<job id>` (one stream entry per event, fields `type` and
`data` = the event as JSON), which the chat API's SSE endpoint replays and tails; the stream expires
24 hours after its last event. Tests pass a `CollectingEmitter`. An emitter never raises into the
engine: a lost progress event must not fail a job that is otherwise fine.
"""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

from loguru import logger

from app.core.config import settings
from app.site_builder.engine.types import Emit, Event

EVENT_TYPES = frozenset(
    {
        "design_direction",
        "message_delta",
        "section_ready",
        "version_saved",
        "credits",
        "error",
        "done",
    }
)
TERMINAL = frozenset({"error", "done"})
STREAM_MAXLEN = 5000


def stream_key(job_id: UUID | str) -> str:
    return f"site-job:{job_id}"


class CollectingEmitter:
    """Keeps the events in a list (tests, and the evidence runner)."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def __call__(self, event: Event) -> None:
        self.events.append(event)

    def types(self) -> list[str]:
        return [e["type"] for e in self.events]

    def text(self) -> str:
        return "".join(e["text"] for e in self.events if e["type"] == "message_delta")


class RedisStreamEmitter:
    """Appends events to `site-job:<id>`. A second terminal event is dropped (the stream ends once)."""

    def __init__(
        self, job_id: UUID | str, client: Any | None = None, ttl_s: int | None = None
    ) -> None:
        self.key = stream_key(job_id)
        self._client = client
        self._ttl = ttl_s if ttl_s is not None else settings.SITE_ENGINE_EVENTS_TTL_S
        self._closed = False

    def _redis(self) -> Any:
        if self._client is None:
            from redis import Redis

            self._client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
        return self._client

    def __call__(self, event: Event) -> None:
        if event.get("type") not in EVENT_TYPES:
            logger.error("site engine: refusing to emit unknown event type {}", event.get("type"))
            return
        if self._closed:
            return
        try:
            client = self._redis()
            client.xadd(
                self.key,
                {"type": event["type"], "data": json.dumps(event, ensure_ascii=False)},
                maxlen=STREAM_MAXLEN,
                approximate=True,
            )
            client.expire(self.key, self._ttl)
        except Exception:  # noqa: BLE001 - progress is best effort, the job goes on
            logger.exception("site engine: could not write event {} to {}", event["type"], self.key)
        if event["type"] in TERMINAL:
            self._closed = True


_SENTENCE = re.compile(r"[^.!?\n]*[.!?]?\s*")


def emit_reply(emit: Emit, reply: str) -> None:
    """The assistant's reply as `message_delta` events of about a sentence each (joined in order they
    give the reply back exactly). The engine sends the reply only once the answer has been checked: a
    reply streamed before a failed check would describe a site the customer never gets."""
    for match in _SENTENCE.finditer(reply):
        if match.group(0):
            emit({"type": "message_delta", "text": match.group(0)})


def section_ready(page: str, section_id: str) -> Event:
    return {"type": "section_ready", "page": page, "id": section_id}


def version_saved(version_id: UUID | str, number: int) -> Event:
    return {"type": "version_saved", "version_id": str(version_id), "number": number}


def credits_event(spent: int, remaining: int | None) -> Event:
    return {"type": "credits", "spent": spent, "remaining": remaining}


def error_event(code: str, message: str) -> Event:
    return {"type": "error", "code": code, "message": message}


def done_event() -> Event:
    return {"type": "done"}
