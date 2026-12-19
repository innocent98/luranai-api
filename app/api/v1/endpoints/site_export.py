"""Owner content export: `GET /api/v1/sites/{site_id}/export?format=zip|json`.

The owner's own words, offerings and photo list (see `app/site_builder/content_export.py`). Not behind
the Site Builder kill switch: people can always take their content out. Refused once a lapsed plan's
grace period is over (`403 export_unavailable`).
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_db
from app.api.v1.endpoints.sites import ops_rate_limit
from app.schemas.user import UserResponse
from app.site_builder import content_export
from app.site_builder.service import SiteService

router = APIRouter()


@router.get("/{site_id}/export", dependencies=[Depends(ops_rate_limit)])
def export_site_content(
    site_id: UUID,
    fmt: Literal["zip", "json"] = Query("zip", alias="format"),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    site = SiteService(db).get(user.tenant_id, site_id)
    content_export.check_available(db, site)
    document = content_export.build(db, site)
    headers = {
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="{site.slug}-content.{fmt}"',
    }
    if fmt == "json":
        return JSONResponse(document, headers=headers)
    return Response(content_export.to_zip(document), media_type="application/zip", headers=headers)
