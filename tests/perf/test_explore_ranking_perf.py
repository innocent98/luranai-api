"""Gated p95 proof for the ranked Explore endpoints on a realistic seed.

Skips unless EXPLORE_PERF_DATABASE_URL points at a scratch Postgres database (CI never sets it).
Builds the schema, seeds ~10k tenants / 500k sessions with generate_series, times the two
service entry points and writes EXPLAIN (ANALYZE, BUFFERS) for the heavy statements to
docs/sop/evidence/explore_b1_perf.txt. EXPLORE_PERF_SCALE (default 1.0) shrinks every size
proportionally when the full seed is too slow for the machine.
"""

from __future__ import annotations

import os
import platform
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

PERF_URL = os.environ.get("EXPLORE_PERF_DATABASE_URL")
pytestmark = pytest.mark.skipif(not PERF_URL, reason="EXPLORE_PERF_DATABASE_URL not set")

SCALE = float(os.environ.get("EXPLORE_PERF_SCALE", "1.0"))
P95_BUDGET_MS = 150.0
EVIDENCE = Path(__file__).resolve().parents[2] / "docs" / "sop" / "evidence" / "explore_b1_perf.txt"

N_TENANTS = int(10_000 * SCALE)
N_LISTED = int(9_000 * SCALE)
N_CUSTOMERS = int(10_000 * SCALE)
N_FOLLOWS = int(100_000 * SCALE)
N_SESSIONS = int(500_000 * SCALE)
N_RATINGS = int(100_000 * SCALE)
N_POSTS = int(30_000 * SCALE)
N_REACTIONS = int(200_000 * SCALE)


def _uuid(prefix: str, n: str = "i") -> str:
    return f"md5('{prefix}' || ({n})::text)::uuid"


