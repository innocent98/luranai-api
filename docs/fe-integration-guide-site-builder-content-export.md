# Site Builder: owner content export — frontend integration guide

Every request and response below is copied from a REAL response captured against the running app
(`scripts/capture_site_collections.py`, files in `docs/fe-integration-captures/site-builder-content-export/`).
Placeholders are obviously fake. **NOT LIVE** marks anything exercised only in tests.

**Added 2026-12-30:** the captures named `gaps-*.json` in `docs/fe-integration-captures/site-builder-content-export/` come from `tests/site_builder/capture_guide_gaps_a.py`: the real app (routing, auth, Postgres, Redis) driven in-process, with stand-ins only for the model, the QA worker and the job queue, and states marked **SEEDED** set straight in the database. One run shares a database transaction, so `created_at` and `updated_at` can be identical there. They also show fields added since the older captures: `plan_lapse` on the site object, `base_version_id` and `parts_hash` on a version.

## 1. What it is

A button on the site's dashboard page: **"Download my content"**. It gives the owner their own words, their products and
services, and the list of their photos, so they can keep them or take them elsewhere.

It is **not** a copy of the website (no HTML, no styles): a rendered or static export is a later release. It does **not**
include form entries: those are exported per form from the inbox (`GET /sites/{siteId}/collections/{key}/export`).
The photos are listed by address; the picture files are not bundled.

## 2. Endpoint

`GET /api/v1/sites/{siteId}/export?format=zip|json` (default `zip`). Tenant admin only. Not behind the builder kill switch:
it keeps working when `SITE_BUILDER_ENABLED` is off. Responses carry `Cache-Control: no-store` and a
`Content-Disposition: attachment; filename="<slug>-content.zip|json"` header, so a plain link or `fetch` + blob download works.

*Capture `34-export-zip.json`. The default format. Only the file names and sizes are shown.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/export

HTTP 200
cache-control: no-store
content-disposition: attachment; filename="glow-salon-4-content.zip"
content-type: application/zip
{
  "bytes": 9297,
  "files": {
    "content.json": 42448,
    "text.txt": 12455,
    "offerings.json": 326,
    "photos.json": 658,
    "README.txt": 457
  }
}
```

The ZIP holds `content.json` (everything), `text.txt` (the words, one block per place they appear), `offerings.json`,
`photos.json` and a `README.txt`. `format=json` returns `content.json` directly:

*Capture `33-export-json.json`. The owner's own content. The spec and texts are trimmed in the guide; the capture has all of it.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/export?format=json

HTTP 200
cache-control: no-store
content-type: application/json
{
  "export": {
    "format_version": 1,
    "exported_at": "2026-12-19T00:35:11Z",
    "contents": "the owner's own content: site text and structure, offerings, photo list",
    "not_included": [
      "a rendered copy of the website",
      "form entries (export each form)"
    ]
  },
  "site": {
    "id": "409821bb-2439-4289-8de2-0c47b5891e29",
    "name": "Glow Salon",
    "slug": "glow-salon-4",
    "status": "published",
    "blueprint": null,
    "published_at": "2026-12-19T00:35:10Z"
  },
  "version": {
    "id": "5fa41f04-aeb0-4ee4-9d58-b055193b9c9b",
    "number": 1,
    "note": "Generated from your business details"
  },
  "spec": {
    "schema_version": 1,
    "...": "the site's complete SiteSpec (3 page(s), trimmed here)"
  },
  "texts": [
    {
      "path": "nav[0].label",
      "text": "Home"
    },
    {
      "path": "nav[1].label",
      "text": "Services"
    },
    {
      "path": "nav[2].label",
      "text": "Bridal"
    },
    {
      "...": "171 more, one per piece of text on the site"
    }
  ],
  "offerings": [
    {
      "name": "Knotless braids",
      "description": "Neat mid-back braids",
      "category": "Hair",
      "kind": "service",
      "price": 35000,
      "currency": "NGN",
      "price_mode": "fixed",
      "price_note": null,
      "availability": "in_stock",
      "images": [
        "https://picsum.photos/seed/braids/600"
      ]
    }
  ],
  "photos": [
    {
      "url": "https://picsum.photos/seed/glow-braids/1200/800",
      "source": "site",
      "alt": null
    },
    {
      "url": "https://picsum.photos/seed/glow-bridal/1200/800",
      "source": "site",
      "alt": null
    },
    {
      "...": "4 more"
    }
  ]
}
```

