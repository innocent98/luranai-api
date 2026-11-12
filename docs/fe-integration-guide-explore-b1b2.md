# FE integration guide: Explore B1 (ranked lists, events, privacy controls) and B2 (2026-11-12, DRAFT)

> **Captured LOCALLY against the app run from the feature branches (not staging). B1 and B2 were captured in two runs on two branches, see below.**
>
> **Verification basis (owner decision 2026-11-12): every body in this guide is a LOCAL capture from the #236 / #237 code. No staging captures were taken (Tasks 10 and 18 were skipped by the owner). Staging-only behaviour is verified by the owner clicking through the app on staging, not by captures. Staging has `CUSTOMER_FRONTEND_URL` set, so `share_url` is populated there (no local capture shows that environment). The staging-mode capture script (`scripts/capture_explore_staging.py`) stays committed for later.**

Audience: the chat client (customer app, the Explore tab). Contract version `explore-b1b2-v1` (with the F4 amendment:
`DELETE /customer/explore/activity` returns `200` with a JSON body). **This draft covers B1 (sections 1 to 7) and B2 (the "B2" part at the end, B2.1 to B2.10).**

Every body, status code, error string and header below was copied from a real response of the API running locally (B1
sections: the `feature/explore-b1b2-backend` branch; B2 sections: `feature/explore-b2-backend`, captures [55] to [140], on a fresh database, so ids differ between the two parts) (throwaway Postgres at the B1 migration head, a real throwaway Redis so the
`429` limiter captures are real, API on `:8101`, LLM never called), captured by `scripts/capture_explore_b1b2.py` into
`docs/captures/explore-b1b2/`. **`[NN]` is the capture file number** (`docs/captures/explore-b1b2/NN-*.json`; the index
`00-index.md` also lists the database row counts that were checked directly). Where a response list is shorter than the
real one, items were dropped from the array and nothing inside an item was changed; this is said at each place.

Placeholders: bearer tokens are `<jwt-placeholder>`; every id, slug, business name and timestamp comes from a scratch
database and is a **placeholder**, never real data; emails are `*@example.com`. Anything that could **not** be exercised
live is marked **not verified live** inline and in section 7.

**Auth in these captures (read this).** The customer login returns no token in the body; the session is the HttpOnly
cookie `customer_access_token` (see `docs/fe-integration-guide-customer-auth.md`). The capture script took the cookie
value and sent it back as `Authorization: Bearer`, which the server accepts. The chat client keeps doing whatever the
customer-auth guide says (cookies, `credentials: 'include'`, one refresh then retry on `401`); do not copy the Bearer
header from these captures. The browser cookie flow on these endpoints was not exercised here.

## 1. What B1 is, in the FE's terms

* **"More businesses" is now ranked per customer.** `GET /api/v1/customer/explore/businesses` returns the listed,
  active businesses in an order that depends on who is asking (follows, area, newness, category taste, featured), and
  each item says **why** it is there in a `reasons` list you can show as a small chip.
* **"Channel posts" column is ranked and capped.** `GET /api/v1/customer/explore/channel-posts` returns up to `limit`
  recent posts (last 30 days, at most 2 per business), best first, each with `reasons`. There is no paging; the full
  history stays on `GET /api/v1/customer/channels`.
* **Events.** `POST /api/v1/customer/explore/events` takes batches of "the customer saw / tapped / shared this". It
  always answers `204`; whether anything was stored is invisible to the client (see section 5).
* **Clear my Explore activity.** `DELETE /api/v1/customer/explore/activity` deletes the customer's stored events and
  answers `200` with a body that includes the copy to show.
* **The Personalise switch is now real.** `personalisation_enabled` (from the B0 preferences endpoints, unchanged) is
  honoured: when it is `false` the server stores no events for that customer and ranks without their profile. Shapes do
  not change either way.
* **Dark behind a flag:** events storage is behind `EXPLORE_EVENTS_ENABLED` (default ON). When it is OFF the events
  endpoint still answers `204` and stores nothing [51]; ranked reads and Clear are unaffected [52] [53]. The B2 flag
  (`EXPLORE_INTERACTIONS_ENABLED`, default ON) is covered in section B2.7.

## 2. Endpoints

All endpoints below need a customer session. Base: `/api/v1/customer/explore`.

| Endpoint | Success | Notes |
|---|---|---|
| `GET /businesses` | `200` | `Cache-Control: private, max-age=60` |
| `GET /channel-posts` | `200` | `Cache-Control: private, max-age=60` |
| `POST /events` | `204` empty body | 30 requests per 60 s per customer, then `429` |
| `DELETE /activity` | `200` with body | `Cache-Control: no-store`; 5 requests per 60 s per customer, then `429` |
| `GET`/`PUT /preferences` | `200` | unchanged from B0; `Cache-Control: no-store` |

### 2.1 `GET /businesses` (F1)

Query: `q` (string, at most 120), `category` (one of the 13 category values), `page` (>= 1, default 1),
`page_size` (1..50, default 12).

Request [02]: `GET /api/v1/customer/explore/businesses`, no body. Response `200`, headers [02]:

```
content-type: application/json
cache-control: private, max-age=60
vary: Cookie, Authorization, Origin
```

Body [02] (customer A: ranked, Lagos/Ikeja, follows Ife Bakes and Naija Ledger; **first 2 of the 6 items shown**):

```json
{
  "businesses": [
    {
      "tenant_id": "476be230-4471-4d3d-985d-4b6d7c642699",
      "public_slug": "ife-bakes",
      "display_name": "Ife Bakes",
      "is_private": false,
      "description": "Fresh pastries baked in Ikeja.",
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": true,
      "category": "food_beverage",
      "country_code": "NG",
      "region_slug": "lagos",
      "city_slug": "ikeja",
      "service_reach": "local",
      "created_at": "2026-04-26T13:26:17.325588Z",
      "is_followed": true,
      "reasons": [
        "following",
        "in_your_area",
        "featured"
      ]
    },
    {
      "tenant_id": "12a4b1ff-2130-461f-a369-63afbab6f354",
      "public_slug": "naija-ledger",
      "display_name": "Naija Ledger",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "software_saas",
      "country_code": "NG",
      "region_slug": null,
      "city_slug": null,
      "service_reach": "nationwide",
      "created_at": "2026-11-12T13:26:17.476617Z",
      "is_followed": true,
      "reasons": [
        "following",
        "new"
      ]
    }
  ],
  "total": 6,
  "page": 1,
  "page_size": 12,
  "total_pages": 1,
  "ranking_variant": "v1"
}
```

Notes:
* A ranked item is the public directory item (same keys as `GET /api/v1/public/businesses`) plus exactly two keys:
  `is_followed` and `reasons`. `is_private` is always `false` here.
* `created_at` has microseconds (`2026-04-26T13:22:48.298539Z`).
* `reasons` has 0 to 3 codes. Seen live: `following`, `in_your_area`, `featured`, `new`, `category_match` [02] [04] [07].
  Codes in the contract that were **not exercised live** (they need chats, ratings or popularity data that the local
  seed did not create): `chatted_recently`, `good_experience`, `popular_now`. Treat any unknown code as "no chip".
* Unlisted and suspended businesses are absent: the seed had 9 businesses, 2 unlisted and 1 suspended, and `total` is 6 [02].

`q` [03] (matches `lagos`; the only match is by name):

```json
{
  "businesses": [
    {
      "tenant_id": "7158dfc2-3525-407b-95f9-ab4b48645483",
      "public_slug": "lagos-fit-club",
      "display_name": "Lagos Fit Club",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "health_wellness",
      "country_code": "NG",
      "region_slug": "lagos",
      "city_slug": null,
      "service_reach": "local",
      "created_at": "2026-04-26T13:26:17.325588Z",
      "is_followed": false,
      "reasons": [
        "in_your_area"
      ]
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 12,
  "total_pages": 1,
  "ranking_variant": "v1"
}
```

`category` [04]:

```json
{
  "businesses": [
    {
      "tenant_id": "476be230-4471-4d3d-985d-4b6d7c642699",
      "public_slug": "ife-bakes",
      "display_name": "Ife Bakes",
      "is_private": false,
      "description": "Fresh pastries baked in Ikeja.",
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": true,
      "category": "food_beverage",
      "country_code": "NG",
      "region_slug": "lagos",
      "city_slug": "ikeja",
      "service_reach": "local",
      "created_at": "2026-04-26T13:26:17.325588Z",
      "is_followed": true,
      "reasons": [
        "following",
        "in_your_area",
        "featured"
      ]
    },
    {
      "tenant_id": "2bf0fead-4582-45ed-a57d-09d9cbe65eb6",
      "public_slug": "kano-grains",
      "display_name": "Kano Grains",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "food_beverage",
      "country_code": "NG",
      "region_slug": "kano",
      "city_slug": "kano-city",
      "service_reach": "nationwide",
      "created_at": "2026-04-26T13:26:17.325588Z",
      "is_followed": false,
      "reasons": [
        "category_match"
      ]
    }
  ],
  "total": 2,
  "page": 1,
  "page_size": 12,
  "total_pages": 1,
  "ranking_variant": "v1"
}
```

`page` [05] (`page_size=3&page=2`; **all 3 items shown**):

