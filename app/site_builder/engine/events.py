"""Generation events (plan 2.5) and where they go.

The engine only knows `emit(event)`. In a job that is `safe_emit(sink)`: the chat API's `JobSink.emit`
(`app.site_builder.chat.events.emit` writes the Redis stream `site-job:<id>`, validates the seven event
shapes and closes the stream at the terminal event). The engine sends non-terminal events only; the
terminal `done` / `error` come from `sink.finish_ok` / `sink.finish_failed`, called by the runner after
the ledger row is closed. Tests use `CollectingSink`, which keeps every event and the ending in memory.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from loguru import logger

from app.site_builder.engine.types import Emit, Event


class CollectingSink:
    """A `JobSink` that keeps what it is given (tests, and the evidence runner). Like the real sink, the
    ending also appears as the terminal event (`done` or `error`)."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self.finished: tuple[Any, ...] | None = None

    def emit(self, event: Event) -> None:
        self.events.append(dict(event))

    __call__ = emit

    def finish_ok(self, *, text: str, version_id: UUID | None) -> None:
        self.finished = ("ok", text, version_id)
        self.events.append({"type": "done"})

    def finish_failed(self, *, code: str, message: str) -> None:
        self.finished = ("failed", code, message)
        self.events.append({"type": "error", "code": code, "message": message})

    def types(self) -> list[str]:
        return [e["type"] for e in self.events]

    def text(self) -> str:
        return "".join(e["text"] for e in self.events if e["type"] == "message_delta")


CollectingEmitter = CollectingSink


def safe_emit(sink: Any) -> Emit:
    """`sink.emit` that never raises into the engine: a lost progress event must not fail a job."""

    def emit(event: Event) -> None:
        try:
            sink.emit(event)
        except Exception:  # noqa: BLE001 - progress is best effort, the job goes on
            logger.exception("site engine: could not emit event {}", event.get("type"))

    return emit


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