Field notes: `spec` is the **draft** (the owner's latest work, not necessarily what is published) or `null` with `version: null` for a
site that has no content yet (then `texts` and `photos` are empty, but `offerings` still lists the tenant's live offerings: they belong to the company, not to the site). `texts[].path` says where on the site a string
lives (for example `pages[0].sections[1].heading`); colours, fonts, links and ids are left out. Prices are major units with a `currency`.

## 3. When it is available

| Plan state | Result |
|---|---|
| Plan lets the owner publish | `200` |
| Plan lapsed, still inside the 14-day grace period | `200` |
| Plan lapsed and the grace period is over | `403` `export_unavailable` |
| Plan restored | `200` again (nothing is ever deleted) |
| Another tenant's site | `404` `site_not_found` |
| Not a tenant admin | `403` (agents and viewers) |

*Capture `36-export-lapsed-within-grace.json`. SEEDED: the plan was cancelled 5 days ago directly in the database. Still available (grace is 14 days). Body trimmed in the guide.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/export?format=json

HTTP 200
cache-control: no-store
content-type: application/json
{
  "export": {
    "format_version": 1,
    "exported_at": "2026-12-19T00:35:11Z",
    "contents": "the owner's own content: site text and structure, offerings, photo list",
    "not_included": [
      "a rendered copy of the website",
      "form entries (export each form)"
    ]
  },
  "site": {
    "id": "409821bb-2439-4289-8de2-0c47b5891e29",
    "name": "Glow Salon",
    "slug": "glow-salon-4",
    "status": "published",
    "blueprint": null,
    "published_at": "2026-12-19T00:35:10Z"
  },
  "version": {
    "id": "5fa41f04-aeb0-4ee4-9d58-b055193b9c9b",
    "number": 1,
    "note": "Generated from your business details"
  },
  "spec": {
    "schema_version": 1,
    "...": "the site's complete SiteSpec (3 page(s), trimmed here)"
  },
  "texts": [
    {
      "path": "nav[0].label",
      "text": "Home"
    },
    {
      "path": "nav[1].label",
      "text": "Services"
    },
    {
      "path": "nav[2].label",
      "text": "Bridal"
    },
    {
      "...": "171 more, one per piece of text on the site"
    }
  ],
  "offerings": [
    {
      "name": "Knotless braids",
      "description": "Neat mid-back braids",
      "category": "Hair",
      "kind": "service",
      "price": 35000,
      "currency": "NGN",
      "price_mode": "fixed",
      "price_note": null,
      "availability": "in_stock",
      "images": [
        "https://picsum.photos/seed/braids/600"
      ]
    }
  ],
  "photos": [
    {
      "url": "https://picsum.photos/seed/glow-braids/1200/800",
      "source": "site",
      "alt": null
    },
    {
      "url": "https://picsum.photos/seed/glow-bridal/1200/800",
      "source": "site",
      "alt": null
    },
    {
      "...": "4 more"
    }
  ]
}
```

*Capture `37-export-lapsed-after-grace.json`. SEEDED: cancelled 20 days ago. The export is refused; nothing was deleted.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/export?format=json

HTTP 403
content-type: application/json
{
  "code": "export_unavailable",
  "message": "Your plan no longer includes this site and the grace period has ended. Upgrade to export it; nothing has been deleted."
}
```

*Capture `35-export-other-tenant.json`.*

```
GET /api/v1/sites/409821bb-2439-4289-8de2-0c47b5891e29/export

HTTP 404
content-type: application/json
{
  "code": "site_not_found",
  "message": "Site not found"
}
```


**Roles and sign-in** (a support agent answers the same as a viewer):

*Capture `gaps-02-export-as-viewer.json`. A viewer.*

```
GET /api/v1/sites/86235f24-0620-4244-be76-4a929f78b3a3/export

HTTP 403
{
  "detail": "Not enough permissions. Tenant admin access required."
}
```

*Capture `gaps-03-export-signed-out.json`. No token.*

```
GET /api/v1/sites/86235f24-0620-4244-be76-4a929f78b3a3/export

HTTP 401
{
  "detail": "Could not validate credentials"
}
```

**Plan restored** after the grace period had ended:

*Capture `gaps-06-export-before-restore.json`. SEEDED: lapsed, grace period over.*

```
GET /api/v1/sites/86235f24-0620-4244-be76-4a929f78b3a3/export

HTTP 403
{
  "code": "export_unavailable",
  "message": "Your plan no longer includes this site and the grace period has ended. Upgrade to export it; nothing has been deleted."
}
```

*Capture `gaps-07-export-plan-restored.json`. SEEDED: the subscription is active again. Only file names and sizes are shown.*

```
GET /api/v1/sites/86235f24-0620-4244-be76-4a929f78b3a3/export

HTTP 200
{
  "bytes": 3811,
  "files": {
    "content.json": 10062,
    "text.txt": 1952,
    "offerings.json": 260,
    "photos.json": 2,
    "README.txt": 457
  }
}
```

*Capture `gaps-05-export-builder-off.json`. `SITE_BUILDER_ENABLED=false`: the export still works.*

```
GET /api/v1/sites/86235f24-0620-4244-be76-4a929f78b3a3/export

HTTP 200
{
  "bytes": 3811,
  "files": {
    "content.json": 10062,
    "text.txt": 1952,
    "offerings.json": 260,
    "photos.json": 2,
    "README.txt": 457
  }
}
```

*Capture `gaps-04-export-offerings-filtered.json`. The tenant has one live and one archived offering, another tenant has one too: only the live one is listed. Trimmed to `offerings`.*

```
GET /api/v1/sites/86235f24-0620-4244-be76-4a929f78b3a3/export?format=json

HTTP 200
{
  "offerings": [
    {
      "name": "Party jollof",
      "description": "Serves 6",
      "category": "Mains",
      "kind": "product",
      "price": 4500,
      "currency": "NGN",
      "price_mode": "fixed",
      "price_note": null,
      "availability": "in_stock",
      "images": []
    }
  ],
  "...": "export, site, version, spec, texts, photos"
}
```

*Capture `gaps-08-export-empty-site.json`. A site with no content yet (`export` and `site` trimmed).*

```
GET /api/v1/sites/981cf5f5-7305-4a3c-a2ca-0cdc409e7cf7/export?format=json

HTTP 200
{
  "version": null,
  "spec": null,
  "texts": [],
  "offerings": [
    {
      "name": "Party jollof",
      "description": "Serves 6",
      "category": "Mains",
      "kind": "product",
      "price": 4500,
      "currency": "NGN",
      "price_mode": "fixed",
      "price_note": null,
      "availability": "in_stock",
      "images": []
    }
  ],
  "photos": []
}
```

## 4. UX the FE must handle

- After the grace period the button should explain the situation, not just fail: show the `message` and an upgrade call to action. The site is already offline then, and the content is safe.
- Say what is and is not included (see section 1) next to the button, so nobody expects a website copy.
- Downloads can be tens of kilobytes to a few megabytes (a site with 1000 offerings); show a spinner, not a frozen button.
- The owner's content can include phone numbers and e-mail addresses they put on the site: do not send the file through analytics or logs.

## 5. Verification table

| Behaviour | Status |
|---|---|
| ZIP and JSON download, file list and sizes | verified live (33-34) |
| Other tenant 404 | verified live (35) |
| Within grace 200, after grace 403 | verified live (36-37), the lapse was **seeded directly in the database** (cancelled plan, `plan_lapsed_at` set), not produced by the sweep |
| Role 403 and 401, plan restored, kill switch off, empty site, archived offerings left out, other tenants' offerings left out | verified live (`gaps-01` to `gaps-08`); lapse and restore **seeded** |
