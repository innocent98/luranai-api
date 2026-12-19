"""Site Builder forms and the inbox (tenant API): `/api/v1/sites/{site_id}/collections` and `/entries`.

The owner defines forms on a site, reads what visitors sent, moves entries through a status workflow,
records orders they took by hand (for example on WhatsApp), exports and deletes their own data.

* Definitions (create/change/delete a form) are behind the Site Builder kill switch. The INBOX is not:
  a site that is already live keeps taking submissions while the switch is off, so the owner must
  still be able to read, export and delete what arrived.
* Every route is tenant-admin only: entries are customer PII.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_db
from app.api.v1.endpoints.sites import ops_rate_limit, require_site_builder_enabled
from app.db.models.site_collection import EntrySource, EntryStatus
from app.schemas.site_collection import CollectionCreate, CollectionPatch, EntryPatch, ManualEntry
from app.schemas.user import UserResponse
from app.site_builder import collections as coll
from app.site_builder import revalidate
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService

EntryStatusFilter = Literal["new", "read", "in_progress", "done", "spam", "archived"]

router = APIRouter()
_definition_gate = [Depends(require_site_builder_enabled)]


def _site(db: Session, user: UserResponse, site_id: UUID):
    return SiteService(db).get(user.tenant_id, site_id)


@router.get("/{site_id}/collections/templates")
def templates(site_id: UUID, user: UserResponse = Depends(get_current_tenant_admin)):
    """The ready-made forms the owner can start from (`POST .../collections {"template": ...}`)."""
    return {
        "data": [
            {"template": name, **{k: v for k, v in body.items() if k != "key"}, "key": body["key"]}
            for name, body in coll.TEMPLATES.items()
        ]
    }


@router.get("/{site_id}/collections")
def list_collections(
    site_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    site = _site(db, user, site_id)
    return {"data": coll.CollectionService(db).list(user.tenant_id, site.id)}


@router.post(
    "/{site_id}/collections", status_code=status.HTTP_201_CREATED, dependencies=_definition_gate
)
def create_collection(
    site_id: UUID,
    body: CollectionCreate,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    site = _site(db, user, site_id)
    data = body.model_dump(by_alias=True, exclude_none=True)
    row = coll.CollectionService(db).create(user.tenant_id, site, data)
    db.commit()
    revalidate.site_changed(db, site.id)
    return {"data": coll.collection_dict(row)}


@router.get("/{site_id}/collections/{key}")
def get_collection(
    site_id: UUID,
    key: str,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    site = _site(db, user, site_id)
    service = coll.CollectionService(db)
    row = service.get(user.tenant_id, site.id, key)
    counts = next((c for c in service.list(user.tenant_id, site.id) if c["key"] == key), None)
    return {"data": counts or coll.collection_dict(row)}


@router.patch("/{site_id}/collections/{key}", dependencies=_definition_gate)
def patch_collection(
    site_id: UUID,
    key: str,
    body: CollectionPatch,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    site = _site(db, user, site_id)
    service = coll.CollectionService(db)
    row = service.update(
        service.get(user.tenant_id, site.id, key), body.model_dump(by_alias=True, exclude_none=True)
    )
    db.commit()
    revalidate.site_changed(db, site.id)
    return {"data": coll.collection_dict(row)}


@router.delete("/{site_id}/collections/{key}")
def delete_collection(
    site_id: UUID,
    key: str,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Delete the form AND every entry sent to it (the owner's own deletion request)."""
    site = _site(db, user, site_id)
    service = coll.CollectionService(db)
    removed = service.delete(service.get(user.tenant_id, site.id, key))
    db.commit()
    revalidate.site_changed(db, site.id)
    return {"data": {"deleted": True, "entries_deleted": removed}}


# --- the inbox -----------------------------------------------------------------------------------------


