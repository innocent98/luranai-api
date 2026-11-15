"""Platform admin: reset a tenant's manual capability overrides back to its plan.

Real rows, real endpoints: overrides are created through `PUT /{tenant_id}/capabilities` (the way
the dashboard creates them) and plan changes go through the platform subscription service.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.security import create_access_token
from app.db.models.audit import AuditLog
from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole
from app.db.models.promotional_grant import PromotionalGrant
from app.services.entitlements import get_entitlements
from app.services.plan_catalog import plan_capabilities
from app.services.platform_subscription_service import PlatformSubscriptionService
from tests.entitlements.helpers import caps_of, make_tenant, make_user

BASE = "/api/v1/platform/tenants"


@pytest.fixture
def auth(super_admin_token):
    return {"Authorization": f"Bearer {super_admin_token}"}


@pytest.fixture
def plain_admin_headers(db_session):
    admin = PlatformAdmin(
        email=f"plain_{uuid4().hex[:8]}@example.com",
        hashed_password="x",
        full_name="Plain Admin",
        role=PlatformAdminRole.ADMIN,
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()
    token = create_access_token(
        subject=str(admin.id),
        additional_claims={"role": admin.role.value, "admin_type": "platform_admin"},
    )
    return {"Authorization": f"Bearer {token}"}


def _url(tenant) -> str:
    return f"{BASE}/{tenant.id}/capabilities/reset-overrides"


def _override(pg_client, auth, tenant, **values):
    """Save fields the way the Manage Companies page does: each becomes a manual override."""
    response = pg_client.put(f"{BASE}/{tenant.id}/capabilities", json=values, headers=auth)
    assert response.status_code == 200, response.text


@pytest.fixture
def lite_tenant(db_session, pg_client, auth):
    """A lite tenant with three manual overrides, all different from the lite plan."""
    tenant = make_tenant(db_session, "lite")
    _override(pg_client, auth, tenant, max_team_members=77, max_flows=88, can_use_webhooks=True)
    assert caps_of(db_session, tenant).override_flags == {
        "max_team_members": True,
        "max_flows": True,
        "can_use_webhooks": True,
    }
    return tenant


def test_clear_all_restores_plan_values_and_empties_overrides(
    pg_client, auth, db_session, lite_tenant
):
    lite = plan_capabilities("lite")

    response = pg_client.post(_url(lite_tenant), json={"fields": None}, headers=auth)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tenant_id"] == str(lite_tenant.id)
    assert sorted(body["cleared"]) == ["can_use_webhooks", "max_flows", "max_team_members"]
    assert body["override_fields"] == []
    assert body["capabilities"]["tenant_id"] == str(lite_tenant.id)
    assert body["capabilities"]["max_team_members"] == lite["max_team_members"]
    assert body["capabilities"]["max_flows"] == lite["max_flows"]
    assert body["capabilities"]["can_use_webhooks"] is lite["can_use_webhooks"]
    caps = caps_of(db_session, lite_tenant)
    assert not caps.override_flags
    assert caps.max_team_members == lite["max_team_members"]


def test_omitted_body_clears_all(pg_client, auth, db_session, lite_tenant):
    response = pg_client.post(_url(lite_tenant), headers=auth)

    assert response.status_code == 200, response.text
    assert len(response.json()["cleared"]) == 3
    assert response.json()["override_fields"] == []


def test_clear_subset_leaves_the_other_overrides(pg_client, auth, db_session, lite_tenant):
    lite = plan_capabilities("lite")

    response = pg_client.post(
        _url(lite_tenant), json={"fields": ["max_team_members", "can_use_webhooks"]}, headers=auth
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert sorted(body["cleared"]) == ["can_use_webhooks", "max_team_members"]
    assert body["override_fields"] == ["max_flows"]
    assert body["capabilities"]["max_team_members"] == lite["max_team_members"]
    assert body["capabilities"]["can_use_webhooks"] is lite["can_use_webhooks"]
    assert body["capabilities"]["max_flows"] == 88  # still the admin's value
    assert caps_of(db_session, lite_tenant).override_flags == {"max_flows": True}


def test_naming_a_field_that_is_not_overridden_clears_nothing(
    pg_client, auth, db_session, lite_tenant
):
    response = pg_client.post(
        _url(lite_tenant), json={"fields": ["max_knowledge_mb"]}, headers=auth
    )

    assert response.status_code == 200, response.text
    assert response.json()["cleared"] == []
    assert len(response.json()["override_fields"]) == 3


def test_unknown_field_is_422_naming_it_and_changes_nothing(
    pg_client, auth, db_session, lite_tenant
):
    response = pg_client.post(
        _url(lite_tenant),
        json={"fields": ["max_team_members", "not_a_field", "also_bogus"]},
        headers=auth,
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail == "Unknown capability field(s): also_bogus, not_a_field"
    assert len(caps_of(db_session, lite_tenant).override_flags) == 3


def test_unknown_tenant_is_404(pg_client, auth):
    response = pg_client.post(
        f"{BASE}/{uuid4()}/capabilities/reset-overrides", json={"fields": None}, headers=auth
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Tenant not found"


def test_tenant_without_a_capabilities_row_is_404(pg_client, auth, db_session):
    tenant = make_tenant(db_session, "lite", with_caps=False)

    response = pg_client.post(_url(tenant), json={"fields": None}, headers=auth)

    assert response.status_code == 404
    assert response.json()["detail"] == "Capabilities not found for tenant"


def test_no_token_is_401(pg_client, lite_tenant):
    assert pg_client.post(_url(lite_tenant), json={"fields": None}).status_code == 401


def test_tenant_user_token_is_rejected(pg_client, db_session, lite_tenant):
    _, headers = make_user(db_session, lite_tenant)

    assert pg_client.post(
        _url(lite_tenant), json={"fields": None}, headers=headers
    ).status_code in (
        401,
        403,
    )


def test_non_super_admin_is_403_and_nothing_changes(
    pg_client, plain_admin_headers, db_session, lite_tenant
):
    response = pg_client.post(_url(lite_tenant), json={"fields": None}, headers=plain_admin_headers)

    assert response.status_code == 403
    assert len(caps_of(db_session, lite_tenant).override_flags) == 3


def test_resetting_a_clean_tenant_is_an_idempotent_noop(pg_client, auth, db_session):
    tenant = make_tenant(db_session, "professional")
    before = caps_of(db_session, tenant).max_team_members

    for _ in range(2):
        response = pg_client.post(_url(tenant), json={"fields": None}, headers=auth)
        assert response.status_code == 200, response.text
        assert response.json()["cleared"] == []
        assert response.json()["override_fields"] == []
        assert response.json()["capabilities"]["max_team_members"] == before

    assert _audit_rows(db_session, tenant) == []


def test_second_reset_after_a_reset_clears_nothing(pg_client, auth, lite_tenant):
    assert len(pg_client.post(_url(lite_tenant), json={}, headers=auth).json()["cleared"]) == 3

    again = pg_client.post(_url(lite_tenant), json={}, headers=auth)

    assert again.status_code == 200
    assert again.json()["cleared"] == []


def test_plan_change_flows_to_a_cleared_field_but_not_to_one_still_overridden(
    pg_client, auth, db_session, lite_tenant
):
    pro = plan_capabilities("professional")
    pg_client.post(_url(lite_tenant), json={"fields": ["max_team_members"]}, headers=auth)

    PlatformSubscriptionService(db_session).override_tenant_subscription(
        lite_tenant.id,
        "professional",
        "monthly",
        "plan change after reset",
        uuid4(),
        "Test Admin",
        apply_tier_capabilities=False,  # the ordinary sync: overrides are respected
    )

    caps = caps_of(db_session, lite_tenant)
    assert caps.max_team_members == pro["max_team_members"]  # cleared: follows the plan
    assert caps.max_flows == 88  # still overridden: stays put
    assert caps.can_use_webhooks is True
    assert caps.override_flags == {"max_flows": True, "can_use_webhooks": True}


def test_before_reset_a_plan_change_did_not_flow(pg_client, auth, db_session, lite_tenant):
    """The bug being fixed: an override freezes the field against plan changes."""
    PlatformSubscriptionService(db_session).override_tenant_subscription(
        lite_tenant.id,
        "professional",
        "monthly",
        "plan change without reset",
        uuid4(),
        "Test Admin",
        apply_tier_capabilities=False,
    )

    assert caps_of(db_session, lite_tenant).max_team_members == 77


def test_active_promotional_grant_keeps_deciding_the_plan_values(
    pg_client, auth, db_session, lite_tenant
):
    pro = plan_capabilities("professional")
    db_session.add(
        PromotionalGrant(
            tenant_id=lite_tenant.id,
            campaign_code="TEST_RESET",
            granted_tier="professional",
            duration_days=30,
            grant_starts_at=datetime.now(UTC) - timedelta(days=1),
            grant_ends_at=datetime.now(UTC) + timedelta(days=29),
            previous_tier="lite",
            previous_status="active",
            status="active",
            source="admin_single",
            reason="reset-overrides test",
        )
    )
    db_session.commit()

    response = pg_client.post(_url(lite_tenant), json={"fields": None}, headers=auth)

    assert response.status_code == 200, response.text
    caps = caps_of(db_session, lite_tenant)
    assert caps.max_team_members == pro["max_team_members"]  # the granted tier, not lite
    assert caps.max_flows == pro["max_flows"]
    entitlements = get_entitlements(lite_tenant, db_session)
    assert entitlements.tier == "professional"
    assert entitlements.values["max_team_members"] == caps.max_team_members


def test_bulk_reset_keeps_an_admin_revocation_but_naming_the_field_clears_it(
    pg_client, auth, db_session
):
    tenant = make_tenant(db_session, "lite", whatsapp_override=False)  # revoked for abuse
    _override(pg_client, auth, tenant, max_flows=88)

    bulk = pg_client.post(_url(tenant), json={"fields": None}, headers=auth)

    assert bulk.status_code == 200, bulk.text
    assert bulk.json()["cleared"] == ["max_flows"]
    assert bulk.json()["override_fields"] == ["can_use_whatsapp"]
    assert bulk.json()["capabilities"]["can_use_whatsapp"] is False

    named = pg_client.post(_url(tenant), json={"fields": ["can_use_whatsapp"]}, headers=auth)

    assert named.status_code == 200, named.text
    assert named.json()["cleared"] == ["can_use_whatsapp"]
    assert named.json()["override_fields"] == []
    assert named.json()["capabilities"]["can_use_whatsapp"] is True


def _audit_rows(db, tenant):
    return (
        db.query(AuditLog)
        .filter(AuditLog.tenant_id == tenant.id, AuditLog.action == "reset_capability_overrides")
        .all()
    )


def test_a_reset_writes_one_audit_row_naming_the_cleared_fields(
    pg_client, auth, db_session, lite_tenant, super_admin_user
):
    pg_client.post(_url(lite_tenant), json={"fields": ["max_flows"]}, headers=auth)

    rows = _audit_rows(db_session, lite_tenant)

    assert len(rows) == 1
    changes = rows[0].changes
    assert changes["metadata"] == {"cleared": ["max_flows"], "scope": "fields"}
    assert changes["performed_by_type"] == "platform_admin"
    assert changes["performed_by_id"] == str(super_admin_user.id)
    assert rows[0].resource_type == "tenant_capabilities"
