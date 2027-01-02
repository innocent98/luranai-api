"""Slice D: how a buyer's address is normalised and hashed, and the settings that guard the pepper."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.site_builder import buyer_keys
from tests.site_builder.buyer_helpers import PEPPER, sign_in_on  # noqa: F401  (fixture)


def test_hash_differs_per_site(sign_in_on):
    one, two = uuid4(), uuid4()
    email = "ada@example.com"
    assert buyer_keys.email_hash(one, email) != buyer_keys.email_hash(two, email)
    assert buyer_keys.email_hash(one, email) == buyer_keys.email_hash(one, email)
    mailbox = buyer_keys.mailbox_hash(email)
    assert mailbox not in (buyer_keys.email_hash(one, email), buyer_keys.email_hash(two, email))
    for digest in (mailbox, buyer_keys.email_hash(one, email)):
        assert len(digest) == 64 and email not in digest


def test_only_ascii_letters_are_lowered_and_space_trimmed(sign_in_on):
    assert buyer_keys.normalise_email("  Ada.OBI@Example.COM \n") == "ada.obi@example.com"
    assert buyer_keys.normalise_email("ÀDA@example.com") == "Àda@example.com"


@pytest.mark.parametrize(
    "look_alike",
    [
        "\u212a@example.com",  # KELVIN SIGN: full lower-casing turns it into "k"
        "\u0130da@example.com",  # dotted capital I
        "ad\u0430@example.com",  # Cyrillic a
        "\uff41da@example.com",  # full-width a
    ],
)
def test_non_ascii_never_folds_into_ascii(sign_in_on, look_alike):
    kept = buyer_keys.normalise_email(look_alike)
    assert kept is not None and not kept.isascii()
    site = uuid4()
    for plain in ("k@example.com", "ida@example.com", "ada@example.com"):
        assert buyer_keys.email_hash(site, kept) != buyer_keys.email_hash(site, plain)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        5,
        ["a@example.com"],
        "",
        "   ",
        "not-an-email",
        "a b@example.com",
        "a@example.com, b@example.com",
        "<a@example.com>",
        "a\u200b@example.com",  # zero width space
        "a\ud800@example.com",  # a lone surrogate, which JSON can carry
        "a\x00@example.com",
        "x" * 250 + "@example.com",
    ],
)
def test_refused_addresses(bad):
    assert buyer_keys.normalise_email(bad) is None


def test_no_pepper_no_hash(monkeypatch):
    monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", "")
    assert buyer_keys.order_hash(uuid4(), "ada@example.com") is None


def test_order_hash(sign_in_on):
    site = uuid4()
    assert buyer_keys.order_hash(site, " Ada@Example.com ") == buyer_keys.email_hash(
        site, "ada@example.com"
    )
    assert buyer_keys.order_hash(site, None) == ""  # "looked at, there is no address"


def test_a_short_pepper_is_not_used_on_a_deployed_server(monkeypatch):
    monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", "short")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert buyer_keys.pepper() is None
    monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", PEPPER)
    assert buyer_keys.pepper() == PEPPER.encode()


def _settings(**values) -> Settings:
    base = {name: getattr(settings, name) for name in type(settings).model_fields}
    return Settings(_env_file=None, **{**base, **values})


def test_startup_refuses_sign_in_without_a_pepper():
    for environment in ("production", "staging", "anything-else"):
        for pepper in ("", "x" * 31):
            with pytest.raises(ValidationError, match="SITE_BUYER_EMAIL_PEPPER"):
                _settings(
                    ENVIRONMENT=environment,
                    SITE_SIGN_IN_ENABLED=True,
                    SITE_BUYER_EMAIL_PEPPER=pepper,
                )


def test_the_shipped_default_is_off():
    assert Settings.model_fields["SITE_SIGN_IN_ENABLED"].default is False
    assert Settings.model_fields["SITE_BUYER_EMAIL_PEPPER"].default == ""
    assert Settings.model_fields["SITE_SIGN_IN_PLATFORM_DAILY"].default == 500
