"""Switches for the buyer sign-in tests. The pepper is an obvious placeholder."""

import pytest

from app.core.config import settings

PEPPER = "test-pepper-placeholder-0123456789abcdef"


@pytest.fixture
def sign_in_on(monkeypatch):
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", True)
    monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", PEPPER)
