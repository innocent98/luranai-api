# Site buyers: sign-in, account and the owner's customer list (FE integration guide)

Written 2027-01-02. Every request and response below is pasted from
`docs/fe-integration-captures/site-buyers/` (the number in brackets is the file), taken from the running
API by `scripts/capture_site_buyers.py`. Paystack and SMTP were faked. Ids, references and tokens are
numbered placeholders; names, addresses and domains are made up. Anything not captured says **Not
captured** and where the shape comes from.

## What it is

A buyer on a shop's **secure address** types an email, gets a link, presses a button and is signed in: no
password. Signed in, they see their paid orders, keep a name, phone and addresses, and check out without
typing the email. The owner can require sign-in at checkout and has a list of the customers.

It is **off** until the server sets `SITE_SIGN_IN_ENABLED`. A site offers it only once it is a shop
(published, not suspended, with usable payment keys or a paid order). Always ask the API (`signIn`,
`account_url`); never assume.

## Part 1: the renderer (server to server)

Base: `/api/v1/public/sites/{secure host}`.

| Header | When |
|---|---|
| `X-Renderer-Key` | every call |
| `X-Luran-Client-Ip` | every call: the visitor's address, which the limits count |
| `X-Luran-Session` | the account calls, checkout, and `consume` if the visitor already has a session |
| `Content-Type: application/json` | every `POST` and `PUT` (sign-out and delete send a JSON body too) |

Never put a token or a session in a path or a query string, and never log one.

### States

| Visitor | How you know | Show |
|---|---|---|
| Site has no sign-in | `signIn.enabled` false | nothing about accounts |
| Signed out | no session cookie | "Sign in", and guest checkout unless `signIn.required` |
| Link asked for | you got 202 | "Check your email" |
| On the link page | `peek` gave an email | that email and a **button** |
| Signed in | `GET account` is 200 | orders, details, sign out, delete |
| Session over | any 401 `session_expired` | drop the cookie, show sign-in |

### Does the site offer it?

`GET /api/v1/public/sites/secure-host?host=<secure host>` now carries `signIn` [01]:

```json
{
  "siteId": "00000000-0000-4000-8000-000000000001",
  "publicHost": "mama-nkechi-kitchen.sites.example.test",
  "state": "published",
  "signIn": {
    "enabled": true,
    "required": false
  }
}
```

With the owner's switch on [51] `required` is true; with the feature off on the server [59] both are
false. Treat a missing `signIn` as both false (an older API). **Not captured.**

`GET {public host}/checkout/config` now carries `account_url`, the link for an "Account" item on the public
pages [02]:

```json
{
  "enabled": true,
  "currency": "NGN",
  "mode_ok": true,
  "checkout_url": "https://mama-nkechi-kitchen--secure.sites.example.test/_luran/checkout",
  "account_url": "https://mama-nkechi-kitchen--secure.sites.example.test/_luran/account"
}
```

It is `null` when the site does not offer sign-in. **Not captured**; from the code and its tests.

### Ask for a link

`POST {secure host}/account/link` → **202** [10]:

Request: `POST /api/v1/public/sites/mama-nkechi-kitchen--secure.sites.example.test/account/link`

```json
{"email": "ada@example.com"}
```

Response 202:

```json
{"ok": true}
```

**The answer is the same** for a buyer with orders, a stranger, and a request that a limit has silently
dropped [11]. So:

* write "If that address is right, a link is on its way. It works once, for 10 minutes." Never "we found
  your account" or "no account";
* do not retry by itself, and do not offer "send again" sooner than a minute. A third ask for the same
  address within 15 minutes sends nothing, and still answers 202.

| Case | Status and body |
|---|---|
| no `email` [12] | 422 `{"error": {"code": "validation_failed", "message": "Please check the highlighted fields.", "details": {"fields": {"email": "required"}}}}` |
| not an address we can mail [13] | 422 `{"error": {"code": "validation_failed", "message": "Please check the highlighted fields.", "details": {"fields": {"email": "invalid"}}}}` |
| the site is not a shop [14] | 404 `{"error": {"code": "sign_in_unavailable", "message": "Sign-in is not available on this site."}}` |
| switched off on the server [58] | 404 `{"error": {"code": "sign_in_unavailable", "message": "Sign-in is not available on this site."}}` |
| a public host [15] | 404 `{"error": {"code": "site_not_found", "message": "No site is mapped to this host."}}` |
| bad host [16] | 400 `{"error": {"code": "invalid_host", "message": "The host is missing or not a valid hostname."}}` |
| renderer key [17] | 401 `{"error": {"code": "unauthorized", "message": "Missing or invalid renderer key."}}` |
| not JSON [18] | 415 `{"error": {"code": "unsupported_media_type", "message": "Send application/json."}}` |
| broken JSON [19] | 422 `{"error": {"code": "invalid_json", "message": "The request body is not valid JSON."}}` |

