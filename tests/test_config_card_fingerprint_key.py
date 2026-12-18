"""CARD_FINGERPRINT_KEY is required wherever real payments can happen (fail fast at startup)."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

KEY = "k" * 32


def build(monkeypatch, environment, key=None) -> Settings:
    monkeypatch.setenv("ENVIRONMENT", environment)
    if key is None:
        monkeypatch.delenv("CARD_FINGERPRINT_KEY", raising=False)
    else:
        monkeypatch.setenv("CARD_FINGERPRINT_KEY", key)
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.parametrize("environment", ["production", "staging", "Production", "anything-else"])
def test_blank_key_fails_at_startup_outside_dev_and_test(monkeypatch, environment):
    with pytest.raises(ValidationError, match="CARD_FINGERPRINT_KEY must be set"):
        build(monkeypatch, environment)


def test_a_short_key_is_refused(monkeypatch):
    with pytest.raises(ValidationError, match="at least 32 characters"):
        build(monkeypatch, "production", "short")


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_a_proper_key_starts(monkeypatch, environment):
    assert build(monkeypatch, environment, KEY).CARD_FINGERPRINT_KEY == KEY


@pytest.mark.parametrize("environment", ["test", "development", "dev", "local", "ci"])
def test_dev_and_test_may_derive_the_key(monkeypatch, environment):
    assert build(monkeypatch, environment).CARD_FINGERPRINT_KEY == ""
