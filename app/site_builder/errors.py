"""The Site Builder error type: a flat `{code, message[, ...]}` JSON body, mapped in app/main.py."""

from typing import Any


class SiteError(Exception):
    """Raised by the site services; rendered as `{code, message, ...extra}` with `status_code`."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
        **extra: Any,
    ) -> None:
        super().__init__(message)
        self.headers = headers
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra

    def body(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


def site_not_found() -> SiteError:
    # Also the answer for a site that belongs to another tenant: never reveal that it exists.
    return SiteError(404, "site_not_found", "Site not found")


def version_not_found() -> SiteError:
    return SiteError(404, "version_not_found", "Version not found")


class SiteChanged(SiteError):
    """A chat edit was made on a version that is no longer the head: someone else (another tab, a
    restore, a publish) moved the site on. 409 `site_changed`; the caller retries once on the new head.
    """

    def __init__(self, current_version_id: Any) -> None:
        super().__init__(
            409,
            "site_changed",
            "The site changed since you started this edit. Reload and try again.",
            current_version_id=str(current_version_id) if current_version_id else None,
        )
