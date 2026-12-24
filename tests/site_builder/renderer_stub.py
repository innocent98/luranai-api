"""A real HTTP server that plays the renderer's `/parts/manifest.json` (luran-sites serves
`public/parts/manifest.json` there), for the tests of how the API learns the parts runtime hash."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


def manifest(current: str, *others: str) -> dict:
    """The manifest the renderer image ships: `current` and every runtime still served, newest last."""
    return {"current": current, "hashes": [*others, current]}


class FakeRenderer:
    """`answer` is (status, body bytes, extra headers); `calls` counts the requests it got."""

    def __init__(self) -> None:
        self.answer: tuple[int, bytes, dict] = (200, b"{}", {})
        self.calls: list[tuple[str, str]] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # silence
                pass

            def do_GET(self) -> None:  # noqa: N802 - the http.server name
                owner.calls.append((self.path, self.headers.get("Host", "")))
                status, body, headers = owner.answer
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def serve(self, current: str, *others: str) -> None:
        self.answer = (200, json.dumps(manifest(current, *others)).encode(), {})

    def __enter__(self) -> "FakeRenderer":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._server.shutdown()
        self._server.server_close()
