from datetime import timedelta

from app.services import explore_signals
from app.services.explore_signals import load_popularity
from app.utils.datetime import utcnow_aware


def test_cache_reuses_result_within_ttl_and_bypassed_by_default(db, monkeypatch):
    calls = []

    def fake_query(_db, _now):
        calls.append(1)
        return {}

    monkeypatch.setattr(explore_signals, "_query_popularity", fake_query)
    now = utcnow_aware()
    load_popularity(db, now, cache=True)
    load_popularity(db, now, cache=True)
    assert len(calls) == 1
    load_popularity(db, now)  # cache=False always recomputes
    assert len(calls) == 2


def test_cache_expires_after_ttl(db, monkeypatch):
    calls = []
    monkeypatch.setattr(explore_signals, "_query_popularity", lambda _d, _n: calls.append(1) or {})
    clock = [1000.0]
    monkeypatch.setattr(explore_signals.time, "monotonic", lambda: clock[0])
    now = utcnow_aware()
    load_popularity(db, now, cache=True)
    clock[0] += explore_signals.POPULARITY_CACHE_TTL_SECONDS + 1
    load_popularity(db, now + timedelta(seconds=61), cache=True)
    assert len(calls) == 2
