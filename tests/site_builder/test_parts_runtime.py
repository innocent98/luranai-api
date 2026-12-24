"""How the API learns which parts runtime the deployed renderer serves (no hand-set SITE_PARTS_HASH)."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.core.config import Settings, settings
from app.site_builder import parts_runtime
from tests.site_builder.renderer_stub import FakeRenderer

H1, H2 = "74966c6664c9", "0123456789ab"


@pytest.fixture
def renderer(monkeypatch):
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "")
    monkeypatch.setattr(settings, "SITE_RENDERER_PARTS_MANIFEST_URL", "")
    with FakeRenderer() as fake:
        # Pointed at the way production is: the revalidate URL names the renderer, the manifest follows.
        monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", f"{fake.base}/api/revalidate")
        yield fake


# --- where the manifest is read from --------------------------------------------------------------


@pytest.mark.parametrize(
    ("explicit", "revalidate", "expected"),
    [
        ("", "http://renderer:3000/api/revalidate", "http://renderer:3000/parts/manifest.json"),
        (
            "",
            "https://r.example.test/api/revalidate?x=1",
            "https://r.example.test/parts/manifest.json",
        ),
        (
            "http://other:3000/m.json",
            "http://renderer:3000/api/revalidate",
            "http://other:3000/m.json",
        ),
        ("", "", None),
        ("", "   ", None),
        ("", "ftp://renderer/api/revalidate", None),
        ("", "renderer:3000/api/revalidate", None),
    ],
)
def test_manifest_url(monkeypatch, explicit, revalidate, expected):
    monkeypatch.setattr(settings, "SITE_RENDERER_PARTS_MANIFEST_URL", explicit)
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", revalidate)
    assert parts_runtime.manifest_url() == expected


# --- reading it -----------------------------------------------------------------------------------


def test_the_renderers_current_hash_is_read_from_its_manifest(renderer):
    renderer.serve(H2, "964b9d424c38", H1)
    assert parts_runtime.renderer_hash() == H2
    assert [path for path, _ in renderer.calls] == ["/parts/manifest.json"]


def test_a_good_answer_is_remembered_for_a_short_while(renderer, monkeypatch):
    renderer.serve(H1)
    assert parts_runtime.renderer_hash() == H1
    renderer.serve(H2, H1)  # the renderer moved on
    assert parts_runtime.renderer_hash() == H1  # still the remembered answer
    assert len(renderer.calls) == 1
    clock = {"now": 10_000.0}
    monkeypatch.setattr(parts_runtime.time, "monotonic", lambda: clock["now"])
    parts_runtime.reset_cache()
    assert parts_runtime.renderer_hash() == H2
    clock["now"] += parts_runtime.CACHE_TTL_S + 1
    renderer.serve(H1, H2)
    assert parts_runtime.renderer_hash() == H1  # expired: asked again


BAD_ANSWERS = {
    "not found": (404, b"Not found", {}),
    "server error": (500, b"{}", {}),
    "not json": (200, b"<html>landing</html>", {}),
    "a list": (200, b"[]", {}),
    "no current": (200, json.dumps({"hashes": [H1]}).encode(), {}),
    "current is not listed": (200, json.dumps({"current": H1, "hashes": [H2]}).encode(), {}),
    "no hashes": (200, json.dumps({"current": H1}).encode(), {}),
    "current is null": (200, json.dumps({"current": None, "hashes": []}).encode(), {}),
    "not 12 hex": (200, json.dumps({"current": "ABC123", "hashes": ["ABC123"]}).encode(), {}),
    "path in it": (
        200,
        json.dumps({"current": "../../etc/p", "hashes": ["../../etc/p"]}).encode(),
        {},
    ),
    "a redirect is not followed": (302, b"", {"Location": "http://127.0.0.1:9/x"}),
    "compressed": (
        200,
        json.dumps({"current": H1, "hashes": [H1]}).encode(),
        {"Content-Encoding": "gzip"},
    ),
    "too large": (200, b" " * (parts_runtime.MAX_MANIFEST_BYTES + 1), {}),
}


@pytest.mark.parametrize("answer", BAD_ANSWERS.values(), ids=BAD_ANSWERS.keys())
def test_anything_but_a_well_formed_manifest_is_no_answer(renderer, answer):
    renderer.answer = answer
    assert parts_runtime.renderer_hash() is None


def test_a_slow_drip_is_cut_off_by_the_total_deadline(monkeypatch):
    """One byte at a time, each inside the per-read timeout: only the total deadline can stop it."""

    class Drip(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_GET(self) -> None:  # noqa: N802 - the http.server name
            self.send_response(200)
            self.send_header("Content-Length", "200")
            self.end_headers()
            try:
                for _ in range(200):
                    self.wfile.write(b" ")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                pass

    server = HTTPServer(("127.0.0.1", 0), Drip)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(settings, "SITE_PARTS_HASH", "")
        monkeypatch.setattr(settings, "SITE_RENDERER_PARTS_MANIFEST_URL", "")
        monkeypatch.setattr(
            settings,
            "SITE_RENDERER_REVALIDATE_URL",
            f"http://127.0.0.1:{server.server_port}/api/revalidate",
        )
        monkeypatch.setattr(parts_runtime, "FETCH_TOTAL_S", 1.0)
        started = time.monotonic()
        assert parts_runtime.renderer_hash() is None
        assert time.monotonic() - started < 3.0  # not the 20 s the drip would take
    finally:
        server.shutdown()
        server.server_close()


def test_a_failure_is_never_remembered(renderer):
    renderer.answer = BAD_ANSWERS["server error"]
    assert parts_runtime.renderer_hash() is None
    renderer.serve(H1)
    assert parts_runtime.renderer_hash() == H1  # the very next call asks again
    renderer.answer = BAD_ANSWERS["server error"]
    parts_runtime.reset_cache()
    assert (
        parts_runtime.renderer_hash() is None
    )  # and an old good answer is not served for a bad one


def test_an_unreachable_renderer_is_no_answer(monkeypatch):
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "")
    monkeypatch.setattr(settings, "SITE_RENDERER_PARTS_MANIFEST_URL", "")
    with FakeRenderer() as fake:
        dead = fake.base
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", f"{dead}/api/revalidate")
    assert parts_runtime.renderer_hash() is None


def test_nothing_is_asked_when_no_renderer_is_configured(monkeypatch):
    monkeypatch.setattr(settings, "SITE_RENDERER_PARTS_MANIFEST_URL", "")
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", "")
    assert parts_runtime.renderer_hash() is None


# --- which one wins -------------------------------------------------------------------------------


def test_an_explicit_setting_wins_and_the_renderer_is_not_asked(renderer, monkeypatch):
    renderer.serve(H1)
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", " feedfacefeed ")
    assert parts_runtime.resolve() == "feedfacefeed"
    assert renderer.calls == []


def test_a_malformed_explicit_setting_is_not_replaced_by_the_renderers(renderer, monkeypatch):
    renderer.serve(H1)
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "has space")
    assert parts_runtime.resolve() == "has space"  # the caller refuses it; it is not papered over


def test_an_empty_setting_falls_back_to_the_renderer(renderer):
    renderer.serve(H1)
    assert parts_runtime.resolve() == H1


# --- start-up validation --------------------------------------------------------------------------


def _settings(**kw):
    """A production-shaped Settings with everything else this module's checks do not look at valid."""
    base = {
        "ENVIRONMENT": "production",
        "CARD_FINGERPRINT_KEY": "k" * 32,
        "SITE_QA_GATE": "enforce",
        "SITE_QA_URL": "https://qa.example.test",
        "SITE_QA_TOKEN": "t" * 32,
    }
    return Settings(_env_file=None, **{**base, **kw})


