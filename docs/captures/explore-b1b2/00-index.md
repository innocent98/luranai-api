# Explore B1 (and B2) live captures

Real responses from the app run LOCALLY from the feature branch (throwaway Postgres database + throwaway Redis, uvicorn on :8101). NOT staging; a staging recapture follows after merge. Regenerate with `python scripts/capture_explore_b1b2.py`. Bearer tokens are placeholders; emails are `*@example.com`; ids and slugs are throwaway local values.

| # | File | Scenario |
|---|---|---|
| 01 | `01-posts-empty-column.json` | posts-empty-column |
| 02 | `02-businesses-default.json` | businesses-default |
| 03 | `03-businesses-q.json` | businesses-q |
| 04 | `04-businesses-category.json` | businesses-category |
| 05 | `05-businesses-page-2.json` | businesses-page-2 |
| 06 | `06-businesses-page-past-end.json` | businesses-page-past-end |
| 07 | `07-businesses-customer-b.json` | businesses-customer-b |
| 08 | `08-businesses-bad-category-422.json` | businesses-bad-category-422 |
| 09 | `09-businesses-page-size-51-422.json` | businesses-page-size-51-422 |
| 10 | `10-businesses-page-0-422.json` | businesses-page-0-422 |
| 11 | `11-businesses-q-too-long-422.json` | businesses-q-too-long-422 |
| 12 | `12-businesses-no-token-401.json` | businesses-no-token-401 |
| 13 | `13-businesses-personalisation-off.json` | businesses-personalisation-off |
| 14 | `14-businesses-holdout.json` | businesses-holdout |
| 15 | `15-posts-default.json` | posts-default |
| 16 | `16-posts-limit-2.json` | posts-limit-2 |
| 17 | `17-posts-limit-13-422.json` | posts-limit-13-422 |
| 18 | `18-posts-limit-0-422.json` | posts-limit-0-422 |
| 19 | `19-posts-no-token-401.json` | posts-no-token-401 |
| 20 | `20-posts-personalisation-off.json` | posts-personalisation-off |
| 21 | `21-posts-holdout.json` | posts-holdout |
| 22 | `22-events-valid-batch-204.json` | events-valid-batch-204 |
| 23 | `23-events-duplicate-impression-204.json` | events-duplicate-impression-204 |
| 24 | `24-events-invisible-subject-204.json` | events-invisible-subject-204 |
| 25 | `25-events-422-subject-id-required.json` | events-422-subject-id-required |
| 26 | `26-events-422-subject-id-forbidden-on-page.json` | events-422-subject-id-forbidden-on-page |
| 27 | `27-events-422-visit-must-use-page.json` | events-422-visit-must-use-page |
| 28 | `28-events-422-share-must-use-post.json` | events-422-share-must-use-post |
| 29 | `29-events-422-method-required-for-share.json` | events-422-method-required-for-share |
| 30 | `30-events-422-method-only-for-share.json` | events-422-method-only-for-share |
| 31 | `31-events-422-page-only-visit.json` | events-422-page-only-visit |
| 32 | `32-events-422-unknown-type.json` | events-422-unknown-type |
| 33 | `33-events-422-unknown-surface.json` | events-422-unknown-surface |
| 34 | `34-events-422-51-events.json` | events-422-51-events |
| 35 | `35-events-422-zero-events.json` | events-422-zero-events |
| 36 | `36-events-422-missing-events.json` | events-422-missing-events |
| 37 | `37-events-422-position-1000.json` | events-422-position-1000 |
| 38 | `38-events-unknown-extra-keys-ignored-204.json` | events-unknown-extra-keys-ignored-204 |
| 39 | `39-events-no-token-401.json` | events-no-token-401 |
| 40 | `40-events-personalisation-off-204.json` | events-personalisation-off-204 |
| 41 | `41-preferences-turn-personalisation-on.json` | preferences-turn-personalisation-on |
| 42 | `42-events-personalisation-on-again-204.json` | events-personalisation-on-again-204 |
| 43 | `43-preferences-turn-personalisation-off-again.json` | preferences-turn-personalisation-off-again |
| 44 | `44-events-31st-request-429.json` | events-31st-request-429 |
| 45 | `45-activity-delete-200.json` | activity-delete-200 |
| 46 | `46-activity-delete-again-200.json` | activity-delete-again-200 |
| 47 | `47-activity-no-token-401.json` | activity-no-token-401 |
| 48 | `48-activity-6th-request-429.json` | activity-6th-request-429 |
| 49 | `49-preferences-get-customer-a.json` | preferences-get-customer-a |
| 50 | `50-preferences-get-personalisation-off.json` | preferences-get-personalisation-off |
| 51 | `51-flag-off-events-204.json` | flag-off-events-204 |
| 52 | `52-flag-off-activity-delete-200.json` | flag-off-activity-delete-200 |
| 53 | `53-flag-off-businesses-still-200.json` | flag-off-businesses-still-200 |
| 54 | `54-flag-on-again-events-204.json` | flag-on-again-events-204 |
| 55 | `55-reaction-put-upvote.json` | reaction-put-upvote |
| 56 | `56-reaction-put-celebrate.json` | reaction-put-celebrate |
| 57 | `57-reaction-put-love.json` | reaction-put-love |
| 58 | `58-reaction-put-neutral.json` | reaction-put-neutral |
| 59 | `59-reaction-put-downvote.json` | reaction-put-downvote |
| 60 | `60-reaction-replace-1-put-love.json` | reaction-replace-1-put-love |
| 61 | `61-reaction-replace-2-put-upvote.json` | reaction-replace-2-put-upvote |
| 62 | `62-reaction-put-same-twice.json` | reaction-put-same-twice |
| 63 | `63-reaction-delete.json` | reaction-delete |
| 64 | `64-reaction-delete-twice.json` | reaction-delete-twice |
| 65 | `65-reaction-put-no-token-401.json` | reaction-put-no-token-401 |
| 66 | `66-reaction-delete-no-token-401.json` | reaction-delete-no-token-401 |
| 67 | `67-reaction-put-unknown-post-404.json` | reaction-put-unknown-post-404 |
| 68 | `68-reaction-delete-unknown-post-404.json` | reaction-delete-unknown-post-404 |
| 69 | `69-reaction-put-unlisted-tenant-unfollowed-404.json` | reaction-put-unlisted-tenant-unfollowed-404 |
| 70 | `70-reaction-delete-unlisted-tenant-unfollowed-404.json` | reaction-delete-unlisted-tenant-unfollowed-404 |
| 71 | `71-reaction-put-archived-post-404.json` | reaction-put-archived-post-404 |
| 72 | `72-reaction-delete-archived-post-404.json` | reaction-delete-archived-post-404 |
| 73 | `73-reaction-put-draft-post-404.json` | reaction-put-draft-post-404 |
| 74 | `74-reaction-delete-draft-post-404.json` | reaction-delete-draft-post-404 |
| 75 | `75-reaction-put-suspended-tenant-404.json` | reaction-put-suspended-tenant-404 |
| 76 | `76-reaction-delete-suspended-tenant-404.json` | reaction-delete-suspended-tenant-404 |
| 77 | `77-reaction-put-malformed-uuid-422.json` | reaction-put-malformed-uuid-422 |
| 78 | `78-reaction-put-422-unknown-type.json` | reaction-put-422-unknown-type |
| 79 | `79-reaction-put-422-extra-key.json` | reaction-put-422-extra-key |
| 80 | `80-reaction-put-422-missing-type.json` | reaction-put-422-missing-type |
| 81 | `81-reaction-61st-put-429.json` | reaction-61st-put-429 |
| 82 | `82-reaction-62nd-delete-429.json` | reaction-62nd-delete-429 |
| 83 | `83-channels-detail-unlisted-tenant-follower-200.json` | channels-detail-unlisted-tenant-follower-200 |
| 84 | `84-channels-detail-unlisted-tenant-unfollowed-404.json` | channels-detail-unlisted-tenant-unfollowed-404 |
| 85 | `85-channels-detail-unknown-404.json` | channels-detail-unknown-404 |
| 86 | `86-reaction-put-unlisted-tenant-follower-200.json` | reaction-put-unlisted-tenant-follower-200 |
| 87 | `87-privacy-1-a-column-before.json` | privacy-1-a-column-before |
| 88 | `88-privacy-2-e-put-celebrate.json` | privacy-2-e-put-celebrate |
| 89 | `89-privacy-3-holdout-put-love.json` | privacy-3-holdout-put-love |
| 90 | `90-privacy-4-b-put-upvote.json` | privacy-4-b-put-upvote |
| 91 | `91-privacy-5-a-put-downvote.json` | privacy-5-a-put-downvote |
| 92 | `92-privacy-6-a-detail.json` | privacy-6-a-detail |
| 93 | `93-privacy-7-b-detail.json` | privacy-7-b-detail |
| 94 | `94-privacy-8-third-detail.json` | privacy-8-third-detail |
| 95 | `95-privacy-9-a-channels-list.json` | privacy-9-a-channels-list |
| 96 | `96-privacy-10-b-channels-list.json` | privacy-10-b-channels-list |
| 97 | `97-privacy-11-a-column-after-downvote.json` | privacy-11-a-column-after-downvote |
| 98 | `98-privacy-12-b-column.json` | privacy-12-b-column |
| 99 | `99-privacy-13-third-column.json` | privacy-13-third-column |
| 100 | `100-privacy-14-a-undo-delete-reaction.json` | privacy-14-a-undo-delete-reaction |
| 101 | `101-privacy-15-a-column-after-undo.json` | privacy-15-a-column-after-undo |
| 102 | `102-privacy-16-neutral-put.json` | privacy-16-neutral-put |
| 103 | `103-privacy-17-neutral-customer-column.json` | privacy-17-neutral-customer-column |
| 104 | `104-privacy-18-posts-column-engagement-sibling.json` | privacy-18-posts-column-engagement-sibling |
| 105 | `105-clear-1-put-upvote.json` | clear-1-put-upvote |
| 106 | `106-clear-2-delete-activity.json` | clear-2-delete-activity |
| 107 | `107-clear-3-detail-still-shows-reaction.json` | clear-3-detail-still-shows-reaction |
| 108 | `108-unlist-1-put-love.json` | unlist-1-put-love |
| 109 | `109-unlist-2-permalink-before-200.json` | unlist-2-permalink-before-200 |
| 110 | `110-unlist-3-permalink-after-404.json` | unlist-3-permalink-after-404 |
| 111 | `111-unlist-4-put-after-404.json` | unlist-4-put-after-404 |
| 112 | `112-unlist-5-delete-after.json` | unlist-5-delete-after |
| 113 | `113-permalink-200.json` | permalink-200 |
| 114 | `114-permalink-200-with-token-ignored.json` | permalink-200-with-token-ignored |
| 115 | `115-permalink-404-unlisted-tenant.json` | permalink-404-unlisted-tenant |
| 116 | `116-permalink-404-archived.json` | permalink-404-archived |
| 117 | `117-permalink-404-draft.json` | permalink-404-draft |
| 118 | `118-permalink-404-suspended-tenant.json` | permalink-404-suspended-tenant |
| 119 | `119-permalink-404-unknown.json` | permalink-404-unknown |
| 120 | `120-permalink-422-malformed-uuid.json` | permalink-422-malformed-uuid |
| 121 | `121-permalink-121st-request-429.json` | permalink-121st-request-429 |
| 122 | `122-attribution-guest-chat-message.json` | attribution-guest-chat-message |
| 123 | `123-attribution-guest-reused-session-keeps-source.json` | attribution-guest-reused-session-keeps-source |
| 124 | `124-attribution-customer-a-conversations-message.json` | attribution-customer-a-conversations-message |
| 125 | `125-attribution-malformed-source-list-200.json` | attribution-malformed-source-list-200 |
| 126 | `126-attribution-malformed-source-meta-string-200.json` | attribution-malformed-source-meta-string-200 |
| 127 | `127-attribution-unknown-source-200.json` | attribution-unknown-source-200 |
| 128 | `128-attribution-bad-post-id-200.json` | attribution-bad-post-id-200 |
| 129 | `129-attribution-sessions-bootstrap-exposes-source.json` | attribution-sessions-bootstrap-exposes-source |
| 130 | `130-attribution-customer-conversations-list-no-source.json` | attribution-customer-conversations-list-no-source |
| 131 | `131-dark-reaction-put-404.json` | dark-reaction-put-404 |
| 132 | `132-dark-reaction-delete-404.json` | dark-reaction-delete-404 |
| 133 | `133-dark-reaction-put-no-token-404.json` | dark-reaction-put-no-token-404 |
| 134 | `134-dark-reaction-put-malformed-json-422.json` | dark-reaction-put-malformed-json-422 |
| 135 | `135-dark-reaction-put-wrong-type-404.json` | dark-reaction-put-wrong-type-404 |
| 136 | `136-dark-permalink-404.json` | dark-permalink-404 |
| 137 | `137-dark-channels-list.json` | dark-channels-list |
| 138 | `138-dark-channels-detail.json` | dark-channels-detail |
| 139 | `139-dark-explore-column.json` | dark-explore-column |
| 140 | `140-flag-on-again-reaction-put-200.json` | flag-on-again-reaction-put-200 |
| 141 | `141-channels-list-with-content.json` | channels-list-with-content (taken 2026-11-12 on `feature/channels-feed-full-content`, fresh scratch DB; slice, not the full script) |
| 142 | `142-channels-list-page1-pinned-first.json` | channels-list-page1-pinned-first (2026-11-12, fresh scratch DB, slice)|
| 143 | `143-channels-list-cursor-page-no-pinned.json` | channels-list-cursor-page-no-pinned (same run as 142) |
| 144 | `144-businesses-sort-newest.json` | businesses-sort-newest (2026-11-12, `feature/explore-sort-options`, fresh scratch DB; slice via `scripts/capture_explore_sort.py`) |
| 145 | `145-businesses-sort-az.json` | businesses-sort-az (same run; one item has `support_response_time` set, two are null) |
| 146 | `146-businesses-sort-az-page-2.json` | businesses-sort-az-page-2 (same run, `page=2&page_size=2`) |
| 147 | `147-businesses-sort-bogus-422.json` | businesses-sort-bogus-422 (same run) |

