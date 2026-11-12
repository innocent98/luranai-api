# FE integration guide: Explore B1 (ranked lists, events, privacy controls) and B2 (2026-11-12, DRAFT)

> **Captured LOCALLY against the app run from the feature branch (not staging); staging recapture follows after merge.**

Audience: the chat client (customer app, the Explore tab). Contract version `explore-b1b2-v1` (with the F4 amendment:
`DELETE /customer/explore/activity` returns `200` with a JSON body). **This draft covers B1 only.** The B2 section at the
end is a pending heading.

Every body, status code, error string and header below was copied from a real response of the API running locally from
the `feature/explore-b1b2-backend` branch (throwaway Postgres at the B1 migration head, a real throwaway Redis so the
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
  endpoint still answers `204` and stores nothing [51]; ranked reads and Clear are unaffected [52] [53]. B2 flags are
  not part of this draft.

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
* B1 posts have no `engagement` key yet [15]; it arrives with B2 as a sibling of the post fields.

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
   write copy that promises reactions are removed. (Reactions arrive in B2.)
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

## B2 (reactions, engagement, permalink, attribution) — pending
