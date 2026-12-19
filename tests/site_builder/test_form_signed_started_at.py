"""A signed `startedAt` on the public form endpoint (the renderer mints it; the API enforces a minimum time to submit).

Pins: the wire format against a fixed vector (the renderer repo carries the same vector), the verdict for every kind of
value, and what the endpoint does with each in `monitor` (default, nothing is lost while the renderer rolls out) and
`enforce` (only a valid, fresh, old-enough signed value counts as a person). Every dropped submission answers exactly
like a stored one, so a bot learns nothing.
"""

# ruff: noqa: F811  (a fixture imported from test_collections is then used as an argument)

from datetime import UTC, datetime

import pytest
from loguru import logger

from app.core.config import settings
from app.site_builder import collections as coll
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture)
    KEY,
    KEY2,
    host_of,
    public_api_settings,
)
from tests.site_builder.test_collections import (  # noqa: F401  (fixtures + helpers)
    entries,
    live,
    make_form,
    submit,
)

# The same vector is asserted in luran-sites `src/api/started-at.test.ts`. If either side changes the algorithm
# the two tests fail together, so the renderer and the API can never drift apart unnoticed.
VECTOR_KEY = "test-renderer-key-0123456789abcdef-vector"
VECTOR_SITE = "0b6f6a1e-8a0e-4c5b-9a43-5d7f3a1c2e90"
VECTOR_EPOCH = 1766142000
VECTOR = "1766142000.qtktMoqTr1D4lgbBTdy-Ly"

NOW = datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC)


def at(seconds_ago: int, *, key: str = KEY, site: str = "S", form: str = "enquiry") -> str:
    return coll.sign_started_at(key, site, form, int(NOW.timestamp()) - seconds_ago)


def verdict(value, *, keys=(KEY,), site="S", form="enquiry", now=NOW, max_age_s=86_400):
    return coll.started_at_verdict(
        value, site_id=site, form_key=form, renderer_keys=list(keys), now=now, max_age_s=max_age_s
    )


def test_the_wire_format_matches_the_vector_the_renderer_pins():
    assert coll.sign_started_at(VECTOR_KEY, VECTOR_SITE, "enquiry", VECTOR_EPOCH) == VECTOR
    epoch, mac = VECTOR.split(".")
    assert (epoch, len(mac), len(VECTOR)) == ("1766142000", 22, 33)  # the field's limit is 40


def test_an_older_api_reads_the_signed_value_as_an_unreadable_time_and_does_not_hold_it_against_the_visitor():
    # Old renderer + new API and new renderer + old API must both keep working: the old `too_fast` only
    # understands ISO times and ignores anything else.
    assert coll.too_fast(VECTOR, NOW) is False
    assert coll.too_fast(at(0), NOW) is False


@pytest.mark.parametrize(
    "value,reason",
    [
        (at(10), "ok"),
        (at(2), "ok"),  # exactly the minimum
        (at(1), "too_fast"),
        (at(0), "too_fast"),
        (at(20, key=KEY2), "invalid"),  # a key that is not configured here
        (at(20, site="OTHER"), "invalid"),  # minted for another site
        (at(20, form="booking"), "invalid"),  # minted for another form
        (at(86_401), "expired"),
        (at(-10), "too_fast"),  # a little ahead: clock skew, still "just shown"
        (at(-31), "future"),
        ("1766139600.AAAAAAAAAAAAAAAAAAAAAA", "invalid"),  # signed-shaped, wrong mac
        ("2026-01-01T00:00:00Z", "unsigned"),  # the legacy form
        ("17661396.AbCdEfGhIjKlMnOpQrStUv", "unsigned"),  # epoch too short to be one
        ("1766139600.AbCdEfGhIjKlMnOpQrSt", "unsigned"),  # mac too short
        ("1766139600.AbCdEfGhIjKlMnOpQrStUvX", "unsigned"),  # mac too long
        ("junk", "unsigned"),
        ("", "unsigned"),
        (None, "unsigned"),
    ],
)
def test_the_verdict(value, reason):
    assert verdict(value)[0] == reason