An address with non-ASCII letters before the `@` is refused as `invalid` (**Not captured**; from the
tests). Say so plainly: those buyers check out as guests.

429, per minute, 20 asks from one visitor on one site, `Retry-After: 60` [90]:

```json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many attempts. Wait a minute, then try again.",
    "details": {
      "retryAfterSeconds": 60
    }
  }
}
```

429, per hour, 30 on one site (60 over all sites), `Retry-After: 3600` [91]. The message differs; show it,
or use `details.retryAfterSeconds`. The same body answers a visitor's 101st request for one shop in
24 hours, or 1001st over all shops (**Not captured**; from the tests). A visitor is a client address,
which a mobile network shares:

```json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many sign-in requests. Try again later.",
    "details": {
      "retryAfterSeconds": 3600
    }
  }
}
```

### The email and the link page

What the buyer receives (SMTP faked) [95]:

```text
From: Mama Nkechi Kitchen via Luran
To: ada@example.com
Subject: Mama Nkechi Kitchen: sign in

Sign in to Mama Nkechi Kitchen

Open this link to sign in:
https://mama-nkechi-kitchen--secure.sites.example.test/_luran/sign-in/confirm?t=PLACEHOLDER-TOKEN-1

It works once, for 10 minutes.
If you did not ask for this, ignore this email.

Sent by Luran for Mama Nkechi Kitchen.
```

The link is `https://<secure host>/_luran/sign-in/confirm?t=<token>`.

* **Opening it must change nothing** (mail scanners open links). On `GET`, call `peek`; sign in only when
  the visitor presses the button, which calls `consume`.
* Send `Referrer-Policy: no-referrer`, no third-party resources, and keep this location out of access logs.

`POST account/link/peek` [20]:

Request: `POST /api/v1/public/sites/mama-nkechi-kitchen--secure.sites.example.test/account/link/peek`

```json
{"token": "PLACEHOLDER-TOKEN-1"}
```

Response 200:

```json
{"email": "ada@example.com"}
```

Any link that cannot be used (malformed, unknown, expired, used, another site's) [21, 23]:

```json
{"error": {"code": "link_invalid", "message": "This link is no longer valid."}}
```

Then offer the email form again.

**A domain with non-ASCII letters comes back in its `xn--` form**, here and everywhere else (account,
customers, orders placed signed in), so a look-alike shows as what it is [24]. Print exactly what the API
returns; never convert it back to Unicode.

```json
{"email": "ada@xn--gmil-63d.com"}
```

`POST account/link/consume` [22]:

Request: `POST /api/v1/public/sites/mama-nkechi-kitchen--secure.sites.example.test/account/link/consume`

```json
{"token": "PLACEHOLDER-TOKEN-1"}
```

Response 200:

```json
{"session": "PLACEHOLDER-TOKEN-3", "expires_at": "2027-02-01T10:27:34.234171+00:00"}
```

Keep `session` in a `Secure; HttpOnly; SameSite=Lax` cookie on the secure host only, no longer than
`expires_at` (30 days). If the visitor already had a session cookie, send it as `X-Luran-Session`: it is
ended. A buyer may hold 10 sessions; an 11th ends the oldest (**Not captured**; from the tests).

### Account

`GET account` with `X-Luran-Session` [30]:

```json
{
  "account": {
    "email": "ada@example.com",
    "name": null,
    "phone": null,
    "addresses": []
  },
  "orders": [
    {
      "reference": "lo-00000000000000000000000000000001",
      "status": "paid",
      "currency": "NGN",
      "amount_minor": 500000,
      "discount_minor": 0,
      "delivery_name": null,
      "delivery_fee_minor": 0,
      "items": [
        {
          "name": "Jollof rice (family pack)",
          "qty": 2,
          "unit_amount_minor": 250000,
          "line_amount_minor": 500000
        }
      ],
      "paid_at": "2027-01-02T10:27:34.043020+00:00",
      "stage": "received",
      "stage_updated_at": "2027-01-02T10:27:34.043020+00:00",
      "test": true
    }
  ]
}
```

* `name` and `phone` are `null` until the buyer saves them; `addresses` is `[]`, never null.
* Nothing is pre-filled from past orders. Do not fill it yourself.
* `orders`: paid only, newest 50. An unpaid attempt is not listed. `test: true` means a Paystack test
  payment: label it. `stage` is one of `received`, `packed`, `shipped`, `delivered`, `cancelled`.
* No buyer field of an order is returned.

No session, or one that does not resolve [31, 81, 84]:

```json
{"error": {"code": "session_expired", "message": "Please sign in again."}}
```

`PUT account` **replaces**: send `name`, `phone` and `addresses` every time; what you leave out is cleared
[32]:

Request (with `X-Luran-Session`): `PUT /api/v1/public/sites/mama-nkechi-kitchen--secure.sites.example.test/account`

```json
{"name": "Ada Obi", "phone": "+2348012345678", "addresses": ["12 Allen Avenue, Ikeja"]}
```

Response 200:

```json
{
  "account": {
    "email": "ada@example.com",
    "name": "Ada Obi",
    "phone": "+2348012345678",
    "addresses": [
      "12 Allen Avenue, Ikeja"
    ]
  }
}
```

Limits: name 120, phone 30 (digits, spaces, `+ ( ) - .`, 7 to 15 digits), at most 5 addresses of 500. Each
field is `invalid`, `too_long` or `too_many` [33]:

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Please check the highlighted fields.",
    "details": {
      "fields": {
        "name": "too_long",
        "phone": "invalid",
        "addresses": "too_many"
      }
    }
  }
}
```

### Sign out and delete

`POST account/sign-out` with `{"everywhere": false}` (this device) or `true` (all) → **204**, no body [80].
Anything but a boolean [82]:

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Please check the highlighted fields.",
    "details": {
      "fields": {
        "everywhere": "invalid"
      }
    }
  }
}
```

