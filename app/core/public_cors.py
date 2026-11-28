"""CORS for routes that run on customers' own websites.

The embedded widget loader runs on each business's website and calls the API from that site's
origin. Those origins are unknown in advance (every business has its own domain), so the strict,
credentialed allowlist in ``BACKEND_CORS_ORIGINS`` cannot cover them: before this middleware the
browser's preflight was refused and the widget never started on a new customer's site.

Public routes are protected by the business's public API key (sent in ``X-API-Key``), not by
cookies. So they answer every origin with ``Access-Control-Allow-Origin: *`` and never allow
credentials, which browsers enforce: a ``*`` response cannot carry cookies. Every other route
keeps the strict credentialed allowlist in ``CORSMiddleware``.

This middleware must be the OUTERMOST one (added last in ``main.py``), so it answers the preflight
before ``CORSMiddleware`` can reject an unknown origin, and it has the final say on CORS headers.
"""

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Path prefixes (with trailing slash, so a look-alike such as /widget/publicity is not matched).
PUBLIC_CORS_PREFIXES: tuple[str, ...] = ("/api/v1/widget/public/",)

PUBLIC_ALLOW_METHODS = "GET, POST, OPTIONS"
PUBLIC_ALLOW_HEADERS = "Content-Type, X-API-Key, X-Visitor-Id"
_CORS_RESPONSE_HEADERS = (
    "access-control-allow-origin",
    "access-control-allow-credentials",
    "access-control-allow-methods",
    "access-control-allow-headers",
    "access-control-max-age",
)


def is_public_cors_path(path: str) -> bool:
    return path.startswith(PUBLIC_CORS_PREFIXES)


class PublicWidgetCORSMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_public_cors_path(scope["path"]):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            preflight = Response(
                status_code=200,
                headers={
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": PUBLIC_ALLOW_METHODS,
                    "Access-Control-Allow-Headers": PUBLIC_ALLOW_HEADERS,
                    "Access-Control-Max-Age": "600",
                },
            )
            await preflight(scope, receive, send)
            return

        async def send_with_public_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                # Replace whatever CORSMiddleware set (an echoed origin + credentials for our own sites).
                for name in _CORS_RESPONSE_HEADERS:
                    if name in response_headers:
                        del response_headers[name]
                response_headers["Access-Control-Allow-Origin"] = "*"
            await send(message)

        await self.app(scope, receive, send_with_public_cors)
