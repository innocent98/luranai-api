"""EXPLORE_EVENTS_ENABLED and EXPLORE_INTERACTIONS_ENABLED are kill switches: on by default, an explicit false turns them off."""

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


def test_interactions_flag_defaults_on_in_code():
    assert Settings.model_fields["EXPLORE_INTERACTIONS_ENABLED"].default is True


def test_unset_env_builds_settings_with_the_interactions_flag_on(monkeypatch):
    monkeypatch.delenv("EXPLORE_INTERACTIONS_ENABLED", raising=False)
    assert build().EXPLORE_INTERACTIONS_ENABLED is True


@pytest.mark.parametrize("value", ["false", "0"])
def test_explicit_false_turns_the_interactions_flag_off(monkeypatch, value):
    monkeypatch.setenv("EXPLORE_INTERACTIONS_ENABLED", value)
    assert build().EXPLORE_INTERACTIONS_ENABLED is False
