"""Make the forms a published bundle draws able to receive entries.

A visitor's submission goes to `POST /public/sites/{id}/collections/{key}/entries`, which answers 404
unless the site has an ACTIVE `site_collections` row with that key. A legacy (SiteSpec) site gets its
rows from the setup wizard; a chat-built bundle has no wizard, so publishing creates them here, one
per distinct `<luran-form name>`, from what the renderer will draw (`bundle/forms.py`).

Rules (the review should start here):

* Run at PUBLISH only, inside the publish transaction and under the site's row lock. A draft never gets
  a collection, and the public endpoint refuses a site that is not serving, so a preview takes nothing.
* Idempotent and additive. A second publish finds the rows and changes nothing that is already right.
  A form that leaves a later version keeps its collection (it may hold entries); a collection is never
  deleted and a stored entry is never touched.
* Fields follow the form on the page: what the visitor sees is accepted and nothing else. What the
  owner tuned on a field that is still on the page (label, required, length) is kept; choices follow
  the page. A field that leaves the page is dropped, unless entries exist: then its definition stays
  (optional), so the inbox and the CSV export keep that column.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.site import Site
from app.db.models.site_collection import CollectionStatus, SiteCollection, SiteEntry
from app.site_builder.bundle.forms import FormUse
from app.site_builder.collections import (
    MAX_COLLECTIONS_PER_SITE,
    CollectionService,
    normalise_fields,
)
from app.site_builder.errors import SiteError

DEFAULT_SUCCESS = "Thank you. We will be in touch."  # what the renderer shows when none is given
DEFAULT_SUBMIT = "Send"


def _title(key: str) -> str:
    return key.replace("-", " ").strip().capitalize() or "Contact us"


def _merged_fields(
    stored: list[dict[str, Any]], drawn: tuple[dict[str, Any], ...], has_entries: bool
) -> list[dict[str, Any]]:
    by_name = {f["name"]: f for f in stored}
    out: list[dict[str, Any]] = []
    for field in drawn:
        old = by_name.get(field["name"])
        if old is not None and old["type"] == field["type"]:
            kept = dict(old)
            if field["type"] == "select":
                kept["choices"] = list(field["choices"])
            out.append(kept)
        else:
            out.append(dict(field))
    if has_entries:
        drawn_names = {f["name"] for f in drawn}
        out.extend({**old, "required": False} for old in stored if old["name"] not in drawn_names)
    return normalise_fields(out)


def provision_bundle_forms(
    db: Session, tenant_id: UUID, site: Site, forms: list[FormUse]
) -> list[str]:
    """Ensure one active collection per form. Returns the keys that were created or changed.
    Flushes, never commits: the caller (publish) owns the transaction."""
    if not forms:
        return []
    rows = {
        row.key: row
        for row in db.execute(
            select(SiteCollection).where(
                SiteCollection.tenant_id == tenant_id, SiteCollection.site_id == site.id
            )
        ).scalars()
    }
    missing = [f for f in forms if f.key not in rows]
    if len(rows) + len(missing) > MAX_COLLECTIONS_PER_SITE:
        raise SiteError(
            409,
            "collection_limit",
            f"A site can have at most {MAX_COLLECTIONS_PER_SITE} forms, and this one would have "
            f"{len(rows) + len(missing)}. Remove a form from the pages, or delete a form you no "
            "longer use from the forms list.",
        )
    service = CollectionService(db)
    touched: list[str] = []
    for form in forms:
        row = rows.get(form.key)
        if row is None:
            service.create(
                tenant_id,
                site,
                {
                    "key": form.key,
                    "title": _title(form.key),
                    "submit_label": form.submit or DEFAULT_SUBMIT,
                    "success_message": form.success or DEFAULT_SUCCESS,
                    "fields": list(form.fields),
                },
            )
            touched.append(form.key)
            continue
        changed = False
        if row.status != CollectionStatus.ACTIVE:
            row.status = CollectionStatus.ACTIVE  # the page draws it, so it must accept entries
            changed = True
        has_entries = (
            db.execute(
                select(func.count()).select_from(SiteEntry).where(SiteEntry.collection_id == row.id)
            ).scalar_one()
            > 0
        )
        fields = _merged_fields(row.fields, form.fields, has_entries)
        if fields != row.fields:
            row.fields = fields
            changed = True
        # The page's own wording wins when it gives one (an edit in chat must show); when it gives
        # none, what the owner set in the forms list stays.
        for column, wanted in (("submit_label", form.submit), ("success_message", form.success)):
            if wanted and getattr(row, column) != wanted:
                setattr(row, column, wanted)
                changed = True
        if changed:
            touched.append(form.key)
    db.flush()
    if touched:
        logger.info("site {}: forms provisioned at publish: {}", site.id, ",".join(touched))
    return touched