```json
{
  "businesses": [
    {
      "tenant_id": "7158dfc2-3525-407b-95f9-ab4b48645483",
      "public_slug": "lagos-fit-club",
      "display_name": "Lagos Fit Club",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "health_wellness",
      "country_code": "NG",
      "region_slug": "lagos",
      "city_slug": null,
      "service_reach": "local",
      "created_at": "2026-04-26T13:26:17.325588Z",
      "is_followed": false,
      "reasons": [
        "in_your_area"
      ]
    },
    {
      "tenant_id": "39fe3b8e-9aba-4003-b6ba-fa0dc7b4ad57",
      "public_slug": "global-pixels",
      "display_name": "Global Pixels",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "media_arts_entertainment",
      "country_code": "GB",
      "region_slug": null,
      "city_slug": null,
      "service_reach": "worldwide",
      "created_at": "2026-04-26T13:26:17.325588Z",
      "is_followed": false,
      "reasons": []
    },
    {
      "tenant_id": "195453ec-54cf-4fa1-aab5-f5c6642ac94c",
      "public_slug": "ibadan-tailors",
      "display_name": "Ibadan Tailors",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "retail_ecommerce",
      "country_code": "NG",
      "region_slug": "oyo",
      "city_slug": "ibadan",
      "service_reach": "local",
      "created_at": "2026-04-26T13:26:17.325588Z",
      "is_followed": false,
      "reasons": []
    }
  ],
  "total": 6,
  "page": 2,
  "page_size": 3,
  "total_pages": 2,
  "ranking_variant": "v1"
}
```

A page past the end [06] is a `200` with an empty list, and `total` and `total_pages` still describe the whole result:

```json
{
  "businesses": [],
  "total": 6,
  "page": 9,
  "page_size": 3,
  "total_pages": 2,
  "ranking_variant": "v1"
}
```

Another customer sees a different order and different reasons [07] (customer B, Ibadan; **first 2 of 6 items**):

```json
{
  "businesses": [
    {
      "tenant_id": "195453ec-54cf-4fa1-aab5-f5c6642ac94c",
      "public_slug": "ibadan-tailors",
      "display_name": "Ibadan Tailors",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "retail_ecommerce",
      "country_code": "NG",
      "region_slug": "oyo",
      "city_slug": "ibadan",
      "service_reach": "local",
      "created_at": "2026-04-26T13:26:17.325588Z",
      "is_followed": true,
      "reasons": [
        "following",
        "in_your_area"
      ]
    },
    {
      "tenant_id": "12a4b1ff-2130-461f-a369-63afbab6f354",
      "public_slug": "naija-ledger",
      "display_name": "Naija Ledger",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "software_saas",
      "country_code": "NG",
      "region_slug": null,
      "city_slug": null,
      "service_reach": "nationwide",
      "created_at": "2026-11-12T13:26:17.476617Z",
      "is_followed": false,
      "reasons": [
        "new"
      ]
    }
  ],
  "total": 6,
  "page": 1,
  "page_size": 12,
  "total_pages": 1,
  "ranking_variant": "v1"
}
```

Errors:

| Case | Capture | Status | Body |
|---|---|---|---|
| `category=nonsense` | [08] | `422` | `detail` array, `loc` `["query","category"]` (message lists the 13 values) |
| `page_size=51` | [09] | `422` | below |
| `page=0` | [10] | `422` | below |
| `q` of 121 characters | [11] | `422` | `loc` `["query","q"]`, `msg` `String should have at most 120 characters` |
| no token | [12] | `401` | below |

[09]:

```json
{
  "detail": [
    {
      "type": "less_than_equal",
      "loc": [
        "query",
        "page_size"
      ],
      "msg": "Input should be less than or equal to 50",
      "input": "51",
      "ctx": {
        "le": 50
      }
    }
  ]
}
```

[10]:

```json
{
  "detail": [
    {
      "type": "greater_than_equal",
      "loc": [
        "query",
        "page"
      ],
      "msg": "Input should be greater than or equal to 1",
      "input": "0",
      "ctx": {
        "ge": 1
      }
    }
  ]
}
```

[12] (headers: `www-authenticate: Bearer`):

```json
{
  "detail": "Could not validate customer credentials"
}
```

Customer with Personalise OFF [13] has the **same shape** (not verified live that the *order* ignores their profile:
that customer had no follows and no place, so the capture proves the shape only). A customer in the holdout [14] also
gets the same shape; `ranking_variant` is `default` instead of `v1`:

```json
{
  "businesses": [
    {
      "tenant_id": "476be230-4471-4d3d-985d-4b6d7c642699",
      "public_slug": "ife-bakes",
      "display_name": "Ife Bakes",
      "is_private": false,
      "description": "Fresh pastries baked in Ikeja.",
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": true,
      "category": "food_beverage",
      "country_code": "NG",
      "region_slug": "lagos",
      "city_slug": "ikeja",
      "service_reach": "local",
      "created_at": "2026-04-26T13:26:17.325588Z",
      "is_followed": true,
      "reasons": [
        "following",
        "in_your_area",
        "featured"
      ]
    },
    {
      "tenant_id": "12a4b1ff-2130-461f-a369-63afbab6f354",
      "public_slug": "naija-ledger",
      "display_name": "Naija Ledger",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "software_saas",
      "country_code": "NG",
      "region_slug": null,
      "city_slug": null,
      "service_reach": "nationwide",
      "created_at": "2026-11-12T13:26:17.476617Z",
      "is_followed": false,
      "reasons": [
        "new"
      ]
    }
  ],
  "total": 6,
  "page": 1,
  "page_size": 12,
  "total_pages": 1,
  "ranking_variant": "default"
}
```

(first 2 of 6 items shown; note the holdout response **still carries `reasons`**.) The holdout customer was created by
drawing `uuid4()` values until the offline `ranking_variant_for(id)` returned `default`, so this is verified live.

### 2.2 `GET /channel-posts` (F2)

Query: `limit` (1..12, default 6). No paging.

Customer A [15], headers [15]:

```
content-type: application/json
cache-control: private, max-age=60
vary: Cookie, Authorization, Origin
```

Body (**first 2 of 6 posts shown**; the post order is `Weekend special` (3 hours old), then the pinned `New menu`, then
the posts of other businesses):

```json
{
  "posts": [
    {
      "id": "3da6fab2-aff6-4f1a-844c-58b06d78a367",
      "tenant_id": "476be230-4471-4d3d-985d-4b6d7c642699",
      "business_name": "Ife Bakes",
      "business_slug": "ife-bakes",
      "business_logo_url": null,
      "title": "Weekend special",
      "excerpt": "Weekend special: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": false,
      "is_following": true,
      "published_at": "2026-11-12T10:26:21.971929Z",
      "reasons": [
        "following",
        "in_your_area"
      ]
    },
    {
      "id": "7e8dfabf-0451-4e95-b643-4d302f6a341b",
      "tenant_id": "476be230-4471-4d3d-985d-4b6d7c642699",
      "business_name": "Ife Bakes",
      "business_slug": "ife-bakes",
      "business_logo_url": null,
      "title": "New menu",
      "excerpt": "New menu: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": true,
      "is_following": true,
      "published_at": "2026-11-11T07:26:21.962565Z",
      "reasons": [
        "following",
        "in_your_area"
      ]
    }
  ],
  "ranking_variant": "v1"
}
```

What was left out of the list, as the seed designed it: a post older than 30 days, a draft, and a post of an unlisted
business are not in the column [15].

`limit=2` [16] returns the first 2 of the same ranking. Errors: `limit=13` [17] and `limit=0` [18] are native `422`s
(`loc` `["query","limit"]`):

```json
{
  "detail": [
    {
      "type": "less_than_equal",
      "loc": [
        "query",
        "limit"
      ],
      "msg": "Input should be less than or equal to 12",
      "input": "13",
      "ctx": {
        "le": 12
      }
    }
  ]
}
```

No token [19] is the same `401` as above.

**Empty column** [01]: when no listed active business has a published post in the last 30 days, the answer is `200`
with an empty list (this was captured before any post was seeded):

```json
{
  "posts": [],
  "ranking_variant": "v1"
}
```

Customer with Personalise OFF [20]: same shape, all `reasons` empty (not a proof of anything beyond shape, see 2.1).
Holdout customer [21]: `ranking_variant` is `default`, the pinned post is first, and `reasons` are still filled in.

### 2.3 `POST /events` (F3)

Valid batch [22]: request body (customer A), response `204`, empty body, headers [22]:

```json
{
  "ranking_variant": "v1",
  "events": [
    {
      "type": "impression",
      "subject_type": "post",
      "surface": "explore_posts",
      "position": 2,
      "occurred_at": "2026-11-12T12:00:00Z",
      "subject_id": "3da6fab2-aff6-4f1a-844c-58b06d78a367"
    },
    {
      "type": "share",
      "subject_type": "post",
      "surface": "post_detail",
      "method": "copy",
      "subject_id": "3da6fab2-aff6-4f1a-844c-58b06d78a367"
    },
    {
      "type": "visit",
      "subject_type": "page",
      "surface": "explore_businesses"
    },
    {
      "type": "tap",
      "subject_type": "business",
      "surface": "explore_businesses",
      "position": 1,
      "subject_id": "195453ec-54cf-4fa1-aab5-f5c6642ac94c"
    }
  ]
}
```

```
vary: Origin
```

Verified directly in the database: customer A had 0 `explore_events` rows before and 4 after; all 4 events were stored.

Enums: `type` is `visit | impression | tap | message_start | share | hide`; `subject_type` is `post | business | page`;
`surface` is `explore_posts | explore_businesses | channels_page | post_detail`; `method` is `native | copy`; `position`
0..999. `subject_id` is the post `id` (post subject) or the ranked item's `tenant_id` (business subject), and is
**omitted** for `page`. `events` holds 1 to 50 items. Unknown keys, at the batch level or inside an event, are ignored
and still answer `204` [38]. `occurred_at` is accepted but the server clock is what is stored.

**What is stored (live checks):**

