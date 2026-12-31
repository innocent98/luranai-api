"""T2: the owner's view of orders (`/api/v1/site-orders`): list, filters, paging, CSV, isolation."""

import csv
import io
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.models.user import UserRole
from app.site_builder.collections import _csv_cell
from tests.site_builder.commerce_helpers import (
    BUYER,
    ORDERS_URL,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    make_order,
)
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    public_api_settings,
    published_site,
)

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


@pytest.fixture
def owner(pg_client, db_session):
    tenant, user, headers, site = published_site(pg_client, db_session)
    return tenant, headers, site


def test_the_owner_lists_their_orders_newest_first_with_the_buyer(pg_client, db_session, owner):
    tenant, headers, site = owner
    old = make_order(db_session, tenant, site, created_at=T0)
    new = make_order(db_session, tenant, site, created_at=T0 + timedelta(hours=1), status="paid")
    r = pg_client.get(ORDERS_URL, headers=headers)
    assert r.status_code == 200, r.text
    rows = r.json()["data"]
    assert [o["id"] for o in rows] == [str(new.id), str(old.id)]
    first = rows[0]
    assert first["buyer"] == BUYER
    assert first["status"] == "paid" and first["mode"] == "test"
    assert first["amount_minor"] == 500_000 and isinstance(first["amount_minor"], int)
    assert first["items"][0]["name"] == "Jollof rice (family pack)"
    assert r.json()["next_cursor"] is None


def test_filters_by_status_and_by_site(pg_client, db_session, owner):
    tenant, headers, site = owner
    other = create_site(pg_client, headers, name="Second Shop")
    make_order(db_session, tenant, site, status="pending", created_at=T0)
    paid = make_order(db_session, tenant, site, status="paid", created_at=T0 + timedelta(minutes=1))
    elsewhere = make_order(
        db_session, tenant, other, status="paid", created_at=T0 + timedelta(minutes=2)
    )
    got = pg_client.get(ORDERS_URL, params={"status": "paid"}, headers=headers).json()["data"]
    assert {o["id"] for o in got} == {str(paid.id), str(elsewhere.id)}
    got = pg_client.get(
        ORDERS_URL, params={"status": "paid", "site_id": site["id"]}, headers=headers
    ).json()["data"]
    assert [o["id"] for o in got] == [str(paid.id)]
    assert pg_client.get(ORDERS_URL, params={"status": "bogus"}, headers=headers).status_code == 422


def test_paging_walks_every_order_once(pg_client, db_session, owner):
    tenant, headers, site = owner
    made = [
        make_order(db_session, tenant, site, created_at=T0 + timedelta(minutes=i)) for i in range(5)
    ]
    seen, cursor = [], None
    for _ in range(5):
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        body = pg_client.get(ORDERS_URL, params=params, headers=headers).json()
        seen += [o["id"] for o in body["data"]]
        cursor = body["next_cursor"]
        if not cursor:
            break
    assert seen == [str(o.id) for o in reversed(made)]
    assert (
        pg_client.get(ORDERS_URL, params={"cursor": "garbage"}, headers=headers).status_code == 422
    )
    assert pg_client.get(ORDERS_URL, params={"limit": 0}, headers=headers).status_code == 422


def test_one_order_by_id(pg_client, db_session, owner):
    tenant, headers, site = owner
    order = make_order(db_session, tenant, site)
    r = pg_client.get(f"{ORDERS_URL}/{order.id}", headers=headers)
    assert r.status_code == 200 and r.json()["data"]["reference"] == order.reference


def test_another_tenants_orders_are_invisible(pg_client, db_session, owner):
    tenant, headers, site = owner
    mine = make_order(db_session, tenant, site)
    other_tenant, _, other_headers, other_site = published_site(pg_client, db_session, name="Rival")
    theirs = make_order(db_session, other_tenant, other_site)
    ids = {o["id"] for o in pg_client.get(ORDERS_URL, headers=headers).json()["data"]}
    assert ids == {str(mine.id)}
    assert pg_client.get(f"{ORDERS_URL}/{theirs.id}", headers=headers).status_code == 404
    assert pg_client.get(f"{ORDERS_URL}/{uuid4()}", headers=headers).status_code == 404
    # a site filter naming another tenant's site is a 404, not an empty list that confirms it exists
    r = pg_client.get(ORDERS_URL, params={"site_id": other_site["id"]}, headers=headers)
    assert r.status_code == 404
    assert (
        pg_client.get(
            f"{ORDERS_URL}/export.csv", params={"site_id": other_site["id"]}, headers=headers
        ).status_code
        == 404
    )
    assert theirs.reference not in pg_client.get(f"{ORDERS_URL}/export.csv", headers=headers).text