## Notes (DB row counts and limiter statuses)

- events-valid-batch-204: DB rows for A 0 -> 4 (4 events sent).
- events-duplicate-impression-204: 3 sent, 1 stored.
- events-invisible-subject-204: DB rows 5 -> 5.
- events-personalisation-off-204: DB rows 0 -> 0.
- events-personalisation-on-again-204: DB rows 0 -> 1.
- events limiter: first 30 requests statuses [204].
- activity-delete-200: DB rows for A 6 -> 0.
- activity limiter: first 5 requests statuses [200].
- flag-off pass: customer had 1 stored event(s) while the flag was ON.
- flag-off-events-204: DB rows 1 -> 1.
- flag-on-again-events-204: DB rows for that customer now 1.
- reaction replace: rows for (customer, post) after 5+2 PUTs = 1 (unique).
- reaction 404 bodies across 10 requests: 1 distinct body/bodies.
- R1 reaction rows after the 422s: 0 (nothing stored).
- reaction limiter: first 60 mixed PUT/DELETE statuses [200].
- follow of an unlisted tenant via the API answered 201.
- privacy proof DB: A's row now None; B's upvote; neutral customer's neutral.
- Clear activity: events 1 -> 0, reactions 1 -> 1.
- DELETE after tenant unlisted: DB reactions 1 -> 0.
- permalink 404 bodies across 5 requests: 1 distinct.
- permalink limiter: first 120 requests statuses [200].
- attribution-guest-chat-message: stored {"source": "explore_channel_post", "source_meta": {"page": null, "ranked": true, "reason": "following", "post_id": "a485e330-20b3-4452-ab6e-ca2f6857c432", "position": 2, "provider": null, "category_filter": null, "search_query_present": null, "channel_connection_id": null}}
- attribution-customer-a-conversations-message: stored {"source": "explore_channel_post", "source_meta": {"page": null, "ranked": true, "reason": "following", "post_id": "a485e330-20b3-4452-ab6e-ca2f6857c432", "position": 2, "provider": null, "category_filter": null, "search_query_present": null, "channel_connection_id": null}}
- attribution-malformed-source-list-200: stored {"source": "unknown", "source_meta": null}
- attribution-malformed-source-meta-string-200: stored {"source": "explore_channel_post", "source_meta": null}
- attribution-unknown-source-200: stored {"source": "unknown", "source_meta": null}
- attribution-bad-post-id-200: stored {"source": "explore_channel_post", "source_meta": {"page": null, "ranked": null, "reason": null, "post_id": null, "position": 1, "provider": null, "category_filter": null, "search_query_present": null, "channel_connection_id": null}}
- dark pass: B's DB row on the post is still upvote (the flag hides routes; it does not delete rows).

> B2 captures 55-140 were re-captured live on 2026-11-12 after the channels-list active-tenant fix.
