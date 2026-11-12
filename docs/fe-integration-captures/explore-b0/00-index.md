# Explore B0 live captures

Real responses from the running app (throwaway Postgres + Redis, API on :8100 with `BACKEND_CORS_ORIGINS` = the dashboard origin and one Vercel-preview-style origin). Regenerate with `python scripts/capture_explore_b0.py`. Bearer tokens are placeholders; emails are `*@example.com`; ids and slugs are throwaway.

| # | File | Scenario |
|---|---|---|
| 01 | `01-geo-countries.json` | geo-countries |
| 02 | `02-geo-ng-regions.json` | geo-ng-regions |
| 03 | `03-geo-ng-lagos-cities.json` | geo-ng-lagos-cities |
| 04 | `04-geo-gb-no-regions.json` | geo-gb-no-regions |
| 05 | `05-geo-lowercase-country.json` | geo-lowercase-country |
| 06 | `06-geo-unknown-country-422.json` | geo-unknown-country-422 |
| 07 | `07-geo-unknown-region-422.json` | geo-unknown-region-422 |
| 08 | `08-geo-region-on-gb-422.json` | geo-region-on-gb-422 |
| 09 | `09-geo-missing-country-422.json` | geo-missing-country-422 |
| 10 | `10-geo-if-none-match-304.json` | geo-if-none-match-304 |
| 11 | `11-geo-cors-get-dashboard-origin.json` | geo-cors-get-dashboard-origin |
| 12 | `12-geo-cors-preflight-dashboard-origin.json` | geo-cors-preflight-dashboard-origin |
| 13 | `13-geo-cors-get-preview-origin.json` | geo-cors-get-preview-origin |
| 14 | `14-geo-cors-preflight-preview-origin.json` | geo-cors-preflight-preview-origin |
| 15 | `15-geo-cors-get-unlisted-origin.json` | geo-cors-get-unlisted-origin |
| 16 | `16-geo-cors-preflight-unlisted-origin.json` | geo-cors-preflight-unlisted-origin |
| 17 | `17-tenant-get-before-all-null.json` | tenant-get-before-all-null |
| 18 | `18-tenant-put-full-location.json` | tenant-put-full-location |
| 19 | `19-tenant-put-service-reach-only.json` | tenant-put-service-reach-only |
| 20 | `20-tenant-put-country-change-cascade.json` | tenant-put-country-change-cascade |
| 21 | `21-tenant-put-setup-ng-lagos-ikeja.json` | tenant-put-setup-ng-lagos-ikeja |
| 22 | `22-tenant-put-country-null.json` | tenant-put-country-null |
| 23 | `23-tenant-put-region-without-country-422.json` | tenant-put-region-without-country-422 |
| 24 | `24-tenant-put-unknown-country-422.json` | tenant-put-unknown-country-422 |
| 25 | `25-tenant-put-unknown-region-422.json` | tenant-put-unknown-region-422 |
| 26 | `26-tenant-put-region-on-country-without-regions-422.json` | tenant-put-region-on-country-without-regions-422 |
| 27 | `27-tenant-put-city-without-region-422.json` | tenant-put-city-without-region-422 |
| 28 | `28-tenant-put-city-in-wrong-region-422.json` | tenant-put-city-in-wrong-region-422 |
| 29 | `29-tenant-put-41-char-region-slug-422.json` | tenant-put-41-char-region-slug-422 |
| 30 | `30-tenant-put-bad-service-reach-422.json` | tenant-put-bad-service-reach-422 |
| 31 | `31-tenant-put-empty-string-country-422.json` | tenant-put-empty-string-country-422 |
| 32 | `32-tenant-put-three-letter-country-422.json` | tenant-put-three-letter-country-422 |
| 33 | `33-tenant-put-unknown-key-422.json` | tenant-put-unknown-key-422 |
| 34 | `34-tenant-put-lowercase-country-200.json` | tenant-put-lowercase-country-200 |
| 35 | `35-tenant-put-service-reach-null.json` | tenant-put-service-reach-null |
| 36 | `36-tenant-put-dashboard-clear-country-all-null.json` | tenant-put-dashboard-clear-country-all-null |
| 37 | `37-tenant-support-agent-403.json` | tenant-support-agent-403 |
| 38 | `38-tenant-get-support-agent-403.json` | tenant-get-support-agent-403 |
| 39 | `39-tenant-put-no-token.json` | tenant-put-no-token |
| 40 | `40-tenant-get-no-token.json` | tenant-get-no-token |
| 41 | `41-tenant-get-with-stale-stored-slugs.json` | tenant-get-with-stale-stored-slugs |
| 42 | `42-tenant-put-unrelated-save-with-stale-slugs-200.json` | tenant-put-unrelated-save-with-stale-slugs-200 |
| 43 | `43-tenant-put-city-under-stale-region-422.json` | tenant-put-city-under-stale-region-422 |
| 44 | `44-tenant-put-back-to-valid-place.json` | tenant-put-back-to-valid-place |
| 45 | `45-directory-public-businesses.json` | directory-public-businesses |
| 46 | `46-directory-follow-tenant-a.json` | directory-follow-tenant-a |
| 47 | `47-directory-personal-businesses-followed-located.json` | directory-personal-businesses-followed-located |
| 48 | `48-customer-get-default-unset.json` | customer-get-default-unset |
| 49 | `49-customer-put-personalisation-off-on-unset.json` | customer-put-personalisation-off-on-unset |
| 50 | `50-customer-put-place-ng-lagos.json` | customer-put-place-ng-lagos |
| 51 | `51-customer-put-place-ng-lagos-ikeja.json` | customer-put-place-ng-lagos-ikeja |
| 52 | `52-customer-put-country-only.json` | customer-put-country-only |
| 53 | `53-customer-put-country-only-hint.json` | customer-put-country-only-hint |
| 54 | `54-customer-put-anywhere.json` | customer-put-anywhere |
| 55 | `55-customer-get-after-anywhere.json` | customer-get-after-anywhere |
| 56 | `56-customer-put-place-after-anywhere.json` | customer-put-place-after-anywhere |
| 57 | `57-customer-put-personalisation-on-on-place.json` | customer-put-personalisation-on-on-place |
| 58 | `58-customer-put-personalisation-off-on-place.json` | customer-put-personalisation-off-on-place |
| 59 | `59-customer-put-extra-country-name-422.json` | customer-put-extra-country-name-422 |
| 60 | `60-customer-put-unknown-country-422.json` | customer-put-unknown-country-422 |
| 61 | `61-customer-put-unknown-region-422.json` | customer-put-unknown-region-422 |
| 62 | `62-customer-put-location-without-country-422.json` | customer-put-location-without-country-422 |
| 63 | `63-customer-put-region-on-country-without-regions-422.json` | customer-put-region-on-country-without-regions-422 |
| 64 | `64-customer-put-city-without-region-422.json` | customer-put-city-without-region-422 |
| 65 | `65-customer-put-city-in-wrong-region-422.json` | customer-put-city-in-wrong-region-422 |
| 66 | `66-customer-put-three-letter-country-422.json` | customer-put-three-letter-country-422 |
| 67 | `67-customer-put-bad-source-422.json` | customer-put-bad-source-422 |
| 68 | `68-customer-put-personalisation-null-422.json` | customer-put-personalisation-null-422 |
| 69 | `69-customer-put-personalisation-string-422.json` | customer-put-personalisation-string-422 |
| 70 | `70-customer-put-empty-body-noop.json` | customer-put-empty-body-noop |
| 71 | `71-customer-put-unknown-top-level-key-422.json` | customer-put-unknown-top-level-key-422 |
| 72 | `72-customer-put-lowercase-country-200.json` | customer-put-lowercase-country-200 |
| 73 | `73-customer-get-stale-stored-region.json` | customer-get-stale-stored-region |
| 74 | `74-customer-put-41-char-region-slug-422.json` | customer-put-41-char-region-slug-422 |
| 75 | `75-customer-get-with-tenant-admin-token-401.json` | customer-get-with-tenant-admin-token-401 |
| 76 | `76-customer-get-no-token.json` | customer-get-no-token |
| 77 | `77-customer-put-no-token.json` | customer-put-no-token |
| 78 | `78-customer-put-eleventh-429.json` | customer-put-eleventh-429 |
| 79 | `79-customer-get-after-429.json` | customer-get-after-429 |

## Notes

- Rate limit: the first 10 PUTs for a fresh customer answered [200, 200, 200, 200, 200, 200, 200, 200, 200, 200] (succeeded: 10); the 11th answered 429.
- Seeding: tenant admin and support agent through the app's services (company self-registration sends a verification email and sets no password); customers are active `CustomerUser` rows logged in through the real customer login; stale-slug and directory-listing setup by direct SQL on the throwaway database.