@pytest.mark.parametrize("value", ["has space", "ab", "../etc", "x" * 65])
def test_a_malformed_pin_stops_the_start_up(value):
    with pytest.raises(ValueError, match="SITE_PARTS_HASH"):
        _settings(SITE_PARTS_HASH=value)


@pytest.mark.parametrize("value", ["ftp://r/x", "renderer:3000/parts/manifest.json", "/parts/x"])
def test_a_malformed_manifest_url_stops_the_start_up(value):
    with pytest.raises(ValueError, match="SITE_RENDERER_PARTS_MANIFEST_URL"):
        _settings(SITE_RENDERER_PARTS_MANIFEST_URL=value)


def test_a_missing_source_does_not_stop_the_start_up_but_is_logged(monkeypatch):
    from loguru import logger

    seen: list[str] = []
    sink = logger.add(lambda m: seen.append(str(m)), level="WARNING")
    try:
        _settings(SITE_BUILDER_ENABLED=True, SITE_PARTS_HASH="")
        quiet = len(seen)
        _settings(SITE_BUILDER_ENABLED=True, SITE_PARTS_HASH="abc123def456")
        _settings(
            SITE_BUILDER_ENABLED=True,
            SITE_RENDERER_REVALIDATE_URL="http://renderer:3000/api/revalidate",
            SITE_RENDERER_REVALIDATE_SECRET="s" * 32,
        )
        assert quiet == 1 and len(seen) == 1  # only the first had no source
        assert "no parts runtime source" in seen[0]
    finally:
        logger.remove(sink)
