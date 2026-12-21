"""The JobRunner seam and the job event stream (stream S4): what S3 builds against.

No Redis and no database: the stream uses `MemoryEventStore`; `RedisEventStore` is checked against a fake
client that records the calls it makes.
"""

import asyncio
import json
from uuid import uuid4

import pytest

from app.site_builder.chat import events, runner


@pytest.fixture(autouse=True)
def memory_store():
    store = events.MemoryEventStore()
    events.set_store(store)
    runner.set_runner(None)
    yield store
    events.set_store(None)
    runner.set_runner(None)


def read(job_id, after=None):
    return asyncio.run(events.get_store().read(job_id, after, 0))


class FakeSink:
    def __init__(self):
        self.calls = []

    def emit(self, event):
        self.calls.append(("emit", dict(event)))

    def finish_ok(self, *, text, version_id):
        self.calls.append(("ok", text, version_id))

    def finish_failed(self, *, code, message):
        self.calls.append(("failed", code, message))


def test_events_get_increasing_ids_and_replay_in_order():
    job = uuid4()
    events.emit(job, {"type": "message_delta", "text": "Hello"})
    events.emit(job, {"type": "section_ready", "page": "/", "id": "hero"})
    events.emit(job, {"type": "done"})
    got = read(job)
    assert [e["type"] for _, e in got] == ["message_delta", "section_ready", "done"]
    ids = [events.parse_stream_id(i) for i, _ in got]
    assert ids == sorted(set(ids))


def test_reading_after_an_id_returns_only_later_events():
    job = uuid4()
    first = events.emit(job, {"type": "message_delta", "text": "a"})
    events.emit(job, {"type": "message_delta", "text": "b"})
    assert [e["text"] for _, e in read(job, first)] == ["b"]
    assert read(job, "9999999999999-0") == []


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "nope"},
        {"type": "message_delta"},
        {"type": "message_delta", "text": "x", "extra": 1},
        {"type": "section_ready", "page": "/Admin", "id": "hero"},
        {"type": "credits", "spent": "many", "remaining": 1},
        {},
    ],
)
def test_an_event_that_is_not_one_of_the_seven_shapes_is_refused_and_not_stored(bad):
    job = uuid4()
    with pytest.raises(ValueError):
        events.emit(job, bad)
    assert read(job) == []


@pytest.mark.parametrize(
    "terminal", [{"type": "done"}, {"type": "error", "code": "x", "message": "y"}]
)
def test_nothing_can_follow_a_terminal_event(terminal):
    job = uuid4()
    events.emit(job, terminal)
    for late in ({"type": "message_delta", "text": "late"}, {"type": "done"}):
        with pytest.raises(events.StreamClosed):
            events.emit(job, late)
    assert len(read(job)) == 1


def test_streams_are_per_job():
    a, b = uuid4(), uuid4()
    events.emit(a, {"type": "message_delta", "text": "a"})
    assert read(b) == []


def test_the_redis_store_writes_one_data_field_with_a_cap_and_a_24h_expiry():
    calls = []

    class Pipe:
        def xadd(self, *args, **kwargs):
            calls.append(("xadd", args, kwargs))

        def expire(self, *args):
            calls.append(("expire", args))

        def execute(self):
            return ["1900000000001-0", True]

    class Client:
        def pipeline(self):
            return Pipe()

    store = events.RedisEventStore("redis://unused")
    store._sync = Client()
    job = uuid4()
    entry_id = store.append(job, {"type": "done"})
    assert entry_id == "1900000000001-0"
    (_, (key, fields), kwargs), (_, (ekey, ttl)) = calls
    assert key == ekey == f"site-job:{job}"
    assert json.loads(fields["data"]) == {"type": "done"}
    assert kwargs["maxlen"] == events.STREAM_MAX_LEN and ttl == 24 * 3600


def test_chat_job_survives_a_json_round_trip():
    job = runner.ChatJob(
        job_id=uuid4(),
        tenant_id=uuid4(),
        site_id=uuid4(),
        kind="edit",
        text="make it greener",
        user_id=uuid4(),
        thread_id=uuid4(),
        message_id=uuid4(),
        selected={"page": "/", "id": "hero"},
        base_version_id=uuid4(),
    )
    assert runner.ChatJob.from_dict(json.loads(json.dumps(job.to_dict()))) == job


def test_the_unavailable_stub_ends_the_job_with_engine_unavailable():
    r = runner.UnavailableRunner()
    assert r.is_stub is True
    sink = FakeSink()
    job = runner.ChatJob(
        job_id=uuid4(), tenant_id=uuid4(), site_id=uuid4(), kind="generate", text="x"
    )
    r.submit(job, sink)
    assert sink.calls == [
        ("failed", "engine_unavailable", "The website builder is not available yet.")
    ]


def test_a_runner_can_be_installed_and_removed():
    class Real:
        is_stub = False

        def submit(self, job, sink):
            sink.finish_ok(text="done", version_id=None)

    runner.set_runner(Real())
    assert runner.get_runner().is_stub is False
    runner.set_runner(None)
    assert runner.get_runner().is_stub is False  # the default is the site engine (stream S3)