def test_a_tampered_time_is_invalid_whichever_part_is_changed():
    good = at(100)
    epoch, mac = good.split(".")
    older = f"{int(epoch) - 3600}.{mac}"  # a bot backdating its form
    flipped = f"{epoch}.{('A' if mac[0] != 'A' else 'B') + mac[1:]}"
    assert verdict(good)[0] == "ok"
    assert verdict(older)[0] == "invalid"
    assert verdict(flipped)[0] == "invalid"


def test_either_of_two_configured_keys_verifies_so_a_rotation_by_overlap_keeps_working():
    assert verdict(at(10, key=KEY2), keys=(KEY, KEY2))[0] == "ok"
    assert verdict(at(10, key=KEY), keys=(KEY, KEY2))[0] == "ok"
    assert verdict(at(10, key=KEY2), keys=(KEY,))[0] == "invalid"
    assert verdict(at(10), keys=())[0] == "invalid"


def test_the_age_is_reported_for_a_signed_value():
    assert verdict(at(10)) == ("ok", 10)
    assert verdict(None) == ("unsigned", None)


# --- the endpoint -----------------------------------------------------------------------------------------------


def signed(site, seconds_ago, *, key=KEY, form="enquiry", site_id=None):
    return coll.sign_started_at(
        key, site_id or site["id"], form, int(datetime.now(UTC).timestamp()) - seconds_ago
    )


def stored(db_session, site):
    return len(entries(db_session, site))


def test_monitor_trusts_a_valid_signed_time_and_drops_a_fast_one(pg_client, db_session, live):
    _, _, site, _ = live
    assert settings.SITE_FORM_STARTED_AT_MODE == "monitor"
    ok = submit(pg_client, site, startedAt=signed(site, 10))
    fast = submit(pg_client, site, startedAt=signed(site, 0))
    assert ok.status_code == fast.status_code == 202 and ok.json() == fast.json()
    assert stored(db_session, site) == 1  # only the one shown 10 seconds ago


def test_monitor_loses_nothing_that_is_unsigned_or_wrongly_signed_and_logs_the_wrong_ones(
    pg_client, db_session, live
):
    _, _, site, _ = live
    lines = []
    sink = logger.add(lambda m: lines.append(str(m)), level="INFO")
    try:
        for i, value in enumerate(
            [
                "2026-01-01T00:00:00Z",  # legacy renderer
                signed(
                    site, 10, key=KEY2
                ),  # signed with a key this API does not hold: a misconfiguration
                signed(site, 10, form="booking"),
                signed(site, -600),  # from the future
                signed(site, 172_800),  # too old
                None,
            ]
        ):
            body = {} if value is None else {"startedAt": value}
            r = submit(pg_client, site, fields={"name": f"Visitor {i}", "message": "hello"}, **body)
            assert r.status_code == 202
    finally:
        logger.remove(sink)
    assert stored(db_session, site) == 6, "monitor never loses an entry to the signature"
    text = "".join(lines)
    for reason in ("invalid", "future", "expired"):
        assert f"form startedAt {reason}" in text, reason
    assert "Visitor" not in text and "hello" not in text, "no visitor data in the log"
    assert "mode=monitor" in text