`POST account/delete` with `{}` → **204** [83]. Confirm first, and say what it does: **the account and
saved details go; the shop keeps its orders**, and signing in again with the same address shows them.

### Checkout

Send `X-Luran-Session` with `POST checkout` when the visitor has one. `buyer.email` may then be left out,
and one you send is **ignored**: hide the email field and show the account's address [40]:

Request (with `X-Luran-Session`): `POST /api/v1/public/sites/mama-nkechi-kitchen--secure.sites.example.test/checkout`

```json
{
  "items": [
    {
      "offering_id": "00000000-0000-4000-8000-000000000002",
      "qty": 2
    }
  ],
  "buyer": {
    "name": "Ada Obi",
    "phone": "+2348012345678",
    "address": "12 Allen Avenue, Ikeja",
    "note": "Call at the gate"
  }
}
```

Response 201:

```json
{
  "authorization_url": "https://checkout.paystack.com/mock-1",
  "reference": "lo-00000000000000000000000000000002"
}
```

| Case | Do |
|---|---|
| the session does not resolve [41] | drop the cookie, show the form again with the email field. Never resubmit silently |
| the shop requires sign-in and there is no session [52] | send the visitor to sign in; keep the cart |

[41] 401:

```json
{"error": {"code": "session_expired", "message": "Please sign in again."}}
```

[52] 401:

```json
{"error": {"code": "sign_in_required", "message": "Sign in to order from this shop."}}
```

Both are checked before an idempotent replay. Switching the feature off on the server makes every session
answer `session_expired` (**Not captured**; from the tests), so this path also covers a roll back.

Other calls under `account` are limited to 60 a minute per visitor and site, with the 429 shape of [90]
(**Not captured** on these routes).

## Part 2: the dashboard (tenant token, tenant admin)

**Errors here are flat** (`{"code", "message"}`), unlike the renderer's `{"error": {...}}`.

### "Buyers must sign in"

`GET /api/v1/sites/{id}` carries `buyers_must_sign_in` (the whole site object; trimmed here) [53]:

```json
{"data": {"id": "00000000-0000-4000-8000-000000000001", "buyers_must_sign_in": true}}
```

`PUT /api/v1/sites/{id}/buyer-sign-in` [50, 54]:

Request: `PUT /api/v1/sites/00000000-0000-4000-8000-000000000001/buyer-sign-in`

```json
{"required": true}
```

Response 200:

```json
{"data": {"required": true, "available": true}}
```

`available` says whether sign-in **works for this site now** (a buyer could be sent a link): the feature
is on, the site has been published, it is not suspended and it is a shop. There is no GET for it: you learn
it from this `PUT`. Turning **off** is always allowed.

The setting can be saved while `available` is false [54b]. Warn the owner then: buyers cannot sign in yet.

```json
{"data": {"required": true, "available": false}}
```

| Case | Status and body |
|---|---|
| feature off, turning on [57] | 409 `{"code": "sign_in_unavailable", "message": "Sign-in for buyers is not switched on yet."}` |
| plan cannot publish, turning on [60] | 403 `{"code": "feature_not_in_plan", "feature": "site_publish", "min_tier": "lite", "message": "Your plan does not include publishing a website. Upgrade to Lite to use it."}` |
| another tenant's site [55] | 404 `{"code": "site_not_found", "message": "Site not found"}` |
| `required` not a boolean [56] | 422 `{"detail": [{"type": "bool_type", "loc": ["body", "required"], "msg": "Input should be a valid boolean", "input": "yes"}]}` |

