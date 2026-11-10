"""Knowledge Writer ships dark: the kill switch defaults OFF."""

from app.core.config import Settings


def test_default_is_off():
    assert Settings.model_fields["KB_WRITER_ENABLED"].default is False


def test_unset_env_builds_a_disabled_writer(monkeypatch):
    monkeypatch.delenv("KB_WRITER_ENABLED", raising=False)
    assert Settings(_env_file=None).KB_WRITER_ENABLED is False  # type: ignore[call-arg]


def test_refund_budget_default():
    assert Settings.model_fields["KB_WRITER_MAX_REFUNDS_PER_DAY"].default == 20


def test_pricing_update_rejects_a_negative_cap_like_the_tenant_schema():
    import pytest
    from pydantic import ValidationError

    from app.schemas.pricing import PricingPlanCapabilitiesUpdate

    with pytest.raises(ValidationError):
        PricingPlanCapabilitiesUpdate(max_kb_writer_turns_per_month=-1)
    assert PricingPlanCapabilitiesUpdate(max_kb_writer_turns_per_month=0)  # zero is allowed
    assert PricingPlanCapabilitiesUpdate(max_kb_writer_turns_per_month=None)  # unlimited
