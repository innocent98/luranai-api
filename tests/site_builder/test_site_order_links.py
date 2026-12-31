"""Slice C: the private tracking link. Only the token's hash is stored, every send makes a new one, and
the page behind it says what was ordered and where it is, never who ordered it."""

import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from app.db.models.site_commerce import SiteOrderLink
from app.site_builder import order_links
from tests.site_builder.commerce_helpers import (
    BUYER,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    make_order,
    renderer_headers,
)
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    host_of,
    public_api_settings,
    published_site,
    secure_host_of,
)

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


@pytest.fixture
def owner(pg_client, db_session):
    tenant, _, _, site = published_site(pg_client, db_session)
    return tenant, site


def paid_order(db, tenant, site, **kw):
    return make_order(
        db,
        tenant,
        site,
        status="paid",
        paid_at=NOW,
        stage="shipped",
        stage_updated_at=NOW + timedelta(hours=1),
        **kw,
    )


def mint(db, order, **kw) -> str:
    token = order_links.mint(db, order, **kw)
    db.commit()
    return token


def track(client, host, body, ip=None, **headers):
    return client.post(
        f"/api/v1/public/sites/{host}/orders/track",
        content=body if isinstance(body, bytes) else json.dumps(body).encode(),
        headers={**renderer_headers(ip), "Content-Type": "application/json", **headers},
    )


def test_only_hash_stored(db_session, owner):
    tenant, site = owner
    order = paid_order(db_session, tenant, site)
    token = mint(db_session, order, now=NOW)
    assert len(token) == 43
    row = db_session.execute(select(SiteOrderLink)).scalars().one()
    assert row.token_sha256 == hashlib.sha256(token.encode()).hexdigest()
    assert (row.order_id, row.tenant_id) == (order.id, tenant.id)
    assert row.expires_at == NOW + timedelta(days=90)
    stored = db_session.execute(text("SELECT site_order_links::text FROM site_order_links"))
    assert token not in stored.scalar_one()


def test_old_and_new_links_both_work(pg_client, db_session, owner):
    tenant, site = owner
    order = paid_order(db_session, tenant, site)
    old, new = mint(db_session, order), mint(db_session, order)
    assert old != new
    for token in (old, new, old):  # using one does not use it up
        r = track(pg_client, secure_host_of(site), {"token": token})
        assert r.status_code == 200, r.text
        assert r.json()["order"]["reference"] == order.reference
        assert r.headers["cache-control"] == "no-store"


def test_expired_and_other_site_same_404(pg_client, db_session, owner):
    tenant, site = owner
    order = paid_order(db_session, tenant, site)
    token = mint(db_session, order)
    expired = mint(db_session, order, now=datetime.now(UTC) - timedelta(days=91))
    other_tenant, _, _, other_site = published_site(pg_client, db_session, name="Rival")
    theirs = mint(db_session, paid_order(db_session, other_tenant, other_site))
    host = secure_host_of(site)

    refused = [
        track(pg_client, host, body)
        for body in (
            {"token": expired},
            {"token": theirs},  # another shop's link on this shop's address
            {"token": "A" * 43},  # well formed, unknown
            {"token": token[:-1]},
            {"token": token + "A"},
            {"token": token[:-1] + "!"},
            {"token": 12},
            {"token": None},
            {},
        )
    ]
    refused.append(track(pg_client, secure_host_of(other_site), {"token": token}))
    assert {r.status_code for r in refused} == {404}
    assert {r.content for r in refused} == {refused[0].content}
    assert refused[0].json()["error"]["code"] == "order_not_found"


def test_public_host_refused(pg_client, db_session, owner):
    tenant, site = owner
    token = mint(db_session, paid_order(db_session, tenant, site))
    r = track(pg_client, host_of(site), {"token": token})
    assert r.status_code == 404 and r.json()["error"]["code"] == "site_not_found", r.text


def test_answer_has_no_buyer_data(pg_client, db_session, owner):
    tenant, site = owner
    order = paid_order(db_session, tenant, site)
    r = track(pg_client, secure_host_of(site), {"token": mint(db_session, order)})
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"order"}
    got = r.json()["order"]
    assert got == {
        "reference": order.reference,
        "status": "paid",
        "stage": "shipped",
        "stage_updated_at": (NOW + timedelta(hours=1)).isoformat(),
        "paid_at": NOW.isoformat(),
        "currency": "NGN",
        "amount_minor": 500_000,
        "discount_minor": 0,
        "delivery_name": None,
        "delivery_fee_minor": 0,
        "items": [
            {
                "name": "Jollof rice (family pack)",
                "qty": 2,
                "unit_amount_minor": 250_000,
                "line_amount_minor": 500_000,
            }
        ],
    }
    for value in BUYER.values():
        assert value not in r.text
    assert BUYER["name"].split()[0] not in r.text


def test_an_offline_shop_still_answers(pg_client, db_session, owner):
    """The buyer paid: unpublishing the shop does not take their order page away."""
    tenant, site = owner
    token = mint(db_session, paid_order(db_session, tenant, site))
    db_session.execute(
        text("UPDATE sites SET published_version_id = NULL, status = 'draft' WHERE id = :id"),
        {"id": site["id"]},
    )
    db_session.commit()
    assert track(pg_client, secure_host_of(site), {"token": token}).status_code == 200


def test_the_request_is_checked_like_the_other_checkout_routes(pg_client, db_session, owner):
    tenant, site = owner
    token = mint(db_session, paid_order(db_session, tenant, site))
    host = secure_host_of(site)
    body = {"token": token}

    def code(r) -> tuple[int, str]:
        return r.status_code, r.json()["error"]["code"]

    assert code(track(pg_client, host, body, **{"Content-Type": "text/plain"})) == (
        415,
        "unsupported_media_type",
    )
    assert code(track(pg_client, host, b"{nope")) == (422, "invalid_json")
    assert code(track(pg_client, host, [token])) == (422, "invalid_json")
    assert code(track(pg_client, "not a host", body)) == (400, "invalid_host")
    assert code(track(pg_client, host, body, **{"X-Renderer-Key": "wrong"})) == (
        401,
        "unauthorized",
    )
    answers = [track(pg_client, host, body, ip="198.51.100.200") for _ in range(31)]
    assert [r.status_code for r in answers] == [200] * 30 + [429]
    assert code(answers[-1]) == (429, "rate_limited")