Tell the owner what "on" means: **buyers without a sign-in can no longer order**, and it depends on email
reaching them.

### Customers

`GET /api/v1/site-customers?site_id=&limit=&cursor=` [70]: newest account first, `limit` 1 to 100
(default 25), `next_cursor` null on the last page.

```json
{
  "data": [
    {
      "id": "00000000-0000-4000-8000-000000000004",
      "site_id": "00000000-0000-4000-8000-000000000001",
      "email": "bola@example.com",
      "name": null,
      "phone": null,
      "created_at": "2027-01-02T10:27:34.433028+00:00",
      "last_sign_in_at": "2027-01-02T10:27:34.433028+00:00",
      "paid_orders": 0,
      "last_order_at": null
    },
    {
      "id": "00000000-0000-4000-8000-000000000005",
      "site_id": "00000000-0000-4000-8000-000000000001",
      "email": "ada@example.com",
      "name": "Ada Obi",
      "phone": "+2348012345678",
      "created_at": "2027-01-02T10:27:34.234171+00:00",
      "last_sign_in_at": "2027-01-02T10:27:34.234171+00:00",
      "paid_orders": 1,
      "last_order_at": "2027-01-02T10:27:34.023046+00:00"
    }
  ],
  "next_cursor": null
}
```

A page of one, with a cursor [71]:

```json
{
  "data": [
    {
      "id": "00000000-0000-4000-8000-000000000004",
      "site_id": "00000000-0000-4000-8000-000000000001",
      "email": "bola@example.com",
      "name": null,
      "phone": null,
      "created_at": "2027-01-02T10:27:34.433028+00:00",
      "last_sign_in_at": "2027-01-02T10:27:34.433028+00:00",
      "paid_orders": 0,
      "last_order_at": null
    }
  ],
  "next_cursor": "MjAyNy0wMS0wMlQxMDoyNzozNC40MzMwMjgrMDA6MDB8NjVhMzNmOGUtZDZjMi00ZGYwLTk2NWEtYmRlZDRmMDMxY2Mw"
}
```

* Only buyers with an **account**. A guest who paid is in Orders, not here.
* `paid_orders` and `last_order_at` count paid orders made with that address **on that site**, including
  ones placed as a guest before the account existed. The same person on two sites is two rows.
* `name`, `phone`, `last_order_at` may be null. Saved addresses are not returned.
* No plan gate: a lapsed owner still sees and exports the list.

`GET /api/v1/site-customers/export.csv` (`?site_id=` exports that site only) [72]. Oldest first, at most
10,000 rows; cells that a spreadsheet would run start with `'`. It needs the bearer token, so fetch it and
save the blob; a plain link will not work. Body, one line per entry:

```json
[
  "email,name,phone,created_at,last_sign_in_at,paid_orders,last_order_at,site_id",
  "ada@example.com,Ada Obi,+2348012345678,2027-01-02T10:27:34.234171+00:00,2027-01-02T10:27:34.234171+00:00,1,2027-01-02T10:27:34.023046+00:00,00000000-0000-4000-8000-000000000001",
  "bola@example.com,,,2027-01-02T10:27:34.433028+00:00,2027-01-02T10:27:34.433028+00:00,0,,00000000-0000-4000-8000-000000000001"
]
```

| Case | Status and body |
|---|---|
| another tenant's or unknown `site_id` [73] | 404 `{"code": "site_not_found", "message": "Site not found"}` |
| bad cursor [74] | 422 `{"code": "invalid_cursor", "message": "That page cursor is not valid."}` |
| no token [75] | 401 `{"detail": "Could not validate credentials"}` |

A support agent or viewer gets 403 (**Not captured**; from the tests).

## What is verified

| Behaviour | Verified against the running app |
|---|---|
| `signIn` on secure-host (on, required, off), `account_url` | yes (`account_url: null`: no, tests only) |
| link: 202, same for unknown, 404, 415, 422, both 429s | yes |
| peek, consume, used link | yes (expired link: no, tests only) |
| account get, put, 401, 422; sign-out; delete | yes (10-session cap: no, tests only) |
| checkout with a session, both 401s | yes |
| owner switch 200 (`available` true and false), 403, 404, 409, 422; site field | yes |
| customers list, paging, export, 404, 422, 401 | yes (403 for other roles: no, tests only) |
| silent limits (202, nothing sent), the daily 429, send ceilings | no, tests only |
| a real email through the SMTP provider; the link opened from a mailbox | **no** |
| the renderer's pages and the dashboard's screens | **no** |
