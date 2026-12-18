"""The public API's error envelope: `{"error": {"code", "message", "details"?}}`.

The renderer contract (luran-sites docs/public-api.md section 0) differs from the tenant API's flat
`{code, message}` body, so the renderer-facing routes raise this instead of `SiteError`.
"""

from __future__ import annotations

from typing import Any


class PublicApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers

    def body(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            error["details"] = self.details
        return {"error": error}


def unauthorized() -> PublicApiError:
    return PublicApiError(401, "unauthorized", "Missing or invalid renderer key.")


def site_not_found() -> PublicApiError:
    return PublicApiError(404, "site_not_found", "No site is mapped to this host.")


def version_not_found() -> PublicApiError:
    return PublicApiError(404, "version_not_found", "That version does not exist for this site.")
