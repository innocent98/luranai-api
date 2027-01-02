# Site shop: buyer sign-in by emailed link, account and customer list (API, 2027-01-02)

**What shipped:** a buyer signs in on a shop's secure address with an emailed link (no password), sees the
orders paid with that address, keeps a name, phone and addresses, and can sign out or delete the account.
The owner can require sign-in at checkout and can list and export the customers. Branch
`feature/site-buyer-sign-in`, stacked on the order stages (slice C). Migration `sb36_site_buyer_accounts`.
**No PR yet; not deployed; ships with `SITE_SIGN_IN_ENABLED` off.** The renderer's pages and the
dashboard's screens are separate work against the same contract.

**Commits:** `2179bd65` (tables, hashes), `0f227ebe` (ask and send), `bf7705a1` (confirm, account),
`16244fd9`, `d829360c`, `380d2110`, `b1ab9fd3` (four rounds of review fixes to the limits and the sender),
`3bdc340f` (checkout, owner's switch, address fill), `3cbfee87` (customer list), then the captures and docs, then the\nindependent review's fixes (`0b6342eb`, `f000e86e`).

**FE guide:** `docs/fe-integration-guide-site-buyers.md`. Captures:
`docs/fe-integration-captures/site-buyers/`, written by `scripts/capture_site_buyers.py`.

**Why:** a buyer had no way to see past orders or save their details, and a shop had no customer list.

## How it works

| Step | What happens |
|---|---|
| Ask | `POST account/link` `{email}`: queues a row and answers 202, whether or not the address is known. No account is made. |
| Send | `app/workers/site_sign_in_emails.py`, a cron every 10 s on the **main** worker, one run at a time. It mints the token, commits its SHA-256 and a 10 minute expiry, then speaks SMTP. |
| Confirm | `peek` names the address and changes nothing; `consume` is one atomic `UPDATE ... used_at IS NULL`, then upserts the account, voids the address's other links, ends the session sent with the request, makes a new one. |
| Session | 43 characters, only the hash stored, 30 days from sign-in, sent as `X-Luran-Session`, newest 10 kept. |
| Account | Orders of this site with the same address hash, **paid only**, newest 50, no buyer field. Name, phone and addresses are only what the buyer typed on the account page, never copied from an order. |
| Checkout | A session replaces `buyer.email`. A session that does not resolve: 401 `session_expired`. A guest on a site that requires sign-in: 401 `sign_in_required`. Both before an idempotent replay. |
| Delete | Account and sessions go, links are voided. Orders stay; the same address signing in again sees them. |

**Only a shop offers sign-in** (`buyer_signin.sign_in_open`): switched on, published at least once, not
suspended, tenant active, and either payment keys that may take money here or a paid order. Test keys in
production do not count. This is what stops a throwaway site from making Luran mail strangers.

## Addresses

* Stored encrypted; found by `HMAC-SHA256(pepper, site, address)`, so accounts of two sites cannot be joined.
* Typed address, trimmed, **only ASCII letters lowered**. Refused: a non-ASCII local part, a malformed
  domain, doubled or edge dots, more than 64 characters before the `@`.
* A non-ASCII domain is converted to `xn--` form **before** it is stored, hashed, shown or mailed, so a
  look-alike domain reads as one on the confirm page. The renderer prints what `peek` returns, unchanged
  (checked on its `feature/site-buyer-sign-in`, `src/secure/sign-in.ts`).
* `mailbox_hash` (limits only) is of the mailbox that receives: `+tag` dropped, Gmail dots ignored,
  `googlemail.com` read as `gmail.com`.
* `site_orders.buyer_email_hash` is set at checkout. A main-worker cron each minute fills the nulls (older
  orders, and old containers during a deploy), 200 at a time. `""` means no usable address. An order that
  cannot be read stays null and is logged: with a wrong key, marking it would lose it for good.

## Limits

A "visitor" is a client address (an IPv6 /64), which mobile networks share. All are counted in the
database under advisory locks (visitor, mailbox, site, platform), because the Redis limiters fail open.

| Limit | Value | Applies to | Over it |
|---|---|---|---|
| Per-minute gate (Redis) | 20 link requests, 60 other calls, per visitor and site | everyone | 429 |
| Visitor on one site | 30 an hour | everyone | 429 |
| Visitor on one site (`SITE_SIGN_IN_VISITOR_SITE_DAILY`) | 100 a day | every address | 429 |
| Visitor over all sites | 60 an hour | everyone | 429 |
| Visitor over all sites (`SITE_SIGN_IN_VISITOR_DAILY`) | 1000 a day | every address | 429 |
| Visitor and one mailbox, one site | 2 in 15 min, 5 a day | every address | 202, nothing sent |
| Visitor and one mailbox, all sites | 10 a day | every address | 202, nothing |
| Mailbox on one site | 3 in 15 min, 10 a day | every address | 202, nothing |
| Mailbox, all sites | 20 a day | every address | 202, nothing |
| Visitor (`SITE_SIGN_IN_VISITOR_UNKNOWN_DAILY`) | 100 requests a day | **unknown** addresses | 202, nothing |
| Site | 200 requests a day | **unknown** addresses | 202, nothing |
| Platform (`SITE_SIGN_IN_PLATFORM_DAILY`) | 500 requests a day | **unknown** addresses | 202, nothing, warning logged |
| Mails sent, one site (`SITE_SIGN_IN_SITE_DAILY_SENDS`) | 500 in 24 h | everyone | row skipped by the sender |
| Mails sent, platform (`SITE_SIGN_IN_PLATFORM_DAILY_SENDS`) | 1500 in 24 h | everyone | row skipped by the sender |
| A mail to an unknown address, once the site has sent 200 in 24 h (all sends counted) | 200 | **unknown** | row skipped by the sender |
| A mail to an unknown address, once the platform has sent 500 in 24 h (all sends counted; `SITE_SIGN_IN_PLATFORM_DAILY`) | 500 | **unknown** | row skipped by the sender |

Unknown = no account and no paid order on the site.

**One rule keeps the silent answers silent about accounts:** the three unknown-address caps are *counted*
over every request (known or not, refused or not) and *applied* only to unknown addresses. A request refused
quietly leaves a row with no address (`refused`). Without this, filling a cap to one short, asking for a
victim and then for your own address showed whether the victim has an account, and so did the point where
429 began. The 429 limits ignore who is known, so they can answer openly.

**Toward the site and platform request caps one visitor counts at most 50**, so one client cannot fill
them. That share means the request counts are not a bound on mail; the sender's two ceilings for unknown
addresses are, because they count what was actually sent. Known buyers keep the rest of the 500 and 1500.

The mailbox limits count accepted requests only. The send ceilings are the sender's, not the request's, so
the 202 never shows them.

**Watch this:** because known buyers count toward the site and platform request caps, a busy shop's own
sign-ins use up the room for first-time buyers (200 a day on a site, 500 across the platform). The warning
"platform's daily cap for unknown addresses is reached" and the sender's "a daily send ceiling is reached" are
the signals to raise `SITE_SIGN_IN_PLATFORM_DAILY`.

## Sending

| Rule | Value |
|---|---|
| From, subject | `<shop> via Luran`, `<shop>: sign in`; fixed text; the only tenant text is the shop name, cleaned as order mail cleans it |
| Link | `https://<checkout host>/_luran/sign-in/confirm?t=<token>` |
| Run | one at a time (Redis lock, 180 s), no new send after 45 s, at most 50 rows, new rows before retries |
| Server failure | 3 tries at most; five in a row end the run |
| Unreadable row | a row that cannot be decrypted is marked `failed` and the run goes on |
| Tidy | runs whether or not the sending worked |
| Recipient failure | 5xx on RCPT, or an address the server cannot take: `failed` at once; 4xx: retried. Neither counts toward the five |
| Age | a row not sent within 10 minutes is skipped |
| Tidy does | address dropped once the link is used or expired; rows deleted after 7 days; expired sessions deleted |
| Logs | row id and error class only |

## What's involved

| Area | Files |
|---|---|
| Migration | `alembic/versions/sb36_site_buyer_accounts.py`: tables `site_accounts`, `site_login_links`, `site_sessions`; `site_orders.buyer_email_hash` and two indexes; `sites.buyers_must_sign_in` |
| Logic | `app/site_builder/buyer_signin.py`, `buyer_keys.py`, `customers.py`; `orders.py`, `service.py` |
| Endpoints | `app/api/v1/endpoints/site_accounts.py`, `site_customers.py`, `site_checkout.py`, `site_public.py`, `sites.py` |
| Worker | `app/workers/site_sign_in_emails.py`, `document_processor.py` (two crons) |
| Mail | `app/templates/emails/site_sign_in.html`; `email_service.py` now says what a failed send was about |
| Purge | `account_purge_service.py` deletes the three tables; a site delete voids its links and drops its accounts |
| Config | `SITE_SIGN_IN_ENABLED`, `SITE_BUYER_EMAIL_PEPPER`, `SITE_SIGN_IN_VISITOR_DAILY`, `SITE_SIGN_IN_VISITOR_SITE_DAILY`, `SITE_SIGN_IN_VISITOR_UNKNOWN_DAILY`, `SITE_SIGN_IN_PLATFORM_DAILY`, `SITE_SIGN_IN_SITE_DAILY_SENDS`, `SITE_SIGN_IN_PLATFORM_DAILY_SENDS` |

## Departures from the plan

| Plan | Built | Why |
|---|---|---|
| Caps counted over unknown addresses | Counted over every request, one visitor adding at most 50 | Stops account discovery; stops one client filling a cap |
| No per-visitor limit over all sites | 60 an hour, 100 a day on one site, 1000 over all, plus the per-mailbox ones | One client could use up the platform's room, or lock a buyer out |
| No ceiling on mail sent | 500 a site, 1500 platform | Many accounts could drain the mail account |
| Any normalised address | ASCII local part, well-formed domain | The mail server may not take anything else |
| Columns as listed | `site_login_links.known` and `.refused` | Needed by the caps |
| Site delete removes link rows | Voids them | Delete and remake must not reset limits |

## Accepted residues (not closed, on purpose)

* **Knowing who has an account is made expensive, not impossible.** The sender counts every send towards each
  ceiling, so the last mail goes the same way for a known or an unknown victim. What is left: an unknown address can
  be refused by a request cap that a known one passes, so someone who holds a request cap and a send ceiling at their
  edges at the same moment, from several client addresses, could still learn it about one address.
* Because known buyers' sends count towards the strangers' ceilings, someone holding many accounts can stop
  first-time sign-ins on a shop, or on the platform, for a day. The upper 500 / 1500 ceilings skip rows without
  counting them, so the same knowledge can be had there with more effort. The limit arithmetic is closed at this
  point: change it again only for a new kind of harm, not a new arrangement of these.
* One client address can use at most 100 of the platform's 500 for unknown addresses; five or more together can
  stop first-time sign-ins everywhere for a day. Two can do it to one shop's 200.
* The sender counts every send towards the unknown-address ceilings, so a busy shop or platform (200 / 500 mails in a
  day, known buyers included) stops mailing strangers until the day rolls over. Raise the two settings when real
  traffic nears them.
* One client address cannot use up a shop's 500 sends or the platform's 1500. Five or more that hold 30 or
  more accounts on a shop can use up that shop's 500, which also stops its known buyers.
* A limit keyed on a client address is shared by everyone behind it (mobile networks, offices): after 30 in
  an hour or 100 in a day for one shop, everybody behind it gets 429 there.
* The mailbox limits can still be filled by several visitors together, which delays that buyer's next link.
* Checkout as a guest is unaffected by all of these unless the shop requires sign-in.
* A request answered 429 is not recorded (it is 429 for every address alike).
* A **guest** who types a non-ASCII domain gets order emails (slice C) to the typed form, which the mail
  server may refuse. A signed-in buyer's order carries the `xn--` form.
* A buyer who clicks "send me a link" repeatedly uses up their own allowance, refused clicks included.

## Verification

* `tests/site_builder/test_buyer_keys.py`, `test_site_sign_in_{request,emails,checkout}.py`,
  `test_site_accounts.py`, `test_site_customers.py`, additions to `test_site_delete_orders.py`, the purge
  test, on a scratch Postgres 17 and Redis (the full suite runs in CI). The race tests for the request
  limits and the send ceiling were run once without their lock, and failed.
* Migration: upgrade, downgrade, upgrade, one head, model parity (`tests/migrations/test_sb36_site_buyer_accounts.py`).
* Captures from the running app (Paystack and SMTP faked). **Not done:** a real email through the SMTP
  provider, the renderer's pages, the dashboard's screens.

## Deploy and roll back

1. API: add `SITE_BUYER_EMAIL_PEPPER` (32+ random characters) to the encrypted env, run the migration,
   restart the API **and the main worker**, flag off. Never change the pepper afterwards: every account and
   order hash depends on it. Startup fails on a deployed server with the flag on and a short pepper.
2. Renderer by hand, then its nginx files, reload.
3. **Confirm click tracking is off at the SMTP provider**, on a real test mail: a rewritten link hands the
   token to the provider.
4. A follow-up PR turns `SITE_SIGN_IN_ENABLED` on.
5. Dashboard.

Roll back: flag off first, then images. Tables and columns stay.

## Follow-ups

* Renderer pages and dashboard screens tried against this API.
* Per-shop view of skipped or failed sign-in mail (today: worker log only).
* Order emails: refused recipients still retry there (`site_order_emails`).
* Owner decisions: the request caps once real traffic is known; whether a shop that requires sign-in should
  get its own higher cap.