def test_only_a_tenant_admin_may_read_orders(pg_client, db_session, owner):
    tenant, headers, site = owner
    order = make_order(db_session, tenant, site)
    from tests.entitlements.helpers import make_user

    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):
        _, agent = make_user(db_session, tenant, role=role)
        assert pg_client.get(ORDERS_URL, headers=agent).status_code == 403
        assert pg_client.get(f"{ORDERS_URL}/{order.id}", headers=agent).status_code == 403
        assert pg_client.get(f"{ORDERS_URL}/export.csv", headers=agent).status_code == 403
    assert pg_client.get(ORDERS_URL).status_code in (401, 403)


def test_a_lapsed_plan_can_still_read_and_export_its_orders(pg_client, db_session, owner):
    tenant, headers, site = owner
    make_order(db_session, tenant, site)
    tenant.subscription_tier = "free"
    tenant.capabilities.can_publish_site = False
    db_session.commit()
    assert pg_client.get(ORDERS_URL, headers=headers).status_code == 200
    assert pg_client.get(f"{ORDERS_URL}/export.csv", headers=headers).status_code == 200


def test_the_buyer_is_encrypted_at_rest(db_session, owner):
    tenant, headers, site = owner
    make_order(db_session, tenant, site)
    raw = db_session.execute(
        text("SELECT buyer FROM site_orders WHERE tenant_id = :t"), {"t": tenant.id}
    ).scalar_one()
    assert BUYER["phone"] not in raw and BUYER["email"] not in raw and BUYER["name"] not in raw


