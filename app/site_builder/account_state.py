"""Who may publish: the account-state gate.

Audit (B5, 2026-12-19). Every way a user row comes to exist, and whether it can publish:

| Path | Active at birth? | Can reach publish? |
|---|---|---|
| Company registration (`company_registration_service`) | NO: `is_active=False` until the e-mail link is used; login refuses until then | yes, once verified |
| Team invite (`user_management_service.invite_user`) | yes, the temporary password goes to the invited address | not directly: only `SUPPORT_AGENT` / `VIEWER` can be invited and publishing needs `TENANT_ADMIN`. BUT a tenant admin can promote an invited agent: `UserUpdate` exposes `role` and `is_active`, so the invited address can become a `TENANT_ADMIN` and publish. That is a legitimate delegation (the admin chose to), not a gap; every publish still passes the same gates |
| `AuthService.create_user` | yes | not reachable: nothing in `app/` calls it (tests and the live-capture fake only) |
| E-mail change | n/a | no endpoint changes a user's e-mail (`UserUpdate` has no `email`) |
| Deactivated (`is_active=False`) | n/a | `get_current_user` answers 403 on every call |
| Deletion pending or in grace | n/a | `get_current_user` answers 403 `account_pending_deletion` |

So the existing request guards already keep an unverified, deactivated or deleting USER out. The
gap this module closes is the TENANT: a suspended or deactivated tenant's still-signed-in admin could
publish (the public API stops SERVING such a site, but the owner could still flip drafts live and
queue AI jobs). `require_active` is called at publish and answers one stable error.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.tenant import Tenant, TenantStatus
from app.db.models.user import DeletionStatus, User
from app.site_builder.errors import SiteError


def require_active(db: Session, tenant_id: UUID, user_id: UUID | None = None) -> None:
    """Raise 403 `account_not_active` unless the tenant is active and (when given) the user is
    active, verified (`is_active` is the verified flag) and not being deleted."""
    status = db.execute(select(Tenant.status).where(Tenant.id == tenant_id)).scalar_one_or_none()
    if status != TenantStatus.ACTIVE:
        raise SiteError(
            403,
            "account_not_active",
            "This account is not active, so sites cannot be published. Contact support.",
        )
    if user_id is None:
        return
    row = db.execute(select(User.is_active, User.deletion_status).where(User.id == user_id)).first()
    if row is None or not row.is_active or row.deletion_status != DeletionStatus.ACTIVE:
        raise SiteError(
            403,
            "account_not_active",
            "This account is not active, so sites cannot be published. Contact support.",
        )