@router.get("/{site_id}/entries")
def list_entries(
    site_id: UUID,
    collection: str | None = Query(None, max_length=40, description="A form's key"),
    entry_status: EntryStatusFilter | None = Query(None, alias="status"),
    limit: int = Query(coll.DEFAULT_PAGE, ge=1, le=coll.MAX_PAGE),
    cursor: str | None = Query(None, max_length=200),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Newest first, `limit` at a time; pass `next_cursor` back as `cursor` for the next page."""
    site = _site(db, user, site_id)
    service = coll.CollectionService(db)
    wanted = service.get(user.tenant_id, site.id, collection) if collection else None
    rows, next_cursor = service.list_entries(
        user.tenant_id,
        site.id,
        collection_id=wanted.id if wanted else None,
        status=EntryStatus(entry_status) if entry_status else None,
        limit=limit,
        cursor=cursor,
    )
    by_id = service.collections_by_id(user.tenant_id, site.id)
    return {
        "data": [coll.entry_dict(e, by_id[e.collection_id]) for e in rows],
        "next_cursor": next_cursor,
    }


@router.get("/{site_id}/entries/{entry_id}")
def get_entry(
    site_id: UUID,
    entry_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    site = _site(db, user, site_id)
    service = coll.CollectionService(db)
    entry = service.get_entry(user.tenant_id, site.id, entry_id)
    return {
        "data": coll.entry_dict(
            entry, service.collections_by_id(user.tenant_id, site.id)[entry.collection_id]
        )
    }


@router.patch("/{site_id}/entries/{entry_id}", dependencies=[Depends(ops_rate_limit)])
def patch_entry(
    site_id: UUID,
    entry_id: UUID,
    body: EntryPatch,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    site = _site(db, user, site_id)
    service = coll.CollectionService(db)
    entry = service.update_entry(
        service.get_entry(user.tenant_id, site.id, entry_id),
        body.model_dump(exclude_unset=True),
    )
    db.commit()
    return {
        "data": coll.entry_dict(
            entry, service.collections_by_id(user.tenant_id, site.id)[entry.collection_id]
        )
    }


@router.delete("/{site_id}/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    site_id: UUID,
    entry_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    site = _site(db, user, site_id)
    service = coll.CollectionService(db)
    service.delete_entry(service.get_entry(user.tenant_id, site.id, entry_id))
    db.commit()


@router.post(
    "/{site_id}/collections/{key}/entries",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(ops_rate_limit)],
)
def record_entry(
    site_id: UUID,
    key: str,
    body: ManualEntry,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Record an entry by hand, for example an order the owner took on WhatsApp. It is validated
    against the form like a visitor's and stored the same way (status `new`)."""
    site = _site(db, user, site_id)
    service = coll.CollectionService(db)
    collection = service.get(user.tenant_id, site.id, key)
    payload, errors = coll.validate_submission(collection.fields, body.fields)
    if errors:
        raise SiteError(
            422,
            "validation_failed",
            "Please check the fields.",
            fields=errors,
        )
    entry = service.record_manual(collection, payload, EntrySource(body.source), body.note)
    db.commit()
    return {"data": coll.entry_dict(entry, collection)}


@router.get("/{site_id}/collections/{key}/export", dependencies=[Depends(ops_rate_limit)])
def export_entries(
    site_id: UUID,
    key: str,
    fmt: Literal["csv", "json"] = Query("csv", alias="format"),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """The owner's own entries for one form, oldest first (at most 10,000). CSV cells that would be
    run as a formula by a spreadsheet are prefixed with an apostrophe."""
    site = _site(db, user, site_id)
    service = coll.CollectionService(db)
    collection = service.get(user.tenant_id, site.id, key)
    headers = {
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="{collection.key}-entries.{fmt}"',
    }
    if fmt == "json":
        return StreamingResponse(
            coll.export_json(service, collection),
            media_type="application/json",
            headers=headers,
        )
    return StreamingResponse(
        coll.export_csv(service, collection), media_type="text/csv; charset=utf-8", headers=headers
    )
