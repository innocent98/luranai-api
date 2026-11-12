# SOP: Explore sort options and reply-time note (backend) (2026-11-12)

## What shipped

`GET /api/v1/customer/explore/businesses` takes a `sort` query param (`popular` default, `newest`, `az`) and each business item carries `support_response_time`. Additive: no new endpoint, no migration, no new error code. PR: see the checklist line "Explore sort options + reply-time note".

## Why

The customer Explore page redesign needs a working Sort control (the old dropdown was dead) and wants to show how fast a business says it replies. The reply-time text already exists as `Tenant.support_response_time` (set in dashboard Company settings, shown on the public support page).

## How

| Decision | Choice | Rejected |
|---|---|---|
| Param type | `Literal["popular","newest","az"]` (`ExploreSort`), so an unknown value is a stock 422 | free string with manual validation |
| Where sorting happens | in `ExploreFeedService.ranked_businesses`, on the same candidate list, before the same pagination slice, so filters, total and holdout are shared | SQL ORDER BY in a second query (would duplicate the filters and the 60 s candidate cache) |
| Determinism | `sort_rows`: sort by tenant id first, then a stable sort on the key (`created_at` desc, or casefolded display name), so ties fall back to id | sorting on the key alone (unstable across pages) |
| `ranking_variant` | unchanged: the viewer's variant, whatever the sort | reporting a new value (would break the events/ranking contract) |
| `reasons` | still built for the page items from the viewer's signals; they describe the relationship, not the position | hiding reasons for non-popular sorts |
| `popular` | code path untouched, so default order is exactly as before | n/a |
| `support_response_time` | passed through as written, null when unset | parsing or normalising it |

## What's involved

- `app/api/v1/endpoints/customer_explore.py` (`list_ranked_businesses`: `sort` query param)
- `app/schemas/explore_feed.py` (`ExploreSort`, `RankedBusinessItem.support_response_time`)
- `app/services/explore_feed_service.py` (`sort_rows`, sort branch in `ranked_businesses`, `_build_item`)
- `tests/api/v1/test_customer_explore_ranked.py`
- `scripts/capture_explore_sort.py`, captures 144-147 in `docs/captures/explore-b1b2/`, section appended to `docs/fe-integration-guide-explore-b1b2.md`

## Verification

- Touched test file only: 18 passed locally (scratch Postgres/Redis on unusual ports, removed afterwards). New tests: default equals explicit popular; newest and az order; az is case-insensitive; filters/totals/`q` hold per sort; 5 businesses over 3 pages of 2 visit each once for every sort (including tied `created_at`); `sort=bogus` is 422; `support_response_time` value and null.
- `ruff check app/` and `black --check app/` clean. CI runs the full suite.
- Live captures 144-147 against a local server.

## Operate / roll back

No config, flag or migration. Revert the PR to remove; clients that never send `sort` are unaffected, and the extra response field is ignored by older clients.

## Follow-ups

- `newest` uses tenant `created_at`, which is a join date, not a "recently active" signal.
- Sorting happens in Python over the candidate list (as ranking already does); fine at current tenant counts, revisit with the `tenant_popularity_daily` trigger.
- Not verified live: a holdout-bucket customer with a non-popular sort (covered only by the shared code path).
