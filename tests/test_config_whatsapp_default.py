"""WHATSAPP_ENABLED is on by default, and stays the global kill switch.

The `True` default only takes effect where a sidecar is configured, so local dev and CI (no sidecar)
behave exactly as they did while the default was off. An explicit value always wins.
"""

import pytest

from app.core.config import Settings

SIDECAR_ENV = {
    "WHATSAPP_SIDECAR_URL": "http://sidecar.invalid:3000",
    "WHATSAPP_SIDECAR_TOKEN": "test-token-not-a-secret",
}


@pytest.fixture
def clean_env(monkeypatch):
    for name in ("WHATSAPP_ENABLED", "WHATSAPP_SIDECAR_URL", "WHATSAPP_SIDECAR_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def build() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


def test_field_default_is_true():
    assert Settings.model_fields["WHATSAPP_ENABLED"].default is True


def test_unset_with_a_sidecar_configured_is_on(clean_env):
    for name, value in SIDECAR_ENV.items():
        clean_env.setenv(name, value)
    assert build().WHATSAPP_ENABLED is True


def test_unset_without_a_sidecar_stays_off(clean_env):
    assert build().WHATSAPP_ENABLED is False


@pytest.mark.parametrize("missing", ["WHATSAPP_SIDECAR_URL", "WHATSAPP_SIDECAR_TOKEN"])
def test_unset_with_half_a_sidecar_stays_off(clean_env, missing):
    for name, value in SIDECAR_ENV.items():
        if name != missing:
            clean_env.setenv(name, value)
    assert build().WHATSAPP_ENABLED is False


def test_explicit_false_is_the_kill_switch_even_with_a_sidecar(clean_env):
    for name, value in SIDECAR_ENV.items():
        clean_env.setenv(name, value)
    clean_env.setenv("WHATSAPP_ENABLED", "false")
    assert build().WHATSAPP_ENABLED is False


def test_explicit_true_is_honoured_without_a_sidecar(clean_env):
    clean_env.setenv("WHATSAPP_ENABLED", "true")
    assert build().WHATSAPP_ENABLED is True
