# FE integration guide: change a site's web address at any time

Status: **built 2026-12-25** on `feature/site-address-rename` (PR to `develop`). Replaces the old "address is locked after the first publish" rule (`slug_locked`) in `fe-integration-guide-site-naming-checkout.md` and `fe-integration-guide-site-builder-core.md`: **that code is gone**. SOP: `docs/sop/site-builder-address-rename.md`.

**Where every body below comes from.** Each request and response in this guide was captured from the real API (uvicorn from this branch, Postgres 15, `SITES_BASE_DOMAIN=staging-sites.luranai.com`) with `curl`-style calls by a script, then pasted. The files are in `docs/fe-integration-captures/site-address-rename/` (`NN-<name>.json`, numbers in brackets below). IDs are random UUIDs from a scratch database: placeholders, not real data. Bodies are trimmed only where marked. The `gaps-*.json` files come from `tests/site_builder/capture_guide_gaps_b_public.py` (the same app through its test client, same sites domain; a local stub as the renderer; states and dates set directly in the database). Section 9 says what was **not** exercised live.

## 1. What this is, in the owner's terms

A site's address is `https://<slug>.<sites-domain>` (staging: `.staging-sites.luranai.com`). The owner may change `<slug>` **whenever they like**, before or after publishing. Rules the owner will meet:

* The new address passes the same checks as a new site (3 to 40 characters, lower-case letters, digits and single hyphens, not reserved, no bank or brand word, not used by anyone).
* After a **published** site is renamed, the **old address keeps forwarding** to the new one (same page, same path) for `alias_days` days (90 by default; always read it from the API). Nobody else can take the old address while it forwards; the owner can take it back, or let it go early.
* A published site may change its address **3 times in 24 hours** (`changes_per_day`). A draft has no limit.
* The site stays online throughout: no downtime, no republish needed.

## 2. Endpoints

All under `/api/v1`, with the user's bearer token. "Admin" = tenant admin (the same role that could already `PATCH` a site).

| Method and path | Who | Purpose |
|---|---|---|
| `GET /sites/{site_id}/address` | any user of the tenant | The live address, the old addresses still forwarding, the limits |
| `PATCH /sites/{site_id}` body `{"slug": "<new>"}` | admin | Change the address (also `name`, as before) |
| `GET /sites/slug-check?slug=<s>&site_id=<id>` | any user | Is `<s>` free? **Pass `site_id`** when renaming an existing site (see 4.4) |
| `DELETE /sites/{site_id}/address/aliases/{slug}` | admin | Stop forwarding one old address now; it becomes free for anyone |

### 2.1 `GET /sites/{site_id}/address` (draft, nothing renamed yet)

*Capture `03-get-address-draft.json`* -> **200**

```json
{
  "data": {
    "slug": "fresh-cuts",
    "url": "https://fresh-cuts.staging-sites.luranai.com",
    "live": false,
    "aliases": [],
    "alias_days": 90,
    "changes_per_day": 3,
    "changes_used_24h": 0
  }
}
```

`url` is always the address as it would read; **`live` says whether the site is published** (`public_url` on the site object is `null` until then, `url` here never is). `changes_used_24h` counts only changes made while the site was published (what the limit counts); a draft shows `0` even after several renames.

### 2.2 Rename a published site

*Capture `13-rename-published.json`* -> **200**

```
PATCH /api/v1/sites/{site_id}
{"slug": "fresh-cuts-lagos"}
```