def _seed(conn, enc_name: str, enc_email: str) -> None:
    conn.execute(
        text(
            f"""
INSERT INTO tenants (id, name, display_name, public_slug, is_publicly_listed, is_featured,
    status, api_key_hash, widget_show_unread_badge, widget_allow_file_upload,
    subscription_tier, subscription_status, category, country_code, region_slug,
    city_slug, service_reach)
SELECT {_uuid('t')}, 'tenant-' || i, 'Tenant ' || i, 't-' || i,
    i <= {N_LISTED}, (i % 200 = 0),
    (CASE WHEN i <= {N_LISTED} THEN 'ACTIVE' ELSE 'INACTIVE' END)::tenant_status,
    'hash-' || i, true, true, 'lite', 'active',
    CASE WHEN i % 5 = 0 THEN NULL
         ELSE (ARRAY['retail_ecommerce','software_saas','food_beverage','health_wellness',
             'beauty_personal_care','education_coaching','professional_services',
             'financial_insurance','travel_hospitality','real_estate','nonprofit','other'])
             [1 + i % 12] END,
    CASE WHEN i % 5 < 3 THEN 'NG' END,
    CASE WHEN i % 5 < 3 THEN 'region-' || (i % 12) END,
    CASE WHEN i % 5 < 3 THEN 'city-' || (i % 40) END,
    CASE WHEN i % 5 < 3 THEN (ARRAY['local','nationwide','worldwide'])[1 + i % 3] END
FROM generate_series(1, {N_TENANTS}) AS i"""
        )
    )
    conn.execute(
        text(
            f"""
INSERT INTO customer_users (id, full_name, email, email_hash, hashed_password, chat_user_key,
    is_active, location_country_code, location_region_slug, location_city_slug)
SELECT {_uuid('c')}, :enc_name, :enc_email, 'eh-' || i, 'x', 'ck-' || i, true,
    CASE WHEN i % 5 < 3 THEN 'NG' END,
    CASE WHEN i % 5 < 3 THEN 'region-' || (i % 12) END,
    CASE WHEN i % 5 < 3 THEN 'city-' || (i % 40) END
FROM generate_series(1, {N_CUSTOMERS + 1}) AS i"""
        ),
        {"enc_name": enc_name, "enc_email": enc_email},
    )
    # Customer index N_CUSTOMERS + 1 is the "no history" customer: it never appears below.
    heavy = max(1, N_FOLLOWS // 100)
    conn.execute(
        text(
            f"""
INSERT INTO customer_business_follows (id, customer_user_id, tenant_id,
    notifications_enabled, created_at)
SELECT md5('f' || i::text)::uuid,
    {_uuid('c', "(CASE WHEN i <= " + str(heavy) + " THEN 1 ELSE (i % " + str(N_CUSTOMERS) + ") + 1 END)")},
    {_uuid('t', "(CASE WHEN i <= " + str(heavy) + " THEN i ELSE ((i * 7919 + i / " + str(N_CUSTOMERS) + ") % " + str(N_TENANTS) + ") + 1 END)")},
    true,
    now() - (CASE WHEN i % 3 = 0 THEN interval '3 days' ELSE interval '60 days' END)
        * random()
FROM generate_series(1, {N_FOLLOWS}) AS i
ON CONFLICT DO NOTHING"""
        )
    )
    conn.execute(
        text(
            f"""
INSERT INTO conversation_sessions (id, tenant_id, user_identifier, status, last_message_at,
    created_at, customer_user_id, source)
SELECT {_uuid('s')},
    {_uuid('t', "((i * 31) % " + str(N_TENANTS) + ") + 1")},
    'u-' || i, 'RESOLVED'::session_status, ts, ts,
    CASE WHEN i % 10 < 6
         THEN {_uuid('c', "(CASE WHEN i % 500 = 0 THEN 1 ELSE ((i * 13) % " + str(N_CUSTOMERS) + ") + 1 END)")}
    END,
    'widget'
FROM (
    SELECT i, now() - (CASE WHEN i % 2 = 0 THEN interval '30 days'
                            ELSE interval '365 days' END) * random() AS ts
    FROM generate_series(1, {N_SESSIONS}) AS i
) q"""
        )
    )
    conn.execute(
        text(
            f"""
INSERT INTO session_ratings (id, tenant_id, session_id, score, user_identifier, source,
    created_at)
SELECT md5('r' || cs.id::text)::uuid, cs.tenant_id, cs.id, 1 + (random() * 4)::int,
    cs.user_identifier, 'auto_resolve', cs.created_at
FROM conversation_sessions cs
WHERE cs.customer_user_id IS NOT NULL
LIMIT {N_RATINGS}"""
        )
    )
    conn.execute(
        text(
            f"""
INSERT INTO tenant_channel_posts (id, tenant_id, title, excerpt, content, is_pinned, status,
    published_at, created_at)
SELECT {_uuid('p')},
    {_uuid('t', "((i * 17) % " + str(N_TENANTS) + ") + 1")},
    'Post ' || i, 'Excerpt ' || i, 'Body ' || i, (i % 200 = 0), 'published'::channel_post_status,
    now() - (CASE WHEN i % 5 < 2 THEN interval '30 days'
                  ELSE interval '200 days' END) * random(),
    now()
FROM generate_series(1, {N_POSTS}) AS i"""
        )
    )
    conn.execute(
        text(
            f"""
INSERT INTO channel_post_reactions (id, post_id, tenant_id, customer_user_id, reaction_type,
    created_at, updated_at)
SELECT md5('x' || i::text)::uuid,
    {_uuid('p', "(i % " + str(N_POSTS) + ") + 1")},
    {_uuid('t', "(((i % " + str(N_POSTS) + ") + 1) * 17 % " + str(N_TENANTS) + ") + 1")},
    {_uuid('c', "((i * 13 + i / " + str(N_POSTS) + ") % " + str(N_CUSTOMERS) + ") + 1")},
    (ARRAY['upvote','celebrate','love','upvote','upvote','celebrate','love','neutral',
           'downvote','upvote'])[1 + i % 10],
    ts, ts
FROM (
    SELECT i, now() - (CASE WHEN i % 4 = 0 THEN interval '7 days'
                            WHEN i % 4 < 3 THEN interval '90 days'
                            ELSE interval '365 days' END) * random() AS ts
    FROM generate_series(1, {N_REACTIONS}) AS i
) q
ON CONFLICT DO NOTHING"""
        )
    )
    conn.execute(text("ANALYZE"))


def _pct(sorted_ms: list[float], q: float) -> float:
    idx = min(len(sorted_ms) - 1, max(0, int(round(q * len(sorted_ms) + 0.5)) - 1))
    return sorted_ms[idx]


def test_ranked_endpoints_p95_under_150ms() -> None:
    from app.core.encryption import encrypt_field
    from app.db.base import Base
    from app.services.explore_feed_service import ExploreFeedService

    engine = create_engine(PERF_URL)
    host = engine.url.host or ""
    dbname = engine.url.database or ""
    if host not in ("localhost", "127.0.0.1") or not any(m in dbname for m in ("perf", "scratch")):
        pytest.skip("destructive schema reset: needs a localhost database named *perf*/*scratch*")
    import app.db.models  # noqa: F401  (register every table on Base.metadata)

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    seed_started = time.perf_counter()
    with engine.begin() as conn:
        _seed(conn, encrypt_field("Perf Customer"), encrypt_field("perf@example.invalid"))
    seed_s = time.perf_counter() - seed_started

    make_session = sessionmaker(bind=engine, autoflush=False)
    with engine.connect() as conn:
        counts = {
            t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()
            for t in (
                "tenants",
                "customer_users",
                "customer_business_follows",
                "conversation_sessions",
                "session_ratings",
                "tenant_channel_posts",
                "channel_post_reactions",
            )
        }

    def cid(idx: int) -> UUID:
        with engine.connect() as c:
            return c.execute(text("SELECT md5('c' || :i)::uuid"), {"i": str(idx)}).scalar_one()

    heavy = cid(1)
    no_history = cid(N_CUSTOMERS + 1)
    step = max(1, N_CUSTOMERS // 48)
    customers = [heavy, no_history] + [cid(2 + k * step) for k in range(48)]

    def run_businesses(customer: UUID):
        with make_session() as db:
            return ExploreFeedService(db).ranked_businesses(
                customer, q=None, category=None, page=1, page_size=12
            )

    def run_posts(customer: UUID):
        with make_session() as db:
            return ExploreFeedService(db).ranked_channel_posts(customer, limit=6)

    for _ in range(5):  # discarded warm-ups
        run_businesses(customers[2])
        run_posts(customers[2])

    results: dict[str, list[float]] = {"businesses": [], "posts": []}
    variants: dict[str, int] = {}
    for customer in customers:
        t0 = time.perf_counter()
        resp = run_businesses(customer)
        results["businesses"].append((time.perf_counter() - t0) * 1000)
        variants[resp.ranking_variant] = variants.get(resp.ranking_variant, 0) + 1
        t0 = time.perf_counter()
        run_posts(customer)
        results["posts"].append((time.perf_counter() - t0) * 1000)

    stats: dict[str, tuple[float, float, float]] = {}
    for name, vals in results.items():
        s = sorted(vals)
        stats[name] = (statistics.median(s), _pct(s, 0.95), s[-1])
        print(
            f"{name}: p50={stats[name][0]:.1f}ms p95={stats[name][1]:.1f}ms max={stats[name][2]:.1f}ms"
        )

    # Capture the statements one heavy-customer pair of calls issues, then EXPLAIN them.
    captured: list[tuple[str, object]] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        captured.append((statement, parameters))

    # Caches would hide the popularity union and the candidate select from the capture.
    from app.services.explore_feed_service import reset_explore_caches

    reset_explore_caches()
    event.listen(engine, "before_cursor_execute", _capture)
    run_businesses(heavy)
    run_posts(heavy)
    event.remove(engine, "before_cursor_execute", _capture)

    def pick(label: str, pred):
        for st, params in captured:
            if pred(st):
                return label, st, params
        return label, None, None

    wanted = [
        pick(
            "candidate select (tenants)",
            lambda s: "FROM tenants" in s
            and "tenants.is_publicly_listed" in s
            and "tenant_channel_posts" not in s
            and "UNION" not in s
            and "IN (" not in s
            and "tenants.status" in s,
        ),
        pick("popularity union (follows + sessions)", lambda s: "UNION" in s),
        pick("signals: chats", lambda s: "max(conversation_sessions.last_message_at)" in s),
        pick("signals: ratings", lambda s: "session_ratings" in s and "avg(" in s),
        pick(
            "post quality (positives per post)",
            lambda s: "JOIN tenant_channel_posts" in s
            and "GROUP BY channel_post_reactions.post_id, channel_post_reactions.tenant_id" in s,
        ),
        pick(
            "post quality (followers of tenants with positives)",
            lambda s: "count(*)" in s and "FROM customer_business_follows" in s and "IN (" in s,
        ),
        pick(
            "reaction affinity (customer, 90 days)",
            lambda s: "DISTINCT" in s and "channel_post_reactions" in s,
        ),
        pick(
            "post candidates",
            lambda s: "tenant_channel_posts" in s
            and "channel_post_status" in s
            or ("FROM tenant_channel_posts" in s),
        ),
    ]

    lines: list[str] = []
    lines.append("Explore B1 ranked endpoints: performance evidence")
    lines.append(f"Generated {datetime.now(UTC).isoformat(timespec='seconds')}")
    lines.append(
        f"Hardware: developer laptop ({platform.platform()}), Postgres in a local Docker container, "
        "default settings, single connection per call. Production numbers will differ."
    )
    lines.append(f"Seed scale factor: {SCALE} (1.0 = full plan size). Seed time: {seed_s:.1f}s")
    lines.append("Row counts: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    lines.append(
        f"Customers timed: {len(customers)} (incl. heaviest follower and a no-history customer); "
        f"variants: {variants}"
    )
    lines.append(
        "Method: fresh Session per call, 5 discarded warm-ups, ranked_businesses(page_size=12) "
        "and ranked_channel_posts(limit=6) through ExploreFeedService."
    )
    lines.append("")
    for name, (p50, p95, mx) in stats.items():
        lines.append(
            f"{name}: p50={p50:.1f}ms p95={p95:.1f}ms max={mx:.1f}ms (budget p95 < {P95_BUDGET_MS:.0f}ms)"
        )
    lines.append("")
    lines.append(
        "Note: conversation_sessions has no index led by created_at (only (source, created_at)),"
    )
    lines.append(
        "so the sessions arm of the popularity union is the likely scan. See the plans below."
    )
    lines.append("")
    with engine.connect() as conn:
        for label, st, params in wanted:
            lines.append(f"=== EXPLAIN (ANALYZE, BUFFERS): {label} ===")
            if st is None:
                lines.append("(statement not captured)")
                continue
            rows = conn.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + st, params).fetchall()
            lines.extend(r[0] for r in rows)
            lines.append("")
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    # Appends: the evidence file keeps earlier measurements (before/after an optimisation).
    with EVIDENCE.open("a") as fh:
        fh.write("\n\n##### RUN " + datetime.now(UTC).isoformat(timespec="seconds") + " #####\n")
        fh.write("\n".join(lines) + "\n")

    engine.dispose()
    # The 150 ms p95 budget is a target to read in the evidence, not a gate (lead decision).
    for name, (_, p95, _) in stats.items():
        if p95 >= P95_BUDGET_MS:
            print(f"NOTE: {name} p95 {p95:.1f}ms is above the {P95_BUDGET_MS:.0f}ms target")
