"""Every writer of tenant_capabilities carries the new gates (one apply_plan_to_capabilities)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.db.models.subscription_plan import SubscriptionPlan
from app.db.models.tenant import TenantCapabilities
from app.schemas.tenant import TenantCapabilitiesUpdate
from app.services.entitlements import plan_capabilities
from app.services.plan_service import PlanService
from app.services.platform_subscription_service import PlatformSubscriptionService
from app.services.promotional_grant_service import PromotionalGrantService
from app.services.subscription_service import SubscriptionService
from app.services.tenant_service import TenantService
from tests.entitlements.helpers import caps_of, make_tenant

GATES = (
    "can_use_sales_close",
    "can_use_crm_notifications",
    "can_use_screen_recording",
    "can_export_ratings",
)


def _forced_sync(db, tenant, tier):
    PlatformSubscriptionService(db)._update_capabilities_with_overrides(
        tenant.id, tier, respect_overrides=False
    )


def _set_plan_whatsapp(db, tier, value):
    db.query(SubscriptionPlan).filter_by(tier=tier).update({"can_use_whatsapp": value})
    db.commit()


def _gates(db, tenant):
    caps = caps_of(db, tenant)
    return tuple(getattr(caps, g) for g in GATES), caps.max_whatsapp_numbers


def test_new_tenants_start_from_the_trial_plan(db_session):
    from app.schemas.tenant import TenantCreate

    created = TenantService(db_session).create_tenant(
        TenantCreate(name=f"trialco_{uuid4().hex[:8]}", display_name="Trial Co")
    )
    caps = db_session.query(TenantCapabilities).filter_by(tenant_id=created.id).one()
    assert tuple(getattr(caps, g) for g in GATES) == (True, True, True, True)
    assert caps.max_whatsapp_numbers == 1
    assert caps.can_use_whatsapp is True  # plan-driven since wa30: the trial plan includes it
    assert not caps.override_flags


def test_upgrade_and_downgrade_move_the_gates(db_session):
    tenant = make_tenant(db_session, "lite")
    assert _gates(db_session, tenant) == ((False, False, False, False), 1)
    SubscriptionService(db_session).upgrade_subscription(tenant.id, "professional")
    assert _gates(db_session, tenant) == ((True, True, True, True), 2)
    SubscriptionService(db_session)._update_capabilities_for_tier(tenant.id, "lite")
    assert _gates(db_session, tenant) == ((False, False, False, False), 1)


def test_new_tenant_capabilities_copy_the_whatsapp_flag_from_every_plan(db_session):
    from app.services.entitlements import new_tenant_capabilities

    for tier in ("trial", "lite", "professional", "growth", "enterprise"):
        assert new_tenant_capabilities(db_session, uuid4(), tier).can_use_whatsapp is True, tier


def test_a_routine_tier_sync_keeps_a_whatsapp_override_either_way(db_session):
    for admin_value in (False, True):
        tenant = make_tenant(db_session, "lite")
        TenantService(db_session).update_capabilities(
            tenant.id, TenantCapabilitiesUpdate(can_use_whatsapp=admin_value)
        )
        assert caps_of(db_session, tenant).override_flags == {"can_use_whatsapp": True}
        SubscriptionService(db_session).upgrade_subscription(tenant.id, "professional")
        caps = caps_of(db_session, tenant)
        assert caps.can_use_whatsapp is admin_value
        assert caps.override_flags == {"can_use_whatsapp": True}


def test_a_forced_sync_resets_an_admin_grant_like_any_other_field(db_session):
    tenant = make_tenant(db_session, "lite")
    _set_plan_whatsapp(db_session, "lite", False)
    TenantService(db_session).update_capabilities(
        tenant.id, TenantCapabilitiesUpdate(can_use_whatsapp=True, can_export_ratings=True)
    )
    assert caps_of(db_session, tenant).can_use_whatsapp is True
    _forced_sync(db_session, tenant, "lite")
    caps = caps_of(db_session, tenant)
    assert caps.can_use_whatsapp is False  # the plan value: an admin TRUE does not survive
    assert "can_use_whatsapp" not in (caps.override_flags or {})
    assert "can_export_ratings" not in (caps.override_flags or {})


def test_a_tenant_without_a_revocation_gets_the_plan_value_from_a_forced_sync(db_session):
    tenant = make_tenant(db_session, "lite")
    caps = caps_of(db_session, tenant)
    caps.can_use_whatsapp = False  # stale stored value, no override recorded
    db_session.commit()
    _forced_sync(db_session, tenant, "professional")
    caps = caps_of(db_session, tenant)
    assert caps.can_use_whatsapp is True
    assert not caps.override_flags


def test_a_revocation_survives_a_forced_downgrade(db_session):
    tenant = make_tenant(db_session, "growth", whatsapp_override=False)
    SubscriptionService(db_session)._update_capabilities_for_tier(
        tenant.id, "professional", respect_overrides=False
    )
    caps = caps_of(db_session, tenant)
    assert caps.can_use_whatsapp is False
    assert caps.override_flags == {"can_use_whatsapp": True}
    assert caps.max_whatsapp_numbers == 2  # every other field still follows the plan


def test_a_revocation_survives_a_platform_tier_override(db_session):
    tenant = make_tenant(db_session, "lite", whatsapp_override=False)
    PlatformSubscriptionService(db_session)._update_capabilities_with_overrides(
        tenant.id, "growth", respect_overrides=False
    )
    caps = caps_of(db_session, tenant)
    assert caps.can_use_whatsapp is False
    assert caps.override_flags == {"can_use_whatsapp": True}
    assert caps.max_whatsapp_numbers == 5


def test_a_revocation_survives_promo_grant_start_expiry_and_revoke(db_session):
    service = PromotionalGrantService(db_session)
    for end_by in ("expiry", "revoke"):
        tenant = make_tenant(db_session, "lite", whatsapp_override=False)
        grant = service.create_grant(
            tenant_id=tenant.id,
            campaign_code=f"WA-REVOKE-{end_by}",
            campaign_name="t",
            granted_tier="professional",
            duration_days=30,
            source="admin_single",
            granted_by_admin_id=None,
            granted_by_admin_name="test",
            reason="a revoked tenant stays revoked",
        )
        caps = caps_of(db_session, tenant)
        assert caps.can_use_whatsapp is False, "grant start"
        assert caps.override_flags == {"can_use_whatsapp": True}
        assert caps.max_whatsapp_numbers == 2
        if end_by == "expiry":
            grant.grant_ends_at = datetime.now(UTC) - timedelta(minutes=1)
            db_session.commit()
            assert grant.id in service.expire_grants_due()
        else:
            service.revoke_grant(
                grant_id=grant.id, reason="back to the paid tier", admin_id=None, admin_name="test"
            )
        caps = caps_of(db_session, tenant)
        assert caps.can_use_whatsapp is False, end_by
        assert caps.override_flags == {"can_use_whatsapp": True}
        assert caps.max_whatsapp_numbers == 1


def test_apply_plan_keeps_the_revocation_but_clears_other_flags(db_session):
    from app.services.entitlements import REVOCATION_FIELDS, apply_plan_to_capabilities

    assert REVOCATION_FIELDS == frozenset({"can_use_whatsapp"})
    tenant = make_tenant(db_session, "lite", whatsapp_override=False)
    caps = caps_of(db_session, tenant)
    caps.can_export_ratings = True
    caps.override_flags = {"can_use_whatsapp": True, "can_export_ratings": True}
    db_session.commit()
    written = apply_plan_to_capabilities(
        caps, plan_capabilities("professional"), respect_overrides=False
    )
    db_session.commit()
    caps = caps_of(db_session, tenant)
    assert "can_use_whatsapp" not in written
    assert caps.can_use_whatsapp is False
    assert caps.override_flags == {"can_use_whatsapp": True}


def test_upgrade_to_enterprise_stores_unlimited_as_null(db_session):
    tenant = make_tenant(db_session, "growth")
    SubscriptionService(db_session).upgrade_subscription(tenant.id, "enterprise")
    caps = caps_of(db_session, tenant)
    assert caps.max_whatsapp_numbers is None and caps.max_knowledge_mb is None
    assert caps.max_automation_actions is None


# Knowledge Writer monthly turn cap per plan, written out by hand (Enterprise is unlimited = NULL).
KB_WRITER_TURNS = {"trial": 40, "lite": 100, "professional": 300, "growth": 600, "enterprise": None}


def test_kb_writer_cap_syncs_from_plan(db_session):
    for tier, cap in KB_WRITER_TURNS.items():
        tenant = make_tenant(db_session, tier)
        assert caps_of(db_session, tenant).max_kb_writer_turns_per_month == cap, tier

    tenant = make_tenant(db_session, "lite")
    SubscriptionService(db_session).upgrade_subscription(tenant.id, "professional")
    assert caps_of(db_session, tenant).max_kb_writer_turns_per_month == 300
    SubscriptionService(db_session).upgrade_subscription(tenant.id, "enterprise")
    assert caps_of(db_session, tenant).max_kb_writer_turns_per_month is None

    # a plan edit reaches the tenant on the next forced sync, and an admin override survives a
    # routine sync (it is flagged) like every other capability
    other = make_tenant(db_session, "lite")
    PlanService(db_session).update_plan("lite", capabilities={"max_kb_writer_turns_per_month": 150})
    _forced_sync(db_session, other, "lite")
    assert caps_of(db_session, other).max_kb_writer_turns_per_month == 150
    TenantService(db_session).update_capabilities(
        other.id, TenantCapabilitiesUpdate(max_kb_writer_turns_per_month=7)
    )
    assert caps_of(db_session, other).max_kb_writer_turns_per_month == 7
    assert "max_kb_writer_turns_per_month" in caps_of(db_session, other).override_flags


def test_negative_kb_writer_cap_rejected(db_session):
    with pytest.raises(ValueError, match="cannot be negative"):
        PlanService(db_session).update_plan(
            "lite", capabilities={"max_kb_writer_turns_per_month": -1}
        )
    with pytest.raises(ValueError):  # the tenant-level schema refuses it too (ge=0)
        TenantCapabilitiesUpdate(max_kb_writer_turns_per_month=-1)


def test_upgrade_keeps_a_manual_override_and_downgrade_clears_it(db_session):
    tenant = make_tenant(db_session, "lite")
    TenantService(db_session).update_capabilities(
        tenant.id, TenantCapabilitiesUpdate(can_use_sales_close=True)
    )
    assert caps_of(db_session, tenant).override_flags == {"can_use_sales_close": True}
    SubscriptionService(db_session).upgrade_subscription(tenant.id, "professional")
    assert caps_of(db_session, tenant).can_use_sales_close is True
    SubscriptionService(db_session)._update_capabilities_for_tier(tenant.id, "lite")
    caps = caps_of(db_session, tenant)
    assert caps.can_use_sales_close is False and "can_use_sales_close" not in (
        caps.override_flags or {}
    )


def test_platform_override_and_promo_grant_apply_the_gates(db_session):
    tenant = make_tenant(db_session, "lite")
    PlatformSubscriptionService(db_session)._update_capabilities_with_overrides(
        tenant.id, "growth", respect_overrides=False
    )
    assert _gates(db_session, tenant) == ((True, True, True, True), 5)
    PlatformSubscriptionService(db_session)._update_capabilities_with_overrides(
        tenant.id, "lite", respect_overrides=False
    )
    grant = PromotionalGrantService(db_session).create_grant(
        tenant_id=tenant.id,
        campaign_code="ENT-SYNC",
        campaign_name="t",
        granted_tier="professional",
        duration_days=30,
        source="admin_single",
        granted_by_admin_id=None,
        granted_by_admin_name="test",
        reason="tier sync carries the gates",
    )
    assert _gates(db_session, tenant) == ((True, True, True, True), 2)
    PromotionalGrantService(db_session).revoke_grant(
        grant_id=grant.id, reason="back to the paid tier", admin_id=None, admin_name="test"
    )
    assert _gates(db_session, tenant) == ((False, False, False, False), 1)


def test_platform_admin_capability_edit_is_an_override(db_session):
    tenant = make_tenant(db_session, "lite")
    TenantService(db_session).update_capabilities(
        tenant.id, TenantCapabilitiesUpdate(can_export_ratings=True, max_whatsapp_numbers=None)
    )
    caps = caps_of(db_session, tenant)
    assert caps.can_export_ratings is True and caps.max_whatsapp_numbers is None
    assert set(caps.override_flags) == {"can_export_ratings", "max_whatsapp_numbers"}


def test_plan_editor_accepts_the_new_capabilities_and_rejects_junk(db_session):
    service = PlanService(db_session)
    plan = service.update_plan(
        "lite", capabilities={"can_use_sales_close": True, "max_whatsapp_numbers": 3}
    )
    assert plan.can_use_sales_close is True and plan.max_whatsapp_numbers == 3
    service.update_plan("lite", capabilities={"max_whatsapp_numbers": None})
    assert (
        db_session.query(SubscriptionPlan).filter_by(tier="lite").one().max_whatsapp_numbers is None
    )
    with pytest.raises(ValueError, match="Unknown plan capability"):
        service.update_plan("lite", capabilities={"can_do_anything": True})
    with pytest.raises(ValueError, match="true or false"):
        service.update_plan("lite", capabilities={"can_export_ratings": "yes"})
    with pytest.raises(ValueError, match="cannot be negative"):
        service.update_plan("lite", capabilities={"max_audits_per_month": -1})
    with pytest.raises(ValueError, match="must be positive"):
        service.update_plan("lite", capabilities={"max_response_tokens": 0})


def test_a_plan_edit_reaches_tenants_through_the_resolver(db_session):
    from app.services.entitlements import get_entitlements

    tenant = make_tenant(db_session, "lite")
    assert get_entitlements(tenant, db_session).enabled("ratings_export") is False
    PlanService(db_session).update_plan("lite", capabilities={"can_export_ratings": True})
    assert get_entitlements(tenant, db_session).enabled("ratings_export") is True