```json
{
  "data": {
    "id": "a23de192-87c8-4814-8748-24b6a9945316",
    "name": "Fresh Cuts Barbers",
    "slug": "fresh-cuts-lagos",
    "status": "published",
    "blueprint": null,
    "draft_version_id": "ac8836f2-11f1-4687-8f5c-0e86b36fd36c",
    "draft_version_no": 1,
    "published_version_id": "ac8836f2-11f1-4687-8f5c-0e86b36fd36c",
    "published_version_no": 1,
    "has_unpublished_changes": false,
    "public_url": "https://fresh-cuts-lagos.staging-sites.luranai.com",
    "published_at": "2026-12-25T11:53:47.587254+00:00",
    "plan_lapse": null,
    "suspended_at": null,
    "suspended_reason": null,
    "created_at": "2026-12-25T11:53:47.231705+00:00",
    "updated_at": "2026-12-25T11:53:48.093785+00:00",
    "address": {
      "slug": "fresh-cuts-lagos",
      "url": "https://fresh-cuts-lagos.staging-sites.luranai.com",
      "live": true,
      "aliases": [
        {
          "slug": "fresh-cuts-barbers",
          "url": "https://fresh-cuts-barbers.staging-sites.luranai.com",
          "expires_at": "2027-03-25T11:53:48.163543+00:00"
        }
      ],
      "alias_days": 90,
      "changes_per_day": 3,
      "changes_used_24h": 1
    }
  }
}
```

**Nesting trap:** the response is the usual site object **plus one extra key, `address`** (the same object `GET .../address` returns). `PATCH` is the only site endpoint that includes it; `GET /sites/{id}` and the list do not, so read `GET .../address` when you open the address editor. `aliases[].expires_at` is when that old address **stops forwarding and becomes free for anyone**.