| Case | Capture | Result |
|---|---|---|
| three identical impressions (same post, surface, hour) in one batch | [23] | `204`; DB rows 4 -> 5, so **1 stored** |
| impression on a post of an unlisted business | [24] | `204`; DB rows unchanged (5 -> 5) |
| customer with Personalise OFF | [40] | `204`; DB rows 0 -> 0 |
| same customer after switching Personalise ON [41] | [42] | `204`; DB rows 0 -> 1 |
| `EXPLORE_EVENTS_ENABLED=false` (server restarted for this pass) | [51] | `204`; DB rows 1 -> 1 |

The response is `204` in every one of those cases, so the client cannot tell stored from dropped.

**Validation errors.** Every matrix breach is `422` with `loc` `["body","events",<index>]` and a `msg` starting with
`Value error, `. The seven messages, each from a real response:

| Capture | Request event (relevant keys) | `msg` |
|---|---|---|
| [25] | `impression` + `post`, no `subject_id` | `Value error, subject_id is required for post and business subjects` |
| [26] | `visit` + `page` with a `subject_id` | `Value error, subject_id must be omitted for page subjects` |
| [27] | `visit` + `post` | `Value error, visit events must use the page subject` |
| [28] | `share` + `business` | `Value error, share events must use the post subject` |
| [29] | `share` + `post`, no `method` | `Value error, method is required for share events` |
| [30] | `tap` + `post` with `method` | `Value error, method is only valid for share events` |
| [31] | `impression` + `page` | `Value error, page subjects only support visit events` |

Full body of [25]:

```json
{
  "detail": [
    {
      "type": "value_error",
      "loc": [
        "body",
        "events",
        0
      ],
      "msg": "Value error, subject_id is required for post and business subjects",
      "input": {
        "type": "impression",
        "subject_type": "post",
        "surface": "explore_posts"
      },
      "ctx": {
        "error": {}
      }
    }
  ]
}
```

Other `422`s:

| Case | Capture | `loc` | `msg` |
|---|---|---|---|
| unknown `type` | [32] | `["body","events",0,"type"]` | `Input should be 'visit', 'impression', 'tap', 'message_start', 'share' or 'hide'` |
| unknown `surface` | [33] | `["body","events",0,"surface"]` | `Input should be 'explore_posts', 'explore_businesses', 'channels_page' or 'post_detail'` |
| 51 events | [34] | `["body","events"]` | `List should have at most 50 items after validation, not 51` |
| 0 events | [35] | `["body","events"]` | `List should have at least 1 item after validation, not 0` |
| no `events` key | [36] | `["body","events"]` | `Field required` |
| `position` 1000 | [37] | `["body","events",0,"position"]` | `Input should be less than or equal to 999` |

[34] echoes all 51 events back in `detail[0].input`; the capture file keeps only the first 2 (array items dropped).
No token [39] is the `401` shown in 2.1.

**`429`** [44]: customer sends 30 valid requests in 60 s (30 x `204`), the 31st gets, with header `retry-after: 60`:

```json
{
  "detail": {
    "error": "Rate limit exceeded",
    "limit": 30,
    "window_seconds": 60,
    "retry_after_seconds": 60
  }
}
```

The limiter runs before body validation, so a `422` batch also spends one of the 30. A `401` spends nothing.

### 2.4 `DELETE /activity` (F4)

Request [45]: `DELETE /api/v1/customer/explore/activity`, no body. Customer A had 6 stored events; direct DB count afterwards: 0. Response
`200`, headers [45]:

```
content-type: application/json
cache-control: no-store
vary: Origin
```

```json
{
  "deleted": {
    "events": 6
  },
  "reactions_deleted": false,
  "message": "Your Explore activity history was cleared. Your reactions were not removed; remove a reaction from the post itself."
}
```

Second call [46] (nothing left): still `200`:

```json
{
  "deleted": {
    "events": 0
  },
  "reactions_deleted": false,
  "message": "Your Explore activity history was cleared. Your reactions were not removed; remove a reaction from the post itself."
}
```

Not gated by the events flag [52]: with `EXPLORE_EVENTS_ENABLED=false` the call deleted the 1 row stored before:

```json
{
  "deleted": {
    "events": 1
  },
  "reactions_deleted": false,
  "message": "Your Explore activity history was cleared. Your reactions were not removed; remove a reaction from the post itself."
}
```

No token [47]: `401` as above. Sixth request in 60 s [48], header `retry-after: 60`:

```json
{
  "detail": {
    "error": "Rate limit exceeded",
    "limit": 5,
    "window_seconds": 60,
    "retry_after_seconds": 60
  }
}
```

### 2.5 Preferences (F9, unchanged shape)

[49] customer A (`GET`), [50] customer with Personalise OFF (and no place):

```json
{
  "location": {
    "country_code": "NG",
    "country_name": "Nigeria",
    "region_slug": "lagos",
    "region_name": "Lagos",
    "city_slug": "ikeja",
    "city_name": "Ikeja",
    "source": "user"
  },
  "location_choice": "place",
  "personalisation_enabled": true
}
```

```json
{
  "location": null,
  "location_choice": "unset",
  "personalisation_enabled": false
}
```

Switching it back on [41] returns the same shape with `personalisation_enabled: true`. `Cache-Control: no-store`.

## 3. Error shapes the FE must handle

| Status | Where | Body (copied from captures) |
|---|---|---|
| `401` | every endpoint without a valid session [12] [19] [39] [47] | `{"detail": "Could not validate customer credentials"}`, header `www-authenticate: Bearer` |
| `422` | bad query or body | native FastAPI: `{"detail": [{"type", "loc", "msg", "input", ...}]}`; read only `loc` and `msg`. `ctx` is present on some, and for the matrix errors it is `{"error": {}}`. There is **no `url` key** in these captures. |
| `429` | events [44], activity [48] | `{"detail": {"error": "Rate limit exceeded", "limit": <n>, "window_seconds": 60, "retry_after_seconds": 60}}`, header `retry-after: 60`. `limit` is 30 for events and 5 for activity. |

No `403` or `404` appeared in any capture of these endpoints. Events and Clear never return an error for a business or post the
customer cannot see: events for them are dropped silently.

## 4. Field-nesting traps

* A ranked business item is the **flat** directory item plus `is_followed` and `reasons`. Nothing is nested.
* A ranked post is the channel-post summary plus `reasons`, in a `posts` list next to `ranking_variant`. Business
  fields on a post are flat and prefixed: `business_name`, `business_slug`, `business_logo_url`.
* `reasons` is always present and may be an empty list.
* `ranking_variant` (`v1` or `default`) is a **top-level sibling** of the list and not inside any item. The server
  derives it itself: the `ranking_variant` you send in an events body is advisory and not trusted.
* `business_slug` and `business_logo_url` can be `null`; check before building links.
* The events endpoint returns an empty body (`204`); do not call `.json()` on it.
* `DELETE /activity` is `200` **with** a body (not `204`). `deleted.events` is a number inside an object.
* B1 posts have no `engagement` key [15]; with B2 it is a sibling of the post fields (section B2.3), `share_url` can be `null`, and the F5 reaction response IS the engagement object (not wrapped).

## 5. State and polling guidance

* Ranked responses are cacheable privately for 60 seconds (`Cache-Control: private, max-age=60`). Re-fetch on pull to
  refresh, not on every render.
* Pagination on businesses is page numbers: stop when `page >= total_pages` or when a page comes back empty.
* Events are **fire and forget batches**. Collect impressions and taps locally and flush on a timer (suggest every
  5 to 10 seconds, at most 50 per request) and on page hide (`visibilitychange` / `pagehide`, using `fetch` with
  `keepalive: true`). On any failure (network, `429`, `5xx`) **drop the batch**; never queue or retry. Stay far below 30
  requests a minute.
* Send each impression once per visible card per session; the server also collapses repeats within the same hour [23].
* Stop sending events entirely while the Personalise switch is off. The server also ignores them [40], but not sending
  saves requests and is the honest behaviour.
* After a successful Clear, drop any events still waiting in the local buffer.

## 6. UX consequences the FE must surface

1. **Clear my Explore activity deletes events, not reactions.** The `message` in the response says so; show it. Do not
   write copy that promises reactions are removed (reactions are covered in section B2; the B2 captures [106] [107] show they survive).
2. **Turning Personalise off does not delete past events.** Offer "Clear my Explore activity" next to the switch and say
   so in the copy.
3. **Stop sending events when Personalise is off** (see section 5), and do not tell the customer the app "stopped
   collecting" until the switch has actually saved.
