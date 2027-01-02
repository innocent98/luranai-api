"""Slice D: how a buyer's address is normalised and hashed, and the settings that guard the pepper."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.site_builder import buyer_keys
from tests.site_builder.buyer_helpers import PEPPER, sign_in_on  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("sign_in_on")


def test_hash_differs_per_site():
    one, two = uuid4(), uuid4()
    email = "ada@example.com"
    assert buyer_keys.email_hash(one, email) != buyer_keys.email_hash(two, email)
    assert buyer_keys.email_hash(one, email) == buyer_keys.email_hash(one, email)
    mailbox = buyer_keys.mailbox_hash(email)
    assert mailbox not in (buyer_keys.email_hash(one, email), buyer_keys.email_hash(two, email))
    for digest in (mailbox, buyer_keys.email_hash(one, email)):
        assert len(digest) == 64 and email not in digest


def test_only_ascii_letters_are_lowered_and_space_trimmed():
    assert buyer_keys.normalise_email("  Ada.OBI@Example.COM \n") == "ada.obi@example.com"
    assert buyer_keys.normalise_email("ada@BÜcher.example") is None  # not a valid domain name


@pytest.mark.parametrize(
    "look_alike",
    [
        "ada@ex\u0430mple.com",  # Cyrillic a: a different domain, with its own account
        "ada@b\u00fccher.example",
        "ada@fa\u00df.example",  # must not become fass.example
    ],
)
def test_a_non_ascii_domain_is_kept_in_its_ascii_form(look_alike):
    """So a look-alike is shown as what it is: `xn--...`, never as the domain it imitates."""
    kept = buyer_keys.normalise_email(look_alike)
    assert kept.isascii() and kept.startswith("ada@xn--")
    assert buyer_keys.normalise_email(kept) == kept
    site = uuid4()
    for plain in ("ada@example.com", "ada@bucher.example", "ada@fass.example"):
        assert buyer_keys.email_hash(site, kept) != buyer_keys.email_hash(site, plain)
    # an order typed either way belongs to the one account
    assert buyer_keys.order_hash(site, look_alike) == buyer_keys.email_hash(site, kept)


def test_an_address_too_long_once_converted_is_refused():
    domain = ".".join(["b\u00fccher" * 5] * 5) + ".example"
    email = f"{'a' * 60}@{domain}"
    assert len(email) <= 254
    assert buyer_keys.normalise_email(email) is None


@pytest.mark.parametrize(
    "good",
    [
        "ada@example.com",
        "ada.obi+shop@mail.example.co.uk",
        "o'brien@example-shop.com",
        "a_b-c=d@r3---x.example.com",
        "ada@xn--bcher-kva.example",
    ],
)
def test_ordinary_addresses_are_mailed_as_typed(good):
    assert buyer_keys.normalise_email(good) == good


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
        "x" * 65 + "@example.com",
        # cannot be delivered
        "a@example..com",
        "a@.example.com",
        "a@example.com.",
        "a@-example.com",
        "a@example-.com",
        "a@exa_mple.com",
        "a@" + "x" * 64 + ".com",
        "a@192.168.10.11",
        "a..b@example.com",
        ".a@example.com",
        "a.@example.com",
        # the local part must be ASCII: not every mail server takes anything else
        "\u212a@example.com",  # KELVIN SIGN: full lower-casing turns it into "k"
        "\u0130da@example.com",  # dotted capital I
        "ad\u0430@example.com",  # Cyrillic a
        "\uff41da@example.com",  # full-width a
        "ada@\u212a.example",
    ],
)
def test_refused_addresses(bad):
    assert buyer_keys.normalise_email(bad) is None


def test_no_pepper_no_hash(monkeypatch):
    monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", "")
    assert buyer_keys.order_hash(uuid4(), "ada@example.com") is None


def test_order_hash():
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


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("ada+news@example.com", "ada@example.com"),
        ("ada@gmail.com", "a.d.a+x@googlemail.com"),
    ],
)
def test_one_mailbox_for_the_send_limits(one, other):
    assert buyer_keys.mailbox_hash(one) == buyer_keys.mailbox_hash(other)
    site = uuid4()
    assert buyer_keys.email_hash(site, one) != buyer_keys.email_hash(site, other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("a.da@example.com", "ada@example.com"),  # dots are ignored by Gmail only
        ("+one@example.com", "+two@example.com"),
        ("ada@gmail.com", "ada@example.com"),
    ],
)
def test_different_mailboxes(one, other):
    assert buyer_keys.mailbox_hash(one) != buyer_keys.mailbox_hash(other)