Renaming a **draft** is the same call; `aliases` stays `[]` (nothing links to a draft's address, so the old one is freed at once) *(capture `04-rename-draft-no-redirect.json`)*.

### 2.3 After renames: the address object grows, the limit counts

*Capture `24-release-old-address.json`* (the object after a third rename and one release; `aliases` lists the **newest first**):

```json
{
  "data": {
    "slug": "fresh-cuts-vi",
    "url": "https://fresh-cuts-vi.staging-sites.luranai.com",
    "live": true,
    "aliases": [
      {
        "slug": "fresh-cuts-barbers",
        "url": "https://fresh-cuts-barbers.staging-sites.luranai.com",
        "expires_at": "2027-03-25T11:53:50.802322+00:00"
      }
    ],
    "alias_days": 90,
    "changes_per_day": 3,
    "changes_used_24h": 3
  }
}
```

### 2.4 Release an old address early

*Capture `24-release-old-address.json`* above is the **200** answer to `DELETE /sites/{site_id}/address/aliases/fresh-cuts-lagos`: the address object without the released one. Releasing it again:

*Capture `25-release-old-address-again.json`* -> **404**

```json
{
  "code": "alias_not_found",
  "message": "That is not one of this site's old addresses."
}
```

Another tenant's site id gives **404 `site_not_found`** (`27-other-tenant-reads-address.json`: `{"code": "site_not_found", "message": "Site not found"}`), never a hint that it exists. After a release the old address answers 404 on the public web (`26-by-host-released-address.json`: `{"error": {"code": "site_not_found", "message": "No site is mapped to this host."}}`).

## 3. Errors the address field must handle

Error bodies on the site API are flat: `{"code", "message", ...}` (not wrapped in `error`). Switch on `code`, never on `message`.

| When | Status | `code` | Extra keys | Capture |
|---|---|---|---|---|
| Not a valid address | 422 | `slug_invalid` | `reason`: `too_short`, `too_long`, `invalid_characters` | `11` |
| In use by anyone (live site, an old address still forwarding, a deleted site's held address), or a reserved or system word | 409 | `slug_taken` | `suggestions`: up to 3 free alternatives; `brand_word` only when a bank/brand word is the problem | `10`, `12` |
| 3 changes in 24 hours already, site published | 429 | `slug_change_rate_limited` | `limit`, `retry_after_seconds`; header `Retry-After` (seconds) | `23` |
| The site is suspended | 409 | `site_suspended` | none (`message`: "This site is suspended.") | `gaps-01` |
| Not your site | 404 | `site_not_found` | none | `27` |
| Releasing an old address of a suspended site | 409 | `site_suspended` | none | `gaps-02` |
| Rename of a live site whose content no longer passes the publish brand check | 422 | `brand_not_allowed` | `where`: list of the offending fields (e.g. `["site name"]`) | `gaps-03` |

*Capture `gaps-01-rename-suspended-site-409.json`.*

```
PATCH /api/v1/sites/eeb5551d-8256-43f3-a0d0-954aaf8afd57
Authorization: <jwt-placeholder>
{"slug": "fresh-cuts-x"}

HTTP 409
content-type: application/json
{
  "code": "site_suspended",
  "message": "This site is suspended."
}
```

*Capture `gaps-02-release-on-suspended-site-409.json`.*

```
DELETE /api/v1/sites/eeb5551d-8256-43f3-a0d0-954aaf8afd57/address/aliases/fresh-cuts
Authorization: <jwt-placeholder>

HTTP 409
content-type: application/json
{
  "code": "site_suspended",
  "message": "This site is suspended."
}
```

*Capture `gaps-03-rename-brand-not-allowed-422.json`. A version posing as a bank was made live directly in the database (content that got past an older gate).*

```
PATCH /api/v1/sites/6145415e-6909-4e67-8ad0-80193776d497
Authorization: <jwt-placeholder>
{"slug": "fresh-cuts-new"}

HTTP 422
content-type: application/json
{
  "code": "brand_not_allowed",
  "message": "This looks like it could be confused with a well-known name (gtbank). Websites cannot pose as banks, payment services or government bodies. Use your own business name, or contact support if you are an authorised agent.",
  "where": [
    "site name"
  ]
}
```

*Capture `11-rename-error-invalid.json`* -> **422**

```json
{
  "code": "slug_invalid",
  "message": "Use lower-case letters, numbers and single hyphens only, starting and ending with a letter or number.",
  "reason": "invalid_characters"
}
```

*Capture `10-rename-error-taken.json`* -> **409** (another tenant's live address):

```json
{
  "code": "slug_taken",
  "message": "That address is not available.",
  "suggestions": ["taken-shop-2", "taken-shop-3", "taken-shop-4"]
}
```

*Capture `12-rename-error-reserved.json`* -> **409**, **the same `slug_taken`** for the reserved word `admin` (the API deliberately does not say "reserved" apart from "in use"):

```json
{
  "code": "slug_taken",
  "message": "That address is not available.",
  "suggestions": ["admin-site", "admin-site-2", "admin-site-3"]
}
```

*Capture `23-rename-rate-limited.json`* -> **429**, header `retry-after: 86398`:

```json
{
  "code": "slug_change_rate_limited",
  "message": "This address was changed 3 times in the last 24 hours. Try again later.",
  "retry_after_seconds": 86398,
  "limit": 3
}
```

**Not retryable now:** `slug_change_rate_limited` (show the wait: `retry_after_seconds`, e.g. "try again tomorrow"; disable the Save button; do not auto-retry). **Recoverable:** `slug_taken` and `slug_invalid` (stay on the field, show the message, offer `suggestions` as one-tap chips). The `message` strings above are safe to show to the owner.

## 4. The address editor: what the FE must do

### 4.1 Always editable

Remove the read-only state and the "can't change after publishing" copy. The address field is editable at any time, for draft and published sites, except a **suspended** site (409 `site_suspended`: show the field disabled with "This site is suspended").

### 4.2 Helper text

Use the configured numbers from `GET .../address` (`alias_days`, `changes_per_day`), never hard-code 90 or 3. Suggested wording: **"Your site's address. You can change it any time. The old address keeps forwarding to the new one for {alias_days} days."** (for a draft, only the first sentence: nothing forwards until the site is published).

### 4.3 Confirm before saving a published site

When `status === "published"` show a confirm dialog before sending the `PATCH`: **"Visitors using the old link will be forwarded to the new address for {alias_days} days. Change address?"** Show `old -> new` in full. No dialog for a draft.

### 4.4 Check availability with `site_id`

Call `GET /sites/slug-check?slug=<typed>&site_id=<this site>` while typing (debounced). **Always pass `site_id`**: without it, the site's own old address looks unavailable, and "taking my old address back" would be refused in the UI although the API allows it.

*Capture `07`-`09`, `19`, `20`:* the answer is `{"data": {"slug", "available", "reason", "suggestions"?}}`. Note `reason` is `null` when free:

```json
{"data": {"slug": "fresh-cuts-barbers", "available": true, "reason": null}}
```

(`20-slug-check-own-old-address.json`: the site's own old address, asked **with** `site_id`.) The same address asked by another tenant (`19-other-tenant-slug-check-old-address.json`) is:

```json
{
  "data": {
    "slug": "fresh-cuts-barbers",
    "available": false,
    "reason": "unavailable",
    "suggestions": ["fresh-cuts-barbers-2", "fresh-cuts-barbers-3", "fresh-cuts-barbers-4"]
  }
}
```

`reason` for a taken, reserved or still-forwarding address is always `"unavailable"` (never says which). Since 2026-12-31 `secure`, `secure-...` and `...-secure` are reserved too (they read as a checkout host); captures and suggestions in `docs/fe-integration-guide-site-payments.md` section 7b. A badly formed one is `too_short`, `too_long` or `invalid_characters` *(capture `09`)*. Treat `available: true` as a hint only: the `PATCH` can still answer `slug_taken` if someone took it in between.

### 4.5 After saving

On **200**, take `data.address` (do not recompute): show the **new live address** with **Copy** and **Open** buttons (`address.url`; Open only when `address.live`), and list the old addresses under it: "`{old url}` forwards here until {expires_at, formatted as a date}", each with a **Stop forwarding** link (confirm: "Anyone could then use this address"; calls the DELETE in 2.4). Update the site's `slug` and `public_url` from the same response.

### 4.6 UX consequences to surface, not hide

* **Links the owner printed or shared still work for `alias_days` days, then stop (404).** Say so; the date is `expires_at`. After that, QR codes and printed links to the old address are dead.
* **Releasing an address means anyone can register it.** Say so in the confirm.
* **Search engines** will see the new address as the site's home; ranking recovers over time. A one-line note is enough.
* **The preview link follows automatically**: a preview link minted after the rename points at the new address (ask for a new one after a rename; do not reuse a preview URL that was fetched before it).

## 5. What visitors and the renderer see

*Capture `15-by-host-old-address.json`* (renderer key header; spec trimmed here, the file has all of it). Old address, after the rename:

```
GET /api/v1/public/sites/by-host?host=fresh-cuts-barbers.staging-sites.luranai.com
-> 200  etag: "v-ac8836f2-59dddd55968b"   cache-control: no-cache
{
  "state": "published",
  "siteId": "a23de192-87c8-4814-8748-24b6a9945316",
  "versionId": "ac8836f2-11f1-4687-8f5c-0e86b36fd36c",
  "schemaVersion": 1,
  "host": "fresh-cuts-barbers.staging-sites.luranai.com",
  "primaryHost": "fresh-cuts-lagos.staging-sites.luranai.com",
  "publishedAt": "2026-12-25T11:53:47Z",
  "suspended": false,
  "suspension": null,
  "plan": { "poweredByRequired": false },
  "spec": { "...": "slug is the NEW address" },
  "bundle": null, "partsHash": null, "widget": null, "bound": { "...": "..." }
}
```

`host` is the old address and `primaryHost` the new one, so **the renderer answers `308` to the same path and query on the new address** (live capture `renderer-redirect-and-purge.json`: `GET /about?x=1` on the old host gave `308`, `location: http://purge-demo-new.staging-sites.luranai.com/about?x=1`; the scheme is `http` only because that local run was plain HTTP). The new address answers `host == primaryHost` and is served (`16-by-host-new-address.json`). The FE does not build any of this; it is listed so support can explain it.

Only a **published** site redirects. An unpublished site shows its "not live yet" page on the old address, as on the new.

## 6. Where the address is used (no FE work, for reference)

The preview token's URL, `public_url`, form and checkout callbacks all use the **current** address; there is no stored copy of the old one. A form or checkout posted to the **old** address is not accepted (the browser has already been redirected to the new address by the time the page is shown).

### 6.1 When an old address expires

Once `expires_at` passes the old address answers 404, leaves `aliases`, and anyone can register it. Captured with `expires_at` set into the past in the database.

*Capture `gaps-04-by-host-expired-old-address-404.json`.*

```
GET /api/v1/public/sites/by-host?host=fresh-cuts.staging-sites.luranai.com
X-Renderer-Key: <renderer-key-placeholder>

HTTP 404
content-type: application/json
{
  "error": {
    "code": "site_not_found",
    "message": "No site is mapped to this host."
  }
}
```

*Capture `gaps-05-get-address-after-expiry.json`.*

```
GET /api/v1/sites/a30838c1-5cc2-4df4-ac1a-ad5185e081e9/address
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "slug": "fresh-cuts-new",
    "url": "https://fresh-cuts-new.staging-sites.luranai.com",
    "live": true,
    "aliases": [],
    "alias_days": 90,
    "changes_per_day": 3,
    "changes_used_24h": 1
  }
}
```

*Capture `gaps-06-other-tenant-slug-check-expired.json`. Another tenant.*

```
GET /api/v1/sites/slug-check?slug=fresh-cuts
Authorization: <jwt-placeholder>

HTTP 200
content-type: application/json
{
  "data": {
    "slug": "fresh-cuts",
    "available": true,
    "reason": null
  }
}
```

*Capture `gaps-07-other-tenant-creates-expired-address.json`. Another tenant takes it. Other fields trimmed here; the file has them.*

```
POST /api/v1/sites
Authorization: <jwt-placeholder>
{"name": "Newcomer", "slug": "fresh-cuts"}

HTTP 201
content-type: application/json
{
  "data": {
    "slug": "fresh-cuts",
    "status": "draft"
  }
}
```

## 7. Data and limits (all configurable on the API; read them from `GET .../address`)

| Setting | Default | Meaning |
|---|---|---|
| `SITE_ADDRESS_ALIAS_DAYS` (`alias_days`) | 90 | How long an old address forwards. `0` turns forwarding off |
| `SITE_ADDRESS_CHANGES_PER_DAY` (`changes_per_day`) | 3 | Changes per site per 24 hours once the site has been published |
| `SITE_ADDRESS_ALIASES_MAX` | 5 | Old addresses one site keeps forwarding; the oldest is released first (not in the API: tell owners who rename many times that the oldest old address may stop early) |

## 8. Name and address rules that did not change

The address is **not** derived again from a later change of the business name or the title. `PATCH` with only `name` leaves the address alone. New projects still start with an address derived from the business name (`fe-integration-guide-site-naming-checkout.md`).

## 9. Verification table

| Behaviour | Status |
|---|---|
| Rename a published site (200, `address.aliases` has the old one) | **verified live** (13) |
| Rename a draft (no alias) | **verified live** (04) |
| `GET .../address` for draft, published and after renames | **verified live** (03, 06, 14, 24) |
| Errors: `slug_invalid`, `slug_taken` (live address and reserved word), `slug_change_rate_limited` with `Retry-After` | **verified live** (10, 11, 12, 23) |
| Another tenant cannot claim, check or read the old address | **verified live** (18, 19, 27) |
| Own old address is free with `site_id`, taken back by renaming back | **verified live** (20, 21) |
| Release an old address (200) and again (404 `alias_not_found`); released address 404s publicly | **verified live** (24, 25, 26) |
| Public by-host answer for the old and the new address; hosts list for purges includes the old one | **verified live** (15, 16, 17) |
| Renderer `308` from the old address to the new one, new address `200`, cached `404` on the new host cleared only by the purge | **verified live** against the real renderer (main build) on the same API (`renderer-redirect-and-purge.json`) |
| `Cache-Control: public, max-age=60` on that `308` (renderer PR luran-sites#35) | **not verified live**: the renderer build used for the live run predates it; covered by a unit test in that PR |
| `brand_not_allowed` on rename, `site_suspended` on rename and release | **verified live** (`gaps-01` to `gaps-03`; the brand case needed a database-made live version) |
| Expiry (old address 404s and becomes free after `expires_at`) | **verified live** (`gaps-04` to `gaps-07`), `expires_at` set into the past instead of waiting 90 days |
| The purge reaching the renderer through the worker queue (`deliver_site_revalidation`) | **verified live** with the real queue and worker against a stand-in renderer (`gaps-08`) |