def test_csv_export_has_one_row_per_order_and_whole_unit_amounts(pg_client, db_session, owner):
    tenant, headers, site = owner
    make_order(
        db_session,
        tenant,
        site,
        status="paid",
        amount_minor=2_099_905,
        created_at=T0,
        paid_at=T0 + timedelta(minutes=3),
    )
    r = pg_client.get(f"{ORDERS_URL}/export.csv", headers=headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert 'filename="orders.csv"' in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == "paid" and row["currency"] == "NGN" and row["mode"] == "test"
    assert row["amount"] == "20999.05"  # integer arithmetic: 2,099,905 kobo
    assert row["buyer_name"] == BUYER["name"] and row["buyer_phone"] == BUYER["phone"]
    assert row["items"] == "2 x Jollof rice (family pack)"
    assert row["paid_at"].startswith("2026-12-01T09:03")


def test_csv_export_cannot_be_used_to_run_a_formula_in_the_owners_spreadsheet(
    pg_client, db_session, owner
):
    tenant, headers, site = owner
    evil = {
        **BUYER,
        "name": '=HYPERLINK("https://evil.test","x")',
        "note": "+cmd|' /C calc'!A0",
        "address": "@SUM(1)",
    }
    make_order(db_session, tenant, site, buyer=evil)
    text_ = pg_client.get(f"{ORDERS_URL}/export.csv", headers=headers).text
    row = next(csv.DictReader(io.StringIO(text_)))
    assert row["buyer_name"].startswith("'=") and row["buyer_note"].startswith("'+")
    assert row["buyer_address"].startswith("'@")


# Cells a spreadsheet may run as a formula (OWASP CSV injection): a leading = + - @, a leading TAB or
# CARRIAGE RETURN, and any of those after leading whitespace (a space, TAB, newline, no-break space).
HOSTILE_CELLS = [
    "=1+1",
    "+1+1",
    "-1+1",
    "@SUM(1)",
    "\t=1+1",
    "\r=1+1",
    "\tplain after a tab",
    "\rplain after a carriage return",
    " =1+1",
    "  +cmd|' /C calc'!A0",
    " \t-2+3",
    '\n=HYPERLINK("https://evil.test","x")',
    "\u00a0@SUM(1)",
    "\u2003=1+1",
    # a `+` / `-` that is NOT a plain phone number / plain negative number stays defused
    "-2+3",
    "-5-3",
    "-5 ",
    "- 5",
    "-1.2.3",
    "-5%",
    "-SUM(A1)",
    "-cmd|' /C calc'!A0",
    "+cmd|' /C calc'!A0",
    "+SUM(1)",
    "+1+1",
    "+234+1",
    "+234|x",
    "+234!A0",
    "+234\n=1+1",
    "+234\t",
    "+",
    "+ 234",
    " +2348012345678",
    "\t+2348012345678",
    "+\u0662\u0663\u0664",  # Arabic-Indic digits are not the ASCII digits the exemption allows
    "+\uff12\uff13\uff14",  # full-width digits likewise
    "=+2348012345678",
    "@+2348012345678",
]
CLEAN_CELLS = [
    "Ada Obi",
    "Jollof rice - family pack",
    "5 - 3 portions",
    "Please call me @ 5pm",
    "a=b",
    " leading space only",
    "\nleading newline only",
    "Ọlá & Sons (Lagos)",
    "",
    # Unicode look-alikes of the formula characters are not formula leads in any spreadsheet we target
    "\uff1d1+1",  # full-width =
    "\uff0b2348012345678",  # full-width +
    "\u22125",  # minus sign
    "\uff20SUM(1)",  # full-width @
    "\u037e=1",  # Greek question mark, which looks like ;
]
# A plain phone number or a plain negative number starts with + or - but cannot run: exported as typed.
PLAIN_NUMBER_CELLS = [
    "+234 801 234 5678",
    "+2348012345678",
    "+234-801-234-5678",
    "+234 (0) 801 234 5678",
    "+1 (555) 010-0100",
    "+44.20.7946.0958",
    "+1",
    "-5",
    "-0",
    "-12.50",
    "-1000000",
    "-0.001",
]


@pytest.mark.parametrize("cell", HOSTILE_CELLS)
def test_a_hostile_cell_is_defused_with_a_leading_apostrophe(cell):
    out = _csv_cell(cell)
    assert out == "'" + cell


@pytest.mark.parametrize("cell", CLEAN_CELLS)
def test_a_clean_cell_is_exported_as_typed(cell):
    assert _csv_cell(cell) == cell


@pytest.mark.parametrize("cell", PLAIN_NUMBER_CELLS)
def test_a_plain_phone_or_negative_number_is_not_mangled(cell):
    assert _csv_cell(cell) == cell


@pytest.mark.parametrize("cell", PLAIN_NUMBER_CELLS)
def test_a_plain_number_is_not_mangled_in_a_written_csv_but_a_hostile_cell_is(cell):
    """The same cell through a real csv writer and reader: the file holds the number as typed."""
    out = io.StringIO()
    csv.writer(out).writerow([_csv_cell(cell), _csv_cell("=1+1"), _csv_cell("-2+3")])
    [row] = csv.reader(io.StringIO(out.getvalue(), newline=""))
    assert row == [cell, "'=1+1", "'-2+3"]


def test_the_cell_guard_handles_none_and_booleans_without_breaking_them():
    assert (_csv_cell(None), _csv_cell(True), _csv_cell(False), _csv_cell(0)) == (
        "",
        "yes",
        "no",
        "0",
    )


def test_csv_export_defuses_whitespace_led_and_control_led_formulas(pg_client, db_session, owner):
    tenant, headers, site = owner
    evil = {
        **BUYER,
        "name": " =1+1",
        "note": "\t+cmd|' /C calc'!A0",
        "address": "\r@SUM(1)",
        "email": "\u00a0-2+3",
        "phone": " =HYPERLINK(1)",
    }
    make_order(db_session, tenant, site, buyer=evil)
    text_ = pg_client.get(f"{ORDERS_URL}/export.csv", headers=headers).text
    row = next(csv.DictReader(io.StringIO(text_, newline="")))
    assert row["buyer_name"] == "' =1+1"
    assert row["buyer_note"] == "'\t+cmd|' /C calc'!A0"
    assert row["buyer_address"] == "'\r@SUM(1)"
    assert row["buyer_email"] == "'\u00a0-2+3"
    assert row["buyer_phone"] == "' =HYPERLINK(1)"


def test_csv_export_leaves_clean_buyer_text_alone(pg_client, db_session, owner):
    tenant, headers, site = owner
    clean = {
        **BUYER,
        "name": "Ada Obi",
        "note": "Call me @ 5pm - gate is blue",
        "address": " 12 Allen Avenue",
    }
    make_order(db_session, tenant, site, buyer=clean)
    text_ = pg_client.get(f"{ORDERS_URL}/export.csv", headers=headers).text
    row = next(csv.DictReader(io.StringIO(text_, newline="")))
    assert row["buyer_name"] == "Ada Obi"
    assert row["buyer_note"] == "Call me @ 5pm - gate is blue"
    assert row["buyer_address"] == " 12 Allen Avenue"
    assert row["buyer_phone"] == BUYER["phone"]  # a plain +234 number stays a number


def test_csv_export_honours_the_filters(pg_client, db_session, owner):
    tenant, headers, site = owner
    make_order(db_session, tenant, site, status="pending")
    paid = make_order(db_session, tenant, site, status="paid")
    rows = list(
        csv.DictReader(
            io.StringIO(
                pg_client.get(
                    f"{ORDERS_URL}/export.csv", params={"status": "paid"}, headers=headers
                ).text
            )
        )
    )
    assert [r["reference"] for r in rows] == [paid.reference]


def test_money_formatting_is_integer_only():
    from app.site_builder.orders import money

    assert [money(n) for n in (1, 99, 100, 101, 2_099_900, 10**12 + 7)] == [
        "0.01",
        "0.99",
        "1.00",
        "1.01",
        "20999.00",
        "10000000000.07",
    ]
