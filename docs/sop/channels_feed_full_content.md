# SOP: Channels feed items carry full `content`, pinned posts on page 1 only (backend) (2026-11-12)

## What shipped

`GET /api/v1/customer/channels` returns the post's full `content` on every item, next to the existing `excerpt`. Additive: no field was removed or renamed.

| Item | Reference |
|---|---|
| PR (`feature/channels-feed-full-content` to `develop`) | PR #243. Not merged by the builder |
| FE contract | `docs/fe-integration-guide-explore-b1b2.md`, section B2.8 |
| Capture | `docs/captures/explore-b1b2/141-channels-list-with-content.json` |

### Pagination fix (same PR)

`CustomerEngagementService.list_customer_feed` ordered pinned first then `published_at` desc, but `before` filtered on `published_at` only, so an old pinned post reappeared on every later page. Now:

| Page | Returns |
|---|---|
| First (no `before`) | all matching pinned posts (cap `MAX_PINNED_ON_FIRST_PAGE = 20`, newest first), then up to `limit` non-pinned by `published_at` desc. May hold up to 20 + `limit` items |
| Cursor (`before` set) | pinned excluded; non-pinned with `published_at < before`, at most `limit` |

`has_more` is computed on the non-pinned stream only (query `limit + 1`), so pinned posts never consume `limit` and extra pinned posts cannot vanish. The client cursor is the oldest `published_at` among the non-pinned posts on the page (what the FE already does). Captures [142] [143]. Rejected: one shared `limit` across both (a page full of pinned posts leaves no non-pinned cursor); a composite cursor (larger contract change).

## Why

The redesigned customer app shows posts inline in a feed with "...see more". The list returned only `excerpt` (max 320 characters), so expanding a post needed a second call to the detail endpoint per post. The text is already stored on `TenantChannelPost.content` and already returned by `GET /customer/channels/{post_id}`.

## How

`list_customer_channels` builds each item with `CustomerChannelPostDetail` (the Summary plus `content`) instead of `CustomerChannelPostSummary`, passing `content=post.content`. No schema change, no migration, no query change (the column was already loaded with the row).

| Alternative | Why not |
|---|---|
| Keep the list light and fetch detail on "see more" | One extra request per expanded post; the app wants instant expand and offline-friendly scrolling |
| Add a `?include=content` flag | More surface for no gain; `limit` already bounds page size |
| Change the Explore ranked column too | Out of scope; its item type (`RankedPostItem`) is untouched |

Tradeoff: response size. `content` is up to 20,000 characters and `limit` allows 100, so the worst case is a few MB per page. The default `limit` is 30; the FE should keep it modest.

## What's involved

| Path | Change |
|---|---|
| `app/api/v1/endpoints/customer_engagement.py` (`list_customer_channels`) | items built as `CustomerChannelPostDetail`, `content=post.content`; unused `CustomerChannelPostSummary` import removed |
| `app/services/customer_engagement_service.py` (`list_customer_feed`, `MAX_PINNED_ON_FIRST_PAGE`) | pinned on page 1 only, `has_more` on non-pinned stream |
| `tests/api/v1/test_customer_channels_engagement.py` | `test_channels_list_items_carry_full_content_and_keep_excerpt`; pagination: `test_pinned_old_post_is_on_page_one_only`, `test_walking_all_pages_visits_every_post_exactly_once`, `test_more_pinned_than_limit_all_on_page_one_and_pagination_intact` |
| `docs/fe-integration-guide-explore-b1b2.md`, `docs/captures/explore-b1b2/141-...json`, `00-index.md` | contract and capture |

## Verification

- `ruff check app/` and `black --check app/` clean (the CI lint commands).
- `tests/api/v1/test_customer_channels_engagement.py` plus `test_customer_engagement.py`: 23 passed against a scratch Postgres and Redis (the full suite was left to CI).
- The three pagination tests fail on the old service code (checked) and pass on the new.
- Live captures [141] [142] [143]: a real response from the app run locally (throwaway database, stubbed model) shows `content` beside `excerpt`.

## Operate / roll back

No flag, no migration. Revert the commit to return to excerpt-only items. Clients that ignore unknown fields are unaffected.

## Follow-ups

- `before` is strict `<` on `published_at`: two non-pinned posts with an identical timestamp on a page boundary can cause a skip. Not fixed; a composite cursor (`published_at` + id) would close it.
- The 20-pinned cap is not exercised live (tests use 5 pinned with `limit=2`).
- Comments are not built (deferred).