4. **The client cannot tell whether an event was stored** (always `204`). Never show "saved" feedback for events.
5. **Show `reasons` as at most one or two soft chips**, translated by the client (for example `in_your_area` as "Near
   you"). Ignore unknown codes. Never show `reasons` as a promise ("because you follow X") unless the code is
   `following`.
6. **A `429` on events: drop silently. A `429` on Clear: tell the customer to try again in a minute** (`retry-after: 60`).
7. **An empty posts column [01] is a valid state.** Hide the column or show a calm empty state; do not treat it as an
   error.
8. **`ranking_variant: default` customers are a measurement holdout.** Render the same UI; do not branch on it.

## 7. Verification table

All statuses below refer to LOCAL captures; none were taken on staging (see the verification basis at the top). "verified live" means verified against the app running locally.

| Behaviour | Status | Evidence |
|---|---|---|
| businesses default, `q`, `category`, `page=2`, page past the end | verified live | [02] [03] [04] [05] [06] |
| different customer, different order and reasons | verified live | [02] [07] |
| bad category, `page_size=51`, `page=0`, long `q`, no token | verified live | [08] [09] [10] [11] [12] |
| `Cache-Control: private, max-age=60`, `Vary` on F1/F2 | verified live (see discrepancy 1) | [02] [15] |
| Personalise OFF: same response shape | verified live | [13] [20] |
| Personalise OFF: ranking ignores the customer's profile | **not verified live** (the capture customer had no follows or place) | n/a |
| holdout customer gets `ranking_variant: default` | verified live (customer drawn offline to be in the holdout) | [14] [21] |
| posts default, `limit=2`, `limit=13`, `limit=0`, no token | verified live | [15] [16] [17] [18] [19] |
| posts: old (>30 d), draft and unlisted-business posts excluded; pinned included | verified live | [15] |
| empty column | verified live | [01] |
| reasons `chatted_recently`, `good_experience`, `popular_now` | **not verified live** (no chats, ratings or events history in the seed) | n/a |
| valid events batch stored (DB count) | verified live | [22] |
| duplicate impression collapse (DB count) | verified live | [23] |
| unknown or invisible subject dropped, still `204` | verified live | [24] |
| all 7 matrix messages | verified live | [25] to [31] |
| unknown type, unknown surface, 51 events, 0 events, missing `events`, `position` 1000 | verified live | [32] to [37] |
| unknown extra keys ignored | verified live | [38] |
| events stored nothing with Personalise off, stored again after on | verified live (DB counts) | [40] [42] |
| events flag OFF: `204`, nothing stored | verified live (server restarted with the flag off) | [51] |
| Clear works with the flag off, ranked reads unaffected | verified live | [52] [53] |
| events `429` after 30 requests, `retry-after: 60` | verified live | [44] |
| Clear: `200` body, second call `events: 0` | verified live | [45] [46] |
| Clear `429` after 5 | verified live | [48] |
| `401`s | verified live | [12] [19] [39] [47] |
| 90-day retention delete | **not verified live** (cron; check the worker log after deploy) | n/a |
| events deleted on customer account deletion | **not verified live** (no customer deletion path exists) | n/a |
| Redis fail-open behaviour of the limiters | **not verified live** | n/a |
| cookie-based (browser) auth on these endpoints | **not verified live** (Bearer used by the script) | n/a |
| staging or production behaviour and latency | **not verified live** (local capture only) | n/a |

## Contract discrepancies

Real responses compared with the frozen contract in `docs/superpowers/plans/2026-11-12-explore-b1b2-backend.md`. Nothing
was edited on either side.

1. **`Vary` header.** Contract: `Vary: Cookie, Authorization`. Real [02] [15]: `Cookie, Authorization, Origin` (the CORS
   middleware appends `Origin`). Harmless; the F1/F2 `Cache-Control` matches.
2. **422 bodies have no `url` key.** The contract says native bodies carry `input`, `ctx` and `url`. Real bodies carry
   `type`, `loc`, `msg`, `input` and (sometimes) `ctx`; no `url` anywhere [09] [25] [32] [34]. The contract also says the
   FE reads only `loc` and `msg`, so this has no effect.
3. **`created_at` precision.** Contract example `2026-11-01T09:00:00Z`; real values carry microseconds
   (`2026-04-26T13:22:48.298539Z`) [02]. Parse as ISO 8601 with fractional seconds.
4. **Holdout responses still carry `reasons`** [14] [21]; the contract does not say whether they are empty in the
   holdout. Not a break, a point to confirm with the backend (if `reasons` should be empty in the holdout, it is not).
5. Everything else compared (F1 and F2 shapes, F3 `204`, all seven matrix messages, `422` for 51 and 0 events, the two
   `429` bodies and `retry-after: 60`, F4 `200` body and idempotent second call, Clear not gated by the flag) matched
   the contract.

## B2 (reactions, engagement, permalink, attribution)

Captures [55] to [140]. They were taken on `feature/explore-b2-backend` (B1 plus B2) against a **fresh** scratch database, so
every id and timestamp in this part is a different placeholder from the ones in the B1 sections above; do not try to match
ids across the two parts. `CUSTOMER_FRONTEND_URL` was set to the placeholder `https://chat.example.com` on the server, so
`share_url` values use that host. The model and retrieval were stubbed inside the server process (the LLM was never
called), so chat reply text is a stub; see section B2.6. Both B2 flags default ON; the dark pass is section B2.7.

### B2.1 What B2 is, in the FE's terms

* **Reactions.** A customer can react to a channel post with one of five types: `upvote`, `celebrate`, `love`, `neutral`,
  `downvote`. One reaction per customer per post; setting a new one replaces the old one.
* **`downvote` is private.** Only `upvote`, `celebrate` and `love` are ever counted or returned. A `downvote` (and a
  `neutral`) is visible **only to the customer who set it**, as their own `my_reaction`. In B2 a downvote also hides that one post
  from that customer's Explore posts column and nothing else.
* **`engagement` on every post.** The channel feed, the post detail and the Explore posts column all carry an `engagement`
  object (counts, the caller's own reaction, a share link).
* **Public share link.** `GET /api/v1/public/channels/{post_id}` needs no login. It is what a shared `/c/{post_id}` link on the
  chat app loads, for the preview and the logged-out page.
* **Attribution.** When a chat starts from a post, the chat client sends `source: "explore_channel_post"` and a `source_meta`
  object on the first message so the business can see where the chat came from.

### B2.2 Reactions (F5)

Both endpoints need the customer session and share one limiter (60 writes per minute per customer, PUT and DELETE together).

#### `PUT /api/v1/customer/channels/{post_id}/reaction`

Request body `{"type": "upvote" | "celebrate" | "love" | "neutral" | "downvote"}`. Response `200` is **the engagement object
itself** (not wrapped in anything), with `Content-Type: application/json`, no `Cache-Control`.

Request [55] and response [55] (customer R1, first reaction on a post nobody reacted to):

```json
{
  "type": "upvote"
}
```

```json
{
  "counts": {
    "upvote": 1,
    "celebrate": 0,
    "love": 0
  },
  "my_reaction": "upvote",
  "share_url": "https://chat.example.com/c/7420c0f7-dc8e-4dd3-80ac-8a412e406fe5"
}
```

The five types, in the order they were sent by the same customer on the same post (each replaced the one before) [55] to [59]:

| type sent | response `counts` | `my_reaction` | capture |
|---|---|---|---|
| `upvote` | `{"upvote": 1, "celebrate": 0, "love": 0}` | `"upvote"` | [55] |
| `celebrate` | `{"upvote": 0, "celebrate": 1, "love": 0}` | `"celebrate"` | [56] |
| `love` | `{"upvote": 0, "celebrate": 0, "love": 1}` | `"love"` | [57] |
| `neutral` | `{"upvote": 0, "celebrate": 0, "love": 0}` | `"neutral"` | [58] |
| `downvote` | `{"upvote": 0, "celebrate": 0, "love": 0}` | `"downvote"` | [59] |

Note [59]: after the `downvote` the counts are all zero **and there is no downvote count anywhere**; the only trace is
`my_reaction: "downvote"` in this customer's own response.

Replace [60] (`love`) then [61] (`upvote`): love goes 1 to 0, upvote 0 to 1, and the database holds exactly one row for the
(customer, post) pair:

```json
{
  "counts": {
    "upvote": 1,
    "celebrate": 0,
    "love": 0
  },
  "my_reaction": "upvote",
  "share_url": "https://chat.example.com/c/7420c0f7-dc8e-4dd3-80ac-8a412e406fe5"
}
```

Repeat the identical PUT [62]: `200`, same body, nothing changes:

```json
{
  "counts": {
    "upvote": 1,
    "celebrate": 0,
    "love": 0
  },
  "my_reaction": "upvote",
  "share_url": "https://chat.example.com/c/7420c0f7-dc8e-4dd3-80ac-8a412e406fe5"
}
```

#### `DELETE /api/v1/customer/channels/{post_id}/reaction` (Undo)

No body. `200` with the engagement object, `my_reaction: null` [63]. Idempotent: a second DELETE with nothing left is still `200` [64]:

```json
{
  "counts": {
    "upvote": 0,
    "celebrate": 0,
    "love": 0
  },
  "my_reaction": null,
  "share_url": "https://chat.example.com/c/7420c0f7-dc8e-4dd3-80ac-8a412e406fe5"
}
```

#### Errors on both endpoints

| Status | When | Body | Capture |
|---|---|---|---|
| `401` | no session | `{"detail": "Could not validate customer credentials"}`, header `www-authenticate: Bearer` | [65] [66] |
| `404` | post unknown, **or** its tenant is unlisted and the caller does not follow it, **or** the post is archived, a draft, or its tenant is suspended | `{"detail": "Channel post not found"}` | [67] to [76] |
| `404` | the whole feature is switched off (section B2.7) | `{"detail": "Not Found"}` | [131] [132] [133] |
| `422` | malformed `post_id` | native; `loc` is `["path","post_id"]` | [77] |
| `422` | unknown `type` | `loc` `["body","type"]`, `msg` `Input should be 'upvote', 'celebrate', 'love', 'neutral' or 'downvote'` | [78] |
| `422` | extra key in the body | `loc` `["body","x"]`, `msg` `Extra inputs are not permitted` | [79] |
| `422` | `type` missing | `loc` `["body","type"]`, `msg` `Field required` | [80] |
| `429` | more than 60 writes in 60 s | below | [81] [82] |

**The 404 is identical for every cause** (checked across 10 requests: one distinct body). The FE cannot and must not try to
tell "does not exist" from "you may not see it" (never a `403`). A rejected request stores nothing (R1 holds no row after the
422s).

`429` [81] (the 61st write after 30 PUT and 30 DELETE; the first 60 all answered `200`), header `retry-after: 60`; the same
bucket refuses a DELETE [82]:

```json
{
  "detail": {
    "error": "Rate limit exceeded",
    "limit": 60,
    "window_seconds": 60,
    "retry_after_seconds": 60
  }
}
```

**Trap: Undo after the post became invisible [108] to [112].** A customer reacted `love` to a post of a listed tenant [108]. The
tenant was then unlisted. A new `PUT` answers `404` [111]. The Undo `DELETE` **removes the customer's reaction row** (database
reactions for that customer: 1 before, 0 after) **but still answers `404`** [112], because the post is no longer visible:

```json
{
  "detail": "Channel post not found"
}
```

On a `404` to an Undo, drop the reaction from local state and remove the card; do not retry and do not show an error.

#### A follower of an unlisted tenant

A customer who **follows** an unlisted tenant still sees its posts and can react. `share_url` is `null` because an unlisted
business has no public link. Detail [83] (customer B):

```json
{
  "id": "f6716a85-6191-4edd-b62c-f7d24f53ebf9",
  "tenant_id": "b381a0d1-34b3-4a41-9b2c-f64ec78a1392",
  "business_name": "Quiet Clinic",
  "business_slug": "quiet-clinic",
  "business_logo_url": null,
  "title": "Quiet notice",
  "excerpt": "Quiet notice: a short preview of the update.",
  "cover_image_url": null,
  "cta_label": null,
  "cta_url": null,
  "is_pinned": false,
  "is_following": true,
  "published_at": "2026-11-12T10:28:43.624502Z",
  "engagement": {
    "counts": {
      "upvote": 0,
      "celebrate": 0,
      "love": 0
    },
    "my_reaction": null,
    "share_url": null
  },
  "content": "Quiet notice. Full content of the update, long enough to be valid."
}
```

PUT [86] by the same customer:

```json
{
  "counts": {
    "upvote": 0,
    "celebrate": 1,
    "love": 0
  },
  "my_reaction": "celebrate",
  "share_url": null
}
```

A customer who does **not** follow that tenant gets `404 {"detail": "Channel post not found"}` on the detail [84], the same as an
unknown id [85].

### B2.3 `engagement` on the feeds (F7)

`engagement` is a **sibling key of the post fields**: not inside any `meta`, not wrapped. It has exactly `counts`
(always `upvote`, `celebrate`, `love`, zeros included), `my_reaction` (`null`, or one of the five types, **the caller's own
only**) and `share_url` (string or `null`).

**`GET /api/v1/customer/channels`** [95] (customer A, `following_only` default; `has_more` is a sibling of `posts`). The three posts
are the complete response:

```json
{
  "posts": [
    {
      "id": "02251dd1-3e6b-4f93-9f7e-312099bc9900",
      "tenant_id": "d7e0e21f-2522-4b9a-8757-5086e8288e50",
      "business_name": "Ife Bakes",
      "business_slug": "ife-bakes",
      "business_logo_url": null,
      "title": "New menu",
      "excerpt": "New menu: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": true,
      "is_following": true,
      "published_at": "2026-11-11T08:28:43.589902Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 0,
          "love": 0
        },
        "my_reaction": null,
        "share_url": "https://chat.example.com/c/02251dd1-3e6b-4f93-9f7e-312099bc9900"
      }
    },
    {
      "id": "a485e330-20b3-4452-ab6e-ca2f6857c432",
      "tenant_id": "d7e0e21f-2522-4b9a-8757-5086e8288e50",
      "business_name": "Ife Bakes",
      "business_slug": "ife-bakes",
      "business_logo_url": null,
      "title": "Weekend special",
      "excerpt": "Weekend special: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": false,
      "is_following": true,
      "published_at": "2026-11-12T11:28:43.598470Z",
      "engagement": {
        "counts": {
          "upvote": 1,
          "celebrate": 1,
          "love": 1
        },
        "my_reaction": "downvote",
        "share_url": "https://chat.example.com/c/a485e330-20b3-4452-ab6e-ca2f6857c432"
      }
    },
    {
      "id": "19557ccf-9296-4f78-a5ad-ef7c2f5631e3",
      "tenant_id": "af751af3-a5b3-4d54-a923-0e0a1eff4cc1",
      "business_name": "Naija Ledger",
      "business_slug": "naija-ledger",
      "business_logo_url": null,
      "title": "Old changelog",
      "excerpt": "Old changelog: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": false,
      "is_following": true,
      "published_at": "2026-10-03T14:28:43.613187Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 0,
          "love": 0
        },
        "my_reaction": null,
        "share_url": "https://chat.example.com/c/19557ccf-9296-4f78-a5ad-ef7c2f5631e3"
      }
    }
  ],
  "has_more": false
}
```

In [95] the caller's own reactions are: [('New menu', None), ('Weekend special', 'downvote'), ('Old changelog', None)]. See B2.4 for the full A/B/third-customer proof.

**`GET /api/v1/customer/channels/{post_id}`** detail [92]: the same key, next to `content`:

```json
{
  "id": "a485e330-20b3-4452-ab6e-ca2f6857c432",
  "tenant_id": "d7e0e21f-2522-4b9a-8757-5086e8288e50",
  "business_name": "Ife Bakes",
  "business_slug": "ife-bakes",
  "business_logo_url": null,
  "title": "Weekend special",
  "excerpt": "Weekend special: a short preview of the update.",
  "cover_image_url": null,
  "cta_label": null,
  "cta_url": null,
  "is_pinned": false,
  "is_following": true,
  "published_at": "2026-11-12T11:28:43.598470Z",
  "engagement": {
    "counts": {
      "upvote": 1,
      "celebrate": 1,
      "love": 1
    },
    "my_reaction": "downvote",
    "share_url": "https://chat.example.com/c/a485e330-20b3-4452-ab6e-ca2f6857c432"
  },
  "content": "Weekend special. Full content of the update, long enough to be valid."
}
```

**`GET /api/v1/customer/explore/channel-posts`** [104] (`limit=2`): `engagement` sits next to `reasons`; `ranking_variant` is a top-level
sibling of `posts`:

```json
{
  "posts": [
    {
      "id": "7420c0f7-dc8e-4dd3-80ac-8a412e406fe5",
      "tenant_id": "f8ee2df7-7fdd-43f8-8c04-2c305e9b8553",
      "business_name": "Ibadan Tailors",
      "business_slug": "ibadan-tailors",
      "business_logo_url": null,
      "title": "Ankara collection",
      "excerpt": "Ankara collection: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": false,
      "is_following": true,
      "published_at": "2026-11-12T02:28:43.603977Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 0,
          "love": 0
        },
        "my_reaction": null,
        "share_url": "https://chat.example.com/c/7420c0f7-dc8e-4dd3-80ac-8a412e406fe5"
      },
      "reasons": [
        "following",
        "in_your_area"
      ]
    },
    {
      "id": "f6716a85-6191-4edd-b62c-f7d24f53ebf9",
      "tenant_id": "b381a0d1-34b3-4a41-9b2c-f64ec78a1392",
      "business_name": "Quiet Clinic",
      "business_slug": "quiet-clinic",
      "business_logo_url": null,
      "title": "Quiet notice",
      "excerpt": "Quiet notice: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": false,
      "is_following": true,
      "published_at": "2026-11-12T10:28:43.624502Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 1,
          "love": 0
        },
        "my_reaction": "celebrate",
        "share_url": null
      },
      "reasons": [
        "following"
      ]
    }
  ],
  "ranking_variant": "v1"
}
```

Cache: the Explore posts column keeps `Cache-Control: private, max-age=60` [87]; `/customer/channels` and its detail carry no `Cache-Control`
header [92] [95]. A column fetched before a reaction can therefore lag it by up to a minute: **apply the PUT/DELETE response to
local state** and do not re-fetch to confirm.

**Detail visibility [83] [84] [85]:** `404 {"detail": "Channel post not found"}` for an unknown post and for a post of an unlisted tenant the caller does not follow; `200` for a follower of that tenant.

**Fixed after the first capture: the list hides non-active tenants [96] [137].** The first capture of `GET /customer/channels?following_only=false&limit=30`
returned a post of the **suspended** tenant ("Closed cafe post"). The list now applies the same `ACTIVE` tenant rule in both its modes (`following_only` true and false), so that post is
absent from [96] and [137] (re-captured; the rest of those files is unchanged). A `404` on a reaction is still best read as "remove the card" (a post can become hidden after the list was fetched).

### B2.4 The privacy proof: downvote is private

One post, five customers. State after the reactions: B `upvote`, E `celebrate`, H `love`, **A `downvote`**, a third customer
nothing. Reaction responses [88] [89] [90] [91], then each customer reads the same post [92] [93] [94]:

| Viewer | `engagement.counts` | `my_reaction` | Capture |
|---|---|---|---|
| B (upvoted) | `{"upvote": 1, "celebrate": 1, "love": 1}` | `"upvote"` | [93] |
| A (downvoted) | `{"upvote": 1, "celebrate": 1, "love": 1}` | `"downvote"` | [92] |
| third customer (never reacted) | `{"upvote": 1, "celebrate": 1, "love": 1}` | `null` | [94] |

A's `PUT downvote` response [91]:

```json
{
  "counts": {
    "upvote": 1,
    "celebrate": 1,
    "love": 1
  },
  "my_reaction": "downvote",
  "share_url": "https://chat.example.com/c/a485e330-20b3-4452-ab6e-ca2f6857c432"
}
```

Explore posts column (`GET /customer/explore/channel-posts`):

* A before any reaction [87]: ['Weekend special', 'New menu', 'Morning classes', 'Harvest prices', 'Ankara collection', 'Photo contest']; `Weekend special` present: **True**.
* A after the downvote [97]: ['New menu', 'Morning classes', 'Harvest prices', 'Ankara collection', 'Photo contest']; `Weekend special` present: **False**.
* B (upvoted) [98]: ['Ankara collection', 'Quiet notice', 'Morning classes', 'Weekend special', 'Harvest prices', 'New menu']; `Weekend special` present: **True**.
* third customer [99]: ['Weekend special', 'New menu', 'Morning classes', 'Ankara collection', 'Harvest prices', 'Photo contest']; `Weekend special` present: **True**.
* A after Undo [101]: ['Weekend special', 'New menu', 'Morning classes', 'Harvest prices', 'Ankara collection', 'Photo contest']; `Weekend special` present: **True**.
* the neutral customer [103]: ['Weekend special', 'New menu', 'Morning classes', 'Ankara collection', 'Harvest prices', 'Photo contest']; `Weekend special` present: **True**.

So a downvote **hides that post from that customer's column only** and the post stays in everyone else's. Undo (`DELETE`) [100] restores
it for A [101]. The neutral reaction [102] is stored, never counted and never shown to anyone, and the customer's column still holds the
post [103]. Whether `neutral` has any ranking effect was **not** asserted live (shape only).

Database after the proof: A's row `none` (undone), B's `upvote`, the neutral customer's `neutral`.

### B2.5 Public permalink (F6) and Clear activity

#### `GET /api/v1/public/channels/{post_id}` (no auth)

Request [113]: no token. Response `200`, headers:

```
content-type: application/json
cache-control: public, max-age=60
vary: Origin
```

```json
{
  "id": "a485e330-20b3-4452-ab6e-ca2f6857c432",
  "title": "Weekend special",
  "excerpt": "Weekend special: a short preview of the update.",
  "cover_image_url": null,
  "business_name": "Ife Bakes",
  "business_slug": "ife-bakes",
  "business_logo_url": null,
  "published_at": "2026-11-12T11:28:43.598470Z",
  "counts": {
    "upvote": 1,
    "celebrate": 1,
    "love": 1
  }
}
```

Exact key set: `id`, `title`, `excerpt`, `cover_image_url`, `business_name`, `business_slug`, `business_logo_url`, `published_at`, `counts`.
There is **no** `tenant_id`, `content`, `my_reaction`, `cta_*`, `engagement` or `share_url`. A token is ignored [114]: the
body is identical and carries no `my_reaction`.

`Cache-Control: public, max-age=60` is on the `200` **only**; `404`, `422` and `429` carry none [115] [120] [121].

| Status | When | Body | Capture |
|---|---|---|---|
| `404` | tenant unlisted, post archived, post draft, tenant suspended, unknown id (one identical body) | `{"detail": "Channel post not found"}` | [115] to [119] |
| `404` | feature off | `{"detail": "Not Found"}` | [136] |
| `422` | `post_id` not a uuid | native, `loc` `["path","post_id"]` | [120] |
| `429` | more than 120 requests in 60 s from one IP | below | [121] |

```json
{
  "detail": {
    "error": "Rate limit exceeded",
    "limit": 120,
    "window_seconds": 60,
    "retry_after_seconds": 60
  }
}
```

(`retry-after: 60`; the first 120 requests after the counter was cleared all answered `200`.)

Unlisting takes effect at the origin at once [109] (`200`) to [110] (`404`). A CDN in front may keep serving the old `200` for up to
60 s; that was **not exercised** here.

#### Clear my Explore activity leaves reactions (F4)

Customer CLR reacted `upvote` [105], sent one event, then cleared [106]. Direct database check: events 1 to 0, reactions 1 to 1.
The reaction is still returned afterwards [107]. The body already says so:

```json
{
  "deleted": {
    "events": 1
  },
  "reactions_deleted": false,
  "message": "Your Explore activity history was cleared. Your reactions were not removed; remove a reaction from the post itself."
}
```

### B2.6 Chat attribution (F8)

Captured through the real routes with the model, retrieval and automation **stubbed inside the server process**
(`scripts/capture_stub_server.py`, the same three patches the unit tests use; the OpenAI key was replaced by an invalid
placeholder). The reply text and `token_breakdown` in these responses come from the stub (note the negative `completion_tokens`: that is a stub artifact, not a
real value). What is real is the request handling and the stored attribution, read back **directly from
`conversation_sessions`** (no customer endpoint exposes `source_meta`).

Sent as **top-level** keys of the body, on the first message of a new session only.

Guest, `POST /api/v1/chat/message`, no token [122]. Request body:

```json
{
  "message": "Is the weekend special still on?",
  "tenant_id": "d7e0e21f-2522-4b9a-8757-5086e8288e50",
  "user_identifier": "guest-capture-1",
  "source": "explore_channel_post",
  "source_meta": {
    "post_id": "a485e330-20b3-4452-ab6e-ca2f6857c432",
    "position": 2,
    "ranked": true,
    "reason": "following"
  }
}
```

Response `200` (trimmed to the keys that matter; the full body is in the capture):

```json
{
  "session_id": "86822a3d-106a-4b18-8093-d6ccd7a8bc63",
  "message": {
    "role": "assistant",
    "content": "Here is your answer (stubbed model reply).",
    "...": "id, session_id, retrieved_chunk_ids, token_count, attachments, reply_to, meta, created_at dropped here"
  },
  "user_message_attachments": [],
  "should_escalate": false,
  "escalation_reason": null,
  "ticket_id": null
}
```

Stored (direct database read) [122]:

```json
{
  "source": "explore_channel_post",
  "source_meta": {
    "page": null,
    "ranked": true,
    "reason": "following",
    "post_id": "a485e330-20b3-4452-ab6e-ca2f6857c432",
    "position": 2,
    "provider": null,
    "category_filter": null,
    "search_query_present": null,
    "channel_connection_id": null
  }
}
```

Signed-in customer A, `POST /api/v1/customer/conversations/message`, the path the Explore Message flow uses [124]. Same request keys plus
`Authorization`; the stored values are identical (`DB` read below):

```json
{
  "source": "explore_channel_post",
  "source_meta": {
    "page": null,
    "ranked": true,
    "reason": "following",
    "post_id": "a485e330-20b3-4452-ab6e-ca2f6857c432",
    "position": 2,
    "provider": null,
    "category_filter": null,
    "search_query_present": null,
    "channel_connection_id": null
  }
}
```

| Case | Result | Capture |
|---|---|---|
| second message in the same session with a different `source` | `200`, the first `source` and `source_meta` stay | [123] |
| `source` is a list (`["x"]`) | `200`, stored `source: "unknown"`, `source_meta: null` | [125] |
| `source_meta` is a string (`"abc"`) | `200`, stored `source: "explore_channel_post"`, `source_meta: null` | [126] |
| `source` is an unknown string (`"from_mars"`) | `200`, stored `source: "unknown"` | [127] |
| `source_meta.post_id` is not a uuid | `200`, stored `post_id: null`, the other keys kept | [128] |

Traps:

* `source_meta.post_id` is a **string** (uuid text), not a number and not an object.
* The stored `source_meta` always has the full set of keys (`page`, `ranked`, `reason`, `post_id`, `position`, `provider`,
  `category_filter`, `search_query_present`, `channel_connection_id`); keys you did not send are `null` [122].
* Attribution never fails a message: wrong types are stored as `unknown` / `null` and the answer is still `200`.
* The only existing response that shows `source` is the visitor bootstrap `POST /api/v1/chat/sessions` [129]
  (`"source": "explore_channel_post"`, **no** `source_meta` key). The customer's conversation list does not show either [130].
  The staff session endpoints also carry `source`; they need a staff login and were **not exercised**.
* **Deploy order: the backend ships to production before the chat client sends the new values.** An older backend coerces the unknown
  source to `unknown` and drops `source_meta` without any error, so attribution is silently lost.

### B2.7 The switched-off (dark) behaviour

The interactions flag `EXPLORE_INTERACTIONS_ENABLED` defaults ON. With it OFF (server restarted with it false) [131] to [139]:

| Request | Result | Capture |
|---|---|---|
| `PUT` / `DELETE` reaction | `404 {"detail": "Not Found"}` (not `Channel post not found`) | [131] [132] |
| `PUT` reaction with no token | `404`, not `401`: the flag check runs first | [133] |
| `GET /public/channels/{id}` | `404 {"detail": "Not Found"}` | [136] |
| `PUT` reaction with a body that is valid JSON but invalid | `404` (not `422`) | [135] |
| `PUT` reaction with a body that is **not JSON at all** | **`422`** `json_invalid` (trap) | [134] |
| `GET /customer/channels`, detail, Explore column | `200`; `engagement` still present with the real counts and `my_reaction`; **`share_url` is `null` on every post** | [137] [138] [139] |

```json
{
  "detail": [
    {
      "type": "json_invalid",
      "loc": [
        "body",
        1
      ],
      "msg": "JSON decode error",
      "input": {},
      "ctx": {
        "error": "Expecting property name enclosed in double quotes"
      }
    }
  ]
}
```

Database check: the reaction rows are untouched while dark. Turning the flag back on restores `share_url` [140].

### B2.8 State and polling guidance

* Apply the `PUT`/`DELETE` response to local state; it is the whole engagement object. Do not re-fetch the post to confirm.
* The Explore posts column is cacheable privately for 60 s; counts on it can lag a minute. A downvote should remove the card locally
  at once; do not rely on the next column fetch.
* Reaction writes are not queued: if a write fails (`429`, `5xx`, network) revert the optimistic state. Never retry in a loop.
* Permalink data may be CDN-cached up to 60 s.
* A `404` with `"Not Found"` on a reaction means the feature is switched off: hide the reaction UI for the session. A `404` with
  `"Channel post not found"` means this post: remove the card.

### B2.9 UX consequences the FE must surface

1. **A downvote collapses the card with an Undo.** Undo is `DELETE .../reaction`. Say nothing that promises "fewer posts from this
   business": in B2 the server hides **only that post, for that customer** [97] [101]. The tenant-level effect is not built.
2. **Never show neutral or downvote counts**, and never show anyone else's reaction. `counts` has three keys only; render those.
   `my_reaction: "downvote"` is for the collapsed state of the owner only.
3. **Hide the Share button when `share_url` is `null`** (unlisted business [83] [86], the feature switched off [137]). Do not build a link
   yourself from the post id.
4. **Hide the Message button when `business_slug` is `null`** (same rule as B1).
5. **The permalink works logged out.** The chat app must serve `/c/{post_id}` to anonymous visitors, call the public endpoint, and
   show a calm "not available" page on `404` (one body for every reason; do not say why).
6. **Escape `title` and `excerpt` before putting them in OG/meta tags** (and escape for HTML text). They are tenant-written text.
7. **A CDN may keep serving an unlisted permalink for up to 60 s.** Copy should not promise instant removal.
8. **"Clear my Explore activity" deletes events, not reactions.** Use the response `message` or equivalent copy; offer "remove a
   reaction from the post itself" [106] [107].
9. **Send `source` / `source_meta` only after the backend deploy** (B2.6).
10. **`429` copy, per limiter.** Reactions: "You are reacting too fast, try again in a minute" and revert the optimistic state
    (60 writes/min shared by PUT and DELETE, `retry-after: 60`) [81]. Permalink: a generic "try again in a minute" page (120/min per IP) [121].
    Events and Clear keep the B1 copy.
11. **Undo may answer `404` after the post vanished** [112]: treat as done.

### B2.10 Verification table

All statuses below refer to LOCAL captures; none were taken on staging (see the verification basis at the top). "verified live" means verified against the app running locally.

| Behaviour | Status | Evidence |
|---|---|---|
| PUT for each of the five types; counts never include neutral/downvote | verified live | [55] to [59] |
| replace love to upvote; PUT twice same; DELETE twice; one DB row | verified live | [60] to [64] |
| 401 on PUT and DELETE | verified live | [65] [66] |
| 404 identical body: unknown, unlisted+unfollowed, archived, draft, suspended (PUT and DELETE) | verified live | [67] to [76] |
| 422 malformed uuid, unknown type, extra key, missing type | verified live | [77] to [80] |
| 429 after 60 writes (PUT and DELETE share the bucket), `retry-after: 60` | verified live | [81] [82] |
| DELETE after tenant unlisted removes own row (DB count), response 404 | verified live | [108] to [112] |
| follower of an unlisted tenant: detail 200, react 200, `share_url` null | verified live | [83] [86] |
| unfollowed unlisted tenant post: detail 404 | verified live | [84] [85] |
| engagement on `/customer/channels`, detail, Explore column | verified live | [95] [92] [104] |
| privacy proof (A/B/third views; column hides for A only; Undo restores) | verified live | [88] to [101] |
| neutral stored, not counted | verified live (shape) | [102] [103] |
| neutral has no ranking effect | **not verified live** | n/a |
| Clear activity leaves reactions (DB count) | verified live | [105] to [107] |
| permalink 200 exact key set, `Cache-Control` on 200 only | verified live | [113] [115] [120] [121] |
| permalink 404 identical for unlisted, archived, draft, suspended, unknown | verified live | [115] to [119] |
| permalink 422; 429 after 120 requests per IP | verified live | [120] [121] |
| unlisting makes the origin permalink 404 at once | verified live | [109] [110] |
| CDN behaviour of the permalink | **not verified live** | n/a |
| attribution: guest and signed-in customer store `source` and `source_meta` (DB read) | verified live (model stubbed) | [122] [124] |
| attribution with a real model reply | **not verified live** (reply is a stub) | n/a |
| reused session keeps its source; malformed values still 200 | verified live | [123] [125] to [128] |
| attribution via the staff session endpoints | **not verified live** (needs staff auth) | n/a |
| `reason` values other than `following`, `ranked: false` | **not verified live** (unit-tested only) | n/a |
| dark routes: 404 `Not Found`; malformed JSON 422; engagement kept with `share_url` null | verified live | [131] to [139] |
| `share_url` null when `CUSTOMER_FRONTEND_URL` is unset | **not verified live** (set on every server run; null seen only for unlisted tenants and the dark pass) | n/a |
| customer account deletion cascade of reactions | **not verified live** (no deletion path) | n/a |
| cookie-based auth, Redis fail-open, staging/production behaviour | **not verified live** | n/a |

### B2 contract discrepancies

Real responses compared with F5 to F8 in `docs/superpowers/plans/2026-11-12-explore-b1b2-backend.md`. Nothing was edited on either side.

1. **Undo after the post became invisible answers `404` although it removed the row** [112]. F5 says `DELETE` is idempotent `200`; it is not when the post fails the visibility rule. For the lead to confirm as intended.
2. **A non-JSON body on a dark `PUT` answers `422`, not `404`** [134]. Valid JSON with a bad value answers `404` [135].
3. **Resolved:** `GET /customer/channels` listed a suspended tenant's post in the first capture; the list now hides non-active tenants, and [96] and [137] were re-captured without it.
4. **Stored `source_meta` carries every `SourceMeta` key, unsent ones as `null`** [122]; F8 only names the new keys.
5. **No endpoint exposes `source_meta`**; `post_id` survival was proven by a direct database read, not through an API.
6. **422 bodies**: `type`, `loc`, `msg`, `input`, sometimes `ctx`; no `url` key (same as B1).
7. **`Vary`** has `Origin` appended (same as B1). The Explore column's `Cache-Control: private, max-age=60` and the permalink's `public, max-age=60` match the contract.
8. Matched the contract: F5 shapes, status codes, the identical 404, the shared 60/min bucket; F6 key set, 404/422/429, header on 200 only; F7 including `share_url: null` while dark; F8 stored values, reused session, malformed inputs.

### B2.8 Channels feed items carry full `content` (2026-11-12)

Capture [141] `141-channels-list-with-content.json`, taken on `feature/channels-feed-full-content` against a fresh scratch database
(local throwaway Postgres and Redis, placeholder data; ids and timestamps are unrelated to the sections above).

`GET /api/v1/customer/channels` now returns, on every item in `posts`, the post's full `content` next to `excerpt`, so the feed
can render a post inline with "...see more" without calling `GET /customer/channels/{post_id}`. The change is additive: `excerpt`
and every other field are unchanged. The item shape is now the same as the detail endpoint's.

- `excerpt` stays (max 320 characters). Use it for the collapsed view.
- `content` is a string, never null, up to 20,000 characters (the tenant-side limit when the post is created). Expect large
  pages: `limit` can be up to 100, so a page can carry a few MB in the worst case. Keep `limit` modest (the default is 30).
- `content` appears at the **same level as `excerpt`** (a sibling of it on the post item), not inside `engagement`.
- The Explore ranked column (`GET /customer/explore/channel-posts`) is **not** changed: its items still have `excerpt` only
  and no `content`. Do not assume the two lists share a shape.

Request (captured, token is a placeholder):

`GET /api/v1/customer/channels?following_only=false&limit=2` with `Authorization: Bearer <jwt-placeholder>`

Response `200` (captured, verbatim):

```json
{
  "posts": [
    {
      "id": "4e54da54-c1ea-4c81-8b13-8720f37e94d0",
      "tenant_id": "a2600ff5-46dc-4075-b0e6-7b549c5f03a1",
      "business_name": "Acme Bakery",
      "business_slug": "acme-bakery",
      "business_logo_url": null,
      "title": "Weekend opening hours",
      "excerpt": "Weekend opening hours: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": true,
      "is_following": false,
      "published_at": "2026-11-12T15:37:37.094372Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 0,
          "love": 0
        },
        "my_reaction": null,
        "share_url": "https://chat.example.com/c/4e54da54-c1ea-4c81-8b13-8720f37e94d0"
      },
      "content": "Weekend opening hours. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture."
    },
    {
      "id": "2f1caace-d720-4cbf-8c17-a621ae94ba24",
      "tenant_id": "a2600ff5-46dc-4075-b0e6-7b549c5f03a1",
      "business_name": "Acme Bakery",
      "business_slug": "acme-bakery",
      "business_logo_url": null,
      "title": "New sourdough menu",
      "excerpt": "New sourdough menu: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": false,
      "is_following": false,
      "published_at": "2026-11-12T18:37:37.094459Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 0,
          "love": 0
        },
        "my_reaction": null,
        "share_url": "https://chat.example.com/c/2f1caace-d720-4cbf-8c17-a621ae94ba24"
      },
      "content": "New sourdough menu. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture. Full update body paragraph, placeholder text for the capture."
    }
  ],
  "has_more": false
}
```

**Pagination: pinned posts are on page 1 only (changed in this PR).** Captures [142] (page 1) and [143] (cursor page), taken
from a separate fresh scratch database run (so ids differ from [141]), placeholder data, `limit=2`.

- **Page 1 (no `before`):** all pinned posts that match the filters (hard cap **20**), newest first, then up to `limit`
  non-pinned posts by `published_at` descending. **Page 1 can therefore hold more than `limit` items** (up to 20 + `limit`);
  do not assume `posts.length <= limit`.
- **Cursor pages (`before` set):** pinned posts are **excluded entirely**; non-pinned posts with `published_at < before`, at most `limit`.
- **`has_more`** describes the non-pinned stream only. Pinned posts never use up `limit`.
- **Cursor rule (what the client sends as `before`):** the `published_at` of the **oldest non-pinned** post on the page just
  received (the last non-pinned item). Never take it from a pinned item. If a page has no non-pinned item, `has_more` is false.
- Dedupe by `id` is now a harmless safety net, not a requirement.

Page 1 request `GET /api/v1/customer/channels?following_only=false&limit=2`, response `200` (captured [142], verbatim):

```json
{
  "posts": [
    {
      "id": "2d4edf2d-37b9-47cc-8e24-e0d08d058861",
      "tenant_id": "3a0681f0-e953-41bc-8965-5eb961e96255",
      "business_name": "Acme Bakery",
      "business_slug": "acme-bakery",
      "business_logo_url": null,
      "title": "Weekend opening hours (pinned, oldest)",
      "excerpt": "Weekend opening hours (pinned, oldest): a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": true,
      "is_following": false,
      "published_at": "2026-10-23T00:42:09.597920Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 0,
          "love": 0
        },
        "my_reaction": null,
        "share_url": "https://chat.example.com/c/2d4edf2d-37b9-47cc-8e24-e0d08d058861"
      },
      "content": "Weekend opening hours (pinned, oldest). Placeholder full body of the update."
    },
    {
      "id": "48221d1d-bba3-4b0d-92c5-5ff1b31cc7ad",
      "tenant_id": "3a0681f0-e953-41bc-8965-5eb961e96255",
      "business_name": "Acme Bakery",
      "business_slug": "acme-bakery",
      "business_logo_url": null,
      "title": "Sourdough menu",
      "excerpt": "Sourdough menu: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": false,
      "is_following": false,
      "published_at": "2026-11-12T18:42:09.597998Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 0,
          "love": 0
        },
        "my_reaction": null,
        "share_url": "https://chat.example.com/c/48221d1d-bba3-4b0d-92c5-5ff1b31cc7ad"
      },
      "content": "Sourdough menu. Placeholder full body of the update."
    },
    {
      "id": "7805de75-7133-4fb2-89bb-69e6d2d113ed",
      "tenant_id": "3a0681f0-e953-41bc-8965-5eb961e96255",
      "business_name": "Acme Bakery",
      "business_slug": "acme-bakery",
      "business_logo_url": null,
      "title": "Holiday hours",
      "excerpt": "Holiday hours: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": false,
      "is_following": false,
      "published_at": "2026-11-12T16:42:09.598018Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 0,
          "love": 0
        },
        "my_reaction": null,
        "share_url": "https://chat.example.com/c/7805de75-7133-4fb2-89bb-69e6d2d113ed"
      },
      "content": "Holiday hours. Placeholder full body of the update."
    }
  ],
  "has_more": true
}
```

Cursor page request `GET /api/v1/customer/channels?following_only=false&limit=2&before=<published_at of "Holiday hours">`, response
`200` (captured [143], verbatim). The pinned post is not returned again:

```json
{
  "posts": [
    {
      "id": "4b54d118-dcf4-48a3-8870-e348e7754298",
      "tenant_id": "3a0681f0-e953-41bc-8965-5eb961e96255",
      "business_name": "Acme Bakery",
      "business_slug": "acme-bakery",
      "business_logo_url": null,
      "title": "Loyalty card launch",
      "excerpt": "Loyalty card launch: a short preview of the update.",
      "cover_image_url": null,
      "cta_label": null,
      "cta_url": null,
      "is_pinned": false,
      "is_following": false,
      "published_at": "2026-11-12T14:42:09.598032Z",
      "engagement": {
        "counts": {
          "upvote": 0,
          "celebrate": 0,
          "love": 0
        },
        "my_reaction": null,
        "share_url": "https://chat.example.com/c/4b54d118-dcf4-48a3-8870-e348e7754298"
      },
      "content": "Loyalty card launch. Placeholder full body of the update."
    }
  ],
  "has_more": false
}
```

**Known follow-up, not fixed:** `before` uses strict `<` on `published_at`, so two non-pinned posts with the identical
`published_at` that straddle a page boundary can cause the second to be skipped. Timestamps are microsecond-precision, so this is rare.

| Behaviour | Status | Capture |
|---|---|---|
| list items carry `content` next to `excerpt`; pinned first | verified live | [141] |
| `content` equals the stored full text for content longer than the excerpt cap | verified by test (`tests/api/v1/test_customer_channels_engagement.py`), not by the capture (capture content is about 500 characters) | n/a |
| 20,000-character `content` in a real list response | **not verified live** (limit comes from the tenant create schema) | n/a |
| pinned posts on page 1 only; page 1 may exceed `limit`; cursor page has none | verified live (limit=2, one pinned post) | [142] [143] |
| walk of all pages visits each post once; more pinned posts than `limit` all on page 1 | verified by tests, not live | n/a |
| the 20-pinned cap | **not verified live** (constant `MAX_PINNED_ON_FIRST_PAGE`) | n/a |
| identical-`published_at` skip at a page boundary | **not verified live** (read from the `<` filter) | n/a |


## Sort options and reply-time note on `GET /customer/explore/businesses` (2026-11-12, additive)

Captures 144-147, taken locally on `feature/explore-sort-options` against a fresh scratch DB with placeholder data (three tenants, so `total` is 3). Not taken on staging.

**New query param `sort`**: `popular` (default, today's ranked order, identical when omitted), `newest` (tenant `created_at` desc), `az` (display name, case-insensitive, A to Z). Same filters (`q`, `category`), same visibility, same `total`, `total_pages` and pagination for every sort; only the order changes. Ties break on tenant id, so pages never skip or repeat an item for `newest` and `az`.

Request: `GET /api/v1/customer/explore/businesses?sort=newest` (Bearer token, as before). Capture order for `newest` was ['Charlie Cafe', 'alpha bakes', 'Bravo Grill'] [144].

Capture [145] (`sort=az`), full body:

```json
{
  "businesses": [
    {
      "tenant_id": "380d5fea-d2fd-4568-9a5a-aeea4e1a3f3d",
      "public_slug": "alpha-bakes",
      "display_name": "alpha bakes",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "food_beverage",
      "country_code": "NG",
      "region_slug": null,
      "city_slug": null,
      "service_reach": null,
      "created_at": "2026-04-26T21:19:36.596952Z",
      "support_response_time": null,
      "is_followed": false,
      "reasons": []
    },
    {
      "tenant_id": "a5954f42-0c68-4f70-aa81-b9c6b759f813",
      "public_slug": "bravo-grill",
      "display_name": "Bravo Grill",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "food_beverage",
      "country_code": "NG",
      "region_slug": null,
      "city_slug": null,
      "service_reach": null,
      "created_at": "2026-01-16T21:19:36.512350Z",
      "support_response_time": "Usually replies within 1 hour",
      "is_followed": false,
      "reasons": []
    },
    {
      "tenant_id": "c56eeff8-e86f-4ff1-80dd-8de8c470d528",
      "public_slug": "charlie-cafe",
      "display_name": "Charlie Cafe",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "food_beverage",
      "country_code": "NG",
      "region_slug": null,
      "city_slug": null,
      "service_reach": null,
      "created_at": "2026-11-02T21:19:36.599191Z",
      "support_response_time": null,
      "is_followed": false,
      "reasons": [
        "new"
      ]
    }
  ],
  "total": 3,
  "page": 1,
  "page_size": 12,
  "total_pages": 1,
  "ranking_variant": "v1"
}
```

Page 2 with `page_size=2` [146] returns the third business with `total: 3`, `total_pages: 2`:

```json
{
  "businesses": [
    {
      "tenant_id": "c56eeff8-e86f-4ff1-80dd-8de8c470d528",
      "public_slug": "charlie-cafe",
      "display_name": "Charlie Cafe",
      "is_private": false,
      "description": null,
      "support_headline": null,
      "support_subheadline": null,
      "widget_logo_url": null,
      "is_featured": false,
      "category": "food_beverage",
      "country_code": "NG",
      "region_slug": null,
      "city_slug": null,
      "service_reach": null,
      "created_at": "2026-11-02T21:19:36.599191Z",
      "support_response_time": null,
      "is_followed": false,
      "reasons": [
        "new"
      ]
    }
  ],
  "total": 3,
  "page": 2,
  "page_size": 2,
  "total_pages": 2,
  "ranking_variant": "v1"
}
```

Unknown value [147], status 422:

```json
{
  "detail": [
    {
      "type": "literal_error",
      "loc": [
        "query",
        "sort"
      ],
      "msg": "Input should be 'popular', 'newest' or 'az'",
      "input": "bogus",
      "ctx": {
        "expected": "'popular', 'newest' or 'az'"
      }
    }
  ]
}
```

**New item field `support_response_time`** (`string | null`): the tenant's own free-text note from Company settings (for example the item above, `"Usually replies within 1 hour"`), passed through unchanged. `null` when the tenant has not set it. Display it as written; do not parse it or turn it into a promise. It is present on every item for every sort.

**Behaviour the FE must know (UX consequences):**

- `ranking_variant` is still the viewer's variant (`ranked` or `default`) whatever the sort. It describes the viewer's holdout bucket, not the order of the list. In the capture it is `v1`.
- `reasons` are still the viewer-relationship chips (following, new, near you, and so on), not an explanation of the position. With `newest` or `az` a chip can sit on an item that is not near the top (in [145] the chip `new` is on the last item). Show or hide chips as design decides, but do not word them as "why it is here".
- Switching sort changes the order only; keep `q` and `category` when the user changes sort, and reset `page` to 1.
- `Cache-Control: private, max-age=60` applies per URL, so each sort is cached separately.

| Behaviour | Status | Capture |
|---|---|---|
| `sort=newest` order newest first | verified live | [144] |
| `sort=az` order, case-insensitive (`alpha bakes` before `Bravo Grill`) | verified live | [145] |
| `total`, `total_pages` same for a sort, page 2 of 2 | verified live | [146] |
| `sort=bogus` is 422 with the `literal_error` body above | verified live | [147] |
| `support_response_time` string and null | verified live | [145] |
| default order unchanged when `sort` is omitted | verified by test (`tests/api/v1/test_customer_explore_ranked.py`), not by a capture | n/a |
| every sort visits every business once across pages; filters and holdout customers | verified by test, not live | n/a |