def test_monitor_keeps_the_old_advisory_rule_for_a_legacy_time(pg_client, db_session, live):
    _, _, site, _ = live
    submit(pg_client, site, startedAt=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert stored(db_session, site) == 0


@pytest.fixture
def enforce(monkeypatch):
    monkeypatch.setattr(settings, "SITE_FORM_STARTED_AT_MODE", "enforce")


def test_enforce_stores_only_a_valid_old_enough_signed_time(pg_client, db_session, live, enforce):
    _, _, site, _ = live
    ok = submit(pg_client, site, startedAt=signed(site, 5))
    assert ok.status_code == 202
    assert stored(db_session, site) == 1


def test_enforce_drops_everything_else_with_the_same_answer_as_a_stored_entry(
    pg_client, db_session, live, enforce
):
    _, _, site, _ = live
    real = submit(pg_client, site, startedAt=signed(site, 5))
    dropped = {
        "fast": signed(site, 0),
        "legacy ISO (an older renderer)": "2026-01-01T00:00:00Z",
        "tampered (backdated)": f"{int(datetime.now(UTC).timestamp()) - 3600}.{signed(site, 5).split('.')[1]}",
        "another form's": signed(site, 5, form="booking"),
        "another site's": signed(site, 5, site_id="11111111-1111-1111-1111-111111111111"),
        "future": signed(site, -600),
        "too old": signed(site, 172_800),
        "wrong key": signed(site, 5, key=KEY2 + "x"),
    }
    for name, value in dropped.items():
        r = submit(pg_client, site, startedAt=value)
        assert (r.status_code, r.json()) == (202, real.json()), name
    missing = submit(pg_client, site)  # the helper adds a legacy time; send none at all
    assert missing.status_code == 202
    assert stored(db_session, site) == 1, "only the valid signed one was stored"


def test_enforce_without_a_started_at_at_all_counts_as_too_fast(
    pg_client, db_session, live, enforce
):
    _, _, site, _ = live
    r = pg_client.post(
        f"/api/v1/public/sites/{site['id']}/collections/enquiry/entries",
        json={"fields": {"name": "Ada", "message": "hello there"}},
        headers={
            "X-Renderer-Key": KEY,
            "X-Luran-Client-Ip": "203.0.113.77",
            "X-Luran-Host": host_of(site),
        },
    )
    assert r.status_code == 202 and r.json()["status"] == "received"
    assert stored(db_session, site) == 0


def test_enforce_accepts_the_second_renderer_key_during_a_rotation(
    pg_client, db_session, live, enforce
):
    _, _, site, _ = live
    submit(pg_client, site, startedAt=signed(site, 5, key=KEY2))
    assert stored(db_session, site) == 1


def test_a_retry_with_the_same_signed_time_is_still_one_entry(pg_client, db_session, live, enforce):
    _, _, site, _ = live
    token = signed(site, 5)
    ip = "203.0.113.99"
    for _ in range(3):
        assert submit(pg_client, site, ip=ip, startedAt=token).status_code == 202
    assert stored(db_session, site) == 1


def test_validation_errors_still_come_first_for_a_valid_signed_time(
    pg_client, db_session, live, enforce
):
    _, _, site, _ = live
    r = submit(pg_client, site, fields={"name": "", "message": ""}, startedAt=signed(site, 5))
    assert r.status_code == 422
    # ...and for a dropped one the visitor sees the usual 202, with nothing to tell them why
    r = submit(pg_client, site, fields={"name": "", "message": ""}, startedAt=signed(site, 0))
    assert r.status_code == 202


def test_the_age_limit_is_configurable(monkeypatch):
    monkeypatch.setattr(settings, "SITE_FORM_STARTED_AT_MAX_AGE_S", 60)
    assert coll.started_at_verdict(
        at(120), site_id="S", form_key="enquiry", renderer_keys=[KEY], now=NOW
    ) == ("expired", 120)
    assert coll.started_at_verdict(
        at(30), site_id="S", form_key="enquiry", renderer_keys=[KEY], now=NOW
    ) == ("ok", 30)


def test_the_default_age_limit_is_two_hours_because_a_value_can_be_reused_until_it_expires():
    assert settings.SITE_FORM_STARTED_AT_MAX_AGE_S == 7_200
    for age, reason in ((7_200, "ok"), (7_201, "expired")):
        got = coll.started_at_verdict(
            at(age), site_id="S", form_key="enquiry", renderer_keys=[KEY], now=NOW
        )
        assert got[0] == reason


@pytest.mark.parametrize("fraction", [0.0, 0.25, 0.5, 0.75, 0.999])
def test_the_renderers_three_second_wait_keeps_a_full_second_of_margin_whatever_the_fraction(
    fraction,
):
    """The renderer floors its clock to whole seconds and so does the API, so a wait of W seconds can read as
    only W-1 on the API. The form waits 3 s (luran-sites `MIN_FILL_MS`), so the API must always read at least
    `MIN_FILL_SECONDS` + 1: it is never one rounding away from dropping a real visitor."""
    minted = (
        1766142000 + fraction
    )  # the instant the renderer signed (the epoch it wrote is floor(minted))
    epoch = int(minted)
    value = coll.sign_started_at(KEY, "S", "enquiry", epoch)
    submitted = datetime.fromtimestamp(minted + 3.0, tz=UTC)
    reason, age = coll.started_at_verdict(
        value, site_id="S", form_key="enquiry", renderer_keys=[KEY], now=submitted
    )
    assert reason == "ok"
    assert age is not None and age >= coll.MIN_FILL_SECONDS + 1
