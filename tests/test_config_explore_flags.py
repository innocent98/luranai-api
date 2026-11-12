"""EXPLORE_EVENTS_ENABLED is a kill switch: on by default, an explicit false turns it off."""

import pytest

from app.core.config import Settings


def build() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


def test_events_flag_defaults_on_in_code():
    assert Settings.model_fields["EXPLORE_EVENTS_ENABLED"].default is True


def test_unset_env_builds_settings_with_the_flag_on(monkeypatch):
    monkeypatch.delenv("EXPLORE_EVENTS_ENABLED", raising=False)
    assert build().EXPLORE_EVENTS_ENABLED is True


@pytest.mark.parametrize("value", ["false", "0"])
def test_explicit_false_turns_the_flag_off(monkeypatch, value):
    monkeypatch.setenv("EXPLORE_EVENTS_ENABLED", value)
    assert build().EXPLORE_EVENTS_ENABLED is False
