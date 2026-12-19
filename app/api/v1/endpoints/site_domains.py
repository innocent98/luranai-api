"""Site Builder custom domains (tenant API): `/api/v1/sites/{site_id}/domains`.

Reads are open to any staff role of the tenant; writes need a tenant admin and a plan that includes
custom domains (`custom_domain`). Every query is scoped to the caller's tenant: another tenant's site
or domain answers 404 exactly like a missing one. Errors use the module's flat `{code, message[, ...]}`
body (`SiteError`). The state machine and its safety rules are in `app/site_builder/domains.py`.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_current_user, get_db
from app.api.v1.endpoints.sites import require_site_builder_enabled
from app.schemas.site_domain import DomainCreate
from app.schemas.user import UserResponse
from app.services.entitlements import get_entitlements_for_tenant_id
from app.site_builder import account_state, domains
from app.site_builder.errors import SiteError, site_not_found
from app.site_builder.service import SiteService
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    site_domain_add_rate_limiter,
    site_domain_check_rate_limiter,
)

router = APIRouter(dependencies=[Depends(require_site_builder_enabled)])


def _limited(limiter, noun: str):
    async def dependency(user: UserResponse = Depends(get_current_tenant_admin)) -> None:
        try:
            await enforce_identifier_limit_nonblocking(limiter, f"user:{user.id}")
        except HTTPException as exc:
            if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
                raise
            raise SiteError(
                429,
                "rate_limited",
                f"Too many {noun} requests. Try again later.",
                headers={"Retry-After": str(limiter.window_seconds)},
                retry_after_seconds=limiter.window_seconds,
            ) from exc

    return dependency


add_rate_limit = _limited(site_domain_add_rate_limiter, "domain")
check_rate_limit = _limited(site_domain_check_rate_limiter, "domain check")


def _actor(user: UserResponse) -> domains.Actor:
    return domains.Actor("tenant_admin", user.id, user.email)


def _entitlements(db: Session, user: UserResponse):
    entitlements = get_entitlements_for_tenant_id(db, user.tenant_id)
    if entitlements is None:
        raise site_not_found()
    return entitlements


@router.get("/{site_id}/domains")
def list_domains(
    site_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
):
    SiteService(db).get(user.tenant_id, site_id)
    rows = domains.DomainService(db).list(user.tenant_id, site_id)
    return {"data": [domains.view(r) for r in rows]}


@router.post(
    "/{site_id}/domains",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(add_rate_limit)],
)
def add_domain(
    site_id: UUID,
    body: DomainCreate,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    entitlements = _entitlements(db, user)
    account_state.require_active(db, user.tenant_id, user.id)
    site = SiteService(db).get(user.tenant_id, site_id)
    row = domains.DomainService(db).add(
        user.tenant_id, site, body.hostname, entitlements, _actor(user)
    )
    return {"data": domains.view(row)}


@router.get("/{site_id}/domains/{domain_id}")
def get_domain(
    site_id: UUID,
    domain_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
):
    SiteService(db).get(user.tenant_id, site_id)
    return {"data": domains.view(domains.DomainService(db).get(user.tenant_id, site_id, domain_id))}


@router.post("/{site_id}/domains/{domain_id}/check", dependencies=[Depends(check_rate_limit)])
def check_domain(
    site_id: UUID,
    domain_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Look at the DNS now and move the domain as far along as it can go."""
    account_state.require_active(db, user.tenant_id, user.id)
    SiteService(db).get(user.tenant_id, site_id)
    row = domains.DomainService(db).check(user.tenant_id, site_id, domain_id, _actor(user))
    return {"data": domains.view(row)}


@router.post("/{site_id}/domains/{domain_id}/primary")
def make_primary(
    site_id: UUID,
    domain_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Make this working domain the site's main address; the others redirect to it."""
    SiteService(db).get(user.tenant_id, site_id)
    row = domains.DomainService(db).make_primary(user.tenant_id, site_id, domain_id, _actor(user))
    return {"data": domains.view(row)}


@router.delete("/{site_id}/domains/{domain_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_domain(
    site_id: UUID,
    domain_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    SiteService(db).get(user.tenant_id, site_id)
    domains.DomainService(db).remove(user.tenant_id, site_id, domain_id, _actor(user))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
