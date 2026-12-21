"""The form intake refuses what is plainly a card number or its security code (Opus round 3, H3):
a look-alike payment form on a customer site must not be able to deliver cards to the site's inbox.
Card numbers are built here from a prefix and the Luhn check digit; none is written out."""

import pytest

from app.site_builder import collections as coll

FIELDS = [
    {"name": "name", "type": "text", "label": "Your name", "required": True},
    {"name": "phone", "type": "phone", "label": "Phone", "required": False},
    {"name": "message", "type": "textarea", "label": "Message", "required": False},
    {"name": "ref", "type": "text", "label": "Order reference", "required": False},
    {"name": "qty", "type": "number", "label": "Quantity", "required": False},
    {"name": "mail", "type": "email", "label": "Email", "required": False},
    {"name": "code", "type": "text", "label": "Security code", "required": False},
    {"name": "cvv", "type": "number", "label": "x", "required": False},
]


def with_check_digit(prefix: str) -> str:
    """`prefix` plus the digit that makes it pass the Luhn check."""
    for digit in "0123456789":
        if coll._luhn(prefix + digit):
            return prefix + digit
    raise AssertionError


def failing_luhn(prefix: str) -> str:
    good = with_check_digit(prefix)
    return prefix + str((int(good[-1]) + 1) % 10)


def found(**payload) -> list[str]:
    return coll.card_details_in(FIELDS, payload)


CARD = with_check_digit("4" + "24242424242424")  # 16 digits
AMEX = with_check_digit("37" + "8282246310005"[:12])  # 15 digits
LONG = with_check_digit("6" + "01111111111111111"[:17])  # 19 digits
TWELVE = with_check_digit("5" + "0000000000")  # 12 digits


def spaced(number: str, sizes=(4, 4, 4, 4, 3)) -> str:
    parts, at = [], 0
    for size in sizes:
        if at >= len(number):
            break
        parts.append(number[at : at + size])
        at += size
    return " ".join(parts)


@pytest.mark.parametrize(
    "value",
    [
        CARD,
        spaced(CARD),
        "-".join(spaced(CARD).split()),
        f"my card is {CARD} thanks",
        AMEX,
        f"{AMEX[:4]} {AMEX[4:10]} {AMEX[10:]}",
        LONG,
        TWELVE,
        f"pay with {spaced(CARD)}, exp 12/29",
    ],
)
def test_a_luhn_valid_card_number_in_a_text_field_is_found(value):
    assert len(CARD) == 16 and len(AMEX) == 15 and len(LONG) == 19 and len(TWELVE) == 12
    assert found(message=value) == ["message"], value
    assert found(name=value) == ["name"], value
    assert found(ref=value) == ["ref"], value


def test_a_card_number_in_a_number_field_is_found():
    assert found(qty=int(TWELVE)) == ["qty"]


def test_a_card_number_in_a_phone_field_is_found_when_it_does_not_look_like_a_phone():
    assert found(phone=AMEX) == ["phone"]


@pytest.mark.parametrize("value", ["123", "0123", "  987 "])
def test_a_security_code_in_a_field_that_says_so_is_found(value):
    assert found(code=value) == ["code"]  # the label says "Security code"
    assert found(cvv=int(value)) == ["cvv"]  # the name says cvv


@pytest.mark.parametrize("text", ["CVV 123", "cvc: 4567", "my security code is 321", "csc=999"])
def test_a_security_code_written_in_prose_is_found(text):
    assert found(message=text) == ["message"]


@pytest.mark.parametrize(
    "payload",
    [
        {"phone": "+2348012345678"},
        {"phone": "08012345678"},
        {"phone": "+44 7911 123456"},
        {"phone": "(0801) 234-5678"},
        {"message": "Call me on +234" + "8012345678" + " after 5"},
        {"message": "call 08012345678 or 07012345678"},
        {"ref": "ORD-20260115-0042"},
        {"ref": "INV-" + failing_luhn("2026011500")},
        {"ref": failing_luhn("20260115000")},
        {"ref": spaced(failing_luhn("424242424242424"))},
        {"message": "table for 4 at 19:30, ref 20260115"},
        {"message": "Order 1234 and 5678, total 15000"},
        {"qty": 3},
        {"qty": 123456789012},  # twelve digits that are not a card number
        {"code": "Back office"},
        {"code": "ABC"},
        {"mail": "ada.lovelace@example.org"},
        {"message": "My postcode is 100001 and my account is 0123456789"},
        {"message": f"0{CARD[:15]}"},  # starts with zero: no card does
        {"message": "no digits at all, just words about cards and codes"},
    ],
)
def test_phone_numbers_references_and_ordinary_text_pass(payload):
    assert found(**payload) == [], payload


def test_a_card_number_in_an_email_field_is_found():
    assert found(mail=CARD + "@example.org") == ["mail"]


def test_a_card_number_split_over_several_fields_is_found():
    fields = [
        {"name": n, "type": "text", "label": "Part", "required": False}
        for n in ("a", "b", "c", "d", "e")
    ]
    four = [CARD[i : i + 4] for i in range(0, 16, 4)]
    payload = dict(zip("abcd", four, strict=True))
    assert coll.card_details_in(fields, payload) == ["a", "b", "c", "d"]
    # with the security code in a fifth field, and a name before it that is not part of the number
    payload = {"a": "Ada", **dict(zip("bcde", four, strict=True))}
    fields = [{"name": "a", "type": "text", "label": "Name", "required": False}, *fields[1:5]]
    assert set(coll.card_details_in(fields, payload)) == {"b", "c", "d", "e"}
    two = {"a": CARD[:8], "b": CARD[8:]}
    assert coll.card_details_in(fields[:2], two) == ["a", "b"]


def test_short_numbers_in_neighbouring_fields_are_not_a_card_unless_they_pass_the_check():
    fields = [
        {"name": n, "type": "number", "label": "n", "required": False} for n in ("a", "b", "c")
    ]
    assert coll.card_details_in(fields, {"a": 2026, "b": 1, "c": 15}) == []
    assert coll.card_details_in(fields, {"a": 4, "b": 8, "c": 2}) == []


def test_the_check_is_not_run_on_a_dropdown_a_date_or_a_checkbox():
    fields = [
        {"name": "d", "type": "date", "label": "Date", "required": False},
        {"name": "s", "type": "select", "label": "Pick", "required": False, "choices": [CARD]},
    ]
    assert coll.card_details_in(fields, {"d": "2026-01-15", "s": CARD}) == []
