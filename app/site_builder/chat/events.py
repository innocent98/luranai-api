"""The job event stream: what the engine emits and the SSE endpoint replays (plan section 2.5).

One Redis stream per job, `site-job:<job_id>`, kept for 24 hours. Each entry has ONE field, `data`: the
event as compact JSON, exactly one of the seven shapes in `app.schemas.site_chat.JobEvent`. The entry id
(`<ms>-<seq>`) is the SSE `id:`; a reconnecting client sends it back as `Last-Event-ID`.

Invariants the code enforces, so every producer gets them for free:
* an event that is not one of the seven shapes is refused (`ValueError`), never stored;
* `done` and `error` are terminal: after either, `emit` raises `StreamClosed` (a redelivered worker cannot
  append a second ending);
* the stream expires 24 hours after its LAST entry.

`emit` is synchronous (the site worker and the stub run in plain threads); reading is async (the SSE
endpoint). Tests use `MemoryEventStore` through `set_store`; production uses `RedisEventStore`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any, Protocol
from uuid import UUID

from pydantic import TypeAdapter

from app.core.config import settings
from app.schemas.site_chat import JobEvent

STREAM_PREFIX = "site-job:"
STREAM_TTL_SECONDS = 24 * 3600
STREAM_MAX_LEN = (
    5000  # one build is well under a thousand events; this only bounds a runaway producer
)
TERMINAL_TYPES = frozenset({"done", "error"})

_adapter: TypeAdapter[Any] = TypeAdapter(JobEvent)


class StreamClosed(RuntimeError):
    """A terminal event (`done` or `error`) is already on the stream."""


def stream_key(job_id: UUID | str) -> str:
    return f"{STREAM_PREFIX}{job_id}"


def parse_stream_id(value: str) -> tuple[int, int] | None:
    """`1700000000000-3` -> (1700000000000, 3); None when it is not a stream id."""
    try:
        ms, _, seq = value.partition("-")
        return int(ms), int(seq or 0)
    except ValueError:
        return None


class EventStore(Protocol):
    def append(self, job_id: UUID | str, event: dict[str, Any]) -> str: ...

    def last(self, job_id: UUID | str) -> dict[str, Any] | None: ...

    async def read(
        self, job_id: UUID | str, after: str | None, block_ms: int
    ) -> list[tuple[str, dict[str, Any]]]:
        """Entries strictly after `after` (None = from the start). Waits up to `block_ms` for a
        new entry when there is none; returns [] on timeout."""
        ...

    async def exists(self, job_id: UUID | str) -> bool: ...


class MemoryEventStore:
    """In-process store for tests and for running without Redis (a single process only)."""

    def __init__(self) -> None:
        self._streams: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        self._clock = 1_900_000_000_000

    def append(self, job_id: UUID | str, event: dict[str, Any]) -> str:
        self._clock += 1
        entries = self._streams.setdefault(str(job_id), [])
        entry_id = f"{self._clock}-0"
        entries.append((entry_id, json.loads(json.dumps(event))))
        return entry_id

    def last(self, job_id: UUID | str) -> dict[str, Any] | None:
        entries = self._streams.get(str(job_id))
        return entries[-1][1] if entries else None

    async def read(
        self, job_id: UUID | str, after: str | None, block_ms: int
    ) -> list[tuple[str, dict[str, Any]]]:
        import asyncio

        floor = parse_stream_id(after) if after else None
        deadline = time.monotonic() + block_ms / 1000
        while True:
            fresh = [
                (i, e)
                for i, e in self._streams.get(str(job_id), [])
                if floor is None or (parse_stream_id(i) or (0, 0)) > floor
            ]
            if fresh or time.monotonic() >= deadline:
                return fresh
            await asyncio.sleep(0.02)

    async def exists(self, job_id: UUID | str) -> bool:
        return str(job_id) in self._streams


class RedisEventStore:
    def __init__(self, url: str) -> None:
        self._url = url
        self._sync: Any = None

    def _client(self) -> Any:
        if self._sync is None:
            import redis

            self._sync = redis.Redis.from_url(
                self._url, socket_timeout=3, socket_connect_timeout=3, decode_responses=True
            )
        return self._sync

    def append(self, job_id: UUID | str, event: dict[str, Any]) -> str:
        key = stream_key(job_id)
        client = self._client()
        pipe = client.pipeline()
        pipe.xadd(
            key,
            {"data": json.dumps(event, separators=(",", ":"))},
            maxlen=STREAM_MAX_LEN,
            approximate=True,
        )
        pipe.expire(key, STREAM_TTL_SECONDS)
        entry_id = pipe.execute()[0]
        return str(entry_id)

    def last(self, job_id: UUID | str) -> dict[str, Any] | None:
        rows = self._client().xrevrange(stream_key(job_id), count=1)
        return json.loads(rows[0][1]["data"]) if rows else None

    async def read(
        self, job_id: UUID | str, after: str | None, block_ms: int
    ) -> list[tuple[str, dict[str, Any]]]:
        import redis.asyncio as aioredis

        client = aioredis.Redis.from_url(self._url, decode_responses=True)
        try:
            # "0-0" reads from the start; XREAD returns entries strictly after the given id.
            rows = await client.xread(
                {stream_key(job_id): after or "0-0"}, block=block_ms or None, count=200
            )
        finally:
            await client.aclose()
        out: list[tuple[str, dict[str, Any]]] = []
        for _key, entries in rows or []:
            for entry_id, fields in entries:
                out.append((str(entry_id), json.loads(fields["data"])))
        return out

    async def exists(self, job_id: UUID | str) -> bool:
        import redis.asyncio as aioredis

        client = aioredis.Redis.from_url(self._url, decode_responses=True)
        try:
            return bool(await client.exists(stream_key(job_id)))
        finally:
            await client.aclose()


_store: EventStore | None = None


def get_store() -> EventStore:
    global _store
    if _store is None:
        _store = RedisEventStore(settings.REDIS_URL)
    return _store


def set_store(store: EventStore | None) -> None:
    """Swap the store (tests); `None` restores the Redis default."""
    global _store
    _store = store


def validate_event(event: Mapping[str, Any]) -> dict[str, Any]:
    """The event as a plain dict, or ValueError when it is not one of the seven shapes."""
    try:
        return dict(_adapter.validate_python(dict(event)).model_dump(mode="json"))
    except Exception as exc:  # noqa: BLE001 - pydantic's error is the useful message
        raise ValueError(f"not a job event: {exc}") from exc


def emit(job_id: UUID | str, event: Mapping[str, Any]) -> str:
    """Validate and append one event; returns its stream id. Raises `StreamClosed` after a terminal."""
    checked = validate_event(event)
    store = get_store()
    last = store.last(job_id)
    if last is not None and last.get("type") in TERMINAL_TYPES:
        raise StreamClosed(f"job {job_id} already ended with {last['type']}")
    return store.append(job_id, checked)
