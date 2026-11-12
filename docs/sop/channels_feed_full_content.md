# SOP: Channels feed items carry full `content` (backend) (2026-11-12)

## What shipped

`GET /api/v1/customer/channels` returns the post's full `content` on every item, next to the existing `excerpt`. Additive: no field was removed or renamed.

| Item | Reference |
|---|---|
| PR (`feature/channels-feed-full-content` to `develop`) | PR: <to be filled when opened>. Not merged by the builder |
| FE contract | `docs/fe-integration-guide-explore-b1b2.md`, section B2.8 |
| Capture | `docs/captures/explore-b1b2/141-channels-list-with-content.json` |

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
| `tests/api/v1/test_customer_channels_engagement.py` | `test_channels_list_items_carry_full_content_and_keep_excerpt` |
| `docs/fe-integration-guide-explore-b1b2.md`, `docs/captures/explore-b1b2/141-...json`, `00-index.md` | contract and capture |

## Verification

- `ruff check app/` and `black --check app/` clean (the CI lint commands).
- `tests/api/v1/test_customer_channels_engagement.py`: 14 passed against a scratch Postgres and Redis (the full suite was left to CI).
- Live capture [141]: a real response from the app run locally (throwaway database, stubbed model) shows `content` beside `excerpt`.

## Operate / roll back

No flag, no migration. Revert the commit to return to excerpt-only items. Clients that ignore unknown fields are unaffected.

## Follow-ups

- Pagination quirk (pre-existing, not changed): the list orders pinned first then `published_at` desc, but `before` filters on `published_at` only, so pinned posts reappear on later pages. The FE guide tells clients to dedupe by `id`. A proper fix would be a composite cursor (pinned flag + `published_at` + id); not done here. Not captured live.
- Comments are not built (deferred).
