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
